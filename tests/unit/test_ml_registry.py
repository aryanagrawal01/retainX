"""Registry helpers: reproducibility hash, artifact round-trip, quality gate."""

from __future__ import annotations

import numpy as np
import pytest

from retainx.domain.enums import ModelAlgorithm
from retainx.ml.calibration import PlattCalibrator
from retainx.ml.evaluation import evaluate
from retainx.ml.models import LogisticRegression, StandardScaler
from retainx.ml.pipeline import TrainedChurnModel
from retainx.ml.registry import (
    deserialize_model,
    passes_quality_gate,
    serialize_model,
    training_data_hash,
)


def _fitted_model() -> TrainedChurnModel:
    rng = np.random.RandomState(0)
    x = rng.randn(80, 3)
    y = (x[:, 0] > 0).astype(float)
    scaler = StandardScaler().fit(x)
    estimator = LogisticRegression().fit(scaler.transform(x), y)
    raw = estimator.predict_proba(scaler.transform(x))
    calibrator = PlattCalibrator().fit(raw, y)
    return TrainedChurnModel(
        scaler=scaler,
        estimator=estimator,
        calibrator=calibrator,
        feature_names=("a", "b", "c"),
        feature_set_version="fs_v1",
        algorithm=ModelAlgorithm.LOGISTIC_REGRESSION,
    )


class TestTrainingDataHash:
    def test_is_order_independent_and_deterministic(self) -> None:
        rows_a = [("s1", 1), ("s2", 0), ("s3", 1)]
        rows_b = [("s3", 1), ("s1", 1), ("s2", 0)]  # same data, shuffled
        assert training_data_hash(rows_a, 90, "fs_v1") == training_data_hash(rows_b, 90, "fs_v1")

    def test_is_sensitive_to_labels_horizon_and_version(self) -> None:
        base = training_data_hash([("s1", 1), ("s2", 0)], 90, "fs_v1")
        assert base != training_data_hash([("s1", 1), ("s2", 1)], 90, "fs_v1")  # label
        assert base != training_data_hash([("s1", 1), ("s2", 0)], 60, "fs_v1")  # horizon
        assert base != training_data_hash([("s1", 1), ("s2", 0)], 90, "fs_v2")  # version

    def test_is_a_sha256_hex_digest(self) -> None:
        digest = training_data_hash([("s1", 1)], 90, "fs_v1")
        assert len(digest) == 64
        assert all(c in "0123456789abcdef" for c in digest)


def test_artifact_round_trips_and_predicts_identically() -> None:
    model = _fitted_model()
    reloaded = deserialize_model(serialize_model(model))
    x = np.random.RandomState(1).randn(10, 3)
    assert np.allclose(reloaded.predict_proba(x), model.predict_proba(x))
    assert reloaded.feature_names == model.feature_names
    assert reloaded.feature_set_version == "fs_v1"


def test_deserialize_rejects_a_non_model_artifact() -> None:
    import io

    import joblib

    buffer = io.BytesIO()
    joblib.dump({"not": "a model"}, buffer)
    with pytest.raises(TypeError):
        deserialize_model(buffer.getvalue())


class TestQualityGate:
    def test_passes_when_discriminating_and_better_than_base_rate(self) -> None:
        y = np.array([0, 0, 1, 1, 0, 1, 0, 1], dtype=np.intp)
        good = np.array([0.05, 0.1, 0.9, 0.85, 0.15, 0.8, 0.2, 0.95])
        assert passes_quality_gate(evaluate(y, good))

    def test_fails_when_no_discrimination(self) -> None:
        y = np.array([0, 0, 1, 1, 0, 1, 0, 1], dtype=np.intp)
        useless = np.full(8, 0.5)
        assert not passes_quality_gate(evaluate(y, useless))
