"""Centralized configuration management for FlowPilot AI.

Loads environment variables from `.env` (for local development) and safely falls
back to Streamlit secrets when deployed on Streamlit Community Cloud.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"

# Load local .env if present (never overrides already-set OS env vars in prod)
load_dotenv(dotenv_path=BASE_DIR / ".env", override=False)


def _get_secret(key: str, default: str = "") -> str:
    """Read a configuration value from env vars, then Streamlit secrets if available."""
    env_val = os.getenv(key)
    if env_val is not None and env_val != "":
        return env_val

    try:
        import streamlit as st  # noqa: WPS433

        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        # Streamlit may not be initialized (e.g., FastAPI, CLI, or pytest context).
        pass

    return default


def _parse_bool(value: str, default: bool = False) -> bool:
    """Convert common string flags to boolean."""
    if not value:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str, default: int) -> int:
    """Safely parse integer environment values."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    """Immutable application settings container."""

    app_name: str = "FlowPilot AI – Business Automation Dashboard"
    tagline: str = "One Request. Intelligent Decisions. Automated Actions."
    app_env: str = "development"
    mock_mode: bool = True
    log_level: str = "INFO"

    # Google Gemini AI
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    # n8n Webhook
    n8n_webhook_url: str = ""
    n8n_webhook_secret: str = ""
    webhook_timeout_seconds: int = 15
    webhook_max_retries: int = 3

    # Optional FastAPI local/microservice config
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # Gmail integration
    gmail_recipient_urgent: str = "ops-urgent@example.com"
    gmail_recipient_standard: str = "ops-standard@example.com"
    gmail_sender_address: str = "flowpilot-noreply@example.com"
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_app_password: str = ""

    # Google Sheets integration
    sheets_spreadsheet_name: str = "FlowPilot_AI_Workflow_Logs"
    sheets_spreadsheet_id: str = ""
    google_service_account_json_path: str = ""

    # Google Calendar integration
    google_calendar_id: str = "primary"
    default_timezone: str = "UTC"

    @property
    def is_production(self) -> bool:
        """Return True when running in production environment."""
        return self.app_env.lower() == "production"

    @property
    def has_gemini_key(self) -> bool:
        """Return True when a non-placeholder Gemini API key is configured."""
        return bool(
            self.gemini_api_key
            and "your_gemini_api_key" not in self.gemini_api_key.lower()
        )

    @property
    def has_n8n_webhook(self) -> bool:
        """Return True when a non-placeholder n8n webhook URL is configured."""
        return bool(
            self.n8n_webhook_url
            and "your-n8n-instance" not in self.n8n_webhook_url.lower()
            and self.n8n_webhook_url.startswith(("http://", "https://"))
        )

    @property
    def has_valid_prod_webhook(self) -> bool:
        """Production requires HTTPS webhook URLs."""
        if not self.has_n8n_webhook:
            return False
        if self.is_production:
            return self.n8n_webhook_url.startswith("https://")
        return True


def load_settings(mock_override: Optional[bool] = None) -> Settings:
    """Build a fresh Settings instance from the current environment."""
    app_env = _get_secret("APP_ENV", "development").lower()
    env_mock = _parse_bool(_get_secret("MOCK_MODE", "true"), default=True)
    mock_mode = env_mock if mock_override is None else mock_override

    return Settings(
        app_env=app_env,
        mock_mode=mock_mode,
        log_level=_get_secret("LOG_LEVEL", "INFO").upper(),
        gemini_api_key=_get_secret("GEMINI_API_KEY", ""),
        gemini_model=_get_secret("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        n8n_webhook_url=_get_secret("N8N_WEBHOOK_URL", ""),
        n8n_webhook_secret=_get_secret("N8N_WEBHOOK_SECRET", ""),
        webhook_timeout_seconds=_parse_int(_get_secret("WEBHOOK_TIMEOUT_SECONDS", "15"), 15),
        webhook_max_retries=_parse_int(_get_secret("WEBHOOK_MAX_RETRIES", "3"), 3),
        api_host=_get_secret("API_HOST", "127.0.0.1"),
        api_port=_parse_int(_get_secret("API_PORT", "8000"), 8000),
        gmail_recipient_urgent=_get_secret("GMAIL_RECIPIENT_URGENT", "ops-urgent@example.com"),
        gmail_recipient_standard=_get_secret("GMAIL_RECIPIENT_STANDARD", "ops-standard@example.com"),
        gmail_sender_address=_get_secret("GMAIL_SENDER_ADDRESS", "flowpilot-noreply@example.com"),
        smtp_host=_get_secret("SMTP_HOST", "smtp.gmail.com"),
        smtp_port=_parse_int(_get_secret("SMTP_PORT", "587"), 587),
        smtp_username=_get_secret("SMTP_USERNAME", ""),
        smtp_app_password=_get_secret("SMTP_APP_PASSWORD", ""),
        sheets_spreadsheet_name=_get_secret(
            "GOOGLE_SHEETS_SPREADSHEET_NAME", "FlowPilot_AI_Workflow_Logs"
        ),
        sheets_spreadsheet_id=_get_secret("GOOGLE_SHEETS_SPREADSHEET_ID", ""),
        google_service_account_json_path=_get_secret("GOOGLE_SERVICE_ACCOUNT_JSON_PATH", ""),
        google_calendar_id=_get_secret("GOOGLE_CALENDAR_ID", "primary"),
        default_timezone=_get_secret("DEFAULT_TIMEZONE", "UTC"),
    )


# Valid enumerations shared across modules
REQUEST_CATEGORIES = [
    "Customer Support",
    "Technical Issue",
    "Meeting Request",
    "Business Operations",
    "General Enquiry",
]

PRIORITY_LEVELS = ["HIGH", "MEDIUM", "LOW"]

WORKFLOW_STATES = [
    "Submitted",
    "Analysing",
    "Awaiting Approval",
    "Processing",
    "Completed",
    "Failed",
    "Manual Review",
]

SHEETS_COLUMNS = [
    "Request_ID",
    "Submission_Date",
    "User_Name",
    "Email",
    "Department",
    "Request_Category",
    "Subject",
    "Description",
    "AI_Summary",
    "AI_Priority",
    "Workflow_Route",
    "Approval_Status",
    "Email_Status",
    "Execution_Status",
    "Error_Details",
]
