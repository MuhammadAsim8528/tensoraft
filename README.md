# Model Builder — local alpha

## Project status

**Discontinued — final experimental snapshot.** Active development is ending. This repository is retained as a historical learning project, not a production service. No new feature or support roadmap is promised.

The current code is a local CPU-based alpha. Existing installation and test instructions remain below for reproducibility. Remote training, production authentication, hosted deployment and the other pending capabilities described below are not finished; do not expose the unauthenticated service to the internet. No final release or fresh test pass is claimed by this status update.

Existing code, commits, license, credits and documentation are preserved. Anyone wishing to use or extend the code should review its license and current limitations.

---

Independent project, provisional name. Run from this directory:
```
python -m pytest -q
start-local.cmd
```
Open http://127.0.0.1:8765. Existing Python/PyTorch dependencies are reused; no paid compute.
The Data tab accepts UTF-8 CSV with exact header text,label, up to 1 MB/2,000 rows, 2–8 labels, at least ten distinct examples per class. Imported datasets are immutable and pinned in project revisions. Equivalent texts are deduplicated before stratified splitting. Scores are dataset-specific, not proof of real-world quality. Export does not include raw training rows by default.
Local SQLite is a temporary development adapter, not the production database. This unauthenticated service is for loopback use only. Do not expose publicly or use sensitive datasets until production security is verified. One CPU job at a time, 100 run cap, 30 dataset versions. Model rollback creates a new revision. Actual health and lifecycle events are available.
Pending: prompt-driven agent, pretrained adaptation, arbitrary layer editing, PostgreSQL, real authorization, durable queues, external compute and production UI. CI workflow is configured but not yet run on GitHub. See docs/production-gates.md.
