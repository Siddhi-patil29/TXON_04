"""Optional FastAPI backend service for health checks, API triggers, and local webhook testing."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel

from config import load_settings
from src.request_validator import WorkflowRequestInput
from src.webhook_client import verify_webhook_secret
from src.workflow_manager import WorkflowManager

settings = load_settings()
workflow_manager = WorkflowManager(settings=settings)

app = FastAPI(
    title="FlowPilot AI Backend API",
    version="1.0.0",
    description="REST & Webhook API for FlowPilot AI – Business Workflow Automation Agent.",
)


class ApprovalActionBody(BaseModel):
    """Request body for human approval or rejection endpoints."""

    reviewer: str = "Operations Reviewer"
    notes: str = ""
    override_date: Optional[str] = None
    override_time: Optional[str] = None


@app.get("/health")
def health_check() -> Dict[str, Any]:
    """Deployment health check endpoint."""
    current = load_settings()
    return {
        "status": "healthy",
        "service": "flowpilot-ai",
        "environment": current.app_env,
        "mock_mode": current.mock_mode,
        "gemini_configured": current.has_gemini_key,
        "n8n_webhook_configured": current.has_n8n_webhook,
    }


@app.get("/api/v1/requests")
def list_requests() -> Dict[str, Any]:
    """Return workflow execution history and summary statistics."""
    return {
        "stats": workflow_manager.get_statistics(),
        "records": [r.model_dump(mode="json") for r in workflow_manager.list_records()],
    }


@app.post("/api/v1/requests", status_code=status.HTTP_201_CREATED)
def submit_request(payload: WorkflowRequestInput) -> Dict[str, Any]:
    """Submit a new business request through the AI workflow pipeline."""
    try:
        record = workflow_manager.submit_request(payload)
        return record.model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@app.post("/api/v1/requests/{request_id}/approve")
def approve_request(request_id: str, body: ApprovalActionBody) -> Dict[str, Any]:
    """Approve a pending request and execute external integrations."""
    try:
        record = workflow_manager.approve_and_execute(
            request_id=request_id,
            reviewer=body.reviewer,
            notes=body.notes,
            override_date=body.override_date,
            override_time=body.override_time,
        )
        return record.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@app.post("/api/v1/requests/{request_id}/reject")
def reject_request(request_id: str, body: ApprovalActionBody) -> Dict[str, Any]:
    """Reject a pending request and prevent external notifications."""
    try:
        record = workflow_manager.reject_request(
            request_id=request_id,
            reviewer=body.reviewer,
            notes=body.notes,
        )
        return record.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@app.post("/webhook/flowpilot-test")
def local_webhook_receiver(
    payload: Dict[str, Any],
    x_flowpilot_secret: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    """Authenticated local webhook endpoint mirroring n8n webhook contract."""
    expected_secret = load_settings().n8n_webhook_secret
    if expected_secret and not verify_webhook_secret(x_flowpilot_secret, expected_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-FlowPilot-Secret header.",
        )

    if not payload.get("request_id") or not payload.get("subject"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payload missing required request_id or subject fields.",
        )

    return {
        "accepted": True,
        "request_id": payload["request_id"],
        "priority": payload.get("priority", "MEDIUM"),
        "route": payload.get("workflow_context", {}).get("route", "STANDARD"),
        "message": "Webhook payload authenticated and accepted.",
    }
