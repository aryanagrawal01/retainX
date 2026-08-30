# CLAUDE_CONTEXT.md

Long-term context for future AI sessions working on RetainX. This is not
user-facing documentation (see [`README.md`](README.md) for that) — it's a
dense reference so a fresh session doesn't have to re-derive the whole
codebase from scratch.

## Project goal

Enterprise customer-retention intelligence platform: ingest customer +
behavioral event data, predict churn with an explanation, quantify revenue
at risk, recommend and run retention campaigns, and feed campaign outcomes
back into the next model retraining run (closed loop). Built to a fixed,
front-loaded 16-milestone architecture written before any code
(`docs/ARCHITECTURE.md`, 28 sections). All 16 milestones are complete as of
the M16 commit (`162097c` and follow-ups). There is no M17 in the plan —
anything past this point is Horizon 1/2/3 roadmap (`docs/ARCHITECTURE.md`
§27), not a queued milestone. Check `git log` before assuming more
milestone work is pending.

## Architecture (one paragraph)

Layered clean architecture, single Python process, no separate backend/API
process: `ui (Streamlit) -> AppFacade -> feature services -> repository
protocols -> SQLAlchemy repos -> PostgreSQL`. `AppFacade`
(`src/retainx/app/facade.py`) is the *only* module `ui/` may import — never
repositories, never ORM entities. Each feature service method opens exactly
one `UnitOfWork` (one DB transaction), does its work + writes its audit
entry in that same transaction, and commits; two services never call each
other's *mutating* methods (the one documented exception: `ReportService`
and `CopilotService` call other services' read-only `get_*` methods
directly — ADR-0011 decision 1, ADR-0015 decision 1). The DI container
(`src/retainx/app/container.py`) is the composition root; every service
constructor dependency is wired there AND in `tests/harness.py` (the
in-memory test double of the same object graph) — **any new constructor
parameter on a service requires updating both files, plus any test that
constructs the service directly instead of via the harness.**

## Folder purposes (quick index)

- `src/retainx/core/` — dependency-free primitives: exceptions,
  `AuthContext`, pagination, state machine, clock abstraction
  (`FixedClock` for tests), the RBAC guard (`authz.py`).
- `src/retainx/domain/` — entities (SQLAlchemy models), enums, read models
  (plain value objects on repo contracts), `interfaces/` (Protocol classes
  for repos/gateways/UoW — domain declares, infra implements).
- `src/retainx/infrastructure/` — SQLAlchemy repo implementations, the
  local file store, DB engine/session/UoW/migrations.
- `src/retainx/features/*/` — one package per capability. Always
  `service.py` + `schemas.py`; sometimes a pure-logic module with zero I/O
  so the hard parts unit-test without a DB (`churn/training.py`,
  `copilot/resolvers.py`, `business_rules/evaluator.py`,
  `recommendations/affinity.py`).
- `src/retainx/ml/` — shared ML plumbing only, no feature-specific logic:
  `models.py` (from-scratch LogisticRegression + gradient-boosted trees),
  `calibration.py`, `split.py`, `evaluation.py`, `explain.py` (SHAP-style,
  from scratch), `pipeline.py`, `registry.py` (joblib serialize).
- `ui/pages/` — 23 numbered Streamlit pages. Import only `auth_gate`
  (sibling) and `retainx.features.*.schemas` (DTOs) + `AppFacade` — never
  repositories or entities (Ruff-enforced import rule).
- `tests/harness.py` — the full fake service graph mirroring
  `container.py`'s wiring, minus the database. `tests/fakes*.py` — one
  in-memory repository implementation per aggregate. `tests/factories.py` —
  shared builders (`KNOWN_PASSWORD`, `FIXED_NOW`, `unique_email`, etc.).
- `scripts/seed_demo_data.py` — realistic end-to-end demo generator, real
  facade calls + real CSV import pipeline, with one exception: feature
  snapshots feeding churn/CLV *training* are backdated directly (bypassing
  `compute_features`) because that service always computes as of "now" and
  training needs its label window already elapsed — same technique every
  training test in this repo uses.

## Business logic load-bearing facts

- **RBAC**: 5 roles (`Role` enum: admin, executive, analyst,
  campaign_manager, readonly). Central `Permission` enum + `PERMISSION_MATRIX`
  dict (`core/authz.py`) is the single source of truth — cross-checked by
  `tests/security/test_rbac_matrix.py` against `ARCHITECTURE.md` §17.3
  verbatim. Every guarded service method calls `guard.require(ctx, Permission.X)`
  as its first line.
- **Tenant isolation**, 4 layers: (1) `org_id` only ever comes from the
  verified `AuthContext`, never client input; (2) org-scoped repositories
  (base class requires `org_id`, no unscoped query path exists —
  pre-auth lookups are named `*_global` as the explicit exception);
  (3) PostgreSQL RLS via a transaction-local GUC `app.current_org`, fails
  closed when unset — **superusers bypass RLS even under FORCE**, so
  `tests/security/test_rls.py` switches into a non-privileged
  `retainx_rls_probe` role via `SET LOCAL ROLE` to actually prove the
  policies; (4) `tests/security/test_tenant_isolation.py`.
- **Churn/CLV training leakage safety**: a training row's label is only
  knowable once the outcome window (90-day default horizon for churn,
  365-day fixed for CLV) has *fully elapsed* relative to "now" —
  `ml/split.py` / the dataset-assembly functions filter out any snapshot
  whose window hasn't elapsed yet. This is why every test/demo-data script
  backdates `FeatureSnapshot.computed_at` rather than using the real
  `compute_features` (which always computes as-of "now").
- **Exactly one production model per type per org** — enforced by a
  partial unique index on `ml_models`, not just application logic.
- **Predictions/scoring never recompute features** — always reads the
  customer's latest *stored* `FeatureSnapshot`; batch scoring is
  idempotent (unchanged snapshot -> no new prediction row).
- **Closed loop**: `CampaignService.record_outcome` (recording a
  retained/churned outcome) does two things in the *same transaction*:
  updates `action_effectiveness` Bayesian rates (read by the next
  recommendation run) and, on a confirmed churn, sets
  `customer.status=CHURNED` / `customer.churned_at` (read by the next
  churn-model training run). No separate labels table.
- **Copilot has zero LLM/AI-API involvement.** `intents.py` is a
  keyword-*group* matcher (all keywords in >=1 group present as a
  substring -> intent matches); `resolvers.py` are pure functions over
  already-fetched DTOs; an unmatched question raises
  `CopilotCannotAnswerError` naming what's missing. Never invent a number.
- **Action catalog + default business rules are lazily seeded per-org**,
  not at org registration — `RecommendationService` seeds them on first
  read/generate via `has_any()`/`ensure_default_*` (ADR-0011 decision 2).
  This matters for anything creating a campaign in a fresh org: the action
  catalog won't exist until recommendations have been generated at least
  once, or you seed it directly.

## Data flow (see README for the Mermaid diagram)

CSV/XLSX upload -> column mapping -> row validation/coercion -> upsert
customers / insert events (one transaction) -> `fs_v1` feature snapshot ->
{health score, segmentation, churn training/scoring, CLV} -> root-cause
attribution + revenue-at-risk aggregation -> recommendations (filtered
through business rules) -> campaign -> outcome recorded -> feeds back into
both action-effectiveness priors and the next training set.

## API overview

**There is no HTTP API.** `AppFacade` methods are the API surface, called
in-process. If asked to "add an endpoint," the right target is a new
`AppFacade` method delegating to a (possibly new) feature service — not a
route file, because there is no routing layer.

## Deployment

Three targets, same `docker/Dockerfile` + `docker/entrypoint.sh`:
`docker-compose.yml` (dev), `docker-compose.prod.yml` (hardened: pinned
images, resource limits, rotated logs, no insecure defaults — added M16,
**never run against a real Docker engine in this dev environment, only
YAML-validated**), `render.yaml` (Render Blueprint — added post-M16 at
user request, **has been used for a real deploy**). `entrypoint.sh`
normalizes managed-Postgres URLs (`postgresql://`/`postgres://` ->
`postgresql+psycopg://`) and honors a provider-assigned `PORT` env var.

**Known deploy gotcha already hit and fixed**: `joblib` (used by
`ml/registry.py` for model serialization) was missing from
`pyproject.toml`'s `dependencies` — worked locally only because it was
already sitting in the dev venv from earlier in the project's history.
Surfaced as `ModuleNotFoundError` on a clean Render build; fixed in commit
`628687a`. If another "works locally, fails on a clean deploy" report comes
in, suspect the same class of bug: something present in the long-lived
local `.venv` but never declared in `pyproject.toml`. A clean-room venv
install + `pkgutil.walk_packages` import sweep of `retainx.*` (done during
that fix) is the fast way to check for more of these.

## Testing

~1,130 tests, 4 suites (`tests/unit`, `tests/integration`, `tests/security`,
`tests/performance`), ~96% coverage (CI floor 90%). Integration/security/
performance need `TEST_DATABASE_URL` set or they skip. Local dev machine
has no Docker — a throwaway PostgreSQL instance is run directly via
`pg_ctl` from `C:\Program Files\PostgreSQL\16\bin` (not on PATH) on port
5433, with the Bash/PowerShell sandbox **disabled** for the `pg_ctl start`
call specifically (otherwise the postgres child process crashes with
`0xC0000142`). See the `local-postgres-for-integration-tests` memory for
the exact recipe.

## Known limitations (see README for the full list)

No REST API, no LLM, in-app-only notifications (no email/Slack, no
per-user preferences), no background job queue (everything runs
synchronously in the triggering request), no data-drift alerting, no GDPR
export/delete tooling, single-instance deployment only,
`docker-compose.prod.yml` unverified by execution, Render free tier has
ephemeral storage (uploads/reports/models wiped on redeploy).

## Extension points

- **New feature/service**: follow the established per-milestone pattern
  (see any ADR 0002-0017 for the shape): domain entities -> migration (with
  RLS policy) -> repository protocol + Sql/InMemory impls -> pure-function
  business logic (if any) -> service (guarded, one-txn, audited) ->
  container + facade + harness wiring -> unit tests -> integration tests ->
  security tests (RBAC matrix entry, tenant isolation) -> UI page(s) -> ADR
  -> README/ARCHITECTURE.md update.
- **New notification type or metric**: add to `NotificationType`/`MetricName`
  enum, call `NotificationWriter.emit_in` / `MetricsWriter.record_in` inside
  the triggering service's *existing* transaction (never open a second UoW
  for this).
- **A real API layer**, if ever needed: wrap `AppFacade` methods in a
  FastAPI app; the DTO/AuthContext discipline was deliberately kept clean
  for exactly this.

## Common pitfalls (already hit once in this codebase)

- Forgetting one of the 3 wiring points (service constructor, `container.py`,
  `tests/harness.py`) when adding a new service dependency — caught
  repeatedly by `pytest tests/integration -x`.
- SQLAlchemy sessions are **not autoflushed** — after `uow.session.add(...)`,
  a subsequent query in the same transaction needs an explicit
  `uow.session.flush()` first if it depends on that row existing.
- Detached-instance errors: don't access ORM entity attributes *after* a
  `with uow:` block has exited (session closed) — extract plain values
  inside the block instead.
- `IN (...)` queries over a caller-supplied, unbounded-cardinality
  collection must be chunked (~10k) — Postgres's 65,535-bound-parameter
  limit is real and was hit at 100k-row import scale (ADR-0017 decision 1).
- Prefer SQLAlchemy Core bulk `insert()` over per-row ORM `session.add()`
  once row counts run into the tens of thousands — ORM identity-map
  overhead dominates at that scale.

## Repository conventions

- Conventional Commits (`feat:`, `fix:`, `refactor:`, ...).
- One ADR per significant/deviating decision, numbered sequentially in
  `docs/adr/`, filed under the milestone that produced it.
- `black` (line length 100), `ruff` (`E,F,W,I,N,UP,B,SIM,TID,PL` selected,
  `PLR0913` globally ignored — services take many injected deps by
  design), `mypy --strict` on `src/` only (not `tests/` or `ui/`) — all
  four are CI gates, all four must pass before a commit lands.
- Docstrings/comments explain **why**, not what — well-named identifiers
  already say what; a comment earns its place only for a non-obvious
  constraint, invariant, or workaround.
