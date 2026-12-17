#!/usr/bin/env python3
"""Streamlit view for the royalty-exception audit agent (separate app from the rate-override demo).

Run from the repository root:   streamlit run royalty_demo/app.py
or from this folder:            streamlit run app.py

The "audit agent" is a re-runnable routine: pull the data, apply the control tests, optionally
call an AI model for ranking/summary, produce a lead sheet, hand it to a reviewer. It can be run on
demand here or scheduled (for example monthly) with run_agent.py --period YYYY-MM.
All paths are relative to this file so the app works locally and on Streamlit Community Cloud.

Layout (kept identical to the rate-override app): title and one-line description, compact
metrics, rules-fired chart, ranked exceptions table (click a row for the detail dialog),
downloads, then secondary content (raw data tab, control tests, full detail fields, AI note).
"""

from __future__ import annotations

import json
import html
import math
import os
import re
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# A redeploy reruns this script inside a live process. Drop any cached copies of the
# local helper modules so the imports below load the files from this commit.
for _name in ("flag_exceptions", "generate_data", "llm_rank", "run_agent", "live_ai_limits"):
    sys.modules.pop(_name, None)

import generate_data  # noqa: E402
import llm_rank  # noqa: E402
import live_ai_limits  # noqa: E402
import run_agent  # noqa: E402
from run_agent import (  # noqa: E402
    HIGHLIGHT_HIGH,
    HIGHLIGHT_HIGH_TEXT,
    HIGHLIGHT_MODERATE,
    HIGHLIGHT_MODERATE_TEXT,
    TIER_HIGH,
    TIER_MODERATE,
    highlight_css,
    highlight_fields,
    highlight_text,
)

LEAD = ROOT / "lead_sheet.csv"
EXCEL = ROOT / "lead_sheet.xlsx"
META = ROOT / "run_meta.json"
RULES = ROOT / "rules.json"
FILES = {
    "Franchisee-reported revenue": ROOT / "franchisee_reported_revenue.csv",
    "CRS revenue": ROOT / "crs_revenue.csv",
    "Contract master": ROOT / "contract_master.csv",
}

APP_TITLE = "Royalty Audit Agent"
APP_BLURB = (
    "Compares franchisee-reported revenue and royalty with the central "
    "reservation system (CRS) and the contract master, ranks the exceptions, and prepares a "
    "lead sheet for reviewer follow-up."
)
SCOPE_NOTE = "Synthetic data only \u2014 no client data."
ACCENT = "#7C9CC4"
MODES = {"Demo notes (no AI call)": "mock", "Live AI model": "real", "Off": "off"}

st.set_page_config(page_title=APP_TITLE, page_icon="\U0001F3E8", layout="wide", initial_sidebar_state="collapsed")

# Shared look (the rate-override app carries the same block so each app stands alone).
PAGE_CSS = """
<style>
.block-container {padding-top: 2.4rem; padding-bottom: 3rem; max-width: 1500px;}
/* Scope heading tweaks to the main page so they do not cover the dialog close button. */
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


/* AI Results callout in the detail dialog (unscoped so it also applies there). */
.ai-summary {background: rgba(232,185,35,0.08); border-left: 3px solid #E8B923;
        border-radius: 0 6px 6px 0; padding: 0.75rem 1rem 0.85rem; margin: 0 0 1.05rem 0;}
.ai-summary-label {font-size: 0.72rem; font-weight: 600; letter-spacing: 0.06em;
        text-transform: uppercase; color: #E8B923; margin: 0 0 0.45rem 0;}
.ai-summary-field {display: flex; gap: 0.6rem; align-items: baseline; margin: 0.28rem 0 0 0;}
.ai-summary-field-label {font-size: 0.82rem; font-weight: 600; color: #D1D5DB;
        min-width: 4.4rem; flex-shrink: 0;}
.ai-summary-rank-value {font-size: 1.5rem; font-weight: 700; line-height: 1.15;
        color: #F3F4F6; letter-spacing: -0.02em;}
.ai-summary-rank-of {font-weight: 600; font-size: 1.05rem; color: #D1D5DB; letter-spacing: 0;}
.ai-summary-text {font-size: 0.95rem; line-height: 1.45; color: #F3F4F6; margin: 0;}
.ai-summary-caption {font-size: 0.75rem; color: #9CA3AF; margin: 0;}
.ai-summary-footer {display: flex; justify-content: space-between; align-items: flex-end;
        gap: 0.75rem; margin-top: 0.55rem;}
.ai-generated {margin-left: auto; font-size: 0.72rem; color: #9CA3AF; white-space: nowrap;
        display: inline-flex; align-items: center; gap: 0.2rem;}
.ai-generated-info {cursor: help; font-size: 0.72rem; line-height: 1;}
/* Vega/Altair tooltips: keep the key label at the top of a multi-line value. */
#vg-tooltip-element td.key,
#vg-tooltip-element tr td:first-child {vertical-align: top;}
/* Dataset note at the bottom of the Raw data tab (presenter crib for the source system). */
.demo-note {background: rgba(124,156,196,0.07); border: 1px solid rgba(124,156,196,0.30);
        border-left: 3px solid #7C9CC4; border-radius: 0 6px 6px 0;
        padding: 0.6rem 0.95rem 0.7rem; margin: 1.1rem 0 0.2rem 0;}
.demo-note-label {display: inline-block; font-size: 0.68rem; font-weight: 600; letter-spacing: 0.07em;
        text-transform: uppercase; color: #7C9CC4; border: 1px solid rgba(124,156,196,0.45);
        border-radius: 999px; padding: 0.02rem 0.55rem; margin: 0 0 0.4rem 0;}
.demo-note-text {font-size: 0.86rem; line-height: 1.5; color: #C9D1D9; margin: 0;}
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
.ai-summary {padding: 0.6rem 0.8rem 0.7rem;}
.ai-summary-field {flex-direction: column; gap: 0.05rem; margin-top: 0.4rem;}
.ai-summary-footer {flex-wrap: wrap;}
.ai-summary-text {font-size: 0.9rem; overflow-wrap: anywhere;}
.demo-note {padding: 0.55rem 0.75rem 0.65rem;}
}
</style>
"""


def _secret(name: str) -> str | None:
    try:
        value = st.secrets.get(name)
    except Exception:
        return None
    text = str(value).strip() if value is not None else ""
    return text or None


def _limit_setting(name: str, default: int) -> int:
    return live_ai_limits.parse_limit(_secret(name) or os.environ.get(name), default)


def claim_live_ai_run() -> bool:
    """Consume one live-AI slot if the session and daily caps allow it."""
    session_limit = _limit_setting("LIVE_AI_SESSION_LIMIT", live_ai_limits.DEFAULT_SESSION_LIMIT)
    daily_limit = _limit_setting("LIVE_AI_DAILY_LIMIT", live_ai_limits.DEFAULT_DAILY_LIMIT)
    used = int(st.session_state.get("live_ai_run_count") or 0)
    if live_ai_limits.session_limit_reached(used, session_limit):
        return False
    if not live_ai_limits.try_claim_daily(ROOT / "logs", daily_limit):
        return False
    st.session_state["live_ai_run_count"] = used + 1
    return True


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


def ensure_data(force: bool = False) -> None:
    if force or not FILES["CRS revenue"].exists():
        generate_data.generate(ROOT)
        run_agent.run(data_dir=ROOT, llm="off", preserve_ai=False)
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


def model_name() -> str:
    return _secret("XAI_MODEL") or os.environ.get("XAI_MODEL") or llm_rank.DEFAULT_MODEL


def context_status(out: dict) -> str:
    """Short suffix describing the second (context-note) AI step for the status line."""
    n = int(out.get("context_applied") or 0)
    if not n:
        return ""
    return {
        "live": f"; {n} context notes",
        "demo": f"; {n} demo context notes",
    }.get(out.get("context_mode"), f"; {n} context notes from saved facts")


def run_agent_now(period: str | None, choice: str) -> str:
    """Run the agent. Never raises; returns a one-line status."""
    available, key, _ = key_available()
    prefix = ""
    mode = MODES[choice]
    if mode == "real" and not available:
        mode, prefix = "mock", "No AI key available, so demo notes were used. "
    limit_hit = False
    if mode == "real" and not claim_live_ai_run():
        mode = "off"
        limit_hit = True
    try:
        res = run_agent.run(
            data_dir=ROOT,
            period=period,
            llm=mode,
            api_key=key if mode == "real" else None,
            model=_secret("XAI_MODEL") or os.environ.get("XAI_MODEL"),
        )
    except Exception as exc:  # keep the app usable whatever happens
        return "Agent run failed; previous results kept."
    m, llm = res["meta"], res["llm"]
    text = (
        f"{prefix}Agent run complete: {m['in_scope']} property-periods tested"
        f"{' for ' + period if period else ''}, {len(res['flagged'])} exceptions."
    )
    if limit_hit:
        text += " " + live_ai_limits.LIMIT_STATUS
    elif llm:
        if llm.get("skipped_reason"):
            text += " AI step skipped (live model unavailable); previous AI notes kept."
        else:
            text += (
                f" AI notes added ({'live' if llm.get('mode') == 'real' else 'demo'}, {llm['applied']} items)"
                f"{context_status(llm)}."
            )
    elif mode == "off":
        text += " AI step off; previous AI notes kept for still-flagged items."
    return text


# ---------------------------------------------------------------------------
# Table styling and detail
# ---------------------------------------------------------------------------
TABLE_COLUMNS = [  # (field, header, pixel width)
    ("rank", "Rank ⓘ", 80),
    ("property_id", "Property", 72),
    ("period", "Period", 70),
    ("reported_revenue", "Reported", 76),
    ("crs_revenue", "CRS", 76),
    ("revenue_variance_pct", "Rev \u0394%", 58),
    ("nights_variance_pct", "Nights \u0394%", 68),
    ("royalty_variance_pct", "Royalty \u0394%", 76),
    ("marketing_variance_pct", "Mktg \u0394%", 64),
    ("history_change_pct", "Hist \u0394%", 64),
    ("submission_date", "Submitted", 88),
    ("days_late", "Days late", 66),
    ("est_royalty_exposure", "Exposure", 74),
    ("risk_score", "Score", 54),
    ("risk_tier", "Tier", 64),
    ("rules", "Rules", 130),
    ("context_badge", "Context \u24d8", 150),
]


RANK_HEADER_HELP = (
    "Priority order. Set by the AI model when it has run; otherwise by the rules risk score."
)


CONTEXT_HEADER_HELP = (
    "Repeat: this franchise was already flagged for the same exception type earlier in the last 6 months. "
    "Bottom quartile: on-time submission is in the portfolio's bottom quartile."
)


def lead_column_config(view: pd.DataFrame) -> dict:
    """Column labels, widths, and the Rank header tooltip for the exceptions table."""
    config = {}
    for field, label, width in TABLE_COLUMNS:
        if field not in view.columns:
            continue
        kwargs = {"width": width}
        if field == "rank":
            kwargs["help"] = RANK_HEADER_HELP
        elif field == "context_badge":
            kwargs["help"] = CONTEXT_HEADER_HELP
        config[field] = st.column_config.Column(label, **kwargs)
    return config


PCT_COLS = ["revenue_variance_pct", "nights_variance_pct", "royalty_variance_pct", "marketing_variance_pct", "history_change_pct"]
FORMATS = {
    "rank": "{:.0f}",
    "reported_revenue": "${:,.0f}",
    "crs_revenue": "${:,.0f}",
    "est_royalty_exposure": "${:,.0f}",
    "days_late": "{:.0f}",
    "risk_score": "{:.0f}",
    **{c: "{:+.1f}%" for c in PCT_COLS},
}


def md_safe(text: object) -> str:
    """Escape dollar signs so markdown does not treat amounts as LaTeX math."""
    return str(text if text is not None else "").replace("$", "\\$")


def prepare_table(view: pd.DataFrame, formats: dict, text_cols: tuple = ()) -> tuple[pd.DataFrame, dict]:
    """Return (view, formatters) with missing values shown as an em dash.

    Streamlit renders null cells as "None" even when a Styler supplies a display string, so
    nulls are swapped for inf (numbers) or "" (text) and the formatter prints the dash.
    """
    view = view.copy()
    formatters: dict = {}
    for col, fmt in formats.items():
        if col in view.columns:
            view[col] = pd.to_numeric(view[col], errors="coerce").fillna(float("inf"))
            formatters[col] = (lambda f: lambda v: "\u2014" if not math.isfinite(v) else f.format(v))(fmt)
    for col in text_cols:
        if col in view.columns:
            view[col] = view[col].fillna("").astype(str)
            formatters[col] = lambda v: v or "\u2014"
    return view, formatters


def rule_codes(rules_fired: object) -> list[str]:
    return [p for p in str(rules_fired or "").split("|") if p]


def style_trigger_cells(df: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Style frame: rule-triggering cells filled, black text so they read in dark mode."""
    styles = pd.DataFrame("", index=df.index, columns=df.columns)
    for idx, row in df.iterrows():
        for field, color in highlight_fields(row.get("rules_fired"), config).items():
            if field in styles.columns:
                styles.at[idx, field] = highlight_css(color)
    return styles


def tier_style(value: object) -> str:
    color = {"High": TIER_HIGH, "Medium": TIER_MODERATE}.get(str(value))
    return f"color: #{color}; font-weight: 600" if color else ""


def legend_html() -> str:
    return (
        '<div class="legend">Highlighted cells triggered a rule: '
        f'<span style="background:#{HIGHLIGHT_HIGH};color:#{HIGHLIGHT_HIGH_TEXT}">high weight</span>'
        f'<span style="background:#{HIGHLIGHT_MODERATE};color:#{HIGHLIGHT_MODERATE_TEXT}">moderate weight</span>'
        "&nbsp;·&nbsp; click a cell to open its detail</div>"
    )


def rules_chart(rules: dict, lead: pd.DataFrame) -> alt.LayerChart:
    """Horizontal bars, sorted by rule ID. Each rule's name sits on its own line above its bar so the
    chart reads the same on a phone and a desktop (the bar never gets squeezed by a long axis label)."""
    fired = lead["rules_fired"].fillna("") if "rules_fired" in lead.columns else pd.Series(dtype=str)
    rows = []
    for rule in sorted(rules["rules"], key=lambda r: r["id"]):
        n = int(fired.str.contains(rule["id"], regex=False).sum())
        rows.append(
            {
                "label": f"{rule['id'].split('_')[0]} \u2013 {rule['name']} ({n})",
                "rule_id": rule["id"],
                "description": rule.get("description", ""),
                "exceptions": n,
            }
        )
    data = pd.DataFrame(rows)
    order = data["label"].tolist()
    base = alt.Chart(data)
    bars = base.mark_bar(color=ACCENT, cornerRadiusEnd=3, size=12).encode(
        y=alt.Y("label:N", sort=order, title=None, axis=alt.Axis(labels=False, ticks=False, domain=False)),
        x=alt.X(
            "exceptions:Q",
            title=None,
            axis=alt.Axis(tickMinStep=1, grid=False, labels=False, ticks=False, domain=False),
        ),
        tooltip=[
            alt.Tooltip("rule_id:N", title="Rule ID"),
            alt.Tooltip("description:N", title="Description"),
            alt.Tooltip("exceptions:Q", title="Exceptions"),
        ],
    )
    names = base.mark_text(align="left", baseline="bottom", dy=-9, fontSize=12, color="#E1E6EC", limit=alt.ExprRef("width")).encode(
        y=alt.Y("label:N", sort=order), x=alt.value(0), text="label:N"
    )
    return (bars + names).properties(height=alt.Step(36))


def split_reasons(reasons: object, n: int) -> list[str]:
    text = str(reasons or "")
    parts = re.split(r";\s+(?=[A-Z])", text)
    return parts if len(parts) == n else [text]


def _money(v: object) -> str:
    return "\u2014" if v is None or pd.isna(v) else f"${float(v):,.2f}"


def _pct(v: object) -> str:
    return "\u2014" if v is None or pd.isna(v) else f"{float(v):+.1f}%"


def _count(v: object) -> str:
    return "\u2014" if v is None or pd.isna(v) else f"{float(v):,.0f}"



def _on_dismiss_detail() -> None:
    """Clear the lingering cell selection so the dialog stays closed after X, Esc, or a click outside."""
    st.session_state["detail_dismissed"] = st.session_state.get("detail_current")
    st.session_state["detail_nonce"] = int(st.session_state.get("detail_nonce") or 0) + 1


def selected_row_index(event) -> int | None:
    """Row position from a single-cell (or single-row) dataframe selection."""
    sel = (event or {}).get("selection") or {}
    cells = sel.get("cells") or []
    if cells:
        return int(cells[0][0])
    rows = sel.get("rows") or []
    if rows:
        return int(rows[0])
    return None




AI_ATTRIBUTION_TIP = (
    "Rules flag the exceptions; the AI model ranks them and explains why. Model is configurable."
)


def ai_model_label() -> str | None:
    """Optional viewer-facing model name from secrets or env; never taken from XAI_MODEL."""
    text = _secret("AI_MODEL_LABEL") or (os.environ.get("AI_MODEL_LABEL") or "").strip()
    return text or None


def ai_summary_display(note: object) -> tuple[str, bool] | None:
    """Return (display_text, is_sample) for a stored AI note, or None if empty.

    Canned mock notes are stored with a [DEMO] prefix. The prefix is stripped for
    display only; CSV and XLSX outputs keep the tag. Live notes are shown as-is.
    """
    if note is None:
        return None
    try:
        if pd.isna(note):
            return None
    except (TypeError, ValueError):
        pass
    text = str(note).strip()
    if not text:
        return None
    is_sample = text.startswith("[DEMO]")
    if is_sample:
        text = text[len("[DEMO]"):].lstrip()
        if not text:
            return None
    return text, is_sample



def context_display(note: object) -> tuple[str, str] | None:
    """Return (display_text, kind) for a stored context note, or None if empty.

    kind is "live" (AI wording of the facts), "sample" ([DEMO] canned text, prefix stripped for
    display only) or "auto" ([AUTO] sentence built from the same facts when the AI note was
    unavailable). CSV and XLSX outputs keep the tag.
    """
    if note is None:
        return None
    try:
        if pd.isna(note):
            return None
    except (TypeError, ValueError):
        pass
    text = str(note).strip()
    kind = "live"
    for prefix, tag in (("[DEMO]", "sample"), ("[AUTO]", "auto")):
        if text.startswith(prefix):
            text, kind = text[len(prefix):].lstrip(), tag
            break
    return (text, kind) if text else None


def parse_ai_rank(value: object) -> int | None:
    """Return a positive/zero AI rank as int, or None if missing or invalid."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none"}:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def ai_rank_total(lead: pd.DataFrame | None, fallback: int | None = None) -> int:
    """Count items with an AI rank on the lead sheet; otherwise the flagged count."""
    counted = 0
    if lead is not None and "ai_rank" in getattr(lead, "columns", []):
        for value in lead["ai_rank"]:
            if parse_ai_rank(value) is not None:
                counted += 1
    if counted:
        return counted
    if fallback is not None:
        return int(fallback)
    return 0 if lead is None else int(len(lead))


def render_ai_summary(row: dict, rank_total: int = 0) -> None:
    """Highlighted AI Results callout at the top of the detail window, or nothing."""
    parsed = ai_summary_display(row.get("ai_note"))
    text, is_sample = parsed if parsed else (None, False)
    rank = parse_ai_rank(row.get("ai_rank"))
    ctx = context_display(row.get("context_note"))
    if text is None and rank is None and ctx is None:
        return
    fields: list[str] = []
    if rank is not None:
        total = rank_total if rank_total else rank
        fields.append(
            '<div class="ai-summary-field">'
            '<span class="ai-summary-field-label">Rank:</span>'
            f'<span class="ai-summary-rank-value">{rank} '
            f'<span class="ai-summary-rank-of">of</span> {int(total)}</span>'
            "</div>"
        )
    if text:
        fields.append(
            '<div class="ai-summary-field">'
            '<span class="ai-summary-field-label">Reason:</span>'
            f'<p class="ai-summary-text">{html.escape(text).replace(chr(10), "<br>")}</p>'
            "</div>"
        )
    if ctx:
        fields.append(
            '<div class="ai-summary-field">'
            '<span class="ai-summary-field-label">Context:</span>'
            f'<p class="ai-summary-text">{html.escape(ctx[0]).replace(chr(10), "<br>")}</p>'
            "</div>"
        )
    is_sample = is_sample or bool(ctx and ctx[1] == "sample")
    if is_sample:
        caption = '<p class="ai-summary-caption">Sample note (live AI off)</p>'
    elif ctx and ctx[1] == "auto":
        caption = '<p class="ai-summary-caption">Context built from the saved history facts (AI note unavailable)</p>'
    else:
        caption = ""
    model = ai_model_label()
    attrib = "AI-generated" if not model else f"AI-generated \u00b7 {model}"
    footer = (
        '<div class="ai-summary-footer">'
        f"{caption}"
        f'<span class="ai-generated">{html.escape(attrib)}'
        f'<span class="ai-generated-info" title="{html.escape(AI_ATTRIBUTION_TIP)}">\u24d8</span>'
        "</span></div>"
    )
    st.markdown(
        '<div class="ai-summary">'
        '<div class="ai-summary-label">AI Results</div>'
        + "".join(fields)
        + footer
        + "</div>",
        unsafe_allow_html=True,
    )


@st.dialog("Exception detail", width="large", on_dismiss=_on_dismiss_detail)
def show_detail(row: dict, config: dict, rank_total: int = 0) -> None:
    render_ai_summary(row, rank_total)
    tier = str(row.get("risk_tier", ""))
    fill = {"High": HIGHLIGHT_HIGH, "Medium": HIGHLIGHT_MODERATE}.get(tier, "CCCCCC")
    fg = highlight_text(fill) if fill in {HIGHLIGHT_HIGH, HIGHLIGHT_MODERATE} else "000000"
    submitted = row.get("submission_date")
    submitted = "No submission received" if submitted is None or pd.isna(submitted) else f"submitted {submitted}"
    st.markdown(f"#### {row['property_id']} \u00b7 {row['period']}")
    st.markdown(
        f'<span class="pill" style="background:#{fill};color:#{fg}">{tier} risk \u00b7 score {int(row["risk_score"])}</span>'
        f"&nbsp; {submitted}",
        unsafe_allow_html=True,
    )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Est. royalty exposure", _money(row.get("est_royalty_exposure")))
    m2.metric("Revenue vs CRS", _pct(row.get("revenue_variance_pct")))
    m3.metric("Royalty vs contract", _pct(row.get("royalty_variance_pct")))
    m4.metric("Revenue vs history", _pct(row.get("history_change_pct")))

    codes = rule_codes(row.get("rules_fired"))
    names = {r["id"]: r["name"] for r in config["rules"]}
    reasons = split_reasons(row.get("reasons"), len(codes))
    st.markdown("**Why it was flagged**")
    if len(reasons) == len(codes):
        for code, reason in zip(codes, reasons):
            st.markdown(f"- **{code.split('_')[0]} \u00b7 {names.get(code, code)}** \u2014 {md_safe(reason)}")
    else:
        st.markdown(f"- {md_safe(row.get('reasons', ''))}")

    g = row.get
    spec = [
        ("Room revenue (reported vs CRS)", (_money(g("reported_revenue")), "reported_revenue"), (_money(g("crs_revenue")), "crs_revenue"), (_pct(g("revenue_variance_pct")), "revenue_variance_pct")),
        ("Room nights (reported vs CRS)", (_count(g("reported_nights")), "reported_nights"), (_count(g("crs_nights")), "crs_nights"), (_pct(g("nights_variance_pct")), "nights_variance_pct")),
        ("Royalty (paid vs expected)", (_money(g("royalty_paid")), "royalty_paid"), (_money(g("expected_royalty")), "expected_royalty"), (_pct(g("royalty_variance_pct")), "royalty_variance_pct")),
        ("Marketing fee (paid vs expected)", (_money(g("marketing_paid")), "marketing_paid"), (_money(g("expected_marketing")), "expected_marketing"), (_pct(g("marketing_variance_pct")), "marketing_variance_pct")),
        ("Revenue (vs prior-period median)", (_money(g("reported_revenue")), "reported_revenue"), (_money(g("history_baseline_revenue")), "history_baseline_revenue"), (_pct(g("history_change_pct")), "history_change_pct")),
        ("Submission (date / lateness)", (str(g("submission_date")) if pd.notna(g("submission_date")) else "None received", "submission_date"), ("\u2014" if pd.isna(g("days_late")) else f"{float(g('days_late')):,.0f} days late", "days_late"), ("\u2014", "")),
    ]
    cmp_df = pd.DataFrame(
        [[label, *(cell[0] for cell in cells)] for label, *cells in spec],
        columns=["Test", "Reported / paid", "Expected / CRS / baseline", "Variance"],
    )
    fills = highlight_fields(row.get("rules_fired"), config)

    def fill_cells(df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame("", index=df.index, columns=df.columns)
        for i, (_, *cells) in enumerate(spec):
            for col, (_, field) in zip(df.columns[1:], cells):
                if field in fills:
                    out.at[i, col] = highlight_css(fills[field])
        return out

    st.markdown("**Rule inputs** (shaded values triggered a rule)")
    st.dataframe(cmp_df.style.apply(fill_cells, axis=None), hide_index=True, width="stretch")
    st.markdown("**Suggested action**")
    st.markdown(md_safe(row.get("suggested_action") or "\u2014"))
    with st.expander("All fields"):
        full = pd.DataFrame(
            [(k, "" if v is None or pd.isna(v) else str(v)) for k, v in row.items()],
            columns=["Field", "Value"],
        )
        st.dataframe(full, hide_index=True, width="stretch")


# Plain-language "demo note" shown at the bottom of the Raw data tab; it changes with the Dataset
# selection. Keyed by the Dataset option label so the wording is easy to edit. Counts and period
# ranges are filled in from the data at run time.
DATASET_NOTES = {
    "Merged property-periods (reported + CRS)": (
        "This view is not a separate source file: the demo builds it by lining up each franchisee's monthly "
        "royalty statement with the central reservation system (CRS) record for the same property and month, "
        "so both sides of the royalty calculation can be read together. This synthetic version has {rows:,} "
        "property-months for {properties} franchises from {start} through {end}, including {missing} "
        "property-months where the CRS shows room activity but no franchisee submission was received. The audit "
        "agent applies the control rules to this combined population, and the on_lead_sheet column marks the "
        "property-months that were flagged."
    ),
    "Franchisee-reported revenue": (
        "This file stands in for the monthly royalty statements franchisees submit to the franchisor, which "
        "report the room revenue and room nights the franchisee declares and the royalty and marketing fees it "
        "paid. This synthetic version has {rows:,} submissions from {properties} franchises covering {start} "
        "through {end}, with reported room revenue, reported room nights, royalty paid, marketing fee paid, and "
        "submission date. The audit agent compares these reported amounts with the CRS and the contract master "
        "to find revenue or fee mismatches, and treats a property-month with no row here as a missing "
        "submission."
    ),
    "CRS revenue": (
        "The central reservation system (CRS) is the brand's central booking system, which records reservations "
        "made through the brand's channels; at a franchise company it provides an independent record of room "
        "revenue and room nights for each franchised property. This synthetic version has {rows:,} "
        "property-months for {properties} franchises from {start} through {end}, with CRS room revenue and CRS "
        "room nights. The audit agent uses the CRS figures as the benchmark to check the revenue each "
        "franchisee reported."
    ),
    "Contract master": (
        "The contract master is the franchisor's register of franchise agreements; for each property it holds "
        "the contracted royalty rate, marketing-fee percentage, revenue exclusions, ramp-up discounts, and the "
        "dates those terms are in effect. This synthetic version has {rows:,} contracts across "
        "{properties} franchises, with brand tier, royalty rate, marketing fee %, long-stay exclusion, ramp-up "
        "discount and end period, and effective dates. The audit agent uses these terms to calculate the "
        "royalty and marketing fee that should have been paid for each period."
    ),
}


def _month_label(value: object) -> str:
    ts = pd.to_datetime(str(value), errors="coerce")
    return "" if pd.isna(ts) else ts.strftime("%B %Y")


def dataset_note_facts(df: pd.DataFrame) -> dict:
    """Counts and period range for the dataset note, read from the dataset as loaded (before filters)."""
    facts = {"rows": len(df), "properties": int(df["property_id"].nunique())}
    if "period" in df.columns and len(df):
        periods = sorted(df["period"].dropna().astype(str).unique())
        facts["start"], facts["end"] = _month_label(periods[0]), _month_label(periods[-1])
    if "reported_room_revenue" in df.columns and "crs_room_revenue" in df.columns:
        facts["missing"] = int((df["reported_room_revenue"].isna() & df["crs_room_revenue"].notna()).sum())
    return facts


def render_dataset_note(dataset: str, facts: dict) -> None:
    """Subtle caption box describing the selected raw dataset (synthetic, and the real source it stands in for)."""
    template = DATASET_NOTES.get(dataset)
    if not template:
        return
    st.markdown(
        '<div class="demo-note"><p class="demo-note-label">Synthetic data</p>'
        f'<p class="demo-note-text">{html.escape(template.format(**facts))}</p></div>',
        unsafe_allow_html=True,
    )


def render_raw_data(lead: pd.DataFrame) -> None:
    st.caption(
        "The source files exactly as loaded, before scoring. In the merged view, on_lead_sheet marks "
        "property-periods that were flagged; a blank reported section means no submission was received."
    )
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
    props = c1.multiselect("Property", sorted(df["property_id"].unique()), key="raw_props", placeholder="All properties")
    periods = (
        c2.multiselect("Period", sorted(df["period"].unique()), key="raw_periods", placeholder="All periods")
        if "period" in df.columns
        else []
    )
    only_lead = c3.toggle("Lead-sheet rows only", key="raw_only_lead", disabled="on_lead_sheet" not in df.columns)
    search = st.text_input("Search", key="raw_search", placeholder="Search all columns")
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
    st.download_button(
        "Download filtered CSV",
        data=view.to_csv(index=False).encode("utf-8"),
        file_name="royalty_raw_filtered.csv",
        mime="text/csv",
        key="raw_download",
    )
    render_dataset_note(dataset, dataset_note_facts(df))


def render_sidebar() -> None:
    with st.sidebar:
        st.markdown("### Audit agent")
        st.caption(
            "Re-tests the synthetic data against the control rules, then optionally adds "
            "AI notes. Schedulable (for example monthly) with run_agent.py --period YYYY-MM."
        )
        periods = sorted({r["period"] for r in run_agent.build_population(ROOT)[0]})
        scope = st.selectbox("Period to test", ["All periods"] + periods, index=0)
        has_secret = _secret("XAI_API_KEY") is not None
        has_any_key, _, _ = key_available()
        # The live model is the default only when the key is in st.secrets; otherwise demo notes.
        choice = st.radio("AI ranking", list(MODES), index=1 if has_secret else 0)
        if has_secret:
            st.caption("Live AI ranking is enabled (API key found in app secrets).")
        elif has_any_key:
            st.caption("Live AI key found in the local environment only; hosted deploys need it in app secrets.")
        else:
            st.caption("Live AI requires an API key in app secrets; demo notes are used otherwise.")
        if st.button("Run audit agent", type="primary"):
            with st.spinner("Running audit agent\u2026"):
                st.session_state["agent_status"] = run_agent_now(None if scope == "All periods" else scope, choice)
            st.rerun()
        if st.session_state.get("agent_status"):
            st.caption(st.session_state["agent_status"])
        st.divider()
        if st.button("Regenerate synthetic data", help="Rebuild the synthetic extracts and re-run the agent."):
            ensure_data(force=True)
            st.session_state.pop("agent_status", None)
            st.rerun()


def render_exceptions(lead: pd.DataFrame, config: dict) -> None:
    st.markdown("### Rules fired")
    st.altair_chart(rules_chart(config, lead), width="stretch")

    st.markdown("### Ranked exceptions")
    f1, f2, f3 = st.columns(3)
    sel_prop = f1.selectbox("Property", ["All properties"] + sorted(lead["property_id"].unique().tolist()), label_visibility="collapsed")
    sel_period = f2.selectbox("Period", ["All periods"] + sorted(lead["period"].unique().tolist()), label_visibility="collapsed")
    sel_tier = f3.selectbox("Risk tier", ["All tiers"] + sorted(lead["risk_tier"].unique().tolist()), label_visibility="collapsed")
    filtered = lead.copy()
    for col, value, all_label in (
        ("property_id", sel_prop, "All properties"),
        ("period", sel_period, "All periods"),
        ("risk_tier", sel_tier, "All tiers"),
    ):
        if value != all_label:
            filtered = filtered[filtered[col] == value]
    filtered = filtered.reset_index(drop=True)

    if filtered.empty:
        st.info("No exceptions match the current filters.")
    else:
        view = filtered.copy()
        view["rules"] = view["rules_fired"].map(lambda v: " \u00b7 ".join(c.split("_")[0] for c in rule_codes(v)))
        cols = [c for c, _, _ in TABLE_COLUMNS if c in view.columns]
        # rules_fired stays in the frame (hidden by column_order) so the Styler can read it.
        view, formatters = prepare_table(view, FORMATS, text_cols=("submission_date", "context_badge"))
        styled = (
            view.style.apply(style_trigger_cells, config=config, axis=None)
            .map(tier_style, subset=["risk_tier"])
            .format(formatters)
        )
        nonce = int(st.session_state.get("detail_nonce") or 0)
        table_key = "ex_table_" + "|".join([sel_prop, sel_period, sel_tier, str(LEAD.stat().st_mtime_ns), str(nonce)])
        event = st.dataframe(
            styled,
            hide_index=True,
            width="stretch",
            height=min(36 * (len(view) + 1) + 3, 440),
            column_order=cols,
            column_config=lead_column_config(view),
            on_select="rerun",
            selection_mode="single-cell",
            key=table_key,
        )
        st.markdown(legend_html(), unsafe_allow_html=True)

        idx = selected_row_index(event)
        selected_id = str(filtered.iloc[idx]["item_id"]) if idx is not None else None

        b1, b2, b3 = st.columns([1.3, 1.3, 4])
        b1.download_button("Lead sheet (CSV)", data=LEAD.read_bytes(), file_name="lead_sheet.csv", mime="text/csv")
        if EXCEL.exists():
            b2.download_button(
                "Workpaper (XLSX)",
                data=EXCEL.read_bytes(),
                file_name="lead_sheet.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        reopen = False
        if selected_id:
            reopen = b3.button(f"Open detail for {selected_id}", key="open_detail")
        current = (table_key, selected_id) if selected_id else None
        # Call the dialog on every run while this cell is the active, non-dismissed
        # selection; otherwise Streamlit would remount it after a download-button rerun.
        # on_dismiss records detail_dismissed and rotates the table key so the cell
        # highlight clears and the X (or Esc / click-outside) leaves the dialog closed.
        if selected_id and reopen:
            st.session_state["detail_dismissed"] = None
        if current and st.session_state.get("detail_dismissed") != current:
            st.session_state["detail_current"] = current
            show_detail(filtered.iloc[idx].to_dict(), config, ai_rank_total(lead, fallback=len(lead)))

    with st.expander("Control tests and thresholds"):
        fired = lead["rules_fired"].fillna("")
        table = pd.DataFrame(
            [
                {
                    "Rule": r["id"].split("_")[0],
                    "Control test": r["name"],
                    "Points": r["points"],
                    "Parameters": ", ".join(f"{k} {v}" for k, v in r.get("params", {}).items()) or "\u2014",
                    "Exceptions": int(fired.str.contains(r["id"], regex=False).sum()),
                    "What it checks": r.get("description", ""),
                }
                for r in config["rules"]
            ]
        )
        st.dataframe(table, hide_index=True, width="stretch")
        st.caption(
            f"Scoring: {config['score_threshold']}+ points lands an exception on the lead sheet "
            f"({config['score_threshold']}\u2013{config['high_tier_threshold'] - 1} Medium, {config['high_tier_threshold']}+ High)."
        )
        st.caption(
            "Est. royalty exposure: the effective royalty rate (the contract rate, less any ramp-up discount) "
            "\u00d7 CRS room revenue \u00d7 (1 \u2212 the contract's excluded-revenue %), minus royalty paid. "
            "A missing royalty payment counts as zero, and the result is never below zero. "
            "The same calculation applies to every exception, including missing submissions."
        )


def render() -> None:
    require_password()
    ensure_data()
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    render_sidebar()
    config = run_agent.load_rules(RULES)
    meta = json.loads(META.read_text(encoding="utf-8"))
    lead = pd.read_csv(LEAD)

    st.title(APP_TITLE)
    st.caption(APP_BLURB)
    n_high = int((lead["risk_tier"] == "High").sum())
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Property-periods tested", f"{meta['in_scope']:,}")
    m2.metric("Exceptions", f"{len(lead):,}")
    m3.metric("High / Medium", f"{n_high} / {len(lead) - n_high}")
    m4.metric("Properties", meta["properties"])
    m5.metric("Est. royalty exposure", f"${lead['est_royalty_exposure'].fillna(0).sum():,.0f}")
    st.caption(
        f"{SCOPE_NOTE}  \u00b7  Periods {meta['first_period']} to {meta['last_period']}  \u00b7  "
        f"scope: {meta['period'] or 'all periods'}  \u00b7  last run {meta['run_at']}  \u00b7  "
        f"Score cutoff {config['score_threshold']}, High tier at {config.get('high_tier_threshold', 9)}+"
    )
    tab_ex, tab_raw = st.tabs(["Exceptions", "Raw data"])
    with tab_ex:
        if lead.empty:
            st.info("The agent found no exceptions for this scope.")
        else:
            render_exceptions(lead, config)
    with tab_raw:
        render_raw_data(lead)


render()
