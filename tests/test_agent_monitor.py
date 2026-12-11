"""Tests for the audit-agent health monitor: the six rules, the planted issues, and the app."""

import importlib.util
import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

APP_DIR = Path(__file__).resolve().parents[1] / "agent_monitor_demo"
sys.path.insert(0, str(APP_DIR))

import monitor_logic as L  # noqa: E402

AS_OF = date(2026, 12, 9)
T = L.THRESHOLDS


def read_csv(name: str) -> pd.DataFrame:
    return pd.read_csv(APP_DIR / name, keep_default_na=False, dtype=str)


@pytest.fixture(scope="module")
def data():
    return {
        "runs": L.prepare_runs(read_csv("run_log.csv")),
        "changes": L.prepare_changes(read_csv("change_log.csv")),
        "val": read_csv("ai_output_validation.csv"),
        "ref": read_csv("source_reference.csv"),
        "planted": read_csv("planted_issues.csv"),
    }


@pytest.fixture(scope="module")
def res(data):
    return L.evaluate(data["runs"], data["changes"], data["val"], data["ref"], AS_OF)


def run_row(agent=L.RATE, d="2026-11-01", status="Completed", delay=3, src=100, proc=100, src_d=10000.0, proc_d=10000.0,
            flags=4, conf=2, dis=1, fail=0, sched="02:00"):
    day = pd.Timestamp(d)
    sched_dt = pd.Timestamp(f"{d} {sched}")
    return {
        "run_id": f"X-{agent[:2]}-{day:%m%d}", "agent": agent, "run_date": d, "scheduled_time": f"{d} {sched}",
        "start_time": (sched_dt + pd.Timedelta(minutes=delay)).strftime("%Y-%m-%d %H:%M"),
        "end_time": (sched_dt + pd.Timedelta(minutes=delay + 8)).strftime("%Y-%m-%d %H:%M"), "status": status,
        "source_records": src, "records_processed": proc, "source_dollars": src_d, "processed_dollars": proc_d,
        "exceptions_flagged": flags, "ai_findings_generated": flags, "ai_findings_failed_validation": fail,
        "reviewer_confirmed": conf, "reviewer_dismissed": dis, "reviewer_pending": 0,
        "rule_version": "v1", "prompt_version": "p1", "model_version": "m1", "run_note": "",
    }


def runs_frame(rows):
    return L.prepare_runs(pd.DataFrame(rows).astype(str))


# ---------------------------------------------------------------------------------------------
# MON-01 completeness
# ---------------------------------------------------------------------------------------------
def test_missing_failed_and_late_runs():
    rows = [run_row(d="2026-11-01"), run_row(d="2026-11-03"),  # 11-02 has no row
            run_row(d="2026-11-04", status="Failed"),
            run_row(d="2026-11-05", delay=T["late_watch_min"] + 1),
            run_row(d="2026-11-06", delay=T["late_alert_min"] + 1),
            run_row(d="2026-11-07", delay=T["late_watch_min"])]  # exactly at the limit is fine
    f = pd.DataFrame(L.check_completeness(runs_frame(rows), date(2026, 11, 7)))
    f = f[f["agent"] == L.RATE]
    by_day = {r["start_date"].strftime("%m-%d"): (r["level"], r["kind"]) for _, r in f.iterrows()}
    assert by_day["11-02"] == ("Alert", "missed")
    assert by_day["11-04"] == ("Alert", "failed")
    assert by_day["11-05"] == ("Watch", "late")
    assert by_day["11-06"] == ("Alert", "late")
    assert "11-07" not in by_day and "11-01" not in by_day


# ---------------------------------------------------------------------------------------------
# MON-02 reconciliation
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("proc,proc_d,expected", [
    (100, 10000.0, "Healthy"),
    (100, 9995.0, "Healthy"),     # 0.05% of dollars is inside tolerance
    (100, 9980.0, "Watch"),       # 0.20% off
    (99, 10000.0, "Healthy"),     # 1 of 100 records short is exactly 1%, not more than 1%
    (98, 10000.0, "Alert"),       # 2% of records short
    (100, 9800.0, "Alert"),       # 2% of dollars off
])
def test_reconciliation_levels(proc, proc_d, expected):
    rec = L.reconciliation_table(runs_frame([run_row(proc=proc, proc_d=proc_d)]))
    level = rec.iloc[0]["recon_level"]
    if proc == 99:
        assert level == "Watch"  # any record gap is at least Watch (1% is not above the Alert limit)
    else:
        assert level == expected


def test_failed_runs_are_not_reconciled():
    rec = L.reconciliation_table(runs_frame([run_row(status="Failed", proc=0, proc_d=0.0)]))
    assert rec.empty


# ---------------------------------------------------------------------------------------------
# MON-03 flag-rate drift
# ---------------------------------------------------------------------------------------------
def drift_rows(n_days=60, base_flags=4, overrides=None):
    overrides = overrides or {}
    rows = []
    for i in range(n_days):
        d = (pd.Timestamp("2026-09-01") + pd.Timedelta(days=i)).strftime("%Y-%m-%d")
        flags = overrides.get(i, base_flags + (i % 3 - 1))   # 3, 4, 5 flags of 100 records: a steady 3-5% rate
        rows.append(run_row(d=d, flags=flags))
    return rows


def test_spike_needs_two_days_but_zero_flags_alerts_alone():
    rows = drift_rows(overrides={50: 7})                       # a lone day just outside the 3-sigma band is noise
    s = L.drift_series(runs_frame(rows))
    assert (s[s["agent"] == L.RATE]["breach"] == "").all()
    rows = drift_rows(overrides={50: 7, 51: 7})                # two days in a row is a Watch
    findings = L.check_drift(L.drift_series(runs_frame(rows)))
    assert [(f["kind"], f["level"]) for f in findings] == [("spike", "Watch")]
    rows = drift_rows(overrides={50: 25})                      # a lone day far outside (beyond 5 sigma) still alerts
    findings = L.check_drift(L.drift_series(runs_frame(rows)))
    assert [(f["kind"], f["level"]) for f in findings] == [("spike", "Alert")]
    rows = drift_rows(overrides={50: 25, 51: 24, 52: 26})      # three days in a row
    s = L.drift_series(runs_frame(rows))
    s = s[s["agent"] == L.RATE]
    assert set(s[s["breach"] != ""]["run_date"].dt.day) == {21, 22, 23}
    findings = L.check_drift(L.drift_series(runs_frame(rows)))
    assert len(findings) == 1 and findings[0]["level"] == "Alert" and findings[0]["kind"] == "spike"
    rows = drift_rows(overrides={50: 0})
    findings = L.check_drift(L.drift_series(runs_frame(rows)))
    assert [(f["kind"], f["level"]) for f in findings] == [("zero", "Alert")]


def test_baseline_is_lagged_and_needs_history():
    s = L.drift_series(runs_frame(drift_rows(n_days=30)))
    s = s[s["agent"] == L.RATE].set_index("run_date")
    # The baseline window ends drift_lag_days before the day and needs drift_min_days of history,
    # so the first baseline appears on day index lag + min_days - 1 (today is never part of its own baseline).
    first = s["base_mean"].notna().to_numpy().argmax()
    assert first == T["drift_lag_days"] + T["drift_min_days"] - 1


def test_days_that_did_not_reconcile_are_kept_out_of_the_baseline():
    rows = drift_rows()
    rows[20] = run_row(d=rows[20]["run_date"], src=100, proc=20, flags=0)   # feed outage day
    s = L.drift_series(runs_frame(rows))
    s = s[s["agent"] == L.RATE].set_index("run_date")
    after = s.loc["2026-09-30":]
    assert after["base_mean"].min() > 0.03   # a zero-rate outage day does not drag the baseline down


# ---------------------------------------------------------------------------------------------
# MON-04 AI output validation
# ---------------------------------------------------------------------------------------------
def finding(**kw):
    base = {"finding_id": "F-1", "run_id": "R1", "agent": L.RATE, "run_date": "2026-11-01", "rule_code": "R01_AFTER_HOURS",
            "cited_record_id": "OV1", "cited_amount": "50.00", "narrative": "n", "recommended_action": "Ask for the folio."}
    base.update(kw)
    return base


REF = pd.DataFrame([{"record_id": "OV1", "agent": L.RATE, "source_amount": "50.00", "source_note": ""},
                    {"record_id": "OV2", "agent": L.RATE, "source_amount": "80.00", "source_note": ""}])


@pytest.mark.parametrize("kw,result,level", [
    ({}, "Pass", None),
    ({"cited_record_id": "OV9"}, "Fail: ID not found", "Alert"),
    ({"cited_amount": "50.40"}, "Pass", None),                       # inside the 0.50 tolerance
    ({"cited_amount": "52.00"}, "Fail: amount mismatch", "Alert"),
    ({"recommended_action": ""}, "Fail: format", "Watch"),
    ({"rule_code": "R09_MADE_UP"}, "Fail: format", "Watch"),
    ({"rule_code": "R01_REVENUE_MISMATCH_LARGE"}, "Fail: format", "Watch"),   # a royalty code is not valid for the rate agent
])
def test_ai_output_checks(kw, result, level):
    checked = L.validate_findings(pd.DataFrame([finding(**kw)]), REF)
    assert checked.iloc[0]["result"] == result
    out = L.check_validation(checked)
    if level is None:
        assert out == []
    else:
        assert [f["level"] for f in out] == [level]


def test_id_lookup_is_per_agent():
    checked = L.validate_findings(pd.DataFrame([finding(agent=L.ROYALTY, rule_code="R04_MISSING_SUBMISSION")]), REF)
    assert checked.iloc[0]["result"] == "Fail: ID not found"


# ---------------------------------------------------------------------------------------------
# MON-05 dismiss rate
# ---------------------------------------------------------------------------------------------
def dismiss_rows(base_dis=1, recent_dis=None, n_days=75, recent_from=61):
    rows = []
    for i in range(n_days):
        d = (pd.Timestamp("2026-09-01") + pd.Timedelta(days=i)).strftime("%Y-%m-%d")
        dis = recent_dis if (recent_dis is not None and i >= recent_from) else base_dis
        rows.append(run_row(d=d, flags=4, conf=4 - dis, dis=dis))
    return rows


def test_dismiss_levels_and_minimum_sample():
    flat = L.dismiss_series(runs_frame(dismiss_rows()))
    assert (flat["level"] == "").all()
    up = L.dismiss_series(runs_frame(dismiss_rows(recent_dis=2)))       # 25% -> 50% is +25 points: Watch
    last = up[(up["agent"] == L.RATE)].iloc[-1]
    assert last["level"] == "Watch" and round(last["delta_pts"]) == 25
    big = L.dismiss_series(runs_frame(dismiss_rows(recent_dis=3)))      # 25% -> 75% is +50 points: Alert
    assert big[(big["agent"] == L.RATE)].iloc[-1]["level"] == "Alert"
    thin = L.dismiss_series(runs_frame(dismiss_rows(n_days=20)))
    assert thin["delta_pts"].isna().all()                               # too little history to call a trend


# ---------------------------------------------------------------------------------------------
# MON-06 change control
# ---------------------------------------------------------------------------------------------
def change(**kw):
    base = {"change_id": "C-1", "agent": L.RATE, "change_date": "2026-11-17", "change_type": "Threshold", "description": "d",
            "version_from": "v1", "version_to": "v2", "changed_by": "Dev", "approved_by": "Approver", "approval_date": "2026-11-16",
            "retest_status": "Complete", "retest_date": "2026-11-18"}
    base.update(kw)
    return base


def prep_changes(*rows):
    return L.prepare_changes(pd.DataFrame(rows))


def test_change_control_findings():
    clean = L.check_changes(prep_changes(change()), AS_OF)
    assert clean == []
    unapproved = L.check_changes(prep_changes(change(approved_by="", approval_date="")), AS_OF)
    assert [(f["level"], f["kind"]) for f in unapproved] == [("Alert", "unapproved")]
    stale = L.check_changes(prep_changes(change(retest_status="Not performed", retest_date="")), AS_OF)
    assert [(f["level"], f["kind"]) for f in stale] == [("Alert", "no_retest")]
    fresh = L.check_changes(prep_changes(change(change_date="2026-12-01", retest_status="Scheduled")), AS_OF)
    assert [(f["level"], f["kind"]) for f in fresh] == [("Watch", "retest_pending")]
    edge = L.check_changes(prep_changes(change(change_date="2026-11-25", retest_status="Scheduled")), AS_OF)   # day 14: still in grace
    assert [f["level"] for f in edge] == ["Watch"]
    both = L.check_changes(prep_changes(change(approved_by="", retest_status="Not performed")), AS_OF)
    assert len(both) == 2
    future = L.check_changes(prep_changes(change(change_date="2026-12-20")), AS_OF)
    assert future == []


# ---------------------------------------------------------------------------------------------
# Whole data set: planted issues, status, consistency
# ---------------------------------------------------------------------------------------------
def test_every_planted_issue_is_caught_by_its_rule(data, res):
    alerts = res.alerts
    for _, p in data["planted"].iterrows():
        day = pd.Timestamp(p["date"])
        rules = re.findall(r"MON-0\d", p["expected_rule"])
        levels = p["expected_level"].split("/")
        for rule in rules:
            hit = alerts[(alerts["agent"] == p["agent"]) & (alerts["rule_id"] == rule)
                         & (alerts["end_date"] >= day) & (alerts["start_date"] - day <= pd.Timedelta(days=30))]
            assert len(hit), f"{p['issue_id']} ({p['issue']}) was not caught by {rule}"
            if len(levels) == 1:
                assert (hit["level"] == levels[0]).any(), f"{p['issue_id']}: expected {levels[0]}, got {list(hit['level'])}"


def test_no_alerts_on_clean_days(res):
    quiet = res.alerts[(res.alerts["end_date"] < "2026-10-03")]
    assert quiet.empty   # nothing is planted before the first missed run on Oct 3


def test_overall_status_at_default_date(res):
    assert res.status == {L.RATE: "Alert", L.ROYALTY: "Watch"}
    assert res.scorecard.loc["MON-01"].tolist() == ["Healthy", "Healthy"]
    assert res.scorecard.loc["MON-06", L.RATE] == "Alert"
    assert res.scorecard.loc["MON-06", L.ROYALTY] == "Watch"


def test_status_follows_the_as_of_date(data):
    early = L.evaluate(data["runs"], data["changes"], data["val"], data["ref"], date(2026, 9, 30))
    assert early.status == {L.RATE: "Healthy", L.ROYALTY: "Healthy"} and early.alerts.empty
    mid = L.evaluate(data["runs"], data["changes"], data["val"], data["ref"], date(2026, 10, 5))
    assert mid.status[L.RATE] == "Alert"          # the missed run on Oct 3 and the unapproved Oct 8 change is still in the future
    assert (mid.alerts["end_date"] <= pd.Timestamp("2026-10-05")).all()


def test_run_log_totals_and_validation_sample_agree(data, res):
    runs, val = data["runs"], res.validation
    assert runs["run_date"].nunique() == 90 and runs["run_date"].max() == pd.Timestamp(AS_OF)
    fails = val[val["result"] != "Pass"].groupby("run_id").size()
    logged = runs.set_index("run_id")["ai_findings_failed_validation"]
    logged = logged[logged > 0]
    assert fails.to_dict() == logged.astype(int).to_dict()
    assert (runs["reviewer_confirmed"] + runs["reviewer_dismissed"] + runs["reviewer_pending"] == runs["exceptions_flagged"]).all()


def test_trigger_cells_mark_the_planted_run_log_cells(data, res):
    frame = res.runs.copy()
    marks = L.trigger_cells(frame, res.alerts)
    row = frame.index[frame["run_id"] == "RO-20261021"][0]
    assert marks.at[row, "records_processed"] == "Alert"
    late = frame.index[frame["run_id"] == "RO-20261114"][0]
    assert marks.at[late, "start_time"] == "Alert"
    assert marks.at[late, "status"] == ""          # a late run completed fine: only its start time is shaded
    failed = frame.index[frame["run_id"] == "RY-20261019"][0]
    assert marks.at[failed, "status"] == "Alert" and marks.at[failed, "start_time"] == ""
    assert marks.at[frame.index[frame["run_id"] == "RO-20261201"][0], "records_processed"] == ""


def test_data_generator_is_seeded_and_matches_the_committed_files():
    spec = importlib.util.spec_from_file_location("agent_monitor_generate_data", APP_DIR / "generate_data.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    runs = gen.build_runs()
    assert runs == gen.build_runs()
    assert len(runs) == len(read_csv("run_log.csv"))
    assert [r["run_id"] for r in runs] == read_csv("run_log.csv")["run_id"].tolist()
    assert gen.build_changes() and len(gen.build_changes()) == len(read_csv("change_log.csv"))


# ---------------------------------------------------------------------------------------------
# Hygiene: wording and secrets
# ---------------------------------------------------------------------------------------------
VIEWER_FILES = ["app.py", "help_text.py", "monitor_logic.py", "run_log.csv", "change_log.csv", "ai_output_validation.csv",
                "source_reference.csv"]


@pytest.mark.parametrize("name", VIEWER_FILES)
def test_no_forbidden_words_in_viewer_facing_text(name):
    text = (APP_DIR / name).read_text(encoding="utf-8")
    text = re.sub(r"https://[a-z0-9\-]+\.streamlit\.app/?", "", text)   # the sister-app URLs cannot avoid their names
    for word in ["osprey", "grok", "xai", "x api", "azure"]:
        assert word not in text.lower(), f"{word!r} found in {name}"


def test_secrets_stay_out_of_the_repo_folder():
    example = (APP_DIR / ".streamlit" / "secrets.toml.example").read_text()
    assert "change-me" in example
    for p in APP_DIR.rglob("*"):
        if p.is_file() and p.suffix in {".py", ".md", ".toml", ".example", ".csv"} and ".pytest_cache" not in str(p):
            text = p.read_text(encoding="utf-8", errors="ignore")
            assert not re.search(r"xai-[A-Za-z0-9]{20,}", text), f"possible API key in {p.name}"


# ---------------------------------------------------------------------------------------------
# App smoke tests
# ---------------------------------------------------------------------------------------------
def test_app_loads_and_links_to_the_other_demos():
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=90).run()
    assert not at.exception
    assert len(at.tabs) == 3
    urls = {b.proto.url for b in at.get("link_button")}
    assert urls == {"https://osprey-demo.streamlit.app/", "https://royalty-audit-demo.streamlit.app/",
                    "https://ai-risk-inventory-demo.streamlit.app/"}


def test_every_drilldown_page_renders(res):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    at = AppTest.from_file(str(APP_DIR / "app.py"), default_timeout=90).run()
    for alert_id in res.alerts["alert_id"]:
        at.session_state["drilldown_id"] = alert_id
        at.run()
        assert not at.exception, alert_id
        labels = [b.label for b in at.button]
        assert "\u2190 Back to dashboard" in labels, alert_id
    at.button(key="back_to_dashboard").click().run()
    assert not at.exception and len(at.tabs) == 3


# ---------------------------------------------------------------------------------------------
# Chart tooltips: a hover must never show a raw null
# ---------------------------------------------------------------------------------------------
import math  # noqa: E402

import monitor_charts as C  # noqa: E402


def _tooltip_checks(spec: dict, datasets: dict, parent_data=None, path="chart") -> list[tuple[str, int]]:
    """Walk a Vega-Lite spec; for each layer with a tooltip, assert every tooltip field is present and
    non-null on every row of that layer's data. Returns (layer path, rows checked) for each tooltip layer."""
    found = []
    data = spec.get("data", parent_data)
    enc = spec.get("encoding", {}) if isinstance(spec.get("mark"), (str, dict)) else {}
    if "mark" in spec:
        assert "tooltip" in enc, f"{path}: layer has no tooltip setting, so the default tooltip would list raw data fields"
    tips = enc.get("tooltip")
    if isinstance(tips, dict) and "value" in tips:
        tips = None  # tooltip explicitly switched off for this layer
    if tips:
        tips = tips if isinstance(tips, list) else [tips]
        rows = datasets[data["name"]] if "name" in data else data["values"]
        for t in tips:
            field = t["field"]
            for i, row in enumerate(rows):
                assert field in row, f"{path}: tooltip field {field!r} missing from row {i}"
                v = row[field]
                bad = v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and v.strip().lower() in {"", "nan", "none", "null", "nat"})
                assert not bad, f"{path}: tooltip field {field!r} is {v!r} on row {i}"
        found.append((path, len(rows)))
    for key in ("layer", "concat", "hconcat", "vconcat"):
        for n, sub in enumerate(spec.get(key, [])):
            found += _tooltip_checks(sub, datasets, data, f"{path}.{key}[{n}]")
    return found


def _check_chart(chart, label: str) -> int:
    spec = chart.to_dict()
    found = _tooltip_checks(spec, spec.get("datasets", {}), path=label)
    return sum(1 for _, n in found if n)


@pytest.fixture(scope="module")
def tooltip_results(data):
    out = {}
    for as_of in (date(2026, 10, 5), date(2026, 11, 20), AS_OF):
        out[as_of] = L.evaluate(data["runs"], data["changes"], data["val"], data["ref"], as_of)
    return out


def test_tooltips_have_no_nulls_on_every_dashboard_chart(tooltip_results):
    checked = 0
    for as_of, r in tooltip_results.items():
        checked += _check_chart(C.runs_strip_chart(r), f"{as_of}/runs")
        checked += _check_chart(C.recon_chart(r), f"{as_of}/recon")
        for agent in L.AGENTS:
            checked += _check_chart(C.flag_chart(r, agent), f"{as_of}/flag/{agent}")
        checked += _check_chart(C.dismiss_chart(r), f"{as_of}/dismiss")
    assert checked >= 20  # guards against a vacuous pass (every chart should contribute tooltip layers)


def test_tooltips_have_no_nulls_in_early_windows_before_a_baseline_exists(res):
    """The first weeks of history have no baseline or band, the case that used to show 'null'."""
    first = pd.Timestamp(res.runs["run_date"].min())
    window = (first, first + pd.Timedelta(days=12))
    checked = 0
    for agent in L.AGENTS:
        checked += _check_chart(C.flag_chart(res, agent, window=window), f"early/flag/{agent}")
    checked += _check_chart(C.dismiss_chart(res, window=window), "early/dismiss")
    assert checked >= 2


def test_tooltips_have_no_nulls_in_drill_down_windows(res):
    last = pd.Timestamp(res.as_of)
    for agent in L.AGENTS:
        for days in (7, 21, 45):
            window = (last - pd.Timedelta(days=days), last)
            _check_chart(C.flag_chart(res, agent, window=window, height=240), f"drill/flag/{agent}/{days}")
            _check_chart(C.dismiss_chart(res, window=window, agents=[agent]), f"drill/dismiss/{agent}/{days}")


def test_tooltip_walker_catches_raw_nulls():
    """The walker itself must fail on a NaN or None tooltip value (guards the guard)."""
    import altair as alt

    nan_chart = alt.Chart(pd.DataFrame({"x": [1, 2], "v": [1.0, float("nan")]})).mark_point().encode(
        x="x:Q", y="v:Q", tooltip=[alt.Tooltip("v:Q")])
    with pytest.raises(AssertionError):
        _check_chart(nan_chart, "synthetic")
    none_chart = alt.Chart(pd.DataFrame({"x": [1, 2], "t": ["a", None]})).mark_point().encode(x="x:Q", tooltip=["t:N"])
    with pytest.raises(AssertionError):
        _check_chart(none_chart, "synthetic")
