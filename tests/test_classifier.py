"""Tests for AI classification, Pydantic JSON parsing, and safe fallback."""

from __future__ import annotations

import json
import pytest

from config import Settings
from src.ai_classifier import (
    AIClassifier,
    build_manual_review_fallback,
    parse_ai_json_response,
)
from src.request_validator import WorkflowRequestInput


def _make_request(**overrides) -> WorkflowRequestInput:
    base = {
        "name": "Demo User",
        "email": "demo@example.com",
        "department": "Customer Support",
        "category": "Technical Issue",
        "subject": "Payment failure",
        "description": "The payment gateway is down and customers cannot make payments.",
        "priority_preference": "LOW",
    }
    base.update(overrides)
    return WorkflowRequestInput(**base)


def test_mock_classifier_detects_high_priority_over_user_preference():
    settings = Settings(mock_mode=True)
    classifier = AIClassifier(settings)
    req = _make_request(priority_preference="LOW")
    result = classifier.classify(req)

    assert result.priority == "HIGH"
    assert result.workflow_route == "URGENT"
    assert result.requires_human_approval is True
    assert result.is_mock is True
    assert result.fallback_used is False


def test_mock_classifier_detects_security_incident_as_high():
    settings = Settings(mock_mode=True)
    classifier = AIClassifier(settings)
    req = _make_request(
        category="Technical Issue",
        subject="Security alert",
        description="A critical security incident has been reported on the API gateway.",
        priority_preference=None,
    )
    result = classifier.classify(req)
    assert result.priority == "HIGH"
    assert result.workflow_route == "URGENT"


def test_mock_classifier_classifies_low_enquiry_as_standard():
    settings = Settings(mock_mode=True)
    classifier = AIClassifier(settings)
    req = _make_request(
        category="General Enquiry",
        subject="Business services information",
        description="I would like information about our business services and onboarding.",
        priority_preference="LOW",
    )
    result = classifier.classify(req)
    assert result.request_category == "General Enquiry"
    assert result.priority == "LOW"
    assert result.workflow_route == "STANDARD"


def test_meeting_extraction_captures_date_time_and_missing_fields():
    settings = Settings(mock_mode=True)
    classifier = AIClassifier(settings)

    req_missing = _make_request(
        category="Meeting Request",
        subject="Technical review meeting",
        description="Please arrange a technical review meeting with the engineering leads.",
    )
    res_missing = classifier.classify(req_missing)
    assert res_missing.request_category == "Meeting Request"
    assert res_missing.meeting_details is not None
    assert res_missing.meeting_details.is_ready_for_calendar is False
    assert "requested_date" in res_missing.meeting_details.missing_fields

    req_complete = _make_request(
        category="Meeting Request",
        subject="Onboarding kickoff",
        description="Please schedule a meeting on 2026-12-28 at 14:30 UTC with ops@example.com.",
    )
    res_complete = classifier.classify(req_complete)
    assert res_complete.meeting_details is not None
    assert res_complete.meeting_details.is_ready_for_calendar is True
    assert res_complete.meeting_details.requested_date == "2026-12-28"
    assert "14:30" in (res_complete.meeting_details.requested_time or "")
    assert "ops@example.com" in res_complete.meeting_details.participants


def test_parse_ai_json_response_valid_and_invalid():
    valid_json = json.dumps(
        {
            "request_category": "Technical Issue",
            "priority": "HIGH",
            "summary": "Customer-facing system failure requiring attention.",
            "reasoning": "The request describes an issue affecting customers.",
            "workflow_route": "URGENT",
            "recommended_action": "Notify the technical support team",
            "requires_human_approval": False,
        }
    )
    parsed = parse_ai_json_response(valid_json)
    assert parsed.workflow_route == "URGENT"
    # Urgent policy always enforces requires_human_approval=True
    assert parsed.requires_human_approval is True

    with pytest.raises(json.JSONDecodeError):
        parse_ai_json_response("NOT VALID JSON")


def test_invalid_ai_response_triggers_manual_review_fallback():
    req = _make_request()
    fallback = build_manual_review_fallback(req, reason="Invalid JSON output from LLM")
    assert fallback.workflow_route == "MANUAL_REVIEW"
    assert fallback.fallback_used is True
    assert fallback.requires_human_approval is True
    assert "Invalid JSON" in (fallback.error or "")
