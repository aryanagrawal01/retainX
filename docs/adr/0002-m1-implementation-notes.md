# ADR-0002: Milestone 1 implementation deviations

**Status:** Accepted
**Date:** 2026-07-19

## Context

Implementing the M1 skeleton surfaced four small deviations from the letter of ARCHITECTURE.md. None change the architecture's intent.

## Decisions

1. **`DataImportError` instead of `ImportError_`** (§13.5). The trailing-underscore name existed only to dodge Python's builtin `ImportError`; `DataImportError` is clearer and cannot be confused with the builtin.
2. **Logging configuration lives only in `observability/logging.py`.** §12 listed both `config/logging_config.py` and `observability/logging.py`; keeping one module honors the no-duplicate-logic rule. `config/` holds settings only.
3. **`core/result_types.py` deferred.** Result DTP primitives will be introduced by the first milestone that needs them (M3 import results) rather than shipping an empty module, per the no-placeholder rule.
4. **`docker-compose.prod.yml` deferred to M15** as already scheduled in §28; M1 ships the dev compose stack only.
5. **Dependency pinning:** direct dependencies are pinned exactly in `pyproject.toml` as the interim lock; a generated lock file (pip-tools) is adopted when the dependency set stabilizes (target: M3).

## Consequences

ARCHITECTURE.md §12/§13.5 are interpreted with these substitutions; later milestones follow the same naming.
