"""Report cost allocation rule sets and approved runs that name an intercompany account (konsol#755).

From konsol#755 a Cost Allocation Rule Set refuses, at save, a Cost Pool
Account that declares Allow Intercompany (or a heading with such an account
under it) and an intercompany Allocation Account, and a Cost Allocation Run
refuses them at its approval. Consolidation eliminates intercompany balances,
so allocated cost on one would be counted twice in the group view, or show a
cost the group does not have.

Rule sets saved before that refusal, and runs approved under them, are not
caught by either gate until they are next saved or approved. This patch only
reports: it names each one on the migrate log and in the Error Log, with the
rule set's own refusal message, and changes nothing. The site decides whether
to change the rule set (then recompute and re-approve the run) or to clear
Allow Intercompany on the account. Driver accounts are not reported: an
Account Set driver reads them as a statistic, nothing is posted on them.

Runs before the schema sync (patches.txt has no post_model_sync section), so a
table or column the sync has not created yet skips the report with one line.
"""
import frappe

from konsol import cost_allocation_model as model

PATCH = "report_intercompany_accounts_in_allocation_rules"
#: read by this patch; patches.txt has no post_model_sync section, so they may
#: not exist yet on a site upgrading from before the allocation doctypes
TABLES = ("Cost Allocation Rule Set", "Cost Allocation Rule Set Account",
          "Cost Allocation Run", "Cost Allocation Run Account")
#: added in 2b-1; a Run Account snapshot from before it has no declared account
RUN_ACCOUNT_COLUMN = ("Cost Allocation Run Account", "declared_account")


def _not_ready():
    """Why the report cannot run yet, or None: a table or column the model
    sync has not created (review M1 on konsol#756)."""
    for table in TABLES:
        if not frappe.db.table_exists(table):
            return ("table %s does not exist yet (it is created by the model sync that "
                    "follows the patches)" % table)
    if not frappe.db.has_column(*RUN_ACCOUNT_COLUMN):
        return ("column %s of %s does not exist yet (it is added by the model sync that "
                "follows the patches)" % (RUN_ACCOUNT_COLUMN[1], RUN_ACCOUNT_COLUMN[0]))
    return None


def _intercompany_leaves():
    """{name: (lft, rgt)} of every Main Account that declares allow_ic."""
    return {r["name"]: (r["lft"], r["rgt"])
            for r in frappe.get_all("Main Account", filters={"allow_ic": 1},
                                    fields=["name", "lft", "rgt"], order_by="lft")}


def _covering(declared, ic):
    """{declared account: [intercompany accounts it covers]} by nested set: a
    declared account that is intercompany names itself; otherwise the allow_ic
    leaves inside its lft/rgt. Declared accounts the chart no longer has are skipped."""
    names = sorted({d for d in declared if d})
    if not names:
        return {}
    spans = {r["name"]: (r["lft"], r["rgt"])
             for r in frappe.get_all("Main Account", filters={"name": ["in", names]},
                                     fields=["name", "lft", "rgt"], order_by="lft")}
    out = {}
    for d in declared:
        span = spans.get(d)
        if span is None:
            continue
        if d in ic:
            out[d] = [d]
            continue
        found = [n for n, (lft, rgt) in sorted(ic.items(), key=lambda kv: kv[1])
                 if span[0] <= lft and rgt <= span[1]]
        if found:
            out[d] = found
    return out


def _by_parent(doctype, parents, parent_doctype):
    out = {p: [] for p in parents}
    if not parents:
        return out
    for r in frappe.get_all(doctype, filters={"parent": ["in", list(parents)]},
                            fields=["parent", "main_account"], parent_doctype=parent_doctype,
                            order_by="parent, idx", limit_page_length=0):
        out.setdefault(r["parent"], []).append(r["main_account"])
    return out


def _rule_set_lines(ic):
    """[(rule set name, report line)] for every intercompany problem."""
    lines = []
    sets = frappe.get_all("Cost Allocation Rule Set",
                          fields=["name", "rule_set_name", "status", "allocation_account"], order_by="name")
    pools = _by_parent("Cost Allocation Rule Set Account", [s["name"] for s in sets], "Cost Allocation Rule Set")
    for s in sets:
        pool = list(dict.fromkeys(pools.get(s["name"], [])))
        allocation = s.get("allocation_account") or None
        covering = _covering(pool + ([allocation] if allocation else []), ic)
        errors = model.intercompany_account_errors(
            {a: covering[a] for a in pool if a in covering},
            allocation if allocation in covering else None)
        for e in errors:
            lines.append((s["name"], "  - %s (%s, %s): %s"
                          % (s["name"], s.get("rule_set_name") or "", s.get("status") or "", e)))
    return lines


def _run_lines(ic):
    """Approved runs only: a draft is refused at its own submit."""
    lines = []
    runs = frappe.get_all("Cost Allocation Run", filters={"docstatus": 1},
                          fields=["name", "rule_set", "allocation_account"], order_by="name")
    snapshots = frappe.get_all("Cost Allocation Run Account",
                               filters={"parent": ["in", [r["name"] for r in runs]]},
                               fields=["parent", "main_account", "declared_account"],
                               parent_doctype="Cost Allocation Run", order_by="parent, idx",
                               limit_page_length=0) if runs else []
    rows_of = {}
    for r in snapshots:
        rows_of.setdefault(r["parent"], []).append(r)
    for run in runs:
        allocation = run.get("allocation_account") or None
        pool = {}
        for r in rows_of.get(run["name"], []):
            if r["main_account"] in ic:
                pool.setdefault(r.get("declared_account") or r["main_account"], []).append(r["main_account"])
        errors = model.intercompany_account_errors(pool, allocation if allocation in ic else None)
        for e in errors:
            lines.append((run["name"], "  - %s (rule set %s): %s" % (run["name"], run["rule_set"], e)))
    return lines


def execute():
    reason = _not_ready()
    if reason:
        print("%s: skipped, %s; run the report after migrate if needed." % (PATCH, reason))
        return
    quiet = "%s: no cost allocation rule set or approved run names an intercompany account." % PATCH
    ic = _intercompany_leaves()
    if not ic:
        print(quiet)
        return
    set_lines = _rule_set_lines(ic)
    run_lines = _run_lines(ic)
    if not set_lines and not run_lines:
        print(quiet)
        return
    sets = len({name for name, _text in set_lines})
    runs = len({name for name, _text in run_lines})
    message = (
        "%s: %d rule set(s) and %d approved run(s) name an intercompany account (Allow Intercompany). "
        "A rule set refuses this at its next save and a run at its approval; until then the "
        "allocated P&L carries cost the group view eliminates.\n%s\n"
        "Fix each one: change the rule set (then recompute and re-approve its runs), or clear "
        "Allow Intercompany on the account if it is not intercompany. Nothing was changed."
        % (PATCH, sets, runs, "\n".join(text for _name, text in set_lines + run_lines)))
    print(message)
    frappe.log_error(title=PATCH, message=message)
