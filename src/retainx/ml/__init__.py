"""Shared ML plumbing: training, evaluation, calibration, and the model
registry helpers.

Contains no feature logic — the feature registry
(``features/feature_engineering/registry.py``) remains the single source of
truth for model inputs (FR-FE-03). RetainX ships a self-contained, deterministic
numpy implementation of every estimator here because scikit-learn and XGBoost
cannot be imported in the supported runtime (ADR-0008).
"""
