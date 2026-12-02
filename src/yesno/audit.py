"""Structured append-only JSONL audit logging for yesno."""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_AUDIT_LOG = ".yesno/audit.jsonl"

_SENSITIVE_KEYS = frozenset({"token", "session_token", "admin_token", "nonce", "authorization"})


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with millisecond precision."""
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def token_fingerprint(token: str) -> str:
    """Return a non-reversible short SHA-256 fingerprint for safe logging."""
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"sha256:{digest[:12]}"


def _sanitize_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """Strip or redact any accidentally passed secret keys before persistence."""
    cleaned: dict[str, Any] = {}
    for key, value in fields.items():
        if key.lower() in _SENSITIVE_KEYS:
            cleaned[key] = "<redacted>"
        elif isinstance(value, dict):
            cleaned[key] = _sanitize_fields(value)
        else:
            cleaned[key] = value
    return cleaned


class AuditLogger:
    """Thread-safe append-only JSONL audit logger."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path: Path | None = Path(path) if path else None
        self._lock = threading.Lock()
        self._recent: list[dict[str, Any]] = []
        self._max_recent = 200

    def log(self, event: str, **fields: Any) -> dict[str, Any]:
        """Append one structured event to the audit log and return the record."""
        record: dict[str, Any] = {
            "ts": utc_now_iso(),
            "event": event,
            **_sanitize_fields(fields),
        }
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._recent.append(record)
            if len(self._recent) > self._max_recent:
                self._recent = self._recent[-self._max_recent :]
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
                    handle.flush()
        return record

    def read_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        """Read up to `limit` most recent audit entries (newest last)."""
        if limit <= 0:
            return []
        with self._lock:
            if self.path is None or not self.path.exists():
                return list(self._recent[-limit:])
            lines = self.path.read_text(encoding="utf-8").splitlines()
        entries: list[dict[str, Any]] = []
        for raw in lines[-limit:]:
            raw = raw.strip()
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                entries.append(parsed)
        return entries
