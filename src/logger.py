"""Structured application and workflow audit logging for FlowPilot AI."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from config import LOGS_DIR


def get_logger(name: str, level: str = "INFO") -> logging.Logger:
    """Return a configured logger writing to console and logs/flowpilot.log."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(name)

    if logger.handlers:
        return logger

    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)
    logger.propagate = False

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    stream_handler = logging.StreamHandler()
    stream_handler.setLevel(numeric_level)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    file_handler = logging.FileHandler(LOGS_DIR / "flowpilot.log", encoding="utf-8")
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


class WorkflowAuditLogger:
    """Appends structured JSONL audit records for workflow step traceability."""

    def __init__(self, audit_file: Path | None = None) -> None:
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        self.audit_file = audit_file or (LOGS_DIR / "workflow_events.jsonl")

    def log_event(
        self,
        request_id: str,
        step: str,
        status: str,
        message: str,
        metadata: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        """Write a single structured audit event and return the event dict."""
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "request_id": request_id,
            "step": step,
            "status": status,
            "message": message,
            "metadata": metadata or {},
        }
        with self.audit_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event

    def read_events(self, request_id: str | None = None, limit: int = 100) -> List[Dict[str, Any]]:
        """Read recent audit events, optionally filtered by request_id."""
        if not self.audit_file.exists():
            return []

        events: List[Dict[str, Any]] = []
        with self.audit_file.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if request_id and record.get("request_id") != request_id:
                    continue
                events.append(record)

        return events[-limit:]
