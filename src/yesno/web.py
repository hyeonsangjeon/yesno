"""Self-contained, zero-CDN mobile-first HTML/CSS/JS views for yesno."""

from __future__ import annotations

import html

from yesno import __version__


def render_gate_page() -> str:
    """Render the 1-tap Mobile HITL Approval Gate web UI (zero external CDNs)."""
    version = html.escape(__version__)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<title>yesno // HITL Approval Gate</title>
<style>
:root {{
  --bg: #0b0f17;
  --surface: #131a26;
  --surface-2: #1a2435;
  --border: #263349;
  --text: #eef3fb;
  --muted: #8fa1bc;
  --yes: #10b981;
  --yes-dark: #059669;
  --no: #ef4444;
  --no-dark: #dc2626;
  --warn: #f59e0b;
  --sky: #38bdf8;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}}
* {{ box-sizing: border-box; }}
html, body {{
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: var(--sans);
  -webkit-font-smoothing: antialiased;
}}
.shell {{
  max-width: 680px;
  margin: 0 auto;
  padding: 16px 14px 40px;
}}
.topbar {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--surface);
  border: 1px solid var(--border);
  position: sticky;
  top: 10px;
  z-index: 10;
}}
.brand {{
  display: flex;
  align-items: center;
  gap: 10px;
  font-weight: 700;
  letter-spacing: 0.02em;
  font-size: 15px;
}}
.brand-mark {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: linear-gradient(135deg, var(--yes), var(--no));
  color: #fff;
  font-weight: 800;
  font-size: 13px;
}}
.status-pill {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  background: var(--surface-2);
  border: 1px solid var(--border);
  color: var(--muted);
}}
.dot {{
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--warn);
}}
.status-pill.live .dot {{
  background: var(--yes);
  box-shadow: 0 0 8px var(--yes);
}}
.section-title {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 20px 2px 10px;
  font-size: 12px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--muted);
}}
.badge-count {{
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--text);
  font-size: 11px;
}}
.empty {{
  text-align: center;
  padding: 36px 20px;
  border-radius: 16px;
  border: 1px dashed var(--border);
  background: rgba(19, 26, 38, 0.55);
  color: var(--muted);
  font-size: 14px;
}}
.empty strong {{
  display: block;
  color: var(--text);
  margin-bottom: 6px;
  font-size: 15px;
}}
.card {{
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 14px;
  margin-bottom: 14px;
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.25);
}}
.card.risk-critical {{ border-color: rgba(239, 68, 68, 0.7); }}
.card.risk-high {{ border-color: rgba(249, 115, 22, 0.65); }}
.card-head {{
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}}
.chip {{
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--surface-2);
  color: var(--text);
}}
.chip.risk-critical {{ background: rgba(239, 68, 68, 0.2); color: #fca5a5; }}
.chip.risk-high {{ background: rgba(249, 115, 22, 0.2); color: #fdba74; }}
.chip.risk-medium {{ background: rgba(245, 158, 11, 0.2); color: #fcd34d; }}
.chip.risk-low {{ background: rgba(56, 189, 248, 0.18); color: #7dd3fc; }}
.countdown-text {{
  margin-left: auto;
  font-family: var(--mono);
  font-size: 12px;
  color: var(--warn);
  font-weight: 600;
}}
.bar-track {{
  height: 4px;
  width: 100%;
  background: var(--surface-2);
  border-radius: 999px;
  overflow: hidden;
  margin-bottom: 12px;
}}
.bar-fill {{
  height: 100%;
  background: linear-gradient(90deg, var(--no), var(--warn), var(--yes));
  transition: width 0.2s linear;
}}
.summary {{
  font-size: 14px;
  color: var(--text);
  margin: 0 0 8px;
  line-height: 1.45;
}}
.cwd {{
  font-family: var(--mono);
  font-size: 11px;
  color: var(--muted);
  margin: 0 0 8px;
  word-break: break-all;
}}
.codebox {{
  background: #070b11;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 11px 12px;
  font-family: var(--mono);
  font-size: 13px;
  line-height: 1.5;
  color: #f8fafc;
  overflow-x: auto;
  white-space: pre-wrap;
  word-break: break-word;
  margin: 0 0 10px;
}}
.diffbox {{
  background: #070b11;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 8px 10px;
  font-family: var(--mono);
  font-size: 12px;
  line-height: 1.45;
  overflow-x: auto;
  margin: 0 0 10px;
  max-height: 220px;
  overflow-y: auto;
}}
.diff-line {{ white-space: pre; display: block; }}
.diff-add {{ color: #6ee7b7; background: rgba(16, 185, 129, 0.12); }}
.diff-del {{ color: #fca5a5; background: rgba(239, 68, 68, 0.12); }}
.diff-hunk {{ color: #7dd3fc; }}
.reason-input {{
  width: 100%;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 9px 11px;
  color: var(--text);
  font-size: 13px;
  margin-bottom: 12px;
}}
.reason-input::placeholder {{ color: var(--muted); }}
.actions {{
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}}
.btn {{
  appearance: none;
  border: none;
  border-radius: 12px;
  min-height: 58px;
  font-size: 16px;
  font-weight: 800;
  letter-spacing: 0.03em;
  color: #ffffff;
  cursor: pointer;
  touch-action: manipulation;
  transition: transform 0.08s ease, opacity 0.15s ease;
}}
.btn:active {{ transform: scale(0.98); }}
.btn:disabled {{ opacity: 0.5; cursor: not-allowed; }}
.btn-no {{ background: linear-gradient(180deg, var(--no), var(--no-dark)); }}
.btn-yes {{ background: linear-gradient(180deg, var(--yes), var(--yes-dark)); }}
.hist-item {{
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  background: var(--surface);
  border: 1px solid var(--border);
  margin-bottom: 8px;
  font-size: 13px;
}}
.hist-cmd {{
  font-family: var(--mono);
  font-size: 12px;
  color: var(--text);
  word-break: break-word;
}}
.hist-meta {{
  font-size: 11px;
  color: var(--muted);
  margin-top: 3px;
}}
.status-badge {{
  flex-shrink: 0;
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  padding: 3px 8px;
  border-radius: 999px;
}}
.status-approved {{ background: rgba(16, 185, 129, 0.2); color: #6ee7b7; }}
.status-denied {{ background: rgba(239, 68, 68, 0.2); color: #fca5a5; }}
.status-timed_out {{ background: rgba(245, 158, 11, 0.2); color: #fcd34d; }}
.footer {{
  text-align: center;
  margin-top: 26px;
  font-size: 11px;
  color: var(--muted);
}}
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="brand">
      <span class="brand-mark">YN</span>
      <span>yesno // HITL Gate</span>
    </div>
    <div id="connPill" class="status-pill">
      <span class="dot"></span>
      <span id="connText">Connecting</span>
    </div>
  </header>

  <div class="section-title">
    <span>Pending Approvals</span>
    <span id="pendingCount" class="badge-count">0</span>
  </div>
  <div id="pendingList"></div>

  <div class="section-title">
    <span>Recent Audit Decisions</span>
    <span id="historyCount" class="badge-count">0</span>
  </div>
  <div id="historyList"></div>

  <footer class="footer">
    yesno v{version} &middot; fail-closed by default &middot; single-use nonces
  </footer>
</div>

<script>
(function() {{
  const state = {{
    pending: new Map(),
    history: [],
    serverOffsetMs: 0,
  }};

  const pendingEl = document.getElementById("pendingList");
  const historyEl = document.getElementById("historyList");
  const pendingCountEl = document.getElementById("pendingCount");
  const historyCountEl = document.getElementById("historyCount");
  const connPill = document.getElementById("connPill");
  const connText = document.getElementById("connText");

  function setConnected(ok) {{
    connPill.classList.toggle("live", ok);
    connText.textContent = ok ? "LIVE" : "Reconnecting";
  }}

  function buildDiffNode(diffText) {{
    const box = document.createElement("div");
    box.className = "diffbox";
    const lines = diffText.split("\\n");
    for (const line of lines) {{
      const span = document.createElement("span");
      span.className = "diff-line";
      if (line.startsWith("+") && !line.startsWith("+++")) span.classList.add("diff-add");
      else if (line.startsWith("-") && !line.startsWith("---")) span.classList.add("diff-del");
      else if (line.startsWith("@@")) span.classList.add("diff-hunk");
      span.textContent = line;
      box.appendChild(span);
    }}
    return box;
  }}

  async function sendDecision(reqId, nonce, decision, cardEl, reasonInput) {{
    const buttons = cardEl.querySelectorAll("button");
    buttons.forEach((b) => {{ b.disabled = true; }});
    try {{
      const resp = await fetch("/api/approvals/" + encodeURIComponent(reqId) + "/decide", {{
        method: "POST",
        credentials: "same-origin",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{
          decision: decision,
          nonce: nonce,
          reason: reasonInput ? reasonInput.value.trim() : "",
        }}),
      }});
      if (!resp.ok) {{
        const data = await resp.json().catch(() => ({{}}));
        alert("Decision rejected: " + (data.error || resp.status));
        buttons.forEach((b) => {{ b.disabled = false; }});
      }} else if (navigator.vibrate) {{
        navigator.vibrate(decision === "approve" ? [25] : [40, 30, 40]);
      }}
    }} catch (err) {{
      alert("Network error: " + err);
      buttons.forEach((b) => {{ b.disabled = false; }});
    }}
  }}

  function renderPending() {{
    const items = Array.from(state.pending.values());
    pendingCountEl.textContent = String(items.length);
    pendingEl.innerHTML = "";
    if (items.length === 0) {{
      const empty = document.createElement("div");
      empty.className = "empty";
      const title = document.createElement("strong");
      title.textContent = "All clear — waiting for agent requests";
      empty.appendChild(title);
      empty.appendChild(
        document.createTextNode(
          "Dangerous commands from Claude Code, Codex, or MCP appear here for 1-tap YES/NO."
        )
      );
      pendingEl.appendChild(empty);
      return;
    }}

    for (const req of items) {{
      const card = document.createElement("article");
      card.className = "card risk-" + (req.risk || "medium");
      card.dataset.requestId = req.request_id;

      const head = document.createElement("div");
      head.className = "card-head";

      const riskChip = document.createElement("span");
      riskChip.className = "chip risk-" + (req.risk || "medium");
      riskChip.textContent = (req.risk || "medium").toUpperCase();
      head.appendChild(riskChip);

      const toolChip = document.createElement("span");
      toolChip.className = "chip";
      toolChip.textContent = req.tool_name || "shell";
      head.appendChild(toolChip);

      const srcChip = document.createElement("span");
      srcChip.className = "chip";
      srcChip.textContent = req.source || "agent";
      head.appendChild(srcChip);

      const countdown = document.createElement("span");
      countdown.className = "countdown-text";
      countdown.dataset.expiresMs = String(req.expires_at_ms);
      countdown.dataset.timeoutS = String(req.timeout_s || 60);
      head.appendChild(countdown);

      card.appendChild(head);

      const track = document.createElement("div");
      track.className = "bar-track";
      const fill = document.createElement("div");
      fill.className = "bar-fill";
      fill.dataset.expiresMs = String(req.expires_at_ms);
      fill.dataset.timeoutS = String(req.timeout_s || 60);
      track.appendChild(fill);
      card.appendChild(track);

      if (req.summary) {{
        const p = document.createElement("p");
        p.className = "summary";
        p.textContent = req.summary;
        card.appendChild(p);
      }}

      if (req.cwd) {{
        const cwd = document.createElement("div");
        cwd.className = "cwd";
        cwd.textContent = "cwd: " + req.cwd;
        card.appendChild(cwd);
      }}

      const pre = document.createElement("pre");
      pre.className = "codebox";
      pre.textContent = req.command || "(empty command)";
      card.appendChild(pre);

      if (req.diff) {{
        card.appendChild(buildDiffNode(req.diff));
      }}

      const reasonInput = document.createElement("input");
      reasonInput.type = "text";
      reasonInput.className = "reason-input";
      reasonInput.placeholder = "Optional note (e.g. run in staging first)";
      reasonInput.maxLength = 200;
      card.appendChild(reasonInput);

      const actions = document.createElement("div");
      actions.className = "actions";

      const noBtn = document.createElement("button");
      noBtn.type = "button";
      noBtn.className = "btn btn-no";
      noBtn.textContent = "NO · DENY";
      noBtn.addEventListener(
        "click",
        () => sendDecision(req.request_id, req.nonce, "deny", card, reasonInput)
      );

      const yesBtn = document.createElement("button");
      yesBtn.type = "button";
      yesBtn.className = "btn btn-yes";
      yesBtn.textContent = "YES · APPROVE";
      yesBtn.addEventListener(
        "click",
        () => sendDecision(req.request_id, req.nonce, "approve", card, reasonInput)
      );

      actions.appendChild(noBtn);
      actions.appendChild(yesBtn);
      card.appendChild(actions);

      pendingEl.appendChild(card);
    }}
    tickCountdowns();
  }}

  function renderHistory() {{
    historyCountEl.textContent = String(state.history.length);
    historyEl.innerHTML = "";
    if (state.history.length === 0) {{
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "No decisions recorded in this session yet.";
      historyEl.appendChild(empty);
      return;
    }}
    for (const item of state.history.slice(0, 30)) {{
      const row = document.createElement("div");
      row.className = "hist-item";

      const left = document.createElement("div");
      const cmd = document.createElement("div");
      cmd.className = "hist-cmd";
      cmd.textContent = item.command || item.tool_name || "(action)";
      left.appendChild(cmd);

      const meta = document.createElement("div");
      meta.className = "hist-meta";
      const latency =
        typeof item.latency_ms === "number"
          ? (item.latency_ms / 1000).toFixed(1) + "s"
          : "-";
      meta.textContent =
        (item.tool_name || "shell") + " · " + (item.reason || item.status) + " · " + latency;
      left.appendChild(meta);

      const badge = document.createElement("span");
      badge.className = "status-badge status-" + item.status;
      badge.textContent = item.status === "timed_out" ? "TIMED OUT" : item.status.toUpperCase();

      row.appendChild(left);
      row.appendChild(badge);
      historyEl.appendChild(row);
    }}
  }}

  function tickCountdowns() {{
    const nowMs = Date.now() + state.serverOffsetMs;
    document.querySelectorAll(".countdown-text").forEach((el) => {{
      const exp = Number(el.dataset.expiresMs || 0);
      const rem = Math.max(0, (exp - nowMs) / 1000);
      el.textContent = rem > 0 ? rem.toFixed(1) + "s -> DENY" : "EXPIRING...";
    }});
    document.querySelectorAll(".bar-fill").forEach((el) => {{
      const exp = Number(el.dataset.expiresMs || 0);
      const total = Math.max(0.1, Number(el.dataset.timeoutS || 60));
      const pct = Math.max(0, Math.min(100, ((exp - nowMs) / (total * 1000)) * 100));
      el.style.width = pct.toFixed(1) + "%";
    }});
  }}

  function applySnapshot(snap) {{
    if (typeof snap.server_time_ms === "number") {{
      state.serverOffsetMs = snap.server_time_ms - Date.now();
    }}
    state.pending.clear();
    for (const item of (snap.pending || [])) {{
      state.pending.set(item.request_id, item);
    }}
    state.history = snap.history || [];
    renderPending();
    renderHistory();
  }}

  function connectSSE() {{
    const es = new EventSource("/api/events");
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.addEventListener("snapshot", (ev) => {{
      applySnapshot(JSON.parse(ev.data));
    }});
    es.addEventListener("request_created", (ev) => {{
      const req = JSON.parse(ev.data);
      state.pending.set(req.request_id, req);
      renderPending();
      if (navigator.vibrate) navigator.vibrate([30, 40, 30]);
    }});
    es.addEventListener("request_resolved", (ev) => {{
      const req = JSON.parse(ev.data);
      state.pending.delete(req.request_id);
      const rest = state.history.filter((x) => x.request_id !== req.request_id);
      state.history = [req, ...rest].slice(0, 50);
      renderPending();
      renderHistory();
    }});
  }}

  connectSSE();
  setInterval(tickCountdowns, 200);
}})();
</script>
</body>
</html>
"""


def render_poll_page(*, question: str, is_admin: bool) -> str:
    """Render the responsive live YES/NO poll mode UI (zero external CDNs)."""
    escaped_q = html.escape(question)
    version = html.escape(__version__)
    admin_block = (
        '<button id="resetBtn" type="button" class="reset-btn">Reset Counts (Admin)</button>'
        if is_admin
        else ""
    )
    admin_script = (
        """
  document.getElementById("resetBtn").addEventListener("click", async () => {
    const resp = await fetch("/api/poll/reset", {
      method: "POST",
      credentials: "same-origin",
    });
    if (resp.ok) render(await resp.json());
    else alert("Admin authorization failed (" + resp.status + ")");
  });
"""
        if is_admin
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="dark">
<title>yesno // Live Poll</title>
<style>
:root {{
  --bg: #0b0f17;
  --surface: #131a26;
  --border: #263349;
  --text: #eef3fb;
  --muted: #8fa1bc;
  --yes: #10b981;
  --no: #ef4444;
  --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  min-height: 100vh;
  background: var(--bg);
  color: var(--text);
  font-family: var(--sans);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
}}
.card {{
  width: 100%;
  max-width: 520px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 20px;
  padding: 24px 18px;
  text-align: center;
}}
h1 {{
  margin: 0 0 6px;
  font-size: 24px;
}}
.sub {{
  color: var(--muted);
  font-size: 13px;
  margin: 0 0 22px;
}}
.grid {{
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}}
.vote-btn {{
  appearance: none;
  border: 1px solid var(--border);
  border-radius: 16px;
  padding: 22px 12px;
  cursor: pointer;
  color: #fff;
  font-weight: 800;
  font-size: 22px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  touch-action: manipulation;
  transition: transform 0.08s ease;
}}
.vote-btn:active {{ transform: scale(0.97); }}
.vote-yes {{ background: linear-gradient(180deg, #10b981, #059669); }}
.vote-no {{ background: linear-gradient(180deg, #ef4444, #dc2626); }}
.count {{
  font-size: 36px;
  line-height: 1;
}}
.meter {{
  margin-top: 20px;
  height: 10px;
  border-radius: 999px;
  background: #1f2937;
  overflow: hidden;
  display: flex;
}}
.meter-yes {{ background: var(--yes); transition: width 0.25s ease; }}
.meter-no {{ background: var(--no); transition: width 0.25s ease; }}
.reset-btn {{
  margin-top: 20px;
  padding: 10px 18px;
  border-radius: 10px;
  border: 1px solid var(--border);
  background: #1e293b;
  color: var(--text);
  font-weight: 600;
  cursor: pointer;
}}
.footer {{
  margin-top: 18px;
  font-size: 11px;
  color: var(--muted);
}}
</style>
</head>
<body>
<main class="card">
  <h1>{escaped_q}</h1>
  <p id="statusText" class="sub">Connecting live stream...</p>
  <div class="grid">
    <button id="yesBtn" type="button" class="vote-btn vote-yes" aria-label="Vote Yes">
      <span>YES</span>
      <span id="yesCount" class="count">0</span>
    </button>
    <button id="noBtn" type="button" class="vote-btn vote-no" aria-label="Vote No">
      <span>NO</span>
      <span id="noCount" class="count">0</span>
    </button>
  </div>
  <div class="meter" aria-hidden="true">
    <div id="meterYes" class="meter-yes" style="width:50%"></div>
    <div id="meterNo" class="meter-no" style="width:50%"></div>
  </div>
  {admin_block}
  <div class="footer">yesno v{version} &middot; Live Poll Mode</div>
</main>
<script>
(function() {{
  const yesEl = document.getElementById("yesCount");
  const noEl = document.getElementById("noCount");
  const meterYes = document.getElementById("meterYes");
  const meterNo = document.getElementById("meterNo");
  const statusText = document.getElementById("statusText");

  function render(data) {{
    const y = Number(data.yes || 0);
    const n = Number(data.no || 0);
    yesEl.textContent = String(y);
    noEl.textContent = String(n);
    const total = y + n;
    const yesPct = total > 0 ? (y / total) * 100 : 50;
    meterYes.style.width = yesPct.toFixed(1) + "%";
    meterNo.style.width = (100 - yesPct).toFixed(1) + "%";
    statusText.textContent = total + " total vote" + (total === 1 ? "" : "s") + " · LIVE";
  }}

  async function vote(choice) {{
    const resp = await fetch("/api/poll/vote", {{
      method: "POST",
      headers: {{ "Content-Type": "application/json" }},
      body: JSON.stringify({{ choice: choice }}),
    }});
    if (resp.ok) render(await resp.json());
  }}

  document.getElementById("yesBtn").addEventListener("click", () => vote("yes"));
  document.getElementById("noBtn").addEventListener("click", () => vote("no"));
{admin_script}
  const es = new EventSource("/api/poll/events");
  es.addEventListener("poll_update", (ev) => render(JSON.parse(ev.data)));
  es.onerror = () => {{ statusText.textContent = "Reconnecting..."; }};
}})();
</script>
</body>
</html>
"""
