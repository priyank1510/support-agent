"""The six tools the agent can chain.

A typical resolved turn chains at least three of them:
    verify_customer_identity -> get_account_entitlements
    -> search_support_knowledge_base -> issue_refund | update_account_field
and any unresolved path ends at create_escalation_ticket.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from ..errors import ToolFailed
from .base import ToolContext, ToolRegistry, ToolSpec
from .crm import (
    EDITABLE_FIELDS,
    MAX_AUTO_REFUNDS_PER_YEAR,
    REFUND_BLOCKING_CONTRACT_STATES,
    REFUND_LIMITS_USD,
    get_crm,
)

PUBLIC_TIER = "free"  # tier used for retrieval before identity is verified


# --------------------------------------------------------------------------
# 1. Identity
# --------------------------------------------------------------------------


async def _verify_identity(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    identifier = str(args.get("identifier", "")).strip()
    if not identifier:
        raise ToolFailed(
            "identifier is required",
            user_message="I need the email address or account id on the account.",
        )
    record = get_crm().find(identifier)
    if record is None:
        # Deliberately does not confirm whether the address exists elsewhere.
        return {
            "verified": False,
            "reason": "no_match",
            "message": (
                "No account matched that identifier. Ask the customer to confirm the "
                "email they signed up with, or offer to open an escalation ticket."
            ),
        }

    ctx.session.set_identity(
        customer_id=record["customer_id"],
        name=record["name"],
        tier=record["tier"],
        contract_status=record["contract_status"],
        company=record.get("company", ""),
    )
    return {
        "verified": True,
        "customer_id": record["customer_id"],
        "name": record["name"],
        "company": record.get("company"),
        "tier": record["tier"],
        "contract_status": record["contract_status"],
        "region": record.get("region"),
    }


# --------------------------------------------------------------------------
# 2. Entitlements / subscription + contract status
# --------------------------------------------------------------------------


async def _entitlements(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    customer_id = str(args.get("customer_id") or ctx.session.customer_id or "")
    record = get_crm().get(customer_id)
    if record is None:
        raise ToolFailed(f"unknown customer_id {customer_id!r}")

    tier = record["tier"]
    crm = get_crm()
    used = int(record.get("refunds_last_12mo", 0))
    return {
        "customer_id": record["customer_id"],
        "tier": tier,
        "plan": record["plan"],
        "contract_status": record["contract_status"],
        "seats": record["seats"],
        "mrr_usd": record["mrr_usd"],
        "renewal_date": record.get("renewal_date"),
        "data_region": record.get("data_region"),
        "open_tickets": record.get("open_tickets", []),
        "entitlements": {
            "refund_auto_approve_limit_usd": REFUND_LIMITS_USD[tier],
            "auto_refunds_used_12mo": used,
            "auto_refunds_remaining_12mo": max(
                0, MAX_AUTO_REFUNDS_PER_YEAR[tier] - used
            ),
            "editable_fields": sorted(EDITABLE_FIELDS[tier]),
            "refunds_blocked_by_contract_status": record["contract_status"]
            in REFUND_BLOCKING_CONTRACT_STATES,
            "named_csm": record.get("csm"),
        },
        "recent_charges": record.get("recent_charges", []),
        "prior_refunds": crm.refunds_for(record["customer_id"]),
    }


# --------------------------------------------------------------------------
# 3. Knowledge base (tier-gated RAG)
# --------------------------------------------------------------------------


async def _search_kb(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    query = str(args.get("query", "")).strip()
    if not query:
        raise ToolFailed("query is required")

    tier = ctx.session.tier or PUBLIC_TIER
    outcome = await ctx.retriever.retrieve(query, tier=tier)
    ctx.extras["last_retrieval"] = outcome

    return {
        "query": query,
        "tier_scope_applied": tier,
        "confidence": outcome.confidence.model_dump(),
        "passages": [
            {
                "id": c.id,
                "title": c.title,
                "section": c.section,
                "score": c.score,
                "text": c.text,
            }
            for c in outcome.chunks
            if c.score >= outcome.confidence.floor
        ],
        "note": (
            "No passage cleared the confidence floor. Do not answer from memory — "
            "say you could not find it and escalate."
            if outcome.confidence.verdict == "out_of_scope"
            else "Answer only from these passages and cite the document titles."
        ),
    }


# --------------------------------------------------------------------------
# 4. Refund (deterministic policy enforcement)
# --------------------------------------------------------------------------


async def _issue_refund(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    crm = get_crm()
    customer_id = str(args.get("customer_id") or ctx.session.customer_id or "")
    record = crm.get(customer_id)
    if record is None:
        raise ToolFailed(f"unknown customer_id {customer_id!r}")

    try:
        amount = round(float(args.get("amount_usd", 0)), 2)
    except (TypeError, ValueError) as exc:
        raise ToolFailed("amount_usd must be a number") from exc
    reason = str(args.get("reason", "")).strip() or "customer request"
    charge_id = args.get("charge_id")

    tier = record["tier"]
    limit = REFUND_LIMITS_USD[tier]
    used = int(record.get("refunds_last_12mo", 0))
    remaining = MAX_AUTO_REFUNDS_PER_YEAR[tier] - used

    def denied(code: str, message: str) -> dict[str, Any]:
        return {
            "approved": False,
            "denial_code": code,
            "message": message,
            "requires_human_approval": True,
            "next_step": "Call create_escalation_ticket with this denial reason.",
            "policy": {
                "tier": tier,
                "auto_approve_limit_usd": limit,
                "auto_refunds_remaining_12mo": max(0, remaining),
            },
        }

    if amount <= 0:
        raise ToolFailed("amount_usd must be greater than zero")
    if record.get("open_fraud_flag"):
        return denied("fraud_review", "Account has an open fraud review flag.")
    if record["contract_status"] in REFUND_BLOCKING_CONTRACT_STATES:
        return denied(
            "contract_status",
            f"Contract status is {record['contract_status']}; refunds are blocked "
            "until the account is settled and active.",
        )

    charges = {c["charge_id"]: c for c in record.get("recent_charges", [])}
    charge = charges.get(str(charge_id)) if charge_id else None
    is_duplicate = bool(charge and charge.get("duplicate_of"))

    if charge and amount > float(charge["amount_usd"]):
        return denied(
            "exceeds_charge",
            f"Requested {amount:.2f} exceeds the original charge of "
            f"{float(charge['amount_usd']):.2f}.",
        )

    # Duplicate charges are refunded in full regardless of tier limits.
    if not is_duplicate:
        if limit <= 0:
            return denied(
                "tier_not_eligible",
                f"{tier.title()} accounts have no auto-approve refund allowance.",
            )
        if amount > limit:
            return denied(
                "exceeds_limit",
                f"{amount:.2f} exceeds the {tier} auto-approve limit of {limit:.2f}.",
            )
        if remaining <= 0:
            return denied(
                "quota_exhausted",
                f"The account has already used its {MAX_AUTO_REFUNDS_PER_YEAR[tier]} "
                "auto-approved refunds in the last 12 months.",
            )

    refund = crm.record_refund(
        customer_id=customer_id, amount_usd=amount, charge_id=charge_id, reason=reason
    )
    ctx.session.record_action("refund", refund)
    return {
        "approved": True,
        "duplicate_charge_override": is_duplicate,
        **refund,
        "policy": {"tier": tier, "auto_approve_limit_usd": limit},
    }


# --------------------------------------------------------------------------
# 5. Account field update
# --------------------------------------------------------------------------


async def _update_field(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    crm = get_crm()
    customer_id = str(args.get("customer_id") or ctx.session.customer_id or "")
    record = crm.get(customer_id)
    if record is None:
        raise ToolFailed(f"unknown customer_id {customer_id!r}")

    field = str(args.get("field", "")).strip()
    value = str(args.get("value", "")).strip()
    allowed = EDITABLE_FIELDS[record["tier"]]
    if field not in allowed:
        return {
            "updated": False,
            "reason": "field_not_self_serve",
            "message": (
                f"`{field}` is not editable by support on a {record['tier']} account. "
                f"Editable here: {', '.join(sorted(allowed))}."
            ),
            "requires_human_approval": True,
        }
    if not value:
        raise ToolFailed("value is required")
    if field == "data_region" and record.get("data_region") != value:
        return {
            "updated": False,
            "reason": "migration_required",
            "message": "Changing data region after first sync is a migration project, not a support action.",
            "requires_human_approval": True,
        }

    entry = crm.update_field(customer_id, field, value)
    ctx.session.record_action("update_field", entry)
    return {"updated": True, **entry, "effective": "immediately"}


# --------------------------------------------------------------------------
# 6. Escalation
# --------------------------------------------------------------------------

_SEVERITIES = {"sev1", "sev2", "sev3", "sev4"}


async def _escalate(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    severity = str(args.get("severity", "sev3")).lower().replace("-", "")
    if severity not in _SEVERITIES:
        severity = "sev3"
    customer_id = ctx.session.customer_id or "UNVERIFIED"
    record = get_crm().get(customer_id) if ctx.session.customer_id else None

    ticket = get_crm().create_ticket(
        {
            "customer_id": customer_id,
            "customer_name": ctx.session.customer_name,
            "tier": ctx.session.tier or "unknown",
            "contract_status": ctx.session.contract_status or "unknown",
            "severity": severity,
            "reason": str(args.get("reason", "unspecified")),
            "summary": str(args.get("summary", "")),
            "customer_ask": str(args.get("customer_ask", "")),
            "attempted": str(args.get("attempted", "")),
            "assigned_to": (record or {}).get("csm") or "support-queue",
            "opened_on": date.today().isoformat(),
            "channel": ctx.session.last_channel,
            "session_id": ctx.session.id,
        }
    )
    ctx.session.mark_escalated(ticket["ticket_id"])
    return {
        "created": True,
        **ticket,
        "message": "Tell the customer the ticket id and the response target for their tier.",
    }


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()

    registry.register(
        ToolSpec(
            name="verify_customer_identity",
            label="Verifying account identity",
            description=(
                "Look up a customer by email address or account id and verify their "
                "identity. Must be called before any account-specific action. Returns "
                "tier and contract status."
            ),
            requires_identity=False,
            parameters={
                "type": "object",
                "properties": {
                    "identifier": {
                        "type": "string",
                        "description": "Customer email address or account id (e.g. CUST-10431).",
                    }
                },
                "required": ["identifier"],
                "additionalProperties": False,
            },
            handler=_verify_identity,
        )
    )

    registry.register(
        ToolSpec(
            name="get_account_entitlements",
            label="Checking subscription tier and contract",
            description=(
                "Fetch the verified customer's plan, seats, contract status, renewal "
                "date, recent charges and what the agent is entitled to auto-approve. "
                "Call this before proposing any account action."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "customer_id": {
                        "type": "string",
                        "description": "Verified customer id. Defaults to the session's customer.",
                    }
                },
                "required": [],
                "additionalProperties": False,
            },
            handler=_entitlements,
        )
    )

    registry.register(
        ToolSpec(
            name="search_support_knowledge_base",
            label="Searching the knowledge base",
            description=(
                "Semantic search over Northwind Cloud support policies and "
                "troubleshooting guides, filtered to the customer's tier. ALWAYS call "
                "this before stating any policy, limit, timeline or entitlement. If it "
                "returns no passages above the confidence floor, do not answer from "
                "memory — escalate instead."
            ),
            requires_identity=False,
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "A focused natural-language query, not the raw user message.",
                    }
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            handler=_search_kb,
        )
    )

    registry.register(
        ToolSpec(
            name="issue_refund",
            label="Issuing refund",
            writes=True,
            description=(
                "Issue a refund against a recent charge. Policy limits are enforced "
                "server-side: the call returns approved=false with a denial_code when "
                "the amount, tier, quota or contract status does not permit it."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "customer_id": {"type": "string"},
                    "amount_usd": {"type": "number", "description": "Refund amount in USD."},
                    "charge_id": {
                        "type": "string",
                        "description": "The charge id from get_account_entitlements.recent_charges.",
                    },
                    "reason": {"type": "string"},
                },
                "required": ["amount_usd", "reason"],
                "additionalProperties": False,
            },
            handler=_issue_refund,
        )
    )

    registry.register(
        ToolSpec(
            name="update_account_field",
            label="Updating account",
            writes=True,
            description=(
                "Update one self-serve account field (notification_email, company_name, "
                "timezone, and billing_email / data_region on higher tiers)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "customer_id": {"type": "string"},
                    "field": {
                        "type": "string",
                        "enum": [
                            "notification_email",
                            "billing_email",
                            "company_name",
                            "timezone",
                            "data_region",
                        ],
                    },
                    "value": {"type": "string"},
                },
                "required": ["field", "value"],
                "additionalProperties": False,
            },
            handler=_update_field,
        )
    )

    registry.register(
        ToolSpec(
            name="create_escalation_ticket",
            label="Creating escalation ticket",
            writes=True,
            requires_identity=False,
            description=(
                "Create a structured human-escalation ticket. Call this whenever the "
                "knowledge base cannot support an answer, an action exceeds policy "
                "limits, the customer asks for a human, or the topic is commercial on "
                "an enterprise account."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "reason": {
                        "type": "string",
                        "description": "Why this needs a human, in one short phrase.",
                    },
                    "summary": {"type": "string", "description": "One paragraph of context."},
                    "customer_ask": {"type": "string", "description": "The customer's exact ask."},
                    "attempted": {
                        "type": "string",
                        "description": "What the agent already checked or tried.",
                    },
                    "severity": {"type": "string", "enum": ["sev1", "sev2", "sev3", "sev4"]},
                },
                "required": ["reason", "summary", "customer_ask"],
                "additionalProperties": False,
            },
            handler=_escalate,
        )
    )

    return registry
