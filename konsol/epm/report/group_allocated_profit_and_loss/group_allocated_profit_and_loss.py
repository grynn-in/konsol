"""Group Allocated Profit and Loss: each department's profit and loss after
allocation across a consolidation group, in the group's currency (konsol#269
option E, final stage; option A chosen under the standing rule, 5 Dec 2026,
not Deepak Pai's own pick).

The numbers are the warehouse's: konsolidat's ``gold_cost_allocation_group_pnl``
holds each entity's allocated P&L (``gold_cost_allocation_pnl``: booked,
allocated, after) translated into the group's currency at the rate, and carried
at the share, that the consolidated trial balance applies to that entity and
period (full at 100%, proportional at the operator's share; equity, none and
periods outside the ownership window have no row). One row per (group,
scenario, entity, year, period, allocation dimension, member, account); the
actual scenario only. The statutory consolidation is untouched: this is a
management view beside it.

The report lays one slice of one group out as the Allocated Profit and Loss
does, and shares its tree: a member row, its account rows, a "Profit after
allocation" row per member (profit positive, konsol#562), a Total with its
profit row. The sums are the entities' translated amounts added together in
the group's currency.

What the message adds, because a group figure must say what it holds:

- the entities in the view, each with the consolidation method, the share and
  the rate(s) the consolidated trial balance applied;
- the allocated entities of the slice that are NOT in the view, per period of
  the range and each with that period's reason, read from the allocated P&L
  and ``gold_entity_ownership``: outside the ownership window, ownership chain
  unresolved, held at equity, not consolidated, in no consolidation group for
  the period; and "consolidation not built for this period" for an entity the
  ownership consolidates in full or proportionally that the consolidated
  trial balance holds no row for (review m1: that is a build gap, not an
  ownership verdict). The warehouse lists the same slices
  (``assert_cost_allocation_group_pnl_excluded_named``,
  ``assert_cost_allocation_group_pnl_entity_resolved``). Over a Year to Date
  range an entity is named for each period it is missing, with that period's
  reason (review m2): one verdict is never spread over the range.
- an entity bought or sold mid-period under Pro-rate by days is carried at the
  fraction of the period the group held it (the view's ``period_fraction``,
  the deal journals' fraction), and the entity line says so.

Scope: a group figure mixes entities, so a user with assigned entities
(``allowed_entity_codes`` not None, an empty set included) is refused and
pointed at the entity report; unrestricted roles read it.

Never a silent zero: an unbuilt model, a group and slice with no row, more
than one dimension with none chosen, a dimension the slice does not allocate
on, and a member with no rows are each a message. Every value is a bound
ClickHouse parameter; no identifier is interpolated.

Read-only (GET): ClickHouse through ``ch_read`` only, nothing written.
"""
import frappe

from konsol.close import ch_read
from konsol.entity_permissions import allowed_entity_codes
from konsol.epm.report.allocated_profit_and_loss.allocated_profit_and_loss import (
    PROFIT,
    UNASSIGNED,
    _balance_sheet_accounts,
    _dimension_label,
    _money,
    _periods_text,
    _periods_without_run,
    _runs_text,
    columns,
    tree_rows,
)

_TABLE = "epm_gold.gold_cost_allocation_group_pnl"
_PNL = "epm_gold.gold_cost_allocation_pnl"
_OWNERSHIP = "epm_gold.gold_entity_ownership"

#: the tolerance assert_cost_allocation_group_pnl_conserved accepts (konsolidat
#: materiality_floor()): the translated lines are Float64 products, so a
#: conserved allocation leaves noise near 1e-14 (live test CA-GV, 6 Dec 2026)
CONSERVED_FLOOR = 0.005

REQUIRED = ("consolidation_group", "scenario", "fiscal_year", "fiscal_period")

NOT_BUILT = ("The group allocated profit and loss model has not been built yet: run the warehouse build, "
             "then open this report again.")
SCOPED = ("This report shows a consolidation group across its entities, so it is for readers without "
          "an entity scope. A user with assigned entities reads the Allocated Profit and Loss of their "
          "own entities instead.")

#: the amounts are Float64 here, but booked_local and friends are Decimal(38,16)
#: and a future read of them must arrive as text: quoted on every read
_SETTINGS = {"output_format_json_quote_decimals": 1}


# ── queries: every value bound ─────────────────────────────────────────────

def _period_op(filters):
    return "<=" if filters.year_to_date else "="


def _slice_where(filters, dimension=None, member=None):
    parts = ["consolidation_group = {group:String}", "scenario_id = {scenario:String}",
             "fiscal_year = {fiscal_year:UInt16}", "fiscal_period %s {fiscal_period:UInt8}" % _period_op(filters)]
    params = {"group": filters.consolidation_group, "scenario": filters.scenario,
              "fiscal_year": int(filters.fiscal_year), "fiscal_period": int(filters.fiscal_period)}
    if dimension is not None:
        parts.append("allocation_dimension = {dimension:String}")
        params["dimension"] = dimension
    if member is not None:
        parts.append("member = {member:String}")
        params["member"] = member
    return " AND ".join(parts), params


def dimensions_query(filters):
    """The dimensions the slice holds, per period, and how many rows a run touched."""
    where, params = _slice_where(filters)
    sql = ("SELECT allocation_dimension, fiscal_period, count() AS n, "
           "countIf(notEmpty(runs)) AS allocated_rows FROM %s WHERE %s "
           "GROUP BY allocation_dimension, fiscal_period ORDER BY allocation_dimension, fiscal_period"
           % (_TABLE, where))
    return sql, params


def rows_query(filters, dimension, member=None):
    """One row per member and account, the entities and periods summed in the
    group's currency. The aliases differ from the columns they sum
    (CYCLIC_ALIASES); runs are united and sorted."""
    where, params = _slice_where(filters, dimension, member)
    sql = (
        "SELECT member, main_account, "
        "sum(booked_amount) AS booked_sum, sum(allocated_amount) AS allocated_sum, sum(after_amount) AS after_sum, "
        "arraySort(arrayDistinct(arrayFlatten(groupArray(runs)))) AS run_list, "
        "groupUniqArray(group_currency) AS currencies "
        "FROM %s WHERE %s GROUP BY member, main_account ORDER BY member, main_account" % (_TABLE, where)
    )
    return sql, params


def entities_query(filters, dimension):
    """The entities the view holds for the slice: method, share, currency and
    the rates the consolidated trial balance applied to their accounts."""
    where, params = _slice_where(filters, dimension)
    sql = (
        "SELECT data_area_id, any(consolidation_method) AS method, any(group_share) AS share, "
        "any(currency) AS entity_currency, arraySort(groupUniqArray(translation_rate)) AS rates, "
        "min(period_fraction) AS fraction "
        "FROM %s WHERE %s GROUP BY data_area_id ORDER BY data_area_id" % (_TABLE, where)
    )
    return sql, params


def excluded_query(filters, dimension):
    """The allocated (entity, period) pairs of the slice that are not in the
    view, each with that period's reason, from the allocated P&L and the
    ownership of the group. Keyed per period (review m2): ownership is a
    per-period fact, so a Year to Date range names an entity for each period
    it is missing. A LEFT JOIN miss reads known = 0 (join_use_nulls=0 fills the
    defaults), which is the 'in no group' case. The reasons are tested in the
    warehouse's order (outside window, chain unresolved, equity, none): the
    resolution writes method none on a row outside the window, so the cause
    comes first. The else arm is an entity consolidated in full or
    proportionally with a complete chain that the view lacks: the CTB holds
    no row for it, so the consolidation is not built for the period (review
    m1). assert_cost_allocation_group_pnl_excluded_named and
    assert_cost_allocation_group_pnl_entity_resolved list the same slices."""
    where, params = _slice_where(filters, dimension)
    op = _period_op(filters)
    sql = (
        "SELECT a.data_area_id AS entity, a.fiscal_period AS fiscal_period, "
        "multiIf(o.known = 0, 'in no consolidation group for the period', "
        "o.outside = 1, 'outside the ownership window', "
        "o.chain = 0, 'ownership chain unresolved', "
        "o.method = 'equity', 'held at equity', "
        "o.method = 'none', 'not consolidated', "
        "'consolidation not built for this period') AS reason "
        "FROM (SELECT DISTINCT data_area_id, fiscal_period FROM %(pnl)s WHERE scenario_id = {scenario:String} "
        "AND fiscal_year = {fiscal_year:UInt16} AND fiscal_period %(op)s {fiscal_period:UInt8} "
        "AND allocation_dimension = {dimension:String}) AS a "
        "LEFT JOIN (SELECT data_area_id, fiscal_period, 1 AS known, any(consolidation_method) AS method, "
        "max(outside_ownership_window) AS outside, min(has_complete_chain) AS chain FROM %(own)s "
        "WHERE consolidation_group = {group:String} AND fiscal_year = {fiscal_year:UInt16} "
        "AND fiscal_period %(op)s {fiscal_period:UInt8} GROUP BY data_area_id, fiscal_period) AS o "
        "ON o.data_area_id = a.data_area_id AND o.fiscal_period = a.fiscal_period "
        "WHERE (a.data_area_id, a.fiscal_period) NOT IN "
        "(SELECT DISTINCT data_area_id, fiscal_period FROM %(table)s WHERE %(where)s) "
        "ORDER BY entity, fiscal_period"
        % {"pnl": _PNL, "own": _OWNERSHIP, "table": _TABLE, "where": where, "op": op}
    )
    return sql, params


# ── the report ─────────────────────────────────────────────────────────────

class _NotBuilt(Exception):
    pass


def _read(sql, params):
    try:
        return ch_read.rows(sql, params, settings=_SETTINGS)
    except Exception as e:  # noqa: BLE001 — a failure is never "no rows"
        if ch_read.not_built(e):
            raise _NotBuilt() from e
        frappe.throw("The group allocated profit and loss could not be read from the warehouse: %s" % e)


def _slice_text(filters):
    period = "FY%s P%s" % (int(filters.fiscal_year), int(filters.fiscal_period))
    if filters.year_to_date:
        period = "FY%s P1 to P%s (year to date)" % (int(filters.fiscal_year), int(filters.fiscal_period))
    return "%s, %s, %s" % (filters.consolidation_group, filters.scenario, period)


def execute(filters=None):
    # the JSON's roles exactly (review m6): System Manager has no report permission on
    # Scenario, so Frappe refuses it before this line; listing it here was dead
    frappe.only_for(("EPM Admin", "EPM Analyst", "EPM User"))
    filters = frappe._dict(filters or {})
    filters.year_to_date = int(filters.get("year_to_date") or 0)
    if any(not filters.get(f) for f in REQUIRED):
        return columns("Member"), [], "Choose Consolidation Group, Scenario, Fiscal Year and Fiscal Period."
    if allowed_entity_codes() is not None:
        frappe.throw(SCOPED, frappe.PermissionError)
    try:
        return _report(filters)
    except _NotBuilt:
        return columns("Member"), [], NOT_BUILT


def _report(filters):
    per_period = _read(*dimensions_query(filters))
    found = sorted({r["allocation_dimension"] for r in per_period})
    if not found:
        return columns("Member"), [], (
            "No group allocated profit and loss for %s. The view holds an entity's allocation once an "
            "approved Cost Allocation Run of the actual scenario and the consolidated trial balance of the "
            "period are both built; an approved run's lines appear after the next warehouse build."
            % _slice_text(filters))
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
    entities = _read(*entities_query(filters, dimension))
    excluded = _read(*excluded_query(filters, dimension))
    without_run = _periods_without_run(per_period, dimension)
    return cols, rows, " ".join(_messages(filters, labels[dimension], total, total_profit, runs, currencies,
                                          balance_sheet, raw, without_run, entities, excluded))


def _pct(share):
    value = float(share) * 100
    return ("%d%%" % round(value)) if abs(value - round(value)) < 1e-9 else ("%.2f%%" % value)


def _rates(rates):
    return ", ".join("%g" % float(r) for r in (rates or []))


def _entity_text(e):
    text = "%s (%s, %s, %s at %s" % (e["data_area_id"], e["method"], _pct(e["share"]),
                                     e.get("entity_currency") or "?", _rates(e.get("rates")))
    fraction = e.get("fraction")
    if fraction is not None and float(fraction) < 1:
        text += ", %s of a deal period held (pro-rated by days)" % _pct(fraction)
    return text + ")"


def _excluded_text(excluded, year_to_date):
    """One entry per entity; over a range, each missing period with its own
    reason: 'ZZE2 (P2: outside the ownership window)'."""
    by_entity = {}
    for e in excluded:
        by_entity.setdefault(e["entity"], []).append(e)
    parts = []
    for entity, rows in by_entity.items():
        if year_to_date:
            parts.append("%s (%s)" % (entity, "; ".join(
                "P%s: %s" % (int(r["fiscal_period"]), r["reason"])
                for r in sorted(rows, key=lambda r: int(r["fiscal_period"])))))
        else:
            parts.append("%s (%s)" % (entity, "; ".join(dict.fromkeys(r["reason"] for r in rows))))
    return "; ".join(parts)


def _messages(filters, dimension_label, total, total_profit, runs, currencies, balance_sheet, raw,
              without_run, entities, excluded):
    parts = []
    year, period = int(filters.fiscal_year), int(filters.fiscal_period)
    in_range = list(range(1, period + 1)) if filters.year_to_date else [period]
    currency = " or ".join(currencies) if currencies else "the group's currency"
    if without_run and set(without_run) >= set(in_range):
        parts.append("No approved run allocates FY%s %s: Booked is shown as is (Allocated 0, After = "
                     "Booked). An approved run's lines appear after the next warehouse build."
                     % (year, _periods_text(in_range)))
    elif abs(float(total["allocated"])) < CONSERVED_FLOOR:
        parts.append("Total Allocated 0.00: the allocation conserved the group's cost (Total After %s = "
                     "Total Booked %s)." % (_money(total["after"]), _money(total["booked"])))
    else:
        parts.append("Total Allocated %s is not 0: the entities' translated lines do not cancel, which happens "
                     "when a run's allocation account translates at another rate than its pool; check the "
                     "warehouse's allocation tests for this slice (Total After %s, Total Booked %s)."
                     % (_money(total["allocated"]), _money(total["after"]), _money(total["booked"])))
    if len(currencies) > 1:
        parts.append("The slice carries more than one currency (%s): the sums mix them." % currency)
    parts.append("Amounts in %s, the group's currency, at the rates and shares the consolidated trial balance "
                 "applies to each entity and period; debit-positive like the trial balance. %s is -(sum of "
                 "After) over the profit-and-loss accounts, so profit reads positive: %s after allocation, "
                 "%s before." % (currency, PROFIT, _money(-total_profit["after"]), _money(-total_profit["booked"])))
    if entities:
        parts.append("Entities in this view: %s." % "; ".join(_entity_text(e) for e in entities))
    if excluded:
        parts.append("Not in this view: %s." % _excluded_text(excluded, filters.year_to_date))
    else:
        parts.append("Every allocated entity of the slice is in this view.")
    if filters.year_to_date:
        parts.append("Year to Date: periods 1 to %s summed." % period)
    if without_run and not set(without_run) >= set(in_range):
        parts.append("%s: no approved run, booked shown as is (Allocated 0)." % _periods_text(without_run))
    if runs:
        parts.append("%s: %s." % ("Run" if len(runs) == 1 else "Runs", _runs_text(runs)))
    if balance_sheet:
        parts.append("%s declared Balance Sheet on its Main Account, shown but left out of %s: %s."
                     % ("Account" if len(balance_sheet) == 1 else "Accounts", PROFIT,
                        ", ".join(sorted(balance_sheet))))
    if any(r["member"] == "" for r in raw):
        parts.append("%s: rows with no value on %s (konsol#111)." % (UNASSIGNED, dimension_label))
    return parts
