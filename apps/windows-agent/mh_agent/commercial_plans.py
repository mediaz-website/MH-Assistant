"""Phase 09 Commercial Plans, Razorpay Billing & Entitlements."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CommercialPlan:
    plan_id: str  # free_trial | paid | pro
    title: str
    price_inr: int
    billing_cycle: str
    max_devices: int
    ai_calls_per_day: int
    multi_agent_enabled: bool
    remote_full_control: bool
    highlights: tuple[str, ...]


COMMERCIAL_PLANS: dict[str, CommercialPlan] = {
    "free_trial": CommercialPlan(
        plan_id="free_trial",
        title="Free Trial (Local-First)",
        price_inr=0,
        billing_cycle="14 days",
        max_devices=1,
        ai_calls_per_day=20,
        multi_agent_enabled=False,
        remote_full_control=False,
        highlights=("Fast Local Engine", "20 AI tasks/day", "1 Device pairing"),
    ),
    "paid": CommercialPlan(
        plan_id="paid",
        title="Paid (Full Control + AI)",
        price_inr=499,
        billing_cycle="monthly",
        max_devices=3,
        ai_calls_per_day=250,
        multi_agent_enabled=True,
        remote_full_control=True,
        highlights=("Full Remote Control", "250 AI tasks/day", "Up to 3 Devices"),
    ),
    "pro": CommercialPlan(
        plan_id="pro",
        title="Pro (Multi-Agent Expert)",
        price_inr=1299,
        billing_cycle="monthly",
        max_devices=10,
        ai_calls_per_day=2000,
        multi_agent_enabled=True,
        remote_full_control=True,
        highlights=("6 Parallel Specialists", "2000 AI tasks/day", "Up to 10 Devices & Audit"),
    ),
}


@dataclass
class RazorpayOrder:
    order_id: str
    customer_id: str
    plan_id: str
    amount_paise: int
    currency: str = "INR"
    payment_method: str = "upi"  # upi | card | netbanking
    status: str = "created"  # created | paid | failed | cancelled
    payment_id: str = ""
    invoice_id: str = ""
    created_at: float = field(default_factory=time.time)


class RazorpayBillingService:
    """Manages Free Trial / Paid / Pro subscriptions and Razorpay order verification."""

    def __init__(self, key_secret: str | None = None) -> None:
        env_secret = os.environ.get("RAZORPAY_KEY_SECRET", "").strip()
        self._key_secret = key_secret or env_secret or secrets.token_urlsafe(24)
        self.orders: dict[str, RazorpayOrder] = {}
        self.subscriptions: dict[str, dict[str, Any]] = {}

    def create_order(self, customer_id: str, plan_id: str, payment_method: str = "upi") -> RazorpayOrder:
        plan = COMMERCIAL_PLANS.get(plan_id)
        if plan is None:
            raise ValueError(f"Unknown plan: {plan_id}")
        order_id = f"order_{uuid.uuid4().hex[:14]}"
        order = RazorpayOrder(
            order_id=order_id,
            customer_id=customer_id,
            plan_id=plan_id,
            amount_paise=plan.price_inr * 100,
            payment_method=payment_method,
        )
        self.orders[order_id] = order
        return order

    def compute_signature(self, order_id: str, payment_id: str) -> str:
        msg = f"{order_id}|{payment_id}".encode("utf-8")
        return hmac.new(self._key_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def verify_and_activate(
        self,
        order_id: str,
        payment_id: str,
        signature: str,
    ) -> dict[str, Any]:
        order = self.orders.get(order_id)
        if order is None:
            raise ValueError("Order not found.")
        expected = self.compute_signature(order_id, payment_id)
        if not hmac.compare_digest(expected, signature):
            order.status = "failed"
            raise PermissionError("Razorpay payment signature verification failed.")

        order.status = "paid"
        order.payment_id = payment_id
        order.invoice_id = f"INV-{uuid.uuid4().hex[:8].upper()}"
        sub = {
            "customer_id": order.customer_id,
            "plan_id": order.plan_id,
            "status": "active",
            "payment_method": order.payment_method,
            "invoice_id": order.invoice_id,
            "activated_at": time.time(),
        }
        self.subscriptions[order.customer_id] = sub
        return sub

    def activate_free_trial(self, customer_id: str) -> dict[str, Any]:
        sub = {
            "customer_id": customer_id,
            "plan_id": "free_trial",
            "status": "active",
            "payment_method": "none",
            "invoice_id": "",
            "activated_at": time.time(),
        }
        self.subscriptions[customer_id] = sub
        return sub
