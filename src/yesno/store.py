"""Thread-safe state stores for the HITL Approval Gate and Live YES/NO Poll mode."""

from __future__ import annotations

import queue
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from yesno.audit import AuditLogger, utc_now_iso

VALID_RISKS = frozenset({"low", "medium", "high", "critical"})

_CRITICAL_PATTERNS = (
    re.compile(r"\brm\s+-[^\n]*r[^\n]*f\b", re.IGNORECASE),
    re.compile(r"\brm\s+-[^\n]*f[^\n]*r\b", re.IGNORECASE),
    re.compile(r"\bgit\s+push\b[^\n]*(--force|--force-with-lease|-f\b)", re.IGNORECASE),
    re.compile(r"\b(drop\s+table|drop\s+database|truncate\s+table)\b", re.IGNORECASE),
    re.compile(r"\b(mkfs|dd\s+if=|shutdown|reboot)\b", re.IGNORECASE),
    re.compile(r"(curl|wget)\b[^\n]*\|\s*(ba|z|da)?sh\b", re.IGNORECASE),
    re.compile(r"\b(terraform\s+destroy|kubectl\s+delete)\b", re.IGNORECASE),
    re.compile(r"\bchmod\s+-?R?\s*777\b", re.IGNORECASE),
)

_HIGH_PATTERNS = (
    re.compile(r"\bsudo\b", re.IGNORECASE),
    re.compile(r"\b(rm\s+|unlink\s+|git\s+reset\s+--hard|git\s+clean\s+-)", re.IGNORECASE),
    re.compile(r"\b(docker\s+rm|docker\s+rmi|docker\s+system\s+prune)\b", re.IGNORECASE),
    re.compile(
        r"\b(npm\s+publish|twine\s+upload|gh\s+pr\s+merge|gh\s+repo\s+delete)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(kill\s+-9|killall|pkill)\b", re.IGNORECASE),
    re.compile(r"\b(DELETE\s+FROM|ALTER\s+TABLE)\b", re.IGNORECASE),
)

_MEDIUM_PATTERNS = (
    re.compile(
        r"\b(git\s+push|git\s+commit|pip\s+install|npm\s+install|apt(-get)?\s+install)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(mv\s+|cp\s+-r|chmod\s+|chown\s+|curl\s+|wget\s+)\b", re.IGNORECASE),
)


def classify_risk(command: str = "", tool_name: str = "", diff: str = "") -> str:
    """Heuristically classify action risk level for mobile visual urgency."""
    combined = f"{command}\n{diff}"
    for pattern in _CRITICAL_PATTERNS:
        if pattern.search(combined):
            return "critical"
    for pattern in _HIGH_PATTERNS:
        if pattern.search(combined):
            return "high"
    for pattern in _MEDIUM_PATTERNS:
        if pattern.search(combined):
            return "medium"
    if tool_name.lower() in {"write", "edit", "multiedit", "notebookedit"}:
        return "medium"
    return "low"


@dataclass
class ApprovalRequest:
    """Single pending or resolved human-in-the-loop approval request."""

    request_id: str
    nonce: str
    tool_name: str
    command: str
    summary: str
    diff: str
    cwd: str
    source: str
    risk: str
    timeout_s: float
    created_mono: float
    expires_mono: float
    created_at: str
    expires_at: str
    expires_at_ms: int
    status: str = "pending"
    decision_reason: str = ""
    decided_at: str | None = None
    decided_by: str | None = None
    latency_ms: int | None = None

    @property
    def is_approved(self) -> bool:
        """Fail-closed check: ONLY explicit 'approved' status grants permission."""
        return self.status == "approved"

    def to_dict(self, *, include_nonce: bool = False) -> dict[str, Any]:
        remaining_ms = max(0, int((self.expires_mono - time.monotonic()) * 1000))
        payload: dict[str, Any] = {
            "request_id": self.request_id,
            "tool_name": self.tool_name,
            "command": self.command,
            "summary": self.summary,
            "diff": self.diff,
            "cwd": self.cwd,
            "source": self.source,
            "risk": self.risk,
            "timeout_s": self.timeout_s,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "expires_at_ms": self.expires_at_ms,
            "remaining_ms": remaining_ms if self.status == "pending" else 0,
            "status": self.status,
            "approved": self.is_approved,
            "decision": (
                "approved"
                if self.is_approved
                else ("pending" if self.status == "pending" else "denied")
            ),
            "reason": self.decision_reason,
            "decided_at": self.decided_at,
            "decided_by": self.decided_by,
            "latency_ms": self.latency_ms,
        }
        if include_nonce and self.status == "pending":
            payload["nonce"] = self.nonce
        return payload


@dataclass
class _SSEHub:
    """Non-blocking fan-out pub/sub hub for Server-Sent Events clients."""

    _lock: threading.Lock = field(default_factory=threading.Lock)
    _subscribers: set[queue.Queue[tuple[str, dict[str, Any]]]] = field(default_factory=set)

    def subscribe(self) -> queue.Queue[tuple[str, dict[str, Any]]]:
        q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue(maxsize=128)
        with self._lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[tuple[str, dict[str, Any]]]) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def publish(self, event: str, data: dict[str, Any]) -> None:
        with self._lock:
            subscribers = tuple(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait((event, data))
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait((event, data))
                except queue.Full:
                    pass


class ApprovalStore:
    """Fail-closed thread-safe store managing HITL approval requests."""

    def __init__(
        self,
        *,
        default_timeout_s: float = 60.0,
        audit_logger: AuditLogger | None = None,
        max_history: int = 200,
    ) -> None:
        self.default_timeout_s = max(0.05, float(default_timeout_s))
        self.audit = audit_logger or AuditLogger(None)
        self._max_history = max_history
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._requests: dict[str, ApprovalRequest] = {}
        self._order: list[str] = []
        self._closed = False
        self.hub = _SSEHub()

    def create_request(
        self,
        *,
        command: str,
        tool_name: str = "shell",
        summary: str = "",
        diff: str = "",
        cwd: str = "",
        source: str = "api",
        risk: str | None = None,
        timeout_s: float | None = None,
    ) -> ApprovalRequest:
        effective_timeout = (
            self.default_timeout_s
            if timeout_s is None
            else max(0.05, min(float(timeout_s), 3600.0))
        )
        norm_risk = (risk or "").strip().lower()
        if norm_risk not in VALID_RISKS:
            norm_risk = classify_risk(command=command, tool_name=tool_name, diff=diff)

        now_utc = datetime.now(UTC)
        exp_utc = now_utc + timedelta(seconds=effective_timeout)
        now_mono = time.monotonic()

        req = ApprovalRequest(
            request_id=f"req_{secrets.token_hex(8)}",
            nonce=secrets.token_urlsafe(16),
            tool_name=tool_name.strip() or "shell",
            command=command,
            summary=summary.strip(),
            diff=diff,
            cwd=cwd.strip(),
            source=source.strip() or "api",
            risk=norm_risk,
            timeout_s=effective_timeout,
            created_mono=now_mono,
            expires_mono=now_mono + effective_timeout,
            created_at=now_utc.isoformat(timespec="milliseconds"),
            expires_at=exp_utc.isoformat(timespec="milliseconds"),
            expires_at_ms=int(exp_utc.timestamp() * 1000),
        )

        with self._cond:
            self._expire_stale_locked()
            self._requests[req.request_id] = req
            self._order.append(req.request_id)
            self._trim_history_locked()
            self._cond.notify_all()

        self.audit.log(
            "approval_requested",
            request_id=req.request_id,
            source=req.source,
            tool_name=req.tool_name,
            command=req.command,
            summary=req.summary,
            risk=req.risk,
            cwd=req.cwd,
            timeout_s=req.timeout_s,
        )
        self.hub.publish("request_created", req.to_dict(include_nonce=True))
        return req

    def _expire_stale_locked(self) -> list[ApprovalRequest]:
        """Transition any expired pending requests to timed_out (fail-closed)."""
        now_mono = time.monotonic()
        expired: list[ApprovalRequest] = []
        for req in self._requests.values():
            if req.status == "pending" and now_mono >= req.expires_mono:
                req.status = "timed_out"
                req.decision_reason = "timeout_fail_closed"
                req.decided_at = utc_now_iso()
                req.decided_by = "timeout"
                req.latency_ms = max(0, int((now_mono - req.created_mono) * 1000))
                expired.append(req)
        return expired

    def _emit_resolved(self, req: ApprovalRequest) -> None:
        self.audit.log(
            "approval_decided",
            request_id=req.request_id,
            source=req.source,
            tool_name=req.tool_name,
            command=req.command,
            summary=req.summary,
            risk=req.risk,
            cwd=req.cwd,
            decision="approved" if req.is_approved else "denied",
            status=req.status,
            reason=req.decision_reason,
            actor=req.decided_by or "system",
            latency_ms=req.latency_ms,
            timeout_s=req.timeout_s,
        )
        self.hub.publish("request_resolved", req.to_dict(include_nonce=False))

    def _trim_history_locked(self) -> None:
        completed = [rid for rid in self._order if self._requests[rid].status != "pending"]
        excess = len(completed) - self._max_history
        if excess > 0:
            to_drop = set(completed[:excess])
            for rid in to_drop:
                self._requests.pop(rid, None)
            self._order = [rid for rid in self._order if rid not in to_drop]

    def get(self, request_id: str) -> ApprovalRequest | None:
        expired: list[ApprovalRequest] = []
        with self._cond:
            expired = self._expire_stale_locked()
            req = self._requests.get(request_id)
        for item in expired:
            self._emit_resolved(item)
        return req

    def list_snapshot(self, *, include_nonce: bool = False) -> dict[str, Any]:
        expired: list[ApprovalRequest] = []
        with self._cond:
            expired = self._expire_stale_locked()
            pending: list[dict[str, Any]] = []
            history: list[dict[str, Any]] = []
            for rid in reversed(self._order):
                req = self._requests[rid]
                if req.status == "pending":
                    pending.append(req.to_dict(include_nonce=include_nonce))
                else:
                    history.append(req.to_dict(include_nonce=False))
        for item in expired:
            self._emit_resolved(item)
        return {
            "pending": pending,
            "history": history[:50],
            "server_time_ms": int(time.time() * 1000),
        }

    def decide(
        self,
        request_id: str,
        *,
        approved: bool,
        nonce: str,
        reason: str = "",
        actor: str = "mobile",
    ) -> tuple[bool, str, ApprovalRequest | None]:
        """Apply a single-use human decision to a pending request."""
        resolved_expired: list[ApprovalRequest] = []
        decided_req: ApprovalRequest | None = None
        outcome: tuple[bool, str, ApprovalRequest | None]

        with self._cond:
            resolved_expired = self._expire_stale_locked()
            req = self._requests.get(request_id)
            if req is None:
                outcome = (False, "not_found", None)
            elif req.status == "timed_out":
                outcome = (False, "expired", req)
            elif req.status != "pending":
                outcome = (False, "already_decided", req)
            elif not nonce or not secrets.compare_digest(req.nonce, nonce):
                self.audit.log(
                    "auth_rejected",
                    request_id=request_id,
                    reason="invalid_nonce",
                    actor=actor,
                )
                outcome = (False, "invalid_nonce", None)
            else:
                now_mono = time.monotonic()
                req.status = "approved" if approved else "denied"
                req.decision_reason = reason.strip() or (
                    "approved_by_human" if approved else "denied_by_human"
                )
                req.decided_at = utc_now_iso()
                req.decided_by = actor
                req.latency_ms = max(0, int((now_mono - req.created_mono) * 1000))
                decided_req = req
                self._cond.notify_all()
                outcome = (True, "ok", req)

        for item in resolved_expired:
            self._emit_resolved(item)
        if decided_req is not None:
            self._emit_resolved(decided_req)
        return outcome

    def wait_for_decision(
        self,
        request_id: str,
        *,
        max_wait_s: float | None = None,
    ) -> ApprovalRequest | None:
        """Block until the request is decided or expires (always fail-closed)."""
        newly_resolved: list[ApprovalRequest] = []
        with self._cond:
            req = self._requests.get(request_id)
            if req is None:
                return None

            deadline = req.expires_mono
            if max_wait_s is not None:
                deadline = min(deadline, time.monotonic() + max(0.05, float(max_wait_s)))

            while req.status == "pending" and not self._closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(timeout=min(remaining, 0.25))

            if req.status == "pending":
                now_mono = time.monotonic()
                if self._closed:
                    req.status = "denied"
                    req.decision_reason = "server_shutdown_fail_closed"
                    req.decided_by = "shutdown"
                elif now_mono >= req.expires_mono:
                    req.status = "timed_out"
                    req.decision_reason = "timeout_fail_closed"
                    req.decided_by = "timeout"
                else:
                    req.status = "timed_out"
                    req.decision_reason = "wait_timeout_fail_closed"
                    req.decided_by = "timeout"
                req.decided_at = utc_now_iso()
                req.latency_ms = max(0, int((now_mono - req.created_mono) * 1000))
                newly_resolved.append(req)
                self._cond.notify_all()

        for item in newly_resolved:
            self._emit_resolved(item)
        return req

    def close(self) -> None:
        """Fail-close all pending requests on server shutdown."""
        closed_items: list[ApprovalRequest] = []
        with self._cond:
            self._closed = True
            now_mono = time.monotonic()
            for req in self._requests.values():
                if req.status == "pending":
                    req.status = "denied"
                    req.decision_reason = "server_shutdown_fail_closed"
                    req.decided_at = utc_now_iso()
                    req.decided_by = "shutdown"
                    req.latency_ms = max(0, int((now_mono - req.created_mono) * 1000))
                    closed_items.append(req)
            self._cond.notify_all()
        for item in closed_items:
            self._emit_resolved(item)


class PollStore:
    """Server-authoritative atomic YES/NO live poll store (legacy voting mode)."""

    def __init__(
        self,
        *,
        question: str = "YES or NO?",
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.question = question.strip() or "YES or NO?"
        self.audit = audit_logger or AuditLogger(None)
        self._lock = threading.Lock()
        self._yes_count = 0
        self._no_count = 0
        self._updated_at = utc_now_iso()
        self.hub = _SSEHub()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "yes": self._yes_count,
            "no": self._no_count,
            "total": self._yes_count + self._no_count,
            "updated_at": self._updated_at,
        }

    def vote(self, choice: str) -> dict[str, Any]:
        """Atomically increment yes or no count on the server (never trusts client counts)."""
        normalized = choice.strip().lower()
        if normalized not in {"yes", "no"}:
            raise ValueError("choice must be 'yes' or 'no'")
        with self._lock:
            if normalized == "yes":
                self._yes_count += 1
            else:
                self._no_count += 1
            self._updated_at = utc_now_iso()
            snap = self._snapshot_locked()
        self.hub.publish("poll_update", snap)
        return snap

    def reset(self, *, actor: str = "admin") -> dict[str, Any]:
        """Reset both counts atomically (caller must have validated admin token)."""
        with self._lock:
            prev_yes = self._yes_count
            prev_no = self._no_count
            self._yes_count = 0
            self._no_count = 0
            self._updated_at = utc_now_iso()
            snap = self._snapshot_locked()
        self.audit.log(
            "poll_reset",
            actor=actor,
            previous_yes=prev_yes,
            previous_no=prev_no,
        )
        self.hub.publish("poll_update", snap)
        return snap
