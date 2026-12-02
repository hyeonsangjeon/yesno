# yesno

**1-tap mobile human-in-the-loop (HITL) approval gate for coding agents — plus live YES/NO polls.**

[![CI](https://github.com/hyeonsangjeon/yesno/actions/workflows/ci.yml/badge.svg)](https://github.com/hyeonsangjeon/yesno/actions/workflows/ci.yml)
[![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue.svg)](pyproject.toml)
[![Zero Runtime Deps](https://img.shields.io/badge/dependencies-zero%20(stdlib)-10b981.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-slate.svg)](LICENSE)

**English** | [한국어](README.ko.md)

![yesno 1-Tap Mobile HITL Approval Gate](docs/assets/yesno-hitl-demo.gif)

Approve or block risky `Bash`, `Edit`, `Write`, or deployment actions from your phone with a single tap. Built on **100% Python standard library** (HTTP + Server-Sent Events, ISO/IEC 18004 QR code generator, and pure-stdlib JSON-RPC 2.0 MCP stdio server) with **fail-closed** timeouts and a structured JSONL audit log.

---

## 1-Minute Quickstart (`uvx` or Docker)

### Option A — Instant run with `uvx` (zero install, zero dependencies)

```bash
# Localhost-only (default: binds 127.0.0.1:8765)
uvx --from git+https://github.com/hyeonsangjeon/yesno yesno serve

# Pair from your phone over LAN / Tailscale (explicit opt-in)
uvx --from git+https://github.com/hyeonsangjeon/yesno yesno serve --host 0.0.0.0
```

Scan the terminal QR code on your phone. Every session mints a fresh 192-bit cryptographic pairing token and single-use approval nonces.

### Option B — 1-Command Docker Compose

```bash
docker compose up --build
# For LAN/Tailscale mobile QR access:
# YESNO_BIND_ADDR=0.0.0.0 YESNO_PUBLIC_URL=http://<LAN-OR-TAILSCALE-IP>:8765 docker compose up --build
```

---

## 3-Line Agent Integrations

### Claude Code `PreToolUse` Hook (`.claude/settings.json`)

```json
{
  "hooks": {
    "PreToolUse": [{ "matcher": "Bash|Edit|Write", "hooks": [{ "type": "command", "command": "yesno hook --timeout 60" }] }]
  }
}
```

- Reads Claude Code's stdin JSON payload, auto-extracts exact shell commands or unified diffs for `Edit`/`Write`, and pauses until you tap **YES** or **NO**.
- Exits **`0`** on explicit approval (pure JSON stdout) and **`2`** on denial, timeout, bad token, or unreachable gate (**strictly fail-closed**).
- Add `--only-risky` to auto-allow low-risk commands while gating `medium`/`high`/`critical` actions.

### Pure-Stdlib MCP Server (`yesno mcp`)

Works with Claude Code, Codex, Cursor, and GitHub Copilot CLI (exposes `request_human_approval`):

```json
{
  "mcpServers": {
    "yesno": { "command": "uvx", "args": ["--from", "git+https://github.com/hyeonsangjeon/yesno", "yesno", "mcp"] }
  }
}
```

- Connects automatically to a running gate when `YESNO_URL` & `YESNO_TOKEN` are set, or spins up an embedded local gate (`127.0.0.1`) with QR pairing printed strictly to `stderr` so `stdout` stays 100% pure JSON-RPC 2.0 (supports both NDJSON and `Content-Length` framing).
- Also ships a portable [`SKILL.md`](SKILL.md) for cross-agent skill installation.

### Direct Shell One-Liner (`yesno ask`)

```bash
yesno ask --summary "Deploy production migration" "alembic upgrade head" && alembic upgrade head
```

---

## Security & Fail-Closed Guarantees

| Property | Behavior |
| :--- | :--- |
| **Default bind** | `127.0.0.1` loopback only (`--host 0.0.0.0` is explicit opt-in) |
| **Authentication** | Cryptographically random 192-bit session token (`Bearer` / `X-YesNo-Token` / `HttpOnly; SameSite=Strict` cookie via `/g/<token>`) |
| **Replay protection** | Single-use per-request cryptographic nonce; replays return `409 Conflict` |
| **Timeout behavior** | Strictly **fail-closed (`DENY`)** on timeout, disconnect, malformed input, or server shutdown |
| **Audit trail** | Append-only structured JSONL (`.yesno/audit.jsonl`), never logs raw tokens or nonces; inspect with `yesno audit` |
| **Offline & HTTPS-safe UI** | Zero external CDN scripts, strict CSP (`default-src 'self'`), relative URLs (works over LAN, Tailscale, Cloudflare Tunnel) |

---

## Live YES/NO Poll Mode (Legacy Mode Preserved)

The original real-time YES/NO audience poll is preserved and hardened (server-authoritative atomic increments, zero external CDN dependencies, random admin reset token instead of hardcoded URLs):

```bash
yesno poll --question "Ship v1.0 today?"
# Backward-compatible entrypoint:
python main.py --question "Ship v1.0 today?"
# Or via Docker Compose profile:
docker compose --profile poll up --build
```

---

## Development & Testing

`yesno` pins Python **3.11 / 3.12** via `uv` (keeping host Python 3.15+ out of the way):

```bash
uv run --python 3.12 ruff check .
uv run --python 3.12 pytest -v
```

## License

[MIT](LICENSE) © 2023–2026 Hyeon Sang Jeon
