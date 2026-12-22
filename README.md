# FlowPilot AI – Intelligent Business Workflow Automation Agent

> **"One Request. Intelligent Decisions. Automated Actions."**

**Live Dashboard:** https://txon04-afqyebphpg7ym9h7d3pard.streamlit.app/

FlowPilot AI is an end-to-end, multi-step AI-powered business workflow automation system built for **TXON Internship Week 04**. It combines a **Streamlit** business dashboard, **Google Gemini** structured JSON classification, **n8n** conditional workflow orchestration, **human-in-the-loop approval controls**, and external integrations across **Gmail**, **Google Sheets**, and **Google Calendar**.

---

## 1. Problem Statement

Business operations teams receive high volumes of incoming requests—ranging from urgent production payment outages and security incidents to routine meeting scheduling and informational enquiries. Manual triage introduces delays, inconsistent prioritization, missed audit logs, and risk of unreviewed external communications.

## 2. Project Objectives

- Provide a clean, executive-ready web interface for submitting operational requests.
- Analyze incoming requests using **Google Gemini** based on actual message content rather than blindly trusting user-selected priority.
- Route requests conditionally into **Urgent**, **Standard**, or **Manual Review** workflows via **n8n**.
- Enforce **human-in-the-loop approval** before dispatching external emails or creating calendar events—even for urgent requests.
- Persist an auditable, deduplicated execution trail in **Google Sheets** (`FlowPilot_AI_Workflow_Logs`) and structured logs.
- Support a complete **Mock Demonstration Mode** so every workflow branch can be tested and demonstrated safely without live external credentials.

---

## 3. Key Features

- **Streamlit Business Automation Dashboard** (`app.py`): Navy/blue executive UI with Welcome Banner, Request Submission Form, Live Statistics, Execution History table, Result & Approval panel, Demo Preset Loader, Sheets/Audit viewer, and System Health screen.
- **AI Decision-Making Engine** (`src/ai_classifier.py`): Structured JSON classification using Google Gemini + Pydantic schema validation, exponential backoff retries, and automatic safe fallback to `MANUAL_REVIEW`.
- **Conditional 3-Route Decision Engine** (`src/decision_router.py`):
  - **Route A – URGENT**: High-impact incidents (`HIGH`) with immediate escalation drafting and mandatory human approval.
  - **Route B – STANDARD**: Business follow-ups and routine tasks (`MEDIUM` / `LOW`).
  - **Route C – MANUAL REVIEW**: Invalid AI JSON, missing/ambiguous input, security-sensitive phrasing, or external integration failures.
- **Human Approval Controls** (`src/approval_manager.py`): Distinct states (`Submitted`, `Analysing`, `Awaiting Approval`, `Processing`, `Completed`, `Failed`, `Manual Review`).
- **Secure Webhook Communication** (`src/webhook_client.py`): Authenticated via `X-FlowPilot-Secret`, idempotency keys, timeout handling, retry with exponential backoff, and duplicate request prevention.
- **External Integrations**:
  - **Gmail** (`integrations/gmail_integration.py`): Urgent & standard templates, configurable recipients, delivery error isolation.
  - **Google Sheets** (`integrations/sheets_integration.py`): 15-column `FlowPilot_AI_Workflow_Logs` ledger keyed by `Request_ID` to prevent duplicates on retry.
  - **Google Calendar** (`integrations/calendar_integration.py`): Extracts date, time, title, and participants for `Meeting Request` items; requests clarification if date/time are missing instead of inventing details.
- **Optional FastAPI Backend** (`api.py`): Provides `/health`, `/api/v1/requests`, approval endpoints, and a local authenticated webhook test receiver (`/webhook/flowpilot-test`).

---

## 4. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend Dashboard** | Python, Streamlit, Pandas |
| **Optional REST / Webhook API** | FastAPI, Uvicorn |
| **AI & Validation** | Google Gemini API (`google-genai`), Pydantic v2 |
| **Workflow Automation** | n8n, Webhooks, Conditional IF / Switch Nodes |
| **External Integrations** | Gmail, Google Sheets, Google Calendar |
| **Reliability & Config** | `requests`, `python-dotenv`, `logging`, `uuid` |
| **Testing** | `pytest`, `httpx` |

---

## 5. System Architecture

```mermaid
flowchart TD
    UI["Streamlit Dashboard (app.py)"] -->|1. Validate & Deduplicate| VAL["Request Validator & Deduplicator"]
    VAL -->|2. Classify Content| AI["AI Classifier (Gemini / Mock)"]
    AI -->|3. Pydantic Validation| ROUTE{"Decision Router"}
    ROUTE -->|HIGH| URG["Route A: Urgent Workflow"]
    ROUTE -->|MEDIUM / LOW| STD["Route B: Standard Workflow"]
    ROUTE -->|Fallback / Suspicious / Error| MAN["Route C: Manual Review"]

    URG -->|4. Authenticated POST| WH["n8n Webhook (X-FlowPilot-Secret)"]
    STD -->|4. Authenticated POST| WH
    MAN -->|Log Review Reason| SHEETS["Google Sheets (FlowPilot_AI_Workflow_Logs)"]

    URG --> GATE["Human Approval Gate (Awaiting Approval)"]
    STD --> GATE
    GATE -->|Approved| GMAIL["Gmail Notification"]
    GATE -->|Approved + Meeting Request| CAL["Google Calendar Event"]
    GATE -->|Rejected| MAN
    GMAIL --> SHEETS
    CAL --> SHEETS
```

---

## 6. AI Classification Process

1. Incoming request text is validated by `WorkflowRequestInput` (Pydantic) and screened by `inspect_request_safety_and_clarity`.
2. `AIClassifier` sends the structured system prompt and request context to Google Gemini (`gemini-3.5-flash-lite` by default) requesting `application/json`.
3. `parse_ai_json_response` validates the JSON against `AIClassificationResult`:
   - `request_category`: `Customer Support` | `Technical Issue` | `Meeting Request` | `Business Operations` | `General Enquiry`
   - `priority`: `HIGH` | `MEDIUM` | `LOW`
   - `summary`, `reasoning`, `workflow_route`, `recommended_action`, `requires_human_approval`
4. If Gemini fails or returns malformed JSON after retries, `build_manual_review_fallback` routes the request safely to `MANUAL_REVIEW`.

---

## 7. Conditional Routing & Human Approval

| Route | Trigger Condition | Automated Behavior | Human Control |
| :--- | :--- | :--- | :--- |
| **Route A – URGENT** | `priority == "HIGH"` (critical outage, customer payment failure, security incident) | Flags as urgent, drafts escalation email, logs to Sheets | **Mandatory approval** before sending email |
| **Route B – STANDARD** | `priority in ("MEDIUM", "LOW")` | Summarizes request, drafts standard email, extracts meeting details if applicable, logs to Sheets | **Approval required** before sending email / creating calendar event |
| **Route C – MANUAL REVIEW** | Invalid AI JSON, missing details, prompt-injection/unsafe phrasing, or webhook/tool failure | Halts external actions, logs review reason to Sheets | Operator reviews and resolves manually |

---

## 8. External Tool Integrations

### Gmail Integration
- Uses separate templates for urgent (`URGENT BUSINESS REQUEST – Immediate Attention Required`) and standard (`New Business Request – Workflow Notification`) notifications.
- Includes `Request_ID`, category, priority, subject, and AI summary.
- Recipient addresses are configured via environment variables (`GMAIL_RECIPIENT_URGENT`, `GMAIL_RECIPIENT_STANDARD`).
- If Gmail fails while Google Sheets succeeds, the Sheets row is preserved with the failure details and `Execution_Status` is marked `Failed`.

### Google Sheets Integration (`FlowPilot_AI_Workflow_Logs`)
Tracks every submission across 15 standardized columns, upserting by `Request_ID` to prevent duplicates on retry:
`Request_ID`, `Submission_Date`, `User_Name`, `Email`, `Department`, `Request_Category`, `Subject`, `Description`, `AI_Summary`, `AI_Priority`, `Workflow_Route`, `Approval_Status`, `Email_Status`, `Execution_Status`, `Error_Details`.

### Google Calendar Integration (Meeting Requests)
- Extracts `title`, `requested_date`, `requested_time`, and `participants`.
- If date or time is missing, **FlowPilot AI does not invent scheduling details**—it flags `Clarification Required` and lets the reviewer supply confirmed details before creating the event.

---

## 9. n8n Workflow & Webhook Communication

- **Importable Workflow**: `n8n/workflow.json`
- **Setup Guide**: `n8n/setup_guide.md`
- **Nodes Included**: `Webhook Trigger` → `Input Validation` → `Is Input Valid?` → `AI Classification (Gemini HTTP)` → `JSON Parsing & Fallback` → `Route Switch` → `Urgent / Standard / Manual Review Branches` → `Human Approval Gate (Send & Wait)` → `Gmail Integration` / `Is Meeting Request?` → `Google Calendar Integration` → `Google Sheets Integration` → `Webhook Response` + `Error Trigger`.
- **Security**: Streamlit sends `X-FlowPilot-Secret` and `X-Request-ID` headers; `WebhookClient` uses exponential backoff on `5xx`/`429`/timeouts and immediately stops on `401`/`403`.

---

## 10. Project Folder Structure

```text
flowpilot-ai-workflow-agent/
├── app.py                          # Streamlit Business Automation Dashboard
├── api.py                          # Optional FastAPI REST & Webhook service
├── config.py                       # Centralized env & Streamlit secrets configuration
├── requirements.txt                # Pinned compatible Python dependencies
├── .env.example                    # Environment variable template (no secrets)
├── .gitignore
├── README.md
├── .streamlit/
│   └── config.toml                 # Navy/blue business theme configuration
├── src/
│   ├── __init__.py
│   ├── ai_classifier.py            # Gemini API + Mock Mode + Pydantic validation
│   ├── approval_manager.py         # Human-in-the-loop proposal & approval state
│   ├── decision_router.py          # Urgent / Standard / Manual Review router
│   ├── logger.py                   # Console, file, and JSONL workflow audit logger
│   ├── mock_integrations.py        # Simulated Gmail, Sheets, and Calendar backends
│   ├── request_validator.py        # Pydantic request schema, safety check, deduplication
│   ├── webhook_client.py           # Authenticated n8n client with retries & backoff
│   └── workflow_manager.py         # End-to-end stateful workflow orchestrator
├── integrations/
│   ├── __init__.py
│   ├── calendar_integration.py     # Google Calendar integration
│   ├── gmail_integration.py        # Gmail notification integration
│   └── sheets_integration.py       # Google Sheets logging integration
├── n8n/
│   ├── workflow.json               # Importable n8n workflow blueprint
│   └── setup_guide.md              # Step-by-step import & manual n8n setup guide
├── data/
│   └── sample_requests.json        # Sample test payloads across all routes
├── logs/                           # Runtime logs (gitignored)
└── tests/
    ├── test_classifier.py
    ├── test_routing.py
    ├── test_webhook.py
    └── test_workflow.py
```

---

## 11. Installation & Running Locally (Windows PowerShell)

### 1. Clone / Open the Project Directory
```powershell
cd C:\Users\Lenovo\.gemini\antigravity\scratch\flowpilot-ai-workflow-agent
```

### 2. Create and Activate Virtual Environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Configure Environment Variables
```powershell
Copy-Item .env.example .env
```
- To run in **Mock Demonstration Mode** (no API keys required), keep `MOCK_MODE=true`.
- To run in **Live Mode**, set `MOCK_MODE=false` and configure `GEMINI_API_KEY`, `N8N_WEBHOOK_URL`, `N8N_WEBHOOK_SECRET`, and integration settings in `.env`.

### 5. Run the Streamlit Dashboard
```powershell
.\.venv\Scripts\streamlit.exe run app.py
```
Open `http://localhost:8501` in your browser.

### 6. (Optional) Run the FastAPI Backend & Health Service
```powershell
.\.venv\Scripts\uvicorn.exe api:app --host 127.0.0.1 --port 8000 --reload
```
Health check URL: `http://127.0.0.1:8000/health`

---

## 12. Sample Requests & Expected Outputs

| Sample Input | Expected Priority | Expected Route | Expected Behavior |
| :--- | :--- | :--- | :--- |
| *"The payment gateway is down and customers cannot make payments."* | `HIGH` | `URGENT` | Urgent escalation email drafted; **Awaiting Approval**; logged to Sheets. |
| *"Please arrange a technical review meeting."* | `MEDIUM` | `STANDARD` | Standard draft prepared; Calendar notes **Clarification Required** (missing date/time). |
| *"Please schedule a meeting titled Enterprise Onboarding Kickoff on 2026-12-28 at 14:30 UTC..."* | `MEDIUM` | `STANDARD` | Standard draft + Calendar proposal ready; creates event after approval. |
| *"I would like information about our business services."* | `LOW` | `STANDARD` | Standard workflow notification drafted and logged. |
| *"A critical security incident has been reported."* | `HIGH` | `URGENT` | Security incident flagged `HIGH`, urgent draft queued for human approval. |
| *"Please update the weekly administrative report."* | `LOW` | `STANDARD` | Standard low-priority task logged and queued for approval. |

---

## 13. Automated Testing Results

Executed using `pytest` after final implementation:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

**Observed Output:**
- `tests/test_classifier.py` — 6 passed (content-based priority override, security detection, low enquiry classification, meeting extraction, JSON parsing, invalid AI fallback)
- `tests/test_routing.py` — 4 passed (urgent approval gate, standard routing, suspicious/fallback manual review, missing calendar schedule clarification)
- `tests/test_webhook.py` — 4 passed (secret verification, 401 non-retry rejection, 503 exponential backoff retry, timeout & duplicate dispatch block)
- `tests/test_workflow.py` — 8 passed (urgent end-to-end approval, Gmail failure preserving Sheets log, duplicate prevention, rejection blocking emails, invalid AI fallback, all sample requests, calendar clarification vs creation, FastAPI `/health`)
- **Total: `22 passed in 5.33s`**

---

## 14. Deployment Guide (Streamlit Community Cloud & n8n Cloud)

### Frontend: Streamlit Community Cloud
- **Live Deployed App:** https://txon04-afqyebphpg7ym9h7d3pard.streamlit.app/
1. Push this repository to GitHub (`.env` and `logs/` are excluded by `.gitignore`).
2. Sign in to [Streamlit Community Cloud](https://share.streamlit.io/) and create a new app pointing to `app.py`.
3. Under **App Settings → Secrets**, add production secrets in TOML format:
   ```toml
   APP_ENV = "production"
   MOCK_MODE = "false"
   GEMINI_API_KEY = "your_production_gemini_key"
   N8N_WEBHOOK_URL = "https://your-workspace.app.n8n.cloud/webhook/flowpilot-request"
   N8N_WEBHOOK_SECRET = "your_production_webhook_secret"
   GMAIL_RECIPIENT_URGENT = "ops-urgent@yourdomain.com"
   GMAIL_RECIPIENT_STANDARD = "ops-standard@yourdomain.com"
   GOOGLE_SHEETS_SPREADSHEET_NAME = "FlowPilot_AI_Workflow_Logs"
   ```
4. Note: `WebhookClient` enforces **HTTPS** for `N8N_WEBHOOK_URL` whenever `APP_ENV=production`.

### Workflow Backend: n8n Cloud
1. Follow `n8n/setup_guide.md` to import `n8n/workflow.json` into n8n Cloud.
2. Attach OAuth2 credentials for Gmail, Google Sheets, and Google Calendar.
3. Configure Header Auth (`X-FlowPilot-Secret`) matching `N8N_WEBHOOK_SECRET`.
4. Activate the workflow and verify end-to-end delivery from the Streamlit dashboard.

### Monitoring & Health Checks
- Streamlit health endpoint: `/_stcore/health`
- FastAPI health endpoint (if hosted on Render/Railway/Cloud Run): `GET /health`
- Local/cloud audit trail: `logs/workflow_events.jsonl` and `FlowPilot_AI_Workflow_Logs`

---

## 15. Screenshots

> Run the Streamlit app locally (`streamlit run app.py`) and capture screenshots of the following views for your TXON submission & LinkedIn showcase:
> 1. **Dashboard Overview & Request Submission Form** (`Dashboard & Trigger`)
> 2. **Urgent Request Classification & Human Approval Gate** (`Awaiting Approval`)
> 3. **Workflow Execution History & Google Sheets Log** (`Sheets & Audit Logs`)

---

## 16. Limitations & Future Improvements

### Current Limitations
- Local runtime history (`data/runtime_history.json`) is file-backed; multi-instance horizontal scaling should use a shared database (e.g., PostgreSQL / Supabase).
- Direct Gmail sending outside n8n uses SMTP App Passwords, whereas production teams typically prefer n8n's managed OAuth2 Gmail node.

### Future Improvements
- Persist workflow state in PostgreSQL or Supabase for multi-user concurrency.
- Add Slack / Microsoft Teams interactive approval buttons alongside email/dashboard approvals.
- Add Role-Based Access Control (RBAC) for reviewers and administrators.
- Add automated SLA escalation timers for unapproved `URGENT` items.
