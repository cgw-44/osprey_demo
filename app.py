#!/usr/bin/env python3
"""Streamlit review app for the rate-override exception monitoring demo.

Run from the repository root:  streamlit run app.py
All paths are resolved relative to this file so the app works locally and on
Streamlit Community Cloud.

Layout (kept identical to the royalty app): title and one-line description,
compact metrics, rules-fired chart, ranked exceptions table (click a row for
the detail dialog), downloads, then secondary content (raw data tab, control
tests, full detail fields, optional AI note).
"""

from __future__ import annotations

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
for _name in ("flag_exceptions", "generate_data", "llm_rank", "live_ai_limits"):
    sys.modules.pop(_name, None)

import flag_exceptions  # noqa: E402
import generate_data  # noqa: E402
import llm_rank  # noqa: E402
import live_ai_limits  # noqa: E402
from flag_exceptions import (  # noqa: E402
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

OVERRIDES = ROOT / "rate_overrides.csv"
LEAD = ROOT / "lead_sheet.csv"
EXCEL = ROOT / "lead_sheet.xlsx"
RULES = ROOT / "rules.json"

APP_TITLE = "Rate-Override Audit Agent"
APP_BLURB = (
    "Re-tests every rate override against five control rules, "
    "ranks the exceptions, and prepares a lead sheet for reviewer follow-up."
)
SCOPE_NOTE = "Synthetic hospitality data only — no client data."
ACCENT = "#7C9CC4"
MODES = {"Demo notes (no AI call)": "mock", "Live AI model": "real", "Off": "off"}

st.set_page_config(page_title=APP_TITLE, page_icon="🏨", layout="wide", initial_sidebar_state="collapsed")

# Shared look (the royalty app carries the same block so each app stands alone).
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
    """Read a value from Streamlit secrets if present; never raise."""
    try:
        value = st.secrets.get(name)
    except Exception:
        return None
    if value is None:
        return None
    text = str(value).strip()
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


def run_rules(*, preserve_ai: bool = True) -> dict:
    return flag_exceptions.run(
        source_path=OVERRIDES,
        rules_path=RULES,
        lead_path=LEAD,
        excel_path=EXCEL,
        log_dir=ROOT / "logs",
        preserve_ai=preserve_ai,
    )


def ensure_data(force: bool = False) -> None:
    if force or not OVERRIDES.exists():
        generate_data.generate(out_dir=ROOT)
        run_rules(preserve_ai=False)
        return
    if not LEAD.exists():
        run_rules()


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


def run_agent(choice: str) -> str:
    """Re-run the rules, then the optional AI step. Never raises; returns a status line."""
    mode = MODES[choice]
    available, key, _ = key_available()
    prefix = ""
    if mode == "real" and not available:
        mode = "mock"
        prefix = "No AI key available, so demo notes were used. "
    limit_hit = False
    if mode == "real" and not claim_live_ai_run():
        mode = "off"
        limit_hit = True
    try:
        res = run_rules()
    except Exception as exc:  # keep the app usable whatever happens
        return f"Rules run failed: {type(exc).__name__}."
    text = f"{prefix}Rules re-run: {res['population']:,} overrides tested, {res['exceptions']} exceptions."
    if limit_hit:
        return text + " " + live_ai_limits.LIMIT_STATUS
    if mode == "off":
        return text + " AI step off; previous AI notes kept for still-flagged items."
    try:
        # 'auto' with a key calls the live model but degrades to blank notes on any API error.
        out = llm_rank.run(
            lead_path=LEAD,
            mode="auto" if mode == "real" else "mock",
            model=model_name(),
            api_key=key if mode == "real" else None,
            log_dir=ROOT / "logs",
            root=ROOT,
        )
    except Exception as exc:
        return text + " AI step failed; notes unchanged."
    if out.get("skipped_reason"):
        return text + " AI step skipped (live model unavailable); previous AI notes kept."
    kind = "live" if out.get("mode") == "real" else "demo"
    return text + f" AI notes added ({kind}, {out['applied']} items){context_status(out)}."


# ---------------------------------------------------------------------------
# Table styling and detail
# ---------------------------------------------------------------------------
TABLE_COLUMNS = [  # (field, header, pixel width)
    ("rank", "Rank ⓘ", 80),
    ("override_id", "ID", 72),
    ("property_id", "Property", 74),
    ("user_id", "User", 56),
    ("timestamp", "Posted", 124),
    ("shift", "Shift", 80),
    ("original_rate", "Orig. rate", 72),
    ("override_rate", "New rate", 72),
    ("variance_amount", "Var $", 70),
    ("variance_pct", "Var %", 62),
    ("approval_recorded", "Approved", 72),
    ("user_overrides_last_7_days", "User 7d", 66),
    ("risk_score", "Score", 54),
    ("risk_tier", "Tier", 64),
    ("rules", "Rules", 130),
    ("context_badge", "Context \u24d8", 150),
]


RANK_HEADER_HELP = (
    "Priority order. Set by the AI model when it has run; otherwise by the rules risk score."
)


CONTEXT_HEADER_HELP = (
    "Repeat: this user already had this exception type earlier in the period. "
    "Top quartile: the property is in the top quartile of the portfolio for share of overrides flagged."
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


FORMATS = {
    "rank": "{:.0f}",
    "original_rate": "${:,.2f}",
    "override_rate": "${:,.2f}",
    "variance_amount": "${:,.2f}",
    "variance_pct": "{:.1f}%",
    "user_overrides_last_7_days": "{:.0f}",
    "risk_score": "{:.0f}",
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


def style_trigger_cells(df: pd.DataFrame) -> pd.DataFrame:
    """Style frame: rule-triggering cells filled, black text so they read in dark mode."""
    styles = pd.DataFrame("", index=df.index, columns=df.columns)
    for idx, row in df.iterrows():
        for field, hex_color in highlight_fields(row.get("rules_fired")).items():
            if field in styles.columns:
                styles.at[idx, field] = highlight_css(hex_color)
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
def show_detail(row: dict, rules: dict, rank_total: int = 0) -> None:
    render_ai_summary(row, rank_total)
    tier = str(row.get("risk_tier", ""))
    fill = {"High": HIGHLIGHT_HIGH, "Medium": HIGHLIGHT_MODERATE}.get(tier, "CCCCCC")
    fg = highlight_text(fill) if fill in {HIGHLIGHT_HIGH, HIGHLIGHT_MODERATE} else "000000"
    st.markdown(f"#### {row['override_id']} · Property {row['property_id']} · User {row['user_id']}")
    st.markdown(
        f'<span class="pill" style="background:#{fill};color:#{fg}">{tier} risk · score {int(row["risk_score"])}</span>'
        f"&nbsp; posted {str(row['timestamp']).replace('T', ' ')} · {row['shift']} shift",
        unsafe_allow_html=True,
    )
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Original rate", f"${float(row['original_rate']):,.2f}")
    m2.metric("Override rate", f"${float(row['override_rate']):,.2f}")
    m3.metric("Variance", f"${float(row['variance_amount']):,.2f}")
    m4.metric("Variance %", f"{float(row['variance_pct']):.1f}%")

    codes = rule_codes(row.get("rules_fired"))
    names = {r["id"]: r["name"] for r in rules["rules"]}
    reasons = split_reasons(row.get("reasons"), len(codes))
    st.markdown("**Why it was flagged**")
    if len(reasons) == len(codes):
        for code, reason in zip(codes, reasons):
            st.markdown(f"- **{code.split('_')[0]} · {names.get(code, code)}** — {md_safe(reason)}")
    else:
        st.markdown(f"- {md_safe(row.get('reasons', ''))}")

    fields = highlight_fields(row.get("rules_fired"))
    inputs = pd.DataFrame(
        [
            ("Posted", str(row["timestamp"]).replace("T", " "), "timestamp"),
            ("Shift", row["shift"], "shift"),
            ("Variance $", f"${float(row['variance_amount']):,.2f}", "variance_amount"),
            ("Variance %", f"{float(row['variance_pct']):.1f}%", "variance_pct"),
            ("Approval recorded", row.get("approval_recorded", ""), "approval_recorded"),
            ("User overrides, trailing 7 days", f"{int(row['user_overrides_last_7_days'])}", "user_overrides_last_7_days"),
        ],
        columns=["Rule input", "Value", "field"],
    )

    def fill_inputs(df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame("", index=df.index, columns=df.columns)
        for i, field in df["field"].items():
            if field in fields:
                out.at[i, "Value"] = highlight_css(fields[field])
        return out

    st.markdown("**Rule inputs** (shaded values triggered a rule)")
    st.dataframe(
        inputs.style.apply(fill_inputs, axis=None),
        hide_index=True,
        width="stretch",
        column_order=["Rule input", "Value"],
    )
    st.markdown("**Suggested action**")
    st.markdown(md_safe(row.get("suggested_action") or "—"))
    with st.expander("All fields"):
        full = pd.DataFrame(
            [(k, "" if pd.isna(v) else str(v)) for k, v in row.items()], columns=["Field", "Value"]
        )
        st.dataframe(full, hide_index=True, width="stretch")


# Plain-language "demo note" shown at the bottom of the Raw data tab, keyed by dataset name so the
# wording is easy to edit. Counts and date ranges are filled in from the data at run time.
DATASET_NOTES = {
    "Rate overrides": (
        "The real-world source is the rate-override log from each hotel's property management system (PMS), "
        "the front-desk system that records reservations, check-ins and guest folios; it captures every time "
        "a staff member manually changes a booked room rate, with the user, time, original and new rate, and "
        "any manager approval. This synthetic version has {rows:,} overrides across {properties} properties "
        "and {users} users from {start} through {end}, with the original rate, override rate, variance %, "
        "approval flag, shift, and the user's override count for the prior 7 days. The audit agent tests every "
        "row against the control rules (after-hours posting, large or moderate discounts, missing approval, "
        "elevated user volume) and puts the exceptions on the lead sheet."
    ),
}


def _month_label(value: object) -> str:
    ts = pd.to_datetime(value, errors="coerce")
    return "" if pd.isna(ts) else ts.strftime("%B %Y")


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


def render_raw_data(overrides: pd.DataFrame, lead: pd.DataFrame) -> None:
    """Browse the raw rate-override population, with optional lead-sheet marking."""
    st.caption(
        "Every row of rate_overrides.csv as loaded, before scoring. "
        "The on_lead_sheet column shows whether the override was flagged."
    )
    raw = overrides.copy()
    lead_ids = set(lead["override_id"].astype(str)) if "override_id" in lead.columns else set()
    raw.insert(0, "on_lead_sheet", raw["override_id"].astype(str).map(lambda oid: "Yes" if oid in lead_ids else "No"))

    c1, c2, c3, c4 = st.columns(4)
    properties = sorted(raw["property_id"].dropna().astype(str).unique().tolist())
    users = sorted(raw["user_id"].dropna().astype(str).unique().tolist())
    shifts = sorted(raw["shift"].dropna().astype(str).unique().tolist())
    sel_props = c1.multiselect("Property", properties, default=[], key="raw_property", placeholder="All properties")
    sel_users = c2.multiselect("User", users, default=[], key="raw_user", placeholder="All users")
    sel_shifts = c3.multiselect("Shift", shifts, default=[], key="raw_shift", placeholder="All shifts")
    ts = pd.to_datetime(raw["timestamp"], errors="coerce")
    min_d, max_d = ts.min().date(), ts.max().date()
    date_range = c4.date_input("Date range", value=(min_d, max_d), min_value=min_d, max_value=max_d, key="raw_dates")
    s1, s2 = st.columns([3, 1])
    search = s1.text_input("Search", value="", key="raw_search", placeholder="Search all columns")
    only_lead = s2.toggle("Lead-sheet rows only", value=False, key="raw_only_lead")

    view, view_ts = raw, ts
    if only_lead:
        mask = view["on_lead_sheet"] == "Yes"
        view, view_ts = view[mask], view_ts[mask]
    for col, chosen in (("property_id", sel_props), ("user_id", sel_users), ("shift", sel_shifts)):
        if chosen:
            mask = view[col].astype(str).isin(chosen)
            view, view_ts = view[mask], view_ts[mask]
    if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
        start, end = date_range
        mask = (view_ts.dt.date >= start) & (view_ts.dt.date <= end)
        view, view_ts = view[mask], view_ts[mask]
    query = (search or "").strip().lower()
    if query:
        col_mask = pd.Series(False, index=view.index)
        for col in view.columns:
            col_mask = col_mask | view[col].astype(str).str.lower().str.contains(query, regex=False, na=False)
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
    ts_all = pd.to_datetime(raw["timestamp"], errors="coerce")
    render_dataset_note(
        "Rate overrides",
        {
            "rows": len(raw),
            "properties": int(raw["property_id"].nunique()),
            "users": int(raw["user_id"].nunique()),
            "start": _month_label(ts_all.min()),
            "end": _month_label(ts_all.max()),
        },
    )


def render_sidebar() -> str:
    with st.sidebar:
        st.markdown("### Audit agent")
        st.caption(
            "Re-tests the synthetic data against the control rules, then optionally adds "
            "AI notes. Schedulable (for example monthly) outside this demo."
        )
        has_secret_key = _secret("XAI_API_KEY") is not None
        has_any_key, _, key_source = key_available()
        options = list(MODES)
        # The live model is the default only when the key is in st.secrets; otherwise demo notes.
        choice = st.radio("AI ranking", options, index=1 if has_secret_key else 0)
        if has_secret_key:
            st.caption("Live AI ranking is enabled (API key found in app secrets).")
        elif has_any_key:
            st.caption("Live AI key found in the local environment only; hosted deploys need it in app secrets.")
        else:
            st.caption("Live AI requires an API key in app secrets; demo notes are used otherwise.")
        if st.button("Run audit agent", type="primary"):
            with st.spinner("Running audit agent…"):
                st.session_state["agent_status"] = run_agent(choice)
            st.rerun()
        if st.session_state.get("agent_status"):
            st.caption(st.session_state["agent_status"])
        st.divider()
        if st.button("Regenerate synthetic data", help="Rebuild rate_overrides.csv and re-run the rules."):
            ensure_data(force=True)
            st.session_state.pop("agent_status", None)
            st.rerun()
    return choice


def render() -> None:
    require_password()
    ensure_data()
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    render_sidebar()

    overrides = load_csv(OVERRIDES)
    lead = load_csv(LEAD)
    rules = load_rules()
    for col in ("original_rate", "override_rate", "variance_amount", "variance_pct", "risk_score", "ai_rank"):
        if col in lead.columns:
            lead[col] = money(lead[col])
    for col in ("original_rate", "override_rate", "variance_pct"):
        if col in overrides.columns:
            overrides[col] = money(overrides[col])

    st.title(APP_TITLE)
    st.caption(APP_BLURB)

    stamps = pd.to_datetime(overrides["timestamp"])
    n_high = int((lead["risk_tier"] == "High").sum())
    n_med = int((lead["risk_tier"] == "Medium").sum())
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Overrides tested", f"{len(overrides):,}")
    m2.metric("Exceptions", f"{len(lead):,}")
    m3.metric("High / Medium", f"{n_high} / {n_med}")
    m4.metric("Properties", overrides["property_id"].nunique())
    m5.metric("Flagged variance", f"${lead['variance_amount'].sum():,.0f}")
    st.caption(
        f"{SCOPE_NOTE}  ·  Period {stamps.min().date()} to {stamps.max().date()}  ·  "
        f"Score cutoff {rules['score_threshold']}, High tier at {rules.get('high_tier_threshold', 11)}+"
    )

    tab_exceptions, tab_raw = st.tabs(["Exceptions", "Raw data"])
    with tab_exceptions:
        render_exceptions_tab(lead, rules)
    with tab_raw:
        render_raw_data(overrides, lead)


def render_exceptions_tab(lead: pd.DataFrame, rules: dict) -> None:
    st.markdown("### Rules fired")
    st.altair_chart(rules_chart(rules, lead), width="stretch")

    st.markdown("### Ranked exceptions")
    f1, f2, f3, f4 = st.columns(4)
    sel_prop = f1.selectbox("Property", ["All properties"] + sorted(lead["property_id"].dropna().unique().tolist()), label_visibility="collapsed")
    sel_user = f2.selectbox("User", ["All users"] + sorted(lead["user_id"].dropna().unique().tolist()), label_visibility="collapsed")
    sel_tier = f3.selectbox("Risk tier", ["All tiers"] + sorted(lead["risk_tier"].dropna().unique().tolist()), label_visibility="collapsed")
    sel_shift = f4.selectbox("Shift", ["All shifts"] + sorted(lead["shift"].dropna().unique().tolist()), label_visibility="collapsed")

    filtered = lead.copy()
    for col, value, all_label in (
        ("property_id", sel_prop, "All properties"),
        ("user_id", sel_user, "All users"),
        ("risk_tier", sel_tier, "All tiers"),
        ("shift", sel_shift, "All shifts"),
    ):
        if value != all_label:
            filtered = filtered[filtered[col] == value]
    filtered = filtered.reset_index(drop=True)

    if filtered.empty:
        st.info("No exceptions match the current filters.")
    else:
        view = filtered.copy()
        view["timestamp"] = view["timestamp"].astype(str).str.replace("T", " ").str[:16]
        view["rules"] = view["rules_fired"].map(lambda v: " · ".join(c.split("_")[0] for c in rule_codes(v)))
        cols = [c for c, _, _ in TABLE_COLUMNS if c in view.columns]
        # rules_fired stays in the frame (hidden by column_order) so the Styler can read it.
        view, formatters = prepare_table(view, FORMATS, text_cols=("context_badge",))
        styled = (
            view.style.apply(style_trigger_cells, axis=None)
            .map(tier_style, subset=["risk_tier"])
            .format(formatters)
        )
        nonce = int(st.session_state.get("detail_nonce") or 0)
        table_key = "ex_table_" + "|".join([sel_prop, sel_user, sel_tier, sel_shift, str(LEAD.stat().st_mtime_ns), str(nonce)])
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
        selected_id = str(filtered.iloc[idx]["override_id"]) if idx is not None else None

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
            show_detail(filtered.iloc[idx].to_dict(), rules, ai_rank_total(lead, fallback=len(lead)))

    with st.expander("Control tests and thresholds"):
        fired = lead["rules_fired"].fillna("")
        table = pd.DataFrame(
            [
                {
                    "Rule": r["id"].split("_")[0],
                    "Control test": r["name"],
                    "Points": r["points"],
                    "Parameters": ", ".join(f"{k} {v}" for k, v in r.get("params", {}).items()) or "—",
                    "Exceptions": int(fired.str.contains(r["id"], regex=False).sum()),
                    "What it checks": r.get("description", ""),
                }
                for r in rules["rules"]
            ]
        )
        st.dataframe(table, hide_index=True, width="stretch")
        st.caption(
            f"Scoring: {rules['score_threshold']}+ points lands an override on the lead sheet "
            f"({rules['score_threshold']}\u2013{rules['high_tier_threshold'] - 1} Medium, {rules['high_tier_threshold']}+ High)."
        )


render()
