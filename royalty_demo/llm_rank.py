#!/usr/bin/env python3
"""Optional LLM ranking / one-sentence summary step for the royalty audit agent.

Runs ONLY on the already-flagged lead-sheet items. The step is a convenience and is
non-blocking: with no API key, an API failure, or --no-llm, the lead sheet is produced
unchanged with the LLM columns blank.

Uses the xAI Grok API (OpenAI-compatible chat completions, https://api.x.ai/v1).
The key is read from the XAI_API_KEY environment variable (or passed in by the app from
st.secrets) and is never printed or logged. A Microsoft shop would run this same step via
Azure OpenAI or Copilot Studio inside their own tenant.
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
KEY_ENV, MODEL_ENV, BASE_URL_ENV = "XAI_API_KEY", "XAI_MODEL", "XAI_BASE_URL"


def _compact(row: dict) -> dict:
    keys = ["item_id", "property_id", "period", "reported_revenue", "crs_revenue", "revenue_variance_pct",
            "reported_nights", "crs_nights", "royalty_paid", "expected_royalty", "royalty_variance_pct",
            "marketing_variance_pct", "days_late", "history_change_pct", "est_royalty_exposure",
            "rules_fired", "risk_score", "risk_tier"]
    return {k: row.get(k, "") for k in keys}


def build_prompt(rows: list[dict]) -> str:
    return json.dumps({
        "role": "You assist an internal-audit review of franchise royalty and marketing-fee remittances "
                "for a franchisor (data is synthetic).",
        "task": "Rank the exceptions by combined strength of the control signals (reported vs central "
                "reservation system revenue, royalty vs contract, missing or late submission, change vs "
                "the property's own history) and estimated royalty exposure. Do not invent facts; use "
                "only the fields provided.",
        "output": 'Return ONLY valid JSON: {"items": [{"item_id": "F001:2026-01", "llm_rank": 1, '
                  '"llm_note": "one sentence"}]}. llm_rank 1 is the highest priority; llm_note is a '
                  "single sentence on why the item warrants review.",
        "exceptions": [_compact(r) for r in rows],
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
        items.append({"item_id": r["item_id"], "llm_rank": i,
                      "llm_note": f"[MOCK] Ranked {i}: {reason} (estimated royalty exposure ${exposure:,.0f})."})
    return items


def call_grok(prompt: str, *, model: str, base_url: str, api_key: str, timeout: int = 60) -> str:
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions", method="POST",
        data=json.dumps({"model": model, "temperature": 0, "messages": [
            {"role": "system", "content": "You rank franchise royalty exceptions for internal audit. Return JSON only."},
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
            rank = int(it.get("llm_rank"))
        except (TypeError, ValueError):
            rank = None
        out.append({"item_id": iid, "llm_rank": rank, "llm_note": str(it.get("llm_note", "")).strip()})
    return out


def apply_items(rows: list[dict], items: list[dict]) -> list[dict]:
    by_id = {i["item_id"]: i for i in items}
    out = []
    for r in rows:
        n = dict(r)
        it = by_id.get(r["item_id"])
        if it:
            n["llm_rank"] = it["llm_rank"] if it["llm_rank"] is not None else ""
            n["llm_note"] = it["llm_note"]
        out.append(n)

    def key(r):
        try:
            return (int(r["llm_rank"]), 0)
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
    result = {"mode": mode, "model": model, "applied": 0, "skipped_reason": None, "log_path": None}
    if mode == "off":
        result["skipped_reason"] = "LLM step skipped (--no-llm)."
        return result
    with lead_path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    prompt = build_prompt(rows)
    raw, used = None, mode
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
        except Exception as exc:
            result.update(mode="skipped", skipped_reason=f"Grok API failed ({exc}); LLM columns left blank.")
            result["log_path"] = write_log(log_dir, {"run_at": datetime.now().isoformat(timespec="seconds"),
                                                      "mode": "real_failed", "model": model, "prompt": prompt,
                                                      "raw_response": raw, "error": str(exc)})
            return result
    updated = apply_items(rows, items)
    from run_agent import write_lead_csv
    write_lead_csv(updated, lead_path)
    result["log_path"] = write_log(log_dir, {"run_at": datetime.now().isoformat(timespec="seconds"), "mode": used,
                                              "model": model if used == "real" else "mock",
                                              "base_url": base_url if used == "real" else None,
                                              "prompt": prompt, "raw_response": raw, "item_count": len(items)})
    result.update(mode=used, applied=len(items))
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
