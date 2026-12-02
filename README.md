# Tensoraft — local alpha
Independent model-building project. Read AGENTS.md before modifying the code.
Run from this directory:
```
python -m pytest -q
start-local.cmd
```
Open http://127.0.0.1:8765. Existing Python/PyTorch dependencies are reused; no paid compute. For optional BERT-Tiny adaptation install requirements-pretrained.txt alongside requirements.txt.
The Data tab accepts UTF-8 CSV with exact header text,label, up to 1 MB/2,000 rows, 2–8 labels, at least ten distinct examples per class. Imported datasets are immutable and pinned in project revisions. Equivalent texts are deduplicated before stratified splitting. Scores are dataset-specific, not proof of real-world quality. Export does not include raw training rows by default.
Local SQLite is a development adapter, not the production database. This unauthenticated service is for loopback use only. Do not expose publicly or use sensitive datasets until production security is verified. One CPU worker; persistent queue limited to ten pending jobs, 100 historical runs and 30 dataset versions. Startup holds previously queued jobs for explicit resume and marks previously executing jobs interrupted; no automatic retry of uncertain execution. A process-owned database lock prevents two new-version workers from sharing a database. Cancellation and the 15-minute deadline are cooperative, not hard process isolation. Model rollback creates a new revision. Actual health and lifecycle events are available.
Pretrained BERT-Tiny is a bounded classifier route with optional dependencies; scratch models and manual notebook export are available. Project rename, archive, recoverable Trash and settings are implemented. Cloud accounts are not connected.
Pending: prompt-driven agent, arbitrary layer editing, PostgreSQL, production authorization, distributed leased queues, external compute, full browser coverage and production UI. See docs/production-gates.md and docs/self-audit.md.
