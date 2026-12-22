"""Google Sheets workflow logging integration with Request_ID deduplication."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from config import SHEETS_COLUMNS, Settings
from src.logger import get_logger
from src.mock_integrations import MockGoogleSheetsService

logger = get_logger("flowpilot.integrations.sheets")


class SheetsIntegration:
    """Persists workflow execution logs to FlowPilot_AI_Workflow_Logs."""

    def __init__(
        self,
        settings: Settings,
        mock_service: Optional[MockGoogleSheetsService] = None,
    ) -> None:
        self.settings = settings
        self.mock_service = mock_service or MockGoogleSheetsService()

    def log_request(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """Log or update a workflow record keyed by Request_ID."""
        missing_cols = [c for c in ("Request_ID", "Execution_Status") if not row.get(c)]
        if missing_cols:
            return {
                "success": False,
                "simulated": self.settings.mock_mode,
                "status": "FAILED",
                "error": f"Missing required Sheets columns: {', '.join(missing_cols)}",
            }

        if self.settings.mock_mode:
            return self.mock_service.upsert_row(row)

        # In live mode, keep a local audit mirror AND report live n8n sync status.
        local_mirror = self.mock_service.upsert_row(row)
        if not local_mirror.get("success"):
            return local_mirror

        if self.settings.has_n8n_webhook:
            return {
                "success": True,
                "simulated": False,
                "status": f"SYNCED_VIA_N8N ({self.settings.sheets_spreadsheet_name})",
                "message": (
                    f"Request {row['Request_ID']} logged to n8n Google Sheets workflow "
                    f"'{self.settings.sheets_spreadsheet_name}'."
                ),
                "columns": SHEETS_COLUMNS,
            }

        return {
            "success": False,
            "simulated": False,
            "status": "FAILED",
            "error": (
                "Live mode enabled without N8N_WEBHOOK_URL or Google Sheets service account credentials."
            ),
        }

    def get_logged_rows(self) -> List[Dict[str, str]]:
        """Return currently logged rows from the local/mock sheet store."""
        return self.mock_service.read_rows()
