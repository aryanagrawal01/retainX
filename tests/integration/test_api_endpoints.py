"""The HTTP adapter end to end, against real PostgreSQL.

Drives the FastAPI app with its own TestClient, pointed at the integration
container, so the adapter's routing, auth, serialization and error translation
are exercised the way a browser client meets them -- not by calling the
handlers as plain functions.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from retainx.api import deps
from retainx.api.deps import get_container, get_facade
from retainx.api.main import app
from retainx.app.container import Container
from retainx.app.facade import AppFacade
from tests.factories import KNOWN_PASSWORD, unique_email, unique_org_name

pytestmark = pytest.mark.integration

CUSTOMER_MAPPING = {
    "external_customer_id": "external_customer_id",
    "name": "name",
    "mrr": "mrr",
    "region": "region",
    "status": "status",
}

CUSTOMER_CSV = (
    b"external_customer_id,name,mrr,region,status\n"
    b"C1,Acme,100,EMEA,active\n"
    b"C2,Globex,200,APAC,churned\n"
    b"C3,Initech,300,EMEA,active\n"
)


@pytest.fixture(scope="module")
def client(app_container: Container, app_facade: AppFacade) -> Iterator[TestClient]:
    """The app wired to the integration container instead of a process-wide one.

    ``current_context`` calls ``get_facade()`` directly rather than through
    Depends -- it has to run before any handler -- so that global is patched
    as well as the two dependency overrides.
    """
    app.dependency_overrides[get_container] = lambda: app_container
    app.dependency_overrides[get_facade] = lambda: app_facade
    original = deps.get_facade
    deps.get_facade = lambda: app_facade  # type: ignore[assignment]
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        deps.get_facade = original  # type: ignore[assignment]
        app.dependency_overrides.clear()


@pytest.fixture(scope="module")
def auth(client: TestClient) -> dict[str, str]:
    """A registered org with customers imported through the API itself."""
    registered = client.post(
        "/api/auth/register",
        json={
            "organizationName": unique_org_name(),
            "fullName": "API Admin",
            "email": unique_email("api"),
            "password": KNOWN_PASSWORD,
        },
    )
    assert registered.status_code == 200, registered.text
    headers = {"Authorization": f"Bearer {registered.json()['token']}"}

    created = client.post(
        "/api/imports/jobs",
        headers=headers,
        data={"entityType": "customers", "mapping": json.dumps(CUSTOMER_MAPPING)},
        files={"file": ("customers.csv", CUSTOMER_CSV, "text/csv")},
    )
    assert created.status_code == 200, created.text
    job_id = created.json()["id"]
    assert client.post(f"/api/imports/jobs/{job_id}/validate", headers=headers).status_code == 200
    executed = client.post(f"/api/imports/jobs/{job_id}/execute", headers=headers)
    assert executed.status_code == 200, executed.text
    return headers


# --- Liveness and authentication --------------------------------------------


def test_healthz_needs_no_authentication(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_password_policy_is_public_so_the_signup_form_can_state_the_rule(
    client: TestClient,
) -> None:
    assert client.get("/api/auth/password-policy").json()["minLength"] > 0


@pytest.mark.parametrize(
    "header",
    [None, "", "Basic abc", "Bearer ", "Bearer not-a-real-token"],
    ids=["missing", "empty", "wrong-scheme", "empty-token", "bogus-token"],
)
def test_protected_routes_reject_anything_but_a_valid_bearer_token(
    client: TestClient, header: str | None
) -> None:
    headers = {} if header is None else {"Authorization": header}
    response = client.get("/api/auth/me", headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_login_returns_a_token_that_rehydrates_the_session(client: TestClient) -> None:
    email = unique_email("login")
    registered = client.post(
        "/api/auth/register",
        json={
            "organizationName": unique_org_name(),
            "fullName": "Login Admin",
            "email": email,
            "password": KNOWN_PASSWORD,
        },
    )
    assert registered.status_code == 200

    signed_in = client.post("/api/auth/login", json={"email": email, "password": KNOWN_PASSWORD})
    assert signed_in.status_code == 200
    token = signed_in.json()["token"]
    bearer = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/auth/me", headers=bearer)
    assert me.status_code == 200
    assert me.json()["role"] == "admin"
    assert me.json()["organization"]["name"]

    assert client.post("/api/auth/logout", headers=bearer).json() == {"ok": True}
    # The token dies with the session, so the same call now fails.
    assert client.get("/api/auth/me", headers=bearer).status_code == 401


def test_bad_credentials_are_translated_to_401_not_a_500(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "wrong-password-here"},
    )
    assert response.status_code == 401
    assert response.json()["error"]


def test_accept_invite_rejects_an_unknown_token(client: TestClient) -> None:
    response = client.post(
        "/api/auth/accept-invite",
        json={"token": "not-a-real-invite", "fullName": "Nobody", "password": KNOWN_PASSWORD},
    )
    assert response.status_code >= 400
    assert response.json()["error"]


# --- Error translation ------------------------------------------------------


def test_unknown_route_still_answers_in_the_error_envelope(client: TestClient) -> None:
    response = client.get("/api/no-such-route")
    assert response.status_code == 404
    assert response.json() == {"error": "HTTPError", "message": "Not Found"}


def test_a_missing_record_is_404_with_its_exception_class_preserved(
    client: TestClient, auth: dict[str, str]
) -> None:
    response = client.get(f"/api/customers/{uuid4()}", headers=auth)
    assert response.status_code == 404
    assert response.json()["error"] == "NotFoundError"


# --- Customers --------------------------------------------------------------


def test_customer_list_paginates_filters_and_exposes_facets(
    client: TestClient, auth: dict[str, str]
) -> None:
    listed = client.get("/api/customers", headers=auth)
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 3
    assert {row["externalCustomerId"] for row in body["items"]} == {"C1", "C2", "C3"}

    searched = client.get("/api/customers", headers=auth, params={"query": "Acme"})
    assert searched.json()["total"] == 1

    filtered = client.get("/api/customers", headers=auth, params={"status": "churned"})
    assert filtered.json()["total"] == 1

    paged = client.get("/api/customers", headers=auth, params={"page": 1, "pageSize": 2})
    assert len(paged.json()["items"]) == 2

    facets = client.get("/api/customers/facets", headers=auth)
    assert facets.status_code == 200
    assert "EMEA" in facets.json()["regions"]


def test_customer_360_returns_the_joined_record(client: TestClient, auth: dict[str, str]) -> None:
    listed = client.get("/api/customers", headers=auth).json()["items"]
    customer_id = listed[0]["id"]

    detail = client.get(f"/api/customers/{customer_id}", headers=auth)
    assert detail.status_code == 200

    history = client.get(f"/api/customers/{customer_id}/health-history", headers=auth)
    assert history.status_code == 200
    assert isinstance(history.json(), list)

    prediction = client.get(f"/api/customers/{customer_id}/prediction", headers=auth)
    assert prediction.status_code in (200, 404)


# --- Imports ----------------------------------------------------------------


def test_entity_types_lists_customers_first(client: TestClient) -> None:
    body = client.get("/api/imports/entity-types").json()
    assert body["entityTypes"][0]["value"] == "customers"
    assert body["acceptedExtensions"]


def test_preview_proposes_a_mapping_without_writing_anything(
    client: TestClient, auth: dict[str, str]
) -> None:
    response = client.post(
        "/api/imports/preview",
        headers=auth,
        data={"entityType": "customers"},
        files={"file": ("customers.csv", CUSTOMER_CSV, "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert "external_customer_id" in body["sourceColumns"]
    assert body["suggestedMapping"]
    assert body["canonicalFields"]


def test_import_jobs_are_listable_and_retrievable(client: TestClient, auth: dict[str, str]) -> None:
    listed = client.get("/api/imports/jobs", headers=auth)
    assert listed.status_code == 200
    assert listed.json()["total"] >= 1

    job_id = listed.json()["items"][0]["id"]
    assert client.get(f"/api/imports/jobs/{job_id}", headers=auth).status_code == 200

    errors = client.get(f"/api/imports/jobs/{job_id}/errors", headers=auth)
    # A clean import stores no reject file; both answers are legitimate.
    assert errors.status_code in (200, 404)


# --- Pipeline: features, health, risk ----------------------------------------


def test_the_analytics_pipeline_runs_through_the_api(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert client.post("/api/features/compute", headers=auth).status_code == 200

    assert client.post("/api/health/run", headers=auth).status_code == 200
    distribution = client.get("/api/health/distribution", headers=auth)
    assert distribution.status_code == 200
    assert distribution.json()["total"] >= 0

    assert client.post("/api/revenue-at-risk/compute", headers=auth).status_code == 200
    assert client.get("/api/revenue-at-risk/latest", headers=auth).status_code == 200
    drill = client.get(
        "/api/revenue-at-risk/drill",
        headers=auth,
        params={"dimension": "region", "key": "EMEA"},
    )
    assert drill.status_code == 200
    assert isinstance(drill.json(), list)

    # dimension and key are the whole contract; omitting key is a 422, not a
    # silent all-rows drill.
    assert (
        client.get(
            "/api/revenue-at-risk/drill", headers=auth, params={"dimension": "region"}
        ).status_code
        == 422
    )

    by_product = client.get(
        "/api/revenue-at-risk/drill",
        headers=auth,
        params={"dimension": "product", "key": "Core", "secondary": "EMEA"},
    )
    assert by_product.status_code == 200

    assert client.get("/api/pipeline/freshness", headers=auth).status_code == 200

    executive = client.get("/api/dashboard/executive", headers=auth)
    assert executive.status_code == 200
    assert "kpis" in executive.json()


# --- Models and predictions --------------------------------------------------


def test_model_endpoints_report_readiness_and_refuse_an_unknown_model(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert client.get("/api/models", headers=auth).json() == []

    assert client.get("/api/models/training-readiness", headers=auth).status_code == 200

    # Three customers is far below the trainer's floor; it must refuse rather
    # than fit a model nobody should trust.
    refused = client.post("/api/models/train", headers=auth, json={})
    assert refused.status_code >= 400
    assert refused.json()["error"]

    assert client.post(f"/api/models/{uuid4()}/promote", headers=auth).status_code == 404


def test_prediction_endpoints_answer_before_a_model_exists(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert client.get("/api/predictions", headers=auth).status_code == 200

    filtered = client.get("/api/predictions", headers=auth, params={"riskBands": "high,critical"})
    assert filtered.status_code == 200


# --- CLV, recommendations, campaigns, copilot --------------------------------


def test_clv_summary_is_available_and_scoped(client: TestClient, auth: dict[str, str]) -> None:
    assert client.get("/api/clv/summary", headers=auth).status_code == 200
    assert client.get(f"/api/clv/customers/{uuid4()}", headers=auth).status_code in (200, 404)


def test_recommendation_queue_and_decisions(client: TestClient, auth: dict[str, str]) -> None:
    assert client.post("/api/recommendations/generate", headers=auth).status_code == 200

    listed = client.get("/api/recommendations", headers=auth)
    assert listed.status_code == 200
    rows: list[dict[str, Any]] = listed.json()

    if rows:
        # reject takes an optional body -- the Streamlit page dismisses without
        # a justification, so the API must accept the same.
        rejected = client.post(f"/api/recommendations/{rows[0]['id']}/reject", headers=auth)
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "dismissed"

    if len(rows) > 1:
        accepted = client.post(f"/api/recommendations/{rows[1]['id']}/accept", headers=auth)
        assert accepted.status_code == 200

    bulk = client.post(
        "/api/recommendations/bulk",
        headers=auth,
        json={"ids": [row["id"] for row in rows], "decision": "dismissed"},
    )
    assert bulk.status_code == 200
    assert isinstance(bulk.json(), int)


def test_reject_accepts_an_explicit_reason(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        f"/api/recommendations/{uuid4()}/reject",
        headers=auth,
        json={"reason": "customer already renewed"},
    )
    # The id is unknown, but the body must parse -- a missing-argument bug here
    # would surface as a 500 rather than a clean 404.
    assert response.status_code == 404
    assert response.json()["error"] == "NotFoundError"


def test_campaign_lifecycle_rejects_an_unknown_campaign(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert client.get("/api/campaigns", headers=auth).status_code == 200
    assert client.get(f"/api/campaigns/{uuid4()}", headers=auth).status_code == 404

    preview = client.post("/api/campaigns/preview-cohort", headers=auth, json={})
    assert preview.status_code in (200, 400, 422)

    for action in ("submit", "approve", "activate"):
        assert client.post(f"/api/campaigns/{uuid4()}/{action}", headers=auth).status_code >= 400


def test_copilot_lists_what_it_can_answer(client: TestClient, auth: dict[str, str]) -> None:
    supported = client.get("/api/copilot/supported-questions", headers=auth)
    assert supported.status_code == 200
    assert isinstance(supported.json(), list)

    answered = client.post(
        "/api/copilot/ask", headers=auth, json={"question": "How many customers are at risk?"}
    )
    # Either it answers, or it says what it would have needed -- both are the
    # contract; a 500 is not.
    assert answered.status_code in (200, 422)
    if answered.status_code == 422:
        assert "needed" in answered.json()
