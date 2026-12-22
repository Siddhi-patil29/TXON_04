"""End-to-end multi-step workflow orchestrator with state tracking and persistence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from config import DATA_DIR, Settings
from integrations.calendar_integration import CalendarIntegration
from integrations.gmail_integration import GmailIntegration
from integrations.sheets_integration import SheetsIntegration
from src.ai_classifier import AIClassificationResult, AIClassifier
from src.approval_manager import ApprovalManager, ApprovalProposal
from src.decision_router import DecisionRouter, RoutingDecision
from src.logger import WorkflowAuditLogger, get_logger
from src.mock_integrations import (
    MockGmailService,
    MockGoogleCalendarService,
    MockGoogleSheetsService,
)
from src.request_validator import RequestDeduplicator, WorkflowRequestInput
from src.webhook_client import WebhookClient, WebhookDispatchResult

logger = get_logger("flowpilot.workflow_manager")


class WorkflowExecutionRecord(BaseModel):
    """Complete tracked record for a single workflow execution."""

    request: WorkflowRequestInput
    classification: Optional[AIClassificationResult] = None
    routing: Optional[RoutingDecision] = None
    approval: Optional[ApprovalProposal] = None
    webhook_result: Optional[WebhookDispatchResult] = None
    execution_status: str = "Submitted"
    approval_status: str = "Pending"
    email_status: str = "Not Sent"
    sheets_status: str = "Not Logged"
    calendar_status: str = "Not Applicable"
    external_tools_triggered: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    execution_notes: List[str] = Field(default_factory=list)
    is_mock_run: bool = True


class WorkflowManager:
    """Coordinates submission, AI classification, routing, webhook dispatch, approvals, and tool execution."""

    def __init__(
        self,
        settings: Settings,
        history_path: Optional[Path] = None,
        mock_sheets_path: Optional[Path] = None,
        audit_log_path: Optional[Path] = None,
        classifier: Optional[AIClassifier] = None,
        webhook_client: Optional[WebhookClient] = None,
        mock_gmail: Optional[MockGmailService] = None,
        mock_sheets: Optional[MockGoogleSheetsService] = None,
        mock_calendar: Optional[MockGoogleCalendarService] = None,
    ) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.settings = settings
        self.history_path = history_path or (DATA_DIR / "runtime_history.json")
        self.audit_logger = WorkflowAuditLogger(audit_file=audit_log_path)

        self.classifier = classifier or AIClassifier(settings)
        self.router = DecisionRouter()
        self.approval_manager = ApprovalManager(settings)
        self.webhook_client = webhook_client or WebhookClient(settings)

        self.mock_gmail = mock_gmail or MockGmailService()
        self.mock_sheets = mock_sheets or MockGoogleSheetsService(storage_path=mock_sheets_path)
        self.mock_calendar = mock_calendar or MockGoogleCalendarService()

        self.gmail = GmailIntegration(settings, mock_service=self.mock_gmail)
        self.sheets = SheetsIntegration(settings, mock_service=self.mock_sheets)
        self.calendar = CalendarIntegration(settings, mock_service=self.mock_calendar)

        self._records: List[WorkflowExecutionRecord] = self._load_history()
        self.deduplicator = RequestDeduplicator(
            initial_ids={rec.request.request_id for rec in self._records}
        )
        for rec in self._records:
            self.deduplicator.register(rec.request)

    def submit_request(
        self,
        request_data: WorkflowRequestInput,
        allow_duplicate_payload: bool = False,
    ) -> WorkflowExecutionRecord:
        """Execute Stage 1 of the workflow: validate, classify, route, dispatch webhook, log to Sheets, and gate on approval."""
        if self.deduplicator.is_duplicate_id(request_data.request_id):
            raise ValueError(f"Duplicate request_id '{request_data.request_id}' rejected.")
        if not allow_duplicate_payload and self.deduplicator.is_duplicate_payload(request_data):
            raise ValueError("An identical request has already been submitted.")

        self.deduplicator.register(request_data)
        record = WorkflowExecutionRecord(
            request=request_data,
            execution_status="Submitted",
            is_mock_run=self.settings.mock_mode,
        )
        record.execution_notes.append("Request submitted and validated.")
        self.audit_logger.log_event(
            request_data.request_id, "Submitted", "OK", "Request validated."
        )

        # Step 2: AI Analysis
        record.execution_status = "Analysing"
        classification = self.classifier.classify(request_data)
        record.classification = classification
        record.execution_notes.append(
            f"AI classified as {classification.request_category} ({classification.priority})"
            + (" [MOCK]" if classification.is_mock else "")
        )
        self.audit_logger.log_event(
            request_data.request_id,
            "Analysing",
            "FALLBACK" if classification.fallback_used else "OK",
            classification.summary,
            {"priority": classification.priority, "route": classification.workflow_route},
        )

        # Step 3: Conditional Routing
        routing = self.router.route(request_data, classification)
        record.routing = routing

        # Step 4: Webhook dispatch to n8n (or mock listener)
        webhook_res = self.webhook_client.dispatch(
            request_data=request_data,
            effective_priority=classification.priority,
            extra_context={
                "route": routing.route,
                "ai_category": classification.request_category,
                "ai_summary": classification.summary,
                "requires_human_approval": routing.requires_human_approval,
                "recipient_urgent": self.settings.gmail_recipient_urgent,
                "recipient_standard": self.settings.gmail_recipient_standard,
            },
        )
        record.webhook_result = webhook_res
        if webhook_res.simulated:
            record.external_tools_triggered.append("n8n Webhook (Simulated)")
        elif webhook_res.success:
            record.external_tools_triggered.append("n8n Webhook")
        else:
            record.errors.append(webhook_res.error or "n8n webhook dispatch failed.")
            record.execution_notes.append("n8n webhook failed; routing safely to Manual Review.")
            routing = self.router.route(
                request_data,
                classification,
                external_failure_reason=webhook_res.error,
            )
            record.routing = routing

        # Step 5: Build approval proposal or mark Manual Review
        proposal = self.approval_manager.build_proposal(request_data, classification, routing)
        record.approval = proposal

        if routing.route == "MANUAL_REVIEW":
            record.execution_status = "Manual Review"
            record.approval_status = "Manual Review Required"
            record.email_status = "Blocked (Manual Review)"
            if routing.reasons:
                record.errors.extend(
                    r for r in routing.reasons if r not in record.errors
                )
        else:
            record.execution_status = "Awaiting Approval"
            record.approval_status = "Pending"
            if routing.include_calendar_action:
                if routing.calendar_needs_clarification:
                    record.calendar_status = (
                        f"Clarification Required (missing: {', '.join(routing.missing_calendar_fields)})"
                    )
                else:
                    record.calendar_status = "Prepared (Awaiting Approval)"

        # Step 6: Log initial state to Google Sheets (upsert by Request_ID)
        self._sync_sheets(record)

        self._records.append(record)
        self._save_history()
        return record

    def approve_and_execute(
        self,
        request_id: str,
        reviewer: str = "Operations Reviewer",
        notes: str = "",
        override_date: Optional[str] = None,
        override_time: Optional[str] = None,
    ) -> WorkflowExecutionRecord:
        """Approve a pending request and execute Gmail (+ optional Calendar) and Sheets update."""
        record = self.get_record(request_id)
        if record is None:
            raise KeyError(f"Request '{request_id}' not found.")
        if record.approval is None or record.approval.status != "PENDING":
            raise ValueError(
                f"Request '{request_id}' is not awaiting approval (status={record.execution_status})."
            )

        record.execution_status = "Processing"
        approved_proposal = self.approval_manager.approve(
            record.approval, reviewer=reviewer, notes=notes
        )

        # Allow reviewer to supply missing meeting date/time if provided in UI
        if approved_proposal.proposed_calendar and (override_date or override_time):
            cal = approved_proposal.proposed_calendar
            new_date = override_date or cal.requested_date
            new_time = override_time or cal.requested_time
            missing = []
            if not new_date:
                missing.append("requested_date")
            if not new_time:
                missing.append("requested_time")
            approved_proposal = approved_proposal.model_copy(
                update={
                    "proposed_calendar": cal.model_copy(
                        update={
                            "requested_date": new_date,
                            "requested_time": new_time,
                            "missing_fields": missing,
                            "needs_clarification": bool(missing),
                        }
                    )
                }
            )

        record.approval = approved_proposal
        record.approval_status = "Approved"
        self.audit_logger.log_event(
            request_id, "Approved", "OK", f"Approved by {approved_proposal.decision_by}."
        )

        required_failure = False

        # Execute Gmail notification
        if approved_proposal.proposed_email:
            email_res = self.gmail.send(
                request_id=request_id,
                recipient=approved_proposal.proposed_email.recipient,
                subject=approved_proposal.proposed_email.subject,
                body=approved_proposal.proposed_email.body,
                template_type=approved_proposal.proposed_email.template_type,
            )
            record.email_status = email_res.get("status", "Unknown")
            tool_label = "Gmail (Simulated)" if email_res.get("simulated") else "Gmail"
            if tool_label not in record.external_tools_triggered:
                record.external_tools_triggered.append(tool_label)
            if not email_res.get("success"):
                required_failure = True
                err = email_res.get("error", "Gmail delivery failed.")
                record.errors.append(err)
                record.execution_notes.append(f"Email step failed: {err}")
            else:
                record.execution_notes.append(email_res.get("message", "Email notification handled."))

        # Execute optional Calendar creation if meeting details are complete
        if approved_proposal.proposed_calendar:
            cal = approved_proposal.proposed_calendar
            if cal.needs_clarification:
                record.calendar_status = (
                    f"Clarification Required (missing: {', '.join(cal.missing_fields)})"
                )
                record.execution_notes.append(
                    "Calendar event skipped: missing date/time; clarification requested."
                )
            else:
                cal_res = self.calendar.create_event(
                    request_id=request_id,
                    title=cal.title,
                    requested_date=cal.requested_date,
                    requested_time=cal.requested_time,
                    participants=cal.participants,
                )
                record.calendar_status = cal_res.get("status", "Unknown")
                tool_label = (
                    "Google Calendar (Simulated)" if cal_res.get("simulated") else "Google Calendar"
                )
                if tool_label not in record.external_tools_triggered:
                    record.external_tools_triggered.append(tool_label)
                if not cal_res.get("success"):
                    required_failure = True
                    err = cal_res.get("error", "Google Calendar creation failed.")
                    record.errors.append(err)

        # Update execution status BEFORE final Sheets sync so Sheets reflects true outcome
        record.execution_status = "Failed" if required_failure else "Completed"
        sheets_ok = self._sync_sheets(record)
        if not sheets_ok:
            record.execution_status = "Failed"

        self.audit_logger.log_event(
            request_id,
            record.execution_status,
            "ERROR" if record.execution_status == "Failed" else "OK",
            f"Post-approval execution finished with status={record.execution_status}.",
        )
        self._save_history()
        return record

    def reject_request(
        self,
        request_id: str,
        reviewer: str = "Operations Reviewer",
        notes: str = "",
    ) -> WorkflowExecutionRecord:
        """Reject a pending request so external notifications are not sent."""
        record = self.get_record(request_id)
        if record is None:
            raise KeyError(f"Request '{request_id}' not found.")
        if record.approval is None or record.approval.status != "PENDING":
            raise ValueError(
                f"Request '{request_id}' is not awaiting approval (status={record.execution_status})."
            )

        record.approval = self.approval_manager.reject(
            record.approval, reviewer=reviewer, notes=notes
        )
        record.approval_status = "Rejected"
        record.email_status = "Cancelled (Rejected)"
        record.execution_status = "Manual Review"
        record.execution_notes.append(
            f"Action rejected by {record.approval.decision_by}: {record.approval.decision_notes}"
        )
        self._sync_sheets(record)
        self.audit_logger.log_event(
            request_id, "Rejected", "WARN", f"Rejected by {record.approval.decision_by}."
        )
        self._save_history()
        return record

    def resolve_manual_review(
        self,
        request_id: str,
        reviewer: str = "Operations Reviewer",
        notes: str = "Reviewed and resolved manually.",
        mark_completed: bool = True,
    ) -> WorkflowExecutionRecord:
        """Mark a Manual Review item as resolved by an operator."""
        record = self.get_record(request_id)
        if record is None:
            raise KeyError(f"Request '{request_id}' not found.")

        record.approval_status = f"Reviewed by {reviewer}"
        record.execution_status = "Completed" if mark_completed else "Failed"
        record.execution_notes.append(f"Manual review resolved by {reviewer}: {notes}")
        self._sync_sheets(record)
        self._save_history()
        return record

    def _sync_sheets(self, record: WorkflowExecutionRecord) -> bool:
        """Upsert current execution record into Google Sheets (or mock store)."""
        req = record.request
        cls = record.classification
        route = record.routing.route if record.routing else "MANUAL_REVIEW"

        row = {
            "Request_ID": req.request_id,
            "Submission_Date": req.submitted_at,
            "User_Name": req.name,
            "Email": req.email,
            "Department": req.department,
            "Request_Category": cls.request_category if cls else req.category,
            "Subject": req.subject,
            "Description": req.description,
            "AI_Summary": cls.summary if cls else "",
            "AI_Priority": cls.priority if cls else "MEDIUM",
            "Workflow_Route": route,
            "Approval_Status": record.approval_status,
            "Email_Status": record.email_status,
            "Execution_Status": record.execution_status,
            "Error_Details": " | ".join(record.errors),
        }

        res = self.sheets.log_request(row)
        record.sheets_status = res.get("status", "Unknown")
        tool_label = "Google Sheets (Simulated)" if res.get("simulated") else "Google Sheets"
        if tool_label not in record.external_tools_triggered:
            record.external_tools_triggered.append(tool_label)

        if not res.get("success"):
            record.errors.append(res.get("error", "Google Sheets logging failed."))
            return False
        return True

    def get_record(self, request_id: str) -> Optional[WorkflowExecutionRecord]:
        """Find a tracked workflow record by Request_ID."""
        for record in self._records:
            if record.request.request_id == request_id:
                return record
        return None

    def list_records(self) -> List[WorkflowExecutionRecord]:
        """Return all workflow records newest-first."""
        return list(reversed(self._records))

    def get_statistics(self) -> Dict[str, int]:
        """Compute dashboard metrics across all stored workflow records."""
        total = len(self._records)
        urgent = sum(1 for r in self._records if r.routing and r.routing.route == "URGENT")
        standard = sum(1 for r in self._records if r.routing and r.routing.route == "STANDARD")
        completed = sum(1 for r in self._records if r.execution_status == "Completed")
        failed = sum(1 for r in self._records if r.execution_status == "Failed")
        awaiting_approval = sum(
            1 for r in self._records if r.execution_status == "Awaiting Approval"
        )
        manual_review = sum(1 for r in self._records if r.execution_status == "Manual Review")

        return {
            "total": total,
            "urgent": urgent,
            "standard": standard,
            "completed": completed,
            "failed": failed,
            "awaiting_approval": awaiting_approval,
            "manual_review": manual_review,
        }

    def clear_history(self) -> None:
        """Clear runtime history (useful for resetting demos)."""
        self._records = []
        self.deduplicator = RequestDeduplicator()
        if self.history_path.exists():
            self.history_path.unlink()

    def _load_history(self) -> List[WorkflowExecutionRecord]:
        """Load persisted workflow records from disk."""
        if not self.history_path.exists():
            return []
        try:
            raw = json.loads(self.history_path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return []
            return [WorkflowExecutionRecord.model_validate(item) for item in raw]
        except Exception as exc:
            logger.warning("Could not load workflow history: %s", exc)
            return []

    def _save_history(self) -> None:
        """Persist workflow records to disk."""
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [rec.model_dump(mode="json") for rec in self._records]
        self.history_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
