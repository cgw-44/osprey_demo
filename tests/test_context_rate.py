"""Checks for the rate-override history/context signals and the optional AI context note.

Run from the repository root:  python -m pytest tests/test_context_rate.py -q
(or plain `python tests/test_context_rate.py`). Uses only the synthetic CSV; no API calls are made.
"""
import csv
import json
import shutil
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
for _m in ("llm_rank", "flag_exceptions", "live_ai_limits", "generate_data"):
    sys.modules.pop(_m, None)  # the royalty demo has modules with the same names
sys.path.insert(0, str(ROOT))
import flag_exceptions as fe  # noqa: E402
import llm_rank as L  # noqa: E402


def _flagged():
    config = fe.load_rules(ROOT / "rules.json")
    population = fe.load_overrides(ROOT / "rate_overrides.csv")
    scored = [fe.evaluate_row(r, config) for r in population]
    return config, population, scored, fe.flag_rows(population, config)


def test_facts_match_independent_recount():
    config, population, scored, flagged = _flagged()
    df = pd.DataFrame(
        {
            "id": [r["override_id"] for r in scored],
            "user": [r["user_id"] for r in scored],
            "prop": [r["property_id"] for r in scored],
            "ts": [r["timestamp"] for r in scored],
            "rules": [[i["id"] for i in r["_fired"]] for r in scored],  # rules.json order
            "flagged": [r["risk_score"] >= int(config["score_threshold"]) for r in scored],
        }
    )
    df["month"] = df["ts"].str[:7]
    months = sorted(df["month"].unique())
    assert len(months) >= 6, "the demo data should hold several months of history"
    props = sorted(df["prop"].unique())
    rate = {p: df[(df["prop"] == p) & df["flagged"]].shape[0] / df[df["prop"] == p].shape[0] for p in props}
    assert 13 <= len(flagged) <= 20 and len(flagged) == int(df["flagged"].sum())

    def hit(rules, rid):
        return rid in rules

    for row in flagged:
        f = row["history_facts"]
        u, ids = row["user_id"], row["override_id"]
        mine_rules = df[df["id"] == ids].iloc[0]["rules"]
        counts = {rid: int(df[(df["user"] == u)].rules.map(lambda r, x=rid: hit(r, x)).sum()) for rid in mine_rules}
        best = max(counts.values())
        expected_primary = next(rid for rid in mine_rules if counts[rid] == best)  # ties -> earlier rule
        assert f["primary_rule"] == expected_primary
        rid = expected_primary
        same = df[(df["user"] == u) & df["rules"].map(lambda r: hit(r, rid))].sort_values(["ts", "id"])
        month = row["timestamp"][:7]
        in_month = same[same["month"] == month]
        assert f["user_rule_total"] == len(same)
        assert f["user_rule_nth"] == list(same["id"]).index(ids) + 1
        assert f["user_rule_month_total"] == len(in_month)
        assert f["user_rule_month_nth"] == list(in_month["id"]).index(ids) + 1
        assert f["user_rule_months_hit"] == same["month"].nunique()
        assert f["rule_total"] == int(df["rules"].map(lambda r: hit(r, rid)).sum())
        assert abs(f["user_rule_share_pct"] - 100 * len(same) / f["rule_total"]) < 0.06
        uf = df[(df["user"] == u) & df["flagged"]].sort_values(["ts", "id"])
        assert f["user_flagged_total"] == len(uf) and f["user_flagged_months"] == uf["month"].nunique()
        assert f["user_flagged_nth"] == list(uf["id"]).index(ids) + 1
        p = row["property_id"]
        assert f["property_overrides"] == int((df["prop"] == p).sum())
        assert f["property_flagged"] == int(((df["prop"] == p) & df["flagged"]).sum())
        assert f["property_flagged_months"] == df[(df["prop"] == p) & df["flagged"]]["month"].nunique()
        assert f["property_rank"] == 1 + sum(1 for q in props if rate[q] > rate[p])
        assert f["property_count"] == len(props) and f["n_months"] == len(months)
        assert f["repeat"] == (f["user_rule_nth"] >= 2)
        assert ("Repeat" in row["context_badge"]) == f["repeat"]
        assert ("Top quartile" in row["context_badge"]) == f["property_top_quartile"]
        assert f["period_start"] == min(population, key=lambda r: r["timestamp"])["timestamp"][:10]


def test_demo_data_has_real_repeat_patterns():
    """The generator should plant repeat offenders so the notes have something to report."""
    _, _, scored, flagged = _flagged()
    after_hours = [r for r in flagged if r["history_facts"]["primary_rule"] == "R01_AFTER_HOURS"]
    assert any(r["user_id"] == "U115" and r["history_facts"]["user_rule_month_nth"] >= 3 for r in after_hours)
    assert any(r["history_facts"]["user_rule_months_hit"] >= 5 for r in after_hours)
    assert max(r["history_facts"]["user_rule_total"] for r in flagged) >= 6
    assert sum(1 for r in flagged if "Top quartile" in r["context_badge"]) >= 3


def test_template_note_only_cites_known_numbers():
    _, _, _, flagged = _flagged()
    for row in flagged:
        facts = row["history_facts"]
        note = fe.history_template_note(facts)
        assert note.endswith(".") and "\n" not in note
        assert L.grounded_context(note, row, facts), note


def test_grounding_rejects_invented_numbers():
    _, _, _, flagged = _flagged()
    row = flagged[0]
    facts = row["history_facts"]
    good = fe.history_template_note(facts)
    assert L.grounded_context(good, row, facts)
    assert not L.grounded_context(good + " It happened 37 times.", row, facts)
    allowed = L._numbers(" ".join(fe.history_fact_lines(facts) + [row["reasons"], row["timestamp"], row["override_id"]]))
    word = next(w for w, n in L._WORDS.items() if float(n) not in allowed and w.endswith("th"))
    assert not L.grounded_context(f"This is the {word} such override.", row, facts)
    assert not L.grounded_context("", row, facts)


def test_scope_words_are_rejected():
    _, _, _, flagged = _flagged()
    row = flagged[-1]
    facts = row["history_facts"]
    assert not L.grounded_context(f"{row['user_id']} posted the only such override.", row, facts)
    assert not L.grounded_context("The sole override at P003.", row, facts)


def test_rank_repair_handles_mis_keyed_items():
    rows = [{"override_id": f"OV{i}"} for i in range(1, 5)]
    items = [{"override_id": "OV1", "ai_rank": 1, "ai_note": "a"},
             {"override_id": "OV9", "ai_rank": 2, "ai_note": "unknown id"},
             {"override_id": "OV3", "ai_rank": 3, "ai_note": "c"},
             {"override_id": "OV3", "ai_rank": 4, "ai_note": "dup"},
             {"override_id": "OV4", "ai_rank": 4, "ai_note": "d"}]
    assert L.missing_ids(rows, items) == ["OV2"]
    fixed = {i["override_id"]: i for i in L.repair_items(rows, items)}
    assert set(fixed) == {"OV1", "OV2", "OV3", "OV4"}
    assert fixed["OV2"]["ai_rank"] == 2 and fixed["OV2"]["ai_note"] == ""
    assert sorted(i["ai_rank"] for i in fixed.values()) == [1, 2, 3, 4]


def _fake_grok(fail_rank=False, fail_context=False):
    def fake(prompt, *, model, base_url, api_key, timeout=60, system=L.RANK_SYSTEM):
        if system == L.CONTEXT_SYSTEM:
            if fail_context:
                raise RuntimeError("boom")
            ids = [e["override_id"] for e in json.loads(prompt)["exceptions"]]
            facts = {e["override_id"]: e["facts"] for e in json.loads(prompt)["exceptions"]}
            return json.dumps({"items": [{"override_id": i, "context_note": facts[i][1]} for i in ids]})
        if fail_rank:
            raise RuntimeError("boom")
        ids = [e["override_id"] for e in json.loads(prompt)["exceptions"]]
        return json.dumps({"items": [{"override_id": i, "ai_rank": n, "ai_note": f"note {n}"} for n, i in enumerate(ids, 1)]})
    return fake


def _setup(tmp_path):
    for name in ("rate_overrides.csv", "rules.json"):
        shutil.copy(ROOT / name, tmp_path / name)
    res = fe.run(source_path=tmp_path / "rate_overrides.csv", rules_path=tmp_path / "rules.json",
                 lead_path=tmp_path / "lead_sheet.csv", excel_path=tmp_path / "lead_sheet.xlsx",
                 log_dir=tmp_path / "logs", preserve_ai=False)
    return res


def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_mock_mode_writes_demo_notes_and_persists(tmp_path):
    res = _setup(tmp_path)
    out = L.run(lead_path=tmp_path / "lead_sheet.csv", mode="mock", log_dir=tmp_path / "logs", root=tmp_path)
    assert out["context_mode"] == "demo" and out["context_applied"] == res["exceptions"]
    rows = _read(tmp_path / "lead_sheet.csv")
    assert all(r["context_note"].startswith("[DEMO] ") for r in rows)
    assert json.loads((sorted((tmp_path / "logs").glob("llm_run_*.json"))[-1]).read_text())["context"]["mode"] == "demo"
    # AI-off / rules-only re-run keeps the saved notes, matched by id
    fe.run(source_path=tmp_path / "rate_overrides.csv", rules_path=tmp_path / "rules.json",
           lead_path=tmp_path / "lead_sheet.csv", excel_path=tmp_path / "lead_sheet.xlsx", log_dir=tmp_path / "logs")
    kept = {r["override_id"]: r["context_note"] for r in _read(tmp_path / "lead_sheet.csv")}
    assert kept == {r["override_id"]: r["context_note"] for r in rows}
    # regenerating (preserve_ai=False) clears them
    fe.run(source_path=tmp_path / "rate_overrides.csv", rules_path=tmp_path / "rules.json",
           lead_path=tmp_path / "lead_sheet.csv", excel_path=tmp_path / "lead_sheet.xlsx", log_dir=tmp_path / "logs",
           preserve_ai=False)
    assert all(r["context_note"] == "" for r in _read(tmp_path / "lead_sheet.csv"))
    assert all(r["history_facts"] for r in _read(tmp_path / "lead_sheet.csv"))


def test_live_path_with_fake_model_and_failures_are_non_blocking(tmp_path, monkeypatch):
    res = _setup(tmp_path)
    n = res["exceptions"]
    monkeypatch.setattr(L, "call_grok", _fake_grok())
    out = L.run(lead_path=tmp_path / "lead_sheet.csv", mode="auto", api_key="k", log_dir=tmp_path / "logs", root=tmp_path)
    assert out["mode"] == "real" and out["applied"] == n and out["context_mode"] == "live"
    rows = _read(tmp_path / "lead_sheet.csv")
    assert all(r["context_note"] and not r["context_note"].startswith("[") for r in rows)
    live_notes = {r["override_id"]: r["context_note"] for r in rows}

    # context call fails, ranking works: live notes are kept (only blanks are template-filled)
    monkeypatch.setattr(L, "call_grok", _fake_grok(fail_context=True))
    out = L.run(lead_path=tmp_path / "lead_sheet.csv", mode="auto", api_key="k", log_dir=tmp_path / "logs", root=tmp_path)
    assert out["mode"] == "real" and out["context_mode"] == "failed" and out["context_applied"] == 0
    assert {r["override_id"]: r["context_note"] for r in _read(tmp_path / "lead_sheet.csv")} == live_notes

    # rank fails, context works: notes written, ranks untouched
    before = {r["override_id"]: (r["ai_rank"], r["ai_note"]) for r in _read(tmp_path / "lead_sheet.csv")}
    monkeypatch.setattr(L, "call_grok", _fake_grok(fail_rank=True))
    out = L.run(lead_path=tmp_path / "lead_sheet.csv", mode="auto", api_key="k", log_dir=tmp_path / "logs", root=tmp_path)
    assert out["applied"] == 0 and out["context_applied"] == n and out["skipped_reason"]
    assert {r["override_id"]: (r["ai_rank"], r["ai_note"]) for r in _read(tmp_path / "lead_sheet.csv")} == before

    # both fail: lead sheet byte-for-byte unchanged
    raw = (tmp_path / "lead_sheet.csv").read_bytes()
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(L, "call_grok", boom)
    out = L.run(lead_path=tmp_path / "lead_sheet.csv", mode="auto", api_key="k", log_dir=tmp_path / "logs", root=tmp_path)
    assert out["mode"] == "skipped" and (tmp_path / "lead_sheet.csv").read_bytes() == raw


def test_context_failure_on_blank_sheet_falls_back_to_template(tmp_path, monkeypatch):
    res = _setup(tmp_path)
    monkeypatch.setattr(L, "call_grok", _fake_grok(fail_context=True))
    out = L.run(lead_path=tmp_path / "lead_sheet.csv", mode="auto", api_key="k", log_dir=tmp_path / "logs", root=tmp_path)
    assert out["context_applied"] == res["exceptions"]
    rows = _read(tmp_path / "lead_sheet.csv")
    assert all(r["context_note"].startswith("[AUTO] ") for r in rows)


def test_ungrounded_live_note_is_replaced_by_template(tmp_path, monkeypatch):
    _setup(tmp_path)
    def fake(prompt, *, model, base_url, api_key, timeout=60, system=L.RANK_SYSTEM):
        if system == L.CONTEXT_SYSTEM:
            ids = [e["override_id"] for e in json.loads(prompt)["exceptions"]]
            return json.dumps({"items": [{"override_id": i, "context_note": "Flagged 99 times before."} for i in ids]})
        return _fake_grok()(prompt, model=model, base_url=base_url, api_key=api_key)
    monkeypatch.setattr(L, "call_grok", fake)
    out = L.run(lead_path=tmp_path / "lead_sheet.csv", mode="auto", api_key="k", log_dir=tmp_path / "logs", root=tmp_path)
    rows = _read(tmp_path / "lead_sheet.csv")
    assert all(r["context_note"].startswith("[AUTO] ") for r in rows)
    log = json.loads(sorted((tmp_path / "logs").glob("llm_run_*.json"))[-1].read_text())
    assert len(log["context"]["rejected_ungrounded"]) == out["context_applied"]



def test_template_and_fact_lines_read_cleanly():
    """Repeat and one-off templates are two plain clauses; fact lines are labeled and unambiguous."""
    _, _, _, flagged = _flagged()
    by_id = {r["override_id"]: r for r in flagged}
    # U114's September large-variance override: the wording Garrett asked to fix.
    row = next(r for r in flagged if r["user_id"] == "U114" and r["timestamp"].startswith("2026-09"))
    facts = row["history_facts"]
    note = fe.history_template_note(facts)
    assert note == (
        "This is U114's 2nd large-variance override since June 2026; "
        "U114 has had one in 4 of the last 6 months."
    )
    lines = fe.history_fact_lines(facts)
    assert lines[0].startswith("Suggested note: ")
    assert any(l.startswith("Ordinal: ") for l in lines)
    assert any(l.startswith("Months with an occurrence: ") for l in lines)
    assert any(l.startswith("History window: ") for l in lines)
    # A November burst folds the month ordinal in and drops the months-with-occurrence clause.
    nov = next(r for r in flagged if r["user_id"] == "U114" and r["timestamp"].startswith("2026-11-27"))
    nov_note = fe.history_template_note(nov["history_facts"])
    assert nov_note == (
        "This is U114's 6th large-variance override since June 2026 and the 3rd in November."
    )
    assert "of 6" not in nov_note and ";" not in nov_note
    # One-off at a hotspot property names the rank only when notable, in a single clause.
    one = next(r for r in flagged if r["history_facts"]["user_rule_total"] == 1)
    one_note = fe.history_template_note(one["history_facts"])
    assert "first " in one_note and "posted one" not in one_note
    assert ";" not in one_note
    for r in flagged:
        t = fe.history_template_note(r["history_facts"])
        assert len(t.split()) <= 25, t
        joined = " ".join(fe.history_fact_lines(r["history_facts"]) + [t])
        assert "posted one" not in joined.lower()
        assert "completing" not in joined.lower()
        assert "across the period" not in joined.lower()
        assert L.grounded_context(t, r, r["history_facts"])
    # filler phrasing is rejected even when the numbers are grounded
    assert not L.grounded_context(
        "U114 posted one large-variance override in September 2026, completing 6 such overrides.",
        row, facts,
    )

if __name__ == "__main__":
    import tempfile
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
