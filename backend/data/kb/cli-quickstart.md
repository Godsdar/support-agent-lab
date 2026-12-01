---
doc_id: cli-quickstart
title: CLI Quickstart
category: product
updated: 2026-10-01
fictional: true
---

# CLI Quickstart

The Quokka command line tool is called `qk`. It lets you create projects, deploy applications and read logs from your terminal or CI pipeline.

## Installing and logging in

Download the `qk` binary for your operating system from downloads.quokka.example, make it executable and place it on your `PATH`. Check the installation with `qk version`.

Then authenticate with `qk login`. The command opens a browser window where you sign in (using your password and MFA, or single sign-on if your organization uses it; see SSO and Identity) and then stores a token on your machine. The token expires after 30 days, and after that `qk` commands fail with an authentication error until you run `qk login` again.

For CI pipelines, do not use `qk login`. Instead use an API key in the `QK_API_KEY` environment variable, which is subject to its own lifetime and scope rules (see API Keys and Authentication). Run `qk logout` to delete the stored token from a shared machine.

## Creating a project and deploying

Create a project with:

```
qk projects create my-app --region fra1
```

The name must be unique within your organization, and the region cannot be changed afterwards (see Regions and Data Residency). The number of projects is limited by your plan: one on Starter and ten on Team (see Plans and Pricing).

Deploy from the directory containing your application with `qk deploy`. The CLI builds your code into a container image, uploads it and starts a rollout. A deploy normally completes in one to three minutes and prints the URL of the new version, which is a `*.quokka.example` hostname. If the new version fails its health check, the previous version keeps serving traffic. Use `qk deploy --project my-app` to target a project explicitly from CI.

## Streaming logs

Use `qk logs --tail` to follow the application logs of the current project in real time, similar to `tail -f`. Press Ctrl+C to stop. Without `--tail`, the command prints recent history and exits. Filters such as `--since 1h` and `--service web` narrow the output.

Logs are only available for the retention period of your project, which is 7 days by default (see Data Retention and Deletion). Each CLI call is an API request and counts toward the project's rate limit, so a script that polls logs in a tight loop can be throttled (see API Rate Limits); `--tail` uses a single long-lived connection and avoids that.

## Common problems

If `qk deploy` says that you are not authenticated, your token has probably expired; run `qk login`. If you receive `QK-403`, the key you are using in CI has only a `read` scope. If a command returns `QK-429`, wait for the number of seconds in `Retry-After` and retry (see API Errors Reference).

Run `qk --debug` to print request IDs, which support will ask for in a ticket (see Support Plans). If a deploy hangs on pending, check whether you have used up your vCPU quota in the project.
