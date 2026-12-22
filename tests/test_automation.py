"""Tests for the deterministic auto-chain rule."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from whaxon.core.automation import Automator
from whaxon.core.events import EventBus, JobFindings
from whaxon.core.store import JobStore


def _mk_automator(tmp_path: Path):
    bus = EventBus()
    store = JobStore(tmp_path / 'db.sqlite')
    runner = MagicMock()
    a = Automator(bus, store, runner)
    a.attach()
    return a, bus, store, runner


def test_v2_followup_bridge_only_saves_reviewable_proposal(tmp_path):
    bus = EventBus()
    store = JobStore(tmp_path / "db.sqlite")
    store.mark_engine_v2_execution_job("v2-job")
    saved = []
    proposal = type("Proposal", (), {"plan_id": "followup-plan", "plan": object()})()
    auto = Automator(
        bus, store, MagicMock(),
        v2_followup_proposer=lambda source: proposal,
        v2_followup_saver=lambda plan_id, plan: saved.append((plan_id, plan)),
        v2_source_plan_resolver=lambda job_id: "source-plan",
    )
    auto.attach()

    bus.publish(JobFindings(job_id="v2-job", findings=()))

    assert len(saved) == 1
    assert saved[0][0] == "followup-plan"


def test_legacy_autochain_is_retired_even_with_explicit_opt_in(tmp_path, monkeypatch):
    monkeypatch.setenv('WHAXON_AUTOCHAIN', 'true')
    _a, bus, store, _runner = _mk_automator(tmp_path)
    store.create('nmapjob')
    store.set_started('nmapjob', 'nmap', '127.0.0.1')
    findings = (
        {'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
         'data': {'port': 8080, 'service': 'http'}, 'raw_line': ''},
        {'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
         'data': {'port': 8090, 'service': 'http'}, 'raw_line': ''},
    )

    bus.publish(JobFindings(job_id='nmapjob', findings=findings))

    pending = store.list_pending()
    assert pending == []


def test_legacy_autochain_is_disabled_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv('WHAXON_AUTOCHAIN', raising=False)
    _a, bus, store, _runner = _mk_automator(tmp_path)
    store.create('nmapjob')
    store.set_started('nmapjob', 'nmap', '127.0.0.1')

    bus.publish(JobFindings(job_id='nmapjob', findings=(
        {'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
         'data': {'port': 8080, 'service': 'http'}, 'raw_line': ''},
    )))

    assert store.list_pending() == []


def test_v2_findings_bridge_only_persists_unapproved_reviewable_plan(tmp_path):
    bus = EventBus()
    store = JobStore(tmp_path / "db.sqlite")
    runner = MagicMock()
    store.mark_engine_v2_execution_job("v2-job")
    saved = []
    proposal = SimpleNamespace(plan_id="followup-plan", plan=object())
    automator = Automator(
        bus,
        store,
        runner,
        v2_source_plan_resolver=lambda job_id: "source-plan" if job_id == "v2-job" else None,
        v2_followup_proposer=lambda source_id: proposal if source_id == "source-plan" else None,
        v2_followup_saver=lambda plan_id, plan: saved.append((plan_id, plan)),
    )
    automator.attach()

    bus.publish(JobFindings(job_id="v2-job", findings=()))

    assert saved == [("followup-plan", proposal.plan)]
    assert store.list_pending() == []


def test_v2_followup_bridge_fails_closed_for_legacy_or_incomplete_provenance(tmp_path):
    bus = EventBus()
    store = JobStore(tmp_path / "db.sqlite")
    runner = MagicMock()
    calls = []
    automator = Automator(
        bus,
        store,
        runner,
        v2_source_plan_resolver=lambda _job_id: "source-plan",
        v2_followup_proposer=lambda _source_id: calls.append("proposed"),
        v2_followup_saver=lambda *_args: calls.append("saved"),
    )
    automator.attach()

    # No durable V2 ownership means the event cannot reach the planner.
    bus.publish(JobFindings(job_id="legacy-job", findings=()))
    assert calls == []

    store.mark_engine_v2_execution_job("v2-job")
    bus.publish(JobFindings(job_id="v2-job", findings=()))
    # A proposal without a plan is not persisted and is not executable.
    assert calls == ["proposed"]


def test_autochain_disabled_env(tmp_path):
    os.environ['WHAXON_AUTOCHAIN'] = 'false'
    try:
        _a, bus, store, runner = _mk_automator(tmp_path)
        store.create('nmapjob')
        store.set_started('nmapjob', 'nmap', '127.0.0.1')
        bus.publish(JobFindings(job_id='nmapjob', findings=(
            {'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
             'data': {'port': 8080, 'service': 'http'}, 'raw_line': ''},
        )))
        import time
        time.sleep(0.2)
        assert runner.run_tool.call_count == 0
    finally:
        os.environ.pop('WHAXON_AUTOCHAIN', None)


def test_non_nmap_jobs_ignored(tmp_path):
    os.environ.pop('WHAXON_AUTOCHAIN', None)
    _a, bus, store, runner = _mk_automator(tmp_path)
    store.create('niktojob')
    store.set_started('niktojob', 'nikto', '127.0.0.1')
    bus.publish(JobFindings(job_id='niktojob', findings=(
        {'kind': 'web_issue', 'severity': 'info', 'source': 'nikto',
         'data': {'port': 8080}, 'raw_line': ''},
    )))
    import time
    time.sleep(0.2)
    assert runner.run_tool.call_count == 0


def test_queue_nikto_skips_when_tool_missing(tmp_path):
    """If nikto isn't in the catalog, the automator must not queue it.

    Regression: previously, a catalog without nikto (e.g. whaxon init --demo,
    which only ships nmap and echo) caused a ValueError in a background
    thread. The traceback printed to stderr but didn't affect the caller's
    exit code, so the failure was invisible.
    """
    from whaxon.core.automation import Automator
    from whaxon.core.catalog import Tool, ToolCatalog
    from whaxon.core.events import EventBus, JobStarted
    from whaxon.core.runner import ToolRunner
    from whaxon.core.store import JobStore

    bus = EventBus()
    catalog = ToolCatalog(bus, tmp_path / "tools.json")
    catalog._tools = {
        "nmap": Tool(id="nmap", name="Nmap", category="recon",
                     binary="/bin/echo", args="{target}"),
    }
    runner = ToolRunner(bus, catalog, None)
    store = JobStore(tmp_path / "whaxon.db")

    started = []
    bus.subscribe(JobStarted, lambda e: started.append(e))

    auto = Automator(bus, store, runner)
    auto._queue_nikto("10.0.0.5", 80, "http")

    import time
    time.sleep(0.3)

    assert started == []


def test_has_tool_returns_true_for_present_tool(tmp_path):
    """ToolRunner.has_tool reflects catalog membership."""
    from whaxon.core.catalog import Tool, ToolCatalog
    from whaxon.core.events import EventBus
    from whaxon.core.runner import ToolRunner

    bus = EventBus()
    catalog = ToolCatalog(bus, tmp_path / "tools.json")
    catalog._tools = {
        "nmap": Tool(id="nmap", name="Nmap", category="recon",
                     binary="/bin/echo", args="{target}"),
    }
    runner = ToolRunner(bus, catalog, None)
    assert runner.has_tool("nmap") is True
    assert runner.has_tool("nikto") is False


def test_engine_v2_findings_do_not_trigger_legacy_auto_chain(tmp_path, monkeypatch):
    """Explicit legacy opt-in cannot bypass V2 ownership fencing."""
    monkeypatch.setenv('WHAXON_AUTOCHAIN', 'true')
    automator, bus, store, _runner = _mk_automator(tmp_path)
    finding = {
        'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
        'data': {'port': 8080, 'service': 'http'}, 'raw_line': '',
    }
    store.create('v2job')
    store.set_started('v2job', 'nmap', '127.0.0.1')
    automator.suppress_legacy_followup('v2job')
    bus.publish(JobFindings(job_id='v2job', findings=(finding,)))
    assert store.list_pending() == []
    store.create('legacyjob')
    store.set_started('legacyjob', 'nmap', '127.0.0.1')
    bus.publish(JobFindings(job_id='legacyjob', findings=(finding,)))
    assert store.list_pending() == []


def test_engine_v2_followup_fence_persists_across_events_and_restart(tmp_path):
    """Repeated events and process replacement must not create legacy work."""
    os.environ.pop('WHAXON_AUTOCHAIN', None)
    auto, bus, store, _runner = _mk_automator(tmp_path)
    finding = {
        'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
        'data': {'port': 8080, 'service': 'http'}, 'raw_line': '',
    }
    store.create('v2repeat')
    store.set_started('v2repeat', 'nmap', '127.0.0.1')
    auto.suppress_legacy_followup('v2repeat')
    for _ in range(3):
        bus.publish(JobFindings(job_id='v2repeat', findings=(finding,)))
    assert store.list_pending() == []

    restarted = JobStore(tmp_path / 'db.sqlite')
    assert restarted.is_engine_v2_execution_job('v2repeat')
    bus2 = EventBus()
    new_auto = Automator(bus2, restarted, _runner)
    new_auto.attach()
    bus2.publish(JobFindings(job_id='v2repeat', findings=(finding,)))
    assert restarted.list_pending() == []


def test_legacy_autochain_fails_closed_when_provenance_cannot_be_read(tmp_path, monkeypatch):
    """Unavailable ownership storage cannot cause an unauthorized autochain."""
    os.environ.pop('WHAXON_AUTOCHAIN', None)
    _auto, bus, store, _runner = _mk_automator(tmp_path)
    store.create('ambiguous')
    store.set_started('ambiguous', 'nmap', '127.0.0.1')
    def unavailable(_job_id):
        raise OSError('ownership database unavailable')
    monkeypatch.setattr(store, 'is_engine_v2_execution_job', unavailable)
    bus.publish(JobFindings(job_id='ambiguous', findings=({
        'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
        'data': {'port': 443, 'service': 'https'}, 'raw_line': '',
    },)))
    assert store.list_pending() == []


def test_terminal_followup_releases_source_tracking(tmp_path, monkeypatch):
    monkeypatch.setenv('WHAXON_AUTOCHAIN', 'true')
    auto, bus, store, _runner = _mk_automator(tmp_path)
    store.create('nmapjob')
    store.set_started('nmapjob', 'nmap', '127.0.0.1')
    bus.publish(JobFindings(job_id='nmapjob', findings=({
        'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
        'data': {'port': 8080, 'service': 'http'}, 'raw_line': '',
    },)))
    assert auto.take_queued_followups('nmapjob') == set()
    assert auto._followups_by_source == {}
    assert auto._source_by_followup == {}


def test_failed_followup_releases_source_tracking(tmp_path, monkeypatch):
    monkeypatch.setenv('WHAXON_AUTOCHAIN', 'true')
    auto, bus, store, _runner = _mk_automator(tmp_path)
    store.create('nmapjob')
    store.set_started('nmapjob', 'nmap', '127.0.0.1')
    bus.publish(JobFindings(job_id='nmapjob', findings=({
        'kind': 'open_port', 'severity': 'info', 'source': 'nmap',
        'data': {'port': 8443, 'service': 'https'}, 'raw_line': '',
    },)))
    assert auto.take_queued_followups('nmapjob') == set()
    assert auto._followups_by_source == {}
    assert auto._source_by_followup == {}
