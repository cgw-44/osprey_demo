"""Presenter help text for the AI use-case inventory app.

Every tooltip, column-header help, one-sentence section description and explainer in the app reads
from this file, so the wording can be edited here without touching the app code. Keep entries short
and plain-English. Streamlit renders help= text as markdown; the ⓘ hover icons use a plain-text
HTML title attribute. Lean beats exhaustive: tooltips are kept for jargon only (autonomy, impact,
sensitivity, materiality, tier and score, NIST mapping, control codes, overdue).
"""

from __future__ import annotations

# ---------------------------------------------------------------------------------------------
# One-sentence description under each major section or area
# ---------------------------------------------------------------------------------------------
SECTION_NOTES = {
    "metrics": (
        "Headline view of the AI estate: how many use cases there are, how many are High or Critical risk, "
        "how many lack an owner, how many reviews are overdue, and how many expected controls are missing."
    ),
    "tier_chart": (
        "How the use cases split across the four calculated risk tiers; the more to the right, the more "
        "controls and the more frequent review we expect."
    ),
    "gap_chart": (
        "Which expected controls are missing most often across the inventory; each bar counts the use cases "
        "where that control is expected but not recorded."
    ),
    "inventory": (
        "One row per AI use case, highest risk first; use the filters to narrow it, and click anywhere "
        "on a row to open its drill-down page."
    ),
    "export": (
        "The download contains the filtered rows only, with the calculated tier, score, review due date, "
        "overdue flag and missing controls added as workpaper columns."
    ),
    "detail": (
        "The full record of the selected use case: what it does, how its risk tier was calculated, and which "
        "expected controls are in place or missing."
    ),
    "controls": (
        "The controls an auditor would expect for this tier, grouped by the four NIST AI RMF functions; "
        "IN PLACE means it is listed in Current Controls, GAP means it is expected but not listed."
    ),
}

# ---------------------------------------------------------------------------------------------
# Headline metrics (hover on the metric's ⓘ). Percentages are of all use cases, not the filtered view.
# ---------------------------------------------------------------------------------------------
METRIC_HELP = {
    "total": "Every AI use case on the inventory. The percentages on this row use this count as their base.",
    "high_critical": (
        "Share of all use cases whose calculated risk tier is High or Critical. Here {n} of {total}. "
        "The tier comes from the four-factor score plus two override rules (see How the tiering works)."
    ),
    "no_owner": (
        "Share of all use cases with a blank Owner field. Here {n} of {total}. "
        "No named owner means nobody is accountable for the risks or reviews, and it counts as a control gap."
    ),
    "overdue": (
        "Share of all use cases whose review is overdue as of {as_of}. Here {n} of {total}. "
        "Overdue means the as-of date is later than the last review plus the tier's cadence "
        "(Critical 90 days, High 180, Medium and Low 365), or there is no review on record."
    ),
    "gaps": (
        "Missing expected controls, added up across all use cases. A control gap is an expected control for the "
        "use case's tier that is not listed in its Current Controls. One use case can have several gaps."
    ),
}

# ---------------------------------------------------------------------------------------------
# Jargon tooltips: inventory table column headers and record fields in the detail view
# ---------------------------------------------------------------------------------------------
JARGON_HELP = {
    "Risk tier": (
        "Calculated in code, not entered: Low, Medium, High or Critical. The total score maps to a base tier "
        "(0-5 Low, 6-7 Medium, 8-9 High, 10+ Critical), then two override rules apply: Autonomous + Direct + "
        "High materiality = Critical; Restricted data raises one level."
    ),
    "Score": (
        "Sum of the four factor points: Autonomy (1-3) + Customer/franchisee impact (0-2) + Materiality (1-3) "
        "+ Data sensitivity (0-3). Range 2 to 11."
    ),
    "Autonomy": (
        "How much the AI acts on its own. "
        "Human-in-loop (1 pt): a person reviews and decides; the AI only assists, e.g. an email draft the sender edits. "
        "Assisted (2 pts): the AI recommends or prepares an output that a person accepts or changes before it takes effect. "
        "Autonomous (3 pts): the AI acts without a person approving each output, e.g. pushing nightly prices to the booking system."
    ),
    "Impact": (
        "How directly the AI's output reaches guests or franchisees. "
        "None (0 pts): internal only, e.g. finance close commentary. "
        "Indirect (1 pt): shapes internal work that affects them, e.g. staffing or summaries used by property teams. "
        "Direct (2 pts): the output reaches them or changes what they get or pay, e.g. a guest chatbot or room pricing."
    ),
    "Materiality": (
        "How much a wrong or harmful output could matter to the business: money, financial reporting, legal or "
        "regulatory exposure, reputation. Low = 1, Medium = 2, High = 3 points. About consequence, not usage volume."
    ),
    "Data sensitivity": (
        "Sensitivity of the data the AI reads or produces. "
        "Public (0 pts): already public, e.g. online guest reviews. "
        "Internal (1 pt): internal business information, e.g. policy documents, staffing rosters. "
        "Confidential (2 pts): sensitive business information, e.g. financials, contracts, reservation records. "
        "Restricted-PII/PCI (3 pts): guest or employee personal data, or payment card data covered by PCI DSS; "
        "raises the tier one level."
    ),
    "Review status": (
        "Where the use case is in governance review (entered, not calculated). "
        "Approved: reviewed and signed off. In review: under way. Not reviewed: not started. "
        "Remediation: reviewed and gaps are being fixed. Separate from Overdue, which is based on dates."
    ),
    "Next due": (
        "Last reviewed plus the review cadence for the final tier: Critical 90 days, High 180, Medium and Low 365."
    ),
    "Overdue": (
        "Overdue when the as-of date is later than Next due, or when there is no review on record. "
        "A review due exactly on the as-of date is still current."
    ),
    "Control gaps": (
        "Number of expected controls for this use case that are not in place. Expected controls depend on the tier, "
        "plus a privacy assessment for Confidential or Restricted data and AI disclosure for Direct impact."
    ),
    "NIST AI RMF mapping": (
        "The NIST AI RMF subcategories most relevant to this use case, recorded by the reviewer "
        "(e.g. MAP 1.1 = context is established and understood, including legal and regulatory requirements). "
        "A reference note, not a score or compliance rating."
    ),
}

# Record fields in the detail view: label shown -> key in JARGON_HELP (jargon only).
RECORD_FIELD_HELP = {
    "Data sensitivity": "Data sensitivity",
    "Autonomy": "Autonomy",
    "Customer / franchisee impact": "Impact",
    "Materiality": "Materiality",
    "NIST AI RMF mapping": "NIST AI RMF mapping",
    "Review status": "Review status",
    "Review cadence": "Overdue",
}

# ---------------------------------------------------------------------------------------------
# Detail view
# ---------------------------------------------------------------------------------------------
TIER_BREAKDOWN_HELP = (
    "How the tier was reached: each factor's value and points, the total, and the base tier the total maps to. "
    "Notes under the table say whether an override rule changed it. The final tier decides the expected controls "
    "and the review cadence."
)

GAPS_CALLOUT_HELP = (
    "The expected controls that are missing for this use case, with their NIST AI RMF and COBIT references: "
    "the points to raise with the owner."
)

# ---------------------------------------------------------------------------------------------
# Charts (ⓘ on the chart heading)
# ---------------------------------------------------------------------------------------------
TIER_CHART_HELP = (
    "Number of use cases in each calculated risk tier, across the whole inventory (filters do not change it). "
    "The tier comes from the four-factor score plus the override rules; see How the tiering works."
)

GAP_CHART_HELP = (
    "Each bar is one control; its length is the number of use cases where that control is expected but missing "
    "from Current Controls. Colour shows the NIST AI RMF function. Expected controls are set by tier (higher tiers "
    "expect more), plus a privacy assessment for Confidential or Restricted data and AI disclosure for Direct impact. "
    "Named accountable owner is counted from the Owner field."
)

# ---------------------------------------------------------------------------------------------
# Sidebar and export
# ---------------------------------------------------------------------------------------------
AS_OF_HELP = (
    "The date the review status is measured against: Next due dates, the Overdue flag and the Overdue review metric "
    "all use it. Defaults to 2026-12-09 (the demo date); move it forward to see which reviews become overdue next."
)

EXPORT_HELP = (
    "Downloads the filtered inventory as a CSV workpaper (ai_use_case_inventory_<as-of date>.csv). "
    "Every inventory field, plus calculated columns: risk_tier, risk_score, base_tier, tier_adjustments "
    "(override rules applied), review_cadence_days, next_review_due, overdue_flag, expected_controls (count), "
    "control_gap_count and control_gaps (names of the missing controls)."
)

# ---------------------------------------------------------------------------------------------
# Framework explainers (popover)
# ---------------------------------------------------------------------------------------------
NIST_INTRO = (
    "**NIST AI RMF** is the AI Risk Management Framework from the US National Institute of Standards and "
    "Technology (version 1.0, 2023): voluntary guidance for managing AI risk, organized into four functions. "
    "Subcategories such as GOVERN 1.6 are numbered items inside a function."
)

NIST_FUNCTIONS = {
    "Govern": "Sets the culture, policies, roles and accountability for managing AI risk across the organization.",
    "Map": "Understands the context and intended use of a specific AI system and identifies its potential impacts.",
    "Measure": "Tests, evaluates and tracks AI risks and trustworthiness (accuracy, fairness, robustness, monitoring).",
    "Manage": "Prioritizes and acts on the risks, including incidents, response and ongoing monitoring.",
}

COBIT_INTRO = (
    "**COBIT** is ISACA's framework for the governance and management of enterprise IT (COBIT 2019). Each objective "
    "has a code and a name; the letters are the domain:"
)

COBIT_DOMAINS = {
    "EDM": "Evaluate, Direct and Monitor (governance)",
    "APO": "Align, Plan and Organize",
    "BAI": "Build, Acquire and Implement",
    "DSS": "Deliver, Service and Support",
    "MEA": "Monitor, Evaluate and Assess",
}

# Names of the COBIT 2019 objectives referenced by the control library.
COBIT_OBJECTIVES = {
    "APO01": "Managed I&T Management Framework",
    "APO08": "Managed Relationships",
    "APO10": "Managed Vendors",
    "APO12": "Managed Risk",
    "BAI03": "Managed Solutions Identification and Build",
    "BAI06": "Managed IT Changes",
    "BAI09": "Managed Assets",
    "DSS02": "Managed Service Requests and Incidents",
    "DSS06": "Managed Business Process Controls",
    "MEA01": "Managed Performance and Conformance Monitoring",
    "MEA02": "Managed System of Internal Control",
    "MEA04": "Managed Assurance",
}

MAPPING_NOTE = (
    "Mappings between controls, NIST AI RMF subcategories and COBIT objectives are illustrative, "
    "for discussion rather than a compliance determination."
)

# ---------------------------------------------------------------------------------------------
# Synthetic data note under the inventory
# ---------------------------------------------------------------------------------------------
SYNTHETIC_DATA_NOTE = (
    "This inventory is synthetic: {n} made-up AI use cases, owners and control records, written to show a spread of "
    "tiers and gaps; no real organization, guest, employee or franchisee is represented. A real AI use-case "
    "inventory (or AI register) is the organization's central list of the AI systems it builds, buys or uses, with "
    "each one's owner, purpose, data, vendor, risk rating and review history. It usually lives in a GRC or "
    "risk-management tool, an IT asset or service-management system (for example a ServiceNow-style CMDB), or a "
    "maintained spreadsheet, and is typically owned by the AI governance, risk or compliance function, with internal "
    "audit using it to plan and scope reviews."
)

OTHER_CONTROLS_HELP = (
    "Controls listed in Current Controls that are not part of the expected set for this tier, either because "
    "they are specific to the use case (e.g. rate guardrails) or only expected at a higher tier. "
    "They are noted as extra controls in place and are not counted as gaps."
)

WHERE_FOUND_HELP = (
    "Illustrative sources for a real rollout: how this use case would be discovered, where its inventory "
    "record would live and who owns it, and where evidence for its controls would come from. "
    "The demo data is synthetic."
)
