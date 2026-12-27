# ADR-0011: Milestone 10 recommendation and business-rules decisions

**Status:** Accepted
**Date:** 2026-07-25

## Context

Milestone 10 delivers the architecture's Recommendation + Business Rules
Engines (FR-REC, FR-BRE, ARCHITECTURE.md section 16.1): turning a customer's
churn reason codes into ranked, costed, rule-filtered retention actions. It
is the first milestone in the *action layer* (§9.5) — everything before this
point only measured and explained risk; this is where RetainX starts
recommending what to do about it.

## Decisions

1. **`RecommendationService` calls the business-rule evaluator directly as a
   pure function; there is no `BusinessRuleService.evaluate` method.** Every
   service in this codebase opens exactly one unit of work per use case
   (ARCHITECTURE.md section 13.4); a service-to-service call would open a
   second, unrelated transaction mid-flight. So `business_rules/evaluator.py`
   is dependency-free — `RuleDef`/`RecommendationCandidate` in,
   `RuleEvaluationResult` out, no I/O — and `RecommendationService` reads
   rules directly via `BusinessRuleRepository` inside its own transaction.
   `BusinessRuleService` is purely the CRUD-facing service the admin UI uses
   (list/create/update/toggle/delete) and never touches evaluation.

2. **Candidates and default actions are keyed by a stable `code` string, not
   a database id**, so the reason-code → action affinity map
   (`recommendations/affinity.py`) can be a plain, versioned Python literal
   matching architecture §16.1 verbatim (6 reason codes → 11 distinct action
   codes) without any seed-data coupling. The action catalog and the three
   default business rules (FR-BRE-02: cap low-value discounts, escalate
   Platinum, require approval for VIP) are **lazily seeded per org** — on
   first read/generate, not at org registration — via `has_any()` /
   `ensure_default_*`, matching the org-settings "sane defaults" precedent
   (ADR-0006). Deleting down to zero rules is a real, honored org choice: the
   idempotency check is "has this org ever had a rule," not "does an active
   rule exist."

3. **Business-rule conditions are a small, explicit predicate list —
   `[{"field", "op", "value"}]`, ANDed — not the free-form "declarative
   predicate tree" §9.5 sketches.** Three fields today
   (`action_code`/`value_tier`/`risk_band`), two operators (`eq`/`in`). This
   is deliberately less expressive than a general predicate tree in exchange
   for being trivially serializable, testable, and admin-editable as raw
   JSON from the UI; extending it (new fields, a `not`/`or` combinator) is
   additive, not a breaking migration, since it's just JSONB.
   **`cap_discount`/`require_approval`/`force_escalate` are recorded on the
   recommendation (`applied_rules`) but do not change the candidate's cost or
   score in M10** — RetainX has no per-recommendation discount-percentage or
   approval-workflow field yet (those arrive with the M11 campaign approval
   flow, FR-CAM-03); only `block` actually removes a candidate today. Every
   matching rule is still recorded, even a `block`, so nothing is silently
   dropped from the audit trail.

4. **Success probability is Bayesian-smoothed against the action catalog's
   `default_success_prob` as the prior mean, with a fixed 10-pseudo-observation
   prior strength** (`recommendations/scoring.py`): `(successes + α) /
   (attempts + α + β)`. With zero attempts (true for every action until M11's
   closed loop writes outcomes) this returns exactly the catalog default —
   `action_effectiveness` rows are read-only in M10; only `ActionEffectiveness
   Repository.get` exists, no write path, matching the incremental-column/
   incremental-method precedent. Ranking is `expected_net_value` (retention
   value × success probability − cost) descending, ties broken by success
   probability descending then cost ascending, top 3 kept (§16.1 step 4).

5. **`retention_value` for scoring comes from the customer's latest *CLV*
   prediction (M9), defaulting to `0` when none exists.** A customer with no
   CLV prediction yet still gets recommendations — every candidate simply
   scores by `-cost`, so the cheapest action wins by default rather than the
   engine refusing to run. This mirrors CLV's own dependency on churn
   predictions (ADR-0010 decision 6): each milestone consumes the previous
   one's output without hard-blocking when it's absent.

6. **`RECOMMENDATION_RUN` is granted to Campaign Manager, not just
   Admin/Analyst** — the only permission in the matrix that does this. Per
   ARCHITECTURE.md §17.3, "Generate recommendations" is explicitly listed for
   Admin, Analyst, *and* Campaign Manager (persona Dan, UC-07's daily
   at-risk queue), unlike every other `*_RUN`/`*_COMPUTE` permission so far
   (Admin/Analyst only). `RULE_MANAGE` is the opposite extreme — Admin only,
   for both reading and editing — since §17.3 lists rules only under "Manage
   org, users, settings, rules."

7. **A real bug, caught only by the Postgres-backed security suite: lazy-seed
   helpers need an explicit `session.flush()` before the read that follows
   them in the same transaction.** `ensure_default_actions`/
   `ensure_default_rules` insert via `repo.add()`; RetainX's session factory
   runs with `autoflush=False` (ADR — see `infrastructure/db/session.py`), so
   the immediately-following `list_active`/`list_all` query does not see the
   newly-seeded rows without an explicit flush. In-memory test fakes cannot
   catch this class of bug (they have no flush/autoflush distinction) — it
   only surfaced once `test_tenant_isolation.py` exercised the real
   `AppFacade` against real PostgreSQL. Fixed in both call sites
   (`RecommendationService._generate`, `BusinessRuleService.list_rules`) —
   which in turn meant `tests/fakes.py`'s `FakeUnitOfWork.session` could no
   longer be a bare `None` (every fake repo factory ignores it, but now real
   service code calls `.flush()` on it too); it now returns a tiny stub
   object whose `flush()` is a no-op.

## Consequences

- M11 (Campaigns & Closed-Loop Learning) writes to `action_effectiveness`
  (`attempts += 1`, `successes += retained`, per §16.2) and nothing about
  M10's read path changes — `ActionEffectivenessRepository.get` already
  returns real data the moment a row exists.
- M11's campaign approval workflow is where `require_approval`/
  `force_escalate`/`cap_discount` become behaviorally real (gating campaign
  activation, not just recorded); `recommendations.applied_rules` is already
  the audit trail it will read.
- Any future milestone that needs richer rule conditions (e.g. `not`, MRR
  thresholds) extends the condition-clause vocabulary in
  `business_rules/evaluator.py`'s `_matches` — additive, no schema migration.
