"""Simulated external tool integrations for offline demonstration and testing.

All mock integrations clearly label actions as simulated so the application
never falsely claims real emails were sent or real calendar events were created.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import DATA_DIR, SHEETS_COLUMNS


class MockGmailService:
    """Simulates Gmail notification delivery with optional failure injection for tests."""

    def __init__(self, fail_on_send: bool = False) -> None:
        self.fail_on_send = fail_on_send
        self.outbox: List[Dict[str, Any]] = []

    def send_notification(
        self,
        request_id: str,
        recipient: str,
        subject: str,
        body: str,
        template_type: str,
    ) -> Dict[str, Any]:
        """Simulate preparing and sending an approved email."""
        if self.fail_on_send:
            return {
                "success": False,
                "simulated": True,
                "status": "FAILED (SIMULATED)",
                "error": "Simulated Gmail SMTP/API delivery timeout.",
            }

        record = {
            "request_id": request_id,
            "recipient": recipient,
            "subject": subject,
            "body": body,
            "template_type": template_type,
            "sent_at": datetime.now(timezone.utc).isoformat(),
            "simulated": True,
        }
        self.outbox.append(record)
        return {
            "success": True,
            "simulated": True,
            "status": f"SIMULATED_SENT to {recipient}",
            "message": f"[MOCK MODE] Simulated {template_type} email prepared & logged for {recipient} (no real email dispatched).",
            "record": record,
        }


class MockGoogleSheetsService:
    """Simulates Google Sheets FlowPilot_AI_Workflow_Logs with Request_ID deduplication."""

    def __init__(self, storage_path: Optional[Path] = None, fail_on_log: bool = False) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.storage_path = storage_path or (DATA_DIR / "mock_sheets.json")
        self.csv_path = self.storage_path.with_suffix(".csv")
        self.fail_on_log = fail_on_log

    def upsert_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """Insert or update a log row keyed by Request_ID to prevent duplicates."""
        if self.fail_on_log:
            return {
                "success": False,
                "simulated": True,
                "status": "FAILED (SIMULATED)",
                "error": "Simulated Google Sheets API write error.",
            }

        normalized = {col: str(row.get(col, "")) for col in SHEETS_COLUMNS}
        rows = self.read_rows()

        updated = False
        for idx, existing in enumerate(rows):
            if existing.get("Request_ID") == normalized["Request_ID"]:
                rows[idx] = normalized
                updated = True
                break

        if not updated:
            rows.append(normalized)

        self._persist(rows)
        action = "updated" if updated else "appended"
        return {
            "success": True,
            "simulated": True,
            "action": action,
            "status": f"SIMULATED_LOGGED ({action})",
            "message": f"[MOCK MODE] Simulated Google Sheets row {action} for Request_ID={normalized['Request_ID']}.",
            "row": normalized,
        }

    def read_rows(self) -> List[Dict[str, str]]:
        """Load persisted mock spreadsheet rows."""
        if not self.storage_path.exists():
            return []
        try:
            data = json.loads(self.storage_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def _persist(self, rows: List[Dict[str, str]]) -> None:
        """Persist rows to both JSON and CSV for inspection."""
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.write_text(
            json.dumps(rows, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        with self.csv_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=SHEETS_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)


class MockGoogleCalendarService:
    """Simulates Google Calendar event preparation and approved creation."""

    def __init__(self, fail_on_create: bool = False) -> None:
        self.fail_on_create = fail_on_create
        self.events: List[Dict[str, Any]] = []

    def create_event(
        self,
        request_id: str,
        title: str,
        requested_date: Optional[str],
        requested_time: Optional[str],
        participants: List[str],
    ) -> Dict[str, Any]:
        """Simulate calendar event creation only when date and time exist."""
        if not requested_date or not requested_time:
            missing = []
            if not requested_date:
                missing.append("requested_date")
            if not requested_time:
                missing.append("requested_time")
            return {
                "success": False,
                "simulated": True,
                "needs_clarification": True,
                "status": "CLARIFICATION_REQUIRED",
                "error": f"Cannot create calendar event; missing {', '.join(missing)}.",
            }

        if self.fail_on_create:
            return {
                "success": False,
                "simulated": True,
                "needs_clarification": False,
                "status": "FAILED (SIMULATED)",
                "error": "Simulated Google Calendar API error.",
            }

        event = {
            "event_id": f"mock-cal-{request_id[:8]}",
            "request_id": request_id,
            "title": title,
            "date": requested_date,
            "time": requested_time,
            "participants": participants,
            "simulated": True,
        }
        self.events.append(event)
        return {
            "success": True,
            "simulated": True,
            "needs_clarification": False,
            "status": f"SIMULATED_EVENT_CREATED ({requested_date} {requested_time})",
            "message": f"[MOCK MODE] Simulated Google Calendar event '{title}' prepared for {requested_date} at {requested_time}.",
            "event": event,
        }
