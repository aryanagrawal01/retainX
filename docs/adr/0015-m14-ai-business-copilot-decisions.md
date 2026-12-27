# ADR-0015: Milestone 14 AI Business Copilot decisions

**Status:** Accepted
**Date:** 2026-07-25

## Context

Milestone 14 delivers the AI Business Copilot (FR-COP, ARCHITECTURE.md
section 16.3, section 3.18): a natural-language Q&A surface over metrics the
platform has already computed. Section 3.18's non-negotiable framing:
"deliberately not a free-form LLM in v1.0" — a question either resolves to
one of seven fixed intents via a keyword/pattern matcher, or the Copilot
honestly says it cannot answer (FR-COP-03). Zero hallucination is guaranteed
structurally by this pipeline shape, not by prompting.

## Decisions

1. **`CopilotService` calls other services' read-only `get_*` methods
   directly — a deliberate, documented exception to ADR-0011 decision 1.**
   Every other service in this codebase opens exactly one unit of work per
   use case and calls repositories directly rather than other services, to
   avoid nested mutating transactions. `CopilotService` breaks that rule on
   purpose: every method it calls (`RevenueRiskService.get_latest`,
   `RootCauseService.get_org_drivers`, `SegmentationService.get_scheme_stats`,
   `CampaignService.list_campaigns`/`get_performance`,
   `HealthService.get_distribution`, `ClvService.get_top_by_retention_value`,
   `ChurnScoringService.get_summary`) is a pure read with no mutation, so
   there is no commit/rollback interleaving risk a nested transaction would
   normally create. More importantly, reusing each service's own permission
   guard is what makes Copilot answers naturally role-filtered per UC-13
   ("Any authenticated user, role-filtered data") — every one of those
   `*_VIEW`/`CAMPAIGN_VIEW` permissions happens to already be all-roles, so
   this falls out for free instead of requiring a second, easily-drifting
   permission map inside the Copilot itself. Duplicating seven services'
   read logic here instead would be pure risk for no benefit.

2. **Intent classification is a keyword-*group* matcher, not exact-phrase
   matching.** An early draft matched fixed phrases like `"mrr at risk"`
   against the normalized question and failed on its own canonical example
   ("How much **MRR is** at risk?" — the words aren't contiguous). The fix:
   each intent's `IntentSpec.keyword_groups` is a tuple of keyword tuples;
   a group matches when *every* keyword in it is present anywhere in the
   question (as a substring), and an intent matches if *any* of its groups
   matches. This tolerates natural phrasing variance ("MRR is at risk" vs.
   "MRR at risk") while staying a fully deterministic, explainable pattern
   matcher — still not an LLM, just a slightly more forgiving one. Verified
   against both the registry's own seven example questions and a fixed
   adversarial set (`test_copilot_intents.py`).

3. **Resolvers are pure functions over already-fetched DTOs, returning
   `(answer_text, citations)` or raising `CopilotCannotAnswerError`.**
   `CopilotService.ask` does all I/O (classify → extract slots → call the
   right other-service method → call the matching resolver); resolvers
   themselves (`copilot/resolvers.py`) take no `ctx`, no repository, no
   service — just hand-buildable DTOs — so every cannot-answer path (no
   snapshot yet, empty driver list, zero segments, no campaigns, zero health
   scores, no CLV predictions) is unit-tested on fixtures with zero I/O,
   matching the exit criterion "every intent has resolver tests with known
   answers."

4. **Not every citation carries an `as_of` timestamp, and that's honest, not
   a gap.** `CitationDTO.as_of` is `datetime | None`. Revenue-at-risk, health
   distribution, and CLV/at-risk-queue citations use a real timestamp
   (`snapshot.computed_at` or the churn summary's `last_run_at`). Segment
   stats and campaign performance are computed live from current
   memberships/outcomes with no single natural "as of" moment to cite — the
   architecture only requires citing "the computation timestamp" when one
   exists; inventing one for a live aggregate would itself be the kind of
   fabrication FR-COP-03 forbids.

5. **`CAMPAIGN_PERFORMANCE` prefers active campaigns, falling back to all
   campaigns, and never invents a combined metric across them.** Given a
   fleet of campaigns, the resolver reports each one's own stored
   `CampaignPerformanceDTO` (retained/churned counts, realized ROI) rather
   than blending them into a single portfolio-level ROI number — a
   plausible-looking average that no stored computation actually produced.

6. **`Permission.COPILOT_ASK` is one permission covering `ask` and
   `list_supported_questions`, granted to every role including Read-only** —
   ARCHITECTURE.md section 17.3 lists "Copilot" as its own matrix row with
   all five checkmarks, and UC-13 explicitly says "Any authenticated user."
   This is the outer gate; role-filtering of the actual numbers still comes
   from decision 1's reuse of each underlying service's own guard.

## Consequences

- M15 (Notifications, Reports & Audit Viewer) can reuse the same seven
  resolvers' underlying service calls if a PDF report ever wants a
  "narrative summary" section — the grounding guarantee carries over
  unchanged.
- Adding an eighth intent in a future milestone is additive: one new
  `IntentSpec` entry, one new pure resolver function, one new dispatch
  branch in `CopilotService._resolve` — no change to the classification
  algorithm or the cannot-answer contract.
- The roadmap's LLM layer (section 27) would sit in front of these same
  resolvers, generating language around real numbers rather than replacing
  the numbers — the grounding boundary this milestone establishes is exactly
  where that future layer would attach.
