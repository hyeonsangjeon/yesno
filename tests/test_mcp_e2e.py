"""Subprocess stdio E2E tests for the pure-stdlib JSON-RPC 2.0 MCP server (`yesno mcp`)."""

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


def _send_ndjson(proc: subprocess.Popen[bytes], payload: dict[str, Any]) -> None:
    assert proc.stdin is not None
    proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
    proc.stdin.flush()


def _recv_ndjson(proc: subprocess.Popen[bytes]) -> dict[str, Any]:
    assert proc.stdout is not None
    line = proc.stdout.readline()
    assert line, "Unexpected EOF on MCP stdout"
    return json.loads(line.decode("utf-8"))


def _send_content_length(proc: subprocess.Popen[bytes], payload: dict[str, Any]) -> None:
    assert proc.stdin is not None
    body = json.dumps(payload).encode("utf-8")
    header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
    proc.stdin.write(header + body)
    proc.stdin.flush()


def _recv_content_length(proc: subprocess.Popen[bytes]) -> dict[str, Any]:
    assert proc.stdout is not None
    headers: dict[str, str] = {}
    while True:
        line = proc.stdout.readline()
        assert line, "Unexpected EOF reading Content-Length header"
        if line in {b"\r\n", b"\n"}:
            break
        k, _, v = line.decode("ascii").partition(":")
        headers[k.strip().lower()] = v.strip()
    length = int(headers["content-length"])
    raw = proc.stdout.read(length)
    return json.loads(raw.decode("utf-8"))


def _decide_next(server: YesNoServer, *, decision: str, reason: str = "") -> None:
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
    raise AssertionError("No pending request arrived on gate server")


def test_mcp_stdio_ndjson_e2e_approve_deny_and_timeout(tmp_path: Path) -> None:
    audit_path = tmp_path / "mcp_audit.jsonl"
    srv = YesNoServer(host="127.0.0.1", port=0, mode="gate", audit_log=audit_path)
    srv.start_background()

    env = {k: v for k, v in os.environ.items() if not k.startswith("YESNO_")}
    env["YESNO_URL"] = srv.local_base_url
    env["YESNO_TOKEN"] = srv.session_token

    proc = subprocess.Popen(
        [sys.executable, "-m", "yesno", "mcp", "--no-qr"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        # 1. initialize
        _send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26", "clientInfo": {"name": "pytest"}},
            },
        )
        init_res = _recv_ndjson(proc)
        assert init_res["id"] == 1
        assert init_res["result"]["serverInfo"]["name"] == "yesno"
        assert init_res["result"]["protocolVersion"] == "2025-03-26"

        # 2. notifications/initialized (must produce no response)
        _send_ndjson(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        # 3. ping
        _send_ndjson(proc, {"jsonrpc": "2.0", "id": 2, "method": "ping"})
        assert _recv_ndjson(proc) == {"jsonrpc": "2.0", "id": 2, "result": {}}

        # 4. tools/list
        _send_ndjson(proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        tools_res = _recv_ndjson(proc)
        tools = tools_res["result"]["tools"]
        assert len(tools) == 1
        assert tools[0]["name"] == "request_human_approval"
        assert "command" in tools[0]["inputSchema"]["required"]

        # 5. tools/call -> mobile APPROVE
        t_ok = threading.Thread(target=_decide_next, args=(srv,), kwargs={"decision": "approve"})
        t_ok.start()
        _send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "request_human_approval",
                    "arguments": {
                        "command": "kubectl apply -f staging.yaml",
                        "summary": "Deploy staging",
                        "timeout_seconds": 5,
                    },
                },
            },
        )
        call_ok = _recv_ndjson(proc)
        t_ok.join(timeout=3.0)
        assert call_ok["id"] == 4
        assert call_ok["result"]["structuredContent"]["approved"] is True
        assert json.loads(call_ok["result"]["content"][0]["text"])["approved"] is True

        # 6. tools/call -> mobile DENY
        t_no = threading.Thread(
            target=_decide_next,
            args=(srv,),
            kwargs={"decision": "deny", "reason": "wrong cluster"},
        )
        t_no.start()
        _send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "request_human_approval",
                    "arguments": {"command": "kubectl delete ns prod", "timeout_seconds": 5},
                },
            },
        )
        call_no = _recv_ndjson(proc)
        t_no.join(timeout=3.0)
        assert call_no["result"]["structuredContent"]["approved"] is False
        assert call_no["result"]["structuredContent"]["status"] == "denied"

        # 7. tools/call -> fail-closed TIMEOUT
        _send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "request_human_approval",
                    "arguments": {"command": "rm -rf build/", "timeout_seconds": 0.2},
                },
            },
        )
        call_to = _recv_ndjson(proc)
        assert call_to["result"]["structuredContent"]["approved"] is False
        assert call_to["result"]["structuredContent"]["status"] == "timed_out"

        # 8. Error handling: unknown tool & unknown method
        _send_ndjson(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {"name": "nonexistent_tool", "arguments": {}},
            },
        )
        err_tool = _recv_ndjson(proc)
        assert err_tool["error"]["code"] == -32602

        _send_ndjson(proc, {"jsonrpc": "2.0", "id": 8, "method": "unknown/method"})
        err_method = _recv_ndjson(proc)
        assert err_method["error"]["code"] == -32601

        assert proc.stdin is not None
        proc.stdin.close()
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=3)
        srv.stop()


def test_mcp_stdio_content_length_and_embedded_stderr_isolation(tmp_path: Path) -> None:
    """Verify Content-Length framing AND embedded gate mode keep stdout 100% pure JSON-RPC."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("YESNO_")}
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "yesno",
            "mcp",
            "--embedded",
            "--audit-log",
            str(tmp_path / "embedded.jsonl"),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        _send_content_length(
            proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        )
        res1 = _recv_content_length(proc)
        assert res1["result"]["serverInfo"]["name"] == "yesno"

        # Trigger embedded gate server (which prints pairing URL + QR code strictly to stderr!)
        _send_content_length(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "request_human_approval",
                    "arguments": {"command": "echo hi", "timeout_seconds": 0.15},
                },
            },
        )
        res2 = _recv_content_length(proc)
        assert res2["result"]["structuredContent"]["approved"] is False
        assert res2["result"]["structuredContent"]["status"] == "timed_out"

        assert proc.stdin is not None
        proc.stdin.close()
        assert proc.wait(timeout=5) == 0
        assert proc.stderr is not None
        stderr_text = proc.stderr.read().decode("utf-8")
        assert "Mobile pairing URL:" in stderr_text
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=3)
