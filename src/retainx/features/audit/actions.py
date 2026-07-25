"""Audit action vocabulary. Values are persisted; never rename casually."""

from __future__ import annotations

from enum import StrEnum


class AuditAction(StrEnum):
    ORG_CREATED = "org.created"
    ORG_UPDATED = "org.updated"

    USER_REGISTERED = "user.registered"
    USER_INVITED = "user.invited"
    USER_JOINED = "user.joined"
    USER_LOGIN = "user.login"
    USER_LOGIN_FAILED = "user.login_failed"
    USER_LOGIN_LOCKED = "user.login_locked"
    USER_LOGOUT = "user.logout"
    USER_PASSWORD_CHANGED = "user.password_changed"
    USER_ROLE_CHANGED = "user.role_changed"
    USER_DEACTIVATED = "user.deactivated"

    IMPORT_CREATED = "import.created"
    IMPORT_VALIDATED = "import.validated"
    IMPORT_COMPLETED = "import.completed"
    IMPORT_PARTIALLY_COMPLETED = "import.partially_completed"
    IMPORT_FAILED = "import.failed"

    FEATURES_COMPUTED = "features.computed"
    HEALTH_COMPUTED = "health.computed"
    SEGMENTS_COMPUTED = "segments.computed"
    MODEL_TRAINED = "model.trained"
    MODEL_PROMOTED = "model.promoted"
    PREDICTIONS_COMPUTED = "predictions.computed"
    CLV_COMPUTED = "clv.computed"
    REVENUE_RISK_COMPUTED = "revenue_risk.computed"
    RECOMMENDATIONS_GENERATED = "recommendations.generated"
    RECOMMENDATION_ACCEPTED = "recommendation.accepted"
    RECOMMENDATION_DISMISSED = "recommendation.dismissed"
    RULE_CREATED = "rule.created"
    RULE_UPDATED = "rule.updated"
    RULE_TOGGLED = "rule.toggled"
    RULE_DELETED = "rule.deleted"

    CAMPAIGN_CREATED = "campaign.created"
    CAMPAIGN_SUBMITTED = "campaign.submitted"
    CAMPAIGN_APPROVED = "campaign.approved"
    CAMPAIGN_REJECTED = "campaign.rejected"
    CAMPAIGN_CANCELLED = "campaign.cancelled"
    CAMPAIGN_ACTIVATED = "campaign.activated"
    CAMPAIGN_MEMBER_CONTACTED = "campaign_member.contacted"
    CAMPAIGN_MEMBER_OUTCOME_RECORDED = "campaign_member.outcome_recorded"

    ROI_SCENARIO_SAVED = "roi_scenario.saved"
    ROI_SCENARIO_CONVERTED = "roi_scenario.converted_to_campaign"

    REPORT_GENERATED = "report.generated"

    SETTINGS_UPDATED = "settings.updated"

    PERMISSION_DENIED = "permission.denied"
