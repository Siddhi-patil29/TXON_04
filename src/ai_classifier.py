"""AI decision-making engine powered by Google Gemini with Pydantic validation and mock mode."""

from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from config import Settings
from src.logger import get_logger
from src.request_validator import WorkflowRequestInput

logger = get_logger("flowpilot.ai_classifier")

SYSTEM_PROMPT = """You are FlowPilot AI, an intelligent business workflow decision-making assistant.
Your responsibility is to analyse incoming business requests, classify their intent, determine urgency, and select the appropriate automation workflow.
Analyse the request based on its actual content rather than blindly trusting the user's stated priority.
Classify requests into:
Customer Support
Technical Issue
Meeting Request
Business Operations
General Enquiry
Determine urgency:
HIGH
MEDIUM
LOW
HIGH priority includes:
Critical business interruptions.
Urgent customer-impacting failures.
Security incidents requiring immediate attention.
Time-sensitive operational problems.
MEDIUM priority includes:
Requests requiring attention within a reasonable business timeframe.
Important follow-ups.
Non-critical technical issues.
LOW priority includes:
General enquiries.
Routine information requests.
Non-urgent administrative tasks.
Return valid structured JSON only.
Do not invent information.
Do not execute external actions.
Do not send emails or create calendar events yourself.
Your role is to analyse, classify and recommend the appropriate workflow."""

CLASSIFICATION_SCHEMA_HINT = """
Return ONLY a JSON object with this exact structure:
{
  "request_category": "Customer Support | Technical Issue | Meeting Request | Business Operations | General Enquiry",
  "priority": "HIGH | MEDIUM | LOW",
  "summary": "Concise 1-2 sentence operational summary.",
  "reasoning": "Brief explanation of why this category and priority were chosen.",
  "workflow_route": "URGENT | STANDARD | MANUAL_REVIEW",
  "recommended_action": "Recommended next operational step.",
  "requires_human_approval": true,
  "meeting_details": {
    "title": "Optional meeting title or null",
    "requested_date": "YYYY-MM-DD if explicitly provided else null",
    "requested_time": "HH:MM or time expression if explicitly provided else null",
    "participants": ["email1@example.com"]
  }
}
"""


class MeetingDetails(BaseModel):
    """Structured meeting fields extracted without inventing missing data."""

    title: Optional[str] = None
    requested_date: Optional[str] = None
    requested_time: Optional[str] = None
    participants: List[str] = Field(default_factory=list)

    @property
    def missing_fields(self) -> List[str]:
        """List required scheduling fields that were not provided."""
        missing: List[str] = []
        if not self.requested_date:
            missing.append("requested_date")
        if not self.requested_time:
            missing.append("requested_time")
        return missing

    @property
    def is_ready_for_calendar(self) -> bool:
        """Return True only when both date and time are explicitly present."""
        return bool(self.requested_date and self.requested_time)


class AIClassificationResult(BaseModel):
    """Validated structured output from the AI classification engine."""

    request_category: Literal[
        "Customer Support",
        "Technical Issue",
        "Meeting Request",
        "Business Operations",
        "General Enquiry",
    ]
    priority: Literal["HIGH", "MEDIUM", "LOW"]
    summary: str = Field(..., min_length=5, max_length=600)
    reasoning: str = Field(..., min_length=5, max_length=800)
    workflow_route: Literal["URGENT", "STANDARD", "MANUAL_REVIEW"]
    recommended_action: str = Field(..., min_length=3, max_length=300)
    requires_human_approval: bool = True
    meeting_details: Optional[MeetingDetails] = None
    is_mock: bool = False
    fallback_used: bool = False
    error: Optional[str] = None


def extract_meeting_details(request_data: WorkflowRequestInput) -> MeetingDetails:
    """Deterministically extract explicit meeting fields from request text."""
    text = f"{request_data.subject}\n{request_data.description}"

    date_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if not date_match:
        date_match = re.search(r"\b(\d{1,2}/\d{1,2}/\d{4})\b", text)

    time_match = re.search(r"\b(\d{1,2}:\d{2}(?:\s*(?:AM|PM|UTC|IST|EST|PST))?)\b", text, re.I)

    title_match = re.search(r"(?:titled|subject|topic)\s*[:\-]?\s*['\"]?([A-Za-z0-9 &\-]{4,60})", text, re.I)
    title = title_match.group(1).strip() if title_match else request_data.subject

    participants = sorted(
        {
            addr.lower()
            for addr in re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
            if addr.lower() != request_data.email.lower()
        }
    )

    return MeetingDetails(
        title=title,
        requested_date=date_match.group(1) if date_match else None,
        requested_time=time_match.group(1).strip() if time_match else None,
        participants=participants,
    )


def parse_ai_json_response(
    raw_text: str,
    request_data: Optional[WorkflowRequestInput] = None,
) -> AIClassificationResult:
    """Parse raw model text as JSON and validate against AIClassificationResult."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

    payload: Dict[str, Any] = json.loads(cleaned)
    result = AIClassificationResult.model_validate(payload)

    # Enforce human approval policy for consequential routes
    if result.priority == "HIGH" or result.workflow_route == "URGENT":
        result.workflow_route = "URGENT"
        result.requires_human_approval = True

    if result.request_category == "Meeting Request" and result.meeting_details is None and request_data:
        result.meeting_details = extract_meeting_details(request_data)

    return result


def build_manual_review_fallback(
    request_data: WorkflowRequestInput,
    reason: str,
    is_mock: bool = False,
) -> AIClassificationResult:
    """Return a safe MANUAL_REVIEW classification when AI parsing or API fails."""
    return AIClassificationResult(
        request_category=request_data.category,  # type: ignore[arg-type]
        priority="MEDIUM",
        summary=f"Manual review required for '{request_data.subject}'.",
        reasoning=f"Fallback triggered: {reason}",
        workflow_route="MANUAL_REVIEW",
        recommended_action="Assign to operations reviewer for manual triage before external execution.",
        requires_human_approval=True,
        meeting_details=(
            extract_meeting_details(request_data)
            if request_data.category == "Meeting Request"
            else None
        ),
        is_mock=is_mock,
        fallback_used=True,
        error=reason,
    )


class AIClassifier:
    """Classifies business workflow requests via Google Gemini API or Mock Mode."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def classify(self, request_data: WorkflowRequestInput) -> AIClassificationResult:
        """Classify a validated request, using Mock Mode or live Gemini API."""
        if self.settings.mock_mode or not self.settings.has_gemini_key:
            mode_reason = "mock_mode enabled" if self.settings.mock_mode else "missing GEMINI_API_KEY"
            logger.info(
                "Running deterministic mock AI classification for %s (%s)",
                request_data.request_id,
                mode_reason,
            )
            return self._mock_classify(request_data)

        return self._live_classify_with_retries(request_data)

    def _build_user_prompt(self, request_data: WorkflowRequestInput) -> str:
        """Construct structured user prompt for Gemini."""
        return (
            f"{CLASSIFICATION_SCHEMA_HINT}\n"
            "Analyse the following incoming business request:\n"
            f"- Request ID: {request_data.request_id}\n"
            f"- Requester: {request_data.name} ({request_data.email})\n"
            f"- Department: {request_data.department}\n"
            f"- User-selected Category: {request_data.category}\n"
            f"- User-stated Priority Preference: {request_data.priority_preference or 'Not specified'}\n"
            f"- Subject: {request_data.subject}\n"
            f"- Description: {request_data.description}\n"
        )

    def _live_classify_with_retries(self, request_data: WorkflowRequestInput) -> AIClassificationResult:
        """Call Google Gemini API with exponential backoff and safe fallback."""
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.settings.gemini_api_key)
        prompt = self._build_user_prompt(request_data)
        max_attempts = max(1, self.settings.webhook_max_retries)
        last_error = "Unknown AI classification error"

        for attempt in range(1, max_attempts + 1):
            try:
                response = client.models.generate_content(
                    model=self.settings.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        temperature=0.1,
                    ),
                )
                raw_text = (response.text or "").strip()
                if not raw_text:
                    raise ValueError("Gemini returned an empty response.")
                return parse_ai_json_response(raw_text, request_data=request_data)
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                last_error = f"Invalid AI JSON response: {exc}"
                logger.warning(
                    "Attempt %d/%d invalid AI output for %s: %s",
                    attempt,
                    max_attempts,
                    request_data.request_id,
                    exc,
                )
            except Exception as exc:
                last_error = f"Gemini API error: {exc}"
                logger.warning(
                    "Attempt %d/%d Gemini API failure for %s: %s",
                    attempt,
                    max_attempts,
                    request_data.request_id,
                    exc,
                )

            if attempt < max_attempts:
                time.sleep(0.5 * (2 ** (attempt - 1)))

        return build_manual_review_fallback(request_data, reason=last_error, is_mock=False)

    def _mock_classify(self, request_data: WorkflowRequestInput) -> AIClassificationResult:
        """Content-aware deterministic classifier for offline demos and testing."""
        text = f"{request_data.subject} {request_data.description}".lower()

        urgent_signals = [
            "payment failure",
            "payment gateway",
            "cannot make payments",
            "down",
            "outage",
            "security incident",
            "breach",
            "unauthorized",
            "critical",
            "production failure",
            "data loss",
            "urgent",
            "immediately",
        ]
        support_signals = ["customer", "payment", "refund", "billing", "account", "support"]
        tech_signals = ["gateway", "api", "server", "security", "bug", "error", "outage", "system"]
        meeting_signals = ["meeting", "schedule", "calendar", "call", "review session", "arrange"]
        low_signals = [
            "information",
            "enquiry",
            "inquiry",
            "weekly",
            "administrative",
            "routine",
            "brochure",
            "sla",
        ]

        # Detect category from actual content
        if any(k in text for k in meeting_signals) or request_data.category == "Meeting Request":
            category = "Meeting Request"
        elif any(k in text for k in support_signals) and not any(
            k in text for k in ["security incident", "unauthorized api"]
        ):
            category = "Customer Support"
        elif any(k in text for k in tech_signals):
            category = "Technical Issue"
        elif any(k in text for k in ["weekly", "administrative", "operations", "vendor", "report"]):
            category = "Business Operations"
        elif any(k in text for k in ["information", "enquiry", "services"]):
            category = "General Enquiry"
        else:
            category = request_data.category

        # Determine urgency from actual content (never blindly trusting user stated priority)
        matched_urgent = [sig for sig in urgent_signals if sig in text]
        if matched_urgent:
            priority: Literal["HIGH", "MEDIUM", "LOW"] = "HIGH"
            route: Literal["URGENT", "STANDARD", "MANUAL_REVIEW"] = "URGENT"
            reasoning = (
                f"Content indicates critical operational or customer-impacting urgency "
                f"(detected signals: {', '.join(matched_urgent[:3])})."
            )
            action = (
                f"Prepare urgent escalation email for {category} and request human approval "
                "before dispatching external notifications."
            )
        elif category == "Meeting Request" or (
            not any(k in text for k in low_signals)
            and any(k in text for k in ["follow-up", "review", "update", "issue", "request"])
        ):
            priority = "MEDIUM"
            route = "STANDARD"
            reasoning = "Request requires timely business follow-up without critical production impact."
            action = (
                "Prepare standard workflow notification and extract scheduling details for approval."
                if category == "Meeting Request"
                else "Prepare standard workflow notification and log request in Google Sheets."
            )
        else:
            priority = "LOW"
            route = "STANDARD"
            reasoning = "Routine administrative or informational enquiry with no urgent business risk."
            action = "Log request in Google Sheets and prepare standard response notification."

        meeting_details = (
            extract_meeting_details(request_data) if category == "Meeting Request" else None
        )
        summary = f"[{category}] {request_data.subject}: {request_data.description[:140].rstrip('.')}."

        return AIClassificationResult(
            request_category=category,  # type: ignore[arg-type]
            priority=priority,
            summary=summary,
            reasoning=reasoning,
            workflow_route=route,
            recommended_action=action,
            requires_human_approval=True,
            meeting_details=meeting_details,
            is_mock=True,
            fallback_used=False,
        )
