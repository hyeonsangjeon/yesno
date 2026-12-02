"""HTTP + SSE integration tests for yesno Gate Mode and Poll Mode."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from yesno.server import YesNoServer


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], str]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    req_headers = dict(headers or {})
    if body is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, method=method, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), dict(resp.headers.items()), resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return int(exc.code), dict(exc.headers.items()), exc.read().decode("utf-8")


@pytest.fixture()
def gate_server(tmp_path: Path):
    srv = YesNoServer(
        host="127.0.0.1",
        port=0,
        mode="gate",
        default_timeout_s=5.0,
        audit_log=tmp_path / "gate_audit.jsonl",
    )
    srv.start_background()
    yield srv
    srv.stop()


@pytest.fixture()
def poll_server(tmp_path: Path):
    srv = YesNoServer(
        host="127.0.0.1",
        port=0,
        mode="poll",
        question="Deploy tonight?",
        audit_log=tmp_path / "poll_audit.jsonl",
    )
    srv.start_background()
    yield srv
    srv.stop()


def test_gate_auth_token_rejection_and_security_headers(gate_server: YesNoServer) -> None:
    base = gate_server.local_base_url

    # Health check is public and reveals no tokens
    status, headers, body = _http_request(f"{base}/healthz")
    assert status == 200
    assert json.loads(body)["status"] == "ok"
    assert headers.get("X-Frame-Options") == "DENY"
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert "default-src 'self'" in headers.get("Content-Security-Policy", "")

    # Root without token returns 401
    status, _, _ = _http_request(f"{base}/")
    assert status == 401

    # Hardcoded legacy admin path is completely gone (404)
    status, _, _ = _http_request(f"{base}/aimltfcadmin")
    assert status == 404

    # Wrong path token rejected with 403
    status, _, _ = _http_request(f"{base}/g/definitely-wrong-token")
    assert status == 403

    # Unauthenticated API endpoints return 401
    for path in ("/api/approvals", "/api/audit", "/api/events"):
        status, _, _ = _http_request(f"{base}{path}")
        assert status == 401

    # Wrong bearer token rejected
    status, _, _ = _http_request(
        f"{base}/api/approvals",
        method="POST",
        headers={"Authorization": "Bearer wrong-token"},
        payload={"command": "ls"},
    )
    assert status == 401


def test_gate_mobile_approve_and_deny_flow_with_cookie_and_sse(gate_server: YesNoServer) -> None:
    base = gate_server.local_base_url
    auth = {"Authorization": f"Bearer {gate_server.session_token}"}

    # 1. Mobile browser opens QR pairing URL -> receives HTML + HttpOnly cookie (zero CDNs)
    status, headers, html_body = _http_request(f"{base}/g/{gate_server.session_token}")
    assert status == 200
    assert "yesno // HITL Gate" in html_body
    assert "cdnjs" not in html_body
    assert "socket.io" not in html_body
    set_cookie = headers.get("Set-Cookie", "")
    assert "yesno_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=Strict" in set_cookie
    cookie_header = {"Cookie": set_cookie.split(";", 1)[0]}

    # 2. Start SSE listener with cookie to verify live push
    sse_events: list[str] = []

    def read_sse() -> None:
        req = urllib.request.Request(f"{base}/api/events", headers=cookie_header)
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            while len(sse_events) < 3:
                line = resp.readline().decode("utf-8")
                if line.startswith("event:"):
                    sse_events.append(line.strip())

    sse_thread = threading.Thread(target=read_sse, daemon=True)
    sse_thread.start()
    time.sleep(0.1)

    # 3. Agent submits an approval request
    status, _, body = _http_request(
        f"{base}/api/approvals",
        method="POST",
        headers=auth,
        payload={
            "command": "git push origin feat/w23",
            "summary": "Push revived feature branch",
            "tool_name": "Bash",
            "timeout_s": 5.0,
        },
    )
    assert status == 201
    created = json.loads(body)
    req_id = created["request_id"]
    nonce = created["nonce"]

    # 4. Agent starts waiting in background
    wait_result: dict[str, Any] = {}

    def wait_worker() -> None:
        st, _, wb = _http_request(
            f"{base}/api/approvals/{req_id}/wait",
            method="POST",
            headers=auth,
            payload={"max_wait_s": 5.0},
            timeout=6.0,
        )
        wait_result["status"] = st
        wait_result["body"] = json.loads(wb)

    wait_thread = threading.Thread(target=wait_worker)
    wait_thread.start()
    time.sleep(0.05)

    # 5. Wrong nonce rejected with 403
    status, _, _ = _http_request(
        f"{base}/api/approvals/{req_id}/decide",
        method="POST",
        headers=cookie_header,
        payload={"decision": "approve", "nonce": "bad-nonce"},
    )
    assert status == 403

    # 6. Mobile user taps YES · APPROVE with cookie + valid single-use nonce
    status, _, body = _http_request(
        f"{base}/api/approvals/{req_id}/decide",
        method="POST",
        headers=cookie_header,
        payload={"decision": "approve", "nonce": nonce, "reason": "Looks safe"},
    )
    assert status == 200
    assert json.loads(body)["approved"] is True

    # 7. Replay returns 409 Conflict
    status, _, _ = _http_request(
        f"{base}/api/approvals/{req_id}/decide",
        method="POST",
        headers=cookie_header,
        payload={"decision": "deny", "nonce": nonce},
    )
    assert status == 409

    wait_thread.join(timeout=3.0)
    assert wait_result["status"] == 200
    assert wait_result["body"]["approved"] is True
    assert wait_result["body"]["status"] == "approved"

    sse_thread.join(timeout=2.0)
    assert "event: snapshot" in sse_events
    assert "event: request_created" in sse_events
    assert "event: request_resolved" in sse_events

    # 8. Test explicit mobile DENY flow as well
    st2, _, b2 = _http_request(
        f"{base}/api/approvals",
        method="POST",
        headers=auth,
        payload={"command": "rm -rf /", "timeout_s": 5.0},
    )
    assert st2 == 201
    req2 = json.loads(b2)
    st_deny, _, b_deny = _http_request(
        f"{base}/api/approvals/{req2['request_id']}/decide",
        method="POST",
        headers=cookie_header,
        payload={"decision": "deny", "nonce": req2["nonce"], "reason": "Too dangerous"},
    )
    assert st_deny == 200
    denied = json.loads(b_deny)
    assert denied["approved"] is False
    assert denied["status"] == "denied"


def test_gate_http_wait_fail_closed_timeout(gate_server: YesNoServer) -> None:
    base = gate_server.local_base_url
    auth = {"Authorization": f"Bearer {gate_server.session_token}"}
    st, _, body = _http_request(
        f"{base}/api/approvals",
        method="POST",
        headers=auth,
        payload={"command": "terraform destroy -auto-approve", "timeout_s": 0.2},
    )
    assert st == 201
    req_id = json.loads(body)["request_id"]

    st_w, _, body_w = _http_request(
        f"{base}/api/approvals/{req_id}/wait",
        method="POST",
        headers=auth,
        payload={"max_wait_s": 2.0},
    )
    assert st_w == 200
    res = json.loads(body_w)
    assert res["approved"] is False
    assert res["status"] == "timed_out"
    assert res["reason"] == "timeout_fail_closed"


def test_poll_mode_server_authoritative_votes_and_authenticated_reset(
    poll_server: YesNoServer,
) -> None:
    base = poll_server.local_base_url

    # Legacy hardcoded admin URL must return 404
    st, _, _ = _http_request(f"{base}/aimltfcadmin")
    assert st == 404

    # Public poll page works with zero external CDNs
    st, _, html_body = _http_request(f"{base}/")
    assert st == 200
    assert "Deploy tonight?" in html_body
    assert "cdnjs" not in html_body
    assert "resetBtn" not in html_body

    # Server ignores spoofed client value and increments strictly by +1
    st, _, body = _http_request(
        f"{base}/api/poll/vote",
        method="POST",
        payload={"choice": "yes", "value": 9999},
    )
    assert st == 200
    assert json.loads(body)["yes"] == 1

    st, _, body = _http_request(f"{base}/api/poll/vote", method="POST", payload={"choice": "no"})
    assert st == 200
    assert json.loads(body)["no"] == 1

    # Unauthenticated reset is strictly forbidden
    st, _, _ = _http_request(f"{base}/api/poll/reset", method="POST")
    assert st == 403

    # Wrong admin URL rejected
    st, _, _ = _http_request(f"{base}/poll/admin/wrong-token")
    assert st == 403

    # Valid random admin URL issues HttpOnly cookie and renders reset button
    st, headers, admin_html = _http_request(f"{base}/poll/admin/{poll_server.admin_token}")
    assert st == 200
    assert "resetBtn" in admin_html
    admin_cookie = {"Cookie": headers["Set-Cookie"].split(";", 1)[0]}

    # Authenticated reset succeeds
    st, _, body = _http_request(f"{base}/api/poll/reset", method="POST", headers=admin_cookie)
    assert st == 200
    snap = json.loads(body)
    assert snap["yes"] == 0
    assert snap["no"] == 0
