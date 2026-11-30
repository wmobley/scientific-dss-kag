"""Server configuration; .env is local, ignored, and never served to browsers.

LLM policy: every runtime LLM/embedding call uses the OpenAI-compatible protocol against one
configured endpoint whose host is allowlisted (the API key is sent there) or a loopback gateway.
"""
from dataclasses import dataclass, field
import os
import re
from urllib.parse import urlsplit
from dotenv import load_dotenv

# Defaults are the TACC Tejas endpoint (OpenAI-compatible protocol). api.openai.com stays allowlisted for anyone who sets it.
DEFAULT_BASE_URL = "https://ai.tejas.tacc.utexas.edu/v1"
DEFAULT_RESPONSE_MODEL = "gpt-oss-120b"
DEFAULT_EMBEDDING_MODEL = "E5-Mistral-7B-Instruct"
ALLOWED_LLM_HOSTS = frozenset({"api.openai.com", "ai.tejas.tacc.utexas.edu"})
# The user-run FlexServ endpoint on Vista: context inference and CLI answer generation (inference.py, answers.py). https only.
ALLOWED_INFER_HOSTS = frozenset({"vista.tacc.utexas.edu"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# A model identifier, optionally with one Hugging Face organization segment (Qwen/Qwen3-32B). Segments cannot start with "." or "-".
MODEL_PATTERN = r"[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,99}(?:/[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,99})?"
# DYNAMO/MINT catalog API hosts (read-only GETs). The production host is not documented; add it when verified.
ALLOWED_CATALOG_HOSTS = frozenset({"mintdevapi.pods.portals.tapis.io"})
# Tapis tenant hosts the job-output reader (tapis_jobs.py, GET only) may send a JWT to. The user's FlexServ job runs in the
# `public` tenant (2026-11-16); the service and its jobs use `portals` (2026-11-30). An explicit allowlist, never a suffix
# match: lookalike hosts must fail.
ALLOWED_TAPIS_HOSTS = frozenset({"public.tapis.io", "portals.tapis.io"})


def catalog_url_from_env():
    """DSS_CATALOG_URL, https only, host allowlisted. There is deliberately no default."""
    load_dotenv(dotenv_path=".env", override=False)
    raw = os.environ.get("DSS_CATALOG_URL", "").strip()
    if not raw:
        raise ValueError("Set DSS_CATALOG_URL to the catalog API base (for example the dev catalog /v2.0.0 URL)")
    try:
        parts = urlsplit(raw)
        host = parts.hostname
    except ValueError:
        raise ValueError("Invalid catalog URL") from None
    if parts.scheme != "https" or host not in ALLOWED_CATALOG_HOSTS or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("Catalog URL must be https, without credentials, on an allowlisted catalog host")
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def normalize_base_url(value, *, allow_loopback=True):
    """Return a canonical endpoint URL or raise ValueError. Never echoes the input."""
    try:
        parts = urlsplit(value.strip())
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise ValueError("Invalid LLM endpoint URL") from None
    if parts.username or parts.password or parts.query or parts.fragment or not host:
        raise ValueError("Invalid LLM endpoint URL")
    if parts.scheme == "https" and host in ALLOWED_LLM_HOSTS:
        pass
    elif allow_loopback and parts.scheme == "http" and host in LOOPBACK_HOSTS:
        pass
    else:
        raise ValueError("LLM endpoint host is not allowlisted")
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/') or '/v1'}"


def _validate_key(api_key):
    if len(api_key) > 1000 or any(c.isspace() for c in api_key):
        raise ValueError("Invalid API key configuration")


def _int_env(name, default, low, high):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


@dataclass(frozen=True)
class OpenAISettings:
    enabled: bool = False
    api_key: str = field(default="", repr=False)
    response_model: str = DEFAULT_RESPONSE_MODEL
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    base_url: str = DEFAULT_BASE_URL
    response_api: str = "chat"  # "chat" (portable) or "responses"

    def __post_init__(self):
        if self.response_api not in ("chat", "responses"):
            raise ValueError("Invalid response API selection")
        for model in (self.response_model, self.embedding_model):
            if not re.fullmatch(MODEL_PATTERN, model):
                raise ValueError("Invalid server model identifier")
        _validate_key(self.api_key)
        normalize_base_url(self.base_url)

    @property
    def endpoint(self):
        return normalize_base_url(self.base_url)

    @classmethod
    def from_env(cls):
        # Does not evaluate shell expressions and never overrides process env.
        load_dotenv(dotenv_path=".env", override=False)
        gateway = os.environ.get("DSS_GATEWAY_URL", "").strip()
        if gateway:  # route through the shared rate-limiting gateway; it holds the real key
            base_url = gateway
            api_key = os.environ.get("DSS_GATEWAY_TOKEN", "").strip()
        else:
            base_url = os.environ.get("OPENAI_BASE_URL", "").strip() or DEFAULT_BASE_URL
            api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        # A configured key switches model features on; DSS_OPENAI_ENABLED=false is the opt-out. Calls still need an explicit click.
        flag = os.environ.get("DSS_OPENAI_ENABLED", "").strip().lower()
        return cls(enabled=bool(api_key) if flag == "" else flag == "true",
                   api_key=api_key, base_url=base_url,
                   response_api=os.environ.get("OPENAI_RESPONSE_API", "chat"),
                   response_model=os.environ.get("OPENAI_RESPONSE_MODEL", "").strip() or DEFAULT_RESPONSE_MODEL,
                   embedding_model=os.environ.get("OPENAI_EMBEDDING_MODEL", "").strip() or DEFAULT_EMBEDDING_MODEL)


def normalize_inference_url(value):
    """Canonical https URL on an allowlisted inference host, or ValueError. Never echoes the input."""
    try:
        parts = urlsplit(value.strip())
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise ValueError("Invalid inference endpoint URL") from None
    if parts.scheme != "https" or host not in ALLOWED_INFER_HOSTS or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("Inference endpoint must be https on an allowlisted host")
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/') or '/v1'}"


@dataclass(frozen=True)
class InferenceSettings:
    """DSS_INFER_BASE_URL, DSS_INFER_MODEL, DSS_INFER_API_KEY. All empty by default: the vista backend is then unavailable.
    FlexServ's port changes with each job and /v1/models lists nothing, so the URL and model name are always configured."""
    base_url: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    embedding_model: str = ""  # DSS_INFER_EMBEDDING_MODEL: optional; enables the `vista` retrieval backend (2026-11-17)
    rerank_model: str = ""     # DSS_INFER_RERANK_MODEL: optional; a cross-encoder the job serves, for the `xrerank` strategy (2026-11-18)

    def __post_init__(self):
        if self.base_url:
            normalize_inference_url(self.base_url)
            if not re.fullmatch(MODEL_PATTERN, self.model):
                raise ValueError("DSS_INFER_MODEL must be set to a valid model identifier")
            if not self.api_key:
                raise ValueError("DSS_INFER_API_KEY must be set with DSS_INFER_BASE_URL")
        if self.embedding_model and not re.fullmatch(MODEL_PATTERN, self.embedding_model):
            raise ValueError("DSS_INFER_EMBEDDING_MODEL must be a valid model identifier")
        if self.rerank_model and not re.fullmatch(MODEL_PATTERN, self.rerank_model):
            raise ValueError("DSS_INFER_RERANK_MODEL must be a valid model identifier")
        _validate_key(self.api_key)

    @property
    def configured(self):
        return bool(self.base_url and self.model and self.api_key)

    @property
    def embeddings_configured(self):
        return self.configured and bool(self.embedding_model)

    @property
    def endpoint(self):
        return normalize_inference_url(self.base_url)

    @classmethod
    def from_env(cls):
        load_dotenv(dotenv_path=".env", override=False)
        return cls(base_url=os.environ.get("DSS_INFER_BASE_URL", "").strip(), model=os.environ.get("DSS_INFER_MODEL", "").strip(),
                   api_key=(os.environ.get("DSS_INFER_API_KEY") or os.environ.get("FLEX_SERVE_TOKEN") or os.environ.get("flex_serve_token") or "").strip(),
                   embedding_model=os.environ.get("DSS_INFER_EMBEDDING_MODEL", "").strip(), rerank_model=os.environ.get("DSS_INFER_RERANK_MODEL", "").strip())


@dataclass(frozen=True)
class GatewaySettings:
    """Settings for the localhost LLM gateway that owns the upstream key and the shared limits."""
    upstream_base_url: str
    upstream_api_key: str = field(repr=False)
    token: str = field(repr=False)
    rate_per_minute: int = 40
    max_calls: int | None = None
    window_seconds: float = 60.0
    max_wait_seconds: float = 120.0
    max_concurrency: int = 4

    def __post_init__(self):
        normalize_base_url(self.upstream_base_url, allow_loopback=False)  # upstream must be a real endpoint
        _validate_key(self.upstream_api_key)
        if not self.upstream_api_key:
            raise ValueError("Gateway requires an upstream API key")
        if len(self.token) < 16 or any(c.isspace() for c in self.token):
            raise ValueError("Gateway requires DSS_GATEWAY_TOKEN of at least 16 characters")
        if not 1 <= self.rate_per_minute <= 100:
            raise ValueError("rate_per_minute must be between 1 and 100")
        if self.max_calls is not None and self.max_calls < 1:
            raise ValueError("max_calls must be positive")
        if self.window_seconds <= 0 or self.max_wait_seconds <= 0 or self.max_concurrency < 1:
            raise ValueError("Invalid gateway limits")

    @property
    def upstream(self):
        return normalize_base_url(self.upstream_base_url, allow_loopback=False)

    @classmethod
    def from_env(cls):
        load_dotenv(dotenv_path=".env", override=False)
        max_calls = _int_env("DSS_LLM_MAX_CALLS", 0, 0, 100000)
        return cls(upstream_base_url=os.environ.get("OPENAI_BASE_URL", "").strip() or DEFAULT_BASE_URL,
                   upstream_api_key=os.environ.get("OPENAI_API_KEY", "").strip(),
                   token=os.environ.get("DSS_GATEWAY_TOKEN", "").strip(),
                   rate_per_minute=_int_env("DSS_LLM_RATE_PER_MINUTE", 40, 1, 100),
                   max_calls=max_calls or None)


def normalize_tapis_url(value):
    """Canonical https origin of an allowlisted Tapis tenant, or ValueError. Host from urlsplit().hostname only; port absent
    or 443; no userinfo, path, query or fragment; no IP literals. Never echoes the input."""
    try:
        parts = urlsplit(value.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        raise ValueError("Invalid Tapis URL") from None
    if (parts.scheme != "https" or not host or host not in ALLOWED_TAPIS_HOSTS or parts.username or parts.password or parts.query
            or parts.fragment or (parts.path not in ("", "/")) or port not in (None, 443) or re.fullmatch(r"[0-9.:\[\]]+", host)):
        raise ValueError("Tapis URL must be https on an allowlisted tenant host with no path, port, credentials or query")
    return f"https://{host}"


@dataclass(frozen=True)
class TapisSettings:
    """DSS_TAPIS_BASE_URL and DSS_TAPIS_TOKEN (a short-lived JWT, environment only). Empty by default: vista-discover is then unavailable."""
    base_url: str = ""
    token: str = field(default="", repr=False)

    def __post_init__(self):
        if self.base_url:
            normalize_tapis_url(self.base_url)
            if not self.token:
                raise ValueError("DSS_TAPIS_TOKEN must be set with DSS_TAPIS_BASE_URL")
        if len(self.token) > 8192 or any(c.isspace() for c in self.token):
            raise ValueError("Invalid Tapis token configuration")

    @property
    def configured(self):
        return bool(self.base_url and self.token)

    @property
    def origin(self):
        return normalize_tapis_url(self.base_url)

    @classmethod
    def from_env(cls):
        load_dotenv(dotenv_path=".env", override=False)
        return cls(base_url=os.environ.get("DSS_TAPIS_BASE_URL", "").strip(), token=os.environ.get("DSS_TAPIS_TOKEN", "").strip())
