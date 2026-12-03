#!/usr/bin/env python3
"""Streamlit review app for the rate-override exception monitoring demo.

Run from this folder:  streamlit run app.py
All paths are resolved relative to this file so the app works locally and on
Streamlit Community Cloud.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st

import flag_exceptions
import generate_data
import llm_rank
from flag_exceptions import HIGHLIGHT_HIGH, HIGHLIGHT_MODERATE, highlight_fields

ROOT = Path(__file__).resolve().parent
OVERRIDES = ROOT / "rate_overrides.csv"
LEAD = ROOT / "lead_sheet.csv"
EXCEL = ROOT / "lead_sheet.xlsx"
RULES = ROOT / "rules.json"

st.set_page_config(
    page_title="Rate-Override Exception Monitor",
    page_icon="🏨",
    layout="wide",
)


def _secret(name: str) -> str | None:
    """Read a value from Streamlit secrets if present; never raise."""
    try:
        value = st.secrets.get(name)
    except Exception:
        return None
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def require_password() -> None:
    password = _secret("APP_PASSWORD")
    if not password:
        st.warning(
            "No **APP_PASSWORD** in Streamlit secrets — access gate skipped "
            "(local / dev mode). Add the secret before hosting this app."
        )
        return
    if st.session_state.get("authenticated"):
        return
    st.title("Rate-Override Exception Monitor")
    st.caption("Demo access is password-protected.")
    entered = st.text_input("Password", type="password", key="login_password")
    if st.button("Enter") or entered:
        if entered == password:
            st.session_state.authenticated = True
            st.rerun()
        elif entered:
            st.error("Incorrect password.")
    st.stop()


def ensure_data(force: bool = False) -> None:
    if force or not OVERRIDES.exists():
        generate_data.generate(out_dir=ROOT)
        flag_exceptions.run(
            source_path=OVERRIDES,
            rules_path=RULES,
            lead_path=LEAD,
            excel_path=EXCEL,
            log_dir=ROOT / "logs",
        )
        return
    if not LEAD.exists():
        flag_exceptions.run(
            source_path=OVERRIDES,
            rules_path=RULES,
            lead_path=LEAD,
            excel_path=EXCEL,
            log_dir=ROOT / "logs",
        )


def load_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


def load_rules() -> dict:
    return flag_exceptions.load_rules(RULES)


def money(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def key_available() -> tuple[bool, str | None, str]:
    """Return (available, key_or_none, source). Prefer st.secrets for hosted use."""
    secret_key = _secret("XAI_API_KEY")
    if secret_key:
        return True, secret_key, "secrets"
    env_key = os.environ.get("XAI_API_KEY") or ""
    if env_key.strip():
        return True, env_key.strip(), "env"
    return False, None, "none"


def default_llm_is_mock() -> bool:
    # Hosted default is mock unless the key is in st.secrets (not merely env).
    return _secret("XAI_API_KEY") is None


def run_llm(mode: str) -> str:
    available, key, source = key_available()
    api_key = key if (mode == "real" and available) else None
    if mode == "real" and not available:
        mode = "mock"
        message_prefix = "No XAI_API_KEY available; ran mock instead. "
    else:
        message_prefix = ""
        if mode == "real" and source == "env" and _secret("XAI_API_KEY") is None:
            message_prefix = "Using XAI_API_KEY from the local environment. "
    result = llm_rank.run(
        lead_path=LEAD,
        mode=mode,
        model=_secret("XAI_MODEL") or os.environ.get("XAI_MODEL") or llm_rank.DEFAULT_MODEL,
        api_key=api_key,
        log_dir=ROOT / "logs",
        root=ROOT,
    )
    if result.get("skipped_reason"):
        return message_prefix + result["skipped_reason"]
    return (
        message_prefix
        + f"LLM step finished (mode={result['mode']}, items={result['applied']})."
    )



def style_trigger_cells(df: pd.DataFrame) -> pd.DataFrame:
    """Return a Styler-compatible style frame highlighting rule-triggering cells."""
    styles = pd.DataFrame("", index=df.index, columns=df.columns)
    for idx, row in df.iterrows():
        for field, hex_color in highlight_fields(row.get("rules_fired")).items():
            if field in styles.columns:
                styles.at[idx, field] = f"background-color: #{hex_color}; color: #000000"
    return styles



def render_raw_data(overrides: pd.DataFrame, lead: pd.DataFrame) -> None:
    """Browse the raw rate-override population, with optional lead-sheet marking."""
    st.subheader("Raw population")
    st.caption(
        "All rows from rate_overrides.csv as loaded (no scoring or flag columns). "
        "The on_lead_sheet column marks whether the override appears on the exception lead sheet."
    )
    raw = overrides.copy()
    lead_ids = set()
    if "override_id" in lead.columns:
        lead_ids = set(lead["override_id"].astype(str))
    raw.insert(
        0,
        "on_lead_sheet",
        raw["override_id"].astype(str).map(lambda oid: "Yes" if oid in lead_ids else "No"),
    )

    only_lead = st.toggle(
        "Show only rows on the lead sheet",
        value=False,
        key="raw_only_lead",
    )
    search = st.text_input("Search all columns", value="", key="raw_search")

    c1, c2, c3, c4 = st.columns(4)
    properties = sorted(raw["property_id"].dropna().astype(str).unique().tolist())
    users = sorted(raw["user_id"].dropna().astype(str).unique().tolist())
    shifts = sorted(raw["shift"].dropna().astype(str).unique().tolist())
    sel_props = c1.multiselect(
        "Property ID",
        properties,
        default=[],
        key="raw_property",
        help="Leave empty to include all properties.",
    )
    sel_users = c2.multiselect(
        "User ID",
        users,
        default=[],
        key="raw_user",
        help="Leave empty to include all users.",
    )
    sel_shifts = c3.multiselect(
        "Shift",
        shifts,
        default=[],
        key="raw_shift",
        help="Leave empty to include all shifts.",
    )
    ts = pd.to_datetime(raw["timestamp"], errors="coerce")
    min_d, max_d = ts.min().date(), ts.max().date()
    date_range = c4.date_input(
        "Date range",
        value=(min_d, max_d),
        min_value=min_d,
        max_value=max_d,
        key="raw_dates",
    )

    view = raw
    view_ts = ts
    if only_lead:
        mask = view["on_lead_sheet"] == "Yes"
        view = view[mask]
        view_ts = view_ts[mask]
    if sel_props:
        mask = view["property_id"].astype(str).isin(sel_props)
        view = view[mask]
        view_ts = view_ts[mask]
    if sel_users:
        mask = view["user_id"].astype(str).isin(sel_users)
        view = view[mask]
        view_ts = view_ts[mask]
    if sel_shifts:
        mask = view["shift"].astype(str).isin(sel_shifts)
        view = view[mask]
        view_ts = view_ts[mask]
    if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
        start, end = date_range
        mask = (view_ts.dt.date >= start) & (view_ts.dt.date <= end)
        view = view[mask]
        view_ts = view_ts[mask]

    query = (search or "").strip().lower()
    if query:
        col_mask = pd.Series(False, index=view.index)
        for col in view.columns:
            col_mask = col_mask | view[col].astype(str).str.lower().str.contains(
                query, regex=False, na=False
            )
        view = view[col_mask]

    st.caption(f"Showing {len(view):,} of {len(raw):,} rows")
    st.dataframe(view, hide_index=True, width="stretch", height=420)
    st.download_button(
        "Download filtered CSV",
        data=view.to_csv(index=False).encode("utf-8"),
        file_name="rate_overrides_filtered.csv",
        mime="text/csv",
        key="raw_download",
    )


def render() -> None:
    require_password()
    ensure_data()

    st.title("Rate-Override Exception Monitor")
    st.caption(
        "Hospitality internal-audit prototype — **synthetic data only**. "
        "Flagged exceptions from a transparent rules pipeline, with an optional LLM ranking step."
    )

    overrides = load_csv(OVERRIDES)
    lead = load_csv(LEAD)
    rules = load_rules()

    for col in ("original_rate", "override_rate", "variance_amount", "variance_pct", "risk_score"):
        if col in lead.columns:
            lead[col] = money(lead[col])
    for col in ("original_rate", "override_rate", "variance_pct"):
        if col in overrides.columns:
            overrides[col] = money(overrides[col])

    # Sidebar
    with st.sidebar:
        st.header("Pipeline")
        if st.button("Regenerate synthetic data", help="Rebuild rate_overrides.csv and re-run the rules."):
            ensure_data(force=True)
            st.session_state.pop("llm_status", None)
            st.success("Data regenerated and exceptions re-flagged.")
            st.rerun()

        st.subheader("Optional LLM ranking")
        has_secret_key = _secret("XAI_API_KEY") is not None
        has_any_key, _, key_source = key_available()
        mock_default = default_llm_is_mock()
        st.caption(
            "Hosted runs default to **mock** unless `XAI_API_KEY` is in Streamlit secrets. "
            "A Microsoft shop would typically call Azure OpenAI or Copilot Studio inside the tenant instead."
        )
        options = ["Mock (deterministic demo notes)", "Real Grok API", "Skip / clear not applied"]
        # "Skip" here just does nothing new; real/mock write columns.
        default_index = 0 if mock_default else 0
        if has_secret_key:
            default_index = 1
        choice = st.radio("LLM mode", options, index=default_index if has_secret_key else 0)
        if choice.startswith("Real") and not has_any_key:
            st.info("No API key found in secrets or the environment. The run will fall back to mock.")
        elif choice.startswith("Real") and key_source == "env" and not has_secret_key:
            st.info("Key found in the local environment; hosted deploys need it in st.secrets.")
        if st.button("Run LLM step"):
            if choice.startswith("Skip"):
                st.session_state["llm_status"] = "LLM step not run."
            else:
                mode = "real" if choice.startswith("Real") else "mock"
                with st.spinner("Running LLM step…"):
                    st.session_state["llm_status"] = run_llm(mode)
                st.rerun()
        if st.session_state.get("llm_status"):
            st.write(st.session_state["llm_status"])

        st.divider()

    # Population summary
    stamps = pd.to_datetime(overrides["timestamp"])
    n_high = int((lead["risk_tier"] == "High").sum()) if "risk_tier" in lead.columns else 0
    n_med = int((lead["risk_tier"] == "Medium").sum()) if "risk_tier" in lead.columns else 0
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Population", f"{len(overrides):,}")
    c2.metric("Exceptions", f"{len(lead):,}")
    c3.metric("High / Medium", f"{n_high} / {n_med}")
    c4.metric("Properties", overrides["property_id"].nunique())
    c5.metric("Users", overrides["user_id"].nunique())
    st.caption(
        f"Period {stamps.min().date()} through {stamps.max().date()}  ·  "
        f"Score cutoff {rules['score_threshold']}  ·  "
        f"High tier at {rules.get('high_tier_threshold', 11)}+"
    )

    tab_exceptions, tab_raw = st.tabs(["Exceptions", "Raw data"])
    with tab_exceptions:
        _render_exceptions_tab(overrides, lead, rules)
    with tab_raw:
        render_raw_data(overrides, lead)


def _render_exceptions_tab(overrides: pd.DataFrame, lead: pd.DataFrame, rules: dict) -> None:
    # Rules-fired chart
    st.subheader("Rules fired")
    counts = {}
    for rule in rules["rules"]:
        rid = rule["id"]
        counts[f"{rid}"] = int(lead["rules_fired"].fillna("").str.contains(rid, regex=False).sum())
    chart_df = pd.DataFrame(
        {
            "rule": [r["id"] for r in rules["rules"]],
            "name": [r["name"] for r in rules["rules"]],
            "exceptions": [counts[r["id"]] for r in rules["rules"]],
            "points": [r["points"] for r in rules["rules"]],
        }
    )
    left, right = st.columns((2, 1))
    with left:
        st.bar_chart(chart_df.set_index("rule")["exceptions"])
    with right:
        st.dataframe(
            chart_df.rename(columns={"rule": "Rule ID", "name": "Rule", "exceptions": "Count", "points": "Points"}),
            hide_index=True,
            width='stretch',
        )

    # Filters + table
    st.subheader("Ranked exceptions")
    f1, f2, f3, f4 = st.columns(4)
    properties = ["All"] + sorted(lead["property_id"].dropna().unique().tolist())
    users = ["All"] + sorted(lead["user_id"].dropna().unique().tolist())
    tiers = ["All"] + sorted(lead["risk_tier"].dropna().unique().tolist())
    shifts = ["All"] + sorted(lead["shift"].dropna().unique().tolist())
    sel_prop = f1.selectbox("Property", properties)
    sel_user = f2.selectbox("User", users)
    sel_tier = f3.selectbox("Risk tier", tiers)
    sel_shift = f4.selectbox("Shift", shifts)

    filtered = lead.copy()
    if sel_prop != "All":
        filtered = filtered[filtered["property_id"] == sel_prop]
    if sel_user != "All":
        filtered = filtered[filtered["user_id"] == sel_user]
    if sel_tier != "All":
        filtered = filtered[filtered["risk_tier"] == sel_tier]
    if sel_shift != "All":
        filtered = filtered[filtered["shift"] == sel_shift]

    display_cols = [
        c
        for c in [
            "rank",
            "override_id",
            "property_id",
            "user_id",
            "timestamp",
            "shift",
            "original_rate",
            "override_rate",
            "variance_amount",
            "variance_pct",
            "approval_recorded",
            "user_overrides_last_7_days",
            "rules_fired",
            "risk_score",
            "risk_tier",
            "llm_rank",
            "llm_note",
            "suggested_action",
        ]
        if c in filtered.columns
    ]
    table = filtered[display_cols].reset_index(drop=True)
    styled = table.style.apply(style_trigger_cells, axis=None)
    st.dataframe(
        styled,
        hide_index=True,
        width='stretch',
        height=360,
    )
    st.caption(
        "Highlight legend: "
        f"light red (#{HIGHLIGHT_HIGH}) marks a high-weight rule trigger — "
        "after-hours (timestamp, shift), large variance ($ and %), "
        "missing approval (approval_recorded), or elevated 7-day volume. "
        f"Amber (#{HIGHLIGHT_MODERATE}) marks a moderate variance trigger ($ and %)."
    )

    dl1, dl2 = st.columns(2)
    with dl1:
        st.download_button(
            "Download lead_sheet.csv",
            data=LEAD.read_bytes() if LEAD.exists() else b"",
            file_name="lead_sheet.csv",
            mime="text/csv",
        )
    with dl2:
        if EXCEL.exists():
            st.download_button(
                "Download lead_sheet.xlsx",
                data=EXCEL.read_bytes(),
                file_name="lead_sheet.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        else:
            st.caption("Excel workpaper not available (openpyxl was not installed when the lead sheet was built).")

    # Drill-down
    st.subheader("Exception drill-down")
    if filtered.empty:
        st.info("No exceptions match the current filters.")
        return

    ids = filtered["override_id"].tolist()
    selected = st.selectbox("Select an override", ids)
    row = filtered[filtered["override_id"] == selected].iloc[0]
    src = overrides[overrides["override_id"] == selected]

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Risk score", int(row["risk_score"]) if pd.notna(row["risk_score"]) else "—")
    k2.metric("Risk tier", str(row["risk_tier"]))
    k3.metric("Original rate", f"${float(row['original_rate']):,.2f}")
    k4.metric("Override rate", f"${float(row['override_rate']):,.2f}")

    d1, d2 = st.columns(2)
    with d1:
        st.markdown("**Transaction**")
        st.write(
            {
                "override_id": row["override_id"],
                "property_id": row["property_id"],
                "user_id": row["user_id"],
                "timestamp": str(row["timestamp"]),
                "shift": row["shift"],
                "original_rate": float(row["original_rate"]),
                "override_rate": float(row["override_rate"]),
                "variance_amount": float(row["variance_amount"]),
                "variance_pct": float(row["variance_pct"]),
                "approval_recorded": row.get("approval_recorded", ""),
                "user_overrides_last_7_days": int(row["user_overrides_last_7_days"])
                if pd.notna(row.get("user_overrides_last_7_days"))
                else "",
            }
        )
        if not src.empty:
            st.caption("Source row from rate_overrides.csv is shown above (joined on override_id).")
    with d2:
        st.markdown("**Rules fired**")
        st.write(str(row.get("rules_fired") or "—"))
        st.markdown("**Reasons**")
        st.write(str(row.get("reasons") or "—"))
        st.markdown("**Suggested action**")
        st.write(str(row.get("suggested_action") or "—"))
        st.markdown("**LLM note**")
        note = row.get("llm_note")
        if pd.isna(note) or str(note).strip() == "":
            st.info("No LLM note yet. Use the sidebar to run the mock or real LLM step.")
        else:
            st.write(str(note))
            llm_rank_val = row.get("llm_rank")
            if pd.notna(llm_rank_val) and str(llm_rank_val).strip() != "":
                st.caption(f"LLM rank: {int(llm_rank_val) if str(llm_rank_val).replace('.','',1).isdigit() else llm_rank_val}")


if __name__ == "__main__":
    render()
else:
    # Streamlit imports the app as a module
    render()
