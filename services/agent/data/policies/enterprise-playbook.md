---
id: enterprise-playbook
title: Enterprise Account Playbook
tiers: [enterprise]
owner: customer-success
version: 2026.03
---

# Enterprise Account Playbook

> Tier-restricted. These passages are only retrievable for accounts whose verified
> tier is `enterprise`, which is how the retrieval layer prevents an agent from
> quoting enterprise-only commitments to a Starter customer.

## Named contacts

Every Enterprise account has a named Customer Success Manager and a named Support
Engineer. Both are listed in the CRM record. Commercial questions always route to
the CSM; technical escalations route to the Support Engineer first.

## Goodwill and service credits

An Enterprise CSM may approve a goodwill credit up to **$2,500** per incident
without finance review. The automated agent's own ceiling remains the $500 refund
auto-approve limit in the refund policy — it proposes, the CSM approves.

## Dedicated environments

Enterprise accounts may request a dedicated single-tenant environment. Provisioning
takes 10 business days and carries a platform fee. The agent never quotes this fee;
it routes to the CSM.

## Priority incident handling

During a Sev-1, the Enterprise account receives a dedicated incident channel in
Slack Connect within 15 minutes and a written RCA within 5 business days. The agent
should state these commitments plainly when an Enterprise customer reports an
outage, and open the Sev-1 ticket immediately rather than troubleshooting.

## Renewal motion

The renewal window opens 90 days before term end; the CRM flips `contract_status` to
`renewal_pending` at 45 days. Inside that window the agent must not discuss pricing,
discounts, term length or cancellation — those are CSM-owned, and the agent's job is
to capture the request and hand off with full context.
