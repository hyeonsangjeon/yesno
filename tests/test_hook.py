"""Subprocess E2E tests for the Claude Code / agent PreToolUse hook CLI (`yesno hook`)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from yesno.server import YesNoServer


def _decide_next_pending(server: YesNoServer, *, decision: str, reason: str = "") -> None:
    """Poll the running gate server until a pending request appears, then decide it."""
    auth = {"Authorization": f"Bearer {server.session_token}"}
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        req = urllib.request.Request(f"{server.local_base_url}/api/approvals", headers=auth)
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            snap = json.loads(resp.read().decode("utf-8"))
        pending = snap.get("pending", [])
        if pending:
            item = pending[0]
            data = json.dumps(
                {"decision": decision, "nonce": item["nonce"], "reason": reason}
            ).encode("utf-8")
            post = urllib.request.Request(
                f"{server.local_base_url}/api/approvals/{item['request_id']}/decide",
                data=data,
                method="POST",
                headers={**auth, "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(post, timeout=2.0) as resp2:
                assert resp2.status == 200
            return
        time.sleep(0.03)
    raise AssertionError("Timed out waiting for pending request to appear on gate server")


def _run_hook_subprocess(
    stdin_text: str,
    *,
    extra_args: list[str] | None = None,
    env_overrides: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("YESNO_")}
    if env_overrides:
        env.update(env_overrides)
    cmd = [sys.executable, "-m", "yesno", "hook", *(extra_args or [])]
    return subprocess.run(
        cmd,
        input=stdin_text,
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
        check=False,
    )


def test_hook_approved_returns_zero_and_pure_json_stdout(tmp_path: Path) -> None:
    srv = YesNoServer(
        host="127.0.0.1",
        port=0,
        mode="gate",
        audit_log=tmp_path / "audit.jsonl",
    )
    srv.start_background()
    try:
        decider = threading.Thread(
            target=_decide_next_pending,
            args=(srv,),
            kwargs={"decision": "approve", "reason": "ok to run"},
        )
        decider.start()

        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "cwd": str(tmp_path),
            "tool_input": {"command": "pytest -q", "description": "Run unit tests"},
        }
        proc = _run_hook_subprocess(
            json.dumps(payload),
            extra_args=["--timeout", "5"],
            env_overrides={"YESNO_URL": srv.local_base_url, "YESNO_TOKEN": srv.session_token},
        )
        decider.join(timeout=3.0)

        assert proc.returncode == 0
        # stdout MUST be 100% pure JSON
        out = json.loads(proc.stdout)
        assert out["approved"] is True
        assert out["hookSpecificOutput"]["permissionDecision"] == "allow"
    finally:
        srv.stop()


def test_hook_denied_returns_exit_2(tmp_path: Path) -> None:
    srv = YesNoServer(
        host="127.0.0.1",
        port=0,
        mode="gate",
        audit_log=tmp_path / "audit.jsonl",
    )
    srv.start_background()
    try:
        decider = threading.Thread(
            target=_decide_next_pending,
            args=(srv,),
            kwargs={"decision": "deny", "reason": "no force push"},
        )
        decider.start()

        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "git push --force origin main"},
        }
        proc = _run_hook_subprocess(
            json.dumps(payload),
            extra_args=["--timeout", "5"],
            env_overrides={"YESNO_URL": srv.local_base_url, "YESNO_TOKEN": srv.session_token},
        )
        decider.join(timeout=3.0)

        assert proc.returncode == 2
        out = json.loads(proc.stdout)
        assert out["approved"] is False
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "BLOCKED" in proc.stderr
    finally:
        srv.stop()


def test_hook_timeout_fails_closed_with_exit_2_and_audit_entry(tmp_path: Path) -> None:
    audit_path = tmp_path / "audit.jsonl"
    srv = YesNoServer(host="127.0.0.1", port=0, mode="gate", audit_log=audit_path)
    srv.start_background()
    try:
        payload = {
            "tool_name": "Edit",
            "tool_input": {
                "file_path": "src/auth.py",
                "old_string": "DEBUG = False\n",
                "new_string": "DEBUG = True\n",
            },
        }
        proc = _run_hook_subprocess(
            json.dumps(payload),
            extra_args=["--timeout", "0.2"],
            env_overrides={"YESNO_URL": srv.local_base_url, "YESNO_TOKEN": srv.session_token},
        )
        assert proc.returncode == 2
        out = json.loads(proc.stdout)
        assert out["approved"] is False
        assert out["status"] == "timed_out"

        # Verify Edit unified diff was captured on the gate request
        snap = srv.approval_store.list_snapshot()
        assert len(snap["history"]) == 1
        assert "-DEBUG = False" in snap["history"][0]["diff"]
        assert "+DEBUG = True" in snap["history"][0]["diff"]

        # Verify audit log recorded fail-closed timeout
        records: list[dict[str, Any]] = [
            json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines()
        ]
        assert any(
            r.get("event") == "approval_decided" and r.get("reason") == "timeout_fail_closed"
            for r in records
        )
    finally:
        srv.stop()


def test_hook_fails_closed_on_bad_stdin_and_unreachable_gate(tmp_path: Path) -> None:
    # Malformed JSON -> exit 2
    proc_bad = _run_hook_subprocess(
        "{not valid json", env_overrides={"YESNO_SESSION_FILE": str(tmp_path / "missing.json")}
    )
    assert proc_bad.returncode == 2
    assert json.loads(proc_bad.stdout)["approved"] is False

    # Empty stdin -> exit 2
    proc_empty = _run_hook_subprocess(
        "", env_overrides={"YESNO_SESSION_FILE": str(tmp_path / "missing.json")}
    )
    assert proc_empty.returncode == 2
    assert json.loads(proc_empty.stdout)["approved"] is False

    # Missing gate config -> exit 2
    proc_unconf = _run_hook_subprocess(
        json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}),
        env_overrides={"YESNO_SESSION_FILE": str(tmp_path / "missing.json")},
    )
    assert proc_unconf.returncode == 2
    assert json.loads(proc_unconf.stdout)["approved"] is False

    # Wrong token against live gate -> exit 2
    srv = YesNoServer(host="127.0.0.1", port=0, mode="gate")
    srv.start_background()
    try:
        proc_wrong_tok = _run_hook_subprocess(
            json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}),
            extra_args=["--timeout", "2"],
            env_overrides={"YESNO_URL": srv.local_base_url, "YESNO_TOKEN": "wrong-token"},
        )
        assert proc_wrong_tok.returncode == 2
        assert json.loads(proc_wrong_tok.stdout)["approved"] is False
    finally:
        srv.stop()


def test_hook_only_risky_and_standalone_timeout(tmp_path: Path) -> None:
    # --only-risky allows low-risk commands without needing a server
    proc_low = _run_hook_subprocess(
        json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}}),
        extra_args=["--only-risky"],
        env_overrides={"YESNO_SESSION_FILE": str(tmp_path / "missing.json")},
    )
    assert proc_low.returncode == 0
    assert json.loads(proc_low.stdout)["approved"] is True

    # --standalone spins up ephemeral server, prints QR to stderr, times out fail-closed
    proc_sa = _run_hook_subprocess(
        json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm -rf ./dist"}}),
        extra_args=[
            "--standalone",
            "--timeout",
            "0.2",
            "--audit-log",
            str(tmp_path / "sa_audit.jsonl"),
        ],
    )
    assert proc_sa.returncode == 2
    out = json.loads(proc_sa.stdout)
    assert out["approved"] is False
    assert out["status"] == "timed_out"
    assert "Pair mobile:" in proc_sa.stderr
