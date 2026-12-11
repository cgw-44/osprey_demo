"""'Where you'd find it' text for each use case's drill-down page.

Keyed by use_case_id. Three short parts per use case:
  discovery  How you'd discover the use case in a real hotel/franchise company.
  record     Where the inventory record would live, and which function owns it.
  evidence   Where control evidence for this use case would come from.
Illustrative sources for a real rollout; the demo data itself is synthetic. Edit the wording here.
"""

from __future__ import annotations

REGISTER = "GRC tool's AI register (or a SharePoint list if there is no GRC tool)"

WHERE_FOUND: dict[str, dict[str, str]] = {
    "AI-001": {
        "discovery": "Vendor contract and spend for the chat platform; AI features switched on in the website and booking engine; app registrations for the booking integration.",
        "record": f"{REGISTER}; owned by Guest Experience with IT.",
        "evidence": "Vendor security and privacy assessments, chatbot conversation logs and escalation records, disclosure wording on the chat widget, change tickets for prompt or flow updates.",
    },
    "AI-002": {
        "discovery": "The data science or Revenue Management analytics team's model list; cloud AI service subscriptions; planning and budget tooling.",
        "record": f"{REGISTER}; owned by Revenue Management.",
        "evidence": "Forecast accuracy back-tests, model documentation, version history of model retrains, sign-off of budgets that use the forecast.",
    },
    "AI-003": {
        "discovery": "Microsoft 365 Copilot licence assignments and usage reports; finance close tools with AI features switched on.",
        "record": f"{REGISTER}; owned by Corporate Accounting.",
        "evidence": "Close checklists showing preparer and reviewer sign-off, Copilot usage logs, Purview data-access and sensitivity-label reports, journal entry review evidence.",
    },
    "AI-004": {
        "discovery": "Microsoft 365 Copilot or SharePoint search usage reports; IT service catalogue; help-desk tickets about the search tool.",
        "record": f"{REGISTER}; owned by IT Services.",
        "evidence": "Permission and access reviews for the document libraries searched, list of indexed sources, usage logs.",
    },
    "AI-005": {
        "discovery": "Franchisee reporting portal features; BI platform AI-summary features; franchise agreements or brand standards covering franchisee reporting tools.",
        "record": f"{REGISTER}; owned by Franchise Operations.",
        "evidence": "Review sign-off on summaries before release to franchisees, sample summaries checked against source figures, access logs for franchisee data.",
    },
    "AI-006": {
        "discovery": "Microsoft 365 Copilot licence and usage reports; email client add-ins approved by IT.",
        "record": f"{REGISTER}; owned by IT Services.",
        "evidence": "Copilot usage reports, Purview data loss prevention policies, acceptable-use guidance for staff.",
    },
    "AI-007": {
        "discovery": "Revenue management or pricing system contracts; AI features switched on in the CRS or PMS; brand standards for pricing tools used by franchisees; Revenue Management team interviews.",
        "record": f"{REGISTER}; owned by Revenue Management.",
        "evidence": "Change tickets in the ticketing system, monitoring alerts, the guardrail floor and ceiling settings in the pricing system, and test reports from Revenue Management analytics.",
    },
    "AI-008": {
        "discovery": "Marketing or guest-insights tool subscriptions; accounts-payable spend on review-monitoring services; department requests to IT.",
        "record": f"{REGISTER}; owned by Marketing or Guest Insights (no owner recorded in this demo).",
        "evidence": "Vendor contract and data terms, classification accuracy checks, reports sent to property managers.",
    },
    "AI-009": {
        "discovery": "Applicant tracking system (ATS) contracts and AI add-on features; HR technology vendor list; accounts-payable spend.",
        "record": f"{REGISTER}; owned by Talent Acquisition.",
        "evidence": "Bias and adverse-impact testing, privacy impact assessment, vendor assessment, recruiter review records for screened-out applicants.",
    },
    "AI-010": {
        "discovery": "Payment gateway or fraud-service contracts; chargeback management platform features; Payments and Risk team interviews.",
        "record": f"{REGISTER}; owned by Payments and Risk.",
        "evidence": "Model performance and drift monitoring, alert and case-review logs, PCI DSS compliance documentation, incident records.",
    },
    "AI-011": {
        "discovery": "Contract lifecycle management system features; legal-tech subscriptions; Legal department interviews.",
        "record": f"{REGISTER}; owned by Legal.",
        "evidence": "Extraction accuracy sampling, reviewer sign-off on extracted terms, change logs for extraction rules or prompts.",
    },
    "AI-012": {
        "discovery": "Contact-centre platform AI features; call recording and transcription vendor contracts; accounts-payable spend.",
        "record": f"{REGISTER}; owned by Guest Services or the contact-centre team (no owner recorded in this demo).",
        "evidence": "Privacy impact assessment, call-recording consent notices, vendor data-processing terms, sample summaries checked for accuracy.",
    },
    "AI-013": {
        "discovery": "Hotel operations or workforce management system features; PMS integrations; Hotel Operations team interviews.",
        "record": f"{REGISTER}; owned by Hotel Operations.",
        "evidence": "Schedule change logs, supervisor override records, monitoring of workload balance and completion times.",
    },
    "AI-014": {
        "discovery": "Accounts-payable automation or ERP AI features; vendor contracts for invoice capture; Corporate Accounting interviews.",
        "record": f"{REGISTER}; owned by Corporate Accounting.",
        "evidence": "Straight-through posting rates and exception queue logs, confidence-threshold settings, duplicate-payment checks, change tickets for coding rules.",
    },
    "AI-015": {
        "discovery": "Internal Audit's own analytics and continuous-monitoring tools; interviews with the Internal Audit team about how rate overrides are tested; audit plans and workpapers that mention an automated rate-override review.",
        "record": f"{REGISTER}; owned by Internal Audit, with IT or the audit-technology team as the builder.",
        "evidence": "The Audit Agent Health Monitor's run log, rule scorecard and alert history as the ongoing monitoring and periodic re-review evidence; reviewer dispositions on flagged exceptions; change tickets and re-test records for rule, threshold or prompt changes; the privacy impact assessment for the override and approval data, if one has been completed.",
    },
    "AI-016": {
        "discovery": "Internal Audit's own analytics and continuous-monitoring tools; interviews with the Internal Audit and franchise finance teams about how royalty filings are tested; audit plans and workpapers that mention an automated royalty review.",
        "record": f"{REGISTER}; owned by Internal Audit, with IT or the audit-technology team as the builder.",
        "evidence": "The Audit Agent Health Monitor's run log, reconciliation results, rule scorecard and alert history as the ongoing monitoring and periodic re-review evidence; reviewer dispositions on flagged exceptions; change tickets and re-test records; the privacy impact assessment for franchisee financial data; vendor or cloud AI service assessment and impact assessment, if completed.",
    },
}

PARTS = [
    ("discovery", "How you'd discover it"),
    ("record", "Where the record would live"),
    ("evidence", "Control evidence comes from"),
]
