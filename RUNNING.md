# Running RetainX

**PostgreSQL** → **API** → (frontend, once one exists). Start them in that order.

There is currently no frontend in this repository; the Streamlit UI at
`ui/Home.py` is the working interface, and the HTTP API at `src/retainx/api/`
is ready for a new one to consume.

---

## 0. Prerequisites

- Python 3.12 with the project venv installed (`.venv`)
- Node 18+ (tested on 24)
- PostgreSQL 14+ reachable on a known port

```bash
# from the repository root
.venv/Scripts/python -m pip install -e ".[dev]"    # Windows
# source .venv/bin/activate && pip install -e ".[dev]"   # macOS/Linux
```

The API adds two dependencies to the existing project:

```bash
.venv/Scripts/python -m pip install "fastapi==0.115.6" "uvicorn[standard]==0.34.0"
```

---

## 1. Database

Point `DATABASE_URL` at your PostgreSQL instance and bring the schema to head.

Create `.env` in the repository root:

```ini
DATABASE_URL=postgresql+psycopg://postgres@localhost:5433/retainx_local
JWT_SECRET=change-me-to-a-random-secret-of-at-least-32-chars
ENVIRONMENT=dev
LOG_LEVEL=INFO

# Optional — enables the Gemini-backed Copilot. Without it the Copilot still
# answers, using its deterministic keyword matcher.
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.6-flash
```

Then:

```bash
createdb -h localhost -p 5433 -U postgres retainx_local
.venv/Scripts/python -m alembic upgrade head
```

### Seed a demo organisation (optional but recommended)

This runs the **entire pipeline** — import, features, health, segmentation,
churn train/promote/score, CLV, revenue risk, recommendations, and one campaign
carried through to recorded outcomes:

```bash
.venv/Scripts/python scripts/seed_demo_data.py --customers 700
```

It prints the credentials at the end:

```
Organization: RetainX Demo Co
Admin email:  demo-admin@retainx.example
Password:     DemoPass123!Seed
```

> Use **at least 600 customers**. The churn trainer refuses to run below 500
> labelled rows and 50 positives, and a 400-customer seed lands under that floor.

---

## 2. API

```bash
.venv/Scripts/python -m uvicorn retainx.api.main:app --port 8000 --app-dir src --reload
```

Verify: <http://localhost:8000/healthz> → `{"status":"ok"}`
Interactive docs: <http://localhost:8000/docs>

**CORS** defaults to `http://localhost:5173` and `http://127.0.0.1:5173`.
Serving the frontend from anywhere else? Set:

```bash
RETAINX_CORS_ORIGINS=https://app.example.com
```

---

## 3. Frontend

**Not present.** The previous React frontend was removed; a fresh one is yet to
be built. The API below is running and ready for it to consume.

When you add one, point it at the API and allow its origin:

```bash
# in the frontend's own .env
VITE_API_BASE_URL=http://localhost:8000

# if it is not served from :5173
RETAINX_CORS_ORIGINS=http://localhost:3000
```

Until then, the Streamlit UI remains the working interface (see below).

---

## Everything running

| Process | Port | Check |
|---|---|---|
| PostgreSQL | 5433 | `pg_isready -h localhost -p 5433` |
| API | 8000 | `curl localhost:8000/healthz` · docs at `/docs` |
| Streamlit UI | 8501 | `streamlit run ui/Home.py` |

The Streamlit UI is untouched and fully working:
`streamlit run ui/Home.py` → <http://localhost:8501>

---

## Creating a workspace

Three entry points exist on the API:

| Endpoint | Result |
|---|---|
| `POST /api/auth/register` | New organisation; caller becomes its first Admin |
| `POST /api/auth/login` | Existing account |
| `POST /api/auth/accept-invite` | Joins an existing organisation, invite-only |

Passwords must be at least **10 characters** (`MIN_PASSWORD_LENGTH` in
`features/auth/passwords.py`).

## Users for each role

The seeder creates one Admin. To exercise the other four roles, invite them
through the API or the Team screen. Each role changes the navigation and which
actions are enabled:

| Role | Sees | Can |
|---|---|---|
| Admin | Everything | Train, promote, approve, activate, manage team |
| Analyst | Pipeline + intelligence | Train **and promote** models, run recommendations |
| Executive | Business outcomes | **Approve campaigns**, generate reports |
| Campaign Manager | Actions | Create/activate campaigns, decide recommendations |
| Read-only | Permitted screens | Nothing — all writes disabled |

---

## Troubleshooting

**`401` on every request** — the token expired or the API restarted with a
different `JWT_SECRET`. Sign out and back in.

**`Failed to fetch` in the browser** — the API is not running, or the origin is
not in `RETAINX_CORS_ORIGINS`. Check `curl localhost:8000/healthz` first.

**`need >= 500 rows and >= 50 positives`** — not enough labelled history to
train. Seed more customers, or import more history and recompute features.

**Empty dashboard** — the org has customers but no predictions. Train a model,
then run scoring (Churn Models → Train, then Predictions → score all).

**`could not open file "base/..."`** — PostgreSQL data-directory corruption.
The cluster must be recreated (`initdb`), the database recreated, migrations
re-run and the data re-seeded.

---

## 4. Deploying to Render

`render.yaml` is a Blueprint: **New → Blueprint → connect this repo**. Render
provisions three resources and wires them together.

| Resource | What it is |
| --- | --- |
| `retainx-db` | managed PostgreSQL (free plan) |
| `retainx-app` | the Streamlit UI — `RETAINX_PROCESS=ui` |
| `retainx-api` | the HTTP API — `RETAINX_PROCESS=api` |

Both services build from the same `docker/Dockerfile`. A Render service exposes
a single port, so the UI and the API cannot share one; `docker/entrypoint.sh`
reads `RETAINX_PROCESS` to decide which one to launch on `$PORT`. Unset, it
starts the UI, so a single-service deployment keeps working.

`DATABASE_URL` is injected from the database. `JWT_SECRET` is generated once on
`retainx-app` and pulled across to `retainx-api` via `fromService` — both
services must sign sessions with the same key or a token issued by one is
rejected by the other.

Two variables are `sync: false`, so Render prompts for them rather than reading
a committed value:

- `GEMINI_API_KEY` — optional; without it Copilot uses its deterministic
  keyword matcher.
- `RETAINX_CORS_ORIGINS` — set on `retainx-api` once a frontend is deployed.
  The default only covers local Vite dev.

**After every deploy**, the free plan has no persistent disk: `/app/var`
(uploads, generated PDFs, trained model artifacts) is wiped. Re-run
`scripts/seed_demo_data.py`, or retrain and rescore, to restore it.
