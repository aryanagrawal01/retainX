# ADR-0016: Milestone 15 Notifications, Reports & Audit Viewer decisions

**Status:** Accepted
**Date:** 2026-07-25

## Context

Milestone 15 delivers three cross-cutting platform surfaces (FR-NOT-01,
FR-REP-01/02/03, FR-AUD-02, ARCHITECTURE.md section 24): an in-app
notification center fed by emission points scattered across five existing
services, a PDF report generator over four report types, and two Admin-only
operational views (audit log viewer, System Health panel). None of these
compute anything new — every number rendered comes from a computation an
earlier milestone already made and stored.

## Decisions

1. **`NotificationWriter.emit_in` and `MetricsWriter.record_in` mirror
   `AuditWriter.record_in` exactly: same-transaction, no second unit of
   work.** Every service that needs to notify someone or record an
   operational event (`RevenueRiskService`, `CampaignService`,
   `ImportService`, `ChurnService`, `ChurnScoringService`,
   `RecommendationService`, `CopilotService`) calls the writer inline, inside
   its own existing `uow`, the same way it already calls `AuditWriter`. This
   keeps the mutation and its side effects atomic — a critical-risk snapshot
   and the notification it triggers either both commit or both roll back —
   and required no new transaction-management code, just the third writer in
   an established family.

2. **`recipients_with_roles(users_repo, org_id, roles)` is the one fan-out
   helper for persona-targeted notifications**, shared by every emission
   point that notifies "the approvers" or "the analysts" rather than one
   specific user. It fetches a single `MAX_PAGE_SIZE` page of org users and
   filters by role + `is_active` in Python — orgs are small enough in v1.0
   that a second page is never needed, and this avoids a bespoke SQL query
   per emission point.

3. **`ReportService` calls other services' read-only `get_*`/`list_*` methods
   directly — the same documented exception to ADR-0011 decision 1 that
   ADR-0015 decision 1 established for `CopilotService`.** Every report
   section (`OrganizationService.get_org`, `RevenueRiskService.get_latest`/
   `get_trend`, `HealthService.get_distribution`, `RootCauseService
   .get_org_drivers`, `CampaignService.list_campaigns`/`get_performance`,
   `CustomerService.get_customer_360`) is a pure read, so there is no
   nested-transaction risk, and reusing each service's own permission guard
   means a report can never surface data its generator wasn't allowed to see
   — the same reasoning ADR-0015 already applied, now exercised by a second
   consumer, which is why this is a reused pattern rather than a new rule.

4. **`fpdf2` (pure-Python, `pip` package `fpdf2`, imported as `from fpdf
   import FPDF`) was chosen over any binding to a native PDF engine
   specifically to avoid the ADR-0008 scikit-learn/XGBoost native-hang
   class of problem** — the whole rendering path is Python bytecode, no
   compiled extension to segfault or hang in this environment. Two
   fpdf2-specific quirks were found and fixed during development, not
   worked around by avoiding the feature:
   - Calling `multi_cell(w=0, ...)` twice in a row without resetting the
     x-cursor raises `"Not enough horizontal space to render a single
     character"` — fixed by `pdf.set_x(pdf.l_margin)` before every
     `multi_cell` call in the shared `_line()` helper (`reports/pdf.py`).
   - The core "Helvetica" font is latin-1 only; an em-dash (`—`) in a
     rendered string raises `UnicodeEncodeError`. Fixed by using a plain
     hyphen in every string that is actually rendered to a PDF (docstrings
     and comments are unaffected since they are never rendered).

5. **Three items visible in the architecture's M15 scope line were
   deliberately trimmed, and are roadmap items, not bugs:**
   - **Data-drift notifications.** The import pipeline's data profile
     already computes a row-count-delta "drift" figure (M3, surfaced on the
     Import Jobs page) purely as information for the person reviewing an
     import — there is no drift *threshold* or *alerting* logic anywhere in
     the codebase to hang a notification trigger off of. Adding one would
     mean inventing a threshold with no product requirement backing a
     specific number, which is the same class of fabrication FR-COP-03
     forbids the Copilot from doing. `NotificationType` therefore has five
     members (critical risk, campaign approval, import completed/failed,
     model retrained), not six.
   - **FR-NOT-02 (per-user notification preferences)** is marked `S`
     (should-have, not must-have) in the requirements table and has no
     schema of its own in the architecture's §9.6 sketch — building a
     preferences model would mean inventing both the schema and the UX with
     no spec to build against. Deferred to the roadmap.
   - **Email delivery.** Section 27 lists email/Slack notification channels
     as an explicit v1.1+ roadmap item; v1.0 is in-app only. The
     `NotificationWriter`/`NotificationService` split already isolates
     *emission* from *delivery channel*, so adding a channel later is
     additive, not a rework.

6. **`Notification` carries a `created_at` via `TimestampMixin`, which the
   architecture's §9.6 schema sketch for `notifications` omits.** Every
   other entity in this codebase has a timestamp column, and the
   notification center cannot answer "most recent first" without one. This
   is called out explicitly because it is the one place M15's implemented
   schema is a strict superset of the documented sketch rather than a literal
   transcription of it.

## Consequences

- Any future service that needs to notify a persona or record an
  operational event reuses `NotificationWriter`/`recipients_with_roles`/
  `MetricsWriter` as-is — no new writer family, no new fan-out logic.
- Adding a fourth report section or a fifth report type is additive: one new
  `_render_*` method on `ReportService`, one new `build_*_report` function in
  `reports/pdf.py`, both following the existing `_new_pdf`/`_heading`/`_line`
  helpers and their two documented fpdf2 workarounds.
- M16's dependency audit should note `fpdf2` alongside the existing
  scikit-learn/XGBoost/numpy dependency set from ADR-0008.
- The roadmap's email/Slack notification channel and drift-alerting features
  (section 27) both have a clean seam to attach to: the writer/service split
  for notifications, and the import data-profile's existing drift figure for
  alerting thresholds, respectively.
