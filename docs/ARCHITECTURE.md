# RetainX — Software Architecture Document

**Product:** RetainX — Enterprise AI Customer Retention Intelligence Platform
**Tagline:** Predict Churn. Preserve Revenue. Drive Growth.
**Document Version:** 1.0 (Draft for Review)
**Date:** 2026-07-19
**Status:** PENDING APPROVAL — implementation must not begin until this document is reviewed and approved.

---

## Table of Contents

1. [Product Vision](#1-product-vision)
2. [Product Scope](#2-product-scope)
3. [Functional Requirements](#3-functional-requirements)
4. [Non-Functional Requirements](#4-non-functional-requirements)
5. [User Personas](#5-user-personas)
6. [Complete Feature List](#6-complete-feature-list)
7. [Use Cases](#7-use-cases)
8. [User Flows](#8-user-flows)
9. [Database Schema](#9-database-schema)
10. [Entity Relationship Diagram](#10-entity-relationship-diagram)
11. [API Design](#11-api-design)
12. [Folder Structure](#12-folder-structure)
13. [Service Layer Design](#13-service-layer-design)
14. [Repository Layer Design](#14-repository-layer-design)
15. [ML Pipeline](#15-ml-pipeline)
16. [Recommendation Engine Design](#16-recommendation-engine-design)
17. [Security Architecture](#17-security-architecture)
18. [Multi-Tenant Design](#18-multi-tenant-design)
19. [Deployment Architecture](#19-deployment-architecture)
20. [Testing Strategy](#20-testing-strategy)
21. [Development Standards](#21-development-standards)
22. [Coding Standards](#22-coding-standards)
23. [Logging Strategy](#23-logging-strategy)
24. [Monitoring Strategy](#24-monitoring-strategy)
25. [Risk Analysis](#25-risk-analysis)
26. [Assumptions](#26-assumptions)
27. [Future Roadmap](#27-future-roadmap)
28. [Milestone Plan](#28-milestone-plan)

---

## 1. Product Vision

### 1.1 The Problem

B2B and B2C companies lose 5–30% of recurring revenue annually to churn, and most of it is **silent**: customers disengage weeks or months before they cancel, and by the time a renewal conversation happens, the decision is already made. Existing tooling is fragmented — BI dashboards show *what* happened, CRM notes capture anecdotes, and spreadsheet models age instantly. None of them close the loop from *prediction* to *action* to *measured outcome*.

### 1.2 The Vision

RetainX is a **Decision Intelligence Platform** for customer retention. It does not stop at showing churn risk — it connects five links into a single operational chain:

```
PREDICT ──► EXPLAIN ──► QUANTIFY ──► ACT ──► LEARN
 (churn      (root       (revenue     (campaigns,  (closed-loop
  & CLV)      causes,     at risk,     recommend-   outcome
              SHAP)       ROI sim)     ations)      tracking)
```

Every screen, metric, and model in RetainX must answer at least one of the six core business questions:

| # | Business Question | Answered By |
|---|---|---|
| Q1 | Why did this happen? | Root Cause Engine, SHAP explanations |
| Q2 | Who is at risk? | Churn Prediction, Health Engine, Segmentation |
| Q3 | What should we do? | Recommendation Engine, Business Rules Engine |
| Q4 | What happens if we do it? | ROI Simulator, scenario planning |
| Q5 | How much money will this save? | Revenue-at-Risk Engine, CLV, campaign ROI |
| Q6 | How confident are we? | Calibrated probabilities, confidence intervals, model metrics |

### 1.3 Product Positioning

- **Category:** Enterprise AI Customer Retention Intelligence Platform (adjacent to Gainsight, ChurnZero, Pecan — differentiated by explainability, ROI simulation, and closed-loop learning).
- **Buyer:** CRO / CFO / VP Customer Success.
- **Users:** Executives (consume decisions), Analysts (produce insight), Campaign Managers (execute actions).
- **North-star metric:** *Net revenue preserved per quarter attributable to RetainX-driven campaigns.*

### 1.4 Product Principles

1. **Decision-first, not dashboard-first.** Every insight terminates in a recommended action with an expected dollar value.
2. **Explainability is mandatory.** No prediction ships without a human-readable "why".
3. **Money is the unit of measure.** Risk, health, and recommendations are always translated into currency.
4. **Trust through calibration.** Probabilities must be calibrated; confidence must be surfaced, never hidden.
5. **Closed loop or no loop.** Campaign outcomes feed back into models and recommendation weights.
6. **Tenant isolation is absolute.** Organization A must never observe Organization B's data, models, or metadata.

---

## 2. Product Scope

### 2.1 In Scope (v1.0)

| Area | Scope |
|---|---|
| **Tenancy** | Multi-organization SaaS; org-scoped data, users, models, campaigns |
| **Identity** | Email/password auth, JWT-backed sessions, RBAC (5 roles), audit logging |
| **Data ingestion** | CSV/Excel customer import with schema mapping, validation, profiling |
| **Analytics engines** | Health scoring, RFM & ML segmentation, churn prediction, CLV prediction, revenue at risk, root cause analysis |
| **Action layer** | Recommendation engine, business rules engine, campaign planner, ROI simulator |
| **Learning** | Closed-loop campaign outcome tracking; recommendation effectiveness weighting; model retraining |
| **Consumption** | Executive dashboard, analyst dashboard, customer 360 view, AI Business Copilot, PDF reports, notifications |
| **Platform** | Settings, org management, workspace, audit logs, health checks, structured logging |
| **Deployment** | Docker + Docker Compose (app + PostgreSQL), environment-based configuration |

### 2.2 Out of Scope (v1.0)

- Live integrations with CRMs (Salesforce, HubSpot), billing systems (Stripe), or data warehouses (deferred to roadmap — import is file-based in v1.0).
- Real-time event streaming / CDC ingestion.
- Email/SMS *delivery* (RetainX plans and tracks campaigns; execution happens in external tools; outcomes are recorded in RetainX).
- Mobile applications.
- SSO/SAML/SCIM (roadmap).
- Free-form LLM generation in the Copilot (v1.0 Copilot is a grounded, deterministic NL-to-metric engine — see §16 and §11.7).
- Kubernetes / multi-region deployment (roadmap).

### 2.3 Scope Boundaries (Explicit Non-Goals)

- RetainX is **not** a CRM, a ticketing system, a marketing automation platform, or a general BI tool.
- RetainX never invents numbers: every displayed figure traces to a stored computation with a timestamp and model version.

---

## 3. Functional Requirements

Requirements use MoSCoW priority (M = Must, S = Should, C = Could). All are v1.0 unless noted.

### 3.1 Authentication & Identity (FR-AUTH)

| ID | Requirement | Priority |
|---|---|---|
| FR-AUTH-01 | Users register with email + password; passwords hashed with bcrypt (cost ≥ 12) | M |
| FR-AUTH-02 | Login issues a signed JWT (HS256) containing `user_id`, `org_id`, `role`, `exp`; stored in Streamlit session state | M |
| FR-AUTH-03 | Sessions expire after a configurable idle timeout (default 60 min) and absolute lifetime (default 12 h) | M |
| FR-AUTH-04 | Login attempts are rate-limited (5 failures → 15-min lockout per account) | M |
| FR-AUTH-05 | Users can change their password; change invalidates existing sessions | M |
| FR-AUTH-06 | All auth events (login, logout, failure, lockout, password change) are audit-logged | M |
| FR-AUTH-07 | Admin can deactivate a user; deactivation takes effect on next request | M |

### 3.2 Organization Management (FR-ORG)

| ID | Requirement | Priority |
|---|---|---|
| FR-ORG-01 | First registered user of a new organization becomes its Admin | M |
| FR-ORG-02 | Admin can invite users by email with an assigned role; invitation tokens expire in 7 days | M |
| FR-ORG-03 | Admin can change user roles and deactivate users within their org only | M |
| FR-ORG-04 | Org profile: name, industry, currency, fiscal-year start, timezone | M |
| FR-ORG-05 | Every persisted entity carries `org_id`; all queries are org-scoped (see §18) | M |

### 3.3 RBAC (FR-RBAC)

| ID | Requirement | Priority |
|---|---|---|
| FR-RBAC-01 | Roles: Admin, Executive, Analyst, Campaign Manager, Read-only | M |
| FR-RBAC-02 | Permission matrix (see §17.3) enforced at the service layer, not just the UI | M |
| FR-RBAC-03 | Unauthorized actions return a typed `PermissionDeniedError` and are audit-logged | M |

### 3.4 Customer Import & Validation (FR-IMP)

| ID | Requirement | Priority |
|---|---|---|
| FR-IMP-01 | Upload CSV/XLSX up to 50 MB; files virus-scoped to allowed MIME types and extensions | M |
| FR-IMP-02 | Column-mapping UI maps source columns to the RetainX canonical customer schema | M |
| FR-IMP-03 | Validation pipeline: type coercion, required fields, ranges, duplicates, referential checks; produces a row-level error report | M |
| FR-IMP-04 | Import runs as a tracked job with states: `pending → validating → importing → completed / failed / partially_completed` | M |
| FR-IMP-05 | Re-import upserts by `external_customer_id` within the org | M |
| FR-IMP-06 | Import of related event data: transactions, usage events, support tickets, payments, NPS responses | M |
| FR-IMP-07 | Data profiling report per import: null rates, distributions, cardinality, outliers, drift vs. previous import | S |

### 3.5 Feature Engineering (FR-FE)

| ID | Requirement | Priority |
|---|---|---|
| FR-FE-01 | Deterministic feature computation from raw entities: RFM, tenure, engagement trend, support intensity, payment delinquency, refund rate, NPS, usage slope | M |
| FR-FE-02 | Feature snapshots are versioned and timestamped (`feature_set_version`) for reproducibility | M |
| FR-FE-03 | Feature definitions live in a single registry module; no duplicate feature logic between training and inference | M |

### 3.6 Customer Health Engine (FR-CH)

| ID | Requirement | Priority |
|---|---|---|
| FR-CH-01 | Composite health score 0–100 from weighted pillars: purchase behavior, product usage, support interactions, refunds, payment history, engagement, NPS, tenure, RFM | M |
| FR-CH-02 | Pillar weights configurable per org (Settings) with sane defaults | M |
| FR-CH-03 | Health bands: Healthy (≥ 75), Warning (50–74), High Risk (25–49), Critical (< 25); thresholds configurable | M |
| FR-CH-04 | Health history retained per customer for trend charts | M |
| FR-CH-05 | Score breakdown viewable per customer (pillar contributions) | M |

### 3.7 Segmentation (FR-SEG)

| ID | Requirement | Priority |
|---|---|---|
| FR-SEG-01 | RFM segmentation with standard named segments (Champions, Loyal, At Risk, Dormant, VIP, etc.) | M |
| FR-SEG-02 | Value segmentation by CLV/revenue quantiles (Platinum/Gold/Silver/Bronze) | M |
| FR-SEG-03 | Behavioral ML clustering (K-Means with silhouette-based k selection) with human-readable cluster profiles | M |
| FR-SEG-04 | Segment membership stored and queryable; customers can belong to one segment per scheme | M |

### 3.8 Churn Prediction (FR-CP)

| ID | Requirement | Priority |
|---|---|---|
| FR-CP-01 | Train per-org churn models (XGBoost primary; Logistic Regression baseline) on labeled historical data | M |
| FR-CP-02 | Outputs per customer: churn probability, risk band, confidence, model version, prediction timestamp | M |
| FR-CP-03 | Probabilities calibrated (Platt/isotonic); calibration curve stored with model metrics | M |
| FR-CP-04 | SHAP values computed per prediction; top-N drivers stored | M |
| FR-CP-05 | Model registry: version, metrics (AUC, precision/recall, Brier), training data hash, hyperparameters, status (staging/production/archived) | M |
| FR-CP-06 | Cold-start fallback: heuristic risk score from health engine when no trained model exists | M |
| FR-CP-07 | Retraining is triggerable by Admin/Analyst and after closed-loop outcome accumulation | M |

### 3.9 CLV Prediction (FR-CLV)

| ID | Requirement | Priority |
|---|---|---|
| FR-CLV-01 | Predict per customer: expected future revenue (12/24 mo), expected profit, expected remaining lifespan, retention value | M |
| FR-CLV-02 | Gradient-boosted regression primary; BG/NBD-style heuristic fallback for cold start | M |
| FR-CLV-03 | CLV predictions versioned and timestamped like churn predictions | M |

### 3.10 Revenue at Risk (FR-RAR)

| ID | Requirement | Priority |
|---|---|---|
| FR-RAR-01 | Revenue at risk = Σ (customer recurring revenue × churn probability), computed as MRR and ARR | M |
| FR-RAR-02 | Breakdown by region, product, segment, risk band, and individual customer | M |
| FR-RAR-03 | Snapshots stored over time for trend reporting | M |

### 3.11 Root Cause Analysis (FR-RCA)

| ID | Requirement | Priority |
|---|---|---|
| FR-RCA-01 | Every churn prediction maps SHAP drivers to a business-reason taxonomy: low engagement, complaint volume, price increase, negative sentiment, late payments, downgrade, competitor activity, usage decline | M |
| FR-RCA-02 | Org-level root cause aggregation: top churn drivers by segment, region, product | M |
| FR-RCA-03 | Reason taxonomy is extensible via configuration, not code duplication | S |

### 3.12 Recommendation Engine (FR-REC)

| ID | Requirement | Priority |
|---|---|---|
| FR-REC-01 | Per at-risk customer, generate ranked retention actions from the action catalog (discount, trial, upgrade, dedicated manager, education, email, SMS, call, loyalty program, priority support) | M |
| FR-REC-02 | Each recommendation carries: action, rationale (linked to root causes), estimated success probability, estimated cost, expected value saved, priority | M |
| FR-REC-03 | Recommendations pass through the Business Rules Engine before display (see FR-BRE) | M |
| FR-REC-04 | Success probabilities update from closed-loop outcomes (see FR-CLL) | M |

### 3.13 Business Rules Engine (FR-BRE)

| ID | Requirement | Priority |
|---|---|---|
| FR-BRE-01 | Declarative org-defined rules with conditions (segment, CLV, risk band, action type, discount %) and effects (block, cap, require approval, force escalate) | M |
| FR-BRE-02 | Built-in defaults: no discount > 20% for low-value customers; Platinum always escalated; VIP actions require manager approval | M |
| FR-BRE-03 | Rule evaluation is deterministic, ordered by priority, and every applied rule is recorded on the recommendation | M |
| FR-BRE-04 | Admin UI to create/edit/enable/disable rules | M |

### 3.14 Campaign Planner (FR-CAM)

| ID | Requirement | Priority |
|---|---|---|
| FR-CAM-01 | Create campaign: name, objective, target cohort (filter or saved selection), action(s), budget, schedule, owner | M |
| FR-CAM-02 | Campaign lifecycle: `draft → pending_approval → approved → active → completed → archived` (+ `rejected`, `cancelled`) | M |
| FR-CAM-03 | Approval workflow honoring business rules (e.g., VIP cohort requires approver with Executive/Admin role) | M |
| FR-CAM-04 | Per-customer campaign membership with individual outcome tracking | M |

### 3.15 ROI Simulator (FR-ROI)

| ID | Requirement | Priority |
|---|---|---|
| FR-ROI-01 | Scenario inputs: cohort, action, cost per customer, fixed cost, expected uplift (defaulted from historical action effectiveness) | M |
| FR-ROI-02 | Outputs: campaign cost, expected customers retained, revenue saved, net gain, ROI %, break-even uplift; with optimistic/expected/pessimistic bands | M |
| FR-ROI-03 | Scenarios saveable, comparable side-by-side, and convertible into a draft campaign | M |

### 3.16 Closed-Loop Learning (FR-CLL)

| ID | Requirement | Priority |
|---|---|---|
| FR-CLL-01 | Record per campaign member: contacted?, action delivered?, outcome (retained / churned / pending), observation window end date | M |
| FR-CLL-02 | Compute realized campaign metrics: retention lift vs. control expectation, realized ROI, cost per retained customer | M |
| FR-CLL-03 | Action effectiveness table (per action × segment × risk band) updated from outcomes; feeds FR-REC-04 | M |
| FR-CLL-04 | Outcomes become churn labels for future model retraining | M |

### 3.17 Dashboards & Customer View (FR-DASH)

| ID | Requirement | Priority |
|---|---|---|
| FR-DASH-01 | Executive Dashboard: revenue at risk, churn trend, health distribution, top root causes, active campaign ROI, recommended focus areas | M |
| FR-DASH-02 | Analyst Dashboard: cohort explorer, segment analytics, model performance, data quality, drill-down tables with export | M |
| FR-DASH-03 | Customer 360: profile, health trend, churn score + SHAP drivers, CLV, timeline of events, recommendations, campaign history | M |
| FR-DASH-04 | All dashboards org-scoped and role-gated | M |

### 3.18 AI Business Copilot (FR-COP)

| ID | Requirement | Priority |
|---|---|---|
| FR-COP-01 | Natural-language questions answered **only** from computed metrics via a grounded intent → metric-resolver pipeline | M |
| FR-COP-02 | Every answer cites its data source (metric name, computation timestamp, model version) | M |
| FR-COP-03 | Unanswerable questions return an explicit "cannot answer from available data" response — never a fabricated number | M |
| FR-COP-04 | Supported intents v1.0: revenue at risk, top at-risk customers, churn drivers, segment stats, campaign performance, health distribution, CLV rankings | M |

### 3.19 Notifications (FR-NOT)

| ID | Requirement | Priority |
|---|---|---|
| FR-NOT-01 | In-app notification center: new critical-risk customers, campaign approvals pending, import completed/failed, model retrained | M |
| FR-NOT-02 | Notification preferences per user | S |
| FR-NOT-03 | Email notifications via SMTP (configurable) | C |

### 3.20 Reports (FR-REP)

| ID | Requirement | Priority |
|---|---|---|
| FR-REP-01 | PDF generation: Executive Summary, Campaign Report, Customer Report, Board Report | M |
| FR-REP-02 | Reports are point-in-time snapshots with generation metadata (who, when, data as-of) | M |
| FR-REP-03 | Generated reports stored and listed in a report library | M |

### 3.21 Audit & Settings (FR-AUD / FR-SET)

| ID | Requirement | Priority |
|---|---|---|
| FR-AUD-01 | Append-only audit log: actor, org, action, entity type/id, before/after summary, IP, timestamp | M |
| FR-AUD-02 | Audit log viewer (Admin) with filters; export to CSV | M |
| FR-SET-01 | Org settings: health weights, risk thresholds, currency, retention observation window, discount caps | M |
| FR-SET-02 | User settings: profile, password, notification preferences | M |

---

## 4. Non-Functional Requirements

| ID | Category | Requirement | Target |
|---|---|---|---|
| NFR-01 | Performance | Dashboard page render (warm cache) | < 3 s at 100k customers/org |
| NFR-02 | Performance | Batch churn scoring throughput | ≥ 10k customers/min on 4 vCPU |
| NFR-03 | Performance | CSV import (validated) | ≥ 5k rows/s for canonical schema |
| NFR-04 | Performance | Copilot answer latency | < 2 s (metric lookup path) |
| NFR-05 | Scalability | Customers per org / orgs per instance | 500k / 200 without architecture change |
| NFR-06 | Availability | Single-node availability target | 99.5% (v1.0, single region) |
| NFR-07 | Security | Password hashing | bcrypt, cost ≥ 12 |
| NFR-08 | Security | Tenant isolation | Zero cross-org reads/writes; enforced in repository layer + tested |
| NFR-09 | Security | Session expiry | Idle 60 min, absolute 12 h (configurable) |
| NFR-10 | Security | Input validation | All external input validated via Pydantic schemas |
| NFR-11 | Reliability | Import jobs | Resumable/atomic per batch; partial failure never corrupts existing data |
| NFR-12 | Reliability | ML training failure | Never impacts serving; last production model remains active |
| NFR-13 | Maintainability | Type coverage | MyPy strict on `src/`; CI-enforced |
| NFR-14 | Maintainability | Test coverage | ≥ 85% line coverage on services/repositories; ≥ 70% overall |
| NFR-15 | Maintainability | Lint/format | Ruff + Black clean; CI-enforced |
| NFR-16 | Observability | Logging | Structured JSON logs with request/org/user correlation IDs |
| NFR-17 | Observability | Health checks | `/healthz` (liveness) and DB/model readiness checks |
| NFR-18 | Auditability | Every displayed metric | Traceable to stored computation + timestamp + version |
| NFR-19 | Portability | Deployment | Single `docker compose up` from clean machine |
| NFR-20 | Data | Backups | Documented pg_dump strategy; restore runbook |
| NFR-21 | Compliance-readiness | PII handling | PII columns catalogued; export/delete-customer capability (GDPR groundwork) |
| NFR-22 | Explainability | Predictions | 100% of churn predictions carry stored SHAP drivers + reason mapping |

---

## 5. User Personas

| Persona | Role in RetainX | Goals | Pain Points | Primary Surfaces |
|---|---|---|---|---|
| **Elena, CEO** | Executive | Quarterly revenue confidence; know the 3 things to fix | Dashboards with no "so what" | Executive Dashboard, Board Report, Copilot |
| **Marcus, CFO** | Executive | Quantified revenue at risk; ROI discipline on retention spend | Campaigns with unproven ROI | Revenue at Risk, ROI Simulator, Executive Report |
| **Priya, CRO** | Executive | Protect ARR; prioritize accounts by dollar exposure | Reactive saves at renewal time | Revenue at Risk, Campaign performance, Copilot |
| **Dan, Customer Success Manager** | Campaign Manager | Daily at-risk queue with concrete next actions per account | Guessing which accounts to call | Customer 360, Recommendations, Campaign Planner |
| **Sofia, Sales Manager** | Campaign Manager | Expansion-safe accounts vs. rescue accounts | No early-warning signal | Segments, Health Engine, Notifications |
| **Amir, Marketing Manager** | Campaign Manager | Target retention campaigns with predicted uplift | Spray-and-pray discounts | Campaign Planner, ROI Simulator |
| **Grace, Data Analyst** | Analyst | Trustworthy models she can defend; drill-down freedom | Black-box scores | Analyst Dashboard, Model registry, Data profiling |
| **Ben, Business Analyst** | Analyst | Segment/root-cause narratives for leadership | Manual spreadsheet archaeology | Root Cause, Segmentation, Reports |
| **Rita, Support Manager** | Read-only | See which support patterns drive churn | No link from tickets to revenue | Root Cause, Customer 360 (read) |

---

## 6. Complete Feature List

Grouped by module; IDs cross-reference §3.

1. **Authentication** — register, login, logout, JWT sessions, password change, lockout, session expiry (FR-AUTH-01..07)
2. **Organization Management** — org creation, profile, invitations, role management, deactivation (FR-ORG-01..05)
3. **Workspace** — org-scoped landing page, global search (customers), navigation shell, role-aware menu
4. **Customer Import** — file upload, column mapping, job tracking, upsert, related-entity import (FR-IMP-01..06)
5. **Data Validation** — row-level validation report, error download, partial-accept policy (FR-IMP-03/04)
6. **Data Profiling** — per-import profile, drift vs. prior import (FR-IMP-07)
7. **Feature Engineering** — feature registry, versioned snapshots, single source of truth (FR-FE-01..03)
8. **Customer Health Engine** — composite score, configurable weights, bands, history, breakdown (FR-CH-01..05)
9. **Segmentation** — RFM, value tiers, ML clustering, named segments (FR-SEG-01..04)
10. **Churn Prediction** — training, calibrated scoring, SHAP, model registry, cold-start fallback, retraining (FR-CP-01..07)
11. **CLV Prediction** — future revenue/profit/lifespan/retention value (FR-CLV-01..03)
12. **Revenue at Risk** — MRR/ARR at risk with full breakdowns and history (FR-RAR-01..03)
13. **Root Cause Analysis** — per-customer reasons, org-level driver aggregation (FR-RCA-01..03)
14. **Recommendation Engine** — ranked actions with success probability, cost, expected value (FR-REC-01..04)
15. **Business Rules Engine** — declarative rules, defaults, deterministic evaluation, admin UI (FR-BRE-01..04)
16. **Campaign Planner** — lifecycle, cohorts, budget, approvals, membership (FR-CAM-01..04)
17. **ROI Simulator** — scenarios, three-band estimates, comparison, convert-to-campaign (FR-ROI-01..03)
18. **Closed-Loop Learning** — outcome capture, realized ROI, action-effectiveness updates, label generation (FR-CLL-01..04)
19. **Executive Dashboard** (FR-DASH-01)
20. **Analyst Dashboard** (FR-DASH-02)
21. **Customer 360 View** (FR-DASH-03)
22. **AI Business Copilot** — grounded Q&A with citations (FR-COP-01..04)
23. **Notifications** — in-app center, preferences (FR-NOT-01..02)
24. **Report Generator** — 4 PDF report types, report library (FR-REP-01..03)
25. **Audit Logs** — append-only log + viewer (FR-AUD-01..02)
26. **Settings** — org + user settings (FR-SET-01..02)

---

## 7. Use Cases

Format: ID, primary actor, precondition, main flow, postcondition.

### UC-01: Register Organization & First Admin
- **Actor:** New user. **Pre:** none.
- **Flow:** User opens app → Register → enters org name + email + password → system creates org, creates user as Admin, logs them in.
- **Post:** Org exists; audit entry written; user on empty Workspace with onboarding checklist.

### UC-02: Invite Team Member
- **Actor:** Admin. **Pre:** logged in.
- **Flow:** Settings → Users → Invite → email + role → token generated → invitee registers via token → joins org with role.
- **Post:** New user active; audit entry.

### UC-03: Import Customer Data
- **Actor:** Analyst/Admin. **Pre:** logged in; CSV prepared.
- **Flow:** Import → upload file → map columns → validate → review error report → confirm → import job runs → completion notification.
- **Alt:** > threshold invalid rows → job `failed`, nothing persisted. Some invalid rows → `partially_completed`, error CSV downloadable.
- **Post:** Customers upserted; profiling report available.

### UC-04: Compute Health Scores
- **Actor:** Analyst (or system post-import). **Pre:** customers + event data exist.
- **Flow:** Analytics → Run Health Scoring → engine computes features → scores + bands persisted → dashboard tiles refresh.
- **Post:** Every customer has current health score + history point.

### UC-05: Train Churn Model
- **Actor:** Analyst. **Pre:** labeled history (churned flag or derivable) for ≥ minimum sample.
- **Flow:** Models → Train → pipeline runs (split, train XGBoost + baseline, calibrate, evaluate) → metrics shown → Analyst promotes to production.
- **Alt:** Metrics below floor (AUC < 0.65) → model stays in `staging`, warning shown.
- **Post:** Model registered; production pointer updated only on explicit promotion.

### UC-06: Score Customers for Churn
- **Actor:** Analyst/system. **Pre:** production model exists (else fallback heuristic).
- **Flow:** Batch scoring runs → probability, band, confidence, SHAP drivers, reason codes persisted per customer.
- **Post:** Revenue-at-risk snapshot recomputed; critical-risk notifications emitted.

### UC-07: Investigate an At-Risk Customer
- **Actor:** CSM. **Pre:** scored customers.
- **Flow:** Dashboard → at-risk list sorted by revenue at risk → open Customer 360 → review health trend, SHAP drivers, root causes → view ranked recommendations with expected value.
- **Post:** CSM selects a recommendation → adds customer to campaign (UC-09).

### UC-08: Simulate Campaign ROI
- **Actor:** Marketing/Campaign Manager. **Pre:** scored cohort.
- **Flow:** ROI Simulator → choose cohort filter + action → adjust cost/uplift (defaults from action-effectiveness history) → view expected/optimistic/pessimistic ROI → save scenario → optionally convert to draft campaign.
- **Post:** Scenario persisted with all inputs/outputs.

### UC-09: Launch Campaign with Approval
- **Actor:** Campaign Manager; Approver (Exec/Admin). **Pre:** draft campaign.
- **Flow:** Submit for approval → rules engine checks (VIP cohort → approval mandatory) → approver reviews cost/expected ROI → approves → campaign `active`; members locked in with baseline churn probabilities.
- **Alt:** Rejected with comment → back to `draft`.
- **Post:** Campaign active; audit entries for submit/approve.

### UC-10: Record Campaign Outcomes (Closed Loop)
- **Actor:** Campaign Manager. **Pre:** active campaign past observation window start.
- **Flow:** Campaign detail → member list → mark contacted/delivered → at window end, mark retained/churned (or bulk import outcomes) → system computes realized lift and ROI → action-effectiveness table updates.
- **Post:** Outcomes stored; labels available for retraining; recommendation success probabilities re-weighted.

### UC-11: Executive Reviews Business Health
- **Actor:** CEO/CFO. **Pre:** scored data.
- **Flow:** Executive Dashboard → ARR at risk trend, health mix, top root causes, campaign ROI table → asks Copilot "What's driving churn in EMEA?" → grounded answer with citations → generates Board Report PDF.
- **Post:** Report stored in library.

### UC-12: Configure Business Rules
- **Actor:** Admin. **Pre:** none.
- **Flow:** Settings → Business Rules → create rule (e.g., "IF segment = Bronze AND action = discount AND discount_pct > 20 THEN block") → enable → rules apply to all subsequent recommendation runs.
- **Post:** Rule active; evaluation recorded on affected recommendations.

### UC-13: Ask the Copilot a Question
- **Actor:** Any authenticated user (role-filtered data). **Pre:** computed metrics exist.
- **Flow:** Copilot → "How much MRR is at risk in the Enterprise segment?" → intent parsed → metric resolver queries stored computations → answer + citation (metric, as-of timestamp, model version).
- **Alt:** No matching metric → explicit "cannot answer" with suggestion of what data would be needed.

### UC-14: Audit Review
- **Actor:** Admin. **Flow:** Audit Logs → filter by user/action/date → export CSV.
- **Post:** No mutation possible; log is append-only.

### UC-15: Retrain from Outcomes
- **Actor:** Analyst. **Pre:** ≥ N new labeled outcomes since last training.
- **Flow:** Models → notification "retraining recommended" → run training → compare new vs. production metrics side-by-side → promote or discard.
- **Post:** Model lineage recorded; previous model archived, never deleted.

---

## 8. User Flows

### 8.1 First-Run Flow (Admin)

```
Register org ► Onboarding checklist ► Import customers ► Map columns ►
Validate ► Import ► Run health scoring ► (optional) Train churn model ►
Score ► Executive dashboard populated
```

### 8.2 Daily CSM Flow

```
Login ► Workspace: "12 new critical-risk customers" notification ►
At-risk queue (sorted by $ at risk) ► Customer 360 ► Review drivers ►
Accept recommendation ► Add to campaign ► Log contact ► Done
```

### 8.3 Weekly Executive Flow

```
Login ► Executive dashboard ► ARR-at-risk trend ► Drill into top root cause ►
Copilot follow-up question ► Review campaign ROI table ► Approve pending
campaigns ► Generate board PDF
```

### 8.4 Campaign Lifecycle Flow

```
ROI Simulator scenario ► Convert to draft campaign ► Define cohort + budget ►
Submit ► Rules check ► Approval ► Active ► Contact tracking ►
Observation window ends ► Outcomes recorded ► Realized ROI computed ►
Effectiveness table updated ► (enough labels) ► Retrain prompt
```

### 8.5 Model Lifecycle Flow

```
Data imported ► Features computed ► Train (staging) ► Evaluate vs. floor ►
Promote to production ► Batch score ► Drift/outcome accumulation ►
Retrain prompt ► Compare ► Promote or discard ► Archive predecessor
```

---

## 9. Database Schema

PostgreSQL 16. Conventions: `snake_case`; surrogate PK `id UUID DEFAULT gen_random_uuid()`; every tenant-owned table has `org_id UUID NOT NULL REFERENCES organizations(id)` with a composite index leading on `org_id`; timestamps `created_at`/`updated_at TIMESTAMPTZ NOT NULL DEFAULT now()` on all tables (omitted below for brevity). Monetary values `NUMERIC(14,2)`; probabilities `NUMERIC(6,5)`.

### 9.1 Identity & Tenancy

```sql
organizations (
  id UUID PK,
  name VARCHAR(200) NOT NULL,
  slug VARCHAR(100) UNIQUE NOT NULL,
  industry VARCHAR(100),
  currency CHAR(3) NOT NULL DEFAULT 'USD',
  timezone VARCHAR(64) NOT NULL DEFAULT 'UTC',
  fiscal_year_start SMALLINT NOT NULL DEFAULT 1,   -- month 1..12
  is_active BOOLEAN NOT NULL DEFAULT true
)

users (
  id UUID PK,
  org_id UUID NOT NULL → organizations,
  email CITEXT NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  full_name VARCHAR(200) NOT NULL,
  role VARCHAR(20) NOT NULL CHECK (role IN
    ('admin','executive','analyst','campaign_manager','readonly')),
  is_active BOOLEAN NOT NULL DEFAULT true,
  last_login_at TIMESTAMPTZ,
  failed_login_count SMALLINT NOT NULL DEFAULT 0,
  locked_until TIMESTAMPTZ,
  UNIQUE (email)                      -- global: one account per email
)
INDEX users_org_idx ON users (org_id)

invitations (
  id UUID PK, org_id UUID NOT NULL,
  email CITEXT NOT NULL,
  role VARCHAR(20) NOT NULL,
  token_hash VARCHAR(255) NOT NULL,
  invited_by UUID NOT NULL → users,
  expires_at TIMESTAMPTZ NOT NULL,
  accepted_at TIMESTAMPTZ
)

sessions (
  id UUID PK, org_id UUID NOT NULL, user_id UUID NOT NULL → users,
  token_hash VARCHAR(255) NOT NULL,
  issued_at TIMESTAMPTZ NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  last_seen_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ,
  ip_address INET, user_agent VARCHAR(400)
)
INDEX sessions_user_idx ON sessions (user_id, expires_at)
```

### 9.2 Customer Domain

```sql
customers (
  id UUID PK, org_id UUID NOT NULL,
  external_customer_id VARCHAR(100) NOT NULL,   -- source-system key
  name VARCHAR(300) NOT NULL,
  email CITEXT, phone VARCHAR(50),
  region VARCHAR(100), country VARCHAR(100),
  product VARCHAR(150), plan VARCHAR(100),
  signup_date DATE,
  mrr NUMERIC(14,2) NOT NULL DEFAULT 0,
  contract_end_date DATE,
  status VARCHAR(20) NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','churned','paused')),
  churned_at DATE,
  attributes JSONB NOT NULL DEFAULT '{}',       -- mapped extra columns
  UNIQUE (org_id, external_customer_id)
)
INDEX customers_org_status_idx ON customers (org_id, status)
INDEX customers_org_region_idx ON customers (org_id, region)

transactions (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL → customers,
  occurred_at TIMESTAMPTZ NOT NULL,
  amount NUMERIC(14,2) NOT NULL,
  type VARCHAR(20) NOT NULL CHECK (type IN
    ('purchase','renewal','upgrade','downgrade','refund')),
  product VARCHAR(150)
)
INDEX transactions_org_cust_time_idx ON transactions (org_id, customer_id, occurred_at)

usage_events (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  occurred_at TIMESTAMPTZ NOT NULL,
  event_type VARCHAR(100) NOT NULL,     -- login, feature_used, api_call...
  quantity NUMERIC(12,2) NOT NULL DEFAULT 1
)
INDEX usage_org_cust_time_idx ON usage_events (org_id, customer_id, occurred_at)

support_tickets (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  opened_at TIMESTAMPTZ NOT NULL, closed_at TIMESTAMPTZ,
  severity VARCHAR(20) CHECK (severity IN ('low','medium','high','critical')),
  category VARCHAR(100),
  sentiment VARCHAR(20) CHECK (sentiment IN ('positive','neutral','negative')),
  is_complaint BOOLEAN NOT NULL DEFAULT false
)

payments (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  due_date DATE NOT NULL, paid_date DATE,
  amount NUMERIC(14,2) NOT NULL,
  status VARCHAR(20) NOT NULL CHECK (status IN ('paid','late','failed','pending'))
)

nps_responses (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  responded_at DATE NOT NULL,
  score SMALLINT NOT NULL CHECK (score BETWEEN 0 AND 10),
  comment TEXT
)
```

### 9.3 Import & Data Quality

```sql
import_jobs (
  id UUID PK, org_id UUID NOT NULL,
  created_by UUID NOT NULL → users,
  entity_type VARCHAR(30) NOT NULL,     -- customers|transactions|usage|tickets|payments|nps|outcomes
  file_name VARCHAR(300) NOT NULL,
  file_hash CHAR(64) NOT NULL,
  status VARCHAR(30) NOT NULL CHECK (status IN
    ('pending','validating','importing','completed','partially_completed','failed')),
  total_rows INT, valid_rows INT, invalid_rows INT,
  column_mapping JSONB NOT NULL,
  error_report_path VARCHAR(500),
  started_at TIMESTAMPTZ, finished_at TIMESTAMPTZ
)

data_profiles (
  id UUID PK, org_id UUID NOT NULL,
  import_job_id UUID NOT NULL → import_jobs,
  profile JSONB NOT NULL      -- per-column stats, null rates, drift metrics
)
```

### 9.4 Analytics & ML

```sql
feature_snapshots (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  feature_set_version VARCHAR(20) NOT NULL,   -- e.g. 'fs_v1'
  computed_at TIMESTAMPTZ NOT NULL,
  features JSONB NOT NULL                     -- {recency_days: 12, freq_90d: 4, ...}
)
INDEX fs_org_cust_time_idx ON feature_snapshots (org_id, customer_id, computed_at DESC)

health_scores (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  computed_at TIMESTAMPTZ NOT NULL,
  score NUMERIC(5,2) NOT NULL,                -- 0..100
  band VARCHAR(20) NOT NULL CHECK (band IN
    ('healthy','warning','high_risk','critical')),
  pillar_breakdown JSONB NOT NULL             -- {usage: 62, payments: 90, ...}
)
INDEX hs_org_cust_time_idx ON health_scores (org_id, customer_id, computed_at DESC)

segments (
  id UUID PK, org_id UUID NOT NULL,
  scheme VARCHAR(20) NOT NULL CHECK (scheme IN ('rfm','value','behavioral')),
  name VARCHAR(100) NOT NULL,                 -- Champions, Platinum, Cluster-3...
  description TEXT,
  profile JSONB,                              -- cluster centroids / tier bounds
  UNIQUE (org_id, scheme, name)
)

segment_memberships (
  id UUID PK, org_id UUID NOT NULL,
  customer_id UUID NOT NULL, segment_id UUID NOT NULL → segments,
  assigned_at TIMESTAMPTZ NOT NULL,
  UNIQUE (org_id, customer_id, segment_id)
)

ml_models (
  id UUID PK, org_id UUID NOT NULL,
  model_type VARCHAR(20) NOT NULL CHECK (model_type IN ('churn','clv','clustering')),
  version INT NOT NULL,
  algorithm VARCHAR(50) NOT NULL,             -- xgboost, logreg, kmeans, gbr
  status VARCHAR(20) NOT NULL CHECK (status IN ('staging','production','archived')),
  feature_set_version VARCHAR(20) NOT NULL,
  hyperparameters JSONB NOT NULL,
  metrics JSONB NOT NULL,                     -- auc, brier, calibration bins, rmse...
  training_rows INT NOT NULL,
  training_data_hash CHAR(64) NOT NULL,
  artifact_path VARCHAR(500) NOT NULL,        -- serialized model on volume
  trained_by UUID → users,
  trained_at TIMESTAMPTZ NOT NULL,
  UNIQUE (org_id, model_type, version)
)
PARTIAL UNIQUE INDEX one_prod_model
  ON ml_models (org_id, model_type) WHERE status = 'production'

churn_predictions (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  model_id UUID NOT NULL → ml_models,
  predicted_at TIMESTAMPTZ NOT NULL,
  probability NUMERIC(6,5) NOT NULL,
  risk_band VARCHAR(20) NOT NULL CHECK (risk_band IN ('low','medium','high','critical')),
  confidence NUMERIC(6,5) NOT NULL,
  shap_values JSONB NOT NULL,                 -- top-N {feature, value, shap}
  reason_codes VARCHAR(50)[] NOT NULL         -- mapped business taxonomy
)
INDEX cp_org_cust_time_idx ON churn_predictions (org_id, customer_id, predicted_at DESC)
INDEX cp_org_band_idx ON churn_predictions (org_id, risk_band, predicted_at DESC)

clv_predictions (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  model_id UUID → ml_models,                  -- NULL when heuristic fallback
  predicted_at TIMESTAMPTZ NOT NULL,
  expected_revenue_12m NUMERIC(14,2) NOT NULL,
  expected_revenue_24m NUMERIC(14,2) NOT NULL,
  expected_profit_12m NUMERIC(14,2),
  expected_lifespan_months NUMERIC(6,1),
  retention_value NUMERIC(14,2) NOT NULL,     -- CLV × churn probability
  method VARCHAR(20) NOT NULL                 -- 'model' | 'heuristic'
)

revenue_risk_snapshots (
  id UUID PK, org_id UUID NOT NULL,
  computed_at TIMESTAMPTZ NOT NULL,
  mrr_at_risk NUMERIC(16,2) NOT NULL,
  arr_at_risk NUMERIC(16,2) NOT NULL,
  breakdown JSONB NOT NULL                    -- by region/product/segment/band
)
```

### 9.5 Action Layer

```sql
action_catalog (
  id UUID PK, org_id UUID NOT NULL,
  code VARCHAR(50) NOT NULL,                  -- discount, free_trial, dedicated_manager...
  name VARCHAR(150) NOT NULL,
  category VARCHAR(30) NOT NULL,              -- offer|touch|service|program
  default_cost NUMERIC(12,2) NOT NULL,
  default_success_prob NUMERIC(6,5) NOT NULL,
  parameters_schema JSONB NOT NULL DEFAULT '{}',  -- e.g. {discount_pct: number}
  is_active BOOLEAN NOT NULL DEFAULT true,
  UNIQUE (org_id, code)
)

business_rules (
  id UUID PK, org_id UUID NOT NULL,
  name VARCHAR(200) NOT NULL,
  priority INT NOT NULL DEFAULT 100,          -- lower runs first
  conditions JSONB NOT NULL,                  -- declarative predicate tree
  effect VARCHAR(30) NOT NULL CHECK (effect IN
    ('block','cap_discount','require_approval','force_escalate')),
  effect_params JSONB NOT NULL DEFAULT '{}',
  is_active BOOLEAN NOT NULL DEFAULT true,
  created_by UUID NOT NULL → users
)

recommendations (
  id UUID PK, org_id UUID NOT NULL, customer_id UUID NOT NULL,
  churn_prediction_id UUID NOT NULL → churn_predictions,
  action_id UUID NOT NULL → action_catalog,
  rank SMALLINT NOT NULL,
  rationale TEXT NOT NULL,
  reason_codes VARCHAR(50)[] NOT NULL,
  success_probability NUMERIC(6,5) NOT NULL,
  estimated_cost NUMERIC(12,2) NOT NULL,
  expected_value_saved NUMERIC(14,2) NOT NULL,
  applied_rules JSONB NOT NULL DEFAULT '[]',  -- rule ids + effects applied
  status VARCHAR(20) NOT NULL DEFAULT 'proposed'
    CHECK (status IN ('proposed','accepted','dismissed','superseded')),
  generated_at TIMESTAMPTZ NOT NULL
)
INDEX rec_org_cust_idx ON recommendations (org_id, customer_id, generated_at DESC)

campaigns (
  id UUID PK, org_id UUID NOT NULL,
  name VARCHAR(200) NOT NULL,
  objective TEXT,
  action_id UUID NOT NULL → action_catalog,
  action_params JSONB NOT NULL DEFAULT '{}',
  cohort_filter JSONB NOT NULL,               -- serialized filter definition
  budget NUMERIC(14,2) NOT NULL,
  cost_per_customer NUMERIC(12,2) NOT NULL,
  status VARCHAR(30) NOT NULL CHECK (status IN
    ('draft','pending_approval','approved','rejected','active',
     'completed','cancelled','archived')),
  owner_id UUID NOT NULL → users,
  approver_id UUID → users,
  approval_note TEXT,
  starts_at DATE, ends_at DATE,
  observation_window_days INT NOT NULL DEFAULT 90,
  simulation_id UUID → roi_scenarios          -- provenance if created from simulator
)

campaign_members (
  id UUID PK, org_id UUID NOT NULL,
  campaign_id UUID NOT NULL → campaigns,
  customer_id UUID NOT NULL → customers,
  baseline_churn_prob NUMERIC(6,5) NOT NULL,  -- frozen at activation
  baseline_mrr NUMERIC(14,2) NOT NULL,
  contacted_at TIMESTAMPTZ,
  action_delivered_at TIMESTAMPTZ,
  outcome VARCHAR(20) NOT NULL DEFAULT 'pending'
    CHECK (outcome IN ('pending','retained','churned','excluded')),
  outcome_recorded_at TIMESTAMPTZ,
  UNIQUE (campaign_id, customer_id)
)

roi_scenarios (
  id UUID PK, org_id UUID NOT NULL,
  name VARCHAR(200) NOT NULL,
  created_by UUID NOT NULL → users,
  inputs JSONB NOT NULL,                      -- cohort, action, costs, uplift
  results JSONB NOT NULL                      -- expected/optimistic/pessimistic
)

action_effectiveness (
  id UUID PK, org_id UUID NOT NULL,
  action_id UUID NOT NULL → action_catalog,
  segment_scheme VARCHAR(20), segment_name VARCHAR(100),
  risk_band VARCHAR(20),
  attempts INT NOT NULL DEFAULT 0,
  successes INT NOT NULL DEFAULT 0,
  success_rate NUMERIC(6,5),                  -- Bayesian-smoothed
  last_updated_at TIMESTAMPTZ NOT NULL,
  UNIQUE (org_id, action_id, segment_scheme, segment_name, risk_band)
)
```

### 9.6 Platform

```sql
notifications (
  id UUID PK, org_id UUID NOT NULL, user_id UUID NOT NULL,
  type VARCHAR(50) NOT NULL,
  title VARCHAR(200) NOT NULL, body TEXT,
  link_entity_type VARCHAR(50), link_entity_id UUID,
  read_at TIMESTAMPTZ
)

audit_logs (
  id BIGSERIAL PK,                            -- append-only, sequential
  org_id UUID NOT NULL, actor_id UUID,        -- NULL for system actions
  action VARCHAR(100) NOT NULL,               -- 'campaign.approved', 'user.login'...
  entity_type VARCHAR(50), entity_id UUID,
  detail JSONB NOT NULL DEFAULT '{}',         -- before/after summary
  ip_address INET,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
INDEX audit_org_time_idx ON audit_logs (org_id, occurred_at DESC)

reports (
  id UUID PK, org_id UUID NOT NULL,
  report_type VARCHAR(30) NOT NULL CHECK (report_type IN
    ('executive','campaign','customer','board')),
  title VARCHAR(200) NOT NULL,
  generated_by UUID NOT NULL → users,
  parameters JSONB NOT NULL,
  data_as_of TIMESTAMPTZ NOT NULL,
  file_path VARCHAR(500) NOT NULL
)

org_settings (
  id UUID PK, org_id UUID UNIQUE NOT NULL,
  health_weights JSONB NOT NULL,              -- pillar → weight
  health_thresholds JSONB NOT NULL,           -- band boundaries
  risk_band_thresholds JSONB NOT NULL,
  observation_window_days INT NOT NULL DEFAULT 90,
  max_discount_pct_low_value NUMERIC(5,2) NOT NULL DEFAULT 20.0,
  copilot_enabled BOOLEAN NOT NULL DEFAULT true
)
```

### 9.7 Migrations

Alembic manages all schema changes. One migration per logical change; migrations are forward-only in shared environments; every milestone that touches schema ships its migration.

---

## 10. Entity Relationship Diagram

```
organizations ─1──────∞─ users ─1──∞─ sessions
      │                    │
      │                    └──∞─ invitations (invited_by)
      │
      ├─1──∞─ customers ─1──∞─ transactions
      │           │      ─1──∞─ usage_events
      │           │      ─1──∞─ support_tickets
      │           │      ─1──∞─ payments
      │           │      ─1──∞─ nps_responses
      │           │
      │           ├─1──∞─ feature_snapshots
      │           ├─1──∞─ health_scores
      │           ├─1──∞─ churn_predictions ──∞─1─ ml_models
      │           ├─1──∞─ clv_predictions   ──∞─1─ ml_models
      │           ├─1──∞─ segment_memberships ─∞─1─ segments
      │           ├─1──∞─ recommendations ─∞─1─ action_catalog
      │           │              │
      │           │              └─∞─1─ churn_predictions (provenance)
      │           └─1──∞─ campaign_members ─∞─1─ campaigns
      │                                          │
      │                                          ├─∞─1─ action_catalog
      │                                          └─0..1─ roi_scenarios
      ├─1──∞─ import_jobs ─1──0..1─ data_profiles
      ├─1──∞─ ml_models
      ├─1──∞─ revenue_risk_snapshots
      ├─1──∞─ business_rules
      ├─1──∞─ action_effectiveness ─∞─1─ action_catalog
      ├─1──∞─ roi_scenarios
      ├─1──∞─ notifications (→ users)
      ├─1──∞─ audit_logs
      ├─1──∞─ reports
      └─1──1─ org_settings
```

Cardinality: `1──∞` one-to-many; `∞─1` many-to-one; `1──0..1` optional one-to-one. Every entity below `organizations` also carries a direct `org_id` FK (denormalized for isolation enforcement and indexing), in addition to its natural parent FK.

---

## 11. API Design

### 11.1 Architectural Decision

Streamlit is the only client in v1.0, so RetainX does **not** run a separate HTTP API process. Instead, the **service layer is the API**: Streamlit pages call typed service methods through a thin application facade. Every service method takes an `AuthContext` and returns Pydantic DTOs — the exact contract a future FastAPI layer would expose. This keeps v1.0 simple while making REST extraction a mechanical exercise (roadmap §27).

```
Streamlit pages ──► AppFacade (per-session DI container)
                        │
                        ▼
                 Service layer (typed methods, AuthContext-guarded)
                        │
                        ▼
                 Repository layer (org-scoped queries)
                        │
                        ▼
                 PostgreSQL
```

### 11.2 Contract Conventions

- **Input:** Pydantic request models (`CreateCampaignRequest`), validated before any logic runs.
- **Output:** Pydantic response DTOs (`CampaignDTO`) — ORM entities never cross the service boundary.
- **Errors:** typed exception hierarchy (see §13.5); UI maps them to user-facing messages.
- **Auth:** every method's first parameter is `ctx: AuthContext { user_id, org_id, role, session_id }`, built from the verified JWT each request.
- **Pagination:** `Page[T] { items, total, page, page_size }` for all list endpoints.

### 11.3 Service Method Catalog (the API surface)

**AuthService**
```
register_organization(req: RegisterOrgRequest) -> AuthResult
login(req: LoginRequest) -> AuthResult                    # JWT + user DTO
logout(ctx) -> None
change_password(ctx, req) -> None
accept_invitation(req: AcceptInviteRequest) -> AuthResult
verify_session(token: str) -> AuthContext                 # raises SessionExpiredError
```

**OrganizationService**
```
get_org(ctx) -> OrganizationDTO
update_org(ctx, req) -> OrganizationDTO                   # admin
invite_user(ctx, req) -> InvitationDTO                    # admin
list_users(ctx, page) -> Page[UserDTO]
set_user_role(ctx, user_id, role) -> UserDTO              # admin
deactivate_user(ctx, user_id) -> None                     # admin
```

**ImportService**
```
create_import_job(ctx, file, entity_type, mapping) -> ImportJobDTO
validate_job(ctx, job_id) -> ValidationReportDTO
execute_job(ctx, job_id) -> ImportJobDTO
get_job(ctx, job_id) -> ImportJobDTO
list_jobs(ctx, page) -> Page[ImportJobDTO]
get_profile(ctx, job_id) -> DataProfileDTO
```

**CustomerService**
```
list_customers(ctx, filter: CustomerFilter, page) -> Page[CustomerSummaryDTO]
get_customer_360(ctx, customer_id) -> Customer360DTO      # profile+health+churn+clv+recs+campaigns+timeline
search(ctx, query) -> list[CustomerSummaryDTO]
```

**HealthService**
```
run_health_scoring(ctx) -> HealthRunResultDTO             # analyst+
get_health_distribution(ctx) -> HealthDistributionDTO
get_health_history(ctx, customer_id) -> list[HealthPointDTO]
```

**SegmentationService**
```
run_rfm(ctx) -> SegmentationRunDTO
run_value_tiers(ctx) -> SegmentationRunDTO
run_clustering(ctx, k: int | None) -> SegmentationRunDTO
list_segments(ctx, scheme) -> list[SegmentDTO]
get_segment_stats(ctx, segment_id) -> SegmentStatsDTO
```

**ChurnService**
```
train_model(ctx, req: TrainRequest) -> ModelDTO           # analyst+
promote_model(ctx, model_id) -> ModelDTO
list_models(ctx, model_type) -> list[ModelDTO]
score_all(ctx) -> ScoringRunDTO
get_prediction(ctx, customer_id) -> ChurnPredictionDTO
get_at_risk(ctx, filter, page) -> Page[AtRiskCustomerDTO] # sorted by $ at risk
```

**CLVService**
```
predict_all(ctx) -> ScoringRunDTO
get_clv(ctx, customer_id) -> CLVPredictionDTO
get_top_by_retention_value(ctx, limit) -> list[CLVRankingDTO]
```

**RevenueRiskService**
```
compute_snapshot(ctx) -> RevenueRiskDTO
get_latest(ctx) -> RevenueRiskDTO
get_trend(ctx, window_days) -> list[RevenueRiskDTO]
get_breakdown(ctx, dimension) -> BreakdownDTO             # region|product|segment|band
```

**RootCauseService**
```
get_customer_causes(ctx, customer_id) -> list[RootCauseDTO]
get_org_drivers(ctx, filter) -> list[DriverAggregateDTO>
```

**RecommendationService**
```
generate_for_customer(ctx, customer_id) -> list[RecommendationDTO]
generate_batch(ctx, filter) -> RecommendationRunDTO
accept(ctx, recommendation_id) -> RecommendationDTO
dismiss(ctx, recommendation_id, reason) -> RecommendationDTO
```

**BusinessRuleService**
```
list_rules(ctx) -> list[BusinessRuleDTO]
create_rule(ctx, req) -> BusinessRuleDTO                  # admin
update_rule / toggle_rule / delete_rule                   # admin
evaluate(ctx, candidate: RecommendationCandidate) -> RuleEvaluationResult   # internal
```

**CampaignService**
```
create_campaign(ctx, req) -> CampaignDTO
submit_for_approval(ctx, campaign_id) -> CampaignDTO
approve(ctx, campaign_id, note) -> CampaignDTO            # executive/admin
reject(ctx, campaign_id, note) -> CampaignDTO
activate(ctx, campaign_id) -> CampaignDTO                 # freezes member baselines
record_contact(ctx, member_id) -> CampaignMemberDTO
record_outcome(ctx, member_id, outcome) -> CampaignMemberDTO
import_outcomes(ctx, campaign_id, file) -> ImportJobDTO
get_performance(ctx, campaign_id) -> CampaignPerformanceDTO
list_campaigns(ctx, filter, page) -> Page[CampaignDTO]
```

**ROISimulatorService**
```
simulate(ctx, req: ScenarioRequest) -> ScenarioResultDTO
save_scenario(ctx, req, result) -> ScenarioDTO
list_scenarios(ctx) -> list[ScenarioDTO]
compare(ctx, scenario_ids) -> ScenarioComparisonDTO
to_campaign(ctx, scenario_id) -> CampaignDTO              # draft
```

**CopilotService**
```
ask(ctx, question: str) -> CopilotAnswerDTO   # answer, citations[], confidence, or CannotAnswer
list_supported_questions(ctx) -> list[str]
```

**NotificationService / ReportService / AuditService / SettingsService**
```
list_notifications(ctx, unread_only, page) / mark_read(ctx, ids)
generate_report(ctx, req: ReportRequest) -> ReportDTO ; list_reports(ctx, page)
list_audit_logs(ctx, filter, page) -> Page[AuditLogDTO]   # admin
get_org_settings(ctx) / update_org_settings(ctx, req)     # admin
```

### 11.4 Idempotency & Concurrency

- Import execution and batch scoring are idempotent per job id (re-running a `completed` job is a no-op).
- Campaign activation freezes member baselines exactly once (guarded by status transition).
- Status transitions are enforced by a single state-machine helper per aggregate; illegal transitions raise `InvalidStateTransitionError`.

---

## 12. Folder Structure

Feature-first inside a clean-architecture skeleton. Dependencies point inward only: `ui → application → domain`, with `infrastructure` implementing domain-defined interfaces.

```
retainx/
├── docs/
│   ├── ARCHITECTURE.md
│   ├── runbooks/                      # backup/restore, deploy, incident
│   └── adr/                           # architecture decision records
├── src/retainx/
│   ├── config/
│   │   ├── settings.py                # Pydantic BaseSettings (env-driven)
│   │   └── logging_config.py
│   ├── core/                          # cross-cutting, dependency-free
│   │   ├── exceptions.py              # typed exception hierarchy
│   │   ├── auth_context.py            # AuthContext dataclass
│   │   ├── pagination.py              # Page[T]
│   │   ├── state_machine.py           # generic status-transition helper
│   │   ├── result_types.py
│   │   └── time.py                    # clock abstraction (testability)
│   ├── domain/                        # entities, value objects, interfaces
│   │   ├── entities/                  # SQLAlchemy models (one file per aggregate)
│   │   │   ├── organization.py, user.py, customer.py, events.py,
│   │   │   ├── imports.py, analytics.py, ml.py, actions.py,
│   │   │   └── platform.py
│   │   ├── enums.py                   # Role, RiskBand, CampaignStatus, ...
│   │   └── interfaces/                # Protocol classes for repos & gateways
│   │       ├── repositories.py
│   │       └── gateways.py            # model store, file store, pdf renderer
│   ├── infrastructure/
│   │   ├── db/
│   │   │   ├── engine.py, session.py  # session factory, unit of work
│   │   │   └── migrations/            # alembic
│   │   ├── repositories/              # one module per aggregate
│   │   │   ├── base.py                # OrgScopedRepository[T]
│   │   │   ├── user_repo.py, customer_repo.py, event_repo.py,
│   │   │   ├── import_repo.py, analytics_repo.py, model_repo.py,
│   │   │   ├── prediction_repo.py, segment_repo.py, action_repo.py,
│   │   │   ├── campaign_repo.py, rule_repo.py, audit_repo.py, ...
│   │   ├── model_store.py             # joblib artifacts on volume, org-partitioned
│   │   ├── file_store.py              # uploads, error reports, report PDFs
│   │   └── pdf/                       # report rendering (reportlab/weasyprint)
│   ├── features/                      # application layer, feature-first
│   │   ├── auth/          service.py  schemas.py
│   │   ├── organization/  service.py  schemas.py
│   │   ├── imports/       service.py  schemas.py  validators.py  mapping.py
│   │   ├── profiling/     service.py  schemas.py
│   │   ├── feature_engineering/
│   │   │   ├── registry.py            # THE single feature definition source
│   │   │   ├── service.py  schemas.py
│   │   ├── health/        service.py  schemas.py  scoring.py
│   │   ├── segmentation/  service.py  schemas.py  rfm.py  clustering.py
│   │   ├── churn/         service.py  schemas.py  training.py  scoring.py
│   │   ├── clv/           service.py  schemas.py  training.py  heuristics.py
│   │   ├── revenue_risk/  service.py  schemas.py
│   │   ├── root_cause/    service.py  schemas.py  taxonomy.py
│   │   ├── recommendations/ service.py schemas.py  ranking.py
│   │   ├── rules/         service.py  schemas.py  evaluator.py
│   │   ├── campaigns/     service.py  schemas.py  lifecycle.py
│   │   ├── roi/           service.py  schemas.py  simulator.py
│   │   ├── learning/      service.py  schemas.py  effectiveness.py
│   │   ├── copilot/       service.py  schemas.py  intents.py  resolvers.py
│   │   ├── notifications/ service.py  schemas.py
│   │   ├── reports/       service.py  schemas.py  templates/
│   │   ├── audit/         service.py  schemas.py
│   │   └── settings/      service.py  schemas.py
│   ├── ml/                            # shared ML plumbing (no feature logic)
│   │   ├── pipeline.py                # train/evaluate/calibrate orchestration
│   │   ├── evaluation.py              # metrics, calibration curves
│   │   ├── explain.py                 # SHAP computation helpers
│   │   └── registry.py                # model registry operations
│   ├── app/                           # composition root
│   │   ├── container.py               # DI container: wires repos → services
│   │   └── facade.py                  # AppFacade used by UI
│   └── observability/
│       ├── logging.py                 # structlog setup, context binding
│       ├── metrics.py                 # counters/timers
│       └── health.py                  # liveness/readiness checks
├── ui/                                # Streamlit — presentation only
│   ├── Home.py
│   ├── pages/
│   │   ├── 01_Executive_Dashboard.py, 02_Analyst_Dashboard.py,
│   │   ├── 03_Customers.py, 04_Customer_360.py, 05_Import.py,
│   │   ├── 06_Segments.py, 07_Models.py, 08_Campaigns.py,
│   │   ├── 09_ROI_Simulator.py, 10_Copilot.py, 11_Reports.py,
│   │   ├── 12_Notifications.py, 13_Audit_Logs.py, 14_Settings.py
│   ├── components/                    # reusable widgets: charts, tables, cards
│   ├── auth_gate.py                   # session verification + role gating
│   └── theme/                         # branding, CSS
├── tests/
│   ├── unit/                          # mirrors src structure
│   ├── integration/                   # real Postgres (testcontainers/compose)
│   ├── ml/                            # model-quality regression tests
│   ├── security/                      # tenant isolation, RBAC matrix tests
│   ├── performance/
│   ├── factories/                     # test data builders
│   └── conftest.py
├── scripts/
│   ├── seed_demo_data.py              # realistic demo org generator
│   └── backup.sh / restore.sh
├── docker/
│   ├── Dockerfile
│   └── entrypoint.sh                  # migrate → launch
├── docker-compose.yml
├── docker-compose.prod.yml
├── pyproject.toml                     # deps, black, ruff, mypy, pytest config
├── alembic.ini
├── .env.example
└── README.md
```

Import rules (enforced by Ruff `flake8-tidy-imports` bans + review):
- `ui/` imports only `app.facade` and `features/*/schemas` (DTOs) — never repositories or entities.
- `features/*` import `domain`, `core`, and repository **interfaces** — never `infrastructure` concretions and never other features' services except via the container.
- `infrastructure/` implements `domain.interfaces`; never imports `features` or `ui`.

---

## 13. Service Layer Design

### 13.1 Responsibilities

Services own **all business logic**: validation beyond schema shape, authorization, orchestration across repositories, transaction boundaries, domain events (notifications, audit), and DTO mapping. Repositories never contain business rules; UI never contains logic beyond presentation.

### 13.2 Anatomy of a Service

```
class CampaignService:
    def __init__(self,
                 campaigns: CampaignRepository,       # Protocol, injected
                 customers: CustomerRepository,
                 rules: BusinessRuleService,
                 audit: AuditService,
                 notifier: NotificationService,
                 uow: UnitOfWork,
                 clock: Clock): ...
```

Every public method follows the same skeleton:

1. **Authorize** — `require_role(ctx, {Role.CAMPAIGN_MANAGER, Role.ADMIN})`; raises `PermissionDeniedError`.
2. **Validate** — Pydantic request already schema-valid; service checks invariants (budget > 0, cohort non-empty, state transition legal).
3. **Execute** — inside a Unit of Work (one transaction per use case).
4. **Record** — audit entry + notifications as part of the same transaction.
5. **Return DTO** — never an ORM entity.

### 13.3 Dependency Injection

A lightweight hand-rolled container in `app/container.py` (no framework):

- **Composition root only** — the only place concrete repositories meet services.
- Per-Streamlit-session facade; per-request (per-interaction) DB session/UoW.
- Test wiring swaps repository Protocols for fakes or uses the integration container against real Postgres.

### 13.4 Transaction Strategy

- `UnitOfWork` context manager wraps each service use case: commit on success, rollback on any exception.
- Long-running jobs (import, training, batch scoring) commit in batches (e.g., 1 000 rows) with job-status checkpoints, so failure never leaves partial silent state — the job record always tells the truth.

### 13.5 Exception Hierarchy

```
RetainXError
├── AuthError
│   ├── InvalidCredentialsError
│   ├── SessionExpiredError
│   └── AccountLockedError
├── PermissionDeniedError
├── TenantIsolationError          # cross-org access attempt — always audit-logged
├── ValidationError               # domain-level (beyond schema)
├── NotFoundError
├── InvalidStateTransitionError
├── ImportError_
│   ├── UnsupportedFileError
│   └── ValidationThresholdExceededError
├── MLError
│   ├── InsufficientDataError
│   ├── ModelQualityBelowFloorError
│   └── NoProductionModelError
└── CopilotCannotAnswerError      # carries "what data would be needed"
```

The UI has one central handler mapping exception types → user-facing messages; stack traces never reach the browser.

---

## 14. Repository Layer Design

### 14.1 Pattern

One repository per aggregate, defined as a `Protocol` in `domain/interfaces/repositories.py` and implemented with SQLAlchemy 2.0 (typed `select()` style) in `infrastructure/repositories/`.

### 14.2 Org Scoping — the Load-Bearing Wall

`OrgScopedRepository[T]` is the mandatory base for every tenant-owned aggregate:

- **Every** method signature takes `org_id` as its first parameter — there is no way to call a query without it.
- The base class appends `WHERE org_id = :org_id` to every statement it builds; subclass query helpers compose on top of an already-scoped selectable.
- `get_by_id(org_id, id)` returns `None` (→ `NotFoundError` in the service) for rows existing in another org — existence is never leaked.
- Writes stamp `org_id` from the parameter, never from client-supplied payloads.
- A dedicated security test suite (§20) attempts cross-org reads/writes through every repository method and asserts isolation.

### 14.3 Interface Sketch

```
class CustomerRepository(Protocol):
    def get(self, org_id: UUID, customer_id: UUID) -> Customer | None: ...
    def get_by_external_id(self, org_id: UUID, ext_id: str) -> Customer | None: ...
    def search(self, org_id: UUID, f: CustomerFilter, page: PageRequest) -> Page[Customer]: ...
    def upsert_batch(self, org_id: UUID, rows: Sequence[CustomerUpsert]) -> UpsertResult: ...
    def count_by_status(self, org_id: UUID) -> Mapping[str, int]: ...
```

### 14.4 Query Principles

- No N+1: list views use explicit joins/`selectinload`; aggregate dashboards use single grouped queries.
- Heavy analytics (revenue-at-risk breakdowns, driver aggregation) run as SQL aggregations, not Pandas loops over full tables; Pandas is used for ML feature matrices only.
- "Latest per customer" reads (current health, current prediction) use `DISTINCT ON (customer_id) ... ORDER BY customer_id, computed_at DESC` backed by the composite indexes in §9.
- Repositories return entities or narrow read-model rows; mapping to DTOs happens in services.

---

## 15. ML Pipeline

### 15.1 Overview

```
 Raw entities ──► Feature Registry ──► Feature snapshot (versioned)
                                            │
              ┌─────────────────────────────┼──────────────────────────┐
              ▼                             ▼                          ▼
      Churn training                 CLV training                Clustering
  (XGBoost + LogReg baseline)   (GB regressor / heuristic)       (K-Means)
              │                             │                          │
       Calibration (isotonic)               │                          │
              ▼                             ▼                          ▼
        Evaluation gate ──fail──► stays in staging
              │ pass + human promotion
              ▼
      Model Registry (org-scoped, versioned, artifact on volume)
              │
              ▼
        Batch scoring ──► predictions + SHAP + reason codes ──► DB
              │
              ▼
   Revenue-at-risk snapshot · Recommendations · Dashboards
              ▲
              └────── Closed-loop outcomes become labels ──► retraining
```

### 15.2 Feature Registry (single source of truth)

`features/feature_engineering/registry.py` declares every feature once — name, dtype, description, computation function, required source entities. Training and inference both consume the registry; there is no second implementation anywhere. v1 feature set (`fs_v1`), ~25 features:

- **RFM:** recency_days, frequency_90d/365d, monetary_90d/365d, avg_order_value
- **Tenure/contract:** tenure_months, months_to_contract_end, mrr, plan_tier_encoded
- **Usage:** usage_events_30d, usage_slope_90d (linear-fit slope), days_since_last_login, active_days_ratio_30d
- **Support:** tickets_90d, open_ticket_count, complaint_count_180d, avg_resolution_hours, negative_sentiment_ratio
- **Payments:** late_payment_count_365d, failed_payment_count_365d, avg_days_late
- **Commercial events:** refund_amount_365d, downgrade_count_365d, upgrade_count_365d
- **Voice:** last_nps, nps_trend

### 15.3 Labeling

- Primary label: `customers.status = 'churned'` with `churned_at` inside the label window.
- Training rows are built **as-of**: features computed from data strictly before the observation cutoff, label from the following window (prevents leakage).
- Closed-loop outcomes (`campaign_members.outcome`) append labeled rows with the campaign action as a feature-excluded attribute (kept for future uplift modeling, excluded from v1 churn features to avoid treatment leakage).

### 15.4 Training Protocol (churn)

1. Assemble as-of dataset; assert minimum viable size (default ≥ 500 rows, ≥ 50 positives) else `InsufficientDataError`.
2. Stratified time-aware split: train / validation / holdout (60/20/20).
3. Train Logistic Regression baseline + XGBoost with small randomized hyperparameter search on validation.
4. Calibrate best model (isotonic if ≥ 1 000 val rows, else Platt).
5. Evaluate on holdout: ROC-AUC, PR-AUC, Brier score, calibration bins, precision@top-decile.
6. **Quality gate:** AUC ≥ 0.65 and Brier better than base-rate — else model stays `staging` with warning.
7. Register: metrics, hyperparameters, feature_set_version, training_data_hash (SHA-256 of sorted row ids + cutoff), artifact via joblib to org-partitioned volume path.
8. Promotion to `production` is an explicit human action; partial unique index guarantees exactly one production model per org per type.

> **Implementation note (M7 — ADR-0008):** scikit-learn and XGBoost cannot be imported in the supported runtime (native OpenMP init hangs the process), so this protocol is realized by a self-contained, deterministic **numpy** stack in `retainx/ml/` — `LogisticRegression` (baseline) and a numpy `GradientBoostedTrees` (the primary, in the XGBoost slot, stored as algorithm `gradient_boosted_trees`), isotonic/Platt calibration, and the full metric set — with joblib persistence unchanged. The label window uses explicit censoring (rows whose window has not fully elapsed are dropped), and the split prioritizes temporal ordering over stratification. Milestone 7 delivers steps 1–8 (training + registry + promotion); §15.5 scoring is Milestone 8.

### 15.5 Scoring Protocol

- Batch scoring loads the production model, computes fresh feature snapshots, predicts calibrated probabilities.
- **Confidence** = f(calibration-bin sample support, feature completeness for that customer); surfaced as 0–1.
- **SHAP:** TreeExplainer on XGBoost; top-6 signed contributions stored per prediction.
- **Reason codes:** deterministic mapping table SHAP-feature → business taxonomy (e.g., `usage_slope_90d↓ → usage_decline`; `complaint_count↑ → complaint_volume`), defined once in `root_cause/taxonomy.py`.
- Risk bands from calibrated probability using org-configurable thresholds (defaults: low < 0.25 ≤ medium < 0.50 ≤ high < 0.75 ≤ critical).
- Cold start (no production model): heuristic risk = inverted normalized health score, flagged `method='heuristic'` everywhere it is displayed.

> **Implementation note (M8 — ADR-0009):** scoring loads the production model and scores customers **exclusively from their latest stored `FeatureSnapshot`s** — features are never recomputed at inference — after verifying feature-set version compatibility. Predictions are append-only history; each row denormalizes model + feature-set version and references the exact snapshot scored, so it is a self-describing, reproducible record. A batch run is deterministic and idempotent (unchanged customers are skipped; a newer snapshot re-scores). Milestone 8 delivers probability, predicted class, fixed-threshold risk bands, the versioned `churn_predictions` store, batch + per-customer scoring, and the risk dashboard. **Confidence, SHAP top-N, reason codes, and the heuristic cold-start fallback are deferred to M9 (root cause)** — that milestone's remit; org-configurable band thresholds are also deferred.

### 15.6 CLV Pipeline

- Primary: gradient-boosted regressor on the same registry features predicting 12-month forward revenue (trained as-of, like churn).
- Fallback heuristic (cold start): `expected_lifespan = 1 / max(churn_prob_monthly, ε)`, `CLV = mrr × min(expected_lifespan, horizon) × margin`.
- `retention_value = CLV × churn_probability` — the dollar value of saving this customer; this is the ranking currency across the entire product.

### 15.7 Reproducibility & Governance

- Fixed random seeds recorded in hyperparameters; training_data_hash enables exact audit of what a model saw.
- Models are never deleted — `archived` only. Every prediction row references its model id forever.
- ML regression tests (§20) pin a seeded synthetic dataset and assert metric floors and SHAP determinism.

---

## 16. Recommendation Engine Design

### 16.1 Pipeline

```
ChurnPrediction (prob, reason_codes, confidence)
        │
        ▼
1. CANDIDATE GENERATION
   reason_code → action affinity map (taxonomy-driven):
     usage_decline      → education_campaign, free_trial, dedicated_manager
     complaint_volume   → priority_support, phone_call, dedicated_manager
     late_payments      → payment_plan_call, discount(small)
     price_increase     → discount, loyalty_program, premium_value_review
     low_engagement     → email, education_campaign, loyalty_program
     downgrade          → premium_upgrade_offer, dedicated_manager
        │
        ▼
2. SCORING  (per candidate action a, customer c)
   success_prob(a, c) = Bayesian-smoothed rate from action_effectiveness
                        (action × segment × risk_band), prior = catalog default
   expected_value_saved = retention_value(c) × success_prob(a, c)
   expected_net        = expected_value_saved − estimated_cost(a, c)
        │
        ▼
3. BUSINESS RULES FILTER (BusinessRuleService.evaluate)
   block / cap_discount / require_approval / force_escalate
   → every applied rule recorded on the recommendation
        │
        ▼
4. RANKING
   sort by expected_net desc; tie-break success_prob desc, cost asc
   keep top N (default 3); rationale text assembled from
   reason codes + effectiveness evidence
        │
        ▼
5. PERSIST as `proposed`; CSM accepts/dismisses; accepted → campaign flow
```

### 16.2 Closed-Loop Update

On campaign outcome recording: `action_effectiveness.attempts += 1`, `successes += retained`, `success_rate = (successes + α) / (attempts + α + β)` with Beta prior (α, β) from the catalog default — small samples regress to the prior, large samples dominate it. Next recommendation run automatically reflects learned rates. Effectiveness rows are per org: organizations never learn from each other's data.

### 16.3 Copilot Grounding (related engine)

The Copilot is deliberately **not** a free-form LLM in v1.0. Pipeline: normalize question → intent classification (keyword/pattern matcher over a fixed intent registry) → slot extraction (segment, region, time window, metric) → metric resolver executes typed service reads → answer template rendered with real numbers + citation block (`metric`, `as_of`, `model_version`). Anything outside the registry returns `CopilotCannotAnswerError` rendered as an honest "I can't answer that from available data." This guarantees FR-COP-03 (zero hallucination) structurally, not by prompt-engineering hope. An LLM layer over the same resolvers is roadmap (§27).

---

## 17. Security Architecture

### 17.1 Authentication

- bcrypt (cost 12) password hashing; constant-time verification.
- JWT HS256, secret from environment (min 256-bit), claims: `sub` (user_id), `org` (org_id), `role`, `sid` (session id), `iat`, `exp`.
- JWT is paired with a **server-side session row** — logout, deactivation, and password change revoke the session; every request verifies both signature and session validity (revocation beats stateless-only JWT).
- Idle timeout via `last_seen_at` sliding check; absolute expiry via `expires_at`.
- Rate limiting: per-account failed-login counter with lockout window; per-IP upload throttling.

### 17.2 Authorization

- Single `require_role(ctx, allowed)` / `require_permission(ctx, perm)` guard used by every service method — authorization lives in the service layer; UI role-gating is cosmetic convenience only.
- Deny-by-default: unmapped role/action combinations are denied.

### 17.3 Permission Matrix

| Capability | Admin | Executive | Analyst | Campaign Mgr | Read-only |
|---|---|---|---|---|---|
| Manage org, users, settings, rules | ✔ | — | — | — | — |
| View dashboards / customer 360 / reports | ✔ | ✔ | ✔ | ✔ | ✔ |
| Import data | ✔ | — | ✔ | — | — |
| Train / promote models | ✔ | — | ✔ | — | — |
| Run scoring / health / segmentation | ✔ | — | ✔ | — | — |
| Generate recommendations | ✔ | — | ✔ | ✔ | — |
| Create / edit campaigns, record outcomes | ✔ | — | — | ✔ | — |
| Approve campaigns | ✔ | ✔ | — | — | — |
| ROI simulator | ✔ | ✔ | ✔ | ✔ | — |
| Copilot | ✔ | ✔ | ✔ | ✔ | ✔ |
| Generate reports | ✔ | ✔ | ✔ | ✔ | — |
| View audit logs | ✔ | — | — | — | — |

### 17.4 Input & Upload Security

- All external input passes Pydantic validation; string length caps; enum whitelists.
- Uploads: extension + MIME sniff whitelist (csv/xlsx), 50 MB cap, stored outside web root under randomized names, parsed with hardened readers (no formula evaluation on xlsx), never executed.
- SQL injection: SQLAlchemy bound parameters exclusively; zero string-built SQL.
- Secrets only via environment; `.env` git-ignored; `.env.example` documents every variable.

### 17.5 Audit

Every mutating service method and every auth event writes an audit row in the same transaction. Denied actions and failed logins are the exception: their use-case transaction rolls back, so their audit rows are written through a detached short-lived transaction (ADR-0003). Audit is append-only (no update/delete paths exist in code; UPDATE/DELETE are revoked on `audit_logs` at the database level).

---

## 18. Multi-Tenant Design

**Model:** shared database, shared schema, row-level isolation by `org_id` — right-sized for v1.0 scale (NFR-05) and operationally simple.

Defense in depth, four layers:

1. **AuthContext** — `org_id` comes only from the verified JWT/session, never from client input. No service method accepts an org_id parameter from the UI.
2. **Repository enforcement** — `OrgScopedRepository` makes unscoped queries unrepresentable (§14.2). Cross-aggregate joins always join through org-scoped selectables.
3. **PostgreSQL Row-Level Security** — `ENABLE` + `FORCE ROW LEVEL SECURITY` with an org-isolation policy on every business-data tenant table (customers, the five event tables, import_jobs, data_profiles as of M3), keyed to `nullif(current_setting('app.current_org', true), '')::uuid` — which **fails closed** when the GUC is unset — set per transaction by `UnitOfWork.bind_org()`. Even a buggy query cannot cross tenants. **The application must connect as a non-superuser, non-`BYPASSRLS` role in production**, because superusers bypass RLS even under `FORCE` (ADR-0004). Identity tables (users, sessions, invitations) are exempt by design: login, session verification, and invitation acceptance are pre-authentication flows where the org is unknowable until the row is found; these lookups are keyed by unguessable credentials and named `*_global` in the repository protocols (ADR-0003).
4. **Test enforcement** — the tenant-isolation test suite creates two orgs, exercises every repository method and every service read path from org A against org B's ids, and asserts `NotFoundError`/empty results. This suite is a merge blocker.

Additional isolation surfaces: model artifacts stored under `/{org_id}/...` paths; report/error files likewise; notifications, Copilot resolvers, and exports all flow through org-scoped services. Attempted cross-tenant access raises `TenantIsolationError` and is audit-logged with severity `security`.

Tenant lifecycle: org deactivation blocks all logins; org deletion (admin-of-platform action, roadmap) is a documented runbook, not a UI button, in v1.0.

---

## 19. Deployment Architecture

### 19.1 Topology (v1.0)

```
                ┌─────────────────────────────────────────┐
                │  Docker host                            │
                │  ┌───────────────┐  ┌────────────────┐  │
   HTTPS ──────►│  │ retainx-app   │  │ retainx-db     │  │
 (reverse proxy │  │ Streamlit +   │──│ PostgreSQL 16  │  │
  e.g. Caddy/   │  │ services       │  │                │  │
  nginx, TLS)   │  └──────┬────────┘  └───────┬────────┘  │
                │         │                   │           │
                │   volumes: models/,     volume: pgdata  │
                │   uploads/, reports/                    │
                └─────────────────────────────────────────┘
```

- **Image:** multi-stage Dockerfile (builder installs deps with pip-tools-locked requirements; slim runtime layer; non-root user).
- **Entrypoint:** wait-for-db → `alembic upgrade head` → launch Streamlit.
- **Compose files:** `docker-compose.yml` (dev: bind mounts, debug logging) and `docker-compose.prod.yml` (pinned image, restart policies, resource limits, JSON logs).
- **Configuration:** 12-factor via env vars — `DATABASE_URL`, `JWT_SECRET`, `SESSION_IDLE_MINUTES`, `LOG_LEVEL`, `UPLOAD_MAX_MB`, feature flags. Validated at boot by Pydantic settings; boot fails fast on missing/invalid config.
- **Jobs:** import/training/scoring run in background threads with DB-tracked job state (v1.0); the job abstraction is queue-ready so a worker container (RQ/Celery) can be added without service changes (roadmap).
- **Backups:** nightly `pg_dump` via cron sidecar or host cron; volumes for artifacts included in backup runbook; restore procedure documented and rehearsed in `docs/runbooks/`.
- **Health:** Streamlit `/healthz` route (via `st` server health) + `scripts`-level readiness check (DB reachable, migrations current, model store writable) consumed by compose healthchecks.

### 19.2 Environments

| Env | Purpose | Data | Config |
|---|---|---|---|
| dev | local development | seeded demo data | `.env`, debug logs |
| test | CI | ephemeral Postgres container | CI secrets |
| prod | customer-facing | real data, backed up | injected env, JSON logs |

---

## 20. Testing Strategy

### 20.1 Test Pyramid

| Layer | Scope | Infrastructure | Target |
|---|---|---|---|
| **Unit** | services with fake repositories; pure engines (health scoring, RFM, rules evaluator, ROI math, reason mapping, state machines) | none | fast (< 30 s suite), the bulk of tests |
| **Repository/Integration** | every repository against real PostgreSQL; migrations; UoW semantics; RLS policies | Postgres test container | full CRUD + query coverage |
| **Security** | tenant isolation suite (§18 layer 4); full RBAC matrix (every role × every guarded method); session expiry/revocation; upload hardening | Postgres container | merge blocker, 100% of guarded methods |
| **ML** | pipeline on seeded synthetic data: metric floors (AUC ≥ 0.80 on synthetic), calibration sanity, SHAP determinism, leakage guard (as-of assembly), cold-start fallback | none (in-memory + tmp artifacts) | regression-pinned |
| **API/Service contract** | facade-level use-case flows: import → score → recommend → campaign → outcome → effectiveness update (the closed loop, end to end) | Postgres container | every UC in §7 has at least one flow test |
| **Performance** | import throughput, batch scoring throughput, dashboard query timings at seeded 100k customers | Postgres container, marked `slow`, nightly | NFR-01/02/03 assertions |

### 20.2 Practices

- `tests/factories/` provides builders (`an_org()`, `a_customer(mrr=500).churned()`) — no fixture sprawl, no shared mutable fixtures.
- Deterministic clock and RNG injected everywhere time/randomness matters.
- Coverage gates in CI: ≥ 85% services+repositories, ≥ 70% overall (NFR-14). Coverage is a floor, not the goal — every bug fix adds a regression test.
- Each milestone (§28) defines explicit test exit criteria; a milestone is "done" only when its tests pass in CI.

---

## 21. Development Standards

- **Workflow:** trunk-based with short-lived feature branches; PRs require green CI (format, lint, types, tests) + review. Conventional Commits (`feat:`, `fix:`, `refactor:`...).
- **CI pipeline order:** Black --check → Ruff → MyPy (strict) → unit → integration/security → coverage gate → image build.
- **ADRs:** every significant decision (and every deviation from this document) gets an ADR in `docs/adr/`; this document is updated in the same PR.
- **Definition of Done:** code + tests + types + docs (docstrings, ADR if needed) + migration (if schema) + audit/log coverage for new mutations + demo-able behind the UI.
- **No placeholders:** `TODO`, `pass`-bodied functions, hardcoded fake data, and commented-out code do not merge. Feature flags gate incomplete surfaces instead.
- **Dependencies:** pinned via lock file; additions require justification in the PR description.

## 22. Coding Standards

- **Python ≥ 3.12**, `from __future__` not needed; full type hints, MyPy `strict` on `src/`.
- **Formatting:** Black (line length 100). **Linting:** Ruff with `E,F,W,I,N,UP,B,SIM,TID,PL` families; `flake8-tidy-imports` enforces the layer import bans (§12).
- **Naming:** modules/functions `snake_case`; classes `PascalCase`; constants `UPPER_SNAKE`; DTOs suffixed `DTO`/`Request`/`Result`; repositories suffixed `Repository`.
- **Structure:** small pure functions for engine math (health, ROI, ranking) — trivially unit-testable; services orchestrate, engines compute, repositories persist.
- **Docstrings:** Google style on all public services, engines, and non-obvious functions; comments explain *constraints*, not restate code.
- **Errors:** raise typed exceptions from §13.5; never bare `except`; never return error strings.
- **Data:** Pydantic v2 models at all boundaries; `Decimal` for money (never float); UTC everywhere, org timezone applied only at render.
- **No duplicate logic:** feature definitions only in the registry; reason taxonomy only in `taxonomy.py`; thresholds only in settings; state transitions only in the state-machine helper.

## 23. Logging Strategy

- **Library:** `structlog` over stdlib logging; JSON in prod, pretty console in dev.
- **Context binding:** every request/interaction binds `request_id`, `org_id`, `user_id`, `session_id`; background jobs bind `job_id`, `job_type`. All log lines inherit them.
- **Levels:** DEBUG (dev-only detail) / INFO (use-case start/finish with duration) / WARNING (quality-gate failures, rule blocks, near-limits) / ERROR (handled failures with context) / CRITICAL (isolation violations, data-corruption guards).
- **Never logged:** passwords, hashes, JWTs, full PII rows; customer identifiers are logged as UUIDs only.
- **Job logging:** long jobs emit progress checkpoints (rows processed, batch commits) so a stalled job is diagnosable from logs alone.
- **Retention:** stdout → Docker json-file driver with rotation (10 MB × 5); shippable to a collector later without code change.

## 24. Monitoring Strategy

- **Health:** compose healthchecks on app (readiness script: DB ping, migration head, volume writable) and DB (`pg_isready`); restart-on-unhealthy.
- **Metrics (v1.0, lightweight):** in-app metrics module counts logins, imports, scoring runs, prediction latency, Copilot answer/cannot-answer ratio, rule blocks; persisted to a metrics table and surfaced on an Admin "System Health" panel. Prometheus export is roadmap.
- **ML monitoring:** each scoring run records score distribution stats (mean, deciles) and feature drift (PSI vs. training snapshot); PSI > 0.2 raises a "retraining recommended" notification; realized outcome vs. predicted probability tracked per model as live calibration.
- **Error reporting:** central exception handler logs with fingerprints; optional Sentry DSN hook behind config flag.
- **Alerting (v1.0):** admin notifications for failed imports, failed training, drift threshold, backup failure (cron exit code).

---

## 25. Risk Analysis

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | Customer data too sparse/dirty for useful models | High | High | Validation + profiling before modeling; minimum-data gates with honest UX; heuristic fallbacks so product is useful pre-ML |
| R2 | Tenant isolation defect | Low | Critical | 4-layer defense (§18) incl. Postgres RLS; blocking test suite; `TenantIsolationError` telemetry |
| R3 | Miscalibrated probabilities → wrong dollar figures → lost exec trust | Medium | High | Mandatory calibration step; live calibration tracking (§24); confidence surfaced in UI; three-band ROI estimates |
| R4 | Streamlit limits (session model, concurrency, long jobs) | Medium | Medium | Logic lives entirely below the facade; background-thread jobs with DB state; REST extraction path pre-designed (§11.1) |
| R5 | Closed-loop bias (no control group → inflated lift) | Medium | Medium | v1.0 reports "retention vs. baseline expectation" with explicit caveat; holdout/control cohorts on roadmap; Bayesian smoothing prevents small-sample overconfidence |
| R6 | Feature-logic drift between training and serving | Medium | High | Single feature registry (§15.2); leakage-guard tests; feature_set_version pinned to every model and prediction |
| R7 | Long-running jobs in-process die with the container | Medium | Medium | Batch-checkpointed jobs, resumable by job id; queue-ready abstraction |
| R8 | Scope creep across 26 modules | High | Medium | Strict milestone gating (§28); MoSCoW priorities; features behind flags |
| R9 | PDF/report rendering complexity | Low | Low | Single rendering gateway interface; template-driven; report content reuses existing DTOs |
| R10 | Single-node deployment as adoption grows | Medium | Medium | Stateless app (state in DB/volumes); scale-out path documented in roadmap |
| R11 | Copilot expectation gap ("it's not ChatGPT") | Medium | Low | Supported-questions list in UI; honest cannot-answer responses; LLM layer on roadmap |
| R12 | Windows/OneDrive dev environment friction (file locking, path length) | Medium | Low | Docker-first dev loop; repo path normalization; CI on Linux |

## 26. Assumptions

1. Customers arrive via file import in v1.0; no live source-system connectivity is required for launch.
2. Each organization's data includes (or can be mapped to) at minimum: customer identity, revenue (MRR or transactions), and either a churn flag or enough history to derive one.
3. "Churn" is definable per org as status change or contract non-renewal; the observation window (default 90 days) is org-configurable.
4. Campaign execution (sending the email, making the call) happens outside RetainX; users faithfully record outcomes (UI friction for this is minimized; bulk outcome import supported).
5. Single Postgres instance with volumes satisfies v1.0 scale (NFR-05); no read replicas needed yet.
6. Users access RetainX from modern desktop browsers; no offline mode.
7. One currency per organization; cross-currency consolidation is out of scope for v1.0.
8. The platform operator (us) handles org provisioning disputes and deletion requests via runbook in v1.0.
9. Anonymized/aggregate cross-org benchmarking is explicitly not performed — isolation is absolute.
10. English-only UI in v1.0; i18n scaffolding not required.

## 27. Future Roadmap

**Horizon 1 (post-v1.0, ~1–2 quarters)**
- REST API extraction (FastAPI) over the existing service layer; public API keys per org
- CRM/billing connectors: Salesforce, HubSpot, Stripe (scheduled sync)
- Dedicated worker container (RQ/Celery) for jobs; email delivery for notifications
- Campaign control groups & statistically sound uplift measurement
- SSO (SAML/OIDC), SCIM provisioning

**Horizon 2 (~2–4 quarters)**
- LLM-powered Copilot layered over the grounded resolvers (numbers still only from resolvers; LLM handles language, never arithmetic)
- Uplift modeling (who is *persuadable*, not just who is at risk)
- Real-time event ingestion (webhooks/CDC) and near-real-time health updates
- Prometheus/Grafana observability stack; SLO dashboards
- Kubernetes deployment, horizontal scaling, managed Postgres

**Horizon 3 (4+ quarters)**
- Multi-currency consolidation and FX handling
- Expansion-revenue intelligence (cross-sell/upsell recommendations)
- Industry benchmark packs (opt-in, differential-privacy aggregation)
- Native email/SMS campaign execution with A/B testing
- Marketplace of action playbooks

---

## 28. Milestone Plan

Sixteen milestones. Each is independently testable with explicit exit criteria; a milestone does not start until its predecessor's exit criteria pass in CI. Dependency chain is linear except where noted.

---

**M1 — Platform Skeleton & Quality Rails**
*Scope:* repo scaffold per §12; pyproject with Black/Ruff/MyPy strict/pytest; config module; structlog setup; exception hierarchy; core primitives (AuthContext, Page, state machine, clock); Docker + compose (app+db) booting; Alembic initialized; CI pipeline.
*Exit criteria:* `docker compose up` serves a placeholder-free landing shell; CI green on lint/type/test; a trivial domain round-trip test passes against containerized Postgres.

**M2 — Identity, Tenancy & RBAC**
*Scope:* organizations, users, sessions, invitations (schema + migrations); AuthService (register/login/logout/lockout/expiry); JWT + server-side sessions; OrgScopedRepository base; RLS policies; require_role guards; audit logging core; login/register UI; auth gate.
*Exit criteria:* full auth unit+integration suites; **tenant-isolation and RBAC security suites exist and pass** (they grow with every later milestone); lockout and expiry behavior verified; audit rows written for all auth events.

**M3 — Customer Domain & Import Pipeline**
*Scope:* customer + event entities (transactions, usage, tickets, payments, NPS); import jobs; upload hardening; column mapping; validation engine with row-level error reports; upsert; job state machine; Import UI; customers list/search UI.
*Exit criteria:* 50k-row CSV imports meeting NFR-03; invalid-row and threshold-failure paths tested; re-import idempotency proven; isolation suite extended to all new repositories.

**M4 — Data Profiling & Feature Registry**
*Scope:* data profiling reports (nulls, distributions, drift vs. prior import); feature registry with fs_v1 features; feature snapshot computation and storage; profiling UI.
*Exit criteria:* every fs_v1 feature has a unit test with hand-computed expected values; as-of computation (leakage guard) tested; profiling report renders for a seeded import.

**M5 — Customer Health Engine**
*Scope:* pillar scoring functions; configurable weights/thresholds (org_settings); composite score + bands; history; breakdown; health run job; health tiles + customer health trend UI.
*Exit criteria:* deterministic scores on seeded fixtures; weight-change recompute verified; distribution and history queries meet NFR-01 at 100k seeded customers.

**M6 — Segmentation**
*Scope:* RFM segmentation with named segments; value tiers; K-Means behavioral clustering with k selection and cluster profiling; membership storage; Segments UI with segment stats.
*Exit criteria:* RFM assignments match hand-computed fixtures; clustering deterministic under fixed seed; every customer holds exactly one membership per scheme.

**M7 — Churn Model Training** *(training half; scoring delivered as its own milestone — see ADR-0008/0009)*
*Scope:* as-of training-set assembly (leakage-safe, censored); LogReg baseline + gradient-boosted-trees primary (numpy, ADR-0008); calibration; evaluation + quality gate; versioned model registry with promotion flow; Models UI (train, history, metrics, best-model indicator, version detail).
*Exit criteria (delivered):* ML test suite passes (synthetic AUC floor, calibration sanity, leakage guard, reproducibility); exactly-one-production-model constraint tested at the DB level; RLS + tenant isolation on `ml_models`; Black/Ruff/MyPy clean; coverage ≥ 90%.

**M8 — Churn Scoring & Predictions** *(see ADR-0009)*
*Scope:* load the production model and score exclusively from latest compatible `FeatureSnapshot`s (never recomputed), after verifying feature-set version compatibility; versioned, append-only `churn_predictions`; deterministic + idempotent batch and per-customer scoring; fixed-threshold risk bands; risk dashboard. Calibrated confidence, SHAP top-N, reason codes, and the heuristic cold-start fallback are deferred to M9 (root cause).
*Exit criteria:* feature-set compatibility enforced and tested (`IncompatibleFeatureSetError`); batch idempotency proven (unchanged customers skipped, newer snapshot re-scores); RLS + tenant isolation on `churn_predictions`; per-customer and batch scoring paths both tested; Black/Ruff/MyPy clean.

**M9 — Root Cause + CLV + Revenue at Risk**
*Scope:* reason-code taxonomy and SHAP mapping; org-level driver aggregation; CLV model + heuristic fallback; retention_value; revenue-risk snapshots with all breakdowns and trend storage; at-risk queue (sorted by $ at risk); customer-level cause display.
*Exit criteria:* every prediction carries ≥ 1 reason code (NFR-22 test); revenue-at-risk math verified against hand-computed fixtures; breakdown queries within NFR-01; CLV fallback vs. model paths both tested.

**M10 — Recommendation + Business Rules Engines**
*Scope:* action catalog with defaults; affinity map; scoring (success prob, expected value, expected net); rules engine (schema, evaluator, default rules, admin UI); ranking; persistence; accept/dismiss; recommendations in customer view.
*Exit criteria:* ranking math unit-tested on fixtures; every default rule proven effective (block/cap/approval/escalate) in tests; applied rules recorded on recommendations; deterministic evaluation order verified.

**M11 — Campaigns & Closed-Loop Learning** *(see ADR-0012)*
*Scope:* campaign lifecycle + approval workflow; cohort builder; member baseline freezing; contact/outcome recording + bulk outcome import; realized ROI computation; action_effectiveness Bayesian updates; outcomes labeled onto `customers.churned_at`/`status` for future retraining (FR-CLL-04); Campaigns UI. The retraining-recommended *notification* itself is deferred to M15, which is where the notification center and its emission points (including "training") are built — M11 guarantees the label exists the moment an outcome is recorded, not that a notification fires.
*Exit criteria (delivered):* **end-to-end closed-loop flow test passes** (recommend → campaign → approve → activate → outcomes → effectiveness update → changed next-run recommendation scores); illegal state transitions rejected; approval RBAC enforced.

**M12 — ROI Simulator** *(see ADR-0013)*
*Scope:* scenario engine with three-band estimates seeded from action effectiveness; save/compare scenarios; convert-to-draft-campaign with provenance; Simulator UI.
*Exit criteria (delivered):* ROI math verified against hand-computed fixtures (including break-even uplift); defaults traceable to effectiveness data; scenario→campaign conversion carries all inputs.

**M13 — Dashboards & Customer 360** *(see ADR-0014)*
*Scope:* Executive Dashboard, Analyst Dashboard, full Customer 360 (profile, health trend, churn + SHAP, CLV, timeline, recommendations, campaign history); Streamlit's built-in Vega-Lite-backed chart primitives (`st.line_chart`/`st.bar_chart`, the M5/M9 precedent) rather than a new plotting dependency; role-gated navigation polish.
*Exit criteria (delivered):* customer-360 query performance verified at scale (20k customers, one with 500 events, well under the 3s NFR-01 budget); every displayed metric traceable to a stored computation from an earlier milestone — the Executive/Analyst dashboards call only existing facade methods, no new derived metric; no page shows unexplained numbers.

**M14 — AI Business Copilot** *(see ADR-0015)*
*Scope:* intent registry (the 7 v1.0 intents), slot extraction, metric resolvers over existing services, citation rendering, cannot-answer handling, supported-questions UI, Copilot chat page.
*Exit criteria (delivered):* every intent has resolver tests with known answers (`test_copilot_resolvers.py`); an adversarial question set returns cannot-answer (`test_copilot_intents.py`, `test_copilot_service.py`); answers meet NFR-04 (< 2s, asserted in `test_copilot_flow.py`); citations verified against stored computations, with `as_of` honestly `None` for the few metrics that have no natural computation timestamp.

**M15 — Notifications, Reports & Audit Viewer** *(see ADR-0016)*
*Scope:* notification center + emission points (critical risk, approvals, imports, training); PDF generation for all four report types with generation metadata; report library; audit log viewer with filters/export; System Health admin panel (metrics from §24). Data-drift notifications, per-user notification preferences (FR-NOT-02), and email delivery are explicitly deferred — see ADR-0016 decision 5.
*Exit criteria (delivered):* each notification trigger tested (critical risk, campaign approval, import completed/failed, model retrained); PDFs render with correct data-as-of stamps for a seeded org (`test_report_pdf.py`, `test_notifications_reports_flow.py`); audit viewer read-only, Admin-gated, with CSV export verified; metrics panel shows live counters aggregated at query time from `metric_events`; notifications/reports/metrics pass the RLS, RBAC-matrix, and tenant-isolation security suites alongside every earlier milestone's tables.

**M16 — Hardening, Performance & Production Readiness** *(see ADR-0017)*
*Scope:* performance test suite at NFR targets; security pass (upload fuzzing, session edge cases, full RBAC matrix re-verification, dependency audit); backup/restore rehearsal + runbooks; prod compose with resource limits and log rotation; seed-demo-data polish; README + operator docs; final coverage gate.
*Exit criteria (delivered):* NFR-01..04 performance tests green against real PostgreSQL (`tests/performance/`), including two new suites (NFR-02 batch scoring throughput, NFR-03 CSV import throughput) that surfaced and drove the fix of a genuine scale bug in `SqlCustomerRepository.upsert_batch` (see ADR-0017 decision 1); the full security suite is green, including a new upload-fuzzing suite; a dependency audit was run and `pyjwt` bumped for known CVEs; a real backup/restore cycle was rehearsed end to end with the scripts this milestone ships (`docs/runbooks/backup-restore.md`); `docker-compose.prod.yml` was authored with resource limits and rotated logs and validated for syntax, though not executed against a real Docker engine in this development environment (see ADR-0017 decision 4); `scripts/seed_demo_data.py` was run end to end against real PostgreSQL and produces a fully working seeded demo organization; coverage is ~96%, above the NFR-14 floor of 90%.

---

### Milestone Dependency Graph

```
M1 ─ M2 ─ M3 ─ M4 ─ M5 ─ M6 ─ M7 ─ M8 ─ M9 ─ M10 ─ M11 ─ M12 ─ M13 ─ M14 ─ M15 ─ M16
                │                        │
                └── M5/M6 may run in parallel after M4
                                         └── M12 depends on M11 (effectiveness data);
                                             M13 depends on M9+ (metrics to display)
```

---

*End of document. Implementation begins only after review and written approval of this architecture.*



