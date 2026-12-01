---
doc_id: api-rate-limits
title: API Rate Limits
category: api
updated: 2026-10-01
fictional: true
---

# API Rate Limits

The Quokka Cloud API throttles requests so that one noisy client cannot degrade the service for others. This page lists the limits for each plan and explains what happens when you exceed them.

## Per-plan request limits

Each plan has a request limit measured over a rolling one-minute window.

| Plan | API rate limit |
|---|---|
| Starter | 60 requests/min |
| Team | 600 requests/min |
| Business | 3,000 requests/min |
| Enterprise | 10,000 requests/min |

Every call to the management API counts as one request, whether it succeeds or fails. Reads and writes share the same budget. Requests to your own deployed applications are not counted, only calls to the Quokka API and the CLI, which uses the same API underneath. Enterprise customers who need more than 10,000 requests/min can discuss a custom ceiling with their technical account manager.

## Burst allowance

Short spikes are tolerated. A client may burst up to 2x the per-minute limit for at most 10 seconds. For a Business project that means the rate may briefly reach the equivalent of 6,000 requests/min, provided it drops back to the plan limit afterwards.

Bursts are meant for things like a deploy script that fans out many calls at once. If a burst lasts longer than 10 seconds, the excess requests are rejected as if the burst allowance did not exist. The burst does not accumulate: staying quiet for a few minutes does not give you extra requests later.

## Handling 429 responses

When a project exceeds its limit, the API responds with HTTP 429 and the error code `QK-429`. The response includes a `Retry-After` header whose value is the number of seconds to wait before sending the next request.

Recommended client behaviour:

- Stop sending requests to the project until the `Retry-After` time has passed.
- Retry with exponential backoff and a small random jitter, so that many clients do not retry at the same instant.
- Spread scheduled jobs across the minute instead of starting them all at second zero.

See the API Errors Reference for the full error format and for idempotent retries of POST requests.

## Limits are per project

Rate limits apply per project, not per API key. Creating additional keys for the same project does not raise your ceiling, because all keys of a project draw from the same budget. If one service is consuming the whole allowance, the fix is to reduce its call volume or to move workloads into a separate project, which has its own independent limit. Projects count against the project limit of your plan, listed in Plans and Pricing.

The current usage of each project is visible in the dashboard under API, with a graph of requests per minute for the last 24 hours.
