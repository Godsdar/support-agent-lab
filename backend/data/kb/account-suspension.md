---
doc_id: account-suspension
title: Account Suspension
category: policy
updated: 2026-10-01
fictional: true
---

# Account Suspension

Quokka Cloud suspends accounts that stop paying. This page describes the timeline, what stops working and how to get back online.

## When suspension happens

An account is suspended when an invoice is 21 days overdue. Invoices are due 14 days after they are issued (see Billing and Invoices), so in practice suspension begins about five weeks after the invoice date if nothing is paid.

A warning email is sent 7 days before suspension, which is on day 14 of being overdue. It goes to all billing contacts and to the account owner, and states the amount due and the exact suspension date. A banner is also shown in the dashboard. Failed card payments are retried automatically before this, so the warning is not the first signal.

Enterprise customers with a negotiated payment term follow the term in their contract, and their technical account manager is notified before any suspension.

## What suspension affects

When an account is suspended, running workloads in all of its projects are stopped, public endpoints stop responding and the API returns errors for write operations. Read access in the dashboard stays open so you can see invoices and export information.

Suspended projects keep data for 30 days, then deletion starts. During those 30 days databases, volumes and backups are retained but unreachable. Once deletion starts, it follows the schedule in Data Retention and Deletion, and the data cannot be recovered after that. Backup copies are not exempt: they expire on the schedule described in Managed Postgres Backups and Data Retention and Deletion.

## Restoring a suspended account

To restore service, pay all overdue invoices in full from Billing in the dashboard, or ask your bank to complete a pending transfer and send the payment reference to support. Service resumes within about 30 minutes of confirmed payment, and your projects start again in their previous state. Resources are restarted, so in-memory data and running jobs are lost.

If an account has been suspended twice within 12 months, we may require payment by card or a deposit before restoring it.

## Disputed invoices

If you believe an invoice is wrong, open a support ticket before the due date and tell us which line items you dispute. While we review, the disputed amount is excluded from the suspension clock; undisputed amounts remain due. Reviews take up to 5 business days.

A dispute does not stop the suspension timeline for other unpaid invoices. SLA credits that have been approved are deducted from the next invoice and can reduce the overdue amount (see SLA and Service Credits).
