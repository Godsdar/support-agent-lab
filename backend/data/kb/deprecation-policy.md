---
doc_id: deprecation-policy
title: Deprecation Policy
category: policy
updated: 2026-10-01
fictional: true
---

# Deprecation Policy

Quokka Cloud changes over time. This policy says how much notice you get before something you depend on is changed or removed, so you can plan your own releases.

## Stable API versions

Stable API versions get at least 12 months notice before removal. A version is stable when its documentation carries no beta label. Notice starts the day we announce the deprecation, and the version keeps working and receiving security fixes until the removal date. We never remove a stable version earlier than the announced date.

Examples of breaking changes that need a new version: removing a field or endpoint, changing the meaning of a field, adding a required parameter or changing an error code. Non-breaking changes can be added to an existing version at any time, such as new optional fields, new endpoints and new values in the response, so clients should ignore unknown fields.

Error codes of the form `QK-nnn` are part of the stable contract (see API Errors Reference).

## Beta features

Beta features can change with 30 days notice. They are labelled Beta in the documentation and in the dashboard, and are meant for early feedback rather than production dependencies. During a beta we may change behaviour, rename fields or end the feature altogether. Beta features are excluded from the uptime SLA and from support response targets other than for security problems (see SLA and Service Credits).

When a beta feature becomes generally available, it follows the stable rules from that point on. If you rely on a beta feature, subscribe to the changelog so you see the 30 day notice immediately.

## How we announce changes

Announcements are sent by email to project owners and billing contacts and posted in the changelog. API responses for deprecated versions include a `Deprecation` header with the removal date and a `Link` header pointing to the migration guide. Dashboard banners are shown to affected organizations.

For Enterprise customers the technical account manager also contacts you before removal if your traffic shows that you still use the deprecated version (see Support Plans). Notices for security fixes can be shorter, but we will always explain why.

Infrastructure versions such as Kubernetes follow their own timeline (see Kubernetes Service), as does the CLI.

## Migration help

For each stable deprecation we publish a migration guide with before-and-after examples and, where possible, a compatibility mode. Customers on Business and Enterprise can ask support for help with a migration; you can open a ticket with the severity Sev4 for such requests (see Incident Response and Status Page).

If you need more time than the notice period allows, contact support at least 90 days before the removal date. We cannot promise extensions, but for Enterprise customers with a contract we will work out a transition plan.
