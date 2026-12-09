"""Pure logic for the AI use-case inventory: risk tiering, review cadence, expected controls.

No Streamlit imports here so the rules can be unit-tested and reused. Everything is deterministic:
the same inventory row always produces the same tier, score, overdue flag and control gaps.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Mapping

import pandas as pd

AS_OF_DEFAULT = date(2026, 12, 9)

TIERS = ["Low", "Medium", "High", "Critical"]

# Factor scales. Each factor is scored on a small integer scale; the total drives the base tier.
AUTONOMY_POINTS = {"Human-in-loop": 1, "Assisted": 2, "Autonomous": 3}
IMPACT_POINTS = {"None": 0, "Indirect": 1, "Direct": 2}
MATERIALITY_POINTS = {"Low": 1, "Medium": 2, "High": 3}
SENSITIVITY_POINTS = {"Public": 0, "Internal": 1, "Confidential": 2, "Restricted-PII/PCI": 3}

# Total score (range 2 to 11) to base tier: the lower bound of each tier.
TIER_CUTOFFS = [("Critical", 10), ("High", 8), ("Medium", 6), ("Low", 0)]

# Review cadence in days, by final tier.
REVIEW_CADENCE_DAYS = {"Critical": 90, "High": 180, "Medium": 365, "Low": 365}

FACTOR_LABELS = {
    "autonomy": "Autonomy",
    "impact": "Customer / franchisee impact",
    "materiality": "Materiality",
    "data_sensitivity": "Data sensitivity",
}
FACTOR_SCALES = {
    "autonomy": AUTONOMY_POINTS,
    "impact": IMPACT_POINTS,
    "materiality": MATERIALITY_POINTS,
    "data_sensitivity": SENSITIVITY_POINTS,
}


@dataclass
class TierResult:
    tier: str
    score: int
    base_tier: str
    factors: list[dict[str, Any]] = field(default_factory=list)
    adjustments: list[str] = field(default_factory=list)

    @property
    def breakdown(self) -> list[dict[str, Any]]:
        return self.factors


def _clean(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _points(factor: str, value: Any) -> int:
    scale = FACTOR_SCALES[factor]
    text = _clean(value)
    if text not in scale:
        raise ValueError(f"Unknown {FACTOR_LABELS[factor]} value: {text!r} (expected one of {list(scale)})")
    return scale[text]


def base_tier_for(score: int) -> str:
    for name, floor in TIER_CUTOFFS:
        if score >= floor:
            return name
    return "Low"


def bump(tier_name: str) -> str:
    return TIERS[min(TIERS.index(tier_name) + 1, len(TIERS) - 1)]


def tier(row: Mapping[str, Any]) -> TierResult:
    """Return the risk tier for one inventory row, with a per-factor breakdown.

    1. Score four factors (autonomy 1-3, impact 0-2, materiality 1-3, data sensitivity 0-3).
    2. Map the total to a base tier: 0-5 Low, 6-7 Medium, 8-9 High, 10+ Critical.
    3. Override: Autonomous + Direct impact + High materiality is always Critical.
    4. Override: Restricted (PII/PCI) data raises the tier one level (Critical is the ceiling).
    """
    factors = []
    total = 0
    for key in FACTOR_LABELS:
        pts = _points(key, row[key])
        total += pts
        factors.append(
            {
                "factor": FACTOR_LABELS[key],
                "key": key,
                "value": _clean(row[key]),
                "points": pts,
                "max_points": max(FACTOR_SCALES[key].values()),
            }
        )
    base = base_tier_for(total)
    final = base
    notes: list[str] = []
    if (
        _clean(row["autonomy"]) == "Autonomous"
        and _clean(row["impact"]) == "Direct"
        and _clean(row["materiality"]) == "High"
    ):
        if final != "Critical":
            notes.append(f"Override: Autonomous + Direct impact + High materiality is always Critical (was {final}).")
        else:
            notes.append("Override test met: Autonomous + Direct impact + High materiality (Critical).")
        final = "Critical"
    if _clean(row["data_sensitivity"]).startswith("Restricted"):
        raised = bump(final)
        if raised != final:
            notes.append(f"Restricted data raises the tier one level ({final} to {raised}).")
        else:
            notes.append("Restricted data would raise the tier one level, but it is already Critical.")
        final = raised
    return TierResult(tier=final, score=total, base_tier=base, factors=factors, adjustments=notes)


def parse_date(value: Any) -> date | None:
    text = _clean(value)
    if not text:
        return None
    return pd.to_datetime(text).date()


def review_status(last_reviewed: Any, tier_name: str, as_of: date = AS_OF_DEFAULT) -> dict[str, Any]:
    """Review cadence check. A use case never reviewed counts as overdue."""
    cadence = REVIEW_CADENCE_DAYS[tier_name]
    last = parse_date(last_reviewed)
    if last is None:
        return {"cadence_days": cadence, "next_due": None, "overdue": True, "days_overdue": None, "never_reviewed": True}
    due = last + timedelta(days=cadence)
    overdue = as_of > due
    return {
        "cadence_days": cadence,
        "next_due": due,
        "overdue": overdue,
        "days_overdue": (as_of - due).days if overdue else 0,
        "never_reviewed": False,
    }


def is_overdue(last_reviewed: Any, tier_name: str, as_of: date = AS_OF_DEFAULT) -> bool:
    return bool(review_status(last_reviewed, tier_name, as_of)["overdue"])


# ---------------------------------------------------------------------------------------------
# Expected-control library. NIST references are to AI RMF 1.0 subcategories; COBIT references are
# to COBIT 2019 objectives. Mappings are illustrative, for discussion rather than a certification.
# ---------------------------------------------------------------------------------------------
FUNCTIONS = ["Govern", "Map", "Measure", "Manage"]

CONTROL_LIBRARY: list[dict[str, str]] = [
    {"id": "C01", "name": "Model inventory registration", "function": "Govern", "nist": "GOVERN 1.6", "cobit": "BAI09",
     "why": "Every AI use case is listed in a central inventory with an accountable owner."},
    {"id": "C02", "name": "Named accountable owner", "function": "Govern", "nist": "GOVERN 2.1", "cobit": "APO01",
     "why": "A named person is accountable for the use case, its risks and its reviews."},
    {"id": "C03", "name": "Vendor / third-party assessment", "function": "Govern", "nist": "GOVERN 6.1", "cobit": "APO10",
     "why": "Third-party models, data and services are assessed before and during use."},
    {"id": "C05", "name": "Human review checkpoint", "function": "Govern", "nist": "GOVERN 3.2", "cobit": "DSS06",
     "why": "A person reviews or can override outputs before they affect a decision."},
    {"id": "C12", "name": "Periodic re-review", "function": "Govern", "nist": "GOVERN 1.5", "cobit": "MEA02",
     "why": "The use case is re-reviewed on the cadence set by its risk tier."},
    {"id": "C04", "name": "Data privacy impact assessment", "function": "Map", "nist": "MAP 1.1", "cobit": "APO12",
     "why": "Privacy and legal obligations for the data inputs are assessed and documented."},
    {"id": "C10", "name": "Impact assessment", "function": "Map", "nist": "MAP 5.1", "cobit": "APO12",
     "why": "Likelihood and size of harm to guests, franchisees, staff and the business are documented."},
    {"id": "C13", "name": "AI disclosure and human escalation", "function": "Map", "nist": "MAP 5.2", "cobit": "APO08",
     "why": "Customers and franchisees are told when AI is involved and can reach a person."},
    {"id": "C06", "name": "Bias and accuracy testing", "function": "Measure", "nist": "MEASURE 2.5", "cobit": "BAI03",
     "why": "Accuracy, reliability and fairness are tested before release and after material changes."},
    {"id": "C07", "name": "Monitoring and drift threshold", "function": "Measure", "nist": "MEASURE 2.4", "cobit": "MEA01",
     "why": "Live performance is monitored against a defined threshold that triggers review."},
    {"id": "C14", "name": "Independent model validation", "function": "Measure", "nist": "MEASURE 1.3", "cobit": "MEA04",
     "why": "Someone outside the build team validates the model and its testing."},
    {"id": "C08", "name": "Incident response and rollback plan", "function": "Manage", "nist": "MANAGE 4.3", "cobit": "DSS02",
     "why": "There is a tested way to switch the use case off and respond to harmful output."},
    {"id": "C09", "name": "Change management", "function": "Manage", "nist": "MANAGE 4.1", "cobit": "BAI06",
     "why": "Model, prompt and data changes are approved, tested and logged."},
]
CONTROL_BY_ID = {c["id"]: c for c in CONTROL_LIBRARY}
CONTROL_BY_NAME = {c["name"]: c for c in CONTROL_LIBRARY}

BASE_CONTROLS_BY_TIER = {
    "Low": ["C01", "C02", "C05"],
    "Medium": ["C01", "C02", "C05", "C06", "C07", "C12"],
    "High": ["C01", "C02", "C05", "C06", "C07", "C12", "C03", "C08", "C09", "C10"],
    "Critical": ["C01", "C02", "C05", "C06", "C07", "C12", "C03", "C08", "C09", "C10", "C14"],
}


def expected_control_ids(row: Mapping[str, Any], tier_name: str) -> list[str]:
    """Expected controls: the tier's base set plus data- and impact-driven additions."""
    ids = list(BASE_CONTROLS_BY_TIER[tier_name])
    if _clean(row["data_sensitivity"]) in ("Confidential", "Restricted-PII/PCI"):
        ids.append("C04")
    if _clean(row["impact"]) == "Direct":
        ids.append("C13")
    order = {c["id"]: i for i, c in enumerate(CONTROL_LIBRARY)}
    return sorted(set(ids), key=order.__getitem__)


def current_control_names(row: Mapping[str, Any]) -> list[str]:
    return [part.strip() for part in _clean(row.get("current_controls", "")).split(";") if part.strip()]


def other_controls(row: Mapping[str, Any], tier_name: str) -> list[str]:
    """Controls listed in Current Controls that are not expected at this tier.

    Includes controls outside the expected-control library (e.g. "Rate guardrails (floor/ceiling)") and
    library controls that are only expected at a higher tier. They are shown as extra controls in place and
    never counted as gaps.
    """
    expected = {CONTROL_BY_ID[cid]["name"] for cid in expected_control_ids(row, tier_name)}
    return [name for name in current_control_names(row) if name not in expected]


def control_status(row: Mapping[str, Any], tier_name: str) -> list[dict[str, Any]]:
    """One record per expected control, with present = True or False.

    The accountable-owner control is judged from the Owner field, not from the controls list.
    """
    listed = set(current_control_names(row))
    has_owner = bool(_clean(row.get("owner", "")))
    out = []
    for cid in expected_control_ids(row, tier_name):
        control = CONTROL_BY_ID[cid]
        present = has_owner if cid == "C02" else control["name"] in listed
        out.append({**control, "present": present})
    return out


def enrich(df: pd.DataFrame, as_of: date = AS_OF_DEFAULT) -> pd.DataFrame:
    """Add calculated columns: tier, score, cadence, next due, overdue flag, control gaps."""
    rows = []
    for rec in df.to_dict("records"):
        result = tier(rec)
        rev = review_status(rec.get("last_reviewed"), result.tier, as_of)
        controls = control_status(rec, result.tier)
        gaps = [c for c in controls if not c["present"]]
        rows.append(
            {
                "risk_tier": result.tier,
                "risk_score": result.score,
                "base_tier": result.base_tier,
                "tier_adjustments": " ".join(result.adjustments),
                "review_cadence_days": rev["cadence_days"],
                "next_review_due": rev["next_due"].isoformat() if rev["next_due"] else "",
                "overdue": rev["overdue"],
                "days_overdue": rev["days_overdue"],
                "expected_controls": len(controls),
                "control_gap_count": len(gaps),
                "control_gaps": "; ".join(c["name"] for c in gaps),
            }
        )
    return pd.concat([df.reset_index(drop=True), pd.DataFrame(rows)], axis=1)
