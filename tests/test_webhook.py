"""Tests for n8n webhook authentication, retries, timeouts, and duplicate prevention."""

from __future__ import annotations

from unittest.mock import MagicMock

import requests

from config import Settings
from src.request_validator import WorkflowRequestInput
from src.webhook_client import WebhookClient, verify_webhook_secret


def _make_request(request_id: str = "11111111-1111-4111-8111-111111111111") -> WorkflowRequestInput:
    return WorkflowRequestInput(
        request_id=request_id,
        name="Demo User",
        email="demo@example.com",
        department="Customer Support",
        category="Technical Issue",
        subject="Payment failure",
        description="Customers are unable to complete payments.",
        priority_preference="HIGH",
    )


def test_verify_webhook_secret():
    assert verify_webhook_secret("super-secret", "super-secret") is True
    assert verify_webhook_secret("wrong-secret", "super-secret") is False
    assert verify_webhook_secret(None, "super-secret") is False
    assert verify_webhook_secret("super-secret", "") is False


def test_webhook_rejects_401_without_retrying():
    session = MagicMock(spec=requests.Session)
    resp = MagicMock()
    resp.status_code = 401
    resp.text = "Unauthorized"
    session.post.return_value = resp

    settings = Settings(
        mock_mode=False,
        n8n_webhook_url="https://n8n.example.com/webhook/flowpilot",
        n8n_webhook_secret="test-secret",
        webhook_max_retries=3,
    )
    client = WebhookClient(settings, session=session)
    res = client.dispatch(_make_request(), effective_priority="HIGH")

    assert res.success is False
    assert res.status_code == 401
    assert res.attempts == 1
    assert "authentication rejected" in (res.error or "").lower()


def test_webhook_retries_on_503_then_succeeds():
    session = MagicMock(spec=requests.Session)
    fail_resp = MagicMock(status_code=503, text="Service Unavailable")
    ok_resp = MagicMock(status_code=200, text='{"status":"ok"}')
    ok_resp.json.return_value = {"status": "ok"}
    session.post.side_effect = [fail_resp, ok_resp]

    settings = Settings(
        mock_mode=False,
        n8n_webhook_url="https://n8n.example.com/webhook/flowpilot",
        n8n_webhook_secret="test-secret",
        webhook_max_retries=3,
    )
    client = WebhookClient(settings, session=session)
    res = client.dispatch(_make_request(), effective_priority="HIGH")

    assert res.success is True
    assert res.attempts == 2
    assert res.response_data == {"status": "ok"}


def test_webhook_handles_timeout_and_duplicate_dispatch():
    session = MagicMock(spec=requests.Session)
    session.post.side_effect = requests.Timeout("timed out")

    settings = Settings(
        mock_mode=False,
        n8n_webhook_url="https://n8n.example.com/webhook/flowpilot",
        n8n_webhook_secret="test-secret",
        webhook_timeout_seconds=5,
        webhook_max_retries=2,
    )
    client = WebhookClient(settings, session=session)
    res = client.dispatch(_make_request("22222222-2222-4222-8222-222222222222"), "HIGH")
    assert res.success is False
    assert "timed out" in (res.error or "").lower()

    # In mock mode, duplicate request_id dispatch is blocked on second call
    mock_client = WebhookClient(Settings(mock_mode=True))
    req = _make_request("33333333-3333-4333-8333-333333333333")
    first = mock_client.dispatch(req, "MEDIUM")
    second = mock_client.dispatch(req, "MEDIUM")
    assert first.success is True
    assert second.success is False
    assert second.duplicate_blocked is True
