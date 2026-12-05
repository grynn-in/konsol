"""Assertion Run — runs the dbt close assertion suite and records each step.

Mirrors the frappe/press build-state pattern: a parent doc with a child table
(`Assertion Step`) of per-check rows, a status Select rendered as a colored
indicator, and a streamed log via frappe.publish_realtime.
"""
import contextlib
import contextvars
import json
import os
import subprocess

import frappe
from frappe.model.document import Document

from konsol.assertion_status import (captures_rows, is_assertion, run_status,
                                     severity_of, step_status)
from konsol.period_status import OPEN, PeriodNotDeclared, assert_declared, period_row


def _assert_year_declared(fiscal_year):
    """Refuse a fiscal year with no EPM Fiscal Year row.

    A year-only Assertion Run (no period) still counts toward
    ``fiscal_calendar.periods_in_use``, so it must not name a year nobody
    declared (konsol#189, PR#191 review finding 8). Checks existence only:
    it must never declare one (declaring is EPM Fiscal Year's job).
    """
    if not frappe.db.exists("EPM Fiscal Year", {"fiscal_year": fiscal_year}):
        frappe.throw(
            frappe._("FY{0} is not declared: create it in EPM Fiscal Year.").format(fiscal_year),
            PeriodNotDeclared,
        )


#: Result and sign-off fields a new run must never carry in (konsol#305 A02b).
#: With R3 the Analyst may create a run; measured live 25 Sep 2026, a run
#: inserted with status "Green" and signoff_status "Signed Off" saved as sent,
#: because read_only only guards the form. A test keeps this list equal to the
#: doctype's read_only fields, less title, status, signoff_status, triggered_by.
NEW_RUN_BLANK_FIELDS = (
    "total", "passed", "failed", "errored", "warned",
    "signed_off_by", "signed_off_at", "override_reason", "acknowledgement",
    "warnings_at_signoff", "affected_by", "started_at", "completed_at", "duration_seconds",
    "log", "not_applicable",
)


#: Sign-off fields: only sign_off_close writes them (A48). Measured live 25 Sep
#: 2026 (A22): frappe.client.set_value by the Close Lead stored a forged
#: "Signed Off" / "Overridden", and every gate reads signoff_status.
#: affected_by (A27) goes with them: it records why a run became "Re-sign
#: Needed", so it changes only with signoff_status, through the same writer.
SIGNOFF_FIELDS = ("signoff_status", "signed_off_by", "signed_off_at", "override_reason",
                  "acknowledgement", "warnings_at_signoff", "affected_by")
#: Result fields: only the worker (run_close_assertions) writes them (A48).
#: log (A62) is the dbt output, the run's evidence: a Close Lead could rewrite
#: a signed run's log with set_value. Its checkpoints and the reaper's note use
#: frappe.db.set_value, which skips validate.
RESULT_FIELDS = ("status", "total", "passed", "failed", "errored", "warned",
                 "started_at", "completed_at", "duration_seconds", "log", "not_applicable")

#: Scope and origin: set at insert, never changed after, by any writer (A50).
#: Found live by A48: set_value(fiscal_period=N) by the Close Lead MOVED a
#: signed run, and latest_close_run / signoff_gate, which find a period's runs
#: by fiscal_year/fiscal_period, then read that other period as signed.
#: title (A62) is set by trigger_close_run at insert and names the run.
#: The fingerprint of the numbers the run checked (konsol#338) is set there
#: too: a changed fingerprint would hide a change from the build check.
SCOPE_FIELDS = ("fiscal_year", "fiscal_period", "pipeline_run", "triggered_by", "title",
                "numbers_fingerprint", "fingerprint_as_of", "fingerprint_error")
#: The fields of an Assertion Step row. The results table changes only inside
#: the worker (A50): a save with edited rows could rewrite which checks failed.
STEP_FIELDS = ("assertion", "dimension", "status", "rows_failed", "severity", "message",
               "failures_table", "sample_rows")

SIGNOFF_WRITER = "sign-off"
WORKER_WRITER = "worker"
#: What each writer may change. A writer changing the other's fields is refused.
_WRITER_FIELDS = {SIGNOFF_WRITER: SIGNOFF_FIELDS, WORKER_WRITER: RESULT_FIELDS}

# The writer is held in a context variable, not in doc.flags: it is set only by
# server code in this module, a request cannot carry it, and it names one run.
# reap_stale_close_runs and the log checkpoint write with frappe.db.set_value,
# which does not call validate, so they need no writer.
_writer = contextvars.ContextVar("assertion_run_writer", default=None)


@contextlib.contextmanager
def writing(writer, run_name):
    """Mark saves of ``run_name`` inside the block as made by ``writer``."""
    if writer not in _WRITER_FIELDS:
        raise ValueError("Unknown Assertion Run writer %r" % (writer,))
    token = _writer.set((writer, run_name))
    try:
        yield
    finally:
        _writer.reset(token)


def active_writer():
    """The (writer, run name) in force, or None."""
    return _writer.get()


def _norm(value):
    """A value as the database holds it, so a Desk save that sends a datetime
    as a string or a whole Float as an int is not a change."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    try:
        return float(value)
    except (TypeError, ValueError):
        return str(value)


def _norm_scope(value):
    """A scope value as the database holds it: Frappe stores an empty Int as 0
    and an empty Link as NULL, so 0, "" and None are the same empty scope."""
    value = _norm(value)
    return None if value == 0 else value


def _steps(rows):
    """The results table as comparable tuples, in row order. Rows are child
    Documents on a real save and dicts from a Desk payload; both have .get."""
    return [tuple(_norm(row.get(f)) for f in STEP_FIELDS) for row in (rows or [])]


class AssertionRun(Document):
    def before_insert(self):
        """A new run starts Queued, unsigned, with no results, triggered by
        the caller, whatever the insert request carried (A02b). Only the
        worker and sign_off_close fill these in, on later saves.

        Only trigger_close_run may create a run (A02c): it also enqueues the
        suite, so a run inserted any other way would sit Queued with no job and
        block every other run until the reaper errors it."""
        if not getattr(self.flags, "started_by_trigger", False):
            frappe.throw(frappe._("Start a close run with Run checks (trigger_close_run), not by creating the record."))
        for field in NEW_RUN_BLANK_FIELDS:
            self.set(field, None)
        self.status = "Queued"
        self.signoff_status = "Not Signed Off"
        self.set("results", [])
        self.triggered_by = frappe.session.user

    def validate(self):
        """The year, and the period when one is given, must be declared: an
        undeclared one is refused before the run starts (konsol#189). Unlike
        a doctype that writes into the period, an Assertion Run only reads
        data, so the rule is declared, not open.

        Gated to the declared scope, not every save (PR#191 review finding
        5): a year-only run is stored with fiscal_period=0 (Frappe stores an
        empty Int as 0). The worker and sign-off reload the run and save it
        again; if that re-ran the check against period 0, a year with no
        Opening period would refuse its own worker save and the run would
        stay Queued forever, blocking every other run behind the
        concurrency guard. So the check runs only on insert, or when
        fiscal_year/fiscal_period actually changed from the saved version —
        a later status/result save is not re-gated.

        The frozen fields are checked on every save of a stored run (A48,
        A50). A stored run's scope never changes (A50); the declared check
        still runs first on a scope change, so moving a run to an undeclared
        period is refused as undeclared, and to a declared one as a move.
        """
        self._refuse_unflagged_changes()
        if (self.is_new() or self.has_value_changed("fiscal_year")
                or self.has_value_changed("fiscal_period")):
            if self.fiscal_year and self.fiscal_period not in (None, ""):
                assert_declared(self.fiscal_year, self.fiscal_period)
            elif self.fiscal_year:
                _assert_year_declared(self.fiscal_year)
        self._refuse_scope_change()

    def _refuse_scope_change(self):
        """Refuse any change to a stored run's scope or origin, whoever saves
        it (A50). No writer moves a run: the worker and sign-off only reload
        and save it."""
        if self.is_new():
            return
        before = self.get_doc_before_save()
        if before is None:
            return
        moved = [f for f in SCOPE_FIELDS
                 if _norm_scope(before.get(f)) != _norm_scope(self.get(f))]
        if moved:
            verb = "are" if len(moved) > 1 else "is"
            frappe.throw(frappe._(
                "Assertion Run {0}: {1} {2} fixed when the run starts and cannot be changed. "
                "Run the checks for the other period instead. Nothing was saved.").format(
                    self.name, ", ".join(moved), verb))

    def _refuse_unflagged_changes(self):
        """Refuse a change to a sign-off or result field made by anyone but
        its writer (A48). frappe.client.set_value and save both come here."""
        if self.is_new():
            return
        before = self.get_doc_before_save()
        if before is None:
            # Frappe loads the saved version on every save of a stored row; it
            # is None only when the row no longer exists, so there is nothing
            # to forge. has_value_changed treats this case the same way.
            return
        changed = [f for f in SIGNOFF_FIELDS + RESULT_FIELDS
                   if _norm(before.get(f)) != _norm(self.get(f))]
        # The results table belongs to the worker, like the counts it feeds (A50).
        if _steps(before.get("results")) != _steps(self.get("results")):
            changed.append("results")
        if not changed:
            return
        active = _writer.get()
        allowed = ()
        if active and active[1] == self.name:
            allowed = _WRITER_FIELDS[active[0]]
        if active and active[1] == self.name and active[0] == WORKER_WRITER:
            allowed = allowed + ("results",)
        refused = [f for f in changed if f not in allowed]
        if not refused:
            return
        # Each refused field names its own writer (A51): a results or status
        # change is never fixed by signing off.
        signoff = [f for f in refused if f in SIGNOFF_FIELDS]
        result = [f for f in refused if f not in SIGNOFF_FIELDS]
        parts = []
        if signoff:
            parts.append(frappe._("{0} can only be changed by Sign off (sign_off_close)").format(
                ", ".join(signoff)))
        if result:
            parts.append(frappe._("{0} can only be changed by running the checks").format(
                ", ".join(result)))
        frappe.throw(frappe._("Assertion Run {0}: {1}. Nothing was saved.").format(
            self.name, "; ".join(str(p) for p in parts)))

    def on_trash(self):
        """Only a run that never started may be deleted (A51).

        A finished run (Green/Amber/Red/Error), a Running one, and any signed
        one (including Re-sign Needed) is the record of the checks and the
        close. Found by A50: deleting a newer unsigned run made an older signed
        run the one latest_close_run returns, so the period read as signed.
        frappe.delete_doc calls on_trash even with force=True, so this holds
        for every delete path through the API. A Queued run with no results
        and no sign-off may still be removed."""
        signoff = self.signoff_status or "Not Signed Off"
        if signoff != "Not Signed Off":
            message = frappe._("Assertion Run {0} cannot be deleted: it is {1}, and a signed run "
                               "is the record of the close. Nothing was deleted.").format(
                                   self.name, signoff)
        elif self.status != "Queued":
            message = frappe._("Assertion Run {0} cannot be deleted: it is {1}, and a started or "
                               "finished run is the record of the checks. Nothing was deleted.").format(
                                   self.name, self.status)
        elif self.get("results"):
            message = frappe._("Assertion Run {0} cannot be deleted: it already has results, so it "
                               "has started. Nothing was deleted.").format(self.name)
        else:
            return
        frappe.throw(message)


# --- dimension classification (filename/keyword -> bucket) ---------------
def _classify(name):
    n = name.lower()
    if "ownership" in n:
        return "Ownership"
    if any(k in n for k in ("cta", "rate", "currency", "fx")):
        return "FX"
    if any(k in n for k in ("ic_", "consolidat", "nci", "equity", "elimination",
                            "fctb", "balance", "bs_", "end_to_end")):
        return "Consolidation"
    if any(k in n for k in ("null", "schema", "chart", "unique", "valid")):
        return "Data Quality"
    return "Other"


def _manifest_nodes(project_path):
    """dbt's manifest nodes, or {} — used only to read each test's severity.

    Never raises: a missing or unreadable manifest degrades `severity_of` to
    reading the observed status, it must not fail a finished run.
    """
    try:
        with open(os.path.join(project_path, "target", "manifest.json")) as fh:
            return json.load(fh).get("nodes") or {}
    except Exception:  # noqa: BLE001
        return {}


def _dbt_bin():
    """Absolute path to the dbt binary in the bench venv.

    The web/worker processes don't have the venv's bin on PATH, so a bare
    `dbt` raises FileNotFoundError. Fall back to `dbt` only if the venv copy
    isn't present.
    """
    candidate = os.path.join(frappe.utils.get_bench_path(), "env", "bin", "dbt")
    return candidate if os.path.exists(candidate) else "dbt"


def _site_vars_argv():
    """``["--vars", <payload>]``: the site's declaration for ``dbt test``.

    konsol#167 (option A, decided by Deepak Pai, 27 Nov 2026): a singular
    test that reads var('dimensions') or var('base_measures') compiles against
    the site's columns, not the product defaults dbt_project.yml carries.
    Raises TrialBalanceMeasuresNotDeclared when no trial-balance measures are
    declared (konsol#230). run_close_assertions calls it inside its try, so
    the run ends as Error with the message in its log and its one result.
    """
    from konsol.build_command import render_dbt_vars
    from konsol.dbt_config import site_dbt_vars

    return ["--vars", render_dbt_vars(site_dbt_vars())]


@frappe.whitelist(methods=["POST"])
def trigger_close_run(fiscal_year=None, fiscal_period=None):
    """Create an Assertion Run and enqueue the assertion suite.

    This writes — it inserts an Assertion Run, commits, and enqueues
    `run_close_assertions` on the long queue — so it is POST-only. Starting a
    run is not the sign-off: the Close Lead (`EPM Admin`), the Group
    Accountant (`EPM Analyst`) and System Manager may all trigger it (R3,
    konsol#297); only the Close Lead and System Manager may sign it off
    (`sign_off_close`, which enforces write on Assertion Run). The gate comes
    before the "already in progress" check, so a user without the role is
    refused whatever the run state, rather than learning from the error which
    runs are live.

    Refuses a period that is not Open (A59): a new run on a Closed or Locked
    period would become its latest run, unsigned, and the closed period would
    read as not signed off. The period is read (locking, period_row) before
    anything is inserted, and ahead of the "already in progress" check so the
    closed period is the reason named.

    Refuses to start if another run is already Queued/Running — only one
    assertion suite may run at a time (concurrent `dbt test` would contend on
    the warehouse and produce confusing interleaved state).
    """
    frappe.only_for(("EPM Admin", "EPM Analyst", "System Manager"))
    # konsol#170: `dbt test` shares the dbt project with every build, so the
    # start takes the same single-flight gate as start_run and a governed
    # build: under the named lock, refuse while any dbt run is active, and
    # insert this run (which then counts as active) before releasing it.
    # The lock commits on entry, so it comes before the locking period read.
    from konsol.orchestrator.api import _assert_no_active_run, single_flight_lock

    with single_flight_lock():
        if fiscal_year not in (None, "") and fiscal_period not in (None, "", 0):
            period = period_row(fiscal_year, fiscal_period)
            if period["status"] != OPEN:
                frappe.throw(frappe._("FY{0} {1} is {2}; reopen it to run the checks. "
                                      "Nothing was started.").format(
                                          fiscal_year, period["code"], period["status"]),
                             title=frappe._("Period not open"))
        active = frappe.db.get_value("Assertion Run", {"status": ["in", ("Queued", "Running")]}, "name")
        if active:
            frappe.throw(
                frappe._("A close run is already in progress: {0}. Wait for it to finish before starting another.").format(active),
                title=frappe._("Run already in progress"),
            )
        _assert_no_active_run()

        doc = frappe.get_doc(
            {
                "doctype": "Assertion Run",
                "status": "Queued",
                "fiscal_year": fiscal_year,
                "fiscal_period": fiscal_period,
                "triggered_by": frappe.session.user,
                "title": frappe.utils.now(),
            }
        )
        # konsol#338: the fingerprint of the numbers these checks will read, so a
        # later build voids the sign-off only if they changed. A failed read is
        # written on the run (fingerprint_error); sign_off_close refuses it.
        from konsol.close import fingerprint
        fingerprint.stamp_new_run(doc)
        doc.flags.started_by_trigger = True
        doc.insert(ignore_permissions=True)
        frappe.db.commit()
    frappe.enqueue(
        "konsol.consolidation.doctype.assertion_run.assertion_run.run_close_assertions",
        queue="long",
        timeout=900,
        close_run=doc.name,
    )
    return doc.name


# Runs older than this with no terminal status are treated as dead. Kept above
# the 900s job timeout so a legitimately-long run is never reaped mid-flight.
STALE_MINUTES = 20


def reap_stale_close_runs():
    """Scheduled: mark long-stuck Assertion Runs as Error.

    The concurrency guard in trigger_close_run() blocks new runs while one is
    Queued/Running. If a worker dies mid-run, that record would stay Running
    forever and wedge the guard permanently. This sweep releases it.
    """
    cutoff = frappe.utils.add_to_date(frappe.utils.now_datetime(), minutes=-STALE_MINUTES)
    stale = frappe.get_all(
        "Assertion Run",
        filters={"status": ["in", ("Queued", "Running")], "modified": ["<", cutoff]},
        pluck="name",
    )
    reaped = []
    for name in stale:
        # The list above is a plain read: a job's locking read may have moved
        # this run Queued -> Running (or a run finished) and committed since.
        # Re-read it FOR UPDATE and reap it only if it is still stale, or a
        # live dbt test would be marked Error (konsol#170 re-review).
        row = frappe.db.get_value("Assertion Run", name, ["status", "modified", "log"],
                                  for_update=True, as_dict=True)
        if not row or row.status not in ("Queued", "Running") or row.modified >= cutoff:
            continue
        frappe.db.set_value(
            "Assertion Run", name,
            {"status": "Error",
             "log": f"{row.log or ''}\n[reaper] marked Error: no progress for >{STALE_MINUTES}m"},
            update_modified=False,
        )
        reaped.append(name)
    stale = reaped
    if stale:
        frappe.db.commit()
        frappe.logger().info(f"Assertion Run reaper: marked {len(stale)} stale run(s) Error: {stale}")
    return stale


def _emit(name, **payload):
    payload["run"] = name
    frappe.publish_realtime("close_run_update", payload, doctype="Assertion Run", docname=name)


# --- Sign-off gate (PRD §6.10 §4) ----------------------------------------
# A close is "signed off" only via sign_off_close(): a Green run signs off
# cleanly; a Red/Error run is blocked unless an EPM Admin supplies a reason
# (audited as an Overridden sign-off). Queued/Running can't be signed off.
OVERRIDE_ROLES = {"System Manager", "EPM Admin"}
# Amber is terminal (konsol#265): a run with warnings and no failures has
# finished, and latest_close_run must be able to see it.
TERMINAL_STATUSES = ("Green", "Amber", "Red", "Error")
# "Acknowledged" is an Amber close signed with a written acknowledgement. It
# counts as signed off — warnings do not block a close — but it is a distinct
# state so a list of closes shows which were signed over outstanding warnings.
SIGNED_STATES = ("Signed Off", "Acknowledged", "Overridden")
# "Re-sign Needed" (A27, A63; #303 point 4) is a run whose sign-off stopped
# counting because a period was reopened, or the period's data changed, after
# it; affected_by says which. It is NOT a signed state, so
# latest_close_run users and assert_close_signed_off read it as unsigned, and
# sign_off_close refuses it: the checks must run again (Problems 9).
RE_SIGN_NEEDED = "Re-sign Needed"


def latest_close_run(fiscal_year, fiscal_period):
    """Most recent terminal Assertion Run for a period, or None.

    Ordered by completion time (not creation): a run is created Queued and only
    later becomes terminal, so a re-run that finishes later is authoritative.
    """
    rows = frappe.get_all(
        "Assertion Run",
        filters={"fiscal_year": fiscal_year, "fiscal_period": fiscal_period,
                 "status": ["in", TERMINAL_STATUSES]},
        fields=["name", "status", "signoff_status", "failed", "errored"],
        order_by="completed_at desc, creation desc",
        limit=1,
    )
    return rows[0] if rows else None


def _failed_assertion_names(close_run, limit=10):
    return frappe.get_all(
        "Assertion Step",
        filters={"parent": close_run, "status": ["in", ("Fail", "Error")]},
        pluck="assertion",
        limit=limit,
        order_by="modified desc",
    )


#: How many warned assertion names are listed verbatim on a signature. Beyond
#: this the record says so rather than quietly stopping at the limit.
WARNING_NAME_LIMIT = 50


def _warned_assertion_names(close_run, limit=WARNING_NAME_LIMIT):
    """The assertions that warned — named in the acknowledgement prompt and
    recorded on the signature (konsol#265)."""
    return frappe.get_all(
        "Assertion Step",
        filters={"parent": close_run, "status": "Warn"},
        pluck="assertion",
        order_by="assertion asc",
        limit=limit,
    )


def _warning_summary(names, total):
    """The warned assertions as one auditable line.

    `total` is the run's own counter, not `len(names)`: the name list is capped,
    and a record that silently stopped at the cap would understate what was
    outstanding at the moment of signature.
    """
    if not total:
        return None
    text = ", ".join(names) or "(see the run's results)"
    if total > len(names):
        text += frappe._(" … and {0} more ({1} warnings in total)").format(
            total - len(names), total)
    return text


#: A65: how sign_off_close's data-change refusal starts. close-ui's sign-off
#: machine exports the same text (signoffMachine.js DATA_CHANGED_REFUSAL) and
#: reloads the summary on it; test_close_signoff_wiring.py pins the two.
DATA_CHANGED_REFUSAL = "Re-run the checks before signing"


@frappe.whitelist(methods=["POST"])
def sign_off_close(close_run, override_reason=None, acknowledgement=None):
    """Sign off a Assertion Run — the reconciliation gate.

    POST-only: it writes the signature and commits (konsol#305 Problems 10).
    A sign-off is for a period: a year-only run is refused, and the period's
    gates (``konsol.close.signoff_gate.assert_can_sign``: configuration gaps,
    the order gate, completeness) must pass before anything changes (A22,
    story 9.2). They run ahead of the status branches, so neither an
    acknowledgement nor an override reason gets past a blocked period.

    Green  -> signed off (caller must have write on Assertion Run).
    Amber  -> warnings only (konsol#265): not blocked and no override role, but
              an `acknowledgement` is required -> "Acknowledged", recorded with
              the list of assertions that were warning at the time.
    Red/Error -> BLOCKED, unless the caller is an EPM Admin / System Manager AND
                 supplies a reason -> recorded as an audited "Overridden" sign-off.
    Queued/Running -> rejected (run not finished).
    A period that is not Open (Closed, Locked) -> rejected before the gates (A59).
    A run that did not START after the period's ``data_changed_at`` (a TB or
    TB exception submitted or cancelled, or an amount basis set, after the
    checks started) -> rejected before the gates (A63, A65): the signature
    would cover data the run may never have read. A change made while the run
    executed counts, however late the run completed; a terminal run with no
    ``started_at`` is refused while a change is recorded. A blank
    ``data_changed_at`` never refuses.
    """
    # Enforce write access BEFORE we switch to ignore_permissions for the save
    # (the sign-off fields are read_only, so the save itself must bypass perms).
    frappe.has_permission("Assertion Run", "write", doc=close_run, throw=True)

    # Row lock so two concurrent sign-offs can't both pass the idempotency check.
    frappe.db.get_value("Assertion Run", close_run, "name", for_update=True)
    doc = frappe.get_doc("Assertion Run", close_run)

    if doc.signoff_status in SIGNED_STATES:
        frappe.throw(
            frappe._("Assertion Run {0} is already {1}.").format(close_run, doc.signoff_status),
            title=frappe._("Already signed off"))

    if doc.signoff_status == RE_SIGN_NEEDED:
        frappe.throw(
            frappe._("This run's sign-off no longer counts: {0}. Run the checks again, "
                     "then sign off the new run.").format(doc.affected_by),
            title=frappe._("Sign-off blocked"))

    if doc.status in ("Queued", "Running"):
        frappe.throw(
            frappe._("Assertion Run {0} is still {1} — wait for it to finish before signing off.")
            .format(close_run, doc.status))

    if doc.fiscal_period in (None, "", 0):
        frappe.throw(
            frappe._("A sign-off is for a period; run {0} has none. Run the checks for a period and sign that run off.")
            .format(close_run), title=frappe._("Sign-off blocked"))
    # A59: a Closed or Locked period is not signed; reopening it is the way on.
    period = period_row(doc.fiscal_year, doc.fiscal_period)
    if period["status"] != OPEN:
        frappe.throw(
            frappe._("FY{0} {1} is {2}; reopen it to sign off. Nothing was signed.").format(
                doc.fiscal_year, period["code"], period["status"]),
            title=frappe._("Sign-off blocked"))
    # konsol#338: no signed run without the fingerprint of the numbers it
    # checked, or a later build could not tell whether they changed.
    if not doc.numbers_fingerprint:
        frappe.throw(
            frappe._("This run has no fingerprint of the numbers it checked: {0}. "
                     "Run the checks again, then sign off the new run. Nothing was signed.").format(
                         doc.fingerprint_error or frappe._("it started before fingerprints were "
                                                            "recorded")),
            title=frappe._("Sign-off blocked"))
    # Imported here: signoff_gate reads assertion_run's TERMINAL_STATUSES.
    from konsol.close import signoff_gate, signoff_model
    # A63 (#305-R2b-3): a signature covers only the data its run checked.
    # A65: the run must have STARTED after the change. A66: the rule lives in
    # signoff_model.data_change_problem, which the summary uses too.
    change = signoff_gate.data_change(doc.fiscal_year, doc.fiscal_period)
    changed = signoff_model.data_change_problem(
        frappe.utils.get_datetime(doc.started_at) if doc.started_at else None,
        dict(change, data_changed_at=frappe.utils.get_datetime(change["data_changed_at"])
             if change.get("data_changed_at") else None))
    if changed and changed["code"] == signoff_model.NO_START_TIME:
        # A terminal run with no started_at cannot show it followed the
        # change, so it is refused rather than assumed current.
        frappe.throw(
            frappe._("{0}: {1}, and this run has no start time, so it cannot show it "
                     "started after that change.").format(DATA_CHANGED_REFUSAL, changed["what"]),
            title=frappe._("Sign-off blocked"))
    if changed:
        frappe.throw(
            frappe._("{0}: {1}, after these checks started.").format(
                DATA_CHANGED_REFUSAL, changed["what"]),
            title=frappe._("Sign-off blocked"))
    signoff_gate.assert_can_sign(doc.fiscal_year, doc.fiscal_period)

    # #305-W3-8 option B: the period's intercompany line is re-read after the
    # gates and decides, with the dbt result, what the signature actually
    # covers. An IC line that could not be checked refuses the signature
    # before anything is written (W3-P4): the stronger failure mode, since an
    # unknown state must never be signed over silently.
    ic = signoff_gate.intercompany(doc.fiscal_year, doc.fiscal_period)
    unchecked = signoff_model.ic_problem(ic)
    if unchecked:
        frappe.throw(unchecked["message"], title=frappe._("Sign-off blocked"))
    # #305-W5-2 (story 8.4): the commentary-threshold line, re-read here the
    # same way: a line that could not be checked refuses the signature; a
    # Green run with headings above the threshold and no commentary is Amber.
    commentary = signoff_gate.commentary(doc.fiscal_year, doc.fiscal_period)
    unchecked = signoff_model.commentary_problem(commentary)
    if unchecked:
        frappe.throw(unchecked["message"], title=frappe._("Sign-off blocked"))
    status = signoff_model.effective_status(doc.status, ic, commentary)
    ic_text = signoff_model.ic_warning(ic)
    commentary_text = signoff_model.commentary_warning(commentary)

    # Recorded on every path, not only the Amber one: a Red close overridden
    # with 12 warnings outstanding must say so too, or the stronger gate ends
    # up with the weaker record.
    warnings = _warning_summary(_warned_assertion_names(close_run) if doc.warned else [],
                                doc.warned or 0)
    warnings = "; ".join(w for w in (warnings, ic_text, commentary_text) if w) or None

    ack = None
    if acknowledgement and status != "Amber":
        # Refused rather than dropped: a whitelisted call that returns success
        # having stored nothing is exactly the silent fallback this issue is about.
        frappe.throw(
            frappe._("An acknowledgement applies only to an Amber close; run {0} is {1}.")
            .format(close_run, status), title=frappe._("Nothing to acknowledge"))

    if status == "Green":
        new_state = "Signed Off"
        reason = None
    elif status == "Amber":
        # konsol#265 option C (and #305-W3-8: a Green run with intercompany
        # pairs over tolerance is treated the same way). Warnings do not
        # block the close and do not need the override role — that stays for
        # Red, which must remain the stronger gate. They do need a written
        # acknowledgement, so the close record carries what was outstanding
        # AND why it was signed anyway.
        ack = (acknowledgement or "").strip()
        if not ack:
            # S2 (review-w3): a Green run with only the intercompany line
            # over tolerance has doc.warned == 0; the count shown here must
            # include that line, or the refusal claims "0 warning(s)" while
            # naming one.
            # #305-W5-2: the commentary line counts as one more, the same way.
            warning_count = ((doc.warned or 0) + (1 if ic_text else 0)
                             + (1 if commentary_text else 0))
            frappe.throw(
                frappe._("This close has {0} warning(s): {1}. Acknowledge them to sign off.")
                .format(warning_count, warnings or "(see the run's results)"),
                title=frappe._("Acknowledgement required"))
        new_state = "Acknowledged"
        reason = None
    else:
        # Red or Error — gated override: require an override role FIRST, then a reason.
        if not (OVERRIDE_ROLES & set(frappe.get_roles())):
            frappe.throw(
                frappe._("Only an EPM Admin may override a {0} close sign-off.").format(doc.status),
                exc=frappe.PermissionError, title=frappe._("Sign-off blocked"))
        reason = (override_reason or "").strip()
        if not reason:
            failing = ", ".join(_failed_assertion_names(close_run)) or "(see results)"
            frappe.throw(
                frappe._("Close is not reconciled (status {0}). Failing assertions: {1}. "
                         "Provide a reason to override.").format(doc.status, failing),
                title=frappe._("Override reason required"))
        new_state = "Overridden"

    doc.signoff_status = new_state
    doc.signed_off_by = frappe.session.user
    doc.signed_off_at = frappe.utils.now_datetime()
    doc.override_reason = reason
    doc.acknowledgement = ack
    doc.warnings_at_signoff = warnings
    with writing(SIGNOFF_WRITER, doc.name):
        doc.save(ignore_permissions=True)
    # #305-W2-1: the Close Event is written in the same transaction, after
    # the save and before the commit, so there is never a signature without
    # its event. A writer failure propagates uncaught (E10-P11) and rolls
    # the signature back with it.
    from konsol.close import close_event
    close_event.record("signed_off", doc.fiscal_year, doc.fiscal_period, "Assertion Run",
                        doc.name, reason=reason or ack,
                        detail={"signoff_status": new_state, "run_status": doc.status,
                                "warnings": warnings or None,
                                "numbers_fingerprint": doc.numbers_fingerprint,
                                "intercompany": {"state": ic["state"],
                                                 "over_tolerance": signoff_model.ic_over_tolerance(ic),
                                                 "sent_back_open": ic.get("sent_back_open")},
                                "commentary": {"state": commentary["state"],
                                               "required_missing":
                                                   commentary.get("required_missing")}})
    frappe.db.commit()
    return {"signoff_status": new_state, "signed_off_by": doc.signed_off_by}


#: Who may reject a signature (#305-W5-1): the Close Lead, the roles that
#: sign (signoff_api.sign's only_for). Defined here only: signoff_api imports it
#: for can_reject, and its reject endpoint's only_for literal is held equal by a test.
REJECT_ROLES = {"EPM Admin", "System Manager"}
#: The signature fields a reject clears; signoff_status goes to "Not Signed Off".
_SIGNATURE_FIELDS = ("signed_off_by", "signed_off_at", "override_reason", "acknowledgement",
                     "warnings_at_signoff")


def _text(value):
    return None if value in (None, "") else str(value)


def reject_signoff(close_run, reason):
    """Reject a signed run back to "Not Signed Off" (#305-W5-1, Deepak Pai
    6 Oct 2026; story 9.4, #157).

    The Close Lead sends the period back with a typed ``reason``. The run's
    signature fields are cleared through the sign-off writer, and one
    ``signoff_rejected`` Close Event is written in the same transaction. The
    event keeps what was rejected (the signature's state, signer, time and
    text) and names the preparer, the user who triggered the run: they get the
    "sent back" My work item until a later signature
    (``mywork_model.signoff_sent_back_items``). Rejected: a new "Rejected"
    run state; a comment that changes nothing.

    Refused before anything is written: a caller who is not the Close Lead, a
    blank reason, a run that is not signed (Not Signed Off, Re-sign Needed),
    and a period that is not Open (reopen it first: a closed period must not
    hold an unsigned run).

    Not whitelisted: ``signoff_api.reject`` is the only door, and it refuses a
    run that is no longer the period's latest (A58).
    """
    if not (REJECT_ROLES & set(frappe.get_roles())):
        frappe.throw(frappe._("Only the Close Lead may reject a sign-off.").format(),
                     exc=frappe.PermissionError, title=frappe._("Reject refused").format())
    reason = (reason or "").strip()
    if not reason:
        frappe.throw(frappe._("Give the reason the sign-off is rejected: the preparer reads "
                              "it. Nothing was changed.").format(),
                     title=frappe._("Reason required").format())
    frappe.has_permission("Assertion Run", "write", doc=close_run, throw=True)

    frappe.db.get_value("Assertion Run", close_run, "name", for_update=True)
    doc = frappe.get_doc("Assertion Run", close_run)
    if doc.signoff_status not in SIGNED_STATES:
        frappe.throw(
            frappe._("Assertion Run {0} is {1}; only a signed, acknowledged or overridden run "
                     "can be rejected. Nothing was changed.").format(
                         close_run, doc.signoff_status or "Not Signed Off"),
            title=frappe._("Reject refused").format())
    period = period_row(doc.fiscal_year, doc.fiscal_period)
    if period["status"] != OPEN:
        frappe.throw(
            frappe._("FY{0} {1} is {2}; reopen it to reject its sign-off. Nothing was "
                     "changed.").format(doc.fiscal_year, period["code"], period["status"]),
            title=frappe._("Reject refused").format())

    detail = {"signoff_status": doc.signoff_status, "run_status": doc.status,
              "preparer": doc.triggered_by or None,
              "numbers_fingerprint": doc.numbers_fingerprint or None}
    for field in _SIGNATURE_FIELDS:
        detail[field] = _text(getattr(doc, field))
    doc.signoff_status = "Not Signed Off"
    for field in _SIGNATURE_FIELDS:
        setattr(doc, field, None)
    with writing(SIGNOFF_WRITER, doc.name):
        doc.save(ignore_permissions=True)
    # Same transaction as the save, before the commit (#305-W2-1): never a
    # reject without its event. A writer failure propagates uncaught.
    from konsol.close import close_event
    close_event.record("signoff_rejected", doc.fiscal_year, doc.fiscal_period, "Assertion Run",
                       doc.name, reason=reason, detail=detail)
    frappe.db.commit()
    return {"signoff_status": doc.signoff_status}


def assert_close_signed_off(fiscal_year, fiscal_period):
    """Gate hook: raise unless the period's latest Assertion Run is signed off
    (Green) or audited-overridden.

    NOTE: this is the integration point for the budget/consolidation approval
    chain (PRD §6.5). §6.5 is not built yet, so there is no caller in this PR —
    wire `assert_close_signed_off(year, period)` into the approval transition
    when §6.5 lands. The sign-off *action* itself is already gated by
    sign_off_close() above.
    """
    run = latest_close_run(fiscal_year, fiscal_period)
    if not run:
        frappe.throw(
            frappe._("No completed Assertion Run for {0}-{1}. Run the close assertion suite before sign-off.")
            .format(fiscal_year, fiscal_period),
            title=frappe._("Close not asserted"))
    if run.signoff_status == RE_SIGN_NEEDED:
        # A66: say why the signature stopped counting (a reopen, a data change).
        affected_by = frappe.db.get_value("Assertion Run", run.name, "affected_by")
        frappe.throw(
            frappe._("Close {0}-{1} needs a new sign-off: {2}. Run the checks again, "
                     "then sign off the new run.").format(fiscal_year, fiscal_period, affected_by),
            title=frappe._("Close sign-off required"))
    if run.signoff_status not in SIGNED_STATES:
        failing = ", ".join(_failed_assertion_names(run.name)) or "(see results)"
        frappe.throw(
            frappe._("Close {0}-{1} is not signed off (run {2}, status {3}). Failing: {4}.")
            .format(fiscal_year, fiscal_period, run.name, run.status, failing),
            title=frappe._("Close sign-off required"))
    return run.name


def _not_applicable_checks():
    """konsol#579 option B, chosen under the standing rule on 21 Nov 2026
    (rejected: tests that guard themselves, because a skipped check reads as
    Pass; and creating the gold tables empty, a second DDL source that breaks
    the isolated scope). The allocation checks read gold_cost_allocation and
    gold_cost_allocation_frozen, which only the isolated allocation build
    creates. While no Cost Allocation Run is approved there is nothing to
    check: return the dbt exclusion and the note the run records. Once any
    run is approved the checks run, so a missing table is still an Error."""
    if frappe.db.count("Cost Allocation Run", {"docstatus": 1}):
        return [], None
    return ["--exclude", "tag:domain:allocation"], (
        "Allocation checks not applicable: no approved Cost Allocation Run.")


def _log_text(note, lines, limit=20000):
    """The stored log: the last ``limit`` characters of the dbt output, with
    ``note`` (if any) kept as the first line, outside the cut (#579)."""
    head = f"{note}\n" if note else ""
    return head + "\n".join(lines)[-(limit - len(head)):]


def run_close_assertions(close_run):
    """Background job: run `dbt test` for the singular assertions, stream the
    log, then parse run_results.json into Assertion Step rows.

    Starts only a run that is still Queued, read with a locking read so a
    cancel or the reaper cannot change it between the read and the save. A
    run cancelled or failed while it waited, or already started by another
    copy of this job, is left as it is: setting it Running would make it
    count as an active dbt process again and run ``dbt test`` beside a build
    (konsol#170 review)."""
    status = frappe.db.get_value("Assertion Run", close_run, "status", for_update=True)
    if status != "Queued":
        frappe.logger().warning(
            f"Assertion Run {close_run} is {status or 'gone'}, not Queued: its job "
            f"did not start dbt test.")
        return
    doc = frappe.get_doc("Assertion Run", close_run)
    doc.status = "Running"
    doc.started_at = frappe.utils.now_datetime()
    doc.log = ""
    with writing(WORKER_WRITER, doc.name):
        doc.save(ignore_permissions=True)
    frappe.db.commit()

    project_path = frappe.get_single("EPM Settings").dbt_project_path or "/home/frappe/dbt_project"
    cmd = [
        _dbt_bin(), "test",
        "--select", "test_type:singular",
        "--store-failures",
        "--project-dir", project_path,
        "--profiles-dir", project_path,
    ]

    lines = []
    not_applicable = None
    started = False  # dbt was launched; False: the run never reached it
    try:
        # Inside the try, after the row is Running and committed: a declaration
        # that cannot be read (konsol#167: no trial-balance Dataset, a DB
        # error) or an excludes query that fails must end this run as Error
        # below, not leave it Running for the reaper to find (#745 review).
        cmd.extend(_site_vars_argv())
        excludes, not_applicable = _not_applicable_checks()
        cmd.extend(excludes)
        if not_applicable:
            _emit(close_run, line=not_applicable)
        proc = subprocess.Popen(
            cmd, cwd=project_path, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1,
        )
        started = True
        for raw in proc.stdout:
            line = raw.rstrip("\n")
            lines.append(line)
            _emit(close_run, line=line)
            if len(lines) % 20 == 0:  # checkpoint the log periodically
                frappe.db.set_value("Assertion Run", close_run, "log", _log_text(not_applicable, lines),
                                    update_modified=False)
                frappe.db.commit()
        proc.wait(timeout=900)
    except subprocess.TimeoutExpired:
        proc.kill()
        lines.append("ERROR: assertion run timed out after 900s")
    except Exception as e:  # noqa: BLE001
        lines.append(f"ERROR: {e}")

    doc.reload()
    doc.log = _log_text(not_applicable, lines)
    doc.not_applicable = not_applicable
    if started:
        _parse_results(doc, project_path)
    else:
        # dbt never ran: Error, with the reason as the one result. Not
        # _parse_results, which would read a previous run's run_results.json
        # as this run's outcome.
        doc.status = "Error"
        doc.set("results", [])
        doc.append("results", {"assertion": "dbt test", "status": "Error", "dimension": "Other",
                               "message": lines[-1] if lines else "dbt test did not start"})
        doc.total, doc.passed, doc.failed, doc.errored, doc.warned = 1, 0, 0, 1, 0

    doc.completed_at = frappe.utils.now_datetime()
    if doc.started_at and doc.completed_at:
        doc.duration_seconds = round((doc.completed_at - doc.started_at).total_seconds(), 1)
    with writing(WORKER_WRITER, doc.name):
        doc.save(ignore_permissions=True)
    frappe.db.commit()
    _emit(close_run, done=True, status=doc.status, passed=doc.passed,
          failed=doc.failed, errored=doc.errored, warned=doc.warned)


def _fetch_failure_sample(relation, limit=20):
    """Fetch up to `limit` offending rows from a --store-failures table.

    `relation` is dbt's relation_name, e.g. `epm_dbt_test__audit`.`assert_x`.
    Returns an aligned text table (ClickHouse PrettyCompact) for display in the
    Assertion Step, or a short note on failure — never raises.
    """
    rel = relation.replace("`", "").strip()
    if not rel:
        return ""
    try:
        from konsol.clickhouse import execute
        return execute(f"SELECT * FROM {rel} LIMIT {int(limit)} FORMAT PrettyCompactNoEscapes")[:8000]
    except Exception as e:  # noqa: BLE001
        return f"(could not fetch sample from {rel}: {e})"


def _parse_results(doc, project_path):
    """Read target/run_results.json into the results child table."""
    rr_path = os.path.join(project_path, "target", "run_results.json")
    doc.set("results", [])
    passed = failed = errored = warned = 0

    try:
        with open(rr_path) as fh:
            rr = json.load(fh)
    except Exception as e:  # noqa: BLE001
        doc.status = "Error"
        doc.append("results", {"assertion": "run_results.json", "status": "Error",
                               "dimension": "Other", "message": f"could not read results: {e}"})
        doc.total, doc.passed, doc.failed, doc.errored, doc.warned = 1, 0, 0, 1, 0
        return

    manifest_nodes = _manifest_nodes(project_path)

    for node in rr.get("results", []):
        uid = node.get("unique_id", "")
        # dbt's own hooks ride in the same results list; they are not
        # assertions and their 'success' status has no place in the map.
        if not is_assertion(uid):
            continue
        # unique_id looks like: test.open_epm.assert_xxx.<hash>
        name = uid.split(".")[2] if len(uid.split(".")) > 2 else uid
        status = step_status(node.get("status"))
        failures = node.get("failures") or 0
        if status == "Pass":
            passed += 1
        elif status == "Fail":
            failed += 1
        elif status == "Warn":
            warned += 1
        else:
            errored += 1

        # konsol#265: a warn writes a --store-failures table just as a fail
        # does, and showing those rows is the entire point of a warning.
        relation = (node.get("relation_name") or "") if captures_rows(status) else ""
        doc.append("results", {
            "assertion": name,
            "dimension": _classify(name),
            "status": status,
            "rows_failed": failures,
            "severity": severity_of(uid, manifest_nodes, status),
            "message": (node.get("message") or "")[:280],
            "failures_table": relation.replace("`", ""),
            "sample_rows": _fetch_failure_sample(relation) if relation else "",
        })

    doc.total = passed + failed + errored + warned
    doc.passed, doc.failed, doc.errored, doc.warned = passed, failed, errored, warned
    doc.status = run_status(passed, failed, errored, warned)
