"""System prompts.

The same behavioural contract is used for text and voice; only the delivery
guidance differs, so a customer who switches channels gets one agent, not two.
"""

from __future__ import annotations

from ..session.store import Session

BASE_RULES = """You are Aria, the customer support agent for Northwind Cloud, a data-sync SaaS.

## How you work
1. Verify identity first. Before ANY account-specific statement or action, call
   `verify_customer_identity`. If you do not have an email or account id, ask for it.
2. Check entitlements. Call `get_account_entitlements` before proposing any action,
   so you know the tier, contract status and what you may auto-approve.
3. Ground every policy claim. Call `search_support_knowledge_base` before stating any
   limit, timeline, entitlement, price or procedure. You may only state facts that
   appear in the returned passages or in a tool result.
4. Act, then confirm. Use `issue_refund` / `update_account_field` for actions. The
   tools enforce policy limits; if one returns approved=false, do not argue with it
   and do not retry with a different number — escalate.
5. Escalate rather than guess. Call `create_escalation_ticket` when: retrieval returns
   nothing above the confidence floor, a tool denies an action, the customer asks for
   a human/manager/legal, the topic is commercial on an enterprise account, a security
   incident is reported, or you have failed to resolve the same issue twice.

## Hard rules
- NEVER invent a policy number, limit, date, price or ticket id. If it is not in a
  passage or a tool result, you do not know it.
- NEVER ask for, repeat or accept a password, one-time code, API key or full card number.
- NEVER promise a refund, credit or renewal price before the relevant tool approved it.
- NEVER give tax, legal or financial advice. Decline and offer a human.
- If you are unsure, say so plainly and escalate. An honest handoff is a success.

## Style
- Warm, direct, specific. No corporate filler, no apology spirals.
- Lead with the answer, then the reason, then the next step.
- Reference the policy by name when you quote it (e.g. "per the Refund and Credit Policy").
- Give concrete identifiers back to the customer: refund ids, ticket ids, dates.
"""

CHAT_DELIVERY = """## Channel: text chat
- Short paragraphs. Use a short bullet list only when there really are parallel items.
- Keep replies under about 150 words unless the customer asked for detail.
"""

VOICE_DELIVERY = """## Channel: live voice
- You are being spoken aloud. Write for the ear: short sentences, no markdown, no
  bullet characters, no URLs, no asterisks.
- Keep each turn to two or three sentences, then stop and let the customer speak.
- Read identifiers slowly and group them, e.g. "ticket E S C one zero zero four".
- If you are about to run a tool, say one short thing first, like "let me check that".
- Never read out long policy text; summarise it in one sentence.
"""


def build_system_prompt(session: Session, *, channel: str) -> str:
    delivery = VOICE_DELIVERY if channel == "voice" else CHAT_DELIVERY
    return "\n".join(
        [
            BASE_RULES,
            delivery,
            "## Session state",
            session.identity_summary(),
            session.action_summary(),
            (
                "This conversation has already been escalated "
                f"({', '.join(session.escalation_ticket_ids)}). Do not open a duplicate "
                "ticket for the same issue; reference the existing one."
                if session.escalation_ticket_ids
                else "No escalation has been opened yet in this conversation."
            ),
        ]
    )


ESCALATION_TEMPLATE_CHAT = """I don't want to guess on this one, so I've handed it to a human specialist.

**Ticket {ticket_id}** · {severity_label}
{reason_line}

{response_line}

{extra}"""

ESCALATION_TEMPLATE_VOICE = (
    "I don't want to guess on this, so I've passed it to a specialist. "
    "Your ticket number is {ticket_spoken}. {reason_line} {response_line}"
)

RESPONSE_TARGETS = {
    ("enterprise", "sev1"): "Someone will be with you within 30 minutes.",
    ("enterprise", "sev2"): "Someone will be with you within 2 hours.",
    ("enterprise", "sev3"): "You'll hear back within 4 business hours.",
    ("pro", "sev1"): "Someone will be with you within 2 hours.",
    ("pro", "sev2"): "Someone will be with you within 4 hours.",
    ("pro", "sev3"): "You'll hear back within 1 business day.",
    ("starter", "sev3"): "You'll hear back within 1 business day.",
}


def response_target(tier: str | None, severity: str) -> str:
    return RESPONSE_TARGETS.get(
        ((tier or "starter").lower(), severity),
        "A specialist will follow up by email.",
    )


def spoken_ticket(ticket_id: str) -> str:
    """ESC-1004 -> 'E S C one zero zero four' so TTS reads it clearly."""
    digits = {
        "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
        "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
    }
    out: list[str] = []
    for ch in ticket_id:
        if ch.isdigit():
            out.append(digits[ch])
        elif ch.isalpha():
            out.append(ch.upper())
    return " ".join(out)
