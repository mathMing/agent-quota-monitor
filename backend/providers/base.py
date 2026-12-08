"""Shared HTTP, redaction, JWT, and base adapter utilities."""

from __future__ import annotations

import base64
import datetime as dt
import gzip
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from backend.models import ProviderSpec, QuotaSnapshot

SECRET_KEY_PATTERN = re.compile(
    r"(token|secret|password|passwd|api_?key|access_?key|authorization|cookie|refresh_token|client_secret)",
    re.IGNORECASE,
)
SECRET_VALUE_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"sk-[A-Za-z0-9\-_]{10,}"),
    re.compile(r"eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+"),
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{12,}"),
]


class HttpError(Exception):
    """Structured HTTP error returned by http_json."""

    def __init__(self, status_code: int, message: str, body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.body = body


def redact_string(text: str) -> str:
    out = text
    for pat in SECRET_VALUE_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out


def redact_secrets(data: Any, depth: int = 0) -> Any:
    """Recursively strip credentials/tokens from dicts, lists, and strings."""
    if depth > 8:
        return "[TRUNCATED]"
    if isinstance(data, dict):
        cleaned: dict[str, Any] = {}
        for k, v in data.items():
            ks = str(k)
            if SECRET_KEY_PATTERN.search(ks):
                cleaned[ks] = "[REDACTED]"
            else:
                cleaned[ks] = redact_secrets(v, depth + 1)
        return cleaned
    if isinstance(data, list):
        return [redact_secrets(item, depth + 1) for item in data[:40]]
    if isinstance(data, str):
        return redact_string(data[:800])
    return data


def decode_jwt_payload(jwt_token: str | None) -> dict[str, Any]:
    """Decode JWT payload without signature verification (read-only metadata inspection)."""
    if not jwt_token or not isinstance(jwt_token, str):
        return {}
    parts = jwt_token.split(".")
    if len(parts) < 2:
        return {}
    payload_b64 = parts[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload_b64 + padding)
        parsed = json.loads(raw.decode("utf-8", errors="replace"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def extract_dot_path(data: Any, path: str | None) -> Any:
    """Extract nested field using dot notation like 'data.balance_infos.0.total_balance'."""
    if not path or data is None:
        return None
    cur = data
    for segment in str(path).split("."):
        seg = segment.strip()
        if not seg:
            continue
        if isinstance(cur, dict):
            if seg in cur:
                cur = cur[seg]
            else:
                return None
        elif isinstance(cur, list):
            try:
                idx = int(seg)
                cur = cur[idx]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur


def safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def epoch_to_iso(ts: Any) -> str | None:
    """Convert Unix seconds or milliseconds or ISO string into UTC ISO-8601 string."""
    if ts is None or ts == "":
        return None
    if isinstance(ts, str):
        s = ts.strip()
        if not s:
            return None
        if s.isdigit():
            ts = int(s)
        else:
            return s
    try:
        num = float(ts)
        if num > 1e12:
            num = num / 1000.0
        return dt.datetime.fromtimestamp(num, tz=dt.timezone.utc).replace(microsecond=0).isoformat()
    except Exception:
        return None


def seconds_to_human(seconds: int | None) -> str:
    if not seconds or seconds <= 0:
        return "未知窗口"
    if seconds <= 21600:
        hrs = round(seconds / 3600)
        return f"{hrs}h 窗口"
    if seconds <= 90000:
        return "24h 日窗口"
    if seconds >= 500000 and seconds <= 700000:
        return "7d 周额度"
    days = round(seconds / 86400)
    return f"{days}d 窗口"


def resolve_credential_json(
    credentials: dict[str, Any],
    default_file_path: str | None = None,
) -> tuple[dict[str, Any], str | None]:
    """
    Resolve JSON credentials from either:
    - auth_file_path (always re-read fresh from disk so CLI token refreshes apply)
    - auth_json (pasted JSON string)
    - env_var (if referencing an env variable containing JSON or token)
    Returns (parsed_dict, error_message_if_any).
    """
    file_path = str(credentials.get("auth_file_path") or "").strip()
    if not file_path and default_file_path:
        file_path = default_file_path

    raw_json = str(credentials.get("auth_json") or "").strip()
    if raw_json and not credentials.get("auth_file_path"):
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                return parsed, None
            return {}, "粘贴的 JSON 必须是一个 JSON 对象"
        except json.JSONDecodeError as exc:
            return {}, f"JSON 解析失败: {exc}"

    if file_path:
        expanded = Path(os.path.expanduser(file_path))
        if not expanded.exists():
            return {}, f"未找到凭证文件: {expanded}"
        try:
            content = expanded.read_text(encoding="utf-8")
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                return parsed, None
            return {}, f"凭证文件格式错误（非 JSON 对象）: {expanded}"
        except Exception as exc:
            return {}, f"读取凭证文件失败 ({expanded}): {exc}"

    return {}, None


def resolve_secret_value(credentials: dict[str, Any], key_name: str = "api_key") -> str:
    """Resolve an API key / token from direct input or environment variable reference."""
    direct = str(credentials.get(key_name) or credentials.get("access_token") or "").strip()
    if direct:
        return direct
    env_var = str(credentials.get("env_var") or "").strip()
    if env_var:
        return os.environ.get(env_var, "").strip()
    return ""


def http_json(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | str | None = None,
    timeout: int = 15,
) -> tuple[int, Any]:
    """Perform an HTTP(S) request using Python stdlib and return (status_code, parsed_json_or_text)."""
    req_headers = {
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "User-Agent": "AgentQuotaMonitor/1.0",
    }
    if headers:
        req_headers.update(headers)

    data_bytes: bytes | None = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data_bytes = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            data_bytes = body.encode("utf-8")

    req = urllib.request.Request(url, data=data_bytes, headers=req_headers, method=method.upper())
    ctx = ssl.create_default_context()

    def _decode_response(resp_bytes: bytes, content_encoding: str | None) -> Any:
        raw = resp_bytes
        if content_encoding and "gzip" in content_encoding.lower():
            try:
                raw = gzip.decompress(resp_bytes)
            except Exception:
                pass
        text = raw.decode("utf-8", errors="replace")
        try:
            return json.loads(text)
        except Exception:
            return text

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw_bytes = resp.read()
            parsed = _decode_response(raw_bytes, resp.headers.get("Content-Encoding"))
            return resp.status, parsed
    except urllib.error.HTTPError as err:
        raw_bytes = err.read() if err.fp else b""
        parsed = _decode_response(raw_bytes, err.headers.get("Content-Encoding") if err.headers else None)
        body_str = json.dumps(parsed, ensure_ascii=False) if isinstance(parsed, (dict, list)) else str(parsed)
        raise HttpError(err.code, f"HTTP {err.code}", redact_string(body_str[:400])) from err
    except urllib.error.URLError as err:
        raise HttpError(0, f"网络错误: {err.reason}", "") from err
    except TimeoutError as err:
        raise HttpError(0, f"请求超时 ({timeout}s)", "") from err


class BaseProvider(ABC):
    """Base class for all agent/platform quota adapters."""

    spec: ProviderSpec

    @abstractmethod
    def fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
    ) -> QuotaSnapshot:
        """Fetch current quota / balance snapshot for one account."""

    def safe_fetch(
        self,
        account: dict[str, Any],
        credentials: dict[str, Any],
        config: dict[str, Any],
        settings: dict[str, Any] | None = None,
    ) -> QuotaSnapshot:
        started = time.perf_counter()
        try:
            snap = self.fetch(account, credentials, config)
        except HttpError as err:
            snap = QuotaSnapshot(
                status="rate_limited" if err.status_code == 429 else "error",
                error_message=redact_string(f"{err.message}: {err.body}" if err.body else err.message),
                error_hint=self._default_http_hint(err.status_code),
            )
        except Exception as exc:
            snap = QuotaSnapshot(
                status="error",
                error_message=redact_string(str(exc)),
            )

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        snap.latency_ms = elapsed_ms
        snap.fetched_at = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
        if snap.error_message:
            snap.error_message = redact_string(snap.error_message)
        if snap.raw_redacted:
            snap.raw_redacted = redact_secrets(snap.raw_redacted)

        # Normalize status based on thresholds if currently healthy/unknown
        if snap.status in ("healthy", "unknown"):
            snap.status = self._compute_status(snap, account, settings or {})
        return snap

    def _default_http_hint(self, status_code: int) -> str | None:
        if status_code in (401, 403):
            return "鉴权失败 (401/403)，请检查 Token / API Key 是否失效或重新登录对应 CLI。"
        if status_code == 429:
            return "触发平台限流 (429)，建议适当调高该账号的轮询间隔。"
        if status_code >= 500:
            return "上游平台服务暂时异常 (5xx)，稍后会自动重试。"
        return None

    def _compute_status(
        self,
        snap: QuotaSnapshot,
        account: dict[str, Any],
        settings: dict[str, Any],
    ) -> str:
        warn_pct = float(account.get("warning_threshold") or settings.get("warning_used_percent", 75))
        crit_pct = float(settings.get("critical_used_percent", 90))

        if snap.windows:
            max_used = max((w.used_percent for w in snap.windows if not w.is_secondary), default=0.0)
            if not any(not w.is_secondary for w in snap.windows):
                max_used = max(w.used_percent for w in snap.windows)
            if max_used >= 100.0:
                return "rate_limited"
            if max_used >= crit_pct or max_used >= warn_pct:
                return "warning"
            return "healthy"

        if snap.balances:
            for b in snap.balances:
                if not b.is_available or b.total_balance <= 0:
                    return "exhausted"
                low_threshold = (
                    float(settings.get("low_balance_cny", 10.0))
                    if b.currency.upper() == "CNY"
                    else float(settings.get("low_balance_usd", 2.0))
                )
                if b.total_balance <= low_threshold:
                    return "warning"
            return "healthy"

        return "healthy" if not snap.error_message else "error"
