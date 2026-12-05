"""The one Desk label for each konsol navigation target (Desk IA, 7 Nov 2026).

Every shipped Sidebar link and every Workspace shortcut to a DocType, Report
or Page uses exactly the label written here, filtered "waiting" shortcuts
included (their count badge says "N waiting"; Deepak Pai, 7 Nov 2026).
``konsol/tests/test_desk_navigation.py`` enforces it.

The labels are written out, not computed: ``title()`` and pluralisation get
acronyms (TB, IC, ISO, EPM), singles and uncountables wrong.

Keys are target names: a DocType's name, a Report's name, or a Page's route
name (``konsol-setup``). No DocType shares a name with a Report or Page.

Planning (Deepak Pai, 7 Nov 2026, option B on #443; rejected A, separate Budget
and Forecast rail entries; C, Forecast doctypes; D, unfiltered duplicates):
Budget Cycle and Budget Annual Input are listed three times on
the Planning sidebar. Filtered to one scenario type, a link takes its label
from ``FILTERED_LABELS``; unfiltered, it is "All ...", so strategic and
operational cycles stay reachable.
"""

LABELS = {
    # --- Close: trial balances -------------------------------------------
    "Trial Balance Upload": "Trial Balance Uploads",
    "Trial Balance Submission": "Trial Balance Submissions",
    "TB Exception": "TB Exceptions",
    # --- Close: rates ----------------------------------------------------
    "Historical Equity Rate": "Historical Equity Rates",
    "Rate Sheet": "Rate Sheets",
    "Rate Set": "Rate Sets",
    # --- Close: intercompany ---------------------------------------------
    "IC Balance": "IC Balances",
    # --- Close: adjustments ----------------------------------------------
    "Consolidation Journal": "Consolidation Journals",
    "Business Combination": "Business Combinations",
    "Business Disposal": "Business Disposals",
    # --- Close: review (reports, then doctypes) --------------------------
    "Period Close": "Period Close",
    "Close Assertions": "Close Assertions",
    "Consolidated Statement": "Consolidated Statement",
    "Consolidation Worksheet": "Consolidation Worksheet",
    "Statement Drill": "Statement Drill",
    "Statement Commentary": "Statement Commentaries",
    "Assertion Run": "Assertion Runs",
    "Period Status": "Period Statuses",
    "Close Event": "Close Events",
    # --- Close home and My Work ------------------------------------------
    "My Work": "My Work",
    # --- Planning (#443) ---------------------------------------------------
    # Unfiltered, these lists hold every scenario type: budget, forecast,
    # strategic and operational. Filtered links use FILTERED_LABELS below.
    "Budget Cycle": "All Cycles",
    "Budget Entry": "All Entries",
    "Budget Annual Input": "All Annual Inputs",
    # konsol#348 S5 K13: the group's declared budget per year (BUD-4-2)
    "Approved Budget": "Approved Budgets",
    # konsol#348 S6 KA1 (S6-Q1 b): the forecast scenario's declared current round per year
    "Current Forecast": "Current Forecasts",
    # konsol#348 S6 KA9 (QB10 b, S6-Q9 a): is every period of a round's horizon approved?
    "Forecast Horizon Coverage": "Forecast Horizon Coverage",
    "Forecast Accuracy": "Forecast Accuracy",   # konsol#348 S6 KC3
    "Scenario": "Scenarios",
    "Spread Profile": "Spread Profiles",
    "Budget Layer": "Budget Layers",
    "Budget Upload": "Budget Uploads",
    # --- Planning: allocation (konsol#269 K11) -----------------------------
    "Cost Allocation Driver": "Drivers",
    "Cost Allocation Statistic": "Statistics",
    "Cost Allocation Rule Set": "Rule Sets",
    "Cost Allocation Run": "Runs",
    "Cost Allocation Result": "Cost Allocation Result",   # konsol#269 option E, stage A
    "Allocated Profit and Loss": "Allocated Profit and Loss",   # konsol#269 option E, stage B
    "Group Allocated Profit and Loss": "Group Allocated Profit and Loss",   # konsol#269 option E, final stage
    # --- Structure: group ------------------------------------------------
    "Entity": "Entities",
    "Consolidation Group": "Consolidation Groups",
    "Ownership Period": "Ownership Periods",
    # --- Structure: accounts ---------------------------------------------
    "Main Account": "Main Accounts",
    "Main Account Category": "Main Account Categories",
    "Cash Flow Category": "Cash Flow Categories",
    "Reporting Hierarchy": "Reporting Hierarchies",
    # --- Structure: dimensions -------------------------------------------
    "Dimension": "Dimensions",
    "Dimension Value": "Dimension Values",
    "Dimension Mapping": "Dimension Mappings",
    # --- Structure: intercompany -----------------------------------------
    "Intercompany Account": "Intercompany Accounts",
    "IC Elimination Rule": "IC Elimination Rules",
    # --- Structure: calendar ---------------------------------------------
    "EPM Fiscal Year": "EPM Fiscal Years",
    "Fiscal Period": "Fiscal Periods",
    # --- Structure: deals setup, currencies, settings --------------------
    "Fair Value Allocation Profile": "Fair Value Allocation Profiles",
    "ISO Currency": "ISO Currencies",
    "Close Settings": "Close Settings",
    "Close Holiday Calendar": "Close Holiday Calendars",
    "konsol-setup": "Konsol Setup",
    # --- Data: sources ---------------------------------------------------
    "Connector": "Connectors",
    "Connector Health": "Connector Health",
    # --- Data: pipelines -------------------------------------------------
    "Pipeline": "Pipelines",
    "Pipeline Schedule": "Pipeline Schedules",
    "Pipeline Run": "Pipeline Runs",
    # --- Data: builds ----------------------------------------------------
    "Build Approval": "Build Approvals",
    "Build Scope": "Build Scopes",
    "Build Model": "Build Models",
    # --- Data: model and settings ----------------------------------------
    "Dataset": "Datasets",
    "Measure": "Measures",
    "EPM Settings": "EPM Settings",
    # --- Handbook --------------------------------------------------------
    "Konsol Guide Page": "Konsol Guide Pages",
}

#: The only filtered sidebar links, keyed by (doctype, scenario_type), and the
#: label each uses (Deepak Pai, 7 Nov 2026, option B on #443; rejected A,
#: separate Budget and Forecast rail entries; C, Forecast doctypes; D,
#: unfiltered duplicates). Budget and forecast share these two doctypes; a
#: forecast is one whose Scenario has ``scenario_type = forecast``, copied onto
#: each row as a read-only field. A workspace shortcut counting one scenario
#: type uses the same label.
FILTERED_LABELS = {
    ("Budget Cycle", "budget"): "Budget Cycles",
    ("Budget Annual Input", "budget"): "Budget Annual Inputs",
    ("Budget Cycle", "forecast"): "Forecast Cycles",
    ("Budget Annual Input", "forecast"): "Forecast Annual Inputs",
}
