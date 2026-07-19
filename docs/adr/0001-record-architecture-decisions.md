# ADR-0001: Record architecture decisions

**Status:** Accepted
**Date:** 2026-07-19

## Context

ARCHITECTURE.md §21 mandates that every significant decision — and every deviation from the approved architecture document — is recorded as an Architecture Decision Record.

## Decision

We keep ADRs as numbered Markdown files in `docs/adr/`, using this template: Status, Date, Context, Decision, Consequences. A PR that deviates from ARCHITECTURE.md must include both the ADR and the corresponding ARCHITECTURE.md update.

## Consequences

Decision history is reviewable in git; the architecture document never silently drifts from the code.
