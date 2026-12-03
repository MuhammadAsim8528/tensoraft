# Integration security and cloud gates

This branch adds an isolated, **loopback-only** integration settings pilot. It is not a production authentication boundary or a cloud deployment.

## Local setup

- Install the dependencies from requirements.txt.
- Run `python provision_google.py <path-to-downloaded-web-client-json>` on the intended Windows user account. The script saves the client secret in Windows Credential Manager and stores only the client ID under LocalAppData. Do not commit the original JSON.
- Register `http://127.0.0.1:8765/api/integrations/google/callback` exactly in the Google Auth Platform web client; configure branding and test users as required.
- Start with start-local.cmd and open Settings > Accounts and API providers. Google authorization uses the authorization-code flow with PKCE, state, nonce, verified ID token and a short-lived server-side identity session. Only openid, email and profile are requested. No Google access or refresh tokens are retained.
- Tokens can be saved and removed in Windows Credential Manager; environment variables are a fallback. Six read-only provider checks use fixed HTTPS destinations and do not invoke model generation. A successful check is not proof of inference, quota, model entitlement or future availability.
- This branch starts at the committed local development HEAD; uncommitted work in the original worktree was not copied or modified.

## Compute

- Kaggle: official API/CLI adapter must use a private notebook, scoped credential, explicit approval, permitted workloads, status polling, output verification and cancellation when supported.
- Colab: official beta Colab runtime API is a possible direct adapter; verify account eligibility, enabled project, scopes, quotas, cost and runtime policy. Retain manual notebook export as fallback. Google identity sign-in alone does not grant runtime access.
- MoLab: use supported marimo notebook conversion and execution/export flow. Do not promise direct remote dispatch until a documented authorized interface and live test exist.
- Existing notebook export/local training are separate from remote job control.

## Before AWS production deployment

Do not expose the local SQLite service to the internet. Required work: authenticated server-side sessions, owner checks on every project/run/dataset/artifact, separate tenant storage and migration, HTTPS, CSRF and rate limits, AWS IAM roles and encrypted Secrets Manager or equivalent per-tenant vault, private artifact buckets and short-lived presigned URLs, persistent job queue and worker leases, idempotency, quotas and spending limits, private network and egress controls, structured redacted logs, provider disconnect/revocation, backup/restore, automated cross-tenant authorization tests and end-to-end live deployment smoke tests. Use a separate cloud OAuth client and exact HTTPS callback, not the local-only client secret. Never put shared credentials in browser code, Git history, notebook export or job logs.

## Verification

Unit tests mock Google/provider network calls and the credential vault; run them with `python -m pytest tests/test_integrations.py -q`. Actual Google account consent and live provider checks remain pending. Do not interpret a passing mock test as a live connection.

## Current integrated branch

- The advisory Studio uses fixed HTTPS provider endpoints with explicit consent, bounded output, per-call rate limits and no execution of model output. Live keys/inference are not verified. Threads are in browser memory, not shared or durable.
- Colab has separate read-only OAuth consent and server-side runtime listing with proxy credentials stripped. Runtime creation, Jupyter execution and automatic result synchronization are not implemented. The new scope is documented at https://developers.google.com/colab/api/reference/rest/v1beta/runtimespecs/list.
- Kaggle pilot uses the official CLI (https://github.com/Kaggle/kaggle-cli/blob/main/docs/kernels.md) with an explicit execution approval, private notebook, no internet or uploaded dataset, persistent job ledger and idempotency. It is limited to the synthetic classifier; real CLI credentials, accelerator eligibility and live status parsing remain unverified. Unknown submissions require review rather than automatic retry. Manual result ZIP import validates and recomputes scores.
- MoLab remains a manual marimo notebook workflow; direct execution API has not been verified.
- AWS staging is live; see cloud/README.md. The local app remains a single-user service. Do not expose it publicly.
