app_name = "konsol"
import konsol.excel_addin_cookies  # noqa: F401 — Excel Online iframe cookies

before_request = ["konsol.excel_addin_auth.apply_excel_token_auth"]
# konsol#605: CORS for the add-in endpoints, from Close Settings → Excel Add-in Origins.
after_request = [
    # First (konsol#618 review): Frappe runs these in one try block, so a hook
    # that raised before it would skip it and leave Frappe's credentialed
    # CORS on for the add-in paths. test_excel_addin_cors.py pins the order.
    "konsol.excel_addin.add_cors_headers",
    "konsol.excel_addin_cookies.add_partitioned_cookie_headers",
]
app_title = "Konsol"
app_publisher = "Open EPM"
app_description = "EPM Pipeline Control — Airbyte extract + dbt transform"
app_email = "dev@openepm.local"
app_license = "MIT"

# Fixtures — demo data loaded on install/migrate
# ------------------------------------------------
fixtures = [
    # Reference data only: definitions the app needs on any site. Everything
    # in konsol/fixtures/ is force-reimported on EVERY migrate. import_fixtures
    # reads the directory, not this list; the list only matters for export.
    # So a file there must never hold data a site edits, or a demo company.
    #
    # The Contoso/Alpine demo (Consolidation Group, Allocation Rule/Driver,
    # Budget Cycle/Sheet, IC Elimination Rule, Dimension Mapping, Cash Flow
    # Category, Entity Fiscal Calendar, Reporting Hierarchy, the dated
    # Scenarios, and demo_data/'s ownership and annual budget) was removed on
    # 12 Sep 2026. Real data arrives through connectors and Trial Balance
    # Submission.
    # ISO Currency is NOT a fixture (konsol#103): a force re-import on every
    # migrate reverted a site's own usd_log10. konsol.currency_references seeds
    # it from reference_data/iso_currencies.json, filling only what is unset.
    #
    # Measure, Dataset and Scenario are NOT fixtures either (konsol#230): the
    # semantic model is site-owned, so konsol/defaults/ seeds it
    # create-if-missing via konsol.defaults.install_defaults and a site can
    # retire any of it. Dimension ships nothing (decided 17 Sep 2026), Spread
    # Profile ships nothing, and the Fiscal Period template was retired by
    # konsol#189 PR4.
    "Build Scope",
    "Build Model",
    "Pipeline",
]

# Before migrate — konsol#470 option D (Deepak Pai, 27 Nov 2026), TEMPORARY:
# refuse the migrate when Frappe's cached module map lacks a konsol module
# (frappe/frappe#44902, fixed in Frappe 16.60.0, where the guard is a no-op).
# Remove with konsol/module_map_guard.py once every stack is >= 16.60.0.
before_migrate = ["konsol.module_map_guard.refuse_stale_module_map"]

# After migrate — create EPM roles
# Fresh installs never run after_migrate, so the role and workflow installers
# are here too. Roles first: a workflow transition links to its role.
# regenerate_dbt_vars last: install_defaults' Measures apply nothing under
# in_install (#351 review), so the vars are written once, after the seeding.
after_install = ["konsol.install.create_roles", "konsol.workflows.install_workflows",
                 # konsol#348: the Rate Set a fresh site's actuals rates name; a patch
                 # does the same for an existing site (fresh installs skip patches)
                 "konsol.consolidation.doctype.rate_set.rate_set.ensure_actual_set",
                 "konsol.consolidation.doctype.rate_set.rate_set.ensure_constant_set",
                 "konsol.defaults.install_defaults", "konsol.desk_blocks.install_custom_blocks",
                 "konsol.brand.set_default_if_blank", "konsol.install.regenerate_dbt_vars"]
# Fills a fresh site's warehouse (#142): queues reconcile_all as a job after
# the install commits. after_sync, because after_install runs before fixtures.
after_sync = ["konsol.install.after_sync"]
after_migrate = ["konsol.install.after_migrate",
                 # an upgraded site gets ACTUAL as a fresh one does (before CONSTANT, which it ignores)
                 "konsol.consolidation.doctype.rate_set.rate_set.ensure_actual_set",
                 # konsol#592: the system-owned set Constant rate sheets publish into
                 "konsol.consolidation.doctype.rate_set.rate_set.ensure_constant_set"]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# konsol#407 follow-up (Deepak Pai, 7 Nov 2026, "improve the look and feel of
# the home page"): every rule in konsol_desk.bundle.css is scoped to the Konsol
# workspace (body[data-route="Workspaces/Konsol"]); no other Desk page changes.
# Konsol sidebars (Deepak Pai, 7 Nov 2026): section headings one step darker
# and closer together; scoped to konsol's own sidebars (konsol_sidebar.bundle.css).
# Nearly square corners on every Desk page (Deepak Pai, 7 Nov 2026, "Whole
# Desk"): konsol_theme.bundle.css sets Frappe's radius variables to 2px.
# Bundles, named bare (Deepak Pai, 7 Nov 2026): Frappe builds each into a
# hashed dist file and resolves the name through assets.json, so every deploy
# gives browsers a new URL instead of a cached stale copy.
app_include_css = ["konsol_desk.bundle.css", "konsol_sidebar.bundle.css",
                   "konsol_theme.bundle.css"]
# konsol#415: konsol_brand.js, the site's Brand Colour on every Desk page (see
# konsol/brand.py).
# Period strips on the Desk period reports (Deepak Pai, 10 Nov 2026): one
# bundle (public/js/konsol_period_strips.bundle.js) importing the four files in
# dependency order; each report's onload calls konsol.period_reports.setup.
app_include_js = ["/assets/konsol/js/konsol_brand.js",
                  "konsol_period_strips.bundle.js"]
boot_session = ["konsol.brand.boot_session"]

# Approve and Reject in the record's Actions menu, on every approval doctype
# (close_policy_model.APPROVAL_DOCTYPES; Deepak Pai, 5 Nov 2026).
doctype_js = {
    "Consolidation Journal": "public/js/approval_actions.js",
    "Business Combination": "public/js/approval_actions.js",
    "Business Disposal": "public/js/approval_actions.js",
    "Rate Sheet": "public/js/approval_actions.js",
    "Ownership Period": "public/js/approval_actions.js",
    "Historical Equity Rate": "public/js/approval_actions.js",
    "IC Balance": "public/js/approval_actions.js",
}

# include js, css files in header of web template
# web_include_css = "/assets/konsol/css/konsol.css"
# web_include_js = "/assets/konsol/js/konsol.js"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# Close app SPA (close-ui Vite build → public/close/)
website_route_rules = [
	{"from_route": "/close/<path:app_path>", "to_route": "close"},
]

# Frappe v16 builds the desktop and sidebar from this hook; an app without it
# has no icon on the desktop. The route is the Konsol Desk workspace
# (konsol/consolidation/workspace/konsol), whose sidebar ships beside it.
add_to_apps_screen = [
	{
		"name": "konsol",
		# ?v= is bumped with every logo change: an image is not a bundle, so a
		# browser would keep the old one (dark green K, Deepak Pai, 7 Nov 2026).
		"logo": "/assets/konsol/images/konsol-logo.svg?v=20261108",
		"title": "Konsol",
		"route": "/desk/konsol",
	}
]

# Scheduled Tasks
# ---------------

scheduler_events = {
    # RF9, RF10 (konsol#269): a run whose coefficient rows in staging are out
    # of step with its committed state (a failed after-commit write, a race)
    # is found and repaired, and its build requested.
    "hourly": [
        "konsol.epm.doctype.cost_allocation_run.cost_allocation_run.check_coefficients_staging",
    ],
    "daily": [
        # F8: rows landed by a submission that crashed before claiming its
        # batch are invisible to bronze forever; age them out.
        "konsol.consolidation.doctype.trial_balance_submission"
        ".trial_balance_submission.reap_unclaimed_submissions",
    ],
    "cron": {
        # Refresh per-connector sync health (status / lag / entities loaded) and
        # alert operators on the transition into Failed/Stale.
        "*/5 * * * *": [
            "konsol.pipeline.doctype.connector_health.connector_health.refresh_connector_health"
        ],
        # Release Assertion Runs stuck Queued/Running (e.g. a dead worker) so the
        # concurrency guard can't wedge permanently. Runs every 10 minutes.
        "*/10 * * * *": [
            "konsol.consolidation.doctype.assertion_run.assertion_run.reap_stale_close_runs"
        ],
        # Orchestrator scheduling: evaluate enabled Pipeline Schedules every
        # minute and start due pipeline runs (PRD-14).
        "* * * * *": [
            "konsol.orchestrator.cron.run_due_schedules"
        ],
        # Release orchestrator Pipeline Runs stuck in an active state (e.g. a
        # dead worker) so the single-flight guard can't wedge permanently (#67).
        # Runs every 15 minutes; the staleness timeout itself is generous
        # (STALE_RUN_TIMEOUT_MINUTES) so a long dbt step is never falsely reaped.
        # Also release Build Approvals stuck Approved (job lost) or Running
        # (worker died): the build debounce counts both as in flight, so one
        # stuck row blocks every auto-build for its scope (#125).
        "*/15 * * * *": [
            "konsol.orchestrator.reaper.reap_stale_runs",
            "konsol.orchestrator.reaper.reap_stale_build_approvals",
        ],
    }
}

# ---------------------------------------------------------------------------
# Auto-trigger dbt build after consolidation/allocation doc saves
# ---------------------------------------------------------------------------
# After a user saves any of these doctypes (which sync to ClickHouse staging),
# a debounced dbt build is enqueued to refresh the gold models.

_dbt_trigger_doctypes = [
    "Consolidation Group",
    "Consolidation Journal",
    "Ownership Period",
    "Historical Equity Rate",
    "IC Elimination Rule",
    "IC Balance",
    # F8: a submitted TB must reach gold, and a CANCELLED one must leave it.
    # Caveat: the debounce counts a Running build as pending, so a request that
    # arrives after a running build has read its inputs is absorbed; tracked
    # as its own issue.
    # Safe since konsol#126: the trigger queues a job after the commit, so it
    # can no longer commit docstatus=1 before on_submit has claimed the rows.
    "Trial Balance Submission",
    # konsol#103, #592: an approved (or cancelled) Rate Sheet changes what
    # gold_consolidated_trial_balance translates at. Submittable, so only
    # on_submit / on_cancel request the build; a draft save requests nothing.
    "Rate Sheet",
    # konsol#306, #305-D2-10: approving (or reversing) a deal is a
    # consolidation input too. Both are submittable, so on_update is a
    # no-op (queue_consolidation_build's is_submittable guard) and only
    # on_submit / on_cancel request the build.
    "Business Combination",
    "Business Disposal",
    # NOT "Cost Allocation Run" (konsol#269, RF4, RF10): its after-commit
    # coefficient write requests the isolated allocation build once the run's
    # coefficients are in staging; a doc-event trigger would race it.
    # DOCTYPE_BUILD_MAP carries the scope.
    # NOT "Entity" (konsol#110). Its build is requested from the controller,
    # and only when a field the warehouse reads changes — listing it here would
    # ask an EPM Admin to approve a consolidation rebuild for a renamed
    # country. DOCTYPE_BUILD_MAP still carries its scope.
    # NOT "EPM Fiscal Year" either (konsol#337): its controller requests the
    # build only when the published calendar changes, never for a status move.
]

# queue_consolidation_build, NOT on_consolidation_doc_update: that one commits,
# and from a document hook the commit landed mid-transaction. On submit it
# committed docstatus=1 before on_submit ran (konsol#126). The queue runs it as a
# job after the commit.
doc_events = {
    dt: {
        "on_update": "konsol.tasks.queue_consolidation_build",
        "on_submit": "konsol.tasks.queue_consolidation_build",
        "on_cancel": "konsol.tasks.queue_consolidation_build",
    }
    for dt in _dbt_trigger_doctypes
}

# konsol#305-D2-3 (R5): the self-approval policy on every approval doctype.
# "*" because the doctype list lives in one place,
# close_policy_model.APPROVAL_DOCTYPES; the hook ignores every other doctype.
# S42 (#305-W4-4 4c): the data-change hook runs on every submit, and (second,
# after the cancel event, so its approval_cancelled event precedes the void)
# on every cancel. Frappe runs a list of handlers per event, in order
# (frappe.append_hook).
doc_events["*"] = {
    "before_submit": "konsol.close.self_approval.check",
    "on_submit": "konsol.close.data_change_hook.on_submit",
    "on_cancel": ["konsol.close.cancel_event.record", "konsol.close.data_change_hook.on_cancel"],
}

# ---------------------------------------------------------------------------
# Entity-scoped access (#91)
# ---------------------------------------------------------------------------
# Every doctype carrying `data_area_id` is filtered to the entities a user's
# User Permissions grant, expanded down the Entity tree so an assignment to a
# region carries its subsidiaries. Without these hooks desk list views were
# never entity-filtered at all — only the explicit checks in api.py were, and
# only where someone remembered to call them.

from konsol.entity_permissions import ENTITY_SCOPED_DOCTYPES as _ENTITY_SCOPED

permission_query_conditions = {
    dt: f"konsol.entity_permissions.{dt.lower().replace(' ', '_')}_conditions"
    for dt in _ENTITY_SCOPED
}
permission_query_conditions["Entity"] = "konsol.entity_permissions.entity_conditions"

# Query conditions cover lists and reports; has_permission covers opening a
# single document, which they do not.
has_permission = {
    dt: "konsol.entity_permissions.has_entity_permission" for dt in _ENTITY_SCOPED
}
has_permission["Entity"] = "konsol.entity_permissions.has_entity_doc_permission"
permission_query_conditions["Close Event"] = "konsol.entity_permissions.close_event_conditions"
has_permission["Close Event"] = "konsol.entity_permissions.has_close_event_permission"
# A Cost Allocation Run belongs to its rule set's entity (konsol#269): an
# Entity Accountant lists and opens the runs of its own entities only.
permission_query_conditions["Cost Allocation Run"] = "konsol.entity_permissions.cost_allocation_run_conditions"
has_permission["Cost Allocation Run"] = "konsol.entity_permissions.has_cost_allocation_run_permission"

# A bulk trial balance upload holds every entity's figures (its report and
# its file, whose read permission follows the upload): visible only to its
# owner, or to a user who may see every entity in it.
permission_query_conditions["Trial Balance Upload"] = "konsol.tb_bulk.upload_conditions"
has_permission["Trial Balance Upload"] = "konsol.tb_bulk.has_upload_permission"
# The bulk budget upload holds every entity's figures in the same way.
permission_query_conditions["Budget Upload"] = "konsol.budget_bulk.upload_conditions"
has_permission["Budget Upload"] = "konsol.budget_bulk.has_upload_permission"

# A site's own Handbook page (konsol#407 phase 3): an editor (EPM Admin,
# System Manager) reads drafts; every other reader sees published pages only.
permission_query_conditions["Konsol Guide Page"] = "konsol.handbook.guide_page_conditions"
has_permission["Konsol Guide Page"] = "konsol.handbook.has_guide_page_permission"

