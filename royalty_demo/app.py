#!/usr/bin/env python3
"""Streamlit view for the royalty-exception audit agent (separate app from the rate-override demo).

Run from the repository root:   streamlit run royalty_demo/app.py
or from this folder:            streamlit run app.py

The "audit agent" is a re-runnable routine: pull the data, apply the control tests, optionally
call an LLM for ranking/summary, produce a lead sheet, hand it to a reviewer. It can be run on
demand here or scheduled (for example monthly) with run_agent.py --period YYYY-MM.
All paths are relative to this file so the app works locally and on Streamlit Community Cloud.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import generate_data  # noqa: E402
import llm_rank  # noqa: E402
import run_agent  # noqa: E402
from run_agent import HIGHLIGHT_HIGH, HIGHLIGHT_MODERATE, highlight_fields  # noqa: E402

LEAD = ROOT / "lead_sheet.csv"
EXCEL = ROOT / "lead_sheet.xlsx"
META = ROOT / "run_meta.json"
RULES = ROOT / "rules.json"
FILES = {
    "Franchisee-reported revenue": ROOT / "franchisee_reported_revenue.csv",
    "CRS revenue": ROOT / "crs_revenue.csv",
    "Contract master": ROOT / "contract_master.csv",
}

st.set_page_config(page_title="Royalty Exception Audit Agent", page_icon="🏨", layout="wide")


def _secret(name: str) -> str | None:
    try:
        value = st.secrets.get(name)
    except Exception:
        return None
    text = str(value).strip() if value is not None else ""
    return text or None


def require_password() -> None:
    password = _secret("APP_PASSWORD")
    if not password:
        st.warning("No **APP_PASSWORD** in Streamlit secrets — access gate skipped (local / dev mode). "
                   "Add the secret before hosting this app.")
        return
    if st.session_state.get("authenticated"):
        return
    st.title("Royalty Exception Audit Agent")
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
    if force or not FILES["CRS revenue"].exists():
        generate_data.generate(ROOT)
        run_agent.run(data_dir=ROOT, llm="off")
    elif not LEAD.exists() or not META.exists():
        run_agent.run(data_dir=ROOT, llm="off")


def key_available() -> tuple[bool, str | None, str]:
    secret_key = _secret("XAI_API_KEY")
    if secret_key:
        return True, secret_key, "secrets"
    env_key = (os.environ.get("XAI_API_KEY") or "").strip()
    if env_key:
        return True, env_key, "env"
    return False, None, "none"


def run_agent_now(period: str | None, llm_choice: str) -> str:
    available, key, _ = key_available()
    prefix = ""
    mode = {"Mock (deterministic demo notes)": "mock", "Real Grok API": "real", "Off (rules only)": "off"}[llm_choice]
    if mode == "real" and not available:
        mode, prefix = "mock", "No XAI_API_KEY available; ran mock instead. "
    res = run_agent.run(data_dir=ROOT, period=period, llm=mode, api_key=key if mode == "real" else None,
                        model=_secret("XAI_MODEL") or os.environ.get("XAI_MODEL"))
    m, llm = res["meta"], res["llm"]
    text = (f"{prefix}Agent run complete: {m['in_scope']} property-periods tested"
            f"{' for ' + period if period else ''}, {len(res['flagged'])} exceptions.")
    if llm:
        text += " LLM: " + (llm.get("skipped_reason") or f"{llm['mode']} ({llm['applied']} items).")
    return text


def style_trigger_cells(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    styles = pd.DataFrame("", index=df.index, columns=df.columns)
    for idx, row in df.iterrows():
        for field, color in highlight_fields(row.get("rules_fired"), config).items():
            if field in styles.columns:
                styles.at[idx, field] = f"background-color: #{color}; color: #000000"
    return styles


def render_raw_data(lead: pd.DataFrame) -> None:
    st.subheader("Raw extracts")
    st.caption("The source files exactly as loaded (no scoring or flag columns). In the merged view, "
               "`on_lead_sheet` marks property-periods that appear on the lead sheet; a blank reported "
               "section means no submission was received.")
    dataset = st.selectbox("Dataset", ["Merged property-periods (reported + CRS)"] + list(FILES), key="raw_dataset")
    if dataset.startswith("Merged"):
        reported = pd.read_csv(FILES["Franchisee-reported revenue"])
        crs = pd.read_csv(FILES["CRS revenue"])
        df = crs.merge(reported, on=["property_id", "period"], how="outer").sort_values(["period", "property_id"])
        ids = set(lead["item_id"].astype(str)) if "item_id" in lead.columns else set()
        df.insert(0, "on_lead_sheet", (df["property_id"] + ":" + df["period"]).map(lambda i: "Yes" if i in ids else "No"))
    else:
        df = pd.read_csv(FILES[dataset])

    c1, c2, c3 = st.columns(3)
    search = c1.text_input("Search all columns", key="raw_search")
    props = c2.multiselect("Property ID", sorted(df["property_id"].unique()), key="raw_props")
    periods = c3.multiselect("Period", sorted(df["period"].unique()), key="raw_periods") if "period" in df.columns else []
    only_lead = st.toggle("Show only rows on the lead sheet", key="raw_only_lead",
                          disabled="on_lead_sheet" not in df.columns)
    view = df
    if "on_lead_sheet" in df.columns and only_lead:
        view = view[view["on_lead_sheet"] == "Yes"]
    if props:
        view = view[view["property_id"].isin(props)]
    if periods:
        view = view[view["period"].isin(periods)]
    q = (search or "").strip().lower()
    if q:
        mask = pd.Series(False, index=view.index)
        for col in view.columns:
            mask |= view[col].astype(str).str.lower().str.contains(q, regex=False, na=False)
        view = view[mask]
    st.caption(f"Showing {len(view):,} of {len(df):,} rows")
    st.dataframe(view, hide_index=True, width="stretch", height=420)
    st.download_button("Download filtered CSV", data=view.to_csv(index=False).encode("utf-8"),
                       file_name="royalty_raw_filtered.csv", mime="text/csv", key="raw_download")


def render_exceptions(lead: pd.DataFrame, config: dict) -> None:
    st.subheader("Rules fired")
    rules = config["rules"]
    counts = [int(lead["rules_fired"].fillna("").str.contains(r["id"], regex=False).sum()) for r in rules]
    chart = pd.DataFrame({"Rule ID": [r["id"] for r in rules], "Rule": [r["name"] for r in rules],
                          "Count": counts, "Points": [r["points"] for r in rules]})
    left, right = st.columns((2, 1))
    left.bar_chart(chart.set_index("Rule ID")["Count"])
    right.dataframe(chart, hide_index=True, width="stretch")

    st.subheader("Ranked exceptions")
    f1, f2, f3 = st.columns(3)
    sel_prop = f1.selectbox("Property", ["All"] + sorted(lead["property_id"].unique().tolist()))
    sel_period = f2.selectbox("Period", ["All"] + sorted(lead["period"].unique().tolist()))
    sel_tier = f3.selectbox("Risk tier", ["All"] + sorted(lead["risk_tier"].unique().tolist()))
    filtered = lead
    if sel_prop != "All":
        filtered = filtered[filtered["property_id"] == sel_prop]
    if sel_period != "All":
        filtered = filtered[filtered["period"] == sel_period]
    if sel_tier != "All":
        filtered = filtered[filtered["risk_tier"] == sel_tier]

    cols = [c for c in run_agent.LEAD_FIELDS if c not in ("reasons",)]
    table = filtered[[c for c in cols if c in filtered.columns]].reset_index(drop=True)
    st.dataframe(table.style.apply(style_trigger_cells, config=config, axis=None),
                 hide_index=True, width="stretch", height=380)
    st.caption(f"Highlight legend: light red (#{HIGHLIGHT_HIGH}) marks the cells behind a high-weight rule "
               f"(large revenue mismatch, royalty vs contract, missing submission, spike/drop vs history); "
               f"amber (#{HIGHLIGHT_MODERATE}) marks a moderate-weight rule (moderate mismatch, late "
               f"submission, marketing fee, room nights). est_royalty_exposure = contract-rate royalty on CRS "
               f"revenue minus royalty paid.")
    d1, d2 = st.columns(2)
    d1.download_button("Download lead_sheet.csv", data=LEAD.read_bytes(), file_name="lead_sheet.csv", mime="text/csv")
    if EXCEL.exists():
        d2.download_button("Download lead_sheet.xlsx", data=EXCEL.read_bytes(), file_name="lead_sheet.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    st.subheader("Exception drill-down")
    if filtered.empty:
        st.info("No exceptions match the current filters.")
        return
    selected = st.selectbox("Select an exception", filtered["item_id"].tolist())
    row = filtered[filtered["item_id"] == selected].iloc[0]

    def money(v):
        return "—" if pd.isna(v) else f"${float(v):,.2f}"

    def pctv(v):
        return "—" if pd.isna(v) else f"{float(v):+.1f}%"

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Risk score", int(row["risk_score"]))
    k2.metric("Risk tier", str(row["risk_tier"]))
    k3.metric("Est. royalty exposure", money(row["est_royalty_exposure"]))
    k4.metric("Submitted", "No submission" if pd.isna(row["submission_date"]) else str(row["submission_date"]))
    cmp_df = pd.DataFrame([
        ["Room revenue (reported vs CRS)", money(row["reported_revenue"]), money(row["crs_revenue"]), pctv(row["revenue_variance_pct"])],
        ["Room nights (reported vs CRS)", "—" if pd.isna(row["reported_nights"]) else f"{row['reported_nights']:,.0f}",
         "—" if pd.isna(row["crs_nights"]) else f"{row['crs_nights']:,.0f}", pctv(row["nights_variance_pct"])],
        ["Royalty (paid vs expected)", money(row["royalty_paid"]), money(row["expected_royalty"]), pctv(row["royalty_variance_pct"])],
        ["Marketing fee (paid vs expected)", money(row["marketing_paid"]), money(row["expected_marketing"]), pctv(row["marketing_variance_pct"])],
        ["Revenue vs prior-period median", money(row["reported_revenue"]), money(row["history_baseline_revenue"]), pctv(row["history_change_pct"])],
    ], columns=["Test", "Reported / paid", "Expected / CRS / baseline", "Variance"])
    st.dataframe(cmp_df, hide_index=True, width="stretch")
    a, b = st.columns(2)
    with a:
        st.markdown("**Rules fired**")
        st.write(str(row["rules_fired"]))
        st.markdown("**Reasons**")
        st.write(str(row["reasons"]))
    with b:
        st.markdown("**Suggested action**")
        st.write(str(row["suggested_action"]))
        st.markdown("**LLM note**")
        if pd.isna(row["llm_note"]) or not str(row["llm_note"]).strip():
            st.info("No LLM note yet. Use the sidebar to run the agent with the mock or real LLM step.")
        else:
            st.write(str(row["llm_note"]))


def render() -> None:
    require_password()
    ensure_data()
    config = run_agent.load_rules(RULES)
    meta = json.loads(META.read_text(encoding="utf-8"))
    lead = pd.read_csv(LEAD)

    with st.sidebar:
        st.header("Audit agent")
        st.caption("A re-runnable routine: pull the data, apply the control tests, optionally rank with an LLM, "
                   "produce a lead sheet for the reviewer. Run it on demand here, or schedule it monthly "
                   "(`run_agent.py --period YYYY-MM`).")
        pop = run_agent.build_population(ROOT)[0]
        periods = sorted({r["period"] for r in pop})
        scope = st.selectbox("Period to test", ["All periods"] + periods, index=0)
        st.subheader("Optional LLM ranking")
        st.caption("Non-blocking. Hosted runs default to **mock** unless `XAI_API_KEY` is in Streamlit secrets. "
                   "A Microsoft shop would run this step via Azure OpenAI or Copilot Studio in their tenant.")
        has_secret = _secret("XAI_API_KEY") is not None
        has_any_key, _, key_source = key_available()
        options = ["Mock (deterministic demo notes)", "Real Grok API", "Off (rules only)"]
        # Default to live Grok only when the key is in st.secrets (Cloud or local secrets.toml).
        choice = st.radio("LLM mode", options, index=1 if has_secret else 0)
        if choice.startswith("Real") and not has_any_key:
            st.info("No API key found in secrets or the environment. The run will fall back to mock.")
        elif choice.startswith("Real") and key_source == "env" and not has_secret:
            st.info("Key found in the local environment; hosted deploys need it in st.secrets.")
        if st.button("Run audit agent", type="primary"):
            with st.spinner("Running audit agent…"):
                st.session_state["agent_status"] = run_agent_now(None if scope == "All periods" else scope, choice)
            st.rerun()
        if st.session_state.get("agent_status"):
            st.write(st.session_state["agent_status"])
        st.divider()
        if st.button("Regenerate synthetic data"):
            ensure_data(force=True)
            st.session_state.pop("agent_status", None)
            st.rerun()

    st.title("Royalty Exception Audit Agent")
    st.caption("Franchise fee / royalty calculation monitoring for a franchisor — **synthetic data only**. "
               "The audit agent compares franchisee-reported revenue and royalty to the central reservation "
               "system (CRS) and the contract master, and hands a ranked lead sheet to the reviewer.")
    n_high = int((lead["risk_tier"] == "High").sum())
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Property-periods tested", f"{meta['in_scope']:,}")
    c2.metric("Exceptions", f"{len(lead):,}")
    c3.metric("High / Medium", f"{n_high} / {len(lead) - n_high}")
    c4.metric("Properties", meta["properties"])
    c5.metric("Est. royalty exposure", f"${lead['est_royalty_exposure'].fillna(0).sum():,.0f}")
    st.caption(f"Periods {meta['first_period']} through {meta['last_period']}  ·  scope: "
               f"{meta['period'] or 'all periods'}  ·  as-of {meta['as_of']}  ·  last run {meta['run_at']}  ·  "
               f"score cutoff {config['score_threshold']}, High at {config.get('high_tier_threshold', 9)}+")
    tab_ex, tab_raw = st.tabs(["Exceptions", "Raw data"])
    with tab_ex:
        if lead.empty:
            st.info("The agent found no exceptions for this scope.")
        else:
            render_exceptions(lead, config)
    with tab_raw:
        render_raw_data(lead)


render()
