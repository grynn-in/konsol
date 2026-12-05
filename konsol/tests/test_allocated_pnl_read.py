"""konsol#269 stage C (PR #656 review B1, B2): what a K.EPM read of allocated_pnl asks.

B1: the flat read aggregates the COLUMN NAMED AFTER THE MEASURE
(``sql_aggregate(cube_type, measure)``), never the Measure's expression, so
each shipped P&L Measure must be a column of konsolidat's
``gold_cost_allocation_pnl_fact`` view, whose column list is pinned here.

B2: a read naming no scenarioId on a Dataset with has_scenario_id, whose
table no resolving rule covers (no active-budget, declared-forecast or
budget-column rule), would add every scenario's rows together (actual and
budget runs). It is refused, naming the Dataset. No shipped Dataset but
allocated_pnl meets that condition, so none changes behaviour.

Host-run: api.py on a stub frappe and a fake ClickHouse.
"""
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE = "epm_gold.gold_cost_allocation_pnl_fact"

#: The view's columns (the stage C contract as amended on 5 Dec 2026 for B1).
VIEW_COLUMNS = {
    "scenario_id", "data_area_id", "fiscal_year", "fiscal_period", "main_account",
    "currency", "allocation_dimension", "runs",
    "booked_amount", "allocated_amount", "after_amount",
}
PNL_MEASURES = ("booked_amount", "allocated_amount", "after_amount")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


read_path_stub = _load("_read_path_stub_apnl",
                       os.path.join(APP_DIR, "tests", "read_path_stub.py"))


def _shipped(filename):
    with open(os.path.join(APP_DIR, "defaults", filename), encoding="utf-8") as fh:
        return json.load(fh)


def _fact_from_row(row):
    return types.SimpleNamespace(
        fact_name=row["fact_name"], scenario_key=row["scenario_key"],
        clickhouse_table=row["clickhouse_table"], has_scenario_id=row.get("has_scenario_id") or 0,
        has_layer=row.get("has_layer") or 0, default_measure=row.get("default_measure"),
        reroute_table=row.get("reroute_table") or None, reroute_column=row.get("reroute_column") or None,
        reroute_measure=row.get("reroute_measure") or None, required_dimensions=[])


class _Throw(Exception):
    pass


def _api(fact):
    queries = []

    def get_all(doctype, filters=None, pluck=None, fields=None, **kw):
        if doctype == "Scenario":
            return ["ZZ_ACT", "ZZ_BUD"]
        if doctype == "Consolidation Group":
            return []
        raise AssertionError(doctype)

    fake = types.ModuleType("frappe")
    fake.get_all = get_all
    read_path_stub.install(fake)
    fake.local = types.SimpleNamespace()
    fake.whitelist = lambda *a, **k: (lambda fn: fn)
    fake.log_error = lambda *a, **k: None
    fake.get_traceback = lambda: ""
    fake.throw = lambda msg, exc=_Throw, **kw: (_ for _ in ()).throw(exc(msg))
    fake.ValidationError = _Throw
    utils = types.ModuleType("frappe.utils")
    utils.now_datetime = lambda: None
    fake.utils = utils
    stubs = {"frappe": fake, "frappe.utils": utils,
             "konsol.clickhouse": types.SimpleNamespace(
                 connection_url=lambda s: "", get_connection=lambda: {})}
    saved = {k: sys.modules.get(k) for k in stubs}
    before = set(sys.modules)
    sys.modules.update(stubs)

    def restore():
        for key in set(sys.modules) - before:
            if key.split(".")[0] in ("frappe", "konsol"):
                del sys.modules[key]
        for k, mod in saved.items():
            if mod is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = mod

    try:
        api = _load("_host_api_apnl", os.path.join(APP_DIR, "api.py"))
    except Exception:
        restore()
        raise
    api._get_fact = lambda fact=None, scenario=None, _f=fact: _f
    api._get_fact_by_scenario = lambda scenario, _f=fact: _f
    api._get_ch_connection = lambda: {}

    def fake_query(sql, params, ch_settings):
        queries.append(sql)
        return f"{params['param_e0']}\t2026\t3\tZZ6000\tSales\t875\n"

    api._clickhouse_query = fake_query
    return api, queries, restore


def _read(measure="after_amount", scenario_id="ZZ_ACT", dims=None):
    fact = _fact_from_row(next(r for r in _shipped("dataset.json") if r["name"] == "allocated_pnl"))
    api, queries, restore = _api(fact)
    try:
        req = {"entity": "ZZ01", "year": 2026, "account": "ZZ6000", "periods": (3,),
               "dimensions": {"department": "Sales"} if dims is None else dims,
               "fact": "allocated_pnl", "scenario": "allocated_pnl",
               "measure": measure, "scenario_id": scenario_id}
        return api._batch_query_clickhouse([req]), queries
    finally:
        restore()


# ── B1: the measure IS the column ────────────────────────────────────────────

def test_shipped_pnl_measures_sum_a_view_column_named_after_the_measure():
    rows = {r["name"]: r for r in _shipped("measure.json")}
    for name in PNL_MEASURES:
        assert rows[name]["expression"] == f"sum({name})", rows[name]["expression"]
        assert name in VIEW_COLUMNS, name


def test_a_named_scenario_read_sums_the_measure_column_of_the_view():
    result, queries = _read()
    assert not result.get("errors"), result
    assert result["values"] == [875.0]
    (sql,) = queries
    assert f"FROM {TABLE} " in sql
    assert "sum(after_amount)" in sql
    assert "AND scenario_id = {sid:String}" in sql
    select = sql.split("SELECT ", 1)[1].split(", coalesce", 1)[0]
    assert select == "data_area_id, fiscal_year, fiscal_period, main_account, department", select
    for measure in PNL_MEASURES:
        _, queries = _read(measure=measure)
        (sql,) = queries
        assert f"sum({measure})" in sql, sql


# ── B2: a blank scenarioId is refused, not summed over scenarios ─────────────

def test_blank_scenario_id_on_allocated_pnl_is_refused_before_any_query():
    result, queries = _read(scenario_id="")
    assert queries == []
    assert result["values"] == [None]
    (err,) = result["errors"]
    assert "'allocated_pnl'" in err and "scenarioId" in err, err


def test_only_the_two_allocated_pnl_datasets_among_the_shipped_ones_need_a_named_scenario():
    # konsol#269 final stage: the group view keeps one row set per scenario too
    rows = _shipped("dataset.json")
    api, _, restore = _api(_fact_from_row(rows[0]))
    try:
        needing = sorted(r["fact_name"] for r in rows
                         if api._scenario_needed_error(_fact_from_row(r), r["default_measure"]))
    finally:
        restore()
    assert needing == ["allocated_group_pnl", "allocated_pnl"], needing


def test_a_site_dataset_over_the_view_under_another_name_is_refused_too():
    row = dict(next(r for r in _shipped("dataset.json") if r["name"] == "allocated_pnl"),
               fact_name="zz_pnl", scenario_key="zz_pnl")
    api, _, restore = _api(_fact_from_row(row))
    try:
        err = api._scenario_needed_error(_fact_from_row(row), "after_amount")
        off = _fact_from_row(dict(row, has_scenario_id=0))
        assert api._scenario_needed_error(off, "after_amount") is None
    finally:
        restore()
    assert err and "'zz_pnl'" in err, err
