"""Report cost allocation rule sets and approved runs whose accounts translate at
different methods, or whose Allocation Account is a Balance Sheet account or
translates at the historical rate (konsol#757 review M3, m5, round 2 m-d).

From konsol#757 a Cost Allocation Rule Set in Declared Allocation Account mode
refuses, at an Active save, Cost Pool Accounts and an Allocation Account that
translate at different methods (Main Account.fx_method; blank counts as
closing) and a Balance Sheet Allocation Account, and a Cost Allocation Run
refuses them at its approval. An allocation reclassifies amounts the
consolidation has already translated, so it must create no exchange difference
(IAS 21; the year-end close's rule, konsolidat#259-1); a balance sheet account
is retranslated at each closing rate, so the group view could never tie it out;
a historical-rate allocation account no trial balance row touched has no
consolidated row and no tranche, so the group view has no rate for it and
leaves its lines out (the allocation then does not net to zero in group
currency).

Rule sets saved before that refusal, and runs approved under them, are not
caught by either gate until they are next saved or approved. This patch only
reports: it names each one on the migrate log and in the Error Log, with the
rule set's own refusal message, and changes nothing. The site decides whether
to change the rule set (then recompute and re-approve the run) or the chart's
Fx Method. Sender's Own Accounts rule sets are not reported: a line stays on
its account, so both legs translate alike.

Runs before the schema sync (patches.txt has no post_model_sync section), so a
table or column the sync has not created yet skips the report with one line.
"""
import frappe

from konsol import cost_allocation_model as model

PATCH = "report_mixed_translation_methods_in_allocation_rules"
#: read by this patch; patches.txt has no post_model_sync section, so they may
#: not exist yet on a site upgrading from before the allocation doctypes
TABLES = ("Cost Allocation Rule Set", "Cost Allocation Rule Set Account",
          "Cost Allocation Run", "Cost Allocation Run Account", "Main Account")
#: declared_account was added in 2b-1; fx_method and receiver_account_mode may
#: postdate an old site's tables too
COLUMNS = (("Cost Allocation Run Account", "declared_account"),
           ("Main Account", "fx_method"),
           ("Cost Allocation Rule Set", "receiver_account_mode"))


def _not_ready():
    """Why the report cannot run yet, or None: a table or column the model
    sync has not created."""
    for table in TABLES:
        if not frappe.db.table_exists(table):
            return ("table %s does not exist yet (it is created by the model sync that "
                    "follows the patches)" % table)
    for doctype, column in COLUMNS:
        if not frappe.db.has_column(doctype, column):
            return ("column %s of %s does not exist yet (it is added by the model sync that "
                    "follows the patches)" % (column, doctype))
    return None


def _chart():
    """{name: row} of every Main Account: lft, rgt, is_group, fx_method, statement_section."""
    return {r["name"]: r for r in frappe.get_all(
        "Main Account", fields=["name", "lft", "rgt", "is_group", "fx_method", "statement_section"],
        order_by="lft", limit_page_length=0)}


def _leaves_under(declared, chart):
    """[(posting account, fx_method)] a declared Cost Pool Account covers: itself
    when it is a posting account, else the posting accounts inside its lft/rgt
    in tree order. An account the chart no longer has gives []."""
    row = chart.get(declared)
    if row is None:
        return []
    if not row.get("is_group"):
        return [(declared, row.get("fx_method"))]
    return [(r["name"], r.get("fx_method"))
            for r in sorted(chart.values(), key=lambda r: r["lft"])
            if not r.get("is_group") and row["lft"] <= r["lft"] and r["rgt"] <= row["rgt"]]


def _errors(pool, allocation, chart):
    alloc_row = chart.get(allocation) or {}
    errors = model.translation_method_errors(pool, allocation, alloc_row.get("fx_method"))
    bs = model.balance_sheet_allocation_account_error(allocation, alloc_row.get("statement_section"))
    if bs:
        errors.append(bs)
    hist = model.historical_allocation_account_error(allocation, alloc_row.get("fx_method"))
    if hist:
        errors.append(hist)
    return errors


def _by_parent(doctype, parents, parent_doctype, fields):
    out = {p: [] for p in parents}
    if not parents:
        return out
    for r in frappe.get_all(doctype, filters={"parent": ["in", list(parents)]},
                            fields=["parent"] + fields, parent_doctype=parent_doctype,
                            order_by="parent, idx", limit_page_length=0):
        out.setdefault(r["parent"], []).append(r)
    return out


def _rule_set_lines(chart):
    """[(rule set name, report line)] for every rule set the gate would refuse."""
    lines = []
    sets = [s for s in frappe.get_all(
        "Cost Allocation Rule Set",
        fields=["name", "rule_set_name", "status", "receiver_account_mode", "allocation_account"],
        order_by="name")
        if s.get("receiver_account_mode") == model.DECLARED_ACCOUNT and s.get("allocation_account")]
    pools = _by_parent("Cost Allocation Rule Set Account", [s["name"] for s in sets],
                       "Cost Allocation Rule Set", ["main_account"])
    for s in sets:
        declared = list(dict.fromkeys(r["main_account"] for r in pools.get(s["name"], [])))
        pool = {d: _leaves_under(d, chart) for d in declared}
        for e in _errors({d: l for d, l in pool.items() if l}, s["allocation_account"], chart):
            lines.append((s["name"], "  - %s (%s, %s): %s"
                          % (s["name"], s.get("rule_set_name") or "", s.get("status") or "", e)))
    return lines


def _run_lines(chart):
    """Approved runs only: a draft is refused at its own submit."""
    lines = []
    runs = [r for r in frappe.get_all(
        "Cost Allocation Run", filters={"docstatus": 1},
        fields=["name", "rule_set", "receiver_account_mode", "allocation_account"], order_by="name")
        if r.get("receiver_account_mode") == model.DECLARED_ACCOUNT and r.get("allocation_account")]
    snapshots = _by_parent("Cost Allocation Run Account", [r["name"] for r in runs],
                           "Cost Allocation Run", ["main_account", "declared_account"])
    for run in runs:
        pool = {}
        for r in snapshots.get(run["name"], []):
            leaf = r["main_account"]
            pool.setdefault(r.get("declared_account") or leaf, []).append(
                (leaf, (chart.get(leaf) or {}).get("fx_method")))
        for e in _errors(pool, run["allocation_account"], chart):
            lines.append((run["name"], "  - %s (rule set %s): %s" % (run["name"], run["rule_set"], e)))
    return lines


def execute():
    reason = _not_ready()
    if reason:
        print("%s: skipped, %s; run the report after migrate if needed." % (PATCH, reason))
        return
    chart = _chart()
    set_lines = _rule_set_lines(chart)
    run_lines = _run_lines(chart)
    if not set_lines and not run_lines:
        print("%s: every cost allocation rule set and approved run moves cost between accounts of one "
              "translation method, onto a Profit and Loss account at the average or closing rate." % PATCH)
        return
    sets = len({name for name, _text in set_lines})
    runs = len({name for name, _text in run_lines})
    message = (
        "%s: %d rule set(s) and %d approved run(s) move cost between accounts that translate at different "
        "methods, onto a Balance Sheet account, or onto an account at the historical rate. A rule set refuses "
        "this at its next Active save and a run at its approval; until then the allocated P&L carries an "
        "exchange difference the allocation invented, which the group view's conserved check names, or lines "
        "the group view cannot carry.\n%s\n"
        "Fix each one: change the rule set or the chart's Fx Method (then recompute and re-approve its "
        "runs). Nothing was changed."
        % (PATCH, sets, runs, "\n".join(text for _name, text in set_lines + run_lines)))
    print(message)
    frappe.log_error(title=PATCH, message=message)
