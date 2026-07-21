# ADR-0006: Milestone 5 customer health engine decisions

**Status:** Accepted
**Date:** 2026-07-21

## Context

Milestone 5 builds the customer health engine (FR-CH) and the org-settings that
make it tunable (FR-SET-01). These decisions refine ARCHITECTURE.md sections
3.6, 9.4, and 9.6.

## Decisions

1. **Health is computed from feature snapshots, not raw data.** The engine reads
   the latest fs_v1 feature vector per customer (M4) and maps it to nine pillar
   sub-scores. This reuses the single feature registry rather than re-deriving
   anything from raw events, keeping FR-FE-03's "no duplicate feature logic".
   Consequence: a health run scores only customers that already have a feature
   snapshot; customers without one are skipped and reported. The intended flow
   is import → compute features → run health.

2. **Pillar formulas are fixed; weights and band thresholds are tunable.** The
   nine pillars (RFM, purchase behaviour, product usage, support, refunds,
   payment history, engagement, NPS, tenure) each map features to 0-100 via
   documented linear scalings against target constants (pillars.py). These
   formulas are the M5 "sane defaults" and are not org-configurable yet;
   organizations tune the pillar *weights* and the band boundaries via Settings
   (FR-CH-02, FR-CH-03). The composite is the weight-normalized mean of the
   pillars.

3. **Partial settings updates merge over defaults.** Storing
   `health_weights = {"nps": 2.0}` yields effective weights = all defaults with
   nps overridden. To disable a pillar an org sets its weight to 0 explicitly.
   This keeps new pillars (added in a future feature-set version) sensibly
   weighted by default and is resolved in one place (`settings.config.resolve`),
   used by both the settings and health services.

4. **`org_settings` is created with only the M5-relevant columns.** Per the
   incremental pattern (ADR-0004/0005), migration 0005 adds `health_weights`,
   `health_thresholds`, and `observation_window_days`. The risk-band thresholds
   (M7), discount caps (M9), and copilot flag (M13) from §9.6 are added by their
   own milestones. `org_settings` is one row per org (unique `org_id`) with the
   standard RLS policy.

5. **`months_to_contract_end == 0` means "no contract date", not "ends now".**
   The fs_v1 feature returns 0 when a customer has no contract end date, so the
   tenure pillar only applies its renewal penalty for a strictly-positive,
   imminent (0 < months ≤ 3) renewal — a missing contract date is not treated
   as churn risk.

6. **The distribution query is a single grouped SQL statement.** Band
   distribution is `DISTINCT ON (customer_id) ... ORDER BY computed_at DESC`
   (latest score per customer) wrapped in a `GROUP BY band` — one round trip
   regardless of history depth. A `slow`-marked performance test seeds 20k
   customers (40k score rows) and asserts the distribution stays under the
   NFR-01 3-second budget.

## Consequences

- M7's churn model and M6's segmentation consume both the feature snapshots and
  the health scores; both are versioned and org-scoped.
- If the pillar formulas or feature set change materially, a new
  `feature_set_version` (and, if needed, a health-config version) keeps old
  scores interpretable.
