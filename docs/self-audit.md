# Tensoraft self-audit / current local build

Scope: source and local behavior review of the Python/FastAPI/SQLite workbench and browser assets, against the engineering handbook. This is not a comprehensive penetration test or a production certification.

## Evidence and release policy
- Independent local repository C:\Users\asimh\tensoraft; only origin is MuhammadAsim8528/tensoraft.
- Previously verified scratch and user CSV training; pinned BERT-Tiny adapter smoke tested on a tiny synthetic fixture. Frozen parameters unchanged and exported weights reload. Pretrained API happy-path integration and clean environment verification still need dedicated tests.
- Current changes: project rename/objective edit, separate metadata revision, archive, recoverable trash, restore, reject stale or active-run transitions, project search/library, local preferences, compute capability discovery, provider documentation and notebook export.
- Notebook cells actually executed in test on local CPU; cloud GPU and provider compatibility not verified. No external account is connected. No paid runtime started.
- 7 local pytest cases passed before final frontend-only state fixes; final run and browser verification required. No GitHub CI result yet.
- UI defects found: incomplete action lifecycle; stale updates; overlapping polls; training button could remain disabled; modal error feedback hidden; provider status could be mistaken for connected; syntax error in new settings module caught before release. Implemented fixes and syntax checks.
- No permanent purge: recoverable Trash deliberately preserves all data. Do not call it disk reclamation. Project count and dataset/run caps remain provisional.
- Keep previous source commit and prior project data. Feature branch until integration checks pass.

## Remaining blockers, in order
P0: end-to-end product browser interactions, prompt-to-spec planner (actual provider, no fabricated AI), contextual layer proposals and validation, durable queued work/recovery, model evaluation and compare.
P0 for public beta: PostgreSQL migration, real auth and tenant authorization, RLS and scoped artifact storage, isolated execution, body-size enforcement beyond Content-Length, task and resource quotas, secure secret handling, backup/restore, production deployment rollback, load/security tests. The current single-user service must stay loopback-only.
P0 for external compute: authorized provider discovery, OAuth state/PKCE, scoped token storage/revocation, actual eligible runtime list, explicit job consent and limits, provider cancellation/reconciliation, result import and independent evaluation. No hidden tunnel or fake connection.
P1: advanced model family support, pretrained notebook export, notebook result import, artifact manager, settings accessibility polish, structured telemetry and GitHub release CI.
Known limits: scratch tokenizer and model are small classification-only; no real-world benchmark or general LM training. Notebook GPU path untested. Current local queue supports one run and does not resume across restart. Local health/audit is not production monitoring. UI is plain browser-native code for now, not the final Next.js workbench.

## Account intervention: Colab (read-only first)
1. Sign in to Google Cloud in browser. Create/select a separate Tensoraft development project. Do not select a Dupido or EdgeView project.
2. Enable Colab API: https://console.cloud.google.com/apis/library/colaboratory.googleapis.com
3. Google Auth platform: https://console.cloud.google.com/auth/overview . Configure branding and testing audience; add your own account as a test user. Create a Desktop app OAuth client for the local alpha.
4. Download the OAuth client JSON and retain it locally, outside Git. Do not paste passwords, tokens, or client secrets into chat. The actual connection implementation will request only the read-only Colab scope first and verify eligibility with runtimespecs.list and subscription. Do not grant Gmail or Drive access for compute discovery. No billing setup or runtime creation required for this initial step unless Google explicitly requires something; stop and review any billing prompt.
5. Future hosted application needs a separate appropriate OAuth client, verified redirects and consent, provider policy review.
Sources: https://developers.google.com/identity/protocols/oauth2/native-app ; https://developers.google.com/workspace/guides/configure-oauth-consent ; https://developers.google.com/colab/api/reference/rest/v1beta/runtimespecs/list ; https://developers.google.com/colab/api/reference/rest/v1beta/TopLevel/getSubscription .
Kaggle and MoLab: use manual notebooks only for allowed workloads. No account password/API token needed for current export. Verify terms and eligibility before remote integration.
LLM planner: provider/model still must be selected and an authorized API credential configured; not required for scratch/pretrained training. No paid API calls initiated.

Verification update: 7 pytest cases passed in 14.20s; both JS module syntax checks passed. Live isolated Chrome smoke passed in 3.47s (project list, open project, settings, Trash dialog cancel, compute and workspace settings; no captured uncaught JS errors). Existing 2 projects and run history preserved on local server; CUDA not detected. This does not cover every browser action or production security. Google Cloud setup pages opened; no account connection authorized.
