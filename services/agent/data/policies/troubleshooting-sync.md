---
id: troubleshooting-sync
title: Data Sync Troubleshooting Guide
tiers: [starter, pro, enterprise]
owner: support-engineering
version: 2026.04
---

# Data Sync Troubleshooting Guide

## Symptom: sync stuck in "Queued"

A connector that stays in `Queued` for more than 15 minutes is almost always one of
three things.

1. **Concurrency cap reached.** Starter accounts run 2 concurrent syncs, Pro run 8,
   Enterprise run 32. Queued jobs start as soon as a slot frees. Check the Activity
   tab for running jobs before escalating.
2. **Credential expiry.** OAuth connectors silently queue when the refresh token is
   revoked at the source. Reconnecting from Settings → Connectors clears it.
3. **Source-side rate limiting.** The connector backs off exponentially and resumes
   automatically; no action is needed if the next attempt timestamp is in the future.

## Symptom: partial rows missing after a sync

Rows are dropped when they fail schema validation at the destination. The rejected
rows are written to the `_northwind_rejects` table with a `reject_reason` column.
This is expected behaviour, not data loss — the source record is untouched.

The most common reject reasons are `type_mismatch` (a column changed type at the
source), `null_in_required` and `primary_key_collision`.

## Symptom: sync completes but destination is empty

Check the sync mode. **Incremental** syncs only move rows whose cursor column
advanced since the last run; a first incremental run against a freshly reset
destination will appear to do nothing. Trigger a **full refresh** to repopulate.

Full refresh on Starter is limited to one per 24 hours per connector. Pro and
Enterprise have no cap.

## Symptom: webhooks not firing

Webhook delivery retries 5 times over 1 hour and then drops the event. Delivery logs
live under Settings → Webhooks → Deliveries and are retained 14 days on Pro and 90
days on Enterprise. A consistently failing endpoint is auto-disabled after 100
consecutive failures and must be re-enabled by the customer.

## Escalation criteria

Open a Sev-2 engineering ticket when any of the following hold:

- A sync has been failing for more than 4 hours with `internal_error`.
- More than 5% of rows are being rejected with `internal_error` as the reason.
- The customer is Enterprise and reports any data correctness issue.

Everything else is handled with the self-serve steps above.

## Known limits

- Maximum single-row size is 1 MB; larger rows are rejected.
- Column names are normalised to snake_case at the destination.
- Schema changes at the source are picked up within one sync cycle, except column
  *deletions*, which require a full refresh to propagate.
