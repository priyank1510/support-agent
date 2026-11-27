"""Mock CRM / billing system of record.

Stands in for the three upstream systems a real support agent would call:
identity directory, subscription billing and the ledger. Data lives in
`data/customers.json`; writes are kept in process memory so a demo session can
mutate state and read it back without a database.
"""

from __future__ import annotations

import copy
import json
import threading
from pathlib import Path
from typing import Any

DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "customers.json"

# Deterministic refund ceilings, mirrored from data/policies/refund-policy.md.
# Kept in code so the limit is enforced even if retrieval fails or is tampered with.
REFUND_LIMITS_USD: dict[str, float] = {
    "free": 0.0,
    "starter": 50.0,
    "pro": 200.0,
    "enterprise": 500.0,
}
MAX_AUTO_REFUNDS_PER_YEAR: dict[str, int] = {
    "free": 0,
    "starter": 2,
    "pro": 3,
    "enterprise": 4,
}
EDITABLE_FIELDS: dict[str, set[str]] = {
    "free": {"notification_email", "company_name", "timezone"},
    "starter": {"notification_email", "company_name", "timezone"},
    "pro": {"notification_email", "company_name", "timezone", "billing_email"},
    "enterprise": {
        "notification_email",
        "company_name",
        "timezone",
        "billing_email",
        "data_region",
    },
}
REFUND_BLOCKING_CONTRACT_STATES = {"trial", "past_due", "churned"}


class CRM:
    """In-memory store seeded from disk. Thread-safe for the demo's purposes."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or DATA_PATH
        self._lock = threading.Lock()
        raw = json.loads(self._path.read_text(encoding="utf-8"))
        self._by_id: dict[str, dict[str, Any]] = {
            c["customer_id"]: c for c in raw["customers"]
        }
        self._by_email: dict[str, str] = {
            c["email"].lower(): c["customer_id"] for c in raw["customers"]
        }
        self._refunds: list[dict[str, Any]] = []
        self._tickets: list[dict[str, Any]] = []
        self._audit: list[dict[str, Any]] = []
        self._seq = 1000

    # -- reads ------------------------------------------------------------
    def find(self, identifier: str) -> dict[str, Any] | None:
        key = identifier.strip().lower()
        with self._lock:
            cid = self._by_email.get(key)
            if cid is None and identifier.strip().upper() in self._by_id:
                cid = identifier.strip().upper()
            if cid is None:
                return None
            return copy.deepcopy(self._by_id[cid])

    def get(self, customer_id: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._by_id.get(customer_id.strip().upper())
            return copy.deepcopy(record) if record else None

    def refunds_for(self, customer_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [r for r in self._refunds if r["customer_id"] == customer_id]

    def tickets_for(self, customer_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [t for t in self._tickets if t["customer_id"] == customer_id]

    def audit_log(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._audit)

    # -- writes -----------------------------------------------------------
    def _next(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq}"

    def record_refund(
        self,
        *,
        customer_id: str,
        amount_usd: float,
        charge_id: str | None,
        reason: str,
    ) -> dict[str, Any]:
        with self._lock:
            refund = {
                "refund_id": self._next("RF"),
                "customer_id": customer_id,
                "amount_usd": round(amount_usd, 2),
                "charge_id": charge_id,
                "reason": reason,
                "status": "approved",
                "settles_in": "5-10 business days",
            }
            self._refunds.append(refund)
            record = self._by_id.get(customer_id)
            if record is not None:
                record["refunds_last_12mo"] = int(record.get("refunds_last_12mo", 0)) + 1
            self._audit.append({"action": "refund", **refund})
            return copy.deepcopy(refund)

    def update_field(self, customer_id: str, field: str, value: str) -> dict[str, Any]:
        with self._lock:
            record = self._by_id[customer_id]
            previous = record.get(field)
            record[field] = value
            entry = {
                "action": "update_field",
                "customer_id": customer_id,
                "field": field,
                "previous": previous,
                "value": value,
            }
            self._audit.append(entry)
            return copy.deepcopy(entry)

    def create_ticket(self, ticket: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            ticket = {"ticket_id": self._next("ESC"), **ticket}
            self._tickets.append(ticket)
            self._audit.append({"action": "escalation", **ticket})
            return copy.deepcopy(ticket)


_crm: CRM | None = None


def get_crm() -> CRM:
    global _crm
    if _crm is None:
        _crm = CRM()
    return _crm
