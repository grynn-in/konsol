"""Cost Allocation Result: what one approved Cost Allocation Run allocated
(konsol#269 option E, stage A; Deepak Pai, 2 Dec 2026).

The numbers are the warehouse's: konsolidat's ``gold_cost_allocation`` holds
two lines per coefficient row of a run, ``sent`` (-x at the sender, on the
account it relieves) and ``received`` (+x at the receiver, on the pool account
or the run's allocation account), live rows and rows frozen at approval
already united; ``gold_cost_allocation_absorption`` holds one row per
Declared Rate sender: pool + received - charged is its variance. Amounts are
in entity currency. Four views of one run:

- By Department: per member, Booked (the run's accounts in the scenario trial
  balance today), Sent, Received and After = Booked + Sent + Received, with a
  Total row. Its After equals its Booked: the allocation conserved the cost,
  and the row shows it rather than assuming it.
- By Account: the same per member x account, so a Declared Allocation Account
  run shows the pool account relieved and the allocation account charged.
- Lines: every line of the run.
- Absorption: the rate senders' pool, received, charged and variance.

Booked is read from ``gold_scenario_trial_balance`` for the run's entity,
scenario, year and period, on the run's accounts, grouped by the run's
allocation dimension, for the members its lines name. The dimension is the one
interpolated identifier, and it goes through the Run controller's
``dimension_column`` guard (a declared Dimension that is a plain identifier):
one guard, not a second one. Every value is a bound ClickHouse parameter.

Never a silent zero: a draft or cancelled run, an approved run the allocation
build has not reached, a run with no Declared Rate step (Absorption) and an
unbuilt model are each a message, not an empty table. A run frozen at approval
says when it was frozen: Booked is today's trial balance, so a Share of Pool
sender whose After is not 0 has moved since the freeze.

Scope: a user with assigned entities (``allowed_entity_codes``) reads runs of
those entities only; a run of another entity is refused without naming it.

Read-only (GET): ClickHouse through ``ch_read`` only, nothing written.
"""
from decimal import Decimal

import frappe

from konsol import cost_allocation_model as model
from konsol.close import ch_read
from konsol.entity_permissions import allowed_entity_codes
from konsol.epm.doctype.cost_allocation_run.cost_allocation_run import (
    _declared_dimensions,
    dimension_column,
)

BY_DEPARTMENT, BY_ACCOUNT, LINES, ABSORPTION = "By Department", "By Account", "Lines", "Absorption"
VIEWS = (BY_DEPARTMENT, BY_ACCOUNT, LINES, ABSORPTION)

_LINES = "epm_gold.gold_cost_allocation"
_ABSORPTION = "epm_gold.gold_cost_allocation_absorption"
_BOOKED = "epm_gold.gold_scenario_trial_balance"

FREEZE = "Freeze at Approval"

_LINES_SQL = (
    "SELECT step, line_type, member, hop_kind, basis, origin_member, sender_member, "
    "receiver_member, driver, main_account, coefficient, amount, frozen_at AS frozen "
    f"FROM {_LINES} WHERE run = {{run:String}} "
    "ORDER BY step, origin_member, sender_member, receiver_member, line_type DESC, main_account"
)

_ABSORPTION_SQL = (
    "SELECT sender_member, step, rate, units, pool, received, charged, variance, frozen_at AS frozen "
    f"FROM {_ABSORPTION} WHERE run = {{run:String}} "
    "ORDER BY step, sender_member"
)


def _amount(label, fieldname, width=120):
    return {"fieldname": fieldname, "label": label, "fieldtype": "Float", "precision": 2, "width": width}


def columns(view, member_label):
    member = {"fieldname": "member", "label": member_label, "fieldtype": "Data", "width": 160}
    account = {"fieldname": "main_account", "label": "Account", "fieldtype": "Link",
               "options": "Main Account", "width": 110}
    amounts = [_amount("Booked", "booked"), _amount("Sent", "sent"), _amount("Received", "received"),
               _amount("After", "after")]
    if view == BY_DEPARTMENT:
        return [member] + amounts
    if view == BY_ACCOUNT:
        return [member, account] + amounts
    if view == LINES:
        return [
            {"fieldname": "step", "label": "Step", "fieldtype": "Int", "width": 60},
            {"fieldname": "line_type", "label": "Side", "fieldtype": "Data", "width": 80},
            dict(member, width=130),
            {"fieldname": "hop_kind", "label": "Hop", "fieldtype": "Data", "width": 60},
            {"fieldname": "basis", "label": "Basis", "fieldtype": "Data", "width": 110},
            {"fieldname": "origin_member", "label": "Origin", "fieldtype": "Data", "width": 110},
            {"fieldname": "sender_member", "label": "Sender", "fieldtype": "Data", "width": 110},
            {"fieldname": "receiver_member", "label": "Receiver", "fieldtype": "Data", "width": 110},
            {"fieldname": "driver", "label": "Driver", "fieldtype": "Link",
             "options": "Cost Allocation Driver", "width": 120},
            account,
            {"fieldname": "coefficient", "label": "Coefficient", "fieldtype": "Float", "precision": 6,
             "width": 110},
            _amount("Amount", "amount"),
        ]
    return [
        {"fieldname": "sender_member", "label": "Sender", "fieldtype": "Data", "width": 160},
        {"fieldname": "step", "label": "Step", "fieldtype": "Int", "width": 60},
        {"fieldname": "rate", "label": "Rate", "fieldtype": "Float", "precision": 4, "width": 100},
        {"fieldname": "units", "label": "Units", "fieldtype": "Float", "precision": 4, "width": 100},
        _amount("Pool", "pool"), _amount("Received", "received"), _amount("Charged", "charged"),
        _amount("Variance", "variance"),
    ]


# ── queries: every value bound ─────────────────────────────────────────────

def sums_query(run_name, by_account):
    """Sent and Received per member (and account). The aliases differ from
    the columns they read (CYCLIC_ALIASES)."""
    account = ", main_account" if by_account else ""
    sql = (
        f"SELECT member{account}, "
        "sumIf(amount, line_type = 'sent') AS sent, "
        "sumIf(amount, line_type = 'received') AS received, "
        "max(frozen_at) AS frozen "
        f"FROM {_LINES} WHERE run = {{run:String}} "
        f"GROUP BY member{account} ORDER BY member{account}"
    )
    return sql, {"run": run_name}


def booked_query(column, run, members, by_account):
    """Booked per member (and account) on the run's accounts. ``column`` is
    the guarded dimension column (``dimension_column``)."""
    account = ", main_account" if by_account else ""
    sql = (
        f"SELECT {column} AS member{account}, sum(amount) AS booked "
        f"FROM {_BOOKED} "
        "WHERE scenario_id = {scenario:String} AND data_area_id = {entity:String} "
        "AND fiscal_year = {fiscal_year:UInt16} AND fiscal_period = {fiscal_period:UInt8} "
        "AND main_account IN {accounts:Array(String)} "
        f"AND {column} IN {{members:Array(String)}} "
        f"GROUP BY {column}{account} ORDER BY member{account}"
    )
    params = {
        "scenario": run.scenario, "entity": run.entity,
        "fiscal_year": int(run.fiscal_year), "fiscal_period": int(run.fiscal_period),
        "accounts": model.array_literal([a.main_account for a in run.accounts or []]),
        "members": model.array_literal(sorted(members)),
    }
    return sql, params


# ── shaping ────────────────────────────────────────────────────────────────

def _dec(value):
    return Decimal(str(value)) if value not in (None, "") else Decimal(0)


def _money(text):
    return "{:,.2f}".format(float(text))


def amount_rows(sums, booked, by_account):
    """One row per member (x account) seen in the lines or the trial balance,
    then the Total row. Decimal throughout, floats only on the way out."""
    keyed = {}

    def key(r):
        return (r["member"], r.get("main_account")) if by_account else (r["member"],)

    for r in sums:
        keyed.setdefault(key(r), {"booked": Decimal(0), "sent": Decimal(0), "received": Decimal(0)})
        keyed[key(r)]["sent"] += _dec(r.get("sent"))
        keyed[key(r)]["received"] += _dec(r.get("received"))
    for r in booked:
        keyed.setdefault(key(r), {"booked": Decimal(0), "sent": Decimal(0), "received": Decimal(0)})
        keyed[key(r)]["booked"] += _dec(r.get("booked"))
    out, total = [], {"booked": Decimal(0), "sent": Decimal(0), "received": Decimal(0)}
    for k in sorted(keyed):
        v = keyed[k]
        row = {"member": k[0]}
        if by_account:
            row["main_account"] = k[1]
        after = v["booked"] + v["sent"] + v["received"]
        row.update(booked=float(v["booked"]), sent=float(v["sent"]), received=float(v["received"]),
                   after=float(after))
        out.append(row)
        for f in total:
            total[f] += v[f]
    total_after = total["booked"] + total["sent"] + total["received"]
    total_row = {"member": "Total", "_total": 1, "booked": float(total["booked"]),
                 "sent": float(total["sent"]), "received": float(total["received"]),
                 "after": float(total_after)}
    if by_account:
        total_row["main_account"] = None
    out.append(total_row)
    return out, total["booked"], total_after


def line_rows(raw):
    return [{
        "step": int(r["step"]), "line_type": r["line_type"], "member": r["member"],
        "hop_kind": r["hop_kind"], "basis": r["basis"], "origin_member": r["origin_member"],
        "sender_member": r["sender_member"], "receiver_member": r["receiver_member"],
        "driver": r["driver"], "main_account": r["main_account"],
        "coefficient": float(_dec(r["coefficient"])), "amount": float(_dec(r["amount"])),
    } for r in raw]


def absorption_rows(raw):
    return [{
        "sender_member": r["sender_member"], "step": int(r["step"]),
        **{f: float(_dec(r[f])) for f in ("rate", "units", "pool", "received", "charged", "variance")},
    } for r in raw]


def _frozen_at(raw):
    """The latest frozen_at of the rows, or None for live rows."""
    stamps = [r.get("frozen") for r in raw if r.get("frozen")]
    return max(str(s) for s in stamps) if stamps else None


def freeze_message(run, frozen_at):
    if run.amounts_after_approval == FREEZE:
        when = ("%s UTC" % frozen_at) if frozen_at else "a time the warehouse did not record"
        return ("Amounts frozen at %s (Freeze at Approval). Booked is today's trial balance: a "
                "Share of Pool sender whose After is not 0 has moved since the freeze; the "
                "warehouse drift warning names the run." % when)
    return "Amounts follow the latest data: Booked, Sent and Received all read today's trial balance."


# ── the report ─────────────────────────────────────────────────────────────

def _load_run(name):
    if not frappe.db.exists("Cost Allocation Run", name):
        frappe.throw("Cost Allocation Run %s does not exist." % name)
    run = frappe.get_doc("Cost Allocation Run", name)
    run.check_permission("read")
    return run


def _member_label(run):
    return frappe.db.get_value("Dimension", run.allocation_dimension, "label") or run.allocation_dimension


#: amount is Decimal(38,16): FORMAT JSON writes a Decimal as a bare number
#: unless quoted, and json.loads would read it as a float, so a 1/3 split would
#: sum a few 1e-13 off and the conservation line would report a difference
#: that is not there. Quoted, every amount arrives as exact text.
_SETTINGS = {"output_format_json_quote_decimals": 1}


def _read(sql, params):
    try:
        return ch_read.rows(sql, params, settings=_SETTINGS)
    except Exception as e:  # noqa: BLE001 — a failure is never "no rows"
        if ch_read.not_built(e):
            raise _NotBuilt() from e
        frappe.throw("Cost allocation could not be read from the warehouse: %s" % e)


class _NotBuilt(Exception):
    pass


NOT_BUILT = ("The cost allocation model has not been built yet: run the warehouse build, then "
             "open this report again.")
NOT_RUN_YET = ("The allocation build has not run for this run yet: its lines appear after the next "
               "warehouse build.")


def execute(filters=None):
    # the JSON's roles exactly (konsol#757 review m6): System Manager has no report permission
    # on Cost Allocation Run, so Frappe refuses it before this line; listing it here was dead
    frappe.only_for(("EPM Admin", "EPM Analyst", "EPM User", "Entity Accountant"))
    filters = frappe._dict(filters or {})
    view = filters.get("view") or BY_DEPARTMENT
    if view not in VIEWS:
        frappe.throw("Unknown view %r: choose one of %s." % (view, ", ".join(VIEWS)))
    if not filters.get("run"):
        return columns(view, "Member"), [], "Choose an approved Cost Allocation Run."
    allowed = allowed_entity_codes()
    if allowed is not None and not allowed:
        return columns(view, "Member"), [], ("No entity is assigned to you, so there is no allocation "
                                             "to show. Ask an EPM Admin to assign your entities.")
    # Scope first: Frappe's own check_permission refusal names the linked
    # entity (a User Permission that applies to all doctypes), so it must not
    # be the one that answers an out-of-scope request (CA-RPT-A 5c).
    entity = frappe.db.get_value("Cost Allocation Run", filters.get("run"), "entity")
    if allowed is not None and entity is not None and entity not in allowed:
        frappe.throw("You may not see this run's entity. Choose a run of one of your entities.",
                     frappe.PermissionError)
    run = _load_run(filters.get("run"))
    cols = columns(view, _member_label(run))
    if int(run.docstatus or 0) == 0:
        return cols, [], ("Run %s is %s: the allocation runs after approval, so there is nothing "
                          "to show yet." % (run.name, run.status or "a draft"))
    if int(run.docstatus) == 2:
        return cols, [], ("Run %s is cancelled: its lines leave the warehouse at the next build. "
                          "The run stays as the audit trail." % run.name)
    try:
        if view == ABSORPTION:
            data, message = _absorption(run)
        elif view == LINES:
            data, message = _lines(run)
        else:
            data, message = _amounts(run, by_account=(view == BY_ACCOUNT))
    except _NotBuilt:
        return cols, [], NOT_BUILT
    return cols, data, message


def _amounts(run, by_account):
    sums = _read(*sums_query(run.name, by_account))
    if not sums:
        return [], NOT_RUN_YET
    members = {r["member"] for r in sums}
    column = dimension_column(run.allocation_dimension, _declared_dimensions())
    booked = _read(*booked_query(column, run, members, by_account))
    rows, total_booked, total_after = amount_rows(sums, booked, by_account)
    if total_after == total_booked:
        conserved = ("Total Booked %s = Total After %s: the allocation conserved the cost."
                     % (_money(total_booked), _money(total_after)))
    else:
        conserved = ("Total After %s differs from Total Booked %s by %s: the lines do not cancel; "
                     "check the warehouse's allocation tests for this run."
                     % (_money(total_after), _money(total_booked), _money(total_after - total_booked)))
    return rows, " ".join([conserved, freeze_message(run, _frozen_at(sums))])


def _lines(run):
    raw = _read(_LINES_SQL, {"run": run.name})
    if not raw:
        return [], NOT_RUN_YET
    return line_rows(raw), freeze_message(run, _frozen_at(raw))


def _absorption(run):
    bases = {(w.basis or model.SHARE_OF_POOL) for w in run.weights or []}
    if model.DECLARED_RATE not in bases:
        return [], ("Run %s has no Declared Rate step, so there is no absorption variance: every "
                    "sender distributes its whole pool." % run.name)
    raw = _read(_ABSORPTION_SQL, {"run": run.name})
    if not raw:
        return [], NOT_RUN_YET
    return absorption_rows(raw), " ".join([
        "Variance = Pool + Received - Charged: positive is under-absorbed (the sender charged less "
        "than it cost), negative over-absorbed. It stays with the sender, never spread to receivers.",
        freeze_message(run, _frozen_at(raw))])
