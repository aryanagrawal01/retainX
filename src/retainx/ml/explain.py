"""Deterministic per-prediction feature attribution (ARCHITECTURE.md section
15.5, FR-CP-04/FR-RCA-01).

RetainX's numpy estimators (ADR-0008) rule out the ``shap`` package's
``TreeExplainer`` in the supported runtime the same way scikit-learn/XGBoost
are ruled out (native compiled extensions hang the process), so attribution is
computed directly from each fitted estimator's own structure instead:

- :class:`~retainx.ml.models.LogisticRegression` — exact: the coefficient
  times the standardized feature value, which sums exactly to the logit (the
  textbook exact SHAP value for a linear model against a zero/mean
  background).
- :class:`~retainx.ml.models.GradientBoostedTrees` — Saabas path attribution:
  for each tree, the row's decision-path value changes are attributed to the
  feature that split at each node; summed across the ensemble (scaled by the
  learning rate) it sums exactly to the ensemble's decision function. This is
  the classic, well-documented approximation that TreeSHAP itself refined —
  not interaction-aware, a deliberate and documented simplification.

Both paths are deterministic and reproducible from the fitted model alone.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from retainx.features.churn.training import feature_row
from retainx.ml.models import GradientBoostedTrees, LogisticRegression
from retainx.ml.pipeline import TrainedChurnModel

TOP_N_DRIVERS = 6


@dataclass(frozen=True)
class Explanation:
    """One prediction's feature attribution in logit space.

    ``bias + sum(contributions.values())`` equals the model's raw decision
    function for this row (before calibration) — the attribution is a full,
    additive decomposition, not just a ranking.
    """

    bias: float
    contributions: dict[str, float]
    method: str  # "linear_exact" | "tree_saabas"

    def top_drivers(self, n: int = TOP_N_DRIVERS) -> list[tuple[str, float]]:
        """The ``n`` features with the largest absolute contribution, signed."""
        ranked = sorted(self.contributions.items(), key=lambda kv: abs(kv[1]), reverse=True)
        return ranked[:n]


def explain(model: TrainedChurnModel, features: Mapping[str, object]) -> Explanation:
    """Attribute one prediction's logit to its input features."""
    vector = feature_row(dict(features), model.feature_names)
    x_raw = np.asarray(vector, dtype=float)
    x_scaled = model.scaler.transform(x_raw.reshape(1, -1))[0]

    estimator = model.estimator
    if isinstance(estimator, LogisticRegression):
        bias, values = estimator.feature_contributions(x_scaled)
        method = "linear_exact"
    elif isinstance(estimator, GradientBoostedTrees):
        bias, values = estimator.feature_contributions(x_scaled)
        method = "tree_saabas"
    else:  # pragma: no cover - defensive; both estimator types are exhaustive today
        raise TypeError(f"no explainer registered for estimator type {type(estimator)!r}")

    contributions = {
        name: float(value) for name, value in zip(model.feature_names, values, strict=True)
    }
    return Explanation(bias=bias, contributions=contributions, method=method)
