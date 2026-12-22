# n8n Workflow Setup Guide – FlowPilot AI

This guide explains both **one-click JSON import** and **manual node-by-node configuration** for the FlowPilot AI workflow in n8n Cloud or a self-hosted n8n instance.

---

## 1. Prerequisites

1. An **n8n Cloud** workspace or self-hosted **n8n** instance (HTTPS enabled in production).
2. A **Google Gemini API Key** configured as an n8n environment variable (`GEMINI_API_KEY`).
3. A Google Sheet named **`FlowPilot_AI_Workflow_Logs`** with exact column headers:
   `Request_ID`, `Submission_Date`, `User_Name`, `Email`, `Department`, `Request_Category`, `Subject`, `Description`, `AI_Summary`, `AI_Priority`, `Workflow_Route`, `Approval_Status`, `Email_Status`, `Execution_Status`, `Error_Details`.
4. Connected OAuth2 credentials inside n8n for:
   - **Gmail OAuth2**
   - **Google Sheets OAuth2**
   - **Google Calendar OAuth2** (optional, for `Meeting Request` automation)

---

## 2. Option A: Import `n8n/workflow.json`

1. Open your n8n dashboard and click **Add Workflow** → **Import from File**.
2. Select `n8n/workflow.json`.
3. Configure Credentials on the imported nodes:
   - **Webhook Trigger**: Create a **Header Auth** credential with Header Name `X-FlowPilot-Secret` and Header Value matching `N8N_WEBHOOK_SECRET` in your `.env`.
   - **Human Approval Gate** & **Gmail Integration**: Attach your **Gmail OAuth2** credential.
   - **Google Sheets Integration**: Attach your **Google Sheets OAuth2** credential and select spreadsheet `FlowPilot_AI_Workflow_Logs`.
   - **Google Calendar Integration**: Attach your **Google Calendar OAuth2** credential.
4. Configure n8n Environment Variables (Settings → Variables / Docker env):
   - `GEMINI_API_KEY`
   - `GMAIL_RECIPIENT_URGENT`
   - `GMAIL_RECIPIENT_STANDARD`
   - `GOOGLE_SHEETS_SPREADSHEET_ID`
   - `GOOGLE_CALENDAR_ID`
5. Copy the **Production Webhook URL** from the Webhook Trigger node and set `N8N_WEBHOOK_URL` in `.env` or Streamlit Secrets.
6. Toggle the workflow **Active**.

---

## 3. Option B: Manual Node-by-Node Setup

If you prefer building the workflow manually in n8n:

1. **Webhook Trigger (`Webhook`)**
   - HTTP Method: `POST`
   - Path: `flowpilot-request`
   - Authentication: `Header Auth` (`X-FlowPilot-Secret`)
   - Response Mode: `Using 'Respond to Webhook' Node`

2. **Input Validation (`Code`) + `IF` Node**
   - Verify non-empty `request_id`, `name`, `email`, `department`, `category`, `subject`, `description`.
   - Screen for prompt-injection or destructive commands.
   - False branch routes directly to **Flag Validation Failure** → **Google Sheets** (`Execution_Status = Manual Review`).

3. **AI Classification (`HTTP Request`)**
   - Method: `POST`
   - URL: `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={{ $env.GEMINI_API_KEY }}`
   - Enable `Continue On Fail` so network/API timeouts route safely to fallback.

4. **JSON Parsing & Fallback (`Code`)**
   - Parse `candidates[0].content.parts[0].text` as JSON.
   - Catch any `JSON.parse` error and emit `workflow_route: "MANUAL_REVIEW"` so invalid AI output never triggers automated emails.

5. **Conditional Routing (`Switch`)**
   - Output 0: `workflow_route == "URGENT"` → **Urgent Workflow Branch**
   - Output 1: `workflow_route == "STANDARD"` → **Standard Workflow Branch**
   - Fallback Output: **Manual Review Branch**

6. **Human Approval Gate (`Gmail` → `Send and Wait for Response`)**
   - Both **Urgent** and **Standard** branches pass through the approval gate before external notifications are sent.
   - **IF Approved** (`$json.data.approved === true`):
     - Send notification via **Gmail** using urgent or standard template.
     - If `ai_category == "Meeting Request"` and date/time are present, create event in **Google Calendar**.
   - **IF Rejected**:
     - Skip Gmail/Calendar and record `Approval_Status = Rejected` in Google Sheets.

7. **Google Sheets Integration (`Append or Update`)**
   - Operation: `Append or Update Row`
   - Matching Column: `Request_ID` (prevents duplicate records when workflows retry).

8. **Error Trigger (`Error Trigger`)**
   - Attach an error workflow to capture unhandled exceptions and log `Execution_Status = Failed`.

9. **Webhook Response (`Respond to Webhook`)**
   - Return structured JSON (`request_id`, `workflow_route`, `ai_priority`, `ai_summary`, `approval_status`, `execution_status`) back to Streamlit.
