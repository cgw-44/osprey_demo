#!/usr/bin/env python3
"""Royalty / franchise-fee exception audit agent (entrypoint).

"Audit agent" in the practical internal-audit sense: a re-runnable routine that
  1. pulls the data (franchisee-reported revenue, central reservation system (CRS)
     revenue, contract master),
  2. applies the control tests in rules.json,
  3. optionally calls an LLM to rank / summarize the flagged items (non-blocking),
  4. produces a lead sheet (CSV + Excel workpaper), and
  5. hands it to a reviewer.

Run on demand or on a schedule (for example monthly with --period).
Rules, scoring and logging use only the Python standard library; the Excel workpaper
uses openpyxl when installed (otherwise a Markdown control-test summary is written).
"""

from __future__ import annotations

import argparse
import calendar
import csv
import json
import statistics
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Trigger-cell fills: deep crimson vs gold, distinct in hue and lightness for dark mode.
# Text colour is chosen per fill for WCAG AA contrast (see highlight_text).
HIGHLIGHT_HIGH = "B91C1C"
HIGHLIGHT_MODERATE = "E8B923"
HIGHLIGHT_HIGH_TEXT = "FFFFFF"
HIGHLIGHT_MODERATE_TEXT = "000000"
# Brighter red for "High" tier *text* on the dark table (the fill itself is too dark to use as text).
TIER_HIGH = "F05252"
TIER_MODERATE = HIGHLIGHT_MODERATE

LEAD_FIELDS = [
    "rank", "item_id", "property_id", "period",
    "reported_revenue", "crs_revenue", "revenue_variance_amt", "revenue_variance_pct",
    "reported_nights", "crs_nights", "nights_variance_pct",
    "royalty_rate_applied", "royalty_paid", "expected_royalty",
    "royalty_variance_amt", "royalty_variance_pct",
    "marketing_paid", "expected_marketing", "marketing_variance_pct",
    "submission_date", "days_late",
    "history_baseline_revenue", "history_change_pct",
    "est_royalty_exposure",
    "rules_fired", "reasons", "risk_score", "risk_tier",
    "ai_rank", "ai_note", "context_badge", "context_note", "suggested_action",
]
# The CSV also carries the deterministic history facts (JSON) that feed the optional AI context
# note. They stay out of the Excel workpaper, which uses LEAD_FIELDS only.
CSV_FIELDS = LEAD_FIELDS + ["history_facts"]
MONEY_FIELDS = {"reported_revenue", "crs_revenue", "revenue_variance_amt", "royalty_paid",
                "expected_royalty", "royalty_variance_amt", "marketing_paid",
                "expected_marketing", "history_baseline_revenue", "est_royalty_exposure"}
PCT_FIELDS = {"revenue_variance_pct", "nights_variance_pct", "royalty_variance_pct",
              "marketing_variance_pct", "history_change_pct"}
INT_FIELDS = {"rank", "reported_nights", "crs_nights", "days_late", "risk_score", "ai_rank"}


# ----------------------------------------------------------------------------- loading
def load_rules(path: Path) -> dict:
    with Path(path).open(encoding="utf-8") as fh:
        config = json.load(fh)
    if "rules" not in config or "score_threshold" not in config:
        raise ValueError(f"{path} must include 'rules' and 'score_threshold'")
    return config


def read_csv(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def num(value) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    return float(value)


def shift_period(period: str, delta: int) -> str:
    y, m = map(int, period.split("-"))
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12}-{idx % 12 + 1:02d}"


def due_date(period: str, day: int = 15) -> date:
    nxt = shift_period(period, 1)
    y, m = map(int, nxt.split("-"))
    return date(y, m, day)


def data_files(data_dir: Path) -> dict[str, Path]:
    d = Path(data_dir)
    return {"reported": d / "franchisee_reported_revenue.csv", "crs": d / "crs_revenue.csv",
            "contract": d / "contract_master.csv"}


def build_population(data_dir: Path) -> tuple[list[dict], dict[str, dict]]:
    """Merge reported + CRS extracts on (property_id, period). Returns (rows, contracts)."""
    files = data_files(data_dir)
    contracts = {r["property_id"]: r for r in read_csv(files["contract"])}
    reported = {(r["property_id"], r["period"]): r for r in read_csv(files["reported"])}
    crs = {(r["property_id"], r["period"]): r for r in read_csv(files["crs"])}
    rows = []
    for pid, per in sorted(set(crs) | set(reported), key=lambda k: (k[1], k[0])):
        rep, c = reported.get((pid, per)), crs.get((pid, per))
        rows.append({
            "property_id": pid, "period": per,
            "reported_room_revenue": num(rep["reported_room_revenue"]) if rep else None,
            "reported_room_nights": num(rep["reported_room_nights"]) if rep else None,
            "royalty_paid": num(rep["royalty_paid"]) if rep else None,
            "marketing_fee_paid": num(rep["marketing_fee_paid"]) if rep else None,
            "submission_date": (rep["submission_date"] if rep else "") or "",
            "crs_room_revenue": num(c["crs_room_revenue"]) if c else None,
            "crs_room_nights": num(c["crs_room_nights"]) if c else None,
        })
    return rows, contracts


# ----------------------------------------------------------------------------- context
def pct(a: float | None, b: float | None) -> float | None:
    if a is None or b in (None, 0):
        return None
    return (a - b) / b * 100.0


def build_context(row: dict, contract: dict, history: dict, rule_params: dict, as_of: date) -> dict:
    per = row["period"]
    rep_rev, crs_rev = row["reported_room_revenue"], row["crs_room_revenue"]
    submitted = bool(row["submission_date"])
    rate = float(contract["royalty_rate"])
    mkt = float(contract["marketing_fee_pct"])
    excl = num(contract.get("excluded_revenue_pct")) or 0.0
    ramp = num(contract.get("ramp_up_discount_pct")) or 0.0
    ramp_end = contract.get("ramp_up_end_period") or ""
    ramped = bool(ramp_end) and per <= ramp_end
    eff_rate = rate * (1 - ramp) if ramped else rate

    notes = [f"{eff_rate * 100:.2f}% effective rate"]
    if ramped:
        notes.append(f"{ramp:.0%} ramp-up discount to {ramp_end}")
    if excl:
        notes.append(f"{excl:.1%} {contract.get('excluded_revenue_category', 'excluded revenue')} exclusion")

    expected_royalty = eff_rate * rep_rev * (1 - excl) if rep_rev is not None else None
    expected_mkt = mkt * rep_rev * (1 - excl) if rep_rev is not None else None
    exposure_base = eff_rate * (crs_rev or 0.0) * (1 - excl)

    hp = rule_params.get("R05_HISTORY_SPIKE_DROP", {})
    lookback = int(hp.get("lookback_periods", 3))
    prior = [history.get(shift_period(per, -i)) for i in range(1, lookback + 1)]
    prior = [v for v in prior if v is not None]
    baseline = statistics.median(prior) if len(prior) >= int(hp.get("min_history_periods", 2)) else None

    mp = rule_params.get("R04_MISSING_SUBMISSION", {})
    due = due_date(per, int(mp.get("due_day_of_following_month", 15)))
    days_late = max(0, (date.fromisoformat(row["submission_date"]) - due).days) if submitted else None  # 0 = on time
    past_due = as_of > due + timedelta(days=int(mp.get("grace_days", 0)))

    ctx = {
        "row": row, "contract": contract, "due": due, "past_due": past_due, "submitted": submitted,
        "reported_revenue": rep_rev, "crs_revenue": crs_rev,
        "revenue_variance_amt": (rep_rev - crs_rev) if rep_rev is not None and crs_rev is not None else None,
        "revenue_variance_pct": pct(rep_rev, crs_rev),
        "reported_nights": row["reported_room_nights"], "crs_nights": row["crs_room_nights"],
        "nights_variance_pct": pct(row["reported_room_nights"], row["crs_room_nights"]),
        "royalty_rate_applied": eff_rate, "basis_note": "; ".join(notes),
        "royalty_paid": row["royalty_paid"], "expected_royalty": expected_royalty,
        "royalty_variance_amt": (row["royalty_paid"] - expected_royalty) if expected_royalty is not None and row["royalty_paid"] is not None else None,
        "marketing_paid": row["marketing_fee_paid"], "expected_marketing": expected_mkt,
        "submission_date": row["submission_date"], "days_late": days_late,
        "history_baseline_revenue": baseline, "history_change_pct": pct(rep_rev, baseline),
        "est_royalty_exposure": max(0.0, exposure_base - (row["royalty_paid"] or 0.0)),
    }
    ctx["royalty_variance_pct"] = pct(row["royalty_paid"], expected_royalty)
    ctx["marketing_variance_pct"] = pct(row["marketing_fee_paid"], expected_mkt)
    return ctx


# ----------------------------------------------------------------------------- rules
def _money(v):
    return f"${v:,.0f}"


def r_revenue_mismatch(ctx, p):
    v = ctx["revenue_variance_pct"]
    if v is not None and abs(v) >= p["threshold_pct"]:
        return (f"Reported room revenue {_money(ctx['reported_revenue'])} vs CRS {_money(ctx['crs_revenue'])} "
                f"({v:+.1f}%; threshold {p['threshold_pct']}%)")


def r_royalty(ctx, p):
    v, amt = ctx["royalty_variance_pct"], ctx["royalty_variance_amt"]
    if v is not None and abs(v) >= p["threshold_pct"] and abs(amt) >= p["min_abs_amount"]:
        way = "underpaid" if amt < 0 else "overpaid"
        return (f"Royalty paid {_money(ctx['royalty_paid'])} vs expected {_money(ctx['expected_royalty'])} "
                f"({way} by {_money(abs(amt))}, {v:+.1f}%); basis: {ctx['basis_note']}")


def r_missing(ctx, p):
    if not ctx["submitted"] and ctx["past_due"] and (ctx["crs_revenue"] or 0) > 0:
        return (f"No submission received for {ctx['row']['period']} (due {ctx['due'].isoformat()}); "
                f"CRS shows {_money(ctx['crs_revenue'])} room revenue")


def r_history(ctx, p):
    v = ctx["history_change_pct"]
    if v is not None and abs(v) >= p["threshold_pct"]:
        return (f"Reported revenue {_money(ctx['reported_revenue'])} is {v:+.0f}% vs the property's prior-period "
                f"median {_money(ctx['history_baseline_revenue'])} (threshold {p['threshold_pct']}%)")


def r_late(ctx, p):
    d = ctx["days_late"]
    if d is not None and d > p["days_late_threshold"]:
        return f"Submitted {d} days after the {ctx['due'].isoformat()} due date (allowed {p['days_late_threshold']})"


def r_marketing(ctx, p):
    v = ctx["marketing_variance_pct"]
    if v is not None and abs(v) >= p["threshold_pct"] and abs(ctx["marketing_paid"] - ctx["expected_marketing"]) >= p["min_abs_amount"]:
        return (f"Marketing fee paid {_money(ctx['marketing_paid'])} vs expected {_money(ctx['expected_marketing'])} ({v:+.1f}%)")


def r_nights(ctx, p):
    v = ctx["nights_variance_pct"]
    if v is not None and abs(v) >= p["threshold_pct"]:
        return (f"Reported room nights {ctx['reported_nights']:,.0f} vs CRS {ctx['crs_nights']:,.0f} ({v:+.1f}%)")


RULE_FUNCS = {
    "R01_REVENUE_MISMATCH_LARGE": r_revenue_mismatch,
    "R02_REVENUE_MISMATCH_MODERATE": r_revenue_mismatch,
    "R03_ROYALTY_RATE_MISMATCH": r_royalty,
    "R04_MISSING_SUBMISSION": r_missing,
    "R05_HISTORY_SPIKE_DROP": r_history,
    "R06_LATE_SUBMISSION": r_late,
    "R07_MARKETING_FEE_MISMATCH": r_marketing,
    "R08_NIGHTS_MISMATCH": r_nights,
}

ACTIONS = {
    "R04_MISSING_SUBMISSION": "Request the missing statement from the franchisee; estimate royalty from CRS revenue and check late-reporting provisions.",
    "R03_ROYALTY_RATE_MISMATCH": "Recompute royalty from the contract terms; request a corrected payment or written support for the deduction.",
    "R01_REVENUE_MISMATCH_LARGE": "Reconcile reported revenue to CRS and PMS records; request franchisee explanation for the difference.",
    "R05_HISTORY_SPIKE_DROP": "Ask the property for the business reason (renovation, closure, event); confirm against CRS and prior-year trend.",
    "R02_REVENUE_MISMATCH_MODERATE": "Sample for reasonableness against CRS; note for the franchisee's next review.",
    "R07_MARKETING_FEE_MISMATCH": "Confirm the marketing fee rate in the contract master and request any shortfall.",
    "R06_LATE_SUBMISSION": "Note late submission; apply late-reporting terms if repeated.",
    "R08_NIGHTS_MISMATCH": "Reconcile reported room nights to CRS room nights.",
}


def evaluate_row(row, contract, history, config, rule_params, as_of) -> dict:
    ctx = build_context(row, contract, history, rule_params, as_of)
    fired = []
    for rule in config["rules"]:
        fn = RULE_FUNCS.get(rule["id"])
        if fn is None:
            raise ValueError(f"No implementation for rule {rule['id']}")
        reason = fn(ctx, rule.get("params", {}))
        if reason:
            fired.append({"id": rule["id"], "reason": reason, "points": int(rule["points"]),
                          "group": rule.get("group")})
    # exclusive groups: only the highest-weight rule in a group counts
    best: dict[str, dict] = {}
    for f in fired:
        if f["group"] and (f["group"] not in best or f["points"] > best[f["group"]]["points"]):
            best[f["group"]] = f
    fired = [f for f in fired if not f["group"] or best[f["group"]] is f]

    score = sum(f["points"] for f in fired)
    tier = ("High" if score >= int(config.get("high_tier_threshold", 9))
            else "Medium" if score >= int(config["score_threshold"]) else "Low")
    top = max(fired, key=lambda f: f["points"])["id"] if fired else ""
    out = {k: ctx.get(k) for k in LEAD_FIELDS if k in ctx}
    out.update({
        "item_id": f"{row['property_id']}:{row['period']}",
        "property_id": row["property_id"], "period": row["period"],
        "rules_fired": "|".join(f["id"] for f in fired),
        "reasons": "; ".join(f["reason"] for f in fired),
        "risk_score": score, "risk_tier": tier,
        "ai_rank": "", "ai_note": "", "context_badge": "", "context_note": "",
        "suggested_action": ACTIONS.get(top, "Review for reasonableness and document the disposition."),
    })
    return out


def highlight_fields(rules_fired, config: dict) -> dict[str, str]:
    """Map lead-sheet column -> hex fill for the rules that fired (high-weight red beats gold)."""
    ids = {p for p in str(rules_fired or "").split("|") if p}
    fills: dict[str, str] = {}
    for rule in config["rules"]:
        if rule["id"] not in ids:
            continue
        color = HIGHLIGHT_HIGH if rule.get("severity") == "high" else HIGHLIGHT_MODERATE
        for field in rule.get("highlight_fields", []):
            if fills.get(field) != HIGHLIGHT_HIGH:
                fills[field] = color
    return fills



def highlight_text(hex_color: str) -> str:
    """Foreground hex (no #) that meets WCAG AA against the given fill."""
    return HIGHLIGHT_HIGH_TEXT if hex_color == HIGHLIGHT_HIGH else HIGHLIGHT_MODERATE_TEXT


def highlight_css(hex_color: str) -> str:
    """Inline CSS for a trigger cell: fill, contrasting text, and bold (honoured by st.dataframe)."""
    return (
        f"background-color: #{hex_color}; color: #{highlight_text(hex_color)}; font-weight: 600"
    )



def score_population(population, contracts, config, as_of) -> list[dict]:
    rule_params = {r["id"]: r.get("params", {}) for r in config["rules"]}
    history: dict[str, dict] = {}
    for r in population:
        if r["reported_room_revenue"] is not None:
            history.setdefault(r["property_id"], {})[r["period"]] = r["reported_room_revenue"]
    return [evaluate_row(r, contracts[r["property_id"]], history.get(r["property_id"], {}),
                         config, rule_params, as_of) for r in population]


# ----------------------------------------------------------------------------- history / peer context
# Deterministic facts about each flagged item's history and peer standing. The optional AI step
# (llm_rank.py) only words these facts; every number comes from the synthetic extracts.
CONTEXT_WINDOW_MONTHS = 6
TYPE_LABELS = {
    "revenue_mismatch": "revenue mismatch",
    "R03_ROYALTY_RATE_MISMATCH": "royalty-rate mismatch",
    "R04_MISSING_SUBMISSION": "missing submission",
    "R05_HISTORY_SPIKE_DROP": "revenue spike/drop",
    "R06_LATE_SUBMISSION": "late submission",
    "R07_MARKETING_FEE_MISMATCH": "marketing-fee mismatch",
    "R08_NIGHTS_MISMATCH": "room-night mismatch",
}


def _midrank_pct(value: float, peers: list[float]) -> float:
    """Percentile (0-100) of value among peers, counting ties as half. peers includes value once."""
    lower = sum(1 for p in peers if p < value)
    equal_others = sum(1 for p in peers if p == value) - 1
    return 100.0 * (lower + 0.5 * equal_others) / (len(peers) - 1)


def _tier(pct: float | None, hi: str, lo: str) -> str:
    if pct is None:
        return ""
    return hi if pct >= 75 else lo if pct <= 25 else "middle half"


def _on_time_tier(rate: float, pct: float, best: float) -> str:
    """Where a franchise sits on on-time submission. Bottom quartile needs a genuinely low rate (< 90%)."""
    if rate == best:
        return "tied for best"
    if pct <= 25 and rate < 0.90:
        return "bottom quartile"
    if rate >= 0.90:
        return "just below the best"
    return "middle half"


def attach_history(flagged: list[dict], scored: list[dict], config: dict, as_of: date) -> None:
    """Attach `history_facts` (dict) and `context_badge` to each flagged row, in place.

    History is whatever the extracts hold (up to 12 months). The "last 6 months" window ends at the
    item's own period and only counts months that exist for that franchise. "Flagged" means a score
    at or above the cutoff, i.e. on the lead sheet if the period were in scope.
    On-time = submitted with no days late, over periods already past their due date as of the review date.
    """
    if not flagged:
        return
    cutoff = int(config["score_threshold"])
    type_of = {r["id"]: (r.get("group") or r["id"]) for r in config["rules"]}

    def types(row: dict) -> set[str]:
        return {type_of[i] for i in str(row.get("rules_fired") or "").split("|") if i}

    by_prop: dict[str, dict[str, dict]] = {}
    for r in scored:
        by_prop.setdefault(r["property_id"], {})[r["period"]] = r

    on_time: dict[str, tuple[int, int]] = {}
    variance: dict[str, float] = {}
    for pid, rows in by_prop.items():
        due = [r for r in rows.values() if as_of > due_date(r["period"])]
        if due:
            on_time[pid] = (sum(1 for r in due if r.get("days_late") is not None and float(r["days_late"]) == 0),
                            len(due))
        diffs = [abs(float(r["revenue_variance_pct"])) for r in rows.values()
                 if r.get("revenue_variance_pct") is not None]
        if diffs:
            variance[pid] = sum(diffs) / len(diffs)
    rates = {p: n / d for p, (n, d) in on_time.items()}

    for row in flagged:
        pid, per = row["property_id"], row["period"]
        fired = [i for i in str(row.get("rules_fired") or "").split("|") if i]
        if not fired:
            continue
        top = max((r for r in config["rules"] if r["id"] in fired), key=lambda r: int(r["points"]))["id"]
        key = type_of[top]
        window = [by_prop[pid][p] for p in (shift_period(per, -i) for i in range(CONTEXT_WINDOW_MONTHS))
                  if p in by_prop[pid]]
        hits = sum(1 for r in window if r["risk_score"] >= cutoff and key in types(r))
        own = by_prop[pid]
        facts = {
            "property_id": pid, "period": per, "type_key": key, "type_label": TYPE_LABELS.get(key, key),
            "window_months": len(window), "type_flagged_months": hits,
            "flagged_months_total": sum(1 for r in own.values() if r["risk_score"] >= cutoff),
            "months_available": len(own), "repeat": hits >= 2, "peer_count": 0,
            "window_first": min((r["period"] for r in window), default=per),
            "window_last": max((r["period"] for r in window), default=per),
            "history_first": min(own), "history_last": max(own),
        }
        if pid in rates and len(rates) > 1:
            pct = _midrank_pct(rates[pid], list(rates.values()))
            facts.update(on_time_n=on_time[pid][0], on_time_due=on_time[pid][1],
                         on_time_pct=round(100 * rates[pid], 1), on_time_rank_pct=round(pct, 1),
                         on_time_tier=_on_time_tier(rates[pid], pct, max(rates.values())),
                         peer_count=len(rates))
        if pid in variance and len(variance) > 1:
            pct = _midrank_pct(variance[pid], list(variance.values()))
            facts.update(avg_abs_variance_pct=round(variance[pid], 1), variance_rank_pct=round(pct, 1),
                         variance_tier=_tier(pct, "highest quartile", "lowest quartile"))
        row["history_facts"] = facts
        badges = [b for b, on in (("Repeat", facts["repeat"]),
                                  ("Bottom quartile", facts.get("on_time_tier") == "bottom quartile")) if on]
        row["context_badge"] = " \u00b7 ".join(badges)


def month_label(period: str) -> str:
    """'2026-10' -> 'October 2026'."""
    year, mon = period.split("-")
    return f"{calendar.month_name[int(mon)]} {year}"


def _window_phrase(f: dict) -> str:
    if f["window_months"] == CONTEXT_WINDOW_MONTHS:
        return f"the last {CONTEXT_WINDOW_MONTHS} months"
    return f"the {f['window_months']} month{'s' if f['window_months'] != 1 else ''} available through {month_label(f['period'])}"


def _window_bounds(f: dict) -> tuple[str, str]:
    if "window_first" in f:
        return f["window_first"], f["window_last"]
    return shift_period(f["period"], 1 - int(f["window_months"])), f["period"]


def _on_time_phrase(f: dict) -> str:
    if f["on_time_tier"] == "tied for best":
        return f"tied for the best rate among {f['peer_count']} franchises"
    if f["on_time_tier"] == "just below the best":
        return f"just below the best rate among {f['peer_count']} franchises"
    return f"in the {f['on_time_tier']} of {f['peer_count']} franchises"


def _clause_text(line: str) -> str:
    """Strip an optional 'Label: ' prefix and a trailing period."""
    rest = line.split(": ", 1)[1] if ": " in line else line
    return rest.rstrip(".")


def history_fact_lines(f: dict) -> list[str]:
    """Labeled, unambiguous facts, most notable first. AI input and basis of the fallback note."""
    pid = f["property_id"]
    first, last = _window_bounds(f)
    scored = [
        (3.0 if f["repeat"] else 1.0,
         f"Type flags in window: {pid} has been flagged for {f['type_label']} in "
         f"{f['type_flagged_months']} of {_window_phrase(f)}."),
        (1.2 if f["flagged_months_total"] >= 2 else 0.5,
         f"Flags in available history: {pid} has been flagged in {f['flagged_months_total']} of "
         f"{f['months_available']} months of available history."),
    ]
    if "on_time_n" in f:
        scored.append((
            2.0 if f["on_time_tier"] == "bottom quartile" else 0.6 if f["on_time_tier"] == "tied for best" else 0.5,
            f"On-time submission: {pid} submitted on time in {f['on_time_n']} of {f['on_time_due']} "
            f"past-due periods ({f['on_time_pct']:.0f}%), {_on_time_phrase(f)}.",
        ))
    if "avg_abs_variance_pct" in f:
        scored.append((
            0.9 if f["variance_tier"] == "highest quartile" else 0.4,
            f"Revenue variance: {pid}'s average absolute revenue variance versus CRS is "
            f"{f['avg_abs_variance_pct']:.1f}%, in the {f['variance_tier']} of {f['peer_count']} franchises.",
        ))
    lines = [line for _, line in sorted(scored, key=lambda t: -t[0])]  # stable: ties keep the order above
    lines.append(f"Window: {month_label(first)} through {month_label(last)} ({f['window_months']} months).")
    if "history_first" in f:
        lines.append(
            f"Available history: {month_label(f['history_first'])} through "
            f"{month_label(f['history_last'])} ({f['months_available']} months)."
        )
    return [f"Suggested note: {history_template_note(f)}"] + lines


def history_template_note(f: dict) -> str:
    """Deterministic short context note (25 words or fewer) built only from the facts (no AI)."""
    pid = f["property_id"]
    typ = (
        f"{pid} has been flagged for {f['type_label']} in "
        f"{f['type_flagged_months']} of {_window_phrase(f)}"
    )
    on_time = None
    if f.get("on_time_tier") == "bottom quartile":
        on_time = (
            f"on-time submission is {f['on_time_n']} of {f['on_time_due']} periods "
            f"({f['on_time_pct']:.0f}%), bottom quartile"
        )
    # Overall history only when the count is different from the window type-flags (not a restatement).
    history = None
    if f["flagged_months_total"] >= 2 and f["flagged_months_total"] != f["type_flagged_months"]:
        history = (
            f"{pid} has been flagged in {f['flagged_months_total']} of "
            f"{f['months_available']} months overall"
        )
    if on_time:
        if f["type_flagged_months"] >= 2:
            return f"{typ}; {on_time}."
        # Late filing is the story when this type has only shown up once in the window.
        return (
            f"{pid} submitted on time in {f['on_time_n']} of {f['on_time_due']} periods "
            f"({f['on_time_pct']:.0f}%), bottom quartile; flagged for {f['type_label']} "
            f"in {f['type_flagged_months']} of {_window_phrase(f)}."
        )
    if history:
        return f"{typ}, and in {f['flagged_months_total']} of {f['months_available']} months overall."
    return typ + "."


# ----------------------------------------------------------------------------- outputs
def fmt(field: str, value):
    if value is None or value == "":
        return ""
    if field in INT_FIELDS:
        return int(round(float(value)))
    if field in MONEY_FIELDS or field in PCT_FIELDS:
        v = round(float(value), 2)
        return f"{(0.0 if v == 0 else v):.2f}"
    if field == "royalty_rate_applied":
        return f"{float(value):.4f}"
    return value


def write_lead_csv(rows: list[dict], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            out = {k: fmt(k, r.get(k, "")) for k in CSV_FIELDS}
            if isinstance(out["history_facts"], dict):
                out["history_facts"] = json.dumps(out["history_facts"], separators=(",", ":"))
            w.writerow(out)


def rule_counts_of(rows: list[dict]) -> Counter:
    c: Counter = Counter()
    for r in rows:
        for rid in str(r.get("rules_fired") or "").split("|"):
            if rid:
                c[rid] += 1
    return c


def threshold_text(rule: dict) -> str:
    params = rule.get("params") or {}
    return ", ".join(f"{k}={v}" for k, v in params.items()) or "n/a"


def _openpyxl():
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
        return dict(Workbook=Workbook, Alignment=Alignment, Border=Border, Font=Font,
                    PatternFill=PatternFill, Side=Side, col=get_column_letter)
    except ImportError:
        return None


def write_excel(flagged, config, path, meta) -> Path | None:
    ox = _openpyxl()
    if ox is None:
        return None
    Font, Fill, Align = ox["Font"], ox["PatternFill"], ox["Alignment"]
    f_title = Font(name="Calibri", size=16, bold=True, color="1B4F72")
    f_sec = Font(name="Calibri", size=12, bold=True, color="1B4F72")
    f_head = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    f_body = Font(name="Calibri", size=10, color="000000")
    f_bold = Font(name="Calibri", size=10, bold=True)
    fill_head = Fill("solid", fgColor="1B4F72")
    fill_label = Fill("solid", fgColor="D6EAF8")
    side = ox["Side"](style="thin", color="BFBFBF")
    border = ox["Border"](left=side, right=side, top=side, bottom=side)
    wrap = Align(wrap_text=True, vertical="top")
    counts = rule_counts_of(flagged)

    wb = ox["Workbook"]()
    ws = wb.active
    ws.title = "Control Test"
    ws["A1"] = "Franchise Royalty Exception Testing — Control Test Workpaper"
    ws["A1"].font = f_title
    ws["A2"] = "Audit agent output — synthetic franchise data only (no client data)"
    ws["A2"].font = Font(name="Calibri", size=10, italic=True, color="666666")

    def section(row, text):
        ws.cell(row, 1, text).font = f_sec

    def text_block(row, text, rows=3):
        ws.cell(row, 1, text).alignment = wrap
        ws.cell(row, 1).font = f_body
        ws.merge_cells(start_row=row, start_column=1, end_row=row + rows - 1, end_column=6)

    section(4, "1. Objective")
    text_block(5, "Test whether franchise royalty and marketing fees remitted by franchisees agree to the "
                  "contract terms and to the revenue recorded in the central reservation system (CRS): "
                  "submissions are complete and timely, reported revenue reconciles to CRS, fees equal the "
                  "contractual rate applied to reported revenue (after contractual exclusions and ramp-up "
                  "discounts), and revenue is consistent with each property's own history.")
    section(9, "2. Population")
    pop = [("Population tested", f"{meta['in_scope']} property-periods"
            + (f" (period {meta['period']})" if meta.get("period") else f" of {meta['total']} in the extract")),
           ("Periods in extract", f"{meta['first_period']} through {meta['last_period']}"),
           ("Properties", f"{meta['properties']} franchised properties"),
           ("Sources", "franchisee_reported_revenue.csv, crs_revenue.csv, contract_master.csv (synthetic)"),
           ("As-of date", meta["as_of"]),
           ("Selection", f"All in-scope rows scored; risk_score >= {config['score_threshold']} retained "
                         f"({len(flagged)} exceptions).")]
    for i, (k, v) in enumerate(pop):
        r = 10 + i
        ws.cell(r, 1, k).font = f_bold
        ws.cell(r, 1).fill = fill_label
        ws.cell(r, 2, v).font = f_body
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=6)
    row = 17
    section(row, "3. Attributes tested")
    for c, h in enumerate(["Rule ID", "Attribute / rule", "Threshold / parameters", "Points", "Exceptions"], 1):
        cell = ws.cell(row + 1, c, h)
        cell.font, cell.fill, cell.border = f_head, fill_head, border
    for i, rule in enumerate(config["rules"]):
        for c, v in enumerate([rule["id"], f"{rule['name']}: {rule['description']}", threshold_text(rule),
                               rule["points"], counts.get(rule["id"], 0)], 1):
            cell = ws.cell(row + 2 + i, c, v)
            cell.font, cell.border, cell.alignment = f_body, border, wrap
    row = row + 2 + len(config["rules"]) + 1
    n_high = sum(1 for r in flagged if r["risk_tier"] == "High")
    section(row, "4. Exception results")
    text_block(row + 1, f"{len(flagged)} exceptions from {meta['in_scope']} property-periods tested "
                        f"({n_high} High, {len(flagged) - n_high} Medium). High if risk_score >= "
                        f"{config.get('high_tier_threshold', 9)}; Medium if >= {config['score_threshold']}. "
                        f"Estimated royalty exposure on the lead sheet: "
                        f"${sum(float(r.get('est_royalty_exposure') or 0) for r in flagged):,.0f}.", 2)
    row += 4
    section(row, "5. Sample explanations (highest-ranked exceptions)")
    for c, h in enumerate(["Rank", "Item", "Tier", "Score", "Explanation"], 1):
        cell = ws.cell(row + 1, c, h)
        cell.font, cell.fill, cell.border = f_head, fill_head, border
    for i, r in enumerate(flagged[:8]):
        for c, v in enumerate([r.get("rank"), r["item_id"], r["risk_tier"], r["risk_score"], r["reasons"]], 1):
            cell = ws.cell(row + 2 + i, c, v)
            hex_fill = HIGHLIGHT_HIGH if r["risk_tier"] == "High" else HIGHLIGHT_MODERATE
            cell.font = Font(name="Calibri", size=10, color=highlight_text(hex_fill))
            cell.border, cell.alignment = border, wrap
            cell.fill = Fill("solid", fgColor=hex_fill)
    row = row + 2 + min(8, len(flagged)) + 1
    section(row, "6. Reviewer sign-off")
    for c, h in enumerate(["Role", "Name", "Date", "Conclusion / comments"], 1):
        cell = ws.cell(row + 1, c, h)
        cell.font, cell.fill, cell.border = f_head, fill_head, border
    for i, role in enumerate(("Prepared by (audit agent run)", "Reviewed by")):
        for c in range(1, 5):
            cell = ws.cell(row + 2 + i, c, role if c == 1 else None)
            cell.font, cell.border = f_body, border
    text_block(row + 5, "Conclusion (draft / demo): exceptions are lead-sheet items for reviewer follow-up. "
                        "No audit opinion is expressed. Population is synthetic.", 2)
    row += 8
    section(row, "7. Exception cell highlighting")
    text_block(row + 1, "On the Exceptions sheet only the cells that caused a rule to fire are highlighted. "
                        "Deep red = high-weight rule; gold = moderate-weight rule. Cells named by each rule "
                        "are listed in rules.json (highlight_fields).", 2)
    for c, w in zip("ABCDEF", (30, 52, 40, 12, 80, 14)):
        ws.column_dimensions[c].width = w
    ws.row_dimensions[5].height = 30

    ex = wb.create_sheet("Exceptions")
    for c, h in enumerate(LEAD_FIELDS, 1):
        cell = ex.cell(1, c, h)
        cell.font, cell.fill, cell.border = f_head, fill_head, border
        cell.alignment = Align(horizontal="center", vertical="center", wrap_text=True)
    for r_i, r in enumerate(flagged, 2):
        trig = highlight_fields(r.get("rules_fired"), config)
        for c_i, field in enumerate(LEAD_FIELDS, 1):
            v = r.get(field, "")
            v = fmt(field, v)
            if v != "" and (field in MONEY_FIELDS or field in PCT_FIELDS or field == "royalty_rate_applied"):
                v = float(v)
            elif v != "" and field in INT_FIELDS:
                v = int(v)
            cell = ex.cell(r_i, c_i, None if v == "" else v)
            cell.font, cell.border, cell.alignment = f_body, border, wrap
            if field in trig:
                hex_fill = trig[field]
                cell.fill = Fill("solid", fgColor=hex_fill)
                cell.font = Font(name="Calibri", size=10, bold=True, color=highlight_text(hex_fill))
            if field in MONEY_FIELDS and v != "":
                cell.number_format = '"$"#,##0.00'
            if field == "royalty_rate_applied" and v != "":
                cell.number_format = "0.00%"
    last = 1 + len(flagged)
    ex.freeze_panes = "C2"
    ex.auto_filter.ref = f"A1:{ox['col'](len(LEAD_FIELDS))}{last}"
    widths = {"item_id": 14, "reasons": 70, "ai_note": 50, "context_badge": 16, "context_note": 50,
              "suggested_action": 50, "rules_fired": 38}
    for c, field in enumerate(LEAD_FIELDS, 1):
        ex.column_dimensions[ox["col"](c)].width = widths.get(field, 14)
    ex.row_dimensions[1].height = 34
    lr = last + 2
    ex.cell(lr, 1, "Highlight legend (cells that triggered a rule)").font = f_sec
    for i, (color, text) in enumerate([(HIGHLIGHT_HIGH, "Deep red — high-weight rule trigger"),
                                       (HIGHLIGHT_MODERATE, "Gold — moderate-weight rule trigger")]):
        ex.cell(lr + 1 + i, 1).fill = Fill("solid", fgColor=color)
        ex.cell(lr + 1 + i, 1).border = border
        ex.cell(lr + 1 + i, 2, text).font = f_body
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return Path(path)


def write_control_test_md(flagged, config, path, meta) -> Path:
    counts = rule_counts_of(flagged)
    lines = ["# Franchise Royalty Exception Testing — Control Test Workpaper", "",
             "_Audit agent output — synthetic franchise data only (no client data)._", "",
             f"Population tested: {meta['in_scope']} property-periods; as-of {meta['as_of']}.",
             f"Exceptions: {len(flagged)} (score >= {config['score_threshold']}).", "",
             "| Rule ID | Rule | Parameters | Points | Exceptions |", "| --- | --- | --- | --- | --- |"]
    for r in config["rules"]:
        lines.append(f"| {r['id']} | {r['name']} | {threshold_text(r)} | {r['points']} | {counts.get(r['id'], 0)} |")
    lines += ["", "## Reviewer sign-off", "", "| Role | Name | Date | Conclusion |", "| --- | --- | --- | --- |",
              "| Prepared by |  |  |  |", "| Reviewed by |  |  |  |", ""]
    Path(path).write_text("\n".join(lines), encoding="utf-8")
    return Path(path)


def write_outputs(flagged, config, out_dir: Path, meta: dict) -> dict:
    out_dir = Path(out_dir)
    lead = out_dir / "lead_sheet.csv"
    write_lead_csv(flagged, lead)
    (out_dir / "run_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    xlsx = write_excel(flagged, config, out_dir / "lead_sheet.xlsx", meta)
    md = None if xlsx else write_control_test_md(flagged, config, out_dir / "control_test.md", meta)
    return {"lead": lead, "xlsx": xlsx, "md": md}


def refresh_outputs(out_dir: Path, rules_path: Path | None = None) -> Path | None:
    """Rebuild the workbook from the current lead_sheet.csv (used after the LLM step)."""
    out_dir = Path(out_dir)
    rows = read_csv(out_dir / "lead_sheet.csv")
    config = load_rules(rules_path or ROOT / "rules.json")
    meta = json.loads((out_dir / "run_meta.json").read_text(encoding="utf-8"))
    for r in rows:
        for k in ("risk_score", "est_royalty_exposure"):
            r[k] = r.get(k, "")
    xlsx = write_excel(rows, config, out_dir / "lead_sheet.xlsx", meta)
    return xlsx


def write_rules_log(log_dir, config, meta, scored_in_scope, flagged, run_at) -> Path:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    counts = rule_counts_of(flagged)
    all_counts = rule_counts_of(scored_in_scope)
    path = log_dir / f"rules_run_{run_at.strftime('%Y%m%d_%H%M%S')}.json"
    payload = {
        "run_at": run_at.isoformat(timespec="seconds"),
        "as_of": meta["as_of"], "period_filter": meta.get("period"),
        "source_files": ["franchisee_reported_revenue.csv", "crs_revenue.csv", "contract_master.csv"],
        "rules_file": "rules.json",
        "score_threshold": config["score_threshold"],
        "high_tier_threshold": config.get("high_tier_threshold", 9),
        "rules": [{"id": r["id"], "name": r["name"], "points": r["points"], "severity": r.get("severity"),
                   "params": r.get("params", {}),
                   "hits_all_rows": int(all_counts.get(r["id"], 0)),
                   "hits_on_lead_sheet": int(counts.get(r["id"], 0))} for r in config["rules"]],
        "row_counts": {"population_total": meta["total"], "in_scope": meta["in_scope"],
                       "flagged": len(flagged),
                       "high": sum(1 for r in flagged if r["risk_tier"] == "High"),
                       "medium": sum(1 for r in flagged if r["risk_tier"] == "Medium")},
        "rules_fired_counts_on_lead_sheet": dict(counts),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


# ----------------------------------------------------------------------------- the agent

def carry_forward_ai_notes(flagged: list[dict], previous_path: Path, id_field: str) -> list[dict]:
    """Copy ai_rank / ai_note / context_note from the last saved lead sheet onto items still flagged.

    Does not change which rows are flagged. Items that are no longer flagged are
    dropped with the rest of the new lead sheet; new items stay blank until a
    Demo or Live AI step writes notes.
    """
    previous_path = Path(previous_path)
    if not flagged or not previous_path.exists():
        return flagged
    try:
        with previous_path.open(encoding="utf-8", newline="") as fh:
            prior = {str(row.get(id_field, "")).strip(): row for row in csv.DictReader(fh)}
    except (OSError, csv.Error, UnicodeError):
        return flagged

    def _blank(value: object) -> bool:
        text = "" if value is None else str(value).strip()
        return text == "" or text.lower() in {"nan", "none"}

    for row in flagged:
        old = prior.get(str(row.get(id_field, "")).strip())
        if not old:
            continue
        if not _blank(old.get("ai_note")):
            row["ai_note"] = str(old.get("ai_note", "")).strip()
        if not _blank(old.get("context_note")):
            row["context_note"] = str(old.get("context_note", "")).strip()
        if not _blank(old.get("ai_rank")):
            try:
                row["ai_rank"] = int(float(str(old["ai_rank"]).strip()))
            except (TypeError, ValueError):
                pass

    def sort_key(row: dict) -> tuple[int, int]:
        try:
            return (int(row.get("ai_rank")), int(row.get("rank") or 0))
        except (TypeError, ValueError):
            return (10_000 + int(row.get("rank") or 0), 0)

    flagged = list(flagged)
    flagged.sort(key=sort_key)
    for i, row in enumerate(flagged, start=1):
        row["rank"] = i
    return flagged


def run(data_dir: Path | None = None, out_dir: Path | None = None, period: str | None = None,
        as_of: date | None = None, llm: str = "off", api_key: str | None = None,
        model: str | None = None, rules_path: Path | None = None,
        preserve_ai: bool = True) -> dict:
    """One agent run: pull data -> control tests -> (optional LLM) -> lead sheet -> reviewer.

    llm: 'off' | 'mock' | 'auto' (real if XAI_API_KEY is set, else skipped) | 'real'.
    The LLM step is non-blocking: any failure leaves the lead sheet intact with blank LLM columns.
    """
    data_dir = Path(data_dir or ROOT)
    out_dir = Path(out_dir or data_dir)
    as_of = as_of or date.today()
    config = load_rules(rules_path or ROOT / "rules.json")
    population, contracts = build_population(data_dir)
    scored = score_population(population, contracts, config, as_of)
    in_scope = [r for r in scored if not period or r["period"] == period]
    cutoff = int(config["score_threshold"])
    flagged = [r for r in in_scope if r["risk_score"] >= cutoff]
    flagged.sort(key=lambda r: (-r["risk_score"], -float(r.get("est_royalty_exposure") or 0),
                                r["period"], r["property_id"]))
    for i, r in enumerate(flagged, 1):
        r["rank"] = i
    attach_history(flagged, scored, config, as_of)
    if preserve_ai:
        flagged = carry_forward_ai_notes(flagged, out_dir / "lead_sheet.csv", "item_id")
    periods = sorted({r["period"] for r in scored})
    run_at = datetime.now()
    meta = {"run_at": run_at.isoformat(timespec="seconds"), "as_of": as_of.isoformat(), "period": period,
            "total": len(scored), "in_scope": len(in_scope), "flagged": len(flagged),
            "first_period": periods[0], "last_period": periods[-1],
            "properties": len({r["property_id"] for r in scored})}
    paths = write_outputs(flagged, config, out_dir, meta)
    log_path = write_rules_log(out_dir / "logs", config, meta, in_scope, flagged, run_at)

    llm_result = None
    if llm != "off" and flagged:
        try:
            import llm_rank
            llm_result = llm_rank.run(lead_path=paths["lead"], mode=llm, api_key=api_key,
                                      model=model, log_dir=out_dir / "logs")
            if llm_result.get("applied") or llm_result.get("context_applied"):
                refresh_outputs(out_dir, rules_path)
        except Exception as exc:  # non-blocking by design
            llm_result = {"mode": "skipped", "applied": 0, "skipped_reason": f"LLM step failed: {exc}"}
    return {"meta": meta, "config": config, "scored": scored, "in_scope": in_scope, "flagged": flagged,
            "paths": paths, "log_path": log_path, "llm": llm_result}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=ROOT)
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--period", help="Only test this period (YYYY-MM), e.g. the month just closed")
    ap.add_argument("--as-of", type=date.fromisoformat, default=None, help="Review date (YYYY-MM-DD); default today")
    ap.add_argument("--no-llm", action="store_true", help="Skip the optional LLM ranking step")
    ap.add_argument("--mock-llm", action="store_true", help="Write deterministic [DEMO] notes (no API key needed)")
    args = ap.parse_args(argv)
    if args.no_llm and args.mock_llm:
        ap.error("use only one of --no-llm / --mock-llm")
    if not data_files(args.data_dir)["crs"].exists():
        import generate_data
        print("No extracts found; generating synthetic data first.")
        generate_data.generate(args.data_dir)
    mode = "off" if args.no_llm else "mock" if args.mock_llm else "auto"
    res = run(args.data_dir, args.out_dir, args.period, args.as_of, mode)
    m, flagged = res["meta"], res["flagged"]
    counts = rule_counts_of(flagged)
    print("Royalty exception audit agent run")
    print(f"  As-of {m['as_of']}  period filter: {m['period'] or 'all'}")
    print(f"  Property-periods tested: {m['in_scope']} (of {m['total']} in extract)")
    print(f"  Exceptions: {len(flagged)}  (High {sum(r['risk_tier'] == 'High' for r in flagged)}, "
          f"Medium {sum(r['risk_tier'] == 'Medium' for r in flagged)})   score cutoff {res['config']['score_threshold']}")
    print("  Rules on lead sheet:")
    for rule in res["config"]["rules"]:
        print(f"    {rule['id']:32s} {counts.get(rule['id'], 0):3d}  ({rule['points']} pts)")
    print(f"  Lead sheet: {res['paths']['lead'].name}" + (f", {res['paths']['xlsx'].name}" if res['paths']['xlsx'] else ""))
    print(f"  Rules log:  logs/{res['log_path'].name}")
    llm = res["llm"]
    if llm is not None:
        print("  LLM step:   " + (llm.get("skipped_reason") or f"mode={llm['mode']} items={llm['applied']}"))
        if llm.get("context_applied"):
            print(f"  Context:    mode={llm['context_mode']} notes={llm['context_applied']}")
    for r in flagged[:5]:
        print(f"    {r['rank']:>2}. {r['item_id']}  {r['risk_tier']:6s} score={r['risk_score']}  "
              f"exposure=${float(r.get('est_royalty_exposure') or 0):,.0f}  {r['rules_fired']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
