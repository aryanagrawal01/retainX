# ADR-0004: Milestone 3 import pipeline & row-level security decisions

**Status:** Accepted
**Date:** 2026-07-20

## Context

Milestone 3 delivered the customer domain, the import pipeline, and — fulfilling the ADR-0003 commitment — PostgreSQL row-level security on the first business-data tables. Several decisions refine ARCHITECTURE.md §9.2/§9.3, §11.3, §13.4, and §18.

## Decisions

1. **RLS is enforced with `FORCE ROW LEVEL SECURITY` and requires a
   non-superuser application role in production.** Policies on all eight
   business tables (customers, the five event tables, import_jobs,
   data_profiles) key on `nullif(current_setting('app.current_org', true),
   '')::uuid`, which fails closed when the GUC is unset. `FORCE` makes the
   policy apply to the table owner, which is how the app connects. **However,
   PostgreSQL superusers (and `BYPASSRLS` roles) bypass RLS regardless.** The
   Docker/CI image creates the `retainx` user as a superuser, so:
   - **Production runbook (added):** provision a dedicated non-superuser,
     non-`BYPASSRLS` role for the application connection. Isolation layers 1
     (AuthContext), 2 (org-scoped repositories), and 4 (tests) hold regardless;
     layer 3 (RLS) is only active when the connecting role is non-privileged.
   - The RLS enforcement test (`tests/security/test_rls.py`) proves the
     policies by switching into a non-superuser probe role via
     `SET LOCAL ROLE` before asserting, since the CI connection is a superuser.

2. **Import job resting state is `VALIDATING`.** The FR-IMP-04 state machine
   (`pending → validating → importing → completed/partially_completed/failed`)
   has no dedicated "validated" state, so a job rests in `VALIDATING` between
   `validate_job` and `execute_job`. A file with no data rows, no valid rows,
   or an invalid-row share above 50% (`MAX_INVALID_RATIO`) transitions
   `VALIDATING → FAILED` during validation and cannot be executed.

3. **Event streams are append-only; only customers upsert.** FR-IMP-05 defines
   upsert-by-`external_customer_id` for customers. The five event tables have
   no natural upsert key, so event imports append. Rows whose
   `external_customer_id` matches no existing customer are reported as
   *unmatched* (not inserted, not a validation error), which makes the job
   `partially_completed`.

4. **Execution is atomic per job.** `execute_job` runs in a single
   transaction: on success the job reaches its terminal state and the data is
   committed together; on an unexpected failure the transaction rolls back and
   the job is marked `FAILED` in a fresh transaction, so the job record always
   tells the truth (§13.4). The batch-commit *checkpointing* described in
   §13.4 for very large files lands with the queue worker (roadmap, §27);
   atomic-per-job is correct and simpler for M3's scope.

5. **`ImportService.preview` added.** §11.3 lists `create_import_job(...,
   mapping)` but the UI must build that mapping from the file's columns first.
   `preview(ctx, entity_type, filename, content)` reads the columns and
   suggests a mapping without persisting anything. `download_error_report` was
   likewise added for the row-level error CSV (FR-IMP-03).

6. **Two columns added to `import_jobs` beyond §9.3:** `stored_path` (the
   file-store-relative path of the uploaded file, needed to re-read it for
   validation/execution) and `message` (a short human-readable outcome for the
   UI). Both are additive.

7. **Data profiling (FR-IMP-07, a *Should*) was pulled forward into M3** at the
   milestone owner's request. The profiler computes null/cardinality/basic
   statistics, IQR outliers, duplicate analysis, a data-health score, and drift
   versus the previous completed import of the same entity type.

8. **CSV emails/ids and enums are coerced leniently but validated strictly.**
   Numbers tolerate `$`/`,`; dates accept several common formats; enums are
   case-insensitive; but anything unparseable becomes a row-level error rather
   than a silent null.

## Consequences

- ARCHITECTURE.md §18 now documents the non-superuser production requirement.
- M4+ business tables follow the same RLS pattern (ENABLE + FORCE + org policy).
- The import job's `stored_path` couples jobs to the file store; a job's file
  must outlive the job for re-validation, which the retention policy must honor.
