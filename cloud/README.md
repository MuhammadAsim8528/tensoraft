# AWS staging control plane

Live stack: `tensoraft-staging`, region `us-east-1`. CloudFormation returned CREATE_COMPLETE. URL: https://fw6165yie9.execute-api.us-east-1.amazonaws.com/

## What exists

- API Gateway HTTPS with JWT authorization on project endpoints, Cognito user pool/client, Lambda project handler, per-subject DynamoDB partition, encrypted private S3 artifact bucket.
- A small, green-branded staging portal supporting sign-in and project create/list. This is not the full local Studio workbench. No public training, GPU workers, remote artifact uploads or model-serving endpoints are deployed.
- Public health and portal routes returned HTTP 200; the unauthenticated project list returned HTTP 401. S3 public access block was confirmed. Offline tests check route authorization and cross-user project isolation; authenticated live smoke remains pending.
- AWS usage charges may apply. No EC2, SageMaker endpoint or always-on compute was created.

## Required Google setup

Use the AWS Cognito console for the staging pool to add the Google social identity provider with the already downloaded Google web client credentials. Enable Google on the app client; leave self-registration disabled and the approved-email pre-signup restriction in place. Never commit the client JSON. The client uses authorization code + PKCE. Register this exact redirect in the Google OAuth client:

https://tensoraft-stage-f471c2a8a013.auth.us-east-1.amazoncognito.com/oauth2/idpresponse

For local use, separately register http://127.0.0.1:8765/api/integrations/google/callback and enable the Colab API if requesting the separate read-only scope. The AWS federation handoff was unavailable, and Google is not configured in the deployed pool yet. Actual account consent is required.

## Reproducibility

`template.py` generates CloudFormation from local source. With an appropriately authorized deployment role and boto3 installed, run `python -m cloud.deploy --email <approved-account>` for a new staging stack; the script refuses to replace existing stacks. The laptop's existing Mantle API-specific IAM identity lacks CloudFormation permissions; the staging stack was created through the authorized AWS connector instead. Do not expand an inference-only key into an infrastructure administrator. Cognito provider setup is separate from the base stack and must be reconciled on subsequent updates.

No local SQLite backend was made public. Before production: replace the staging project-only API with authenticated application services, isolate all dataset/run/artifact access, implement persistent remote jobs and credential storage, validate tenant isolation under real tokens, implement quotas and budgets, backup/restore, artifact integrity and deployment rollback. The private staging bucket has no client-facing upload route.
