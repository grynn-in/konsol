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


_ENTRY_FIELDS = ["name", "data_area_id", "layer", "fiscal_period", "fiscal_year", "scenario_id",
                 "amount_basis", "currency"]
_LINE_FIELDS = ["parent", "idx", "main_account", "debit", "credit", "description"]


def _source_table(source, as_of):
    """The source's entries as a budget table: (rows, skipped_empty). The
    source is cancelled, so its entries no longer change; a plain read."""
    from konsol.epm.doctype.budget_entry_line.budget_entry_line import budget_dimension_fields

    dims = budget_dimension_fields()
    entries = [dict(e, scenario=e.get("scenario_id")) for e in frappe.db.get_values(
        ENTRY, {"cycle": source}, _ENTRY_FIELDS, as_dict=True,
        order_by="data_area_id asc, layer asc, fiscal_period asc, name asc")]
    lines = [dict(ln) for ln in frappe.db.get_values(
        LINE, {"parenttype": ENTRY, "cycle": source}, _LINE_FIELDS + dims, as_dict=True,
        order_by="parent asc, idx asc")]
    return copy_table(entries, lines, dims, as_of=as_of)


def _line(row):
    return {"main_account": row["main_account"], "debit": row.get("debit") or 0.0,
            "credit": row.get("credit") or 0.0, "description": row.get("description") or "",
            **{k: row.get(k) or "" for k in row if k.startswith("dim_")}}


def _judge(table, cycle, as_of):
    """budget_intake.plan's groups and report for `table`, or a refusal: one
    refused group refuses the whole copy."""
    from konsol import budget_intake

    try:
        result = budget_intake.plan(table, form_basis="", form_as_of=as_of, name_lines=False,
                                    whole_slices=True)
    except ValueError as error:
        frappe.throw(str(error), frappe.ValidationError)
    if not result["ok"]:
        message, denied = refusal_message(result)
        frappe.throw(message, frappe.PermissionError if denied else frappe.ValidationError)
    elsewhere = sorted({str(i["cycle"]) for i in result["report"] if i["cycle"] != cycle})
    if elsewhere:
        frappe.throw(f"The copied rows belong to Budget Cycle {', '.join(elsewhere)}, not {cycle}: "
                     "nothing was copied.", frappe.ValidationError)
    return result


@frappe.whitelist(methods=["POST"])
def copy_entries(cycle, source):
    """Copy the Budget Entries of cancelled Cycle `source` into draft Cycle
    `cycle`. Returns {"entries": n, "lines": m, "skipped_empty": k}."""
    from konsol import budget_intake
    from konsol.budget_bulk_model import FORECAST, as_of_key
    from konsol.epm.doctype.budget_entry.budget_entry import judged_by_writer, ytd_judged_at_end

    target = _guard(cycle, source)
    # A forecast's rows are for the target's round (Q1: a source of another
    # round is accepted); any other scenario has no round.
    as_of = (as_of_key(target["as_of_date"]) or None) if target["scenario_type"] == FORECAST else None
    table, skipped = _source_table(source, as_of)
    if not table:
        frappe.throw(f"Budget Cycle {source} holds no Budget Entry line to copy.", frappe.ValidationError)
    result = _judge(table, cycle, as_of)

    inserted = lines = 0
    slices = set()
    # plan builds its report in the groups' order, one item per group.
    with judged_by_writer(), ytd_judged_at_end():
        for rows, item in zip(result["groups"].values(), result["report"]):
            doc = frappe.get_doc({"doctype": ENTRY, "cycle": cycle, "data_area_id": item["entity"],
                                  "layer": item["layer"], "fiscal_period": int(item["fiscal_period"])})
            doc.currency = item["currency"]
            doc.amount_basis = item["amount_basis"]
            doc.source = "Copy"
            doc.copied_from_cycle = source
            doc.budget_upload = None
            doc.set("lines", [])
            for row in rows:
                doc.append("lines", _line(row))
            doc.insert()
            inserted += 1
            lines += len(rows)
            slices.add((cycle, item["entity"], item["layer"]))
    # The plan judged each slice whole; the saved slices are judged once more
    # at the end, as every batch writer does under ytd_judged_at_end.
    budget_intake.assert_ytd_slices_complete(slices)
    return {"entries": inserted, "lines": lines, "skipped_empty": skipped}
