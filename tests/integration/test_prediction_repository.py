"""Churn-prediction repository against real PostgreSQL (with RLS active).

Covers the append-only history reads, latest-per-customer DISTINCT ON, band
distribution, and tenant scoping the fake-based unit tests cannot exercise.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.domain.entities import ChurnPrediction, MlModel
from retainx.domain.enums import ModelStatus, ModelType, RiskBand
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlChurnPredictionRepository,
    SqlMlModelRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("predrepo"),
            password=KNOWN_PASSWORD,
            full_name="Pred Repo Admin",
        )
    )
    return result.organization.id


def _seed_model(container: Container, org_id: UUID) -> UUID:
    model = MlModel(
        id=uuid4(),
        org_id=org_id,
        model_type=ModelType.CHURN,
        version=1,
        algorithm="logistic_regression",
        status=ModelStatus.PRODUCTION,
        feature_set_version="fs_v1",
        hyperparameters={},
        metrics={"roc_auc": 0.8},
        training_rows=600,
        training_data_hash="a" * 64,
        artifact_path="p",
        trained_by=None,
        trained_at=NOW,
    )
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlMlModelRepository(uow.session).add(model)
        uow.commit()
    return model.id


def _prediction(
    org_id: UUID,
    model_id: UUID,
    customer_id: UUID,
    *,
    probability: str,
    band: RiskBand,
    predicted_at: datetime,
) -> ChurnPrediction:
    return ChurnPrediction(
        id=uuid4(),
        org_id=org_id,
        customer_id=customer_id,
        model_id=model_id,
        model_version=1,
        feature_set_version="fs_v1",
        feature_snapshot_id=uuid4(),
        scoring_run_id=uuid4(),
        predicted_at=predicted_at,
        probability=Decimal(probability),
        predicted_churn=Decimal(probability) >= Decimal("0.5"),
        risk_band=band,
        prediction_metadata={},
    )


def test_history_and_latest_are_append_only(app_container: Container, org_id: UUID) -> None:
    model_id = _seed_model(app_container, org_id)
    customer = uuid4()
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlChurnPredictionRepository(uow.session)
        repo.add(
            _prediction(
                org_id, model_id, customer, probability="0.20", band=RiskBand.LOW, predicted_at=NOW
            )
        )
        repo.add(
            _prediction(
                org_id,
                model_id,
                customer,
                probability="0.90",
                band=RiskBand.CRITICAL,
                predicted_at=NOW + timedelta(days=1),
            )
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlChurnPredictionRepository(uow.session)
        latest = repo.latest_for_customer(org_id, customer)
        history_len = len(repo.history_for_customer(org_id, customer, 50))
        latest_prob = float(latest.probability) if latest is not None else None
        latest_run = repo.latest_predicted_at(org_id)
    assert latest_prob == 0.90  # most recent
    assert history_len == 2  # both preserved
    assert latest_run == NOW + timedelta(days=1)


def test_latest_per_customer_and_band_distribution(app_container: Container, org_id: UUID) -> None:
    model_id = _seed_model(app_container, org_id)
    cust_a, cust_b = uuid4(), uuid4()
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlChurnPredictionRepository(uow.session)
        # cust_a: older LOW then newer CRITICAL (latest wins).
        repo.add(
            _prediction(
                org_id, model_id, cust_a, probability="0.10", band=RiskBand.LOW, predicted_at=NOW
            )
        )
        repo.add(
            _prediction(
                org_id,
                model_id,
                cust_a,
                probability="0.95",
                band=RiskBand.CRITICAL,
                predicted_at=NOW + timedelta(days=1),
            )
        )
        # cust_b: a single MEDIUM.
        repo.add(
            _prediction(
                org_id,
                model_id,
                cust_b,
                probability="0.30",
                band=RiskBand.MEDIUM,
                predicted_at=NOW,
            )
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlChurnPredictionRepository(uow.session)
        latest_count = len(repo.latest_per_customer(org_id))
        distribution = dict(repo.band_distribution(org_id))
    assert latest_count == 2  # one per customer
    # cust_a's latest is CRITICAL (not the older LOW); cust_b is MEDIUM.
    assert distribution == {"critical": 1, "medium": 1}


def test_predictions_are_tenant_scoped(app_facade: AppFacade, app_container: Container) -> None:
    org_a = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("preda"),
            password=KNOWN_PASSWORD,
            full_name="A",
        )
    ).organization.id
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("predb"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    ).organization.id
    model_id = _seed_model(app_container, org_a)
    customer = uuid4()
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_a)
        SqlChurnPredictionRepository(uow.session).add(
            _prediction(
                org_a,
                model_id,
                customer,
                probability="0.9",
                band=RiskBand.CRITICAL,
                predicted_at=NOW,
            )
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_b)
        repo = SqlChurnPredictionRepository(uow.session)
        assert repo.latest_for_customer(org_b, customer) is None
        assert repo.latest_per_customer(org_b) == []
        assert dict(repo.band_distribution(org_b)) == {}


def test_root_cause_columns_round_trip(app_container: Container, org_id: UUID) -> None:
    """M9's confidence/shap_values/reason_codes columns survive a real INSERT
    and SELECT (Decimal precision, JSONB list-of-dict, JSONB string array)."""
    model_id = _seed_model(app_container, org_id)
    customer = uuid4()
    prediction = _prediction(
        org_id, model_id, customer, probability="0.82", band=RiskBand.HIGH, predicted_at=NOW
    )
    prediction.confidence = Decimal("0.73000")
    prediction.shap_values = [
        {"feature": "recency_days", "value": 300.0, "shap": 1.234567},
        {"feature": "tickets_90d", "value": 5.0, "shap": 0.456},
    ]
    prediction.reason_codes = ["low_engagement", "complaint_volume"]

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlChurnPredictionRepository(uow.session).add(prediction)
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        stored = SqlChurnPredictionRepository(uow.session).latest_for_customer(org_id, customer)
        assert stored is not None
        assert stored.confidence == Decimal("0.73000")
        assert stored.reason_codes == ["low_engagement", "complaint_volume"]
        assert stored.shap_values[0]["feature"] == "recency_days"
        assert stored.shap_values[1]["shap"] == 0.456
