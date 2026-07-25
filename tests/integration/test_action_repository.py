"""Action-layer repositories against real PostgreSQL: catalog, rules,
recommendations (append-only history + supersede), and effectiveness lookup.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.pagination import PageRequest
from retainx.domain.entities import (
    ActionCatalog,
    BusinessRule,
    ChurnPrediction,
    MlModel,
    Recommendation,
)
from retainx.domain.enums import (
    ActionCategory,
    ModelStatus,
    ModelType,
    RecommendationStatus,
    RiskBand,
    RuleEffect,
)
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.repositories import (
    SqlActionCatalogRepository,
    SqlBusinessRuleRepository,
    SqlChurnPredictionRepository,
    SqlMlModelRepository,
    SqlRecommendationRepository,
    SqlUserRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@pytest.fixture()
def org_id(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("actionrepo"),
            password=KNOWN_PASSWORD,
            full_name="Action Repo Admin",
        )
    )
    return result.organization.id


def test_action_catalog_get_by_code_and_list_active(app_container: Container, org_id: UUID) -> None:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlActionCatalogRepository(uow.session)
        repo.add(
            ActionCatalog(
                id=uuid4(),
                org_id=org_id,
                code="email",
                name="Retention email",
                category=ActionCategory.TOUCH,
                default_cost=Decimal("5.00"),
                default_success_prob=Decimal("0.10000"),
                parameters_schema={},
                is_active=True,
            )
        )
        repo.add(
            ActionCatalog(
                id=uuid4(),
                org_id=org_id,
                code="retired",
                name="Retired action",
                category=ActionCategory.TOUCH,
                default_cost=Decimal("1.00"),
                default_success_prob=Decimal("0.05000"),
                parameters_schema={},
                is_active=False,
            )
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlActionCatalogRepository(uow.session)
        by_code = repo.get_by_code(org_id, "email")
        assert by_code is not None
        assert by_code.name == "Retention email"
        active_codes = {a.code for a in repo.list_active(org_id)}
        assert active_codes == {"email"}  # inactive excluded
        assert repo.has_any(org_id) is True


def test_business_rules_ordered_by_priority(app_container: Container, org_id: UUID) -> None:
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        admin_id = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0].id
        repo = SqlBusinessRuleRepository(uow.session)
        repo.add(
            BusinessRule(
                id=uuid4(),
                org_id=org_id,
                name="Low priority",
                priority=50,
                conditions=[],
                effect=RuleEffect.REQUIRE_APPROVAL,
                effect_params={},
                is_active=True,
                created_by=admin_id,
            )
        )
        high_priority_id = uuid4()
        repo.add(
            BusinessRule(
                id=high_priority_id,
                org_id=org_id,
                name="High priority",
                priority=5,
                conditions=[],
                effect=RuleEffect.BLOCK,
                effect_params={},
                is_active=True,
                created_by=admin_id,
            )
        )
        repo.add(
            BusinessRule(
                id=uuid4(),
                org_id=org_id,
                name="Inactive",
                priority=1,
                conditions=[],
                effect=RuleEffect.FORCE_ESCALATE,
                effect_params={},
                is_active=False,
                created_by=admin_id,
            )
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlBusinessRuleRepository(uow.session)
        active_names = [r.name for r in repo.list_active_ordered(org_id)]
        all_names = [r.name for r in repo.list_all(org_id)]

    assert active_names == ["High priority", "Low priority"]  # ascending priority
    assert all_names == ["Inactive", "High priority", "Low priority"]  # includes inactive

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlBusinessRuleRepository(uow.session)
        repo.set_active(org_id, high_priority_id, False)
        uow.commit()
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        still_active = [
            r.name for r in SqlBusinessRuleRepository(uow.session).list_active_ordered(org_id)
        ]
    assert still_active == ["Low priority"]


def _seed_churn_prediction(container: Container, org_id: UUID, customer_id: UUID) -> UUID:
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
        training_data_hash="f" * 64,
        artifact_path="p",
        trained_by=None,
        trained_at=NOW,
    )
    prediction_id = uuid4()
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlMlModelRepository(uow.session).add(model)
        uow.session.flush()
        SqlChurnPredictionRepository(uow.session).add(
            ChurnPrediction(
                id=prediction_id,
                org_id=org_id,
                customer_id=customer_id,
                model_id=model.id,
                model_version=1,
                feature_set_version="fs_v1",
                feature_snapshot_id=uuid4(),
                scoring_run_id=uuid4(),
                predicted_at=NOW,
                probability=Decimal("0.8"),
                predicted_churn=True,
                risk_band=RiskBand.HIGH,
                prediction_metadata={},
            )
        )
        uow.commit()
    return prediction_id


def _recommendation(
    org_id: UUID,
    customer_id: UUID,
    prediction_id: UUID,
    action_id: UUID,
    *,
    rank: int,
    generated_at: datetime,
) -> Recommendation:
    return Recommendation(
        id=uuid4(),
        org_id=org_id,
        customer_id=customer_id,
        churn_prediction_id=prediction_id,
        action_id=action_id,
        rank=rank,
        rationale="test",
        reason_codes=["usage_decline"],
        success_probability=Decimal("0.20000"),
        estimated_cost=Decimal("10.00"),
        expected_value_saved=Decimal("5.00"),
        applied_rules=[],
        status=RecommendationStatus.PROPOSED,
        generated_at=generated_at,
    )


def test_recommendations_history_and_supersede(app_container: Container, org_id: UUID) -> None:
    customer_id = uuid4()
    prediction_id = _seed_churn_prediction(app_container, org_id, customer_id)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        action = ActionCatalog(
            id=uuid4(),
            org_id=org_id,
            code="email",
            name="Retention email",
            category=ActionCategory.TOUCH,
            default_cost=Decimal("5.00"),
            default_success_prob=Decimal("0.10000"),
            parameters_schema={},
            is_active=True,
        )
        SqlActionCatalogRepository(uow.session).add(action)
        uow.session.flush()
        # Older batch, then supersede-and-replace with the latest batch — the
        # same supersede-then-add sequence RecommendationService uses.
        recs_repo = SqlRecommendationRepository(uow.session)
        recs_repo.add_batch(
            [
                _recommendation(
                    org_id, customer_id, prediction_id, action.id, rank=1, generated_at=NOW
                )
            ]
        )
        uow.session.flush()
        recs_repo.supersede_proposed_for_customer(org_id, customer_id)
        recs_repo.add_batch(
            [
                _recommendation(
                    org_id,
                    customer_id,
                    prediction_id,
                    action.id,
                    rank=1,
                    generated_at=NOW + timedelta(minutes=5),
                )
            ]
        )
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        repo = SqlRecommendationRepository(uow.session)
        latest = repo.latest_for_customer(org_id, customer_id)
        assert len(latest) == 1
        assert latest[0].generated_at == NOW + timedelta(minutes=5)
        rec_id = latest[0].id

        # accept the latest recommendation directly.
        repo.update_status(org_id, rec_id, RecommendationStatus.ACCEPTED)
        uow.commit()

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        fetched = SqlRecommendationRepository(uow.session).get(org_id, rec_id)
        assert fetched is not None
        assert fetched.status is RecommendationStatus.ACCEPTED

    # A fresh generation run supersedes anything still `proposed` (the
    # already-accepted row above must be left alone).
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlRecommendationRepository(uow.session).add_batch(
            [
                _recommendation(
                    org_id,
                    customer_id,
                    prediction_id,
                    action.id,
                    rank=1,
                    generated_at=NOW + timedelta(minutes=10),
                )
            ]
        )
        uow.session.flush()
        superseded_count = SqlRecommendationRepository(uow.session).supersede_proposed_for_customer(
            org_id, customer_id
        )
        uow.commit()
    assert superseded_count == 1  # the fresh proposed row, not the accepted one

    with app_container.unit_of_work() as uow:
        uow.bind_org(org_id)
        final = {
            r.generated_at: r.status
            for r in SqlRecommendationRepository(uow.session).latest_for_customer(
                org_id, customer_id
            )
        }
    assert final == {NOW + timedelta(minutes=10): RecommendationStatus.SUPERSEDED}
