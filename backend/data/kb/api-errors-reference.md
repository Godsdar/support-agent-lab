---
doc_id: api-errors-reference
title: API Errors Reference
category: api
updated: 2026-10-01
fictional: true
---

# API Errors Reference

Every failed call to the Quokka Cloud API returns a JSON error body with a stable `QK-` code. This reference lists the codes, explains idempotent retries and gives guidance on what to do for each class of failure.

## Error response format

Errors use the matching HTTP status and a JSON body with three fields: `code` (for example `QK-404`), `message` (a human-readable sentence that may change over time) and `request_id` (a unique identifier you should quote in support tickets). Your code should branch on `code`, never on the text of `message`.

Responses to rate limiting additionally carry a `Retry-After` header, described in API Rate Limits. Successful responses use 2xx statuses and never include a `code` field. New codes may be added over time, so unknown `QK-` codes should be treated as a generic failure of the matching HTTP status class rather than crashing your client.

## Error code table

| Code | HTTP status | Meaning |
|---|---|---|
| `QK-401` | 401 | The API key is invalid or has expired |
| `QK-403` | 403 | The key lacks the required scope for this operation |
| `QK-404` | 404 | The resource was not found |
| `QK-409` | 409 | An idempotency key was reused with a different request body |
| `QK-429` | 429 | The request was rate limited |
| `QK-503` | 503 | The region is under maintenance; retry later |

A `QK-401` usually means the key was revoked, mistyped or older than its maximum lifetime (see API Keys and Authentication). A `QK-403` means the key itself is fine but its scope is too narrow, for example a `read` key attempting a write. A `QK-404` can also be returned when a resource exists in a different project than the one the key belongs to.

## Idempotency keys

To make POST requests safe to retry, send an `Idempotency-Key` header containing a unique value such as a UUID. If the connection drops and you resend the same request with the same key, the API returns the original result instead of creating a second resource.

Idempotency keys are remembered for 24 hours. After that window the key is forgotten and a repeat request is treated as new. If you reuse a key with a different request body, the API rejects the call with `QK-409` so that a bug in your client cannot silently create the wrong resource. Generate a fresh key for every logically new operation and reuse it only for retries of that same operation.

## Retry guidance

Safe to retry with backoff: `QK-429` (honour `Retry-After`) and `QK-503` (the region is under maintenance; wait and try again, and check the status page described in Incident Response and Status Page). Do not retry blindly on `QK-401`, `QK-403`, `QK-404` or `QK-409`; these indicate a problem that will not fix itself.

A reasonable policy is up to five retries with exponential backoff starting at one second and capped at 60 seconds. Always combine retries on POST with an `Idempotency-Key`, otherwise a retry after a timeout may duplicate work.
