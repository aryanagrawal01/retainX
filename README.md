# RetainX

**Predict Churn. Preserve Revenue. Drive Growth.**

RetainX is an enterprise AI Customer Retention Intelligence Platform: it predicts customer churn, explains *why* customers are leaving, quantifies revenue at risk, recommends retention actions, simulates campaign ROI before launch, and learns from campaign outcomes in a closed loop.

The full design lives in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — implementation follows its 15-milestone plan.

## Milestone status

| Milestone | Status |
|---|---|
| M1 — Platform Skeleton & Quality Rails | ✅ complete |
| M2 — Identity, Tenancy & RBAC | ✅ complete |
| M3 — Customer Domain & Import Pipeline | ✅ complete |
| M4 — Data Profiling & Feature Registry | ⏳ next |
| M5–M15 | planned (see ARCHITECTURE.md §28) |

> **Deployment note:** the application must connect to PostgreSQL as a
> non-superuser, non-`BYPASSRLS` role so row-level security is enforced
> (ADR-0004). The dev compose stack's default superuser is fine for local
> development, where isolation is still enforced by the org-scoped repository
> layer and covered by tests.

## Quickstart (Docker)

Requires Docker with the Compose plugin.

```bash
docker compose up --build
```

Then open <http://localhost:8501>. The app waits for PostgreSQL, applies Alembic migrations, and serves the landing shell showing live system health (database + migration readiness).

## Local development

Requires Python 3.12+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
```

Run the quality gates (all must pass before any commit — CI enforces them):

```bash
black --check src tests ui
ruff check src tests ui
mypy
pytest
```

Integration tests need PostgreSQL and are gated on `TEST_DATABASE_URL`; without it they are skipped with an explanatory reason. With the compose stack running:

```bash
# PowerShell
$env:TEST_DATABASE_URL = "postgresql+psycopg://retainx:retainx@localhost:5432/retainx"
pytest -m integration
```

Coverage (CI enforces the NFR-14 floor):

```bash
pytest --cov --cov-report=term-missing
```

To run the Streamlit shell directly against a local database, copy `.env.example` to `.env`, adjust values, then:

```bash
alembic upgrade head
streamlit run ui/Home.py
```

## Repository layout

```
docs/            Architecture document, ADRs
src/retainx/     Application source (clean architecture; see ARCHITECTURE.md §12)
  config/        Validated environment settings
  core/          Cross-cutting primitives (exceptions, pagination, state machine, clock)
  domain/        Entities, enums, interfaces
  infrastructure/ DB engine, session/UoW, Alembic migrations
  app/           Composition root (DI container, application facade)
  observability/ Structured logging, health checks
ui/              Streamlit presentation layer (imports the facade only)
tests/           unit/ (no infra), integration/ (real PostgreSQL)
docker/          Dockerfile + entrypoint
.github/         CI pipeline: format -> lint -> types -> tests -> image build
```

## Configuration

All configuration is environment-driven and validated at boot; the process refuses to start on invalid config. See [.env.example](.env.example) for every variable.

## Conventions

- Conventional Commits; short-lived branches off `main`; green CI required to merge.
- Every significant design decision gets an ADR in [docs/adr/](docs/adr/).
- Definition of Done and coding standards: ARCHITECTURE.md §21–22.
