# Production gates
Authoritative design: Google Drive handbook revision 0.5 and later. Local alpha is not the production application.
1. Preserve immutable model revisions and verified artifacts; do not overwrite prior runs. Local rollback is implemented. Release/deployment rollback, database migrations and backup/restore drills remain pending.
2. Production stack: Next.js/TypeScript, FastAPI/Pydantic, PostgreSQL/Alembic, private S3-compatible artifacts, independent bounded workers, typed commands and SSE, PyTorch/Transformers/PEFT, signed portable packages.
3. Use existing CPU environment for first slices; no paid compute or unnecessary installs. Notebook export for permitted interactive usage, official BYOC APIs only with account eligibility and explicit authorization.
4. Move from local SQLite to real multi-tenant PostgreSQL before public exposure. Identity, workspace ownership, RLS defense-in-depth, transactional budget reservation, lease fencing, reliable queue, audit retention, least privilege and sandbox validation are mandatory.
5. Monitoring: actual health/metrics, traces and structured logs; queue age, failed jobs, spending, provider reconciliation, DB/storage health, alerts and runbook. Local health/audit is just a beginning.
6. Security: test unauthorized access, injection, SSRF, unsafe artifact loading, malicious uploads, abuse and credential handling. Never expose the current unauthenticated local service publicly.
7. GitHub private independent repo, feature branches, review, CI, versioned artifact and deployment, stage smoke, release tag, rollback verification. No remote created yet.
8. Current training fixture is synthetic, not evidence of real-world quality. Real datasets and independent holdout, pretrained adaptation, layer replacement, checkpoint resume and external compute still pending.
