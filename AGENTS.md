# Tensoraft — Engineering Rules

**Version:** 1.0 · 2026-12-02  
**Scope:** All contributors, coding agents, reviews, scripts and releases.  
**Authority:** The Tensoraft Product Design & Engineering Handbook defines the product. This file defines how changes are made and accepted. Actual repository state and measured evidence take precedence over stale descriptions. Read relevant sections of the handbook, not the entire history for every task.

## 1. Repository and recovery guardrails

- Work only in `C:\Users\asimh\tensoraft` and `https://github.com/MuhammadAsim8528/tensoraft.git`. Verify the repository root, remote, branch, working tree and recent commits before writing or pushing. Never modify EdgeView or Dupido as part of Tensoraft work.
- Preserve uncommitted user changes. Do not reset, force-push, delete branches, overwrite user files, or replace a live database without explicit approval and an appropriate recovery path.
- After a shutdown, inspect the process/listener, project database, artifacts and Git status before starting services. Back up before migrations, check database integrity and reconcile interrupted jobs. Never blindly relaunch a potentially charged or duplicate job.
- Use a feature branch for changes; keep a verified baseline. Make small coherent commits and push only to the intended remote. Do not merge or release if checks fail. Avoid destructive rollback of data: restore a revision or revert code; verify compatible migrations and backups.
- Local development uses the existing environment where feasible. Keep additional Tensoraft disk usage within the founder's 20 GB allowance, monitor available storage, keep datasets/checkpoints/caches out of Git and ask before exceeding the budget. Never delete unrelated files to reclaim space.

## 2. Research, planning and scope

- Start with the user outcome and relevant handbook requirements. Inspect the existing code, dependencies, tests, issue history and actual UI before proposing changes. Identify what is already implemented, broken, missing or only a prototype.
- Research genuinely unresolved decisions using current official documentation, maintained open-source implementations, relevant engineering reports and established products. Record source links, versions, tradeoffs, licensing, operational limits and why the selected approach fits. Validate vendor claims in small experiments. Do not invent citations, benchmarks or capabilities. Skip redundant research when a decision is already supported.
- Consider multiple materially different approaches when the choice is consequential. Choose the simplest one that satisfies security, reliability, usability, performance and portability requirements. Avoid architecture for its own sake; make decisions reversible where practical.
- Reuse proven libraries instead of rewriting mature infrastructure. Evaluate license, maintenance, attack surface, transitive dependencies, disk and runtime cost before installing. Do not add a library solely to recreate a few lines of reliable functionality.
- Maintain a single authoritative product specification, a small decision log and an issue/test evidence register. Do not continually expand planning prose instead of implementing. Do not treat this rules file as an execution engine or evidence that rules were followed.
- Complete coherent vertical slices. Avoid broad changes without a defined acceptance criterion; do not claim an entire feature is complete when only one layer works.

## 3. Change integrity — mandatory impact analysis

**Before modifying, replacing or deleting a feature, trace its entire dependency chain.**

- Search for the old symbol, route, event, schema, component, configuration key, file, CLI command, feature flag and user-facing label. Follow imports, dynamic dispatch, registries, generated clients, migrations, background jobs, scripts, documentation and tests. Include indirect callers; a text search alone is not proof of safety.
- Identify the canonical implementation, consumers, external contracts, data formats and compatibility requirements. Prefer one source of truth over duplicate implementations.
- For an API or schema change, update backend validation, generated/typed clients, frontend consumers, event payloads, error handling, mocks, tests and documentation together. Preserve a documented compatibility path if deployed clients depend on it.
- For a removed feature, remove or deliberately migrate all callers, obsolete routes, handlers, UI controls, event subscriptions, imports, permissions, feature flags, dependency declarations and tests of obsolete behavior. Remove an unused dependency only after checking all consumers, including optional paths.
- Re-run reference searches after changes. Inspect remaining hits; explicitly allow only legitimate migration, history or compatibility references with an expiry/removal condition. Add a regression test that exercises the replacement and detects accidental use of the removed interface.
- Do not drop production database columns or delete artifacts as part of casual cleanup. Use expand/migrate/contract with versioned migrations and recovery testing; respect retention and references.
- Check for dead code, unreachable branches, abandoned temporary scripts, redundant configuration, duplicated logic, unused dependencies, stale links, no-op buttons, orphaned processes and repeated retries. Fix verified problems within scope; avoid speculative deletions and unrelated mass refactors.
- Inspect the final diff, including added and deleted files. A passing syntax check alone is insufficient; verify relevant behavior and contracts end to end.

## 4. Product and UI/UX completeness

- Tensoraft is a real model-building product for beginners and power users. Both use the same versioned model specification, authorization and validation rules. Keep the actual model workbench central, not a generic chatbot dashboard.
- Use the established restrained design system: compact project navigation, central model/specification/data/experiment workspace, context-following inspector, optional task/assistant drawer, clear typography, consistent spacing, accessible light/dark themes. Avoid generic AI gradients, decorative card overload, gratuitous animation and fabricated charts.
- Research comparable workflows before designing unfamiliar interactions. Evaluate complete user journeys, not isolated screenshots. Provide discoverable create, inspect, rename/edit, search, archive/trash, restore and safe removal flows where applicable. Use typed destructive confirmation, clear retention semantics and recovery; never conflate recoverable trash with permanent deletion.
- For every screen, cover loading, empty, ready, invalid input, stale edits, errors, permission denial, disconnected/offline, progress, cancellation, retry, completion and recovery as applicable. Provide actionable messages and clear next steps. Preserve drafts and selection; avoid focus loss during refresh. Check keyboard navigation, labels, focus, contrast and responsive layouts.
- Own basic product usability without waiting for founder requests. Every increment must check navigation, collapsible responsive sidebars, context inspector, project discovery, empty states, persistent preferences, keyboard/focus behavior, errors and overflow; implement missing essentials as part of the change. Do not add decorative controls with no behavior.
- Every visible control must work against the actual backend or clearly describe why it is unavailable. No fake connect buttons, fake metrics, fabricated state, decorative settings masquerading as functionality, or simulated inference presented as a trained model. Clearly distinguish a design mockup from live software.
- Settings should expose real preferences, provider status, hardware/capabilities, resource limits, privacy, data and security controls as supported. Separate personal preferences from project configuration. Never imply a provider account is connected without a verified authorized connection.
- Test the actual browser workflow, including state changes, reload persistence, keyboard interaction, errors and recovery. Check console errors and network responses. Syntax tests and API tests complement but do not replace browser tests. Verify the live server serves the intended current folder/commit, not the old prototype.

## 5. Intelligent assistant and orchestration

- Use provider-independent adapters and typed, versioned tool contracts. A model's name or claimed capability is not evidence of quality. Benchmark actual output accuracy, structured results, tool-call reliability, latency and cost before assigning it a role. No assumption of access to an API subscription or token balance.
- Keep server-side policy authoritative. LLM suggestions cannot directly execute SQL, arbitrary shell commands, access credentials, bypass auth, grant privileges, spend money or declare success. Use validated scoped commands and explicit approvals for destructive, external, costly or irreversible actions.
- Support read-only Ask, proposal Plan and authorized Build modes. Pin context to exact project/spec revisions and selected node IDs. Validate proposals, display diffs and affected layers, check shapes/checkpoint compatibility, and apply only against the correct revision. Never silently change a user's explicit scratch/pretrained choice.
- Intelligent UI must use a bounded registry of typed components backed by actual entities and evidence. Render safe text, validate tool results, reject unknown/malformed component types and provide fallback. Do not execute model-generated HTML/JS or allow arbitrary URLs or privileged actions.
- Persist accepted instructions before acknowledgement; allow queued edits/reordering/removal, explicit steering at safe boundaries and cancellation. One mutating lane per project; parallel reads only where safe. Distinguish stopping assistant work from cancelling a training job.
- Bound all model/tool loops: explicit maximum turns, tool calls, wall-clock deadline, retry count, token/cost cap and stop conditions. Use exponential backoff with jitter for transient failures; do not retry permanent errors or unknown external outcomes blindly. Escalate unresolved failures rather than looping, respawning agents or repeating the same plan.
- Avoid stale or bloated context. Retrieve relevant current code, constraints and results; keep small authoritative state references, treat external documents as untrusted data, and invalidate stale cached context. Fresh sessions may help but do not replace canonical state. Never rely on a giant instruction file alone for correctness.

## 6. Model engineering and compute

- Support true scratch initialization and clearly identified pretrained adaptation. Do not substitute an unrelated chatbot, pretend to train, or infer success from a model's assertion. Use actual training, measured evaluation, real inference and independently reloadable artifacts.
- Pin code, architecture, dataset, tokenizer, checkpoint, library versions, seed, hardware, recipe and license/provenance. Verify source hashes and safe formats; disable untrusted remote code and unsafe deserialization. Use SafeTensors where supported. Keep base dependencies explicit for adapter-only exports.
- Validate datasets: bounded size, schema, labels, encoding, duplicate/conflicting rows, split leakage, class balance, provenance and license. Use train-only learned preprocessing; preserve an untouched evaluation holdout. Never claim real-world quality from a tiny or reused synthetic fixture. Report sample counts, baseline, measured metrics, failure cases and limitations.
- Verify actual architecture changes through schema/shape checks, finite forward/backward results, memory profile and checkpoint compatibility. Use constrained supported templates initially. Arbitrary code execution requires proven isolation and appropriate authorization.
- Estimate memory, runtime and cost before training; profile a small batch first. Bound epochs, steps, memory, duration, concurrency and artifact growth. Save valid checkpoints where supported. Do not silently alter the task, switch providers or fall back to paid compute.
- Distinguish local execution, manual notebook export, authorized API-managed execution and imported artifacts. Google Colab, Kaggle and MoLab integrations must respect actual API access, account ownership, usage terms, quota and allowed commercial purpose. No unauthorized tunnels, quota circumvention, account sharing, hidden background GPU service or fabricated connection. Free compute is not guaranteed.
- Never collect passwords in chat. Use official OAuth or authorized API credentials, least privilege, secure local/production secret storage, consent and revocation. Verify runtime eligibility and provider capabilities before dispatch; label who pays. Get explicit approval before starting paid resources or granting new access.
- Record launch idempotency keys, provider job identifiers, lease/fence and state. Reconcile unknown results before retry; cancellation is not confirmed until the provider/worker confirms. Verify imported artifacts separately and distinguish user-reported metrics from independently measured evidence.

## 7. Backend, security and reliability

- Keep domain logic modular with explicit interfaces. Production target uses PostgreSQL and scoped object storage; SQLite is a local development adapter. Choose one durable orchestration owner, not competing queue engines. Keep API, worker and web boundaries clear.
- Persist immutable revisions, dataset versions, run inputs, artifacts and audit events. Require optimistic revision checks, transactions and idempotency for mutations. Reject stale writes; use scoped identities, bounded concurrency, durable leases and fencing. Commit state and outbox events atomically; clients deduplicate/replay event IDs and recover from gaps.
- Use authenticated server-side authorization for every tenant-owned object and action. Test cross-tenant BOLA/IDOR, privilege escalation and unsafe sharing. Enforce tenant-scoped storage and database access; do not trust client IDs, LLM context or hidden UI. Current unauthenticated local app must stay on loopback only; never expose it publicly.
- Validate all inputs at boundaries, enforce actual streamed request/response size limits and strict schemas. Protect against SQL injection, XSS, CSRF, SSRF (including redirects/DNS rebinding and metadata endpoints), path traversal, unsafe files/archives, prompt injection, malicious dependencies, arbitrary code execution and resource exhaustion. Use allowlists where appropriate; do not rely solely on deny lists.
- Use safe artifact parsing, checksums, scoped signed transfer, quarantine and expiry. Avoid logs or exports containing raw private data or credentials. A checksum is integrity evidence, not proof of trusted origin or safe behavior. Apply least privilege, secret rotation and dependency vulnerability scanning.
- Set explicit timeout, retry, cancellation and resource policies. No uncontrolled polling, unbounded loops, duplicate dispatch, busy waiting or zombie processes. Reconcile on restart and prevent multiple active instances from mutating the same local state. Provide user-visible errors and recoverable state, not silent fallbacks.
- Measure real service health, run/queue age, failure rates, latency, resource use, spend, and reconciliation state. Use structured logs, traces, correlation IDs and alerts as appropriate. Do not call a local health endpoint production observability. Test backups/restores, migration rollback, interrupted jobs, provider failure and service restarts.
- Public launch requires verified auth/tenant isolation, execution sandbox, abuse controls, budgets, backups, monitoring, recovery, deployment rollback and tested scalability. Do not launch merely because the UI runs locally.

## 8. Testing, release and evidence gates

- Establish baseline checks before major changes; preserve failing evidence and reproduce bugs. Use targeted unit tests, API/schema contract tests, database migration tests, integration tests, concurrency/idempotency tests, browser E2E, security tests, and load/soak/chaos tests appropriate to the change. Run full regression suite before promotion.
- Run lint, format, type and static checks, dependency/security scans and build in the appropriate environment. Use maintained tools with pinned versions and repeatable commands. Do not claim a scan was run if tooling is unavailable. Do not bypass a failing gate to make output look successful.
- Test negative cases, stale revisions, double-click/retry, concurrent writes, missing dependencies, provider outage, invalid credentials, corrupted artifacts, interruption, restore, slow clients, quotas and cancellation. Real user journeys matter more than test count. Do not weaken assertions merely to get green results.
- Record exact commit, environment, command, test count/results, actual metrics, artifacts, failures, limitations and evidence location. Separate proposed, implemented, locally verified, remotely verified, blocked and released. A successful write, Git push or generated test does not mean execution passed. Never hide failures.
- Keep CI checks and production release steps separate. Stage before public deployment, use versioned artifacts, verify smoke tests and monitoring, and test rollback of code plus compatible data changes. No force pushes, unreviewed main merges or silent production deploys.
- Before completion, reconcile actual features against the handbook and acceptance criteria. Inspect UI/API callers after removals, dead code and resource usage; verify Git cleanliness and branch/remote. Update README, API docs and evidence records to match reality. Report remaining blockers, assumptions and exactly what intervention is needed.
- Ask the founder only for necessary decisions, credentials/consent through secure flows, authorization, paid resources or access blockers. Do not make them enumerate ordinary product interactions. Do not promise background work or future delivery unless a supported scheduled workflow is actually set up.

## 9. Required per-change checklist

- [ ] Correct repository/branch; user changes and baseline preserved.
- [ ] Requirement, research or prior decision, scope and acceptance tests identified.
- [ ] Impact analysis includes all affected callers, contracts, routes, schemas, dependencies and UI states.
- [ ] Replaced/removed implementations have no unexplained remaining references or dead controls; migration paths explicitly documented.
- [ ] Security, permissions, data integrity, resource budgets, timeouts, cancellation and rollback reviewed.
- [ ] Targeted tests, appropriate regression/browser/contract/security checks executed; failures retained and reported.
- [ ] Running build and intended Git commit verified; no false connected/finished/production claims.
- [ ] Docs and evidence updated; outstanding blockers and limitations identified; commit/push only to authorized Tensoraft branch.

**Enforcement:** These rules are necessary but not sufficient. Convert each critical invariant into executable tests, CI checks or server-side constraints. A checklist checked by an AI without evidence is not a release gate.
