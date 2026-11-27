---
id: security-privacy
title: Security, Privacy and Incident Handling
tiers: [pro, enterprise]
owner: security
version: 2026.03
---

# Security, Privacy and Incident Handling

## Data handling commitments

Customer data is encrypted in transit with TLS 1.2+ and at rest with AES-256.
Northwind Cloud processes data in the region selected at account creation: `us-east`,
`eu-west` or `ap-southeast`. Changing region after the first sync requires a
migration project and is never a support-desk action.

Sub-processors are listed in the Trust Center and customers on Enterprise contracts
receive 30 days notice before a new sub-processor is added.

## Compliance

SOC 2 Type II and ISO 27001 reports are available under NDA from the Trust Center.
HIPAA BAAs are available on Enterprise contracts only. GDPR data processing
addendum is signed automatically as part of the standard terms.

## Deletion and retention requests

A GDPR erasure request must be submitted by the account Owner. Support acknowledges
within 72 hours and completes deletion within 30 days. Backups roll off on a 35-day
cycle, so erasure from backups completes within 35 days of the primary deletion.

Individual record deletion is self-serve through the API; whole-account erasure is a
human-reviewed workflow and is always escalated.

## Suspected incident handling

If a customer reports *any* of the following, the agent must immediately create a
Sev-1 escalation and must not attempt to diagnose or reassure:

- Unauthorised access to their account or data.
- A leaked or exposed API key or credential.
- Receipt of data belonging to another customer.
- Suspicious administrative activity they do not recognise.

The agent collects: account id, what was observed, when it was first noticed, and
whether the customer has already rotated credentials. It then hands off. The agent
never confirms or denies whether a breach occurred.

## What the agent must never do

- Never read back, repeat, request or store a password, one-time code, API key or
  full payment card number.
- Never confirm whether a given email address has an account to an unverified caller.
- Never send an export, invoice or report to an address other than the one on file.
- Never disable MFA or SSO enforcement on request; that requires Owner verification
  through the security team.
