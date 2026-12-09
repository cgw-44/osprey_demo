"""Grounding checks for the rate-override Reason line (ai_note)."""
import csv
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _m in ("llm_rank", "flag_exceptions", "live_ai_limits", "generate_data"):
    sys.modules.pop(_m, None)
sys.path.insert(0, str(ROOT))
import flag_exceptions as fe  # noqa: E402
import llm_rank as L  # noqa: E402


def _flagged():
    config = fe.load_rules(ROOT / "rules.json")
    population = fe.load_overrides(ROOT / "rate_overrides.csv")
    return fe.flag_rows(population, config)


def _row(oid):
    return next(r for r in _flagged() if r["override_id"] == oid)


def test_ov0199_after_hours_claim_is_rejected():
    row = _row("OV0199")
    assert "R01_AFTER_HOURS" not in row["rules_fired"]
    assert row["timestamp"].startswith("2026-07-21T18:21")
    assert row["shift"] == "Evening"
    bad = "Moderate variance after hours with missing approval and user volume of 4."
    why = L.reason_check(bad, row)
    assert why and "after" in why
    assert not L.grounded_reason(bad, row)
    # hyphenated form is also caught
    assert L.reason_check("Moderate variance after-hours with missing approval.", row)
    good = L.reason_template_note(row)
    assert L.grounded_reason(good, row)
    assert "after hours" not in L._normalize_phrase(good)
    assert "missing approval" in good.lower()
    assert "moderate" in good.lower()


def test_reason_check_rejects_unfired_rules_invented_numbers_and_long_notes():
    row = _row("OV0408")  # large variance + missing approval; not after-hours
    assert "R01_AFTER_HOURS" not in row["rules_fired"]
    assert L.reason_check("After-hours large variance and missing approval.", row)
    assert L.reason_check("Large variance and missing approval, volume of 99.", row)
    assert L.reason_check("Large variance.\nMissing approval.", row)
    assert L.reason_check("x" * (L.REASON_MAX_LEN + 1), row)
    assert L.reason_check("", row)
    good = "Large variance and missing approval."
    assert L.grounded_reason(good, row)


def test_reason_templates_and_mock_notes_are_grounded():
    rows = _flagged()
    for row in rows:
        note = L.reason_template_note(row)
        assert note.endswith(".") and "\n" not in note
        assert L.grounded_reason(note, row), (row["override_id"], note, L.reason_check(note, row))
    lead_shaped = []
    # mock_notes expects lead-sheet-like rows; flagged rows have the needed fields
    for item in L.mock_notes(rows):
        row = next(r for r in rows if r["override_id"] == item["override_id"])
        check = dict(row)
        check["ai_rank"] = item["ai_rank"]
        assert L.grounded_reason(item["ai_note"], check), (item["override_id"], item["ai_note"], L.reason_check(item["ai_note"], check))


def _setup(tmp_path):
    for name in ("rate_overrides.csv", "rules.json"):
        shutil.copy(ROOT / name, tmp_path / name)
    return fe.run(
        source_path=tmp_path / "rate_overrides.csv",
        rules_path=tmp_path / "rules.json",
        lead_path=tmp_path / "lead_sheet.csv",
        excel_path=tmp_path / "lead_sheet.xlsx",
        log_dir=tmp_path / "logs",
        preserve_ai=False,
    )


def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_rejected_reason_is_retried_then_falls_back(tmp_path, monkeypatch):
    _setup(tmp_path)
    calls = {"retry": 0}

    def fake(prompt, *, model, base_url, api_key, timeout=60, system=L.RANK_SYSTEM):
        items_in = json.loads(prompt)["exceptions"]
        if system == L.CONTEXT_SYSTEM:
            return json.dumps({"items": [{"override_id": e["override_id"], "context_note": e["facts"][0]} for e in items_in]})
        if system == L.REASON_RETRY_SYSTEM:
            calls["retry"] += 1
            return json.dumps({
                "items": [{"override_id": e["override_id"], "ai_note": "Still after hours and 99 times."} for e in items_in]
            })
        # First rank pass: one ungrounded after-hours claim, the rest templated
        out = []
        for n, e in enumerate(items_in, 1):
            oid = e["override_id"]
            row = next(r for r in _read(tmp_path / "lead_sheet.csv") if r["override_id"] == oid)
            note = (
                "Moderate variance after hours with missing approval."
                if oid == "OV0199"
                else L.reason_template_note(row)
            )
            out.append({"override_id": oid, "ai_rank": n, "ai_note": note})
        return json.dumps({"items": out})

    monkeypatch.setattr(L, "call_grok", fake)
    out = L.run(lead_path=tmp_path / "lead_sheet.csv", mode="auto", api_key="k",
                log_dir=tmp_path / "logs", root=tmp_path)
    assert out["mode"] == "real" and calls["retry"] == 1
    rows = {r["override_id"]: r for r in _read(tmp_path / "lead_sheet.csv")}
    note = rows["OV0199"]["ai_note"]
    assert note.startswith("[AUTO] ")
    assert "after hours" not in L._normalize_phrase(note)
    assert L.grounded_reason(note.removeprefix("[AUTO] ").strip(), rows["OV0199"]) or L.grounded_reason(note, rows["OV0199"])
    # ranks were assigned and kept
    assert str(rows["OV0199"]["ai_rank"])
    log = json.loads(sorted((tmp_path / "logs").glob("llm_run_*.json"))[-1].read_text())
    assert "OV0199" in log["reason_check"]["retried"]
    assert "OV0199" in log["reason_check"]["template_fallback"]
    assert log["reason_check"]["accepted_on_retry"] == []


def test_reason_retry_accepts_a_cleaned_note(tmp_path, monkeypatch):
    _setup(tmp_path)

    def fake(prompt, *, model, base_url, api_key, timeout=60, system=L.RANK_SYSTEM):
        items_in = json.loads(prompt)["exceptions"]
        if system == L.CONTEXT_SYSTEM:
            return json.dumps({"items": [{"override_id": e["override_id"], "context_note": e["facts"][0]} for e in items_in]})
        if system == L.REASON_RETRY_SYSTEM:
            return json.dumps({
                "items": [{"override_id": "OV0199", "ai_note": "Moderate variance with missing approval."}]
            })
        out = []
        for n, e in enumerate(items_in, 1):
            oid = e["override_id"]
            row = next(r for r in _read(tmp_path / "lead_sheet.csv") if r["override_id"] == oid)
            note = (
                "Moderate variance after hours with missing approval."
                if oid == "OV0199"
                else L.reason_template_note(row)
            )
            out.append({"override_id": oid, "ai_rank": n, "ai_note": note})
        return json.dumps({"items": out})

    monkeypatch.setattr(L, "call_grok", fake)
    L.run(lead_path=tmp_path / "lead_sheet.csv", mode="auto", api_key="k",
          log_dir=tmp_path / "logs", root=tmp_path)
    rows = {r["override_id"]: r for r in _read(tmp_path / "lead_sheet.csv")}
    assert rows["OV0199"]["ai_note"] == "Moderate variance with missing approval."
    assert not rows["OV0199"]["ai_note"].startswith("[")
    log = json.loads(sorted((tmp_path / "logs").glob("llm_run_*.json"))[-1].read_text())
    assert "OV0199" in log["reason_check"]["accepted_on_retry"]
    assert "OV0199" not in log["reason_check"]["template_fallback"]
