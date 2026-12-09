"""Grounding checks for the royalty Reason line (ai_note)."""
import csv
import json
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "royalty_demo"
for _m in ("llm_rank", "run_agent", "live_ai_limits", "generate_data", "flag_exceptions"):
    sys.modules.pop(_m, None)
sys.path.insert(0, str(ROOT))
import llm_rank as L  # noqa: E402
import run_agent as ra  # noqa: E402

AS_OF = date(2026, 12, 4)
DATA = ("contract_master.csv", "crs_revenue.csv", "franchisee_reported_revenue.csv", "rules.json")


def _setup(tmp_path, llm="off", preserve_ai=False):
    for name in DATA:
        shutil.copy(ROOT / name, tmp_path / name)
    return ra.run(data_dir=tmp_path, out_dir=tmp_path, as_of=AS_OF, llm=llm, preserve_ai=preserve_ai,
                  rules_path=tmp_path / "rules.json")


def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_reason_check_rejects_unfired_rules_and_invented_numbers(tmp_path):
    flagged = _setup(tmp_path)["flagged"]
    late = next(r for r in flagged if r["item_id"] == "F005:2026-10")
    # Late + marketing fee; not a revenue mismatch or missing submission
    assert "R01_REVENUE_MISMATCH_LARGE" not in late["rules_fired"]
    assert L.reason_check("Late submission and a large revenue mismatch.", late)
    assert L.reason_check("Late submission with exposure of 99,999.", late)
    missing = next(r for r in flagged if r["item_id"] == "F008:2026-05")
    assert "R06_LATE_SUBMISSION" not in missing["rules_fired"]
    assert L.reason_check("Late missing submission with high exposure.", missing)
    good = L.reason_template_note(late)
    assert L.grounded_reason(good, late)
    assert "late" in good.lower() and "marketing" in good.lower()
    assert "revenue mismatch" not in good.lower()


def test_reason_templates_and_mock_notes_are_grounded(tmp_path):
    flagged = _setup(tmp_path)["flagged"]
    for row in flagged:
        note = L.reason_template_note(row)
        assert L.grounded_reason(note, row), (row["item_id"], note, L.reason_check(note, row))
    for item in L.mock_notes(flagged):
        row = next(r for r in flagged if r["item_id"] == item["item_id"])
        check = dict(row)
        check["ai_rank"] = item["ai_rank"]
        assert L.grounded_reason(item["ai_note"], check), (
            item["item_id"], item["ai_note"], L.reason_check(item["ai_note"], check)
        )


def test_rejected_reason_is_retried_then_falls_back(tmp_path, monkeypatch):
    _setup(tmp_path)
    lead = tmp_path / "lead_sheet.csv"
    calls = {"retry": 0}

    def fake(prompt, *, model, base_url, api_key, timeout=60, system=L.RANK_SYSTEM):
        items_in = json.loads(prompt)["exceptions"]
        if system == L.CONTEXT_SYSTEM:
            return json.dumps({"items": [{"item_id": e["item_id"], "context_note": e["facts"][0]} for e in items_in]})
        if system == L.REASON_RETRY_SYSTEM:
            calls["retry"] += 1
            return json.dumps({"items": [{"item_id": e["item_id"], "ai_note": "Late submission and 99 flags."} for e in items_in]})
        out = []
        rows = _read(lead)
        for n, e in enumerate(items_in, 1):
            row = next(r for r in rows if r["item_id"] == e["item_id"])
            note = "Missing submission that was late." if e["item_id"] == "F008:2026-05" else L.reason_template_note(row)
            out.append({"item_id": e["item_id"], "ai_rank": n, "ai_note": note})
        return json.dumps({"items": out})

    monkeypatch.setattr(L, "call_grok", fake)
    out = L.run(lead_path=lead, mode="auto", api_key="k", log_dir=tmp_path / "logs")
    assert out["mode"] == "real" and calls["retry"] == 1
    rows = {r["item_id"]: r for r in _read(lead)}
    note = rows["F008:2026-05"]["ai_note"]
    assert note.startswith("[AUTO] ")
    assert "late" not in note.lower()
    log = json.loads(sorted((tmp_path / "logs").glob("llm_run_*.json"))[-1].read_text())
    assert "F008:2026-05" in log["reason_check"]["template_fallback"]
