"""Tests for AWS Bedrock LLM backend (A064)."""
from __future__ import annotations

import io
import json
import urllib.error

import pytest

from whaxon.ai.providers.backends import BACKENDS, BackendError, BedrockBackend


def test_bedrock_registered_and_availability() -> None:
    assert BACKENDS["bedrock"] is BedrockBackend
    backend = BedrockBackend(model="anthropic.claude-3-5-sonnet-20241022-v2:0", api_key="")
    ok, reason = backend.available()
    assert ok is False
    assert "AWS_BEARER_TOKEN_BEDROCK" in reason


def test_bedrock_chat_parses_converse_response(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return json.dumps({
                "output": {
                    "message": {
                        "role": "assistant",
                        "content": [{"text": '{"kind":"stop","rationale":"done"}'}],
                    }
                }
            }).encode("utf-8")

    def _fake_urlopen(req, *, timeout=60.0, authorization_context=None):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return _Resp()

    monkeypatch.setattr(
        "whaxon.ai.providers.backends.bedrock.provider_urlopen",
        _fake_urlopen,
    )

    backend = BedrockBackend(
        model="anthropic.claude-3-5-sonnet-20241022-v2:0",
        api_key="bedrock-tok",
        region="eu-central-1",
    )
    reply = backend.chat(
        [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hello"},
        ]
    )
    assert reply == '{"kind":"stop","rationale":"done"}'
    assert "bedrock-runtime.eu-central-1.amazonaws.com" in str(captured["url"])
    assert captured["body"]["system"] == [{"text": "sys"}]  # type: ignore[index]


def test_bedrock_http_error_attaches_status_code(monkeypatch) -> None:
    def _raise_429(_req, **_kwargs):
        raise urllib.error.HTTPError(
            url="https://bedrock-runtime.us-east-1.amazonaws.com/model/x/converse",
            code=429,
            msg="Too Many Requests",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b""),
        )

    monkeypatch.setattr(
        "whaxon.ai.providers.backends.bedrock.provider_urlopen",
        _raise_429,
    )
    backend = BedrockBackend(model="m", api_key="tok")
    with pytest.raises(BackendError) as exc_info:
        backend.chat([{"role": "user", "content": "hi"}])
    assert getattr(exc_info.value, "status_code", None) == 429
