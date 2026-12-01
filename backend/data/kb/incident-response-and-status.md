---
doc_id: incident-response-and-status
title: Incident Response and Status Page
category: operations
updated: 2026-10-01
fictional: true
---

# Incident Response and Status Page

This page describes how Quokka Cloud classifies incidents, where you can follow them and what you receive after a serious outage.

## Severity levels

Every incident, and every support ticket, is classified into one of four severities:

| Severity | Meaning |
|---|---|
| Sev1 | Full outage |
| Sev2 | Major degradation |
| Sev3 | Minor issue |
| Sev4 | Question or request |

Sev1 means that a service is entirely unavailable for production workloads, for example no application in a region can be reached. Sev2 means a major feature is impaired or performance is badly degraded, but workloads still mostly run. Sev3 is a limited problem with a workaround, and Sev4 is a general question or feature request. The severity of a ticket determines how quickly we respond (see Support Plans). Whether downtime qualifies for an SLA credit is a separate question answered by the formula in SLA and Service Credits.

## Status page and notifications

Live information is published at status.quokka.example. The page shows the current state of each service in each region, a history of the last 90 days and updates for active incidents. During a Sev1 or Sev2 incident we post an update at least every 30 minutes until it is resolved.

You can subscribe to notifications by email, webhook (see Webhooks) or RSS, either for all services or for selected regions. Planned maintenance is posted on the status page at least 72 hours in advance; a `QK-503` response from the API means a region is under maintenance (see API Errors Reference).

## Post-incident reports

A post-incident report is published for every Sev1 within 5 business days of resolution. Reports are blameless and contain a timeline, the root cause, the customer impact, and the follow-up actions with owners. They are posted on the status page and linked from the incident entry.

For Sev2 incidents we publish a shorter summary on request. Business and Enterprise customers can ask support for a call to walk through a report. Enterprise customers' technical account managers also review the follow-up actions with them. If the outage lasted long enough to fall below your plan's SLA target, remember to file a credit claim within 30 days of the end of the month.

## Reporting an incident

If you suspect a problem on our side, first check the status page. If nothing is listed, open a ticket and choose the severity that matches your impact; include the project, region, affected resource IDs, the time the problem started and any `request_id` values from API errors.

Please choose Sev1 only for a full production outage, so that real emergencies are not delayed. We may lower or raise the severity after investigating. On Business and Enterprise, Sev1 tickets can also be raised by phone around the clock.
