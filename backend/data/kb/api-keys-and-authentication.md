---
doc_id: api-keys-and-authentication
title: API Keys and Authentication
category: api
updated: 2026-10-01
fictional: true
---

# API Keys and Authentication

API keys authenticate scripts, CI pipelines and integrations against the Quokka Cloud API. Each key belongs to one project and carries a scope that decides what it may do.

## Creating keys and scopes

Create a key in the dashboard under Project settings, or with the CLI. A key is shown only once at creation: copy it immediately into your secret manager, because Quokka stores only a hash and cannot display it again. If you lose a key, revoke it and create a new one.

Every key has exactly one of three scopes:

- `read`: list and inspect resources, read logs and metrics.
- `write`: everything in `read`, plus creating, changing and deleting resources.
- `admin`: everything in `write`, plus managing keys, members and billing settings.

Use the narrowest scope that works. A deploy pipeline normally needs `write`; a monitoring dashboard needs only `read`. A call that needs more than the key allows fails with `QK-403` (see API Errors Reference). Keys are sent in the `Authorization: Bearer` header.

## Key lifetime and rotation

A key lives for at most 365 days; when you create it you may choose a shorter expiry. After expiry the key stops working and calls return `QK-401`. We recommend rotating every 90 days regardless of expiry, which keeps the blast radius of an undetected leak small.

A safe rotation has four steps: create the new key, deploy it to your systems, confirm the new key is in use, then revoke the old one. Because a project may have several active keys at once, there is no downtime. The dashboard shows when each key was last used, which helps to find forgotten integrations before you revoke.

## Key limits per project

A project can have at most 20 active keys. Revoked and expired keys do not count against that limit. If you reach it, review the list and remove keys that have not been used recently, or give separate services their own project.

Note that adding keys does not raise your request budget: rate limits are per project, not per key (see API Rate Limits). Human users who sign in to the dashboard do not use API keys; they authenticate with a password and MFA, or with single sign-on (see SSO and Identity).

## Handling a leaked key

If a key may have been exposed, for example committed to a public repository, revoke it immediately in the dashboard. Revocation takes effect within seconds. Then create a replacement, update your systems and review the audit log for actions taken with the old key (see Audit Logs, available on Team and above).

Quokka also scans public code hosting for strings that look like our keys, and notifies project admins by email when it finds one. Never place keys in client-side code, container images or build logs.
