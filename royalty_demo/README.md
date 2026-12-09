# Royalty Exception Audit Agent (demo)

A second demo in this repository: **franchise fee / royalty calculation exception monitoring** for the
corporate internal-audit team of a pure franchisor. **All data is synthetic** — no real brand, property,
franchisee, or client data.

## What the "audit agent" is

In the practical internal-audit sense, an *audit agent* is a **re-runnable routine** that:

1. **pulls the data** — franchisee-reported revenue and royalty paid, central reservation system (CRS)
   revenue and room nights, and the contract master (royalty %, marketing fee %, exclusions, ramp-up terms);
2. **applies the control tests** in `rules.json` (transparent point-weighted rules, each hit explained);
3. **optionally calls an LLM** to rank the flagged items and write a one-sentence summary — the step is
   optional and non-blocking (if there is no key or the API fails, previous AI notes are kept);
4. **produces a lead sheet** (`lead_sheet.csv` and an Excel workpaper with a Control Test sheet); and
5. **hands it to a reviewer** (the Streamlit view, or the files).

It can be **run on demand** or **scheduled** (for example monthly, right after the due date).

## Files

| File | Purpose |
| --- | --- |
| `generate_data.py` | Seeded generator for the three extracts plus `planted_answer_key.csv` |
| `franchisee_reported_revenue.csv` | Reported room revenue, room nights, royalty paid, marketing fee paid, submission date (a missing submission is a property-period with no row here) |
| `crs_revenue.csv` | CRS room revenue and room nights per property-period |
| `contract_master.csv` | Royalty rate, marketing fee %, long-stay exclusion, ramp-up discount and end period, effective dates |
| `planted_answer_key.csv` | Reviewer-only list of planted anomalies, decoys, and correctly handled contract terms |
| `rules.json` | Rule names, descriptions, point weights, thresholds, severity, and which cells each rule highlights |
| `run_agent.py` | **Agent entrypoint**: rules pipeline, scoring, lead sheet, Excel workpaper, logging |
| `llm_rank.py` | Optional AI ranking / summary on flagged items only (prompt and raw response logged) |
| `app.py` | Streamlit view for screen-sharing |
| `lead_sheet.csv`, `lead_sheet.xlsx`, `run_meta.json` | Latest agent output |
| `logs/` | Created at run time: `rules_run_*.json` (thresholds, counts in/out, rule hit counts) and `llm_run_*.json` (exact prompt and raw response) — git-ignored |

## Control tests (rules.json)

| ID | Test | Threshold | Points |
| --- | --- | --- | --- |
| R01 | Reported vs CRS revenue mismatch (large) | >= 10% either direction | 5 |
| R02 | Reported vs CRS revenue mismatch (moderate; does not stack with R01) | >= 5% | 2 |
| R03 | Royalty paid vs contract rate x reported revenue, after exclusions and ramp-up discount | >= 2% and >= $25 | 5 |
| R04 | Missing submission past the due date (15th of the following month) | CRS shows activity | 9 |
| R05 | Spike / drop vs the property's own prior-3-period median | >= 40% | 5 |
| R06 | Late submission | > 5 days after due date | 2 |
| R07 | Marketing fee vs contract % | >= 2% and >= $10 | 3 |
| R08 | Reported vs CRS room nights | >= 10% | 2 |

An item reaches the lead sheet at **risk_score >= 5**; **High** at **9+**, otherwise Medium. The lead sheet is
ranked by score, then by `est_royalty_exposure` (contract-rate royalty on CRS revenue minus royalty paid).
Single low-weight signals (a late filing, a small marketing-fee shortfall) intentionally stay off the sheet.

## How to run on demand

Requires Python 3.10+. The generator, rules, and LLM client use only the standard library; the Excel
workpaper and the app need `pandas`, `openpyxl`, and `streamlit` (see the repository `requirements.txt`).

```bash
python -m pip install -r requirements.txt   # from the repository root

cd royalty_demo
python generate_data.py                     # seeded, writes the extracts and answer key
python run_agent.py --mock-llm              # rules + deterministic [DEMO] notes (no key needed)
python run_agent.py --no-llm                # rules only
python run_agent.py                         # live AI call if XAI_API_KEY is set, otherwise skipped
python run_agent.py --period 2026-10        # test one month only (history still uses prior months)

# from the repository root:
streamlit run royalty_demo/app.py
```

The app has a **Run audit agent** button (period scope and AI ranking mode in the sidebar), ranked exceptions with
trigger-cell highlighting (deep red = high-weight rule, gold = moderate; contrasting text), a drill-down, a
**Raw data** tab (merged view with an `on_lead_sheet` marker, plus each source extract), and downloads. Set `APP_PASSWORD` in Streamlit secrets to enable the password gate; without it the gate is skipped silently. The hosted app caps live AI calls (default 2 per browser session and 20 per day, overridable with `LIVE_AI_SESSION_LIMIT` and `LIVE_AI_DAILY_LIMIT`); when a limit is reached, saved AI notes are kept.

### Optional LLM step

- Endpoint and default model are defined in `llm_rank.py` (OpenAI-compatible); key from `XAI_API_KEY`
  (environment or Streamlit secrets, never hard-coded or logged); override the model with `XAI_MODEL`.
- Optional `AI_MODEL_LABEL` (environment or Streamlit secrets): a short viewer-facing name shown on the AI Results card as `AI-generated · <label>`. If unset, the card shows only `AI-generated`. This is not taken from `XAI_MODEL`.
- `--mock-llm` writes clearly labelled `[DEMO]` notes; `--no-llm` skips; with no key the default skips.
- A Microsoft shop would run this same step through **Azure OpenAI or Copilot Studio inside their own tenant**.
- The ranking step's `ai_note` (the **Reason** line) is grounding-checked against the fired rules and the key row facts. A note that mentions a condition whose rule did not fire, cites a number not in those facts, or is empty, multi-line, or overly long is rejected. One rewrite is attempted; a still-bad note falls back to an `[AUTO]` sentence built from the fired rules. The retry is part of the same Live AI run (no extra cap slot), is non-blocking, and is logged under `reason_check`. Checks: `python -m pytest tests/test_reason_rate.py tests/test_reason_royalty.py`.
- A second, lighter call writes a one-sentence `context_note` for each flagged item (shown as **Context:** in the AI Results card, with a **Context** badge column in the table: `Repeat`, `Bottom quartile`). The facts are computed in Python (stored as JSON in the lead sheet's `history_facts` column, not in the Excel workpaper): how many of the last 6 months the franchise was flagged for the same exception, its on-time-submission and revenue-variance standing against the portfolio. The model only words those facts; a note citing a number not in them is rejected, and a failed call falls back to a sentence built from the same facts (or keeps the saved note). `--mock-llm` writes a `[DEMO]` sample; regenerating the data clears it. Same live-AI run and cap as the ranking step.

## How it would be scheduled monthly

The agent is a single command, so any scheduler can run it after each period closes (due date is the 15th):

- **cron (Linux):** `0 6 16 * * cd /opt/royalty_demo && python run_agent.py --period $(date -d 'last month' +\%Y-\%m) --mock-llm`
- **Windows Task Scheduler:** monthly trigger on the 16th running `python run_agent.py --period <prior month>`.
- **Microsoft shop:** an **Azure Function** (timer trigger) or **Power Automate** scheduled flow that pulls
  the PMS/CRS and franchise-accounting extracts, runs `run_agent.py`, calls Azure OpenAI for the ranking step,
  drops `lead_sheet.xlsx` in a SharePoint or Teams audit folder, and notifies the reviewer.

In production the three CSV extracts would be replaced by queries against the CRS, the royalty billing
system, and the contract master; the rules, scoring, logging, and lead-sheet steps stay the same.
