---
id: account-management
title: Account and Workspace Management
tiers: [all]
owner: product-support
version: 2026.02
---

# Account and Workspace Management

## Roles and who may change what

Four roles exist: **Owner**, **Admin**, **Member**, **Viewer**. Exactly one Owner
exists per account at a time. Only the Owner can transfer ownership, close the
account, or change the billing email. Admins manage seats, connectors and API keys.

A support agent may update the following fields on the customer's behalf once
identity is verified:

- `billing_email` (Owner request only)
- `notification_email`
- `company_name`
- `timezone`
- `data_region` — Enterprise only, and only before the first sync has run

Any other field change is an engineering request.

## Seat management

Seats are added instantly and billed prorated. Removing a seat deactivates the user
at the end of the billing cycle; their audit history is retained. A deactivated user
can be reactivated within 90 days without losing settings.

Starter accounts are capped at 10 seats. Above that the account must move to Pro.

## API keys

Keys are shown once at creation and cannot be retrieved afterwards — a lost key is
rotated, never recovered. Keys inherit the role of their creator. Enterprise
accounts can scope keys to a single workspace and set an expiry of 30, 90 or 365
days.

Suspected key leakage is a security event: rotate immediately and follow the
security policy escalation path.

## Password, SSO and MFA

Self-serve password reset is available from the sign-in page and the link is valid
for 60 minutes. Support agents never reset passwords on a customer's behalf and
never read, request or repeat a password, one-time code or API key.

SSO (SAML or OIDC) is available on Pro and Enterprise. Enforcing SSO disables
password sign-in for all non-Owner users. SCIM user provisioning is Enterprise only.

## Account closure and data export

The Owner can close the account from Settings → Account → Close. On closure the
account is suspended immediately, data is retained for 60 days, and a full export
can be requested at any point in that window. After 60 days deletion is irreversible.

Export jobs produce a signed download URL valid for 24 hours and are delivered to
the Owner's email only, never to a third-party address.
