#!/usr/bin/env python3
"""Apply config-driven rules to synthetic rate overrides and write a lead sheet.

Uses only the Python standard library for scoring, CSV output, and the rules log.
Excel export uses openpyxl when installed; otherwise a Markdown control-test
summary is written instead.
"""

from __future__ import annotations

import argparse
import calendar
import csv
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent

LEAD_FIELDS = [
    "rank",
    "override_id",
    "property_id",
    "user_id",
    "timestamp",
    "original_rate",
    "override_rate",
    "variance_amount",
    "variance_pct",
    "shift",
    "approval_recorded",
    "user_overrides_last_7_days",
    "rules_fired",
    "reasons",
    "risk_score",
    "risk_tier",
    "ai_rank",
    "ai_note",
    "context_badge",
    "context_note",
    "suggested_action",
]

# The CSV also carries the deterministic history facts (JSON) that feed the optional AI
# context note. They stay out of the Excel workpaper, which uses LEAD_FIELDS only.
CSV_FIELDS = LEAD_FIELDS + ["history_facts"]



# Cell-highlight colors for rule-triggering fields (shared with the Streamlit app).
# Trigger-cell fills: deep crimson vs gold, distinct in hue and lightness for dark mode.
# Text colour is chosen per fill for WCAG AA contrast (see highlight_text).
HIGHLIGHT_HIGH = "B91C1C"
HIGHLIGHT_MODERATE = "E8B923"
HIGHLIGHT_HIGH_TEXT = "FFFFFF"
HIGHLIGHT_MODERATE_TEXT = "000000"
# Brighter red for "High" tier *text* on the dark table (the fill itself is too dark to use as text).
TIER_HIGH = "F05252"
TIER_MODERATE = HIGHLIGHT_MODERATE


def highlight_fields(rules_fired: str | None) -> dict[str, str]:
    """Map lead-sheet column names to hex fills for the rules that fired on a row."""
    ids = {part for part in str(rules_fired or "").split("|") if part}
    fills: dict[str, str] = {}
    if "R01_AFTER_HOURS" in ids:
        fills["timestamp"] = HIGHLIGHT_HIGH
        fills["shift"] = HIGHLIGHT_HIGH
    if "R02_LARGE_VARIANCE" in ids:
        fills["variance_amount"] = HIGHLIGHT_HIGH
        fills["variance_pct"] = HIGHLIGHT_HIGH
    elif "R03_MODERATE_VARIANCE" in ids:
        fills["variance_amount"] = HIGHLIGHT_MODERATE
        fills["variance_pct"] = HIGHLIGHT_MODERATE
    if "R04_MISSING_APPROVAL" in ids:
        fills["approval_recorded"] = HIGHLIGHT_HIGH
    if "R05_ELEVATED_USER_VOLUME" in ids:
        fills["user_overrides_last_7_days"] = HIGHLIGHT_HIGH
    return fills



def highlight_text(hex_color: str) -> str:
    """Foreground hex (no #) that meets WCAG AA against the given fill."""
    return HIGHLIGHT_HIGH_TEXT if hex_color == HIGHLIGHT_HIGH else HIGHLIGHT_MODERATE_TEXT


def highlight_css(hex_color: str) -> str:
    """Inline CSS for a trigger cell: fill, contrasting text, and bold (honoured by st.dataframe)."""
    return (
        f"background-color: #{hex_color}; color: #{highlight_text(hex_color)}; font-weight: 600"
    )



def load_rules(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        config = json.load(fh)
    if "rules" not in config or "score_threshold" not in config:
        raise ValueError(f"Rules file {path} must include 'rules' and 'score_threshold'")
    return config


def load_overrides(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError(f"No rows found in {path}")
    return rows


def _hour(ts: datetime) -> int:
    return ts.hour


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def evaluate_row(row: dict, config: dict) -> dict:
    rules = {r["id"]: r for r in config["rules"]}
    ts = parse_ts(row["timestamp"])
    original = float(row["original_rate"])
    override = float(row["override_rate"])
    variance_amount = round(original - override, 2)
    variance_pct = float(row["variance_pct"])
    if original:
        # Prefer the cash difference so display stays consistent with the file
        variance_pct = round(variance_amount / original * 100.0, 2)
    approval = (row.get("approval_recorded") or "").strip().upper()
    volume = int(float(row.get("user_overrides_last_7_days") or 0))
    shift = row.get("shift") or ""

    fired: list[dict] = []

    r01 = rules["R01_AFTER_HOURS"]
    start = int(r01["params"]["day_start_hour"])
    end = int(r01["params"]["day_end_hour"])
    after_hours = ts.hour < start or ts.hour >= end or shift == "Overnight"
    if after_hours:
        fired.append(
            {
                "id": r01["id"],
                "reason": (
                    f"After-hours posting at {ts.strftime('%H:%M')} "
                    f"({shift} shift; window is {start:02d}:00-{end:02d}:00)"
                ),
                "points": int(r01["points"]),
            }
        )

    r02 = rules["R02_LARGE_VARIANCE"]
    r03 = rules["R03_MODERATE_VARIANCE"]
    large_cut = float(r02["params"]["threshold_pct"])
    mod_cut = float(r03["params"]["threshold_pct"])
    if variance_pct >= large_cut:
        fired.append(
            {
                "id": r02["id"],
                "reason": f"Large rate variance of {variance_pct:.2f}% (threshold {large_cut:.0f}%)",
                "points": int(r02["points"]),
            }
        )
    elif variance_pct >= mod_cut:
        fired.append(
            {
                "id": r03["id"],
                "reason": f"Moderate rate variance of {variance_pct:.2f}% (threshold {mod_cut:.0f}%)",
                "points": int(r03["points"]),
            }
        )

    r04 = rules["R04_MISSING_APPROVAL"]
    if approval == "N":
        fired.append(
            {
                "id": r04["id"],
                "reason": "No approval recorded for this override",
                "points": int(r04["points"]),
            }
        )

    r05 = rules["R05_ELEVATED_USER_VOLUME"]
    vol_cut = int(r05["params"]["threshold"])
    if volume >= vol_cut:
        fired.append(
            {
                "id": r05["id"],
                "reason": f"User posted {volume} overrides in the trailing 7 days (threshold {vol_cut})",
                "points": int(r05["points"]),
            }
        )

    score = sum(item["points"] for item in fired)
    high_cut = int(config.get("high_tier_threshold", 11))
    if score >= high_cut:
        tier = "High"
    elif score >= int(config["score_threshold"]):
        tier = "Medium"
    else:
        tier = "Low"

    return {
        "override_id": row["override_id"],
        "property_id": row["property_id"],
        "user_id": row["user_id"],
        "timestamp": row["timestamp"],
        "original_rate": f"{original:.2f}",
        "override_rate": f"{override:.2f}",
        "variance_amount": f"{variance_amount:.2f}",
        "variance_pct": f"{variance_pct:.2f}",
        "shift": shift,
        "approval_recorded": approval or row.get("approval_recorded", ""),
        "user_overrides_last_7_days": volume,
        "rules_fired": "|".join(item["id"] for item in fired),
        "reasons": "; ".join(item["reason"] for item in fired),
        "risk_score": score,
        "risk_tier": tier,
        "ai_rank": row.get("ai_rank", ""),
        "ai_note": row.get("ai_note", ""),
        "context_badge": "",
        "context_note": "",
        "suggested_action": suggested_action(tier, fired),
        "_fired": fired,
    }


def suggested_action(tier: str, fired: list[dict]) -> str:
    ids = {item["id"] for item in fired}
    if tier == "High" and "R04_MISSING_APPROVAL" in ids:
        return (
            "Escalate for manager review; confirm authorization and "
            "supporting folio documentation."
        )
    if tier == "High":
        return "Prioritize for reviewer testing; inspect override rationale and guest stay record."
    if "R04_MISSING_APPROVAL" in ids:
        return "Request approval documentation or supervisory attestation."
    if "R01_AFTER_HOURS" in ids:
        return "Confirm night-audit / duty-manager authorization for the off-hours change."
    if "R02_LARGE_VARIANCE" in ids or "R03_MODERATE_VARIANCE" in ids:
        return "Sample for reasonableness against BAR and occupancy conditions."
    if "R05_ELEVATED_USER_VOLUME" in ids:
        return "Review the user's recent override pattern for concentration or policy workarounds."
    return "Review for reasonableness and document the disposition."


# ---------------------------------------------------------------------------
# History / peer context (deterministic; the optional AI step only words these facts)
# ---------------------------------------------------------------------------
RULE_NOUNS = {
    "R01_AFTER_HOURS": "after-hours override",
    "R02_LARGE_VARIANCE": "large-variance override",
    "R03_MODERATE_VARIANCE": "moderate-variance override",
    "R04_MISSING_APPROVAL": "missing-approval override",
    "R05_ELEVATED_USER_VOLUME": "elevated-volume override",
}


def rule_noun(rule_id: str) -> str:
    return RULE_NOUNS.get(rule_id, rule_id.split("_", 1)[-1].replace("_", " ").lower() + " override")


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _sort_key(row: dict) -> tuple[str, str]:
    return (row["timestamp"], row["override_id"])


def month_label(month: str) -> str:
    """'2026-11' -> 'November 2026'."""
    year, mon = month.split("-")
    return f"{calendar.month_name[int(mon)]} {year}"


def history_signals(scored: list[dict], flagged: list[dict]) -> None:
    """Attach `history_facts` (dict) and `context_badge` to each flagged row, in place.

    Every number comes from the synthetic population itself; history is the months the file holds.
    - "Overrides" counts are over ALL overrides in the population where the rule fired.
    - "Flagged" counts are over the lead sheet (exceptions with a score at or above the cutoff).
    - The item's "primary rule" is the rule on that item the user has hit most often in the period;
      ties go to the earlier rule in rules.json (so a repeat after-hours poster reads as after-hours).
      This only picks what the note talks about; rule points and scoring are untouched.
    - Property flag rate = flagged / all overrides at the property; rank 1 = highest rate.
    """
    if not flagged:
        return
    stamps = sorted(r["timestamp"] for r in scored)
    start, end = stamps[0][:10], stamps[-1][:10]
    months = sorted({r["timestamp"][:7] for r in scored})

    def fired_ids(r: dict) -> list[str]:
        return [f["id"] for f in r.get("_fired") or []]

    overrides_by_prop = Counter(r["property_id"] for r in scored)
    flagged_by_prop = Counter(r["property_id"] for r in flagged)
    props = sorted(overrides_by_prop)
    rate = {p: flagged_by_prop.get(p, 0) / overrides_by_prop[p] for p in props}
    top_n = math.ceil(len(props) / 4)

    flagged_by_user: dict[str, list[dict]] = {}
    for r in flagged:
        flagged_by_user.setdefault(r["user_id"], []).append(r)
    rule_rows: dict[str, list[dict]] = {}
    user_rule_rows: dict[tuple[str, str], list[dict]] = {}
    for r in sorted(scored, key=_sort_key):
        for rid in fired_ids(r):
            rule_rows.setdefault(rid, []).append(r)
            user_rule_rows.setdefault((r["user_id"], rid), []).append(r)

    for row in flagged:
        fired = fired_ids(row)
        if not fired:
            continue
        user, prop = row["user_id"], row["property_id"]
        # Most-repeated rule for this user on this item; ties -> earlier rule (fired is in rules.json order).
        primary = max(fired, key=lambda rid: (len(user_rule_rows[(user, rid)]), -fired.index(rid)))
        same = user_rule_rows[(user, primary)]
        ids = [r["override_id"] for r in same]
        month = row["timestamp"][:7]
        same_month = [r for r in same if r["timestamp"][:7] == month]
        rule_total = len(rule_rows[primary])
        user_flagged = sorted(flagged_by_user[user], key=_sort_key)
        rank = 1 + sum(1 for p in props if rate[p] > rate[prop])
        top_quartile = rate[prop] > 0 and rank <= top_n
        facts = {
            "period_start": start,
            "period_end": end,
            "n_months": len(months),
            "first_month": months[0],
            "last_month": months[-1],
            "month": month,
            "primary_rule": primary,
            "rule_noun": rule_noun(primary),
            "user_id": user,
            "user_rule_nth": ids.index(row["override_id"]) + 1,
            "user_rule_total": len(same),
            "user_rule_month_nth": [r["override_id"] for r in same_month].index(row["override_id"]) + 1,
            "user_rule_month_total": len(same_month),
            "user_rule_months_hit": len({r["timestamp"][:7] for r in same}),
            "rule_total": rule_total,
            "user_rule_share_pct": round(100.0 * len(same) / rule_total, 1),
            "user_flagged_nth": [r["override_id"] for r in user_flagged].index(row["override_id"]) + 1,
            "user_flagged_total": len(user_flagged),
            "user_flagged_months": len({r["timestamp"][:7] for r in user_flagged}),
            "property_id": prop,
            "property_flagged": flagged_by_prop[prop],
            "property_overrides": overrides_by_prop[prop],
            "property_flag_rate_pct": round(100.0 * rate[prop], 1),
            "property_rank": rank,
            "property_count": len(props),
            "property_top_quartile": top_quartile,
            "property_flagged_months": len({r["timestamp"][:7] for r in flagged if r["property_id"] == prop}),
            "repeat": ids.index(row["override_id"]) >= 1,
        }
        row["history_facts"] = facts
        row["context_badge"] = " \u00b7 ".join(
            b for b, on in (("Repeat", facts["repeat"]), ("Top quartile", top_quartile)) if on
        )


def _share_shown(f: dict) -> bool:
    """The user's share of all such overrides is only worth stating for repeat users or a big share."""
    return f["user_rule_total"] >= 2 or f["user_rule_share_pct"] >= 15


def _since(f: dict) -> str:
    return f"since {month_label(f['first_month'])}"


def _month_name_only(month: str) -> str:
    """'2026-11' -> 'November'."""
    return calendar.month_name[int(month.split("-")[1])]


def _ordinal_clause(f: dict) -> str:
    """Ordinal plus window start, without a heavy 'Nth of N': "This is U114's 2nd large-variance override since June 2026"."""
    user, noun = f["user_id"], f["rule_noun"]
    if f["user_rule_total"] == 1:
        return f"This is {user}'s first {noun} {_since(f)}"
    return f"This is {user}'s {_ordinal(f['user_rule_nth'])} {noun} {_since(f)}"


def _month_clause(f: dict) -> str | None:
    """Month ordinal when the user has more than one of this type in the same month, else None.

    Drops the year when it is already stated in the 'since June 2026' clause.
    """
    if f["user_rule_month_total"] < 2:
        return None
    label = _month_name_only(f["month"])
    if f["month"][:4] != f["first_month"][:4]:
        label = month_label(f["month"])
    return f"the {_ordinal(f['user_rule_month_nth'])} in {label}"


def _occurrence_clause(f: dict, *, short: bool = False) -> str:
    """Months with an occurrence, in its own short clause."""
    user, n, hit = f["user_id"], f["n_months"], f["user_rule_months_hit"]
    if short:
        if hit == n:
            return f"{user} has had one every month {_since(f)}"
        return f"{user} has had one in {hit} of the last {n} months"
    noun = f["rule_noun"]
    if hit == n:
        return f"{user} has had at least one {noun} in every month {_since(f)}"
    return f"{user} has had at least one {noun} in {hit} of the last {n} months"


def _clause_text(line: str) -> str:
    """Strip an optional 'Label: ' prefix and a trailing period."""
    rest = line.split(": ", 1)[1] if ": " in line else line
    return rest.rstrip(".")


def history_fact_lines(facts: dict) -> list[str]:
    """Labeled, unambiguous facts, most notable first. AI input and basis of the fallback note."""
    f, noun, user = facts, facts["rule_noun"], facts["user_id"]
    n = f["n_months"]
    tail = ", top quartile" if f["property_top_quartile"] else ""
    ordinal = f"Ordinal: {_ordinal_clause(f)}."
    prop = (
        f"Property: {f['property_id']} ranks {f['property_rank']} of {f['property_count']} "
        f"by flag rate ({f['property_flag_rate_pct']:.1f}% of overrides flagged{tail})."
    )
    # A single occurrence at a hotspot property: name the property only when it is notable.
    if f["user_rule_total"] < 2 and f["property_top_quartile"]:
        ordinal = (
            f"Ordinal: {_ordinal_clause(f)}, at {f['property_id']} "
            f"(rank {f['property_rank']} of {f['property_count']} by flag rate)."
        )
    lines = [ordinal]
    if f["user_rule_total"] >= 2:
        lines.append(f"Months with an occurrence: {_occurrence_clause(f)}.")
    month = _month_clause(f)
    if month:
        lines.append(f"This month: {month}.")
    if _share_shown(f):
        lines.append(
            f"Share: {user} accounts for {f['user_rule_share_pct']:.0f}% of all {noun}s "
            f"({f['user_rule_total']} of {f['rule_total']})."
        )
    # Skip flagged-exception lines when they just repeat the primary-rule counts.
    if f["user_flagged_total"] >= 2 and (
        f["user_flagged_total"] != f["user_rule_total"]
        or f["user_flagged_months"] != f["user_rule_months_hit"]
    ):
        lines.append(f"Flagged exceptions: {user} has {f['user_flagged_total']} flagged exceptions {_since(f)}.")
        if f["user_flagged_months"] == n:
            lines.append(
                f"Months with a flagged exception: {user} has had a flagged exception in every month {_since(f)}."
            )
        else:
            lines.append(
                f"Months with a flagged exception: {user} has had a flagged exception in "
                f"{f['user_flagged_months']} of the last {n} months."
            )
    if not (f["user_rule_total"] < 2 and f["property_top_quartile"]):
        lines.append(prop)
    lines.append(
        f"Property months flagged: {f['property_id']} was flagged in "
        f"{f['property_flagged_months']} of the last {n} months."
    )
    lines.append(
        f"History window: {month_label(f['first_month'])} to {month_label(f['last_month'])} ({n} months)."
    )
    return [f"Suggested note: {history_template_note(f)}"] + lines


def history_template_note(facts: dict) -> str:
    """Deterministic short context note (25 words or fewer) built only from the facts (no AI)."""
    f = facts
    if f["user_rule_total"] >= 2:
        note = _ordinal_clause(f)
        month = _month_clause(f)
        if month:
            # Same-month repeat: fold the month ordinal in and drop the months-with-occurrence clause.
            return f"{note} and {month}."
        return f"{note}; {_occurrence_clause(f, short=True)}."
    note = _ordinal_clause(f)
    if f["property_top_quartile"]:
        note += f", at {f['property_id']} (rank {f['property_rank']} of {f['property_count']} by flag rate)"
    return note + "."


def flag_rows(rows: list[dict], config: dict) -> list[dict]:
    scored = [evaluate_row(row, config) for row in rows]
    threshold = int(config["score_threshold"])
    flagged = [r for r in scored if r["risk_score"] >= threshold]
    flagged.sort(key=lambda r: (-r["risk_score"], r["timestamp"], r["override_id"]))
    for i, row in enumerate(flagged, start=1):
        row["rank"] = i
    history_signals(scored, flagged)
    return flagged


def write_lead_csv(flagged: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in flagged:
            out = {k: row.get(k, "") for k in CSV_FIELDS}
            if isinstance(out["history_facts"], dict):
                out["history_facts"] = json.dumps(out["history_facts"], separators=(",", ":"))
            writer.writerow(out)


def write_rules_log(
    *,
    log_dir: Path,
    config: dict,
    config_path: Path,
    source_path: Path,
    lead_path: Path,
    n_in: int,
    flagged: list[dict],
    run_at: datetime,
) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = run_at.strftime("%Y%m%d_%H%M%S")
    path = log_dir / f"rules_run_{stamp}.json"
    rule_counts = Counter()
    for row in flagged:
        for item in row.get("_fired") or []:
            rule_counts[item["id"]] += 1
        if not row.get("_fired") and row.get("rules_fired"):
            for rid in str(row["rules_fired"]).split("|"):
                if rid:
                    rule_counts[rid] += 1

    payload = {
        "run_at": run_at.isoformat(timespec="seconds"),
        "rules_file": str(config_path),
        "source_file": str(source_path),
        "lead_sheet": str(lead_path),
        "score_threshold": int(config["score_threshold"]),
        "high_tier_threshold": int(config.get("high_tier_threshold", 11)),
        "rules": [
            {
                "id": r["id"],
                "name": r["name"],
                "description": r["description"],
                "points": r["points"],
                "params": r.get("params", {}),
                "exceptions_flagged": int(rule_counts.get(r["id"], 0)),
            }
            for r in config["rules"]
        ],
        "row_counts": {
            "population": n_in,
            "exceptions": len(flagged),
            "high": sum(1 for r in flagged if r["risk_tier"] == "High"),
            "medium": sum(1 for r in flagged if r["risk_tier"] == "Medium"),
        },
        "rules_fired_counts": dict(rule_counts),
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _try_import_openpyxl():
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter

        return {
            "Workbook": Workbook,
            "Alignment": Alignment,
            "Border": Border,
            "Font": Font,
            "PatternFill": PatternFill,
            "Side": Side,
            "get_column_letter": get_column_letter,
        }
    except ImportError:
        return None


def write_excel(
    flagged: list[dict],
    population: list[dict],
    config: dict,
    path: Path,
    log_payload_counts: dict,
) -> Path | None:
    ox = _try_import_openpyxl()
    if ox is None:
        return None

    wb = ox["Workbook"]()
    font_title = ox["Font"](name="Calibri", size=16, bold=True, color="1B4F72")
    font_section = ox["Font"](name="Calibri", size=12, bold=True, color="1B4F72")
    font_header = ox["Font"](name="Calibri", size=10, bold=True, color="FFFFFF")
    font_body = ox["Font"](name="Calibri", size=10)
    font_bold = ox["Font"](name="Calibri", size=10, bold=True)
    fill_header = ox["PatternFill"]("solid", fgColor="1B4F72")
    fill_high = ox["PatternFill"]("solid", fgColor=HIGHLIGHT_HIGH)
    fill_med = ox["PatternFill"]("solid", fgColor=HIGHLIGHT_MODERATE)
    fill_label = ox["PatternFill"]("solid", fgColor="D6EAF8")
    thin = ox["Border"](
        left=ox["Side"](style="thin", color="BFBFBF"),
        right=ox["Side"](style="thin", color="BFBFBF"),
        top=ox["Side"](style="thin", color="BFBFBF"),
        bottom=ox["Side"](style="thin", color="BFBFBF"),
    )
    wrap = ox["Alignment"](wrap_text=True, vertical="top")

    stamps = [parse_ts(r["timestamp"]) for r in population]
    properties = sorted({r["property_id"] for r in population})
    rule_counts = log_payload_counts

    # --- Control Test sheet ---
    ws = wb.active
    ws.title = "Control Test"
    ws["A1"] = "Rate Override Exception Testing — Control Test Workpaper"
    ws["A1"].font = font_title
    ws.merge_cells("A1:F1")
    ws["A2"] = "Rate-override exception monitoring demo — synthetic hospitality data only (no client data)"
    ws["A2"].font = ox["Font"](name="Calibri", size=10, italic=True, color="666666")
    ws.merge_cells("A2:F2")

    def label_value(cell_l, label, cell_v, value, row_idx):
        ws[cell_l] = label
        ws[cell_l].font = font_bold
        ws[cell_l].fill = fill_label
        ws[cell_v] = value
        ws[cell_v].font = font_body
        ws[cell_v].alignment = wrap

    ws["A4"] = "1. Objective"
    ws["A4"].font = font_section
    ws.merge_cells("A5:F7")
    ws["A5"] = (
        "Test whether front-desk rate overrides posted in the property management "
        "system are authorized, reasonable in amount, and executed within approved "
        "hours and volume expectations. The test is designed to surface combinations "
        "associated with revenue leakage or control gaps (after-hours postings, large "
        "discounts, missing approvals, and concentrated user activity) while recognizing "
        "that some overrides are legitimate commercial decisions."
    )
    ws["A5"].alignment = wrap
    ws["A5"].font = font_body

    ws["A9"] = "2. Population"
    ws["A9"].font = font_section
    label_value("A10", "Source file", "B10", "rate_overrides.csv (synthetic)", 10)
    label_value("A11", "Population size", "B11", f"{len(population)} rate-override transactions", 11)
    label_value(
        "A12",
        "Period",
        "B12",
        f"{min(stamps).date().isoformat()} through {max(stamps).date().isoformat()}",
        12,
    )
    label_value("A13", "Properties in scope", "B13", ", ".join(properties), 13)
    label_value(
        "A14",
        "Users in scope",
        "B14",
        f"{len({r['user_id'] for r in population})} front-desk user IDs",
        14,
    )
    label_value(
        "A15",
        "Selection",
        "B15",
        (
            f"All population rows were scored. Rows with risk_score >= "
            f"{int(config['score_threshold'])} were retained as exceptions "
            f"({len(flagged)} items)."
        ),
        15,
    )
    ws.merge_cells("B10:F10")
    ws.merge_cells("B11:F11")
    ws.merge_cells("B12:F12")
    ws.merge_cells("B13:F13")
    ws.merge_cells("B14:F14")
    ws.merge_cells("B15:F15")

    ws["A17"] = "3. Attributes tested"
    ws["A17"].font = font_section
    attr_headers = ["Rule ID", "Attribute / rule", "Threshold / test", "Points", "Exceptions"]
    for col, header in enumerate(attr_headers, start=1):
        cell = ws.cell(18, col, header)
        cell.font = font_header
        cell.fill = fill_header
        cell.border = thin

    for i, rule in enumerate(config["rules"], start=19):
        params = rule.get("params") or {}
        if rule["id"] == "R01_AFTER_HOURS":
            thresh = (
                f"Hour < {params.get('day_start_hour', 6):02d}:00 or "
                f">= {params.get('day_end_hour', 22):02d}:00, or Overnight shift"
            )
        elif rule["id"] in ("R02_LARGE_VARIANCE", "R03_MODERATE_VARIANCE"):
            thresh = f"variance_pct >= {params.get('threshold_pct')}%"
        elif rule["id"] == "R04_MISSING_APPROVAL":
            thresh = "approval_recorded = N"
        elif rule["id"] == "R05_ELEVATED_USER_VOLUME":
            thresh = f"user_overrides_last_7_days >= {params.get('threshold')}"
        else:
            thresh = json.dumps(params) if params else "See description"
        values = [
            rule["id"],
            f"{rule['name']}: {rule['description']}",
            thresh,
            rule["points"],
            int(rule_counts.get(rule["id"], 0)),
        ]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(i, col, value)
            cell.font = font_body
            cell.border = thin
            cell.alignment = wrap
    last_attr = 18 + len(config["rules"])

    results_row = last_attr + 2
    ws.cell(results_row, 1, "4. Exception results").font = font_section
    n_high = sum(1 for r in flagged if r["risk_tier"] == "High")
    n_med = sum(1 for r in flagged if r["risk_tier"] == "Medium")
    ws.cell(
        results_row + 1,
        1,
        (
            f"{len(flagged)} exceptions identified from {len(population)} population rows "
            f"({n_high} High, {n_med} Medium). Scoring: High if risk_score >= "
            f"{int(config.get('high_tier_threshold', 11))}; Medium if risk_score >= "
            f"{int(config['score_threshold'])}. Lead sheet is ranked by risk_score descending."
        ),
    ).alignment = wrap
    ws.merge_cells(start_row=results_row + 1, start_column=1, end_row=results_row + 2, end_column=6)

    sample_row = results_row + 4
    ws.cell(sample_row, 1, "5. Sample explanations (highest-ranked exceptions)").font = font_section
    sample_headers = ["Rank", "Override ID", "Tier", "Score", "Explanation"]
    for col, header in enumerate(sample_headers, start=1):
        cell = ws.cell(sample_row + 1, col, header)
        cell.font = font_header
        cell.fill = fill_header
        cell.border = thin
    samples = flagged[:8]
    for i, row in enumerate(samples):
        values = [row["rank"], row["override_id"], row["risk_tier"], row["risk_score"], row["reasons"]]
        for col, value in enumerate(values, start=1):
            cell = ws.cell(sample_row + 2 + i, col, value)
            cell.font = font_body
            cell.border = thin
            cell.alignment = wrap
            if row["risk_tier"] == "High":
                cell.fill = fill_high
                cell.font = ox["Font"](name="Calibri", size=10, color=HIGHLIGHT_HIGH_TEXT)
            elif row["risk_tier"] == "Medium":
                cell.fill = fill_med
                cell.font = ox["Font"](name="Calibri", size=10, color=HIGHLIGHT_MODERATE_TEXT)
    sign_row = sample_row + 2 + len(samples) + 2
    ws.cell(sign_row, 1, "6. Reviewer sign-off").font = font_section
    sign_headers = ["Role", "Name", "Date", "Conclusion / comments"]
    for col, header in enumerate(sign_headers, start=1):
        cell = ws.cell(sign_row + 1, col, header)
        cell.font = font_header
        cell.fill = fill_header
        cell.border = thin
    for i, role in enumerate(("Prepared by", "Reviewed by")):
        ws.cell(sign_row + 2 + i, 1, role).font = font_body
        for col in range(1, 5):
            cell = ws.cell(sign_row + 2 + i, col, ws.cell(sign_row + 2 + i, col).value)
            cell.border = thin
            cell.font = font_body
    ws.cell(
        sign_row + 5,
        1,
        "Conclusion (draft / demo): Exceptions above are provided for reviewer walkthrough of the "
        "monitoring prototype. No audit opinion is expressed. Population is synthetic.",
    ).alignment = wrap
    ws.merge_cells(start_row=sign_row + 5, start_column=1, end_row=sign_row + 6, end_column=6)

    legend_ct = sign_row + 8
    ws.cell(legend_ct, 1, "7. Exception cell highlighting").font = font_section
    ws.merge_cells(start_row=legend_ct + 1, start_column=1, end_row=legend_ct + 3, end_column=6)
    ws.cell(
        legend_ct + 1,
        1,
        "On the Exceptions sheet, only the cells that caused a rule to fire are highlighted "
        "(not the entire row). Deep red marks high-weight triggers: after-hours (timestamp and shift), "
        "large variance (dollar and percent variance), missing approval (approval_recorded), and "
        "elevated 7-day volume (user_overrides_last_7_days). Gold marks a moderate variance trigger "
        "on the dollar and percent variance cells. Section 5 above still uses row shading for risk tier "
        "(High / Medium) on the sample explanations.",
    ).alignment = wrap
    swatch_high = ws.cell(legend_ct + 4, 1, "")
    swatch_high.fill = ox["PatternFill"]("solid", fgColor=HIGHLIGHT_HIGH)
    swatch_high.border = thin
    ws.cell(legend_ct + 4, 2, "Deep red — high-weight rule trigger").font = font_body
    swatch_mod = ws.cell(legend_ct + 5, 1, "")
    swatch_mod.fill = ox["PatternFill"]("solid", fgColor=HIGHLIGHT_MODERATE)
    swatch_mod.border = thin
    ws.cell(legend_ct + 5, 2, "Gold — moderate-weight rule trigger").font = font_body

    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 48
    ws.column_dimensions["C"].width = 46
    ws.column_dimensions["D"].width = 14
    ws.column_dimensions["E"].width = 70
    ws.column_dimensions["F"].width = 18
    ws.row_dimensions[1].height = 22
    ws.row_dimensions[5].height = 62
    ws["A5"].alignment = wrap
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 1
    ws.print_title_rows = "1:2"
    ws.page_setup.paperSize = ws.PAPERSIZE_TABLOID
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    # --- Exceptions sheet ---
    fill_trigger_high = ox["PatternFill"]("solid", fgColor=HIGHLIGHT_HIGH)
    fill_trigger_mod = ox["PatternFill"]("solid", fgColor=HIGHLIGHT_MODERATE)
    trigger_fills = {"high": fill_trigger_high, "mod": fill_trigger_mod}

    ex = wb.create_sheet("Exceptions")
    for col, header in enumerate(LEAD_FIELDS, start=1):
        cell = ex.cell(1, col, header)
        cell.font = font_header
        cell.fill = fill_header
        cell.border = thin
        cell.alignment = ox["Alignment"](horizontal="center", wrap_text=True, vertical="center")
    last_data_row = 1 + len(flagged)
    for r_idx, row in enumerate(flagged, start=2):
        triggered = highlight_fields(row.get("rules_fired"))
        for c_idx, field in enumerate(LEAD_FIELDS, start=1):
            value = row.get(field, "")
            if field in {"rank", "risk_score", "user_overrides_last_7_days", "ai_rank"}:
                try:
                    value = int(value) if str(value) != "" else ""
                except (TypeError, ValueError):
                    pass
            elif field in {"original_rate", "override_rate", "variance_amount", "variance_pct"}:
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    pass
            cell = ex.cell(r_idx, c_idx, value)
            cell.font = font_body
            cell.border = thin
            cell.alignment = wrap
            hex_fill = triggered.get(field)
            if hex_fill:
                cell.fill = trigger_fills["mod"] if hex_fill == HIGHLIGHT_MODERATE else trigger_fills["high"]
                cell.font = ox["Font"](
                    name="Calibri", size=10, bold=True, color=highlight_text(hex_fill)
                )
            if field in {"original_rate", "override_rate", "variance_amount"} and isinstance(value, float):
                cell.number_format = '"$"#,##0.00'
            if field == "variance_pct" and isinstance(value, float):
                cell.number_format = "0.00"
    ex.freeze_panes = "A2"
    ex.auto_filter.ref = f"A1:{ox['get_column_letter'](len(LEAD_FIELDS))}{last_data_row}"
    legend_row = last_data_row + 2
    ex.cell(legend_row, 1, "Highlight legend (cells that triggered a rule)").font = font_section
    ex.merge_cells(start_row=legend_row, start_column=1, end_row=legend_row, end_column=6)
    legend_items = [
        (HIGHLIGHT_HIGH, "Deep red — high-weight trigger: after-hours (timestamp, shift); "
         "large variance (variance amount and %); missing approval (approval_recorded); "
         "elevated 7-day volume (user_overrides_last_7_days)."),
        (HIGHLIGHT_MODERATE, "Gold — moderate variance trigger (variance amount and %)."),
    ]
    for i, (hex_color, caption) in enumerate(legend_items):
        swatch = ex.cell(legend_row + 1 + i, 1, "")
        swatch.fill = ox["PatternFill"]("solid", fgColor=hex_color)
        swatch.border = thin
        cell = ex.cell(legend_row + 1 + i, 2, caption)
        cell.font = font_body
        cell.alignment = wrap
        ex.merge_cells(start_row=legend_row + 1 + i, start_column=2, end_row=legend_row + 1 + i, end_column=8)
        ex.row_dimensions[legend_row + 1 + i].height = 28
    widths = {
        "rank": 8,
        "override_id": 14,
        "property_id": 12,
        "user_id": 10,
        "timestamp": 20,
        "original_rate": 14,
        "override_rate": 14,
        "variance_amount": 16,
        "variance_pct": 12,
        "shift": 12,
        "approval_recorded": 18,
        "user_overrides_last_7_days": 16,
        "rules_fired": 42,
        "reasons": 60,
        "risk_score": 12,
        "risk_tier": 12,
        "ai_rank": 10,
        "ai_note": 50,
        "context_badge": 16,
        "context_note": 50,
        "suggested_action": 46,
    }
    for col, field in enumerate(LEAD_FIELDS, start=1):
        ex.column_dimensions[ox["get_column_letter"](col)].width = widths.get(field, 16)
    ex.row_dimensions[1].height = 22
    ex.page_setup.orientation = "landscape"
    ex.page_setup.fitToPage = True
    ex.page_setup.fitToWidth = 1
    ex.page_setup.fitToHeight = 0
    ex.page_setup.paperSize = ex.PAPERSIZE_TABLOID
    ex.sheet_view.showGridLines = False
    ex.print_title_rows = "1:1"

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def write_control_test_markdown(
    flagged: list[dict],
    population: list[dict],
    config: dict,
    path: Path,
    rule_counts: dict,
) -> Path:
    stamps = [parse_ts(r["timestamp"]) for r in population]
    properties = ", ".join(sorted({r["property_id"] for r in population}))
    n_high = sum(1 for r in flagged if r["risk_tier"] == "High")
    n_med = sum(1 for r in flagged if r["risk_tier"] == "Medium")
    lines = [
        "# Rate Override Exception Testing — Control Test Workpaper",
        "",
        "_Rate-override exception monitoring demo — synthetic hospitality data only (no client data)._",
        "",
        "## 1. Objective",
        "",
        "Test whether front-desk rate overrides posted in the property management "
        "system are authorized, reasonable in amount, and executed within approved "
        "hours and volume expectations. The test surfaces combinations associated "
        "with revenue leakage or control gaps (after-hours postings, large discounts, "
        "missing approvals, and concentrated user activity).",
        "",
        "## 2. Population",
        "",
        f"- Source file: rate_overrides.csv (synthetic)",
        f"- Population size: {len(population)} rate-override transactions",
        f"- Period: {min(stamps).date().isoformat()} through {max(stamps).date().isoformat()}",
        f"- Properties in scope: {properties}",
        f"- Users in scope: {len({r['user_id'] for r in population})} front-desk user IDs",
        f"- Selection: all rows scored; risk_score >= {int(config['score_threshold'])} retained "
        f"({len(flagged)} exceptions).",
        "",
        "## 3. Attributes tested",
        "",
        "| Rule ID | Attribute / rule | Threshold / test | Points | Exceptions |",
        "| --- | --- | --- | --- | --- |",
    ]
    for rule in config["rules"]:
        params = rule.get("params") or {}
        if rule["id"] == "R01_AFTER_HOURS":
            thresh = (
                f"Hour < {params.get('day_start_hour', 6):02d}:00 or "
                f">= {params.get('day_end_hour', 22):02d}:00, or Overnight shift"
            )
        elif rule["id"] in ("R02_LARGE_VARIANCE", "R03_MODERATE_VARIANCE"):
            thresh = f"variance_pct >= {params.get('threshold_pct')}%"
        elif rule["id"] == "R04_MISSING_APPROVAL":
            thresh = "approval_recorded = N"
        elif rule["id"] == "R05_ELEVATED_USER_VOLUME":
            thresh = f"user_overrides_last_7_days >= {params.get('threshold')}"
        else:
            thresh = json.dumps(params) if params else "See description"
        desc = rule["description"].replace("|", "/")
        lines.append(
            f"| {rule['id']} | {rule['name']}: {desc} | {thresh} | {rule['points']} | "
            f"{int(rule_counts.get(rule['id'], 0))} |"
        )
    lines += [
        "",
        "## 4. Exception results",
        "",
        f"{len(flagged)} exceptions identified from {len(population)} population rows "
        f"({n_high} High, {n_med} Medium). High if risk_score >= "
        f"{int(config.get('high_tier_threshold', 11))}; Medium if risk_score >= "
        f"{int(config['score_threshold'])}.",
        "",
        "## 5. Sample explanations (highest-ranked exceptions)",
        "",
        "| Rank | Override ID | Tier | Score | Explanation |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in flagged[:8]:
        reason = str(row.get("reasons", "")).replace("|", "/")
        lines.append(
            f"| {row['rank']} | {row['override_id']} | {row['risk_tier']} | "
            f"{row['risk_score']} | {reason} |"
        )
    lines += [
        "",
        "## 6. Reviewer sign-off",
        "",
        "| Role | Name | Date | Conclusion / comments |",
        "| --- | --- | --- | --- |",
        "| Prepared by |  |  |  |",
        "| Reviewed by |  |  |  |",
        "",
        "Conclusion (draft / demo): Exceptions above are provided for reviewer "
        "walkthrough of the monitoring prototype. No audit opinion is expressed. "
        "Population is synthetic.",
        "",
        "## 7. Exception cell highlighting",
        "",
        "On the Exceptions sheet of the Excel workpaper, only the cells that caused a rule "
        "to fire are highlighted (not the entire row):",
        "",
        "- Deep red — high-weight trigger: after-hours (timestamp, shift); large variance "
        "($ and %); missing approval (`approval_recorded`); elevated 7-day volume "
        "(`user_overrides_last_7_days`).",
        "- Gold — moderate variance trigger ($ and % variance).",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path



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


def run(
    *,
    source_path: Path | None = None,
    rules_path: Path | None = None,
    lead_path: Path | None = None,
    excel_path: Path | None = None,
    log_dir: Path | None = None,
    preserve_ai: bool = True,
) -> dict:
    source_path = source_path or (ROOT / "rate_overrides.csv")
    rules_path = rules_path or (ROOT / "rules.json")
    lead_path = lead_path or (ROOT / "lead_sheet.csv")
    excel_path = excel_path or (ROOT / "lead_sheet.xlsx")
    log_dir = log_dir or (ROOT / "logs")
    md_path = ROOT / "control_test.md"

    config = load_rules(rules_path)
    population = load_overrides(source_path)
    flagged = flag_rows(population, config)
    if preserve_ai:
        flagged = carry_forward_ai_notes(flagged, lead_path, "override_id")
    write_lead_csv(flagged, lead_path)

    run_at = datetime.now()
    log_path = write_rules_log(
        log_dir=log_dir,
        config=config,
        config_path=rules_path,
        source_path=source_path,
        lead_path=lead_path,
        n_in=len(population),
        flagged=flagged,
        run_at=run_at,
    )
    rule_counts = Counter()
    for row in flagged:
        for rid in str(row.get("rules_fired") or "").split("|"):
            if rid:
                rule_counts[rid] += 1

    excel_written = write_excel(flagged, population, config, excel_path, rule_counts)
    md_written = None
    if excel_written is None:
        md_written = write_control_test_markdown(
            flagged, population, config, md_path, rule_counts
        )

    return {
        "population": len(population),
        "exceptions": len(flagged),
        "high": sum(1 for r in flagged if r["risk_tier"] == "High"),
        "medium": sum(1 for r in flagged if r["risk_tier"] == "Medium"),
        "score_threshold": int(config["score_threshold"]),
        "high_tier_threshold": int(config.get("high_tier_threshold", 11)),
        "rule_counts": dict(rule_counts),
        "flagged": flagged,
        "lead_path": lead_path,
        "excel_path": excel_written,
        "markdown_path": md_written,
        "log_path": log_path,
        "config": config,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "rate_overrides.csv")
    parser.add_argument("--rules", type=Path, default=ROOT / "rules.json")
    parser.add_argument("--lead-sheet", type=Path, default=ROOT / "lead_sheet.csv")
    parser.add_argument("--excel", type=Path, default=ROOT / "lead_sheet.xlsx")
    parser.add_argument("--log-dir", type=Path, default=ROOT / "logs")
    args = parser.parse_args(argv)

    result = run(
        source_path=args.source,
        rules_path=args.rules,
        lead_path=args.lead_sheet,
        excel_path=args.excel,
        log_dir=args.log_dir,
    )
    print("Rate-override exception run")
    print(f"  Population:     {result['population']}")
    print(f"  Exceptions:     {result['exceptions']}  "
          f"(High {result['high']}, Medium {result['medium']})")
    print(f"  Score cutoff:   {result['score_threshold']}  "
          f"(High tier at {result['high_tier_threshold']}+)")
    print("  Rules fired:")
    for rule in result["config"]["rules"]:
        print(f"    {rule['id']:28s} {result['rule_counts'].get(rule['id'], 0):3d}  "
              f"({rule['points']} pts)")
    print(f"  Lead sheet:     {result['lead_path']}")
    if result["excel_path"]:
        print(f"  Excel:          {result['excel_path']}")
    if result["markdown_path"]:
        print(f"  Control test:   {result['markdown_path']}  (openpyxl not installed)")
    print(f"  Rules log:      {result['log_path']}")
    if result["flagged"]:
        print("  Top 5:")
        for row in result["flagged"][:5]:
            print(
                f"    {row['rank']:>2}. {row['override_id']}  "
                f"{row['risk_tier']:6s}  score={row['risk_score']}  "
                f"{row['user_id']}  {row['timestamp']}  {row['rules_fired']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
