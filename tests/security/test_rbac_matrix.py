"""RBAC security suite: every guarded service method x every role.

Expected outcomes come from the permission matrix (ARCHITECTURE.md section
17.3). This suite is a merge blocker and grows with every milestone that adds
guarded surfaces.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import cast
from uuid import uuid4

import pytest

from retainx.core.auth_context import AuthContext
from retainx.core.authz import PERMISSION_MATRIX, Permission
from retainx.core.exceptions import PermissionDeniedError
from retainx.core.pagination import PageRequest
from retainx.domain.entities import ActionCatalog, ChurnPrediction, FeatureSnapshot, MlModel
from retainx.domain.enums import (
    ActionCategory,
    CustomerStatus,
    ImportEntityType,
    ModelStatus,
    ModelType,
    RiskBand,
    Role,
)
from retainx.domain.read_models import CustomerFilter, CustomerUpsert
from retainx.features.campaigns.schemas import CohortFilterDTO, CreateCampaignRequest
from retainx.features.churn.schemas import TrainRequest
from retainx.features.clv.schemas import ClvTrainRequest
from retainx.features.organization.schemas import InviteUserRequest, UpdateOrgRequest
from retainx.features.roi.schemas import ScenarioRequest
from tests.factories import FIXED_NOW, unique_email
from tests.harness import Harness

_CUSTOMER_CSV = b"external_customer_id,name,mrr,status\nC1,Acme,100,active\n"
_CUSTOMER_MAPPING = {
    "external_customer_id": "external_customer_id",
    "name": "name",
    "mrr": "mrr",
    "status": "status",
}

# Every guarded method: (label, permission, invoker). The invoker sets up any
# data the ALLOWED path needs, so a pass truly exercises the method body.
GuardedCall = tuple[str, Permission, Callable[[Harness, object], object]]


def _get_org(h: Harness, ctx: object) -> object:
    return h.org_service.get_org(ctx)  # type: ignore[arg-type]


def _update_org(h: Harness, ctx: object) -> object:
    return h.org_service.update_org(ctx, UpdateOrgRequest(name="Renamed Co"))  # type: ignore[arg-type]


def _list_users(h: Harness, ctx: object) -> object:
    return h.org_service.list_users(ctx, PageRequest())  # type: ignore[arg-type]


def _invite_user(h: Harness, ctx: object) -> object:
    return h.org_service.invite_user(  # type: ignore[arg-type]
        ctx, InviteUserRequest(email=unique_email(), role=Role.ANALYST)
    )


def _set_user_role(h: Harness, ctx: object) -> object:
    target = h.seed_member(h.last_org, role=Role.ANALYST)
    return h.org_service.set_user_role(ctx, target.id, Role.EXECUTIVE)  # type: ignore[arg-type]


def _deactivate_user(h: Harness, ctx: object) -> object:
    target = h.seed_member(h.last_org, role=Role.ANALYST)
    return h.org_service.deactivate_user(ctx, target.id)  # type: ignore[arg-type]


def _list_audit(h: Harness, ctx: object) -> object:
    return h.audit_service.list_page(ctx, PageRequest())  # type: ignore[arg-type]


def _import_preview(h: Harness, ctx: object) -> object:
    return h.import_service.preview(  # type: ignore[arg-type]
        ctx, ImportEntityType.CUSTOMERS, "c.csv", _CUSTOMER_CSV
    )


def _import_create(h: Harness, ctx: object) -> object:
    return h.import_service.create_import_job(  # type: ignore[arg-type]
        ctx, ImportEntityType.CUSTOMERS, "c.csv", _CUSTOMER_CSV, _CUSTOMER_MAPPING
    )


def _import_list(h: Harness, ctx: object) -> object:
    return h.import_service.list_jobs(ctx, PageRequest())  # type: ignore[arg-type]


def _customer_list(h: Harness, ctx: object) -> object:
    return h.customer_service.list_customers(ctx, CustomerFilter(), PageRequest())  # type: ignore[arg-type]


def _customer_stats(h: Harness, ctx: object) -> object:
    return h.customer_service.stats(ctx)  # type: ignore[arg-type]


def _customer_360(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    h.customers.upsert_batch(
        auth.org_id, [CustomerUpsert(external_customer_id="C1", name="C1", mrr=Decimal("100"))]
    )
    customer = h.customers.get_by_external_id(auth.org_id, "C1")
    assert customer is not None
    return h.customer_service.get_customer_360(auth, customer.id)


def _feature_definitions(h: Harness, ctx: object) -> object:
    return h.feature_service.list_definitions(ctx)  # type: ignore[arg-type]


def _feature_compute(h: Harness, ctx: object) -> object:
    return h.feature_service.compute_features(ctx)  # type: ignore[arg-type]


def _feature_latest_run(h: Harness, ctx: object) -> object:
    return h.feature_service.latest_run_at(ctx)  # type: ignore[arg-type]


def _health_run(h: Harness, ctx: object) -> object:
    return h.health_service.run_scoring(ctx)  # type: ignore[arg-type]


def _health_distribution(h: Harness, ctx: object) -> object:
    return h.health_service.get_distribution(ctx)  # type: ignore[arg-type]


def _settings_get(h: Harness, ctx: object) -> object:
    return h.settings_service.get_settings(ctx)  # type: ignore[arg-type]


def _settings_update(h: Harness, ctx: object) -> object:
    from retainx.features.settings.schemas import UpdateHealthSettingsRequest

    return h.settings_service.update_health_settings(  # type: ignore[arg-type]
        ctx, UpdateHealthSettingsRequest(health_weights={"rfm": 1.0})
    )


def _segment_run(h: Harness, ctx: object) -> object:
    return h.segmentation_service.run_rfm(ctx)  # type: ignore[arg-type]


def _segment_stats(h: Harness, ctx: object) -> object:
    from retainx.domain.enums import SegmentScheme

    return h.segmentation_service.get_scheme_stats(ctx, SegmentScheme.RFM)  # type: ignore[arg-type]


def _seed_churn_labels(h: Harness, org_id: object) -> None:
    cutoff = FIXED_NOW - timedelta(days=200)
    churn_date = (FIXED_NOW - timedelta(days=170)).date()
    for i in range(60):
        positive = i % 3 == 0
        ext = f"C{i}"
        h.customers.upsert_batch(
            org_id,  # type: ignore[arg-type]
            [
                CustomerUpsert(
                    external_customer_id=ext,
                    name=ext,
                    mrr=Decimal("100"),
                    status=CustomerStatus.CHURNED if positive else CustomerStatus.ACTIVE,
                    churned_at=churn_date if positive else None,
                )
            ],
        )
        customer = h.customers.get_by_external_id(org_id, ext)  # type: ignore[arg-type]
        assert customer is not None
        h.feature_snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,  # type: ignore[arg-type]
                customer_id=customer.id,
                feature_set_version="fs_v1",
                computed_at=cutoff + timedelta(hours=i),
                features={
                    "recency_days": (300.0 if positive else 10.0) + i * 0.01,
                    "usage_events_30d": 1.0 if positive else 40.0,
                    "frequency_365d": 1.0 if positive else 12.0,
                },
            )
        )


def _model_train(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    _seed_churn_labels(h, auth.org_id)
    return h.churn_service.train_model(auth, TrainRequest())


def _model_list(h: Harness, ctx: object) -> object:
    return h.churn_service.list_models(cast(AuthContext, ctx))


def _seed_production_model(h: Harness, org_id: object) -> object:
    """Register a tiny production model + a scoreable customer without paying
    for a full training run. Returns the scoreable customer's id."""
    import numpy as np

    from retainx.domain.enums import ModelAlgorithm
    from retainx.ml.calibration import PlattCalibrator
    from retainx.ml.models import LogisticRegression, StandardScaler
    from retainx.ml.pipeline import TrainedChurnModel
    from retainx.ml.registry import serialize_model

    rng = np.random.RandomState(0)
    x = rng.randn(40, 3)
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
    path = h.file_store.save_bytes(org_id, "models", "m.joblib", serialize_model(trained))  # type: ignore[arg-type]
    h.ml_models.add(
        MlModel(
            id=uuid4(),
            org_id=org_id,  # type: ignore[arg-type]
            model_type=ModelType.CHURN,
            version=1,
            algorithm="logistic_regression",
            status=ModelStatus.PRODUCTION,
            feature_set_version="fs_v1",
            hyperparameters={},
            metrics={"roc_auc": 0.8},
            training_rows=40,
            training_data_hash="0" * 64,
            artifact_path=path,
            trained_by=None,
            trained_at=h.clock.now(),
        )
    )
    h.customers.upsert_batch(
        org_id,  # type: ignore[arg-type]
        [CustomerUpsert(external_customer_id="SC", name="SC", mrr=Decimal("100"))],
    )
    customer = h.customers.get_by_external_id(org_id, "SC")  # type: ignore[arg-type]
    assert customer is not None
    h.feature_snapshots.add(
        FeatureSnapshot(
            id=uuid4(),
            org_id=org_id,  # type: ignore[arg-type]
            customer_id=customer.id,
            feature_set_version="fs_v1",
            computed_at=FIXED_NOW,
            features={"recency_days": 10.0, "usage_events_30d": 40.0, "frequency_365d": 12.0},
        )
    )
    return customer.id


def _prediction_score_all(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    _seed_production_model(h, auth.org_id)
    return h.churn_scoring_service.score_all(auth)


def _prediction_score_customer(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    customer_id = _seed_production_model(h, auth.org_id)
    return h.churn_scoring_service.score_customer(auth, customer_id)  # type: ignore[arg-type]


def _prediction_summary(h: Harness, ctx: object) -> object:
    return h.churn_scoring_service.get_summary(cast(AuthContext, ctx))


def _model_promote(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    # Seed a staging model directly so the ALLOWED path has one to promote
    # without paying for a full training run in the matrix sweep.
    #
    # The metrics must record a passed quality gate: promote_model refuses a
    # model that failed it, and that refusal happens before the permission
    # check this matrix exists to exercise. Gate behaviour has its own tests.
    model = MlModel(
        id=uuid4(),
        org_id=auth.org_id,
        model_type=ModelType.CHURN,
        version=1,
        algorithm="logistic_regression",
        status=ModelStatus.STAGING,
        feature_set_version="fs_v1",
        hyperparameters={},
        metrics={"passed_quality_gate": True},
        training_rows=60,
        training_data_hash="0" * 64,
        artifact_path="p",
        trained_by=auth.user_id,
        trained_at=h.clock.now(),
    )
    h.ml_models.add(model)
    return h.churn_service.promote_model(auth, model.id)


def _seed_clv_labels(h: Harness, org_id: object) -> None:
    """Seed >= min_rows snapshots whose 365-day revenue window has fully
    elapsed relative to FIXED_NOW, so CLV training has labeled data."""
    cutoff = FIXED_NOW - timedelta(days=400)
    for i in range(45):
        ext = f"CLV{i}"
        h.customers.upsert_batch(
            org_id,  # type: ignore[arg-type]
            [CustomerUpsert(external_customer_id=ext, name=ext, mrr=Decimal("100"))],
        )
        customer = h.customers.get_by_external_id(org_id, ext)  # type: ignore[arg-type]
        assert customer is not None
        computed_at = cutoff + timedelta(hours=i)
        h.feature_snapshots.add(
            FeatureSnapshot(
                id=uuid4(),
                org_id=org_id,  # type: ignore[arg-type]
                customer_id=customer.id,
                feature_set_version="fs_v1",
                computed_at=computed_at,
                features={"mrr": 100.0, "recency_days": 10.0 + i * 0.1},
            )
        )
        h.clv_training_data.add_revenue_event(
            org_id,  # type: ignore[arg-type]
            customer.id,
            computed_at + timedelta(days=30),
            Decimal("100"),
        )


def _clv_train(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    _seed_clv_labels(h, auth.org_id)
    return h.clv_service.train_model(auth, ClvTrainRequest())


def _clv_list(h: Harness, ctx: object) -> object:
    return h.clv_service.list_models(cast(AuthContext, ctx))


def _clv_predict_all(h: Harness, ctx: object) -> object:
    return h.clv_service.predict_all(cast(AuthContext, ctx))


def _clv_top(h: Harness, ctx: object) -> object:
    return h.clv_service.get_top_by_retention_value(cast(AuthContext, ctx))


def _revenue_risk_compute(h: Harness, ctx: object) -> object:
    return h.revenue_risk_service.compute_snapshot(cast(AuthContext, ctx))


def _revenue_risk_latest(h: Harness, ctx: object) -> object:
    return h.revenue_risk_service.get_latest(cast(AuthContext, ctx))


def _root_cause_org_drivers(h: Harness, ctx: object) -> object:
    return h.root_cause_service.get_org_drivers(cast(AuthContext, ctx))


def _seed_recommendable_customer(h: Harness, org_id: object, ext: str = "REC1") -> None:
    h.customers.upsert_batch(
        org_id,  # type: ignore[arg-type]
        [CustomerUpsert(external_customer_id=ext, name=ext, mrr=Decimal("100"))],
    )
    customer = h.customers.get_by_external_id(org_id, ext)  # type: ignore[arg-type]
    assert customer is not None
    h.churn_predictions.add(
        ChurnPrediction(
            id=uuid4(),
            org_id=org_id,  # type: ignore[arg-type]
            customer_id=customer.id,
            model_id=uuid4(),
            model_version=1,
            feature_set_version="fs_v1",
            feature_snapshot_id=uuid4(),
            scoring_run_id=uuid4(),
            predicted_at=FIXED_NOW,
            probability=Decimal("0.7"),
            predicted_churn=True,
            risk_band=RiskBand.HIGH,
            prediction_metadata={},
            confidence=Decimal("0.6"),
            shap_values=[],
            reason_codes=["usage_decline"],
        )
    )


def _recommendation_generate_batch(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    _seed_recommendable_customer(h, auth.org_id)
    return h.recommendation_service.generate_batch(auth)


def _recommendation_get_customer(h: Harness, ctx: object) -> object:
    return h.recommendation_service.get_customer_recommendations(cast(AuthContext, ctx), uuid4())


def _rule_list(h: Harness, ctx: object) -> object:
    return h.business_rule_service.list_rules(cast(AuthContext, ctx))


def _seed_action_catalog(h: Harness, org_id: object) -> None:
    h.action_catalog.add(
        ActionCatalog(
            id=uuid4(),
            org_id=org_id,  # type: ignore[arg-type]
            code="email",
            name="Retention email",
            category=ActionCategory.TOUCH,
            default_cost=Decimal("5.00"),
            default_success_prob=Decimal("0.10000"),
            parameters_schema={},
            is_active=True,
        )
    )


def _campaign_create(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    _seed_action_catalog(h, auth.org_id)
    return h.campaign_service.create_campaign(
        auth,
        CreateCampaignRequest(
            name="Test campaign",
            action_code="email",
            budget=Decimal("1000"),
            cost_per_customer=Decimal("10"),
            cohort_filter=CohortFilterDTO(),
        ),
    )


def _campaign_approve(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    admin = h.ctx_for(h.seed_member(h.orgs.get(auth.org_id), role=Role.ADMIN))  # type: ignore[arg-type]
    _seed_action_catalog(h, auth.org_id)
    campaign = h.campaign_service.create_campaign(
        admin,
        CreateCampaignRequest(
            name="Test campaign",
            action_code="email",
            budget=Decimal("1000"),
            cost_per_customer=Decimal("10"),
            cohort_filter=CohortFilterDTO(),
        ),
    )
    h.campaign_service.submit_for_approval(admin, campaign.id)
    return h.campaign_service.approve(auth, campaign.id)


def _campaign_list(h: Harness, ctx: object) -> object:
    return h.campaign_service.list_campaigns(cast(AuthContext, ctx), PageRequest())


def _copilot_list_supported(h: Harness, ctx: object) -> object:
    return h.copilot_service.list_supported_questions(cast(AuthContext, ctx))


def _notification_list(h: Harness, ctx: object) -> object:
    return h.notification_service.list_notifications(cast(AuthContext, ctx), PageRequest())


def _report_generate(h: Harness, ctx: object) -> object:
    from retainx.domain.enums import ReportType
    from retainx.features.reports.schemas import GenerateReportRequest

    return h.report_service.generate_report(
        cast(AuthContext, ctx), GenerateReportRequest(report_type=ReportType.EXECUTIVE)
    )


def _report_list(h: Harness, ctx: object) -> object:
    return h.report_service.list_reports(cast(AuthContext, ctx), PageRequest())


def _system_health_view(h: Harness, ctx: object) -> object:
    return h.metrics_service.get_system_health(cast(AuthContext, ctx))


def _roi_simulate(h: Harness, ctx: object) -> object:
    auth = cast(AuthContext, ctx)
    _seed_action_catalog(h, auth.org_id)
    return h.roi_simulator_service.simulate(
        auth,
        ScenarioRequest(
            action_code="email",
            cohort_filter=CohortFilterDTO(),
            cost_per_customer=Decimal("10"),
            expected_uplift=0.1,
        ),
    )


GUARDED_CALLS: list[GuardedCall] = [
    ("OrganizationService.get_org", Permission.ORG_VIEW, _get_org),
    ("OrganizationService.update_org", Permission.ORG_MANAGE, _update_org),
    ("OrganizationService.list_users", Permission.ORG_MANAGE, _list_users),
    ("OrganizationService.invite_user", Permission.ORG_MANAGE, _invite_user),
    ("OrganizationService.set_user_role", Permission.ORG_MANAGE, _set_user_role),
    ("OrganizationService.deactivate_user", Permission.ORG_MANAGE, _deactivate_user),
    ("AuditService.list_page", Permission.AUDIT_VIEW, _list_audit),
    ("ImportService.preview", Permission.DATA_IMPORT, _import_preview),
    ("ImportService.create_import_job", Permission.DATA_IMPORT, _import_create),
    ("ImportService.list_jobs", Permission.DATA_IMPORT, _import_list),
    ("CustomerService.list_customers", Permission.CUSTOMER_VIEW, _customer_list),
    ("CustomerService.stats", Permission.CUSTOMER_VIEW, _customer_stats),
    ("CustomerService.get_customer_360", Permission.CUSTOMER_VIEW, _customer_360),
    ("FeatureEngineeringService.list_definitions", Permission.FEATURE_VIEW, _feature_definitions),
    ("FeatureEngineeringService.compute_features", Permission.FEATURE_COMPUTE, _feature_compute),
    ("FeatureEngineeringService.latest_run_at", Permission.FEATURE_VIEW, _feature_latest_run),
    ("HealthService.run_scoring", Permission.HEALTH_COMPUTE, _health_run),
    ("HealthService.get_distribution", Permission.HEALTH_VIEW, _health_distribution),
    ("SettingsService.get_settings", Permission.SETTINGS_VIEW, _settings_get),
    ("SettingsService.update_health_settings", Permission.SETTINGS_MANAGE, _settings_update),
    ("SegmentationService.run_rfm", Permission.SEGMENT_COMPUTE, _segment_run),
    ("SegmentationService.get_scheme_stats", Permission.SEGMENT_VIEW, _segment_stats),
    ("ChurnService.train_model", Permission.MODEL_TRAIN, _model_train),
    ("ChurnService.promote_model", Permission.MODEL_PROMOTE, _model_promote),
    ("ChurnService.list_models", Permission.MODEL_VIEW, _model_list),
    ("ChurnScoringService.score_all", Permission.PREDICTION_RUN, _prediction_score_all),
    ("ChurnScoringService.score_customer", Permission.PREDICTION_RUN, _prediction_score_customer),
    ("ChurnScoringService.get_summary", Permission.PREDICTION_VIEW, _prediction_summary),
    ("RootCauseService.get_org_drivers", Permission.PREDICTION_VIEW, _root_cause_org_drivers),
    ("ClvService.train_model", Permission.CLV_RUN, _clv_train),
    ("ClvService.list_models", Permission.CLV_VIEW, _clv_list),
    ("ClvService.predict_all", Permission.CLV_RUN, _clv_predict_all),
    ("ClvService.get_top_by_retention_value", Permission.CLV_VIEW, _clv_top),
    ("RevenueRiskService.compute_snapshot", Permission.REVENUE_RISK_RUN, _revenue_risk_compute),
    ("RevenueRiskService.get_latest", Permission.REVENUE_RISK_VIEW, _revenue_risk_latest),
    (
        "RecommendationService.generate_batch",
        Permission.RECOMMENDATION_RUN,
        _recommendation_generate_batch,
    ),
    (
        "RecommendationService.get_customer_recommendations",
        Permission.RECOMMENDATION_VIEW,
        _recommendation_get_customer,
    ),
    ("BusinessRuleService.list_rules", Permission.RULE_MANAGE, _rule_list),
    ("CampaignService.create_campaign", Permission.CAMPAIGN_MANAGE, _campaign_create),
    ("CampaignService.approve", Permission.CAMPAIGN_APPROVE, _campaign_approve),
    ("CampaignService.list_campaigns", Permission.CAMPAIGN_VIEW, _campaign_list),
    ("RoiSimulatorService.simulate", Permission.ROI_SIMULATE, _roi_simulate),
    (
        "CopilotService.list_supported_questions",
        Permission.COPILOT_ASK,
        _copilot_list_supported,
    ),
    ("NotificationService.list_notifications", Permission.NOTIFICATION_VIEW, _notification_list),
    ("ReportService.generate_report", Permission.REPORT_GENERATE, _report_generate),
    ("ReportService.list_reports", Permission.REPORT_VIEW, _report_list),
    ("MetricsService.get_system_health", Permission.SYSTEM_HEALTH_VIEW, _system_health_view),
]


def test_matrix_matches_architecture_document() -> None:
    """Section 17.3, verbatim."""
    assert PERMISSION_MATRIX[Permission.ORG_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.ORG_MANAGE] == frozenset({Role.ADMIN})
    assert PERMISSION_MATRIX[Permission.AUDIT_VIEW] == frozenset({Role.ADMIN})
    assert PERMISSION_MATRIX[Permission.CUSTOMER_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.DATA_IMPORT] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.FEATURE_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.FEATURE_COMPUTE] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.HEALTH_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.HEALTH_COMPUTE] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.SETTINGS_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.SETTINGS_MANAGE] == frozenset({Role.ADMIN})
    assert PERMISSION_MATRIX[Permission.SEGMENT_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.SEGMENT_COMPUTE] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.MODEL_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.MODEL_TRAIN] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.MODEL_PROMOTE] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.PREDICTION_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.PREDICTION_RUN] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.CLV_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.CLV_RUN] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.REVENUE_RISK_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.REVENUE_RISK_RUN] == frozenset({Role.ADMIN, Role.ANALYST})
    assert PERMISSION_MATRIX[Permission.RECOMMENDATION_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.RECOMMENDATION_RUN] == frozenset(
        {Role.ADMIN, Role.ANALYST, Role.CAMPAIGN_MANAGER}
    )
    assert PERMISSION_MATRIX[Permission.RULE_MANAGE] == frozenset({Role.ADMIN})
    assert PERMISSION_MATRIX[Permission.CAMPAIGN_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.CAMPAIGN_MANAGE] == frozenset(
        {Role.ADMIN, Role.CAMPAIGN_MANAGER}
    )
    assert PERMISSION_MATRIX[Permission.CAMPAIGN_APPROVE] == frozenset({Role.ADMIN, Role.EXECUTIVE})
    assert PERMISSION_MATRIX[Permission.ROI_SIMULATE] == frozenset(
        {Role.ADMIN, Role.EXECUTIVE, Role.ANALYST, Role.CAMPAIGN_MANAGER}
    )
    assert PERMISSION_MATRIX[Permission.COPILOT_ASK] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.NOTIFICATION_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.REPORT_VIEW] == frozenset(Role)
    assert PERMISSION_MATRIX[Permission.REPORT_GENERATE] == frozenset(
        {Role.ADMIN, Role.EXECUTIVE, Role.ANALYST, Role.CAMPAIGN_MANAGER}
    )
    assert PERMISSION_MATRIX[Permission.SYSTEM_HEALTH_VIEW] == frozenset({Role.ADMIN})


def test_every_permission_is_in_the_matrix() -> None:
    """Deny-by-default only works if no permission is silently unmapped."""
    assert set(PERMISSION_MATRIX) == set(Permission)


@pytest.mark.parametrize(
    ("label", "permission", "invoke"), GUARDED_CALLS, ids=lambda v: v if isinstance(v, str) else ""
)
@pytest.mark.parametrize("role", list(Role))
def test_guarded_method_respects_matrix(
    label: str, permission: Permission, invoke: Callable[[Harness, object], object], role: Role
) -> None:
    harness = Harness()
    org = harness.seed_org()
    harness.last_org = org
    actor = harness.seed_member(org, role=role)
    ctx = harness.ctx_for(actor)

    if role in PERMISSION_MATRIX[permission]:
        invoke(harness, ctx)  # must not raise PermissionDeniedError
        assert not harness.audit_repo.has_action(org.id, "permission.denied")
    else:
        with pytest.raises(PermissionDeniedError):
            invoke(harness, ctx)
        assert harness.audit_repo.has_action(
            org.id, "permission.denied"
        ), f"{label}: denial for role={role.value} must be audit-logged (FR-RBAC-03)"
