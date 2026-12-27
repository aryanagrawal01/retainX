"""Repository protocols (ARCHITECTURE.md section 14).

Every method on a tenant-owned aggregate takes ``org_id`` first — there is no
way to query without it. Methods suffixed ``_global`` are the deliberate,
documented exceptions used by pre-authentication flows (login, session
verification, invitation acceptance), where the caller's organization is by
definition not yet known; each returns a single row located by an
unguessable credential (unique email or a 256-bit token hash).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from retainx.core.pagination import Page, PageRequest
from retainx.domain.entities import (
    ActionCatalog,
    ActionEffectiveness,
    AuditLog,
    BusinessRule,
    Campaign,
    CampaignMember,
    ChurnPrediction,
    ClvPrediction,
    Customer,
    DataProfile,
    FeatureSnapshot,
    HealthScore,
    ImportJob,
    Invitation,
    MetricEvent,
    MlModel,
    Notification,
    Organization,
    OrgSettings,
    Recommendation,
    Report,
    RevenueRiskSnapshot,
    RoiScenario,
    Segment,
    SegmentMembership,
    User,
    UserSession,
)
from retainx.domain.enums import (
    CampaignStatus,
    ModelStatus,
    ModelType,
    RecommendationStatus,
    SegmentScheme,
)
from retainx.domain.read_models import (
    ClvTrainingSnapshotRow,
    CustomerFilter,
    CustomerUpsert,
    FeatureInputs,
    InsertResult,
    NpsResponseInsert,
    PaymentInsert,
    SupportTicketInsert,
    TimelineEntry,
    TrainingSnapshotRow,
    TransactionInsert,
    UpsertResult,
    UsageEventInsert,
)


class OrganizationRepository(Protocol):
    """The tenant root; keyed by its own id, not org-scoped."""

    def add(self, org: Organization) -> None: ...
    def get(self, org_id: UUID) -> Organization | None: ...
    def get_by_slug(self, slug: str) -> Organization | None: ...


class UserRepository(Protocol):
    def add(self, user: User) -> None: ...
    def get(self, org_id: UUID, user_id: UUID) -> User | None: ...
    def get_by_email_global(self, email: str) -> User | None:
        """Pre-auth lookup for login/registration uniqueness. Never expose to UI."""
        ...

    def list_page(self, org_id: UUID, page: PageRequest) -> Page[User]: ...
    def count_active_admins(self, org_id: UUID) -> int: ...


class SessionRepository(Protocol):
    def add(self, session: UserSession) -> None: ...
    def get_global(self, session_id: UUID) -> UserSession | None:
        """Pre-auth lookup during session verification (org comes from the row)."""
        ...

    def revoke_all_for_user(self, org_id: UUID, user_id: UUID, revoked_at: datetime) -> int:
        """Revoke every live session for a user; returns the number revoked."""
        ...


class InvitationRepository(Protocol):
    def add(self, invitation: Invitation) -> None: ...
    def get(self, org_id: UUID, invitation_id: UUID) -> Invitation | None: ...
    def get_by_token_hash_global(self, token_hash: str) -> Invitation | None:
        """Pre-auth lookup during invitation acceptance."""
        ...


class AuditLogRepository(Protocol):
    def add(self, entry: AuditLog) -> None: ...
    def list_page(
        self, org_id: UUID, page: PageRequest, action: str | None = None
    ) -> Page[AuditLog]: ...


class NotificationRepository(Protocol):
    """One user's in-app notification feed (FR-NOT-01)."""

    def add(self, notification: Notification) -> None: ...
    def list_for_user(
        self, org_id: UUID, user_id: UUID, page: PageRequest, *, unread_only: bool = False
    ) -> Page[Notification]: ...
    def mark_read(
        self, org_id: UUID, user_id: UUID, notification_ids: Sequence[UUID], now: datetime
    ) -> int:
        """Mark the given notifications read; returns the count actually
        updated (ignores ids not owned by this user/org)."""
        ...

    def unread_count(self, org_id: UUID, user_id: UUID) -> int: ...


class ReportRepository(Protocol):
    """Generated PDF reports, stored and listed in the report library
    (FR-REP-01/02/03)."""

    def add(self, report: Report) -> None: ...
    def get(self, org_id: UUID, report_id: UUID) -> Report | None: ...
    def list_page(self, org_id: UUID, page: PageRequest) -> Page[Report]: ...


class MetricEventRepository(Protocol):
    """Append-only operational events for the admin System Health panel
    (section 24)."""

    def add(self, event: MetricEvent) -> None: ...
    def summary_since(self, org_id: UUID, since: datetime) -> dict[str, tuple[int, float]]:
        """``{metric_name: (count, sum_of_values)}`` for every metric with at
        least one event in the window — the raw material the panel's
        counters and averages are computed from."""
        ...


class CustomerRepository(Protocol):
    def get(self, org_id: UUID, customer_id: UUID) -> Customer | None: ...
    def get_by_external_id(self, org_id: UUID, external_id: str) -> Customer | None: ...
    def search(self, org_id: UUID, f: CustomerFilter, page: PageRequest) -> Page[Customer]: ...
    def upsert_batch(self, org_id: UUID, rows: Sequence[CustomerUpsert]) -> UpsertResult: ...
    def count_by_status(self, org_id: UUID) -> Mapping[str, int]: ...
    def id_map_for_external_ids(
        self, org_id: UUID, external_ids: Sequence[str]
    ) -> Mapping[str, UUID]:
        """Resolve external ids to customer ids, so event imports can attach
        rows to existing customers (unmatched ids are simply absent)."""
        ...


class EventRepository(Protocol):
    """Append-only inserts for the five customer event streams.

    Each method resolves ``external_customer_id`` to an existing customer via
    the customer repository's id map; rows referencing unknown customers are
    reported as unmatched rather than inserted.
    """

    def insert_transactions(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[TransactionInsert]
    ) -> InsertResult: ...
    def insert_usage_events(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[UsageEventInsert]
    ) -> InsertResult: ...
    def insert_support_tickets(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[SupportTicketInsert]
    ) -> InsertResult: ...
    def insert_payments(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[PaymentInsert]
    ) -> InsertResult: ...
    def insert_nps_responses(
        self, org_id: UUID, id_map: Mapping[str, UUID], rows: Sequence[NpsResponseInsert]
    ) -> InsertResult: ...


class CustomerTimelineRepository(Protocol):
    """Read-only, merged-and-sorted view across the five event streams for
    one customer's Customer 360 timeline (FR-DASH-03)."""

    def list_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int = 50
    ) -> list[TimelineEntry]: ...


class ImportJobRepository(Protocol):
    def add(self, job: ImportJob) -> None: ...
    def get(self, org_id: UUID, job_id: UUID) -> ImportJob | None: ...
    def list_page(self, org_id: UUID, page: PageRequest) -> Page[ImportJob]: ...


class DataProfileRepository(Protocol):
    def add(self, profile: DataProfile) -> None: ...
    def get_for_job(self, org_id: UUID, import_job_id: UUID) -> DataProfile | None: ...
    def latest_for_entity(self, org_id: UUID, entity_type: str) -> DataProfile | None:
        """Most recent completed profile for a given entity type, used as the
        drift baseline for the next import (FR-IMP-07)."""
        ...


class FeatureSourceRepository(Protocol):
    def load_inputs(self, org_id: UUID, as_of: datetime) -> list[FeatureInputs]:
        """All customers with their source events filtered to strictly before
        ``as_of`` (the leakage guard), ready for feature computation."""
        ...


class FeatureSnapshotRepository(Protocol):
    def add(self, snapshot: FeatureSnapshot) -> None: ...

    def existing_keys(
        self, org_id: UUID, feature_set_version: str, cutoffs: Sequence[datetime]
    ) -> set[tuple[UUID, datetime]]:
        """``(customer_id, computed_at)`` pairs already stored at these cutoffs,
        so a historical backfill can skip them and stay idempotent."""
        ...

    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> FeatureSnapshot | None: ...
    def latest_computed_at(self, org_id: UUID) -> datetime | None:
        """Timestamp of the most recent feature run for this org, or None."""
        ...

    def latest_per_customer(self, org_id: UUID) -> list[tuple[UUID, dict[str, Any]]]:
        """The latest feature vector for every customer that has one, as
        ``(customer_id, features)`` — the input to a health run."""
        ...

    def latest_full_per_customer(self, org_id: UUID) -> list[FeatureSnapshot]:
        """The most recent full snapshot row per customer (id + feature-set
        version + features) — the input to a churn scoring run."""
        ...


class HealthScoreRepository(Protocol):
    def add(self, score: HealthScore) -> None: ...
    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> HealthScore | None: ...
    def history_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int
    ) -> list[HealthScore]:
        """Most recent scores first, for the trend chart (FR-CH-04)."""
        ...

    def band_distribution(self, org_id: UUID) -> Mapping[str, int]:
        """Count of customers by their latest health band (FR-DASH-01)."""
        ...

    def latest_computed_at(self, org_id: UUID) -> datetime | None: ...


class OrgSettingsRepository(Protocol):
    def add(self, settings: OrgSettings) -> None: ...
    def get(self, org_id: UUID) -> OrgSettings | None: ...


class SegmentRepository(Protocol):
    def upsert(
        self,
        org_id: UUID,
        scheme: SegmentScheme,
        name: str,
        description: str | None,
        profile: dict[str, object],
    ) -> Segment:
        """Get-or-create a segment by (org, scheme, name); refresh its
        description/profile. Returns the persisted segment (with id)."""
        ...

    def list_by_scheme(self, org_id: UUID, scheme: SegmentScheme) -> list[Segment]: ...
    def get(self, org_id: UUID, segment_id: UUID) -> Segment | None: ...


class SegmentMembershipRepository(Protocol):
    def add(self, membership: SegmentMembership) -> None: ...
    def delete_scheme(self, org_id: UUID, scheme: SegmentScheme) -> int:
        """Remove all memberships whose segment is of ``scheme`` (so a run can
        replace them); returns the number removed."""
        ...

    def segments_for_customer(self, org_id: UUID, customer_id: UUID) -> list[Segment]: ...
    def counts_by_scheme(self, org_id: UUID, scheme: SegmentScheme) -> Mapping[str, int]:
        """Customer count per segment name within a scheme."""
        ...

    def customer_segment_map(self, org_id: UUID, scheme: SegmentScheme) -> Mapping[UUID, str]:
        """Every customer's segment name within one scheme, for the revenue-at-
        risk breakdown-by-segment dimension (FR-RAR-02)."""
        ...


class TrainingDataRepository(Protocol):
    """Assembles raw churn-training rows: every feature snapshot joined with its
    customer's churn outcome. The as-of labeling and leakage guard are applied
    downstream by the pure dataset builder (features/churn/training.py)."""

    def load_training_rows(
        self, org_id: UUID, feature_set_version: str
    ) -> list[TrainingSnapshotRow]:
        """All snapshots of the given feature-set version with each customer's
        current status and churn date, ordered by ``computed_at`` ascending."""
        ...


class MlModelRepository(Protocol):
    """The versioned model registry (FR-CP-05). Models are never deleted, only
    archived; a partial unique index enforces one production model per type."""

    def add(self, model: MlModel) -> None: ...
    def get(self, org_id: UUID, model_id: UUID) -> MlModel | None: ...
    def list_by_type(self, org_id: UUID, model_type: ModelType) -> list[MlModel]:
        """Every version of a model type, newest version first."""
        ...

    def next_version(self, org_id: UUID, model_type: ModelType) -> int:
        """The next monotonic version number for this org and model type."""
        ...

    def get_production(self, org_id: UUID, model_type: ModelType) -> MlModel | None:
        """The current production model of this type, if one is promoted."""
        ...

    def update_status(self, org_id: UUID, model_id: UUID, status: ModelStatus) -> None: ...


class ChurnPredictionRepository(Protocol):
    """Append-only churn inference history (FR-CP-02). Predictions are never
    overwritten; each scoring run inserts new rows."""

    def add(self, prediction: ChurnPrediction) -> None: ...
    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> ChurnPrediction | None: ...
    def history_for_customer(
        self, org_id: UUID, customer_id: UUID, limit: int
    ) -> list[ChurnPrediction]:
        """Most recent predictions first, for the per-customer history view."""
        ...

    def latest_per_customer(self, org_id: UUID) -> list[ChurnPrediction]:
        """Each customer's most recent prediction — the dashboard input."""
        ...

    def latest_predicted_at(self, org_id: UUID) -> datetime | None: ...
    def band_distribution(self, org_id: UUID) -> Mapping[str, int]:
        """Count of customers by their latest prediction's risk band."""
        ...


class ClvTrainingDataRepository(Protocol):
    """Assembles raw CLV-training rows: every feature snapshot joined with its
    customer's forward 365-day revenue. The as-of censoring is applied
    downstream by the pure dataset builder (features/clv/training.py)."""

    def load_training_rows(
        self, org_id: UUID, feature_set_version: str
    ) -> list[ClvTrainingSnapshotRow]:
        """All snapshots of the given feature-set version with each
        customer's forward-365-day revenue, ordered by ``computed_at``
        ascending."""
        ...


class ClvPredictionRepository(Protocol):
    """Append-only CLV inference history (FR-CLV). Predictions are never
    overwritten; each scoring run inserts new rows."""

    def add(self, prediction: ClvPrediction) -> None: ...
    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> ClvPrediction | None: ...
    def latest_per_customer(self, org_id: UUID) -> list[ClvPrediction]:
        """Each customer's most recent CLV prediction."""
        ...

    def top_by_retention_value(self, org_id: UUID, limit: int) -> list[ClvPrediction]:
        """The highest-retention-value customers from their latest
        predictions — the ranking currency across the decision surface."""
        ...


class RevenueRiskSnapshotRepository(Protocol):
    """Append-only revenue-at-risk history (FR-RAR-03)."""

    def add(self, snapshot: RevenueRiskSnapshot) -> None: ...
    def latest(self, org_id: UUID) -> RevenueRiskSnapshot | None: ...
    def trend(self, org_id: UUID, since: datetime) -> list[RevenueRiskSnapshot]:
        """Snapshots at or after ``since``, oldest first, for the trend chart."""
        ...


class ActionCatalogRepository(Protocol):
    """The org's retention-action catalog (FR-REC-01), seeded with defaults
    the first time an org uses the recommendation engine."""

    def add(self, action: ActionCatalog) -> None: ...
    def get(self, org_id: UUID, action_id: UUID) -> ActionCatalog | None: ...
    def get_by_code(self, org_id: UUID, code: str) -> ActionCatalog | None: ...
    def list_active(self, org_id: UUID) -> list[ActionCatalog]: ...
    def has_any(self, org_id: UUID) -> bool:
        """Whether this org has ever had the catalog seeded."""
        ...


class BusinessRuleRepository(Protocol):
    """Org-defined recommendation guardrails (FR-BRE)."""

    def add(self, rule: BusinessRule) -> None: ...
    def get(self, org_id: UUID, rule_id: UUID) -> BusinessRule | None: ...
    def list_all(self, org_id: UUID) -> list[BusinessRule]:
        """Every rule (active and inactive), ordered by priority ascending."""
        ...

    def list_active_ordered(self, org_id: UUID) -> list[BusinessRule]:
        """Active rules only, ordered by priority ascending (lower runs first)."""
        ...

    def update(
        self,
        org_id: UUID,
        rule_id: UUID,
        *,
        name: str,
        priority: int,
        conditions: list[dict[str, Any]],
        effect_params: dict[str, Any],
    ) -> None: ...
    def set_active(self, org_id: UUID, rule_id: UUID, is_active: bool) -> None: ...
    def delete(self, org_id: UUID, rule_id: UUID) -> None: ...
    def has_any(self, org_id: UUID) -> bool:
        """Whether this org has ever had the default rules seeded."""
        ...


class RecommendationRepository(Protocol):
    """Generated retention-action recommendations (FR-REC-01/02)."""

    def add_batch(self, recommendations: Sequence[Recommendation]) -> None: ...
    def get(self, org_id: UUID, recommendation_id: UUID) -> Recommendation | None: ...
    def latest_for_customer(self, org_id: UUID, customer_id: UUID) -> list[Recommendation]:
        """The most recent generation's recommendations for one customer,
        ranked ascending (rank 1 first)."""
        ...

    def supersede_proposed_for_customer(self, org_id: UUID, customer_id: UUID) -> int:
        """Mark this customer's still-``proposed`` recommendations
        ``superseded`` before a fresh batch is generated; returns the count."""
        ...

    def update_status(
        self, org_id: UUID, recommendation_id: UUID, status: RecommendationStatus
    ) -> None: ...


class ActionEffectivenessRepository(Protocol):
    """Per-(action, segment, risk band) Bayesian-smoothed success rate
    (FR-REC-04, section 16.2). Rows exist only once a campaign outcome has
    updated them; scoring falls back to the catalog default until then."""

    def get(
        self,
        org_id: UUID,
        action_id: UUID,
        segment_scheme: str | None,
        segment_name: str | None,
        risk_band: str | None,
    ) -> ActionEffectiveness | None: ...

    def list_for_action(self, org_id: UUID, action_id: UUID) -> list[ActionEffectiveness]:
        """Every effectiveness row across all segment/risk-band buckets for
        this action — the raw material for the ROI simulator's default
        uplift (FR-ROI-01), which needs one aggregate rate, not a
        segment-specific one."""
        ...

    def record_outcome(
        self,
        org_id: UUID,
        action_id: UUID,
        segment_scheme: str | None,
        segment_name: str | None,
        risk_band: str | None,
        *,
        retained: bool,
        prior_mean: float,
        now: datetime,
    ) -> ActionEffectiveness:
        """Get-or-create the row for this key, increment ``attempts`` (and
        ``successes`` if retained), and recompute ``success_rate`` from the
        Bayesian formula (section 16.2). Closes the loop from a campaign
        outcome back into future recommendation scoring."""
        ...


class CampaignRepository(Protocol):
    """Retention campaigns and their approval lifecycle (FR-CAM)."""

    def add(self, campaign: Campaign) -> None: ...
    def get(self, org_id: UUID, campaign_id: UUID) -> Campaign | None: ...
    def list_page(
        self, org_id: UUID, page: PageRequest, status: CampaignStatus | None = None
    ) -> Page[Campaign]: ...


class CampaignMemberRepository(Protocol):
    """Per-customer campaign enrollment with frozen baselines (FR-CAM-04,
    FR-CLL-01)."""

    def add_batch(self, members: Sequence[CampaignMember]) -> None: ...
    def get(self, org_id: UUID, member_id: UUID) -> CampaignMember | None: ...
    def list_for_campaign(self, org_id: UUID, campaign_id: UUID) -> list[CampaignMember]: ...
    def list_for_customer(self, org_id: UUID, customer_id: UUID) -> list[CampaignMember]:
        """Every campaign this customer has ever been enrolled in — the
        Customer 360 campaign-history panel (FR-DASH-03)."""
        ...

    def count_by_outcome(self, org_id: UUID, campaign_id: UUID) -> Mapping[str, int]: ...


class RoiScenarioRepository(Protocol):
    """Saved ROI-simulator scenarios (FR-ROI-03) — point-in-time snapshots of
    a simulation request and its computed three-band result."""

    def add(self, scenario: RoiScenario) -> None: ...
    def get(self, org_id: UUID, scenario_id: UUID) -> RoiScenario | None: ...
    def list_all(self, org_id: UUID) -> list[RoiScenario]: ...
