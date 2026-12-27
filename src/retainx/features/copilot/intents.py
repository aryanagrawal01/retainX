"""Copilot intent registry and slot extraction (ARCHITECTURE.md section 16.3,
FR-COP-01/04). A fixed keyword/pattern matcher — deliberately not an LLM: a
question either matches one of the seven v1.0 intents or the Copilot
honestly says it cannot answer (FR-COP-03). Everything here is a pure
function: no I/O, fully unit-testable on a fixed adversarial question set.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from retainx.domain.enums import SegmentScheme

_TOP_N_PATTERN = re.compile(r"\btop\s+(\d+)\b")
_DEFAULT_TOP_N = 5


class Intent(StrEnum):
    """The seven v1.0 supported intents (FR-COP-04)."""

    REVENUE_AT_RISK = "revenue_at_risk"
    TOP_AT_RISK_CUSTOMERS = "top_at_risk_customers"
    CHURN_DRIVERS = "churn_drivers"
    SEGMENT_STATS = "segment_stats"
    CAMPAIGN_PERFORMANCE = "campaign_performance"
    HEALTH_DISTRIBUTION = "health_distribution"
    CLV_RANKINGS = "clv_rankings"
    #: A per-customer explanation ("Why is ABC high risk?"). Not part of the
    #: keyword-matched ``INTENT_REGISTRY`` below — it requires resolving a
    #: customer name against stored data first, which ``classify`` (a pure
    #: function) can't do. ``CopilotService`` detects it separately before
    #: falling through to the registry.
    CUSTOMER_EXPLANATION = "customer_explanation"


#: Each group is a set of keywords that must *all* appear as substrings of
#: the normalized question (in any order/position) for that group to match.
#: An intent matches if any one of its groups matches — a deliberately
#: loose-but-deterministic keyword/pattern matcher, not exact phrasing.
_KeywordGroup = tuple[str, ...]


@dataclass(frozen=True)
class IntentSpec:
    intent: Intent
    keyword_groups: tuple[_KeywordGroup, ...]
    example: str
    description: str


# Order matters: more specific phrasing is listed first so an ambiguous
# question (e.g. mentioning both "revenue" and "customers") resolves to the
# earliest, more specific match rather than a looser one later in the list.
INTENT_REGISTRY: tuple[IntentSpec, ...] = (
    IntentSpec(
        intent=Intent.REVENUE_AT_RISK,
        keyword_groups=(
            ("revenue", "at risk"),
            ("mrr", "at risk"),
            ("arr", "at risk"),
            ("money", "at risk"),
            ("revenue", "risk"),
        ),
        example="How much MRR is at risk?",
        description="Org-wide MRR/ARR at risk, with an optional breakdown dimension",
    ),
    IntentSpec(
        intent=Intent.TOP_AT_RISK_CUSTOMERS,
        keyword_groups=(
            ("customers", "at risk"),
            ("customers", "at-risk"),
            ("who", "at risk"),
            ("which customers",),
            ("top accounts",),
        ),
        example="Who are the top 10 at-risk customers?",
        description="The dollar-ranked at-risk customer queue.",
    ),
    IntentSpec(
        intent=Intent.CHURN_DRIVERS,
        keyword_groups=(
            ("churn", "driver"),
            ("driving", "churn"),
            ("why", "churn"),
            ("root cause",),
            ("reason", "churn"),
            ("cause", "churn"),
        ),
        example="What's driving churn?",
        description="Org-wide churn reason-code aggregation.",
    ),
    IntentSpec(
        intent=Intent.CAMPAIGN_PERFORMANCE,
        keyword_groups=(
            ("campaign", "performance"),
            ("campaign", "roi"),
            ("campaign", "results"),
            ("campaign", "performing"),
        ),
        example="How is our current campaign performing?",
        description="Realized retention lift, revenue saved, and ROI for campaigns.",
    ),
    IntentSpec(
        intent=Intent.HEALTH_DISTRIBUTION,
        keyword_groups=(
            ("health", "distribution"),
            ("customer health",),
            ("health score",),
        ),
        example="What's our customer health distribution?",
        description="Org-wide health-band distribution.",
    ),
    IntentSpec(
        intent=Intent.CLV_RANKINGS,
        keyword_groups=(
            ("lifetime value",),
            ("clv",),
            ("valuable customers",),
            ("customers", "by value"),
        ),
        example="Who are our most valuable customers?",
        description="Customers ranked by retention value (CLV x churn probability).",
    ),
    IntentSpec(
        intent=Intent.SEGMENT_STATS,
        keyword_groups=(
            ("segment",),
            ("rfm",),
            ("value tier",),
            ("cluster",),
        ),
        example="How many customers are in each segment?",
        description="Segment membership counts for a scheme (RFM, value tier, or behavioral).",
    ),
)


def normalize(question: str) -> str:
    return " ".join(question.strip().lower().split())


def classify(question: str) -> Intent | None:
    """The first registry entry with a fully-matching keyword group, or
    ``None`` if the question matches nothing (FR-COP-03: honest
    cannot-answer)."""
    normalized = normalize(question)
    if not normalized:
        return None
    for spec in INTENT_REGISTRY:
        for group in spec.keyword_groups:
            if all(keyword in normalized for keyword in group):
                return spec.intent
    return None


def extract_top_n(question: str, default: int = _DEFAULT_TOP_N) -> int:
    match = _TOP_N_PATTERN.search(normalize(question))
    return int(match.group(1)) if match else default


def extract_breakdown_dimension(question: str) -> str | None:
    normalized = normalize(question)
    for dimension, phrases in (
        ("region", ("by region", "per region", "region")),
        ("product", ("by product", "per product", "product")),
        ("segment", ("by segment", "per segment")),
        ("band", ("by risk band", "by band", "risk band")),
    ):
        if any(phrase in normalized for phrase in phrases):
            return dimension
    return None


#: A capitalized word, optionally followed by more capitalized words or bare
#: numbers (so e.g. "Demo Customer 338" is captured whole, not truncated to
#: "Demo Customer" -- the seed dataset names customers "Demo Customer <N>",
#: and matching only the prefix would silently resolve to the wrong,
#: alphabetically-first customer).
_CAPITALIZED_PHRASE_PATTERN = re.compile(
    r"\b([A-Z][A-Za-z0-9&'.]*(?:\s+(?:[A-Z][A-Za-z0-9&'.]*|\d+))*)\b"
)
_EXPLANATION_KEYWORDS = ("why", "risk", "churn", "health", "at-risk")


def looks_like_customer_explanation(question: str) -> bool:
    """True if the question both mentions a risk/churn/health-flavored word
    and contains a capitalized phrase that could be a customer name (e.g.
    "Why is Acme Corp high risk?"). A cheap pre-filter only — the caller
    still has to look the phrase up against real stored customers before
    treating it as one (FR-COP-01: never guess grounding)."""
    normalized = normalize(question)
    if not any(keyword in normalized for keyword in _EXPLANATION_KEYWORDS):
        return False
    return bool(_CAPITALIZED_PHRASE_PATTERN.search(question))


def extract_capitalized_phrases(question: str) -> list[str]:
    """Candidate customer-name substrings, longest first, so the caller can
    try the most specific match before falling back to shorter ones."""
    matches = _CAPITALIZED_PHRASE_PATTERN.findall(question)
    return sorted({m.strip() for m in matches if m.strip()}, key=len, reverse=True)


def intent_options() -> list[tuple[str, str]]:
    """``(slug, description)`` pairs for every registered intent, used to
    ask an LLM to classify a question that the keyword matcher missed. The
    LLM only ever picks among these existing slugs — it can't invent one."""
    return [
        (spec.intent.value, f"{spec.description} Example: {spec.example}")
        for spec in INTENT_REGISTRY
    ]


def extract_segment_scheme(question: str) -> SegmentScheme:
    normalized = normalize(question)
    if "rfm" in normalized:
        return SegmentScheme.RFM
    if "value" in normalized:
        return SegmentScheme.VALUE
    if "behav" in normalized or "cluster" in normalized:
        return SegmentScheme.BEHAVIORAL
    return SegmentScheme.RFM
