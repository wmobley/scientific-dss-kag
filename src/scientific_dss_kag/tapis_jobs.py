"""Read-only Tapis Jobs reader: find a running FlexServ job's port and model so DSS_INFER_* can be set without copying them
from the job log by hand.

Audited like the other network modules (policy.py). GET only (a test asserts no other verb appears here); https on an
allowlisted tenant host (settings.ALLOWED_TAPIS_HOSTS); no redirects (httpx would forward X-Tapis-Token); the JWT comes from
the environment and never appears in output or errors. The job log is untrusted text: it is size-capped, decoded with
replacement, searched only with an anchored pattern for the Vista endpoint, and printed only as a redacted, control-stripped
tail when the pattern is not found.
"""
import json
import re
import httpx
from pathlib import Path
from .settings import MODEL_PATTERN, TapisSettings

MAX_BYTES = 1024 * 1024
TIMEOUT = 30
LOG_NAME = "tapisjob.out"
ACCESS_INFO = "flexserv_access_info.txt"  # FlexServ writes the job's address and its per-job Bearer token here
ACCESS_TOKEN = re.compile(r"(?i)token:?\s*([A-Za-z0-9]{32,128})")
ENV_KEYS = ("DSS_INFER_BASE_URL", "DSS_INFER_MODEL", "DSS_INFER_API_KEY")
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?:-\d{3})?")
OUTPUT_NAME = re.compile(r"[A-Za-z0-9._-]{1,200}")
SYSTEM_ID = re.compile(r"[A-Za-z0-9._-]{1,80}")
SAFE_DIR = re.compile(r"/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+")  # absolute, no empty or dot-dot segments
# The port is taken only from a line that names the Vista endpoint; never from an arbitrary URL in the log.
ENDPOINT = re.compile(r"https://vista\.tacc\.utexas\.edu:(\d{2,5})(?:/v1)?\b")
VISTA_HOST = "vista.tacc.utexas.edu"
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
# A secret-like word and whatever follows it on the line ("Authorization: Bearer abc" goes entirely).
_SECRET = re.compile(r"(?i)(token|bearer|authorization|api[_-]?key|secret)\S*(?:[ \t:=]+\S+)*")


class TapisError(RuntimeError):
    """A failed Tapis read. The message never contains response bodies or the token."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def check_uuid(value):
    if not isinstance(value, str) or not UUID.fullmatch(value):
        raise ValueError("job must be a Tapis job UUID")
    return value


def model_from_app_args(app_args):
    """The --model-name value from a job's parameterSet.appArgs, validated against MODEL_PATTERN, or None."""
    tokens = []
    for item in app_args or []:
        value = item.get("arg") if isinstance(item, dict) else item
        if isinstance(value, str):
            tokens.extend(value.split())
    for i, token in enumerate(tokens):
        if token == "--model-name" and i + 1 < len(tokens) and re.fullmatch(MODEL_PATTERN, tokens[i + 1]):
            return tokens[i + 1]
        if token.startswith("--model-name=") and re.fullmatch(MODEL_PATTERN, token.split("=", 1)[1]):
            return token.split("=", 1)[1]
    return None


def port_from_log(text):
    """The port of the first Vista endpoint line in the log, 1024..65535, or None."""
    for match in ENDPOINT.finditer(text):
        port = int(match.group(1))
        if 1024 <= port <= 65535:
            return port
    return None


def redacted_tail(text, lines=40):
    """The last lines of an untrusted log with ANSI and control sequences stripped and token-like words redacted."""
    cleaned = _CONTROL.sub("", _ANSI.sub("", text))
    tail = cleaned.splitlines()[-lines:]
    return [_SECRET.sub("[redacted]", line)[:300] for line in tail]


class TapisJobs:
    def __init__(self, settings: TapisSettings, transport=None):
        if not settings.configured:
            raise ValueError("Tapis is not configured (DSS_TAPIS_BASE_URL and DSS_TAPIS_TOKEN)")
        self.settings = settings
        self.calls = 0
        self._client = httpx.Client(base_url=settings.origin, timeout=TIMEOUT, follow_redirects=False, trust_env=False,
                                    transport=transport, headers={"X-Tapis-Token": settings.token, "Accept": "application/json"})

    def _get(self, path, as_json=True):
        self.calls += 1
        try:
            with self._client.stream("GET", path) as response:
                if response.status_code in (401, 403):
                    raise TapisError("unauthorized", "Tapis rejected the token (expired or wrong tenant).")
                if response.status_code == 404:
                    raise TapisError("not_found", "Tapis has no such job or output file.")
                if not 200 <= response.status_code < 300:
                    raise TapisError("http_error", f"Tapis returned HTTP {response.status_code}.")
                parts, size = [], 0
                for part in response.iter_bytes():
                    size += len(part)
                    if size > MAX_BYTES:
                        raise TapisError("too_large", "The Tapis response exceeded the size limit.")
                    parts.append(part)
            raw = b"".join(parts)
            return json.loads(raw) if as_json else raw.decode("utf-8", errors="replace")
        except TapisError:
            raise
        except (httpx.HTTPError, ValueError, TypeError):
            raise TapisError("request_failed", "The Tapis request failed or returned an unreadable reply.") from None

    def job(self, uuid):
        """Status, app and the configured model of one job."""
        data = self._get(f"/v3/jobs/{check_uuid(uuid)}")
        result = data.get("result") if isinstance(data, dict) else None
        if not isinstance(result, dict):
            raise TapisError("unreadable", "The job record was not readable.")
        parameters = result.get("parameterSet")
        if isinstance(parameters, str):
            try:
                parameters = json.loads(parameters)
            except ValueError:
                parameters = {}
        status = result.get("status")
        system, out_dir = result.get("execSystemId"), result.get("execSystemOutputDir")
        return {"uuid": uuid, "status": status if isinstance(status, str) else None,
                "app": result.get("appId") if isinstance(result.get("appId"), str) else None,
                "model": model_from_app_args((parameters or {}).get("appArgs") if isinstance(parameters, dict) else None),
                "exec_system": system if isinstance(system, str) and SYSTEM_ID.fullmatch(system) else None,
                "output_dir": out_dir if isinstance(out_dir, str) and SAFE_DIR.fullmatch(out_dir) and ".." not in out_dir else None}

    def list_jobs(self, limit=20):
        """The caller's most recent jobs: uuid, name, app, status, created. Read-only."""
        data = self._get(f"/v3/jobs/list?limit={int(limit)}&orderBy=created(desc)&select=uuid,name,appId,appVersion,status,created,execSystemId")
        items = data.get("result") if isinstance(data, dict) else None
        jobs = []
        for item in items or []:
            if not isinstance(item, dict) or not isinstance(item.get("uuid"), str) or not UUID.fullmatch(item["uuid"]):
                continue
            jobs.append({key: (item.get(key) if isinstance(item.get(key), str) else None) for key in ("uuid", "name", "appId", "appVersion", "status", "created", "execSystemId")})
        return jobs

    def output_names(self, uuid):
        data = self._get(f"/v3/jobs/{check_uuid(uuid)}/output/list/")
        items = data.get("result") if isinstance(data, dict) else None
        names = []
        for item in items or []:
            name = item.get("name") if isinstance(item, dict) else None
            if isinstance(name, str) and OUTPUT_NAME.fullmatch(name):
                names.append(name)
        return names

    def output_text(self, uuid, name=LOG_NAME):
        if not OUTPUT_NAME.fullmatch(name or ""):
            raise ValueError("output name must be a plain file name")
        return self._get(f"/v3/jobs/{check_uuid(uuid)}/output/download/{name}", as_json=False)

    def running_output_names(self, system, out_dir):
        """Files in a running job's output directory, through the Files API (the Jobs output routes work only after termination)."""
        data = self._get(f"/v3/files/ops/{system}{out_dir}")
        items = data.get("result") if isinstance(data, dict) else None
        return [i["name"] for i in items or [] if isinstance(i, dict) and isinstance(i.get("name"), str) and OUTPUT_NAME.fullmatch(i["name"])]

    def running_output_text(self, system, out_dir, name=LOG_NAME):
        if not OUTPUT_NAME.fullmatch(name or ""):
            raise ValueError("output name must be a plain file name")
        return self._get(f"/v3/files/content/{system}{out_dir}/{name}", as_json=False)

    def access_token(self, uuid, info=None):
        """The job's own FlexServ Bearer token from flexserv_access_info.txt, or None. Only called when the user asks
        (vista-discover --write-env); the value is written to a 0600 file and never printed."""
        info = info or self.job(uuid)
        if info["status"] == "RUNNING" and info["exec_system"] and info["output_dir"]:
            if ACCESS_INFO not in self.running_output_names(info["exec_system"], info["output_dir"]):
                return None
            text = self.running_output_text(info["exec_system"], info["output_dir"], ACCESS_INFO)
        else:
            if ACCESS_INFO not in self.output_names(uuid):
                return None
            text = self.output_text(uuid, ACCESS_INFO)
        match = ACCESS_TOKEN.search(text)
        return match.group(1) if match else None

    def discover(self, uuid, log_name=LOG_NAME):
        """Everything vista-discover prints: job status, model, and the Vista port found in the log (or a redacted tail).
        A running job's log is read from its exec system through the Files API; a finished job's through the Jobs output routes."""
        info = self.job(uuid)
        out = {**info, "port": None, "base_url": None, "log": log_name, "log_tail": None}
        if info["status"] not in ("RUNNING", "FINISHED"):
            return out
        if info["status"] == "RUNNING":
            if not (info["exec_system"] and info["output_dir"]):
                out["log"], out["log_tail"] = None, ["the job record has no usable exec system or output directory"]
                return out
            names = self.running_output_names(info["exec_system"], info["output_dir"])
            reader = lambda: self.running_output_text(info["exec_system"], info["output_dir"], log_name)  # noqa: E731
        else:
            names = self.output_names(uuid)
            reader = lambda: self.output_text(uuid, log_name)  # noqa: E731
        if log_name not in names:
            out["log"] = None
            out["log_tail"] = [f"no {log_name} among the job outputs: {names[:10]}"]
            return out
        text = reader()
        port = port_from_log(text)
        if port is None:
            out["log_tail"] = redacted_tail(text)
        else:
            out["port"], out["base_url"] = port, f"https://{VISTA_HOST}:{port}/v1"
        return out

    def close(self):
        self._client.close()


def write_env(path, values):
    """Write or update only the DSS_INFER_* keys in an env file, atomically, mode 0600, keeping every other line as is.
    Refuses symlinks and files tracked by git. Values must be single tokens (no whitespace, quotes, '#' or newlines)."""
    import os
    import subprocess
    import tempfile
    path = Path(path)
    for key, value in values.items():
        if key not in ENV_KEYS or not isinstance(value, str) or not value or re.search(r"[\s\"'#]", value):
            raise ValueError(f"refusing to write {key}: unexpected key or value")
    if path.is_symlink():
        raise ValueError("refusing to write through a symlink")
    try:
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", str(path)], cwd=str(path.resolve().parent), capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        tracked = False
    if tracked:
        raise ValueError("refusing to write secrets into a file tracked by git")
    existing = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    kept = [line for line in existing if not any(line.startswith(key + "=") for key in values)]
    content = "\n".join(kept + [f"{key}={value}" for key, value in values.items()]) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".env-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    os.chmod(path, 0o600)
    return sorted(values)
