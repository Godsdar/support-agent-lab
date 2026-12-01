---
doc_id: support-plans
title: Support Plans
category: operations
updated: 2026-10-01
fictional: true
---

# Support Plans

Support is bundled with your plan; there is no separate support subscription. The channels and response targets depend on which plan you are on.

## Support channels by plan

Starter customers use the community forum, where other users and Quokka staff answer questions on a best-effort basis. There is no guaranteed reply time and no private ticketing.

Team customers can open tickets by email and get a reply the next business day. Business and Enterprise customers can open tickets from the dashboard, by email, or by phone for Sev1 emergencies, and are covered 24/7.

| Plan | Support |
|---|---|
| Starter | Community forum |
| Team | Email, next business day |
| Business | 24/7, Sev1 first response within 1 hour |
| Enterprise | 24/7, Sev1 first response within 15 minutes, named technical account manager |

Support covers the platform and its documented behaviour. It does not include writing or debugging your application code, although engineers will point to relevant documentation where they can.

## Response times

Response targets measure the time until a support engineer first replies, not the time to fix the problem. On Team, every ticket receives its first reply by the next business day regardless of severity. On Business and Enterprise, response targets depend on severity (see Incident Response and Status Page for the definitions):

| Severity | Business | Enterprise |
|---|---|---|
| Sev1 | 1 hour | 15 minutes |
| Sev2 | 4 hours | 1 hour |
| Sev3 | 1 business day | 4 hours |
| Sev4 | 2 business days | 1 business day |

Business days are Monday to Friday in your organization's time zone, excluding public holidays. Sev1 and, on Enterprise, Sev2 are worked until resolved or mitigated, including outside business hours.

## Technical account manager

Enterprise includes a named technical account manager (TAM). The TAM knows your architecture, joins a monthly review call, helps plan large launches and migrations and follows up on post-incident actions after any outage that affected you. TAMs can also coordinate custom quotas and schedule test restores for large databases (see Managed Postgres Backups).

A TAM is not a replacement for opening tickets. For urgent problems always open a ticket, so that the on-call team and the TAM are both alerted.

## Writing an effective ticket

A good ticket gets a good answer faster. Include the project name and region, the exact time and time zone when the issue started, the resource IDs, the `request_id` of any failing API calls and what you already tried. Say what you expected to happen and what happened instead.

Choose the severity honestly. Attach logs only after removing secrets such as API keys and passwords. Tickets about billing and refunds are handled by the billing team and are not subject to Sev1 or Sev2 targets (see Billing and Invoices).
