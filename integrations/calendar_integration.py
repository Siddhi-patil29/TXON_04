"""Google Calendar integration for approved Meeting Request workflows."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from config import Settings
from src.logger import get_logger
from src.mock_integrations import MockGoogleCalendarService

logger = get_logger("flowpilot.integrations.calendar")


class CalendarIntegration:
    """Prepares and creates calendar events only after human approval and validation."""

    def __init__(
        self,
        settings: Settings,
        mock_service: Optional[MockGoogleCalendarService] = None,
    ) -> None:
        self.settings = settings
        self.mock_service = mock_service or MockGoogleCalendarService()

    def create_event(
        self,
        request_id: str,
        title: str,
        requested_date: Optional[str],
        requested_time: Optional[str],
        participants: List[str],
    ) -> Dict[str, Any]:
        """Create a Google Calendar event if date and time are provided."""
        if not requested_date or not requested_time:
            missing = []
            if not requested_date:
                missing.append("requested_date")
            if not requested_time:
                missing.append("requested_time")
            return {
                "success": False,
                "simulated": self.settings.mock_mode,
                "needs_clarification": True,
                "status": "CLARIFICATION_REQUIRED",
                "error": f"Clarification required before scheduling; missing {', '.join(missing)}.",
            }

        if self.settings.mock_mode:
            return self.mock_service.create_event(
                request_id=request_id,
                title=title,
                requested_date=requested_date,
                requested_time=requested_time,
                participants=participants,
            )

        if self.settings.has_n8n_webhook:
            logger.info("Calendar event %s delegated to live n8n workflow.", request_id)
            return {
                "success": True,
                "simulated": False,
                "needs_clarification": False,
                "status": f"DELEGATED_TO_N8N ({requested_date} {requested_time})",
                "message": (
                    f"Calendar event '{title}' ({requested_date} {requested_time}) "
                    "submitted to n8n Google Calendar node."
                ),
            }

        return {
            "success": False,
            "simulated": False,
            "needs_clarification": False,
            "status": "FAILED",
            "error": "Live Google Calendar integration requires configured n8n workflow.",
        }
