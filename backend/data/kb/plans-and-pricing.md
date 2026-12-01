---
doc_id: plans-and-pricing
title: Plans and Pricing
category: product
updated: 2026-10-01
fictional: true
---

# Plans and Pricing

Quokka Cloud sells four plans: Starter, Team, Business and Enterprise. This page lists what each plan includes, what is billed on top of the base price, and how Enterprise contracts differ.

## Plan comparison

The table below is the authoritative summary of quotas and entitlements. All prices are in US dollars and exclude local taxes.

| Plan | Price | Projects | vCPU quota | Storage | API rate limit | Support | Uptime SLA |
|---|---|---|---|---|---|---|---|
| Starter | $0/month | 1 | 2 | 10 GB | 60 requests/min | Community forum | none (best effort) |
| Team | $49/month | 10 | 16 | 250 GB | 600 requests/min | Email, next business day | 99.5% |
| Business | $399/month | unlimited | 128 | 2 TB | 3,000 requests/min | 24/7, Sev1 first response within 1 hour | 99.9% |
| Enterprise | from $2,500/month, annual contract | unlimited | custom | custom | 10,000 requests/min | 24/7, Sev1 first response within 15 minutes, named technical account manager | 99.95% |

The vCPU quota is the total number of virtual CPUs your workloads may run at the same moment across all projects. Storage is the combined size of volumes and managed database disks.

## Starter plan in practice

Starter is free and meant for experiments, hobby projects and evaluating the platform. It allows one project, a 2 vCPU quota and 10 GB of storage. Support is limited to the community forum, and the platform is run on a best-effort basis, which means there is no uptime commitment and no service credits if something goes wrong (see SLA and Service Credits).

Some features are not available on Starter at all, for example audit logs, single sign-on and managed Kubernetes. Starter projects also get the shortest backup retention for managed databases. If you outgrow the quotas, upgrading to Team is immediate and prorated; see Billing and Invoices for how upgrades are charged.

## Enterprise agreements

Enterprise starts from $2,500/month and is sold as an annual contract rather than month to month. Quotas for vCPU and storage are custom and are written into the order form, so you are not forced to buy the next fixed tier just to get a little more capacity.

Enterprise customers receive a named technical account manager, a 99.95% uptime SLA and the highest API rate limit of 10,000 requests/min. Contract terms, invoicing by bank transfer and refund rules for annual plans are covered in Billing and Invoices and Refunds and Cancellations. To request a quote, open a ticket through the dashboard or contact your account representative.

## Add-ons and metered charges

A few items are charged on top of the base plan price:

- Single sign-on (SAML 2.0 or OIDC) on Business is an add-on at $100/month. It is included in Enterprise.
- Network egress beyond the first 100 GB per month is $0.05 per GB (see Networking and Egress).
- Application log retention can be extended from 7 to 30 days for $0.50 per GB (see Data Retention and Deletion).
- The managed Kubernetes control plane costs $40 per cluster per month on Team; it is free on Business and Enterprise.

Compute, storage and managed database resources consume your quotas and are not billed separately within the quota. Charges above are added to the monthly invoice.
