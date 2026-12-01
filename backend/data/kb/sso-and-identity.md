---
doc_id: sso-and-identity
title: SSO and Identity
category: security
updated: 2026-10-01
fictional: true
---

# SSO and Identity

Quokka Cloud can delegate sign-in to your corporate identity provider and can require multi-factor authentication for every member of your organization. This page covers availability, setup and offboarding.

## Supported protocols and availability

Single sign-on works with SAML 2.0 and OpenID Connect (OIDC), so most identity providers can be connected. Availability depends on your plan:

- Starter and Team: single sign-on is not available. Members sign in with email and password.
- Business: single sign-on is available as an add-on for $100/month, added to the monthly invoice.
- Enterprise: single sign-on is included at no extra charge.

If you are on Team and need SSO, you must first move to Business and then enable the add-on. Plan changes and their timing are described in Billing and Invoices, and plan prices are listed in Plans and Pricing. The MFA enforcement described below is separate from SSO and is available on every plan.

## Setting up SAML or OIDC

An organization owner opens Organization settings, chooses Single sign-on and picks SAML or OIDC. For SAML you upload the metadata XML from your identity provider and copy our service provider values (entity ID and assertion consumer URL, which end in `.quokka.example`) back into the provider. For OIDC you enter the issuer URL, client ID and client secret.

Before enforcing SSO for everybody, test with a single account. We recommend keeping one owner account with a password and MFA as a break-glass login, so a misconfigured provider cannot lock you out. Role mapping lets you map groups from your provider to Quokka roles such as member, billing and owner. Changes to group membership take effect at the next sign-in.

## Enforcing MFA

MFA can be enforced organization-wide on all plans, including Starter. When enforcement is on, members without a second factor are asked to enroll at their next sign-in and cannot use the dashboard until they do. Supported factors are authenticator apps (TOTP) and hardware security keys; SMS codes are not offered.

Enforcement applies to dashboard sign-ins. It does not apply to API keys, which are credentials for automation and are governed by the rules in API Keys and Authentication. On plans with single sign-on, MFA is normally handled by your identity provider instead.

## Offboarding and sessions

When someone leaves your company, remove them in your identity provider; with SSO enabled they lose access at their next session refresh, which happens at least every 8 hours. Without SSO, remove the member in Organization settings, which ends their sessions immediately.

Remember that API keys created by that person are not tied to their account. Review the key list and rotate anything they could have copied. Sign-in events and membership changes appear in the audit log on plans that include Audit Logs.
