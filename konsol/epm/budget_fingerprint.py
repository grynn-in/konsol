"""The input fingerprint of a Budget Cycle (konsol#348 S4 K8, BUD-11-3; S4-Q5 a,
chosen under the standing rule on 15 Nov 2026: a read-only field on the Cycle,
stamped at Approve; the pure model alone until BUD-4's Approved Budget was
rejected as a model nothing calls).

``compute`` reads what the Cycle approves and hands it to the pure model
(budget_fingerprint_model.input_fingerprint):

- the approved Constant Rate Sheet of the Cycle's year, with its rows
  (konsol#592 D2, Deepak Pai, 22 Nov 2026: replaces BUD-3's per-Cycle Rate
  Set and its rates);
- its Budget Annual Input rows and Budget Entry Lines, by the ``cycle`` each
  row names, with the site's declared budget dimensions;
- the Spread Profile weights of the profiles those annual rows name;
- the approved Historical Equity Rate tranches of the CONSTANT set
  (group_rates.CONSTANT_RATE_SET, the set budget_cycles.rate_set names).
  Every tranche of the set is read, dated before or after the year alike: a tranche's
  effect runs from its date onward, and reading all of them is conservative
  (a new tranche reads as a change, never a changed one as a match);
- every submitted Ownership Period link (the rows the warehouse syncs:
  docstatus 1) on the site, whatever its entity or date (konsol#552, Deepak
  Pai, 18 Nov 2026). An ownership exit recorded after Approve then reads as a
  changed input, including the exit of a holding that has no budget rows. Recipe v2: a Cycle approved before it holds a v1
  stamp and reads as stale until re-approved; there is no re-stamp.

- the budget policy of the group roots (konsol#552 K6, Q6 a, 5 Dec 2026):
  ``budget_exit_treatment``, ``partial_period_treatment`` and
  ``exit_gain_loss_account``. A Cycle names no group, so every group node
  without an entity is read, as every ownership link is: conservative, one
  rule. Recipe v4: a v3 (or v2) stamp reads as stale until re-approved.

Budget Cycle.before_submit reads the inputs with ``for_update`` (the sheet
and its rows FOR UPDATE: under REPEATABLE READ a plain read could miss a
cancel committed since the transaction's first read), refuses the approval
without the year's sheet, and stamps ``input_fingerprint``; the Approve is
the submit, so the value lands with the approval and nothing saves in
on_submit. ``check_input_fingerprint`` is a GET read that recomputes over the
current rows and reports a mismatch with both values: it decides nothing and
writes nothing, so a GET's end-of-request rollback costs it nothing.
"""
import frappe
from frappe import _

from konsol.epm import budget_fingerprint_model as M

ANNUAL_FIELDS = ("name", "data_area_id", "main_account", "layer", "currency", "annual_amount",
                 "spread_profile_id")
LINE_FIELDS = ("name", "data_area_id", "fiscal_year", "fiscal_period", "main_account", "layer", "currency",
               "amount_basis", "debit", "credit")
WEIGHT_FIELDS = ("profile_id", "fiscal_period", "weight")
SHEET_FIELDS = ("name", "supersedes")
SHEET_ROW_FIELDS = ("from_currency", "to_currency", "quoted_per", "rate")
HISTORICAL_FIELDS = ("consolidation_group", "data_area_id", "main_account", "rate_date", "to_currency",
                     "historical_rate")


def _rows(doctype, filters, fields):
    return [dict(r) for r in frappe.get_all(doctype, filters=filters, fields=list(fields), limit_page_length=0)]


def _dimensions():
    """The declared budget dimension fields, as the two budget doctypes carry
    them (Published Dimensions ticked in_budget, konsol#287)."""
    from konsol.epm.doctype.budget_annual_input.budget_annual_input import (
        budget_dimension_fields as annual_dimensions)
    from konsol.epm.doctype.budget_entry_line.budget_entry_line import (
        budget_dimension_fields as line_dimensions)

    return tuple(sorted(set(annual_dimensions()) | set(line_dimensions())))


OWNERSHIP_FIELDS = ("name", "consolidation_group", "data_area_id", "owner_group", "owner_data_area_id",
                    "ownership_pct", "consolidation_method", "effective_date", "end_date",
                    "acquisition_date", "is_first_acquisition", "is_disposal", "disposal_date",
                    "supersedes", "superseded_end_date")


def _ownership_links():
    """Every submitted link, by name (v16 sorts by creation otherwise)."""
    return sorted(_rows("Ownership Period", {"docstatus": 1}, OWNERSHIP_FIELDS), key=lambda r: r["name"])


DISPOSAL_FIELDS = ("name", "consolidation_group", "disposed_entity", "disposal_date",
                   "retained_interest_pct", "retained_interest_fair_value", "retained_interest_currency",
                   "retained_interest_method")


def _business_disposals():
    """Every submitted Business Disposal, by name (konsol#660 T8). A Percent
    or Currency column is never NULL in effect (unset reads 0)."""
    rows = sorted(_rows("Business Disposal", {"docstatus": 1}, DISPOSAL_FIELDS), key=lambda r: r["name"])
    for r in rows:
        r["retained_interest_pct"] = r.get("retained_interest_pct") or 0
        r["retained_interest_fair_value"] = r.get("retained_interest_fair_value") or 0
    return rows


GROUP_POLICY_FIELDS = M.POLICY_FIELDS


def _group_policy():
    """The group roots' policy: every Consolidation Group row that names no
    entity (is_policy_root: dbt's rule, whatever is_group says) and has a
    policy field set (has_policy), by name.
    ``budget_exit_treatment`` is added to the DocType by another task (konsol#552
    K6): a tolerant read, so a site whose column is not there yet reads it as
    '' rather than failing. A missing column is blank, never a skipped root."""
    present = [f for f in GROUP_POLICY_FIELDS if frappe.db.has_column("Consolidation Group", f)]
    rows = _rows("Consolidation Group", {}, ("name", "consolidation_group", "data_area_id") + tuple(present))
    roots = sorted((r for r in rows if M.is_policy_root(r) and M.has_policy(r)), key=lambda r: r["name"])
    return [{"consolidation_group": r.get("consolidation_group") or "",
             **{f: (r.get(f) or "") if f in present else "" for f in GROUP_POLICY_FIELDS}} for r in roots]


def constant_sheets(fiscal_year, for_update=False):
    """The approved Constant Rate Sheets of ``fiscal_year``, by name, each
    with its rows in row order: ``[{"name", "supersedes", "rows"}]``. The
    Rate Sheet controller allows one; a correction's approval cancels the
    sheet it supersedes in the same transaction. ``for_update`` takes the
    locking read the approval needs. frappe.get_all takes no for_update on
    v16, hence db.get_values."""
    from konsol.rate_sheet_model import CONSTANT

    sheets = frappe.db.get_values(
        "Rate Sheet", {"docstatus": 1, "rate_basis": CONSTANT, "fiscal_year": int(fiscal_year)},
        list(SHEET_FIELDS), as_dict=True, order_by="name asc", for_update=for_update)
    out = []
    for s in sheets:
        rows = frappe.db.get_values(
            "Rate Sheet Row", {"parent": s["name"], "parenttype": "Rate Sheet", "parentfield": "rates"},
            list(SHEET_ROW_FIELDS), as_dict=True, order_by="idx asc", for_update=for_update)
        out.append({"name": s["name"], "supersedes": s.get("supersedes"), "rows": [dict(r) for r in rows]})
    return out


def read_inputs(cycle, for_update=False):
    """The model's arguments for ``cycle`` (a Budget Cycle document).
    ``for_update``: the approval's locking read of the Constant sheet."""
    from konsol.group_rates import CONSTANT_RATE_SET

    dims = _dimensions()
    annual = _rows("Budget Annual Input", {"cycle": cycle.name}, ANNUAL_FIELDS + dims)
    lines = _rows("Budget Entry Line", {"cycle": cycle.name}, LINE_FIELDS + dims)
    profiles = sorted({r["spread_profile_id"] for r in annual if r.get("spread_profile_id")})
    # Never ``["in", []]``: with no profile in use there is nothing to ask.
    weights = _rows("Spread Profile", {"profile_id": ["in", profiles]}, WEIGHT_FIELDS) if profiles else []
    historical = _rows("Historical Equity Rate", {"docstatus": 1, "rate_set": CONSTANT_RATE_SET},
                       HISTORICAL_FIELDS)
    return {
        "rate_sheets": constant_sheets(cycle.fiscal_year, for_update=for_update),
        "annual_inputs": annual,
        "entry_lines": lines,
        "weights": weights,
        "historical_rates": historical,
        "ownership_links": _ownership_links(),
        "group_policy": _group_policy(),
        "business_disposals": _business_disposals(),
        "dimensions": dims,
    }


def compute(cycle):
    """The fingerprint of the inputs ``cycle`` approves, as of now."""
    return M.input_fingerprint(**read_inputs(cycle))


@frappe.whitelist(methods=["GET"])
def check_input_fingerprint(cycle):
    """Recompute Budget Cycle ``cycle``'s input fingerprint and compare it with
    the one stamped at Approve. A read: ``{"cycle", "docstatus", "stored",
    "current", "matches", "reason", "message"}``; ``reason`` is "recipe" (an older
    stamp) or "inputs" on a mismatch; ``matches`` is None while the Cycle is
    not approved (nothing was stamped). Reports, never decides (BUD-11-3): what
    follows a mismatch is the approver's call, on the Cycle."""
    doc = frappe.get_doc("Budget Cycle", cycle)
    if not frappe.has_permission("Budget Cycle", "read", doc):
        frappe.throw(_("Not permitted to read Budget Cycle {0}.").format(cycle), frappe.PermissionError)
    current = compute(doc)
    stored = doc.get("input_fingerprint") or None
    reason = None
    if int(doc.docstatus or 0) != 1 or not stored:
        matches = None
        message = _("Budget Cycle {0} is not approved: no input fingerprint is stamped yet.").format(cycle)
    elif stored == current:
        matches = True
        message = _("Budget Cycle {0}: the inputs are as approved.").format(cycle)
    elif stored.split(":", 1)[0] != M.VERSION:
        matches = False
        reason = "recipe"
        message = _("Budget Cycle {0}: stamped by fingerprint recipe {1}, now {2}. The recipe now also reads "
                    "the group root's {3} and each Business Disposal's retained interest, so the stamp cannot be compared: the Cycle reads as stale until it "
                    "is re-approved.").format(cycle, stored.split(":", 1)[0], M.VERSION, M.policy_field_list())
    else:
        matches = False
        reason = "inputs"
        message = _("Budget Cycle {0}: an input has changed since Approve (an annual figure, an entry line, "
                    "a spread weight, the FY{1} Constant rate sheet or one of its rates, an ownership link, "
                    "a Business Disposal's retained interest, or the group root's {4}). Stamped {2}, now {3}.").format(
                        cycle, doc.fiscal_year, stored, current, M.policy_field_list())
    return {"cycle": cycle, "docstatus": int(doc.docstatus or 0), "stored": stored, "current": current,
            "matches": matches, "reason": reason, "message": message}
