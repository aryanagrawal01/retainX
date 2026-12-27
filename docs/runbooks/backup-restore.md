# Runbook: Database Backup & Restore

**Owner:** platform operator
**Applies to:** the PostgreSQL database backing a RetainX deployment (NFR-20)

## Strategy

- Backups are taken with `pg_dump` in custom format (`-Fc`): compressed,
  restorable with `pg_restore`, and safe to restore selectively (single
  table/schema) or in full.
- One backup covers the whole application database — there is no
  per-tenant backup granularity in v1.0; organizations share one database,
  isolated by row-level security (ADR-0003), not by separate databases.
- Cadence: nightly, via cron (host cron or a cron sidecar container — not
  yet wired into `docker-compose.prod.yml`; see "Automating the schedule"
  below). Retain at least 7 daily backups and 4 weekly backups off-host.
- Backups must be copied off the database host (a backup that lives only on
  the machine it protects does not survive a hardware failure).

## Scripts

- `scripts/backup.sh [output_dir]` — dumps `$DATABASE_URL` to
  `<output_dir>/retainx_<UTC timestamp>.dump` (default `output_dir`:
  `backups/`).
- `scripts/restore.sh <dump_file>` — restores a dump into `$DATABASE_URL`.
  **Destructive**: drops and recreates every object already in the target
  database before loading the archive (`pg_restore --clean --if-exists`).

Both scripts translate the app's SQLAlchemy-style URL
(`postgresql+psycopg://...`) into the plain libpq URL `pg_dump`/`pg_restore`
expect — pass the same `DATABASE_URL` value you'd put in `.env`.

```bash
# Backup
DATABASE_URL="postgresql+psycopg://retainx:retainx@localhost:5432/retainx" \
  scripts/backup.sh /var/backups/retainx

# Restore (into a database you have deliberately chosen to overwrite)
DATABASE_URL="postgresql+psycopg://retainx:retainx@localhost:5432/retainx_restore_check" \
  scripts/restore.sh /var/backups/retainx/retainx_20260101T030000Z.dump
```

## Restore procedure (real incident)

1. Stop the `app` container/process so nothing writes to the database mid-restore.
2. Provision or point at the target PostgreSQL instance.
3. Run `scripts/restore.sh <dump_file>` with `DATABASE_URL` set to the target.
4. Run `alembic upgrade head` against the target — a dump taken on an older
   schema version restores cleanly, but the application needs the schema at
   head; migrations are forward-only and idempotent to re-run.
5. Start the `app` container/process and check `/healthz` (liveness) and the
   readiness panel (`AppFacade.system_health()`, surfaced on the Home page)
   — both database connectivity and "migrations at head" must be green.
6. Spot-check row counts on a few core tables (`organizations`, `users`,
   `customers`) against the last known-good numbers before declaring the
   restore complete.

## Verifying a backup without touching production

Never restore directly over a live database to "test" a backup. Restore into
a scratch database instead:

```bash
psql -U postgres -c "CREATE DATABASE retainx_restore_check;"
DATABASE_URL="postgresql+psycopg://postgres@localhost:5432/retainx_restore_check" \
  scripts/restore.sh <dump_file>
DATABASE_URL="postgresql+psycopg://postgres@localhost:5432/retainx_restore_check" \
  alembic upgrade head   # should be a no-op if the dump was already at head
psql -U postgres -d retainx_restore_check -c "SELECT count(*) FROM organizations;"
psql -U postgres -d retainx_restore_check -c "DROP DATABASE retainx_restore_check;"  # cleanup
```

## Rehearsal record (M16 exit criterion)

This procedure was executed end to end on 2026-07-25 against the local
integration-test database (`retainx_test`, PostgreSQL 16, 114 organizations /
130,247 customers / 437 audit log rows / 23 notifications / 4 reports at the
time of the rehearsal) using the real `scripts/backup.sh` and
`scripts/restore.sh`:

1. `scripts/backup.sh` produced a 7.0 MB custom-format dump.
2. A fresh scratch database (`retainx_restore_rehearsal`) was created.
3. `scripts/restore.sh` loaded the dump into it with no errors.
4. `AppFacade.system_health()` against the restored database reported
   `database: connected` and `migrations: at head [0022]`.
5. Row counts on `organizations`, `users`, `customers`, `audit_logs`,
   `notifications`, and `reports` were identical between the source and the
   restored database.
6. The scratch database was dropped after verification.

The restore is real and repeatable, not merely theoretical.

## Automating the schedule

v1.0 does not ship a cron sidecar; `scripts/backup.sh` is designed to be
invoked by whatever scheduler the deployment already has (host cron, a
Kubernetes CronJob, a cloud provider's managed-Postgres backup feature).
Wiring an in-repo cron sidecar into `docker-compose.prod.yml` is deferred —
ARCHITECTURE.md section 26's roadmap already places managed Postgres (with
its own backup automation) in Horizon 2, alongside the Kubernetes move.
