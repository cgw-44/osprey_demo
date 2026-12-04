#!/usr/bin/env python3
"""Optional LLM ranking/summary step for already-flagged rate-override exceptions.

Calls the xAI Grok API (OpenAI-compatible) only against the lead-sheet subset.
If no API key is available, the request fails, or --no-llm is set, the lead
sheet is left unchanged aside from any existing LLM columns.

A Microsoft shop would typically run this same step via Azure OpenAI or
Copilot Studio inside their tenant rather than a public xAI endpoint.

Never prints or logs the API key.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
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
from flag_exceptions import LEAD_FIELDS, write_excel, write_lead_csv, load_overrides, load_rules, parse_ts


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
                "risk_score": row["risk_score"],
                "risk_tier": row["risk_tier"],
            }
        )
    instructions = {
        "role": "You are assisting an internal-audit review of hotel front-desk rate overrides.",
        "task": (
            "Rank the exceptions by the combined strength of the control signals "
            "(after-hours posting, size of the rate concession, missing approval, "
            "and elevated user volume). Do not invent facts. Use only the fields provided."
        ),
        "output": (
            "Return ONLY valid JSON with this shape: "
            '{"items": [{"override_id": "OV0000", "llm_rank": 1, "llm_note": "one sentence"}]}. '
            "llm_rank is 1 for the highest-priority item. llm_note must be a single sentence "
            "summarizing why the item warrants review."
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
            f"[MOCK] Ranked {i} because this exception combines {reason}."
        )
        items.append(
            {"override_id": row["override_id"], "llm_rank": i, "llm_note": note}
        )
    return items


def call_grok(prompt: str, *, model: str, base_url: str, api_key: str, timeout: int = 60) -> str:
    url = base_url.rstrip("/") + "/chat/completions"  # official Chat Completions path (still supported)
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": "You rank hotel rate-override exceptions for internal audit. Return JSON only.",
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
            rank = int(item.get("llm_rank"))
        except (TypeError, ValueError):
            rank = None
        note = str(item.get("llm_note", "")).strip()
        cleaned.append({"override_id": oid, "llm_rank": rank, "llm_note": note})
    return cleaned


def apply_items(rows: list[dict], items: list[dict]) -> list[dict]:
    by_id = {item["override_id"]: item for item in items}
    updated = []
    for row in rows:
        item = by_id.get(row["override_id"])
        new_row = dict(row)
        if item:
            new_row["llm_rank"] = item["llm_rank"] if item["llm_rank"] is not None else ""
            new_row["llm_note"] = item["llm_note"]
        updated.append(new_row)
    # Re-sort display order by llm_rank when present, else keep current rank
    def sort_key(r):
        try:
            lr = int(r.get("llm_rank"))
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
    used_mode = mode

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
        except Exception as exc:
            if mode == "auto":
                result["skipped_reason"] = f"Grok API failed ({exc}); lead-sheet LLM columns left blank."
                result["mode"] = "skipped"
                log_payload = {
                    "run_at": datetime.now().isoformat(timespec="seconds"),
                    "mode": "real_failed",
                    "model": model,
                    "base_url": base_url,
                    "prompt": prompt,
                    "raw_response": None,
                    "error": str(exc),
                    "item_count": 0,
                }
                result["log_path"] = write_llm_log(log_dir, log_payload)
                return result
            raise

    assert items is not None
    updated = apply_items(rows, items)
    write_lead_csv(updated, lead_path)
    excel_path = refresh_excel(updated, root)

    log_payload = {
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "mode": used_mode,
        "model": model if used_mode == "real" else ("mock" if used_mode == "mock" else model),
        "base_url": base_url if used_mode == "real" else None,
        "prompt": prompt,
        "raw_response": raw_response,
        "item_count": len(items),
    }
    log_path = write_llm_log(log_dir, log_payload)

    result.update(
        {
            "mode": used_mode,
            "applied": len(items),
            "log_path": log_path,
            "excel_path": excel_path,
            "rows": updated,
        }
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lead-sheet", type=Path, default=ROOT / "lead_sheet.csv")
    parser.add_argument("--log-dir", type=Path, default=ROOT / "logs")
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Skip the LLM step entirely; leave llm_rank / llm_note blank.",
    )
    parser.add_argument(
        "--mock-llm",
        action="store_true",
        help="Write deterministic [MOCK] notes without calling the API.",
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
    print(f"  Lead sheet: {result['lead_path']}")
    if result["excel_path"]:
        print(f"  Excel:      {result['excel_path']}")
    if result["log_path"]:
        print(f"  LLM log:    {result['log_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
