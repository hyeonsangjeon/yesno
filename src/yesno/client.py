"""Zero-dependency HTTP client for submitting & waiting on yesno gate approvals."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from yesno.server import default_session_file


@dataclass(frozen=True)
class GateDecision:
    """Normalized fail-closed approval outcome returned to hooks, MCP, and CLI."""

    approved: bool
    status: str
    reason: str
    request_id: str | None = None
    latency_ms: int | None = None
    raw: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "approved": self.approved,
            "decision": "approved" if self.approved else "denied",
            "status": self.status,
            "reason": self.reason,
            "request_id": self.request_id,
            "latency_ms": self.latency_ms,
        }


def resolve_connection(
    *,
    url: str | None = None,
    token: str | None = None,
    session_file: str | Path | None = None,
) -> tuple[str | None, str | None]:
    """Resolve gate URL and token from explicit args, env vars, or local session file."""
    resolved_url = (url or os.environ.get("YESNO_URL") or "").strip().rstrip("/") or None
    resolved_token = (token or os.environ.get("YESNO_TOKEN") or "").strip() or None

    if resolved_url and resolved_token:
        return resolved_url, resolved_token

    path = Path(session_file) if session_file else default_session_file()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        if isinstance(data, dict):
            if not resolved_url and isinstance(data.get("url"), str):
                resolved_url = data["url"].strip().rstrip("/") or None
            if not resolved_token and isinstance(data.get("token"), str):
                resolved_token = data["token"].strip() or None

    return resolved_url, resolved_token


def _validate_http_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Unsupported gate URL: {url}")
    return url.rstrip("/")


def _post_json(
    url: str,
    *,
    token: str,
    payload: dict[str, Any],
    socket_timeout_s: float,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=socket_timeout_s) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return int(resp.status), json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        try:
            err_body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            err_body = {"error": str(exc.reason)}
        return int(exc.code), err_body if isinstance(err_body, dict) else {"error": str(exc)}


def request_approval_remote(
    *,
    base_url: str,
    token: str,
    command: str,
    tool_name: str = "shell",
    summary: str = "",
    diff: str = "",
    cwd: str = "",
    source: str = "cli",
    risk: str | None = None,
    timeout_s: float = 60.0,
) -> GateDecision:
    """Submit an approval request to a running yesno gate and wait fail-closed."""
    try:
        clean_base = _validate_http_url(base_url)
    except ValueError as exc:
        return GateDecision(approved=False, status="error", reason=f"invalid_url:{exc}")

    create_payload: dict[str, Any] = {
        "command": command,
        "tool_name": tool_name,
        "summary": summary,
        "diff": diff,
        "cwd": cwd,
        "source": source,
        "timeout_s": timeout_s,
    }
    if risk:
        create_payload["risk"] = risk

    try:
        status_code, created = _post_json(
            f"{clean_base}/api/approvals",
            token=token,
            payload=create_payload,
            socket_timeout_s=min(10.0, max(2.0, timeout_s)),
        )
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        return GateDecision(approved=False, status="error", reason=f"gate_unreachable:{exc}")

    if status_code not in {200, 201}:
        err = created.get("error", f"http_{status_code}")
        return GateDecision(approved=False, status="error", reason=f"gate_rejected:{err}")

    request_id = str(created.get("request_id", ""))
    if not request_id:
        return GateDecision(approved=False, status="error", reason="missing_request_id")

    try:
        wait_status, result = _post_json(
            f"{clean_base}/api/approvals/{request_id}/wait",
            token=token,
            payload={"max_wait_s": timeout_s + 2.0},
            socket_timeout_s=timeout_s + 5.0,
        )
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        return GateDecision(
            approved=False,
            status="timed_out",
            reason=f"wait_error_fail_closed:{exc}",
            request_id=request_id,
        )

    if wait_status != 200:
        err = result.get("error", f"http_{wait_status}")
        return GateDecision(
            approved=False,
            status="error",
            reason=f"wait_failed:{err}",
            request_id=request_id,
        )

    approved = bool(result.get("approved") is True and result.get("status") == "approved")
    return GateDecision(
        approved=approved,
        status=str(result.get("status", "denied")),
        reason=str(result.get("reason", "denied")),
        request_id=request_id,
        latency_ms=result.get("latency_ms") if isinstance(result.get("latency_ms"), int) else None,
        raw=result,
    )
