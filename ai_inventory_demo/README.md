# AI Use-Case Inventory & Risk Tiering

A Streamlit demo of the inventory an internal-audit team would build to understand where AI is used, how risky each use case is, and which expected controls are missing. It is the third app in this repository, next to the rate-override and royalty audit agents.

**All data is synthetic.** There are 16 sample use cases (guest chatbot, demand forecasting, finance-close copilot, knowledge search, franchisee dashboard summaries, email drafting, dynamic pricing, review sentiment, resume screening, fraud detection, contract extraction, call-center summarization, housekeeping scheduling, invoice coding, and the rate-override and royalty audit agents themselves). **No AI model or external service is called**; every result is calculated by plain rules in `inventory_logic.py`.

## Run it

```bash
python -m pip install -r requirements.txt     # from the repository root
streamlit run ai_inventory_demo/app.py        # from the repository root (picks up the dark theme)
```

Streamlit Community Cloud entrypoint: `ai_inventory_demo/app.py` (it uses the root `requirements.txt`, as the royalty app does).

## How the tiering works

Each use case is scored on four factors:

| Factor | Scale |
| --- | --- |
| Autonomy | Human-in-loop 1, Assisted 2, Autonomous 3 |
| Customer / franchisee impact | None 0, Indirect 1, Direct 2 |
| Materiality | Low 1, Medium 2, High 3 |
| Data sensitivity | Public 0, Internal 1, Confidential 2, Restricted (PII/PCI) 3 |

The total (2 to 11) gives the base tier: 0-5 Low, 6-7 Medium, 8-9 High, 10+ Critical. Two overrides then apply:

1. Autonomous + Direct impact + High materiality is always **Critical**.
2. Restricted (PII/PCI) data raises the tier one level (Critical is the ceiling).

`tier(row)` in `inventory_logic.py` returns the tier, the score, and a per-factor breakdown; the detail view shows it.

**Review cadence** depends on the final tier: Critical 90 days, High 180, Medium and Low 365. A use case never reviewed counts as overdue. The as-of date defaults to 2026-12-09 and can be changed in the sidebar.

## Expected controls and gaps

`inventory_logic.CONTROL_LIBRARY` holds 13 expected controls (human review checkpoint, model inventory registration, bias and accuracy testing, monitoring and drift threshold, incident response, vendor assessment, privacy impact assessment, change management, and others). Each has a NIST AI RMF subcategory and a COBIT objective, and is grouped under Govern, Map, Measure or Manage. Higher tiers expect more controls; Confidential or Restricted data adds the privacy assessment, and Direct impact adds AI disclosure and human escalation. A **gap** is an expected control that is not listed in the use case's Current Controls (the owner control is judged from the Owner field). The mappings are illustrative, for discussion rather than a compliance determination.

## What the app shows

- Metrics: total use cases, % High/Critical, % without owner, % overdue review, open control gaps.
- Charts: risk tier distribution and control gaps by control (colored by NIST function).
- Filterable inventory (tier, autonomy, impact, review status, owner, overdue) with color-coded tiers; tick a row, or use the picker, for the full record, tier breakdown and controls by NIST function.
- CSV export of the filtered inventory with the calculated tier, score, overdue flag and gaps (`ai_use_case_inventory_<as-of date>.csv`).

## Password

The same gate as the other apps: if `APP_PASSWORD` is set in Streamlit secrets the app asks for it; if it is not set (for example a local run) the app opens directly. Set the password only in the Community Cloud app secrets, never in the repository. See `.streamlit/secrets.toml.example`.

## Files

- `app.py` Streamlit view
- `inventory_logic.py` tiering, cadence and control-gap rules (no Streamlit dependency)
- `ai_inventory.csv` synthetic inventory (the risk tier is calculated, not stored)
- `../tests/test_ai_inventory.py` unit tests
