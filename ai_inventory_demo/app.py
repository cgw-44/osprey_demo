#!/usr/bin/env python3
"""Streamlit view for the AI use-case inventory and risk-tiering tool (third app in this repository).

Run from the repository root:   streamlit run ai_inventory_demo/app.py
or from this folder:            streamlit run app.py

Synthetic data only. There is no AI or external API call in this app: the tier, the review
cadence and the control gaps are all calculated by plain rules in inventory_logic.py.
All paths are relative to this file so the app works locally and on Streamlit Community Cloud.
"""

from __future__ import annotations

import html
import sys
import time
from datetime import date
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.modules.pop("inventory_logic", None)
sys.modules.pop("help_text", None)
sys.modules.pop("where_found", None)  # a redeploy reruns this script in a live process

import inventory_logic as logic  # noqa: E402
import help_text as ht  # noqa: E402
import where_found  # noqa: E402

DATA = ROOT / "ai_inventory.csv"
APP_TITLE = "AI Use-Case Inventory & Risk Tiering"
APP_BLURB = (
    "Inventories the organization's AI use cases, scores each one on autonomy, impact, materiality and data "
    "sensitivity, assigns a risk tier, and shows the controls expected at that tier against what is in place."
)
SCOPE_NOTE = "Synthetic data only \u2014 no client data."
ACCENT = "#7C9CC4"
GOLD = "#E8B923"

# Tier colours tuned for the dark theme: (cell background, text, chart colour).
TIER_COLORS = {
    "Critical": ("#7F1D1D", "#FECACA", "#C0392B"),
    "High": ("#8A3B0F", "#FFD9B8", "#E8772E"),
    "Medium": ("#6B5A0E", "#FBE9A0", "#D9B13B"),
    "Low": ("#14532D", "#BBF7D0", "#3FA066"),
}

st.set_page_config(page_title=APP_TITLE, page_icon="\U0001F3E8", layout="wide", initial_sidebar_state="collapsed")

# Shared look (the other two apps carry the same block so each app stands alone).
PAGE_CSS = """
<style>
.block-container {padding-top: 2.4rem; padding-bottom: 3rem; max-width: 1500px;}
.block-container h1 {font-size: 1.75rem !important; font-weight: 600 !important; letter-spacing: -0.01em;}
.block-container h2, .block-container h3 {font-size: 1.02rem !important; font-weight: 600 !important;
        letter-spacing: 0.02em; text-transform: uppercase; opacity: 0.85;}
[data-testid="stMetric"] {background: rgba(128,128,128,0.08); border: 1px solid rgba(128,128,128,0.22);
        border-radius: 8px; padding: 0.55rem 0.9rem;}
[data-testid="stMetricLabel"] p {font-size: 0.72rem; opacity: 0.7; text-transform: uppercase;
        letter-spacing: 0.05em;}
[data-testid="stMetricValue"] {font-size: 1.4rem;}
.legend {font-size: 0.8rem; opacity: 0.85; margin: 0.15rem 0 0.6rem 0;}
.legend span {display: inline-block; white-space: nowrap; padding: 0.05rem 0.55rem; border-radius: 4px; margin: 2px 0.3rem; font-weight: 600;}
.pill {display: inline-block; white-space: nowrap; padding: 0.05rem 0.6rem; border-radius: 999px; font-size: 0.75rem;
        font-weight: 600;}
/* Callout card (same gold accent as the AI Results card in the other two apps). */
.callout {background: rgba(232,185,35,0.08); border-left: 3px solid #E8B923;
        border-radius: 0 6px 6px 0; padding: 0.75rem 1rem 0.85rem; margin: 0.3rem 0 1.05rem 0;}
.callout-label {font-size: 0.72rem; font-weight: 600; letter-spacing: 0.06em;
        text-transform: uppercase; color: #E8B923; margin: 0 0 0.45rem 0;}
.callout-text {font-size: 0.95rem; line-height: 1.45; color: #F3F4F6; margin: 0;}
.callout-text ul {margin: 0.2rem 0 0 1.1rem; padding: 0;}
.rec-grid {display: grid; grid-template-columns: 11rem 1fr; gap: 0.35rem 0.9rem; font-size: 0.9rem;}
.rec-grid .k {color: #9CA3AF; font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em;
        padding-top: 0.1rem;}
.rec-grid .v {color: #E1E6EC;}
.ctl {display: flex; gap: 0.6rem; align-items: baseline; padding: 0.38rem 0.6rem; margin: 0.25rem 0;
        border: 1px solid rgba(128,128,128,0.22); border-radius: 6px; background: rgba(128,128,128,0.06);}
.ctl.gap {border-left: 3px solid #E8772E;}
.ctl.ok {border-left: 3px solid #3FA066;}
.ctl-name {font-weight: 600; font-size: 0.9rem;}
.ctl-ref {font-size: 0.75rem; color: #9CA3AF;}
.ctl-flag {margin-left: auto; font-size: 0.7rem; font-weight: 700; letter-spacing: 0.05em; white-space: nowrap;}
.ctl.gap .ctl-flag {color: #FFB482;}
.ctl.ok .ctl-flag {color: #86D6A4;}
#vg-tooltip-element td.key, #vg-tooltip-element tr td:first-child {vertical-align: top;}
/* ⓘ hover icons, same style as the "Rank ⓘ" / "Context ⓘ" headers in the other two apps. */
.info-i {cursor: help; font-size: 0.78rem; opacity: 0.75; margin-left: 0.25rem; text-transform: none;
        letter-spacing: 0; white-space: nowrap;}
.ctl-why {font-size: 0.76rem; line-height: 1.35; color: #B8C0CC; margin-top: 0.15rem;}
/* Dataset note under the inventory (same box as the raw-data notes in the other two apps). */
.demo-note {background: rgba(124,156,196,0.07); border: 1px solid rgba(124,156,196,0.30);
        border-left: 3px solid #7C9CC4; border-radius: 0 6px 6px 0;
        padding: 0.6rem 0.95rem 0.7rem; margin: 1.1rem 0 0.2rem 0;}
.demo-note-label {display: inline-block; font-size: 0.68rem; font-weight: 600; letter-spacing: 0.07em;
        text-transform: uppercase; color: #7C9CC4; border: 1px solid rgba(124,156,196,0.45);
        border-radius: 999px; padding: 0.02rem 0.55rem; margin: 0 0 0.4rem 0;}
.demo-note-text {font-size: 0.86rem; line-height: 1.5; color: #C9D1D9; margin: 0;}
/* "Where you'd find it" box on the drill-down (same card family as the synthetic-data note). */
.where-box {background: rgba(124,156,196,0.07); border: 1px solid rgba(124,156,196,0.30);
        border-left: 3px solid #7C9CC4; border-radius: 0 6px 6px 0;
        padding: 0.65rem 1rem 0.75rem; margin: 1.1rem 0 1.05rem 0;}
.where-label {font-size: 0.72rem; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase;
        color: #7C9CC4; margin: 0 0 0.45rem 0;}
.where-grid {display: grid; grid-template-columns: 17rem 1fr; gap: 0.35rem 0.9rem; font-size: 0.9rem;}
.where-grid .k {color: #9CA3AF; font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em;
        padding-top: 0.12rem;}
.where-grid .v {color: #E1E6EC; line-height: 1.45;}
.other-ctl {font-size: 0.88rem; color: #C9D1D9; margin: 0.2rem 0 0.6rem 0;}
.ref-item {font-size: 0.88rem; line-height: 1.5; color: #E1E6EC;}
/* Phones and unfolded foldables: tighter page padding, 2-up KPI tiles, long text wraps. */
@media (max-width: 768px) {
.block-container {padding-top: 1.4rem; padding-bottom: 2rem; padding-left: 1rem; padding-right: 1rem;}
.block-container h1 {font-size: 1.4rem !important;}
[data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) {flex-wrap: wrap !important; gap: 0.5rem !important;}
[data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) > [data-testid="stColumn"] {
        flex: 1 1 calc(50% - 0.5rem) !important; min-width: calc(50% - 0.5rem) !important; width: calc(50% - 0.5rem) !important;}
[data-testid="stMetric"] {padding: 0.4rem 0.65rem;}
[data-testid="stMetricValue"] {font-size: 1.15rem;}
[data-testid="stMetricLabel"] p {font-size: 0.66rem;}
.legend {line-height: 2.1;}
.rec-grid, .where-grid {grid-template-columns: minmax(0, 1fr); gap: 0.05rem;}
.rec-grid .k, .where-grid .k {padding-top: 0.45rem;}
.rec-grid .v, .where-grid .v, .callout-text, .ctl-why {overflow-wrap: anywhere;}
.ctl {flex-wrap: wrap; gap: 0.2rem 0.6rem;}
.ctl-flag {margin-left: 0;}
.callout, .where-box, .demo-note {padding: 0.55rem 0.75rem 0.65rem;}
}
</style>
"""


# ---------------------------------------------------------------------------------------------
# Password gate (same pattern as the other two apps: enforced only when APP_PASSWORD is set).
# ---------------------------------------------------------------------------------------------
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
        return
    if st.session_state.get("authenticated"):
        return
    st.title(APP_TITLE)
    st.caption("Demo access is password-protected.")
    entered = st.text_input("Password", type="password", key="login_password")
    if st.button("Enter") or entered:
        if entered == password:
            st.session_state.authenticated = True
            st.rerun()
        elif entered:
            st.error("Incorrect password.")
    st.stop()


# ---------------------------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def load_inventory(as_of: date, mtime_ns: int) -> pd.DataFrame:
    raw = pd.read_csv(DATA, keep_default_na=False, dtype=str)
    return logic.enrich(raw, as_of)


def esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""))


def info_icon(text: str) -> str:
    """A small ⓘ that shows the help text on hover (HTML title attribute)."""
    return f'<span class="info-i" title="{esc(text)}">\u24d8</span>'


def heading(text: str, tip: str | None = None) -> None:
    """Section heading with an optional ⓘ hover icon."""
    icon = info_icon(tip) if tip else ""
    st.markdown(f"<h3>{esc(text)}{icon}</h3>", unsafe_allow_html=True)


def tier_pill(tier_name: str) -> str:
    bg, fg, _ = TIER_COLORS[tier_name]
    return f'<span class="pill" style="background:{bg};color:{fg}">{esc(tier_name)}</span>'


def tier_style(value: object) -> str:
    if value in TIER_COLORS:
        bg, fg, _ = TIER_COLORS[str(value)]
        return f"background-color: {bg}; color: {fg}; font-weight: 600;"
    return ""


# ---------------------------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------------------------
def tier_chart(df: pd.DataFrame) -> alt.LayerChart:
    counts = df["risk_tier"].value_counts().reindex(logic.TIERS, fill_value=0).reset_index()
    counts.columns = ["tier", "use_cases"]
    base = alt.Chart(counts)
    bars = (
        base.mark_bar(cornerRadiusEnd=3, size=34)
        .encode(
            x=alt.X("tier:N", sort=logic.TIERS, title=None, axis=alt.Axis(labelAngle=0, ticks=False, domain=False)),
            y=alt.Y("use_cases:Q", title=None, axis=alt.Axis(tickMinStep=1, grid=False, labels=False, ticks=False, domain=False)),
            color=alt.Color(
                "tier:N",
                scale=alt.Scale(domain=logic.TIERS, range=[TIER_COLORS[t][2] for t in logic.TIERS]),
                legend=None,
            ),
            tooltip=[alt.Tooltip("tier:N", title="Risk tier"), alt.Tooltip("use_cases:Q", title="Use cases")],
        )
    )
    labels = base.mark_text(dy=-8, color="#E1E6EC", fontWeight=600).encode(
        x=alt.X("tier:N", sort=logic.TIERS), y="use_cases:Q", text="use_cases:Q"
    )
    return (bars + labels).properties(height=230)


def gap_chart(df: pd.DataFrame) -> alt.LayerChart | None:
    counts: dict[str, int] = {}
    for gaps in df["control_gaps"]:
        for name in [g for g in str(gaps).split("; ") if g]:
            counts[name] = counts.get(name, 0) + 1
    if not counts:
        return None
    rows = []
    for ctl in logic.CONTROL_LIBRARY:
        n = counts.get(ctl["name"], 0)
        if ctl["id"] == "C02":
            n = int((df["owner"].astype(str).str.strip() == "").sum())
        if n:
            rows.append({"control": ctl["name"], "function": ctl["function"], "nist": ctl["nist"],
                         "cobit": ctl["cobit"], "gaps": n})
    data = pd.DataFrame(rows).sort_values(["gaps", "control"], ascending=[False, True])
    base = alt.Chart(data)
    bars = (
        base.mark_bar(cornerRadiusEnd=3, size=12)
        .encode(
            y=alt.Y("control:N", sort=data["control"].tolist(), title=None,
                    axis=alt.Axis(labels=False, ticks=False, domain=False)),
            x=alt.X("gaps:Q", title=None, axis=alt.Axis(tickMinStep=1, grid=False, labels=False, ticks=False, domain=False)),
            color=alt.Color(
                "function:N",
                scale=alt.Scale(domain=logic.FUNCTIONS, range=["#7C9CC4", "#B39DDB", "#E8B923", "#5FB3A8"]),
                legend=alt.Legend(title="NIST AI RMF function", orient="bottom", direction="horizontal", columns=2, labelLimit=160, symbolType="square"),
            ),
            tooltip=[
                alt.Tooltip("control:N", title="Control"),
                alt.Tooltip("function:N", title="NIST function"),
                alt.Tooltip("nist:N", title="NIST ref"),
                alt.Tooltip("cobit:N", title="COBIT ref"),
                alt.Tooltip("gaps:Q", title="Use cases with a gap"),
            ],
        )
    )
    labels = base.mark_text(align="left", dx=5, color="#E1E6EC", fontWeight=600).encode(
        y=alt.Y("control:N", sort=data["control"].tolist()), x="gaps:Q", text="gaps:Q"
    )
    names = base.mark_text(align="left", baseline="bottom", dy=-9, fontSize=12, color="#E1E6EC", limit=alt.ExprRef("width")).encode(
        y=alt.Y("control:N", sort=data["control"].tolist()), x=alt.value(0), text="control:N"
    )
    return (bars + labels + names).properties(height=alt.Step(36))


# ---------------------------------------------------------------------------------------------
# Sidebar, explainer, filters
# ---------------------------------------------------------------------------------------------
def render_sidebar() -> date:
    with st.sidebar:
        st.markdown("### Inventory")
        if "as_of_input" not in st.session_state:
            st.session_state["as_of_input"] = st.session_state.get("saved_as_of", logic.AS_OF_DEFAULT)
        as_of = st.date_input("As-of date", help=ht.AS_OF_HELP, key="as_of_input")
        st.session_state["saved_as_of"] = as_of
        st.caption(
            "Review cadence by tier: Critical 90 days, High 180 days, Medium and Low 365 days. "
            "A use case with no review on record counts as overdue."
        )
    return as_of


def render_how_it_works() -> None:
    with st.expander("How the tiering works", expanded=False):
        st.markdown(
            "Every use case gets a score from four factors, a tier from the total, and two override rules. "
            "Nothing is judged by a model; the same inputs always give the same tier."
        )
        scale = pd.DataFrame(
            [
                ["Autonomy", "Human-in-loop = 1", "Assisted = 2", "Autonomous = 3"],
                ["Customer / franchisee impact", "None = 0", "Indirect = 1", "Direct = 2"],
                ["Materiality", "Low = 1", "Medium = 2", "High = 3"],
                ["Data sensitivity", "Public = 0, Internal = 1", "Confidential = 2", "Restricted (PII/PCI) = 3"],
            ],
            columns=["Factor", "Lower", "Middle", "Higher"],
        )
        st.dataframe(scale, hide_index=True, width="stretch")
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(
                "**Step 1 \u2014 total score to base tier** (range 2 to 11)\n"
                "- 0\u20135: **Low**\n- 6\u20137: **Medium**\n- 8\u20139: **High**\n- 10 or more: **Critical**"
            )
        with c2:
            st.markdown(
                "**Step 2 \u2014 override rules**\n"
                "- Autonomous + Direct impact + High materiality is **always Critical**, whatever the score.\n"
                "- Restricted (PII/PCI) data **raises the tier one level** (Critical is the ceiling)."
            )
        st.markdown(
            "**Why it matters:** the tier sets how many controls we expect to see and how often the use case is "
            "re-reviewed (Critical every 90 days, High every 180, Medium and Low every 365). Expected controls "
            "are mapped to NIST AI RMF subcategories and COBIT objectives; a **gap** is an expected control that is "
            "not listed in the use case's current controls. References are illustrative, for discussion rather than "
            "a compliance determination."
        )


def render_filters(df: pd.DataFrame) -> pd.DataFrame:
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    restore_filters()
    tiers = c1.multiselect("Risk tier", logic.TIERS[::-1], placeholder="All tiers", help=ht.JARGON_HELP["Risk tier"], key="f_tier")
    autonomy = c2.multiselect("Autonomy", list(logic.AUTONOMY_POINTS), placeholder="All", help=ht.JARGON_HELP["Autonomy"], key="f_autonomy")
    impact = c3.multiselect(
        "Customer / franchisee impact", list(logic.IMPACT_POINTS), placeholder="All", help=ht.JARGON_HELP["Impact"], key="f_impact"
    )
    status = c4.multiselect(
        "Review status", ["Approved", "In review", "Not reviewed", "Remediation"], placeholder="All", key="f_status"
    )
    owner = c5.selectbox("Owner", ["All", "Has owner", "No owner"], key="f_owner")
    overdue = c6.selectbox("Review", ["All", "Overdue", "Current"], key="f_review")
    save_filters()
    out = df
    if tiers:
        out = out[out["risk_tier"].isin(tiers)]
    if autonomy:
        out = out[out["autonomy"].isin(autonomy)]
    if impact:
        out = out[out["impact"].isin(impact)]
    if status:
        out = out[out["review_status"].isin(status)]
    if owner != "All":
        has = out["owner"].astype(str).str.strip() != ""
        out = out[has] if owner == "Has owner" else out[~has]
    if overdue != "All":
        out = out[out["overdue"]] if overdue == "Overdue" else out[~out["overdue"]]
    return out


# ---------------------------------------------------------------------------------------------
# Table and detail
# ---------------------------------------------------------------------------------------------
def table_view(df: pd.DataFrame) -> pd.DataFrame:
    view = pd.DataFrame(
        {
            "ID": df["use_case_id"],
            "Use case": df["name"],
            "Owner": df["owner"].replace("", "\u2014 none \u2014"),
            "Risk tier": df["risk_tier"],
            "Score": df["risk_score"],
            "Autonomy": df["autonomy"],
            "Impact": df["impact"],
            "Materiality": df["materiality"],
            "Data sensitivity": df["data_sensitivity"],
            "Review status": df["review_status"],
            "Last reviewed": df["last_reviewed"].replace("", "never"),
            "Next due": df["next_review_due"].replace("", "\u2014"),
            "Overdue": df["overdue"].map({True: "Overdue", False: "\u2014"}),
            "Control gaps": df["control_gap_count"],
        }
    )
    return view


def style_flags(value: object) -> str:
    if value == "Overdue":
        return "color: #FF9B9B; font-weight: 600;"
    if value == "\u2014 none \u2014":
        return "color: #FFD58A; font-style: italic;"
    return ""


def section_note(key: str) -> None:
    """One-sentence plain-English description under a section heading."""
    st.caption(ht.SECTION_NOTES[key])


def render_frameworks() -> None:
    """Popover: plain-language NIST AI RMF and COBIT explainers."""
    with st.popover("Frameworks explained: NIST AI RMF & COBIT"):
        st.markdown(ht.NIST_INTRO)
        for fn, text in ht.NIST_FUNCTIONS.items():
            st.markdown(f"- **{fn}**: {text}")
        st.markdown(ht.COBIT_INTRO)
        st.markdown("\n".join(f"- **{k}**: {v}" for k, v in ht.COBIT_DOMAINS.items()))
        st.markdown("**COBIT objectives referenced by the controls in this app**")
        st.markdown("\n".join(f"- **{k}** {v}" for k, v in ht.COBIT_OBJECTIVES.items()))
        st.caption(ht.MAPPING_NOTE)


def render_detail(rec: pd.Series) -> None:
    result = logic.tier(rec)
    rev = logic.review_status(rec["last_reviewed"], result.tier, pd.to_datetime(rec["as_of"]).date())
    controls = logic.control_status(rec, result.tier)
    gaps = [c for c in controls if not c["present"]]

    st.markdown(
        f"#### {esc(rec['use_case_id'])} \u00b7 {esc(rec['name'])} &nbsp; {tier_pill(result.tier)}",
        unsafe_allow_html=True,
    )
    owner = rec["owner"] or "No owner assigned"
    if rev["never_reviewed"]:
        review_line = "Never reviewed \u2014 overdue"
    else:
        state = f"overdue by {rev['days_overdue']} days" if rev["overdue"] else "on cadence"
        review_line = f"Last {rec['last_reviewed']} \u00b7 next due {rev['next_due']} ({rev['cadence_days']}-day cadence) \u2014 {state}"

    left, right = st.columns([3, 2])
    with left:
        st.markdown("**Record**")
        fields = [
            ("Owner", owner),
            ("Purpose", rec["purpose"]),
            ("Data inputs", rec["data_inputs"]),
            ("Data sensitivity", rec["data_sensitivity"]),
            ("Autonomy", rec["autonomy"]),
            ("Customer / franchisee impact", rec["impact"]),
            ("Materiality", rec["materiality"]),
            ("Current controls", rec["current_controls"] or "None recorded"),
            ("NIST AI RMF mapping", rec["nist_mapping"]),
            ("Review status", rec["review_status"]),
            ("Review cadence", review_line),
        ]
        st.markdown(
            '<div class="rec-grid">'
            + "".join(
                f'<div class="k">{esc(k)}{info_icon(ht.JARGON_HELP[ht.RECORD_FIELD_HELP[k]]) if k in ht.RECORD_FIELD_HELP else ""}</div>'
                f'<div class="v">{esc(v)}</div>'
                for k, v in fields
            )
            + "</div>",
            unsafe_allow_html=True,
        )
    with right:
        st.markdown(f"**Tier breakdown** {info_icon(ht.TIER_BREAKDOWN_HELP)}", unsafe_allow_html=True)
        bd = pd.DataFrame(
            [{"Factor": f["factor"], "Value": f["value"], "Points": f"{f['points']} of {f['max_points']}"} for f in result.factors]
            + [{"Factor": "Total score", "Value": f"base tier {result.base_tier}", "Points": f"{result.score} of 11"}]
        )
        st.dataframe(bd, hide_index=True, width="stretch")
        if result.adjustments:
            for note in result.adjustments:
                st.caption("\u2022 " + note)
        else:
            st.caption("No override rule applied.")
        st.markdown(f"Final tier: {tier_pill(result.tier)}", unsafe_allow_html=True)

    where_found_box(str(rec["use_case_id"]))

    # Gaps callout
    if gaps:
        items = "".join(f"<li>{esc(g['name'])} <span class='ctl-ref'>({esc(g['nist'])} \u00b7 {esc(g['cobit'])})</span></li>" for g in gaps)
        body = f"{len(gaps)} of {len(controls)} expected controls are missing:<ul>{items}</ul>"
    else:
        body = f"All {len(controls)} expected controls for this tier are in place."
    st.markdown(
        f'<div class="callout"><p class="callout-label">Control gaps for follow-up {info_icon(ht.GAPS_CALLOUT_HELP)}</p><div class="callout-text">{body}</div></div>',
        unsafe_allow_html=True,
    )

    st.markdown("**Expected controls by NIST AI RMF function**")
    section_note("controls")
    others = logic.other_controls(rec, result.tier)
    if others:
        st.markdown(
            f'<div class="other-ctl"><b>Other controls in place:</b> {esc("; ".join(others))}'
            f'{info_icon(ht.OTHER_CONTROLS_HELP)}</div>',
            unsafe_allow_html=True,
        )
    cols = st.columns(4)
    for col, fn in zip(cols, logic.FUNCTIONS):
        with col:
            mine = [c for c in controls if c["function"] == fn]
            have = sum(1 for c in mine if c["present"])
            st.markdown(f"**{fn}** \u00b7 {have}/{len(mine)} {info_icon(ht.NIST_FUNCTIONS[fn])}", unsafe_allow_html=True)
            if not mine:
                st.caption("No expected controls at this tier.")
            for c in mine:
                cls, flag = ("ok", "IN PLACE") if c["present"] else ("gap", "GAP")
                st.markdown(
                    f'<div class="ctl {cls}" title="{esc(c["why"])}"><div><div class="ctl-name">{esc(c["name"])}</div>'
                    f'<div class="ctl-ref">{esc(c["nist"])} · {esc(c["cobit"])} {esc(ht.COBIT_OBJECTIVES.get(c["cobit"], ""))}</div>'
                    f'<div class="ctl-why">{esc(c["why"])}</div></div>'
                    f'<div class="ctl-flag">{flag}</div></div>',
                    unsafe_allow_html=True,
                )


def where_found_box(use_case_id: str) -> None:
    """'Where you'd find it' card: discovery signals, where the record lives, control evidence."""
    info = where_found.WHERE_FOUND.get(use_case_id)
    if not info:
        return
    rows = "".join(
        f'<div class="k">{esc(label)}</div><div class="v">{esc(info.get(key, ""))}</div>'
        for key, label in where_found.PARTS
    )
    st.markdown(
        f'<div class="where-box"><p class="where-label">Where you\'d find it {info_icon(ht.WHERE_FOUND_HELP)}</p>'
        f'<div class="where-grid">{rows}</div></div>',
        unsafe_allow_html=True,
    )


def selected_row_index(event) -> int | None:
    """Row position from a single-cell (or single-row) dataframe selection (same helper as the other two apps)."""
    sel = (event or {}).get("selection") or {}
    cells = sel.get("cells") or []
    if cells:
        return int(cells[0][0])
    rows = sel.get("rows") or []
    if rows:
        return int(rows[0])
    return None


# ---------------------------------------------------------------------------------------------
# Scroll position. In Streamlit 1.5x+ the page scrolls inside [data-testid="stMain"], not the
# window, so a drill-down opened from a scrolled table would otherwise stay where the table was.
# The snippet runs in a zero-height iframe and scrolls every candidate container of the parent page.
# ---------------------------------------------------------------------------------------------
def scroll_page(target: str, token: str) -> None:
    """Scroll the main page. target "top" goes to the top; "inventory" goes to the inventory table anchor.

    token makes the iframe content change on every open, so the browser re-runs the script.
    """
    components.html(
        f"""
        <script>
        (function () {{
            const token = {token!r};
            const target = {target!r};
            function go() {{
                const doc = window.parent.document;
                const containers = [
                    doc.querySelector('[data-testid="stMain"]'),
                    doc.querySelector('section.main'),
                    doc.querySelector('[data-testid="stAppViewContainer"]'),
                    doc.scrollingElement,
                ];
                let top = 0;
                if (target === "inventory") {{
                    const anchor = doc.getElementById("inventory-anchor");
                    const main = containers[0] || containers[1];
                    if (anchor && main) {{
                        top = anchor.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop - 12;
                    }}
                }}
                containers.forEach(function (el) {{ if (el) {{ try {{ el.scrollTo(0, top); }} catch (e) {{ el.scrollTop = top; }} }} }});
                try {{ window.parent.scrollTo(0, top); }} catch (e) {{}}
            }}
            // Repeat briefly: Streamlit may still be laying out the new page when the iframe loads.
            go();
            [50, 150, 350, 700].forEach(function (ms) {{ setTimeout(go, ms); }});
        }})();
        </script>
        """,
        height=0,
    )


# Drill-down navigation. The other two apps open a detail dialog from a single-cell click; this app
# opens a full drill-down page instead, with a Back control. The table key carries a nonce that is
# bumped when leaving the drill-down, so the cell highlight clears (same trick as their on_dismiss).
def open_drilldown(use_case_id: str) -> None:
    st.session_state["drilldown_id"] = use_case_id
    st.session_state["scroll_request"] = ("top", f"open-{use_case_id}-{st.session_state.get('table_nonce') or 0}-{time.time_ns()}")


def close_drilldown() -> None:
    st.session_state["drilldown_id"] = None
    st.session_state["table_nonce"] = int(st.session_state.get("table_nonce") or 0) + 1
    st.session_state["scroll_request"] = ("inventory", f"back-{st.session_state['table_nonce']}")


# Filter widgets lose their state when they are not drawn (on the drill-down page). Keep a shadow copy
# so the dashboard comes back with the same filters.
FILTER_DEFAULTS = {"f_tier": [], "f_autonomy": [], "f_impact": [], "f_status": [], "f_owner": "All", "f_review": "All"}


def restore_filters() -> None:
    for k, default in FILTER_DEFAULTS.items():
        if k not in st.session_state:
            st.session_state[k] = st.session_state.get("saved_" + k, default)


def save_filters() -> None:
    for k in FILTER_DEFAULTS:
        st.session_state["saved_" + k] = st.session_state.get(k, FILTER_DEFAULTS[k])


def export_frame(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["overdue_flag"] = out["overdue"].map({True: "Yes", False: "No"})
    for key, _label in where_found.PARTS:
        out[f"where_{key}"] = out["use_case_id"].map(lambda i: where_found.WHERE_FOUND.get(i, {}).get(key, ""))
    out = out.drop(columns=["overdue", "as_of"], errors="ignore")
    return out


# ---------------------------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------------------------
def render() -> None:
    require_password()
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    as_of = render_sidebar()
    inv = load_inventory(as_of, DATA.stat().st_mtime_ns).copy()
    inv["as_of"] = as_of.isoformat()

    st.title(APP_TITLE)
    st.caption(APP_BLURB)

    request = st.session_state.pop("scroll_request", None)
    if request:
        scroll_page(request[0], request[1])

    drill = st.session_state.get("drilldown_id")
    if drill and drill in set(inv["use_case_id"]):
        render_drilldown(inv, str(drill), as_of)
        return


    total = len(inv)
    n_hc = int(inv["risk_tier"].isin(["High", "Critical"]).sum())
    n_noowner = int((inv["owner"].astype(str).str.strip() == "").sum())
    n_overdue = int(inv["overdue"].sum())
    n_gaps = int(inv["control_gap_count"].sum())
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("AI use cases", f"{total}", help=ht.METRIC_HELP["total"])
    m2.metric("High / Critical", f"{n_hc / total:.0%}", help=ht.METRIC_HELP["high_critical"].format(n=n_hc, total=total))
    m3.metric("Without owner", f"{n_noowner / total:.0%}", help=ht.METRIC_HELP["no_owner"].format(n=n_noowner, total=total))
    m4.metric(
        "Overdue review",
        f"{n_overdue / total:.0%}",
        help=ht.METRIC_HELP["overdue"].format(n=n_overdue, total=total, as_of=as_of.isoformat()),
    )
    m5.metric("Open control gaps", f"{n_gaps}", help=ht.METRIC_HELP["gaps"])
    section_note("metrics")
    st.caption(f"{SCOPE_NOTE}  \u00b7  As of {as_of.isoformat()}  \u00b7  No AI or external service is called by this app.")

    col_how, col_fw = st.columns([1, 1])
    with col_how:
        render_how_it_works()
    with col_fw:
        render_frameworks()

    c_left, c_right = st.columns([2, 3])
    with c_left:
        heading("Risk tier distribution", ht.TIER_CHART_HELP)
        section_note("tier_chart")
        st.altair_chart(tier_chart(inv), width="stretch")
    with c_right:
        heading("Control gaps by control", ht.GAP_CHART_HELP)
        section_note("gap_chart")
        chart = gap_chart(inv)
        if chart is None:
            st.info("No control gaps.")
        else:
            st.altair_chart(chart, width="stretch")

    st.markdown('<div id="inventory-anchor"></div>', unsafe_allow_html=True)
    heading("Inventory")
    section_note("inventory")
    filtered = render_filters(inv)
    filtered = filtered.assign(_rank=filtered["risk_tier"].map({t: i for i, t in enumerate(logic.TIERS)})).sort_values(
        ["_rank", "risk_score", "use_case_id"], ascending=[False, False, True]
    ).drop(columns="_rank")
    st.caption(f"Showing {len(filtered)} of {total} use cases, highest risk first.")

    if filtered.empty:
        st.info("No use cases match these filters.")
        return

    view = table_view(filtered)
    styled = view.style.map(tier_style, subset=["Risk tier"]).map(style_flags, subset=["Owner", "Overdue"])
    nonce = int(st.session_state.get("table_nonce") or 0)
    key = "inv_table_" + "|".join([str(len(filtered)), "".join(filtered["use_case_id"].str[-3:]), as_of.isoformat(), str(nonce)])
    event = st.dataframe(
        styled,
        hide_index=True,
        width="stretch",
        height=min(36 * (len(view) + 1) + 3, 540),
        column_config={
            "Use case": st.column_config.TextColumn(width="large"),
            "Owner": st.column_config.TextColumn(width="large"),
            "Risk tier": st.column_config.TextColumn(help=ht.JARGON_HELP["Risk tier"]),
            "Score": st.column_config.NumberColumn(help=ht.JARGON_HELP["Score"], format="%d"),
            "Autonomy": st.column_config.TextColumn(help=ht.JARGON_HELP["Autonomy"]),
            "Impact": st.column_config.TextColumn(help=ht.JARGON_HELP["Impact"]),
            "Materiality": st.column_config.TextColumn(help=ht.JARGON_HELP["Materiality"]),
            "Data sensitivity": st.column_config.TextColumn(help=ht.JARGON_HELP["Data sensitivity"]),
            "Review status": st.column_config.TextColumn(help=ht.JARGON_HELP["Review status"]),
            "Next due": st.column_config.TextColumn(help=ht.JARGON_HELP["Next due"]),
            "Overdue": st.column_config.TextColumn(help=ht.JARGON_HELP["Overdue"]),
            "Control gaps": st.column_config.NumberColumn(help=ht.JARGON_HELP["Control gaps"], format="%d"),
        },
        on_select="rerun",
        selection_mode="single-cell",
        key=key,
    )
    legend = "".join(
        f'<span style="background:{TIER_COLORS[t][0]};color:{TIER_COLORS[t][1]}">{t}</span>' for t in logic.TIERS[::-1]
    )
    st.markdown(f'<div class="legend">Risk tier: {legend}</div>', unsafe_allow_html=True)

    exp = export_frame(filtered)
    st.download_button(
        "Download inventory (CSV)",
        data=exp.to_csv(index=False).encode("utf-8"),
        file_name=f"ai_use_case_inventory_{as_of.isoformat()}.csv",
        mime="text/csv",
        help=ht.EXPORT_HELP,
    )
    section_note("export")
    st.markdown(
        '<div class="demo-note"><p class="demo-note-label">Synthetic data</p>'
        f'<p class="demo-note-text">{esc(ht.SYNTHETIC_DATA_NOTE.format(n=total))}</p></div>',
        unsafe_allow_html=True,
    )

    idx = selected_row_index(event)
    if idx is not None and idx < len(filtered):
        open_drilldown(str(filtered.iloc[idx]["use_case_id"]))
        st.rerun()


def render_drilldown(inv: pd.DataFrame, use_case_id: str, as_of: date) -> None:
    """Full-page drill-down for one use case, with a Back control to the dashboard."""
    if st.button("← Back to dashboard", key="back_to_dashboard"):
        close_drilldown()
        st.rerun()
    heading("Use-case detail")
    section_note("detail")
    render_detail(inv[inv["use_case_id"] == use_case_id].iloc[0])
    st.divider()
    if st.button("← Back to dashboard", key="back_to_dashboard_bottom"):
        close_drilldown()
        st.rerun()

render()
