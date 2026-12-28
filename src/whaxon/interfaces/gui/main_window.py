"""Main PySide6 window — catalog, target, live output."""
from __future__ import annotations

import asyncio
import json
import time
import uuid

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from whaxon.core import Core
from whaxon.core.events import (
    JobFailed,
    JobFinished,
    JobOutput,
    JobStarted,
    ToolDiscovered,
)

BRAND = "WHAXON"
TOOL_ROLE = Qt.ItemDataRole.UserRole + 1


class Bridge(QObject):
    """Marshals core bus events into Qt signals (thread-safe)."""

    tool_discovered = Signal(str, str, str)
    job_started = Signal(str, str, str)
    job_output = Signal(str, str, str)
    job_finished = Signal(str, int, float)
    job_failed = Signal(str, str)


class MainWindow(QMainWindow):
    def __init__(self, core: Core) -> None:
        super().__init__()
        self.core = core
        self.current_job_id: str | None = None
        self.current_run_request_id: str | None = None
        self.tools: dict[str, object] = {}
        self.typed_capabilities: dict[str, dict] = {}

        self.setWindowTitle(BRAND)
        self.resize(1300, 780)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter()
        layout.addWidget(splitter)

        # --- Left: tool tree ---
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel("Tool Catalog")
        left_layout.addWidget(self.tree, 3)
        left_layout.addWidget(QLabel("History"))
        self.history = QListWidget()
        self.history.setFixedHeight(180)
        self.history.itemDoubleClicked.connect(self._on_history_clicked)
        self.history.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.history.customContextMenuRequested.connect(self._on_history_menu)
        left_layout.addWidget(self.history, 0)
        splitter.addWidget(left)

        # --- Right: target + output ---
        right = QWidget()
        rlayout = QVBoxLayout(right)
        rlayout.setContentsMargins(6, 6, 6, 6)

        self.selected_label = QLabel("selected: (none)")
        rlayout.addWidget(self.selected_label)

        row = QWidget()
        rrow = QHBoxLayout(row)
        rrow.setContentsMargins(0, 0, 0, 0)
        rrow.addWidget(QLabel("Target:"))
        self.target_input = QLineEdit()
        self.target_input.setPlaceholderText("host or URL, e.g. 127.0.0.1")
        self.target_input.returnPressed.connect(self._run_selected)
        rrow.addWidget(self.target_input)
        self.extra_input = QLineEdit()
        self.extra_input.setPlaceholderText("extra args (optional)")
        self.extra_input.returnPressed.connect(self._run_selected)
        rrow.addWidget(self.extra_input)
        self.run_button = QPushButton("Run")
        self.run_button.clicked.connect(self._run_selected)
        rrow.addWidget(self.run_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel_job)
        rrow.addWidget(self.cancel_button)
        rlayout.addWidget(row)

        # Typed Engine V2 session authoring. This is deliberately separate from
        # the legacy catalog view: every operation below is serialized into an
        # immutable proposal, then approved and queued through Core's durable
        # workflow services. The GUI never receives or calls a runner.
        rlayout.addWidget(QLabel("Typed Engine V2 session capability:"))
        capability_row = QWidget()
        capability_layout = QHBoxLayout(capability_row)
        capability_layout.setContentsMargins(0, 0, 0, 0)
        self.capability_select = QComboBox()
        self.capability_select.addItem("Choose MSF, SMB, SSH, or WMI capability", "")
        self.capability_select.currentIndexChanged.connect(self._on_capability_changed)
        capability_layout.addWidget(self.capability_select, 2)
        self.capability_target_input = QLineEdit()
        self.capability_target_input.setPlaceholderText("exact in-scope host or IP")
        capability_layout.addWidget(self.capability_target_input, 2)
        self.capability_inputs = QLineEdit()
        self.capability_inputs.setPlaceholderText(
            'typed inputs JSON, e.g. {"username":"alice","command":"whoami"}'
        )
        capability_layout.addWidget(self.capability_inputs, 3)
        self.propose_capability_button = QPushButton("Propose / approve / queue")
        self.propose_capability_button.setEnabled(False)
        self.propose_capability_button.clicked.connect(self._propose_capability)
        capability_layout.addWidget(self.propose_capability_button, 1)
        rlayout.addWidget(capability_row)
        self.capability_hint = QLabel(
            "SMB read-only parity covers shares/list; secretsdump remains a separate sensitive operation. "
            "Inputs are validated by the provider manifest."
        )
        rlayout.addWidget(self.capability_hint)

        rlayout.addWidget(QLabel("Output:"))
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        mono = QFont("Monospace")
        mono.setStyleHint(QFont.StyleHint.TypeWriter)
        self.output.setFont(mono)
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        rlayout.addWidget(self.output)

        splitter.addWidget(right)
        splitter.setSizes([400, 900])

        self.statusBar().showMessage("ready")

        # --- Core event bridge ---
        self.bridge = Bridge()
        self.bridge.tool_discovered.connect(self._on_tool_discovered)
        self.bridge.job_started.connect(self._on_job_started)
        self.bridge.job_output.connect(self._on_job_output)
        self.bridge.job_finished.connect(self._on_job_finished)
        self.bridge.job_failed.connect(self._on_job_failed)

        core.bus.subscribe(ToolDiscovered, lambda e: self.bridge.tool_discovered.emit(e.tool_id, e.name, e.category))
        core.bus.subscribe(JobStarted, lambda e: self.bridge.job_started.emit(e.job_id, e.tool_id, e.target))
        core.bus.subscribe(JobOutput, lambda e: self.bridge.job_output.emit(e.job_id, e.stream, e.line))
        core.bus.subscribe(JobFinished, lambda e: self.bridge.job_finished.emit(e.job_id, e.exit_code, e.duration_s))
        core.bus.subscribe(JobFailed, lambda e: self.bridge.job_failed.emit(e.job_id, e.error))

        self._populate_catalog()
        self._populate_typed_capabilities()
        self.tree.currentItemChanged.connect(self._on_tool_changed)

    # ------------------------------------------------------------------


    def _on_history_menu(self, pos) -> None:
        from PySide6.QtWidgets import QInputDialog, QMenu
        item = self.history.itemAt(pos)
        if item is None:
            return
        job_id = item.data(Qt.ItemDataRole.UserRole)
        if not job_id:
            return
        menu = QMenu(self)
        act_report = menu.addAction("Save report (Markdown)\u2026")
        act_html = menu.addAction("Save report (HTML)\u2026")
        menu.addSeparator()
        act_note = menu.addAction("Add note\u2026")
        chosen = menu.exec(self.history.mapToGlobal(pos))
        if chosen == act_report:
            self._save_report(job_id, html=False)
        elif chosen == act_html:
            self._save_report(job_id, html=True)
        elif chosen == act_note:
            text, ok = QInputDialog.getMultiLineText(self, "Add note", f"Note for {job_id}:")
            if ok and text.strip():
                self.core.store.add_evidence(job_id, "note", "note", note=text.strip())
                self.statusBar().showMessage(f"note added to {job_id}")

    def _save_report(self, job_id: str, html: bool = False) -> None:
        from pathlib import Path as _P

        from PySide6.QtWidgets import QFileDialog

        from whaxon.core.report import render_html, render_markdown
        job = self.core.store.get(job_id)
        if job is None:
            return
        findings = self.core.store.get_findings(job_id) or []
        text = render_html(job, findings) if html else render_markdown(job, findings)
        ext = "html" if html else "md"
        default = str(_P.home() / f"whaxon-report-{job_id}.{ext}")
        path, _ = QFileDialog.getSaveFileName(
            self, "Save report", default,
            "HTML (*.html);;Markdown (*.md)" if html else "Markdown (*.md);;HTML (*.html)",
        )
        if not path:
            return
        _P(path).write_text(text, encoding="utf-8")
        self.statusBar().showMessage(f"saved {path}")

    def _refresh_history(self) -> None:
        try:
            self.history.clear()
            for j in self.core.store.history(limit=30):
                dur = j.get("duration_s") or 0
                item = QListWidgetItem(f"{j.get('tool','')} -> {j.get('target','')}  ({dur:.1f}s)")
                item.setData(Qt.ItemDataRole.UserRole, j.get("id"))
                self.history.addItem(item)
        except Exception:
            pass

    def _on_history_clicked(self, item) -> None:
        job_id = item.data(Qt.ItemDataRole.UserRole)
        if not job_id:
            return
        job = self.core.store.get(job_id)
        if job is None:
            return
        self.output.clear()
        self.output.appendPlainText(f"history: {job_id} - {job['tool']} -> {job['target']}")
        for line in job.get("lines", []):
            prefix = "[err] " if line["stream"] == "stderr" else ""
            self.output.appendPlainText(f"{prefix}{line['text']}")
        self.statusBar().showMessage(f"viewing {job_id}")

    def _populate_catalog(self) -> None:
        self.tree.clear()
        self.tools.clear()
        categories: dict[str, list] = {}
        for tool in self.core.catalog.list():
            categories.setdefault(tool.category, []).append(tool)
        for cat, cat_tools in sorted(categories.items()):
            cat_item = QTreeWidgetItem([cat])
            self.tree.addTopLevelItem(cat_item)
            for tool in cat_tools:
                item = QTreeWidgetItem(cat_item, [tool.name])
                item.setData(0, TOOL_ROLE, tool.id)
                self.tools[tool.id] = tool
            cat_item.setExpanded(True)
        self.statusBar().showMessage(f"ready \u2014 {len(self.tools)} tools loaded")

    def _on_tool_changed(self, current, previous) -> None:
        if current is None:
            return
        tid = current.data(0, TOOL_ROLE)
        if tid and tid in self.tools:
            t = self.tools[tid]
            self.selected_label.setText(f"selected: {t.name} \u2192 {t.binary}")
            self.target_input.setFocus()

    def _on_tool_discovered(self, tid: str, name: str, cat: str) -> None:
        self._populate_catalog()

    def _populate_typed_capabilities(self) -> None:
        """Populate the GUI from the registered V2 provider inventory."""
        self.typed_capabilities.clear()
        self.capability_select.blockSignals(True)
        self.capability_select.clear()
        self.capability_select.addItem("Choose SMB, SSH, or WMI capability", "")
        wanted = {
            "session.msf.version", "session.msf.modules", "session.msf.module.list",
            "session.msf.module.info", "session.msf.module.options", "session.msf.payloads",
            "session.msf.sessions", "session.msf.session.info", "session.msf.jobs",
            "session.msf.job.info",
            "session.smb.shares", "session.smb.list", "session.smb.secretsdump",
            "session.ssh.command", "session.wmi.command",
            "session.ssh.identity", "session.ssh.system_info", "session.ssh.hostname",
            "session.wmi.identity", "session.wmi.system_info", "session.wmi.hostname",
        }
        try:
            for row in self.core.capability_inventory():
                capability_id = str(row.get("capability_id", ""))
                if capability_id not in wanted or capability_id in self.typed_capabilities:
                    continue
                self.typed_capabilities[capability_id] = row
                self.capability_select.addItem(capability_id, capability_id)
        except Exception as exc:
            self.capability_hint.setText(f"Typed capability inventory unavailable: {exc}")
        finally:
            self.capability_select.blockSignals(False)
            self._on_capability_changed()

    def _on_capability_changed(self) -> None:
        capability_id = self.capability_select.currentData()
        self.propose_capability_button.setEnabled(bool(capability_id))
        examples = {
            "session.msf.version": "{}",
            "session.msf.modules": "{}",
            "session.msf.module.list": '{"family":"auxiliary"}',
            "session.msf.module.info": '{"module_type":"auxiliary","module_name":"scanner/ssh/ssh_version"}',
            "session.msf.module.options": '{"module_type":"auxiliary","module_name":"scanner/ssh/ssh_version"}',
            "session.msf.payloads": "{}",
            "session.msf.sessions": "{}",
            "session.msf.session.info": '{"session_id":"1"}',
            "session.msf.jobs": "{}",
            "session.msf.job.info": '{"job_id":"1"}',
            "session.smb.shares": '{"username":"alice","port":445}',
            "session.smb.list": '{"username":"alice","share":"ADMIN$","port":445}',
            "session.smb.secretsdump": '{"username":"alice","mode":"default_remote"}',
            "session.ssh.command": '{"username":"alice","command":"uname -a","port":22}',
            "session.wmi.command": '{"username":"alice","command":"whoami","port":445,"rpc_port_min":49152,"rpc_port_max":49200}',
            "session.ssh.identity": '{"username":"alice","port":22}',
            "session.ssh.system_info": '{"username":"alice","port":22}',
            "session.ssh.hostname": '{"username":"alice","port":22}',
            "session.wmi.identity": '{"username":"alice","port":445,"rpc_port_min":49152,"rpc_port_max":49200}',
            "session.wmi.system_info": '{"username":"alice","port":445,"rpc_port_min":49152,"rpc_port_max":49200}',
            "session.wmi.hostname": '{"username":"alice","port":445,"rpc_port_min":49152,"rpc_port_max":49200}',
        }
        self.capability_inputs.setPlaceholderText(
            examples.get(capability_id, 'typed inputs JSON, e.g. {"username":"alice"}')
        )

    def _propose_capability(self) -> None:
        if self.current_job_id:
            self.statusBar().showMessage("a workflow is already running")
            return
        capability_id = self.capability_select.currentData()
        target = self.capability_target_input.text().strip()
        raw_inputs = self.capability_inputs.text().strip() or "{}"
        if not capability_id or not target:
            self.statusBar().showMessage("choose a typed capability and enter its exact target")
            return
        try:
            inputs = json.loads(raw_inputs)
            if not isinstance(inputs, dict):
                raise ValueError("typed capability inputs must be a JSON object")
        except (json.JSONDecodeError, ValueError) as exc:
            self.statusBar().showMessage(f"invalid typed inputs: {exc}")
            return
        self._typed_capability_task = asyncio.create_task(
            self._propose_capability_async(capability_id, target, inputs)
        )

    async def _propose_capability_async(self, capability_id: str, target: str, inputs: dict) -> None:
        """Create, explicitly approve, and queue one typed V2 capability plan."""
        suffix = uuid.uuid4().hex[:16]
        mission_id = f"desktop-session-mission-{suffix}"
        plan_id = f"desktop-session-plan-{suffix}"
        try:
            from whaxon.core.workflow import WorkflowPlan
            from whaxon.core.workflow_proposals import propose_capability_workflow_plan

            await asyncio.to_thread(
                self.core.create_mission, mission_id,
                f"Desktop Engine V2 capability: {capability_id} -> {target}",
                metadata={"interface": "qt", "capability_id": capability_id, "target": target},
            )
            proposal = await asyncio.to_thread(
                propose_capability_workflow_plan, self.core,
                mission_id=mission_id, plan_id=plan_id, capability_id=capability_id,
                target=target, inputs=inputs,
            )
            if proposal.get("status") != "proposed":
                raise RuntimeError(proposal.get("reason", "typed capability proposal was blocked"))
            saved = await asyncio.to_thread(
                self.core.save_workflow_plan, plan_id,
                WorkflowPlan.from_dict(proposal["plan"]),
            )
            if not saved:
                raise RuntimeError("typed capability plan ID already exists")
            approval_id = f"qt-session-approval-{uuid.uuid4().hex}"
            approved = await asyncio.to_thread(
                self.core.grant_workflow_approval, plan_id, "task-1", approval_id,
                "desktop-operator", expires_at=time.time() + 3600,
            )
            if not approved:
                raise RuntimeError("typed capability approval was not recorded")
            queued = await asyncio.to_thread(
                self.core.enqueue_workflow_run, plan_id, principal_id="desktop-operator",
            )
            self.current_run_request_id = queued["id"]
            self.output.appendPlainText(
                f"Engine V2 {capability_id} proposed, approved, and queued: {queued['id']}"
            )
            self.statusBar().showMessage("typed Engine V2 workflow submitted")
            if not queued.get("deduplicated", False):
                await self.core.drain_workflow_run_requests(max_runs=1)
        except Exception as exc:
            self.output.appendPlainText(f"typed capability error: {exc}")
            self.statusBar().showMessage(f"typed capability error: {exc}")

    def _on_job_started(self, job_id: str, tool_id: str, target: str) -> None:
        self.current_job_id = job_id
        self.cancel_button.setEnabled(True)
        self.output.appendPlainText(f"> job {job_id} started \u2014 {tool_id} \u2192 {target}")
        self.statusBar().showMessage(f"running {job_id}\u2026")

    def _on_job_output(self, job_id: str, stream: str, line: str) -> None:
        prefix = "[err] " if stream == "stderr" else ""
        self.output.appendPlainText(f"{prefix}{line}")

    def _on_job_finished(self, job_id: str, exit_code: int, duration_s: float) -> None:
        self._refresh_history()
        self.output.appendPlainText(f"< job {job_id} finished \u2014 exit={exit_code} in {duration_s:.2f}s")
        self.current_job_id = None
        self.cancel_button.setEnabled(False)
        self.statusBar().showMessage(f"done \u2014 exit {exit_code}")

    def _on_job_failed(self, job_id: str, error: str) -> None:
        self.output.appendPlainText(f"! job {job_id} failed \u2014 {error}")
        self.current_job_id = None
        self.cancel_button.setEnabled(False)
        self.statusBar().showMessage(f"failed \u2014 {error}")

    def _run_selected(self) -> None:
        if self.current_job_id:
            self.statusBar().showMessage("a job is already running")
            return
        item = self.tree.currentItem()
        if item is None:
            self.statusBar().showMessage("select a tool first")
            return
        tid = item.data(0, TOOL_ROLE)
        if not tid or tid not in self.tools:
            self.statusBar().showMessage("select a tool first")
            return
        tool = self.tools[tid]
        target = self.target_input.text().strip()
        extra_args = self.extra_input.text().strip()
        if not target:
            self.statusBar().showMessage("enter a target first")
            return
        if extra_args:
            self.output.appendPlainText(
                "blocked: free-form arguments are not part of the typed Engine V2 contract; "
                "use the Engine V2 workflow editor for typed options"
            )
            self.statusBar().showMessage("typed Engine V2 options are required")
            return
        self.output.appendPlainText(f"$ {tool.binary} {target} {extra_args}".rstrip())
        self._run_task = asyncio.create_task(self._propose_tool_workflow(tool.id, target, extra_args))

    async def _propose_tool_workflow(self, tool_id: str, target: str, extra_args: str = "") -> None:
        try:
            from whaxon.core.workflow import WorkflowPlan
            from whaxon.core.workflow_proposals import propose_tool_workflow_plan
            suffix = uuid.uuid4().hex[:16]
            mission_id = f"desktop-mission-{suffix}"
            plan_id = f"desktop-plan-{suffix}"
            await asyncio.to_thread(
                self.core.create_mission, mission_id,
                f"Desktop Engine V2 run: {tool_id} -> {target}",
                metadata={"interface": "qt", "tool_id": tool_id, "target": target},
            )
            proposal = await asyncio.to_thread(
                propose_tool_workflow_plan, self.core,
                mission_id=mission_id, plan_id=plan_id,
                tool_id=tool_id, target=target,
            )
            if proposal.get("status") != "proposed":
                raise RuntimeError(proposal.get("reason", "V2 plan proposal was blocked"))
            await asyncio.to_thread(
                self.core.save_workflow_plan, plan_id,
                WorkflowPlan.from_dict(proposal["plan"]),
            )
            approval_id = f"qt-approval-{uuid.uuid4().hex}"
            await asyncio.to_thread(
                self.core.grant_workflow_approval, plan_id, "task-1", approval_id,
                "desktop-operator", expires_at=time.time() + 3600,
            )
            queued = await asyncio.to_thread(
                self.core.enqueue_workflow_run, plan_id,
                principal_id="desktop-operator",
            )
            self.current_run_request_id = queued["id"]
            self.output.appendPlainText(
                f"Engine V2 request {queued['id']} accepted for plan {plan_id}"
            )
            self.statusBar().showMessage("Engine V2 workflow submitted")
            if not queued.get("deduplicated", False):
                await self.core.drain_workflow_run_requests(max_runs=1)
        except Exception as e:
            self.output.appendPlainText(f"error: {e}")
            self.statusBar().showMessage(f"error: {e}")
            return

    def _cancel_job(self) -> None:
        request_id = self.current_run_request_id
        if not request_id:
            self.statusBar().showMessage("nothing to cancel")
            return
        self._cancel_task = asyncio.create_task(self._cancel_job_async(request_id))

    async def _cancel_job_async(self, request_id: str) -> None:
        try:
            result = await asyncio.to_thread(
                self.core.cancel_workflow_run_request, request_id,
            )
            self.output.appendPlainText(
                f"Engine V2 cancellation requested for {request_id}: "
                f"{result.get('tasks_cancelled', 0)} task(s) fenced"
            )
            self.statusBar().showMessage("Engine V2 cancellation requested")
        except Exception as exc:
            self.output.appendPlainText(f"cancellation error: {exc}")
            self.statusBar().showMessage(f"cancellation error: {exc}")
