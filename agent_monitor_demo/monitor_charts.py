"""Charts for the Audit Agent Health Monitor.

Kept free of Streamlit so the tests can build every chart and inspect its tooltip data. Every tooltip
field is a ready-made display string, so a hover never shows a raw null: fields that do not apply to a
point read "n/a" (no baseline yet) or a plain-English phrase, and layers only carry fields that exist.
"""
from __future__ import annotations

import altair as alt
import pandas as pd

import monitor_logic as logic

ACCENT = "#7C9CC4"
GOLD = "#E8B923"
AGENT_COLORS = {logic.RATE: "#7C9CC4", logic.ROYALTY: "#B39DDB"}
AGENT_SHORT = {logic.RATE: "Rate-Override", logic.ROYALTY: "Royalty"}
# Status colours tuned for the dark theme: (cell background, text, chart colour).
STATUS_COLORS = {
    "Alert": ("#7F1D1D", "#FECACA", "#C0392B"),
    "Watch": ("#6B5A0E", "#FBE9A0", "#D9B13B"),
    "Healthy": ("#14532D", "#BBF7D0", "#3FA066"),
}
RUN_STATE_COLORS = {"On schedule": "#3FA066", "Late start": "#D9B13B", "Failed": "#C0392B", "Missed": "#6B7280"}
NA = "n/a"
BREACH_TEXT = {"spike": "Spike above the band", "drop": "Drop below the band", "zero": "No exceptions flagged"}
RUN_TEXT = {"Missed": "Missed run (no run recorded)", "Failed": "Failed run"}
# Layers without a tooltip of their own switch the default one off, so a hover never lists raw data fields.
NO_TIP = alt.value(None)
LEGEND_AGENTS = dict(
    title=None, orient="bottom", direction="horizontal", columns=2, labelLimit=160, symbolType="square",
    labelExpr="replace(replace(datum.label, ' Audit Agent', ''), ' Agent', '')",
)
LEGEND = dict(title=None, orient="bottom", direction="horizontal", columns=2, labelLimit=160, symbolType="square")


def _pct(x, digits: int = 1) -> str:
    return NA if pd.isna(x) else f"{x * 100:.{digits}f}%"


def _day(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s).dt.strftime("%b %d, %Y")


def x_scale(res: logic.MonitorResult, window: tuple | None = None) -> alt.Scale:
    start = window[0] if window else res.runs["run_date"].min()
    end = window[1] if window else pd.Timestamp(res.as_of)
    return alt.Scale(domain=[start.strftime("%Y-%m-%d"), (end + pd.Timedelta(days=1)).strftime("%Y-%m-%d")])


def x_axis(res: logic.MonitorResult, window: tuple | None = None) -> alt.X:
    return alt.X("run_date:T", title=None, scale=x_scale(res, window),
                 axis=alt.Axis(format="%b %d", grid=False, labelOverlap=True))


def runs_strip_chart(res: logic.MonitorResult) -> alt.Chart:
    d = res.run_status.copy()
    d["agent_short"] = d["agent"].map(AGENT_SHORT).fillna(d["agent"])
    d["day"] = _day(d["run_date"])
    d["start_text"] = [
        "No run recorded" if pd.isna(m) else ("On schedule" if abs(m) < 1 else f"{int(round(m))} min after schedule")
        for m in d["delay_min"]
    ]
    d = d[["agent", "agent_short", "run_date", "day", "state", "start_text"]]
    return (
        alt.Chart(d)
        .mark_rect(stroke="#0E1217", strokeWidth=1)
        .encode(
            x=alt.X("yearmonthdate(run_date):O", title=None,
                    axis=alt.Axis(format="%b %d", labelAngle=0, labelOverlap="parity", labelSeparation=14, ticks=False, domain=False)),
            y=alt.Y("agent_short:N", title=None, axis=alt.Axis(labelLimit=110, ticks=False, domain=False)),
            color=alt.Color(
                "state:N",
                scale=alt.Scale(domain=list(RUN_STATE_COLORS), range=list(RUN_STATE_COLORS.values())),
                legend=alt.Legend(**LEGEND),
            ),
            tooltip=[alt.Tooltip("agent:N", title="Agent"), alt.Tooltip("day:N", title="Day"),
                     alt.Tooltip("state:N", title="Run"), alt.Tooltip("start_text:N", title="Start")],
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

    d["day"] = _day(d["run_date"])
    d["rate_text"] = [_pct(v) for v in d["flag_rate"]]
    d["flagged_text"] = [f"{int(a):,} of {int(b):,} records" for a, b in zip(d["exceptions_flagged"], d["records_processed"])]
    d["baseline_text"] = [_pct(v) for v in d["base_mean"]]
    d["band_text"] = [NA if pd.isna(lo) or pd.isna(hi) else f"{_pct(lo)} to {_pct(hi)}" for lo, hi in zip(d["band_lo"], d["band_hi"])]
    d["status_text"] = [
        "Not enough history for a baseline yet" if pd.isna(b) else (BREACH_TEXT.get(k, "Outside the band") if k else "Within the band")
        for b, k in zip(d["base_mean"], d["breach"])
    ]
    d["breach_text"] = d["breach"].map(BREACH_TEXT).fillna("Outside the band")

    band_d = d.dropna(subset=["band_hi", "band_lo"])
    band = alt.Chart(band_d[["run_date", "band_lo", "band_hi"]]).mark_area(opacity=0.20, color=ACCENT).encode(
        x=x, y=alt.Y("band_lo:Q", title=None, scale=yscale, axis=y_axis), y2="band_hi:Q", tooltip=NO_TIP
    )
    mean = alt.Chart(band_d[["run_date", "base_mean"]]).mark_line(strokeDash=[4, 3], color="#9CA3AF", opacity=0.8).encode(
        x=x, y=alt.Y("base_mean:Q", scale=yscale), tooltip=NO_TIP)
    line_d = d[["run_date", "flag_rate", "day", "rate_text", "flagged_text", "baseline_text", "band_text", "status_text"]]
    line = alt.Chart(line_d).mark_line(color=color, strokeWidth=2, point=alt.OverlayMarkDef(size=18, color=color)).encode(
        x=x, y=alt.Y("flag_rate:Q", scale=yscale),
        tooltip=[alt.Tooltip("day:N", title="Day"), alt.Tooltip("rate_text:N", title="Flag rate"),
                 alt.Tooltip("flagged_text:N", title="Flagged"), alt.Tooltip("baseline_text:N", title="Baseline"),
                 alt.Tooltip("band_text:N", title="Normal band"), alt.Tooltip("status_text:N", title="Status")],
    )
    breach_d = d[d["breach"] != ""][["run_date", "flag_rate", "day", "rate_text", "breach_text", "breach_level"]]
    breach = alt.Chart(breach_d).mark_point(filled=True, size=90, stroke="#0E1217", strokeWidth=1).encode(
        x=x, y=alt.Y("flag_rate:Q", scale=yscale),
        color=alt.Color("breach_level:N", scale=alt.Scale(domain=["Watch", "Alert"], range=[STATUS_COLORS["Watch"][2], STATUS_COLORS["Alert"][2]]),
                        legend=alt.Legend(**{**LEGEND, "title": "Outside the band"})),
        tooltip=[alt.Tooltip("day:N", title="Day"), alt.Tooltip("breach_text:N", title="Type"),
                 alt.Tooltip("rate_text:N", title="Flag rate"), alt.Tooltip("breach_level:N", title="Level")],
    )
    layers = [band, mean, line, breach]
    gaps = res.run_status[(res.run_status["agent"] == agent) & res.run_status["state"].isin(["Missed", "Failed"])].copy()
    if window:
        gaps = gaps[(gaps["run_date"] >= window[0]) & (gaps["run_date"] <= window[1])]
    if len(gaps):
        gaps["day"] = _day(gaps["run_date"])
        gaps["run_text"] = gaps["state"].map(RUN_TEXT)
        layers.append(alt.Chart(gaps[["run_date", "day", "run_text"]]).mark_rule(color="#C0392B", strokeDash=[3, 3], opacity=0.7).encode(
            x=x, tooltip=[alt.Tooltip("day:N", title="Day"), alt.Tooltip("run_text:N", title="Run")]))
    ch = res.changes[res.changes["agent"] == agent]
    if window:
        ch = ch[(ch["change_date"] >= window[0]) & (ch["change_date"] <= window[1])]
    if len(ch):
        cdf = ch.rename(columns={"change_date": "run_date"})[["run_date", "change_id", "description"]].copy()
        cdf["day"] = _day(cdf["run_date"])
        cdf["description"] = cdf["description"].fillna("").replace("", "No description recorded")
        layers.append(alt.Chart(cdf[["run_date", "day", "change_id", "description"]]).mark_rule(color=GOLD, strokeDash=[2, 4], opacity=0.8).encode(
            x=x, tooltip=[alt.Tooltip("day:N", title="Change date"),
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
    d["day"] = _day(d["run_date"])
    d["rate_text"] = [_pct(v, 0) for v in d["recent_rate"]]
    d["baseline_text"] = [f"{v * 100:.0f}%" if pd.notna(v) else "n/a (not enough history yet)" for v in d["base_rate"]]
    d["gap_text"] = [f"{v:+.0f} points" if pd.notna(v) else NA for v in d["delta_pts"]]
    line_d = d[["agent", "run_date", "recent_rate", "day", "rate_text", "baseline_text", "gap_text"]]
    line = alt.Chart(line_d).mark_line(strokeWidth=2.5).encode(
        x=x, y=y, color=alt.Color("agent:N", scale=scale, legend=alt.Legend(**LEGEND_AGENTS)),
        tooltip=[alt.Tooltip("agent:N", title="Agent"), alt.Tooltip("day:N", title="Day"),
                 alt.Tooltip("rate_text:N", title="Dismiss rate (14 days)"),
                 alt.Tooltip("baseline_text:N", title="Baseline"), alt.Tooltip("gap_text:N", title="Gap vs baseline")])
    base = alt.Chart(d.dropna(subset=["base_rate"])[["agent", "run_date", "base_rate"]]).mark_line(strokeDash=[4, 3], opacity=0.55).encode(
        x=x, y=alt.Y("base_rate:Q", scale=alt.Scale(domain=[0, 1])), color=alt.Color("agent:N", scale=scale, legend=alt.Legend(**LEGEND_AGENTS)), tooltip=NO_TIP)
    return (base + line).properties(height=260)


def recon_chart(res: logic.MonitorResult) -> alt.LayerChart:
    d = res.recon.copy()
    d["gap_true"] = d["dollar_gap_pct"].abs()
    d = d[d["gap_true"] > 0.005]
    cap = 12.0
    d["gap"] = d["gap_true"].clip(upper=cap)  # very large gaps are drawn at the cap; the tooltip shows the true value
    d["day"] = _day(d["run_date"])
    d["dollars_text"] = [f"{v:.2f}% of source dollars" for v in d["gap_true"]]
    d["records_text"] = [
        "n/a" if pd.isna(g) else (f"{int(g):,} records ({p:.1f}%)" if pd.notna(p) else f"{int(g):,} records")
        for g, p in zip(d["record_gap"], d["record_gap_pct"])
    ]
    d["level_text"] = d["recon_level"].fillna("n/a")
    d = d[["agent", "run_date", "gap", "day", "dollars_text", "records_text", "level_text"]]
    x = x_axis(res)
    yscale = alt.Scale(domain=[0, cap])
    scale = alt.Scale(domain=logic.AGENTS, range=[AGENT_COLORS[a] for a in logic.AGENTS])
    bars = alt.Chart(d).mark_bar(size=7, cornerRadiusEnd=2).encode(
        x=x, y=alt.Y("gap:Q", title=None, scale=yscale, axis=alt.Axis(format=".0f", labelExpr="datum.value + '%'", grid=True, gridOpacity=0.12, domain=False, ticks=False)),
        color=alt.Color("agent:N", scale=scale, legend=alt.Legend(**LEGEND_AGENTS)),
        tooltip=[alt.Tooltip("agent:N", title="Agent"), alt.Tooltip("day:N", title="Day"),
                 alt.Tooltip("dollars_text:N", title="Dollars off"),
                 alt.Tooltip("records_text:N", title="Records short"),
                 alt.Tooltip("level_text:N", title="Level")])
    t = logic.THRESHOLDS
    rules = pd.DataFrame({"y": [t["recon_dollars_watch_pct"], t["recon_dollars_alert_pct"]], "label": ["Watch above 0.1%", "Alert above 1%"],
                          "level": ["Watch", "Alert"]})
    rule = alt.Chart(rules).mark_rule(strokeDash=[3, 3], opacity=0.8).encode(
        y=alt.Y("y:Q", scale=yscale),
        color=alt.Color("level:N", scale=alt.Scale(domain=["Watch", "Alert"], range=[STATUS_COLORS["Watch"][2], STATUS_COLORS["Alert"][2]]), legend=None), tooltip=NO_TIP)
    text = alt.Chart(rules).mark_text(align="left", dx=4, dy=-6, fontSize=11, color="#9CA3AF").encode(
        x=alt.value(2), y=alt.Y("y:Q", scale=yscale), text="label:N", tooltip=NO_TIP)
    return alt.layer(rule, text, bars).resolve_scale(color="independent").properties(height=260)
