"""AWS Bedrock Runtime backend (A064). HTTP POST to /model/<model>/converse."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from .base import BackendError, LLMBackend, provider_urlopen, validate_provider_endpoint

DEFAULT_REGION = "us-east-1"


class BedrockBackend(LLMBackend):
    name = "bedrock"

    def __init__(
        self,
        model: str,
        host: str | None = None,
        api_key: str | None = None,
        region: str | None = None,
        **options,
    ) -> None:
        super().__init__(model, **options)
        resolved_region = (region or os.environ.get("AWS_REGION") or DEFAULT_REGION).strip()
        default_host = f"https://bedrock-runtime.{resolved_region}.amazonaws.com"
        self.region = resolved_region
        self.host = validate_provider_endpoint(
            host or os.environ.get("WHAXON_BEDROCK_HOST") or default_host
        )
        self.api_key = (
            api_key
            or os.environ.get("AWS_BEARER_TOKEN_BEDROCK")
            or os.environ.get("BEDROCK_API_KEY")
            or ""
        )

    def available(self) -> tuple[bool, str]:
        if not self.api_key:
            return False, "AWS_BEARER_TOKEN_BEDROCK not set"
        return True, ""

    def chat(self, messages, timeout: float = 60.0, authorization_context=None) -> str:
        if not self.api_key:
            raise BackendError("AWS_BEARER_TOKEN_BEDROCK not set")
        system_blocks: list[dict[str, str]] = []
        convo: list[dict[str, object]] = []
        for m in messages:
            role = m.get("role")
            content = str(m.get("content", ""))
            if role == "system":
                if content:
                    system_blocks.append({"text": content})
            elif role in ("user", "assistant"):
                convo.append({"role": role, "content": [{"text": content}]})

        payload: dict[str, object] = {
            "messages": convo,
            "inferenceConfig": {
                "maxTokens": int(self.options.get("max_tokens", 1024)),
                "temperature": float(self.options.get("temperature", 0.1)),
            },
        }
        if system_blocks:
            payload["system"] = system_blocks

        encoded_model = urllib.parse.quote(self.model, safe="")
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.host}/model/{encoded_model}/converse",
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with provider_urlopen(
                req, timeout=timeout, authorization_context=authorization_context
            ) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            err = BackendError(f"bedrock HTTP {e.code}: {e.reason}")
            err.status_code = e.code  # type: ignore[attr-defined]
            raise err from e
        except urllib.error.URLError as e:
            raise BackendError(f"bedrock unreachable: {e.reason}") from e

        try:
            obj = json.loads(body)
        except Exception as e:
            raise BackendError("bedrock returned non-JSON") from e

        output_msg = ((obj.get("output") or {}).get("message") or {})
        parts = output_msg.get("content") or []
        texts = [
            str(p.get("text", ""))
            for p in parts
            if isinstance(p, dict) and p.get("text")
        ]
        if not texts:
            raise BackendError("bedrock response has no text content")
        return "\n".join(texts)
