"""Campaign state machine (FR-CAM-02).

    draft -> pending_approval -> approved -> active -> completed -> archived
                 ^   |  \\             |
                 |   v   \\-> cancelled (from any non-terminal state)
              rejected --

A rejected campaign can be resubmitted directly to ``pending_approval``
(UC-09's "rejected with comment -> back to draft" loop, realized as a
resubmission rather than forcing a round-trip through ``draft``). Cancellation
is reachable from every non-terminal state; ``completed``/``cancelled``/
``archived`` have no outgoing transitions.
"""

from __future__ import annotations

from retainx.core.state_machine import StateMachine
from retainx.domain.enums import CampaignStatus

CAMPAIGN_MACHINE: StateMachine[CampaignStatus] = StateMachine(
    "Campaign",
    {
        CampaignStatus.DRAFT: {CampaignStatus.PENDING_APPROVAL, CampaignStatus.CANCELLED},
        CampaignStatus.PENDING_APPROVAL: {
            CampaignStatus.APPROVED,
            CampaignStatus.REJECTED,
            CampaignStatus.CANCELLED,
        },
        CampaignStatus.APPROVED: {CampaignStatus.ACTIVE, CampaignStatus.CANCELLED},
        CampaignStatus.REJECTED: {CampaignStatus.PENDING_APPROVAL, CampaignStatus.CANCELLED},
        CampaignStatus.ACTIVE: {CampaignStatus.COMPLETED, CampaignStatus.CANCELLED},
        CampaignStatus.COMPLETED: {CampaignStatus.ARCHIVED},
        CampaignStatus.CANCELLED: set(),
        CampaignStatus.ARCHIVED: set(),
    },
)
