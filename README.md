# Rate Override Exception Demo

Synthetic hospitality (hotel front-desk) rate-override monitoring prototype for an internal-audit walkthrough. Some overrides are legitimate commercial decisions; others combine control gaps that can lead to revenue leakage (after-hours postings, large concessions, missing approvals, concentrated user activity).

**All data in this folder is synthetic.** There is no real guest, employee, or client information.

A Microsoft shop would typically run the optional LLM ranking step via **Azure OpenAI** or **Copilot Studio** inside their tenant. This demo calls a hosted AI model when an API key is provided, and otherwise uses clearly labelled demo notes so the rest of the pipeline still runs.

This repository is prepared for a Streamlit Community Cloud deploy so a reviewer can open the app remotely.

## Files

| File | Purpose |
| --- | --- |
| `generate_data.py` | Seeded generator → `rate_overrides.csv` (~400 rows) and `planted_answer_key.csv` |
| `rules.json` | Config-driven rules: names, descriptions, point weights, thresholds |
| `flag_exceptions.py` | Scores every row, writes `lead_sheet.csv`, `lead_sheet.xlsx` (or `control_test.md`), and a rules log |
| `llm_rank.py` | Optional LLM ranking/summary on the **already-flagged** subset only |
| `app.py` | Streamlit review app (metrics, rules chart, ranked exceptions with click-to-open detail, AI ranking mode, downloads, raw data) |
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
# Run these commands from the repository root.
python -m pip install -r requirements.txt

python generate_data.py
python flag_exceptions.py
python llm_rank.py --mock-llm          # demo notes, no API key needed
# python llm_rank.py                   # live AI call if XAI_API_KEY is set; otherwise skips
# python llm_rank.py --no-llm          # leave AI columns blank

streamlit run app.py
```

On Streamlit Community Cloud, set `APP_PASSWORD` in the app secrets. The local app skips the password gate silently when that secret is absent. The hosted AI step defaults to **demo notes** unless `XAI_API_KEY` is also in `st.secrets`.

Dark theme and the viewer-mode toolbar come from `.streamlit/config.toml`, which Streamlit reads from the directory where `streamlit run` is started (the repository root, including on Community Cloud); it applies to both apps. Select a row in the exceptions table to open its detail dialog.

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

- Endpoint and default model: defined in `llm_rank.py` (OpenAI-compatible chat completions); override the model with `XAI_MODEL`.
- Key: environment variable `XAI_API_KEY` (or Streamlit secret of the same name). Never hard-coded.
- Optional `AI_MODEL_LABEL` (environment or Streamlit secret): a short viewer-facing name shown on the AI Results card as `AI-generated · <label>`. If unset, the card shows only `AI-generated`. This is not taken from `XAI_MODEL`.
- Logs the exact prompt and raw response under `logs/`. The key is never printed or written to the log.
- `--mock-llm` writes deterministic notes prefixed with `[DEMO]`.
- `--no-llm` skips the step. If the key is missing or the API fails in the default (`auto`) mode, the lead sheet is still produced and AI columns stay blank.

## Hosted deploy (prepared, not executed)

The app is deploy-ready for Streamlit Community Cloud:

1. Create a Community Cloud app pointed at `app.py` in this repository.
2. In app secrets, set `APP_PASSWORD` (required for the gate) and optionally `XAI_API_KEY` / `XAI_MODEL`. Optionally set `AI_MODEL_LABEL` for the viewer-facing model name on the AI Results card.

Do not commit `.streamlit/secrets.toml` or `.env`.
