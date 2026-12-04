# Tensoraft AWS staging workspace

Live URL: https://fw6165yie9.execute-api.us-east-1.amazonaws.com/
Stack: tensoraft-staging, us-east-1. Updated on 2026-12-04; CloudFormation returned UPDATE_COMPLETE.

## Scope

The deployed cloud workspace supports project create/list/edit/archive/restore, revision checks, durable notebook run plans, immutable recipe binding, result ZIP import and short-lived result download URLs. The cloud recipe is a configurable bounded transformer encoder, with synthetic examples or a user-validated CSV fingerprint. The raw CSV is processed for validation but not persisted by the application. The original CSV is supplied separately to the notebook runtime, which checks its fingerprint. It reuses the local training engine. Training is executed manually in an authorized notebook environment; no managed GPU or remote worker is deployed. Imported artifacts have checksum and recipe-integrity checks, not independent verification of weights or accuracy.

## Security and resilience

- Cognito access tokens and API Gateway JWT authorization on all /api endpoints; server-side subject-based project and run keys.
- Atomic project and per-project run limits of 100, idempotent creation, optimistic revision control, conditional artifact state transitions and a 2 MB compressed upload limit.
- Private S3, TLS-only bucket policy, encryption, versioning and short-lived downloads; DynamoDB encryption and point-in-time recovery for both tables. Stateful resources retained on stack removal/replacement.
- API throttling, access logs without request bodies or credentials, CloudWatch server-error alarm. The alarm has no notification destination yet.
- AWS usage charges may apply; no GPU or always-on server provisioned.

## Release evidence

- 62 automated tests passed; 3 opt-in cases skipped. Cloud tests use isolated AWS service mocks, including actual local CPU notebook training, artifact binding and cross-subject denial.
- Live HTTPS home, script, health and config: HTTP 200. Unauthenticated project and run routes: HTTP 401.
- CloudFormation update complete, no stateful replacements. Both DynamoDB point-in-time recovery settings enabled; S3 versioning and public access blocks verified; log group and alarm created.
- Google sign-in and authenticated end-to-end AWS requests remain unverified. AWS mocks are not a substitute for live tenant-isolation and artifact tests. Standalone cfn-lint/cfn-guard were not installed; service validation and change-set review passed.

## Credentials and release gates

No credentials were read or changed by this release. Google OAuth remains for the account owner: configure Google federation in the existing Cognito pool and enable the provider on its existing app client, keeping the verified-email allowlist and closed registration. Register the callback:

https://tensoraft-stage-f471c2a8a013.auth.us-east-1.amazoncognito.com/oauth2/idpresponse

Local callback: http://127.0.0.1:8765/api/integrations/google/callback

The cloud portal does not accept AI provider credentials. The local workbench has separate Windows credential storage and advisory provider adapters. Before production, implement and test cloud credential vault and inference, full approved workbench and model families, persistent managed execution and cancellation, live provider integration, authenticated real-service isolation, independent model evaluation, operational budgets and alerts, restore drill, load and security testing. Do not treat the private staging build as a production release.

## Reproducible deployment

Run python -m cloud.deploy with an appropriately authorized AWS deployment role to create a review-only update change set, and add --apply for a reviewed update. New stacks also need --email. The deploy script no longer handles Google secrets. Existing stack parameters are preserved and destructive changes or replacement of non-permission resources are refused. The laptop inference-only AWS principal lacks deployment permissions; use the authorized AWS deployment connection instead. After manually adding Google federation, review app-client identity-provider drift before future stack updates.

## Configurable encoder and dataset release (2026-12-04)

Shared pure encoder validation serves both local and cloud. Cloud supports width, heads, layer count, epochs, encoder pooling, sequence length, batch size, learning rate and block controls. The generated notebook uses an immutable canonical recipe and optional validated dataset digest. Raw CSV is never embedded in notebooks or saved in the project database. Prior run fingerprints survive detach or revision changes.

The versioned Lambda package SHA256 is 752c36e7b489031a1dd00cd8d0dbe44f74c07bf9f2f67fdce19e9b078f8e583f. CloudFormation UPDATE_COMPLETE, Lambda Active, deployed CodeSha256 matched. The dataset route requires JWT. Package storage uses the existing versioned private artifact bucket at releases/<sha256>.zip, outside the Lambda application's users/* data permission. This is a staging decision to avoid an extra bucket; no additional compute resources were started. For reproducibility, build with python -m cloud.build_package <output.zip>, upload through an authorized role, then pass --package-bucket, --package-key, --package-version to cloud.deploy. The deploy script verifies the package bytes against a fresh deterministic local build before creating a change set. Do not revert to inline deployment when its size exceeds 51,200 bytes.

Regression evidence: 62 passed, 3 skipped, including real CPU notebook training, custom encoder, dataset digest binding, standalone export reload, and adversarial cases. AWS service behavior in those tests is mocked; authenticated live execution remains pending. No production readiness claim. Full cloud model families, PEFT/QLoRA, worker orchestration, direct provider execution, UI parity and cloud secrets are still open.

## User-owned CPU worker pilot

The cloud run ledger supports explicit local-worker approval, single-run claim, 90-second renewable leases, epoch fencing, a 15-minute server deadline and a three-attempt limit. A lease expiration moves the job to reconciliation when requested; it does not assert that a remote process stopped. Retry requires the owner to confirm the previous worker stopped. No automatic paid-resource submission, SQS dispatch or AWS GPU worker is deployed.

From the matching repository checkout, select Local notebook in the cloud run form, queue the local worker, and use the displayed python -m modelbuilder.managed_worker command. The CLI uses browser OAuth authorization code + PKCE and a loopback-only staging callback at http://127.0.0.1:8766/worker/callback. Google federation must still be configured by the account owner. Tokens are kept in process memory and not sent to the training child; the per-claim token is hashed in the ledger. The worker validates installed source hashes and dataset fingerprint, starts a bounded CPU subprocess, reports epoch progress, observes cancellation, and uploads the checksummed archive. Local logs and result files are retained in the new output directory. If upload fails after finish, import the exact result.zip from that directory in the cloud UI. If a heartbeat fails, the worker stops its child and the owner must reconcile the expired lease. The CLI uses the fixed staging endpoint, not arbitrary server URLs. The current 15-minute Cognito session may expire on a long job; refresh-token handling is not implemented. The worker is a trusted user-owned process, not an independently attested evaluation environment.

Release gate: 74 passed, 3 skipped; actual subprocess CPU training and artifact return tested against mocked AWS APIs; fencing, replay, expiry, cancellation, progress validation and OAuth state/PKCE checks passed. Live OAuth, authenticated cross-tenant AWS checks and remote providers remain unverified. Deployment package SHA256: 606332839b5fba296be7009169740f30d67c9629e409efdffb1325d75301535c. Local standalone cfn-lint/cfn-guard were unavailable; CloudFormation validation and nonreplacement change-set review passed. No new compute resources or credential changes.
