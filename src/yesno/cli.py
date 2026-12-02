"""Command-line interface for yesno."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path

from yesno import __version__
from yesno.audit import DEFAULT_AUDIT_LOG, AuditLogger
from yesno.client import request_approval_remote, resolve_connection
from yesno.hook import run_hook
from yesno.mcp_server import StdioMCPServer
from yesno.qr import encode_qr
from yesno.server import YesNoServer, default_session_file, write_session_file


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yesno",
        description=(
            "1-tap mobile human-in-the-loop (HITL) approval gate, Claude Code PreToolUse hook, "
            "pure-stdlib MCP server, and live YES/NO poll."
        ),
    )
    parser.add_argument("--version", action="version", version=f"yesno {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    # --- serve (HITL Approval Gate) ---
    p_serve = sub.add_parser("serve", help="Start the 1-tap Mobile HITL Approval Gate server.")
    p_serve.add_argument(
        "--host",
        default=os.environ.get("YESNO_HOST", "127.0.0.1"),
        help="Bind host (default: 127.0.0.1; pass 0.0.0.0 for LAN/Tailscale mobile pairing).",
    )
    p_serve.add_argument(
        "--port",
        type=int,
        default=_env_int("YESNO_PORT", 8765),
        help="TCP port to bind (default: 8765).",
    )
    p_serve.add_argument(
        "--token",
        default=os.environ.get("YESNO_TOKEN"),
        help="Session auth token (default: cryptographically random 192-bit token).",
    )
    p_serve.add_argument(
        "--timeout",
        type=float,
        default=_env_float("YESNO_TIMEOUT", 60.0),
        help="Default fail-closed timeout in seconds (default: 60).",
    )
    p_serve.add_argument(
        "--audit-log",
        default=os.environ.get("YESNO_AUDIT_LOG", DEFAULT_AUDIT_LOG),
        help=f"Structured JSONL audit log path (default: {DEFAULT_AUDIT_LOG}).",
    )
    p_serve.add_argument(
        "--session-file",
        default=str(default_session_file()),
        help="Write local connection metadata (0600) for hooks/CLI auto-discovery.",
    )
    p_serve.add_argument(
        "--no-session-file",
        action="store_true",
        help="Do not write a local session discovery file.",
    )
    p_serve.add_argument(
        "--public-url",
        default=os.environ.get("YESNO_PUBLIC_URL"),
        help="Public/Tailscale/Tunnel base URL for QR code pairing (e.g. https://box.ts.net:8765).",
    )
    p_serve.add_argument("--no-qr", action="store_true", help="Suppress terminal QR code output.")

    # --- hook (Claude Code / Codex PreToolUse) ---
    p_hook = sub.add_parser(
        "hook",
        help="Claude Code / agent PreToolUse hook (reads stdin JSON; exits 0=allow, 2=deny).",
    )
    p_hook.add_argument("--url", default=None, help="Gate server URL (or YESNO_URL env var).")
    p_hook.add_argument("--token", default=None, help="Gate session token (or YESNO_TOKEN).")
    p_hook.add_argument("--session-file", default=None, help="Path to yesno session.json.")
    p_hook.add_argument(
        "--timeout",
        type=float,
        default=_env_float("YESNO_TIMEOUT", 60.0),
        help="Fail-closed approval timeout in seconds (default: 60).",
    )
    p_hook.add_argument(
        "--standalone",
        action="store_true",
        help="Spin up an ephemeral local gate server if no persistent gate is running.",
    )
    p_hook.add_argument("--host", default="127.0.0.1", help="Bind host for --standalone mode.")
    p_hook.add_argument("--port", type=int, default=0, help="Bind port for --standalone mode.")
    p_hook.add_argument("--public-url", default=os.environ.get("YESNO_PUBLIC_URL"))
    p_hook.add_argument(
        "--audit-log",
        default=os.environ.get("YESNO_AUDIT_LOG", DEFAULT_AUDIT_LOG),
    )
    p_hook.add_argument(
        "--only-risky",
        action="store_true",
        help="Auto-allow low-risk commands and gate medium/high/critical actions only.",
    )
    p_hook.add_argument("--no-qr", action="store_true")

    # --- mcp (Pure-stdlib JSON-RPC 2.0 stdio MCP server) ---
    p_mcp = sub.add_parser(
        "mcp",
        help="Run pure-stdlib JSON-RPC 2.0 stdio MCP server (tool: request_human_approval).",
    )
    p_mcp.add_argument("--url", default=None, help="Connect to an existing gate server URL.")
    p_mcp.add_argument("--token", default=None, help="Token for existing gate server.")
    p_mcp.add_argument("--session-file", default=None, help="Path to yesno session.json.")
    p_mcp.add_argument(
        "--timeout",
        type=float,
        default=_env_float("YESNO_TIMEOUT", 60.0),
        help="Default fail-closed timeout in seconds (default: 60).",
    )
    p_mcp.add_argument(
        "--host",
        default=os.environ.get("YESNO_HOST", "127.0.0.1"),
        help="Bind host for embedded gate server (default: 127.0.0.1).",
    )
    p_mcp.add_argument("--port", type=int, default=0, help="Port for embedded gate server.")
    p_mcp.add_argument("--public-url", default=os.environ.get("YESNO_PUBLIC_URL"))
    p_mcp.add_argument(
        "--audit-log",
        default=os.environ.get("YESNO_AUDIT_LOG", DEFAULT_AUDIT_LOG),
    )
    p_mcp.add_argument(
        "--embedded",
        action="store_true",
        help="Force an embedded local gate server even if YESNO_URL/YESNO_TOKEN are set.",
    )
    p_mcp.add_argument("--no-qr", action="store_true")

    # --- ask (Direct shell approval check) ---
    p_ask = sub.add_parser("ask", help="Request 1-tap approval for a shell command from scripts.")
    p_ask.add_argument("action", nargs="+", help="Command or action text to approve.")
    p_ask.add_argument("--summary", default="", help="Human-readable summary.")
    p_ask.add_argument("--tool", default="shell", help="Tool label (default: shell).")
    p_ask.add_argument("--risk", choices=["low", "medium", "high", "critical"], default=None)
    p_ask.add_argument("--url", default=None)
    p_ask.add_argument("--token", default=None)
    p_ask.add_argument("--session-file", default=None)
    p_ask.add_argument("--timeout", type=float, default=_env_float("YESNO_TIMEOUT", 60.0))

    # --- poll (Legacy Live YES/NO Poll Mode) ---
    p_poll = sub.add_parser("poll", help="Start live synchronized YES/NO poll mode.")
    p_poll.add_argument(
        "--host",
        default=os.environ.get("YESNO_HOST", "127.0.0.1"),
        help="Bind host (default: 127.0.0.1; pass 0.0.0.0 for LAN access).",
    )
    p_poll.add_argument("--port", type=int, default=_env_int("YESNO_PORT", 8765))
    p_poll.add_argument("--question", default="YES or NO?", help="Poll headline question.")
    p_poll.add_argument(
        "--admin-token",
        default=os.environ.get("YESNO_ADMIN_TOKEN"),
        help="Admin reset token (default: cryptographically random 192-bit token).",
    )
    p_poll.add_argument(
        "--audit-log",
        default=os.environ.get("YESNO_AUDIT_LOG", DEFAULT_AUDIT_LOG),
    )
    p_poll.add_argument("--public-url", default=os.environ.get("YESNO_PUBLIC_URL"))
    p_poll.add_argument("--no-qr", action="store_true")

    # --- audit (Inspect JSONL audit trail) ---
    p_audit = sub.add_parser("audit", help="Display recent structured JSONL audit log entries.")
    p_audit.add_argument(
        "--audit-log",
        default=os.environ.get("YESNO_AUDIT_LOG", DEFAULT_AUDIT_LOG),
    )
    p_audit.add_argument("--limit", type=int, default=20)
    p_audit.add_argument("--json", action="store_true", dest="as_json")

    return parser


def _install_signal_handlers(server: YesNoServer) -> None:
    def _handle(_signum: int, _frame: object) -> None:
        server.stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle)
        except (ValueError, OSError):
            pass


def _cmd_serve(args: argparse.Namespace) -> int:
    server = YesNoServer(
        host=args.host,
        port=args.port,
        mode="gate",
        token=args.token,
        default_timeout_s=args.timeout,
        audit_log=args.audit_log,
        public_url=args.public_url,
    )
    if not args.no_session_file and args.session_file:
        write_session_file(
            Path(args.session_file),
            url=server.local_base_url,
            token=server.session_token,
            mode="gate",
        )

    err = sys.stderr
    err.write(f"yesno v{__version__} // 1-Tap Mobile HITL Approval Gate\n")
    err.write(f"  Bind address : http://{server.host}:{server.port}\n")
    err.write(f"  Mobile URL   : {server.pairing_url}\n")
    err.write(f"  Timeout      : {args.timeout:.0f}s (fail-closed -> DENY)\n")
    err.write(f"  Audit log    : {args.audit_log}\n")
    err.write(
        f"  Hook/CLI env : export YESNO_URL={server.local_base_url} "
        f"YESNO_TOKEN={server.session_token}\n"
    )
    if not args.no_qr:
        err.write("\n" + encode_qr(server.pairing_url).render_terminal() + "\n")
    err.flush()

    _install_signal_handlers(server)
    server.serve_forever()
    return 0


def _cmd_poll(args: argparse.Namespace) -> int:
    server = YesNoServer(
        host=args.host,
        port=args.port,
        mode="poll",
        admin_token=args.admin_token,
        question=args.question,
        audit_log=args.audit_log,
        public_url=args.public_url,
    )
    err = sys.stderr
    err.write(f"yesno v{__version__} // Live YES/NO Poll Mode\n")
    err.write(f"  Bind address : http://{server.host}:{server.port}\n")
    err.write(f"  Poll URL     : {server.pairing_url}\n")
    err.write(f"  Admin URL    : {server.poll_admin_url}\n")
    err.write(f"  Audit log    : {args.audit_log}\n")
    if not args.no_qr:
        err.write("\n" + encode_qr(server.pairing_url).render_terminal() + "\n")
    err.flush()

    _install_signal_handlers(server)
    server.serve_forever()
    return 0


def _cmd_ask(args: argparse.Namespace) -> int:
    cmd_text = " ".join(args.action).strip()
    url, token = resolve_connection(
        url=args.url,
        token=args.token,
        session_file=args.session_file,
    )
    if not url or not token:
        sys.stderr.write(
            "[yesno ask] Gate not configured (run `yesno serve` or set YESNO_URL/YESNO_TOKEN).\n"
        )
        return 2
    decision = request_approval_remote(
        base_url=url,
        token=token,
        command=cmd_text,
        tool_name=args.tool,
        summary=args.summary,
        cwd=os.getcwd(),
        source="cli",
        risk=args.risk,
        timeout_s=args.timeout,
    )
    sys.stdout.write(json.dumps(decision.to_dict(), ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0 if decision.approved else 2


def _cmd_audit(args: argparse.Namespace) -> int:
    logger = AuditLogger(args.audit_log)
    entries = logger.read_recent(limit=args.limit)
    if args.as_json:
        sys.stdout.write(json.dumps(entries, ensure_ascii=False, indent=2) + "\n")
        return 0
    if not entries:
        sys.stdout.write(f"No audit entries found at {args.audit_log}\n")
        return 0
    for item in entries:
        ts = item.get("ts", "")
        event = item.get("event", "")
        decision = item.get("decision", "")
        cmd = item.get("command", item.get("reason", ""))
        sys.stdout.write(f"{ts}  {event:<18}  {decision:<9}  {cmd}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "serve":
        return _cmd_serve(args)
    if args.command == "poll":
        return _cmd_poll(args)
    if args.command == "hook":
        return run_hook(
            url=args.url,
            token=args.token,
            session_file=args.session_file,
            timeout_s=args.timeout,
            standalone=args.standalone,
            host=args.host,
            port=args.port,
            public_url=args.public_url,
            audit_log=args.audit_log,
            only_risky=args.only_risky,
            show_qr=not args.no_qr,
        )
    if args.command == "mcp":
        mcp = StdioMCPServer(
            url=args.url,
            token=args.token,
            session_file=args.session_file,
            timeout_s=args.timeout,
            host=args.host,
            port=args.port,
            public_url=args.public_url,
            audit_log=args.audit_log,
            show_qr=not args.no_qr,
            embedded=True if args.embedded else None,
        )
        return mcp.serve_forever()
    if args.command == "ask":
        return _cmd_ask(args)
    if args.command == "audit":
        return _cmd_audit(args)

    parser.print_help(sys.stderr)
    return 2
