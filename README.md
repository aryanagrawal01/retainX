# RetainX

Enterprise customer-retention intelligence platform. RetainX ingests customer
and behavioural data, and is being built to predict churn, explain the drivers
behind it, quantify revenue at risk, and recommend and measure retention
campaigns in a closed loop.

This repository is an in-progress build that follows a fixed 16-milestone plan.
The architecture is fixed up front in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
(a 28-section design document); each milestone is implemented, tested, and
committed as a reviewable unit.

- **Tech:** Python 3.12, PostgreSQL 16, SQLAlchemy 2.0, Streamlit, pandas, Docker
- **Tests:** 1100+ (unit + PostgreSQL integration + security + performance), ~96% line coverage
- **Quality gates:** Black, Ruff, MyPy `--strict`, pytest — all enforced in CI

---

## Contents

- [What works today](#what-works-today)
- [Architecture](#architecture)
- [Security & multi-tenancy](#security--multi-tenancy)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Database & migrations](#database--migrations)
- [Testing](#testing)
- [Project layout](#project-layout)
- [Development workflow](#development-workflow)
- [Roadmap](#roadmap)

---

## What works today

| Milestone | Scope | Status |
|---|---|---|
| M1 — Platform skeleton & quality rails | Clean-architecture skeleton, config, structured logging, DB/session/unit-of-work, Alembic, health checks, DI container + facade, Docker, CI | ✅ complete |
| M2 — Identity, tenancy & RBAC | Organizations, users, sessions, invitations; JWT + server-side sessions; bcrypt auth with lockout; 5-role permission matrix; append-only audit log | ✅ complete |
| M3 — Customer domain & import pipeline | Customer + 5 event entities; CSV/XLSX import with column mapping, validation, upsert, and job lifecycle; data profiling; PostgreSQL row-level security | ✅ complete |
| M4 — Feature registry | `fs_v1` feature registry (27 as-of features), versioned feature snapshots, leakage guard (profiling delivered early in M3) | ✅ complete |
| M5 — Customer health engine | Nine-pillar 0–100 composite health score from features, configurable weights/thresholds, bands, history, distribution | ✅ complete |
| M6 — Segmentation | RFM (fixed-threshold R/F/M scores → 10 named segments), rank-based value tiers, and deterministic behavioural K-Means (silhouette k-selection); one membership per scheme, replaced on each run | ✅ complete |
| M7 — Churn model training | As-of training-set assembly (leakage-safe, censored), deterministic numpy pipeline (Logistic Regression + gradient-boosted trees), isotonic/Platt calibration, full evaluation (ROC-AUC/PR-AUC/Brier/…), and a versioned model registry with promotion (exactly one production model per type) | ✅ complete |
| M8 — Churn scoring & predictions | Load the production model and score customers from their latest compatible feature snapshots (never recomputed); versioned, append-only predictions with probability, predicted class, and risk band; deterministic + idempotent batch scoring; per-customer view and an org-level risk dashboard | ✅ complete |
| M9 — Root cause, CLV & revenue at risk | Deterministic SHAP-style attribution (exact for LogReg, Saabas path attribution for GBT) mapped to a 6-code business taxonomy, plus a confidence score, stored on every prediction; CLV via a gradient-boosted regressor with an always-available heuristic fallback (retention value = CLV × churn probability); org-wide MRR/ARR at risk with region/product/segment/band breakdowns, trend history, and a dollar-ranked at-risk queue | ✅ complete |
| M10 — Recommendations & business rules | Reason-code → action affinity map over an org-seeded action catalog; Bayesian-smoothed success probability (regresses to the catalog prior until real outcomes exist); expected-net-value ranking (top 3); declarative business rules (block/cap/require-approval/escalate) evaluated in priority order with every match recorded; accept/dismiss workflow | ✅ complete |
| M11 — Campaigns & closed-loop learning | Campaign lifecycle (draft → pending approval → approved/rejected → active → completed/cancelled → archived) with cohort resolution and frozen per-member baselines; contact/outcome tracking with realized retention lift, ROI, and cost-per-retained; outcomes update `action_effectiveness` Bayesian rates read by the next recommendation run *and* label the customer for the next model retraining run | ✅ complete |
| M12 — ROI simulator | What-if scenarios for a cohort + action: three-band (pessimistic/expected/optimistic) cost, expected customers retained, revenue saved, net gain, ROI %, and break-even uplift; uplift defaults from historical action-effectiveness data or an explicit override; save/list/compare scenarios; convert a saved scenario straight into a draft campaign carrying full provenance | ✅ complete |
| M13 — Dashboards & Customer 360 | Executive Dashboard (revenue at risk + trend, churn summary, health distribution, top root causes, active campaign ROI, dollar-ranked focus queue) and Analyst Dashboard (cohort explorer with CSV export, segment analytics, model performance, data quality) — both pure compositions of existing computations, no new derived metrics; full Customer 360 (profile, health trend, churn + root cause, CLV, event timeline merged across all 5 event streams, recommendations, campaign history) | ✅ complete |
| M14 — AI Business Copilot | Grounded natural-language Q&A over seven fixed intents (revenue at risk, top at-risk customers, churn drivers, segment stats, campaign performance, health distribution, CLV rankings) via a deterministic keyword/pattern matcher — never an LLM; every answer cites its metric and computation timestamp; unrecognized or adversarial questions get an honest "cannot answer," never a fabricated number | ✅ complete |
| M15 — Notifications, Reports & Audit Viewer | In-app notification center (critical risk, campaign approvals, import completed/failed, model retrained); PDF report library (Executive, Board, Campaign, Customer) generated with `fpdf2`; Admin audit log viewer with CSV export; Admin System Health panel of live operational counters | ✅ complete |
| M16 — Hardening, performance & production readiness | Performance tests at NFR-01..04 targets (found and fixed a bulk-import scale bug in the process); upload-fuzzing security suite; dependency audit (`pyjwt` bumped for known CVEs); a rehearsed, scripted backup/restore procedure; `docker-compose.prod.yml` with resource limits and rotated logs; an end-to-end demo-data generator | ✅ complete |

Concretely, with all 16 milestones complete, you can:

- Register an organization (the first user becomes its admin) and sign in.
- Invite teammates with a role; manage roles and deactivate users.
- Upload a customer or event file (CSV/XLSX), map its columns to the canonical
  schema, review row-level validation errors and a data-quality profile, then
  import — with correct partial/failed outcomes.
- Browse, filter, and inspect imported customers.
- Compute the `fs_v1` feature set (27 leakage-safe, versioned features) from the
  raw events and inspect any customer's feature vector.
- Compute a 0–100 customer health score (nine weighted pillars) with bands, a
  per-customer breakdown and trend, and an org-wide distribution — with the
  pillar weights and band thresholds tunable in Settings.
- Segment customers three ways — RFM (ten named segments from R/F/M scores),
  value tiers (rank-based Platinum/Gold/Silver/Bronze), and behavioural K-Means
  clusters (deterministic, silhouette-selected) — and inspect per-segment counts
  and any customer's memberships.
- Train a per-organization churn model on your feature history: leakage-safe
  as-of dataset assembly, a deterministic pipeline (Logistic Regression + a
  gradient-boosted-trees primary) with calibrated probabilities, a full holdout
  evaluation (ROC-AUC, PR-AUC, Brier, precision@top-decile, calibration bins),
  and a versioned registry — compare versions and promote the best to production
  (exactly one production model per type).
- Score customers for churn with the production model — from their latest
  feature snapshots (never recomputed), after checking feature-set
  compatibility. Predictions are versioned and append-only, batch scoring is
  deterministic and idempotent (only newer snapshots re-score), and you get a
  per-customer view (probability, predicted class, risk band, model + feature-set
  version) plus an org-level risk dashboard (distribution, high-risk queue).
- See *why* a customer is at risk: every prediction carries deterministic
  SHAP-style feature attribution (exact for the LogReg baseline, Saabas path
  attribution for the gradient-boosted primary — no `shap` package, same
  runtime constraint as scikit-learn/XGBoost), mapped to a business reason
  taxonomy (usage decline, complaint volume, late payments, low engagement,
  downgrade, price sensitivity) with a calibration- and completeness-based
  confidence score, plus an org-wide view of the most common drivers.
- Estimate customer lifetime value — a gradient-boosted regressor predicts
  12-month forward revenue from the same feature registry churn uses, with an
  always-available heuristic fallback (expected lifespan from monthly churn
  probability × MRR × margin) for cold start. Retention value (CLV × churn
  probability) ranks customers by what saving them is worth.
- See total revenue at risk — MRR/ARR exposure summed from every customer's
  MRR × churn probability, broken down by region, product, RFM segment, and
  risk band, with trend history and a dollar-ranked at-risk queue.
- Get ranked retention recommendations per at-risk customer — candidates from
  a reason-code → action affinity map, scored by Bayesian-smoothed success
  probability × retention value minus cost, filtered through your business
  rules (every match recorded), top 3 kept with a plain-language rationale.
  Accept or dismiss each one; regenerating supersedes the previous batch.
- Manage business rules (Admin) — declarative block/cap-discount/require-
  approval/force-escalate guardrails evaluated in priority order, with three
  built-in defaults (cap low-value discounts, escalate Platinum, VIP approval)
  seeded per org and fully editable.
- Build a campaign (Admin/Campaign Manager) targeting a customer cohort filter
  with a chosen action, budget, and cost per customer; submit it for approval
  and have an Admin/Executive approve or reject it (a rejection can be
  resubmitted without rebuilding the campaign).
- Activate an approved campaign — the cohort is resolved and enrolled, and
  each member's churn probability and MRR are frozen as a baseline at that
  instant, so realized lift is always measured against what they looked like
  when targeted, not their current state.
- Track campaign members — mark contacted, mark the action delivered, and
  record a per-member outcome (retained/churned/excluded), individually or in
  bulk. A retained/churned outcome updates the action's Bayesian success rate
  (segmented by value tier and risk band) that the recommendation engine
  reads on its next run, and a confirmed churn labels the customer
  (`churned_at`/status) for the next model retraining run — closing the loop
  from recommendation to campaign to model without a separate labels table.
- See realized campaign performance — contacted/retained/churned/pending
  counts, observed vs. expected retention rate and lift, revenue saved, and
  realized ROI / cost per retained customer.
- Simulate a retention campaign before building it — pick an action and a
  cohort filter, get pessimistic/expected/optimistic estimates of cost,
  expected customers retained, revenue saved, net gain, ROI, and the
  break-even uplift; the uplift itself defaults from the action's historical
  effectiveness (or override it to explore a hypothesis).
- Save a scenario, list your saved scenarios, and compare several side by
  side.
- Convert a saved scenario straight into a draft campaign — the action,
  cohort filter, and cost per customer carry over, the budget seeds from the
  scenario's expected campaign cost, and the campaign remembers which
  scenario it came from.
- See the Executive Dashboard — MRR/ARR at risk with trend, a churn summary,
  health distribution, top root causes, active-campaign ROI, and a
  dollar-ranked focus queue — every number a direct read of a computation an
  earlier milestone already made and stored.
- See the Analyst Dashboard — filter/search the customer cohort and export it
  as CSV, segment analytics, model performance across versions, and the
  latest data-quality profile.
- Open a full Customer 360 for any customer — profile, health trend chart,
  churn probability with root-cause drivers, CLV, an event timeline merged
  and sorted across all five event streams (transactions, usage, tickets,
  payments, NPS), current recommendations, and full campaign history.
- Ask the AI Business Copilot a question in plain English — "How much
  revenue is at risk?", "What's driving churn?", "How is our campaign
  performing?" — and get a grounded answer with a citation (metric name +
  computation timestamp), or an honest "I can't answer that from available
  data" for anything outside its seven supported intents. Never a free-form
  LLM, never a fabricated number.
- See your notification center — new critical-risk customers, a campaign
  pending your approval, an import finishing (or failing), or a model
  retraining — each fired atomically with the event that triggered it; mark
  one or all as read.
- Generate a PDF report — Executive Summary, Board Report, Campaign Report,
  or Customer Report — each one stamped with who generated it, when, and the
  data-as-of timestamp; browse and re-download anything in your report
  library.
- (Admin) Browse the append-only audit log with an action filter and export
  the visible page to CSV.
- (Admin) Check the System Health panel — live counts (and, where
  meaningful, totals/averages) of logins, imports, scoring runs, prediction
  latency, Copilot answer/cannot-answer ratio, and business-rule blocks,
  aggregated over a selectable rolling window.

- Performance is verified, not assumed — a test suite asserts NFR-01..04
  targets (dashboard/Customer 360 render time at 20k customers, batch churn
  scoring throughput, CSV import throughput, Copilot latency) against a real
  seeded volume, and that work found and fixed a genuine scale bug (see
  ADR-0017).
- Rehearse a real backup and restore with `scripts/backup.sh` /
  `scripts/restore.sh` (`docs/runbooks/backup-restore.md`); generate a full,
  realistic demo organization in one command with
  `scripts/seed_demo_data.py`; deploy with `docker-compose.prod.yml`
  (resource limits, rotated JSON logs, no insecure defaults).

All 16 planned milestones are complete: the platform, security model, data
pipeline, feature layer, health engine, segmentation,
churn/CLV/root-cause/revenue-risk analytics, recommendations, campaigns with
closed-loop learning, the ROI simulator, dashboards + Customer 360, the AI
Business Copilot, notifications/reports/audit, and now hardening +
production readiness. See ARCHITECTURE.md section 27 for what's next
(Horizon 2+: LLM-layered Copilot, uplift modeling, real-time ingestion,
Kubernetes/managed Postgres).

---

## Architecture

RetainX uses a layered clean architecture. Dependencies point inward only:
`ui → application (features) → domain`, with `infrastructure` implementing
interfaces the domain declares.

```
Streamlit pages (ui/)
        │  calls typed methods, receives DTOs only
        ▼
AppFacade  ──►  DI container (composition root)
        │
        ▼
Feature services (features/*/service.py)   ← all business logic, authz, transactions
        │
        ▼
Repository & gateway protocols (domain/interfaces)
        │  implemented by
        ▼
SQLAlchemy repositories / file store (infrastructure/)
        │
        ▼
PostgreSQL
```

A few decisions worth calling out:

- **The service layer is the API.** Streamlit is the only client in this phase,
  so there is no separate HTTP process. Every UI action goes through
  `AppFacade`, which delegates to feature services. Each service method takes an
  `AuthContext` (identity derived from the verified JWT) and returns Pydantic
  DTOs — ORM entities never cross the service boundary. This keeps the door open
  to extracting a FastAPI layer later without touching business logic.
- **One unit of work per use case.** A service method opens a `UnitOfWork`
  (one transaction), does its work, writes its audit entry in the same
  transaction, and commits. Any exception rolls the whole thing back.
- **Business logic lives in services, not repositories or UI.** Repositories are
  thin, typed, and org-scoped; the UI is presentation only and imports nothing
  below the facade.
- **Every decision that deviates from the design doc is recorded** as an ADR in
  [docs/adr/](docs/adr/).

---

## Security & multi-tenancy

Tenant isolation is defense-in-depth, four independent layers:

1. **Auth context.** `org_id` comes only from the verified JWT/session, never
   from client input. No service method accepts an org id from the UI.
2. **Org-scoped repositories.** Every tenant-owned query goes through a base
   repository that requires `org_id` and filters on it; there is no code path to
   run an unscoped query. Pre-authentication lookups (login, session
   verification, invitation acceptance) are the only exceptions and are
   explicitly named `*_global`.
3. **PostgreSQL row-level security.** Business tables have `ENABLE` +
   `FORCE ROW LEVEL SECURITY` with a policy keyed to a transaction-local GUC
   (`app.current_org`) set by the unit of work. The predicate fails closed: with
   the GUC unset, a query returns nothing. See the deployment note below.
4. **Tests.** A dedicated isolation suite creates two organizations and attempts
   cross-tenant reads/writes through every repository and service path; it is a
   required check.

Authentication and authorization:

- Passwords hashed with **bcrypt** (cost ≥ 12). Login is rate-limited: 5 failed
  attempts locks the account for 15 minutes.
- Sessions are a **JWT paired with a server-side session row**, so logout,
  password change, and deactivation genuinely revoke access (stateless JWTs
  can't). Idle timeout and absolute lifetime are enforced against the session
  row.
- **Role-based access control** with five roles (admin, executive, analyst,
  campaign manager, read-only). Permissions are checked in the service layer via
  a central guard, deny-by-default. UI role-gating is convenience only.
- **Audit log** is append-only (the migration revokes `UPDATE`/`DELETE`); every
  auth event and mutation is recorded, and denied actions are logged even though
  their transaction rolls back.

> **Deployment note (row-level security).** PostgreSQL superusers bypass RLS
> even under `FORCE`. The default user in the dev Docker stack is a superuser,
> which is fine locally (layers 1, 2, and 4 still hold and are tested). **In
> production, connect as a dedicated non-superuser, non-`BYPASSRLS` role** so
> layer 3 is active. This is documented in
> [ADR-0004](docs/adr/0004-m3-import-and-rls-decisions.md), and the RLS test
> suite proves the policies by switching into a non-privileged role.

---

## Tech stack

| Area | Choice |
|---|---|
| Language | Python 3.12 |
| Web / UI | Streamlit 1.41 |
| Database | PostgreSQL 16 |
| ORM / migrations | SQLAlchemy 2.0 (typed), Alembic 1.14 |
| DB driver | psycopg 3 |
| Validation / settings | Pydantic 2, pydantic-settings |
| Auth | PyJWT (HS256), bcrypt, email-validator |
| Data / import | pandas 2, numpy 2, openpyxl |
| Logging | structlog (JSON in prod, console in dev) |
| Tests | pytest, pytest-cov |
| Lint / format / types | Ruff 0.8, Black 24.10 (line length 100), MyPy 1.13 (`strict`) |
| Packaging / deploy | Docker, Docker Compose |

Direct dependencies are pinned in [pyproject.toml](pyproject.toml).

---

## Getting started

### Option A — Docker (recommended)

Requires Docker with the Compose plugin. From a clean checkout:

```bash
docker compose up --build
```

This starts two services: `db` (PostgreSQL 16) and `app`. The app container
waits for the database to become healthy, runs `alembic upgrade head`, then
launches Streamlit. Open <http://localhost:8501>.

- App: <http://localhost:8501>
- PostgreSQL: `localhost:5432` (user/password/db all `retainx`)

The compose stack sets a dev-only `JWT_SECRET`; override it (via `.env` or the
shell) for anything beyond local experimentation.

### Production deployment

`docker-compose.prod.yml` hardens the dev stack: pinned images, restart
policies, CPU/memory limits, rotated JSON logs, and no insecure defaults.

```bash
JWT_SECRET=$(python -c "import secrets; print(secrets.token_urlsafe(48))") \
POSTGRES_PASSWORD=<a real secret> \
docker compose -f docker-compose.prod.yml up -d --build
```

Seed a full working demo once the stack is healthy:
`DATABASE_URL=... python scripts/seed_demo_data.py` (see
[scripts/seed_demo_data.py](scripts/seed_demo_data.py)). Back up and restore
with `scripts/backup.sh` / `scripts/restore.sh` — see
[docs/runbooks/backup-restore.md](docs/runbooks/backup-restore.md).

### Option B — local Python

Requires Python 3.12+ and a reachable PostgreSQL 16.

```bash
python -m venv .venv
# Windows:        .venv\Scripts\activate
# Linux / macOS:  source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env      # then edit DATABASE_URL and JWT_SECRET
alembic upgrade head
streamlit run ui/Home.py
```

---

## Configuration

All configuration comes from the environment (12-factor) and is validated at
startup — the process refuses to boot on missing or invalid values, with a
single clear error. See [.env.example](.env.example) for a copyable template.

| Variable | Required | Default | Notes |
|---|---|---|---|
| `DATABASE_URL` | yes | — | Must start with `postgresql+psycopg://` (or `postgresql://`) |
| `JWT_SECRET` | yes | — | Minimum 32 characters |
| `ENVIRONMENT` | no | `dev` | `dev` \| `test` \| `prod` — controls log rendering |
| `LOG_LEVEL` | no | `INFO` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` \| `CRITICAL` |
| `SESSION_IDLE_MINUTES` | no | `60` | Sliding idle timeout (5–1440) |
| `SESSION_ABSOLUTE_HOURS` | no | `12` | Hard session lifetime (1–168) |
| `UPLOAD_MAX_MB` | no | `50` | Import upload size cap (1–500) |
| `BCRYPT_ROUNDS` | no | `12` | Password hashing work factor (12–16) |
| `DATA_DIR` | no | `var` | Root of the org-partitioned on-disk file store |
| `ALEMBIC_INI` | no | `alembic.ini` | Used by the readiness check |

Generate a secret with: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

---

## Database & migrations

Schema changes are managed exclusively by Alembic. Migrations are hand-written
(not autogenerated) and reviewed; an integration test compares the migrated
schema against the ORM metadata to catch drift.

```bash
alembic upgrade head          # apply all migrations
alembic downgrade -1          # roll back one
alembic history               # list revisions
```

Current revisions:

| Revision | Adds |
|---|---|
| `0001` | Baseline (establishes the version table) |
| `0002` | `organizations`, `users`, `sessions`, `invitations`, `audit_logs` |
| `0003` | `customers`, 5 event tables, `import_jobs`, `data_profiles`, and RLS policies on all business tables |
| `0004` | `feature_snapshots` (+ RLS policy) |
| `0005` | `health_scores`, `org_settings` (+ RLS policies) |
| `0006` | `segments`, `segment_memberships` (+ RLS policies) |
| `0007` | `ml_models` (+ RLS policy, one-production partial unique index) |
| `0008` | `churn_predictions` (+ RLS policy) |

The app container runs `alembic upgrade head` on startup, so a fresh
`docker compose up` needs no manual migration step.

---

## Testing

The suite is split by what each test needs:

- **Unit** (`tests/unit/`) — services with in-memory fakes and pure logic
  (validation, coercion, profiling, feature registry, health pillars/engine,
  RFM grid, value tiers, K-Means clustering, the churn ML stack — estimators,
  calibration, metrics, splitting, dataset assembly, pipeline reproducibility —
  state machines, tokens, passwords). No database; runs anywhere.
- **Integration** (`tests/integration/`) — repositories and end-to-end flows
  (import, features, health, segmentation, churn training + scoring) against a
  **real PostgreSQL**.
- **Security** (`tests/security/`) — the full RBAC permission matrix (every role
  × every guarded method), tenant isolation across two orgs, DB-level RLS
  enforcement, and upload fuzzing (oversized/malformed/adversarial files must
  fail safely, never crash).
- **Performance** (`tests/performance/`) — `slow`-marked tests that seed large
  volumes to check every performance NFR: dashboard/Customer 360 render time
  at 20k customers (NFR-01), batch churn-scoring throughput (NFR-02), CSV
  import throughput (NFR-03), and Copilot answer latency (NFR-04).

Integration and security tests that need a database are gated on
`TEST_DATABASE_URL`; without it they skip with a clear reason (so the unit suite
runs cleanly on a machine with no database).

```bash
# Unit + everything that needs no DB
pytest

# With coverage (CI enforces a 90% floor; currently ~96%)
pytest --cov --cov-report=term-missing

# Include the PostgreSQL-backed tests (compose stack running)
# PowerShell:
$env:TEST_DATABASE_URL = "postgresql+psycopg://retainx:retainx@localhost:5432/retainx"
# bash:
export TEST_DATABASE_URL="postgresql+psycopg://retainx:retainx@localhost:5432/retainx"
pytest
```

> Note: the integration/security tests write to a test database. Point
> `TEST_DATABASE_URL` at a database you're happy to have mutated (the compose
> `retainx` database is fine locally; CI uses a throwaway `retainx_test`).

---

## Project layout

```
docs/
  ARCHITECTURE.md            # 28-section design document (the source of truth)
  adr/                       # architecture decision records (0001–0004)
src/retainx/
  config/                    # environment settings, validated at boot
  core/                      # cross-cutting primitives with no other deps:
                             #   exceptions, auth context, pagination,
                             #   state machine, clock, authz guard, text utils
  domain/
    entities/                # SQLAlchemy models (organization, user, customer,
                             #   events, imports, platform)
    enums.py                 # domain enums (roles, statuses, import types)
    read_models.py           # value objects on the repository contract
    interfaces/              # repository & gateway protocols, unit-of-work
  infrastructure/
    db/                      # engine, session factory, unit of work, migrations
    repositories/            # SQLAlchemy repository implementations
    file_store.py            # org-partitioned local file store
  features/                  # application layer, one package per capability:
    auth/  organization/  audit/  customers/  imports/  profiling/
    feature_engineering/     #   the fs_v1 registry + snapshot service
    health/  settings/       #   health scoring engine + tunable org settings
    segmentation/            #   RFM, value tiers, behavioural K-Means clustering
    churn/                   #   training (training.py) + scoring (scoring.py),
                             #   registry service + inference service
  ml/                        # shared ML plumbing (numpy; no feature logic)
    models.py  calibration.py  split.py  evaluation.py  pipeline.py  registry.py
  app/
    container.py             # DI container (composition root)
    facade.py                # the single entry point the UI may import
  observability/             # structured logging, health/readiness checks
ui/
  Home.py                    # sign-in / registration / workspace shell
  auth_gate.py               # session verification + role gating for pages
  pages/                     # Team, Import, Import Jobs, Customers
tests/
  unit/  integration/  security/    # plus shared fakes, factories, harness
docker/                      # Dockerfile + entrypoint
.github/workflows/ci.yml     # format → lint → types → tests → image build
```

The import pipeline (in `features/imports/`) is the most involved piece so far:
a file `reader` (CSV/XLSX → DataFrame), a `spec` of canonical fields per entity
type, `mapping` from source columns to those fields, a row-level `validation`
engine with type `coercion`, `records` builders, a job `lifecycle` state
machine, and a `service` that ties them together and drives the
`pending → validating → importing → completed/partially_completed/failed` flow.

---

## Development workflow

- **Branches & commits.** Short-lived branches off `main`; Conventional Commits
  (`feat:`, `fix:`, `refactor:`, …).
- **Quality gates.** All four must pass before a commit lands; CI runs them on
  pushes to `main` and on every pull request:

  ```bash
  black --check src tests ui
  ruff check src tests ui
  mypy                       # strict, on src/
  pytest
  ```

- **CI** ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the gates,
  the full test suite against a PostgreSQL service container, a coverage check,
  and a Docker image build.
- **Definition of done** for a change: code + tests + types + docs, a migration
  if the schema changed, audit/log coverage for new mutations, and an ADR for
  any significant or deviating decision. Coding standards are in
  ARCHITECTURE.md §21–22.

---

## Roadmap

All 16 planned v1.0 milestones are complete (see
[ARCHITECTURE.md §28](docs/ARCHITECTURE.md) for the full plan and
per-milestone exit criteria). What's next lives in
[ARCHITECTURE.md §27](docs/ARCHITECTURE.md) — near-term (Horizon 1): richer
notification channels (email/Slack), per-user notification preferences
(FR-NOT-02), and data-drift alerting; further out (Horizon 2+): an
LLM-layered Copilot, uplift modeling, real-time event ingestion, and a move
to Kubernetes with a managed Postgres.

## Operations

- **Backups:** `scripts/backup.sh` / `scripts/restore.sh`, rehearsed
  procedure and results in
  [docs/runbooks/backup-restore.md](docs/runbooks/backup-restore.md) (NFR-20).
- **Demo data:** `scripts/seed_demo_data.py` builds one full demo
  organization — customers, all 5 event streams, computed features, health
  scores, segments, a trained + promoted churn model, scored predictions, a
  trained + promoted CLV model, a revenue-risk snapshot, recommendations,
  and one campaign carried through to a recorded outcome — through the real
  application facade.
- **Production deployment:** `docker-compose.prod.yml` — pinned images,
  `restart: unless-stopped`, CPU/memory limits, rotated JSON logs
  (`max-size: 10m`, `max-file: 5`), and no insecure defaults (`JWT_SECRET`
  and `POSTGRES_PASSWORD` are required, not defaulted). Not yet rehearsed
  with a real Docker engine in this development environment — see
  ADR-0017 decision 4.

---

## License

Proprietary. All rights reserved.
