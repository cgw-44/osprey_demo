"""Monitoring rules for the two AI audit agents (no Streamlit dependency).

Six rules, all plain arithmetic on the run log, change log and AI-output sample. No model is called and no
rule asks an AI whether another AI is right: the same data always gives the same alerts.

  MON-01  Run completeness and schedule
  MON-02  Record and dollar reconciliation to the source control totals
  MON-03  Flag-rate drift against a trailing baseline band (and zero-flag days)
  MON-04  AI output validation (real record ID, matching dollar figure, valid format)
  MON-05  Reviewer dismiss-rate trend
  MON-06  Changes without approval or re-test

Every threshold is in THRESHOLDS so it can be read, argued with and changed in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

AS_OF_DEFAULT = date(2026, 12, 9)
RATE = "Rate-Override Agent"
ROYALTY = "Royalty Audit Agent"
AGENTS = [RATE, ROYALTY]

LEVELS = ["Healthy", "Watch", "Alert"]
LEVEL_RANK = {lvl: i for i, lvl in enumerate(LEVELS)}

THRESHOLDS = {
    # MON-01: minutes after the scheduled time that a run may start before it is flagged.
    "late_watch_min": 60,
    "late_alert_min": 180,
    # MON-02: records must tie exactly; dollars within a small tolerance.
    "recon_records_alert_pct": 1.0,      # more than 1% of source records missing = Alert (any gap = Watch)
    "recon_dollars_watch_pct": 0.10,     # more than 0.10% of source dollars unexplained = Watch
    "recon_dollars_alert_pct": 1.0,      # more than 1.00% = Alert
    # MON-03: band = trailing mean +/- sigma * standard deviation of clean days, lagged by lag_days.
    "drift_baseline_days": 28,
    "drift_lag_days": 7,
    "drift_min_days": 14,
    "drift_sigma_watch": 3.0,
    "drift_sigma_alert": 5.0,
    "drift_sd_floor": 0.005,             # half a percentage point, so a very quiet baseline is not hair-trigger
    "drift_zero_expected_min": 2.0,      # zero flags when the baseline expects at least this many = Alert
    "drift_clean_min_ratio": 0.90,       # a day is "clean" for the baseline if it processed 90%+ of source records
    # MON-04: dollar figures in an AI finding must match the source record within this many dollars.
    "amount_tolerance": 0.50,
    # MON-05: recent window vs an earlier baseline window, in percentage points of dismissed dispositions.
    "dismiss_recent_days": 14,
    "dismiss_baseline_start": 59,        # baseline covers days t-59 .. t-15
    "dismiss_baseline_end": 15,
    "dismiss_min_dispositions": 20,
    "dismiss_watch_pts": 10.0,
    "dismiss_alert_pts": 30.0,
    # MON-06: days after a change by which its re-test must be complete.
    "retest_grace_days": 14,
    # Overall status: an alert counts toward an agent's status when it ended within this many days of the as-of date.
    "status_lookback_days": 14,
}

RULES = [
    {"id": "MON-01", "name": "Run completeness and schedule", "short": "Completeness",
     "watch": "Run starts more than 60 minutes after its scheduled time.",
     "alert": "Scheduled run missing from the log, run failed, or run starts more than 180 minutes late."},
    {"id": "MON-02", "name": "Record and dollar reconciliation", "short": "Reconciliation",
     "watch": "Any record gap, or dollars more than 0.10% off the source control total.",
     "alert": "More than 1% of source records not processed, or dollars more than 1% off."},
    {"id": "MON-03", "name": "Flag-rate drift", "short": "Flag-rate drift",
     "watch": "Flag rate outside the 3-sigma baseline band (28-day mean, lagged one week) on two or more days in a row.",
     "alert": "Flag rate beyond 5 sigma, or zero flags on a day the baseline expects at least 2."},
    {"id": "MON-04", "name": "AI output validation", "short": "AI output",
     "watch": "Finding fails the format check (a required field is blank or the rule code is unknown).",
     "alert": "Finding cites a record ID that does not exist, or quotes a dollar figure that does not match the source."},
    {"id": "MON-05", "name": "Reviewer dismiss-rate trend", "short": "Dismiss rate",
     "watch": "14-day dismiss rate is 10 or more points above the earlier baseline.",
     "alert": "14-day dismiss rate is 30 or more points above the baseline."},
    {"id": "MON-06", "name": "Change control", "short": "Change control",
     "watch": "Approved change whose re-test is still pending within 14 days.",
     "alert": "Change with no recorded approval, or still not re-tested after 14 days."},
]
RULE_NAME = {r["id"]: r["name"] for r in RULES}
RULE_SHORT = {r["id"]: r["short"] for r in RULES}

# Rule codes the agents are allowed to emit (the rule sets of the other two demos).
VALID_RULE_CODES = {
    RATE: {"R01_AFTER_HOURS", "R02_LARGE_VARIANCE", "R03_MODERATE_VARIANCE", "R04_MISSING_APPROVAL",
           "R05_ELEVATED_USER_VOLUME"},
    ROYALTY: {"R01_REVENUE_MISMATCH_LARGE", "R02_REVENUE_MISMATCH_MODERATE", "R03_ROYALTY_RATE_MISMATCH",
              "R04_MISSING_SUBMISSION", "R05_HISTORY_SPIKE_DROP", "R06_LATE_SUBMISSION",
              "R07_MARKETING_FEE_MISMATCH", "R08_NIGHTS_MISMATCH"},
}
REQUIRED_FINDING_FIELDS = ["rule_code", "cited_record_id", "cited_amount", "narrative", "recommended_action"]

# Which run-log columns to shade for each rule (trigger-cell shading in the raw data view).
RULE_COLUMNS = {
    "MON-01": ["status", "start_time"],
    "MON-02": ["records_processed", "processed_dollars"],
    "MON-03": ["exceptions_flagged"],
    "MON-04": ["ai_findings_failed_validation"],
    "MON-05": ["reviewer_dismissed"],
}

# A late run shades only its start time; a failed run shades only its status.
KIND_COLUMNS = {"late": ["start_time"], "failed": ["status"]}

RUN_NUMERIC = [
    "source_records", "records_processed", "source_dollars", "processed_dollars", "exceptions_flagged",
    "ai_findings_generated", "ai_findings_failed_validation", "reviewer_confirmed", "reviewer_dismissed",
    "reviewer_pending",
]


# ---------------------------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------------------------
def prepare_runs(raw: pd.DataFrame) -> pd.DataFrame:
    """Typed copy of the run log (read the CSV with keep_default_na=False, dtype=str)."""
    df = raw.copy()
    for col in RUN_NUMERIC:
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
    df["run_date"] = pd.to_datetime(df["run_date"]).dt.normalize()
    for col in ("scheduled_time", "start_time", "end_time"):
        df[col + "_dt"] = pd.to_datetime(df[col], errors="coerce")
    df["start_delay_min"] = (df["start_time_dt"] - df["scheduled_time_dt"]).dt.total_seconds() / 60
    df["flag_rate"] = np.where(df["records_processed"] > 0, df["exceptions_flagged"] / df["records_processed"].replace(0, np.nan), np.nan)
    return df.sort_values(["agent", "run_date"]).reset_index(drop=True)


def prepare_changes(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    df["change_date"] = pd.to_datetime(df["change_date"]).dt.normalize()
    df["approval_date"] = pd.to_datetime(df["approval_date"], errors="coerce")
    df["retest_date"] = pd.to_datetime(df["retest_date"], errors="coerce")
    return df.sort_values(["change_date", "change_id"]).reset_index(drop=True)


def _ts(d: date | pd.Timestamp) -> pd.Timestamp:
    return pd.Timestamp(d).normalize()


def _finding(agent: str, rule: str, level: str, start, end, title: str, detail: str, expected: str,
             observed: str, run_ids: list[str] | None = None, record_ids: list[str] | None = None,
             change_id: str = "", kind: str = "") -> dict:
    return {"agent": agent, "rule_id": rule, "level": level, "start_date": _ts(start), "end_date": _ts(end),
            "title": title, "detail": detail, "expected": expected, "observed": observed,
            "run_ids": "|".join(run_ids or []), "record_ids": "|".join(record_ids or []),
            "change_id": change_id, "kind": kind}


def _max_level(levels) -> str:
    return max(levels, key=lambda lv: LEVEL_RANK[lv])


def _group_days(days: list[pd.Timestamp], max_gap: int = 1) -> list[list[pd.Timestamp]]:
    """Group a sorted list of dates into runs of consecutive days (a gap of up to max_gap days is bridged)."""
    groups: list[list[pd.Timestamp]] = []
    for d in sorted(days):
        if groups and (d - groups[-1][-1]).days <= max_gap:
            groups[-1].append(d)
        else:
            groups.append([d])
    return groups


# ---------------------------------------------------------------------------------------------
# MON-01 completeness and schedule
# ---------------------------------------------------------------------------------------------
def daily_run_status(runs: pd.DataFrame, as_of: date, first_date: date | None = None) -> pd.DataFrame:
    """One row per agent per scheduled day: On schedule, Late start, Failed or Missed (no run recorded)."""
    t = THRESHOLDS
    first = _ts(first_date) if first_date else runs["run_date"].min()
    days = pd.date_range(first, _ts(as_of), freq="D")
    rows = []
    for agent in AGENTS:
        have = runs[runs["agent"] == agent].set_index("run_date")
        for d in days:
            if d not in have.index:
                rows.append({"agent": agent, "run_date": d, "state": "Missed", "run_id": "", "delay_min": np.nan})
                continue
            r = have.loc[d]
            if r["status"] != "Completed":
                state = "Failed"
            elif r["start_delay_min"] > t["late_watch_min"]:
                state = "Late start"
            else:
                state = "On schedule"
            rows.append({"agent": agent, "run_date": d, "state": state, "run_id": r["run_id"],
                         "delay_min": r["start_delay_min"]})
    return pd.DataFrame(rows)


def check_completeness(runs: pd.DataFrame, as_of: date, first_date: date | None = None) -> list[dict]:
    t = THRESHOLDS
    out: list[dict] = []
    status = daily_run_status(runs, as_of, first_date)
    by_id = runs.set_index("run_id")
    for _, s in status.iterrows():
        agent, d = s["agent"], s["run_date"]
        if s["state"] == "Missed":
            out.append(_finding(agent, "MON-01", "Alert", d, d, "Scheduled run missing from the log",
                                f"No run is recorded for {d:%Y-%m-%d}. The schedule expects one run per day, so nothing was tested that day.",
                                "1 run on the schedule", "0 runs in the log", kind="missed"))
        elif s["state"] == "Failed":
            r = by_id.loc[s["run_id"]]
            out.append(_finding(agent, "MON-01", "Alert", d, d, "Run failed",
                                f"The run started but did not complete (status {r['status']}). {r['run_note']}".strip(),
                                "Status Completed", f"Status {r['status']}", run_ids=[s["run_id"]], kind="failed"))
        elif s["state"] == "Late start":
            delay = int(round(s["delay_min"]))
            level = "Alert" if delay > t["late_alert_min"] else "Watch"
            r = by_id.loc[s["run_id"]]
            note = f" {r['run_note']}." if r["run_note"] else ""
            out.append(_finding(agent, "MON-01", level, d, d, f"Run started {delay} minutes late",
                                f"The run was scheduled for {r['scheduled_time_dt']:%H:%M} and started at {r['start_time_dt']:%H:%M}.{note}",
                                f"Start within {t['late_watch_min']} min of schedule", f"Started {delay} min late",
                                run_ids=[s["run_id"]], kind="late"))
    return out


# ---------------------------------------------------------------------------------------------
# MON-02 reconciliation
# ---------------------------------------------------------------------------------------------
def reconciliation_table(runs: pd.DataFrame) -> pd.DataFrame:
    """Per completed run: record and dollar differences to the source control totals, and a level."""
    t = THRESHOLDS
    df = runs[runs["status"] == "Completed"].copy()
    df["record_gap"] = df["source_records"] - df["records_processed"]
    df["record_gap_pct"] = df["record_gap"] / df["source_records"].replace(0, np.nan) * 100
    df["dollar_gap"] = df["source_dollars"] - df["processed_dollars"]
    df["dollar_gap_pct"] = df["dollar_gap"] / df["source_dollars"].replace(0, np.nan) * 100

    def level(r) -> str:
        if abs(r["record_gap_pct"]) > t["recon_records_alert_pct"] or abs(r["dollar_gap_pct"]) > t["recon_dollars_alert_pct"]:
            return "Alert"
        if r["record_gap"] != 0 or abs(r["dollar_gap_pct"]) > t["recon_dollars_watch_pct"]:
            return "Watch"
        return "Healthy"

    df["recon_level"] = df.apply(level, axis=1) if len(df) else []
    return df[["run_id", "agent", "run_date", "source_records", "records_processed", "record_gap", "record_gap_pct",
               "source_dollars", "processed_dollars", "dollar_gap", "dollar_gap_pct", "recon_level"]]


def check_reconciliation(runs: pd.DataFrame) -> list[dict]:
    out = []
    rec = reconciliation_table(runs)
    full = runs.set_index("run_id")
    for _, r in rec[rec["recon_level"] != "Healthy"].iterrows():
        note = full.loc[r["run_id"], "run_note"]
        bits = []
        if r["record_gap"] != 0:
            bits.append(f"{int(r['records_processed'])} of {int(r['source_records'])} source records were processed "
                        f"({r['record_gap_pct']:.1f}% short)")
        if abs(r["dollar_gap_pct"]) > THRESHOLDS["recon_dollars_watch_pct"]:
            bits.append(f"processed dollars are {abs(r['dollar_gap']):,.2f} ({abs(r['dollar_gap_pct']):.2f}%) away from the source total")
        title = "; ".join(bits[:1]) if bits else "Totals do not reconcile"
        out.append(_finding(
            r["agent"], "MON-02", r["recon_level"], r["run_date"], r["run_date"],
            title[0].upper() + title[1:],
            ". ".join(b[0].upper() + b[1:] for b in bits) + "." + (f" Run note: {note}." if note else ""),
            "Records and dollars tie to the source control total",
            f"Records short {int(r['record_gap'])}; dollars short {r['dollar_gap_pct']:.2f}%",
            run_ids=[r["run_id"]], kind="recon"))
    return out


# ---------------------------------------------------------------------------------------------
# MON-03 flag-rate drift
# ---------------------------------------------------------------------------------------------
def drift_series(runs: pd.DataFrame) -> pd.DataFrame:
    """Per completed run: flag rate, trailing baseline mean and band, and the breach kind (spike, drop, zero)."""
    t = THRESHOLDS
    frames = []
    for agent in AGENTS:
        df = runs[(runs["agent"] == agent) & (runs["status"] == "Completed")].sort_values("run_date").copy()
        clean = df[df["records_processed"] >= t["drift_clean_min_ratio"] * df["source_records"]]
        means, sds, ns = [], [], []
        for d in df["run_date"]:
            lo = d - timedelta(days=t["drift_lag_days"] + t["drift_baseline_days"] - 1)
            hi = d - timedelta(days=t["drift_lag_days"])
            window = clean[(clean["run_date"] >= lo) & (clean["run_date"] <= hi)]["flag_rate"].dropna()
            ns.append(len(window))
            means.append(window.mean() if len(window) >= t["drift_min_days"] else np.nan)
            sds.append(window.std(ddof=1) if len(window) >= t["drift_min_days"] else np.nan)
        df["base_n"] = ns
        df["base_mean"] = means
        df["base_sd"] = np.maximum(sds, t["drift_sd_floor"])
        df.loc[df["base_mean"].isna(), "base_sd"] = np.nan
        df["band_lo"] = np.maximum(0.0, df["base_mean"] - t["drift_sigma_watch"] * df["base_sd"])
        df["band_hi"] = df["base_mean"] + t["drift_sigma_watch"] * df["base_sd"]
        df["alert_hi"] = df["base_mean"] + t["drift_sigma_alert"] * df["base_sd"]
        expected_flags = df["base_mean"] * df["source_records"]
        kind, level = [], []
        for _, r in df.iterrows():
            k, lv = "", ""
            if not np.isnan(r["base_mean"]):
                exp = r["base_mean"] * r["source_records"]
                if r["exceptions_flagged"] == 0 and exp >= t["drift_zero_expected_min"]:
                    k, lv = "zero", "Alert"
                elif r["flag_rate"] > r["band_hi"]:
                    k, lv = "spike", ("Alert" if r["flag_rate"] > r["alert_hi"] else "Watch")
                elif r["band_lo"] > 0 and r["flag_rate"] < r["band_lo"]:
                    k, lv = "drop", "Watch"
            kind.append(k)
            level.append(lv)
        # A lone Watch-level day (no breach of the same kind the day before or after) is treated as noise.
        keep_kind, keep_level = list(kind), list(level)
        for i, (k, lv) in enumerate(zip(kind, level)):
            if k in ("spike", "drop") and lv == "Watch":
                near = (i > 0 and kind[i - 1] == k) or (i + 1 < len(kind) and kind[i + 1] == k)
                if not near:
                    keep_kind[i], keep_level[i] = "", ""
        df["breach"] = keep_kind
        df["breach_level"] = keep_level
        df["expected_flags"] = expected_flags
        frames.append(df)
    cols = ["run_id", "agent", "run_date", "records_processed", "source_records", "exceptions_flagged", "flag_rate",
            "base_mean", "band_lo", "band_hi", "alert_hi", "expected_flags", "breach", "breach_level"]
    return pd.concat(frames)[cols].reset_index(drop=True) if frames else pd.DataFrame(columns=cols)


def check_drift(series: pd.DataFrame) -> list[dict]:
    out = []
    for agent in AGENTS:
        s = series[(series["agent"] == agent) & (series["breach"] != "")]
        for kind in ("zero", "spike", "drop"):
            sub = s[s["breach"] == kind]
            for grp in _group_days(list(sub["run_date"]), max_gap=1 if kind == "zero" else 5):
                rows = sub[sub["run_date"].isin(grp)]
                level = _max_level(rows["breach_level"])
                peak = rows.loc[rows["flag_rate"].idxmax()] if kind != "drop" else rows.loc[rows["flag_rate"].idxmin()]
                span = f"{grp[0]:%b %d}" + (f" to {grp[-1]:%b %d}" if len(grp) > 1 else "")
                days = len(grp)
                if kind == "zero":
                    r = rows.iloc[0]
                    title = "Zero exceptions flagged on a normal-volume day"
                    detail = (f"The agent flagged nothing, but the baseline expects about {r['expected_flags']:.1f} flags for "
                              f"{int(r['source_records'])} source records. Processed volume was {int(r['records_processed'])} of "
                              f"{int(r['source_records'])}, which points to a feed or extract problem rather than a clean day.")
                    exp = f"About {r['expected_flags']:.1f} flags (baseline {r['base_mean']:.1%})"
                    obs = "0 flags"
                elif kind == "spike":
                    title = f"Flag rate above the baseline band for {days} day{'s' if days > 1 else ''}"
                    detail = (f"Peak {peak['flag_rate']:.1%} against a baseline of {peak['base_mean']:.1%} "
                              f"(band up to {peak['band_hi']:.1%}). A sustained jump usually follows a rule, threshold or data change.")
                    exp = f"At most {peak['band_hi']:.1%} (baseline {peak['base_mean']:.1%})"
                    obs = f"Peak {peak['flag_rate']:.1%} over {days} day{'s' if days > 1 else ''}"
                else:
                    title = f"Flag rate below the baseline band for {days} day{'s' if days > 1 else ''}"
                    detail = (f"Low {peak['flag_rate']:.1%} against a baseline of {peak['base_mean']:.1%} "
                              f"(band down to {peak['band_lo']:.1%}). A sustained drop can mean a broken rule or missing data.")
                    exp = f"At least {peak['band_lo']:.1%}"
                    obs = f"Low {peak['flag_rate']:.1%}"
                out.append(_finding(agent, "MON-03", level, grp[0], grp[-1], title + f" ({span})" if kind != "zero" else title,
                                    detail, exp, obs, run_ids=list(rows["run_id"]), kind=kind))
    return out


# ---------------------------------------------------------------------------------------------
# MON-04 AI output validation
# ---------------------------------------------------------------------------------------------
def validate_findings(val: pd.DataFrame, ref: pd.DataFrame) -> pd.DataFrame:
    """Check each sampled AI finding: does the cited ID exist, does the dollar figure match, is the format valid."""
    t = THRESHOLDS
    df = val.copy()
    ref_amt = {(r["agent"], r["record_id"]): float(r["source_amount"]) for _, r in ref.iterrows()}
    df["source_amount"] = [ref_amt.get((a, i), np.nan) for a, i in zip(df["agent"], df["cited_record_id"])]
    df["cited_amount_num"] = pd.to_numeric(df["cited_amount"], errors="coerce")
    df["id_found"] = ~df["source_amount"].isna()
    df["amount_ok"] = df["id_found"] & ((df["cited_amount_num"] - df["source_amount"]).abs() <= t["amount_tolerance"])
    problems, ok = [], []
    for _, r in df.iterrows():
        missing = [f for f in REQUIRED_FINDING_FIELDS if not str(r[f]).strip()]
        bad_code = str(r["rule_code"]).strip() != "" and r["rule_code"] not in VALID_RULE_CODES.get(r["agent"], set())
        reasons = []
        if missing:
            reasons.append("missing " + ", ".join(missing))
        if bad_code:
            reasons.append(f"unknown rule code {r['rule_code']}")
        problems.append("; ".join(reasons))
        ok.append(not reasons)
    df["format_ok"] = ok
    df["format_problem"] = problems

    def result(r) -> str:
        if not r["id_found"]:
            return "Fail: ID not found"
        if not r["amount_ok"]:
            return "Fail: amount mismatch"
        if not r["format_ok"]:
            return "Fail: format"
        return "Pass"

    df["result"] = df.apply(result, axis=1) if len(df) else []
    return df


def check_validation(checked: pd.DataFrame) -> list[dict]:
    out = []
    for _, r in checked[checked["result"] != "Pass"].iterrows():
        d = pd.Timestamp(r["run_date"])
        if r["result"] == "Fail: ID not found":
            level, title = "Alert", f"AI finding cites record {r['cited_record_id']}, which does not exist"
            detail = (f"The finding names {r['cited_record_id']}, but the source system has no such record. "
                      "The AI wrote a plausible-looking reference that was not in the data it was given.")
            exp, obs = "A record ID that exists in the source system", f"{r['cited_record_id']} not found"
        elif r["result"] == "Fail: amount mismatch":
            level, title = "Alert", f"AI finding quotes {r['cited_amount_num']:,.2f} but the source record shows {r['source_amount']:,.2f}"
            detail = (f"The dollar figure in the narrative for {r['cited_record_id']} differs from the source amount by "
                      f"{abs(r['cited_amount_num'] - r['source_amount']):,.2f} (tolerance {THRESHOLDS['amount_tolerance']:.2f}).")
            exp, obs = f"{r['source_amount']:,.2f} (source)", f"{r['cited_amount_num']:,.2f} (in the finding)"
        else:
            level, title = "Watch", f"AI finding fails the format check ({r['format_problem']})"
            detail = "A required field is blank or the rule code is not one the agent is allowed to emit, so the finding cannot be routed or traced."
            exp, obs = "All required fields filled; rule code in the rule set", r["format_problem"]
        out.append(_finding(r["agent"], "MON-04", level, d, d, title, detail, exp, obs,
                            run_ids=[r["run_id"]], record_ids=[r["cited_record_id"]], kind=r["finding_id"]))
    return out


# ---------------------------------------------------------------------------------------------
# MON-05 reviewer dismiss-rate trend
# ---------------------------------------------------------------------------------------------
def dismiss_series(runs: pd.DataFrame) -> pd.DataFrame:
    """Daily: dismiss rate over the last 14 days, the earlier baseline rate, and the gap in points."""
    t = THRESHOLDS
    frames = []
    for agent in AGENTS:
        df = runs[runs["agent"] == agent].set_index("run_date").sort_index()
        dis = df["reviewer_dismissed"]
        tot = df["reviewer_confirmed"] + df["reviewer_dismissed"]
        rows = []
        for d in df.index:
            r0 = d - timedelta(days=t["dismiss_recent_days"] - 1)
            b0, b1 = d - timedelta(days=t["dismiss_baseline_start"]), d - timedelta(days=t["dismiss_baseline_end"])
            rn, rd = tot[(tot.index >= r0) & (tot.index <= d)].sum(), dis[(dis.index >= r0) & (dis.index <= d)].sum()
            bmask = (tot.index >= b0) & (tot.index <= b1)
            bn, bd = tot[bmask].sum(), dis[bmask].sum()
            nbase_days = int(bmask.sum())
            ok = rn >= t["dismiss_min_dispositions"] and bn >= t["dismiss_min_dispositions"] and nbase_days >= 20
            recent = rd / rn if rn else np.nan
            base = bd / bn if (bn and ok) else np.nan
            delta = (recent - base) * 100 if ok else np.nan
            level = ""
            if ok:
                level = "Alert" if delta >= t["dismiss_alert_pts"] else ("Watch" if delta >= t["dismiss_watch_pts"] else "")
            rows.append({"agent": agent, "run_date": d, "recent_rate": recent, "base_rate": base, "delta_pts": delta,
                         "recent_n": int(rn), "level": level})
        frames.append(pd.DataFrame(rows))
    return pd.concat(frames).reset_index(drop=True)


def check_dismiss(series: pd.DataFrame, runs: pd.DataFrame) -> list[dict]:
    out = []
    for agent in AGENTS:
        s = series[(series["agent"] == agent) & (series["level"] != "")]
        for grp in _group_days(list(s["run_date"]), max_gap=7):
            rows = s[s["run_date"].isin(grp)]
            peak = rows.loc[rows["delta_pts"].idxmax()]
            level = _max_level(rows["level"])
            ids = list(runs[(runs["agent"] == agent) & (runs["run_date"] >= grp[0]) & (runs["run_date"] <= grp[-1])]["run_id"])
            out.append(_finding(
                agent, "MON-05", level, grp[0], grp[-1],
                f"Dismiss rate {peak['recent_rate']:.0%} over 14 days vs {peak['base_rate']:.0%} baseline (+{peak['delta_pts']:.0f} pts)",
                f"Reviewers are dismissing a growing share of this agent's flags. Peak gap {peak['delta_pts']:.0f} points on "
                f"{peak['run_date']:%b %d}. Rising dismissals usually mean the rules are producing false positives, a data "
                "change, or reviewers losing confidence in the output.",
                f"Within {THRESHOLDS['dismiss_watch_pts']:.0f} points of the {peak['base_rate']:.0%} baseline",
                f"+{peak['delta_pts']:.0f} points ({peak['recent_rate']:.0%})", run_ids=ids, kind="dismiss"))
    return out


# ---------------------------------------------------------------------------------------------
# MON-06 change control
# ---------------------------------------------------------------------------------------------
def change_findings(changes: pd.DataFrame, as_of: date) -> pd.DataFrame:
    """Per change: approval and re-test findings, as of the date (adds finding, level, age_days)."""
    t = THRESHOLDS
    df = changes[changes["change_date"] <= _ts(as_of)].copy()
    df["age_days"] = (_ts(as_of) - df["change_date"]).dt.days
    findings, levels = [], []
    for _, r in df.iterrows():
        parts, lv = [], "Healthy"
        if not str(r["approved_by"]).strip():
            parts.append("No approval recorded")
            lv = "Alert"
        if r["retest_status"] != "Complete":
            if r["age_days"] > t["retest_grace_days"]:
                parts.append(f"Not re-tested after {r['age_days']} days")
                lv = "Alert"
            else:
                parts.append(f"Re-test pending (day {r['age_days']} of {t['retest_grace_days']})")
                lv = _max_level([lv, "Watch"])
        findings.append("; ".join(parts) if parts else "Approved and re-tested")
        levels.append(lv)
    df["finding"] = findings
    df["level"] = levels
    return df


def check_changes(changes: pd.DataFrame, as_of: date) -> list[dict]:
    out = []
    t = THRESHOLDS
    for _, r in change_findings(changes, as_of).iterrows():
        if not str(r["approved_by"]).strip():
            out.append(_finding(
                r["agent"], "MON-06", "Alert", r["change_date"], r["change_date"],
                f"{r['change_type']} change {r['change_id']} made with no recorded approval",
                f"{r['description']} ({r['version_from'] or 'n/a'} to {r['version_to'] or 'n/a'}) was made by {r['changed_by']} "
                "and the change log has no approver, so the change was not authorised under change management.",
                "A named approver before the change goes live", "No approver on record", change_id=r["change_id"], kind="unapproved"))
        if r["retest_status"] != "Complete":
            late = r["age_days"] > t["retest_grace_days"]
            out.append(_finding(
                r["agent"], "MON-06", "Alert" if late else "Watch", r["change_date"], r["change_date"],
                (f"{r['change_type']} change {r['change_id']} still not re-tested {r['age_days']} days later" if late
                 else f"{r['change_type']} change {r['change_id']}: re-test pending"),
                f"{r['description']} ({r['version_from'] or 'n/a'} to {r['version_to'] or 'n/a'}). Re-test status: {r['retest_status']}"
                + (f", planned {r['retest_date']:%b %d}" if pd.notna(r["retest_date"]) else "") + ". "
                + ("The agent has been running the changed setting without evidence that it still behaves as intended." if late
                   else "The re-test is inside the grace period."),
                f"Re-test complete within {t['retest_grace_days']} days", f"{r['retest_status']} after {r['age_days']} days",
                change_id=r["change_id"], kind="no_retest" if late else "retest_pending"))
    return out


def change_impact(runs: pd.DataFrame, changes: pd.DataFrame, as_of: date, days: int = 14) -> pd.DataFrame:
    """Mean flag rate and dismiss rate in the 14 days before and after each change (NaN if under 7 days after)."""
    rows = []
    done = runs[(runs["status"] == "Completed") & (runs["run_date"] <= _ts(as_of))]
    for _, c in changes[changes["change_date"] <= _ts(as_of)].iterrows():
        a = done[done["agent"] == c["agent"]]
        before = a[(a["run_date"] < c["change_date"]) & (a["run_date"] >= c["change_date"] - timedelta(days=days))]
        after = a[(a["run_date"] >= c["change_date"]) & (a["run_date"] < c["change_date"] + timedelta(days=days))]

        def rate(x, num, den):
            d = x[den].sum()
            return x[num].sum() / d if d else np.nan

        enough = len(after) >= 7
        rows.append({
            "change_id": c["change_id"],
            "flag_rate_before": rate(before, "exceptions_flagged", "records_processed"),
            "flag_rate_after": rate(after, "exceptions_flagged", "records_processed") if enough else np.nan,
            "dismiss_before": rate(before, "reviewer_dismissed", "exceptions_flagged"),
            "dismiss_after": rate(after, "reviewer_dismissed", "exceptions_flagged") if enough else np.nan,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------------------------
# Putting it together
# ---------------------------------------------------------------------------------------------
@dataclass
class MonitorResult:
    as_of: date
    lookback: int
    alerts: pd.DataFrame
    status: dict            # agent -> "Healthy" | "Watch" | "Alert"
    scorecard: pd.DataFrame  # rows = rule id, columns = agents, values = level
    drift: pd.DataFrame
    dismiss: pd.DataFrame
    recon: pd.DataFrame
    run_status: pd.DataFrame
    validation: pd.DataFrame
    changes: pd.DataFrame
    runs: pd.DataFrame


def evaluate(runs: pd.DataFrame, changes: pd.DataFrame, val: pd.DataFrame, ref: pd.DataFrame,
             as_of: date = AS_OF_DEFAULT, lookback: int | None = None) -> MonitorResult:
    lookback = lookback or THRESHOLDS["status_lookback_days"]
    first = runs["run_date"].min()
    runs = runs[runs["run_date"] <= _ts(as_of)].reset_index(drop=True)
    val = val[pd.to_datetime(val["run_date"]) <= _ts(as_of)]
    drift = drift_series(runs)
    dis = dismiss_series(runs)
    checked = validate_findings(val, ref)
    findings = (check_completeness(runs, as_of, first) + check_reconciliation(runs) + check_drift(drift)
                + check_validation(checked) + check_dismiss(dis, runs) + check_changes(changes, as_of))
    cols = ["agent", "rule_id", "level", "start_date", "end_date", "title", "detail", "expected", "observed",
            "run_ids", "record_ids", "change_id", "kind"]
    alerts = pd.DataFrame(findings, columns=cols)
    if alerts.empty:
        alerts["alert_id"] = []
        alerts["in_window"] = []
        alerts["rule"] = []
    else:
        alerts = alerts.sort_values(["end_date", "agent", "rule_id", "title"]).reset_index(drop=True)
        alerts.insert(0, "alert_id", [f"AL-{i + 1:03d}" for i in range(len(alerts))])
        cutoff = _ts(as_of) - timedelta(days=lookback - 1)
        # Change-control findings stay open until fixed, whatever the date of the change.
        alerts["in_window"] = (alerts["end_date"] >= cutoff) | (alerts["rule_id"] == "MON-06")
        alerts["rule"] = alerts["rule_id"].map(RULE_NAME)
    live = alerts[alerts["in_window"]] if len(alerts) else alerts
    status, score = {}, {}
    for agent in AGENTS:
        sub = live[live["agent"] == agent] if len(live) else live
        status[agent] = _max_level(list(sub["level"]) + ["Healthy"]) if len(sub) else "Healthy"
        for r in RULES:
            rs = sub[sub["rule_id"] == r["id"]] if len(sub) else sub
            score.setdefault(r["id"], {})[agent] = _max_level(list(rs["level"]) + ["Healthy"]) if len(rs) else "Healthy"
    scorecard = pd.DataFrame(score).T[AGENTS]
    return MonitorResult(as_of=as_of, lookback=lookback, alerts=alerts, status=status, scorecard=scorecard,
                         drift=drift, dismiss=dis, recon=reconciliation_table(runs),
                         run_status=daily_run_status(runs, as_of, first), validation=checked,
                         changes=change_findings(changes, as_of), runs=runs)


def agent_summary(res: MonitorResult, agent: str) -> dict:
    """Headline numbers for an agent's status tile (last lookback days)."""
    cutoff = _ts(res.as_of) - timedelta(days=res.lookback - 1)
    sched = res.run_status[(res.run_status["agent"] == agent) & (res.run_status["run_date"] >= cutoff)]
    runs = res.runs[(res.runs["agent"] == agent) & (res.runs["run_date"] >= cutoff) & (res.runs["status"] == "Completed")]
    d = res.dismiss[(res.dismiss["agent"] == agent)].sort_values("run_date")
    drift = res.drift[res.drift["agent"] == agent].sort_values("run_date")
    last = drift.iloc[-1] if len(drift) else None
    live = res.alerts[(res.alerts["agent"] == agent) & res.alerts["in_window"]] if len(res.alerts) else res.alerts
    return {
        "runs_on_schedule": int((sched["state"] == "On schedule").sum()),
        "runs_expected": int(len(sched)),
        "flag_rate": (runs["exceptions_flagged"].sum() / runs["records_processed"].sum()) if runs["records_processed"].sum() else np.nan,
        "baseline": float(last["base_mean"]) if last is not None else np.nan,
        "dismiss_rate": float(d.iloc[-1]["recent_rate"]) if len(d) else np.nan,
        "dismiss_baseline": float(d.iloc[-1]["base_rate"]) if len(d) else np.nan,
        "open_alerts": int(len(live)),
        "alert_level": int((live["level"] == "Alert").sum()) if len(live) else 0,
        "watch_level": int((live["level"] == "Watch").sum()) if len(live) else 0,
    }


def trigger_cells(runs_view: pd.DataFrame, alerts: pd.DataFrame) -> pd.DataFrame:
    """Level ('Alert' / 'Watch' / '') for each run-log cell that triggered a rule, same shape as runs_view."""
    marks = pd.DataFrame("", index=runs_view.index, columns=runs_view.columns)
    if alerts.empty:
        return marks
    dates = pd.to_datetime(runs_view["run_date"])
    for _, a in alerts.iterrows():
        cols = KIND_COLUMNS.get(a["kind"]) or RULE_COLUMNS.get(a["rule_id"], [])
        cols = [c for c in cols if c in marks.columns]
        if not cols:
            continue
        mask = (runs_view["agent"] == a["agent"]) & (dates >= a["start_date"]) & (dates <= a["end_date"])
        ids = [i for i in str(a["run_ids"]).split("|") if i]
        if ids:
            mask &= runs_view["run_id"].isin(ids)
        for c in cols:
            for idx in marks.index[mask]:
                if LEVEL_RANK.get(a["level"], 0) > LEVEL_RANK.get(marks.at[idx, c] or "Healthy", 0):
                    marks.at[idx, c] = a["level"]
    return marks
