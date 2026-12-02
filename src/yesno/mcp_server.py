"""Pure-stdlib JSON-RPC 2.0 stdio MCP server exposing `request_human_approval`."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, BinaryIO, TextIO

from yesno import __version__
from yesno.client import GateDecision, request_approval_remote, resolve_connection
from yesno.qr import encode_qr
from yesno.server import YesNoServer

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

TOOL_DEFINITION: dict[str, Any] = {
    "name": "request_human_approval",
    "description": (
        "Request explicit 1-tap YES/NO human-in-the-loop approval on mobile/web before "
        "running a sensitive shell command, file edit, or deployment action. "
        "Strictly fail-closed: timeouts, denials, or errors always return approved=false."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "Exact shell command or action string to approve.",
            },
            "summary": {
                "type": "string",
                "description": "Short explanation of why this action is requested.",
            },
            "tool_name": {
                "type": "string",
                "description": "Originating tool name (e.g. Bash, Edit, Deploy).",
                "default": "shell",
            },
            "diff": {
                "type": "string",
                "description": "Optional unified diff or content preview.",
            },
            "cwd": {
                "type": "string",
                "description": "Optional working directory path.",
            },
            "risk": {
                "type": "string",
                "enum": ["low", "medium", "high", "critical"],
                "description": "Optional risk override (auto-classified if omitted).",
            },
            "timeout_seconds": {
                "type": "number",
                "minimum": 0.1,
                "maximum": 600,
                "description": "Fail-closed timeout in seconds before auto-DENY.",
            },
        },
        "required": ["command"],
        "additionalProperties": False,
    },
}


class StdioMCPServer:
    """Pure-stdlib JSON-RPC 2.0 stdio MCP server with strict stdout isolation."""

    def __init__(
        self,
        *,
        url: str | None = None,
        token: str | None = None,
        session_file: str | Path | None = None,
        timeout_s: float = 60.0,
        host: str = "127.0.0.1",
        port: int = 0,
        public_url: str | None = None,
        audit_log: str | Path | None = None,
        show_qr: bool = True,
        embedded: bool | None = None,
        in_stream: BinaryIO | None = None,
        out_stream: BinaryIO | None = None,
        err_stream: TextIO | None = None,
    ) -> None:
        self.timeout_s = max(0.05, float(timeout_s))
        self.host = host
        self.port = port
        self.public_url = public_url
        self.audit_log = audit_log
        self.show_qr = show_qr
        self._in: BinaryIO = in_stream or sys.stdin.buffer
        self._out: BinaryIO = out_stream or sys.stdout.buffer
        self._err: TextIO = err_stream or sys.stderr

        env_url = os.environ.get("YESNO_URL", "").strip().rstrip("/") or None
        env_token = os.environ.get("YESNO_TOKEN", "").strip() or None

        if embedded is True:
            self._remote_url: str | None = None
            self._remote_token: str | None = None
        else:
            explicit_url = (url or "").strip().rstrip("/") or env_url
            explicit_token = (token or "").strip() or env_token
            if explicit_url and explicit_token:
                self._remote_url = explicit_url
                self._remote_token = explicit_token
            elif session_file is not None or embedded is False:
                resolved_url, resolved_token = resolve_connection(
                    url=explicit_url,
                    token=explicit_token,
                    session_file=session_file,
                )
                self._remote_url = resolved_url
                self._remote_token = resolved_token
            else:
                self._remote_url = None
                self._remote_token = None

        self._embedded_server: YesNoServer | None = None
        self._framing: str = "ndjson"

    def _ensure_embedded_server(self) -> YesNoServer:
        if self._embedded_server is None:
            srv = YesNoServer(
                host=self.host,
                port=self.port,
                mode="gate",
                token=self._remote_token,
                default_timeout_s=self.timeout_s,
                audit_log=self.audit_log,
                public_url=self.public_url,
            )
            srv.start_background()
            self._embedded_server = srv
            self._err.write(f"[yesno mcp] Approval gate listening on {srv.local_base_url}\n")
            self._err.write(f"[yesno mcp] Mobile pairing URL: {srv.pairing_url}\n")
            if self.show_qr:
                self._err.write(encode_qr(srv.pairing_url).render_terminal() + "\n")
            self._err.flush()
        return self._embedded_server

    def _read_message(self) -> tuple[dict[str, Any] | None, str | None, bool]:
        """Read one JSON-RPC message (supports both NDJSON and Content-Length framing).

        Returns `(message_dict, parse_error, eof)`.
        """
        while True:
            line = self._in.readline()
            if not line:
                return None, None, True
            stripped = line.strip()
            if not stripped:
                continue

            # Detect Content-Length header framing (LSP-style)
            if stripped.lower().startswith(b"content-length:"):
                self._framing = "content-length"
                headers: dict[str, str] = {}
                key, _, val = stripped.decode("ascii", errors="replace").partition(":")
                headers[key.strip().lower()] = val.strip()
                while True:
                    hdr_line = self._in.readline()
                    if not hdr_line or hdr_line in {b"\r\n", b"\n"}:
                        break
                    hk, _, hv = hdr_line.decode("ascii", errors="replace").partition(":")
                    headers[hk.strip().lower()] = hv.strip()
                try:
                    length = int(headers["content-length"])
                except (KeyError, ValueError):
                    return None, "Invalid Content-Length header", False
                raw_body = self._in.read(length)
                try:
                    parsed = json.loads(raw_body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    return None, f"Parse error: {exc}", False
                if not isinstance(parsed, dict):
                    return None, "JSON-RPC payload must be an object", False
                return parsed, None, False

            # Standard MCP stdio newline-delimited JSON-RPC 2.0
            self._framing = "ndjson"
            try:
                parsed = json.loads(stripped.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                return None, f"Parse error: {exc}", False
            if not isinstance(parsed, dict):
                return None, "JSON-RPC payload must be an object", False
            return parsed, None, False

    def _write_message(self, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if self._framing == "content-length":
            header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
            self._out.write(header + encoded)
        else:
            self._out.write(encoded + b"\n")
        self._out.flush()

    def _jsonrpc_result(self, req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _jsonrpc_error(self, req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": code, "message": message},
        }

    def _handle_tool_call(
        self,
        params: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, tuple[int, str] | None]:
        name = params.get("name")
        if name != "request_human_approval":
            return None, (-32602, f"Unknown tool: {name!r}")

        args = params.get("arguments")
        if not isinstance(args, dict):
            return None, (-32602, "Tool arguments must be a JSON object")

        command = str(args.get("command") or "").strip()
        if not command:
            return None, (-32602, "Missing required argument: 'command'")

        summary = str(args.get("summary") or "")
        tool_name = str(args.get("tool_name") or "shell")
        diff = str(args.get("diff") or "")
        cwd = str(args.get("cwd") or "")
        risk = str(args["risk"]) if args.get("risk") is not None else None

        raw_timeout = args.get("timeout_seconds")
        timeout_s = self.timeout_s
        if raw_timeout is not None:
            try:
                timeout_s = max(0.05, min(float(raw_timeout), 600.0))
            except (TypeError, ValueError):
                return None, (-32602, "timeout_seconds must be a number")

        if self._remote_url and self._remote_token:
            decision = request_approval_remote(
                base_url=self._remote_url,
                token=self._remote_token,
                command=command,
                tool_name=tool_name,
                summary=summary,
                diff=diff,
                cwd=cwd,
                source="mcp",
                risk=risk,
                timeout_s=timeout_s,
            )
        else:
            srv = self._ensure_embedded_server()
            req = srv.approval_store.create_request(
                command=command,
                tool_name=tool_name,
                summary=summary,
                diff=diff,
                cwd=cwd,
                source="mcp",
                risk=risk,
                timeout_s=timeout_s,
            )
            resolved = srv.approval_store.wait_for_decision(req.request_id)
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

        structured = decision.to_dict()
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(structured, ensure_ascii=False),
                }
            ],
            "structuredContent": structured,
            "isError": False,
        }, None

    def handle_request(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        req_id = msg.get("id")
        is_notification = "id" not in msg

        if not isinstance(method, str):
            if is_notification:
                return None
            return self._jsonrpc_error(req_id, -32600, "Invalid Request: missing method")

        if method == "notifications/initialized" or method.startswith("notifications/"):
            return None

        if method == "initialize":
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            requested = str(params.get("protocolVersion") or "")
            protocol = (
                requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            )
            return self._jsonrpc_result(
                req_id,
                {
                    "protocolVersion": protocol,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "yesno", "version": __version__},
                },
            )

        if method == "ping":
            return self._jsonrpc_result(req_id, {})

        if method == "tools/list":
            return self._jsonrpc_result(req_id, {"tools": [TOOL_DEFINITION]})

        if method == "tools/call":
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            result, err = self._handle_tool_call(params)
            if err is not None:
                return self._jsonrpc_error(req_id, err[0], err[1])
            return self._jsonrpc_result(req_id, result or {})

        if is_notification:
            return None
        return self._jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    def serve_forever(self) -> int:
        try:
            while True:
                msg, parse_err, eof = self._read_message()
                if eof:
                    break
                if parse_err is not None:
                    self._write_message(self._jsonrpc_error(None, -32700, parse_err))
                    continue
                assert msg is not None
                response = self.handle_request(msg)
                if response is not None:
                    self._write_message(response)
        finally:
            if self._embedded_server is not None:
                self._embedded_server.stop()
        return 0
