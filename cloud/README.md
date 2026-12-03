# Tensoraft AWS staging workspace

Live URL: https://fw6165yie9.execute-api.us-east-1.amazonaws.com/
Stack: tensoraft-staging, us-east-1. Updated on 2026-12-04; CloudFormation returned UPDATE_COMPLETE.

## Scope

The deployed cloud workspace supports project create/list/edit/archive/restore, revision checks, durable notebook run plans, immutable recipe binding, result ZIP import and short-lived result download URLs. The cloud recipe is a bounded synthetic classifier only. It reuses the local training engine. Training is executed manually in an authorized notebook environment; no managed GPU or remote worker is deployed. Imported artifacts have checksum and recipe-integrity checks, not independent verification of weights or accuracy.

## Security and resilience

- Cognito access tokens and API Gateway JWT authorization on all /api endpoints; server-side subject-based project and run keys.
- Atomic project and per-project run limits of 100, idempotent creation, optimistic revision control, conditional artifact state transitions and a 2 MB compressed upload limit.
- Private S3, TLS-only bucket policy, encryption, versioning and short-lived downloads; DynamoDB encryption and point-in-time recovery for both tables. Stateful resources retained on stack removal/replacement.
- API throttling, access logs without request bodies or credentials, CloudWatch server-error alarm. The alarm has no notification destination yet.
- AWS usage charges may apply; no GPU or always-on server provisioned.

## Release evidence

- 41 automated tests passed; 3 opt-in cases skipped. Cloud tests use isolated AWS service mocks, including actual local CPU notebook training, artifact binding and cross-subject denial.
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
