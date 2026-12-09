#!/usr/bin/env python3
"""Optional LLM ranking/summary step for already-flagged rate-override exceptions.

Calls the xAI Grok API (OpenAI-compatible) only against the lead-sheet subset.
If no API key is available, the request fails, or --no-llm is set, the lead
sheet is left unchanged aside from any existing LLM columns.

The ranking step's `ai_note` (the Reason line) is grounding-checked: a note that
mentions a control condition whose rule did not fire, or that cites a number not in
the row facts, is rejected. One retry is attempted for rejected notes; a still-bad
note falls back to an [AUTO] sentence built from the fired rules. The retry is part
of the same run and does not take another live-AI cap slot.

A second, lighter call writes a one-sentence `context_note` for each flagged item.
The facts behind it (how often the user and property were flagged, repeats, the
property's rank in the portfolio) are computed in Python by flag_exceptions.py and
stored in the lead sheet's `history_facts` column; the model only words them. A note
that cites a number not in those facts is rejected, and a failed call falls back to a
template sentence built from the same facts. This step never blocks the ranking step.

A Microsoft shop would typically run this same step via Azure OpenAI or
Copilot Studio inside their tenant rather than a public xAI endpoint.

Never prints or logs the API key.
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
KEY_ENV = "XAI_API_KEY"
MODEL_ENV = "XAI_MODEL"
BASE_URL_ENV = "XAI_BASE_URL"

# Imported lazily to avoid a circular import at module load in some contexts
from flag_exceptions import (  # noqa: E402
    LEAD_FIELDS,
    history_fact_lines,
    history_template_note,
    load_overrides,
    load_rules,
    parse_ts,
    write_excel,
    write_lead_csv,
)

DEMO_PREFIX = "[DEMO]"  # canned sample notes (demo mode)
AUTO_PREFIX = "[AUTO]"  # template fallback: reason notes from fired rules, context notes from history facts
REASON_MAX_LEN = 400
REASON_RETRY_SYSTEM = (
    "You rewrite one-sentence reason notes for hotel rate-override exceptions in an internal audit. "
    "Use only the fired rules and the facts provided. Return JSON only."
)
RULE_SHORT_NAMES = {
    "R01_AFTER_HOURS": "after-hours override",
    "R02_LARGE_VARIANCE": "large rate variance",
    "R03_MODERATE_VARIANCE": "moderate rate variance",
    "R04_MISSING_APPROVAL": "missing approval",
    "R05_ELEVATED_USER_VOLUME": "elevated user volume",
}
# A keyword may appear in the reason note only if one of its authorizing rules fired.
CONDITION_KEYWORDS = [
    (("after-hours", "after hours", "afterhours"), ("R01_AFTER_HOURS",)),
    (("missing approval",), ("R04_MISSING_APPROVAL",)),
    (("large variance", "large-variance"), ("R02_LARGE_VARIANCE",)),
    (("moderate variance", "moderate-variance"), ("R03_MODERATE_VARIANCE",)),
    (("elevated user volume", "elevated volume", "peak user"), ("R05_ELEVATED_USER_VOLUME",)),
]


def _redact(text: str, key: str | None) -> str:
    if key and key in text:
        return text.replace(key, "[REDACTED]")
    return text


def build_prompt(rows: list[dict]) -> str:
    compact = []
    for row in rows:
        compact.append(
            {
                "override_id": row["override_id"],
                "property_id": row["property_id"],
                "user_id": row["user_id"],
                "timestamp": row["timestamp"],
                "shift": row["shift"],
                "original_rate": row["original_rate"],
                "override_rate": row["override_rate"],
                "variance_amount": row["variance_amount"],
                "variance_pct": row["variance_pct"],
                "approval_recorded": row["approval_recorded"],
                "user_overrides_last_7_days": row["user_overrides_last_7_days"],
                "rules_fired": row["rules_fired"],
                "fired_rules": fired_rule_labels(row),
                "risk_score": row["risk_score"],
                "risk_tier": row["risk_tier"],
            }
        )
    instructions = {
        "role": "You are assisting an internal-audit review of hotel front-desk rate overrides.",
        "task": (
            "Rank the exceptions by the combined strength of the control signals that actually fired "
            "(see each item's fired_rules). Do not invent facts. Use only the fields provided. "
            "ai_note must cite only fired rules and the numeric fields given; do not mention a "
            "control condition that did not fire (for example, do not say after-hours or missing "
            "approval unless that rule is in fired_rules)."
        ),
        "output": (
            "Return ONLY valid JSON with this shape: "
            '{"items": [{"override_id": "OV0000", "ai_rank": 1, "ai_note": "one sentence"}]}. '
            "ai_rank is 1 for the highest-priority item. ai_note must be a single sentence "
            "summarizing why the item warrants review. Return exactly one item per exception, with each "
            "override_id copied exactly as given and every rank from 1 to N used once."
        ),
        "exceptions": compact,
    }
    return json.dumps(instructions, indent=2)


def mock_notes(rows: list[dict]) -> list[dict]:
    """Deterministic fake notes, clearly labelled, so the demo runs without a key."""
    # Stable ranking: existing risk_score desc, then override_id
    ordered = sorted(rows, key=lambda r: (-int(r["risk_score"]), r["override_id"]))
    items = []
    for i, row in enumerate(ordered, start=1):
        bits = []
        fired = str(row.get("rules_fired") or "")
        if "R02_LARGE_VARIANCE" in fired:
            bits.append(f"a {row['variance_pct']}% rate concession")
        elif "R03_MODERATE_VARIANCE" in fired:
            bits.append(f"a moderate {row['variance_pct']}% concession")
        if "R04_MISSING_APPROVAL" in fired:
            bits.append("no recorded approval")
        if "R01_AFTER_HOURS" in fired:
            bits.append(f"an {row['shift'].lower()} posting")
        if "R05_ELEVATED_USER_VOLUME" in fired:
            bits.append(f"{row['user_overrides_last_7_days']} overrides by {row['user_id']} in 7 days")
        if not bits:
            bits.append(f"a risk score of {row['risk_score']}")
        if len(bits) == 1:
            reason = bits[0]
        elif len(bits) == 2:
            reason = f"{bits[0]} and {bits[1]}"
        else:
            reason = ", ".join(bits[:-1]) + f", and {bits[-1]}"
        note = (
            f"[DEMO] Ranked {i} because this exception combines {reason}."
        )
        items.append(
            {"override_id": row["override_id"], "ai_rank": i, "ai_note": note}
        )
    return items


RANK_SYSTEM = "You rank hotel rate-override exceptions for internal audit. Return JSON only."
CONTEXT_SYSTEM = (
    "You write a short history note for hotel rate-override exceptions in an internal audit. "
    "Use only the facts provided. Write one or two plain clauses, 25 words or fewer, that a reviewer "
    "understands on the first read. Return JSON only."
)


def call_grok(
    prompt: str,
    *,
    model: str,
    base_url: str,
    api_key: str,
    timeout: int = 60,
    system: str = RANK_SYSTEM,
) -> str:
    url = base_url.rstrip("/") + "/chat/completions"  # official Chat Completions path (still supported)
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": system,
            },
            {"role": "user", "content": prompt},
        ],
    }
    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Grok API HTTP {exc.code}: {_redact(detail, api_key)[:500]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Grok API connection failed: {exc.reason}") from exc

    data = json.loads(raw)
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Unexpected Grok API response shape: {list(data)[:8]}") from exc

# ---------------------------------------------------------------------------
# Context note step (second, optional AI call; flagged rows only)
# ---------------------------------------------------------------------------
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
    items = []
    for row in rows:
        facts = row_facts(row)
        if not facts:
            continue
        items.append(
            {
                "override_id": row["override_id"],
                "current_exception": {
                    "property_id": row["property_id"],
                    "user_id": row["user_id"],
                    "timestamp": row["timestamp"],
                    "risk_tier": row["risk_tier"],
                    "reasons": row["reasons"],
                },
                "facts": history_fact_lines(facts),
            }
        )
    instructions = {
        "role": "You are assisting an internal-audit review of hotel front-desk rate overrides.",
        "task": (
            "For each exception, write a history/peer context note of one or two plain clauses, "
            "25 words or fewer, that a reviewer gets on the first read. Prefer the Suggested note wording; "
            "you may tighten it but do not add facts. Lead with the ordinal and the window start "
            "(for example 'U114's 6th large-variance override since June 2026'). Do not write 'Nth of N'. "
            "If a This month fact is present (two or more of this type in the same month), add "
            "'and the 3rd in November' and do not add a months-with-occurrence clause. "
            "Otherwise, for a repeat, add a short second clause such as 'U114 has had one in 4 of the last 6 months.' "
            "For a one-off, use a single short clause and name the property only if it is notable (top quartile). "
            "Style examples (copy each item's own user, counts, months and property from its facts, not from these examples): "
            "\"This is U114's 6th large-variance override since June 2026 and the 3rd in November.\" "
            "\"This is U114's 2nd large-variance override since June 2026; U114 has had one in 4 of the last 6 months.\" "
            "\"This is U112's first moderate-variance override since June 2026, at P006 (rank 2 of 8 by flag rate).\" "
            "Do not stack two counts in a single clause (no 'N of M ... in X of Y'). "
            "Do not use filler such as 'posted one', 'completing', or 'across the period in'. "
            "Name the user. Never use the words 'sole', 'only' or 'lone' (they can be misread as a claim about the whole period). "
            "Use only the facts and exception fields provided. Do not invent or compute new numbers, "
            "dates, causes or accusations, and do not repeat the exception's own reasons."
        ),
        "output": (
            'Return ONLY valid JSON: {"items": [{"override_id": "OV0000", "context_note": "one sentence"}]}.'
        ),
        "exceptions": items,
    }
    return json.dumps(instructions, indent=2)


def parse_context_items(content: str) -> dict[str, str]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    data = json.loads(text)
    items = data["items"] if isinstance(data, dict) else data
    out: dict[str, str] = {}
    for item in items:
        oid = str(item.get("override_id", "")).strip()
        note = " ".join(str(item.get("context_note", "")).split())
        if oid and note:
            out[oid] = note
    return out


_NUM = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")


_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "twice": 2, "thrice": 3,
}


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
    if facts.get("user_id") not in note and facts.get("property_id") not in note:
        return False  # must name the user or property it is talking about
    if re.search(r"\b(sole|only|lone)\b", note, re.I):
        return False  # reads as a claim about the whole period rather than this user
    if re.search(r"\bposted one\b|\bcompleting\b|\bacross the period\b", note, re.I):
        return False  # stacked or filler wording that is hard to read
    allowed = " ".join(
        history_fact_lines(facts) + [str(row.get("reasons", "")), str(row.get("timestamp", "")), row["override_id"]]
    )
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
        f"Override {row.get('override_id', '')} by {row.get('user_id', '')} at {row.get('property_id', '')}, "
        f"{row.get('timestamp', '')}, {row.get('shift', '')} shift.",
        f"Original rate {row.get('original_rate', '')}, override rate {row.get('override_rate', '')}, "
        f"variance {row.get('variance_amount', '')} ({row.get('variance_pct', '')}%).",
        f"Approval recorded: {row.get('approval_recorded', '')}.",
        f"User overrides in the last 7 days: {row.get('user_overrides_last_7_days', '')}.",
        f"Risk score {row.get('risk_score', '')} ({row.get('risk_tier', '')}).",
        f"Reasons: {row.get('reasons', '')}.",
    ]


def reason_allowed_text(row: dict) -> str:
    """Text whose numbers a reason note is allowed to cite."""
    parts = list(reason_fact_lines(row))
    for item in fired_rule_labels(row):
        parts.append(item["id"])
        parts.append(item["name"])
    for key in ("override_id", "user_id", "property_id", "timestamp", "rank", "ai_rank"):
        if row.get(key) not in (None, ""):
            parts.append(str(row[key]))
    for key in ("original_rate", "override_rate", "variance_amount", "variance_pct",
                "user_overrides_last_7_days", "risk_score"):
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
    vp = row.get("variance_pct", "")
    vol = row.get("user_overrides_last_7_days", "")
    if "R02_LARGE_VARIANCE" in fired:
        bits.append(f"large variance of {vp}%")
    elif "R03_MODERATE_VARIANCE" in fired:
        bits.append(f"moderate variance of {vp}%")
    if "R04_MISSING_APPROVAL" in fired:
        bits.append("missing approval")
    if "R01_AFTER_HOURS" in fired:
        bits.append("after-hours posting")
    if "R05_ELEVATED_USER_VOLUME" in fired:
        bits.append(f"elevated user volume of {vol}")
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
    by_row = {r["override_id"]: r for r in rows}
    exceptions = []
    for rec in rejections:
        row = by_row[rec["id"]]
        exceptions.append(
            {
                "override_id": rec["id"],
                "previous_note": rec.get("note", ""),
                "rejection_reason": rec["reason"],
                "fired_rules": fired_rule_labels(row),
                "facts": reason_fact_lines(row),
            }
        )
    return json.dumps(
        {
            "role": "You are assisting an internal-audit review of hotel front-desk rate overrides.",
            "task": (
                "Rewrite ai_note for each exception. Use only the fired rules and the facts provided. "
                "Do not mention a control condition that did not fire. Do not invent numbers. "
                "Keep each note to one sentence. Do not change ranks."
            ),
            "output": (
                'Return ONLY valid JSON: {"items": [{"override_id": "OV0000", "ai_note": "one sentence"}]}.'
            ),
            "exceptions": exceptions,
        },
        indent=2,
    )


def parse_reason_items(content: str) -> dict[str, str]:
    """Parse a retry response into {override_id: ai_note}."""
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
        oid = str(item.get("override_id", "")).strip()
        note = " ".join(str(item.get("ai_note", "")).split())
        if oid and note:
            out[oid] = note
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
    by_row = {r["override_id"]: r for r in rows}

    def with_rank(item: dict) -> dict:
        row = dict(by_row[item["override_id"]])
        if item.get("ai_rank") is not None:
            row["ai_rank"] = item["ai_rank"]
        return row

    pending: dict[str, dict] = {}
    for item in items:
        why = reason_check((item.get("ai_note") or "").strip(), with_rank(item))
        if why:
            rec = {
                "id": item["override_id"],
                "reason": why,
                "note": (item.get("ai_note") or "").strip(),
            }
            log["rejected"].append(rec)
            pending[item["override_id"]] = rec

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
            log["retry_error"] = _redact(str(exc), key)
        for oid in list(pending):
            new_note = parsed.get(oid, "")
            item = next(i for i in items if i["override_id"] == oid)
            if new_note and reason_check(new_note, with_rank({**item, "ai_note": new_note})) is None:
                item["ai_note"] = new_note
                log["accepted_on_retry"].append(oid)
                pending.pop(oid)

    for item in items:
        if item["override_id"] in pending:
            item["ai_note"] = f"{AUTO_PREFIX} {reason_template_note(with_rank(item))}"
            log["template_fallback"].append(item["override_id"])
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
        out["notes"] = {r["override_id"]: f"{DEMO_PREFIX} {template_note(r)}" for r in with_facts}
        out["mode"] = "demo"
        return out
    out["prompt"] = build_context_prompt(with_facts)
    try:
        raw = call_grok(out["prompt"], model=model, base_url=base_url, api_key=key or "", system=CONTEXT_SYSTEM)
        out["raw_response"] = raw
        parsed = parse_context_items(raw)
    except Exception as exc:  # non-blocking by design
        out.update(notes=None, mode="failed", error=_redact(str(exc), key))
        return out
    notes: dict[str, str] = {}
    for row in with_facts:
        oid = row["override_id"]
        note = parsed.get(oid, "")
        if note and grounded_context(note, row, row_facts(row)):
            notes[oid] = note
        else:
            out["rejected" if note else "fallback"].append(oid)
            notes[oid] = f"{AUTO_PREFIX} {template_note(row)}"
    out["notes"], out["mode"] = notes, "live"
    return out


def parse_items(content: str) -> list[dict]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    data = json.loads(text)
    if isinstance(data, dict) and "items" in data:
        items = data["items"]
    elif isinstance(data, list):
        items = data
    else:
        raise ValueError("JSON did not contain an 'items' list")
    cleaned = []
    for item in items:
        oid = str(item.get("override_id", "")).strip()
        if not oid:
            continue
        try:
            rank = int(item.get("ai_rank"))
        except (TypeError, ValueError):
            rank = None
        note = str(item.get("ai_note", "")).strip()
        cleaned.append({"override_id": oid, "ai_rank": rank, "ai_note": note})
    return cleaned


def missing_ids(rows: list[dict], items: list[dict]) -> list[str]:
    """Override ids on the lead sheet that have no usable rank in the model's answer."""
    ranked = {i["override_id"] for i in items if i.get("ai_rank") is not None}
    return [r["override_id"] for r in rows if r["override_id"] not in ranked]


def repair_items(rows: list[dict], items: list[dict]) -> list[dict]:
    """Drop ids that are not on the lead sheet or are repeated; give any item still missing the
    next unused rank (in current rules order) and a blank note, so every row sorts consistently."""
    known = {r["override_id"] for r in rows}
    seen: set[str] = set()
    kept = []
    for item in items:
        oid = item["override_id"]
        if oid in known and oid not in seen and item.get("ai_rank") is not None:
            seen.add(oid)
            kept.append(item)
    taken = {i["ai_rank"] for i in kept}
    spare = iter(n for n in range(1, len(rows) + 1) if n not in taken)
    for r in rows:
        if r["override_id"] not in seen:
            kept.append({"override_id": r["override_id"], "ai_rank": next(spare), "ai_note": ""})
    return kept


def apply_items(rows: list[dict], items: list[dict]) -> list[dict]:
    by_id = {item["override_id"]: item for item in items}
    updated = []
    for row in rows:
        item = by_id.get(row["override_id"])
        new_row = dict(row)
        if item:
            new_row["ai_rank"] = item["ai_rank"] if item["ai_rank"] is not None else ""
            new_row["ai_note"] = item["ai_note"]
        updated.append(new_row)
    # Re-sort display order by llm_rank when present, else keep current rank
    def sort_key(r):
        try:
            lr = int(r.get("ai_rank"))
        except (TypeError, ValueError):
            lr = 10_000 + int(r.get("rank") or 0)
        return (lr, int(r.get("rank") or 0))

    updated.sort(key=sort_key)
    for i, row in enumerate(updated, start=1):
        row["rank"] = i
    return updated


def write_llm_log(log_dir: Path, payload: dict) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = log_dir / f"llm_run_{stamp}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def refresh_excel(rows: list[dict], root: Path) -> Path | None:
    source = root / "rate_overrides.csv"
    rules_path = root / "rules.json"
    excel_path = root / "lead_sheet.xlsx"
    if not source.exists() or not rules_path.exists():
        return None
    population = load_overrides(source)
    config = load_rules(rules_path)
    rule_counts: dict[str, int] = {}
    for row in rows:
        for rid in str(row.get("rules_fired") or "").split("|"):
            if rid:
                rule_counts[rid] = rule_counts.get(rid, 0) + 1
    return write_excel(rows, population, config, excel_path, rule_counts)


def run(
    *,
    lead_path: Path | None = None,
    mode: str = "auto",
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    log_dir: Path | None = None,
    root: Path | None = None,
) -> dict:
    """Run the LLM (or mock) step.

    mode: 'auto' | 'real' | 'mock' | 'off'
      auto — use the real API when a key is provided, otherwise skip (leave columns blank)
    """
    root = root or ROOT
    lead_path = lead_path or (root / "lead_sheet.csv")
    log_dir = log_dir or (root / "logs")
    model = model or os.environ.get(MODEL_ENV) or DEFAULT_MODEL
    base_url = base_url or os.environ.get(BASE_URL_ENV) or DEFAULT_BASE_URL
    key = api_key if api_key is not None else os.environ.get(KEY_ENV)

    if not lead_path.exists():
        raise FileNotFoundError(f"Lead sheet not found: {lead_path}")

    with lead_path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))

    result = {
        "mode": mode,
        "model": model,
        "applied": 0,
        "context_mode": "none",
        "context_applied": 0,
        "skipped_reason": None,
        "log_path": None,
        "lead_path": lead_path,
        "excel_path": None,
        "rows": rows,
    }

    if mode == "off":
        result["skipped_reason"] = "--no-llm: LLM step skipped; lead sheet left unchanged."
        return result

    prompt = build_prompt(rows)
    raw_response = None
    items = None
    rank_error = None
    used_mode = mode
    ctx_mode = "mock" if mode == "mock" else "real"

    if mode == "mock":
        items = mock_notes(rows)
        used_mode = "mock"
        raw_response = json.dumps({"items": items}, indent=2)
    elif mode in {"real", "auto"}:
        if not key:
            if mode == "auto":
                result["skipped_reason"] = (
                    f"No {KEY_ENV} set; LLM step skipped and lead-sheet LLM columns left blank."
                )
                result["mode"] = "skipped"
                return result
            raise RuntimeError(
                f"{KEY_ENV} is not set. Use --mock-llm for a deterministic demo, or --no-llm to skip."
            )
        try:
            raw_response = call_grok(prompt, model=model, base_url=base_url, api_key=key)
            items = parse_items(raw_response)
            used_mode = "real"
            if missing_ids(rows, items):  # the model mis-keyed or skipped an item: one retry
                try:
                    retry_raw = call_grok(prompt, model=model, base_url=base_url, api_key=key)
                    retry = parse_items(retry_raw)
                    if len(missing_ids(rows, retry)) < len(missing_ids(rows, items)):
                        raw_response, items = retry_raw, retry
                except Exception:
                    pass
            items = repair_items(rows, items)
        except Exception as exc:
            if mode != "auto":
                raise
            rank_error = _redact(str(exc), key)

    reason_log = {
        "rejected": [], "retried": [], "retry_raw": None, "retry_error": None,
        "accepted_on_retry": [], "template_fallback": [],
    }
    if items is not None:
        items, reason_log = apply_reason_check(
            rows, items, mode=ctx_mode, model=model, base_url=base_url, key=key
        )

    # Second, independent AI use: history/peer context notes. Never raises.
    ctx = context_step(rows, mode=ctx_mode, model=model, base_url=base_url, key=key)

    run_at = datetime.now().isoformat(timespec="seconds")
    context_log = {
        "mode": ctx["mode"],
        "prompt": ctx["prompt"],
        "raw_response": ctx["raw_response"],
        "error": ctx["error"],
        "item_count": len(ctx["notes"] or {}),
        "rejected_ungrounded": ctx["rejected"],
        "template_fallback": ctx["fallback"],
    }

    if items is None and ctx["notes"] is None:
        # Both live calls failed: leave the lead sheet exactly as it was.
        result["skipped_reason"] = f"Grok API failed ({rank_error}); lead-sheet LLM columns left blank."
        result["mode"] = "skipped"
        result["log_path"] = write_llm_log(
            log_dir,
            {
                "run_at": run_at,
                "mode": "real_failed",
                "model": model,
                "base_url": base_url,
                "prompt": prompt,
                "raw_response": None,
                "error": rank_error,
                "item_count": 0,
                "context": context_log,
            },
        )
        return result

    updated = apply_items(rows, items) if items is not None else [dict(r) for r in rows]
    context_notes = ctx["notes"]
    if context_notes is None and items is not None:
        # Live context call failed but ranking worked: fill only blank notes from the facts.
        context_notes = {
            r["override_id"]: f"{AUTO_PREFIX} {template_note(r)}"
            for r in updated
            if row_facts(r) and not str(r.get("context_note") or "").strip()
        }
        context_log["template_fallback"] = sorted(context_notes)
    for row in updated:
        note = (context_notes or {}).get(row["override_id"])
        if note:
            row["context_note"] = note
    write_lead_csv(updated, lead_path)
    excel_path = refresh_excel(updated, root)

    log_payload = {
        "run_at": run_at,
        "mode": used_mode if items is not None else "real_failed",
        "model": model if used_mode == "real" else ("mock" if used_mode == "mock" else model),
        "base_url": base_url if used_mode == "real" else None,
        "prompt": prompt,
        "raw_response": raw_response,
        "error": rank_error,
        "item_count": len(items or []),
        "reason_check": reason_log,
        "context": context_log,
    }
    log_path = write_llm_log(log_dir, log_payload)

    result.update(
        {
            "mode": used_mode if items is not None else "skipped",
            "applied": len(items or []),
            "context_mode": ctx["mode"],
            "context_applied": len(context_notes or {}),
            "log_path": log_path,
            "excel_path": excel_path,
            "rows": updated,
        }
    )
    if items is None:
        result["skipped_reason"] = f"Grok API ranking failed ({rank_error}); ranks and notes left as saved."
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lead-sheet", type=Path, default=ROOT / "lead_sheet.csv")
    parser.add_argument("--log-dir", type=Path, default=ROOT / "logs")
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Skip the LLM step entirely; leave ai_rank / ai_note blank.",
    )
    parser.add_argument(
        "--mock-llm",
        action="store_true",
        help="Write deterministic [DEMO] notes without calling the API.",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"Model name (default: ${MODEL_ENV} or {DEFAULT_MODEL})",
    )
    args = parser.parse_args(argv)

    if args.no_llm and args.mock_llm:
        parser.error("Use only one of --no-llm or --mock-llm")

    if args.no_llm:
        mode = "off"
    elif args.mock_llm:
        mode = "mock"
    else:
        mode = "auto"

    try:
        result = run(
            lead_path=args.lead_sheet,
            mode=mode,
            model=args.model,
            log_dir=args.log_dir,
        )
    except Exception as exc:
        print(f"LLM step failed: {exc}")
        print("Lead sheet was not modified. Re-run with --mock-llm or --no-llm to continue the demo.")
        return 1

    if result["skipped_reason"]:
        print(result["skipped_reason"])
        return 0

    print(f"LLM step mode={result['mode']}  items={result['applied']}  model={result['model']}")
    print(f"  Context notes: mode={result['context_mode']}  items={result['context_applied']}")
    print(f"  Lead sheet: {result['lead_path']}")
    if result["excel_path"]:
        print(f"  Excel:      {result['excel_path']}")
    if result["log_path"]:
        print(f"  LLM log:    {result['log_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
