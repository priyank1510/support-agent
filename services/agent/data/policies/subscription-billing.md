---
id: subscription-billing
title: Subscription, Billing and Contract Terms
tiers: [all]
owner: billing-ops
version: 2026.02
---

# Subscription, Billing and Contract Terms

## Plans

Northwind Cloud sells four plans. Seat counts are the billable unit on every paid
plan; workspaces are unlimited.

- **Free** — 1 seat, 500 API calls/day, community support only.
- **Starter** — $29/seat/month, 10k API calls/day, email support.
- **Pro** — $79/seat/month, 100k API calls/day, priority email and chat support.
- **Enterprise** — custom pricing, negotiated API limits, named CSM and phone support.

## Billing cycles

Monthly plans are charged on the calendar day the subscription started. Annual plans
are charged once up front with a 15% discount versus the monthly rate.

Seat additions are prorated to the day and charged on the next invoice. Seat
removals take effect at the end of the current cycle; no mid-cycle cash refund is
issued for removed seats, only account credit.

## Payment failures and dunning

When a payment fails, the system retries on days 1, 3, 7 and 14. Throughout this
period the account stays fully active and shows a billing banner. On day 15 the
account moves to **restricted** state: reads continue to work, writes are blocked.
On day 30 the account is suspended and data is retained for a further 60 days.

Customers can clear a restriction immediately by updating the payment method; no
support action is required.

## Contract status values

The CRM reports one of the following contract states, which gate what an agent may do:

- `active` — in good standing, all self-serve actions permitted.
- `trial` — evaluation period; no charges exist, so no refunds are possible.
- `past_due` — payment failed, dunning in progress; refunds blocked until settled.
- `renewal_pending` — inside the 45-day renewal window of an annual or enterprise term.
- `churned` — term ended; only data-export requests are actionable.

## Enterprise contract terms

Enterprise agreements run on a 12 or 36 month term with auto-renewal unless either
party gives **60 days** written notice. Mid-term seat reductions are not permitted;
seat increases are billed at the contracted rate through the end of the term.

Enterprise customers inside `renewal_pending` must be routed to their named CSM for
any commercial question — pricing, term length, discounting or cancellation. An
automated agent must never quote or commit to a renewal price.

## Invoices and tax

Invoices are issued from the billing portal and include VAT/GST where applicable.
A customer can self-serve historic invoices from Settings → Billing → Invoices for
the past 7 years. Tax identifiers can be edited by the account owner and take effect
on the next invoice, never retroactively.
