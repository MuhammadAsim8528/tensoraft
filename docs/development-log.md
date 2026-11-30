# Development log
- Initial ThinkPad fixture: validation F1 1.0, test F1 0.10. Failed; do not claim model quality.
- Changed synthetic training templates to diversify word positions and reduced positional contribution; new test template is smoke-only, not independent real-world evidence.
- Local revision rollback and audit/health endpoints added. Production auth, PostgreSQL, durable queue, GPU adapters and telemetry pending.

2026-12-01: CSV ingestion, deduplication, deterministic stratified splits, pinned dataset revisions, variable class labels, local inference/export and rollback. Full pytest suite: 5 passed in 27.94 seconds. Synthetic fixtures only; browser end-to-end and GitHub CI not run.
