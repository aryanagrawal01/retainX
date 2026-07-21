"""End-to-end health engine + settings against real PostgreSQL (M5 exit criteria).

Imports customers + events, computes features, runs health scoring, and verifies
scores, distribution, per-customer breakdown/trend, and that a weight change
recomputes to a different score. Also exercises the DISTINCT-ON distribution and
history repository queries.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import PageRequest
from retainx.domain.enums import HealthPillar, ImportEntityType
from retainx.domain.read_models import CustomerFilter
from retainx.features.auth.schemas import RegisterOrgRequest
from retainx.features.settings.schemas import UpdateHealthSettingsRequest
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("health"),
            password=KNOWN_PASSWORD,
            full_name="Health Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _import(
    facade: AppFacade, ctx: AuthContext, entity, filename, content, mapping
) -> None:  # noqa: ANN001
    job = facade.create_import_job(ctx, entity, filename, content, mapping)
    facade.validate_import_job(ctx, job.id)
    facade.execute_import_job(ctx, job.id)


def _seed_customer_and_features(facade: AppFacade, ctx: AuthContext) -> None:
    _import(
        facade,
        ctx,
        ImportEntityType.CUSTOMERS,
        "c.csv",
        b"external_customer_id,name,mrr,plan,signup_date\nC1,Acme,150,enterprise,2024-01-01\n",
        {
            "external_customer_id": "external_customer_id",
            "name": "name",
            "mrr": "mrr",
            "plan": "plan",
            "signup_date": "signup_date",
        },
    )
    recent = (datetime.now(UTC) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S")
    _import(
        facade,
        ctx,
        ImportEntityType.TRANSACTIONS,
        "tx.csv",
        f"external_customer_id,occurred_at,amount,type\nC1,{recent},200,purchase\n".encode(),
        {
            "external_customer_id": "external_customer_id",
            "occurred_at": "occurred_at",
            "amount": "amount",
            "type": "type",
        },
    )
    facade.compute_features(ctx)


def test_full_health_flow(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed_customer_and_features(app_facade, ctx)

    result = app_facade.run_health_scoring(ctx)
    assert result.customers_scored == 1
    assert result.customers_without_features == 0

    distribution = app_facade.get_health_distribution(ctx)
    assert distribution.total == 1
    assert distribution.computed_at is not None
    assert sum(distribution.by_band.values()) == 1

    customer = app_facade.list_customers(ctx, CustomerFilter(), PageRequest()).items[0]
    health = app_facade.get_customer_health(ctx, customer.id)
    assert 0.0 <= health.score <= 100.0
    assert len(health.pillar_breakdown) == 9


def test_customer_without_features_is_skipped(app_facade: AppFacade, ctx: AuthContext) -> None:
    _import(
        app_facade,
        ctx,
        ImportEntityType.CUSTOMERS,
        "c.csv",
        b"external_customer_id,name,mrr\nC1,Acme,100\n",
        {"external_customer_id": "external_customer_id", "name": "name", "mrr": "mrr"},
    )
    # No feature run -> nothing to score.
    result = app_facade.run_health_scoring(ctx)
    assert result.customers_scored == 0
    assert result.customers_without_features == 1


def test_weight_change_recomputes_score(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed_customer_and_features(app_facade, ctx)
    customer = app_facade.list_customers(ctx, CustomerFilter(), PageRequest()).items[0]

    all_on = {p.value: 0.0 for p in HealthPillar}
    all_on[HealthPillar.RFM.value] = 1.0
    app_facade.update_health_settings(ctx, UpdateHealthSettingsRequest(health_weights=all_on))
    app_facade.run_health_scoring(ctx)
    rfm_only = app_facade.get_customer_health(ctx, customer.id).score

    all_on2 = {p.value: 0.0 for p in HealthPillar}
    all_on2[HealthPillar.PAYMENT_HISTORY.value] = 1.0
    app_facade.update_health_settings(ctx, UpdateHealthSettingsRequest(health_weights=all_on2))
    app_facade.run_health_scoring(ctx)
    payments_only = app_facade.get_customer_health(ctx, customer.id).score

    # Different weightings produce different composites for the same customer.
    assert rfm_only != payments_only


def test_history_accumulates(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed_customer_and_features(app_facade, ctx)
    customer = app_facade.list_customers(ctx, CustomerFilter(), PageRequest()).items[0]
    app_facade.run_health_scoring(ctx)
    app_facade.run_health_scoring(ctx)
    history = app_facade.get_health_history(ctx, customer.id)
    assert len(history) == 2


def test_settings_persist_and_default(app_facade: AppFacade, ctx: AuthContext) -> None:
    default = app_facade.get_org_settings(ctx)
    assert default.health_weights  # defaults returned even with no stored row
    updated = app_facade.update_health_settings(
        ctx, UpdateHealthSettingsRequest(observation_window_days=120)
    )
    assert updated.observation_window_days == 120
    assert app_facade.get_org_settings(ctx).observation_window_days == 120


def test_health_audit_trail(app_facade: AppFacade, ctx: AuthContext) -> None:
    _seed_customer_and_features(app_facade, ctx)
    app_facade.run_health_scoring(ctx)
    app_facade.update_health_settings(
        ctx, UpdateHealthSettingsRequest(health_weights={HealthPillar.RFM.value: 2.0})
    )
    actions = {e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items}
    assert "health.computed" in actions
    assert "settings.updated" in actions
