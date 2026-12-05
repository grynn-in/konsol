"""Reporting hierarchy resolution and ClickHouse batch queries for =K.EPM() v2."""
from __future__ import annotations

import re
from collections import defaultdict

import requests

from konsol import tb_coverage
from konsol.identifier_rule import SAFE_IDENTIFIER as _SAFE_IDENTIFIER
from konsol.period_read_model import sql_aggregate

_SAFE_SCENARIO_ID = re.compile(r"^[A-Za-z0-9_]+$")
_ENTITY_WILDCARD = {"", "*", "ALL"}

HIERARCHY_SCENARIO_CONFIG = {
    "actuals": {
        "table": "epm_gold.gold_tb_at_hierarchy_node",
        "measures": {
            "period_net_amount", "period_debit", "period_credit", "transaction_count",
        },
        "has_scenario_id": False,
    },
    "budget": {
        "table": "epm_gold.gold_budget_at_hierarchy_node",
        "measures": {"period_amount", "annual_amount"},
        "has_scenario_id": True,
        "has_layer": True,
        # The hierarchy's axis must be an in_budget dimension: the rollup
        # carries only those (validate_hierarchy_read).
        "in_budget_axis": True,
        # The rollup holds forecast scenarios too, every approved round side
        # by side. A budget read refuses a forecast id (konsol#348 S6 review
        # B1) and, naming none, reads the year's one active budget scenario,
        # as the flat read does: never two budgets added together (konsol#563).
        "excludes_forecast": True,
    },
    # konsol#348 S6-Q1 (b), decided by Deepak Pai, 17 Nov 2026: a forecast
    # scenario holds several approved rounds per year side by side (by
    # `cycle`), and this read binds scenario_id and layer but never cycle, so
    # over the budget rollup it added the rounds. Rounds never sum: the
    # forecast reads the rollup narrowed to the DECLARED current round (the
    # Current Forecast; a year with no declaration reads nothing). Budget
    # keeps the rollup: one Cycle per (scenario, year) by rule.
    "forecast": {
        "table": "epm_gold.gold_forecast_current_at_hierarchy_node",
        "measures": {"period_amount", "annual_amount"},
        "has_scenario_id": True,
        "has_layer": True,
        "in_budget_axis": True,
        # The view is empty for a (scenario, year) with no declaration: the
        # read refuses it by name rather than read 0 (S6 review m2).
        "needs_current_forecast": True,
    },
    "variance": {
        "table": "epm_gold.gold_variance_at_hierarchy_node",
        "measures": {"variance_abs", "actual_amount", "budget_amount"},
        # One set of rows per active budget scenario (konsol#214): a read that
        # did not filter on it would add budget scenarios together, so every
        # variance read names one (the request's, else the single active one).
        "has_scenario_id": True,
        "scenario_column": "budget_scenario_id",
        "needs_budget_scenario": True,
        "in_budget_axis": True,
    },
    # konsol#657 option A (5 Dec 2026, under the standing rule: product,
    # configurable, not opinionated; not Deepak Pai's own pick): the allocated
    # P&L (konsol#269 option E, stage C) rolled up to reporting hierarchy
    # nodes, konsolidat's gold_cost_allocation_pnl_at_hierarchy_node, built
    # as the budget rollup is: the tree resolved per period end_date, leaves
    # joined only where the hierarchy's dimension IS the slice's
    # allocation_dimension, so a slice allocated on another dimension never
    # lands on a node. Entity currency, grouped by currency, no layer.
    "allocated_pnl": {
        "table": "epm_gold.gold_cost_allocation_pnl_at_hierarchy_node",
        "measures": {"booked_amount", "allocated_amount", "after_amount"},
        "has_scenario_id": True,
        # The allocation dimensions are the budget dimensions
        # (get_budget_dimensions), so the axis rule is budget's.
        "in_budget_axis": True,
        # One set of rows per scenario (the actual and the budget runs) and no
        # rule that picks one when the read names none: a blank scenario_id
        # would add them together, so it is refused, as the flat read refuses
        # it (api._scenario_needed_error, PR #656 review B2).
        "needs_scenario_id": True,
        # Entity currency, and a wildcard read groups without data_area_id: two
        # entities in two currencies would be added together. The read asks
        # the rollup which currencies the cell spans and refuses more than one,
        # naming them (konsol#657 review MAJOR 3). Budget, forecast and
        # variance have the same gap, filed as konsol#751, not changed here.
        "one_currency": True,
    },
}


def currencies_error(sc, node, currencies, entity):
    """Why a hierarchy read of ``sc`` at ``node`` cannot read its cell: the
    rows span ``currencies`` (two or more), and amounts in two currencies
    never sum (konsol#657 review MAJOR 3). ``entity`` is the named entity, or
    blank for a wildcard read over the reader's entities."""
    if entity:
        who, fix = f"entity '{entity}'", "Check the entity's trial balance currencies."
    else:
        who, fix = "the entities read", "Name one entity."
    return (
        f"Hierarchy scenario '{sc}' at node '{node}' holds {', '.join(currencies)} "
        f"for {who}: amounts in two currencies never sum. {fix}"
    )


def parse_currencies(cell):
    """The currencies in ClickHouse's TabSeparated rendering of an Array(String),
    ``['ZZC','ZZD']``, sorted; ``[]`` is no currency. A blank currency is
    dropped: gold_cost_allocation_pnl gives '' to a slice with no trial-balance
    rows, which is the entity's own currency, not a second one (#657 re-review)."""
    inner = cell.strip()[1:-1]
    names = (c.strip().strip("'") for c in inner.split(","))
    return sorted(c for c in names if c)


def scenario_needed_error(sc):
    """Why a hierarchy read of ``sc`` naming no scenario_id cannot proceed
    (konsol#657): the flat read's api._scenario_needed_error, for the rollup."""
    return (
        f"Hierarchy scenario '{sc}' keeps one set of rows per scenario and this "
        f"read names none, so the scenarios would be added together. Give "
        f"scenarioId (the scenario the rows were built on)."
    )


def _normalize_scenario(scenario):
    return (scenario or "actuals").strip().lower()


def _clickhouse_query(sql, params, ch_settings):
    """The flat path's api._clickhouse_query, so both paths report a failed
    query the same way: ClickHouse's reply logged, its code and exception
    name raised as api.ClickHouseQueryError (konsol#214 row K8). Imported
    here, not at load: api imports this module in its functions."""
    from konsol.api import _clickhouse_query as run

    return run(sql, params, ch_settings)


def entity_is_wildcard(entity):
    return (entity or "").strip().upper() in _ENTITY_WILDCARD


def choose_hierarchy(node_code, trees):
    """Pick the tree for a node when the formula names none.

    ``trees`` lists the published hierarchies that hold the node's code.
    Exactly one is an answer. None, or several, is an error, never a guess:
    the resolver used to take whichever tree was edited last, so a formula's
    value could change when someone edited a different tree.
    """
    if len(trees) == 1:
        return trees[0], None
    if not trees:
        return None, f"Node '{node_code}' is not in any published Reporting Hierarchy."
    return None, (
        f"Node '{node_code}' is in {len(trees)} published hierarchies "
        f"({', '.join(trees)}). Pass the hierarchy name to choose one."
    )


def choose_member(node_code, hierarchy_name, members):
    """The one member of a tree carrying ``node_code``, or an error.

    Two members sharing a code can't be told apart by a formula or by the
    warehouse rollup, which joins on the code.
    """
    if not members:
        return None, f"Node '{node_code}' not found in hierarchy '{hierarchy_name}'"
    if len(members) > 1:
        labels = ", ".join(str(m.get("member_label") or "?") for m in members)
        return None, (
            f"Node '{node_code}' is used by {len(members)} members of hierarchy "
            f"'{hierarchy_name}' ({labels}). Give each member its own Member Code."
        )
    return members[0], None


def _tranche_start(m):
    return str(m.get("effective_from") or "1900-01-01")


def covering_tranche(members, day):
    """The row of ONE code whose window covers ``day``, else None (konsol#220).

    A blank ``effective_from`` means 1900-01-01, a blank ``effective_to``
    means still open; both bounds are inclusive.
    """
    day = str(day)
    for m in members or []:
        end = m.get("effective_to")
        if _tranche_start(m) <= day and (not end or day <= str(end)):
            return m
    return None


def current_tranche(members, today):
    """The tranche of ONE code that applies on ``today`` (konsol#220).

    A renamed or moved node is several dated rows of one code. The row whose
    window covers ``today`` is the answer (a blank ``effective_from`` means
    1900-01-01, a blank ``effective_to`` means still open); when none does,
    the row with the latest ``effective_from``. None for no rows.
    """
    if not members:
        return None
    return covering_tranche(members, today) or max(members, key=_tranche_start)


def resolve_hierarchy_name(hierarchy_name, node_code):
    """The tree to read: the one named, else the only published tree holding
    the node. A node in several published trees is an error that names them."""
    import frappe

    node_code = (node_code or "").strip()
    if not node_code:
        return None, "hierarchy_node is required for hierarchy mode"

    hierarchy_name = (hierarchy_name or "").strip()
    if hierarchy_name:
        # MariaDB matches 'mgmt_2026' to MGMT_2026; ClickHouse would not, so
        # pass the stored spelling on.
        stored = frappe.db.get_value(
            "Reporting Hierarchy",
            {"hierarchy_name": hierarchy_name, "status": "Published"},
            "hierarchy_name",
        )
        if not stored:
            return None, f"Reporting Hierarchy '{hierarchy_name}' not found or not published"
        return stored, None

    holders = sorted(set(frappe.get_all(
        "Reporting Hierarchy Member",
        filters={"member_code": node_code},
        pluck="reporting_hierarchy",
    )))
    trees = frappe.get_all(
        "Reporting Hierarchy",
        filters={"name": ["in", holders], "status": "Published"},
        pluck="hierarchy_name",
        order_by="hierarchy_name asc",
    ) if holders else []
    return choose_hierarchy(node_code, trees)


def get_hierarchy_member(hierarchy_name, node_code, on=None, on_label=None):
    """Return member info dict or error string.

    Without ``on`` (reads) the tranche of today, or the latest one. With
    ``on`` (an ISO date) only the tranche covering that day; none covering it
    is an error naming the day and ``on_label``.
    """
    import frappe

    header = frappe.db.get_value(
        "Reporting Hierarchy",
        {"hierarchy_name": hierarchy_name},
        ["name", "dimension", "status"],
        as_dict=True,
    )
    if not header:
        return None, f"Reporting Hierarchy '{hierarchy_name}' not found"
    if header.status != "Published":
        return None, f"Reporting Hierarchy '{hierarchy_name}' is not published"

    # Every row here shares the code; the dated tranches of one node are not
    # duplicates, so only the one of today goes on (konsol#220).
    rows = frappe.get_all(
        "Reporting Hierarchy Member",
        filters={"reporting_hierarchy": header.name, "member_code": node_code},
        fields=["member_code", "member_label", "is_group", "effective_from", "effective_to"],
        order_by="name asc",
    )
    if on is None:
        tranche = current_tranche(rows, frappe.utils.today())
    else:
        tranche = covering_tranche(rows, on)
        if rows and tranche is None:
            when = f"{on} ({on_label})" if on_label else str(on)
            return None, f"Node '{node_code}' is not in hierarchy '{hierarchy_name}' on {when}."
    member, err = choose_member(node_code, hierarchy_name, [tranche] if tranche else [])
    if err:
        return None, err
    return {
        "hierarchy_name": hierarchy_name,
        "dimension": header.dimension,
        "member_code": member.member_code,
        "member_label": member.member_label,
        "is_group": bool(member.is_group),
    }, None


def validate_hierarchy_read(hierarchy_name, node_code, scenario, on=None, on_label=None):
    """Validate hierarchy + node for a read (group nodes allowed). ``on`` /
    ``on_label`` pick the tranche of one day (see get_hierarchy_member)."""
    hname, err = resolve_hierarchy_name(hierarchy_name, node_code)
    if err:
        return None, err
    info, err = get_hierarchy_member(hname, node_code, on=on, on_label=on_label)
    if err:
        return None, err

    sc = _normalize_scenario(scenario)
    if sc not in HIERARCHY_SCENARIO_CONFIG:
        allowed = ", ".join(sorted(HIERARCHY_SCENARIO_CONFIG))
        return None, f"Invalid scenario '{scenario}' for hierarchy mode. Allowed: {allowed}"

    if HIERARCHY_SCENARIO_CONFIG[sc].get("in_budget_axis"):
        from konsol.epm.budget_grain import budget_dimension_names
        if info["dimension"] not in budget_dimension_names():
            return None, (
                f"Hierarchy axis '{info['dimension']}' is not supported for scenario "
                f"'{sc}' (requires in_budget dimensions: "
                f"{', '.join(budget_dimension_names()) or 'none'}). "
                "Use actuals for this hierarchy, or rebuild the hierarchy on a budget dimension."
            )
    return {**info, "hierarchy_name": hname}, None


def validate_hierarchy_write(hierarchy_name, node_code, *, fiscal_year, fiscal_period):
    """Budget write-back only at leaf nodes, as the node is in the period
    written (konsol#220): the tranche covering the period's end date in the
    declared calendar. An undeclared period raises from period_dates."""
    from konsol.period_status import period_dates

    end = period_dates(fiscal_year, fiscal_period)[1]
    on = end.isoformat() if hasattr(end, "isoformat") else str(end)
    info, err = validate_hierarchy_read(
        hierarchy_name, node_code, "budget",
        on=on, on_label=f"FY{fiscal_year} P{fiscal_period}",
    )
    if err:
        return None, err
    if info["is_group"]:
        return None, (
            f"Node '{node_code}' is a group — budget write-back is only allowed at leaf nodes."
        )
    return info, None


def _active_budget_scenarios():
    """The scenario_ids of the active budget scenarios, sorted."""
    import frappe

    return frappe.get_all(
        "Scenario",
        filters={"scenario_type": "budget", "is_active": 1},
        pluck="scenario_id",
        order_by="scenario_id asc",
    )


def _scenario_ids():
    """Every Scenario's scenario_id, of any type, active or not."""
    import frappe

    return set(frappe.get_all("Scenario", pluck="scenario_id", limit_page_length=0))


def scenario_id_error(scenario_id, *, has_column, known, label):
    """Why a named ``scenario_id`` cannot filter a read, or None (konsol#287).

    A table with no scenario column would ignore it and read the total; a
    scenario_id that names no Scenario would filter to nothing and read 0.
    Either is a wrong number, so both are refused. ``known`` is a callable
    returning the set of Scenario ids, called only when needed.
    """
    if not scenario_id:
        return None
    if not has_column:
        return (f"{label} has no scenario column, so scenario_id "
                f"'{scenario_id}' cannot filter it. Leave scenario_id blank.")
    if _SAFE_SCENARIO_ID.match(scenario_id) and scenario_id not in known():
        return f"Scenario '{scenario_id}' does not exist, so there is nothing to read for it."
    return None


def _forecast_scenario_ids():
    """The scenario_ids of the forecast-type Scenarios, active or not."""
    import frappe

    return set(frappe.get_all(
        "Scenario", filters={"scenario_type": "forecast"}, pluck="scenario_id",
        limit_page_length=0))


def forecast_on_budget_read_error(scenario_id, forecast_ids):
    """Why a budget read cannot take ``scenario_id``, or None (konsol#348).

    The budget tables (gold_spread_budget, gold_budget_at_hierarchy_node) keep
    every approved round of a forecast year side by side, and a budget read
    binds scenario_id and layer, never cycle: a forecast id read the rounds
    added together. Rounds never sum (S6-Q1 b, Deepak Pai, 17 Nov 2026), so
    the read is refused and names the two that pick the declared round.
    ``forecast_ids`` is a callable returning the forecast Scenario ids.
    """
    if scenario_id and scenario_id in forecast_ids():
        return (
            f"Scenario '{scenario_id}' is a forecast, and the budget read sums "
            "every approved round of a forecast year. Read it with the "
            "'forecast' scenario (the declared current round) or "
            "'latest_estimate' instead.")
    return None


#: The clause a budget read that names no scenario refuses with when its
#: year has no active budget scenario (konsol#563, flat and hierarchy alike).
NO_BUDGET_TO_READ = "so there is no budget to read. Name scenario_id to read a forecast."


def _declared_forecasts_by_year():
    """{fiscal_year: [scenario_id, ...]} of the submitted Current Forecasts,
    one lookup however many years a call reads (konsol#348 S6-Q1 b)."""
    import frappe

    by_year = defaultdict(set)
    for row in frappe.get_all(
        "Current Forecast", filters={"docstatus": 1},
        fields=["scenario_id", "fiscal_year"], limit_page_length=0,
    ):
        by_year[int(row["fiscal_year"])].add(row["scenario_id"])
    return {year: sorted(ids) for year, ids in by_year.items()}


def _declared_as_of_periods():
    """{(scenario_id, fiscal_year): (fiscal_year, fiscal_period) or None} of
    the submitted Current Forecasts: the Regular period holding the round's
    as-of date. Periods at or before it are the round's actual side. None
    where the date is in no declared Regular period (konsol#559)."""
    import frappe

    found = {}
    out = {}
    for row in frappe.get_all(
        "Current Forecast", filters={"docstatus": 1},
        fields=["scenario_id", "fiscal_year", "as_of_date"], limit_page_length=0,
    ):
        day = str(row["as_of_date"] or "")[:10]
        if day not in found:
            period = frappe.get_all(
                "EPM Fiscal Year Period",
                filters={"period_type": "Regular", "start_date": ["<=", day],
                         "end_date": [">=", day]},
                fields=["parent", "fiscal_period"],
                order_by="parent asc, fiscal_period asc", limit_page_length=1,
            ) if day else []
            found[day] = (int(period[0]["parent"]), int(period[0]["fiscal_period"])) if period else None
        out[(row["scenario_id"], int(row["fiscal_year"]))] = found[day]
    return out


def _declared_cycles():
    """{(scenario_id, fiscal_year): budget_cycle} of the submitted Current
    Forecasts: the round a read of a table kept per round takes (konsol#348
    S6 KC1). One per pair (the doctype refuses a second live one)."""
    import frappe

    return {
        (row["scenario_id"], int(row["fiscal_year"])): row["budget_cycle"]
        for row in frappe.get_all(
            "Current Forecast", filters={"docstatus": 1},
            fields=["scenario_id", "fiscal_year", "budget_cycle"], limit_page_length=0)
    }


def round_in_clause(scenario_id, years, cycles, params, prefix):
    """`` AND (fiscal_year, cycle) IN (({<prefix>y0:Int32}, {<prefix>c0:String}), ...)``:
    the declared Cycle of ``scenario_id`` for each of ``years``, bound into
    ``params``. ``cycles`` is ``_declared_cycles()``'s map; every year must
    have one (the read was refused before this otherwise)."""
    holders = []
    for i, year in enumerate(sorted({int(y) for y in years})):
        holders.append(f"({{{prefix}y{i}:Int32}}, {{{prefix}c{i}:String}})")
        params[f"param_{prefix}y{i}"] = str(year)
        params[f"param_{prefix}c{i}"] = cycles[(scenario_id, year)]
    return f" AND (fiscal_year, cycle) IN ({', '.join(holders)})"


def choose_declared_forecast(scenario_id, declared, fiscal_year):
    """(scenario_id, None) a forecast read uses, or (None, why).

    ``declared`` is the scenario_ids with a submitted Current Forecast for
    ``fiscal_year``. The forecast reads go through the current-round views,
    which hold nothing for an undeclared (scenario, year), so a read there
    came back 0: a missing declaration looked like a zero forecast. A named
    scenario must be declared; naming none, exactly one declared scenario is
    the answer, none or several is refused by name (konsol#348 S6 review m2,
    choose_budget_scenario's shape).
    """
    if scenario_id:
        if scenario_id in declared:
            return scenario_id, None
        return None, (
            f"Scenario '{scenario_id}' has no submitted Current Forecast for "
            f"FY{fiscal_year}, so it has no current round to read. Submit a "
            "Current Forecast naming the round.")
    if len(declared) == 1:
        return declared[0], None
    if not declared:
        return None, (
            f"No submitted Current Forecast declares a round for FY{fiscal_year}, "
            "so there is no forecast to read. Submit a Current Forecast for "
            "the forecast scenario, or name scenario_id.")
    return None, (
        f"Several forecast scenarios have a submitted Current Forecast for "
        f"FY{fiscal_year} ({', '.join(declared)}); name one with scenario_id.")


def _active_budget_scenarios_by_year():
    """{fiscal_year: [scenario_id, ...]} of the active budget scenarios.

    A budget scenario belongs to the years of its approved Budget Cycles. A
    draft Cycle has not reached the warehouse and a cancelled one has left it
    (budget_cycle.py), so only docstatus 1 counts (konsol#563 review m1). Two
    lookups, however many years a call reads.
    """
    import frappe

    active = _active_budget_scenarios()
    if not active:
        return {}
    by_year = defaultdict(set)
    for cycle in frappe.get_all(
        "Budget Cycle",
        filters={"scenario_id": ["in", active], "docstatus": 1},
        fields=["scenario_id", "fiscal_year"],
    ):
        by_year[int(cycle["fiscal_year"])].add(cycle["scenario_id"])
    return {year: sorted(ids) for year, ids in by_year.items()}


def choose_budget_scenario(active, fiscal_year, *, none_reason=None):
    """The budget scenario a variance read uses when none is named.

    ``active`` is the active budget scenarios already narrowed to
    ``fiscal_year``. Exactly one is the answer. None, or several, is an
    error that says so, never a guess (konsol#214). ``none_reason`` replaces
    the "no variance to show" clause for a read that is not a variance (the
    consolidated budget, konsol#561 review M1).
    """
    if len(active) == 1:
        return active[0], None
    if not active:
        return None, (
            f"No active budget scenario belongs to FY{fiscal_year}, "
            + (none_reason or "so there is no variance to show.")
        )
    return None, (
        f"Several active budget scenarios belong to FY{fiscal_year} "
        f"({', '.join(active)}); choose one."
    )


def named_budget_scenario_error(scenario_id, active):
    """Why a variance read cannot use the named ``scenario_id``, or None.

    ``active`` is the active budget scenarios. The warehouse variance models
    keep only those, so any other id (an actuals scenario, an inactive or a
    misspelled one) would filter to nothing and read 0.0 (konsol#214).
    """
    if scenario_id in active:
        return None
    return f"{scenario_id} is not an active budget scenario, so there is no variance for it."


#: Whom a budget read is for, as the coverage rule asks (konsol#568): one
#: entity, a consolidation group, or a wildcard over the reader's entities.
COVER_ENTITY, COVER_GROUP, COVER_ANY = "entity", "group", "any"
#: A variance cell: the (scenario, year) needs an approved Cycle, no more.
COVER_VARIANCE = "variance"


def budget_coverage_error(scenario_id, fiscal_year, entity, kind, approved, budgeted):
    """Why a budget read has no budget to read, or None (konsol#568).

    Decided by Deepak Pai, 27 Nov 2026: a budget read is refused only when the
    scenario has no approved Budget Cycle for the entity and year; where an
    approved Cycle exists and holds no row, the read is 0 (no budget means
    budget zero, 22 Sep 2026). Refusing every uncovered grain was rejected.

    A Cycle is per (scenario, fiscal year), not per entity, and a Budget Entry
    or Annual Input under it names its entity. So "an approved Cycle for the
    entity and year" is an approved Cycle of (scenario, year) holding an entry
    or an input for that entity. A group read (the consolidated budget) and a
    wildcard read ask the (scenario, year) only: the group holds no entries
    of its own.

    A variance read (COVER_VARIANCE) asks the (scenario, year) only, decided
    by Deepak Pai, 27 Nov 2026: variance keeps the 22 Sep rule "unbudgeted is
    unfavourable", so an entity with actuals and no entries under an approved
    Cycle reads variance = actual. Refusing those cells was rejected.

    ``kind`` is COVER_ENTITY, COVER_GROUP, COVER_ANY or COVER_VARIANCE. ``approved`` is
    {(scenario_id, fiscal_year): [approved cycle, ...]} and ``budgeted``
    {(scenario_id, fiscal_year): {entity, ...}}, from _approved_budget_coverage.
    """
    who = {COVER_ENTITY: f"entity '{entity}'",
           COVER_VARIANCE: f"entity '{entity}'",
           COVER_GROUP: f"group '{entity}'"}.get(kind, "any entity")
    cycles = approved.get((scenario_id, fiscal_year))
    if not cycles:
        return (f"Scenario '{scenario_id}' has no approved Budget Cycle for "
                f"FY{fiscal_year}, so there is no budget to read for {who}. "
                f"Approve a Budget Cycle for '{scenario_id}' FY{fiscal_year}.")
    held = set(budgeted.get((scenario_id, fiscal_year), ()))
    if kind == COVER_ENTITY and entity not in held:
        # MariaDB's IN matches any case, but ClickHouse compares codes exactly:
        # a code in another case would read a silent 0, so it is refused by name.
        same = sorted(e for e in held if e.casefold() == (entity or "").casefold())
        if same:
            return (f"Entity '{entity}' is not a code: entity codes are case-sensitive. "
                    f"Use '{same[0]}', which has a budget under Scenario '{scenario_id}' "
                    f"FY{fiscal_year}.")
        named = (f"approved Cycle {cycles[0]} holds" if len(cycles) == 1
                 else f"approved Cycles {', '.join(cycles)} hold")
        return (f"Scenario '{scenario_id}' has no approved Budget Cycle for entity "
                f"'{entity}' in FY{fiscal_year}: {named} no Budget Entry or Annual "
                f"Input for it, so there is no budget to read. Add its budget to a "
                f"Budget Cycle of '{scenario_id}' FY{fiscal_year} and approve the Cycle.")
    return None


def _approved_budget_coverage(needs):
    """(approved, budgeted) for budget_coverage_error over ``needs``, an
    iterable of (scenario_id, fiscal_year, entity or None). At most three
    lookups however many cells: the approved Cycles of the pairs, then the
    Budget Entries and Annual Inputs under them naming the entities."""
    import frappe

    needs = [(sid, int(year), entity) for sid, year, entity in needs]
    pairs = {(sid, year) for sid, year, _ in needs}
    if not pairs:
        return {}, {}
    approved = defaultdict(list)
    cycle_pair = {}
    for row in frappe.get_all(
        "Budget Cycle",
        filters={"docstatus": 1,
                 "scenario_id": ["in", sorted({sid for sid, _ in pairs})],
                 "fiscal_year": ["in", sorted({year for _, year in pairs})]},
        fields=["name", "scenario_id", "fiscal_year"],
        order_by="name asc", limit_page_length=0,
    ):
        pair = (row["scenario_id"], int(row["fiscal_year"]))
        if pair in pairs:
            approved[pair].append(row["name"])
            cycle_pair[row["name"]] = pair
    entities = sorted({entity for sid, year, entity in needs
                       if entity and (sid, year) in approved})
    budgeted = defaultdict(set)
    if entities:
        for doctype in ("Budget Entry", "Budget Annual Input"):
            for row in frappe.get_all(
                doctype,
                filters={"cycle": ["in", sorted(cycle_pair)],
                         "data_area_id": ["in", entities]},
                fields=["cycle", "data_area_id"], distinct=True, limit_page_length=0,
            ):
                budgeted[cycle_pair[row["cycle"]]].add(row["data_area_id"])
    return dict(approved), dict(budgeted)


def budget_coverage_errors(needs):
    """{index: why} for the budget reads in ``needs`` that have no budget to
    read, each (index, scenario_id, fiscal_year, entity, kind) (konsol#568).
    Both read paths call this once per batch, after resolving each row's
    scenario."""
    if not needs:
        return {}
    approved, budgeted = _approved_budget_coverage(
        [(sid, year, entity if kind == COVER_ENTITY else None)
         for _, sid, year, entity, kind in needs])
    out = {}
    for idx, sid, year, entity, kind in needs:
        err = budget_coverage_error(sid, int(year), entity, kind, approved, budgeted)
        if err:
            out[idx] = err
    return out


def batch_query_hierarchy(requests_list, *, allowed_entities):
    """Execute hierarchy-mode batch queries. Returns {values, errors}.

    ``allowed_entities`` is the reader's allowed_entity_codes() (None when
    unrestricted) and is required: a forgotten argument must not read every
    entity. Callers refuse named entities outside it before calling; here a
    wildcard read is limited to it (entity_permissions.entity_read_scope).
    """
    from konsol.clickhouse import get_connection as _get_ch_connection
    from konsol.entity_permissions import entity_read_scope

    ch_settings = _get_ch_connection()
    n = len(requests_list)
    values = [None] * n
    errors = [None] * n
    error_codes = [None] * n  # tb_coverage.NO_DATA where nothing is loaded

    groups = defaultdict(list)
    keyed = []  # (group key, idx, req), grouped once actuals coverage is known
    budgets_by_year = None  # looked up once per call, when first needed
    active_budgets = None  # likewise, for named variance scenarios
    declared_by_year = None  # the Current Forecasts, likewise (S6 review m2)
    coverage_needs = []  # budget reads for budget_coverage_errors (konsol#568)
    known_cache = []  # every Scenario id, looked up once when first needed

    def known_scenarios():
        if not known_cache:
            known_cache.append(_scenario_ids())
        return known_cache[0]

    forecast_cache = []  # the forecast Scenario ids, likewise

    def forecast_ids():
        if not forecast_cache:
            forecast_cache.append(_forecast_scenario_ids())
        return forecast_cache[0]
    for idx, req in enumerate(requests_list):
        sc = _normalize_scenario(req.get("scenario", "actuals"))
        cfg = HIERARCHY_SCENARIO_CONFIG.get(sc)
        if not cfg:
            errors[idx] = f"Unsupported hierarchy scenario '{sc}'"
            continue
        measure = req.get("measure")
        if not measure:
            # No default lives here: a fact's default measure is declared on
            # its Dataset (konsol#105 Decision 1), which this module does not
            # read. The API fills a blank before a request reaches us, so a
            # blank here is a caller that skipped it — refused, never guessed.
            errors[idx] = (
                f"A hierarchy read of scenario '{sc}' must name a measure; the "
                f"API fills it from the Dataset registry when a request does "
                f"not. Allowed: {', '.join(sorted(cfg['measures']))}"
            )
            continue
        if measure not in cfg["measures"]:
            errors[idx] = (
                f"Invalid measure '{measure}' for hierarchy scenario '{sc}'. "
                f"Allowed: {', '.join(sorted(cfg['measures']))}"
            )
            continue
        scenario_id = req.get("scenario_id", "") or ""
        one_budget = bool(cfg.get("excludes_forecast"))
        if cfg.get("needs_scenario_id") and not scenario_id:
            # No rule picks a scenario for this table (konsol#657): refused,
            # as the flat read of its Dataset is, never every scenario summed.
            errors[idx] = scenario_needed_error(sc)
            continue
        if (cfg.get("needs_budget_scenario") or one_budget) and not scenario_id:
            # No scenario named: the one active budget of the request's year.
            # The budget rollup too: it read every non-forecast scenario and
            # added two budgets of one year together (konsol#563 review M1).
            if budgets_by_year is None:
                budgets_by_year = _active_budget_scenarios_by_year()
            year = int(req["year"])
            scenario_id, err = choose_budget_scenario(
                budgets_by_year.get(year, []), fiscal_year=year,
                none_reason=NO_BUDGET_TO_READ if one_budget else None)
            if err:
                errors[idx] = err
                continue
        elif cfg.get("needs_budget_scenario") and _SAFE_SCENARIO_ID.match(scenario_id):
            # A named scenario must be one the warehouse keeps variance for.
            # (An unsafe id is refused by its format below.)
            if active_budgets is None:
                active_budgets = set(_active_budget_scenarios())
            err = named_budget_scenario_error(scenario_id, active_budgets)
            if err:
                errors[idx] = err
                continue
        elif scenario_id:
            # Not a variance table: the id must have a column to filter and
            # name a Scenario that exists (konsol#287 review).
            err = scenario_id_error(
                scenario_id, has_column=cfg.get("has_scenario_id"),
                known=known_scenarios, label=f"Hierarchy scenario '{sc}'")
            if not err and cfg.get("excludes_forecast"):
                err = forecast_on_budget_read_error(scenario_id, forecast_ids)
            if err:
                errors[idx] = err
                continue
        if cfg.get("needs_current_forecast") and (
                not scenario_id or _SAFE_SCENARIO_ID.match(scenario_id)):
            # (An unsafe id is refused by its format below.)
            if declared_by_year is None:
                declared_by_year = _declared_forecasts_by_year()
            year = int(req["year"])
            scenario_id, err = choose_declared_forecast(
                scenario_id, declared_by_year.get(year, []), year)
            if err:
                errors[idx] = err
                continue
        dims = frozenset(req.get("dimensions", {}).keys())
        wildcard = entity_is_wildcard(req.get("entity", ""))
        if ((cfg.get("excludes_forecast") or cfg.get("needs_budget_scenario"))
                and scenario_id and _SAFE_SCENARIO_ID.match(scenario_id)):
            # The budget read: an approved Cycle for the entity and year; the
            # variance read: for the scenario and year only (konsol#568).
            kind = COVER_ENTITY if cfg.get("excludes_forecast") else COVER_VARIANCE
            if wildcard:
                kind = COVER_ANY
            coverage_needs.append((idx, scenario_id, req["year"], req.get("entity", ""), kind))
        key = (
            sc,
            measure,
            req["hierarchy_name"],
            req["hierarchy_node"],
            req["periods"],
            dims,
            scenario_id,
            req.get("layer", ""),
            wildcard,
            "" if wildcard else req.get("entity", ""),
        )
        keyed.append((key, idx, req))
    for idx, err in budget_coverage_errors(coverage_needs).items():
        errors[idx] = err

    # An actuals cell with no trial balance in any of its periods is refused,
    # not read as 0 (konsol#401). A wildcard cell is refused only when no
    # entity in the reader's scope has one. One lookup for the call.
    # A wildcard the reader may read no entity of is refused below with the
    # denial, as before, and asks nothing of the warehouse.
    wildcard_scope, wildcard_denied = (
        entity_read_scope(None, allowed_entities, wildcard=True)
        if any(key[8] for key, _, _ in keyed) else (None, None))
    actual_rows = [(key, idx, req) for key, idx, req in keyed
                   if key[0] == tb_coverage.ACTUALS
                   and not (key[8] and wildcard_denied)]
    if actual_rows:
        # Named entities only: scan just those. Any wildcard row: the scan is
        # unfiltered and the wildcard check applies the reader's scope.
        named = (None if any(key[8] for key, _, _ in actual_rows)
                 else {req.get("entity", "") for _, _, req in actual_rows})
        loaded, failure = _loaded_tb_periods(
            {req["year"] for _, _, req in actual_rows}, ch_settings, named)
        for key, idx, req in actual_rows:
            if failure:
                errors[idx] = failure
                continue
            if key[8]:  # wildcard
                err = tb_coverage.no_tb_error_in_scope(
                    req["year"], req["periods"], loaded, wildcard_scope)
            else:
                err = tb_coverage.no_tb_error(
                    req.get("entity", ""), req["year"], req["periods"], loaded)
            if err:
                errors[idx] = err
                error_codes[idx] = tb_coverage.NO_DATA
    for key, idx, req in keyed:
        if errors[idx] is None:
            groups[key].append((idx, req))

    for key, group_items in groups.items():
        sc, measure, hname, node, periods, dim_names, scenario_id, layer, wildcard, _entity_key = key
        cfg = HIERARCHY_SCENARIO_CONFIG[sc]
        table = cfg["table"]

        if not _SAFE_IDENTIFIER.match(measure):
            for idx, _ in group_items:
                errors[idx] = "Invalid measure identifier"
            continue

        # The aggregation the measure declares, honoured here as on the flat
        # path (konsol#251). This path aggregates entirely in SQL over the
        # period set, so `last` is argMax by fiscal_period and needs no
        # per-cell combining below.
        # Imported here, not at load: measure_registry binds frappe, and this
        # module must keep importing on a host that has none (konsol#248).
        from konsol.measure_registry import aggregation_for

        try:
            period_aggregate = sql_aggregate(aggregation_for(measure), measure)
        except ValueError as exc:
            for idx, _ in group_items:
                errors[idx] = str(exc)
            continue

        dim_names_sorted = sorted(dim_names)
        dim_valid = True
        for dn in dim_names_sorted:
            if not _SAFE_IDENTIFIER.match(dn):
                for idx, _ in group_items:
                    errors[idx] = f"Invalid dimension identifier: {dn}"
                dim_valid = False
                break
        if not dim_valid:
            continue

        if wildcard:
            select_cols = ["fiscal_year", "main_account"]
        else:
            select_cols = ["data_area_id", "fiscal_year", "main_account"]
        select_cols.extend(dim_names_sorted)

        params = {"param_hname": hname, "param_node": node}
        in_tuples = []
        for i, (idx, req) in enumerate(group_items):
            ent = req.get("entity", "")
            if wildcard:
                parts = [f"{{y{i}:Int32}}", f"{{a{i}:String}}"]
                params[f"param_y{i}"] = str(req["year"])
                params[f"param_a{i}"] = req["account"]
            else:
                parts = [f"{{e{i}:String}}", f"{{y{i}:Int32}}", f"{{a{i}:String}}"]
                params[f"param_e{i}"] = ent
                params[f"param_y{i}"] = str(req["year"])
                params[f"param_a{i}"] = req["account"]
            dims = req.get("dimensions", {})
            for di, dn in enumerate(dim_names_sorted):
                parts.append(f"{{d{i}_{di}:String}}")
                params[f"param_d{i}_{di}"] = dims.get(dn, "")
            in_tuples.append(f"({', '.join(parts)})")

        period_placeholders = []
        for pi, p in enumerate(periods):
            pkey = f"fp{pi}"
            period_placeholders.append(f"{{{pkey}:Int32}}")
            params[f"param_{pkey}"] = str(p)

        entity_clause = ""
        scope, denied = (entity_read_scope(None, allowed_entities, wildcard=True)
                         if wildcard else (None, None))
        if denied:
            for idx, _ in group_items:
                errors[idx] = denied
            continue
        if scope is not None:
            ent_ph = []
            for ei, e in enumerate(scope):
                ek = f"ent{ei}"
                ent_ph.append(f"{{{ek}:String}}")
                params[f"param_{ek}"] = e
            entity_clause = f" AND data_area_id IN ({', '.join(ent_ph)})"

        scenario_id_clause = ""
        if cfg.get("has_scenario_id") and scenario_id:
            if not _SAFE_SCENARIO_ID.match(scenario_id):
                for idx, _ in group_items:
                    errors[idx] = "Invalid scenario_id format"
                continue
            params["param_sid"] = scenario_id
            column = cfg.get("scenario_column", "scenario_id")
            scenario_id_clause = f" AND {column} = {{sid:String}}"

        # Optional budget layer filter — mirrors the flat path in api.py. Omitted
        # → sum across all layers (the final budget); supplied → restrict to one
        # layer. Only budget/forecast configs are layered (has_layer). Not
        # selected/grouped, just narrowed (grynn-in/konsol#63).
        layer_clause = ""
        if cfg.get("has_layer") and layer:
            if not _SAFE_IDENTIFIER.match(layer):
                for idx, _ in group_items:
                    errors[idx] = "Invalid layer format"
                continue
            params["param_layer"] = layer
            layer_clause = " AND layer = {layer:String}"

        group_by = ", ".join(select_cols)
        in_cols = f"({group_by})"
        in_values = ", ".join(in_tuples)
        period_in = ", ".join(period_placeholders)

        # The currencies the cell spans, for a table whose read must not add
        # two together (one_currency): a wildcard read groups without the
        # entity, so two entities' currencies meet in one cell.
        one_currency = bool(cfg.get("one_currency"))
        currency_col = ", arraySort(groupUniqArrayIf(currency, currency != '')) as currencies" if one_currency else ""
        sql = (
            f"SELECT {group_by}, coalesce({period_aggregate}, 0) as val{currency_col} "
            f"FROM {table} "
            f"WHERE hierarchy_name = {{hname:String}} "
            f"AND hierarchy_member_code = {{node:String}} "
            f"AND {in_cols} IN ({in_values}) "
            f"AND fiscal_period IN ({period_in})"
            f"{entity_clause}"
            f"{scenario_id_clause}"
            f"{layer_clause} "
            f"GROUP BY {group_by}"
        )

        try:
            raw = _clickhouse_query(sql, params, ch_settings)
            result_lookup = {}
            spanned = {}  # key -> the currencies the cell spans (one_currency)
            for line in raw.split("\n"):
                if not line:
                    continue
                parts = line.split("\t")
                if one_currency:
                    spanned[tuple(parts[:-2])] = parse_currencies(parts[-1])
                    parts = parts[:-1]
                result_lookup[tuple(parts[:-1])] = float(parts[-1])

            for _, (idx, req) in enumerate(group_items):
                dims = req.get("dimensions", {})
                if wildcard:
                    lookup_key = [str(req["year"]), req["account"]]
                else:
                    lookup_key = [req.get("entity", ""), str(req["year"]), req["account"]]
                for dn in dim_names_sorted:
                    lookup_key.append(dims.get(dn, ""))
                currencies = spanned.get(tuple(lookup_key), [])
                if len(currencies) > 1:
                    # Two currencies met in this cell: refused by name, never
                    # one number (konsol#657 review MAJOR 3).
                    values[idx] = None
                    errors[idx] = currencies_error(
                        sc, node, currencies, "" if wildcard else req.get("entity", ""))
                    continue
                values[idx] = result_lookup.get(tuple(lookup_key), 0.0)

        except requests.exceptions.Timeout:
            for idx, _ in group_items:
                values[idx] = None
                errors[idx] = "ClickHouse query timeout"
        except requests.exceptions.ConnectionError:
            for idx, _ in group_items:
                values[idx] = None
                errors[idx] = "ClickHouse connection failed"
        except Exception as exc:
            from konsol.api import ClickHouseQueryError

            if isinstance(exc, ClickHouseQueryError):
                # already logged with ClickHouse's reply; the message is its
                # code and exception name only (row K7)
                message = str(exc)
            else:
                import frappe
                frappe.log_error("Hierarchy ClickHouse query failed", frappe.get_traceback())
                message = "ClickHouse query failed"
            for idx, _ in group_items:
                values[idx] = None
                errors[idx] = message

    result = {"values": values}
    if any(e is not None for e in errors):
        result["errors"] = errors
    if any(c is not None for c in error_codes):
        result["error_codes"] = error_codes
    return result


def _loaded_tb_periods(years, ch_settings, entities):
    """({(entity, year, period)} holding a trial balance, None), or
    (empty set, message) when the lookup failed (konsol#401). A failure is
    reported as the data query above reports one; the messages are repeated
    here rather than imported from api, because this module must load on a
    host without frappe (konsol#248).

    The hierarchy actuals table (gold_tb_at_hierarchy_node) is fixed in
    HIERARCHY_SCENARIO_CONFIG and built from gold_trial_balance, so the
    coverage table is fixed too."""
    sql, params = tb_coverage.coverage_query(years, tb_coverage.TB_TABLE, entities)
    try:
        return tb_coverage.parse_coverage(_clickhouse_query(sql, params, ch_settings)), None
    except requests.exceptions.Timeout:
        return set(), "ClickHouse query timeout"
    except requests.exceptions.ConnectionError:
        return set(), "ClickHouse connection failed"
    except Exception as exc:
        from konsol.api import ClickHouseQueryError

        if isinstance(exc, ClickHouseQueryError):
            return set(), str(exc)
        import frappe
        frappe.log_error("Hierarchy ClickHouse query failed", frappe.get_traceback())
        return set(), "ClickHouse query failed"