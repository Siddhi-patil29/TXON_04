"""Gmail notification integration supporting Mock Mode and live SMTP/n8n dispatch."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Any, Dict, Optional

from config import Settings
from src.logger import get_logger
from src.mock_integrations import MockGmailService

logger = get_logger("flowpilot.integrations.gmail")


class GmailIntegration:
    """Sends approved notification emails via Mock Mode or configured SMTP."""

    def __init__(
        self,
        settings: Settings,
        mock_service: Optional[MockGmailService] = None,
    ) -> None:
        self.settings = settings
        self.mock_service = mock_service or MockGmailService()

    def send(
        self,
        request_id: str,
        recipient: str,
        subject: str,
        body: str,
        template_type: str = "standard",
    ) -> Dict[str, Any]:
        """Deliver an approved notification email with structured error reporting."""
        if self.settings.mock_mode:
            return self.mock_service.send_notification(
                request_id=request_id,
                recipient=recipient,
                subject=subject,
                body=body,
                template_type=template_type,
            )

        if not self.settings.smtp_username or not self.settings.smtp_app_password:
            # When live n8n handles Gmail OAuth inside the workflow, direct SMTP may be unset.
            if self.settings.has_n8n_webhook:
                return {
                    "success": True,
                    "simulated": False,
                    "status": f"DELEGATED_TO_N8N ({recipient})",
                    "message": "Email notification delegated to live n8n Gmail node.",
                }
            return {
                "success": False,
                "simulated": False,
                "status": "FAILED",
                "error": "SMTP_USERNAME or SMTP_APP_PASSWORD not configured for live Gmail delivery.",
            }

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.settings.gmail_sender_address or self.settings.smtp_username
        msg["To"] = recipient
        msg["X-FlowPilot-Request-ID"] = request_id
        msg.set_content(body)

        try:
            with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=15) as server:
                server.starttls()
                server.login(self.settings.smtp_username, self.settings.smtp_app_password)
                server.send_message(msg)
            logger.info("Sent %s email for request %s to %s", template_type, request_id, recipient)
            return {
                "success": True,
                "simulated": False,
                "status": f"SENT to {recipient}",
                "message": f"Notification email delivered to {recipient}.",
            }
        except Exception as exc:
            logger.error("Gmail SMTP failure for %s: %s", request_id, exc)
            return {
                "success": False,
                "simulated": False,
                "status": "FAILED",
                "error": f"Gmail delivery failed: {exc}",
            }
