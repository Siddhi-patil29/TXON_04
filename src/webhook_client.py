"""Secure n8n webhook client with authentication, retries, backoff, and duplicate protection."""

from __future__ import annotations

import time
from typing import Any, Dict, Optional, Set

import requests
from pydantic import BaseModel

from config import Settings
from src.logger import get_logger
from src.request_validator import WorkflowRequestInput

logger = get_logger("flowpilot.webhook")


class WebhookDispatchResult(BaseModel):
    """Structured result returned by WebhookClient."""

    success: bool
    simulated: bool = False
    status_code: Optional[int] = None
    attempts: int = 1
    duplicate_blocked: bool = False
    response_data: Dict[str, Any] = {}
    error: Optional[str] = None


class WebhookClient:
    """Dispatches authenticated JSON payloads to n8n with exponential backoff."""

    def __init__(
        self,
        settings: Settings,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.settings = settings
        self.session = session or requests.Session()
        self._dispatched_ids: Set[str] = set()

    def dispatch(
        self,
        request_data: WorkflowRequestInput,
        effective_priority: str,
        extra_context: Optional[Dict[str, Any]] = None,
    ) -> WebhookDispatchResult:
        """Send a request payload to the configured n8n webhook endpoint."""
        if request_data.request_id in self._dispatched_ids:
            logger.warning("Duplicate webhook dispatch blocked for %s", request_data.request_id)
            return WebhookDispatchResult(
                success=False,
                duplicate_blocked=True,
                error=f"Duplicate webhook dispatch blocked for request_id={request_data.request_id}.",
            )

        payload = request_data.to_webhook_payload(effective_priority=effective_priority)
        if extra_context:
            payload["workflow_context"] = extra_context

        if self.settings.mock_mode or not self.settings.has_n8n_webhook:
            self._dispatched_ids.add(request_data.request_id)
            reason = (
                "Mock Mode active"
                if self.settings.mock_mode
                else "N8N_WEBHOOK_URL not configured"
            )
            return WebhookDispatchResult(
                success=True,
                simulated=True,
                status_code=200,
                attempts=1,
                response_data={
                    "status": "simulated",
                    "message": f"[SIMULATED] Webhook accepted by mock n8n listener ({reason}).",
                    "request_id": request_data.request_id,
                    "route": extra_context.get("route") if extra_context else "STANDARD",
                },
            )

        if not self.settings.n8n_webhook_secret:
            return WebhookDispatchResult(
                success=False,
                attempts=0,
                error="N8N_WEBHOOK_SECRET is missing; refusing unauthenticated live webhook call.",
            )

        if self.settings.is_production and not self.settings.has_valid_prod_webhook:
            return WebhookDispatchResult(
                success=False,
                attempts=0,
                error="Production mode requires an HTTPS N8N_WEBHOOK_URL.",
            )

        headers = {
            "Content-Type": "application/json",
            "X-FlowPilot-Secret": self.settings.n8n_webhook_secret,
            "X-Request-ID": request_data.request_id,
            "X-Idempotency-Key": request_data.request_id,
        }

        max_attempts = max(1, self.settings.webhook_max_retries)
        last_error = "Webhook dispatch failed."
        last_status: Optional[int] = None

        for attempt in range(1, max_attempts + 1):
            try:
                resp = self.session.post(
                    self.settings.n8n_webhook_url,
                    json=payload,
                    headers=headers,
                    timeout=self.settings.webhook_timeout_seconds,
                )
                last_status = resp.status_code

                if resp.status_code in {401, 403}:
                    return WebhookDispatchResult(
                        success=False,
                        status_code=resp.status_code,
                        attempts=attempt,
                        error=f"Webhook authentication rejected (HTTP {resp.status_code}).",
                    )

                if 400 <= resp.status_code < 500 and resp.status_code != 429:
                    return WebhookDispatchResult(
                        success=False,
                        status_code=resp.status_code,
                        attempts=attempt,
                        error=f"Webhook rejected payload (HTTP {resp.status_code}): {resp.text[:200]}",
                    )

                if resp.status_code >= 500 or resp.status_code == 429:
                    last_error = f"Webhook returned HTTP {resp.status_code}."
                else:
                    self._dispatched_ids.add(request_data.request_id)
                    try:
                        body = resp.json() if resp.text else {}
                    except ValueError:
                        body = {"raw_response": resp.text[:300]}
                    return WebhookDispatchResult(
                        success=True,
                        simulated=False,
                        status_code=resp.status_code,
                        attempts=attempt,
                        response_data=body,
                    )
            except requests.Timeout:
                last_error = (
                    f"Webhook request timed out after {self.settings.webhook_timeout_seconds}s."
                )
            except requests.ConnectionError as exc:
                last_error = f"Webhook connection error: {exc}"
            except requests.RequestException as exc:
                last_error = f"Webhook transport error: {exc}"

            if attempt < max_attempts:
                time.sleep(0.5 * (2 ** (attempt - 1)))

        return WebhookDispatchResult(
            success=False,
            status_code=last_status,
            attempts=max_attempts,
            error=last_error,
        )


def verify_webhook_secret(provided_secret: Optional[str], expected_secret: str) -> bool:
    """Constant-time style comparison for incoming webhook authentication."""
    import hmac

    if not provided_secret or not expected_secret:
        return False
    return hmac.compare_digest(provided_secret.strip(), expected_secret.strip())
