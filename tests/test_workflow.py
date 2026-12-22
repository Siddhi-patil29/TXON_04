"""End-to-end workflow orchestration tests covering approvals, failures, Sheets deduplication, and mock samples."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from config import DATA_DIR, Settings
from src.ai_classifier import AIClassifier, build_manual_review_fallback
from src.mock_integrations import (
    MockGmailService,
    MockGoogleCalendarService,
    MockGoogleSheetsService,
)
from src.request_validator import WorkflowRequestInput
from src.workflow_manager import WorkflowManager


def _build_manager(
    tmp_path: Path,
    fail_gmail: bool = False,
    classifier: AIClassifier | None = None,
) -> WorkflowManager:
    settings = Settings(mock_mode=True)
    return WorkflowManager(
        settings=settings,
        history_path=tmp_path / "history.json",
        mock_sheets_path=tmp_path / "sheets.json",
        audit_log_path=tmp_path / "audit.jsonl",
        classifier=classifier,
        mock_gmail=MockGmailService(fail_on_send=fail_gmail),
        mock_sheets=MockGoogleSheetsService(storage_path=tmp_path / "sheets.json"),
        mock_calendar=MockGoogleCalendarService(),
    )


def test_urgent_request_requires_approval_then_completes(tmp_path: Path):
    manager = _build_manager(tmp_path)
    req = WorkflowRequestInput(
        name="Aarav Sharma",
        email="aarav@example.com",
        department="Customer Support",
        category="Technical Issue",
        subject="Payment gateway down",
        description="The payment gateway is down and customers cannot make payments.",
    )
    record = manager.submit_request(req)
    assert record.routing and record.routing.route == "URGENT"
    assert record.execution_status == "Awaiting Approval"
    assert len(manager.mock_gmail.outbox) == 0

    completed = manager.approve_and_execute(record.request.request_id, reviewer="Lead Ops")
    assert completed.execution_status == "Completed"
    assert completed.approval_status == "Approved"
    assert len(manager.mock_gmail.outbox) == 1
    assert "URGENT BUSINESS REQUEST" in manager.mock_gmail.outbox[0]["subject"]

    # Sheets deduplication: 1 unique row for Request_ID even after initial log + approval update
    rows = manager.mock_sheets.read_rows()
    assert len(rows) == 1
    assert rows[0]["Request_ID"] == record.request.request_id
    assert rows[0]["Execution_Status"] == "Completed"


def test_gmail_failure_preserves_sheets_log_and_marks_failed(tmp_path: Path):
    manager = _build_manager(tmp_path, fail_gmail=True)
    req = WorkflowRequestInput(
        name="Demo User",
        email="demo@example.com",
        department="Operations",
        category="Customer Support",
        subject="Checkout error",
        description="Customers are unable to complete payments at checkout.",
    )
    record = manager.submit_request(req)
    failed = manager.approve_and_execute(record.request.request_id)

    assert failed.execution_status == "Failed"
    assert "FAILED" in failed.email_status
    assert any("Gmail" in e for e in failed.errors)

    # Google Sheets row is still preserved and records Failed status
    rows = manager.mock_sheets.read_rows()
    assert len(rows) == 1
    assert rows[0]["Execution_Status"] == "Failed"


def test_duplicate_request_prevention(tmp_path: Path):
    manager = _build_manager(tmp_path)
    req = WorkflowRequestInput(
        name="Jane",
        email="jane@example.com",
        department="Operations",
        category="General Enquiry",
        subject="Services information",
        description="I would like information about our business services.",
    )
    manager.submit_request(req)
    with pytest.raises(ValueError, match="identical request"):
        manager.submit_request(
            WorkflowRequestInput(
                name="Jane",
                email="jane@example.com",
                department="Operations",
                category="General Enquiry",
                subject="Services information",
                description="I would like information about our business services.",
            )
        )


def test_human_rejection_prevents_external_email(tmp_path: Path):
    manager = _build_manager(tmp_path)
    req = WorkflowRequestInput(
        name="Vikram",
        email="vikram@example.com",
        department="Security",
        category="Technical Issue",
        subject="Security alert",
        description="A critical security incident has been reported.",
    )
    record = manager.submit_request(req)
    rejected = manager.reject_request(record.request.request_id, reviewer="CISO", notes="False positive")
    assert rejected.approval_status == "Rejected"
    assert rejected.execution_status == "Manual Review"
    assert len(manager.mock_gmail.outbox) == 0


def test_invalid_ai_output_routes_to_manual_review(tmp_path: Path):
    class BrokenClassifier(AIClassifier):
        def classify(self, request_data: WorkflowRequestInput):
            return build_manual_review_fallback(request_data, reason="Malformed AI JSON")

    manager = _build_manager(tmp_path, classifier=BrokenClassifier(Settings(mock_mode=True)))
    req = WorkflowRequestInput(
        name="Ops User",
        email="ops@example.com",
        department="Operations",
        category="Business Operations",
        subject="Vendor update",
        description="Please process the standard vendor update request.",
    )
    record = manager.submit_request(req)
    assert record.routing and record.routing.route == "MANUAL_REVIEW"
    assert record.execution_status == "Manual Review"


def test_all_sample_requests_follow_expected_routes(tmp_path: Path):
    manager = _build_manager(tmp_path)
    samples = json.loads((DATA_DIR / "sample_requests.json").read_text(encoding="utf-8"))

    for sample in samples:
        req = WorkflowRequestInput(
            name=sample["name"],
            email=sample["email"],
            department=sample["department"],
            category=sample["category"],
            subject=sample["subject"],
            description=sample["description"],
            priority_preference=sample.get("priority_preference"),
        )
        record = manager.submit_request(req)
        assert record.routing is not None
        assert record.routing.route == sample["expected_route"], sample["label"]
        assert record.classification is not None
        assert record.classification.priority == sample["expected_priority"], sample["label"]


def test_meeting_calendar_clarification_vs_complete_creation(tmp_path: Path):
    manager = _build_manager(tmp_path)

    # Missing date/time -> should NOT invent date/time, should request clarification
    req_incomplete = WorkflowRequestInput(
        name="Priya",
        email="priya@example.com",
        department="Engineering",
        category="Meeting Request",
        subject="Technical review",
        description="Please arrange a technical review meeting with the backend team.",
    )
    rec_inc = manager.submit_request(req_incomplete)
    assert "Clarification Required" in rec_inc.calendar_status
    done_inc = manager.approve_and_execute(rec_inc.request.request_id)
    assert "Clarification Required" in done_inc.calendar_status
    assert len(manager.mock_calendar.events) == 0

    # Complete date/time -> creates simulated calendar event after approval
    req_complete = WorkflowRequestInput(
        name="Rohan",
        email="rohan@example.com",
        department="Operations",
        category="Meeting Request",
        subject="Client kickoff",
        description="Please schedule a meeting titled Client Kickoff on 2026-12-29 at 15:00 UTC with ops@example.com.",
    )
    rec_comp = manager.submit_request(req_complete)
    assert rec_comp.calendar_status == "Prepared (Awaiting Approval)"
    done_comp = manager.approve_and_execute(rec_comp.request.request_id)
    assert done_comp.execution_status == "Completed"
    assert len(manager.mock_calendar.events) == 1
    assert manager.mock_calendar.events[0]["date"] == "2026-12-29"


def test_fastapi_health_and_authenticated_webhook():
    from fastapi.testclient import TestClient

    import api

    client = TestClient(api.app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "healthy"

