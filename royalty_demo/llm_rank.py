#!/usr/bin/env python3
"""Optional LLM ranking / one-sentence summary step for the royalty audit agent.

Runs ONLY on the already-flagged lead-sheet items. The step is a convenience and is
non-blocking: with no API key, an API failure, or --no-llm, the lead sheet is produced
unchanged with the LLM columns blank.

Uses the xAI Grok API (OpenAI-compatible chat completions, https://api.x.ai/v1).
The key is read from the XAI_API_KEY environment variable (or passed in by the app from
st.secrets) and is never printed or logged. A Microsoft shop would run this same step via
Azure OpenAI or Copilot Studio inside their own tenant.

The ranking step's `ai_note` (the Reason line) is grounding-checked: a note that mentions a control
condition whose rule did not fire, or that cites a number not in the row facts, is rejected. One retry
is attempted for rejected notes; a still-bad note falls back to an [AUTO] sentence built from the
fired rules. The retry is part of the same run and does not take another live-AI cap slot.

A second, lighter call writes a one-sentence `context_note` for each flagged item. The facts behind it
(how many of the last months the franchise was flagged for the same exception, its on-time-submission
and variance standing in the portfolio) are computed in Python by run_agent.py and stored in the lead
sheet's `history_facts` column; the model only words them. A note that cites a number not in those
facts is rejected, and a failed call falls back to a template sentence built from the same facts.
This step never blocks the ranking step.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent

DEFAULT_MODEL = "grok-4.3"  # current inexpensive chat model; see https://docs.x.ai/developers/models
DEFAULT_BASE_URL = "https://api.x.ai/v1"
KEY_ENV, MODEL_ENV, BASE_URL_ENV = "XAI_API_KEY", "XAI_MODEL", "XAI_BASE_URL"
DEMO_PREFIX = "[DEMO]"  # canned sample notes (demo mode)
AUTO_PREFIX = "[AUTO]"  # template fallback: reason notes from fired rules, context notes from history facts
REASON_MAX_LEN = 400
REASON_RETRY_SYSTEM = (
    "You rewrite one-sentence reason notes for franchise royalty exceptions in an internal audit. "
    "Use only the fired rules and the facts provided. Return JSON only."
)
RULE_SHORT_NAMES = {
    "R01_REVENUE_MISMATCH_LARGE": "large revenue mismatch",
    "R02_REVENUE_MISMATCH_MODERATE": "moderate revenue mismatch",
    "R03_ROYALTY_RATE_MISMATCH": "royalty-rate mismatch",
    "R04_MISSING_SUBMISSION": "missing submission",
    "R05_HISTORY_SPIKE_DROP": "revenue spike/drop",
    "R06_LATE_SUBMISSION": "late submission",
    "R07_MARKETING_FEE_MISMATCH": "marketing-fee mismatch",
    "R08_NIGHTS_MISMATCH": "room-night mismatch",
}
CONDITION_KEYWORDS = [
    (("revenue mismatch",), ("R01_REVENUE_MISMATCH_LARGE", "R02_REVENUE_MISMATCH_MODERATE")),
    (("large revenue",), ("R01_REVENUE_MISMATCH_LARGE",)),
    (("moderate revenue",), ("R02_REVENUE_MISMATCH_MODERATE",)),
    (("royalty-rate", "royalty rate", "royalty variance"), ("R03_ROYALTY_RATE_MISMATCH",)),
    (("missing submission", "no submission", "no franchisee submission"), ("R04_MISSING_SUBMISSION",)),
    (("history spike", "history drop", "spike signal", "drop signal", "spike/drop"), ("R05_HISTORY_SPIKE_DROP",)),
    (("late submission", "late"), ("R06_LATE_SUBMISSION",)),
    (("marketing fee", "marketing-fee"), ("R07_MARKETING_FEE_MISMATCH",)),
    (("nights mismatch", "room-night", "room night"), ("R08_NIGHTS_MISMATCH",)),
]

from run_agent import history_fact_lines, history_template_note  # noqa: E402


def _compact(row: dict) -> dict:
    keys = ["item_id", "property_id", "period", "reported_revenue", "crs_revenue", "revenue_variance_pct",
            "reported_nights", "crs_nights", "royalty_paid", "expected_royalty", "royalty_variance_pct",
            "marketing_variance_pct", "days_late", "history_change_pct", "est_royalty_exposure",
            "rules_fired", "risk_score", "risk_tier"]
    return {k: row.get(k, "") for k in keys}


def _compact_with_rules(row: dict) -> dict:
    out = _compact(row)
    out["fired_rules"] = fired_rule_labels(row)
    return out


def build_prompt(rows: list[dict]) -> str:
    return json.dumps({
        "role": "You assist an internal-audit review of franchise royalty and marketing-fee remittances "
                "for a franchisor (data is synthetic).",
        "task": "Rank the exceptions by combined strength of the control signals that actually fired "
                "(see each item's fired_rules) and estimated royalty exposure. Do not invent facts; use "
                "only the fields provided. ai_note must cite only fired rules and the numeric fields given; "
                "do not mention a control condition that did not fire (for example, do not say late "
                "submission, revenue mismatch, or royalty-rate unless that rule is in fired_rules).",
        "output": 'Return ONLY valid JSON: {"items": [{"item_id": "F001:2026-01", "ai_rank": 1, '
                  '"ai_note": "one sentence"}]}. ai_rank 1 is the highest priority; ai_note is a '
                  "single sentence on why the item warrants review. Return exactly one item per exception, with each "
                  "item_id copied exactly as given and every rank from 1 to N used once.",
        "exceptions": [_compact_with_rules(r) for r in rows],
    }, indent=2)


def mock_notes(rows: list[dict]) -> list[dict]:
    """Deterministic, clearly labelled fake notes so the demo runs without a key."""
    ordered = sorted(rows, key=lambda r: (int(float(r.get("rank") or 0)), r["item_id"]))  # keep the rules ranking
    items = []
    for i, r in enumerate(ordered, 1):
        fired = str(r.get("rules_fired") or "")
        bits = []
        if "R04_MISSING_SUBMISSION" in fired:
            bits.append("no franchisee submission for the period")
        if "R01_REVENUE_MISMATCH_LARGE" in fired or "R02_REVENUE_MISMATCH_MODERATE" in fired:
            bits.append(f"a {r['revenue_variance_pct']}% gap between reported and CRS revenue")
        if "R03_ROYALTY_RATE_MISMATCH" in fired:
            bits.append(f"royalty paid {r['royalty_variance_pct']}% versus contract")
        if "R05_HISTORY_SPIKE_DROP" in fired:
            bits.append(f"a {r['history_change_pct']}% move versus the property's own history")
        if not bits:
            bits.append(f"a risk score of {r['risk_score']}")
        reason = bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + f", and {bits[-1]}"
        exposure = float(r.get("est_royalty_exposure") or 0)
        items.append({"item_id": r["item_id"], "ai_rank": i,
                      "ai_note": f"[DEMO] Ranked {i}: {reason} (estimated royalty exposure ${exposure:,.0f})."})
    return items


RANK_SYSTEM = "You rank franchise royalty exceptions for internal audit. Return JSON only."
CONTEXT_SYSTEM = (
    "You write a short history note for franchise royalty exceptions in an internal audit. "
    "Use only the facts provided. Write one or two plain clauses, 25 words or fewer, that a reviewer "
    "understands on the first read. Return JSON only."
)


def call_grok(prompt: str, *, model: str, base_url: str, api_key: str, timeout: int = 60,
              system: str = RANK_SYSTEM) -> str:
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions", method="POST",
        data=json.dumps({"model": model, "temperature": 0, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt}]}).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").replace(api_key, "[REDACTED]")
        raise RuntimeError(f"Grok API HTTP {exc.code}: {detail[:300]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Grok API connection failed: {exc.reason}") from exc
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Unexpected Grok API response shape") from exc

# ----------------------------------------------------------------------------- context note step
def row_facts(row: dict) -> dict | None:
    """Parse the deterministic history facts stored on a lead-sheet row, or None."""
    raw = row.get("history_facts")
    if isinstance(raw, dict):
        return raw
    try:
        data = json.loads(raw) if raw else None
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def build_context_prompt(rows: list[dict]) -> str:
    items = [{"item_id": r["item_id"],
              "current_exception": {"property_id": r["property_id"], "period": r["period"],
                                    "risk_tier": r["risk_tier"], "reasons": r["reasons"]},
              "facts": history_fact_lines(row_facts(r))} for r in rows if row_facts(r)]
    return json.dumps({
        "role": "You assist an internal-audit review of franchise royalty and marketing-fee remittances "
                "for a franchisor (data is synthetic).",
        "task": "For each exception, write a history/peer context note of one or two plain clauses, "
                "25 words or fewer, that a reviewer gets on the first read. Prefer the Suggested note wording; "
                "you may tighten it but do not add facts. Lead with the type-flag count in the last 6 months. "
                "Add a second clause only when it adds a different fact, such as bottom-quartile on-time submission "
                "with a percentage, or a longer-history count that is not the same as the first clause. "
                "Do not add 'flagged in N of 12 months of available history' when that just restates the first clause. "
                "Style examples (copy each item's own franchise, counts and months from its facts, not from these examples): "
                "\"F009 has been flagged for revenue mismatch in 4 of the last 6 months.\" "
                "\"F005 has been flagged for marketing-fee mismatch in 3 of the last 6 months; on-time submission is 2 of 12 periods (17%), bottom quartile.\" "
                "\"F027 has been flagged for royalty-rate mismatch in 1 of the last 6 months, and in 4 of 12 months overall.\" "
                "Do not stack two counts in a single clause (no 'N of M ... in X of Y'). "
                "Do not use filler such as 'posted one', 'completing', or 'across the period in'. "
                "Use only the facts and exception fields provided. Do not invent or compute new numbers, dates, "
                "causes or accusations, and do not repeat the exception's own reasons.",
        "output": 'Return ONLY valid JSON: {"items": [{"item_id": "F001:2026-01", "context_note": "one sentence"}]}.',
        "exceptions": items,
    }, indent=2)


def parse_context_items(content: str) -> dict[str, str]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[4:] if text.startswith("json") else text
    data = json.loads(text.strip())
    items = data["items"] if isinstance(data, dict) else data
    out: dict[str, str] = {}
    for it in items:
        iid = str(it.get("item_id", "")).strip()
        note = " ".join(str(it.get("context_note", "")).split())
        if iid and note:
            out[iid] = note
    return out


_NUM = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "eleven": 11, "twelve": 12, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
          "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "twice": 2, "thrice": 3}


def _numbers(text: str) -> set[float]:
    """Digits and spelled-out counts (three, third, twice) found in the text.

    Comma-grouped amounts like $49,744 are treated as a single number (49744).
    """
    cleaned = re.sub(r"(?<!\d)(\d{1,3}(?:,\d{3})+(?:\.\d+)?)", lambda m: m.group(1).replace(",", ""), text)
    found = {float(m) for m in _NUM.findall(cleaned)}
    found |= {float(_WORDS[w]) for w in re.findall(r"[a-z]+", text.lower()) if w in _WORDS}
    return found


def grounded_context(note: str, row: dict, facts: dict) -> bool:
    """True if the note is one short sentence and cites no number absent from the facts or exception."""
    if not note or len(note) > 400 or "\n" in note:
        return False
    if facts.get("property_id") not in note:
        return False  # must name the franchise it is talking about
    if re.search(r"\bposted one\b|\bcompleting\b|\bacross the period\b", note, re.I):
        return False  # stacked or filler wording that is hard to read
    allowed = " ".join(history_fact_lines(facts) + [str(row.get("reasons", "")), str(row.get("period", "")),
                                                    row["item_id"]])
    return _numbers(note) <= _numbers(allowed)


def fired_ids(row: dict) -> list[str]:
    return [i for i in str(row.get("rules_fired") or "").split("|") if i]


def fired_rule_labels(row: dict) -> list[dict]:
    """Short names for the rules that fired on this row, in rules-fired order."""
    return [{"id": rid, "name": RULE_SHORT_NAMES.get(rid, rid)} for rid in fired_ids(row)]


def _normalize_phrase(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("-", " ")).strip()


def _has_phrase(note: str, phrase: str) -> bool:
    hay = _normalize_phrase(note)
    pat = r"(?<![a-z0-9])" + re.escape(_normalize_phrase(phrase)) + r"(?![a-z0-9])"
    return re.search(pat, hay) is not None


def unfired_condition_mentions(note: str, row: dict) -> list[str]:
    """Keyword phrases in the note that belong to a rule that did not fire."""
    fired = set(fired_ids(row))
    bad: list[str] = []
    for phrases, rules in CONDITION_KEYWORDS:
        if fired.intersection(rules):
            continue
        for phrase in phrases:
            if _has_phrase(note, phrase):
                bad.append(phrase)
                break
    return bad


def reason_fact_lines(row: dict) -> list[str]:
    """Facts the reason note may cite: fired-rule names and the key row fields."""
    names = ", ".join(f["name"] for f in fired_rule_labels(row)) or "none"
    return [
        f"Fired rules: {names}.",
        f"Item {row.get('item_id', '')} for {row.get('property_id', '')} in {row.get('period', '')}.",
        f"Reported revenue {row.get('reported_revenue', '')}, CRS revenue {row.get('crs_revenue', '')}, "
        f"revenue variance {row.get('revenue_variance_pct', '')}%.",
        f"Royalty paid {row.get('royalty_paid', '')}, expected royalty {row.get('expected_royalty', '')}, "
        f"royalty variance {row.get('royalty_variance_pct', '')}%.",
        f"Marketing variance {row.get('marketing_variance_pct', '')}%, days late {row.get('days_late', '')}, "
        f"history change {row.get('history_change_pct', '')}%.",
        f"Reported nights {row.get('reported_nights', '')}, CRS nights {row.get('crs_nights', '')}.",
        f"Estimated royalty exposure {row.get('est_royalty_exposure', '')}.",
        f"Risk score {row.get('risk_score', '')} ({row.get('risk_tier', '')}).",
        f"Reasons: {row.get('reasons', '')}.",
    ]


def reason_allowed_text(row: dict) -> str:
    """Text whose numbers a reason note is allowed to cite."""
    parts = list(reason_fact_lines(row))
    for item in fired_rule_labels(row):
        parts.append(item["id"])
        parts.append(item["name"])
    for key in ("item_id", "property_id", "period", "rank", "ai_rank"):
        if row.get(key) not in (None, ""):
            parts.append(str(row[key]))
    money = (
        "reported_revenue", "crs_revenue", "revenue_variance_pct", "royalty_paid", "expected_royalty",
        "royalty_variance_pct", "marketing_variance_pct", "days_late", "history_change_pct",
        "reported_nights", "crs_nights", "est_royalty_exposure", "risk_score",
    )
    for key in money:
        raw = row.get(key)
        if raw in (None, ""):
            continue
        try:
            parts.append(str(int(round(float(raw)))))
        except (TypeError, ValueError):
            pass
    return " ".join(parts)


def reason_template_note(row: dict) -> str:
    """Deterministic one-sentence reason built only from the rules that fired."""
    fired = set(fired_ids(row))
    bits: list[str] = []
    if "R04_MISSING_SUBMISSION" in fired:
        bits.append("missing submission")
    if "R01_REVENUE_MISMATCH_LARGE" in fired:
        bits.append("large revenue mismatch")
    elif "R02_REVENUE_MISMATCH_MODERATE" in fired:
        bits.append("moderate revenue mismatch")
    if "R03_ROYALTY_RATE_MISMATCH" in fired:
        bits.append("royalty-rate mismatch")
    if "R08_NIGHTS_MISMATCH" in fired:
        bits.append("room-night mismatch")
    if "R05_HISTORY_SPIKE_DROP" in fired:
        bits.append("revenue spike/drop versus history")
    if "R06_LATE_SUBMISSION" in fired:
        bits.append("late submission")
    if "R07_MARKETING_FEE_MISMATCH" in fired:
        bits.append("marketing-fee mismatch")
    if not bits:
        bits.append(f"a risk score of {row.get('risk_score', '')}")
    if len(bits) == 1:
        body = bits[0][0].upper() + bits[0][1:]
    elif len(bits) == 2:
        body = bits[0][0].upper() + bits[0][1:] + " and " + bits[1]
    else:
        body = bits[0][0].upper() + bits[0][1:] + ", " + ", ".join(bits[1:-1]) + ", and " + bits[-1]
    return body + "."


def reason_check(note: str, row: dict) -> str | None:
    """Return a short rejection reason, or None if the note is acceptable."""
    if not note or "\n" in note:
        return "empty or multi-line"
    if len(note) > REASON_MAX_LEN:
        return "too long"
    bad = unfired_condition_mentions(note, row)
    if bad:
        return "unfired condition: " + ", ".join(bad)
    extra = _numbers(note) - _numbers(reason_allowed_text(row))
    if extra:
        shown = ", ".join(str(int(n)) if n == int(n) else str(n) for n in sorted(extra))
        return "invented number: " + shown
    return None


def grounded_reason(note: str, row: dict) -> bool:
    """True if the reason note cites only fired rules and numbers present in the row facts."""
    return reason_check(note, row) is None


def build_reason_retry_prompt(rows: list[dict], rejections: list[dict]) -> str:
    """Ask the model to rewrite only the rejected reason notes, without changing ranks."""
    by_row = {r["item_id"]: r for r in rows}
    exceptions = []
    for rec in rejections:
        row = by_row[rec["id"]]
        exceptions.append(
            {
                "item_id": rec["id"],
                "previous_note": rec.get("note", ""),
                "rejection_reason": rec["reason"],
                "fired_rules": fired_rule_labels(row),
                "facts": reason_fact_lines(row),
            }
        )
    return json.dumps(
        {
            "role": "You assist an internal-audit review of franchise royalty remittances.",
            "task": (
                "Rewrite ai_note for each exception. Use only the fired rules and the facts provided. "
                "Do not mention a control condition that did not fire. Do not invent numbers. "
                "Keep each note to one sentence. Do not change ranks."
            ),
            "output": (
                'Return ONLY valid JSON: {"items": [{"item_id": "F001:2026-01", "ai_note": "one sentence"}]}.'
            ),
            "exceptions": exceptions,
        },
        indent=2,
    )


def parse_reason_items(content: str) -> dict[str, str]:
    """Parse a retry response into {item_id: ai_note}."""
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    data = json.loads(text)
    bundle = data["items"] if isinstance(data, dict) else data
    out: dict[str, str] = {}
    for item in bundle:
        iid = str(item.get("item_id", "")).strip()
        note = " ".join(str(item.get("ai_note", "")).split())
        if iid and note:
            out[iid] = note
    return out


def apply_reason_check(
    rows: list[dict],
    items: list[dict],
    *,
    mode: str,
    model: str,
    base_url: str,
    key: str | None,
) -> tuple[list[dict], dict]:
    """Grounding-check ai_note on each item. Retry failures once (live only), then [AUTO] template.

    Never raises. Does not change ai_rank. The retry is part of the same run (no extra cap claim).
    """
    log = {
        "rejected": [],
        "retried": [],
        "retry_raw": None,
        "retry_error": None,
        "accepted_on_retry": [],
        "template_fallback": [],
    }
    by_row = {r["item_id"]: r for r in rows}

    def with_rank(item: dict) -> dict:
        row = dict(by_row[item["item_id"]])
        if item.get("ai_rank") is not None:
            row["ai_rank"] = item["ai_rank"]
        return row

    pending: dict[str, dict] = {}
    for item in items:
        why = reason_check((item.get("ai_note") or "").strip(), with_rank(item))
        if why:
            rec = {
                "id": item["item_id"],
                "reason": why,
                "note": (item.get("ai_note") or "").strip(),
            }
            log["rejected"].append(rec)
            pending[item["item_id"]] = rec

    if pending and mode != "mock" and key:
        log["retried"] = list(pending)
        parsed: dict[str, str] = {}
        try:
            prompt = build_reason_retry_prompt(rows, list(pending.values()))
            raw = call_grok(
                prompt, model=model, base_url=base_url, api_key=key, system=REASON_RETRY_SYSTEM
            )
            log["retry_raw"] = raw
            parsed = parse_reason_items(raw)
        except Exception as exc:  # non-blocking
            msg = str(exc).replace(key, "[REDACTED]") if key else str(exc)
            log["retry_error"] = msg
        for iid in list(pending):
            new_note = parsed.get(iid, "")
            item = next(i for i in items if i["item_id"] == iid)
            if new_note and reason_check(new_note, with_rank({**item, "ai_note": new_note})) is None:
                item["ai_note"] = new_note
                log["accepted_on_retry"].append(iid)
                pending.pop(iid)

    for item in items:
        if item["item_id"] in pending:
            item["ai_note"] = f"{AUTO_PREFIX} {reason_template_note(with_rank(item))}"
            log["template_fallback"].append(item["item_id"])
    return items, log



def template_note(row: dict) -> str:
    facts = row_facts(row)
    return history_template_note(facts) if facts else ""


def context_step(rows: list[dict], *, mode: str, model: str, base_url: str, key: str | None) -> dict:
    """Build context notes for the flagged rows. Never raises.

    Returns {"notes": {id: text} or None, "mode": 'demo'|'live'|'failed'|'none', "prompt", "raw_response",
    "error", "rejected": [ids], "fallback": [ids]}. A None `notes` means the live call failed outright.
    """
    out = {"notes": {}, "mode": "none", "prompt": None, "raw_response": None, "error": None,
           "rejected": [], "fallback": []}
    with_facts = [r for r in rows if row_facts(r)]
    if not with_facts:
        return out
    if mode == "mock":
        out["notes"] = {r["item_id"]: f"{DEMO_PREFIX} {template_note(r)}" for r in with_facts}
        out["mode"] = "demo"
        return out
    out["prompt"] = build_context_prompt(with_facts)
    try:
        raw = call_grok(out["prompt"], model=model, base_url=base_url, api_key=key or "", system=CONTEXT_SYSTEM)
        out["raw_response"] = raw
        parsed = parse_context_items(raw)
    except Exception as exc:  # non-blocking by design
        msg = str(exc).replace(key, "[REDACTED]") if key else str(exc)
        out.update(notes=None, mode="failed", error=msg)
        return out
    notes: dict[str, str] = {}
    for r in with_facts:
        note = parsed.get(r["item_id"], "")
        if note and grounded_context(note, r, row_facts(r)):
            notes[r["item_id"]] = note
        else:
            out["rejected" if note else "fallback"].append(r["item_id"])
            notes[r["item_id"]] = f"{AUTO_PREFIX} {template_note(r)}"
    out["notes"], out["mode"] = notes, "live"
    return out


def parse_items(content: str) -> list[dict]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[4:] if text.startswith("json") else text
    data = json.loads(text.strip())
    items = data["items"] if isinstance(data, dict) else data
    out = []
    for it in items:
        iid = str(it.get("item_id", "")).strip()
        if not iid:
            continue
        try:
            rank = int(it.get("ai_rank"))
        except (TypeError, ValueError):
            rank = None
        out.append({"item_id": iid, "ai_rank": rank, "ai_note": str(it.get("ai_note", "")).strip()})
    return out


def missing_ids(rows: list[dict], items: list[dict]) -> list[str]:
    """Item ids on the lead sheet that have no usable rank in the model's answer."""
    ranked = {i["item_id"] for i in items if i.get("ai_rank") is not None}
    return [r["item_id"] for r in rows if r["item_id"] not in ranked]


def repair_items(rows: list[dict], items: list[dict]) -> list[dict]:
    """Drop ids that are not on the lead sheet or are repeated; give any item still missing the
    next unused rank (in current rules order) and a blank note, so every row sorts consistently."""
    known = {r["item_id"] for r in rows}
    seen: set[str] = set()
    kept = []
    for item in items:
        iid = item["item_id"]
        if iid in known and iid not in seen and item.get("ai_rank") is not None:
            seen.add(iid)
            kept.append(item)
    taken = {i["ai_rank"] for i in kept}
    spare = iter(n for n in range(1, len(rows) + 1) if n not in taken)
    for r in rows:
        if r["item_id"] not in seen:
            kept.append({"item_id": r["item_id"], "ai_rank": next(spare), "ai_note": ""})
    return kept


def apply_items(rows: list[dict], items: list[dict]) -> list[dict]:
    by_id = {i["item_id"]: i for i in items}
    out = []
    for r in rows:
        n = dict(r)
        it = by_id.get(r["item_id"])
        if it:
            n["ai_rank"] = it["ai_rank"] if it["ai_rank"] is not None else ""
            n["ai_note"] = it["ai_note"]
        out.append(n)

    def key(r):
        try:
            return (int(r["ai_rank"]), 0)
        except (TypeError, ValueError):
            return (10_000 + int(float(r.get("rank") or 0)), 1)

    out.sort(key=key)
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


def write_log(log_dir: Path, payload: dict) -> Path:
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"llm_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def run(*, lead_path: Path | None = None, mode: str = "auto", model: str | None = None,
        base_url: str | None = None, api_key: str | None = None, log_dir: Path | None = None) -> dict:
    """mode: 'auto' (real if a key exists, else skip) | 'real' | 'mock' | 'off'."""
    lead_path = Path(lead_path or ROOT / "lead_sheet.csv")
    log_dir = Path(log_dir or lead_path.parent / "logs")
    model = model or os.environ.get(MODEL_ENV) or DEFAULT_MODEL
    base_url = base_url or os.environ.get(BASE_URL_ENV) or DEFAULT_BASE_URL
    key = api_key if api_key is not None else os.environ.get(KEY_ENV)
    result = {"mode": mode, "model": model, "applied": 0, "context_mode": "none", "context_applied": 0,
              "skipped_reason": None, "log_path": None}
    if mode == "off":
        result["skipped_reason"] = "LLM step skipped (--no-llm)."
        return result
    with lead_path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    prompt = build_prompt(rows)
    raw, used, items, rank_error = None, mode, None, None
    if mode == "mock":
        items = mock_notes(rows)
        raw = json.dumps({"items": items}, indent=2)
    else:
        if not key:
            if mode == "auto":
                result.update(mode="skipped", skipped_reason=f"No {KEY_ENV} set; LLM step skipped, LLM columns left blank.")
                return result
            raise RuntimeError(f"{KEY_ENV} is not set; use --mock-llm or --no-llm.")
        try:
            raw = call_grok(prompt, model=model, base_url=base_url, api_key=key)
            items, used = parse_items(raw), "real"
            if missing_ids(rows, items):  # the model mis-keyed or skipped an item: one retry
                try:
                    retry_raw = call_grok(prompt, model=model, base_url=base_url, api_key=key)
                    retry = parse_items(retry_raw)
                    if len(missing_ids(rows, retry)) < len(missing_ids(rows, items)):
                        raw, items = retry_raw, retry
                except Exception:
                    pass
            items = repair_items(rows, items)
        except Exception as exc:
            rank_error = str(exc).replace(key, "[REDACTED]")
    reason_log = {
        "rejected": [], "retried": [], "retry_raw": None, "retry_error": None,
        "accepted_on_retry": [], "template_fallback": [],
    }
    if items is not None:
        items, reason_log = apply_reason_check(
            rows, items, mode=("mock" if mode == "mock" else "real"),
            model=model, base_url=base_url, key=key,
        )
    # Second, independent AI use: history/peer context notes. Never raises.
    ctx = context_step(rows, mode="mock" if mode == "mock" else "real", model=model, base_url=base_url, key=key)
    run_at = datetime.now().isoformat(timespec="seconds")
    context_log = {"mode": ctx["mode"], "prompt": ctx["prompt"], "raw_response": ctx["raw_response"],
                   "error": ctx["error"], "item_count": len(ctx["notes"] or {}),
                   "rejected_ungrounded": ctx["rejected"], "template_fallback": ctx["fallback"]}
    if items is None and ctx["notes"] is None:
        # Both live calls failed: leave the lead sheet exactly as it was.
        result.update(mode="skipped", skipped_reason=f"Grok API failed ({rank_error}); LLM columns left blank.")
        result["log_path"] = write_log(log_dir, {"run_at": run_at, "mode": "real_failed", "model": model,
                                                  "prompt": prompt, "raw_response": None, "error": rank_error,
                                                  "context": context_log})
        return result
    updated = apply_items(rows, items) if items is not None else [dict(r) for r in rows]
    notes = ctx["notes"]
    if notes is None and items is not None:
        # Live context call failed but ranking worked: fill only blank notes from the facts.
        notes = {r["item_id"]: f"{AUTO_PREFIX} {template_note(r)}" for r in updated
                 if row_facts(r) and not str(r.get("context_note") or "").strip()}
        context_log["template_fallback"] = sorted(notes)
    for r in updated:
        if (notes or {}).get(r["item_id"]):
            r["context_note"] = notes[r["item_id"]]
    from run_agent import write_lead_csv
    write_lead_csv(updated, lead_path)
    result["log_path"] = write_log(log_dir, {"run_at": run_at, "mode": used if items is not None else "real_failed",
                                              "model": model if used == "real" else "mock",
                                              "base_url": base_url if used == "real" else None,
                                              "prompt": prompt, "raw_response": raw, "error": rank_error,
                                              "item_count": len(items or []), "reason_check": reason_log,
                                              "context": context_log})
    result.update(mode=used if items is not None else "skipped", applied=len(items or []),
                  context_mode=ctx["mode"], context_applied=len(notes or {}))
    if items is None:
        result["skipped_reason"] = f"Grok API ranking failed ({rank_error}); ranks and notes left as saved."
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lead-sheet", type=Path, default=ROOT / "lead_sheet.csv")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--mock-llm", action="store_true")
    ap.add_argument("--model", default=None)
    args = ap.parse_args(argv)
    if args.no_llm and args.mock_llm:
        ap.error("use only one of --no-llm / --mock-llm")
    mode = "off" if args.no_llm else "mock" if args.mock_llm else "auto"
    try:
        res = run(lead_path=args.lead_sheet, mode=mode, model=args.model)
    except Exception as exc:
        print(f"LLM step failed: {exc}\nLead sheet was not modified.")
        return 1
    if res["skipped_reason"]:
        print(res["skipped_reason"])
        return 0
    from run_agent import refresh_outputs
    refresh_outputs(args.lead_sheet.parent)
    print(f"LLM step mode={res['mode']} items={res['applied']} model={res['model']}")
    print(f"Context notes: mode={res['context_mode']} items={res['context_applied']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
