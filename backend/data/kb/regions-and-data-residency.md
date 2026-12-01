---
doc_id: regions-and-data-residency
title: Regions and Data Residency
category: product
updated: 2026-10-01
fictional: true
---

# Regions and Data Residency

Every Quokka Cloud project lives in one region. The region determines where your workloads run, where your data is stored and how far it is from your users.

## Available regions

Five regions are available on all plans:

| Region ID | Location |
|---|---|
| `fra1` | Frankfurt |
| `dub1` | Dublin |
| `iad1` | Virginia |
| `sgp1` | Singapore |
| `syd1` | Sydney |

The region is chosen when you create a project, either in the dashboard or with `qk projects create --region`. If you do not choose one, the dashboard suggests the region closest to your billing address. Managed databases, volumes and their backups are always placed in the same region as the project that owns them.

## EU data residency

Projects in `fra1` or `dub1` keep all data, including backups, inside the EU. This covers databases, volumes, container images, application logs and the daily and point-in-time backups described in Managed Postgres Backups. Data is not replicated to regions outside the EU.

Two kinds of information are not part of the project data and are handled globally: account and billing details (your name, email address and invoices) and the control plane metadata needed to run the API, such as project names and resource IDs. Neither includes the content stored by your applications. Webhook deliveries (see Webhooks) leave the EU only if you configure an endpoint outside the EU.

## Choosing and migrating regions

A project's region cannot be changed after creation. To move to another region you create a new project in the target region, deploy your workloads there, copy the data and switch traffic, then delete the old project. Both projects count against the project limit of your plan while you migrate, which matters on Starter, where only one project is allowed (see Plans and Pricing).

Plan a migration window: for databases, take a dump from the old project and restore it into the new one, or run logical replication for a near-zero-downtime cutover. Data transfer between regions is billed as egress (see Networking and Egress).

## Latency between regions

Choose the region closest to the majority of your users, unless data residency rules require otherwise. Typical round-trip latencies are about 25 ms between `fra1` and `dub1`, about 85 ms between `dub1` and `iad1` and about 170 ms between `sgp1` and `syd1` (these are indicative values, not guarantees).

Services in different regions can talk to each other over the public internet, billed as egress. Private networking works within a single region only (see Networking and Egress), so a multi-region design needs public endpoints or a VPN of your own.
