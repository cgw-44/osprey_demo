#!/usr/bin/env python3
"""Seeded generator for the synthetic data behind the Audit Agent Health Monitor.

Run from anywhere:   python agent_monitor_demo/generate_data.py

Writes five CSVs next to this file (same seed gives the same files):
  run_log.csv              one row per scheduled agent run, about 90 days, two agents
  change_log.csv           model, prompt, rule and threshold changes with approval and re-test status
  ai_output_validation.csv a sample of AI-written findings (all failing ones plus a random sample of passing ones)
  source_reference.csv     the source-system amounts the validation step looks cited record IDs up in
  planted_issues.csv       the answer key: issues planted for the monitoring rules to catch

Everything is synthetic. Volumes are illustrative of a full franchise estate and are larger than the
small sample files in the other demos. "Source dollars" are the room-rate dollars of the overrides the
rate agent should review, and the royalty dollars paid on the submissions the royalty agent should check.
"""

from __future__ import annotations

import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = 2026
END = date(2026, 12, 9)
DAYS = 90
START = END - timedelta(days=DAYS - 1)
DOL = chr(36)

RATE = "Rate-Override Agent"
ROYALTY = "Royalty Audit Agent"

RUN_FIELDS = [
    "run_id", "agent", "run_date", "scheduled_time", "start_time", "end_time", "status",
    "source_records", "records_processed", "source_dollars", "processed_dollars",
    "exceptions_flagged", "ai_findings_generated", "ai_findings_failed_validation",
    "reviewer_confirmed", "reviewer_dismissed", "reviewer_pending",
    "rule_version", "prompt_version", "model_version", "run_note",
]
CHANGE_FIELDS = [
    "change_id", "agent", "change_date", "change_type", "description", "version_from", "version_to",
    "changed_by", "approved_by", "approval_date", "retest_status", "retest_date",
]
VAL_FIELDS = [
    "finding_id", "run_id", "agent", "run_date", "rule_code", "cited_record_id", "cited_amount",
    "narrative", "recommended_action",
]
REF_FIELDS = ["record_id", "agent", "source_amount", "source_note"]

RATE_CODES = ["R01_AFTER_HOURS", "R02_LARGE_VARIANCE", "R03_MODERATE_VARIANCE", "R04_MISSING_APPROVAL",
              "R05_ELEVATED_USER_VOLUME"]
ROYALTY_CODES = ["R01_REVENUE_MISMATCH_LARGE", "R02_REVENUE_MISMATCH_MODERATE", "R03_ROYALTY_RATE_MISMATCH",
                 "R04_MISSING_SUBMISSION", "R05_HISTORY_SPIKE_DROP", "R06_LATE_SUBMISSION",
                 "R07_MARKETING_FEE_MISMATCH", "R08_NIGHTS_MISMATCH"]

D = date  # shorthand for the planted dates below
RATE_CHANGE = D(2026, 11, 17)  # threshold change: large-variance cut-off lowered from 35% to 25%

# Planted problems (the dates are what the monitoring rules should find).
P_MISSED = (RATE, D(2026, 10, 3))
P_LATE_WATCH = (RATE, D(2026, 10, 15), 72)       # started 72 minutes late
P_LATE_ALERT = (RATE, D(2026, 11, 14), 222)      # started 3 h 42 min late
P_RECON_RATE = (RATE, D(2026, 10, 21))           # 11 records dropped, dollars about 8% short
P_OUTAGE = (RATE, D(2026, 11, 6))                # PMS feed delivered one property group; zero flags
P_FAILED = (ROYALTY, D(2026, 10, 19))            # run failed (CRS extract timeout)
P_RECON_ROY = (ROYALTY, D(2026, 11, 2))          # records tie, royalty dollars 0.6% short
DISMISS_RAMP_START = D(2026, 10, 28)

# AI output failures: (agent, date, kind). kind: id, amount, format
AI_FAILS = [
    (RATE, D(2026, 10, 26), "format"),
    (RATE, D(2026, 11, 19), "amount"),
    (RATE, D(2026, 12, 2), "id"),
    (ROYALTY, D(2026, 11, 12), "amount"),
    (ROYALTY, D(2026, 11, 23), "id"),
    (ROYALTY, D(2026, 12, 6), "format"),
]


def versions(agent: str, d: date) -> tuple[str, str, str]:
    model = "m-2026.09" if d < D(2026, 9, 29) else "m-2026.10"
    if agent == RATE:
        rule = "v1.5" if d >= RATE_CHANGE else "v1.4"
        prompt = "p2.2" if d >= D(2026, 10, 8) else "p2.1"
    else:
        rule = "v2.3" if d >= D(2026, 10, 14) else "v2.2"
        prompt = "p3.1" if d >= D(2026, 11, 30) else "p3.0"
    return rule, prompt, model


def hhmm(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M")


def binom(rng: random.Random, n: int, p: float) -> int:
    return sum(1 for _ in range(n) if rng.random() < p)


def build_runs() -> list[dict]:
    rows: list[dict] = []
    for agent, sched, tag in ((RATE, (2, 0), "RO"), (ROYALTY, (5, 30), "RY")):
        rng = random.Random(f"{SEED}-{agent}")
        for i in range(DAYS):
            d = START + timedelta(days=i)
            if (agent, d) == P_MISSED:
                continue  # the scheduled run never happened: no row at all
            scheduled = datetime(d.year, d.month, d.day, *sched)
            rule, prompt, model = versions(agent, d)
            row = {"run_id": f"{tag}-{d:%Y%m%d}", "agent": agent, "run_date": d.isoformat(),
                   "scheduled_time": hhmm(scheduled), "rule_version": rule, "prompt_version": prompt,
                   "model_version": model, "run_note": ""}
            delay = max(0, int(rng.gauss(3, 2)))
            if agent == RATE:
                n = max(95, round(rng.gauss(140, 13)))
                if d.weekday() in (4, 5):
                    n = round(n * 1.08)
                src_dollars = round(n * rng.gauss(168, 4) + rng.gauss(0, 300), 2)
                p_flag = 0.035 if d < RATE_CHANGE else 0.11
                dur = rng.randint(6, 9)
            else:
                n = max(22, round(rng.gauss(36, 5)))
                src_dollars = round(n * rng.gauss(9400, 650), 2)
                p_flag = 0.12
                dur = rng.randint(11, 16)
            processed, proc_dollars = n, src_dollars
            if (agent, d) == (P_LATE_WATCH[0], P_LATE_WATCH[1]):
                delay = P_LATE_WATCH[2]
                row["run_note"] = "Scheduler queue backed up behind a patch window"
            if (agent, d) == (P_LATE_ALERT[0], P_LATE_ALERT[1]):
                delay = P_LATE_ALERT[2]
                row["run_note"] = "Scheduler host restarted; run started manually"
            if (agent, d) == P_RECON_RATE:
                processed = n - 11
                proc_dollars = round(src_dollars * 0.919, 2)
                row["run_note"] = "Property group P005-P006 file skipped (encoding error)"
            if (agent, d) == P_OUTAGE:
                processed = 23
                proc_dollars = round(src_dollars * 23 / n, 2)
                row["run_note"] = "PMS feed delivered one property group only"
            if (agent, d) == P_RECON_ROY:
                proc_dollars = round(src_dollars * 0.9938, 2)
                row["run_note"] = "Late-posted adjustment not in the extract"
            start = scheduled + timedelta(minutes=delay)
            if (agent, d) == P_FAILED:
                row.update(status="Failed", start_time=hhmm(start), end_time=hhmm(start + timedelta(minutes=31)),
                           source_records=n, records_processed=0, source_dollars=src_dollars, processed_dollars=0,
                           exceptions_flagged=0, ai_findings_generated=0, ai_findings_failed_validation=0,
                           reviewer_confirmed=0, reviewer_dismissed=0, reviewer_pending=0,
                           run_note="CRS extract timed out after 30 minutes")
                rows.append(row)
                continue
            if (agent, d) == P_OUTAGE:
                flags = 0
            else:
                flags = binom(rng, processed, p_flag)
                flags = max(1, flags)  # a normal day is never a zero-flag day by chance
            # Reviewer outcomes: dismissals creep up for the royalty agent; the rate agent's extra flags after
            # the threshold change are mostly dismissed.
            if agent == ROYALTY:
                ramp = max(0, (d - DISMISS_RAMP_START).days) / (END - DISMISS_RAMP_START).days
                p_dis = 0.22 + 0.26 * ramp
            else:
                p_dis = 0.22 if d < RATE_CHANGE else 0.60
            age = (END - d).days
            review_p = 1.0 if age >= 4 else (0.5 if age >= 2 else 0.0)
            # Stochastic rounding keeps the day-to-day noise small so the trend, not luck, drives the alerts.
            reviewed = sum(1 for _ in range(flags) if rng.random() < review_p)
            dis = min(reviewed, int(reviewed * p_dis + rng.random()))
            conf = reviewed - dis
            row.update(status="Completed", start_time=hhmm(start), end_time=hhmm(start + timedelta(minutes=dur)),
                       source_records=n, records_processed=processed, source_dollars=src_dollars,
                       processed_dollars=proc_dollars, exceptions_flagged=flags, ai_findings_generated=flags,
                       ai_findings_failed_validation=0, reviewer_confirmed=conf, reviewer_dismissed=dis,
                       reviewer_pending=flags - conf - dis)
            rows.append(row)
    return rows


def build_changes() -> list[dict]:
    pri = "Priya Nair (Audit Technology Lead)"
    dana = "Dana Whitfield (Chief Audit Executive)"
    marcus = "Marcus Bell (Developer)"
    rows = [
        ("C-101", RATE, "2026-09-29", "Model", "Cloud AI service model upgraded for finding summaries", "m-2026.09", "m-2026.10", pri, dana, "2026-09-28", "Complete", "2026-10-02"),
        ("C-102", ROYALTY, "2026-09-29", "Model", "Cloud AI service model upgraded for finding summaries", "m-2026.09", "m-2026.10", pri, dana, "2026-09-28", "Complete", "2026-10-02"),
        ("C-103", RATE, "2026-10-08", "Prompt", "Summary prompt reworded to shorten findings", "p2.1", "p2.2", marcus, "", "", "Complete", "2026-10-09"),
        ("C-104", ROYALTY, "2026-10-14", "Threshold", "Royalty variance tolerance raised from 1.0% to 1.5%", "v2.2", "v2.3", pri, dana, "2026-10-13", "Complete", "2026-10-16"),
        ("C-105", RATE, "2026-11-17", "Threshold", "Large-variance cut-off lowered from 35% to 25% of the original rate", "v1.4", "v1.5", marcus, dana, "2026-11-16", "Not performed", ""),
        ("C-106", ROYALTY, "2026-11-30", "Prompt", "Summary prompt changed to add a franchisee-contact line", "p3.0", "p3.1", pri, dana, "2026-11-29", "Scheduled", "2026-12-12"),
        ("C-107", RATE, "2026-12-01", "Reference data", "Closed property P008 added to the exclusion list", "", "", pri, dana, "2026-11-30", "Complete", "2026-12-02"),
    ]
    return [dict(zip(CHANGE_FIELDS, r)) for r in rows]


def build_validation(runs: list[dict]) -> tuple[list[dict], list[dict]]:
    rng = random.Random(f"{SEED}-validation")
    used: dict[str, set[str]] = {RATE: set(), ROYALTY: set()}
    ref: list[dict] = []
    val: list[dict] = []
    seq = 0

    def new_record(agent: str) -> tuple[str, float, dict]:
        if agent == RATE:
            while True:
                rid = f"OV{rng.randint(20000, 29999)}"
                if rid not in used[agent]:
                    break
            orig = round(rng.uniform(150, 260), 2)
            pct = round(rng.uniform(9, 46), 1)
            amt = round(orig * pct / 100, 2)
            code = rng.choice(RATE_CODES)
            ctx = {"prop": f"P{rng.randint(1, 8):03d}", "user": f"U{rng.randint(101, 115)}", "pct": pct, "code": code}
            note = "Rate discount (original rate minus override rate), USD"
        else:
            while True:
                rid = f"F{rng.randint(1, 28):03d}:2026-{rng.randint(6, 11):02d}"
                if rid not in used[agent]:
                    break
            amt = round(rng.uniform(900, 30000), 2)
            code = rng.choice(ROYALTY_CODES)
            ctx = {"pct": round(rng.uniform(1.2, 9.5), 1), "code": code}
            note = "Royalty difference (expected minus paid), USD"
        used[agent].add(rid)
        ref.append({"record_id": rid, "agent": agent, "source_amount": f"{amt:.2f}", "source_note": note})
        return rid, amt, ctx

    def narrative(agent: str, rid: str, amt: float, ctx: dict) -> tuple[str, str]:
        if agent == RATE:
            text = (f"{rid} at {ctx['prop']}: user {ctx['user']} lowered the room rate by {DOL}{amt:,.2f} "
                    f"({ctx['pct']}%); flagged under {ctx['code']}.")
            action = "Ask the property manager for the guest folio and approval evidence."
        else:
            text = (f"{rid}: royalty paid was {DOL}{amt:,.2f} below the expected royalty "
                    f"({ctx['pct']}% of expected); flagged under {ctx['code']}.")
            action = "Request the franchisee's revenue reconciliation and compare it to the CRS."
        return text, action

    fail_map = {(a, d.isoformat()): k for a, d, k in AI_FAILS}
    for r in runs:
        if r["status"] != "Completed" or int(r["exceptions_flagged"]) == 0:
            continue
        agent, d = r["agent"], r["run_date"]
        fails = [fail_map[(agent, d)]] if (agent, d) in fail_map else []
        n_pass = min(int(r["exceptions_flagged"]), 1 + (rng.random() < 0.5))
        for kind in ["ok"] * n_pass + fails:
            seq += 1
            rid, amt, ctx = new_record(agent)
            text, action = narrative(agent, rid, amt, ctx)
            cited_id, cited_amt, code = rid, amt, ctx["code"]
            if kind == "id":
                # a plausible-looking ID that is not in the source system
                ref.pop()
                used[agent].discard(rid)
                cited_id = "OV20" + str(rng.randint(100, 999)) if agent == RATE else "F044:2026-10"
                text = text.replace(rid, cited_id)
            elif kind == "amount":
                cited_amt = round(amt + rng.choice([-1, 1]) * round(amt * 0.23, 2), 2)
                text = text.replace(f"{DOL}{amt:,.2f}", f"{DOL}{cited_amt:,.2f}")
            elif kind == "format":
                if agent == RATE:
                    action = ""
                else:
                    code = "R09_ROUNDING_DIFF"
                    text = text.replace(ctx["code"], code)
            val.append({"finding_id": f"F-{seq:04d}", "run_id": r["run_id"], "agent": agent, "run_date": d,
                        "rule_code": code, "cited_record_id": cited_id, "cited_amount": f"{cited_amt:.2f}",
                        "narrative": text, "recommended_action": action})
            if kind != "ok":
                r["ai_findings_failed_validation"] = int(r["ai_findings_failed_validation"]) + 1
    return val, ref


def planted() -> list[dict]:
    rows = [
        ("PI-01", RATE, "2026-10-03", "Scheduled run never happened (no log row)", "MON-01", "Alert"),
        ("PI-02", RATE, "2026-10-15", "Run started 72 minutes late", "MON-01", "Watch"),
        ("PI-03", RATE, "2026-11-14", "Run started 3 h 42 min late after a scheduler restart", "MON-01", "Alert"),
        ("PI-04", RATE, "2026-10-21", "11 records dropped and dollars about 8% short vs the source control total", "MON-02", "Alert"),
        ("PI-05", RATE, "2026-11-06", "PMS feed outage: one property group delivered, zero exceptions flagged", "MON-02 and MON-03", "Alert"),
        ("PI-06", RATE, "2026-11-17", "Large-variance cut-off lowered 35% to 25%; flag rate jumps and stays up", "MON-03", "Watch/Alert"),
        ("PI-07", RATE, "2026-11-17", "Threshold change approved but never re-tested", "MON-06", "Alert"),
        ("PI-08", RATE, "2026-10-08", "Prompt change with no approval recorded", "MON-06", "Alert"),
        ("PI-09", RATE, "2026-10-26", "AI finding missing its recommended action (format)", "MON-04", "Watch"),
        ("PI-10", RATE, "2026-11-19", "AI finding quotes a dollar figure that does not match the source", "MON-04", "Alert"),
        ("PI-11", RATE, "2026-12-02", "AI finding cites a record ID that does not exist", "MON-04", "Alert"),
        ("PI-12", RATE, "2026-11-17", "Reviewers dismiss most of the extra flags after the threshold change", "MON-05", "Alert"),
        ("PI-13", ROYALTY, "2026-10-19", "Run failed (CRS extract timeout)", "MON-01", "Alert"),
        ("PI-14", ROYALTY, "2026-11-02", "Records tie but royalty dollars 0.6% short (late-posted adjustment)", "MON-02", "Watch"),
        ("PI-15", ROYALTY, "2026-11-12", "AI finding quotes a dollar figure that does not match the source", "MON-04", "Alert"),
        ("PI-16", ROYALTY, "2026-11-23", "AI finding cites a record ID that does not exist", "MON-04", "Alert"),
        ("PI-17", ROYALTY, "2026-12-06", "AI finding uses a rule code that is not in the rule set (format)", "MON-04", "Watch"),
        ("PI-18", ROYALTY, "2026-10-28", "Reviewer dismiss rate creeps up from about 22% toward 50%", "MON-05", "Watch"),
        ("PI-19", ROYALTY, "2026-11-30", "Prompt change approved; re-test scheduled but not yet done", "MON-06", "Watch"),
    ]
    return [dict(zip(["issue_id", "agent", "date", "issue", "expected_rule", "expected_level"], r)) for r in rows]


def write(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    runs = build_runs()
    val, ref = build_validation(runs)
    write(HERE / "run_log.csv", RUN_FIELDS, runs)
    write(HERE / "change_log.csv", CHANGE_FIELDS, build_changes())
    write(HERE / "ai_output_validation.csv", VAL_FIELDS, val)
    write(HERE / "source_reference.csv", REF_FIELDS, ref)
    pl = planted()
    write(HERE / "planted_issues.csv", list(pl[0]), pl)
    print(f"run_log {len(runs)} rows, validation sample {len(val)}, reference {len(ref)}")


if __name__ == "__main__":
    main()
