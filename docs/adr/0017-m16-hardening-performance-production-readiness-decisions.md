# ADR-0017: Milestone 16 Hardening, Performance & Production Readiness decisions

**Status:** Accepted
**Date:** 2026-07-25

## Context

Milestone 16 is the final milestone of the v1.0 plan: it does not add a
feature, it proves the platform under load, under attack, and under an
operational incident, and ships the artifacts (scripts, compose file,
runbook) an operator needs day two. Every exit criterion in this milestone
is either "a test is green" or "a procedure was actually executed," not "a
document describes what should happen."

## Decisions

1. **Writing the NFR-02/NFR-03 performance tests found and fixed a real
   scale bug, rather than merely confirming the targets were already met.**
   `SqlCustomerRepository.upsert_batch`'s existing-row lookup built one
   `WHERE external_customer_id IN (...)` with one bound parameter per row;
   at 100k rows this exceeds PostgreSQL's 65,535-parameter-per-query limit
   and the import crashes with `OperationalError: number of parameters must
   be between 0 and 65535` — not a slow import, a **failed** one. Fixed by
   chunking every such lookup at 10,000 ids per query
   (`_LOOKUP_CHUNK_SIZE`), applied to both `upsert_batch` and
   `id_map_for_external_ids` (the same pattern, used by every event-import
   path). Once the crash was fixed, the *insert* path was still the
   bottleneck at scale: `session.add()` per new customer routes 100,000 rows
   through the ORM's identity-map/unit-of-work bookkeeping, which dominates
   commit time far more than the actual `INSERT`. Replaced with a single
   Core `session.execute(insert(Customer.__table__), [...])` for the new-row
   branch (the update branch, typically far smaller, stays on the ORM path
   since it needs to mutate already-loaded objects). Net effect on a
   100k-row synthetic benchmark: crash → ~24.5s (4,083 rows/s, short of the
   NFR-03 floor) → ~18.4s including re-validation overhead, comfortably
   clearing NFR-03's 5,000 rows/s floor. This is the concrete argument for
   writing NFR performance tests at real scale rather than trusting that
   because a feature "works," it works at the volumes the architecture
   promises.

2. **Upload fuzzing is a new `tests/security/test_upload_fuzzing.py` suite,
   not extra assertions bolted onto the existing import tests.** It exists
   to answer one question the feature-correctness tests never ask: does an
   adversarial payload ever let something other than a typed `RetainXError`
   escape the import pipeline? The suite proves, against the real service:
   an over-the-limit file is rejected before any parsing or storage happens;
   invalid-UTF-8 CSV, a fake zip claiming to be `.xlsx`, and raw binary
   content all fail as `UnsupportedFileError`, never as the underlying
   `UnicodeDecodeError`/`zipfile.BadZipFile`; null bytes embedded in an
   otherwise-valid CSV and a 5,000-column header with zero data rows both
   resolve to a safe, typed outcome (a clean `FAILED` job, not a crash); and
   a path-traversal filename is accepted by the service layer exactly
   because it does no filename handling of its own — sanitization is
   already proven at the file-store layer (`test_file_store.py`), and this
   suite proves the service never bypasses it.

3. **The dependency audit (`pip-audit`) is a documented triage, not a
   blanket "upgrade everything."** `pyjwt` was bumped from 2.10.1 to 2.13.0
   (clears every advisory `pip-audit` reported for it) because it is a
   direct, security-critical dependency (session tokens, NFR-09) and the
   bump is a same-major-version patch bump with no API surface change —
   verified by the full auth test suite passing unchanged. `streamlit`,
   `pandas`/`numpy` (transitively pulling an outdated `pillow`), `black`,
   and `pytest` were deliberately **not** bumped in this pass: `black`/
   `pytest` are dev-only tooling with zero production exposure; `pillow` is
   transitive (pulled in by `streamlit`, not a direct pin RetainX controls)
   and a standalone bump risks fighting `streamlit`'s own resolution;
   `streamlit` itself spans a 13-minor-version gap (1.41 → 1.53/1.54) that
   cannot be regression-tested in this environment beyond the existing
   `AppTest`-based headless checks (no real-browser E2E tool is available
   here, per every prior milestone's UI-verification caveat) — upgrading a
   UI framework that far without the ability to actually click through it
   is a worse risk than the advisories themselves for a v1.0 internal
   admin tool. This is accepted risk, tracked here, not an oversight.

4. **The backup/restore rehearsal is real; the `docker-compose.prod.yml`
   validation is not, and that gap is stated rather than glossed over.**
   `scripts/backup.sh`/`scripts/restore.sh` were executed end to end against
   the real local PostgreSQL: a 7.0 MB dump of the 114-org, 130k-customer
   integration-test database was taken, restored into a fresh scratch
   database, and verified both by exact row-count match on six tables and by
   pointing a live `AppFacade` at the restored database and confirming
   `system_health()` reports `database: connected` and `migrations: at head`
   — a functional check, not just a byte-count check. `docker-compose.prod.yml`
   could not receive the equivalent treatment: this development environment
   has no Docker engine (documented constraint, carried over from every
   earlier milestone's Postgres-without-Docker workaround). The compose file
   was authored to the same structure as the already-working
   `docker-compose.yml`, syntax-validated with a YAML parser, and its image/
   healthcheck/entrypoint are unchanged from the dev stack's already-proven
   `docker/Dockerfile` — but `docker compose -f docker-compose.prod.yml up`
   from a clean machine has not actually been run. This is the one exit
   criterion in this milestone that is verified by construction and review
   rather than by execution, and it is flagged here so it is not mistaken
   for having been rehearsed.

5. **`scripts/seed_demo_data.py` drives the real application facade, not a
   direct-repository shortcut — with one deliberate, documented exception.**
   Every analytics stage (health, segmentation, churn/CLV training and
   promotion, scoring, revenue risk, recommendations, the campaign
   lifecycle) runs through `AppFacade` exactly as an operator would trigger
   it, and customer/event data is imported through the real CSV pipeline
   (`create_import_job`/`validate_import_job`/`execute_import_job`), not
   bulk-inserted, so the demo's Customer 360 timelines are built from real
   imported events. The one exception: the historical feature snapshots
   that feed churn/CLV *training* are seeded directly with backdated
   `computed_at` timestamps, the same technique every training/scoring test
   in this repo already uses (`tests/unit/test_churn_service.py`,
   `tests/security/test_rbac_matrix.py`, etc.) — because `compute_features`
   always computes as of the current moment, and a churn model's 90-day
   label window needs to have already elapsed relative to "now." There is
   no v1.0 mechanism to compute features "as of" an arbitrary past date, so
   a real demo generator has exactly the same constraint every test in this
   codebase already works around. Verified end to end against real
   PostgreSQL: 600 customers, 5 event streams (~120k rows total), a churn
   model and a CLV model both trained and promoted, all 600 customers
   scored, a revenue-risk snapshot, 1,800 recommendations, and one campaign
   carried through approval → activation → recorded outcomes.

## Consequences

- The chunked-lookup and Core-bulk-insert changes in
  `SqlCustomerRepository` are the pattern to reach for if any other
  bulk-upsert path (there is currently only the customer one) is ever added
  at similar scale — chunk any `IN` lookup over user-supplied-cardinality
  collections, and prefer a Core bulk insert over per-row `session.add()`
  once row counts run into the tens of thousands.
- The `streamlit`/`pillow` version gap identified by the dependency audit is
  a tracked, accepted risk, not a silent one — a future hardening pass (or
  the Horizon 2 move to a browser-testable environment) should revisit it
  with real UI regression coverage in hand.
- `docker-compose.prod.yml` should be smoke-tested against a real Docker
  engine at the first opportunity (e.g. in CI, which already builds the dev
  image) before it is relied upon for an actual production deployment.
- `scripts/seed_demo_data.py` is now the fastest path to a fully-populated
  environment for a demo, a manual QA pass, or reproducing a bug report that
  depends on realistic data volume.
