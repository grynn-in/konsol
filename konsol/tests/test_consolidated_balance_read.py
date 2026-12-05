"""konsol#607 KB2: a balance measure on `consolidated` reads the last period.

``period_end_amount`` is a balance, so an FY read takes the LAST Regular
period's value (cube_type ``last``), never the sum of twelve balances. The SQL
asks the fact table for ``argMax(period_end_amount, fiscal_period)``. A blank
measure still reads ``consolidated_amount``, summed. api.py runs on a stub
frappe and a fake ClickHouse that returns one row per period.
"""
import importlib.util
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


read_path_stub = _load("_read_path_stub_kb2",
                       os.path.join(APP_DIR, "tests", "read_path_stub.py"))
period_read_model = _load("_period_read_model_kb2",
                          os.path.join(APP_DIR, "period_read_model.py"))

CONS = "epm_gold.gold_consolidated_fact"


class _Throw(Exception):
    pass


def _read(measure, per_period):
    # ``measure`` None is a blank cell: resolved through the Dataset's shipped
    # default, as epm_value does before the batch read.
    """One FY2026 consolidated cell for group ZZG. ``per_period`` maps a
    fiscal period to the value the fake warehouse holds for the measure.
    Returns (result, [sql, ...])."""
    queries = []

    def get_all(doctype, filters=None, pluck=None, fields=None, **kw):
        assert doctype == "Consolidation Group", doctype
        return ["ZZG"] if pluck else [{"consolidation_group": "ZZG"}]

    fake = types.ModuleType("frappe")
    fake.get_all = get_all
    read_path_stub.install(fake)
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
    try:
        api = _load("_host_api_kb2", os.path.join(APP_DIR, "api.py"))
        fact = types.SimpleNamespace(
            fact_name="consolidated", scenario_key="consolidated",
            clickhouse_table=CONS, has_scenario_id=0, has_layer=0,
            reroute_table=None, reroute_column=None, reroute_measure=None)
        api._get_fact = lambda fact=None, scenario=None, _f=fact: _f
        api._get_fact_by_scenario = lambda scenario, _f=fact: _f
        api._get_ch_connection = lambda: {}

        def fake_query(sql, params, ch_settings):
            if read_path_stub.is_tb_coverage(sql):
                # every period the fake warehouse holds is consolidated (#632)
                return "".join(f"ZZG\t2026\t{p}\n"
                               for p in sorted(per_period))
            queries.append(sql)
            return "".join(f"{params['param_e0']}\t2026\t{p}\tZZ1000\t{v}\n"
                           for p, v in sorted(per_period.items()))

        api._clickhouse_query = fake_query
        periods = period_read_model.resolve_period(
            "FY", read_path_stub.calendar_rows())
        req = {"entity": "ZZG", "year": 2026, "account": "ZZ1000",
               "periods": periods, "dimensions": {}, "fact": "consolidated"}
        default = _shipped_default()
        req["measure"] = api._measure_for(
            types.SimpleNamespace(default_measure=default), measure)
        result = api._batch_query_clickhouse([req])
    finally:
        for key in set(sys.modules) - before:
            if key.split(".")[0] in ("frappe", "konsol"):
                del sys.modules[key]
        for k, mod in saved.items():
            if mod is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = mod
    return result, queries


def _shipped_default():
    import json
    with open(os.path.join(APP_DIR, "defaults", "dataset.json"), encoding="utf-8") as fh:
        rows = json.load(fh)
    return next(r["default_measure"] for r in rows
                if r.get("doctype") == "Dataset" and r.get("name") == "consolidated")


BALANCES = {p: 100.0 * p for p in range(1, 13)}


def test_fy_period_end_amount_reads_the_last_regular_period():
    result, _ = _read("period_end_amount", BALANCES)
    assert not result.get("errors"), result
    assert result["values"] == [1200.0]  # P12, not the sum 7800


def test_fy_ytd_amount_reads_the_last_regular_period():
    result, _ = _read("ytd_amount", BALANCES)
    assert result["values"] == [1200.0]


def test_period_end_amount_sql_takes_argmax_of_the_period():
    _, queries = _read("period_end_amount", BALANCES)
    (sql,) = queries
    assert "argMax(period_end_amount, fiscal_period)" in sql
    assert f"FROM {CONS}" in sql


def test_blank_measure_still_reads_consolidated_amount_summed():
    result, queries = _read(None, BALANCES)
    assert not result.get("errors"), result
    (sql,) = queries
    assert "sum(consolidated_amount)" in sql
    assert result["values"] == [7800.0]
