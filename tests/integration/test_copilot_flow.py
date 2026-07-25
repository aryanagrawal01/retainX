"""Copilot end-to-end against real PostgreSQL (M14 exit criteria): grounded
answers via the real facade, citations traceable to real stored
computations, cannot-answer for adversarial questions, and NFR-04 latency
(< 2s on the metric-lookup path)."""

from __future__ import annotations

import time
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import CopilotCannotAnswerError
from retainx.domain.entities import ChurnPrediction, MlModel
from retainx.domain.enums import ModelStatus, ModelType, RiskBand
from retainx.domain.read_models import CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlChurnPredictionRepository,
    SqlCustomerRepository,
    SqlMlModelRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

_LATENCY_BUDGET_S = 2.0


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("copilot"),
            password=KNOWN_PASSWORD,
            full_name="Copilot Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _seed_customer_with_prediction(app_container: Container, org_id: UUID) -> None:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        now = app_container.clock.now()
        customers = SqlCustomerRepository(uow.session)
        customers.upsert_batch(
            org_id, [CustomerUpsert(external_customer_id="C1", name="Acme", mrr=Decimal("500"))]
        )
        model = MlModel(
            id=uuid4(),
            org_id=org_id,
            model_type=ModelType.CHURN,
            version=1,
            algorithm="logistic_regression",
            status=ModelStatus.PRODUCTION,
            feature_set_version="fs_v1",
            hyperparameters={},
            metrics={},
            training_rows=600,
            training_data_hash="e" * 64,
            artifact_path="p",
            trained_by=None,
            trained_at=now,
        )
        SqlMlModelRepository(uow.session).add(model)
        uow.session.flush()  # sessions are not autoflushed (session.py)
        customer = customers.get_by_external_id(org_id, "C1")
        assert customer is not None
        SqlChurnPredictionRepository(uow.session).add(
            ChurnPrediction(
                id=uuid4(),
                org_id=org_id,
                customer_id=customer.id,
                model_id=model.id,
                model_version=1,
                feature_set_version="fs_v1",
                feature_snapshot_id=uuid4(),
                scoring_run_id=uuid4(),
                predicted_at=now,
                probability=Decimal("0.7"),
                predicted_churn=True,
                risk_band=RiskBand.HIGH,
                prediction_metadata={},
                confidence=Decimal("0.8"),
                shap_values=[],
                reason_codes=["usage_decline"],
            )
        )
        uow.commit()


def test_ask_revenue_at_risk_is_grounded_and_fast(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_customer_with_prediction(app_container, ctx.org_id)
    app_facade.compute_revenue_risk_snapshot(ctx)

    start = time.perf_counter()
    answer = app_facade.ask_copilot(ctx, "How much revenue is at risk?")
    elapsed = time.perf_counter() - start

    assert answer.intent == "revenue_at_risk"
    assert "$" in answer.answer
    assert answer.citations[0].metric == "revenue_risk_snapshot"
    assert answer.citations[0].as_of is not None
    assert elapsed < _LATENCY_BUDGET_S, f"copilot answer took {elapsed:.2f}s"


def test_ask_churn_drivers_cites_reason_codes(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    _seed_customer_with_prediction(app_container, ctx.org_id)
    answer = app_facade.ask_copilot(ctx, "What's driving churn?")
    assert answer.intent == "churn_drivers"
    assert "usage" in answer.answer.lower()


def test_adversarial_question_cannot_answer(app_facade: AppFacade, ctx: AuthContext) -> None:
    with pytest.raises(CopilotCannotAnswerError):
        app_facade.ask_copilot(ctx, "What's the weather today?")


def test_supported_questions_list_has_seven_intents(
    app_facade: AppFacade, ctx: AuthContext
) -> None:
    questions = app_facade.list_supported_copilot_questions(ctx)
    assert len(questions) == 7


def test_answers_cannot_cross_orgs(
    app_container: Container, app_facade: AppFacade, ctx: AuthContext
) -> None:
    org_b = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("copilotb"),
            password=KNOWN_PASSWORD,
            full_name="B",
        )
    )
    ctx_b = app_facade.verify_session(org_b.token)
    _seed_customer_with_prediction(app_container, ctx_b.org_id)
    app_facade.compute_revenue_risk_snapshot(ctx_b)

    # Org A has no data of its own, so the same question must still honestly
    # say it cannot answer -- never leak org B's numbers.
    with pytest.raises(CopilotCannotAnswerError):
        app_facade.ask_copilot(ctx, "How much revenue is at risk?")
