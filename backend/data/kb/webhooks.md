---
doc_id: webhooks
title: Webhooks
category: api
updated: 2026-10-01
fictional: true
---

# Webhooks

Webhooks push events such as deployment results, invoice notices and incident updates to an HTTPS endpoint that you operate. This page explains how to verify them and how delivery failures are handled.

## Signing and verification

Every webhook request is signed with HMAC-SHA256, using the secret shown when you create the endpoint. The signature is sent in the `Quokka-Signature` header together with a Unix timestamp. To verify a request, compute the HMAC of the timestamp and the raw request body with your secret and compare it with the signature using a constant-time comparison.

You should also reject requests whose timestamp is older than 5 minutes. This protects you against replay attacks, in which someone captures a valid request and sends it again later. Make sure your servers keep accurate time, for example with NTP. Always verify against the raw bytes of the body, not a re-serialized JSON object, because whitespace changes break the signature. If you rotate the secret, both the old and the new secret are accepted for 24 hours.

## Retries and delivery

A delivery counts as successful when your endpoint answers with a 2xx status within 10 seconds. Any other result, including timeouts and redirects, is a failure. Failed deliveries are retried with exponential backoff, up to 8 attempts over 24 hours. The first retry happens after about 1 minute, and the gaps grow until the final attempt.

Because retries and rare duplicate sends are possible, make your handler idempotent: each event has a unique `id` that you can store and ignore if you see it again. Events are delivered at least once and are not guaranteed to arrive in order, so use the event timestamp rather than arrival order. After the last attempt the event is marked as failed and can be redelivered manually from the dashboard for 7 days.

## Endpoint disabling

If an endpoint keeps failing, we stop calling it. An endpoint is disabled after 3 consecutive days of failures. The project admins receive an email when it first begins failing and another when it is disabled, and the endpoint shows a Disabled badge in the dashboard.

Re-enabling is manual: fix the problem, choose Re-enable and send a test event. Events that occurred while the endpoint was disabled are not queued, but you can fetch them from the events API. Disabling is logged in the audit log (see Audit Logs). A single successful delivery resets the failure counter.

## Payload limits and best practices

Payloads are at most 256 KB; larger objects are sent as references that you fetch through the API, where normal request limits apply (see API Rate Limits). A project can have up to 20 webhook endpoints.

Recommended practice: respond quickly with 200 and process the event asynchronously, serve the endpoint over HTTPS with a valid certificate and allow-list our published sender addresses if you filter inbound traffic. Do not put the signing secret in source control. You can subscribe a webhook to incident updates as an alternative to the status page (see Incident Response and Status Page).
