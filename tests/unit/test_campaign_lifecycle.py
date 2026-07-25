"""Campaign state machine (FR-CAM-02)."""

from __future__ import annotations

import pytest

from retainx.core.exceptions import InvalidStateTransitionError
from retainx.domain.enums import CampaignStatus
from retainx.features.campaigns.lifecycle import CAMPAIGN_MACHINE


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (CampaignStatus.DRAFT, CampaignStatus.PENDING_APPROVAL),
        (CampaignStatus.DRAFT, CampaignStatus.CANCELLED),
        (CampaignStatus.PENDING_APPROVAL, CampaignStatus.APPROVED),
        (CampaignStatus.PENDING_APPROVAL, CampaignStatus.REJECTED),
        (CampaignStatus.PENDING_APPROVAL, CampaignStatus.CANCELLED),
        (CampaignStatus.APPROVED, CampaignStatus.ACTIVE),
        (CampaignStatus.APPROVED, CampaignStatus.CANCELLED),
        (CampaignStatus.REJECTED, CampaignStatus.PENDING_APPROVAL),
        (CampaignStatus.ACTIVE, CampaignStatus.COMPLETED),
        (CampaignStatus.ACTIVE, CampaignStatus.CANCELLED),
        (CampaignStatus.COMPLETED, CampaignStatus.ARCHIVED),
    ],
)
def test_legal_transitions(current: CampaignStatus, target: CampaignStatus) -> None:
    CAMPAIGN_MACHINE.validate(current, target)  # must not raise


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (CampaignStatus.DRAFT, CampaignStatus.ACTIVE),  # can't skip approval
        (CampaignStatus.DRAFT, CampaignStatus.APPROVED),
        (CampaignStatus.PENDING_APPROVAL, CampaignStatus.DRAFT),  # no going back
        (CampaignStatus.ACTIVE, CampaignStatus.DRAFT),
        (CampaignStatus.REJECTED, CampaignStatus.ACTIVE),
    ],
)
def test_illegal_transitions_raise(current: CampaignStatus, target: CampaignStatus) -> None:
    with pytest.raises(InvalidStateTransitionError):
        CAMPAIGN_MACHINE.validate(current, target)


@pytest.mark.parametrize("terminal", [CampaignStatus.CANCELLED, CampaignStatus.ARCHIVED])
def test_terminal_states_have_no_outgoing_transitions(terminal: CampaignStatus) -> None:
    assert terminal in CAMPAIGN_MACHINE.terminal_states()
    for target in CampaignStatus:
        assert not CAMPAIGN_MACHINE.can_transition(terminal, target)
