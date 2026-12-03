# Project Osprey — Rate Override Exception Demo

Synthetic hospitality (hotel front-desk) rate-override monitoring prototype for an internal-audit walkthrough. Some overrides are legitimate commercial decisions; others combine control gaps that can lead to revenue leakage (after-hours postings, large concessions, missing approvals, concentrated user activity).

**All data in this folder is synthetic.** There is no real guest, employee, or client information.

A Microsoft shop would typically run the optional LLM ranking step via **Azure OpenAI** or **Copilot Studio** inside their tenant. This demo calls the public xAI Grok API when a key is provided, and otherwise uses a clearly labelled mock so the rest of the pipeline still runs.

This folder is prepared for a Streamlit Community Cloud deploy (so a reviewer can open the app remotely) but it has **not** been initialized as a git repo, pushed, or deployed yet.

## Files

| File | Purpose |
| --- | --- |
| `generate_data.py` | Seeded generator → `rate_overrides.csv` (~400 rows) and `planted_answer_key.csv` |
| `rules.json` | Config-driven rules: names, descriptions, point weights, thresholds |
| `flag_exceptions.py` | Scores every row, writes `lead_sheet.csv`, `lead_sheet.xlsx` (or `control_test.md`), and a rules log |
| `llm_rank.py` | Optional LLM ranking/summary on the **already-flagged** subset only |
| `app.py` | Streamlit review app (summary, rules chart, filters, drill-down, LLM toggle, downloads) |
| `rate_overrides.csv` | Synthetic population (no planted-flag column) |
| `planted_answer_key.csv` | Answer key of planted high-risk and medium-risk decoy IDs (reviewer use) |
| `lead_sheet.csv` / `lead_sheet.xlsx` | Ranked exceptions plus a Control Test workpaper sheet |
| `requirements.txt` | Streamlit, pandas, openpyxl |
| `.streamlit/secrets.toml.example` | Example secrets (copy, do not commit real values) |
| `.gitignore` | Ignores `secrets.toml`, `logs/`, `__pycache__`, `.env` |
| `logs/` | Created at runtime (`rules_run_*.json`, `llm_run_*.json` with prompt + raw response) |

The lead sheet is not produced from POS voids data; that data set is out of scope for this folder.

## How to run

Use Python 3.10+ (`python` or, on Windows, `py` if `python` is not on PATH).

```bash
cd C:\Users\garre\dev\Osprey\demo
python -m pip install -r requirements.txt

python generate_data.py
python flag_exceptions.py
python llm_rank.py --mock-llm          # demo notes, no API key needed
# python llm_rank.py                   # real Grok call if XAI_API_KEY is set; otherwise skips
# python llm_rank.py --no-llm          # leave LLM columns blank

streamlit run app.py
```

On Streamlit Community Cloud, set `APP_PASSWORD` in the app secrets. The local app skips the password gate (with a visible note) when that secret is absent. The hosted LLM step defaults to **mock** unless `XAI_API_KEY` is also in `st.secrets`.

If `rate_overrides.csv` is missing, the app regenerates the synthetic population and re-runs the rules before rendering.

## Rules (weights and thresholds)

Configured in `rules.json` (edit there; do not hard-code new cutoffs in the app).

| ID | Rule | Threshold | Points |
| --- | --- | --- | --- |
| R01_AFTER_HOURS | After-hours / Overnight shift | Hour &lt; 06:00 or ≥ 22:00, or Overnight | 3 |
| R02_LARGE_VARIANCE | Large rate variance | `variance_pct` ≥ 35 | 4 |
| R03_MODERATE_VARIANCE | Moderate rate variance | `variance_pct` ≥ 20 (does not stack with R02) | 2 |
| R04_MISSING_APPROVAL | Missing approval | `approval_recorded` = N | 4 |
| R05_ELEVATED_USER_VOLUME | Elevated 7-day user volume | `user_overrides_last_7_days` ≥ 10 | 3 |

A row is written to the lead sheet when `risk_score` ≥ **6**. Tier is **High** at **11+**, otherwise **Medium**. Cash variance (`original_rate - override_rate`) is included alongside percent variance. Each exception records the rule IDs that fired and a readable reasons string.

## Optional LLM step

- Endpoint: `https://api.x.ai/v1` (OpenAI-compatible chat completions)
- Key: environment variable `XAI_API_KEY` (or Streamlit secret of the same name). Never hard-coded.
- Model: `XAI_MODEL` (default `grok-4.7`, configurable)
- Logs the exact prompt and raw response under `logs/`. The key is never printed or written to the log.
- `--mock-llm` writes deterministic notes prefixed with `[MOCK]`.
- `--no-llm` skips the step. If the key is missing or the API fails in the default (`auto`) mode, the lead sheet is still produced and LLM columns stay blank.

## Hosted deploy (prepared, not executed)

The app is deploy-ready for Streamlit Community Cloud:

1. Publish this folder as a GitHub repo (not done here).
2. Create a Community Cloud app pointed at `app.py`.
3. In app secrets, set `APP_PASSWORD` (required for the gate) and optionally `XAI_API_KEY` / `XAI_MODEL`.

Do not commit `.streamlit/secrets.toml` or `.env`.
