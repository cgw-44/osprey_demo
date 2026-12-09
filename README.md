# Internal Audit Agents

Two Streamlit demos of AI-assisted internal-audit agents for hospitality and franchise review. Rules-based control tests flag exceptions; an optional AI step ranks those flagged items and writes a one-sentence reason; the output is a lead sheet and an Excel workpaper for a reviewer. Each agent can run on demand or on a schedule (for example, monthly).

**All data is synthetic.** There is no real guest, employee, franchisee, property, or client information. The sample data carries history so the context notes have patterns to report: six months of rate overrides (including repeat after-hours and large-discount users and a property hotspot) and twelve months of franchise royalty filings (including a recurring revenue mismatch, a recurring royalty-rate mismatch, and chronically late filers).

## Live demos

- [Rate-Override Audit Agent](https://osprey-demo.streamlit.app/) — re-tests hotel front-desk rate overrides against control rules (after-hours postings, large concessions, missing approvals, concentrated user activity) and prepares a ranked lead sheet.
- [Royalty Audit Agent](https://royalty-audit-demo.streamlit.app/) — compares franchisee-reported revenue and royalties with central reservation system (CRS) figures and the contract master, and flags fee exceptions for review.
- AI Use-Case Inventory & Risk Tiering (`ai_inventory_demo/app.py`) — a synthetic inventory of AI use cases with a transparent, rules-based risk tier, review cadence, and control gaps mapped to NIST AI RMF and COBIT. See `ai_inventory_demo/README.md`.

## Stack

Python, pandas, Streamlit, Altair, openpyxl, and the Grok API via an OpenAI-compatible endpoint. A production rollout in a Microsoft environment would typically run the same AI step through Azure OpenAI or Copilot Studio inside the customer's own tenant.

## What's in this repository

- Rate-override agent at the repository root (`app.py`, `flag_exceptions.py`, `generate_data.py`, `llm_rank.py`, `rules.json`).
- Royalty agent in `royalty_demo/` (`app.py`, `run_agent.py`, and the same pattern of generator, rules, and AI client). See `royalty_demo/README.md` for that agent's control tests and scheduling notes.

## How to run locally

Python 3.10+ (`python`, or `py` on Windows if `python` is not on PATH).

```bash
python -m pip install -r requirements.txt

# Rate-Override Audit Agent (from the repository root)
python generate_data.py
python flag_exceptions.py
python llm_rank.py --mock-llm          # demo notes, no API key needed
# python llm_rank.py                   # live AI call if XAI_API_KEY is set
streamlit run app.py

# Royalty Audit Agent
cd royalty_demo
python generate_data.py
python run_agent.py --mock-llm
# from the repository root:
streamlit run royalty_demo/app.py
```

Dark theme comes from `.streamlit/config.toml` at the repository root; start Streamlit from that root so both apps pick it up. If the synthetic source files are missing, each app regenerates them and re-runs the rules before rendering.

## Optional secrets

Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` for local use, or paste the same keys into Streamlit Community Cloud app secrets. Use one secret set per Cloud app. Do not commit `secrets.toml` or `.env`.

| Name | Purpose |
| --- | --- |
| `APP_PASSWORD` | Enables the password gate. If unset, the app opens with the gate skipped. |
| `XAI_API_KEY` | Enables the live AI ranking step. If unset, the app uses labelled demo notes (or keeps the last saved live notes when you re-run with AI off). |
| `XAI_MODEL` | Optional model id (default is set in `llm_rank.py`). |
| `AI_MODEL_LABEL` | Optional viewer-facing label on the AI Results card (`AI-generated · <label>`). Not taken from `XAI_MODEL`. |
| `LIVE_AI_SESSION_LIMIT` | Max live AI runs per browser session in the app (default 2). |
| `LIVE_AI_DAILY_LIMIT` | Max live AI runs per app per day (default 20). Tracked in a local `logs/` counter, which is gitignored. |

The live-AI caps apply only to the Streamlit apps' **Live AI model** mode. When a limit is reached, the app skips the API call, keeps the most recent saved AI results, and shows a short status message. **Demo notes** and **Off** are unaffected. The command-line scripts (`llm_rank.py`, `run_agent.py`) do not use these caps.

The AI step only ranks and explains rows the rules have already flagged; it does not change which items appear on the lead sheet.

### Reason notes (grounding check)

The ranking step's one-sentence `ai_note` (the **Reason** line) is grounding-checked against the rules that actually fired and the key row facts the model may cite. A note that mentions a condition whose rule did not fire (for example "after hours" when the after-hours rule was not triggered), cites a number not in those facts, or is empty, multi-line, or overly long is rejected. One rewrite is attempted; if that still fails, the note is replaced with an `[AUTO]` sentence built from the fired rules. The retry is part of the same Live AI run and does not take another cap slot. The check is non-blocking and is logged under `reason_check` in the existing run log. Checks: `python -m pytest tests/test_reason_rate.py tests/test_reason_royalty.py` (pytest is only needed for the checks, not the apps).

### Context notes (second AI use)

A second, lighter AI call writes a one-sentence `context_note` for each flagged item, shown as a **Context:** line in the detail window's AI Results card and summarised by a **Context** badge column in the ranked table (`Repeat`, `Top quartile` / `Bottom quartile`; hover the header for the definitions). The facts behind each note are computed in plain Python from the synthetic data (stored as JSON in the lead sheet's `history_facts` column, not in the Excel workpaper): how often the user, franchise or property was flagged, repeats of the same exception type, and standing against the rest of the portfolio. The model only words those facts; a note that cites a number not in them is rejected. If the call fails or AI is off, the saved note is kept, or a sentence built from the same facts is used. Demo mode writes a `[DEMO]`-tagged sample, and regenerating the data clears the notes. The step is logged with the ranking step and counts as part of the same Live AI run for the caps below. Checks: `python -m pytest tests/test_context_rate.py tests/test_context_royalty.py` (pytest is only needed for the checks, not the apps).
