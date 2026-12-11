#!/usr/bin/env python3
"""Streamlit view for the Audit Agent Health Monitor (fourth app in this repository).

Run from the repository root:   streamlit run agent_monitor_demo/app.py
or from this folder:            streamlit run app.py

Synthetic data only. There is no AI or external API call in this app: every alert is produced by plain rules
in monitor_logic.py over the synthetic run log, change log and AI-output sample.
All paths are relative to this file so the app works locally and on Streamlit Community Cloud.
"""

from __future__ import annotations

import html
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent
if str(ROOT) in sys.path:
    sys.path.remove(str(ROOT))
sys.path.insert(0, str(ROOT))  # this folder first, so its help_text is not shadowed by another app's
sys.modules.pop("monitor_logic", None)  # a redeploy reruns this script in a live process
sys.modules.pop("help_text", None)

import monitor_logic as logic  # noqa: E402
import help_text as ht  # noqa: E402

# The other apps this monitor watches and supports. Edit the URLs here if an app moves.
DEMO_URLS = {
    "Rate-Override": "https://osprey-demo.streamlit.app/",
    "Royalty": "https://royalty-audit-demo.streamlit.app/",
    "AI Use-Case Inventory": "https://ai-risk-inventory-demo.streamlit.app/",
}
AGENT_DEMO = {logic.RATE: "Rate-Override", logic.ROYALTY: "Royalty"}

FILES = {
    "run": ROOT / "run_log.csv",
    "change": ROOT / "change_log.csv",
    "val": ROOT / "ai_output_validation.csv",
    "ref": ROOT / "source_reference.csv",
}
APP_TITLE = "Audit Agent Health Monitor"
APP_BLURB = (
    "Ongoing monitoring of the rate-override and royalty audit agents: did they run, do their totals tie to the "
    "source, is their flag rate stable, is their AI output checkable, are reviewers still trusting them, and were "
    "changes approved and re-tested."
)
SCOPE_NOTE = "Synthetic data only \u2014 no client data."
ACCENT = "#7C9CC4"
GOLD = "#E8B923"
AGENT_COLORS = {logic.RATE: "#7C9CC4", logic.ROYALTY: "#B39DDB"}

# Status colours tuned for the dark theme: (cell background, text, chart colour).
STATUS_COLORS = {
    "Alert": ("#7F1D1D", "#FECACA", "#C0392B"),
    "Watch": ("#6B5A0E", "#FBE9A0", "#D9B13B"),
    "Healthy": ("#14532D", "#BBF7D0", "#3FA066"),
}
# Trigger-cell shading, the same fills the rate-override and royalty apps use for rule-triggering values.
TRIGGER_CSS = {
    "Alert": "background-color: #B91C1C; color: #FFFFFF; font-weight: 600;",
    "Watch": "background-color: #E8B923; color: #000000; font-weight: 600;",
}
RUN_STATE_COLORS = {"On schedule": "#3FA066", "Late start": "#D9B13B", "Failed": "#C0392B", "Missed": "#6B7280"}

st.set_page_config(page_title=APP_TITLE, page_icon="\U0001F3E8", layout="wide")

# Shared look (the other apps carry the same block so each app stands alone).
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
.legend span {padding: 0.05rem 0.55rem; border-radius: 4px; margin: 0 0.3rem; font-weight: 600;}
.pill {display: inline-block; padding: 0.05rem 0.6rem; border-radius: 999px; font-size: 0.75rem;
        font-weight: 600;}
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
#vg-tooltip-element td.key, #vg-tooltip-element tr td:first-child {vertical-align: top;}
.info-i {cursor: help; font-size: 0.78rem; opacity: 0.75; margin-left: 0.25rem; text-transform: none;
        letter-spacing: 0; white-space: nowrap;}
.demo-note {background: rgba(124,156,196,0.07); border: 1px solid rgba(124,156,196,0.30);
        border-left: 3px solid #7C9CC4; border-radius: 0 6px 6px 0;
        padding: 0.6rem 0.95rem 0.7rem; margin: 1.1rem 0 0.2rem 0;}
.demo-note-label {display: inline-block; font-size: 0.68rem; font-weight: 600; letter-spacing: 0.07em;
        text-transform: uppercase; color: #7C9CC4; border: 1px solid rgba(124,156,196,0.45);
        border-radius: 999px; padding: 0.02rem 0.55rem; margin: 0 0 0.4rem 0;}
.demo-note-text {font-size: 0.86rem; line-height: 1.5; color: #C9D1D9; margin: 0;}
.where-box {background: rgba(124,156,196,0.07); border: 1px solid rgba(124,156,196,0.30);
        border-left: 3px solid #7C9CC4; border-radius: 0 6px 6px 0;
        padding: 0.65rem 1rem 0.75rem; margin: 1.1rem 0 1.05rem 0;}
.where-label {font-size: 0.72rem; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase;
        color: #7C9CC4; margin: 0 0 0.45rem 0;}
.where-text {font-size: 0.9rem; line-height: 1.5; color: #E1E6EC; margin: 0;}
.tile-head {display: flex; align-items: center; justify-content: space-between; gap: 0.6rem; margin: 0 0 0.35rem 0;}
.tile-name {font-size: 1.02rem; font-weight: 600;}
.tile-sub {font-size: 0.8rem; color: #9CA3AF; margin: 0.1rem 0 0.5rem 0;}
.find-card {border: 1px solid rgba(128,128,128,0.22); border-radius: 6px; background: rgba(128,128,128,0.06);
        padding: 0.7rem 1rem; margin: 0.4rem 0 0.8rem 0;}
.find-narr {font-size: 0.92rem; line-height: 1.5; color: #E1E6EC; margin: 0.5rem 0 0 0;
        padding: 0.5rem 0.8rem; border-left: 3px solid #6B7280; background: rgba(0,0,0,0.15);}
.mini-grid {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.4rem; margin: 0.2rem 0 0.5rem 0;}
.mini {background: rgba(128,128,128,0.08); border: 1px solid rgba(128,128,128,0.22); border-radius: 8px;
        padding: 0.4rem 0.5rem; min-width: 0;}
.mini-k {font-size: 0.66rem; opacity: 0.7; text-transform: uppercase; letter-spacing: 0.05em; white-space: nowrap;}
.mini-v {font-size: 1.15rem; line-height: 1.25;}
.mini-s {font-size: 0.68rem; color: #9CA3AF; line-height: 1.25;}
.fu-item {font-size: 0.9rem; line-height: 1.5; color: #E1E6EC;}
</style>
"""


# ---------------------------------------------------------------------------------------------
# Password gate (same pattern as the other apps: enforced only when APP_PASSWORD is set).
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
def _read(path: Path) -> pd.DataFrame:
    # keep_default_na=False, dtype=str: blank approvals and the word "None" must stay text, not NaN.
    return pd.read_csv(path, keep_default_na=False, dtype=str)


@st.cache_data(show_spinner=False)
def load_data(mtimes: tuple) -> dict:
    return {
        "runs": logic.prepare_runs(_read(FILES["run"])),
        "changes": logic.prepare_changes(_read(FILES["change"])),
        "val": _read(FILES["val"]),
        "ref": _read(FILES["ref"]),
    }


@st.cache_data(show_spinner=False)
def run_monitor(as_of: date, lookback: int, mtimes: tuple) -> logic.MonitorResult:
    d = load_data(mtimes)
    return logic.evaluate(d["runs"], d["changes"], d["val"], d["ref"], as_of, lookback)


def file_mtimes() -> tuple:
    return tuple(p.stat().st_mtime_ns for p in FILES.values())


def esc(value: object) -> str:
    return html.escape(str(value if value is not None else ""))


def info_icon(text: str) -> str:
    """A small ⓘ that shows the help text on hover (HTML title attribute)."""
    return f'<span class="info-i" title="{esc(text)}">\u24d8</span>'


def heading(text: str, tip: str | None = None) -> None:
    icon = info_icon(tip) if tip else ""
    st.markdown(f"<h3>{esc(text)}{icon}</h3>", unsafe_allow_html=True)


def section_note(key: str) -> None:
    st.caption(ht.SECTION_NOTES[key])


def status_pill(level: str) -> str:
    bg, fg, _ = STATUS_COLORS[level]
    return f'<span class="pill" style="background:{bg};color:{fg}">{esc(level)}</span>'


def level_style(value: object) -> str:
    if value in STATUS_COLORS:
        bg, fg, _ = STATUS_COLORS[str(value)]
        return f"background-color: {bg}; color: {fg}; font-weight: 600;"
    return ""


def usd(x: float) -> str:
    return "$" + f"{x:,.2f}"


def span_text(start: pd.Timestamp, end: pd.Timestamp) -> str:
    if start == end:
        return f"{start:%b %d, %Y}"
    return f"{start:%b %d} \u2013 {end:%b %d, %Y}"


def pct(x: float, digits: int = 1) -> str:
    return "\u2014" if pd.isna(x) else f"{x * 100:.{digits}f}%"


# ---------------------------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------------------------
def x_scale(res: logic.MonitorResult, window: tuple | None = None) -> alt.Scale:
    start = window[0] if window else res.runs["run_date"].min()
    end = window[1] if window else pd.Timestamp(res.as_of)
    return alt.Scale(domain=[start.strftime("%Y-%m-%d"), (end + pd.Timedelta(days=1)).strftime("%Y-%m-%d")])


def x_axis(res: logic.MonitorResult, window: tuple | None = None) -> alt.X:
    return alt.X("run_date:T", title=None, scale=x_scale(res, window), axis=alt.Axis(format="%b %d", grid=False, labelOverlap=True))


def runs_strip_chart(res: logic.MonitorResult) -> alt.Chart:
    d = res.run_status.copy()
    d["delay"] = d["delay_min"].round(0)
    return (
        alt.Chart(d)
        .mark_rect(stroke="#0E1217", strokeWidth=1)
        .encode(
            x=alt.X("yearmonthdate(run_date):O", title=None,
                    axis=alt.Axis(format="%b %d", labelAngle=0, labelOverlap="parity", labelSeparation=14, ticks=False, domain=False)),
            y=alt.Y("agent:N", title=None, axis=alt.Axis(labelLimit=200, ticks=False, domain=False)),
            color=alt.Color(
                "state:N",
                scale=alt.Scale(domain=list(RUN_STATE_COLORS), range=list(RUN_STATE_COLORS.values())),
                legend=alt.Legend(title=None, orient="bottom", direction="horizontal"),
            ),
            tooltip=[alt.Tooltip("agent:N", title="Agent"), alt.Tooltip("run_date:T", title="Day", format="%b %d, %Y"),
                     alt.Tooltip("state:N", title="Run"), alt.Tooltip("delay:Q", title="Start delay (min)")],
        )
        .properties(height=alt.Step(34))
    )


def flag_chart(res: logic.MonitorResult, agent: str, window: tuple | None = None, height: int = 260) -> alt.LayerChart:
    d = res.drift[res.drift["agent"] == agent].copy()
    if window:
        d = d[(d["run_date"] >= window[0]) & (d["run_date"] <= window[1])]
    color = AGENT_COLORS[agent]
    x = x_axis(res, window)
    ymax = max(float(d["band_hi"].max(skipna=True) or 0), float(d["flag_rate"].max() or 0)) * 1.12 or 0.1
    y_axis = alt.Axis(format="%", grid=True, gridOpacity=0.12, domain=False, ticks=False)
    yscale = alt.Scale(domain=[0, ymax])
    band_d = d.dropna(subset=["band_hi"])
    band = alt.Chart(band_d).mark_area(opacity=0.20, color=ACCENT).encode(
        x=x, y=alt.Y("band_lo:Q", title=None, scale=yscale, axis=y_axis), y2="band_hi:Q"
    )
    mean = alt.Chart(band_d).mark_line(strokeDash=[4, 3], color="#9CA3AF", opacity=0.8).encode(x=x, y=alt.Y("base_mean:Q", scale=yscale))
    line = alt.Chart(d).mark_line(color=color, strokeWidth=2, point=alt.OverlayMarkDef(size=18, color=color)).encode(
        x=x, y=alt.Y("flag_rate:Q", scale=yscale),
        tooltip=[alt.Tooltip("run_date:T", title="Day", format="%b %d, %Y"),
                 alt.Tooltip("flag_rate:Q", title="Flag rate", format=".1%"),
                 alt.Tooltip("exceptions_flagged:Q", title="Flagged"),
                 alt.Tooltip("records_processed:Q", title="Records processed"),
                 alt.Tooltip("base_mean:Q", title="Baseline", format=".1%"),
                 alt.Tooltip("band_hi:Q", title="Band upper", format=".1%")],
    )
    breach = alt.Chart(d[d["breach"] != ""]).mark_point(filled=True, size=90, stroke="#0E1217", strokeWidth=1).encode(
        x=x, y=alt.Y("flag_rate:Q", scale=yscale),
        color=alt.Color("breach_level:N", scale=alt.Scale(domain=["Watch", "Alert"], range=[STATUS_COLORS["Watch"][2], STATUS_COLORS["Alert"][2]]),
                        legend=alt.Legend(title="Outside the band", orient="bottom", direction="horizontal")),
        tooltip=[alt.Tooltip("run_date:T", title="Day", format="%b %d, %Y"), alt.Tooltip("breach:N", title="Type"),
                 alt.Tooltip("flag_rate:Q", title="Flag rate", format=".1%")],
    )
    layers = [band, mean, line, breach]
    gaps = res.run_status[(res.run_status["agent"] == agent) & res.run_status["state"].isin(["Missed", "Failed"])]
    if window:
        gaps = gaps[(gaps["run_date"] >= window[0]) & (gaps["run_date"] <= window[1])]
    if len(gaps):
        layers.append(alt.Chart(gaps).mark_rule(color="#C0392B", strokeDash=[3, 3], opacity=0.7).encode(
            x=x, tooltip=[alt.Tooltip("run_date:T", title="Day", format="%b %d, %Y"), alt.Tooltip("state:N", title="Run")]))
    ch = res.changes[res.changes["agent"] == agent]
    if window:
        ch = ch[(ch["change_date"] >= window[0]) & (ch["change_date"] <= window[1])]
    if len(ch):
        cdf = ch.rename(columns={"change_date": "run_date"})[["run_date", "change_id", "description"]]
        layers.append(alt.Chart(cdf).mark_rule(color=GOLD, strokeDash=[2, 4], opacity=0.8).encode(
            x=x, tooltip=[alt.Tooltip("run_date:T", title="Change date", format="%b %d, %Y"),
                          alt.Tooltip("change_id:N", title="Change"), alt.Tooltip("description:N", title="What")]))
    return alt.layer(*layers).resolve_scale(color="independent").properties(height=height)


def dismiss_chart(res: logic.MonitorResult, window: tuple | None = None, agents: list[str] | None = None) -> alt.LayerChart:
    d = res.dismiss.dropna(subset=["recent_rate"]).copy()
    d = d[d["recent_n"] >= logic.THRESHOLDS["dismiss_min_dispositions"]]
    if agents:
        d = d[d["agent"].isin(agents)]
    if window:
        d = d[(d["run_date"] >= window[0]) & (d["run_date"] <= window[1])]
    present = [a for a in logic.AGENTS if a in set(d["agent"])] or logic.AGENTS
    scale = alt.Scale(domain=present, range=[AGENT_COLORS[a] for a in present])
    x = x_axis(res, window)
    y = alt.Y("recent_rate:Q", title=None, scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%", grid=True, gridOpacity=0.12, domain=False, ticks=False))
    line = alt.Chart(d).mark_line(strokeWidth=2.5).encode(
        x=x, y=y, color=alt.Color("agent:N", scale=scale, legend=alt.Legend(title=None, orient="bottom", direction="horizontal")),
        tooltip=[alt.Tooltip("agent:N", title="Agent"), alt.Tooltip("run_date:T", title="Day", format="%b %d, %Y"),
                 alt.Tooltip("recent_rate:Q", title="Dismiss rate (14 days)", format=".0%"),
                 alt.Tooltip("base_rate:Q", title="Baseline", format=".0%"), alt.Tooltip("delta_pts:Q", title="Gap (points)", format="+.0f")])
    base = alt.Chart(d.dropna(subset=["base_rate"])).mark_line(strokeDash=[4, 3], opacity=0.55).encode(
        x=x, y=alt.Y("base_rate:Q", scale=alt.Scale(domain=[0, 1])), color=alt.Color("agent:N", scale=scale, legend=alt.Legend(title=None, orient="bottom", direction="horizontal")))
    return (base + line).properties(height=260)


def recon_chart(res: logic.MonitorResult) -> alt.LayerChart:
    d = res.recon.copy()
    d["gap_true"] = d["dollar_gap_pct"].abs()
    d = d[d["gap_true"] > 0.005]
    cap = 12.0
    d["gap"] = d["gap_true"].clip(upper=cap)  # very large gaps are drawn at the cap; the tooltip shows the true value
    x = x_axis(res)
    yscale = alt.Scale(domain=[0, cap])
    scale = alt.Scale(domain=logic.AGENTS, range=[AGENT_COLORS[a] for a in logic.AGENTS])
    bars = alt.Chart(d).mark_bar(size=7, cornerRadiusEnd=2).encode(
        x=x, y=alt.Y("gap:Q", title=None, scale=yscale, axis=alt.Axis(format=".0f", labelExpr="datum.value + '%'", grid=True, gridOpacity=0.12, domain=False, ticks=False)),
        color=alt.Color("agent:N", scale=scale, legend=alt.Legend(title=None, orient="bottom", direction="horizontal")),
        tooltip=[alt.Tooltip("agent:N", title="Agent"), alt.Tooltip("run_date:T", title="Day", format="%b %d, %Y"),
                 alt.Tooltip("gap_true:Q", title="Dollars off (%)", format=".2f"),
                 alt.Tooltip("record_gap:Q", title="Records short"), alt.Tooltip("record_gap_pct:Q", title="Records short (%)", format=".1f"),
                 alt.Tooltip("recon_level:N", title="Level")])
    t = logic.THRESHOLDS
    rules = pd.DataFrame({"y": [t["recon_dollars_watch_pct"], t["recon_dollars_alert_pct"]], "label": ["Watch above 0.1%", "Alert above 1%"],
                          "level": ["Watch", "Alert"]})
    rule = alt.Chart(rules).mark_rule(strokeDash=[3, 3], opacity=0.8).encode(
        y=alt.Y("y:Q", scale=yscale),
        color=alt.Color("level:N", scale=alt.Scale(domain=["Watch", "Alert"], range=[STATUS_COLORS["Watch"][2], STATUS_COLORS["Alert"][2]]), legend=None))
    text = alt.Chart(rules).mark_text(align="left", dx=4, dy=-6, fontSize=11, color="#9CA3AF").encode(
        x=alt.value(2), y=alt.Y("y:Q", scale=yscale), text="label:N")
    return alt.layer(rule, text, bars).resolve_scale(color="independent").properties(height=260)


# ---------------------------------------------------------------------------------------------
# Scroll position (same fix as the AI inventory app). In Streamlit 1.5x+ the page scrolls inside
# [data-testid="stMain"], not the window, so a drill-down opened from a scrolled table would otherwise
# stay where the table was. The snippet runs in a zero-height iframe and scrolls every candidate container.
# ---------------------------------------------------------------------------------------------
def scroll_page(target: str, token: str) -> None:
    """Scroll the main page. target "top" goes to the top; "alerts" goes to the alerts table anchor.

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
                if (target === "alerts") {{
                    const anchor = doc.getElementById("alerts-anchor");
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


def open_drilldown(alert_id: str) -> None:
    st.session_state["drilldown_id"] = alert_id
    st.session_state["scroll_request"] = ("top", f"open-{alert_id}-{st.session_state.get('table_nonce') or 0}-{time.time_ns()}")


def close_drilldown() -> None:
    st.session_state["drilldown_id"] = None
    st.session_state["table_nonce"] = int(st.session_state.get("table_nonce") or 0) + 1
    st.session_state["scroll_request"] = ("alerts", f"back-{st.session_state['table_nonce']}")


# Filter widgets lose their state when they are not drawn (on the drill-down page). Keep a shadow copy
# so the dashboard comes back with the same filters.
FILTER_DEFAULTS = {"f_agent": [], "f_level": [], "f_rule": [], "f_window": "All findings"}


def restore_filters() -> None:
    for k, default in FILTER_DEFAULTS.items():
        if k not in st.session_state:
            st.session_state[k] = st.session_state.get("saved_" + k, default)


def save_filters() -> None:
    for k in FILTER_DEFAULTS:
        st.session_state["saved_" + k] = st.session_state.get(k, FILTER_DEFAULTS[k])


def selected_row_index(event) -> int | None:
    """Row position from a single-cell (or single-row) dataframe selection (same helper as the other apps)."""
    sel = (event or {}).get("selection") or {}
    cells = sel.get("cells") or []
    if cells:
        return int(cells[0][0])
    rows = sel.get("rows") or []
    if rows:
        return int(rows[0])
    return None


# ---------------------------------------------------------------------------------------------
# Sidebar and explainers
# ---------------------------------------------------------------------------------------------
def render_sidebar() -> tuple[date, int]:
    with st.sidebar:
        st.markdown("### Monitor")
        if "as_of_input" not in st.session_state:
            st.session_state["as_of_input"] = st.session_state.get("saved_as_of", logic.AS_OF_DEFAULT)
        as_of = st.date_input("As-of date", min_value=date(2026, 9, 30), max_value=logic.AS_OF_DEFAULT,
                              help="Status is worked out as of this date, using only data up to it. Move it back to see how the monitor looked earlier.",
                              key="as_of_input")
        st.session_state["saved_as_of"] = as_of
        if "lookback_input" not in st.session_state:
            st.session_state["lookback_input"] = st.session_state.get("saved_lookback", logic.THRESHOLDS["status_lookback_days"])
        lookback = int(st.number_input("Status window (days)", min_value=7, max_value=30, step=1,
                                       help="An agent's overall status counts findings that ended within this many days of the as-of date, plus change-control findings that are still open.",
                                       key="lookback_input"))
        st.session_state["saved_lookback"] = lookback
        st.caption("Status: Alert if any serious finding is open, Watch if any lesser one is, otherwise Healthy.")
    return as_of, lookback


def render_how_it_works() -> None:
    with st.expander("How the checks work", expanded=False):
        st.markdown(ht.HOW_IT_WORKS)
        rules = pd.DataFrame([[r["id"], r["name"], r["watch"], r["alert"]] for r in logic.RULES],
                             columns=["Rule", "Check", "Watch when", "Alert when"])
        st.dataframe(rules, hide_index=True, width="stretch")
        t = logic.THRESHOLDS
        st.caption(
            f"Thresholds live in monitor_logic.THRESHOLDS: late start {t['late_watch_min']}/{t['late_alert_min']} min, "
            f"dollars off {t['recon_dollars_watch_pct']}% / {t['recon_dollars_alert_pct']}%, drift band {t['drift_sigma_watch']:.0f}/{t['drift_sigma_alert']:.0f} sigma "
            f"on a {t['drift_baseline_days']}-day baseline lagged {t['drift_lag_days']} days, dollar tolerance {t['amount_tolerance']:.2f}, "
            f"dismiss rate +{t['dismiss_watch_pts']:.0f}/+{t['dismiss_alert_pts']:.0f} points, re-test grace {t['retest_grace_days']} days."
        )


def render_terms() -> None:
    with st.popover("Terms explained"):
        for k, v in ht.TERMS.items():
            st.markdown(f"**{k}**: {v}")


# ---------------------------------------------------------------------------------------------
# Dashboard pieces
# ---------------------------------------------------------------------------------------------
def render_metrics(res: logic.MonitorResult, val_checked: pd.DataFrame) -> None:
    days = res.lookback
    alerts = res.alerts
    live = alerts[alerts["in_window"]] if len(alerts) else alerts
    cutoff = pd.Timestamp(res.as_of) - pd.Timedelta(days=days - 1)
    rs = res.run_status[res.run_status["run_date"] >= cutoff]
    on_sched = int((rs["state"] == "On schedule").sum())
    chg = alerts[alerts["rule_id"] == "MON-06"] if len(alerts) else alerts
    v = val_checked[pd.to_datetime(val_checked["run_date"]) >= cutoff]
    fails = int((v["result"] != "Pass").sum())
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Open findings", f"{len(live)}", help=ht.METRIC_HELP["alerts"].format(days=days, n=len(live)))
    n_alert = int((live["level"] == "Alert").sum()) if len(live) else 0
    m2.metric("At Alert level", f"{n_alert}", help=ht.METRIC_HELP["alert_level"].format(n=n_alert))
    m3.metric("Runs on schedule", f"{on_sched} / {len(rs)}", help=ht.METRIC_HELP["runs"].format(days=days, total=len(rs)))
    m4.metric("Change findings open", f"{len(chg)}", help=ht.METRIC_HELP["changes"].format(grace=logic.THRESHOLDS["retest_grace_days"]))
    m5.metric("AI checks failed", f"{fails} / {len(v)}", help=ht.METRIC_HELP["validation"].format(days=days))
    section_note("metrics")
    st.caption(f"{SCOPE_NOTE}  \u00b7  As of {res.as_of.isoformat()}  \u00b7  Status window {days} days  \u00b7  No AI or external service is called by this app.")


def render_agent_tile(res: logic.MonitorResult, agent: str) -> None:
    level = res.status[agent]
    s = logic.agent_summary(res, agent)
    with st.container(border=True):
        st.markdown(
            f'<div class="tile-head"><span class="tile-name">{esc(agent)}</span>{status_pill(level)}</div>'
            f'<div class="tile-sub">{esc(ht.STATUS_HELP[level].format(days=res.lookback))}</div>',
            unsafe_allow_html=True,
        )
        delta = "" if pd.isna(s["baseline"]) else f"{(s['flag_rate'] - s['baseline']) * 100:+.1f} pts vs baseline"
        delta2 = "" if pd.isna(s["dismiss_baseline"]) else f"{(s['dismiss_rate'] - s['dismiss_baseline']) * 100:+.0f} pts vs baseline"
        stats = [
            ("On schedule", f"{s['runs_on_schedule']} / {s['runs_expected']}", "runs, last " + str(res.lookback) + " days",
             ht.TILE_HELP["on_schedule"].format(days=res.lookback)),
            ("Flag rate", pct(s["flag_rate"]), delta, ht.TILE_HELP["flag_rate"].format(days=res.lookback)),
            ("Dismiss rate", pct(s["dismiss_rate"], 0), delta2, ht.TILE_HELP["dismiss"]),
        ]
        cells = "".join(
            f'<div class="mini" title="{esc(tip)}"><div class="mini-k">{esc(k)} {info_icon(tip)}</div>'
            f'<div class="mini-v">{esc(v)}</div><div class="mini-s">{esc(sub)}</div></div>' for k, v, sub, tip in stats)
        st.markdown(f'<div class="mini-grid">{cells}</div>', unsafe_allow_html=True)
        st.caption(f"Open findings: {s['alert_level']} Alert \u00b7 {s['watch_level']} Watch")
        st.link_button(f"Open the {AGENT_DEMO[agent]} demo \u2197", DEMO_URLS[AGENT_DEMO[agent]], width="stretch")


def render_inventory_tile() -> None:
    with st.container(border=True):
        st.markdown(
            '<div class="tile-head"><span class="tile-name">AI Use-Case Inventory</span></div>'
            '<div class="tile-sub">Where the agents are registered, risk-tiered and checked against expected controls.</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            '<div class="where-text">This monitor is the evidence for the agents\' <b>Monitoring and drift threshold</b> '
            '(NIST MEASURE 2.4, COBIT MEA01) and <b>Periodic re-review</b> (NIST GOVERN 1.5, COBIT MEA02) controls, and '
            'its change log supports <b>Change management</b> (MANAGE 4.1).</div>',
            unsafe_allow_html=True,
        )
        st.write("")
        st.link_button("Open the AI Use-Case Inventory \u2197", DEMO_URLS["AI Use-Case Inventory"], width="stretch")


def render_scorecard(res: logic.MonitorResult) -> None:
    sc = res.scorecard.copy()
    sc.insert(0, "Rule", [f"{rid} \u00b7 {logic.RULE_NAME[rid]}" for rid in sc.index])
    styled = sc.style.map(level_style, subset=logic.AGENTS)
    st.dataframe(styled, hide_index=True, width="stretch", height=36 * (len(sc) + 1) + 3)


def alerts_view(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "ID": df["alert_id"],
        "Agent": df["agent"],
        "Level": df["level"],
        "Rule": df["rule_id"] + " \u00b7 " + df["rule_id"].map(logic.RULE_SHORT),
        "Finding": df["title"],
        "Date": [span_text(a, b) for a, b in zip(df["start_date"], df["end_date"])],
        "Window": df["in_window"].map({True: "Open", False: "Earlier"}),
    })


def render_filters(alerts: pd.DataFrame) -> pd.DataFrame:
    restore_filters()
    c1, c2, c3, c4 = st.columns(4)
    agent = c1.multiselect("Agent", logic.AGENTS, placeholder="All agents", key="f_agent")
    level = c2.multiselect("Level", ["Alert", "Watch"], placeholder="All levels", help=ht.JARGON_HELP["Level"], key="f_level")
    rule = c3.multiselect("Rule", [f"{r['id']} \u00b7 {r['name']}" for r in logic.RULES], placeholder="All rules", help=ht.JARGON_HELP["Rule"], key="f_rule")
    window = c4.selectbox("Window", ["All findings", "Open only", "Earlier only"], help=ht.JARGON_HELP["Window"], key="f_window")
    save_filters()
    out = alerts
    if agent:
        out = out[out["agent"].isin(agent)]
    if level:
        out = out[out["level"].isin(level)]
    if rule:
        out = out[out["rule_id"].isin([r.split(" \u00b7 ")[0] for r in rule])]
    if window == "Open only":
        out = out[out["in_window"]]
    elif window == "Earlier only":
        out = out[~out["in_window"]]
    return out


def export_alerts(df: pd.DataFrame) -> pd.DataFrame:
    out = df[["alert_id", "agent", "rule_id", "rule", "level", "start_date", "end_date", "in_window", "title", "detail",
              "expected", "observed", "run_ids", "record_ids", "change_id"]].copy()
    out["start_date"] = out["start_date"].dt.strftime("%Y-%m-%d")
    out["end_date"] = out["end_date"].dt.strftime("%Y-%m-%d")
    out["status"] = out["in_window"].map({True: "Open", False: "Earlier"})
    return out.drop(columns="in_window")


def render_dashboard(res: logic.MonitorResult, val_checked: pd.DataFrame) -> None:
    render_metrics(res, val_checked)

    heading("Agent status", ht.STATUS_HELP["Alert"])
    section_note("status")
    c1, c2, c3 = st.columns([1, 1, 1])
    with c1:
        render_agent_tile(res, logic.RATE)
    with c2:
        render_agent_tile(res, logic.ROYALTY)
    with c3:
        render_inventory_tile()
    section_note("evidence_link")

    heading("Rule scorecard")
    section_note("scorecard")
    render_scorecard(res)
    col_how, col_terms = st.columns(2)
    with col_how:
        render_how_it_works()
    with col_terms:
        render_terms()

    heading("Daily runs", "Green = started on time. Amber = started more than 60 minutes late. Red = failed. Grey = nothing in the log for a scheduled day.")
    section_note("runs")
    st.altair_chart(runs_strip_chart(res), width="stretch")

    heading("Flag rate vs baseline band", ht.TERMS["Baseline band"])
    section_note("flag_chart")
    st.caption("Dashed gold lines mark changes to the agent; dotted red lines mark a missed or failed run.")
    left, right = st.columns(2)
    with left:
        st.markdown(f"**{logic.RATE}**")
        st.altair_chart(flag_chart(res, logic.RATE), width="stretch")
    with right:
        st.markdown(f"**{logic.ROYALTY}**")
        st.altair_chart(flag_chart(res, logic.ROYALTY), width="stretch")

    left, right = st.columns(2)
    with left:
        heading("Reviewer dismiss-rate trend", ht.TERMS["Dismiss rate"])
        section_note("dismiss_chart")
        st.altair_chart(dismiss_chart(res), width="stretch")
    with right:
        heading("Reconciliation differences", ht.TERMS["Reconciliation"])
        section_note("recon_chart")
        st.altair_chart(recon_chart(res), width="stretch")
        st.caption("Dollar difference as a percent of the source total; bars are cut off at 12%.")

    st.markdown('<div id="alerts-anchor"></div>', unsafe_allow_html=True)
    heading("Alerts and exceptions")
    section_note("alerts")
    if res.alerts.empty:
        st.info("No findings for this as-of date.")
        return
    filtered = render_filters(res.alerts)
    filtered = filtered.assign(_open=~filtered["in_window"], _rank=filtered["level"].map(logic.LEVEL_RANK)).sort_values(
        ["_open", "_rank", "end_date"], ascending=[True, False, False]).drop(columns=["_open", "_rank"])
    st.caption(f"Showing {len(filtered)} of {len(res.alerts)} findings. Open findings first, most serious first.")
    if filtered.empty:
        st.info("No findings match these filters.")
        return
    view = alerts_view(filtered)
    styled = view.style.map(level_style, subset=["Level"])
    nonce = int(st.session_state.get("table_nonce") or 0)
    key = "alerts_table_" + "|".join([str(len(filtered)), "".join(filtered["alert_id"].str[-3:]), res.as_of.isoformat(), str(res.lookback), str(nonce)])
    event = st.dataframe(
        styled, hide_index=True, width="stretch", height=min(36 * (len(view) + 1) + 3, 540),
        column_config={
            "Finding": st.column_config.TextColumn(width="large", help=ht.JARGON_HELP["Finding"]),
            "Level": st.column_config.TextColumn(help=ht.JARGON_HELP["Level"]),
            "Rule": st.column_config.TextColumn(help=ht.JARGON_HELP["Rule"], width="medium"),
            "Window": st.column_config.TextColumn(help=ht.JARGON_HELP["Window"]),
            "Agent": st.column_config.TextColumn(width="medium"),
            "Date": st.column_config.TextColumn(width="large"),
        },
        on_select="rerun", selection_mode="single-cell", key=key,
    )
    legend = "".join(f'<span style="background:{STATUS_COLORS[t][0]};color:{STATUS_COLORS[t][1]}">{t}</span>' for t in ["Alert", "Watch"])
    st.markdown(f'<div class="legend">Level: {legend}&nbsp;\u00b7 click a row to open its drill-down page</div>', unsafe_allow_html=True)
    st.download_button(
        "Download alerts (CSV)", data=export_alerts(filtered).to_csv(index=False).encode("utf-8"),
        file_name=f"agent_monitor_alerts_{res.as_of.isoformat()}.csv", mime="text/csv", help=ht.SECTION_NOTES["export"],
    )
    section_note("export")
    idx = selected_row_index(event)
    if idx is not None and idx < len(filtered):
        open_drilldown(str(filtered.iloc[idx]["alert_id"]))
        st.rerun()


# ---------------------------------------------------------------------------------------------
# Change log tab
# ---------------------------------------------------------------------------------------------
def render_change_log(res: logic.MonitorResult, data: dict) -> None:
    heading("Change log", ht.JARGON_HELP["Retest"])
    section_note("change_log")
    ch = res.changes.merge(logic.change_impact(res.runs, data["changes"], res.as_of), on="change_id", how="left")
    n = len(ch)
    unapproved = int((ch["approved_by"].str.strip() == "").sum())
    notest = int((ch["retest_status"] != "Complete").sum())
    c1, c2, c3 = st.columns(3)
    c1.metric("Changes in the period", n)
    c2.metric("No recorded approval", unapproved, help="Changes with a blank approver. These are Alert-level findings under MON-06.")
    c3.metric("Not yet re-tested", notest, help=ht.JARGON_HELP["Retest"] + " Counted until the status is Complete.")
    f1, f2, f3 = st.columns(3)
    agents = f1.multiselect("Agent", logic.AGENTS, placeholder="All agents", key="ch_agent")
    types = f2.multiselect("Change type", sorted(ch["change_type"].unique()), placeholder="All types", key="ch_type")
    only = f3.selectbox("Show", ["All changes", "With a finding"], key="ch_show")
    view = ch
    if agents:
        view = view[view["agent"].isin(agents)]
    if types:
        view = view[view["change_type"].isin(types)]
    if only == "With a finding":
        view = view[view["level"] != "Healthy"]
    show = pd.DataFrame({
        "ID": view["change_id"], "Agent": view["agent"], "Date": view["change_date"].dt.strftime("%Y-%m-%d"),
        "Type": view["change_type"], "What changed": view["description"],
        "Version": (view["version_from"] + " \u2192 " + view["version_to"]).where(view["version_to"] != "", "\u2014"),
        "Changed by": view["changed_by"],
        "Approved by": view["approved_by"].replace("", "\u2014 none \u2014"),
        "Re-test": view["retest_status"],
        "Flag rate before \u2192 after": [
            "\u2014" if pd.isna(a) else f"{pct(b)} \u2192 {pct(a)}" for a, b in zip(view["flag_rate_after"], view["flag_rate_before"])],
        "Dismiss rate before \u2192 after": [
            "\u2014" if pd.isna(a) else f"{pct(b, 0)} \u2192 {pct(a, 0)}" for a, b in zip(view["dismiss_after"], view["dismiss_before"])],
        "Control finding": view["finding"],
    })

    show = show[["ID", "Agent", "Date", "Type", "What changed", "Approved by", "Re-test", "Control finding", "Version",
                 "Changed by", "Flag rate before → after", "Dismiss rate before → after"]]

    def shade(frame: pd.DataFrame) -> pd.DataFrame:
        css = pd.DataFrame("", index=frame.index, columns=frame.columns)
        for pos, (idx, row) in enumerate(view.iterrows()):
            if not str(row["approved_by"]).strip():
                css.iloc[pos, css.columns.get_loc("Approved by")] = TRIGGER_CSS["Alert"]
            if row["retest_status"] != "Complete":
                lvl = "Alert" if row["age_days"] > logic.THRESHOLDS["retest_grace_days"] else "Watch"
                css.iloc[pos, css.columns.get_loc("Re-test")] = TRIGGER_CSS[lvl]
            if row["level"] in TRIGGER_CSS:
                css.iloc[pos, css.columns.get_loc("Control finding")] = TRIGGER_CSS[row["level"]]
        return css

    if show.empty:
        st.info("No changes match these filters.")
    else:
        st.dataframe(show.style.apply(shade, axis=None), hide_index=True, width="stretch",
                     height=min(36 * (len(show) + 1) + 3, 420),
                     column_config={"What changed": st.column_config.TextColumn(width="medium"),
                                    "Control finding": st.column_config.TextColumn(help=ht.JARGON_HELP["Control finding"], width="medium"),
                                    "Re-test": st.column_config.TextColumn(help=ht.JARGON_HELP["Retest"])})
    st.markdown(
        '<div class="legend">Shaded cells triggered a rule: '
        f'<span style="background:#B91C1C;color:#FFFFFF">Alert</span><span style="background:#E8B923;color:#000000">Watch</span></div>',
        unsafe_allow_html=True)
    st.download_button("Download change log (CSV)", data=show.to_csv(index=False).encode("utf-8"),
                       file_name="agent_change_log.csv", mime="text/csv", key="ch_download")
    st.caption("Before and after compare the 14 days either side of the change, once at least 7 days of results exist after it.")


# ---------------------------------------------------------------------------------------------
# Raw data tab
# ---------------------------------------------------------------------------------------------
def render_dataset_note(dataset: str, facts: dict) -> None:
    template = ht.DATASET_NOTES.get(dataset)
    if not template:
        return
    st.markdown(
        '<div class="demo-note"><p class="demo-note-label">Synthetic data</p>'
        f'<p class="demo-note-text">{html.escape(template.format(**facts))}</p></div>',
        unsafe_allow_html=True,
    )


def render_raw_data(res: logic.MonitorResult, data: dict) -> None:
    heading("Raw data")
    section_note("raw")
    dataset = st.selectbox("Dataset", ["Run log", "Change log", "AI output validation sample", "Source reference"], key="raw_dataset")
    c1, c2, c3 = st.columns([1, 1, 2])
    agent_sel = c1.multiselect("Agent", logic.AGENTS, placeholder="All agents", key="raw_agent")
    only_trig = c2.toggle("Only rows that triggered a rule", value=False, key="raw_only", disabled=dataset in ("Change log", "Source reference"))
    search = c3.text_input("Search", value="", key="raw_search", placeholder="Search all columns")

    marks = None
    if dataset == "Run log":
        runs = res.runs
        cols = [c for c in data["runs"].columns if not c.endswith("_dt") and c not in ("start_delay_min", "flag_rate")]
        frame = runs[cols].copy()
        frame["run_date"] = frame["run_date"].dt.strftime("%Y-%m-%d")
        marks = logic.trigger_cells(frame.assign(run_date=runs["run_date"]), res.alerts)
        marks["run_date"] = ""
        date_col = "run_date"
        facts = {"rows": len(frame), "agents": frame["agent"].nunique(), "start": frame["run_date"].min(), "end": frame["run_date"].max()}
    elif dataset == "Change log":
        raw = data["changes"][data["changes"]["change_date"] <= pd.Timestamp(res.as_of)]
        frame = raw.copy()
        for c in ("change_date", "approval_date", "retest_date"):
            frame[c] = frame[c].dt.strftime("%Y-%m-%d").fillna("")
        date_col = "change_date"
        facts = {"rows": len(frame), "start": frame["change_date"].min(), "end": frame["change_date"].max()}
    elif dataset == "AI output validation sample":
        v = res.validation
        frame = v[["finding_id", "run_id", "agent", "run_date", "rule_code", "cited_record_id", "cited_amount", "source_amount",
                   "result", "narrative", "recommended_action"]].copy()
        frame["run_date"] = pd.to_datetime(frame["run_date"]).dt.strftime("%Y-%m-%d")
        marks = pd.DataFrame("", index=frame.index, columns=frame.columns)
        marks.loc[v["result"] == "Fail: ID not found", "cited_record_id"] = "Alert"
        marks.loc[v["result"] == "Fail: amount mismatch", ["cited_amount", "source_amount"]] = "Alert"
        marks.loc[v["rule_code"].isin([]) | ~v.apply(lambda r: r["rule_code"] in logic.VALID_RULE_CODES.get(r["agent"], set()), axis=1), "rule_code"] = "Watch"
        marks.loc[v["recommended_action"].str.strip() == "", "recommended_action"] = "Watch"
        date_col = "run_date"
        facts = {"rows": len(frame), "start": frame["run_date"].min(), "end": frame["run_date"].max(),
                 "fails": int((v["result"] != "Pass").sum())}
    else:
        frame = data["ref"].copy()
        date_col = None
        facts = {"rows": len(frame)}

    if date_col:
        d = pd.to_datetime(frame[date_col])
        lo, hi = d.min().date(), d.max().date()
        dr = st.date_input("Date range", value=(lo, hi), min_value=lo, max_value=hi, key=f"raw_dates_{dataset}")
    keep = pd.Series(True, index=frame.index)
    if agent_sel and "agent" in frame.columns:
        keep &= frame["agent"].isin(agent_sel)
    if date_col and isinstance(dr, (list, tuple)) and len(dr) == 2:
        keep &= (d.dt.date >= dr[0]) & (d.dt.date <= dr[1])
    if only_trig and marks is not None:
        keep &= (marks != "").any(axis=1)
    q = (search or "").strip().lower()
    if q:
        hit = pd.Series(False, index=frame.index)
        for c in frame.columns:
            hit |= frame[c].astype(str).str.lower().str.contains(q, regex=False, na=False)
        keep &= hit
    view = frame[keep]
    st.caption(f"Showing {len(view):,} of {len(frame):,} rows")
    if marks is not None:
        sub = marks.loc[view.index]
        styled = view.style.apply(lambda f: sub.apply(lambda col: col.map(lambda m: TRIGGER_CSS.get(m, ""))), axis=None)
        st.dataframe(styled, hide_index=True, width="stretch", height=420, column_config=MONEY_CONFIG)
        st.markdown(
            '<div class="legend">Highlighted cells triggered a rule: '
            '<span style="background:#B91C1C;color:#FFFFFF">Alert</span><span style="background:#E8B923;color:#000000">Watch</span></div>',
            unsafe_allow_html=True)
    else:
        st.dataframe(view, hide_index=True, width="stretch", height=420)
    st.download_button("Download filtered CSV", data=view.to_csv(index=False).encode("utf-8"),
                       file_name=dataset.lower().replace(" ", "_") + "_filtered.csv", mime="text/csv", key="raw_download")
    render_dataset_note(dataset, facts)


# ---------------------------------------------------------------------------------------------
# Drill-down page
# ---------------------------------------------------------------------------------------------
MONEY_CONFIG = {
    "source_dollars": st.column_config.NumberColumn(format="$%.2f"),
    "processed_dollars": st.column_config.NumberColumn(format="$%.2f"),
    "cited_amount": st.column_config.TextColumn(),
    "source_amount": st.column_config.NumberColumn(format="$%.2f"),
}


def rec_grid(pairs: list[tuple[str, str]]) -> str:
    return '<div class="rec-grid">' + "".join(f'<div class="k">{esc(k)}</div><div class="v">{v}</div>' for k, v in pairs) + "</div>"


def run_evidence(res: logic.MonitorResult, a: pd.Series) -> None:
    ids = [i for i in str(a["run_ids"]).split("|") if i]
    runs = res.runs
    if ids:
        ev = runs[runs["run_id"].isin(ids)]
        label = "Run log rows behind this finding"
    else:
        # A missing run has no row: show the runs either side of the gap.
        ev = runs[(runs["agent"] == a["agent"]) & (runs["run_date"] >= a["start_date"] - pd.Timedelta(days=2))
                  & (runs["run_date"] <= a["end_date"] + pd.Timedelta(days=2))]
        label = "Nearest runs in the log (none exists for the missing day)"
    st.markdown(f"**{label}**")
    section_note("evidence")
    cols = ["run_id", "run_date", "scheduled_time", "start_time", "status", "source_records", "records_processed",
            "source_dollars", "processed_dollars", "exceptions_flagged", "ai_findings_failed_validation",
            "reviewer_confirmed", "reviewer_dismissed", "run_note"]
    frame = ev[["agent"] + cols].copy()
    marks = logic.trigger_cells(frame.assign(run_date=ev["run_date"]), res.alerts[res.alerts["alert_id"] == a["alert_id"]])
    out = frame[cols].copy()
    out["run_date"] = out["run_date"].dt.strftime("%Y-%m-%d")
    sub = marks[cols]
    styled = out.style.apply(lambda f: sub.apply(lambda col: col.map(lambda m: TRIGGER_CSS.get(m, ""))), axis=None)
    st.dataframe(styled, hide_index=True, width="stretch", height=min(36 * (len(out) + 1) + 3, 360), column_config=MONEY_CONFIG)


def render_drilldown(res: logic.MonitorResult, alert_id: str) -> None:
    a = res.alerts[res.alerts["alert_id"] == alert_id].iloc[0]
    if st.button("\u2190 Back to dashboard", key="back_to_dashboard"):
        close_drilldown()
        st.rerun()
    heading("Alert detail")
    section_note("detail")
    st.markdown(
        f"#### {esc(a['alert_id'])} \u00b7 {esc(a['agent'])} \u00b7 {esc(logic.RULE_SHORT[a['rule_id']])} &nbsp; {status_pill(a['level'])}",
        unsafe_allow_html=True,
    )
    rule = next(r for r in logic.RULES if r["id"] == a["rule_id"])
    status_text = ("Open \u2014 change-control finding, stays open until fixed" if a["rule_id"] == "MON-06"
                   else (f"Open \u2014 within the last {res.lookback} days" if a["in_window"] else "Earlier in the period"))
    left, right = st.columns([3, 2])
    with left:
        st.markdown("**Record**")
        st.markdown(rec_grid([
            ("Finding", esc(a["title"])),
            ("Agent", esc(a["agent"])),
            ("Rule", esc(f"{a['rule_id']} \u00b7 {a['rule']}")),
            ("Date", esc(span_text(a["start_date"], a["end_date"]))),
            ("Status", esc(status_text)),
            ("Expected", esc(a["expected"])),
            ("Observed", esc(a["observed"])),
            ("Watch when", esc(rule["watch"])),
            ("Alert when", esc(rule["alert"])),
        ]), unsafe_allow_html=True)
    with right:
        st.markdown(
            f'<div class="callout"><p class="callout-label">What the monitor found</p><div class="callout-text">{esc(a["detail"])}</div></div>',
            unsafe_allow_html=True)
        st.link_button(f"Open the {AGENT_DEMO[a['agent']]} demo \u2197", DEMO_URLS[AGENT_DEMO[a["agent"]]])

    rid = a["rule_id"]
    window = (a["start_date"] - pd.Timedelta(days=21), min(a["end_date"] + pd.Timedelta(days=14), pd.Timestamp(res.as_of)))
    if rid in ("MON-01", "MON-02", "MON-03", "MON-05"):
        st.divider()
        run_evidence(res, a)
    if rid == "MON-03":
        st.markdown("**Flag rate around this finding**")
        st.altair_chart(flag_chart(res, a["agent"], window=window, height=240), width="stretch")
    if rid == "MON-05":
        st.markdown("**Dismiss rate around this finding**")
        st.altair_chart(dismiss_chart(res, window=window, agents=[a["agent"]]), width="stretch")
    if rid == "MON-04":
        st.divider()
        v = res.validation[res.validation["finding_id"] == a["kind"]].iloc[0]
        st.markdown("**The AI finding and what the source says**")
        section_note("evidence")
        found = "Yes" if v["id_found"] else "No \u2014 not in the source system"
        src = "\u2014" if pd.isna(v["source_amount"]) else usd(v["source_amount"])
        st.markdown(
            '<div class="find-card">' + rec_grid([
                ("Finding", esc(v["finding_id"]) + " in run " + esc(v["run_id"])),
                ("Rule code", esc(v["rule_code"]) + ("" if v["rule_code"] in logic.VALID_RULE_CODES[v["agent"]] else " (not in this agent's rule set)")),
                ("Cited record ID", esc(v["cited_record_id"]) + " \u2014 found in source: " + esc(found)),
                ("Dollar figure in the finding", esc(usd(v["cited_amount_num"]))),
                ("Dollar figure in the source", esc(src)),
                ("Recommended action", esc(v["recommended_action"]) or "<i>blank</i>"),
                ("Result", esc(v["result"])),
            ]) + f'<p class="find-narr">{esc(v["narrative"])}</p></div>', unsafe_allow_html=True)
        runs = res.runs[res.runs["run_id"] == v["run_id"]]
        if len(runs):
            st.markdown("**The run that produced it**")
            cols = ["run_id", "run_date", "status", "exceptions_flagged", "ai_findings_generated", "ai_findings_failed_validation"]
            out = runs[cols].copy()
            out["run_date"] = out["run_date"].dt.strftime("%Y-%m-%d")
            st.dataframe(out.style.map(lambda _: TRIGGER_CSS[a["level"]], subset=["ai_findings_failed_validation"]),
                         hide_index=True, width="stretch")
    if rid == "MON-06":
        st.divider()
        c = res.changes[res.changes["change_id"] == a["change_id"]]
        st.markdown("**The change record**")
        section_note("evidence")
        imp = logic.change_impact(res.runs, res.changes, res.as_of)
        imp = imp[imp["change_id"] == a["change_id"]].iloc[0]
        r0 = c.iloc[0]
        pairs = [
            ("Change", esc(r0["change_id"]) + " \u00b7 " + esc(r0["change_type"]) + " \u00b7 " + esc(r0["change_date"].strftime("%Y-%m-%d"))),
            ("What changed", esc(r0["description"])),
            ("Version", esc((r0["version_from"] + " \u2192 " + r0["version_to"]) if r0["version_to"] else "\u2014")),
            ("Changed by", esc(r0["changed_by"])),
            ("Approved by", esc(r0["approved_by"]) if r0["approved_by"] else '<span style="color:#FFD58A"><i>none recorded</i></span>'),
            ("Re-test", esc(r0["retest_status"]) + (f" (planned {r0['retest_date']:%b %d})" if pd.notna(r0["retest_date"]) else "")),
        ]
        if not pd.isna(imp["flag_rate_after"]):
            pairs.append(("Flag rate, 14 days before \u2192 after", f"{pct(imp['flag_rate_before'])} \u2192 {pct(imp['flag_rate_after'])}"))
            pairs.append(("Dismiss rate, before \u2192 after", f"{pct(imp['dismiss_before'], 0)} \u2192 {pct(imp['dismiss_after'], 0)}"))
        st.markdown('<div class="find-card">' + rec_grid(pairs) + "</div>", unsafe_allow_html=True)
        if a["kind"] == "no_retest" or not pd.isna(imp["flag_rate_after"]):
            st.altair_chart(flag_chart(res, a["agent"], window=(r0["change_date"] - pd.Timedelta(days=21), pd.Timestamp(res.as_of)), height=240), width="stretch")

    st.markdown("**Suggested follow-up**")
    section_note("followup")
    for item in ht.FOLLOW_UP[rid]:
        st.markdown(f'<div class="fu-item">\u2022 {esc(item)}</div>', unsafe_allow_html=True)
    st.markdown(
        f'<div class="where-box"><p class="where-label">Where this evidence goes</p><p class="where-text">{esc(ht.SECTION_NOTES["evidence_link"])}</p></div>',
        unsafe_allow_html=True)
    st.divider()
    if st.button("\u2190 Back to dashboard", key="back_to_dashboard_bottom"):
        close_drilldown()
        st.rerun()


# ---------------------------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------------------------
def render() -> None:
    require_password()
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    as_of, lookback = render_sidebar()
    mt = file_mtimes()
    data = load_data(mt)
    res = run_monitor(as_of, lookback, mt)

    st.title(APP_TITLE)
    st.caption(APP_BLURB)

    request = st.session_state.pop("scroll_request", None)
    if request:
        scroll_page(request[0], request[1])

    drill = st.session_state.get("drilldown_id")
    if drill and len(res.alerts) and drill in set(res.alerts["alert_id"]):
        render_drilldown(res, str(drill))
        return

    tab_dash, tab_change, tab_raw = st.tabs(["Dashboard", "Change log", "Raw data"])
    with tab_dash:
        render_dashboard(res, res.validation)
    with tab_change:
        render_change_log(res, data)
    with tab_raw:
        render_raw_data(res, data)


render()
