"""Human-in-the-loop approval state and proposed action builder."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Literal, Optional

from pydantic import BaseModel, Field

from config import Settings
from src.ai_classifier import AIClassificationResult
from src.decision_router import RoutingDecision
from src.request_validator import WorkflowRequestInput


class ProposedEmailAction(BaseModel):
    """Email notification prepared for human review prior to sending."""

    recipient: str
    subject: str
    body: str
    template_type: Literal["urgent", "standard"]


class ProposedCalendarAction(BaseModel):
    """Calendar event prepared for human confirmation prior to creation."""

    title: str
    requested_date: Optional[str] = None
    requested_time: Optional[str] = None
    participants: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    missing_fields: list[str] = Field(default_factory=list)


class ApprovalProposal(BaseModel):
    """Represents pending or resolved human approval for a workflow request."""

    request_id: str
    status: Literal["PENDING", "APPROVED", "REJECTED", "NOT_APPLICABLE"] = "PENDING"
    proposed_email: Optional[ProposedEmailAction] = None
    proposed_calendar: Optional[ProposedCalendarAction] = None
    decision_by: Optional[str] = None
    decision_at: Optional[str] = None
    decision_notes: Optional[str] = None


class ApprovalManager:
    """Builds action proposals and validates human approval transitions."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def build_proposal(
        self,
        request_data: WorkflowRequestInput,
        classification: AIClassificationResult,
        routing: RoutingDecision,
    ) -> ApprovalProposal:
        """Create proposed external actions without executing them."""
        if routing.route == "MANUAL_REVIEW":
            return ApprovalProposal(
                request_id=request_data.request_id,
                status="NOT_APPLICABLE",
            )

        is_urgent = routing.route == "URGENT"
        recipient = (
            self.settings.gmail_recipient_urgent
            if is_urgent
            else self.settings.gmail_recipient_standard
        )
        subject = (
            "URGENT BUSINESS REQUEST – Immediate Attention Required"
            if is_urgent
            else "New Business Request – Workflow Notification"
        )
        body = self._format_email_body(request_data, classification, routing)

        proposed_email = ProposedEmailAction(
            recipient=recipient,
            subject=f"{subject} [{request_data.request_id[:8]}]",
            body=body,
            template_type="urgent" if is_urgent else "standard",
        )

        proposed_calendar: Optional[ProposedCalendarAction] = None
        if routing.include_calendar_action:
            details = classification.meeting_details
            proposed_calendar = ProposedCalendarAction(
                title=(details.title if details and details.title else request_data.subject),
                requested_date=details.requested_date if details else None,
                requested_time=details.requested_time if details else None,
                participants=details.participants if details else [],
                needs_clarification=routing.calendar_needs_clarification,
                missing_fields=routing.missing_calendar_fields,
            )

        return ApprovalProposal(
            request_id=request_data.request_id,
            status="PENDING",
            proposed_email=proposed_email,
            proposed_calendar=proposed_calendar,
        )

    @staticmethod
    def approve(
        proposal: ApprovalProposal,
        reviewer: str = "Operations Reviewer",
        notes: str = "",
    ) -> ApprovalProposal:
        """Mark a pending proposal as approved."""
        if proposal.status != "PENDING":
            raise ValueError(f"Cannot approve proposal in state '{proposal.status}'.")

        return proposal.model_copy(
            update={
                "status": "APPROVED",
                "decision_by": reviewer.strip() or "Operations Reviewer",
                "decision_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "decision_notes": notes.strip() or "Approved via FlowPilot AI dashboard.",
            }
        )

    @staticmethod
    def reject(
        proposal: ApprovalProposal,
        reviewer: str = "Operations Reviewer",
        notes: str = "",
    ) -> ApprovalProposal:
        """Mark a pending proposal as rejected so external actions stay blocked."""
        if proposal.status != "PENDING":
            raise ValueError(f"Cannot reject proposal in state '{proposal.status}'.")

        return proposal.model_copy(
            update={
                "status": "REJECTED",
                "decision_by": reviewer.strip() or "Operations Reviewer",
                "decision_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "decision_notes": notes.strip() or "Rejected by reviewer.",
            }
        )

    @staticmethod
    def _format_email_body(
        request_data: WorkflowRequestInput,
        classification: AIClassificationResult,
        routing: RoutingDecision,
    ) -> str:
        """Render structured business notification text."""
        header = (
            "PRIORITY ESCALATION NOTICE"
            if routing.route == "URGENT"
            else "STANDARD WORKFLOW NOTIFICATION"
        )
        lines = [
            header,
            "-" * len(header),
            f"Request ID:       {request_data.request_id}",
            f"Workflow Route:   {routing.route}",
            f"AI Priority:      {classification.priority}",
            f"Category:         {classification.request_category}",
            f"Subject:          {request_data.subject}",
            f"Requester:        {request_data.name} ({request_data.email})",
            f"Department:       {request_data.department}",
            f"Submitted At:     {request_data.submitted_at}",
            "",
            "AI Summary:",
            classification.summary,
            "",
            "Recommended Action:",
            classification.recommended_action,
        ]
        return "\n".join(lines)

    @staticmethod
    def to_summary_dict(proposal: ApprovalProposal) -> Dict[str, Any]:
        """Serialize proposal metadata for logs and UI."""
        return proposal.model_dump()
