# ADR-0003: Milestone 2 identity & tenancy decisions

**Status:** Accepted
**Date:** 2026-07-20

## Context

Implementing identity, multi-tenancy, and RBAC surfaced four decisions that
refine ARCHITECTURE.md §9.1, §17, and §18.

## Decisions

1. **Email normalization instead of CITEXT.** Emails are lowercased at the
   service boundary (`core/text.normalize_email`) and stored as
   `VARCHAR(320)`. Explicit normalization is testable, portable, and avoids
   the `citext` extension dependency; the global unique constraint still
   guarantees one account per email. (§9.1 `CITEXT` → `VARCHAR`.)

2. **`ip_address` as `VARCHAR(45)` instead of `INET`**, holding either IPv4
   or IPv6 text. We store, never compute on, addresses; the dialect-specific
   type bought nothing.

3. **Identity tables are exempt from row-level security — by design.** Login
   (lookup by email), session verification (lookup by JWT `sid`), and
   invitation acceptance (lookup by token hash) are pre-authentication flows:
   the caller's organization is unknowable until the row is found. Each
   exemption is a single-row lookup keyed by an unguessable credential and is
   explicitly named `*_global` in the repository protocols. RLS **policies**
   therefore begin with the first business-data tables in M3; M2 ships the
   full enforcement plumbing: the `app.current_org` transaction-local GUC set
   via `UnitOfWork.bind_org()`, covered by integration tests. Isolation for
   identity aggregates is enforced by layers 1, 2, and 4 (AuthContext,
   org-scoped repositories, and the tenant-isolation test suite).

4. **Denied actions and failed logins audit in a detached transaction.**
   §17.5's "same transaction" rule applies to successful mutations; a denial
   or failed login aborts its use-case transaction, so its audit row is
   written through a separate short-lived transaction (`AuditWriter.
   record_detached`). Otherwise the rollback would erase the evidence.

## Consequences

- ARCHITECTURE.md §9.1 and §18 are read with these substitutions.
- M3's customer tables MUST enable RLS policies using the M2 GUC plumbing;
  this is part of M3's exit criteria.
