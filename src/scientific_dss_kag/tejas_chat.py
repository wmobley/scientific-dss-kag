"""Chat completions on Tejas for the service: answers, the extended search's paper judging and follow-ups.

Unlike OpenAIProvider (a 60-attempt per-process budget, sized for the local testbed), the service runs for days and is
limited by per-user and per-project daily caps (service_api.Limits) and by the gateway's shared rate limit. Same host
allowlist and settings as OpenAISettings (OPENAI_BASE_URL or DSS_GATEWAY_URL); the answer model is DSS_ANSWER_MODEL
(default Qwen3-32B, Tejas's name for the model the experiments used). Never logs or returns request text, replies or keys.
"""
import json
import os
import re

import httpx

from .inference import ChatReply
from .settings import MODEL_PATTERN, OpenAISettings

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
DEFAULT_ANSWER_MODEL = "Qwen3-32B"  # the name Tejas serves it under (checked 2026-11-22)


class TejasError(RuntimeError):
    """A failed chat call. The message never contains the request, reply or key."""


class TejasChat:
    def __init__(self, settings: OpenAISettings, model=DEFAULT_ANSWER_MODEL, transport=None):
        if not settings.api_key:
            raise ValueError("Tejas is not configured (OPENAI_API_KEY or DSS_GATEWAY_TOKEN)")
        if not re.fullmatch(MODEL_PATTERN, model):
            raise ValueError("invalid answer model identifier")
        self.model = model
        timeout = 300 if settings.endpoint.startswith("http://") else 120  # the loopback gateway may queue for the shared limit
        self._client = httpx.Client(base_url=settings.endpoint + "/", timeout=timeout, follow_redirects=False, trust_env=False,
                                    transport=transport, headers={"Authorization": f"Bearer {settings.api_key}"})

    def __call__(self, messages, max_tokens=1500, timeout=None):
        body = {"model": self.model, "max_tokens": int(max_tokens), "messages": messages}
        try:
            with self._client.stream("POST", "chat/completions", json=body, timeout=timeout or httpx.USE_CLIENT_DEFAULT) as response:
                if response.status_code != 200:
                    raise TejasError("rate_limited" if response.status_code == 429 else "http_error")
                parts, size = [], 0
                for part in response.iter_bytes():
                    size += len(part)
                    if size > MAX_RESPONSE_BYTES:
                        raise TejasError("response_too_large")
                    parts.append(part)
            data = json.loads(b"".join(parts))
            choice = data["choices"][0]
            content = choice["message"].get("content")
            if not isinstance(content, str):
                raise TejasError("no_content")
            return ChatReply(content=content, finish_reason=choice.get("finish_reason"), model=data.get("model"), usage=data.get("usage") or {})
        except TejasError:
            raise
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise TejasError("request_failed") from None

    def close(self):
        self._client.close()


def tejas_chat_from_env():
    """(chat callable, model label, transport error class) for service_api.models_from_env."""
    chat = TejasChat(OpenAISettings.from_env(), os.environ.get("DSS_ANSWER_MODEL", "").strip() or DEFAULT_ANSWER_MODEL)
    return chat, chat.model, TejasError
