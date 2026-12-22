"""Conditional workflow decision router implementing Urgent, Standard, and Manual Review branches."""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from src.ai_classifier import AIClassificationResult
from src.request_validator import WorkflowRequestInput, inspect_request_safety_and_clarity


class RoutingDecision(BaseModel):
    """Output of the conditional routing engine."""

    route: Literal["URGENT", "STANDARD", "MANUAL_REVIEW"]
    priority: Literal["HIGH", "MEDIUM", "LOW"]
    requires_human_approval: bool = True
    email_template: Literal["urgent", "standard", "none"]
    include_calendar_action: bool = False
    calendar_needs_clarification: bool = False
    missing_calendar_fields: List[str] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)
    planned_steps: List[str] = Field(default_factory=list)


class DecisionRouter:
    """Routes analysed requests into Route A (Urgent), Route B (Standard), or Route C (Manual Review)."""

    def route(
        self,
        request_data: WorkflowRequestInput,
        classification: AIClassificationResult,
        external_failure_reason: Optional[str] = None,
    ) -> RoutingDecision:
        """Evaluate classification and safety checks to determine the workflow branch."""
        is_flagged, safety_reasons = inspect_request_safety_and_clarity(request_data)

        # Route C: Manual Review
        if external_failure_reason or classification.fallback_used or classification.workflow_route == "MANUAL_REVIEW" or is_flagged:
            reasons: List[str] = []
            if external_failure_reason:
                reasons.append(external_failure_reason)
            if classification.fallback_used and classification.error:
                reasons.append(classification.error)
            reasons.extend(safety_reasons)
            if not reasons:
                reasons.append("Ambiguous classification flagged for human review.")

            return RoutingDecision(
                route="MANUAL_REVIEW",
                priority=classification.priority,
                requires_human_approval=True,
                email_template="none",
                include_calendar_action=False,
                reasons=reasons,
                planned_steps=[
                    "Halt automated external actions",
                    "Log review reason in Google Sheets",
                    "Surface request in Manual Review queue",
                ],
            )

        is_meeting = classification.request_category == "Meeting Request"
        missing_cal_fields: List[str] = []
        needs_clarification = False
        if is_meeting:
            if classification.meeting_details is None:
                missing_cal_fields = ["requested_date", "requested_time"]
                needs_clarification = True
            else:
                missing_cal_fields = classification.meeting_details.missing_fields
                needs_clarification = bool(missing_cal_fields)

        # Route A: Urgent Workflow (always retains human approval gate)
        if classification.priority == "HIGH" or classification.workflow_route == "URGENT":
            steps = [
                "Flag request as HIGH priority",
                "Prepare urgent escalation email draft",
                "Log request in Google Sheets (FlowPilot_AI_Workflow_Logs)",
                "Await human approval before sending external notifications",
            ]
            if is_meeting:
                steps.append("Prepare calendar event proposal (or request missing schedule details)")

            return RoutingDecision(
                route="URGENT",
                priority="HIGH",
                requires_human_approval=True,
                email_template="urgent",
                include_calendar_action=is_meeting,
                calendar_needs_clarification=needs_clarification,
                missing_calendar_fields=missing_cal_fields,
                reasons=[classification.reasoning],
                planned_steps=steps,
            )

        # Route B: Standard Workflow (MEDIUM or LOW)
        steps = [
            "Generate concise operational summary",
            "Prepare standard notification email draft",
            "Log request details in Google Sheets (FlowPilot_AI_Workflow_Logs)",
            "Request approval before dispatching external notifications",
        ]
        if is_meeting:
            steps.append(
                "Request date/time clarification before calendar creation"
                if needs_clarification
                else "Prepare Google Calendar event proposal for confirmation"
            )

        return RoutingDecision(
            route="STANDARD",
            priority=classification.priority,
            requires_human_approval=True,
            email_template="standard",
            include_calendar_action=is_meeting,
            calendar_needs_clarification=needs_clarification,
            missing_calendar_fields=missing_cal_fields,
            reasons=[classification.reasoning],
            planned_steps=steps,
        )
