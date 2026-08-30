"""RetainX HTTP API.

A thin transport adapter over the existing application services. It owns no
business logic, no ML and no SQL: every route resolves an ``AuthContext`` and
delegates to ``AppFacade`` or a container service, then reshapes the result for
the browser client. Permissions, tenant isolation and validation all remain
where they already were — this layer only carries them over HTTP.

Run it with:
    uvicorn retainx.api.main:app --port 8000 --reload
"""

from __future__ import annotations

import os

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from retainx.api.routers import (
    auth,
    campaigns,
    clv,
    copilot,
    customers,
    dashboard,
    health,
    imports,
    models,
    predictions,
    recommendations,
    revenue_risk,
)
from retainx.core.exceptions import (
    AuthError,
    CopilotCannotAnswerError,
    DataImportError,
    InvalidStateTransitionError,
    MLError,
    NotFoundError,
    PermissionDeniedError,
    RetainXError,
    TenantIsolationError,
    ValidationError,
)

# Which browser origins may call the API. The Vite dev server is the default.
_DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv("RETAINX_CORS_ORIGINS", _DEFAULT_ORIGINS).split(",")
    if origin.strip()
]

app = FastAPI(
    title="RetainX API",
    version="1.0.0",
    description="HTTP adapter over the RetainX application services.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Error translation ------------------------------------------------------
#
# The client reads {error, message} off a non-2xx body and maps the exception
# class name onto a sentence a business user can act on (see the frontend's
# friendlyError). Preserving the class name is what makes that work — so the
# handler passes it through rather than flattening everything to "500".

_STATUS_BY_ERROR: list[tuple[type[RetainXError], int]] = [
    (AuthError, status.HTTP_401_UNAUTHORIZED),
    (PermissionDeniedError, status.HTTP_403_FORBIDDEN),
    (TenantIsolationError, status.HTTP_403_FORBIDDEN),
    (NotFoundError, status.HTTP_404_NOT_FOUND),
    (InvalidStateTransitionError, status.HTTP_409_CONFLICT),
    (CopilotCannotAnswerError, status.HTTP_422_UNPROCESSABLE_ENTITY),
    (MLError, status.HTTP_422_UNPROCESSABLE_ENTITY),
    (DataImportError, status.HTTP_422_UNPROCESSABLE_ENTITY),
    (ValidationError, status.HTTP_400_BAD_REQUEST),
]


def _status_for(exc: RetainXError) -> int:
    for error_type, code in _STATUS_BY_ERROR:
        if isinstance(exc, error_type):
            return code
    return status.HTTP_400_BAD_REQUEST


@app.exception_handler(RetainXError)
async def handle_retainx_error(_request: Request, exc: RetainXError) -> JSONResponse:
    payload: dict[str, object] = {"error": type(exc).__name__, "message": str(exc)}
    # CopilotCannotAnswerError carries what it would have needed; the Copilot
    # screen renders that instead of a generic failure.
    needed = getattr(exc, "needed", None)
    if needed is not None:
        payload["needed"] = needed
    return JSONResponse(status_code=_status_for(exc), content=payload)


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Flatten FastAPI's ``{"detail": ...}`` envelope.

    Every error the client sees then has the same {error, message} shape,
    whether it came from a service exception or from the framework.
    """
    # Starlette annotates ``detail`` as ``str``, but FastAPI lets a handler
    # raise ``HTTPException(detail={...})`` -- which this adapter does -- so the
    # dict branch is reachable at runtime even though the stub says otherwise.
    detail: object = exc.detail
    payload = detail if isinstance(detail, dict) else {"error": "HTTPError", "message": str(detail)}
    return JSONResponse(status_code=exc.status_code, content=payload, headers=exc.headers)


@app.get("/healthz", tags=["system"])
def healthz() -> dict[str, str]:
    """Liveness probe — no authentication, no database access."""
    return {"status": "ok"}


for router in (
    auth.router,
    dashboard.router,
    customers.router,
    imports.router,
    revenue_risk.router,
    predictions.router,
    health.router,
    clv.router,
    models.router,
    recommendations.router,
    campaigns.router,
    copilot.router,
):
    app.include_router(router, prefix="/api")
