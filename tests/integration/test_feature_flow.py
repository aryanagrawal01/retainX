"""End-to-end feature engineering through the facade against real PostgreSQL.

Imports customers and transactions, runs a feature computation, and verifies a
customer's stored features reflect the imported data (M4 exit criterion).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from retainx.app.facade import AppFacade
from retainx.core.auth_context import AuthContext
from retainx.core.pagination import PageRequest
from retainx.domain.enums import ImportEntityType
from retainx.domain.read_models import CustomerFilter
from retainx.features.auth.schemas import RegisterOrgRequest
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration


@pytest.fixture()
def ctx(app_facade: AppFacade) -> AuthContext:
    result = app_facade.register_organization(
        RegisterOrgRequest(
            organization_name=unique_org_name(),
            email=unique_email("featflow"),
            password=KNOWN_PASSWORD,
            full_name="Feature Admin",
        )
    )
    return app_facade.verify_session(result.token)


def _import(
    facade: AppFacade, ctx: AuthContext, entity, filename, content, mapping
) -> None:  # noqa: ANN001
    job = facade.create_import_job(ctx, entity, filename, content, mapping)
    facade.validate_import_job(ctx, job.id)
    facade.execute_import_job(ctx, job.id)


def test_compute_features_reflects_imported_data(app_facade: AppFacade, ctx: AuthContext) -> None:
    _import(
        app_facade,
        ctx,
        ImportEntityType.CUSTOMERS,
        "c.csv",
        b"external_customer_id,name,mrr,plan\nC1,Acme,150,enterprise\n",
        {
            "external_customer_id": "external_customer_id",
            "name": "name",
            "mrr": "mrr",
            "plan": "plan",
        },
    )

    tx_date = (datetime.now(UTC) - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%S")
    _import(
        app_facade,
        ctx,
        ImportEntityType.TRANSACTIONS,
        "tx.csv",
        f"external_customer_id,occurred_at,amount,type\nC1,{tx_date},200,purchase\n".encode(),
        {
            "external_customer_id": "external_customer_id",
            "occurred_at": "occurred_at",
            "amount": "amount",
            "type": "type",
        },
    )

    assert app_facade.latest_feature_run_at(ctx) is None
    result = app_facade.compute_features(ctx)
    assert result.customers_processed == 1
    assert app_facade.latest_feature_run_at(ctx) is not None

    customer = app_facade.list_customers(ctx, CustomerFilter(), PageRequest()).items[0]
    features = app_facade.get_customer_features(ctx, customer.id).features

    assert features["mrr"] == 150.0
    assert features["plan_tier_encoded"] == 5.0  # enterprise
    assert features["frequency_365d"] == 1.0
    assert features["monetary_365d"] == 200.0
    # A feature that reads absent data returns its documented default/None.
    assert features["last_nps"] is None
    assert features["days_since_last_login"] == 9999.0


def test_definitions_endpoint_lists_all_features(app_facade: AppFacade, ctx: AuthContext) -> None:
    definitions = app_facade.list_feature_definitions(ctx)
    assert len(definitions) == 27
    names = {d.name for d in definitions}
    assert "recency_days" in names
    assert "usage_slope_90d" in names


def test_compute_audit_trail(app_facade: AppFacade, ctx: AuthContext) -> None:
    app_facade.compute_features(ctx)
    actions = {e.action for e in app_facade.list_audit_logs(ctx, PageRequest(page_size=50)).items}
    assert "features.computed" in actions
