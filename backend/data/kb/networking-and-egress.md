---
doc_id: networking-and-egress
title: Networking and Egress
category: product
updated: 2026-10-01
fictional: true
---

# Networking and Egress

This page explains how outbound traffic is billed, how private networking works and how addresses and load balancers are handled.

## Egress allowance and pricing

The first 100 GB of egress per month is free on all plans. Egress is data that leaves Quokka Cloud for the public internet, including traffic to other regions of Quokka Cloud. After the free 100 GB, egress costs $0.05 per GB, added to the monthly invoice (see Billing and Invoices).

The allowance is per organization, not per project, and resets on the 1st of each month. Unused gigabytes do not roll over. As an example, an organization that sends 340 GB in a month pays for 240 GB, which is $12.00.

Traffic between services inside the same private network, and traffic from the internet into your projects, is not counted as egress. Usage is shown in the dashboard under Billing, and you can set an alert that emails the billing contacts when a threshold is reached. Large exports during an account closure also count toward egress (see Data Retention and Deletion).

## Private networking

Private networking (VPC) is available on Business and Enterprise. A VPC gives your services in one region a private address space, so that databases and internal services are reachable only from other members of the network and not from the internet.

Key points:

- A VPC is scoped to one region and one project group; cross-region connectivity is not provided.
- Starter and Team projects use shared networking with firewall rules instead.
- Traffic inside a VPC is not billed as egress.
- Peering to your own network is possible through an IPsec VPN gateway that you operate.

Private networking is a common reason to move up from Team to Business, alongside point-in-time recovery for databases (see Managed Postgres Backups).

## IP addresses and load balancers

Every project gets a default `*.quokka.example` hostname with a managed TLS certificate. Custom domains can be attached on all plans. Public load balancers are created automatically for services that expose a port and are included in the plan price; there is no hourly load balancer fee.

Static outbound IP addresses are assigned per region and are shared by the projects of an organization, which lets you allow-list them on third-party firewalls. They can change only after 30 days notice by email.

## Inbound traffic

Inbound traffic is free on all plans and is not subject to a data limit. Distributed denial-of-service protection is included at the network edge. If an attack is detected, we may temporarily rate limit or block the source networks; this is different from API throttling (see API Rate Limits).

Applications that accept very large uploads should use the direct upload endpoints, because request bodies are capped at 100 MB by the platform router. Typical examples are video files and database dumps. The direct upload endpoints give you a signed URL that accepts files of several gigabytes, and the bytes sent that way are not billed as egress.
