"""FlowPilot AI – Business Automation Dashboard (Streamlit Web Interface)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

from config import DATA_DIR, PRIORITY_LEVELS, REQUEST_CATEGORIES, load_settings
from src.request_validator import WorkflowRequestInput
from src.workflow_manager import WorkflowExecutionRecord, WorkflowManager

st.set_page_config(
    page_title="FlowPilot AI – Business Automation Dashboard",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)

CUSTOM_CSS = """
<style>
    .stApp {
        background-color: #F8FAFC;
        color: #0F172A;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    }
    section[data-testid="stSidebar"] {
        background-color: #0F172A;
        color: #F8FAFC;
    }
    section[data-testid="stSidebar"] h1,
    section[data-testid="stSidebar"] h2,
    section[data-testid="stSidebar"] h3,
    section[data-testid="stSidebar"] p,
    section[data-testid="stSidebar"] span,
    section[data-testid="stSidebar"] label {
        color: #E2E8F0;
    }
    section[data-testid="stSidebar"] [data-testid="stAlert"] * {
        color: #0F172A !important;
    }
    section[data-testid="stSidebar"] [data-baseweb="select"] *,
    section[data-testid="stSidebar"] button * {
        color: #0F172A !important;
    }
    section[data-testid="stSidebar"] .stSelectbox label,
    section[data-testid="stSidebar"] .stRadio label {
        color: #CBD5E1 !important;
    }
    .fp-hero {
        background: linear-gradient(135deg, #0F172A 0%, #1E3A8A 100%);
        color: #FFFFFF;
        padding: 1.5rem 1.75rem;
        border-radius: 10px;
        margin-bottom: 1.25rem;
        border-left: 5px solid #3B82F6;
    }
    .fp-hero h1 {
        margin: 0;
        font-size: 1.75rem;
        font-weight: 700;
        color: #FFFFFF;
    }
    .fp-hero p {
        margin: 0.35rem 0 0 0;
        color: #DBEAFE;
        font-size: 0.98rem;
    }
    .fp-tagline {
        display: inline-block;
        margin-top: 0.65rem;
        padding: 0.2rem 0.65rem;
        border-radius: 4px;
        background-color: rgba(59, 130, 246, 0.25);
        color: #EFF6FF;
        font-size: 0.82rem;
        font-weight: 600;
        letter-spacing: 0.02em;
    }
    .fp-card {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 8px;
        padding: 1rem 1.2rem;
        margin-bottom: 1rem;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    }
    .fp-stat-card {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-top: 3px solid #1E40AF;
        border-radius: 8px;
        padding: 0.85rem 1rem;
    }
    .fp-stat-label {
        color: #475569;
        font-size: 0.72rem;
        font-weight: 600;
        line-height: 1.25;
        text-transform: uppercase;
        letter-spacing: 0.02em;
        word-break: normal;
        overflow-wrap: normal;
    }
    .fp-stat-val {
        color: #0F172A;
        font-size: 1.6rem;
        font-weight: 700;
        margin-top: 0.15rem;
    }
    .fp-badge {
        display: inline-block;
        padding: 0.18rem 0.55rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
    }
    .badge-urgent { background: #FEE2E2; color: #991B1B; }
    .badge-standard { background: #DBEAFE; color: #1E40AF; }
    .badge-manual { background: #FEF3C7; color: #92400E; }
    .badge-completed { background: #DCFCE7; color: #166534; }
    .badge-failed { background: #FEE2E2; color: #991B1B; }
    .badge-awaiting { background: #E0E7FF; color: #3730A3; }
    .stButton > button[kind="primary"] {
        background-color: #1E40AF;
        border-color: #1E40AF;
        color: #FFFFFF;
        font-weight: 600;
    }
    .stButton > button[kind="primary"]:hover {
        background-color: #1E3A8A;
        border-color: #1E3A8A;
    }
</style>
"""
st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def load_sample_requests() -> List[Dict[str, Any]]:
    """Load predefined sample requests for one-click testing."""
    sample_file = DATA_DIR / "sample_requests.json"
    if not sample_file.exists():
        return []
    try:
        return json.loads(sample_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def get_workflow_manager(mock_mode: bool) -> WorkflowManager:
    """Return a WorkflowManager bound to the active mode in session state."""
    cached_mode = st.session_state.get("manager_mock_mode")
    if "workflow_manager" not in st.session_state or cached_mode != mock_mode:
        settings = load_settings(mock_override=mock_mode)
        st.session_state.workflow_manager = WorkflowManager(settings=settings)
        st.session_state.manager_mock_mode = mock_mode
    return st.session_state.workflow_manager


def status_badge(label: str, kind: str) -> str:
    """Render an accessible status pill."""
    css_map = {
        "URGENT": "badge-urgent",
        "HIGH": "badge-urgent",
        "STANDARD": "badge-standard",
        "MEDIUM": "badge-standard",
        "LOW": "badge-standard",
        "MANUAL_REVIEW": "badge-manual",
        "Manual Review": "badge-manual",
        "Completed": "badge-completed",
        "Failed": "badge-failed",
        "Awaiting Approval": "badge-awaiting",
    }
    cls = css_map.get(kind, "badge-standard")
    return f'<span class="fp-badge {cls}">{label}</span>'


def render_sidebar() -> tuple[str, bool]:
    """Render navigation sidebar, mode controls, and sample loader."""
    with st.sidebar:
        st.markdown("## FlowPilot AI")
        st.caption("Intelligent Business Workflow Agent")
        st.divider()

        page = st.radio(
            "Navigation",
            options=[
                "Dashboard & Trigger",
                "Approval Queue",
                "Sheets & Audit Logs",
                "System Configuration",
            ],
            index=0,
        )

        st.divider()
        default_mock = load_settings().mock_mode
        mock_mode = st.toggle(
            "Mock Demonstration Mode",
            value=st.session_state.get("ui_mock_mode", default_mock),
            help="Simulate Gemini, n8n, Gmail, Google Sheets, and Google Calendar locally without external credentials.",
        )
        st.session_state.ui_mock_mode = mock_mode

        if mock_mode:
            st.info(
                "Mock Mode is ACTIVE. AI decisions, emails, sheets rows, and calendar events are simulated and clearly labeled."
            )
        else:
            st.success("Live Integration Mode is ACTIVE.")

        st.divider()
        samples = load_sample_requests()
        if samples:
            st.markdown("### Demo Request Presets")
            sample_labels = ["-- Select a sample request --"] + [s["label"] for s in samples]
            selected = st.selectbox("Quick-fill form", sample_labels, key="sample_selector")
            if selected != "-- Select a sample request --":
                chosen = next((s for s in samples if s["label"] == selected), None)
                if chosen and st.button("Load Preset Into Form", width="stretch"):
                    st.session_state.form_name = chosen["name"]
                    st.session_state.form_email = chosen["email"]
                    st.session_state.form_department = chosen["department"]
                    st.session_state.form_category = chosen["category"]
                    st.session_state.form_subject = chosen["subject"]
                    st.session_state.form_description = chosen["description"]
                    st.session_state.form_priority = chosen.get("priority_preference", "Auto (AI Decide)")
                    st.rerun()

        return page, mock_mode


def render_welcome_banner(mock_mode: bool) -> None:
    """Section A: Welcome header."""
    mode_label = "MOCK DEMO MODE (SIMULATED)" if mock_mode else "LIVE PRODUCTION MODE"
    st.markdown(
        f"""
        <div class="fp-hero">
            <h1>Welcome to FlowPilot AI</h1>
            <p>Your intelligent assistant for automated business operations.</p>
            <span class="fp-tagline">One Request. Intelligent Decisions. Automated Actions. &nbsp;|&nbsp; {mode_label}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_statistics(manager: WorkflowManager) -> None:
    """Section C: Dashboard Statistics."""
    stats = manager.get_statistics()
    cols = st.columns(5)
    cards = [
        ("Total Requests", stats["total"], "#1E40AF"),
        ("Urgent Requests", stats["urgent"], "#DC2626"),
        ("Standard Requests", stats["standard"], "#2563EB"),
        ("Completed Workflows", stats["completed"], "#16A34A"),
        ("Failed Workflows", stats["failed"], "#B91C1C"),
    ]
    for col, (label, val, accent) in zip(cols, cards):
        col.markdown(
            f"""
            <div class="fp-stat-card" style="border-top-color: {accent};">
                <div class="fp-stat-label">{label}</div>
                <div class="fp-stat-val">{val}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_result_section(manager: WorkflowManager, record: WorkflowExecutionRecord) -> None:
    """Section E: Detailed execution result and human approval control for active record."""
    cls = record.classification
    routing = record.routing
    route_name = routing.route if routing else "MANUAL_REVIEW"

    st.markdown("### Latest Workflow Execution Result")
    with st.container(border=True):
        top_cols = st.columns([2, 1, 1, 1])
        top_cols[0].markdown(f"**Request ID:** `{record.request.request_id}`")
        top_cols[1].markdown(
            f"**Detected Urgency:** {status_badge(cls.priority if cls else 'MEDIUM', cls.priority if cls else 'MEDIUM')}",
            unsafe_allow_html=True,
        )
        top_cols[2].markdown(
            f"**Selected Workflow:** {status_badge(route_name, route_name)}",
            unsafe_allow_html=True,
        )
        top_cols[3].markdown(
            f"**Status:** {status_badge(record.execution_status, record.execution_status)}",
            unsafe_allow_html=True,
        )

        st.markdown(f"**AI-Generated Summary:** {cls.summary if cls else 'Unavailable'}")
        if cls:
            st.caption(f"AI Reasoning: {cls.reasoning} | Recommended Action: {cls.recommended_action}")

        tools_text = ", ".join(record.external_tools_triggered) if record.external_tools_triggered else "None yet"
        st.markdown(f"**External Tools Triggered:** `{tools_text}`")
        st.markdown(
            f"**Execution Result:** Sheets: `{record.sheets_status}` | "
            f"Email: `{record.email_status}` | Calendar: `{record.calendar_status}`"
        )

        if record.is_mock_run:
            st.info(
                "Simulated Execution Notice: Mock Mode is enabled. Any email, sheet update, or calendar action shown above was simulated locally and not sent to live external accounts."
            )

        if record.errors:
            for err in record.errors:
                st.error(f"Error / Review Reason: {err}")

        # Human Approval Controls directly inside the Result Section when awaiting approval
        if record.execution_status == "Awaiting Approval" and record.approval:
            st.divider()
            st.markdown("#### Human Approval Required Before External Dispatch")
            proposal = record.approval
            if proposal.proposed_email:
                with st.expander("Preview Proposed Notification Email", expanded=True):
                    st.markdown(f"- **Template:** `{proposal.proposed_email.template_type.upper()}`")
                    st.markdown(f"- **Recipient:** `{proposal.proposed_email.recipient}`")
                    st.markdown(f"- **Subject:** `{proposal.proposed_email.subject}`")
                    st.code(proposal.proposed_email.body, language="text")

            override_date: Optional[str] = None
            override_time: Optional[str] = None
            if proposal.proposed_calendar:
                cal = proposal.proposed_calendar
                with st.expander("Preview Proposed Google Calendar Event", expanded=True):
                    st.markdown(f"- **Meeting Title:** `{cal.title}`")
                    st.markdown(
                        f"- **Participants:** `{', '.join(cal.participants) if cal.participants else 'None specified'}`"
                    )
                    if cal.needs_clarification:
                        st.warning(
                            f"Missing scheduling details ({', '.join(cal.missing_fields)}). "
                            "FlowPilot AI will NOT invent a date or time. Provide them below or leave blank to request clarification."
                        )
                    c1, c2 = st.columns(2)
                    override_date = c1.text_input(
                        "Confirmed Date (YYYY-MM-DD)",
                        value=cal.requested_date or "",
                        key=f"cal_date_{record.request.request_id}",
                    )
                    override_time = c2.text_input(
                        "Confirmed Time (e.g., 14:30 UTC)",
                        value=cal.requested_time or "",
                        key=f"cal_time_{record.request.request_id}",
                    )

            r_col1, r_col2 = st.columns([2, 3])
            reviewer_name = r_col1.text_input(
                "Reviewer Name",
                value="Operations Lead",
                key=f"rev_{record.request.request_id}",
            )
            reviewer_notes = r_col2.text_input(
                "Approval / Rejection Notes",
                value="",
                key=f"notes_{record.request.request_id}",
            )

            b1, b2, _ = st.columns([1, 1, 3])
            if b1.button(
                "Approve & Execute",
                type="primary",
                key=f"approve_{record.request.request_id}",
                width="stretch",
            ):
                updated = manager.approve_and_execute(
                    request_id=record.request.request_id,
                    reviewer=reviewer_name,
                    notes=reviewer_notes,
                    override_date=override_date.strip() if override_date else None,
                    override_time=override_time.strip() if override_time else None,
                )
                st.session_state.active_request_id = updated.request.request_id
                st.rerun()

            if b2.button(
                "Reject Action",
                key=f"reject_{record.request.request_id}",
                width="stretch",
            ):
                updated = manager.reject_request(
                    request_id=record.request.request_id,
                    reviewer=reviewer_name,
                    notes=reviewer_notes,
                )
                st.session_state.active_request_id = updated.request.request_id
                st.rerun()


def render_history_table(manager: WorkflowManager) -> None:
    """Section D: Workflow Execution History."""
    st.markdown("### Workflow Execution History")
    records = manager.list_records()
    if not records:
        st.info("No workflow executions yet. Submit a request above or load a preset from the sidebar.")
        return

    rows = []
    for rec in records:
        cls = rec.classification
        rows.append(
            {
                "Request ID": rec.request.request_id,
                "Request Subject": rec.request.subject,
                "Category": cls.request_category if cls else rec.request.category,
                "AI Priority": cls.priority if cls else "MEDIUM",
                "Selected Workflow": rec.routing.route if rec.routing else "MANUAL_REVIEW",
                "Execution Status": rec.execution_status,
                "Submission Time": rec.request.submitted_at,
            }
        )

    df = pd.DataFrame(rows)
    st.dataframe(df, width="stretch", hide_index=True)

    # Allow inspecting any historical record in the Result Section
    options = {f"{r.request.subject} ({r.request.request_id[:8]})": r.request.request_id for r in records}
    selected_label = st.selectbox(
        "Inspect Request Details",
        options=list(options.keys()),
        key="history_inspect_select",
    )
    if selected_label:
        st.session_state.active_request_id = options[selected_label]


def render_dashboard_page(manager: WorkflowManager, mock_mode: bool) -> None:
    """Main Dashboard & Trigger page."""
    render_welcome_banner(mock_mode)
    render_statistics(manager)
    st.markdown("")

    left_col, right_col = st.columns([1.05, 1.15], gap="large")

    with left_col:
        st.markdown("### Submit Business Request")
        with st.form("request_submission_form", clear_on_submit=False):
            name = st.text_input(
                "Full Name *",
                value=st.session_state.get("form_name", ""),
                placeholder="e.g., Aarav Sharma",
            )
            email = st.text_input(
                "Email Address *",
                value=st.session_state.get("form_email", ""),
                placeholder="e.g., aarav.sharma@example.com",
            )
            c1, c2 = st.columns(2)
            department = c1.text_input(
                "Department *",
                value=st.session_state.get("form_department", "Customer Support"),
            )
            cat_default = st.session_state.get("form_category", REQUEST_CATEGORIES[0])
            cat_idx = REQUEST_CATEGORIES.index(cat_default) if cat_default in REQUEST_CATEGORIES else 0
            category = c2.selectbox("Request Category *", REQUEST_CATEGORIES, index=cat_idx)

            subject = st.text_input(
                "Request Subject *",
                value=st.session_state.get("form_subject", ""),
                placeholder="Concise summary of the request",
            )
            description = st.text_area(
                "Detailed Request Description *",
                value=st.session_state.get("form_description", ""),
                height=130,
                placeholder="Provide full operational context, impact, or meeting schedule details...",
            )
            prio_options = ["Auto (AI Decide)"] + PRIORITY_LEVELS
            prio_default = st.session_state.get("form_priority", "Auto (AI Decide)")
            prio_idx = prio_options.index(prio_default) if prio_default in prio_options else 0
            priority_preference = st.selectbox("Priority Preference (Optional)", prio_options, index=prio_idx)

            submitted = st.form_submit_button("Submit Request", type="primary", width="stretch")

            if submitted:
                try:
                    req = WorkflowRequestInput(
                        name=name,
                        email=email,
                        department=department,
                        category=category,
                        subject=subject,
                        description=description,
                        priority_preference=priority_preference,
                        source="Streamlit",
                    )
                    record = manager.submit_request(req)
                    st.session_state.active_request_id = record.request.request_id
                    st.success(f"Request `{record.request.request_id}` processed through AI routing.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Submission Error: {exc}")

    with right_col:
        active_id = st.session_state.get("active_request_id")
        active_record = manager.get_record(active_id) if active_id else None
        if active_record is None:
            records = manager.list_records()
            active_record = records[0] if records else None

        if active_record:
            render_result_section(manager, active_record)
        else:
            st.markdown("### Latest Workflow Execution Result")
            st.info(
                "Submit a business request on the left (or load a demo preset from the sidebar) to view AI classification, conditional routing, and approval controls."
            )

    st.divider()
    render_history_table(manager)


def render_approval_queue_page(manager: WorkflowManager) -> None:
    """Dedicated queue for Awaiting Approval and Manual Review requests."""
    st.markdown("## Approval & Manual Review Queue")
    records = manager.list_records()
    pending = [r for r in records if r.execution_status in {"Awaiting Approval", "Manual Review"}]

    if not pending:
        st.success("All submitted workflows have been reviewed or completed.")
        return

    for rec in pending:
        with st.container(border=True):
            st.markdown(
                f"**{rec.request.subject}** &nbsp; `{rec.request.request_id}` &nbsp; "
                f"{status_badge(rec.execution_status, rec.execution_status)}",
                unsafe_allow_html=True,
            )
            st.caption(
                f"From: {rec.request.name} ({rec.request.email}) | Dept: {rec.request.department} | "
                f"Route: {rec.routing.route if rec.routing else 'MANUAL_REVIEW'}"
            )
            if rec.classification:
                st.write(rec.classification.summary)

            if rec.execution_status == "Awaiting Approval":
                c1, c2, _ = st.columns([1, 1, 4])
                if c1.button("Approve & Execute", key=f"q_app_{rec.request.request_id}", type="primary"):
                    manager.approve_and_execute(rec.request.request_id)
                    st.rerun()
                if c2.button("Reject", key=f"q_rej_{rec.request.request_id}"):
                    manager.reject_request(rec.request.request_id)
                    st.rerun()
            else:
                for err in rec.errors:
                    st.warning(err)
                if st.button("Mark Manual Review Resolved", key=f"q_res_{rec.request.request_id}"):
                    manager.resolve_manual_review(rec.request.request_id)
                    st.rerun()


def render_logs_page(manager: WorkflowManager) -> None:
    """Inspect Google Sheets log table and structured JSONL workflow audit events."""
    st.markdown("## Google Sheets & Audit Logs")
    st.caption("Table below reflects the `FlowPilot_AI_Workflow_Logs` schema keyed by `Request_ID`.")

    rows = manager.sheets.get_logged_rows()
    if rows:
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    else:
        st.info("No rows logged to `FlowPilot_AI_Workflow_Logs` yet.")

    st.divider()
    st.markdown("### Recent Workflow Audit Events")
    events = manager.audit_logger.read_events(limit=50)
    if events:
        st.dataframe(pd.DataFrame(list(reversed(events))), width="stretch", hide_index=True)
    else:
        st.info("No audit events recorded yet.")

    if st.button("Clear Local Demo History"):
        manager.clear_history()
        st.session_state.pop("active_request_id", None)
        st.rerun()


def render_config_page(mock_mode: bool) -> None:
    """Display sanitized runtime health and configuration checks."""
    st.markdown("## System Configuration & Health Status")
    settings = load_settings(mock_override=mock_mode)

    checks = [
        ("Application Environment", settings.app_env.upper(), True),
        ("Execution Mode", "Mock Demonstration Mode" if settings.mock_mode else "Live Mode", True),
        ("Google Gemini API Key", "Configured" if settings.has_gemini_key else "Not Configured (Mock Fallback)", settings.has_gemini_key or settings.mock_mode),
        ("n8n Webhook URL", "Configured" if settings.has_n8n_webhook else "Not Configured (Mock Listener)", settings.has_n8n_webhook or settings.mock_mode),
        ("n8n Webhook Secret", "Configured" if bool(settings.n8n_webhook_secret) else "Not Set", bool(settings.n8n_webhook_secret) or settings.mock_mode),
        ("Google Sheets Target", settings.sheets_spreadsheet_name, True),
        ("Google Calendar ID", settings.google_calendar_id, True),
    ]
    df = pd.DataFrame(
        [{"Setting": k, "Status": v, "Healthy": "OK" if ok else "Action Needed"} for k, v, ok in checks]
    )
    st.dataframe(df, width="stretch", hide_index=True)
    st.caption("Sensitive API keys, OAuth tokens, and webhook secrets are intentionally masked.")


def main() -> None:
    """Streamlit entrypoint."""
    page, mock_mode = render_sidebar()
    manager = get_workflow_manager(mock_mode=mock_mode)

    if page == "Dashboard & Trigger":
        render_dashboard_page(manager, mock_mode)
    elif page == "Approval Queue":
        render_approval_queue_page(manager)
    elif page == "Sheets & Audit Logs":
        render_logs_page(manager)
    elif page == "System Configuration":
        render_config_page(mock_mode)


if __name__ == "__main__":
    main()
