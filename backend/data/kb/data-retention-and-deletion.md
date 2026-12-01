---
doc_id: data-retention-and-deletion
title: Data Retention and Deletion
category: policy
updated: 2026-10-01
fictional: true
---

# Data Retention and Deletion

This page explains how long Quokka Cloud keeps different kinds of data, what happens when you close an account and how application logs are retained. Retention of backups is covered in more detail in Managed Postgres Backups.

## Deletion after account closure

After account closure, customer data is deleted within 30 days. This covers projects, volumes, databases, container images and configuration. Closure happens when a cancelled plan reaches the end of its period (see Refunds and Cancellations) or when you ask us to close the account.

Backup copies are removed separately: they expire within a further 35 days after the primary data is deleted. In the worst case, the last backup copy of your data therefore disappears about 65 days after closure. Backups are kept in the same region as the original data and are never used for anything other than disaster recovery during this period.

Accounts that were suspended for non-payment and never restored follow the same two windows once deletion starts (see Account Suspension). Deleted data cannot be recovered by support.

## Application log retention

Application logs, meaning the stdout and stderr output of your workloads, are kept 7 days by default on all plans. Retention can be extended to 30 days for $0.50 per GB of logs stored. The extension is configured per project in the dashboard, and it applies to logs written after the change; logs older than the current retention period have already been removed.

Logs are searchable in the dashboard and through `qk logs` (see CLI Quickstart). If you need to keep logs for longer than 30 days, export them to your own storage with a log drain. Note that application logs are different from audit logs, which record who did what in your account and have their own retention (see Audit Logs).

## Deleting individual resources

When you delete a project, volume or database yourself, it is marked as deleted immediately and becomes unreachable. The underlying data is wiped within 30 days, the same window as for account closure. Backups of a deleted managed database are kept until their normal retention runs out, which is 1 to 35 days depending on plan.

Deletion in the dashboard asks for confirmation by typing the resource name. The API requires a `write` scope for deletions, and each one appears in the audit log. There is no recycle bin, so take a manual backup first if you are unsure.

## Exporting your data

Before you close an account, export what you need. Databases can be dumped with standard Postgres tools, volumes can be copied with `qk` or over SSH, and the dashboard lets you download invoices and audit log exports. Exports are not billed, but egress to the internet counts toward the free egress allowance and is charged above 100 GB (see Networking and Egress).

If you ask for export help after closure, we can only assist within the 30-day deletion window, and only if the request comes from the original account owner.
