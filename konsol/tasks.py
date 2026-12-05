"""Background jobs: governed dbt builds + Airbyte pipeline.

Build governance: doc saves create Build Approvals instead of
firing raw `dbt build`. Scopes map to dbt domain tags for selective builds.
"""
import os
import subprocess
import time

import frappe

from konsol.airbyte_service import AirbyteClient
from konsol.build_command import dbt_build_command, isolated_scopes, render_dbt_vars
from konsol.dbt_config import site_dbt_vars
# reaper.py imports nothing from konsol at module level, so this can't cycle.
from konsol.orchestrator.reaper import START_FAILURE_PREFIX, follow_up_full_refresh


def _dbt_bin():
    """Absolute path to the bench-venv dbt binary.

    Web/worker processes don't have env/bin on PATH, so a bare `dbt` raises
    FileNotFoundError. Fall back to `dbt` only if the venv copy is absent.
    """
    candidate = os.path.join(frappe.utils.get_bench_path(), "env", "bin", "dbt")
    return candidate if os.path.exists(candidate) else "dbt"


# ---------------------------------------------------------------------------
# Build scope mapping: doctype → (scope, risk)
# ---------------------------------------------------------------------------
# Every trigger doctype maps to a scope that reaches the consolidated numbers
# (high risk): approving or changing any of them is an input that
# gold_fully_consolidated_tb reads, directly or through a parent (konsol#306,
# #305-D2-10). None stops at "staging" — a staging-only build would leave the
# consolidated numbers stale. Trial Balance Submission maps to "full": its rows
# reach every gold domain, not only consolidation's (konsol#334).
# The isolated Build Scope rebuilt after a close build changes its inputs (K10).
ALLOCATION_SCOPE = "allocation"

DOCTYPE_BUILD_MAP = {
    # konsol#306, #305-D2-10: was "staging" — staging rebuilds
    # gold_consolidation_adjustments etc. but not gold_fully_consolidated_tb
    # (+tag:domain:consolidation pulls the staging-tagged models in as
    # parents; manifest measured 26 Sep).
    "Consolidation Group": {"scope": "consolidation", "risk": "high"},
    "Consolidation Journal": {"scope": "consolidation", "risk": "high"},
    "Ownership Period": {"scope": "consolidation", "risk": "high"},
    "Historical Equity Rate": {"scope": "consolidation", "risk": "high"},
    "IC Elimination Rule": {"scope": "consolidation", "risk": "high"},
    "IC Balance": {"scope": "consolidation", "risk": "high"},
    # konsol#110: consolidation, not staging — `staging` selects five models,
    # none of which read the entity registry; `+tag:domain:consolidation`
    # reaches silver_entity_currencies and gold_consolidated_trial_balance.
    # Requested from Entity's controller, not from doc_events.
    "Entity": {"scope": "consolidation", "risk": "high"},
    # F8: a submitted trial balance must reach gold, and a cancelled one must
    # leave it (konsol#126 runs the trigger after the commit).
    # konsol#334: "full", not "consolidation". bronze_trial_balance_submissions
    # feeds gold models in actuals, consolidation, scenarios and reporting (36
    # measured 6 Oct 2026); +tag:domain:consolidation builds 21 of them, so a
    # cancelled TB stayed in gold_balance_sheet, gold_pnl_by_period, the
    # variance and hierarchy models (BAPR-00076). Domains are site
    # configuration (Build Model), so a list of scopes here would be a rule
    # kept by hand; full builds every model whatever the domains say. Submit,
    # cancel and Set Amount Basis (on_update_after_submit) all land here.
    "Trial Balance Submission": {"scope": "full", "risk": "high"},
    # konsol#103, #592: the governed translation rates, on Rate Sheets.
    # `staging` would not reach gold_consolidated_trial_balance, which is what
    # reads them. This is a Statutory sheet's scope; a Constant sheet names
    # "scenarios" through RateSheet.build_scope (T26b): it drives the budget
    # and forecast translation (gold_consolidated_budget_tb, domain:scenarios).
    "Rate Sheet": {"scope": "consolidation", "risk": "high"},
    # konsol#306, #305-D2-10: a deal's approval (or reversal) changes the
    # consolidated numbers just as an adjustment does.
    "Business Combination": {"scope": "consolidation", "risk": "high"},
    "Business Disposal": {"scope": "consolidation", "risk": "high"},
    # konsol#337: the period calendar. epm_staging.fiscal_periods feeds
    # silver_tb_movements, the governed rates and gold models in every domain
    # (16 outside +tag:domain:consolidation, konsolidat main bb0307e), so
    # "full", as for Trial Balance Submission (#334). Requested from the
    # controller, and only when a column dbt reads changes. A Close, Lock or
    # Reopen moves only `status`, which the forecast accuracy models read
    # (domain:scenarios), so it requests the "scenarios" scope instead
    # (epm_fiscal_year.py on_update, konsol#561 review M3).
    "EPM Fiscal Year": {"scope": "full", "risk": "high"},
    # K9b (konsol#269): a submitted cost allocation run is an input to the
    # isolated allocation scope, which rebuilds only its own models.
    "Cost Allocation Run": {"scope": "allocation", "risk": "low"},
}

# Scope → dbt selector. Kept as the fallback/default; the Build Scope doctype
# is the runtime source of truth (see _scope_selector / _raw_dependent_scopes).
SCOPE_SELECTOR = {
    "staging": "tag:domain:staging",
    "actuals": "tag:domain:actuals",
    "scenarios": "tag:domain:scenarios",
    "consolidation": "+tag:domain:consolidation",
    "reporting": "+tag:domain:reporting",
    # konsol#182: the group chart, everything it classifies, and everything
    # those read (@). Not +tag:domain:consolidation, which would leave the
    # balance sheet, P&L and variance models downstream of silver_main_accounts
    # stale; not silver_main_accounts+ alone, which fails on a site that has
    # never built (its models read bronze, the period and reporting
    # hierarchies). @ reaches ERP staging/bronze models fed by epm_raw, so an
    # enabled connector that never synced or is Failed/Running still blocks
    # it (see _check_chart_build_allowed). It is not in RAW_DEPENDENT_SCOPES
    # because it carries no trial-balance-rows requirement — a TB-only site
    # must be able to build its chart before any TB exists.
    "chart": "@silver_main_accounts",
    # K9b (konsol#269): isolated, so no upstream: gold_cost_allocation reads
    # gold_scenario_trial_balance, which its own scope does not rebuild.
    "allocation": "tag:domain:allocation",
    "full": None,  # no selector = full build
}

# Scopes that require epm_raw data (fallback; see _raw_dependent_scopes).
RAW_DEPENDENT_SCOPES = {"actuals", "scenarios", "consolidation", "reporting", "full"}


def _known_domains():
    """Per-model build domains. Prefers the Build Scope doctype; falls back to
    the hardcoded SCOPE_SELECTOR domains (excluding the special 'full' scope)."""
    try:
        if frappe.db.table_exists("Build Scope"):
            names = frappe.get_all("Build Scope", pluck="name")
            if names:
                return set(names)
    except Exception:
        pass
    return {s for s, sel in SCOPE_SELECTOR.items() if sel is not None}


def _scope_selector(scope):
    """dbt --select for a build scope; None for 'full' or an unknown scope
    (no selector → full build), preserving the original SCOPE_SELECTOR semantics."""
    if scope not in _known_domains():
        return None
    # SCOPE_SELECTOR carries upstream deps (e.g. '+tag:domain:reporting').
    return SCOPE_SELECTOR.get(scope) or f"tag:domain:{scope}"


def _raw_dependent_scopes():
    """Scopes that require epm_raw. Prefers Build Scope docs flagged
    requires_raw_data=1 (plus the 'full' build); falls back to RAW_DEPENDENT_SCOPES."""
    try:
        if frappe.db.table_exists("Build Scope"):
            rows = frappe.get_all(
                "Build Scope", filters={"requires_raw_data": 1}, pluck="name")
            if rows:
                return set(rows) | {"full"}
    except Exception:
        pass
    return set(RAW_DEPENDENT_SCOPES)


# ---------------------------------------------------------------------------
# Preflight check
# ---------------------------------------------------------------------------
def _preflight_check(build_scope):
    """Validate preconditions before running a build.

    Returns (ok: bool, message: str).
    - staging scope always passes (no epm_raw dependency)
    - Raw-dependent scopes check Airbyte sync status in EPM Settings
    """
    from konsol.clickhouse import check_health

    # Check ClickHouse connectivity
    ch_status = check_health()
    if ch_status["status"] != "healthy":
        return False, f"ClickHouse unhealthy: {ch_status}"

    # Staging doesn't need raw data
    if build_scope == "staging":
        return True, "Staging scope — no raw data dependency"

    # chart builds ERP staging/bronze models from epm_raw (konsol#182) but
    # carries no trial-balance-rows requirement — gate on connector sync
    # status only, not the full check_raw_data_available fallback chain.
    if build_scope == "chart":
        return _check_chart_build_allowed()

    # Raw-dependent scopes check Airbyte sync status
    if build_scope in _raw_dependent_scopes():
        return check_raw_data_available()

    return True, "OK"


def _trial_balance_rows():
    """The trial balance rows bronze reads: epm_raw.trial_balance_submissions
    whose batch is claimed in the control table (a cancelled submission's rows
    stay behind unclaimed until reaped). Counted in the warehouse, not from
    MariaDB's docstatus: a ClickHouse volume wiped since the submissions leaves
    the documents and nothing to build from. 0 when it cannot be read (no table
    yet, or unreachable), so the build is refused."""
    from konsol.clickhouse import execute

    try:
        return int(execute(
            "SELECT count() FROM epm_raw.trial_balance_submissions WHERE batch_id IN "
            "(SELECT batch_id FROM epm_raw.trial_balance_submission_control)") or 0)
    except Exception:  # noqa: BLE001
        return 0


def _batches_without_basis():
    """Claimed trial balance batches whose latest claim declares no Amount
    Basis (konsolidat#199). Returns ``(names, count)``: up to five
    ``submission_name``s and the total, so the refusal can name them.

    The control table is ReplacingMergeTree(claimed_at) and Set Amount Basis
    re-claims rather than updates, so the LATEST claim per batch decides:
    ``argMax(amount_basis, claimed_at)`` per ``batch_id``, never an older row
    that ReplacingMergeTree has not merged away yet.

    ``None`` when the control table has no ``amount_basis`` column yet (an
    old stack; ClickHouse reports the missing identifier by name), which the
    caller turns into "run bench migrate" rather than a silently passing
    check. Any OTHER failure (connection refused, timeout, an unrelated
    ClickHouse error) is ``("error", text)`` with the error's first 200
    characters, so the refusal says what actually failed instead of sending
    the operator to migrate a schema that is already current.
    """
    from konsol.clickhouse import execute

    try:
        text = execute(
            "SELECT count(), arrayStringConcat(arraySlice(arraySort(groupArray(submission_name)), 1, 5), ',') "
            "FROM (SELECT batch_id, argMax(submission_name, claimed_at) AS submission_name, "
            "argMax(amount_basis, claimed_at) AS amount_basis "
            "FROM epm_raw.trial_balance_submission_control GROUP BY batch_id) "
            "WHERE amount_basis = ''")
    except Exception as e:  # noqa: BLE001
        message = str(e)
        missing_column = "amount_basis" in message and any(
            marker in message for marker in ("UNKNOWN_IDENTIFIER", "Missing columns", "Unknown identifier"))
        if missing_column:
            return None
        return "error", message[:200]
    # One TSV row: "<count>\t<name,name,…>"; execute() strips a trailing tab,
    # so an empty result arrives as "0".
    parts = (text or "").split("\t")
    count = int(parts[0] or 0)
    names = [n for n in (parts[1] if len(parts) > 1 else "").split(",") if n]
    return names, count


def _check_chart_build_allowed():
    """Preflight for the chart scope (konsol#182, konsol#200).

    The chart is built from the governed chart of accounts konsol holds, not
    from an ERP feed, and it carries no trial-balance-rows requirement: a
    TB-only site must be able to build its chart before any trial balance
    exists. Nothing to gate on, so nothing gates it.

    It used to refuse on connector sync state, because @silver_main_accounts
    reached ERP staging/bronze models fed by epm_raw. Those models are empty on
    every stack and the tree is being removed (konsolidat#221, #235), so that
    refusal only ever blocked work which had nothing to do with a connector.

    Returns (ok: bool, message: str).
    """
    return True, "Chart build has no raw-data dependency"


def _basis_refusal(rows):
    """``(False, message)`` when claimed trial balance batches exist and any
    lacks an Amount Basis (or the control table has no such column yet), else
    None. Nothing claimed → nothing to declare (an ERP-only site is unaffected).
    konsolidat#199: the warehouse normalises each batch by its declared basis;
    an undeclared batch would still be read as period movements."""
    if not rows:
        return None
    without = _batches_without_basis()
    if without is None:
        return False, "epm_raw.trial_balance_submission_control has no amount_basis column: run bench migrate"
    if without[0] == "error":
        return False, f"could not read the amount bases of the claimed batches: {without[1]}"
    names, n = without
    if n:
        return False, (f"{n} claimed trial balance batch(es) have no Amount Basis (e.g. {', '.join(names)}): "
                       "set it on the submissions (Trial Balance Submission list → Set Amount Basis) "
                       "before building")
    return None


def check_raw_data_available():
    """Is there anything in the warehouse to build from?

    konsol#182 (13 Sep 2026): trial balance rows in the warehouse ARE raw data.
    konsol#200 / konsolidat#235 Phase 1 (21 Sep 2026): they are the ONLY raw
    data. The canonical path is a trial balance uploaded to konsol; the ERP
    staging tree is being removed (konsolidat#221) and is empty on every stack.

    So connector sync state and the global EPM Settings Airbyte status are no
    longer consulted, in either direction. A failed or mid-sync feed does not
    block, because it feeds nothing. A successful sync with no claimed trial
    balance does not pass either, because there would be nothing for the build
    to read — that case used to return "Airbyte sync OK" over an empty
    warehouse.

    What this refused before the change: a Connector row that had never synced
    refused a governed build on a site holding 36,483 valid trial-balance rows,
    and the only way past was the skip-sync flag in EPM Settings, an opt-out
    that silently changed what readiness meant. Both are gone.

    Returns (ok: bool, message: str).
    """
    rows = _trial_balance_rows()

    # konsolidat#199: a claimed batch must declare its Amount Basis, or the
    # warehouse reads it as period movements whatever it actually holds.
    refusal = _basis_refusal(rows)
    if refusal is not None:
        return refusal

    if rows:
        return True, (f"{rows} trial balance rows in epm_raw.trial_balance_submissions "
                      "— building from them")

    return False, ("No claimed trial balance rows in epm_raw.trial_balance_submissions — "
                   "upload and submit a Trial Balance Submission, or check that the "
                   "warehouse is reachable and has not been wiped.")


# ---------------------------------------------------------------------------
# Governed dbt build (called from Build Approval)
# ---------------------------------------------------------------------------
def _create_governed_pipeline_run(build_request_doc):
    """Create a Pipeline Run audit row for a governed PBR execution."""
    run = frappe.get_doc({
        "doctype": "Pipeline Run",
        "status": "Queued",
        "build_approval": build_request_doc.name,
        "triggered_by": build_request_doc.requested_by or frappe.session.user,
        "started_at": frappe.utils.now_datetime(),
    })
    run.insert(ignore_permissions=True)
    frappe.db.commit()
    return run.name


_TERMINAL_RUN_STATES = ("Completed", "Failed", "Cancelled")


def _finalize_governed_pipeline_run(pipeline_run, *, status, dbt_result=None, error_log=None, commit=True):
    """Persist terminal status on the governed Pipeline Run. ``commit=False``
    leaves the commit to the caller, to land with its own write. Returns
    whether the status was applied: False with no run, or when the run is
    already finished and ``status`` would make it active again."""
    if not pipeline_run:
        return False
    # A locking read: the latest row, so the save can't fail its timestamp check.
    doc = frappe.get_doc("Pipeline Run", pipeline_run, for_update=True)
    if doc.status in _TERMINAL_RUN_STATES and status not in _TERMINAL_RUN_STATES:
        # Cancelled (orchestrator cancel_run) or reaped: a job still running
        # must not make it active again (#140).
        return False
    doc.status = status
    if dbt_result is not None:
        doc.dbt_result = dbt_result
    if error_log is not None:
        doc.error_log = error_log
    if status in ("Completed", "Failed"):
        doc.completed_at = frappe.utils.now_datetime()
    doc.save(ignore_permissions=True)
    if commit:
        frappe.db.commit()
    return True


EMPTY_SELECTOR_REASON = "selector matched no models: is the warehouse checkout current?"
#: Only "Nothing to do": dbt prints "does not match any enabled nodes" as a
#: warning on a successful build too (an --exclude of an isolated scope that
#: matches nothing), PR #603 F2.
_NO_MATCH_MARKERS = ("Nothing to do",)


def selector_built_no_models(cmd, project_path, started_ts, output):
    """True when a build given a selector built no model (#536). A full build
    (no --select) never counts: it may legitimately build nothing new.

    Primary signal: model nodes in target/run_results.json, which this run
    wrote (mtime not before its start, so a previous build's file is never
    read as this one's). If the file is missing, stale or unreadable, fall
    back to dbt's own "does not match any enabled nodes" / "Nothing to do"
    line, which dbt prints when the selector is empty.
    """
    import json

    if "--select" not in cmd and "-s" not in cmd:
        return False
    rr_path = os.path.join(project_path, "target", "run_results.json")
    try:
        if os.path.getmtime(rr_path) >= started_ts - 1:
            with open(rr_path) as fh:
                results = json.load(fh).get("results", [])
            return not any(str(r.get("unique_id", "")).startswith("model.") for r in results)
    except Exception:
        pass
    return any(m in output for m in _NO_MATCH_MARKERS)


def run_governed_build(build_request):
    """Execute a governed dbt build for a Build Approval.

    Called via frappe.enqueue from BuildApproval.on_update.
    Runs preflight checks, then a selective dbt build (--select on the scope's
    tag, with --indirect-selection cautious; see konsol.build_command).
    """
    doc = frappe.get_doc("Build Approval", build_request)

    # Only an Approved request builds. The reaper (#125) fails an approval whose
    # job looked lost; if that job turns up after all, it must not resurrect a
    # row an operator already sees as Failed.
    if doc.workflow_state != "Approved":
        frappe.logger().warning(
            f"Governed build {build_request} is {doc.workflow_state}, not Approved; not building"
        )
        return

    # #67 fix 5: a governed dbt build shells `dbt` against the SAME shared project
    # dir as an orchestrator run, so the two must not run concurrently (racing
    # target/ + incremental models). Honor the orchestrator single-flight guard
    # here. The check AND the create must be inside the named lock (atomic), else
    # it's a plain TOCTOU against start_run/trigger_pipeline. CRITICAL ordering:
    # check BEFORE _create_governed_pipeline_run(), which itself inserts a "Queued"
    # (active) Pipeline Run — checking after would always see that row and
    # self-block. If blocked (or startup fails), mark this request Failed and
    # re-raise so the job records the failure.
    pipeline_run = None
    try:
        # Inside the try: an import that fails is a start failure too, not a
        # job that dies leaving the row Approved for the reaper (#140).
        from konsol.build_lock import build_writer
        from konsol.orchestrator.api import _assert_no_active_run, single_flight_lock

        with single_flight_lock():
            _assert_no_active_run()
            pipeline_run = _create_governed_pipeline_run(doc)
            doc.workflow_state = "Running"
            doc.started_at = frappe.utils.now_datetime()
            # Starting reads every change absorbed while Approved, so their
            # flag is spent (#140); before_save allows this one clear.
            doc.rebuild_requested = 0
            # As Administrator: the workflow's Start transition (konsol#215).
            with build_writer():
                doc.save(ignore_permissions=True)
            frappe.db.commit()
    except Exception as exc:
        # Drop whatever a failed save half-wrote. Only the Pipeline Run
        # outlives it: _create_governed_pipeline_run committed it.
        frappe.db.rollback()
        message = f"{START_FAILURE_PREFIX}: {exc}"
        doc.reload()
        if pipeline_run:
            # Left Queued, the run would block every build, the follow-up's
            # included, until reap_stale_runs caught it (120 min). Failed in
            # the commit that fails the approval (#140 re-review).
            _finalize_governed_pipeline_run(pipeline_run, status="Failed", error_log=message, commit=False)
        if doc.workflow_state == "Approved":
            # Nothing was read, so a change absorbed while pending keeps its
            # flag (before_save won't clear it): reaper.follow_up_failed_starts
            # requests that build once nothing else is building (#140).
            from konsol.build_lock import build_writer

            doc.workflow_state = "Failed"
            doc.error_message = message
            doc.completed_at = frappe.utils.now_datetime()
            _set_duration(doc)
            with build_writer():  # defensive: this save is Approved -> Failed
                doc.save(ignore_permissions=True)
        else:
            # It moved on while the job loaded it (an operator cancelled or
            # reset it, or the reaper failed it), so it isn't this job's to
            # fail. Leave it in the state it is in: marked a start failure,
            # a Cancelled row would be followed up (#140 re-review).
            frappe.logger().warning(
                f"Governed build {doc.name} could not start ({exc}); it is {doc.workflow_state} now, "
                f"not Approved, so it is left {doc.workflow_state}"
            )
        frappe.db.commit()
        raise

    try:
        # Preflight
        ok, msg = _preflight_check(doc.build_scope)
        doc.preflight_result = msg
        if not ok:
            doc.workflow_state = "Failed"
            doc.error_message = f"Preflight failed: {msg}"
            _finalize_governed_pipeline_run(
                pipeline_run,
                status="Failed",
                error_log=doc.error_message,
            )
        else:
            if not _finalize_governed_pipeline_run(pipeline_run, status="Transforming"):
                # The run was finished while this job started: an EPM admin
                # cancelled it (orchestrator cancel_run), or the reaper failed
                # it. Another build may already hold the dbt project (#67 fix
                # 5), so don't start dbt; finish this job's own row (#140 re-review).
                frappe.logger().warning(
                    f"Governed build {doc.name}: its Pipeline Run {pipeline_run} was finished before dbt "
                    "started; not building"
                )
                _stop_before_dbt(doc, pipeline_run)
                return

            # Build dbt command. The site's declaration rides as --vars
            # (konsol#167) and is recorded on the approval, so the row shows
            # the dimensions, measures and calendar this build was given. A
            # site with no trial-balance measures declared raises here
            # (konsol#230) and the approval fails with the message.
            settings = frappe.get_single("EPM Settings")
            project_path = settings.dbt_project_path
            site_vars = site_dbt_vars()
            doc.dbt_vars = render_dbt_vars(site_vars)
            cmd = dbt_build_command(
                _dbt_bin(), project_path, _scope_selector(doc.build_scope),
                site_vars=site_vars,
                full_refresh=doc.full_refresh, scope=doc.build_scope,
            )

            # Execute
            started_ts = time.time()
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300,
                cwd=project_path,
            )
            output = result.stdout + "\n" + result.stderr
            doc.build_output = output[-5000:]  # cap at 5K chars

            if result.returncode == 0 and selector_built_no_models(
                    cmd, project_path, started_ts, output):
                # dbt exits 0 on "does not match any enabled nodes" (#536).
                doc.workflow_state = "Failed"
                doc.error_message = EMPTY_SELECTOR_REASON
                _finalize_governed_pipeline_run(
                    pipeline_run,
                    status="Failed",
                    error_log=doc.error_message,
                )
            elif result.returncode == 0:
                doc.workflow_state = "Completed"
                _finalize_governed_pipeline_run(
                    pipeline_run,
                    status="Completed",
                    dbt_result=doc.build_output[:500],
                )
            else:
                doc.workflow_state = "Failed"
                doc.error_message = f"dbt build failed (rc={result.returncode})"
                _finalize_governed_pipeline_run(
                    pipeline_run,
                    status="Failed",
                    error_log=doc.error_message,
                )

    except subprocess.TimeoutExpired:
        doc.workflow_state = "Failed"
        doc.error_message = "dbt build timed out after 300s"
        _finalize_governed_pipeline_run(
            pipeline_run,
            status="Failed",
            error_log=doc.error_message,
        )
    except Exception as e:
        doc.workflow_state = "Failed"
        doc.error_message = str(e)
        _finalize_governed_pipeline_run(
            pipeline_run,
            status="Failed",
            error_log=doc.error_message,
        )

    _finish_governed_build(doc, pipeline_run)


def _finish_governed_build(doc, pipeline_run=None):
    """Persist a governed build's terminal state, then request the follow-up
    that a change made during the build asked for (#129).

    A Completed build then checks the signed periods' fingerprints (konsol#338,
    #338-1): only a period whose signed numbers changed is voided, and the
    void names this Build Approval and its Pipeline Run. Every scope is
    checked: which scopes reach gold_fully_consolidated_tb is site
    configuration (Build Model domains), and an unchanged fingerprint voids
    nothing.

    The flag is re-read under the row lock. A request that flags this row
    holds the same lock (its debounce's FOR UPDATE) until it commits, so
    either the flag is seen here, or the request finds this row already
    terminal and inserts its own approval. Nothing falls between.

    rebuild_full_refresh is re-read with it: a schema change absorbed while
    this build ran needs --full-refresh, which this run's command could not
    take, so the follow-up carries it (#261). So does this run's own
    full_refresh if it did not complete: its refresh may never have landed.
    """
    from konsol.build_lock import build_writer

    flagged, full_refresh = frappe.db.sql(
        "SELECT rebuild_requested, rebuild_full_refresh FROM `tabBuild Approval` WHERE name = %s FOR UPDATE",
        doc.name,
    )[0]
    doc.rebuild_requested = flagged
    doc.rebuild_full_refresh = full_refresh
    doc.completed_at = frappe.utils.now_datetime()
    _set_duration(doc)
    # The build path's own move out of Running (BuildApproval.before_save).
    with build_writer():
        doc.save(ignore_permissions=True)
    frappe.db.commit()

    frappe.publish_realtime(
        "build_request_complete",
        {
            "name": doc.name,
            "state": doc.workflow_state,
            "scope": doc.build_scope,
            "duration": doc.duration_seconds,
        },
    )

    if doc.workflow_state == "Completed":
        from konsol.close import fingerprint

        fingerprint.check_after_build(pipeline_run, doc.name)

    if flagged:
        # After the commit: the request takes the build lock, and must not
        # wait for it while holding this row.
        try:
            request_build_for_scope(doc.build_scope, "Build Approval", doc.name, carries_changes=True,
                                    full_refresh=follow_up_full_refresh(doc))
        except Exception:
            frappe.db.rollback()   # the job commits on return; don't keep half a request
            frappe.log_error(title=f"Follow-up build request for {doc.name} failed")

    # K10 (konsol#269): allocation lines read gold_scenario_trial_balance, and
    # every build but the allocation one excludes the allocation models (K9a).
    # So a completed build of any other scope leaves submitted runs stale:
    # request the allocation build, once, after the commit. Not after a
    # failed build (nothing changed), nor after an isolated scope's own build
    # (no loop).
    if (doc.workflow_state == "Completed"
            and doc.build_scope not in isolated_scopes()
            and frappe.db.exists("Cost Allocation Run", {"docstatus": 1})):
        try:
            request_build_for_scope(ALLOCATION_SCOPE, "Build Approval", doc.name)
        except Exception:
            frappe.db.rollback()
            frappe.log_error(title=f"Allocation follow-up build request for {doc.name} failed")


STOPPED_BEFORE_DBT = "Governed build stopped: its Pipeline Run was finished before dbt started"


def _stop_before_dbt(doc, pipeline_run):
    """Finish this job's own Running row as Failed: its Pipeline Run was
    finished (cancelled, or reaped) before dbt started (#140 re-review).

    Re-read under the row lock. Only a row still Running from this job's
    start is this job's to finish; one the reaper failed meanwhile is left as
    it is. Through the finish, so a change absorbed while it ran is still
    followed up; without this the row stayed Running until the reaper, some
    45 minutes on.
    """
    row = frappe.db.sql(
        "SELECT workflow_state, started_at FROM `tabBuild Approval` WHERE name = %s FOR UPDATE",
        doc.name, as_dict=True,
    )
    if not row or row[0].workflow_state != "Running" or row[0].started_at != doc.started_at:
        frappe.db.rollback()
        return
    doc.workflow_state = "Failed"
    doc.error_message = f"{STOPPED_BEFORE_DBT} ({pipeline_run}: cancelled, or reaped)"
    _finish_governed_build(doc)


def _set_duration(doc):
    """Calculate duration_seconds from started_at to completed_at."""
    if doc.started_at and doc.completed_at:
        delta = doc.completed_at - doc.started_at
        doc.duration_seconds = round(delta.total_seconds(), 1)


# ---------------------------------------------------------------------------
# Hook: trigger governed build after consolidation/allocation doc changes
# ---------------------------------------------------------------------------
def queue_consolidation_build(doc, method, scope=None):
    """doc_events target for the build-trigger doctypes, and Entity's
    targeted trigger: queue the build request as a job that runs after the
    commit (konsol#126). The one enqueue path.

    on_consolidation_doc_update inserts a Build Approval and COMMITS. Wired
    straight to the document hooks, that commit landed mid-transaction: on
    submit Frappe runs on_update BEFORE on_submit, so docstatus=1 was committed
    before the controller's on_submit synced to ClickHouse, and a failed sync
    left the document Submitted with nothing behind it. As a job it runs in
    its own transaction. A save that rolls back queues nothing; a failed
    request is rolled back and logged by the job runner.

    ``scope`` names a build scope other than the doctype's DOCTYPE_BUILD_MAP
    one (EPM Fiscal Year's status move: "scenarios", konsol#561 review M3).
    Without one, a controller's ``build_scope()`` may name it per document
    (a Constant Rate Sheet: "scenarios", konsol#592 T26b).
    The job_id carries it, so a scoped request is never deduplicated into
    the document's mapped one.
    """
    if (frappe.flags.in_install or frappe.flags.in_migrate
            or frappe.flags.in_patch or frappe.flags.in_import):
        return
    # A submittable doctype reaches the warehouse only once submitted
    # (resolve_sync_filters: docstatus=1), so a draft save changes nothing
    # dbt reads; and on submit, on_update fires as well as on_submit. For
    # these, on_submit and on_cancel carry the signal.
    if method == "on_update" and doc.meta.is_submittable:
        return
    if scope is None:
        # konsol#592 T26b: a doctype whose documents feed different domains
        # names each one's scope: a Constant Rate Sheet the scenarios build, a
        # Statutory one DOCTYPE_BUILD_MAP's (None).
        own = getattr(doc, "build_scope", None)
        scope = own() if callable(own) else None
    try:
        frappe.enqueue(
            "konsol.tasks.request_consolidation_build",
            enqueue_after_commit=True,
            job_id=(f"konsol-build-request::{doc.doctype}::{doc.name}"
                    + (f"::{scope}" if scope else "")),
            deduplicate=True,
            doctype=doc.doctype,
            name=doc.name,
            # NOT `method=`: that is frappe.enqueue's own first parameter,
            # and passing it again raised TypeError on every save (#110).
            trigger_method=method,
            build_scope=scope,
        )
    except Exception:  # noqa: BLE001 — a build request must never fail the save
        # deduplicate=True makes enqueue query Redis now, inside the save.
        frappe.log_error(title=f"{doc.doctype} {doc.name}: build not requested")


def request_consolidation_build(doctype, name, trigger_method, build_scope=None):
    """RQ job target, queued by queue_consolidation_build after the commit.

    Runs on_consolidation_doc_update in the job's own transaction, so its Build
    Approval insert and commit never land inside the caller's document hooks.
    The trigger reads only doctype and name, so a deleted document's request
    still resolves. ``build_scope`` is queue_consolidation_build's ``scope``
    (None for the mapped one, and for a job queued before it existed)."""
    on_consolidation_doc_update(frappe._dict(doctype=doctype, name=name), trigger_method,
                                scope=build_scope)


def on_consolidation_doc_update(doc, method, scope=None):
    """The build request itself. It runs INSIDE request_consolidation_build's
    job, never from a document hook: it commits (konsol#126).

    Creates a Build Approval instead of firing raw dbt build.
    Uses DOCTYPE_BUILD_MAP to determine scope and risk level.
    """
    # Inert during app install / migrate / fixture import: loading fixtures
    # (e.g. allocation_rule.json) must not enqueue pipeline builds — and
    # ClickHouse credentials (EPM Settings) may not be configured yet, so a
    # build request here would crash the install on get_connection().
    if (
        frappe.flags.in_install
        or frappe.flags.in_migrate
        or frappe.flags.in_patch
        or frappe.flags.in_import
    ):
        return

    mapping = DOCTYPE_BUILD_MAP.get(doc.doctype)
    if not mapping:
        frappe.logger().warning(f"No build mapping for doctype: {doc.doctype}")
        return

    # konsol#305-D2-10: a build that an approval requested auto-approves. The
    # job runs as the user who saved the trigger (frappe.enqueue passes
    # user=session.user), so the session is the approver. Imported here, not
    # at module level: every worker imports tasks.py, and konsol/close/
    # arrives with the same deploy.
    from konsol.close.close_policy_model import approval_build_reason

    user = frappe.session.user
    reason = approval_build_reason(doc.doctype, doc.name, method, user, frappe.get_roles(user))
    request_build_for_scope(scope or mapping["scope"], doc.doctype, doc.name,
                            auto_approve_reason=reason)


def request_build_for_scope(scope, trigger_doctype, trigger_docname, carries_changes=False,
                            auto_approve_reason=None, full_refresh=False):
    """Request a build of ``scope``: debounced, serialised, and committed.

    It commits, so it runs only inside a job: request_consolidation_build's
    (via on_consolidation_doc_update), a finished build's follow-up
    (_finish_governed_build), and the reaper's (konsol#126, #129, #140).

    ``carries_changes``: this is a follow-up, requested for changes an earlier
    build absorbed and never read. The new approval is flagged like an
    absorbing one, so if it too fails to start, the sweep retries it (#140
    review). Absorbed into a pending build instead, the debounce flags that.

    ``auto_approve_reason``: an approval requested this build
    (close_policy_model.approval_build_reason, konsol#305-D2-10). The row is
    inserted with it under the controller's AUTO_APPROVE_FLAG, set only around
    the insert, so it lands Approved. Absorbed into a pending build, the reason
    is dropped and logged: that build may carry unreviewed changes, so an
    approval does not approve it (P22).

    ``full_refresh``: the follow-up owes a schema change its --full-refresh
    (#261). Set on the new approval; absorbed into a pending build instead,
    build_lock.flag_full_refresh passes it on, so it is never dropped.
    """
    from konsol.pipeline.doctype.build_approval.build_approval import AUTO_APPROVE_FLAG

    # Serialise every build request (konsol.build_lock). The debounce below is
    # check-then-insert: two workers running this at once both found nothing
    # pending and both inserted a Build Approval (#110 re-review; per-entity
    # jobs on several workers made it likely). The lock is held until the
    # commit below.
    from konsol.build_lock import flag_full_refresh, flag_running_build, lock_build_requests

    lock_build_requests()

    # Debounce: skip if a non-terminal PBR already exists for this scope
    # A LOCKING read. Under REPEATABLE READ a plain read reuses the snapshot from
    # the transaction's first read, taken before the build lock above: a
    # request that waited on the lock would not see the approval the holder had
    # just committed, and would insert a duplicate (#133 review). FOR UPDATE
    # reads the latest committed rows.
    existing = frappe.db.sql(
        """SELECT name, workflow_state FROM `tabBuild Approval`
           WHERE build_scope = %s
             AND workflow_state IN ('Draft', 'Pending Review', 'Approved', 'Running')
           LIMIT 1 FOR UPDATE""",
        scope,
        as_dict=True,
    )
    if existing:
        # A Running build may already have read its inputs, so this change
        # would miss gold: flag it, and it requests one more build when it
        # finishes (#129). A pending one will read it anyway.
        flag_running_build(existing[0])
        if full_refresh:
            flag_full_refresh(existing[0])
        frappe.db.commit()
        dropped = "; absorbed; auto-approve not applied" if auto_approve_reason else ""
        frappe.logger().info(
            f"Build request already pending for scope={scope} ({existing[0].name}), skipping"
            f"{dropped}"
        )
        return

    # Create Build Approval
    pbr = frappe.new_doc("Build Approval")
    pbr.build_scope = scope
    pbr.trigger_source = "auto"
    pbr.trigger_doctype = trigger_doctype
    pbr.trigger_docname = trigger_docname
    pbr.requested_by = frappe.session.user
    pbr.rebuild_requested = 1 if carries_changes else 0
    pbr.full_refresh = 1 if full_refresh else 0
    if auto_approve_reason:
        pbr.auto_approve_reason = auto_approve_reason
        frappe.flags[AUTO_APPROVE_FLAG] = True
        try:
            pbr.insert(ignore_permissions=True)
        finally:
            frappe.flags.pop(AUTO_APPROVE_FLAG, None)
    else:
        pbr.insert(ignore_permissions=True)
    frappe.db.commit()

    frappe.logger().info(
        f"Build Approval {pbr.name} created (scope={scope}, trigger={trigger_doctype} {trigger_docname})"
    )


def _update_pipeline_run(pipeline_run, status, dbt_result=None, error_log=None,
                         log=None, project_path=None):
    """Update a Pipeline Run's status if name was provided.

    When project_path is given, also parses target/run_results.json into the
    `steps` child table (Press-style per-node state) and stores the full `log`.
    """
    if not pipeline_run:
        return
    try:
        doc = frappe.get_doc("Pipeline Run", pipeline_run)
        doc.status = status
        doc.completed_at = frappe.utils.now_datetime()
        if dbt_result:
            doc.dbt_result = dbt_result
        if error_log:
            doc.error_log = error_log
        if log is not None:
            doc.log = log[-20000:]
        if project_path:
            _populate_run_steps(doc, project_path)
        doc.save(ignore_permissions=True)
        frappe.db.commit()
        frappe.publish_realtime(
            "pipeline_run_update",
            {"run": doc.name, "done": True, "progress": doc.progress_pct},
            doctype="Pipeline Run", docname=doc.name,
        )
    except Exception:
        frappe.log_error("Failed to update Pipeline Run status", frappe.get_traceback())


def _populate_run_steps(doc, project_path):
    """Read dbt target/run_results.json into the Pipeline Run `steps` table."""
    import json
    import os

    rr_path = os.path.join(project_path, "target", "run_results.json")
    try:
        with open(rr_path) as fh:
            rr = json.load(fh)
    except Exception:
        return

    # Run Step.status vocabulary is unified on "Failed" (see #65c-i) — the
    # orchestrator (run.py) already writes "Failed", and "Failure" was dropped
    # from the doctype options, so the legacy build path maps dbt errors to it too.
    # konsol#265: "warn" was absent, so status_map.get(..., "Pending") left a
    # warned test's step Pending after the run finished and understated
    # progress_pct. A warn is a finished step that is not a clean success.
    status_map = {"success": "Success", "error": "Failed", "fail": "Failed",
                  "pass": "Success", "skipped": "Skipped", "warn": "Warning"}
    doc.set("steps", [])
    done = 0
    nodes = rr.get("results", [])
    for node in nodes:
        uid = node.get("unique_id", "")
        parts = uid.split(".")
        rtype = parts[0] if parts else ""
        name = parts[2] if len(parts) > 2 else uid
        rel = (node.get("relation_name") or "").lower()
        if rtype == "seed":
            stage = "Seed"
        elif rtype == "test":
            stage = "Test"
        elif "bronze" in rel:
            stage = "Bronze"
        elif "silver" in rel:
            stage = "Silver"
        elif "gold" in rel:
            stage = "Gold"
        elif "staging" in rel or "stg_" in name:
            stage = "Staging"
        else:
            stage = "Model"
        st = status_map.get((node.get("status") or "").lower(), "Pending")
        if st in ("Success", "Warning", "Skipped", "Failed"):
            done += 1
        rows = (node.get("adapter_response") or {}).get("rows_affected") or 0
        doc.append("steps", {
            "stage": stage,
            "step": name,
            "status": st,
            "rows": rows,
            "duration": round(node.get("execution_time") or 0, 2),
            "output": (node.get("message") or "")[:2000],
        })
    doc.progress_pct = int(100 * done / len(nodes)) if nodes else 0


# ---------------------------------------------------------------------------
# Full pipeline: Airbyte extract + dbt build
# ---------------------------------------------------------------------------
def run_pipeline(pipeline_run):
    """Main entry point — called by frappe.enqueue from trigger_pipeline."""
    doc = frappe.get_doc("Pipeline Run", pipeline_run)

    try:
        # Step 1: Airbyte extract (skipped when building from a pre-loaded
        # epm_raw — demo data or a manual load — so a missing/failing Airbyte
        # connector doesn't gate the dbt build).
        if frappe.get_single("EPM Settings").get("skip_airbyte_sync"):
            _update_status(doc, "Extracting")
            doc.airbyte_job_id = "skipped"
            doc.rows_synced = 0
        else:
            _update_status(doc, "Extracting")
            job_id, rows = _run_airbyte_sync(doc)
            doc.airbyte_job_id = job_id
            doc.rows_synced = rows

        # Step 2: dbt build
        _update_status(doc, "Transforming")
        dbt_result = _run_dbt_build(doc)
        doc.dbt_result = dbt_result

        # Done
        doc.status = "Completed"
        doc.completed_at = frappe.utils.now_datetime()
        doc.save(ignore_permissions=True)
        frappe.db.commit()

        frappe.publish_realtime(
            "pipeline_progress",
            {"name": doc.name, "status": "Completed", "dbt_result": dbt_result},
            doctype="Pipeline Run",
            docname=doc.name,
        )
        if doc.status == "Completed":
            # konsol#338: void only the signatures whose numbers changed.
            from konsol.close import fingerprint

            fingerprint.check_after_build(doc.name)

    except Exception as e:
        doc.status = "Failed"
        doc.error_log = str(e)
        doc.completed_at = frappe.utils.now_datetime()
        doc.save(ignore_permissions=True)
        frappe.db.commit()

        frappe.publish_realtime(
            "pipeline_progress",
            {"name": doc.name, "status": "Failed", "error": str(e)},
            doctype="Pipeline Run",
            docname=doc.name,
        )


def _update_status(doc, status):
    """Update doc status and publish realtime event."""
    doc.status = status
    doc.save(ignore_permissions=True)
    frappe.db.commit()

    frappe.publish_realtime(
        "pipeline_progress",
        {"name": doc.name, "status": status},
        doctype="Pipeline Run",
        docname=doc.name,
    )


def _run_airbyte_sync(doc):
    """Authenticate to Airbyte API, trigger sync, poll until done.

    Uses AirbyteClient so auth and the API base path stay in one place — the
    application token only works against the public API (/api/public/v1).
    """
    settings = frappe.get_single("EPM Settings")

    client = AirbyteClient(
        settings.airbyte_api_url,
        settings.airbyte_client_id,
        settings.get_password("airbyte_client_secret"),
    )
    connection_id = settings.airbyte_connection_id

    # Trigger sync job
    job = client.request(
        "POST",
        "/jobs",
        json_body={"connectionId": connection_id, "jobType": "sync"},
    )
    job_id = str(job["jobId"])

    # Poll until complete
    job_status = ""
    for _ in range(120):  # max 60 minutes (30s intervals)
        time.sleep(30)
        job_data = client.request("GET", f"/jobs/{job_id}")
        job_status = job_data.get("status", "")

        if job_status == "succeeded":
            return job_id, job_data.get("rowsSynced", 0)
        elif job_status in ("failed", "cancelled"):
            raise Exception(f"Airbyte sync {job_status}: {job_data}")

    # Loop exhausted without a terminal status — don't report success with 0 rows.
    raise Exception(
        f"Airbyte sync did not finish within 60 minutes "
        f"(job {job_id}, last status '{job_status or 'unknown'}')."
    )


def _run_dbt_build(doc):
    """Run dbt build via subprocess, return summary string."""
    settings = frappe.get_single("EPM Settings")
    project_path = settings.dbt_project_path

    result = subprocess.run(
        dbt_build_command(_dbt_bin(), project_path, None, site_vars=site_dbt_vars()),
        capture_output=True,
        text=True,
        timeout=300,
        cwd=project_path,
    )

    output = result.stdout + "\n" + result.stderr

    if result.returncode != 0:
        raise Exception(f"dbt build failed (rc={result.returncode}):\n{output[-2000:]}")

    # Parse summary line like "Completed successfully. 42 pass, 0 warn, 0 error"
    summary = ""
    for line in output.split("\n"):
        if "pass" in line.lower() and ("warn" in line.lower() or "error" in line.lower()):
            summary = line.strip()
            break

    return summary or output[-500:]
