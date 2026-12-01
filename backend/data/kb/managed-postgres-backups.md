---
doc_id: managed-postgres-backups
title: Managed Postgres Backups
category: product
updated: 2026-10-01
fictional: true
---

# Managed Postgres Backups

Managed Postgres takes automatic backups of every database. How long they are kept and how precisely you can restore depends on your plan.

## Automated daily backups

A full backup of each managed Postgres database runs automatically once a day, during a low-traffic window chosen by Quokka for the database's region. Backups are stored in the same region as the database, so for projects in `fra1` or `dub1` they stay inside the EU (see Regions and Data Residency).

Retention of automated daily backups depends on the plan:

| Plan | Backup retention |
|---|---|
| Starter | 1 day |
| Team | 7 days |
| Business | 14 days |
| Enterprise | 35 days |

When a backup is older than the retention period it is removed automatically. Retention is not extendable by request on Starter, Team or Business; if you need a longer history, create your own logical dumps and store them in your own storage. Backups are encrypted at rest and do not count against your storage quota.

## Point-in-time recovery

Point-in-time recovery (PITR) lets you restore a database to any second within the retention period, instead of only to the moment of a daily backup. PITR is available only on Business and Enterprise. It works by continuously archiving the write-ahead log, which gives a 5-minute RPO: in the worst case, the most recent 5 minutes of changes may be missing after a disaster.

On Starter and Team only the daily backup is available, so the recovery point is the time of the last backup, which can be up to 24 hours of data. If an accidental DELETE happens at 15:42, a Business customer can restore to 15:41, whereas a Team customer can only return to the most recent daily backup.

## Recovery objectives

The RTO target, meaning how quickly a restored database should be available, is 1 hour on Business and 30 minutes on Enterprise. Starter and Team have no RTO target; restores are processed on a best-effort basis, and large databases may take several hours.

RTO and RPO are targets for the restore process itself and are separate from the uptime SLA (see SLA and Service Credits). Restore time grows with database size, so Enterprise customers with very large databases should agree a test restore with their technical account manager.

## Restoring a backup

Restores never overwrite the existing database. Choose Restore in the database page, pick a daily backup or (on Business and Enterprise) a point in time, and Quokka creates a new database instance with the restored data. You can then switch your application to the new connection string, or copy individual tables.

The new instance is billed against your quotas like any other database. Restoring is not available while an account is suspended (see Account Suspension). Backups of a deleted database are kept only until their normal retention has passed, and then follow the schedule in Data Retention and Deletion.
