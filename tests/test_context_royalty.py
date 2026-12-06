"""Checks for the royalty history/context signals and the optional AI context note.

Run from the repository root:  python -m pytest tests/test_context_royalty.py -q
Uses only the synthetic CSVs; no API calls are made.
"""
import csv
import json
import shutil
import sys
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent / "royalty_demo"
for _m in ("llm_rank", "run_agent", "live_ai_limits", "generate_data", "flag_exceptions"):
    sys.modules.pop(_m, None)  # the rate-override demo has modules with the same names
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


def _midrank(value, peers):
    lower = sum(1 for p in peers if p < value)
    equal = sum(1 for p in peers if p == value) - 1
    return 100 * (lower + 0.5 * equal) / (len(peers) - 1)


def test_facts_match_independent_recount(tmp_path):
    res = _setup(tmp_path)
    flagged = res["flagged"]
    assert flagged
    config = res["config"]
    cutoff = int(config["score_threshold"])
    type_of = {r["id"]: (r.get("group") or r["id"]) for r in config["rules"]}
    scored = {r["item_id"]: r for r in res["scored"]}

    rep = pd.read_csv(ROOT / "franchisee_reported_revenue.csv")
    crs = pd.read_csv(ROOT / "crs_revenue.csv")
    df = crs.merge(rep, on=["property_id", "period"], how="left")
    df["due"] = df["period"].map(lambda p: (pd.Period(p) + 1).to_timestamp().replace(day=15).date())
    df["past_due"] = df["due"].map(lambda d: AS_OF > d)
    df["on_time"] = df.apply(
        lambda r: isinstance(r["submission_date"], str) and date.fromisoformat(r["submission_date"]) <= r["due"], axis=1)
    df["absvar"] = ((df["reported_room_revenue"] - df["crs_room_revenue"]).abs() / df["crs_room_revenue"] * 100)
    ontime_rate = {p: g[g.past_due]["on_time"].mean() for p, g in df.groupby("property_id") if g.past_due.any()}
    var_avg = {p: g["absvar"].dropna().mean() for p, g in df.groupby("property_id") if g["absvar"].notna().any()}

    for row in flagged:
        f = row["history_facts"]
        pid, per = row["property_id"], row["period"]
        key = f["type_key"]
        fired_here = row["rules_fired"].split("|")
        assert key in {type_of[i] for i in fired_here}
        window = [str(pd.Period(per) - i) for i in range(6)]
        mine = df[df.property_id == pid]
        window = [p for p in window if p in set(mine["period"])]
        assert f["window_months"] == len(window)
        hits = [p for p in window
                if scored[f"{pid}:{p}"]["risk_score"] >= cutoff
                and key in {type_of[i] for i in scored[f"{pid}:{p}"]["rules_fired"].split("|") if i}]
        assert f["type_flagged_months"] == len(hits) >= 1
        assert f["repeat"] == (len(hits) >= 2)
        assert f["months_available"] == len(mine)
        assert f["flagged_months_total"] == sum(1 for p in mine["period"] if scored[f"{pid}:{p}"]["risk_score"] >= cutoff)
        due_rows = mine[mine.past_due]
        assert f["on_time_due"] == len(due_rows) and f["on_time_n"] == int(due_rows["on_time"].sum())
        pct = _midrank(ontime_rate[pid], list(ontime_rate.values()))
        assert abs(f["on_time_rank_pct"] - pct) < 0.06 and f["peer_count"] == len(ontime_rate)
        if f["on_time_tier"] == "bottom quartile":
            assert pct <= 25 and ontime_rate[pid] < 0.90  # genuinely late filers only
        if ontime_rate[pid] >= 0.90:
            assert f["on_time_tier"] in ("tied for best", "just below the best")
        assert (f["on_time_tier"] == "tied for best") == (ontime_rate[pid] == max(ontime_rate.values()))
        vpct = _midrank(var_avg[pid], list(var_avg.values()))
        assert abs(f["avg_abs_variance_pct"] - var_avg[pid]) < 0.06
        assert abs(f["variance_rank_pct"] - vpct) < 0.06
        assert ("Bottom quartile" in row["context_badge"]) == (f["on_time_tier"] == "bottom quartile")
        assert ("Repeat" in row["context_badge"]) == f["repeat"]


def test_demo_data_has_real_repeat_patterns(tmp_path):
    flagged = _setup(tmp_path)["flagged"]
    assert 13 <= len(flagged) <= 20
    by_type = {}
    for r in flagged:
        f = r["history_facts"]
        by_type.setdefault((f["property_id"], f["type_key"]), []).append(f)
    # revenue mismatch in 4 of the last 6 months, and a recurring royalty-rate mismatch
    assert any(k[1] == "revenue_mismatch" and max(f["type_flagged_months"] for f in v) >= 4 for k, v in by_type.items())
    assert any(k[1] == "R03_ROYALTY_RATE_MISMATCH" and max(f["type_flagged_months"] for f in v) >= 3 for k, v in by_type.items())
    # a chronically late submitter that is genuinely bottom-quartile (under 50% on time)
    late = [r["history_facts"] for r in flagged if r["history_facts"].get("on_time_tier") == "bottom quartile"]
    assert late and all(f["on_time_pct"] < 90 for f in late) and min(f["on_time_pct"] for f in late) < 50
    # the one-off missing submissions (11 of 12 on time) must not be called bottom quartile
    for r in flagged:
        if r["rules_fired"] == "R04_MISSING_SUBMISSION":
            assert r["history_facts"]["on_time_tier"] == "just below the best"


def test_period_filter_does_not_shrink_history(tmp_path):
    full = _setup(tmp_path)
    one = ra.run(data_dir=tmp_path, out_dir=tmp_path / "one", period="2026-10", as_of=AS_OF, llm="off",
                 preserve_ai=False, rules_path=tmp_path / "rules.json")
    ref = {r["item_id"]: r["history_facts"] for r in full["flagged"]}
    assert one["flagged"]
    for r in one["flagged"]:
        assert r["history_facts"] == ref[r["item_id"]]


def test_template_note_only_cites_known_numbers(tmp_path):
    for row in _setup(tmp_path)["flagged"]:
        facts = row["history_facts"]
        note = ra.history_template_note(facts)
        assert note.endswith(".") and "\n" not in note
        assert L.grounded_context(note, row, facts), note


def test_grounding_rejects_invented_numbers(tmp_path):
    row = _setup(tmp_path)["flagged"][0]
    facts = row["history_facts"]
    assert not L.grounded_context("Flagged in 99 of the last 6 months.", row, facts)
    assert not L.grounded_context("", row, facts)


def _fake_grok(fail_rank=False, fail_context=False):
    def fake(prompt, *, model, base_url, api_key, timeout=60, system=L.RANK_SYSTEM):
        items = json.loads(prompt)["exceptions"]
        if system == L.CONTEXT_SYSTEM:
            if fail_context:
                raise RuntimeError("boom")
            return json.dumps({"items": [{"item_id": e["item_id"], "context_note": e["facts"][0]} for e in items]})
        if fail_rank:
            raise RuntimeError("boom")
        return json.dumps({"items": [{"item_id": e["item_id"], "ai_rank": n, "ai_note": f"note {n}"}
                                     for n, e in enumerate(items, 1)]})
    return fake


def test_mock_persist_and_clear(tmp_path):
    res = _setup(tmp_path, llm="mock")
    n = len(res["flagged"])
    assert res["llm"]["context_mode"] == "demo" and res["llm"]["context_applied"] == n
    rows = _read(tmp_path / "lead_sheet.csv")
    assert all(r["context_note"].startswith("[DEMO] ") for r in rows)
    ra.run(data_dir=tmp_path, out_dir=tmp_path, as_of=AS_OF, llm="off", rules_path=tmp_path / "rules.json")
    assert {r["item_id"]: r["context_note"] for r in _read(tmp_path / "lead_sheet.csv")} == \
        {r["item_id"]: r["context_note"] for r in rows}
    ra.run(data_dir=tmp_path, out_dir=tmp_path, as_of=AS_OF, llm="off", preserve_ai=False,
           rules_path=tmp_path / "rules.json")
    after = _read(tmp_path / "lead_sheet.csv")
    assert all(r["context_note"] == "" and r["history_facts"] for r in after)


def test_live_path_with_fake_model_and_failures_are_non_blocking(tmp_path, monkeypatch):
    res = _setup(tmp_path)
    n = len(res["flagged"])
    lead = tmp_path / "lead_sheet.csv"
    kw = dict(lead_path=lead, mode="auto", api_key="k", log_dir=tmp_path / "logs")
    monkeypatch.setattr(L, "call_grok", _fake_grok())
    out = L.run(**kw)
    assert out["mode"] == "real" and out["applied"] == n and out["context_mode"] == "live"
    rows = _read(lead)
    assert all(r["context_note"] and not r["context_note"].startswith("[") for r in rows)
    live = {r["item_id"]: r["context_note"] for r in rows}

    monkeypatch.setattr(L, "call_grok", _fake_grok(fail_context=True))
    out = L.run(**kw)
    assert out["mode"] == "real" and out["context_mode"] == "failed" and out["context_applied"] == 0
    assert {r["item_id"]: r["context_note"] for r in _read(lead)} == live

    before = {r["item_id"]: (r["ai_rank"], r["ai_note"]) for r in _read(lead)}
    monkeypatch.setattr(L, "call_grok", _fake_grok(fail_rank=True))
    out = L.run(**kw)
    assert out["applied"] == 0 and out["context_applied"] == n and out["skipped_reason"]
    assert {r["item_id"]: (r["ai_rank"], r["ai_note"]) for r in _read(lead)} == before

    raw = lead.read_bytes()
    def down(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(L, "call_grok", down)
    assert L.run(**kw)["mode"] == "skipped" and lead.read_bytes() == raw


def test_blank_sheet_template_fallback_and_ungrounded_rejection(tmp_path, monkeypatch):
    _setup(tmp_path)
    lead = tmp_path / "lead_sheet.csv"
    kw = dict(lead_path=lead, mode="auto", api_key="k", log_dir=tmp_path / "logs")
    monkeypatch.setattr(L, "call_grok", _fake_grok(fail_context=True))
    L.run(**kw)
    assert all(r["context_note"].startswith("[AUTO] ") for r in _read(lead))

    _setup(tmp_path)
    def fake(prompt, *, model, base_url, api_key, timeout=60, system=L.RANK_SYSTEM):
        if system == L.CONTEXT_SYSTEM:
            items = json.loads(prompt)["exceptions"]
            return json.dumps({"items": [{"item_id": e["item_id"], "context_note": "Flagged 99 times."} for e in items]})
        return _fake_grok()(prompt, model=model, base_url=base_url, api_key=api_key)
    monkeypatch.setattr(L, "call_grok", fake)
    out = L.run(**kw)
    assert all(r["context_note"].startswith("[AUTO] ") for r in _read(lead))
    log = json.loads(sorted((tmp_path / "logs").glob("llm_run_*.json"))[-1].read_text())
    assert len(log["context"]["rejected_ungrounded"]) == out["context_applied"]



def test_template_and_fact_lines_read_cleanly(tmp_path):
    """Templates are one or two plain clauses; fact lines are labeled and do not stack two counts."""
    flagged = _setup(tmp_path)["flagged"]
    f009 = next(r for r in flagged if r["item_id"] == "F009:2026-10")
    note = ra.history_template_note(f009["history_facts"])
    assert note == "F009 has been flagged for revenue mismatch in 4 of the last 6 months."
    assert "12 months" not in note  # same 4 flags; do not restate as 4 of 12
    lines = ra.history_fact_lines(f009["history_facts"])
    assert lines[0].startswith("Suggested note: ")
    assert any(l.startswith("Type flags in window: ") for l in lines)
    assert any(l.startswith("Window: ") and "May 2026 through October 2026" in l for l in lines)
    f005 = next(r for r in flagged if r["item_id"] == "F005:2026-10")
    late = ra.history_template_note(f005["history_facts"])
    assert late == (
        "F005 has been flagged for marketing-fee mismatch in 3 of the last 6 months; "
        "on-time submission is 2 of 12 periods (17%), bottom quartile."
    )
    f027 = next(r for r in flagged if r["item_id"] == "F027:2026-10")
    assert ra.history_template_note(f027["history_facts"]) == (
        "F027 has been flagged for royalty-rate mismatch in 4 of the last 6 months."
    )
    # A different overall count is worth a short second clause.
    early = next(r for r in flagged if r["item_id"] == "F009:2026-05")
    assert "1 of the last 6 months, and in 4 of 12 months overall" in ra.history_template_note(early["history_facts"])
    for r in flagged:
        t = ra.history_template_note(r["history_facts"])
        assert len(t.split()) <= 25, t
        joined = " ".join(ra.history_fact_lines(r["history_facts"]) + [t])
        assert "posted one" not in joined.lower()
        assert "completing" not in joined.lower()
        assert "across the period" not in joined.lower()
        assert L.grounded_context(t, r, r["history_facts"])
    assert not L.grounded_context(
        "F009 posted one revenue mismatch, completing 4 flags across the period in 4 of 12 months.",
        f009, f009["history_facts"],
    )

if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
