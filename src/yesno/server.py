"""Zero-dependency HTTP + SSE server for yesno (HITL Approval Gate & Live Poll)."""

from __future__ import annotations

import contextlib
import json
import os
import queue
import secrets
import socket
import sys
import threading
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from yesno import __version__
from yesno.audit import AuditLogger, token_fingerprint
from yesno.store import ApprovalStore, PollStore
from yesno.web import render_gate_page, render_poll_page

MAX_BODY_BYTES = 256 * 1024  # 256 KiB hard cap per HTTP request

_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; "
    "img-src 'self' data:; "
    "frame-ancestors 'none'; "
    "base-uri 'none'"
)


def detect_lan_ip() -> str:
    """Detect the primary outbound LAN IPv4 without sending any network packets."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def default_session_file() -> Path:
    """Return the default user-scoped session discovery file path."""
    override = os.environ.get("YESNO_SESSION_FILE")
    if override:
        return Path(override)
    return Path.home() / ".yesno" / "session.json"


def write_session_file(path: Path, *, url: str, token: str, mode: str) -> None:
    """Persist local gate connection details with strict owner-only 0600 permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"url": url, "token": token, "mode": mode}, indent=2) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(payload)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class _YesNoHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        mode: str,
        session_token: str,
        admin_token: str,
        approval_store: ApprovalStore,
        poll_store: PollStore,
        audit: AuditLogger,
        shutdown_event: threading.Event,
    ) -> None:
        self.mode = mode
        self.session_token = session_token
        self.admin_token = admin_token
        self.approval_store = approval_store
        self.poll_store = poll_store
        self.audit = audit
        self.shutdown_event = shutdown_event
        super().__init__(server_address, handler_cls)

    def handle_error(self, request: object, client_address: object) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


class _YesNoRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _YesNoHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Never write HTTP access logs to stdout (and keep stderr noise-free).
        return

    # --- Auth helpers -----------------------------------------------------

    def _cookie_value(self, name: str) -> str:
        raw_cookie = self.headers.get("Cookie", "")
        if not raw_cookie:
            return ""
        jar: SimpleCookie[str] = SimpleCookie()
        try:
            jar.load(raw_cookie)
        except Exception:
            return ""
        morsel = jar.get(name)
        return morsel.value if morsel else ""

    def _extract_bearer_or_header(self, header_name: str) -> str:
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return self.headers.get(header_name, "").strip()

    def _has_valid_gate_token(self) -> bool:
        expected = self.server.session_token
        candidate = self._extract_bearer_or_header("X-YesNo-Token")
        if not candidate:
            candidate = self._cookie_value("yesno_session")
        return bool(candidate) and secrets.compare_digest(candidate, expected)

    def _has_valid_poll_admin_token(self) -> bool:
        expected = self.server.admin_token
        candidate = self._extract_bearer_or_header("X-YesNo-Admin-Token")
        if not candidate:
            candidate = self._cookie_value("yesno_poll_admin")
        return bool(candidate) and secrets.compare_digest(candidate, expected)

    # --- Response helpers -------------------------------------------------

    def _send_security_headers(self) -> None:
        self.send_header("Content-Security-Policy", _CSP_HEADER)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_html(
        self,
        status: int,
        html_doc: str,
        *,
        set_cookie: str | None = None,
    ) -> None:
        body = html_doc.encode("utf-8")
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if set_cookie:
            self.send_header("Set-Cookie", set_cookie)
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> tuple[dict[str, Any] | None, str | None]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            return None, "invalid Content-Length"
        if length < 0 or length > MAX_BODY_BYTES:
            return None, "request body too large"
        if length == 0:
            return {}, None
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, "invalid JSON payload"
        if not isinstance(parsed, dict):
            return None, "JSON body must be an object"
        return parsed, None

    def _stream_sse(
        self,
        *,
        hub: Any,
        initial_event: str,
        initial_data: dict[str, Any],
    ) -> None:
        sub_q = hub.subscribe()
        try:
            self.send_response(HTTPStatus.OK)
            self._send_security_headers()
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            # Unicast initial snapshot strictly to this connecting client
            self._write_sse_frame(initial_event, initial_data)

            while not self.server.shutdown_event.is_set():
                try:
                    event_name, payload = sub_q.get(timeout=0.5)
                except queue.Empty:
                    try:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                    except OSError:
                        break
                    continue
                try:
                    self._write_sse_frame(event_name, payload)
                except OSError:
                    break
        finally:
            hub.unsubscribe(sub_q)

    def _write_sse_frame(self, event_name: str, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        frame = f"event: {event_name}\ndata: {encoded}\n\n".encode()
        self.wfile.write(frame)
        self.wfile.flush()

    # --- Routing ----------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/healthz":
            self._send_json(
                HTTPStatus.OK,
                {"status": "ok", "mode": self.server.mode, "version": __version__},
            )
            return

        if self.server.mode == "poll":
            self._handle_poll_get(path)
            return

        self._handle_gate_get(path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if self.server.mode == "poll":
            self._handle_poll_post(path)
            return

        self._handle_gate_post(path)

    # --- Gate Mode Handlers -----------------------------------------------

    def _require_gate_auth(self, path: str) -> bool:
        if self._has_valid_gate_token():
            return True
        self.server.audit.log("auth_rejected", path=path, reason="invalid_or_missing_token")
        self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
        return False

    def _handle_gate_get(self, path: str) -> None:
        if path == "/":
            self._send_json(
                HTTPStatus.UNAUTHORIZED,
                {"error": "authentication_required", "hint": "Scan the terminal QR code to pair."},
            )
            return

        if path.startswith("/g/"):
            candidate = path[3:].strip("/")
            if not candidate or not secrets.compare_digest(candidate, self.server.session_token):
                self.server.audit.log(
                    "auth_rejected",
                    path="/g/<redacted>",
                    reason="invalid_path_token",
                )
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "invalid_token"})
                return
            cookie = f"yesno_session={self.server.session_token}; HttpOnly; SameSite=Strict; Path=/"
            self._send_html(HTTPStatus.OK, render_gate_page(), set_cookie=cookie)
            return

        if path == "/api/events":
            if not self._require_gate_auth(path):
                return
            snap = self.server.approval_store.list_snapshot(include_nonce=True)
            self._stream_sse(
                hub=self.server.approval_store.hub,
                initial_event="snapshot",
                initial_data=snap,
            )
            return

        if path == "/api/approvals":
            if not self._require_gate_auth(path):
                return
            snap = self.server.approval_store.list_snapshot(include_nonce=True)
            self._send_json(HTTPStatus.OK, snap)
            return

        if path.startswith("/api/approvals/"):
            if not self._require_gate_auth(path):
                return
            req_id = path[len("/api/approvals/") :].strip("/")
            if "/" in req_id or not req_id:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            req = self.server.approval_store.get(req_id)
            if req is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "request_not_found"})
                return
            self._send_json(HTTPStatus.OK, req.to_dict(include_nonce=True))
            return

        if path == "/api/audit":
            if not self._require_gate_auth(path):
                return
            entries = self.server.audit.read_recent(limit=50)
            self._send_json(HTTPStatus.OK, {"entries": entries})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def _handle_gate_post(self, path: str) -> None:
        if path == "/api/approvals":
            if not self._require_gate_auth(path):
                return
            body, err = self._read_json_body()
            if err or body is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "invalid_body"})
                return
            command = str(body.get("command", "")).strip()
            if not command:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "command is required"})
                return
            raw_timeout = body.get("timeout_s")
            timeout_s: float | None = None
            if raw_timeout is not None:
                try:
                    timeout_s = float(raw_timeout)
                except (TypeError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "timeout_s must be numeric"})
                    return
            req = self.server.approval_store.create_request(
                command=command,
                tool_name=str(body.get("tool_name", "shell")),
                summary=str(body.get("summary", "")),
                diff=str(body.get("diff", "")),
                cwd=str(body.get("cwd", "")),
                source=str(body.get("source", "api")),
                risk=str(body["risk"]) if body.get("risk") is not None else None,
                timeout_s=timeout_s,
            )
            self._send_json(HTTPStatus.CREATED, req.to_dict(include_nonce=True))
            return

        if path.startswith("/api/approvals/") and path.endswith("/wait"):
            if not self._require_gate_auth(path):
                return
            req_id = path[len("/api/approvals/") : -len("/wait")].strip("/")
            body, err = self._read_json_body()
            if err or body is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "invalid_body"})
                return
            max_wait = body.get("max_wait_s")
            max_wait_s: float | None = None
            if max_wait is not None:
                try:
                    max_wait_s = float(max_wait)
                except (TypeError, ValueError):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "max_wait_s must be numeric"})
                    return
            req = self.server.approval_store.wait_for_decision(req_id, max_wait_s=max_wait_s)
            if req is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "request_not_found"})
                return
            self._send_json(HTTPStatus.OK, req.to_dict(include_nonce=False))
            return

        if path.startswith("/api/approvals/") and path.endswith("/decide"):
            if not self._require_gate_auth(path):
                return
            req_id = path[len("/api/approvals/") : -len("/decide")].strip("/")
            body, err = self._read_json_body()
            if err or body is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "invalid_body"})
                return
            raw_decision = str(body.get("decision", "")).strip().lower()
            if raw_decision not in {"approve", "deny", "yes", "no"}:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "decision must be 'approve' or 'deny'"},
                )
                return
            approved = raw_decision in {"approve", "yes"}
            nonce = str(body.get("nonce", "")).strip()
            reason = str(body.get("reason", ""))
            actor = str(body.get("actor", "mobile")).strip() or "mobile"

            ok, code, req = self.server.approval_store.decide(
                req_id,
                approved=approved,
                nonce=nonce,
                reason=reason,
                actor=actor,
            )
            if ok and req is not None:
                self._send_json(HTTPStatus.OK, req.to_dict(include_nonce=False))
                return
            if code == "not_found":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "request_not_found"})
            elif code == "invalid_nonce":
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "invalid_nonce"})
            else:
                self._send_json(HTTPStatus.CONFLICT, {"error": code})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    # --- Poll Mode Handlers -----------------------------------------------

    def _handle_poll_get(self, path: str) -> None:
        if path == "/":
            self._send_html(
                HTTPStatus.OK,
                render_poll_page(question=self.server.poll_store.question, is_admin=False),
            )
            return

        if path.startswith("/poll/admin/"):
            candidate = path[len("/poll/admin/") :].strip("/")
            if not candidate or not secrets.compare_digest(candidate, self.server.admin_token):
                self.server.audit.log(
                    "auth_rejected",
                    path="/poll/admin/<redacted>",
                    reason="invalid_admin_token",
                )
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "invalid_admin_token"})
                return
            cookie = (
                f"yesno_poll_admin={self.server.admin_token}; HttpOnly; SameSite=Strict; Path=/"
            )
            self._send_html(
                HTTPStatus.OK,
                render_poll_page(question=self.server.poll_store.question, is_admin=True),
                set_cookie=cookie,
            )
            return

        if path == "/api/poll/state":
            self._send_json(HTTPStatus.OK, self.server.poll_store.snapshot())
            return

        if path == "/api/poll/events":
            snap = self.server.poll_store.snapshot()
            self._stream_sse(
                hub=self.server.poll_store.hub,
                initial_event="poll_update",
                initial_data=snap,
            )
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def _handle_poll_post(self, path: str) -> None:
        if path == "/api/poll/vote":
            body, err = self._read_json_body()
            if err or body is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "invalid_body"})
                return
            choice = str(body.get("choice", ""))
            try:
                snap = self.server.poll_store.vote(choice)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.OK, snap)
            return

        if path == "/api/poll/reset":
            if not self._has_valid_poll_admin_token():
                self.server.audit.log("auth_rejected", path=path, reason="invalid_admin_token")
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "admin_token_required"})
                return
            snap = self.server.poll_store.reset(actor="admin")
            self._send_json(HTTPStatus.OK, snap)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})


class YesNoServer:
    """Managed lifecycle wrapper around the stdlib HTTP + SSE yesno server."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 8765,
        mode: str = "gate",
        token: str | None = None,
        admin_token: str | None = None,
        default_timeout_s: float = 60.0,
        question: str = "YES or NO?",
        audit_log: str | Path | None = None,
        public_url: str | None = None,
    ) -> None:
        if mode not in {"gate", "poll"}:
            raise ValueError(f"Unsupported mode: {mode}")
        self.host = host
        self.requested_port = port
        self.mode = mode
        self.session_token = (token or "").strip() or secrets.token_urlsafe(24)
        self.admin_token = (admin_token or "").strip() or secrets.token_urlsafe(24)
        self.public_url = (public_url or "").strip().rstrip("/")
        self.audit = AuditLogger(audit_log)
        self.approval_store = ApprovalStore(
            default_timeout_s=default_timeout_s,
            audit_logger=self.audit,
        )
        self.poll_store = PollStore(question=question, audit_logger=self.audit)
        self._shutdown_event = threading.Event()
        self._httpd = _YesNoHTTPServer(
            (self.host, self.requested_port),
            _YesNoRequestHandler,
            mode=self.mode,
            session_token=self.session_token,
            admin_token=self.admin_token,
            approval_store=self.approval_store,
            poll_store=self.poll_store,
            audit=self.audit,
            shutdown_event=self._shutdown_event,
        )
        self.port: int = int(self._httpd.server_address[1])
        self._thread: threading.Thread | None = None

    @property
    def local_base_url(self) -> str:
        connect_host = "127.0.0.1" if self.host in {"0.0.0.0", "::", ""} else self.host
        return f"http://{connect_host}:{self.port}"

    @property
    def display_base_url(self) -> str:
        if self.public_url:
            return self.public_url
        if self.host in {"0.0.0.0", "::", ""}:
            return f"http://{detect_lan_ip()}:{self.port}"
        return f"http://{self.host}:{self.port}"

    @property
    def pairing_url(self) -> str:
        if self.mode == "poll":
            return f"{self.display_base_url}/"
        return f"{self.display_base_url}/g/{self.session_token}"

    @property
    def poll_admin_url(self) -> str:
        return f"{self.display_base_url}/poll/admin/{self.admin_token}"

    def start_background(self) -> None:
        if self._thread is not None:
            return
        self.audit.log(
            "server_started",
            mode=self.mode,
            host=self.host,
            port=self.port,
            token_fingerprint=token_fingerprint(
                self.session_token if self.mode == "gate" else self.admin_token
            ),
        )
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.2},
            name=f"yesno-{self.mode}-http",
            daemon=True,
        )
        self._thread.start()

    def serve_forever(self) -> None:
        self.audit.log(
            "server_started",
            mode=self.mode,
            host=self.host,
            port=self.port,
            token_fingerprint=token_fingerprint(
                self.session_token if self.mode == "gate" else self.admin_token
            ),
        )
        try:
            self._httpd.serve_forever(poll_interval=0.2)
        finally:
            self.stop()

    def stop(self) -> None:
        self._shutdown_event.set()
        self.approval_store.close()
        with contextlib.suppress(OSError, RuntimeError):
            self._httpd.shutdown()
        with contextlib.suppress(OSError):
            self._httpd.server_close()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)
