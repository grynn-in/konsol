"""Allocated Profit and Loss: each department's profit and loss after allocation
(konsol#269 option E, stage B; Deepak Pai, 2 Dec 2026).

The numbers are the warehouse's: konsolidat's ``gold_cost_allocation_pnl``
holds one row per (scenario, entity, year, period, allocation dimension,
member, account) for every slice that at least one approved Cost Allocation
Run touched: ``booked`` (the scenario trial balance projected onto the
dimension), ``allocated`` (the sum of every approved run's lines, live and
frozen) and ``after`` = booked + allocated, with ``runs``, the runs whose
lines touch the row. Its accounts are the slice's profit-and-loss accounts
plus any account a run touched, so no line is dropped. Amounts are in the
entity's trial balance currency, debit-positive like the trial balance.

This report lays one slice out as a tree:

- a member row (indent 0): its sums over its accounts;
- its account rows (indent 1), each naming the runs that touched it;
- a "Profit after allocation" row (indent 1): -(sum) over the member's
  profit-and-loss accounts, so profit reads positive (konsol#562 option E,
  Deepak Pai, 18 Nov 2026); its Booked is the profit before allocation. An
  account declared Balance Sheet on its Main Account is shown but left out
  of this row, and the message names it;
- a Total row and its profit row. Total Allocated is 0 when the allocation
  conserved the cost; the message shows it rather than assuming it.

A blank member shows as "Unassigned" (konsol#111), sorted last. Year to
Date sums periods 1..P. Once a run exists in any period of the year, the
model covers every trial-balance period of that (scenario, entity, year,
dimension) (scope amended 5 Dec 2026): a period no approved run allocates
has allocated 0, runs [] and after = booked, so a year-to-date sum keeps its
booked P&L. The message names such periods in range, and when none in range
was allocated it says so instead of "conserved". The dimension is a column
value in this model, so no identifier is interpolated: every value is a
bound ClickHouse parameter.

Never a silent zero: an unbuilt model, a slice no approved run has been
built for, more than one dimension with none chosen, a dimension the slice
does not allocate on, and a member with no rows are each a message.

Scope: a user with assigned entities (``allowed_entity_codes``) reads those
entities only; another entity in the filter is refused without naming it.

Read-only (GET): ClickHouse through ``ch_read`` only, nothing written.
"""
from decimal import Decimal

import frappe

from konsol.close import ch_read
from konsol.entity_permissions import allowed_entity_codes

_TABLE = "epm_gold.gold_cost_allocation_pnl"

UNASSIGNED = "Unassigned"
PROFIT = "Profit after allocation"
TOTAL = "Total"
BALANCE_SHEET = "Balance Sheet"

REQUIRED = ("entity", "scenario", "fiscal_year", "fiscal_period")

NOT_BUILT = ("The allocated profit and loss model has not been built yet: run the warehouse build, then "
             "open this report again.")

#: booked, allocated and after are Decimal(38,16): FORMAT JSON writes a
#: Decimal as a bare number unless quoted, and json.loads would read it as a
#: float, so a 1/3 split would sum a few 1e-13 off and the conservation line
#: would report a difference that is not there. Quoted, every amount arrives
#: as exact text.
_SETTINGS = {"output_format_json_quote_decimals": 1}


def columns(dimension_label):
    def amount(label, fieldname):
        return {"fieldname": fieldname, "label": label, "fieldtype": "Float", "precision": 2, "width": 130}
    return [
        {"fieldname": "line", "label": "%s / Account" % dimension_label, "fieldtype": "Data", "width": 240},
        {"fieldname": "main_account", "label": "Account", "fieldtype": "Link", "options": "Main Account",
         "width": 110},
        amount("Booked", "booked"), amount("Allocated", "allocated"), amount("After", "after"),
        {"fieldname": "runs", "label": "Runs", "fieldtype": "Data", "width": 220},
    ]


# ── queries: every value bound ─────────────────────────────────────────────

def _slice_where(year_to_date):
    period = "<=" if year_to_date else "="
    return ("scenario_id = {scenario:String} AND data_area_id = {entity:String} "
            "AND fiscal_year = {fiscal_year:UInt16} AND fiscal_period %s {fiscal_period:UInt8}" % period)


def _slice_params(filters):
    return {"scenario": filters.scenario, "entity": filters.entity,
            "fiscal_year": int(filters.fiscal_year), "fiscal_period": int(filters.fiscal_period)}


def dimensions_query(filters):
    """The dimensions the slice holds, per period: its rows, and how many of
    them a run touched. A period with ``allocated_rows`` 0 has no approved
    run (scope amended 5 Dec 2026: the model covers every TB period of a year
    once any period of it has a run)."""
    sql = ("SELECT allocation_dimension, fiscal_period, count() AS n, "
           "countIf(notEmpty(runs)) AS allocated_rows FROM %s WHERE %s "
           "GROUP BY allocation_dimension, fiscal_period ORDER BY allocation_dimension, fiscal_period"
           % (_TABLE, _slice_where(filters.year_to_date)))
    return sql, _slice_params(filters)


def rows_query(filters, dimension, member=None):
    """One row per member and account of the slice on ``dimension``, the
    periods summed (one period, or 1..P year to date). The aliases differ from
    the columns they sum (CYCLIC_ALIASES); runs are united and sorted."""
    where = [_slice_where(filters.year_to_date), "allocation_dimension = {dimension:String}"]
    params = dict(_slice_params(filters), dimension=dimension)
    if member is not None:
        where.append("member = {member:String}")
        params["member"] = member
    sql = (
        "SELECT member, main_account, "
        "sum(booked) AS booked_sum, sum(allocated) AS allocated_sum, sum(after) AS after_sum, "
        "arraySort(arrayDistinct(arrayFlatten(groupArray(runs)))) AS run_list, "
        "groupUniqArray(currency) AS currencies "
        "FROM %s WHERE %s GROUP BY member, main_account ORDER BY member, main_account"
        % (_TABLE, " AND ".join(where))
    )
    return sql, params


# ── shaping ────────────────────────────────────────────────────────────────

def _dec(value):
    return Decimal(str(value)) if value not in (None, "") else Decimal(0)


def _money(value):
    return "{:,.2f}".format(float(value))


def _member_label(member):
    return member if member else UNASSIGNED


def _runs_text(runs):
    return ", ".join(sorted(set(runs)))


def _sums():
    return {"booked": Decimal(0), "allocated": Decimal(0), "after": Decimal(0)}


def _add(into, row):
    for f in into:
        into[f] += row[f]


def _profit_row(key, parent_key, sums):
    """-(sum) over the P&L accounts: profit positive (konsol#562)."""
    return {"line": PROFIT, "key": key, "parent_key": parent_key, "indent": 1, "main_account": None,
            "booked": float(-sums["booked"]), "allocated": float(-sums["allocated"]),
            "after": float(-sums["after"]), "runs": "", "_profit": 1}


def tree_rows(raw, balance_sheet_accounts):
    """The tree: member, accounts, profit; then Total and its profit. Decimal
    throughout, floats only on the way out. Returns (rows, total sums, total
    profit sums, every run)."""
    per_member = {}
    for r in raw:
        per_member.setdefault(r["member"], []).append({
            "main_account": r["main_account"], "booked": _dec(r["booked_sum"]),
            "allocated": _dec(r["allocated_sum"]), "after": _dec(r["after_sum"]),
            "runs": list(r.get("run_list") or [])})
    out, total, total_profit, all_runs = [], _sums(), _sums(), set()
    for member in sorted(per_member, key=lambda m: (m == "", m)):
        accounts = sorted(per_member[member], key=lambda a: a["main_account"])
        member_key = "m:" + member
        sums, profit, runs = _sums(), _sums(), set()
        account_rows = []
        for a in accounts:
            _add(sums, a)
            runs.update(a["runs"])
            is_bs = a["main_account"] in balance_sheet_accounts
            if not is_bs:
                _add(profit, a)
            row = {"line": a["main_account"], "key": "a:%s/%s" % (member, a["main_account"]),
                   "parent_key": member_key, "indent": 1, "main_account": a["main_account"],
                   "booked": float(a["booked"]), "allocated": float(a["allocated"]),
                   "after": float(a["after"]), "runs": _runs_text(a["runs"])}
            if is_bs:
                row["_balance_sheet"] = 1
            account_rows.append(row)
        out.append({"line": _member_label(member), "key": member_key, "parent_key": None, "indent": 0,
                    "main_account": None, "booked": float(sums["booked"]),
                    "allocated": float(sums["allocated"]), "after": float(sums["after"]),
                    "runs": _runs_text(runs), "_member": 1})
        out.extend(account_rows)
        out.append(_profit_row("p:" + member, member_key, profit))
        _add(total, sums)
        _add(total_profit, profit)
        all_runs.update(runs)
    out.append({"line": TOTAL, "key": "m:" + TOTAL, "parent_key": None, "indent": 0, "main_account": None,
                "booked": float(total["booked"]), "allocated": float(total["allocated"]),
                "after": float(total["after"]), "runs": _runs_text(all_runs), "_total": 1})
    out.append(_profit_row("p:" + TOTAL, "m:" + TOTAL, total_profit))
    return out, total, total_profit, all_runs


# ── the report ─────────────────────────────────────────────────────────────

class _NotBuilt(Exception):
    pass


def _read(sql, params):
    try:
        return ch_read.rows(sql, params, settings=_SETTINGS)
    except Exception as e:  # noqa: BLE001 — a failure is never "no rows"
        if ch_read.not_built(e):
            raise _NotBuilt() from e
        frappe.throw("The allocated profit and loss could not be read from the warehouse: %s" % e)


def _dimension_label(dimension):
    return frappe.db.get_value("Dimension", dimension, "label") or dimension


def _balance_sheet_accounts(accounts):
    """The accounts of ``accounts`` declared Balance Sheet on their Main
    Account: shown, but not profit."""
    if not accounts:
        return set()
    rows = frappe.get_all("Main Account", filters={"name": ["in", sorted(accounts)]},
                          fields=["name", "statement_section"])
    return {r.name for r in rows if r.statement_section == BALANCE_SHEET}


def _slice_text(filters):
    period = "FY%s P%s" % (int(filters.fiscal_year), int(filters.fiscal_period))
    if filters.year_to_date:
        period = "FY%s P1 to P%s (year to date)" % (int(filters.fiscal_year), int(filters.fiscal_period))
    return "%s, %s, %s" % (filters.entity, filters.scenario, period)


def execute(filters=None):
    frappe.only_for(("EPM Admin", "EPM Analyst", "EPM User", "Entity Accountant", "System Manager"))
    filters = frappe._dict(filters or {})
    filters.year_to_date = int(filters.get("year_to_date") or 0)
    if any(not filters.get(f) for f in REQUIRED):
        return columns("Member"), [], "Choose Entity, Scenario, Fiscal Year and Fiscal Period."
    allowed = allowed_entity_codes()
    if allowed is not None and not allowed:
        return columns("Member"), [], ("No entity is assigned to you, so there is no allocated profit and loss to "
                                       "show. Ask an EPM Admin to assign your entities.")
    if allowed is not None and filters.entity not in allowed:
        frappe.throw("You may not see the entity in the Entity filter. Choose one of your entities.",
                     frappe.PermissionError)
    try:
        return _report(filters)
    except _NotBuilt:
        return columns("Member"), [], NOT_BUILT


def _periods_without_run(per_period, dimension):
    """The periods in range on ``dimension`` that no approved run allocates:
    their rows carry booked only (allocated 0, runs [])."""
    allocated = {}
    for r in per_period:
        if r["allocation_dimension"] == dimension:
            p = int(r["fiscal_period"])
            allocated[p] = allocated.get(p, 0) + int(r.get("allocated_rows") or 0)
    return sorted(p for p, n in allocated.items() if n == 0)


def _report(filters):
    per_period = _read(*dimensions_query(filters))
    found = sorted({r["allocation_dimension"] for r in per_period})
    if not found:
        return columns("Member"), [], (
            "No approved Cost Allocation Run has been built for %s. An approved run's lines appear "
            "after the next warehouse build; a draft run allocates nothing." % _slice_text(filters))
    labels = {d: _dimension_label(d) for d in found}
    chosen = filters.get("allocation_dimension")
    if chosen and chosen not in found:
        return columns(_dimension_label(chosen)), [], (
            "%s allocates on %s, not on %s. Choose one of those in Dimension, or clear it."
            % (_slice_text(filters), ", ".join(labels[d] for d in found), _dimension_label(chosen)))
    if not chosen and len(found) > 1:
        return columns("Member"), [], (
            "%s allocates on more than one dimension: %s. Choose one in Dimension."
            % (_slice_text(filters), ", ".join(labels[d] for d in found)))
    dimension = chosen or found[0]
    cols = columns(labels[dimension])
    member = filters.get("member")
    bound_member = ("" if member == UNASSIGNED else member) if member else None
    raw = _read(*rows_query(filters, dimension, bound_member))
    if not raw:
        return cols, [], ("No row for member %s on %s in %s. Clear Member to see every member."
                          % (member, labels[dimension], _slice_text(filters)))
    balance_sheet = _balance_sheet_accounts({r["main_account"] for r in raw})
    rows, total, total_profit, runs = tree_rows(raw, balance_sheet)
    currencies = sorted({c for r in raw for c in (r.get("currencies") or [])})
    without_run = _periods_without_run(per_period, dimension)
    return cols, rows, " ".join(_messages(filters, labels[dimension], total, total_profit, runs,
                                          currencies, balance_sheet, raw, without_run))


def _periods_text(periods):
    return ", ".join("P%s" % p for p in periods)


def _messages(filters, dimension_label, total, total_profit, runs, currencies, balance_sheet, raw,
              without_run):
    parts = []
    year, period = int(filters.fiscal_year), int(filters.fiscal_period)
    in_range = list(range(1, period + 1)) if filters.year_to_date else [period]
    if without_run and set(without_run) >= set(in_range):
        # nothing in range was allocated: say so first, never "conserved"
        parts.append("No approved run allocates FY%s %s: Booked is shown as is (Allocated 0, After = "
                     "Booked). An approved run's lines appear after the next warehouse build."
                     % (year, _periods_text(in_range)))
    elif total["allocated"] == 0:
        parts.append("Total Allocated 0.00: the allocation conserved the cost (Total After %s = Total "
                     "Booked %s)." % (_money(total["after"]), _money(total["booked"])))
    else:
        parts.append("Total Allocated %s is not 0: the runs' lines do not cancel, so Total After %s "
                     "differs from Total Booked %s; check the warehouse's allocation tests for this "
                     "slice." % (_money(total["allocated"]), _money(total["after"]),
                                 _money(total["booked"])))
    currency = " or ".join(currencies) if currencies else "the entity's trial balance currency"
    if len(currencies) > 1:
        parts.append("The slice carries more than one currency (%s): the sums mix them." % currency)
    parts.append("Amounts in %s, debit-positive like the trial balance; %s is -(sum of After) over the "
                 "profit-and-loss accounts, so profit reads positive: %s after allocation, %s before."
                 % (currency, PROFIT, _money(-total_profit["after"]), _money(-total_profit["booked"])))
    if filters.year_to_date:
        parts.append("Year to Date: periods 1 to %s summed." % period)
    if without_run and not set(without_run) >= set(in_range):
        parts.append("%s: no approved run, booked shown as is (Allocated 0)."
                     % _periods_text(without_run))
    if runs:
        parts.append("%s: %s." % ("Run" if len(runs) == 1 else "Runs", _runs_text(runs)))
    if balance_sheet:
        parts.append("%s declared Balance Sheet on its Main Account, shown but left out of %s: %s."
                     % ("Account" if len(balance_sheet) == 1 else "Accounts", PROFIT,
                        ", ".join(sorted(balance_sheet))))
    if any(r["member"] == "" for r in raw):
        parts.append("%s: rows with no value on %s (konsol#111)." % (UNASSIGNED, dimension_label))
    return parts
