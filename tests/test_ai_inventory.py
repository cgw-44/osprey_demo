"""Tests for the AI use-case inventory tiering, review cadence and control gaps."""

import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai_inventory_demo"))

import inventory_logic as L  # noqa: E402

AS_OF = date(2026, 12, 9)


def row(autonomy="Human-in-loop", impact="None", materiality="Low", sens="Public", **extra):
    base = {
        "autonomy": autonomy,
        "impact": impact,
        "materiality": materiality,
        "data_sensitivity": sens,
        "owner": "A. Owner",
        "current_controls": "",
    }
    base.update(extra)
    return base


def test_critical_override_even_when_score_is_only_high():
    r = L.tier(row("Autonomous", "Direct", "High", "Internal"))
    assert r.score == 9 and r.base_tier == "High"
    assert r.tier == "Critical"
    assert any("always Critical" in n for n in r.adjustments)


def test_restricted_data_bumps_one_level():
    plain = L.tier(row("Human-in-loop", "Indirect", "Medium", "Confidential"))  # 1+1+2+2 = 6
    assert plain.tier == "Medium"
    restricted = L.tier(row("Human-in-loop", "Indirect", "Medium", "Restricted-PII/PCI"))  # 1+1+2+3 = 7
    assert restricted.base_tier == "Medium" and restricted.tier == "High"


def test_restricted_bump_is_capped_at_critical():
    r = L.tier(row("Autonomous", "Direct", "High", "Restricted-PII/PCI"))
    assert r.tier == "Critical"


def test_low_case_and_breakdown():
    r = L.tier(row("Human-in-loop", "None", "Low", "Internal"))
    assert (r.score, r.tier) == (3, "Low")
    assert [f["points"] for f in r.factors] == [1, 0, 1, 1]
    assert [f["factor"] for f in r.factors][0] == "Autonomy"


def test_score_cutoffs():
    assert [L.base_tier_for(s) for s in (2, 5, 6, 7, 8, 9, 10, 11)] == [
        "Low", "Low", "Medium", "Medium", "High", "High", "Critical", "Critical",
    ]


def test_unknown_value_raises():
    with pytest.raises(ValueError):
        L.tier(row(autonomy="Sometimes"))


def test_overdue_by_tier_cadence():
    # Critical 90 days: reviewed 100 days ago is overdue; High 180 days: same date is current.
    last = "2026-08-31"  # 100 days before 2026-12-09
    assert L.is_overdue(last, "Critical", AS_OF) is True
    assert L.is_overdue(last, "High", AS_OF) is False
    assert L.is_overdue("2025-12-09", "Medium", AS_OF) is False  # exactly 365 days: due today, not overdue
    assert L.is_overdue("2025-12-08", "Low", AS_OF) is True


def test_never_reviewed_is_overdue():
    rev = L.review_status("", "Low", AS_OF)
    assert rev["overdue"] and rev["never_reviewed"] and rev["next_due"] is None


def test_days_overdue_and_next_due():
    rev = L.review_status("2026-08-20", "Critical", AS_OF)
    assert rev["next_due"] == date(2026, 11, 18) and rev["days_overdue"] == 21


def test_control_gaps_and_owner_control():
    r = row("Autonomous", "Direct", "High", "Confidential", owner="", current_controls="Model inventory registration")
    names = {c["name"]: c["present"] for c in L.control_status(r, "Critical")}
    assert names["Model inventory registration"] is True
    assert names["Named accountable owner"] is False  # judged from the Owner field
    assert names["Data privacy impact assessment"] is False  # Confidential data adds it
    assert names["AI disclosure and human escalation"] is False  # Direct impact adds it
    assert "Independent model validation" in names  # Critical only


def test_inventory_csv_expected_shape():
    df = L.enrich(pd.read_csv(Path(L.__file__).with_name("ai_inventory.csv"), keep_default_na=False), AS_OF)
    assert len(df) == 16
    assert df["risk_tier"].value_counts().to_dict() == {"High": 5, "Medium": 5, "Critical": 3, "Low": 3}
    assert (df["owner"].str.strip() == "").sum() == 2
    assert int(df["overdue"].sum()) == 5
    assert "risk_tier" not in pd.read_csv(Path(L.__file__).with_name("ai_inventory.csv")).columns  # tier is calculated


def _inventory():
    return L.enrich(pd.read_csv(Path(L.__file__).with_name("ai_inventory.csv"), keep_default_na=False), AS_OF)


def test_ai007_rate_guardrails_and_human_review_gap():
    df = _inventory()
    rec = df[df["use_case_id"] == "AI-007"].iloc[0]
    assert "Rate guardrails (floor/ceiling)" in rec["current_controls"]
    assert "Human review checkpoint" not in rec["current_controls"]
    assert rec["control_gap_count"] == 7
    assert "Human review checkpoint" in rec["control_gaps"]
    assert int(df["control_gap_count"].sum()) == 53


def test_other_controls_outside_expected_set():
    df = _inventory()
    rec = df[df["use_case_id"] == "AI-007"].iloc[0]
    assert L.other_controls(rec, rec["risk_tier"]) == ["Rate guardrails (floor/ceiling)"]
    # a library control that is not expected at a Low tier is also reported as an extra control
    low = row("Human-in-loop", "None", "Low", "Internal", current_controls="Human review checkpoint; Bias and accuracy testing")
    assert L.other_controls(low, "Low") == ["Bias and accuracy testing"]


def test_every_use_case_has_where_found_text():
    import where_found

    ids = pd.read_csv(Path(L.__file__).with_name("ai_inventory.csv"), keep_default_na=False)["use_case_id"].tolist()
    assert len(ids) == 16
    for uid in ids:
        info = where_found.WHERE_FOUND.get(uid)
        assert info, f"{uid} has no 'Where you'd find it' text"
        for key in ("discovery", "record", "evidence"):
            assert info.get(key, "").strip(), f"{uid} missing {key}"
    banned = ("osprey", "grok", "xai", "azure")
    for uid, info in where_found.WHERE_FOUND.items():
        text = " ".join(info.values()).lower()
        assert not any(b in text for b in banned), uid


def test_audit_agents_are_in_the_inventory_with_monitoring_controls():
    df = _inventory().set_index("use_case_id")
    a15, a16 = df.loc["AI-015"], df.loc["AI-016"]
    assert (a15["risk_score"], a15["risk_tier"]) == (7, "Medium")
    assert (a16["risk_score"], a16["risk_tier"]) == (8, "High")
    for rec in (a15, a16):
        assert "Internal Audit" in rec["owner"]
        assert not rec["overdue"]
        assert "Monitoring and drift threshold" in rec["current_controls"]
        assert "Periodic re-review" in rec["current_controls"]
    assert a15["control_gaps"] == "Data privacy impact assessment"
    assert a16["control_gaps"] == "Vendor / third-party assessment; Impact assessment"


def test_audit_agent_where_found_points_to_the_health_monitor():
    import where_found

    for uid in ("AI-015", "AI-016"):
        assert "Audit Agent Health Monitor" in where_found.WHERE_FOUND[uid]["evidence"]
