# ADR-0008: Milestone 7 churn model training decisions

**Status:** Accepted
**Date:** 2026-07-23

## Context

Milestone 7 builds the churn machine-learning **training** pipeline (FR-CP-01,
FR-CP-03, FR-CP-05, FR-CP-07): as-of dataset assembly, model training,
calibration, evaluation, and the versioned model registry with a promotion
flow. These decisions refine ARCHITECTURE.md sections 3.8, 9.4, and 15, and
record two deliberate deviations from the letter of that document.

## Decisions

1. **Self-contained numpy ML stack instead of scikit-learn / XGBoost.** The
   architecture (section 15.4) names XGBoost (primary) and scikit-learn Logistic
   Regression (baseline), isotonic/Platt calibration, and joblib persistence. In
   the supported runtime, **scikit-learn cannot even be imported** — the native
   OpenMP initialization hangs the process indefinitely (the same root cause as
   the M6 KMeans hang, ADR-0007, but total: it blocks `import sklearn`). XGBoost
   uses the same native threading and fails identically. scipy and joblib import
   cleanly. Rather than ship an unverifiable dependency, `retainx/ml/` implements
   the whole stack in numpy, deterministically:
   - `models.py` — `StandardScaler`, `LogisticRegression` (full-batch gradient
     descent with L2; the baseline), and `GradientBoostedTrees` (gradient
     boosting of CART regression trees on the log-loss gradient; the primary,
     standing in for the XGBoost slot, stored as algorithm
     `gradient_boosted_trees`).
   - `calibration.py` — isotonic (pool-adjacent-violators) and Platt (1-D
     logistic), selected by validation size exactly as section 15.4 prescribes.
   - `evaluation.py` — ROC-AUC, PR-AUC, Brier, accuracy/precision/recall/F1,
     confusion matrix, calibration bins, and precision@top-decile, all pure numpy
     and JSON-serializable into `ml_models.metrics`.
   - Artifacts are still persisted with **joblib** (the architecture's tool,
     which does import cleanly) to the org-partitioned file store.
   Every estimator is deterministic for a fixed seed and dataset, so a model is
   exactly reproducible. The public contract (a `TrainedChurnModel` exposing
   `predict_proba`, a `ModelDTO`, the registry, and the metrics) is unchanged; if
   a future environment supports scikit-learn/XGBoost without the hang, swapping
   the engine behind `train_churn_pipeline` is isolated to `retainx/ml/`.

2. **Milestone scope split: M7 is training only; scoring is M8.** The
   architecture's M7 bundles training *and* batch scoring / SHAP / at-risk
   ranking. This milestone delivers exclusively the training half — dataset
   builder, pipeline, evaluation, registry, promotion, and the Models UI (train,
   history, metrics, best-model indicator, version detail). No inference, SHAP,
   `churn_predictions`, or cold-start scoring is implemented here; those land in
   M8. The `ml_models` registry table is created in full now so the schema is
   stable, and the fitted artifact already carries everything scoring will need
   (scaler + estimator + calibrator + feature names).

3. **As-of labeling with explicit censoring (leakage guard).** For each feature
   snapshot with cutoff `T` (`features/churn/training.py`): drop customers
   already churned by `T`; label positive if `T < churned_at <= T + horizon`;
   label negative only if the window has fully elapsed as of the clock
   (`T + horizon <= now`) and no churn occurred in it; otherwise the outcome is
   unobserved and the row is **censored (dropped)**. Features come strictly from
   the as-of snapshot and the label strictly from the window after it, so the two
   never overlap in time. Horizons are configurable (30/60/90 days, default 90).

4. **Time-aware split; temporal ordering beats stratification.** The split
   (`ml/split.py`) orders rows by cutoff and takes contiguous 60/20/20 blocks, so
   no validation/holdout row is ever older than a training row. Where the
   architecture says "stratified time-aware", temporal safety takes precedence:
   a degenerate single-class split surfaces honestly as a weak metric rather than
   being hidden by reshuffling future outcomes into the past.

5. **Registry: versioned, promotable, reproducible, tenant-safe.** `ml_models`
   (migration 0007) has ENABLE + FORCE RLS, `UNIQUE(org, model_type, version)`
   for monotonic versions, and a **partial unique index** on
   `(org, model_type) WHERE status='production'` guaranteeing exactly one
   production model per type. Training always registers in `staging`; promotion
   is an explicit human action (`MODEL_PROMOTE`, Admin/Analyst) that archives the
   incumbent and promotes the new one in one transaction. `training_data_hash` is
   the SHA-256 of the sorted `(snapshot_id, label)` pairs plus horizon and
   feature-set version — it pins exactly what the model saw and makes
   reproducibility auditable. Artifacts live on the org-partitioned file store;
   the DB holds only the store-relative path.

6. **Quality gate keeps weak models out of production.** A trained model passes
   only if holdout ROC-AUC ≥ 0.65 **and** Brier beats the base-rate predictor
   (`ml/registry.py`). Failing the gate does not error — the model is still
   registered in `staging` with the result recorded — but it cannot silently
   become production; promotion remains a deliberate act.

7. **Coverage floor ratcheted to 90%.** With the ML pipeline landing under full
   unit, repository, and integration coverage, `fail_under` moves from 70 to 90
   (the "ratchets up" intent noted since M1).

## Consequences

- M8 (scoring) loads these artifacts with `deserialize_model`, computes fresh
  feature snapshots, and writes `churn_predictions` with calibrated probability,
  confidence, and SHAP drivers; nothing in M8 needs to change how training works.
- The numpy gradient-boosted-trees implementation is the project's tree-ensemble
  primitive; later model types (e.g. CLV's gradient-boosted regressor, M9+)
  should extend `retainx/ml/` rather than reintroducing XGBoost/scikit-learn.
- Because training is deterministic and hashed, re-running on identical data
  reproduces a model bit-for-bit in metrics and predictions; re-running later
  (as outcomes mature) legitimately produces new labels and a new hash.
