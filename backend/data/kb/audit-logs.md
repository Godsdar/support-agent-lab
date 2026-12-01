---
doc_id: audit-logs
title: Audit Logs
category: security
updated: 2026-10-01
fictional: true
---

# Audit Logs

Audit logs record who did what in your Quokka Cloud organization. They help with security reviews, compliance evidence and investigating unexpected changes.

## Availability and retention

Audit logs are available on Team and above; they are not available on Starter. The retention period depends on your plan:

| Plan | Audit log retention |
|---|---|
| Team | 30 days |
| Business | 90 days |
| Enterprise | 1 year |

After the retention period, entries are deleted permanently and cannot be recovered, so export them regularly if you need a longer history. Audit log retention is independent of other retention settings: extending application log retention does not extend the audit log (see Data Retention and Deletion). The audit log itself cannot be switched off or edited by customers.

## What is recorded

An entry is created for every state-changing action in the dashboard, CLI or API, and for security-relevant reads. Typical events include:

- Sign-ins, failed sign-ins, MFA changes and SSO configuration changes.
- Creating, rotating and revoking API keys (see API Keys and Authentication).
- Creating, changing and deleting projects, databases, clusters and webhooks.
- Plan changes, invoice settings and payment method updates.
- Membership and role changes.

Each entry includes a timestamp in UTC, the actor (user or key ID), the source IP address, the action, the target resource, the project and the result (success or denied). Secrets and request bodies are never stored in the log. Ordinary read calls to the API, such as listing projects, are not recorded individually.

## Exporting logs

Audit logs can be exported as JSON lines, one event per line, which is easy to load into a SIEM or a data warehouse. In the dashboard choose Audit log, pick a time range and select Export. Large ranges are prepared in the background and you receive an email with a download link that stays valid for 7 days.

The same export is available from the API with a `read` scope key, and a request counts toward your rate limit (see API Rate Limits). Exports contain only the retained period, so schedule a regular export, for example once a week on Team, if you must keep records longer.

## Audit logs versus application logs

The two kinds of logs are often confused. Audit logs describe actions on your account and resources. Application logs are the output of your own workloads. They are stored separately, searched in different places, and have different retention: application logs are kept 7 days by default on all plans, with an extension option described in Data Retention and Deletion.

When investigating an incident you will often use both: the audit log shows who changed a setting, and application logs show what the service did afterwards.
