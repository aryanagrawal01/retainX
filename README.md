# RetainX

Enterprise customer-retention intelligence platform. RetainX ingests customer
and behavioral event data (transactions, usage, support tickets, payments,
NPS), predicts which customers are likely to churn and why, quantifies the
revenue at risk, recommends and measures retention campaigns, and closes the
loop by feeding campaign outcomes back into the next model retraining run.

---

## Overview

**What it does.** A retention/customer-success team uploads customer and
event data, and RetainX turns that into: a 0–100 health score per customer,
a churn probability with a plain-language explanation of *why*, an estimate
of lifetime value, an org-wide dollar figure for revenue at risk, ranked
retention actions per at-risk customer, and a full campaign workflow
(build → approve → activate → track outcomes) that measures whether those
actions actually worked.

**Why it exists.** It's a from-scratch build following a fixed,
front-loaded 16-milestone architecture ([`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md),
a 28-section design document written before any code). Every milestone was
implemented, tested, and committed as a reviewable unit, with a decision
record ([`docs/adr/`](docs/adr/)) whenever the implementation deviated from
that upfront design. The result is a demonstration of an enterprise-grade,
multi-tenant SaaS build: layered architecture, real row-level-security
multi-tenancy, a from-scratch ML pipeline (deliberately avoiding
scikit-learn/XGBoost — see [Machine Learning](#machine-learning)), and a
closed-loop analytics-to-action-to-outcome workflow, all backed by roughly
1,130 tests.

**Who it's for.** Internally: a retention/customer-success org with
distinct roles — Admin, Executive, Analyst, Campaign Manager, and a
read-only viewer — each seeing a permission-appropriate slice of the same
data. As a repository: a reference for how a solo/small-team AI-assisted
build can carry a non-trivial system through 16 milestones with tests,
migrations, and decision records at every step.

---

## Key Features

### Data & Import
- CSV/XLSX import for customers and 5 event types (transactions, usage,
  support tickets, payments, NPS), with column mapping, row-level
  validation + coercion, upsert-by-external-id, and a
  `pending → validating → importing → completed/partially_completed/failed`
  job lifecycle.
- Automatic data-quality profiling per import (null rates, outliers,
  drift vs. the previous import of the same entity type).
- Adversarial-input hardening: oversized files, corrupt/malformed content,
  and path-traversal filenames all fail as a typed error, never a crash
  (`tests/security/test_upload_fuzzing.py`).

### Analytics
- `fs_v1` feature registry: 27 leakage-safe, versioned, as-of features
  computed from raw events.
- Nine-pillar composite customer health score (0–100), configurable
  weights/thresholds, with history and an org-wide distribution.
- Three segmentation schemes: RFM (10 named segments), rank-based value
  tiers, and deterministic behavioral K-Means clustering.
- Root-cause attribution on every churn prediction (SHAP-style, computed
  from scratch — no `shap` package), mapped to a 6-code business taxonomy.
- Revenue-at-risk aggregation (MRR/ARR) with region/product/segment/band
  breakdowns, trend history, and a dollar-ranked at-risk queue.

### Machine Learning
- Per-organization churn model training (logistic regression +
  gradient-boosted trees, both implemented from scratch in NumPy), with
  isotonic/Platt calibration, a full holdout evaluation, and a versioned
  model registry (exactly one production model per type).
- Batch + per-customer churn scoring from stored feature snapshots
  (features are never recomputed at scoring time).
- Customer lifetime value: a from-scratch gradient-boosted regressor with
  an always-available heuristic fallback for cold start.

### Retention Actions
- Reason-code → action recommendation engine, Bayesian-smoothed success
  probabilities, expected-net-value ranking, filtered through
  admin-configurable business rules (block / cap / require-approval /
  escalate).
- Full campaign lifecycle (draft → pending approval → approved/rejected →
  active → completed/cancelled/archived), with per-member baseline
  freezing, contact/outcome tracking, and realized ROI.
- Closed-loop learning: campaign outcomes update the recommendation
  engine's success-rate priors *and* label customers for the next churn
  model retraining run — both automatically, in the same transaction the
  outcome is recorded.
- A pre-campaign ROI simulator (pessimistic/expected/optimistic bands,
  break-even uplift), with saved scenarios convertible straight into a
  draft campaign.

### Dashboards, Reports & AI
- Executive and Analyst dashboards, and a full Customer 360 view (profile,
  health trend, churn + root cause, CLV, a merged event timeline,
  recommendations, campaign history) — every number a direct read of an
  already-stored computation, nothing computed fresh for display.
- An "AI Business Copilot": grounded natural-language Q&A over 7 fixed
  intents via a deterministic keyword/pattern matcher — **not an LLM**.
  Every answer cites the metric and computation timestamp it came from; an
  unsupported question gets an honest "I can't answer that," never a
  fabricated number.
- PDF report generation (Executive, Board, Campaign, Customer) with a
  report library, an admin audit-log viewer with CSV export, and an admin
  System Health panel of live operational counters.

---

## Tech Stack

| Layer | Technology | Purpose | Reason for choosing it |
|---|---|---|---|
| Language | Python 3.12 | Everything — UI, services, ML | Single-language stack keeps the whole system in one type system and test runner |
| UI | Streamlit 1.41 | The only client; renders every page | No separate frontend build/deploy pipeline; fast to build a data-heavy internal tool |
| Database | PostgreSQL 16 | System of record | Native row-level security is the backbone of the multi-tenancy model |
| ORM / migrations | SQLAlchemy 2.0 (typed) + Alembic 1.14 | Data access, schema versioning | Typed ORM + hand-written, reviewed migrations (not autogenerated) |
| DB driver | psycopg 3 | PostgreSQL wire protocol | Modern, actively maintained psycopg3, used everywhere via `postgresql+psycopg://` |
| Validation | Pydantic 2 / pydantic-settings | DTOs, service request/response schemas, env-var settings | Fail-fast validation at every boundary; settings validated once at process boot |
| Auth | PyJWT (HS256), bcrypt, email-validator | Session tokens, password hashing | JWT alone can't be revoked; paired with a server-side session row instead (see [Authentication](#authentication)) |
| Data / import | pandas 2, numpy 2, openpyxl | CSV/XLSX parsing, all ML math | pandas/openpyxl for ingestion; a hand-rolled NumPy ML stack to avoid scikit-learn/XGBoost (see [Machine Learning](#machine-learning)) |
| PDF generation | fpdf2 | Report rendering | Pure Python, no native/compiled dependency (same rationale as the ML stack) |
| Logging | structlog | Structured JSON logs (prod) / console (dev) | Correlatable logs without hand-building a JSON formatter |
| Tests | pytest, pytest-cov | ~1,130 tests across 4 suites | See [Testing](#testing) |
| Lint / format / types | Ruff 0.8, Black 24.10, MyPy 1.13 (`--strict`) | Code quality gates | Enforced in CI on every push/PR |
| Packaging / deploy | Docker, Docker Compose, Render Blueprint | Local dev stack, hardened prod stack, one-click cloud deploy | See [Deployment](#deployment) |

Every dependency is version-pinned in [`pyproject.toml`](pyproject.toml) —
there is no unpinned/floating dependency in the project.

---

## Architecture Overview

RetainX is a **layered, clean-architecture monolith with no separate
backend process** — Streamlit *is* the presentation layer, and it talks
directly (in-process, via typed Python method calls, not HTTP) to a service
layer that owns all business logic. Dependencies point inward only:
`ui → application (features) → domain`, with `infrastructure` implementing
interfaces the domain declares.

```
Streamlit pages (ui/)              <- the only client, presentation only
        |  calls typed methods, receives Pydantic DTOs only (never ORM entities)
        v
AppFacade (src/retainx/app/facade.py)     <- the single entry point the UI may import
        |
        v
DI container (src/retainx/app/container.py)   <- composition root; wires everything below
        |
        v
Feature services (src/retainx/features/*/service.py)
        |    - all business logic, RBAC checks, one DB transaction per use case
        v
Repository & gateway protocols (src/retainx/domain/interfaces/)
        |    - Protocol classes the domain declares; infra implements them
        v
SQLAlchemy repositories + local file store (src/retainx/infrastructure/)
        |
        v
PostgreSQL 16  (org-scoped by app-level filtering AND database-level RLS)
```

Key structural decisions:

- **The service layer is the API.** There is no REST/GraphQL endpoint —
  see [API Documentation](#api-documentation). This keeps the door open to
  adding a FastAPI layer later without touching business logic, since every
  service method already takes a typed `AuthContext` and returns a DTO.
- **One unit of work per use case.** A service method opens exactly one
  database transaction, does its work, writes an audit-log entry in the
  *same* transaction, and commits; any exception rolls the whole thing
  back. Two services never call each other's mutating methods — see
  [ADR-0011](docs/adr/0011-m10-recommendation-business-rules-decisions.md)
  for the one documented, narrow exception (reports/Copilot calling other
  services' *read-only* methods).
- **Repositories are thin and org-scoped.** No repository method can run
  an unscoped query; the org id is always a required parameter.

```mermaid
flowchart TD
    User[Retention / CS team member] --> UI[Streamlit UI]
    UI --> Facade[AppFacade]
    Facade --> Services[Feature Services<br/>business logic + RBAC + 1 txn each]
    Services --> Repos[Repositories<br/>org-scoped SQLAlchemy]
    Services --> ML[ml/ package<br/>from-scratch NumPy models]
    Services --> Copilot[Copilot resolvers<br/>deterministic, no LLM]
    Services --> Files[Local file store<br/>org-partitioned]
    Repos --> DB[(PostgreSQL 16<br/>+ row-level security)]
```

---

## Folder Structure

```
retainX/
├── docs/
│   ├── ARCHITECTURE.md         # 28-section design doc, written before any code
│   ├── adr/                    # 17 architecture decision records (0001-0017)
│   └── runbooks/
│       └── backup-restore.md   # rehearsed backup/restore procedure
├── src/retainx/
│   ├── config/                 # Pydantic-settings, validated once at boot
│   ├── core/                   # dependency-free primitives: exceptions,
│   │                           #   AuthContext, pagination, state machine,
│   │                           #   clock abstraction, the RBAC guard
│   ├── domain/
│   │   ├── entities/           # SQLAlchemy ORM models, one file per aggregate
│   │   ├── enums.py            # Role, RiskBand, CampaignStatus, ...
│   │   ├── read_models.py      # plain value objects on repo contracts
│   │   └── interfaces/         # Protocol classes: repositories, gateways, UoW
│   ├── infrastructure/
│   │   ├── db/                 # engine, session factory, unit of work,
│   │   │                       #   alembic migrations (22 revisions)
│   │   ├── repositories/       # one SQLAlchemy repository module per aggregate
│   │   └── file_store.py       # org-partitioned local file store (uploads,
│   │                           #   error reports, PDF reports, model artifacts)
│   ├── features/               # application layer, one package per capability:
│   │   │                       #   auth, organization, audit, imports, profiling,
│   │   │                       #   feature_engineering, health, settings,
│   │   │                       #   segmentation, churn, clv, root_cause,
│   │   │                       #   revenue_risk, recommendations, business_rules,
│   │   │                       #   campaigns, roi, copilot, notifications,
│   │   │                       #   reports, metrics, customers
│   │   └── <name>/service.py + schemas.py (+ a domain-specific module, e.g.
│   │       churn/training.py, churn/scoring.py, copilot/resolvers.py)
│   ├── ml/                     # shared ML plumbing, no feature-specific logic:
│   │   │                       #   models.py (LogisticRegression, GBT, from
│   │   │                       #   scratch), calibration.py, split.py,
│   │   │                       #   evaluation.py, explain.py, pipeline.py,
│   │   │                       #   registry.py (serialize/deserialize via joblib)
│   ├── app/
│   │   ├── container.py        # DI container — the composition root
│   │   └── facade.py           # the ONLY module ui/ is allowed to import
│   └── observability/          # structlog setup, health/readiness checks
├── ui/
│   ├── Home.py                  # sign-in / registration / workspace shell
│   ├── auth_gate.py             # session verification + role gating
│   └── pages/                   # 23 Streamlit pages (Team, Import, Customers,
│                                 #   Health, Segments, Models, Predictions,
│                                 #   CLV, RevenueRisk, Recommendations,
│                                 #   BusinessRules, Campaigns, ROISimulator,
│                                 #   dashboards, Copilot, Notifications,
│                                 #   Reports, AuditLogs, SystemHealth, ...)
├── tests/
│   ├── unit/         # 67 files — pure logic + in-memory fakes, no DB
│   ├── integration/  # 26 files — repositories + end-to-end flows, real Postgres
│   ├── security/     # 4 files  — RBAC matrix, RLS, tenant isolation, upload fuzzing
│   ├── performance/  # 4 files  — NFR-01..04 throughput/latency tests
│   └── harness.py, fakes_*.py, factories.py, conftest.py
├── scripts/
│   ├── backup.sh / restore.sh   # pg_dump/pg_restore wrappers
│   └── seed_demo_data.py        # end-to-end realistic demo-org generator
├── docker/
│   ├── Dockerfile               # multi-stage, non-root runtime user
│   └── entrypoint.sh            # wait-for-db -> migrate -> launch Streamlit
├── docker-compose.yml            # dev stack (app + Postgres)
├── docker-compose.prod.yml       # hardened stack (limits, log rotation)
├── render.yaml                   # Render Blueprint (1-click cloud deploy)
├── .github/workflows/ci.yml      # format -> lint -> types -> tests -> image build
├── pyproject.toml                 # deps, black/ruff/mypy/pytest/coverage config
├── alembic.ini
└── .env.example
```

---

## Module Breakdown

RetainX has **22 feature packages** under `src/retainx/features/`, each
following the same shape: `service.py` (the business logic + RBAC guard +
transaction boundary), `schemas.py` (Pydantic request/response DTOs), and
occasionally a pure-logic module with no I/O (e.g. `churn/training.py`,
`copilot/resolvers.py`) so the hardest logic is unit-testable without a
database. Representative modules:

| Module | Purpose | Key files | Depends on | Produces |
|---|---|---|---|---|
| `features/auth` | Registration, login, session verification, invitations, password change | `service.py`, `tokens.py`, `passwords.py` | `core.authz`, `SessionRepository`, `UserRepository` | `AuthResult` (JWT + user info) |
| `features/imports` | The full CSV/XLSX import pipeline | `reader.py`, `spec.py`, `mapping.py`, `validation.py`, `lifecycle.py`, `service.py` | `profiling`, `FileStore` | `ImportJobDTO`, persisted customers/events |
| `features/feature_engineering` | The `fs_v1` feature registry (single source of truth for feature definitions) | `registry.py`, `service.py` | event repositories | Versioned `FeatureSnapshot` rows |
| `features/health` | Nine-pillar composite health score | `pillars.py`, `service.py` | feature snapshots, `OrgSettings` | `HealthScoreDTO`, distribution |
| `features/segmentation` | RFM, value tiers, K-Means | `rfm.py`, `value.py`, `clustering.py`, `service.py` | feature snapshots | `SegmentMembership` rows |
| `features/churn` | Training + scoring | `training.py`, `scoring.py`, `service.py` (train/promote), `inference.py` (score) | `ml/` package, feature snapshots | Versioned `MlModel`, `ChurnPrediction` |
| `features/clv` | Lifetime-value modeling | `service.py` | `ml/` package | `ClvPrediction` |
| `features/root_cause` | SHAP-style driver attribution | `taxonomy.py`, `service.py` | churn predictions | `CustomerRootCauseDTO` |
| `features/revenue_risk` | Org-wide MRR/ARR-at-risk aggregation | `service.py` | churn predictions, customers | `RevenueRiskSnapshot` |
| `features/recommendations` | Action ranking | `affinity.py`, `defaults.py`, `service.py` | `business_rules` evaluator (pure function, not a service call) | `Recommendation` rows |
| `features/business_rules` | Admin-configured guardrails | `evaluator.py` (pure function), `service.py` (CRUD) | — | `RuleEvaluationResult` |
| `features/campaigns` | Campaign lifecycle + closed-loop learning | `lifecycle.py`, `service.py` | `action_effectiveness`, `NotificationWriter` | `Campaign`, `CampaignMember`, effectiveness updates |
| `features/roi` | Pre-campaign scenario simulation | `simulation.py`, `service.py` | action-effectiveness data | `ScenarioResultDTO` |
| `features/copilot` | Grounded Q&A | `intents.py` (keyword-group matcher), `resolvers.py` (pure functions) | every other feature's read-only methods | `CopilotAnswerDTO` or `CopilotCannotAnswerError` |
| `features/notifications` / `features/metrics` | Cross-cutting writers | `NotificationWriter.emit_in`, `MetricsWriter.record_in` | called *inside* other services' own transactions | Notification / metric-event rows |
| `features/reports` | PDF generation | `pdf.py`, `service.py` | every dashboard-feeding service's read methods | Generated PDF + `Report` row |
| `features/audit` | Append-only audit log | `service.py`, `actions.py` | — | `AuditLog` rows (DB-level UPDATE/DELETE revoked) |

---

## Data Flow

The two flows that matter most: getting data in, and turning it into a
retention action.

```mermaid
flowchart TD
    A[CSV/XLSX Upload] --> B[Column Mapping]
    B --> C[Row Validation + Coercion]
    C --> D{Valid ratio > threshold?}
    D -- No --> E[Job marked FAILED, error report generated]
    D -- Yes --> F[Upsert Customers / Insert Events]
    F --> G[Data-Quality Profile stored]
    F --> H[fs_v1 Feature Snapshot]
    H --> I[Health Score]
    H --> J[Segmentation]
    H --> K[Churn Model Training]
    K --> L[Churn Scoring]
    L --> M[Root-Cause Attribution]
    L --> N[Revenue-at-Risk Aggregation]
    L --> O[CLV Prediction]
    M --> P[Recommendations]
    O --> P
    N --> P
    P --> Q[Campaign]
    Q --> R[Campaign Outcome Recorded]
    R --> S[action_effectiveness updated]
    R --> T[Customer labeled for next retraining]
    S --> P
    T --> K
```

The last two arrows are the "closed loop": a recorded campaign outcome
updates the Bayesian success-rate prior the *next* recommendation run
reads, and (on a confirmed churn) labels the customer so the *next* model
retraining run has that data point — both inside the same database
transaction the outcome was recorded in, with no separate labels table.

---

## Database

PostgreSQL 16, managed exclusively through 22 hand-written (not
autogenerated) Alembic migrations. An integration test compares the
migrated schema against the ORM metadata to catch drift.

Every business table carries an `org_id` foreign key to `organizations`
and a PostgreSQL row-level-security policy keyed to a transaction-local GUC
(`app.current_org`) — see [Security](#security). Primary keys are UUIDs
(the audit log uses a `BIGSERIAL`, being append-only and high-volume).

| Table (migration) | Purpose | Key relationships |
|---|---|---|
| `organizations` (0002) | Tenant root | referenced by every other table via `org_id` |
| `users`, `sessions`, `invitations` (0002) | Identity | `users.org_id -> organizations`; `sessions.user_id -> users` |
| `audit_logs` (0002) | Append-only action log | `actor_id -> users` (nullable, for system actions) |
| `customers` (0003) | The core entity everything else hangs off | `org_id -> organizations` |
| `transactions`, `usage_events`, `support_tickets`, `payments`, `nps_responses` (0003) | The 5 event streams | `customer_id -> customers` |
| `import_jobs`, `data_profiles` (0003) | Import lifecycle + data-quality profile | `data_profiles.import_job_id -> import_jobs` |
| `feature_snapshots` (0004) | Versioned as-of feature vectors | `customer_id -> customers` |
| `health_scores`, `org_settings` (0005) | Health engine output + tunables | `customer_id -> customers`; one `org_settings` row per org |
| `segments`, `segment_memberships` (0006) | Segmentation output | `segment_memberships` join `customers` <-> `segments` |
| `ml_models` (0007) | Versioned churn/CLV model registry | one-production-per-type enforced by a partial unique index |
| `churn_predictions` (0008, +cols in 0009) | Append-only scoring history | `model_id -> ml_models`, `customer_id -> customers` |
| `clv_predictions` (0010) | CLV output | `customer_id -> customers` |
| `revenue_risk_snapshots` (0011) | Org-wide risk aggregation over time | `org_id -> organizations` |
| `action_catalog` (0012) | Org-seeded catalog of retention actions | referenced by `recommendations`, `campaigns` |
| `business_rules` (0013) | Admin-configured guardrails | `org_id -> organizations` |
| `recommendations` (0014) | Ranked per-customer actions | `customer_id -> customers`, `action_id -> action_catalog` |
| `action_effectiveness` (0015) | Bayesian success-rate priors per action/segment | `action_id -> action_catalog` |
| `campaigns` (0016, +col in 0019) | Campaign lifecycle | `action_id -> action_catalog`, `simulation_id -> roi_scenarios` |
| `campaign_members` (0017) | Per-customer campaign enrollment + frozen baseline | `campaign_id -> campaigns`, `customer_id -> customers` |
| `roi_scenarios` (0018) | Saved what-if scenarios | `org_id -> organizations` |
| `notifications` (0020) | In-app notification center | `user_id -> users` |
| `reports` (0021) | Generated-PDF library | `generated_by -> users` |
| `metric_events` (0022) | Append-only operational counters | `org_id -> organizations` |

**ORM.** SQLAlchemy 2.0 declarative models under `src/retainx/domain/entities/`,
one file per aggregate (`customer.py`, `events.py`, `campaign.py`, `ml.py`,
`platform.py`, etc.), all inheriting a shared `OrgScopedMixin` that supplies
the `org_id` column and RLS wiring consistently.

---

## API Documentation

**Not evident from the repository — there is no REST or GraphQL API.**
RetainX has no HTTP API surface at all. The `AppFacade`
(`src/retainx/app/facade.py`) is the single application entry point, and
Streamlit pages call its typed methods directly as in-process Python
function calls (e.g. `facade.get_customer_360(ctx, customer_id)`), never
over a network protocol. This is a deliberate architectural choice (see
[Architecture Overview](#architecture-overview)) — every service method
already takes a typed `AuthContext` and returns a Pydantic DTO, so the
facade's method signatures *are* the de facto API contract, just not one
exposed over HTTP in v1.0.

---

## AI Components

**RetainX has no LLM integration and makes no external AI API calls.** The
"AI Business Copilot" (`src/retainx/features/copilot/`) is a fully
deterministic system:

- **Intent classification** (`intents.py`): a keyword-*group* matcher over
  7 fixed intents (revenue at risk, top at-risk customers, churn drivers,
  segment stats, campaign performance, health distribution, CLV
  rankings). A question matches an intent when every keyword in at least
  one of that intent's keyword groups is present as a substring — not a
  model, a hand-written pattern matcher.
- **Slot extraction**: pulls parameters (top-N count, breakdown dimension,
  segmentation scheme) out of the question text with simple parsing, no
  NLP model.
- **Resolvers** (`resolvers.py`): pure functions that take already-fetched
  DTOs (from other services' existing read methods) and return
  `(answer_text, citations)` — every citation names the source metric and
  its computation timestamp.
- **Error handling**: any question that doesn't match one of the 7 intents
  raises a typed `CopilotCannotAnswerError` naming what data would be
  needed — never a guessed or hallucinated number.

This is a deliberate zero-hallucination design (see
[ADR-0015](docs/adr/0015-m14-ai-business-copilot-decisions.md)): the
roadmap ([`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) §27) describes a
possible future LLM layer sitting *in front of* these same resolvers to
generate language around real numbers, but that layer does not exist in
this repository.

---

## Machine Learning

All models are implemented **from scratch in NumPy** — the codebase
deliberately does not depend on scikit-learn, XGBoost, or the `shap`
package (see [ADR-0008](docs/adr/0008-m7-churn-training-decisions.md) and
[Design Decisions](#design-decisions)).

- **Algorithms** (`src/retainx/ml/models.py`): a from-scratch logistic
  regression and a from-scratch gradient-boosted trees implementation,
  both with a `StandardScaler`. `PlattCalibrator` / isotonic calibration
  (`ml/calibration.py`) corrects predicted probabilities post-hoc.
- **Feature engineering**: not part of `ml/` — features come from the
  `fs_v1` registry (`features/feature_engineering/registry.py`), 27
  leakage-safe, as-of, versioned features computed from the 5 event
  streams plus customer attributes.
- **Training** (`features/churn/training.py`, `features/clv/service.py`):
  leakage-safe as-of dataset assembly (a customer's label is only known
  once its outcome window has fully elapsed relative to "now" —
  `ml/split.py` enforces this), then `ml/pipeline.py` orchestrates
  scale → fit → calibrate.
- **Evaluation** (`ml/evaluation.py`): ROC-AUC, PR-AUC, Brier score,
  precision@top-decile, calibration bins — computed on a held-out split,
  gated against a quality floor before a model can be promoted.
- **Explainability** (`ml/explain.py`): deterministic SHAP-style
  attribution — exact decomposition for the logistic-regression model,
  Saabas path attribution for the gradient-boosted model — mapped to a
  6-code business taxonomy (usage decline, complaint volume, late
  payments, low engagement, downgrade, price sensitivity).
- **Model storage** (`ml/registry.py`): models are serialized with
  `joblib` and stored via the org-partitioned file store; the `ml_models`
  table tracks version, algorithm, training-data hash, metrics, and
  production status (exactly one production model per type per org,
  enforced by a database constraint).
- **Inference flow**: `features/churn/inference.py` loads the current
  production model once per run, scores every customer from their
  **latest stored feature snapshot** (features are never recomputed at
  scoring time), and persists an append-only, idempotent prediction per
  customer (re-running over an unchanged snapshot creates no new row).
- **CLV**: a from-scratch gradient-boosted regressor predicting 12-month
  forward revenue, with an always-available heuristic fallback (expected
  lifespan from monthly churn probability × MRR × margin) for customers
  with too little history to model.

---

## Visualizations

Charts use **Streamlit's built-in chart primitives** (`st.line_chart`,
`st.bar_chart`, `st.metric`, `st.dataframe`) — a deliberate choice
(see [ADR-0014](docs/adr/0014-m13-dashboards-customer-360-decisions.md))
to avoid adding a new plotting dependency, since Streamlit's own chart
components are already Vega-Lite-backed under the hood. Key
dashboard/KPI surfaces: the Executive Dashboard (revenue-at-risk trend,
churn summary, health distribution, top root causes, campaign ROI, a
dollar-ranked focus queue), the Analyst Dashboard (cohort explorer, segment
analytics, model performance across versions, data-quality profile), the
Customer 360 view (health-score trend line, event timeline), and the
System Health admin panel (live operational counters).

---

## Authentication

1. **Registration/login** (`features/auth/service.py`): passwords hashed
   with **bcrypt** (work factor ≥ 12, configurable). Login is rate-limited
   at the account level: 5 failed attempts locks the account for 15
   minutes (`AccountLockedError`).
2. **Session issuance**: on success, a **JWT (HS256, PyJWT)** is issued
   *and* a matching row is written to the `sessions` table. This pairing
   is deliberate — a bare JWT can't be revoked before its expiry, so every
   `verify_session` call checks both the JWT signature/expiry *and* that
   the session row is still active. Logout, password change, and admin
   deactivation all revoke the session row, which immediately invalidates
   the JWT in practice even though the token itself hasn't expired.
3. **Session policy**: a sliding idle timeout (default 60 min) and a hard
   absolute lifetime (default 12 h), both configurable, both enforced
   against the session row (not just the JWT's own `exp` claim).
4. **Authorization**: 5 roles (`Role` enum — admin, executive, analyst,
   campaign_manager, readonly) and a central `Permission` enum
   (`core/authz.py`) checked via one guard (`AccessGuard.require`) at the
   top of every guarded service method — deny-by-default, and every denial
   is written to the audit log even though the attempted mutation's
   transaction rolls back. UI-level role gating (hiding buttons/pages) is
   convenience only; the real enforcement is server-side.
5. **Invitations**: an admin invites a user by email + role; the
   invitation is single-use and expires.

---

## Configuration

All configuration is environment-driven (12-factor) and validated once at
process startup via `pydantic-settings` (`src/retainx/config/settings.py`)
— the process refuses to boot with a single clear error on any missing or
invalid value. Template: [`.env.example`](.env.example).

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DATABASE_URL` | yes | — | SQLAlchemy URL; must start with `postgresql+psycopg://` or `postgresql://` |
| `JWT_SECRET` | yes | — | HMAC signing secret, minimum 32 characters |
| `ENVIRONMENT` | no | `dev` | `dev` \| `test` \| `prod` — controls console vs. JSON log rendering |
| `LOG_LEVEL` | no | `INFO` | Standard Python log levels |
| `SESSION_IDLE_MINUTES` | no | `60` | Sliding idle timeout, 5-1440 |
| `SESSION_ABSOLUTE_HOURS` | no | `12` | Hard session lifetime, 1-168 |
| `UPLOAD_MAX_MB` | no | `50` | Import upload size cap, 1-500 |
| `BCRYPT_ROUNDS` | no | `12` | Password hashing work factor, 12-16 (NFR-07 requires ≥ 12) |
| `DATA_DIR` | no | `var` | Root of the org-partitioned local file store |
| `ALEMBIC_INI` | no | `alembic.ini` | Path used by the readiness check to compare DB revision vs. migration head |

No secrets are committed; `.env` is gitignored and only `.env.example`
(with placeholder values) is tracked.

---

## Deployment

Three deployment paths exist in the repository, in increasing order of
production-readiness:

1. **`docker-compose.yml`** — local dev stack (app + Postgres 16), dev-only
   default `JWT_SECRET`, Postgres port exposed for local `psql`.
2. **`docker-compose.prod.yml`** — hardened: pinned images, `restart:
   unless-stopped`, CPU/memory limits, rotated JSON logs (`max-size: 10m`,
   `max-file: 5`), and no insecure defaults — `JWT_SECRET` and
   `POSTGRES_PASSWORD` are required env vars with no fallback.
3. **`render.yaml`** — a Render Blueprint provisioning a free-tier managed
   Postgres database and a free-tier Docker web service in one step,
   wiring `DATABASE_URL` and an auto-generated `JWT_SECRET` automatically.

Both compose files build from the same [`docker/Dockerfile`](docker/Dockerfile)
(multi-stage, non-root runtime user) and
[`docker/entrypoint.sh`](docker/entrypoint.sh) (wait for the database →
`alembic upgrade head` → launch Streamlit). `entrypoint.sh` also normalizes
a bare `postgresql://`/`postgres://` URL (what most managed-Postgres
providers hand out) to the `postgresql+psycopg://` dialect the app's engine
requires, and honors a provider-assigned `PORT` env var if present.

```mermaid
flowchart LR
    Repo[GitHub repo] -->|git push| CI[CI: format, lint,\ntypes, tests, image build]
    CI --> Deploy{Deployment target}
    Deploy --> Dev[docker-compose.yml\nlocal dev]
    Deploy --> Prod[docker-compose.prod.yml\nself-hosted, hardened]
    Deploy --> Render[render.yaml\nRender Blueprint]
    Dev --> Entry[entrypoint.sh:\nwait-for-db -> migrate -> streamlit run]
    Prod --> Entry
    Render --> Entry
    Entry --> Live[Live Streamlit app]
```

**Verified vs. not verified.** The backup/restore procedure
(`scripts/backup.sh`/`restore.sh`) was actually executed end to end against
a real PostgreSQL instance and documented in
[`docs/runbooks/backup-restore.md`](docs/runbooks/backup-restore.md).
`docker-compose.prod.yml` was authored and YAML-syntax-validated but **not**
run against a real Docker engine (none is available in this development
environment) — see [ADR-0017](docs/adr/0017-m16-hardening-performance-production-readiness-decisions.md)
decision 4. `render.yaml` **has** been used for a real deploy.

---

## Testing

~1,130 tests across four suites, split by what each needs:

| Suite | Location | Files | What it covers | Needs a DB? |
|---|---|---|---|---|
| Unit | `tests/unit/` | 67 | Services against in-memory fakes; pure logic (validation, coercion, the ML stack, state machines, tokens, passwords) | No |
| Integration | `tests/integration/` | 26 | Repositories + end-to-end flows against **real PostgreSQL** | Yes |
| Security | `tests/security/` | 4 | Full RBAC permission matrix (every role × every guarded method), tenant isolation across two orgs, DB-level RLS enforcement, upload fuzzing | Yes |
| Performance | `tests/performance/` | 4 | NFR-01..04 throughput/latency at real data volume (20k customers, 10k-customer scoring, 100k-row import) | Yes |

Integration/security/performance tests are gated on `TEST_DATABASE_URL`;
without it they skip with a clear reason, so the unit suite runs cleanly
with no database at all.

```bash
pytest                                       # unit + everything not needing a DB
pytest --cov --cov-report=term-missing       # with coverage (CI floor: 90%; currently ~96%)

export TEST_DATABASE_URL="postgresql+psycopg://retainx:retainx@localhost:5432/retainx"
pytest                                        # full suite, including Postgres-backed tests
```

CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs Black,
Ruff, MyPy (`--strict`, on `src/`), the full test suite against a real
Postgres service container with a coverage gate, and a Docker image build
— on every push to `main` and every pull request.

---

## Design Decisions

Every significant or design-deviating decision is recorded as a numbered
ADR in [`docs/adr/`](docs/adr/) (17 so far, one or more per milestone).
Highlights:

- **Why PostgreSQL, with row-level security specifically?** Multi-tenancy
  is the whole point of the product; RLS gives a database-enforced,
  fail-closed isolation layer *underneath* the application-level org-scoping,
  so a bug in a repository's `WHERE` clause still can't leak another
  tenant's data ([ADR-0004](docs/adr/0004-m3-import-and-rls-decisions.md)).
- **Why hand-rolled ML instead of scikit-learn/XGBoost?** Those libraries
  caused native-code hangs in the development sandbox this project was
  built in; a from-scratch NumPy implementation of logistic regression and
  gradient-boosted trees sidesteps that entirely while staying fully
  testable and explainable
  ([ADR-0008](docs/adr/0008-m7-churn-training-decisions.md)). The same
  reasoning drove choosing `fpdf2` (pure Python, no compiled dependency)
  for PDF generation over heavier alternatives.
- **Why Streamlit instead of a separate frontend + API?** The audience in
  v1.0 is one internal team, not external API consumers; Streamlit gets a
  data-heavy internal tool built and iterated on fast with one language and
  no separate deploy pipeline, while the service-layer/DTO discipline
  keeps a future API extraction cheap if that ever becomes necessary.
- **Why a JWT *and* a server-side session row, not just a JWT?** A bare
  JWT can't be revoked before it expires; pairing it with a session row
  makes logout, password change, and admin deactivation actually take
  effect immediately ([ADR-0003](docs/adr/0003-m2-identity-decisions.md)).
- **Why no LLM in the "AI" Copilot?** A deterministic keyword-matcher
  guarantees zero hallucination by construction — every number the
  Copilot states is a citation-backed read of a stored computation, never
  a generated guess ([ADR-0015](docs/adr/0015-m14-ai-business-copilot-decisions.md)).
- **Why Docker Compose (and, later, a Render Blueprint) instead of
  Kubernetes?** v1.0 targets a single-node deployment (NFR-06: 99.5%
  single-region availability); Kubernetes + managed Postgres is explicitly
  a Horizon-2 roadmap item once that scale is actually needed
  ([`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) §27).

---

## Performance Optimizations

- **Batch operations over bulk-insert-mapping, not per-row ORM adds.**
  `SqlCustomerRepository.upsert_batch` builds new rows via a single
  SQLAlchemy Core `insert()` call instead of one `session.add()` per row —
  a real fix made during M16 performance testing after per-row ORM
  bookkeeping proved to dominate commit time at 100k-row import volume
  (see [ADR-0017](docs/adr/0017-m16-hardening-performance-production-readiness-decisions.md)
  decision 1).
- **Chunked `IN (...)` lookups.** Any query filtering on a caller-supplied
  set of external ids (`id_map_for_external_ids`, the existing-row lookup
  in `upsert_batch`) is chunked at 10,000 ids per query — PostgreSQL
  rejects a query with more than 65,535 bound parameters, and this was a
  genuine crash found and fixed via the same performance-testing pass.
- **Predictions and feature snapshots are never recomputed unnecessarily.**
  Scoring reads a customer's *latest stored* feature snapshot rather than
  recomputing features; a batch scoring run is idempotent (an unchanged
  snapshot produces no new prediction row).
- **Server-side pagination** (`core/pagination.py`) on every list endpoint
  the facade exposes.
- **DB-level aggregation, not row-by-row Python loops**, for the metrics
  panel (`metric_events` are summed/counted at query time via SQL
  `GROUP BY`, not maintained as running counters) and the health/revenue
  distribution queries.

---

## Security

- **Input validation** at every boundary via Pydantic DTOs; import files
  are additionally validated for extension, size (`UPLOAD_MAX_MB`), and
  parseability, with malformed/adversarial content always failing as a
  typed error (`tests/security/test_upload_fuzzing.py`).
- **Password hashing**: bcrypt, cost ≥ 12.
- **Authentication**: JWT + server-side session, real revocation, idle +
  absolute expiry — see [Authentication](#authentication).
- **Authorization**: centralized RBAC guard, deny-by-default, every denial
  audited.
- **Tenant isolation**: 4 independent layers — auth-context-derived
  `org_id` (never from client input), org-scoped repositories, PostgreSQL
  row-level security, and a dedicated tenant-isolation test suite
  ([ADR-0004](docs/adr/0004-m3-import-and-rls-decisions.md)).
- **Path-traversal containment**: the file store sanitizes every stored
  filename and rejects any resolved path outside an org's own subtree
  (`tests/unit/test_file_store.py`).
- **Dependency auditing**: `pip-audit` was run as part of M16; `pyjwt` was
  bumped for known CVEs; other advisories were triaged and either accepted
  (dev-only tooling) or explicitly deferred with reasoning recorded in
  [ADR-0017](docs/adr/0017-m16-hardening-performance-production-readiness-decisions.md)
  decision 3.
- **Append-only audit log**: the migration revokes `UPDATE`/`DELETE`
  privileges on `audit_logs` at the database level.

**Not evident from the repository / explicitly out of scope for v1.0:**
general API rate limiting (there is no public API surface to rate-limit;
only login attempts are throttled), CSRF protection (not applicable —
Streamlit is server-rendered with no separate JS-driven API to forge
requests against), a Web Application Firewall, secrets-manager integration
(secrets are plain environment variables, validated but not vaulted).

---

## Limitations

Based on what is and isn't in this repository:

- **No REST/GraphQL API** — Streamlit is the only client (see
  [API Documentation](#api-documentation)).
- **No LLM / generative AI** — the Copilot answers exactly 7 fixed
  intents via deterministic pattern matching, nothing more.
- **In-app notifications only** — no email/Slack delivery channel, and no
  per-user notification preferences (FR-NOT-02 was explicitly deferred,
  [ADR-0016](docs/adr/0016-m15-notifications-reports-audit-decisions.md)).
- **No background job queue** — every computation (feature engineering,
  scoring, training, segmentation) runs synchronously inside the request
  that triggered it; there is no Celery/RQ/message-queue layer.
- **No data-drift alerting** — the import pipeline computes a row-count
  drift figure for operator awareness, but there is no automated
  threshold/alert on it.
- **No GDPR export/delete tooling** — PII columns are not specially
  cataloged or exposed via a dedicated export/delete-customer capability
  in this codebase.
- **Single-instance deployment model** — no clustering/horizontal scaling;
  `docker-compose.prod.yml` targets one app instance + one Postgres
  instance, matching the v1.0 NFR of single-region, single-node
  availability.
- **`docker-compose.prod.yml` is unverified by execution** in this
  development environment (no Docker engine available) — see
  [Deployment](#deployment).
- **Render free-tier deployment has ephemeral storage** — uploaded files,
  generated PDFs, and trained model artifacts are lost on every redeploy
  unless upgraded to a paid plan with a persistent disk (documented in
  `render.yaml`'s header comment).

---

## Future Improvements

Explicitly roadmap, not implemented (from
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) §27 — clearly separated
from everything above):

- **Horizon 1**: email/Slack notification channels, per-user notification
  preferences, data-drift alerting.
- **Horizon 2+**: an LLM layer sitting in front of the Copilot's existing
  grounded resolvers (numbers still only from resolvers — the LLM would
  handle language, never arithmetic), uplift modeling (who is persuadable,
  not just who is at risk), real-time event ingestion (webhooks/CDC),
  a Prometheus/Grafana observability stack, and a move to Kubernetes with
  a managed Postgres for horizontal scale.
- **Horizon 3**: multi-currency consolidation, expansion-revenue
  intelligence, opt-in industry benchmark packs.

---

## Local Development

```bash
# 1. Clone and enter the repo
git clone https://github.com/aryanagrawal01/retainX.git && cd retainX

# 2. Create a virtual environment and install (with dev tools)
python -m venv .venv
# Windows:        .venv\Scripts\activate
# Linux / macOS:  source .venv/bin/activate
pip install -e ".[dev]"

# 3. Configure environment
cp .env.example .env
# edit .env: set DATABASE_URL to a reachable Postgres 16, and JWT_SECRET
# (generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))")

# 4. Apply migrations
alembic upgrade head

# 5. Run the app
streamlit run ui/Home.py       # -> http://localhost:8501

# --- or, the whole stack in one command ---
docker compose up --build      # app + Postgres 16, migrations run automatically

# --- populate a realistic demo organization (600 customers, trained models,
#     a campaign carried through to recorded outcomes) ---
python scripts/seed_demo_data.py

# --- run tests ---
pytest                                             # unit only, no DB needed
export TEST_DATABASE_URL="postgresql+psycopg://retainx:retainx@localhost:5432/retainx"
pytest                                              # full suite, DB-backed tests included

# --- quality gates (all four run in CI) ---
black --check src tests ui
ruff check src tests ui
mypy
```

---

## Project Structure Summary

A customer/event file is uploaded through Streamlit and validated,
coerced, and upserted by the import pipeline in one transaction. From
there, a feature-engineering pass turns raw events into the versioned
`fs_v1` feature set, which feeds three independent analytical engines —
health scoring, segmentation, and churn model training/scoring — plus a
CLV model. Every churn prediction carries a deterministic explanation of
*why*, which rolls up into an org-wide revenue-at-risk figure and, per
customer, a ranked set of ranked retention recommendations filtered through
admin-configured business rules. A recommendation can become a campaign,
which is built, approved, activated (freezing each member's baseline at
that instant), tracked, and — critically — whose recorded outcomes flow
back automatically into both the recommendation engine's success-rate
priors and the churn model's next training set, closing the loop without
a separate labels table. Everything above is exposed through Streamlit
dashboards, a Customer 360 view, PDF reports, and a citation-grounded
(non-LLM) natural-language Copilot, all reachable only through one typed
`AppFacade` that a five-role RBAC guard and PostgreSQL row-level security
enforce underneath — with the entire system versioned by 22 database
migrations and exercised by roughly 1,130 tests across unit, integration,
security, and performance suites.
