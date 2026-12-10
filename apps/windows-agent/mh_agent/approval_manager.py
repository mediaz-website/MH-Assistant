"""Voice-first approval queue & strict confirmation parser (Phase 5)."""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from mh_protocol import ActionRequest


_AFFIRMATIVE_PATTERNS = {
    "yes", "yeah", "yep", "haan", "han", "haanji", "ha", "approve", "approved",
    "confirm", "confirmed", "kar do", "kardo", "allow", "proceed", "ok kar do",
    "thik hai kar do", "theek hai kar do", "bilkul", "yes approve", "haan kar do",
}
_NEGATIVE_PATTERNS = {
    "no", "nope", "nahi", "nahin", "mat karo", "cancel", "deny", "denied",
    "reject", "stop", "ruko", "band karo", "don't", "do not", "no cancel",
}
_AMBIGUOUS_HINTS = {
    "maybe", "perhaps", "shayad", "dekhte", "pata nahi", "wait", "sochne do",
    "hmm", "uh", "um", "kya", "what", "baad mein", "later",
}


def classify_voice_confirmation(utterance: str) -> str:
    """Return 'approve', 'deny', or 'ambiguous'. Never treats ambiguous input as approval."""
    cleaned = re.sub(r"[^\w\s']", " ", utterance.strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return "ambiguous"
    for hint in _AMBIGUOUS_HINTS:
        if re.search(rf"\b{re.escape(hint)}\b", cleaned):
            return "ambiguous"
    if cleaned in _NEGATIVE_PATTERNS or any(
        re.search(rf"\b{re.escape(p)}\b", cleaned) for p in ("nahi", "nahin", "cancel", "deny", "mat karo", "reject", "no")
    ):
        return "deny"
    if cleaned in _AFFIRMATIVE_PATTERNS or any(
        re.search(rf"\b{re.escape(p)}\b", cleaned) for p in ("yes", "haan", "approve", "confirm", "kar do", "kardo", "allow", "proceed")
    ):
        return "approve"
    return "ambiguous"


@dataclass
class PendingApproval:
    """Action-specific pending approval item."""

    approval_id: str
    request: ActionRequest
    summary: str
    reason: str
    risk_level: str
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 90.0)
    status: str = "pending"  # pending | approved | denied | expired | cancelled
    source: str = "voice"
    resolved_by: str = ""

    def to_dict(self) -> dict[str, Any]:
        remaining = max(0, int(self.expires_at - time.time()))
        return {
            "approval_id": self.approval_id,
            "action": self.request.action,
            "params": self.request.params,
            "summary": self.summary,
            "reason": self.reason,
            "risk_level": self.risk_level,
            "status": self.status,
            "remaining_sec": remaining,
            "source": self.source,
            "resolved_by": self.resolved_by,
        }


class ApprovalManager:
    """Tracks pending risky actions requiring explicit voice or owner confirmation."""

    def __init__(self, default_timeout_sec: float = 90.0) -> None:
        self.default_timeout_sec = default_timeout_sec
        self._items: dict[str, PendingApproval] = {}

    def expire_stale(self) -> list[PendingApproval]:
        now = time.time()
        expired: list[PendingApproval] = []
        for item in self._items.values():
            if item.status == "pending" and now >= item.expires_at:
                item.status = "expired"
                expired.append(item)
        return expired

    def create(
        self,
        req: ActionRequest,
        summary: str,
        reason: str,
        risk_level: str = "L2",
        timeout_sec: float | None = None,
        source: str = "voice",
    ) -> PendingApproval:
        self.expire_stale()
        ttl = timeout_sec if timeout_sec is not None else self.default_timeout_sec
        now = time.time()
        item = PendingApproval(
            approval_id=f"apr-{uuid.uuid4().hex[:8]}",
            request=req,
            summary=summary,
            reason=reason,
            risk_level=risk_level,
            created_at=now,
            expires_at=now + ttl,
            status="pending",
            source=source,
        )
        self._items[item.approval_id] = item
        return item

    def list_pending(self) -> list[dict[str, Any]]:
        self.expire_stale()
        return [i.to_dict() for i in self._items.values() if i.status == "pending"]

    def list_all(self, limit: int = 40) -> list[dict[str, Any]]:
        self.expire_stale()
        ordered = sorted(self._items.values(), key=lambda x: x.created_at, reverse=True)
        return [i.to_dict() for i in ordered[:limit]]

    def get_latest_pending(self) -> PendingApproval | None:
        self.expire_stale()
        pending = [i for i in self._items.values() if i.status == "pending"]
        if not pending:
            return None
        return max(pending, key=lambda x: x.created_at)

    def resolve(self, approval_id: str, decision_text: str, resolved_by: str = "voice") -> tuple[str, PendingApproval | None]:
        """Resolve a pending approval via voice/button input.

        Returns tuple (outcome, item) where outcome is:
        'approved' | 'denied' | 'ambiguous' | 'expired' | 'not_found'
        """
        self.expire_stale()
        item = self._items.get(approval_id)
        if item is None:
            return ("not_found", None)
        if item.status != "pending":
            return (item.status, item)

        verdict = classify_voice_confirmation(decision_text)
        if verdict == "approve":
            item.status = "approved"
            item.resolved_by = resolved_by
            return ("approved", item)
        if verdict == "deny":
            item.status = "denied"
            item.resolved_by = resolved_by
            return ("denied", item)
        return ("ambiguous", item)

    def cancel(self, approval_id: str) -> bool:
        item = self._items.get(approval_id)
        if not item or item.status != "pending":
            return False
        item.status = "cancelled"
        item.resolved_by = "cancelled"
        return True
