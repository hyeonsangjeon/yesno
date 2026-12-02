"""Claude Code / coding-agent PreToolUse hook handler (strictly fail-closed)."""

from __future__ import annotations

import difflib
import json
import sys
from pathlib import Path
from typing import Any, TextIO

from yesno.client import GateDecision, request_approval_remote, resolve_connection
from yesno.qr import encode_qr
from yesno.server import YesNoServer
from yesno.store import classify_risk


def extract_hook_action(payload: dict[str, Any]) -> dict[str, str]:
    """Normalize a Claude Code / Codex PreToolUse stdin payload into gate fields."""
    tool_name = str(payload.get("tool_name") or payload.get("tool") or "shell").strip() or "shell"
    cwd = str(payload.get("cwd") or "").strip()
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        tool_input = {}

    command = ""
    summary = str(payload.get("summary") or tool_input.get("description") or "").strip()
    diff = str(payload.get("diff") or "").strip()

    if isinstance(tool_input.get("command"), str) and tool_input["command"].strip():
        command = tool_input["command"].strip()
    elif isinstance(payload.get("command"), str) and payload["command"].strip():
        command = payload["command"].strip()
    elif tool_name.lower() in {"edit", "multiedit"} and isinstance(
        tool_input.get("file_path"), str
    ):
        file_path = tool_input["file_path"]
        command = f"{tool_name} {file_path}"
        old_s = str(tool_input.get("old_string") or "")
        new_s = str(tool_input.get("new_string") or "")
        if old_s or new_s:
            diff_lines = difflib.unified_diff(
                old_s.splitlines(),
                new_s.splitlines(),
                fromfile=f"a/{file_path}",
                tofile=f"b/{file_path}",
                lineterm="",
            )
            diff = "\n".join(diff_lines)
    elif tool_name.lower() == "write" and isinstance(tool_input.get("file_path"), str):
        file_path = tool_input["file_path"]
        command = f"Write {file_path}"
        content = str(tool_input.get("content") or "")
        if content:
            preview_lines = content.splitlines()[:80]
            diff = "\n".join([f"+++ b/{file_path}", *(f"+{line}" for line in preview_lines)])
            if len(content.splitlines()) > 80:
                diff += "\n... (truncated)"
    else:
        command = json.dumps(tool_input or payload, ensure_ascii=False, sort_keys=True)

    return {
        "tool_name": tool_name,
        "command": command,
        "summary": summary,
        "diff": diff,
        "cwd": cwd,
    }


def format_hook_output(decision: GateDecision) -> dict[str, Any]:
    """Build Claude Code PreToolUse-compatible structured JSON stdout payload."""
    perm = "allow" if decision.approved else "deny"
    reason_text = (
        f"Approved via yesno mobile gate ({decision.request_id or 'local'})"
        if decision.approved
        else f"Denied by yesno gate: {decision.reason}"
    )
    return {
        "decision": perm,
        "approved": decision.approved,
        "status": decision.status,
        "reason": decision.reason,
        "request_id": decision.request_id,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": perm,
            "permissionDecisionReason": reason_text,
        },
    }


def _emit_hook_result(
    decision: GateDecision,
    *,
    stdout: TextIO,
    stderr: TextIO,
) -> int:
    stdout.write(json.dumps(format_hook_output(decision), ensure_ascii=False) + "\n")
    stdout.flush()
    if not decision.approved:
        stderr.write(f"[yesno hook] BLOCKED ({decision.status}): {decision.reason}\n")
        stderr.flush()
        return 2
    return 0


def run_hook(
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    url: str | None = None,
    token: str | None = None,
    session_file: str | Path | None = None,
    timeout_s: float = 60.0,
    standalone: bool = False,
    host: str = "127.0.0.1",
    port: int = 0,
    public_url: str | None = None,
    audit_log: str | Path | None = None,
    only_risky: bool = False,
    show_qr: bool = True,
) -> int:
    """Execute one PreToolUse hook cycle. Returns 0 (allow) or 2 (fail-closed deny)."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    err_stream = stderr or sys.stderr

    raw_input = in_stream.read().strip()
    if not raw_input:
        return _emit_hook_result(
            GateDecision(approved=False, status="error", reason="empty_stdin_fail_closed"),
            stdout=out_stream,
            stderr=err_stream,
        )

    try:
        payload = json.loads(raw_input)
    except json.JSONDecodeError:
        return _emit_hook_result(
            GateDecision(approved=False, status="error", reason="invalid_json_stdin_fail_closed"),
            stdout=out_stream,
            stderr=err_stream,
        )

    if not isinstance(payload, dict):
        return _emit_hook_result(
            GateDecision(approved=False, status="error", reason="non_object_stdin_fail_closed"),
            stdout=out_stream,
            stderr=err_stream,
        )

    action = extract_hook_action(payload)
    risk = classify_risk(
        command=action["command"],
        tool_name=action["tool_name"],
        diff=action["diff"],
    )

    if only_risky and risk == "low":
        return _emit_hook_result(
            GateDecision(approved=True, status="approved", reason="low_risk_auto_allowed"),
            stdout=out_stream,
            stderr=err_stream,
        )

    if standalone:
        server = YesNoServer(
            host=host,
            port=port,
            mode="gate",
            token=token,
            default_timeout_s=timeout_s,
            audit_log=audit_log,
            public_url=public_url,
        )
        server.start_background()
        try:
            err_stream.write(f"[yesno] Approval required ({risk.upper()}): {action['command']}\n")
            err_stream.write(f"[yesno] Pair mobile: {server.pairing_url}\n")
            if show_qr:
                err_stream.write(encode_qr(server.pairing_url).render_terminal() + "\n")
            err_stream.flush()

            req = server.approval_store.create_request(
                command=action["command"],
                tool_name=action["tool_name"],
                summary=action["summary"],
                diff=action["diff"],
                cwd=action["cwd"],
                source="claude-hook",
                risk=risk,
                timeout_s=timeout_s,
            )
            resolved = server.approval_store.wait_for_decision(req.request_id)
            if resolved is None:
                decision = GateDecision(
                    approved=False,
                    status="error",
                    reason="request_lost_fail_closed",
                    request_id=req.request_id,
                )
            else:
                decision = GateDecision(
                    approved=resolved.is_approved,
                    status=resolved.status,
                    reason=resolved.decision_reason,
                    request_id=resolved.request_id,
                    latency_ms=resolved.latency_ms,
                )
        finally:
            server.stop()
        return _emit_hook_result(decision, stdout=out_stream, stderr=err_stream)

    resolved_url, resolved_token = resolve_connection(
        url=url,
        token=token,
        session_file=session_file,
    )
    if not resolved_url or not resolved_token:
        return _emit_hook_result(
            GateDecision(
                approved=False,
                status="error",
                reason=(
                    "gate_not_configured_fail_closed "
                    "(start `yesno serve` or set YESNO_URL/YESNO_TOKEN)"
                ),
            ),
            stdout=out_stream,
            stderr=err_stream,
        )

    decision = request_approval_remote(
        base_url=resolved_url,
        token=resolved_token,
        command=action["command"],
        tool_name=action["tool_name"],
        summary=action["summary"],
        diff=action["diff"],
        cwd=action["cwd"],
        source="claude-hook",
        risk=risk,
        timeout_s=timeout_s,
    )
    return _emit_hook_result(decision, stdout=out_stream, stderr=err_stream)
