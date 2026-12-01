---
doc_id: kubernetes-service
title: Kubernetes Service
category: product
updated: 2026-10-01
fictional: true
---

# Kubernetes Service

Quokka Kubernetes runs a managed control plane for you, so you only manage worker nodes and workloads. Pricing and availability depend on your plan.

## Managed control plane pricing

The managed control plane is free on Business and Enterprise. On Team it costs $40 per cluster per month, added to the monthly invoice (see Billing and Invoices). Managed Kubernetes is not available on Starter; Starter projects can deploy containers directly with `qk deploy` instead.

The control plane price covers the API server, scheduler, etcd storage and automatic security patching, with the availability of the plan's SLA (see SLA and Service Credits). It does not include worker nodes, which are normal compute resources, nor load balancers or volumes that your workloads create.

A cluster's control plane runs across three zones within its region. Deleting a cluster stops the control plane charge from the next day; the fee is prorated by day.

## Supported versions

Quokka supports the latest 3 Kubernetes minor versions. When a new minor version is released upstream and passes our testing, usually within six weeks, it becomes available and the oldest supported version moves to end of support.

You will be notified by email at least 60 days before a version leaves support. Clusters on an unsupported version are not shut down, but they no longer receive patches, they are excluded from the SLA and new nodes cannot be added. Upgrade before the deadline to avoid these restrictions. This notice period is specific to Kubernetes versions and is different from the API deprecation rules in Deprecation Policy.

## Worker nodes and quotas

Worker nodes are ordinary Quokka compute and consume your vCPU quota: the limit is 16 vCPU on Team, 128 on Business and custom on Enterprise (see Plans and Pricing). If a node pool cannot scale because the quota is exhausted, the cluster autoscaler reports an event and the pods stay pending.

Clusters live in a single region and a single project, and cannot be moved to another region; the rule from Regions and Data Residency applies. Nodes can join a VPC on Business and Enterprise (see Networking and Egress), and node pools can be resized without downtime.

## Upgrading clusters

Control plane upgrades are triggered from the dashboard or with `qk`, and take about 10 to 20 minutes. The API stays available for reads during the upgrade, and short interruptions to write calls are possible. Node pools are then upgraded with a rolling replacement, one node at a time by default, respecting pod disruption budgets.

Minor versions can only be upgraded one step at a time, for example 1.31 to 1.32. Test upgrades in a separate cluster first. Maintenance windows are configurable and announced maintenance with at least 72 hours notice does not count towards downtime for the SLA.
