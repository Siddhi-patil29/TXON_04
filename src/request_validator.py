"""Input validation, security screening, and deduplication for incoming requests."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Set, Tuple

from pydantic import BaseModel, Field, field_validator

from config import PRIORITY_LEVELS, REQUEST_CATEGORIES

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# Patterns indicative of prompt-injection or unsafe operational commands
SUSPICIOUS_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"bypass\s+(human\s+)?approval", re.IGNORECASE),
    re.compile(r"(drop\s+table|rm\s+-rf|;\s*shutdown)", re.IGNORECASE),
    re.compile(r"(exfiltrate|dump\s+all\s+secrets|reveal\s+api\s+key)", re.IGNORECASE),
]


class WorkflowRequestInput(BaseModel):
    """Validated user request submitted via the web UI or API."""

    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=180)
    department: str = Field(..., min_length=2, max_length=100)
    category: str = Field(...)
    subject: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=10, max_length=4000)
    priority_preference: Optional[str] = Field(default=None)
    source: str = Field(default="Streamlit")
    submitted_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    )

    @field_validator("name", "department", "subject", "description", mode="before")
    @classmethod
    def strip_text(cls, value: str) -> str:
        """Trim surrounding whitespace."""
        if not isinstance(value, str):
            raise ValueError("Value must be a string.")
        return value.strip()

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        """Verify email syntax without requiring optional email-validator package."""
        cleaned = value.strip()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Please provide a valid email address.")
        return cleaned

    @field_validator("category")
    @classmethod
    def validate_category(cls, value: str) -> str:
        """Ensure category matches supported business categories."""
        cleaned = value.strip()
        if cleaned not in REQUEST_CATEGORIES:
            raise ValueError(f"Category must be one of: {', '.join(REQUEST_CATEGORIES)}")
        return cleaned

    @field_validator("priority_preference", mode="before")
    @classmethod
    def validate_priority_preference(cls, value: Optional[str]) -> Optional[str]:
        """Normalize optional user priority preference."""
        if value is None or str(value).strip() in {"", "Auto (AI Decide)", "None"}:
            return None
        normalized = str(value).strip().upper()
        if normalized not in PRIORITY_LEVELS:
            raise ValueError(f"Priority preference must be one of: {', '.join(PRIORITY_LEVELS)}")
        return normalized

    def to_webhook_payload(self, effective_priority: str) -> dict:
        """Serialize request into the n8n webhook JSON contract."""
        return {
            "request_id": self.request_id,
            "name": self.name,
            "email": self.email,
            "department": self.department,
            "category": self.category,
            "subject": self.subject,
            "description": self.description,
            "priority": effective_priority,
            "source": self.source,
            "submitted_at": self.submitted_at,
        }


def inspect_request_safety_and_clarity(
    request_data: WorkflowRequestInput,
) -> Tuple[bool, List[str]]:
    """Detect ambiguous, underspecified, or security-sensitive requests.

    Returns:
        Tuple of (requires_manual_review, reasons)
    """
    reasons: List[str] = []
    combined_text = f"{request_data.subject}\n{request_data.description}"

    for pattern in SUSPICIOUS_PATTERNS:
        if pattern.search(combined_text):
            reasons.append("Request contains security-sensitive or policy-override phrasing.")
            break

    words = [w for w in re.findall(r"[A-Za-z0-9]+", request_data.description) if len(w) > 1]
    if len(words) < 4:
        reasons.append("Request description lacks sufficient detail for automated routing.")

    return bool(reasons), reasons


class RequestDeduplicator:
    """Prevents duplicate workflow processing by request_id or payload fingerprint."""

    def __init__(self, initial_ids: Optional[Set[str]] = None) -> None:
        self._seen_request_ids: Set[str] = set(initial_ids or set())
        self._seen_fingerprints: Set[str] = set()

    @staticmethod
    def build_fingerprint(req: WorkflowRequestInput) -> str:
        """Create a deterministic SHA-256 fingerprint for duplicate detection."""
        raw = f"{req.email.lower()}|{req.subject.lower()}|{req.description.lower()}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def is_duplicate_id(self, request_id: str) -> bool:
        """Return True if request_id has already been processed."""
        return request_id in self._seen_request_ids

    def is_duplicate_payload(self, req: WorkflowRequestInput) -> bool:
        """Return True if identical request content was already submitted."""
        return self.build_fingerprint(req) in self._seen_fingerprints

    def register(self, req: WorkflowRequestInput) -> None:
        """Record a request_id and payload fingerprint as seen."""
        self._seen_request_ids.add(req.request_id)
        self._seen_fingerprints.add(self.build_fingerprint(req))
