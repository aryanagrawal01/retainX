# ADR-0010: Milestone 9 root cause, CLV, and revenue-at-risk decisions

**Status:** Accepted
**Date:** 2026-07-25

## Context

Milestone 9 delivers the architecture's Root Cause + CLV + Revenue-at-Risk
milestone (FR-RCA, FR-CLV, FR-RAR): explaining *why* a customer is at risk,
estimating what they're worth, and quantifying total dollar exposure. ADR-0009
deferred SHAP drivers, reason codes, and confidence out of churn scoring
specifically so this milestone could own them. These decisions refine
ARCHITECTURE.md sections 15.5, 15.6, and 9.4.

## Decisions

1. **No `shap` package — attribution is computed from each estimator's own
   structure, exposed as `estimator.feature_contributions(x_row) -> (bias,
   per_feature_array)`.** The `shap` package's compiled extensions hit the
   same native-runtime wall as scikit-learn/XGBoost (ADR-0008). For
   `LogisticRegression`, the attribution is exact: `coef_ * x_scaled` sums
   exactly to the logit against a zero (standardized-mean) background — the
   textbook exact SHAP value for a linear model. For `GradientBoostedTrees`,
   each tree exposes `path_value_and_deltas(x_row)`, walking the row's
   decision path and recording each split's `(child.value - parent.value)`
   delta against the feature it split on; summed across the ensemble (scaled
   by the learning rate) this is classic **Saabas path attribution** — the
   method TreeSHAP itself refined. It is not interaction-aware; that's a
   documented simplification, not an oversight. Both paths are deterministic
   and reproducible from the fitted model alone. `retainx/ml/explain.py`
   dispatches on estimator type and returns an `Explanation` (bias +
   per-feature contributions + method name).

2. **`churn_predictions` gains `confidence`, `shap_values`, `reason_codes` via
   the incremental-column pattern (ADR-0006), computed at scoring time.**
   Migration 0009 adds all three as nullable-safe additive columns — no
   backfill, the M8 rows already in the table stay valid. `ChurnScoringService
   ._build_prediction` (still in `churn/inference.py`; ADR-0009's boundary
   between training/scoring services is unaffected) now also calls
   `ml.explain.explain(...)` and `root_cause.taxonomy.map_reason_codes(...)`
   and stores the results on the row. Nothing about *when* or *how* scoring
   runs changes — this is purely more data on the same append-only record.

3. **Reason codes only come from *positive* contributions, deduplicated,
   ranked by their strongest driving feature, capped at 3.** A feature
   pushing toward "will stay" is not a reason the customer is leaving. The
   taxonomy (`root_cause/taxonomy.py`) maps `fs_v1` feature names to the six
   codes the architecture's recommendation-engine affinity map keys off
   (§16.1): `usage_decline`, `complaint_volume`, `late_payments`,
   `price_increase`, `low_engagement`, `downgrade`. `price_increase` has no
   `fs_v1` signal today (no price-change events are ingested) and is kept as
   a valid, documented code for when that data source exists — the taxonomy
   is a lookup table, not code, so extending it is a data change (FR-RCA-03).
   Static traits (tenure, plan tier, MRR) are deliberately left unmapped:
   they're risk *modifiers*, not causal "reasons," even when they rank highly
   in the raw attribution.

4. **Confidence = average of feature completeness and calibration-bin sample
   support**, both already-normalized `[0, 1]` signals; no new inputs.
   Calibration-bin support looks up the model's own stored
   `metrics["calibration_bins"]` (from the training-time holdout evaluation,
   §15.4/`EvaluationReport`) for the bin containing this probability, and
   scales its `count` against a 30-sample reliability floor. This directly
   realizes §15.5's "confidence = f(calibration-bin sample support, feature
   completeness)" without inventing a new metric surface.

5. **CLV: a `GradientBoostedRegressor` (squared-error boosting, reusing
   `_RegressionTree`) is the primary; the heuristic is always the fallback.**
   The gradient of squared error is just the residual, so the regressor
   reuses the existing CART tree unmodified — no new tree implementation.
   `heuristic_clv` follows §15.6 exactly: `expected_lifespan = 1 /
   max(monthly_churn_prob, ε)` (capped at 60 months), `revenue = mrr ×
   min(lifespan, horizon)`, `retention_value = revenue_12m × churn_probability`.
   The stored churn probability is over the churn model's training horizon
   (30/60/90 days), so it's converted to a monthly-equivalent probability
   under a constant-hazard assumption before use. The model path
   (`model_clv`) predicts 12-month revenue directly; **24-month revenue is a
   documented extrapolation** — `revenue_12m × (1 + (1 − churn_probability))`
   — since the regressor only predicts one target (§15.6), not because a
   second model was in scope. `expected_lifespan_months` uses the heuristic
   formula on *both* paths, since the regressor has no lifespan output.

6. **CLV scoring reads each customer's latest *churn* prediction; customers
   without one are skipped (counted, not guessed at).** `retention_value`
   requires a churn probability, and inventing one would violate "RetainX
   never invents numbers" (§2.3). This makes churn scoring a soft dependency
   of CLV scoring — documented in `ClvService`'s docstring — without a hard
   coupling in the data model (CLV rows don't reference a churn prediction).

7. **A separate `ClvModelDTO`/`ClvModelMetricsDTO`, not a reused `ModelDTO`.**
   Churn's `ModelMetricsDTO` is classification-shaped (ROC-AUC, precision,
   recall...); silently reusing it for a regression model would read back
   zeros for every field since the key names don't match. CLV's registry
   otherwise mirrors `ChurnService` exactly (`train_model`/`promote_model`
   /`list_models`, same `MlModelRepository`, same exactly-one-production
   partial index, keyed by `ModelType.CLV`) — only the metrics DTO differs.

8. **Revenue at risk is `Σ(customer.mrr × latest churn probability)`,
   computed fresh on every `compute_snapshot` call and stored as an
   append-only snapshot with a `breakdown` JSONB covering region, product,
   RFM segment, and risk band together.** One snapshot is a complete,
   self-contained record (no per-dimension queries against history), matching
   `churn_predictions`'/`clv_predictions`' append-only-history shape
   (`revenue_risk_snapshots`, migration 0011, standard RLS). The at-risk
   *queue* (FR-CP-02's "sorted by $ at risk") is **not** persisted — it's
   computed live from customers + latest churn predictions on every read,
   the same way `ChurnScoringService.get_summary`'s at-risk list already
   works, so it's never stale between snapshot runs.

9. **New permissions mirror the existing prediction pattern exactly:**
   `CLV_VIEW`/`REVENUE_RISK_VIEW` (all roles) and `CLV_RUN`/`REVENUE_RISK_RUN`
   (Admin/Analyst). Root-cause reads reuse `PREDICTION_VIEW` — they're just a
   different view over the same `churn_predictions` row, not a new compute
   action, so a new permission would only fragment the matrix without adding
   a distinct capability.

## Consequences

- The root-cause milestone's exit criteria (§28 M9) — every prediction
  carries ≥ 1 reason code (NFR-22), revenue-at-risk math matches hand
  computation, CLV heuristic vs. model paths both tested — are covered by
  `tests/unit/test_explain.py`, `test_root_cause_taxonomy.py`,
  `test_clv_heuristic.py`, `test_clv_pipeline.py`, and the security suite's
  RLS/tenant-isolation/RBAC extensions for `clv_predictions` and
  `revenue_risk_snapshots`.
- M10 (Recommendation + Business Rules) can now build its `reason_code →
  action affinity map` directly against `churn_predictions.reason_codes`
  without any new plumbing — the codes it needs already exist and are
  exactly the six §16.1 names.
- CLV's `retention_value` is the ranking currency for M11+ (ROI Simulator,
  campaigns, at-risk-by-dollar prioritization) exactly as §15.6 specifies;
  nothing downstream needs to re-derive it.
