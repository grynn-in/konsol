"""Copy Entries From a cancelled Budget Cycle into a draft one (konsol#527).

Deepak Pai, 27 Nov 2026, Q22 c; build questions Q1-Q6 under the standing rule,
recorded on the issue. The rules are konsol.budget_copy_model (pure).

``copy_entries(cycle, source)`` refuses, in this order and before any read of
the source's entries:

  1. a user who may not create a Budget Entry, or read either Cycle. Write
     permission on the Cycle is not asked: an Entity Accountant may copy.
  2. a target Cycle that is not a draft in its workflow's first state
     (``assert_cycle_draft``, which locks the Cycle row first, the lock order
     every budget writer keeps).
  3. a target that already holds a Budget Entry (a locking read: REPEATABLE
     READ would otherwise miss one committed since the snapshot).
  4. a source that is missing, not cancelled, the target itself, or of
     another scenario or year (``budget_copy_model.source_problems``).

Then it reads the source's entries and lines, builds them into a budget table
(``copy_table``) and judges that table with ``budget_intake.plan`` as any
upload is judged, for the current user. Any refused group refuses the whole
copy: a denial as PermissionError, anything else as ValidationError. Each
group becomes one Budget Entry, Source "Copy", naming the source Cycle.

Nothing commits here: the request does. Nothing syncs: the target is a draft,
and its approval syncs its lines.
"""
import frappe

from konsol.budget_copy_model import copy_table, refusal_message, source_problems

CYCLE = "Budget Cycle"
ENTRY = "Budget Entry"
LINE = "Budget Entry Line"

_CYCLE_FIELDS = ["name", "docstatus", "scenario_id", "scenario_type", "fiscal_year", "as_of_date"]


def _require_permissions(cycle, source):
    if not frappe.has_permission(ENTRY, "create"):
        frappe.throw("Copying Budget Entries needs permission to create a Budget Entry.",
                     frappe.PermissionError)
    for name in (cycle, source):
        # A missing Cycle is named by the checks below, not here.
        if frappe.db.exists(CYCLE, name) and not frappe.has_permission(CYCLE, "read", doc=name):
            frappe.throw(f"You cannot read Budget Cycle {name}.", frappe.PermissionError)


def _cycle_row(name):
    row = frappe.db.get_value(CYCLE, name, _CYCLE_FIELDS, as_dict=True)
    if not row:
        return None
    out = {f: row.get(f) for f in _CYCLE_FIELDS}
    out["docstatus"] = int(out["docstatus"] or 0)
    out["fiscal_year"] = int(out["fiscal_year"] or 0)
    return out


def _assert_empty(cycle):
    held = frappe.db.sql("SELECT name FROM `tabBudget Entry` WHERE cycle=%s FOR UPDATE", (cycle,))
    if held:
        frappe.throw(f"Budget Cycle {cycle} already holds {len(held)} "
                     f"{'Budget Entry' if len(held) == 1 else 'Budget Entries'}: copy into an empty Cycle, "
                     "or delete them first.", frappe.ValidationError)


def _guard(cycle, source):
    """Every refusal that needs no read of the source's entries. Returns the
    target's row."""
    from konsol.epm.doctype.budget_entry.budget_entry import assert_cycle_draft

    _require_permissions(cycle, source)
    # The Cycle first, before any Budget Entry: it refuses an approved,
    # cancelled or pending target, and holds the row to the commit.
    assert_cycle_draft(cycle, "added")
    _assert_empty(cycle)
    target = _cycle_row(cycle)
    problems = source_problems(target, _cycle_row(source), source)
    if problems:
        frappe.throw("\n".join(problems), frappe.ValidationError)
    return target


@frappe.whitelist(methods=["POST"])
def copy_entries(cycle, source):
    """Copy the Budget Entries of cancelled Cycle `source` into draft Cycle
    `cycle`. Returns {"entries": n, "lines": m, "skipped_empty": k}."""
    _guard(cycle, source)
