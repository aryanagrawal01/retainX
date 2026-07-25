"""Batch churn scoring throughput (NFR-02: >= 10k customers/min).

Trains a real, tiny production model directly (no full training-pipeline
cost), seeds one feature snapshot per customer at the target volume, and
times a single ``score_all`` batch run end to end (model load + per-customer
inference + prediction persistence).
"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime

import numpy as np
import pytest
from sqlalchemy import insert

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import Customer, FeatureSnapshot, MlModel
from retainx.domain.enums import CustomerStatus, ModelAlgorithm, ModelStatus, ModelType
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.ml.calibration import PlattCalibrator
from retainx.ml.models import LogisticRegression, StandardScaler
from retainx.ml.pipeline import TrainedChurnModel
from retainx.ml.registry import serialize_model
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = [pytest.mark.integration, pytest.mark.slow]

_CUSTOMERS = 10_000
_NFR_02_CUSTOMERS_PER_MIN = 10_000
_BUDGET_S = (_CUSTOMERS / _NFR_02_CUSTOMERS_PER_MIN) * 60


def test_score_all_meets_nfr_02_throughput(app_container: Container, app_facade: AppFacade) -> None:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("perfscore"),
            password=KNOWN_PASSWORD,
            full_name="Perf Admin",
        )
    )
    org_id = result.organization.id
    ctx = app_facade.verify_session(result.token)

    rng = np.random.RandomState(0)
    x = rng.randn(200, 3)
    y = (x[:, 0] > 0).astype(float)
    scaler = StandardScaler().fit(x)
    estimator = LogisticRegression().fit(scaler.transform(x), y)
    calibrator = PlattCalibrator().fit(estimator.predict_proba(scaler.transform(x)), y)
    trained = TrainedChurnModel(
        scaler=scaler,
        estimator=estimator,
        calibrator=calibrator,
        feature_names=("recency_days", "usage_events_30d", "frequency_365d"),
        feature_set_version="fs_v1",
        algorithm=ModelAlgorithm.LOGISTIC_REGRESSION,
    )
    artifact_path = app_container.file_store.save_bytes(
        org_id, "models", "m.joblib", serialize_model(trained)
    )

    now = datetime.now(UTC)
    model_id = uuid.uuid4()
    customer_rows: list[dict[str, object]] = []
    snapshot_rows: list[dict[str, object]] = []
    for i in range(_CUSTOMERS):
        customer_id = uuid.uuid4()
        customer_rows.append(_customer_row(org_id, customer_id, f"C{i}"))
        snapshot_rows.append(_snapshot_row(org_id, customer_id, now))

    with app_container.engine.begin() as conn:
        conn.execute(
            insert(MlModel.__table__),
            {
                "id": model_id,
                "org_id": org_id,
                "model_type": ModelType.CHURN.value,
                "version": 1,
                "algorithm": "logistic_regression",
                "status": ModelStatus.PRODUCTION.value,
                "feature_set_version": "fs_v1",
                "hyperparameters": {},
                "metrics": {"roc_auc": 0.8},
                "training_rows": 200,
                "training_data_hash": "0" * 64,
                "artifact_path": artifact_path,
                "trained_by": None,
                "trained_at": now,
            },
        )
        for start in range(0, len(customer_rows), 5_000):
            conn.execute(insert(Customer.__table__), customer_rows[start : start + 5_000])
        for start in range(0, len(snapshot_rows), 5_000):
            conn.execute(insert(FeatureSnapshot.__table__), snapshot_rows[start : start + 5_000])

    start = time.perf_counter()
    run = app_facade.score_all_customers(ctx)
    elapsed = time.perf_counter() - start

    assert run.customers_scored == _CUSTOMERS
    rate_per_min = _CUSTOMERS / elapsed * 60
    assert elapsed < _BUDGET_S, (
        f"scoring {_CUSTOMERS} customers took {elapsed:.1f}s "
        f"({rate_per_min:.0f}/min, budget {_NFR_02_CUSTOMERS_PER_MIN}/min)"
    )


def _customer_row(org_id: uuid.UUID, customer_id: uuid.UUID, external_id: str) -> dict[str, object]:
    return {
        "id": customer_id,
        "org_id": org_id,
        "external_customer_id": external_id,
        "name": external_id,
        "email": None,
        "phone": None,
        "region": None,
        "country": None,
        "product": None,
        "plan": None,
        "signup_date": None,
        "mrr": 100,
        "contract_end_date": None,
        "status": CustomerStatus.ACTIVE.value,
        "churned_at": None,
        "attributes": {},
    }


def _snapshot_row(
    org_id: uuid.UUID, customer_id: uuid.UUID, computed_at: datetime
) -> dict[str, object]:
    return {
        "id": uuid.uuid4(),
        "org_id": org_id,
        "customer_id": customer_id,
        "feature_set_version": "fs_v1",
        "computed_at": computed_at,
        "features": {"recency_days": 10.0, "usage_events_30d": 40.0, "frequency_365d": 12.0},
    }
