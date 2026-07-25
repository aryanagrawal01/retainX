"""Tenant-isolation security suite (merge blocker; ARCHITECTURE.md section 18).

Two real organizations in PostgreSQL; every repository and service read/write
path is exercised from org A against org B's identifiers and must come back
empty / NotFound. Grows with every milestone that adds tenant-owned tables.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from retainx.app.container import Container
from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.exceptions import NotFoundError
from retainx.core.pagination import PageRequest
from retainx.domain.entities import (
    ActionCatalog,
    ChurnPrediction,
    ClvPrediction,
    MlModel,
    RevenueRiskSnapshot,
)
from retainx.domain.enums import (
    ActionCategory,
    ImportEntityType,
    ModelStatus,
    ModelType,
    RiskBand,
    Role,
    RuleEffect,
    SegmentScheme,
)
from retainx.domain.read_models import CustomerFilter, CustomerUpsert
from retainx.features.auth.schemas import AuthResult, RegisterOrgRequest
from retainx.features.business_rules.schemas import CreateRuleRequest
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest
from retainx.features.organization.schemas import InviteUserRequest
from retainx.features.roi.schemas import ScenarioRequest
from retainx.features.settings.schemas import UpdateHealthSettingsRequest
from retainx.infrastructure.repositories import (
    SqlActionCatalogRepository,
    SqlAuditLogRepository,
    SqlChurnPredictionRepository,
    SqlClvPredictionRepository,
    SqlCustomerRepository,
    SqlInvitationRepository,
    SqlMlModelRepository,
    SqlRevenueRiskSnapshotRepository,
    SqlSessionRepository,
    SqlUserRepository,
)
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


def _register(facade: AppFacade) -> tuple[AuthResult, AuthContext]:
    result = facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("iso"),
            password=KNOWN_PASSWORD,
            full_name="Org Admin",
        )
    )
    return result, facade.verify_session(result.token)


@pytest.fixture()
def two_orgs(app_facade: AppFacade) -> tuple[AuthResult, AuthContext, AuthResult, AuthContext]:
    result_a, ctx_a = _register(app_facade)
    result_b, ctx_b = _register(app_facade)
    return result_a, ctx_a, result_b, ctx_b


class TestRepositoryScoping:
    def test_user_reads_cannot_cross_orgs(
        self,
        app_container: Container,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        result_a, ctx_a, result_b, ctx_b = two_orgs
        with app_container.session_factory() as session:
            users = SqlUserRepository(session)
            # Existence must not leak: B's user id through A's scope is None.
            assert users.get(ctx_a.org_id, ctx_b.user_id) is None
            assert users.get(ctx_b.org_id, ctx_a.user_id) is None

            emails_a = {u.email for u in users.list_page(ctx_a.org_id, PageRequest()).items}
            assert result_b.user.email not in emails_a
            assert users.count_active_admins(ctx_a.org_id) == 1

    def test_invitation_reads_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        invitation = app_facade.invite_user(
            ctx_b, InviteUserRequest(email=unique_email("iso-inv"), role=Role.ANALYST)
        )
        with app_container.session_factory() as session:
            invitations = SqlInvitationRepository(session)
            assert invitations.get(ctx_b.org_id, invitation.id) is not None
            assert invitations.get(ctx_a.org_id, invitation.id) is None

    def test_audit_listing_is_org_scoped(
        self,
        app_container: Container,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        with app_container.session_factory() as session:
            audit = SqlAuditLogRepository(session)
            page = audit.list_page(ctx_a.org_id, PageRequest(page_size=200))
            assert page.total > 0  # registration wrote rows
            assert all(entry.org_id == ctx_a.org_id for entry in page.items)
            assert all(entry.actor_id != ctx_b.user_id for entry in page.items)

    def test_session_revocation_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, result_b, ctx_b = two_orgs
        with app_container.unit_of_work() as uow:
            revoked = SqlSessionRepository(uow.session).revoke_all_for_user(
                ctx_a.org_id, ctx_b.user_id, app_container.clock.now()
            )
            uow.commit()
        assert revoked == 0
        # B's session must still verify after A's revocation attempt.
        assert app_facade.verify_session(result_b.token).user_id == ctx_b.user_id


class TestServiceScoping:
    def test_cross_org_user_management_is_not_found(
        self,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        with pytest.raises(NotFoundError):
            app_facade.set_user_role(ctx_a, ctx_b.user_id, Role.READONLY)
        with pytest.raises(NotFoundError):
            app_facade.deactivate_user(ctx_a, ctx_b.user_id)

    def test_get_org_returns_only_own_org(
        self,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        result_a, ctx_a, result_b, ctx_b = two_orgs
        assert app_facade.get_org(ctx_a).id == result_a.organization.id
        assert app_facade.get_org(ctx_b).id == result_b.organization.id

    def test_audit_dtos_never_reference_other_org_actors(
        self,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        page = app_facade.list_audit_logs(ctx_a, PageRequest(page_size=200))
        actor_ids = {entry.actor_id for entry in page.items}
        assert ctx_b.user_id not in actor_ids

    def test_customers_and_jobs_cannot_cross_orgs(
        self,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        # Org B imports a customer; org A must never see it.
        content = b"external_customer_id,name,mrr\nB1,Beta,500\n"
        mapping = {
            "external_customer_id": "external_customer_id",
            "name": "name",
            "mrr": "mrr",
        }
        job_b = app_facade.create_import_job(
            ctx_b, ImportEntityType.CUSTOMERS, "b.csv", content, mapping
        )
        app_facade.validate_import_job(ctx_b, job_b.id)
        app_facade.execute_import_job(ctx_b, job_b.id)

        assert app_facade.customer_stats(ctx_a).total == 0
        assert app_facade.list_customers(ctx_a, CustomerFilter(), PageRequest()).total == 0
        # Org A cannot read org B's import job or its data profile.
        with pytest.raises(NotFoundError):
            app_facade.get_import_job(ctx_a, job_b.id)
        with pytest.raises(NotFoundError):
            app_facade.get_data_profile(ctx_a, job_b.id)

        # Nor org B's Customer 360 (FR-DASH-03, M13).
        customer_b = app_facade.list_customers(ctx_b, CustomerFilter(), PageRequest()).items[0]
        with pytest.raises(NotFoundError):
            app_facade.get_customer_360(ctx_a, customer_b.id)

    def test_features_cannot_cross_orgs(
        self,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        content = b"external_customer_id,name,mrr\nB1,Beta,500\n"
        mapping = {"external_customer_id": "external_customer_id", "name": "name", "mrr": "mrr"}
        job_b = app_facade.create_import_job(
            ctx_b, ImportEntityType.CUSTOMERS, "b.csv", content, mapping
        )
        app_facade.validate_import_job(ctx_b, job_b.id)
        app_facade.execute_import_job(ctx_b, job_b.id)
        app_facade.compute_features(ctx_b)

        customer_b = app_facade.list_customers(ctx_b, CustomerFilter(), PageRequest()).items[0]
        # Org A has run no features and cannot read org B's customer's features.
        assert app_facade.latest_feature_run_at(ctx_a) is None
        with pytest.raises(NotFoundError):
            app_facade.get_customer_features(ctx_a, customer_b.id)

    def test_health_and_settings_cannot_cross_orgs(
        self,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        content = b"external_customer_id,name,mrr\nB1,Beta,500\n"
        mapping = {"external_customer_id": "external_customer_id", "name": "name", "mrr": "mrr"}
        job_b = app_facade.create_import_job(
            ctx_b, ImportEntityType.CUSTOMERS, "b.csv", content, mapping
        )
        app_facade.validate_import_job(ctx_b, job_b.id)
        app_facade.execute_import_job(ctx_b, job_b.id)
        app_facade.compute_features(ctx_b)
        app_facade.run_health_scoring(ctx_b)
        app_facade.update_health_settings(
            ctx_b, UpdateHealthSettingsRequest(observation_window_days=45)
        )

        customer_b = app_facade.list_customers(ctx_b, CustomerFilter(), PageRequest()).items[0]
        # Org A sees no health and cannot read org B's customer's health.
        assert app_facade.get_health_distribution(ctx_a).total == 0
        with pytest.raises(NotFoundError):
            app_facade.get_customer_health(ctx_a, customer_b.id)
        # Org A's settings are its own defaults, not org B's change.
        assert app_facade.get_org_settings(ctx_a).observation_window_days != 45

    def test_segments_cannot_cross_orgs(
        self,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        content = b"external_customer_id,name,mrr\nB1,Beta,500\n"
        mapping = {"external_customer_id": "external_customer_id", "name": "name", "mrr": "mrr"}
        job_b = app_facade.create_import_job(
            ctx_b, ImportEntityType.CUSTOMERS, "b.csv", content, mapping
        )
        app_facade.validate_import_job(ctx_b, job_b.id)
        app_facade.execute_import_job(ctx_b, job_b.id)
        app_facade.compute_features(ctx_b)
        app_facade.run_rfm_segmentation(ctx_b)

        customer_b = app_facade.list_customers(ctx_b, CustomerFilter(), PageRequest()).items[0]
        # Org A ran no segmentation and cannot see org B's segments or memberships.
        assert app_facade.get_segment_stats(ctx_a, SegmentScheme.RFM).total_customers == 0
        assert app_facade.list_segments(ctx_a, SegmentScheme.RFM) == []
        with pytest.raises(NotFoundError):
            app_facade.get_customer_segments(ctx_a, customer_b.id)

    def test_models_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        # Org B registers a model directly in its own scope.
        model = MlModel(
            id=uuid4(),
            org_id=ctx_b.org_id,
            model_type=ModelType.CHURN,
            version=1,
            algorithm="logistic_regression",
            status=ModelStatus.PRODUCTION,
            feature_set_version="fs_v1",
            hyperparameters={},
            metrics={},
            training_rows=600,
            training_data_hash="b" * 64,
            artifact_path="p",
            trained_by=None,
            trained_at=datetime(2026, 7, 20, tzinfo=UTC),
        )
        with app_container.unit_of_work() as uow:
            uow.bind_org(ctx_b.org_id)
            SqlMlModelRepository(uow.session).add(model)
            uow.commit()

        # Org A sees none of org B's registry and cannot fetch B's model by id.
        assert app_facade.list_models(ctx_a) == []
        with pytest.raises(NotFoundError):
            app_facade.get_model(ctx_a, model.id)

    def test_predictions_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        # Org B has a production model and one prediction for its own customer.
        model = MlModel(
            id=uuid4(),
            org_id=ctx_b.org_id,
            model_type=ModelType.CHURN,
            version=1,
            algorithm="logistic_regression",
            status=ModelStatus.PRODUCTION,
            feature_set_version="fs_v1",
            hyperparameters={},
            metrics={},
            training_rows=600,
            training_data_hash="b" * 64,
            artifact_path="p",
            trained_by=None,
            trained_at=datetime(2026, 7, 20, tzinfo=UTC),
        )
        customer_b = uuid4()
        with app_container.unit_of_work() as uow:
            uow.bind_org(ctx_b.org_id)
            SqlMlModelRepository(uow.session).add(model)
            uow.session.flush()  # the prediction's FK needs the model row present first
            SqlChurnPredictionRepository(uow.session).add(
                ChurnPrediction(
                    id=uuid4(),
                    org_id=ctx_b.org_id,
                    customer_id=customer_b,
                    model_id=model.id,
                    model_version=1,
                    feature_set_version="fs_v1",
                    feature_snapshot_id=uuid4(),
                    scoring_run_id=uuid4(),
                    predicted_at=datetime(2026, 7, 20, tzinfo=UTC),
                    probability=Decimal("0.9"),
                    predicted_churn=True,
                    risk_band=RiskBand.CRITICAL,
                    prediction_metadata={},
                )
            )
            uow.commit()

        # Org A sees an empty prediction dashboard and cannot read B's customer.
        summary_a = app_facade.get_prediction_summary(ctx_a)
        assert summary_a.total_customers_scored == 0
        assert summary_a.serving_model is None
        with pytest.raises(NotFoundError):
            app_facade.get_latest_prediction(ctx_a, customer_b)

    def test_root_cause_clv_and_revenue_risk_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        customer_b = uuid4()
        model = MlModel(
            id=uuid4(),
            org_id=ctx_b.org_id,
            model_type=ModelType.CHURN,
            version=1,
            algorithm="logistic_regression",
            status=ModelStatus.PRODUCTION,
            feature_set_version="fs_v1",
            hyperparameters={},
            metrics={},
            training_rows=600,
            training_data_hash="c" * 64,
            artifact_path="p",
            trained_by=None,
            trained_at=datetime(2026, 7, 20, tzinfo=UTC),
        )
        with app_container.unit_of_work() as uow:
            uow.bind_org(ctx_b.org_id)
            SqlMlModelRepository(uow.session).add(model)
            uow.session.flush()  # the prediction's FK needs the model row present first
            SqlChurnPredictionRepository(uow.session).add(
                ChurnPrediction(
                    id=uuid4(),
                    org_id=ctx_b.org_id,
                    customer_id=customer_b,
                    model_id=model.id,
                    model_version=1,
                    feature_set_version="fs_v1",
                    feature_snapshot_id=uuid4(),
                    scoring_run_id=uuid4(),
                    predicted_at=datetime(2026, 7, 20, tzinfo=UTC),
                    probability=Decimal("0.9"),
                    predicted_churn=True,
                    risk_band=RiskBand.CRITICAL,
                    prediction_metadata={},
                    confidence=Decimal("0.8"),
                    shap_values=[{"feature": "recency_days", "value": 300, "shap": 1.2}],
                    reason_codes=["low_engagement"],
                )
            )
            SqlClvPredictionRepository(uow.session).add(
                ClvPrediction(
                    id=uuid4(),
                    org_id=ctx_b.org_id,
                    customer_id=customer_b,
                    model_id=None,
                    predicted_at=datetime(2026, 7, 20, tzinfo=UTC),
                    expected_revenue_12m=Decimal("1200.00"),
                    expected_revenue_24m=Decimal("2000.00"),
                    expected_profit_12m=Decimal("840.00"),
                    expected_lifespan_months=Decimal("18.0"),
                    retention_value=Decimal("120.00"),
                    method="heuristic",
                )
            )
            SqlRevenueRiskSnapshotRepository(uow.session).add(
                RevenueRiskSnapshot(
                    id=uuid4(),
                    org_id=ctx_b.org_id,
                    computed_at=datetime(2026, 7, 20, tzinfo=UTC),
                    mrr_at_risk=Decimal("500.00"),
                    arr_at_risk=Decimal("6000.00"),
                    breakdown={"region": {}, "product": {}, "segment": {}, "band": {}},
                )
            )
            uow.commit()

        # Org A cannot read any of org B's root-cause, CLV, or revenue-risk data.
        assert app_facade.get_org_drivers(ctx_a) == []
        with pytest.raises(NotFoundError):
            app_facade.get_customer_root_cause(ctx_a, customer_b)
        with pytest.raises(NotFoundError):
            app_facade.get_clv(ctx_a, customer_b)
        assert app_facade.get_top_clv_customers(ctx_a) == []
        assert app_facade.get_latest_revenue_risk(ctx_a) is None
        assert app_facade.get_revenue_risk_trend(ctx_a) == []
        assert app_facade.get_revenue_at_risk_queue(ctx_a) == []

    def test_recommendations_and_rules_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        app_facade.create_business_rule(
            ctx_b,
            CreateRuleRequest(
                name="B-only rule",
                priority=1,
                conditions=[{"field": "risk_band", "op": "eq", "value": "low"}],
                effect=RuleEffect.BLOCK,
            ),
        )
        model = MlModel(
            id=uuid4(),
            org_id=ctx_b.org_id,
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
            trained_at=datetime(2026, 7, 20, tzinfo=UTC),
        )
        with app_container.unit_of_work() as uow:
            uow.bind_org(ctx_b.org_id)
            SqlCustomerRepository(uow.session).upsert_batch(
                ctx_b.org_id,
                [CustomerUpsert(external_customer_id="B1", name="Beta", mrr=Decimal("100"))],
            )
            uow.session.flush()  # sessions are not autoflushed (session.py)
            customer_b_row = SqlCustomerRepository(uow.session).get_by_external_id(
                ctx_b.org_id, "B1"
            )
            assert customer_b_row is not None
            customer_b = customer_b_row.id
            SqlMlModelRepository(uow.session).add(model)
            uow.session.flush()
            SqlChurnPredictionRepository(uow.session).add(
                ChurnPrediction(
                    id=uuid4(),
                    org_id=ctx_b.org_id,
                    customer_id=customer_b,
                    model_id=model.id,
                    model_version=1,
                    feature_set_version="fs_v1",
                    feature_snapshot_id=uuid4(),
                    scoring_run_id=uuid4(),
                    predicted_at=datetime(2026, 7, 20, tzinfo=UTC),
                    probability=Decimal("0.9"),
                    predicted_churn=True,
                    risk_band=RiskBand.CRITICAL,
                    prediction_metadata={},
                    confidence=Decimal("0.8"),
                    shap_values=[],
                    reason_codes=["usage_decline"],
                )
            )
            uow.commit()
        recs_b = app_facade.generate_recommendations_for_customer(ctx_b, customer_b)
        assert len(recs_b) > 0

        # Org A never sees org B's custom rule, recommendations, or actions.
        rules_a = app_facade.list_business_rules(ctx_a)
        assert all(r.name != "B-only rule" for r in rules_a)
        assert app_facade.get_customer_recommendations(ctx_a, customer_b) == []
        with pytest.raises(NotFoundError):
            app_facade.accept_recommendation(ctx_a, recs_b[0].id)

    def test_campaigns_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        with app_container.unit_of_work() as uow:
            uow.bind_org(ctx_b.org_id)
            SqlActionCatalogRepository(uow.session).add(
                ActionCatalog(
                    id=uuid4(),
                    org_id=ctx_b.org_id,
                    code="email",
                    name="Retention email",
                    category=ActionCategory.TOUCH,
                    default_cost=Decimal("5.00"),
                    default_success_prob=Decimal("0.10000"),
                    parameters_schema={},
                    is_active=True,
                )
            )
            uow.commit()

        campaign_b = app_facade.create_campaign(
            ctx_b,
            CreateCampaignRequest(
                name="B-only campaign",
                objective=None,
                action_code="email",
                budget=Decimal("1000"),
                cost_per_customer=Decimal("10"),
                cohort_filter=CohortFilterDTO(),
            ),
        )
        app_facade.submit_campaign_for_approval(ctx_b, campaign_b.id)
        app_facade.approve_campaign(ctx_b, campaign_b.id)
        activated_b = app_facade.activate_campaign(ctx_b, campaign_b.id)
        assert activated_b.member_count == 0  # no customers seeded for org B

        # Org A never sees org B's campaign via list, get, members, or performance.
        campaigns_a = app_facade.list_campaigns(ctx_a, PageRequest())
        assert all(c.id != campaign_b.id for c in campaigns_a.items)
        with pytest.raises(NotFoundError):
            app_facade.get_campaign(ctx_a, campaign_b.id)
        assert app_facade.list_campaign_members(ctx_a, campaign_b.id) == []
        with pytest.raises(NotFoundError):
            app_facade.get_campaign_performance(ctx_a, campaign_b.id)
        with pytest.raises(NotFoundError):
            app_facade.approve_campaign(ctx_a, campaign_b.id)

    def test_roi_scenarios_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, ctx_b = two_orgs
        with app_container.unit_of_work() as uow:
            uow.bind_org(ctx_b.org_id)
            SqlActionCatalogRepository(uow.session).add(
                ActionCatalog(
                    id=uuid4(),
                    org_id=ctx_b.org_id,
                    code="email",
                    name="Retention email",
                    category=ActionCategory.TOUCH,
                    default_cost=Decimal("5.00"),
                    default_success_prob=Decimal("0.10000"),
                    parameters_schema={},
                    is_active=True,
                )
            )
            uow.commit()

        req = ScenarioRequest(
            action_code="email",
            cohort_filter=CohortFilterDTO(),
            cost_per_customer=Decimal("10"),
            expected_uplift=0.2,
        )
        result = app_facade.simulate_roi(ctx_b, req)
        scenario_b = app_facade.save_roi_scenario(ctx_b, "B-only scenario", req, result)

        # Org A never sees org B's scenario via list, compare, or conversion.
        scenarios_a = app_facade.list_roi_scenarios(ctx_a)
        assert all(s.id != scenario_b.id for s in scenarios_a)
        with pytest.raises(NotFoundError):
            app_facade.compare_roi_scenarios(ctx_a, [scenario_b.id])
        with pytest.raises(NotFoundError):
            app_facade.convert_scenario_to_campaign(ctx_a, scenario_b.id)

    def test_notifications_reports_and_system_health_cannot_cross_orgs(
        self,
        app_container: Container,
        app_facade: AppFacade,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        from retainx.domain.enums import ReportType
        from retainx.features.reports.schemas import GenerateReportRequest

        _, ctx_a, _, ctx_b = two_orgs
        content = b"external_customer_id,name,mrr\nB1,Beta,500\n"
        mapping = {"external_customer_id": "external_customer_id", "name": "name", "mrr": "mrr"}
        job_b = app_facade.create_import_job(
            ctx_b, ImportEntityType.CUSTOMERS, "b.csv", content, mapping
        )
        app_facade.validate_import_job(ctx_b, job_b.id)
        app_facade.execute_import_job(ctx_b, job_b.id)  # emits IMPORT_COMPLETED + a metric

        report_b = app_facade.generate_report(
            ctx_b, GenerateReportRequest(report_type=ReportType.EXECUTIVE)
        )

        # Org A never sees org B's notifications, reports, or metric-driven
        # system health counters.
        assert app_facade.list_notifications(ctx_a, PageRequest()).total == 0
        assert app_facade.list_reports(ctx_a, PageRequest()).total == 0
        with pytest.raises(NotFoundError):
            app_facade.download_report(ctx_a, report_b.id)

        health_a = app_facade.get_system_health(ctx_a)
        health_b = app_facade.get_system_health(ctx_b)
        by_name_b = {c.metric_name for c in health_b.counters}
        assert "import_completed" in by_name_b
        assert not any(c.metric_name == "import_completed" for c in health_a.counters)


class TestTenantGucPlumbing:
    """RLS layer-3 plumbing: the GUC is transaction-local. DB-level policy
    enforcement on business tables is proven in tests/security/test_rls.py."""

    def test_bind_org_sets_transaction_local_guc(
        self,
        app_container: Container,
        two_orgs: tuple[AuthResult, AuthContext, AuthResult, AuthContext],
    ) -> None:
        _, ctx_a, _, _ = two_orgs
        with app_container.unit_of_work() as uow:
            uow.bind_org(ctx_a.org_id)
            value = uow.session.execute(
                text("SELECT current_setting('app.current_org', true)")
            ).scalar_one()
            assert value == str(ctx_a.org_id)

        # A new transaction must not inherit the binding.
        with app_container.unit_of_work() as uow:
            value = uow.session.execute(
                text("SELECT current_setting('app.current_org', true)")
            ).scalar_one_or_none()
            assert value in (None, "")
