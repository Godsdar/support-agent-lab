---
doc_id: sla-and-service-credits
title: SLA and Service Credits
category: policy
updated: 2026-10-01
fictional: true
---

# SLA and Service Credits

Paid plans come with an uptime commitment. If we miss it, you are entitled to a service credit on your next invoice. This page explains how uptime is measured, how credits are sized and how to claim them.

## Uptime calculation

Monthly uptime is calculated per affected service as a percentage of the minutes in the calendar month:

Monthly uptime % = (total minutes in the month − downtime minutes) ÷ total minutes in the month × 100

A 28-day month has 40,320 minutes, a 30-day month has 43,200 minutes and a 31-day month has 44,640 minutes. Downtime is any minute in which the service is unavailable to customers, as measured by our monitoring from multiple probe locations. Partial degradation that does not make the service unavailable, such as slow responses, does not count as downtime, although it may be handled as an incident (see Incident Response and Status Page).

Results are rounded to two decimal places for reporting. The SLA target depends on your plan: 99.5% on Team, 99.9% on Business and 99.95% on Enterprise. Starter is best effort and has no SLA.

## Credit tiers

The service credit is a percentage of the monthly fee for the affected service. The deeper the shortfall, the larger the credit.

| Plan (target) | Uptime below target but at least | Credit |
|---|---|---|
| Team (99.5%) | 99.0% | 10% |
| Team (99.5%) | 95.0% | 25% |
| Team (99.5%) | below 95.0% | 50% |
| Business (99.9%) | 99.5% | 10% |
| Business (99.9%) | 99.0% | 25% |
| Business (99.9%) | below 99.0% | 50% |
| Enterprise (99.95%) | 99.9% | 10% |
| Enterprise (99.95%) | 99.5% | 25% |
| Enterprise (99.95%) | below 99.5% | 50% |

Read each row as a band: for Business, uptime below 99.9% but at least 99.5% earns 10%, below 99.5% but at least 99.0% earns 25%, and anything lower earns 50%. Starter has no SLA and no credits.

## Worked example

A Business customer has a 30-day month, which is 43,200 minutes. The service was down for 90 minutes in total.

Uptime = (43,200 − 90) ÷ 43,200 × 100 = 99.79%.

That is below the Business target of 99.9% but at least 99.5%, so the customer is entitled to a 10% credit on the monthly fee for the affected service. If that service costs $400 for the month, the credit is $40 on the next invoice.

If the same outage had lasted 300 minutes, uptime would have been 99.31%, which falls in the 25% band. Downtime from separate incidents in the same month is added together before the calculation.

## Filing a claim and exclusions

Credits are not automatic. Claims must be filed through a support ticket within 30 days after the end of the affected month, and should name the service and the approximate times of the outage. Once approved, the credit is applied to the next invoice. Credits are capped at 50% of the monthly fee, and they are never paid out as cash, so a credit cannot be converted into a refund (see Refunds and Cancellations).

The following do not count as downtime:

- Scheduled maintenance announced at least 72 hours in advance.
- Problems caused by the customer, such as misconfigured firewalls or exceeding quotas.
- Force majeure events outside our reasonable control.

Maintenance announced with shorter notice does count towards downtime.
