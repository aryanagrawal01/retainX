"""PostgreSQL row-level security enforcement on business tables (ADR-0003).

Proves isolation layer 3 works at the *database* level, independent of the
repository's WHERE clause: without the ``app.current_org`` GUC set, business
rows are invisible (fail closed); with it set, only the matching org's rows are
visible; and an INSERT whose org_id differs from the GUC is rejected by the
policy's WITH CHECK clause.

The application connects as the database superuser in the Docker/CI image, and
superusers bypass RLS even under FORCE. So these assertions run inside a
transaction that has switched to a dedicated non-superuser probe role via
``SET LOCAL ROLE`` — the honest condition under which the policies apply.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.pagination import PageRequest
from retainx.domain.entities import (
    ActionCatalog,
    BusinessRule,
    Campaign,
    CampaignMember,
    ChurnPrediction,
    ClvPrediction,
    Customer,
    MetricEvent,
    MlModel,
    Notification,
    Recommendation,
    Report,
    RevenueRiskSnapshot,
    RoiScenario,
)
from retainx.domain.enums import (
    ActionCategory,
    CampaignOutcome,
    CampaignStatus,
    CustomerStatus,
    ModelStatus,
    ModelType,
    RecommendationStatus,
    ReportType,
    RiskBand,
    RuleEffect,
    SegmentScheme,
)
from retainx.domain.read_models import CustomerFilter, CustomerUpsert
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.infrastructure.db.session import SqlAlchemyUnitOfWork
from retainx.infrastructure.repositories import (
    SqlActionCatalogRepository,
    SqlBusinessRuleRepository,
    SqlCampaignMemberRepository,
    SqlCampaignRepository,
    SqlChurnPredictionRepository,
    SqlClvPredictionRepository,
    SqlCustomerRepository,
    SqlMetricEventRepository,
    SqlMlModelRepository,
    SqlNotificationRepository,
    SqlRecommendationRepository,
    SqlReportRepository,
    SqlRevenueRiskSnapshotRepository,
    SqlRoiScenarioRepository,
    SqlSegmentRepository,
    SqlUserRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)
_PROBE_ROLE = "retainx_rls_probe"
_RLS_TABLES = (
    "customers",
    "transactions",
    "usage_events",
    "support_tickets",
    "payments",
    "nps_responses",
    "import_jobs",
    "data_profiles",
    "feature_snapshots",
    "health_scores",
    "org_settings",
    "segments",
    "segment_memberships",
    "ml_models",
    "churn_predictions",
    "clv_predictions",
    "revenue_risk_snapshots",
    "action_catalog",
    "business_rules",
    "recommendations",
    "action_effectiveness",
    "campaigns",
    "campaign_members",
    "roi_scenarios",
    "notifications",
    "reports",
    "metric_events",
)


@pytest.fixture(scope="module")
def probe_role(app_container: Container) -> Iterator[str]:
    """A non-superuser role the RLS tests switch into via SET LOCAL ROLE."""
    grants = ", ".join(_RLS_TABLES)
    with app_container.engine.connect() as conn:
        conn.execution_options(isolation_level="AUTOCOMMIT")
        conn.execute(
            text(
                f"DO $$ BEGIN "
                f"IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{_PROBE_ROLE}') "
                f"THEN CREATE ROLE {_PROBE_ROLE} NOLOGIN; END IF; END $$;"
            )
        )
        conn.execute(text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {grants} TO {_PROBE_ROLE}"))
        conn.execute(text(f"GRANT SELECT ON organizations TO {_PROBE_ROLE}"))
        conn.commit()
    yield _PROBE_ROLE
    with app_container.engine.connect() as conn:
        conn.execution_options(isolation_level="AUTOCOMMIT")
        conn.execute(text(f"DROP OWNED BY {_PROBE_ROLE}"))
        conn.execute(text(f"DROP ROLE IF EXISTS {_PROBE_ROLE}"))
        conn.commit()


def _register(app_facade: AppFacade) -> UUID:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("rls"),
            password=KNOWN_PASSWORD,
            full_name="RLS Admin",
        )
    )
    return result.organization.id


@pytest.fixture()
def two_orgs(app_facade: AppFacade) -> tuple[UUID, UUID]:
    return _register(app_facade), _register(app_facade)


def _seed_customer(container: Container, org_id: UUID, external_id: str) -> None:
    # Seeded as the superuser (RLS bypassed) so the probe-role assertions can
    # then prove RLS blocks/permits reads correctly.
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlCustomerRepository(uow.session).upsert_batch(
            org_id,
            [CustomerUpsert(external_customer_id=external_id, name="Acme", mrr=Decimal("100"))],
        )
        uow.commit()


def _as_probe(uow: SqlAlchemyUnitOfWork) -> None:
    uow.session.execute(text(f"SET LOCAL ROLE {_PROBE_ROLE}"))


@pytest.mark.usefixtures("probe_role")
def test_unset_guc_sees_no_rows(app_container: Container, two_orgs: tuple[UUID, UUID]) -> None:
    org_a, _ = two_orgs
    _seed_customer(app_container, org_a, "C1")
    with app_container.unit_of_work() as uow:
        _as_probe(uow)  # non-superuser; RLS applies. No GUC set -> fail closed.
        result = SqlCustomerRepository(uow.session).search(org_a, CustomerFilter(), PageRequest())
    assert result.total == 0


@pytest.mark.usefixtures("probe_role")
def test_guc_scopes_to_bound_org(app_container: Container, two_orgs: tuple[UUID, UUID]) -> None:
    org_a, org_b = two_orgs
    _seed_customer(app_container, org_a, "C1")

    with app_container.unit_of_work() as uow:
        _as_probe(uow)
        uow.bind_org(org_a)
        visible = SqlCustomerRepository(uow.session).search(org_a, CustomerFilter(), PageRequest())
    assert visible.total == 1

    with app_container.unit_of_work() as uow:
        _as_probe(uow)
        uow.bind_org(org_b)
        hidden = SqlCustomerRepository(uow.session).search(org_a, CustomerFilter(), PageRequest())
    assert hidden.total == 0


@pytest.mark.usefixtures("probe_role")
def test_with_check_blocks_foreign_org_insert(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    with pytest.raises(DBAPIError), app_container.unit_of_work() as uow:
        _as_probe(uow)
        uow.bind_org(org_a)
        uow.session.add(
            Customer(
                id=uuid4(),
                org_id=org_b,  # foreign org while bound to A
                external_customer_id="SMUGGLED",
                name="Smuggled",
                mrr=Decimal("0"),
                status=CustomerStatus.ACTIVE,
                attributes={},
            )
        )
        uow.commit()


def _seed_segment(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlSegmentRepository(uow.session).upsert(
            org_id, SegmentScheme.RFM, "Champions", "top customers", {}
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_segments_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_segment(app_container, org_a)

    def count_segments(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM segments")
            ).scalar_one()

    assert count_segments(None) == 0  # no GUC -> fail closed
    assert count_segments(org_a) == 1  # bound to owner
    assert count_segments(org_b) == 0  # bound to a different org


def _seed_ml_model(container: Container, org_id: UUID) -> None:
    from uuid import uuid4

    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlMlModelRepository(uow.session).add(
            MlModel(
                id=uuid4(),
                org_id=org_id,
                model_type=ModelType.CHURN,
                version=1,
                algorithm="logistic_regression",
                status=ModelStatus.STAGING,
                feature_set_version="fs_v1",
                hyperparameters={},
                metrics={},
                training_rows=600,
                training_data_hash="a" * 64,
                artifact_path="p",
                trained_by=None,
                trained_at=NOW,
            )
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_ml_models_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_ml_model(app_container, org_a)

    def count_models(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM ml_models")
            ).scalar_one()

    assert count_models(None) == 0  # no GUC -> fail closed
    assert count_models(org_a) == 1  # bound to owner
    assert count_models(org_b) == 0  # bound to a different org


def _seed_prediction(container: Container, org_id: UUID) -> None:
    from decimal import Decimal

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
        training_data_hash="a" * 64,
        artifact_path="p",
        trained_by=None,
        trained_at=NOW,
    )
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlMlModelRepository(uow.session).add(model)
        uow.session.flush()  # the prediction's FK needs the model row present first
        SqlChurnPredictionRepository(uow.session).add(
            ChurnPrediction(
                id=uuid4(),
                org_id=org_id,
                customer_id=uuid4(),
                model_id=model.id,
                model_version=1,
                feature_set_version="fs_v1",
                feature_snapshot_id=uuid4(),
                scoring_run_id=uuid4(),
                predicted_at=NOW,
                probability=Decimal("0.9"),
                predicted_churn=True,
                risk_band=RiskBand.CRITICAL,
                prediction_metadata={},
            )
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_churn_predictions_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_prediction(app_container, org_a)

    def count_predictions(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM churn_predictions")
            ).scalar_one()

    assert count_predictions(None) == 0  # no GUC -> fail closed
    assert count_predictions(org_a) == 1  # bound to owner
    assert count_predictions(org_b) == 0  # bound to a different org


def _seed_clv_prediction(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlClvPredictionRepository(uow.session).add(
            ClvPrediction(
                id=uuid4(),
                org_id=org_id,
                customer_id=uuid4(),
                model_id=None,
                predicted_at=NOW,
                expected_revenue_12m=Decimal("1200.00"),
                expected_revenue_24m=Decimal("2000.00"),
                expected_profit_12m=Decimal("840.00"),
                expected_lifespan_months=Decimal("18.0"),
                retention_value=Decimal("120.00"),
                method="heuristic",
            )
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_clv_predictions_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_clv_prediction(app_container, org_a)

    def count_predictions(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM clv_predictions")
            ).scalar_one()

    assert count_predictions(None) == 0  # no GUC -> fail closed
    assert count_predictions(org_a) == 1  # bound to owner
    assert count_predictions(org_b) == 0  # bound to a different org


def _seed_revenue_risk_snapshot(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlRevenueRiskSnapshotRepository(uow.session).add(
            RevenueRiskSnapshot(
                id=uuid4(),
                org_id=org_id,
                computed_at=NOW,
                mrr_at_risk=Decimal("500.00"),
                arr_at_risk=Decimal("6000.00"),
                breakdown={"region": {}, "product": {}, "segment": {}, "band": {}},
            )
        )
        uow.commit()


def _seed_action_catalog(container: Container, org_id: UUID) -> UUID:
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
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlActionCatalogRepository(uow.session).add(action)
        uow.commit()
    return action.id


@pytest.mark.usefixtures("probe_role")
def test_action_catalog_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_action_catalog(app_container, org_a)

    def count_actions(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM action_catalog")
            ).scalar_one()

    assert count_actions(None) == 0
    assert count_actions(org_a) == 1
    assert count_actions(org_b) == 0


def _seed_business_rule(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        admin = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0]
        SqlBusinessRuleRepository(uow.session).add(
            BusinessRule(
                id=uuid4(),
                org_id=org_id,
                name="Escalate Platinum accounts",
                priority=20,
                conditions=[{"field": "value_tier", "op": "eq", "value": "Platinum"}],
                effect=RuleEffect.FORCE_ESCALATE,
                effect_params={},
                is_active=True,
                created_by=admin.id,
            )
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_business_rules_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_business_rule(app_container, org_a)

    def count_rules(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM business_rules")
            ).scalar_one()

    assert count_rules(None) == 0
    assert count_rules(org_a) == 1
    assert count_rules(org_b) == 0


def _seed_recommendation(container: Container, org_id: UUID) -> None:
    action_id = _seed_action_catalog(container, org_id)
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlMlModelRepository(uow.session).add(
            MlModel(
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
                training_data_hash="d" * 64,
                artifact_path="p",
                trained_by=None,
                trained_at=NOW,
            )
        )
        uow.session.flush()
        model_id = uow.session.execute(
            text("SELECT id FROM ml_models WHERE org_id = :o"), {"o": org_id}
        ).scalar_one()
        prediction = ChurnPrediction(
            id=uuid4(),
            org_id=org_id,
            customer_id=uuid4(),
            model_id=model_id,
            model_version=1,
            feature_set_version="fs_v1",
            feature_snapshot_id=uuid4(),
            scoring_run_id=uuid4(),
            predicted_at=NOW,
            probability=Decimal("0.9"),
            predicted_churn=True,
            risk_band=RiskBand.CRITICAL,
            prediction_metadata={},
        )
        SqlChurnPredictionRepository(uow.session).add(prediction)
        uow.session.flush()
        SqlRecommendationRepository(uow.session).add_batch(
            [
                Recommendation(
                    id=uuid4(),
                    org_id=org_id,
                    customer_id=prediction.customer_id,
                    churn_prediction_id=prediction.id,
                    action_id=action_id,
                    rank=1,
                    rationale="test",
                    reason_codes=["usage_decline"],
                    success_probability=Decimal("0.10000"),
                    estimated_cost=Decimal("5.00"),
                    expected_value_saved=Decimal("0.00"),
                    applied_rules=[],
                    status=RecommendationStatus.PROPOSED,
                    generated_at=NOW,
                )
            ]
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_recommendations_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_recommendation(app_container, org_a)

    def count_recs(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM recommendations")
            ).scalar_one()

    assert count_recs(None) == 0
    assert count_recs(org_a) == 1
    assert count_recs(org_b) == 0


@pytest.mark.usefixtures("probe_role")
def test_revenue_risk_snapshots_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_revenue_risk_snapshot(app_container, org_a)

    def count_snapshots(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM revenue_risk_snapshots")
            ).scalar_one()

    assert count_snapshots(None) == 0  # no GUC -> fail closed
    assert count_snapshots(org_a) == 1  # bound to owner
    assert count_snapshots(org_b) == 0  # bound to a different org


def _seed_campaign(container: Container, org_id: UUID) -> tuple[UUID, UUID]:
    with container.unit_of_work() as uow:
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
        owner = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0]
        campaign = Campaign(
            id=uuid4(),
            org_id=org_id,
            name="Win-back",
            objective=None,
            action_id=action.id,
            action_params={},
            cohort_filter={},
            budget=Decimal("1000.00"),
            cost_per_customer=Decimal("10.00"),
            status=CampaignStatus.DRAFT,
            owner_id=owner.id,
        )
        SqlCampaignRepository(uow.session).add(campaign)
        uow.commit()
        return campaign.id, action.id


@pytest.mark.usefixtures("probe_role")
def test_campaigns_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_campaign(app_container, org_a)

    def count_campaigns(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM campaigns")
            ).scalar_one()

    assert count_campaigns(None) == 0
    assert count_campaigns(org_a) == 1
    assert count_campaigns(org_b) == 0


@pytest.mark.usefixtures("probe_role")
def test_campaign_members_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    campaign_id, _ = _seed_campaign(app_container, org_a)
    with app_container.unit_of_work() as uow:
        uow.bind_org(org_a)
        SqlCustomerRepository(uow.session).upsert_batch(
            org_a, [CustomerUpsert(external_customer_id="C1", name="Acme", mrr=Decimal("100"))]
        )
        uow.session.flush()  # sessions are not autoflushed (session.py)
        customer = SqlCustomerRepository(uow.session).get_by_external_id(org_a, "C1")
        assert customer is not None
        SqlCampaignMemberRepository(uow.session).add_batch(
            [
                CampaignMember(
                    id=uuid4(),
                    org_id=org_a,
                    campaign_id=campaign_id,
                    customer_id=customer.id,
                    baseline_churn_prob=Decimal("0.30000"),
                    baseline_mrr=Decimal("100.00"),
                    outcome=CampaignOutcome.PENDING,
                )
            ]
        )
        uow.commit()

    def count_members(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM campaign_members")
            ).scalar_one()

    assert count_members(None) == 0
    assert count_members(org_a) == 1
    assert count_members(org_b) == 0


def _seed_roi_scenario(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        owner = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0]
        SqlRoiScenarioRepository(uow.session).add(
            RoiScenario(
                id=uuid4(),
                org_id=org_id,
                name="Scenario",
                created_by=owner.id,
                inputs={"action_code": "email"},
                results={"cohort_size": 0},
            )
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_roi_scenarios_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_roi_scenario(app_container, org_a)

    def count_scenarios(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM roi_scenarios")
            ).scalar_one()

    assert count_scenarios(None) == 0
    assert count_scenarios(org_a) == 1
    assert count_scenarios(org_b) == 0


def _seed_notification(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        user = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0]
        SqlNotificationRepository(uow.session).add(
            Notification(
                id=uuid4(),
                org_id=org_id,
                user_id=user.id,
                type="critical_risk_customers",
                title="Critical risk customers",
                body=None,
                link_entity_type=None,
                link_entity_id=None,
                read_at=None,
            )
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_notifications_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_notification(app_container, org_a)

    def count_notifications(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM notifications")
            ).scalar_one()

    assert count_notifications(None) == 0
    assert count_notifications(org_a) == 1
    assert count_notifications(org_b) == 0


def _seed_report(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        user = SqlUserRepository(uow.session).list_page(org_id, PageRequest()).items[0]
        SqlReportRepository(uow.session).add(
            Report(
                id=uuid4(),
                org_id=org_id,
                report_type=ReportType.EXECUTIVE,
                title="Executive Summary",
                generated_by=user.id,
                parameters={},
                data_as_of=NOW,
                file_path="reports/x.pdf",
            )
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_reports_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_report(app_container, org_a)

    def count_reports(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM reports")
            ).scalar_one()

    assert count_reports(None) == 0
    assert count_reports(org_a) == 1
    assert count_reports(org_b) == 0


def _seed_metric_event(container: Container, org_id: UUID) -> None:
    with container.unit_of_work() as uow:
        uow.bind_org(org_id)
        SqlMetricEventRepository(uow.session).add(
            MetricEvent(
                id=uuid4(),
                org_id=org_id,
                metric_name="scoring_run",
                value=Decimal("1"),
                recorded_at=NOW,
            )
        )
        uow.commit()


@pytest.mark.usefixtures("probe_role")
def test_metric_events_rls_scopes_to_bound_org(
    app_container: Container, two_orgs: tuple[UUID, UUID]
) -> None:
    org_a, org_b = two_orgs
    _seed_metric_event(app_container, org_a)

    def count_events(bind: UUID | None) -> int:
        with app_container.unit_of_work() as uow:
            _as_probe(uow)
            if bind is not None:
                uow.bind_org(bind)
            return uow.session.execute(  # type: ignore[no-any-return]
                text("SELECT count(*) FROM metric_events")
            ).scalar_one()

    assert count_events(None) == 0
    assert count_events(org_a) == 1
    assert count_events(org_b) == 0
