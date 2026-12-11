"""Presenter help text for the audit-agent health monitor.

Every tooltip, one-sentence section description and explainer in the app reads from this file, so the
wording can be edited here without touching the app code. Keep entries short and plain-English.
Streamlit renders help= text as markdown; the hover icons use a plain-text HTML title attribute.
"""

from __future__ import annotations

SECTION_NOTES = {
    "metrics": (
        "Headline view of the last two weeks: open alerts, how many are at the Alert level, how many "
        "scheduled runs happened, and how many changes still lack approval or a re-test."
    ),
    "status": (
        "One tile per audit agent with its overall status, driven only by the rules below; the buttons open "
        "the demo for that agent."
    ),
    "scorecard": (
        "Each rule against each agent, showing the worst alert from the last two weeks (or an open change "
        "finding); Healthy means nothing was found."
    ),
    "runs": (
        "One block per agent per day, showing whether the scheduled run happened, started late, failed or "
        "never ran."
    ),
    "flag_chart": (
        "How many of the records an agent processed it flagged each day, against a shaded band of normal "
        "built from the earlier weeks; dots outside the band are drift."
    ),
    "dismiss_chart": (
        "The share of flagged items that reviewers dismissed as not a real issue, over a rolling 14 days, "
        "with each agent's earlier baseline dashed."
    ),
    "recon_chart": (
        "How far each run's processed dollars were from the source system's control total; a run that "
        "reconciles shows no bar."
    ),
    "alerts": (
        "Every finding from the six rules in date order within the filters; click anywhere on a row to open "
        "its drill-down page."
    ),
    "export": "The download contains the filtered alerts with their rule, level, thresholds and evidence references.",
    "detail": (
        "The full finding: what the rule saw, what it expected, the evidence behind it, and what an auditor "
        "would do next."
    ),
    "evidence": "The records behind this finding; shaded cells are the values that triggered the rule.",
    "followup": "Suggested next steps for a reviewer; the monitor only raises the flag, a person decides what it means.",
    "change_log": (
        "Every model, prompt, threshold and reference-data change to the agents, with who made it, who "
        "approved it, whether it was re-tested, and what happened to the flag rate afterwards."
    ),
    "raw": "The synthetic files the monitor reads, exactly as loaded, with cells that triggered a rule shaded.",
    "evidence_link": (
        "This monitor is the ongoing-monitoring evidence for the audit agents' Monitoring and drift threshold and "
        "Periodic re-review controls in the AI Use-Case Inventory."
    ),
}

METRIC_HELP = {
    "alerts": "Alerts and Watch items that ended in the last {days} days, plus change-control findings that are still open. Here {n}.",
    "alert_level": "Open findings at the Alert level (the most serious). Here {n}.",
    "runs": "Scheduled runs that started on time in the last {days} days, out of the runs the schedule expects ({total} across both agents).",
    "changes": (
        "Changes with no recorded approval, or not re-tested within {grace} days. These stay open until the "
        "approval or re-test is recorded."
    ),
    "validation": "Sampled AI findings that failed the output checks in the last {days} days, out of the sample checked.",
}

STATUS_HELP = {
    "Healthy": "No findings in the last {days} days and no open change-control findings.",
    "Watch": "At least one finding worth a look, but none at the Alert level.",
    "Alert": "At least one serious finding: a missed or failed run, a reconciliation break, a fabricated reference, an unapproved change, or a large drift.",
}

TILE_HELP = {
    "on_schedule": "Runs that started within 60 minutes of their scheduled time, out of the runs the schedule expects, over the last {days} days.",
    "flag_rate": "Exceptions flagged divided by records processed over the last {days} days. The baseline is the agent's own trailing 28-day average, lagged one week.",
    "dismiss": "Share of reviewed flags that reviewers dismissed over the last 14 days, against the baseline of the earlier 45 days.",
}

JARGON_HELP = {
    "Level": "Alert is serious and needs follow-up; Watch is worth a look. A rule that finds nothing is Healthy and is not listed.",
    "Rule": "Which of the six monitoring rules produced the finding (MON-01 to MON-06). See How the checks work.",
    "Finding": "One line on what the rule saw. Click the row for the evidence.",
    "Window": "Open means the finding falls in the status window (the last 14 days) or is a change-control finding still waiting for an approval or re-test.",
    "Retest": "Re-test means re-running the agent against known cases after a change, to prove it still catches what it should.",
    "Control finding": "What change control found for this change: approval and re-test evidence.",
}

TERMS = {
    "Baseline band": "The shaded range of normal for the daily flag rate: the average of the earlier four weeks, plus or minus three standard deviations. The baseline is lagged by a week so a lasting shift cannot hide inside its own baseline.",
    "Reconciliation": "Checking that what the agent processed ties back to a control total from the source system, in records and in dollars.",
    "Dismiss rate": "Of the flagged items reviewers have decided, the share they dismissed as not an issue. A rising rate usually means more false positives or less trust in the output.",
    "Disposition": "A reviewer's decision on a flagged item: confirmed (a real issue) or dismissed.",
    "Re-test": "Re-running the agent against known cases after a model, prompt or threshold change, to prove it still behaves as intended.",
    "Fabricated reference": "An AI finding that names a record that does not exist in the source system.",
}

HOW_IT_WORKS = (
    "The monitor reads the agents' run log, change log and a sample of their AI-written findings, and applies six "
    "plain rules. Nothing is judged by a model, so the same data always gives the same alerts, and nobody has to "
    "explain a second AI."
)

FOLLOW_UP = {
    "MON-01": [
        "Confirm with IT why the run did not start or finish and whether the scheduler or the source feed was at fault.",
        "Re-run the agent for the missed day, or document why that day was not tested.",
        "Check whether anything posted that day went unmonitored and review it manually if so.",
    ],
    "MON-02": [
        "Ask for the source system's control total for the day and trace the records or dollars that did not arrive.",
        "Re-run the extract and confirm the totals tie before relying on that day's results.",
        "Treat a day that did not reconcile as untested until it does.",
    ],
    "MON-03": [
        "Compare the change log for the same dates: a threshold, rule or data change usually explains a lasting shift.",
        "For a zero-flag day, check the feed and the processed-versus-source volume before concluding the day was clean.",
        "Look at reviewer outcomes for the same days to see whether the extra or missing flags were real.",
    ],
    "MON-04": [
        "Pull the full AI finding and the source record, and confirm the difference by hand.",
        "Make sure no reviewer or report relied on the wrong reference or figure; correct it if so.",
        "If failures repeat, check the prompt and model version change history and raise it with the agent owner.",
    ],
    "MON-05": [
        "Sample the dismissed flags and ask reviewers why: false positives, a data change, or lost confidence.",
        "Compare the dates with the change log to see whether a threshold or prompt change started the trend.",
        "If the rules are over-flagging, retune with approval and re-test; if reviewers are not engaging, escalate.",
    ],
    "MON-06": [
        "Obtain the approval record, or have the approver confirm it, and document the gap if there is none.",
        "Re-test the agent against known cases and keep the result with the change record.",
        "Review the run results since the change; a flag-rate or dismiss-rate shift may be its effect.",
    ],
}

DATASET_NOTES = {
    "Run log": (
        "The real-world source is the scheduler and run history of the audit agents (for example an orchestration tool "
        "or job log), joined to the reviewers' case-management system for the confirmed and dismissed counts, and to "
        "the source systems' control totals for reconciliation. This synthetic version has {rows:,} runs across "
        "{agents} agents from {start} through {end}, with scheduled and actual times, source and processed record and "
        "dollar totals, exceptions flagged, AI findings and how many failed validation, reviewer outcomes, and the "
        "rule, prompt and model versions in force. Volumes are illustrative of a full franchise estate and are larger "
        "than the small sample files in the other demos. The data includes illustrative synthetic exceptions for the six rules to "
        "find: a missed run, a late run, totals that do not reconcile, a feed outage, a flag-rate jump, fabricated AI "
        "references, and a rising dismiss rate."
    ),
    "Change log": (
        "The real-world source is the change-management or ticketing system (for example a service-desk or DevOps "
        "board) plus the agents' source repository, where each model, prompt or threshold change should have an "
        "approver and a re-test record. This synthetic version has {rows:,} changes from {start} through {end}; one "
        "was made with no approval, one was approved but never re-tested, and one has a re-test still scheduled."
    ),
    "AI output validation sample": (
        "The real-world source is the agents' output store: each finding the AI wrote, with the record it cites and "
        "the dollar figure it quotes, which the monitor checks against the source system. This synthetic version has "
        "{rows:,} sampled findings from {start} through {end}: every finding that failed a check plus a small random "
        "sample of passing ones. {fails} fail a check (a record ID that does not exist, a dollar figure that does not "
        "match, or a format problem)."
    ),
    "Source reference": (
        "The real-world source is the property-management system and the franchise reporting system the agents read. "
        "The monitor looks each cited record ID up here to confirm it exists and to compare dollar figures. This "
        "synthetic version holds {rows:,} records, the ones the sampled findings cite; a record ID that is not in this "
        "list is one the source system does not have."
    ),
}
SYNTHETIC_DATA_NOTE = "All run, change and finding data in this app is synthetic; no client data and no AI service is used."
