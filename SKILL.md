---
name: yesno
description: 1-tap mobile human-in-the-loop (HITL) approval gate for risky shell commands, file edits, and deployments via Claude Code PreToolUse hooks or pure-stdlib MCP (`request_human_approval`). Strictly fail-closed (timeout/deny/error always blocks execution).
license: MIT
metadata:
  version: "1.0.0"
  repository: https://github.com/hyeonsangjeon/yesno
---

# yesno — 1-Tap Mobile HITL Approval Gate

Use `yesno` whenever a coding agent (Claude Code, Codex, Copilot CLI, OpenCode, or any MCP client) is about to run a sensitive, destructive, or irreversible action that requires explicit human sign-off before execution.

## When to invoke `request_human_approval`

Request human approval **before** executing any action that:
- Deletes files or state (`rm -rf`, `git reset --hard`, `git clean -fdx`, `DROP TABLE`, `terraform destroy`, `kubectl delete`)
- Mutates shared or remote state (`git push --force`, `npm publish`, `gh pr merge`, production deploys, database migrations)
- Escalates privilege or runs untrusted remote scripts (`sudo`, `chmod 777`, `curl ... | sh`)
- Touches secrets, credentials, CI workflows, or infrastructure manifests

## Fail-closed rule (non-negotiable)

- Proceed **only** when `approved` is strictly `true` (or `yesno hook` / `yesno ask` exits `0`).
- If `approved` is `false`, `status` is `"denied"` or `"timed_out"`, or the tool/hook errors, **stop immediately** and report the denial/timeout to the user. Never retry silently to bypass a denial or timeout.

## Quick usage

### 1. Start the local mobile gate server

```bash
# Localhost-only (default)
uvx --from git+https://github.com/hyeonsangjeon/yesno yesno serve

# LAN / Tailscale mobile QR pairing (explicit opt-in)
uvx --from git+https://github.com/hyeonsangjeon/yesno yesno serve --host 0.0.0.0
```

Scan the terminal QR code on your phone. Every session generates a fresh cryptographically random bearer/path token and single-use per-request nonces.

### 2. Claude Code `PreToolUse` hook (`.claude/settings.json`)

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash|Edit|Write",
        "hooks": [{ "type": "command", "command": "yesno hook --timeout 60" }]
      }
    ]
  }
}
```

### 3. MCP stdio server (`request_human_approval`)

```json
{
  "mcpServers": {
    "yesno": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/hyeonsangjeon/yesno", "yesno", "mcp"]
    }
  }
}
```

Tool arguments:
- `command` *(required)*: Exact shell command or action string.
- `summary` *(optional)*: One-sentence explanation of why the action is needed.
- `tool_name` *(optional)*: Originating tool (`Bash`, `Edit`, `Deploy`, etc.).
- `diff` *(optional)*: Unified diff or content preview.
- `cwd` *(optional)*: Working directory.
- `risk` *(optional)*: `low` | `medium` | `high` | `critical`.
- `timeout_seconds` *(optional)*: Seconds before fail-closed auto-DENY.

### 4. Inspect structured JSONL audit trail

```bash
yesno audit --limit 20
```
