# ADR-0007: Milestone 6 segmentation decisions

**Status:** Accepted
**Date:** 2026-07-22

## Context

Milestone 6 builds customer segmentation (FR-SEG): RFM, value tiers, and
behavioral clustering. These decisions refine ARCHITECTURE.md sections 3.7, 9.4,
and 13, and record one deviation from the originally planned dependency set that
required (and received) this ADR.

## Decisions

1. **Segmentation consumes feature snapshots, like health.** Every scheme reads
   the latest fs_v1 feature vector per customer
   (`feature_snapshots.latest_per_customer`) rather than re-deriving anything
   from raw events, keeping FR-FE-03's "one feature registry, no duplicate
   feature logic". A run therefore segments only customers that already have a
   feature snapshot; the intended flow is import → compute features → run
   segmentation.

2. **RFM scores use fixed, documented thresholds and a total (R, F) grid.**
   Recency, frequency, and monetary each map to a 1-5 score via fixed boundaries
   (`rfm.py`), and the (R, F) pair resolves through a 25-cell grid to exactly one
   of ten named segments (Champions, Loyal, … Lost). The mapping is total —
   every combination lands somewhere — so classification is deterministic per
   customer and needs no fitting. The monetary score is informational (returned
   but not used for the segment name), normalizing revenue against annual
   expected (`mrr × 12`) with an absolute-dollar fallback when there is no
   recurring revenue. The threshold integers are the spec itself, so `PLR2004`
   ("magic value") is suppressed for `rfm.py`/`value.py` in `pyproject.toml`.

3. **Value tiers are rank-based quartiles, not fixed dollar cut-offs.** Customers
   are ranked by annual value (`mrr × 12`, falling back to `monetary_365d`) and
   split into Platinum/Gold/Silver/Bronze quartiles (`value.py`). Rank-based
   tiers stay meaningful across organizations of very different absolute revenue
   scales, where fixed dollar thresholds would put every customer in one bucket.

4. **Behavioral clustering is a self-contained numpy K-Means, not scikit-learn.**
   This is the deviation this ADR exists to record. The architecture named
   scikit-learn's `KMeans` for FR-SEG-03. In the local/CI development
   environment, a bare `KMeans().fit()` hangs indefinitely (native OpenMP
   threading init stalls under the sandboxed Windows toolchain, even with
   `OMP_NUM_THREADS=1`), which makes the milestone impossible to verify. Rather
   than ship an unverifiable dependency, `clustering.py` implements Lloyd's
   algorithm with k-means++ initialization and a silhouette-based k-selection
   directly on numpy:
   - Features are standardized (z-scored); `k` is chosen from `[2, 6]` by best
     mean silhouette, capped at `n − 1`.
   - `N_INIT = 10` restarts with a fixed base seed (`RANDOM_STATE = 42`) and the
     lowest-inertia fit wins, so runs are **deterministic**.
   - Silhouette is O(n²); it is computed on a capped sample
     (`MAX_SILHOUETTE_SAMPLES = 1500`) for large orgs.
   - Fewer than `MIN_SAMPLES_FOR_CLUSTERING = 10` customers, or no feature
     variance, falls back to a single "all customers" cluster.
   Consequence: scikit-learn is removed from `pyproject.toml` dependencies and
   from the mypy overrides. The public contract (deterministic clusters with
   human-readable profiles) is unchanged, and the implementation is small,
   typed, and locally testable. If a future environment supports sklearn without
   the hang, swapping the engine behind `clustering.cluster()` is isolated to one
   module.

5. **A customer holds exactly one membership per scheme, enforced by
   replace-on-run.** Each run upserts the scheme's `segments`, deletes that
   scheme's existing `segment_memberships`, then inserts the new ones inside one
   unit of work (`SegmentationService._replace_scheme`). Rerunning a scheme
   re-segments without duplicating or stranding memberships, and the three
   schemes are independent (running RFM never touches value or behavioral rows).
   `segment_memberships` has a unique `(org, customer, segment)` constraint as a
   backstop.

6. **`segments` and `segment_memberships` follow the incremental migration +
   RLS pattern.** Migration 0006 creates both tables with `ENABLE` + `FORCE ROW
   LEVEL SECURITY` and the standard org policy, and both are added to the
   tenant-isolation and RLS probe suites (ADR-0003). `segment.profile` is JSONB
   (cluster centroids, tier bounds, RFM criteria); `segment_memberships.segment_id`
   is a real FK to `segments.id`, while `customer_id` is an unconstrained UUID
   consistent with the org-scoped soft-reference style used elsewhere.

## Consequences

- M7's churn model and downstream campaign targeting can filter on segment
  membership; segments are versioned only implicitly through the feature set they
  were computed from, so a materially different `feature_set_version` warrants a
  re-run.
- The numpy K-Means is the project's clustering primitive going forward; any
  later scheme needing clustering should reuse `clustering.py` rather than
  reintroducing scikit-learn.
