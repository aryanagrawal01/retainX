# Repository Review

An honest, evidence-based audit of the codebase as it stands — not a
marketing document. Every claim below is grounded in what's actually in
the repository; anything that couldn't be verified is marked as such
rather than guessed at.

## Architecture Strengths

- **Consistent layering, actually enforced.** `ui -> facade -> services ->
  repository protocols -> infrastructure` is not just a diagram — Ruff's
  import-tidying rules and the DTO-only contract at the facade boundary
  make it structurally hard to violate. Every service method's dependency
  list is passed in via the constructor (no hidden globals, no service
  locator), which is exactly why the in-memory test harness
  (`tests/harness.py`) can mirror the real object graph 1:1.
- **One transaction per use case, no exceptions found.** Every mutating
  service method opens exactly one `UnitOfWork`; audit-log writes happen
  inside that same transaction. This is a genuinely hard property to hold
  across 22 feature packages and it holds.
- **RLS as a real second line of defense, not just documented.**
  `tests/security/test_rls.py` doesn't just assert the migration ran — it
  switches into a non-superuser Postgres role via `SET LOCAL ROLE` and
  proves the policy actually blocks/permits rows, which is the only honest
  way to test RLS given that the app's own DB user is a superuser locally.
- **Decision records that explain *why*, not just *what*.** 17 ADRs, each
  written at the point a decision was made, several explicitly documenting
  *rejected* alternatives and trade-offs (e.g., why hand-rolled ML instead
  of scikit-learn, why free-tier Render loses persistent storage). This is
  unusually good hygiene for a solo/small-team project.
- **Zero-hallucination-by-construction AI feature.** The Copilot's
  citation requirement and typed `CopilotCannotAnswerError` make it
  structurally impossible for it to state a number it can't trace to a
  stored computation — a stronger guarantee than most "grounded RAG"
  systems achieve, because there's no generative step to hallucinate in.

## Weaknesses

- **No HTTP API layer at all.** The service/DTO discipline was clearly
  built with a future API extraction in mind, but today there's no way to
  integrate with RetainX except by running the Streamlit app — no
  programmatic access, no webhook ingestion, no way to plug in another
  frontend.
- **No background job processing.** Feature computation, model training,
  and batch scoring all run synchronously inside a Streamlit button click.
  At the volumes this repo already performance-tests (100k-row imports,
  10k-customer scoring), that's tens of seconds of a blocked UI thread per
  operation — tolerable for an internal tool today, a real ceiling before
  it could serve concurrent users at those volumes.
- **Single-instance-only deployment model.** No load balancing, no
  multi-instance session sharing story (sessions live in a DB table, which
  *would* support it, but nothing in the repo configures or tests it), no
  documented path to running more than one app container.
- **The composition root is a monolithic, ever-growing file.**
  `app/container.py` (432 lines) and `app/facade.py` (543 lines) each
  gained one property/section per milestone with no structural split —
  functionally fine (both are just wiring), but they're the single
  largest maintenance-friction point in the codebase for anyone adding
  milestone 17+.

## Code Smells

- **`container.py`/`facade.py` size and repetition.** Both files are long
  lists of near-identical one-line delegations
  (`def x(self, ctx, ...): return self._container.y_service.z(ctx, ...)`).
  Correct and low-risk, but a contributor has to scroll past ~500 lines to
  find the one method they need; a facade split by domain area (e.g.,
  `facade/churn.py`, `facade/campaigns.py` mixed into one `AppFacade` via
  composition) would help as the surface keeps growing.
- **Large service files.** `features/campaigns/service.py` (581 lines) and
  `features/imports/service.py` (503 lines) each own a genuinely complex
  multi-step lifecycle, which partly justifies the size — but both are
  past the point where a first-time reader can hold the whole file in
  their head.
- **`ui/pages/*.py` inline business rules.** A handful of pages (e.g.
  `ui/pages/21_Reports.py` gating `Role.READONLY`, `01_Team.py`'s role
  checks) re-express role logic that's *also* enforced server-side in the
  guard — correct (defense in depth is fine) but it's a second place role
  lists have to be kept in sync by hand if a role is ever renamed.

## Unused Code

No dead code, commented-out blocks, or `TODO`/`FIXME`/`HACK` markers were
found anywhere in `src/`, `ui/`, or `scripts/` (checked directly). This is
a genuinely clean signal for a project this size.

## Possible Refactoring

- Split `AppFacade` into per-domain mixins/composed objects once it grows
  much further — no urgency today, but it's the clearest "this will hurt
  in a year" spot.
- Extract the `ui/pages/*.py` role-gating one-liners into a shared
  decorator/helper keyed off the same `Permission` enum the server-side
  guard uses, so a role rename only has one place to update.
- `features/campaigns/service.py` and `features/imports/service.py` could
  each split their state-machine transition handling into a dedicated
  module (mirroring the pattern already used for `churn/training.py` vs.
  `churn/service.py`), the same way several other features already
  separate pure logic from the service.

## Performance Issues

- **Synchronous heavy computation on the request path** (see Weaknesses
  above) is the main structural performance risk — not a bug, but a
  ceiling. The performance test suite validates throughput/latency at
  specific volumes; it does not validate concurrent-user behavior, since
  there's no concurrency model to test.
- **Already found and fixed during this project's own M16 pass**: a
  100k-row import crash from an unchunked `IN (...)` clause exceeding
  PostgreSQL's bound-parameter limit, and a per-row ORM-insert bottleneck
  in the same code path — both fixed, both now covered by dedicated
  performance tests (`tests/performance/test_import_throughput_performance.py`).
  Documented here because it's a real example of the kind of issue that
  can hide in any other repository path with a similar unchunked-lookup
  or per-row-insert shape that simply hasn't been performance-tested yet.

## Security Issues

- **No general rate limiting beyond login lockout.** Every other
  service method (imports, training runs, report generation) has no
  per-user or per-org throttle — acceptable for a single trusted internal
  team, a gap if this were ever exposed more broadly.
- **Secrets are plain environment variables**, validated at boot but not
  vaulted/rotated — standard 12-factor practice, but worth noting there's
  no secrets-manager integration.
- **`docker-compose.prod.yml` has not been executed against a real Docker
  engine** in this development environment — its resource limits, health
  checks, and log-rotation config are reviewed and YAML-valid but not
  proven to actually take effect at runtime.

## Documentation Gaps

- The migrations table historically listed only the first 8 of 22
  revisions in README.md before this rewrite — now corrected to all 22,
  but it's a reminder that hand-maintained tables like this drift unless
  a process (or a generated check) keeps them honest.
- No CONTRIBUTING.md exists — the "Development workflow"/"Definition of
  done" material lives in the README and `ARCHITECTURE.md` §21-22 instead
  of a dedicated contributor doc.
- No CHANGELOG.md — milestone history is reconstructable from `git log`
  and the ADRs, but there's no single chronological summary document.

## Potential Bugs

- **None found that are unverified.** The two real bugs discovered during
  this project's lifetime (the `upsert_batch` scale crash, and the
  missing `joblib` dependency that only surfaced on a clean Render build)
  were both found through actual execution — performance testing and a
  real deployment, respectively — not through static review, and both are
  already fixed as of the commits referenced in `docs/adr/0017-...md` and
  the git history. This review did not surface a *new* unfixed bug through
  static reading; the caveats already listed under Deployment/Limitations
  in the README (unverified `docker-compose.prod.yml`, ephemeral Render
  free-tier storage) are risk areas, not confirmed defects.

## Scores

Each score is 1-5, with the reasoning that produced it — not a single
number without justification.

| Dimension | Score | Why |
|---|---|---|
| **Maintainability** | 4/5 | Consistent layering, strong test coverage (~96%), an ADR for every significant decision, `mypy --strict` enforced. Docked one point for the ever-growing, undifferentiated `container.py`/`facade.py` files and a couple of 500+ line service files that will need splitting as the project grows further. |
| **Scalability** | 2/5 | The architecture's *isolation* model (RLS, org-scoping) would scale to many tenants on paper, but the *execution* model (single instance, synchronous request-path computation, no job queue, no documented multi-instance story) caps real throughput well below what the isolation model could otherwise support. This is explicitly acknowledged in the project's own roadmap (Horizon 2: Kubernetes + managed Postgres), not a surprise finding. |
| **Production readiness** | 3/5 | Real strengths: RBAC + RLS + audit logging all genuinely tested, a rehearsed and verified backup/restore procedure, CI enforcing quality gates on every push, a real (if free-tier) cloud deployment achieved. Held back by: no rate limiting beyond login, no background job processing for genuinely long-running work, `docker-compose.prod.yml` never executed against a real Docker engine, and a free-tier cloud deployment whose storage is explicitly ephemeral. It is production-ready *for a single trusted internal team at moderate data volume*, and explicitly not yet for a public-facing or high-concurrency deployment. |
