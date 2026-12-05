"""A consolidated read past the group's last consolidated period is refused (konsol#632).

``gold_consolidated_fact`` is dense up to the group's last consolidated
period and then stops. A read of a later period found no row and returned 0,
which for ``period_end_amount`` reads as "no balance". Actuals already refuse
the same way (konsol#401, test_no_tb_period_read.py); the consolidated Dataset
now does too.

The rule:

- A cell on the ``consolidated`` Dataset is refused, with the code ``no_data``,
  when the fact holds no row for the group in ANY of the periods it asks for.
- A range (Q4, FY) with at least one consolidated period still reads: a partly
  consolidated year reads the last balance loaded.
- The coverage lookup is the one actuals use, aimed at the Dataset's table;
  the fact stores the group in ``data_area_id``, so it fits unchanged.
- The actuals check is unchanged, with its own wording.
- The hierarchy read has no consolidated scenario: it refuses the word, so
  the two read paths cannot disagree about a period past the data.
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


read_path_stub = _load("_read_path_stub_632",
                       os.path.join(APP_DIR, "tests", "read_path_stub.py"))
period_read_model = _load("_period_read_model_632",
                          os.path.join(APP_DIR, "period_read_model.py"))
tb_coverage = _load("_tb_coverage_632", os.path.join(APP_DIR, "tb_coverage.py"))

CONS = "epm_gold.gold_consolidated_fact"
REFUSED_P5 = "No consolidated data for ZZG 2026 P5"


class _Throw(Exception):
    pass


def _read(token, loaded, measure="period_end_amount"):
    """One FY2026 consolidated cell for group ZZG at ``token`` ("P5", "FY").
    ``loaded`` is the set of periods the fake fact holds for ZZG.
    Returns (result, coverage_sql_list, data_sql_list)."""
    coverage, data = [], []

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
        api = _load("_host_api_632", os.path.join(APP_DIR, "api.py"))
        fact = types.SimpleNamespace(
            fact_name="consolidated", scenario_key="consolidated",
            clickhouse_table=CONS, has_scenario_id=0, has_layer=0,
            reroute_table=None, reroute_column=None, reroute_measure=None,
            default_measure="consolidated_amount")
        api._get_fact = lambda fact=None, scenario=None, _f=fact: _f
        api._get_fact_by_scenario = lambda scenario, _f=fact: _f
        api._get_ch_connection = lambda: {}

        def fake_query(sql, params, ch_settings):
            if read_path_stub.is_tb_coverage(sql):
                coverage.append((sql, dict(params)))
                years = {v for k, v in params.items() if k.startswith("param_cy")}
                return "".join(f"ZZG\t2026\t{p}\n" for p in sorted(loaded)
                               if "2026" in years)
            data.append(sql)
            return "".join(f"ZZG\t2026\t{p}\tZZ1000\t{100.0 * p}\n"
                           for p in sorted(loaded))

        api._clickhouse_query = fake_query
        periods = period_read_model.resolve_period(
            token, read_path_stub.calendar_rows())
        req = {"entity": "ZZG", "year": 2026, "account": "ZZ1000",
               "periods": periods, "dimensions": {}, "fact": "consolidated",
               "measure": measure}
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
    return result, coverage, data


def test_period_after_the_last_consolidated_period_is_refused():
    result, _, data = _read("5", {1, 2, 3})
    assert result["errors"] == [REFUSED_P5], result
    assert result["error_codes"] == [tb_coverage.NO_DATA]
    assert result["values"] == [None]
    assert data == []  # refused before the data query


def test_every_measure_is_refused_not_only_the_balance():
    for measure in ("consolidated_amount", "period_end_amount", "ytd_amount"):
        result, _, _ = _read("5", {1, 2, 3}, measure)
        assert result["errors"] == [REFUSED_P5], (measure, result)


def test_a_consolidated_period_still_reads():
    result, _, _ = _read("3", {1, 2, 3})
    assert not result.get("errors"), result
    assert result["values"] == [300.0]
    assert "error_codes" not in result


def test_partly_consolidated_year_reads_its_last_loaded_balance():
    result, _, _ = _read("FY", {1, 2, 3})
    assert not result.get("errors"), result
    assert result["values"] == [300.0]


def test_a_year_with_no_consolidated_period_is_refused_as_a_range():
    result, _, _ = _read("FY", set())
    assert result["errors"] == ["No consolidated data for ZZG 2026 P1-P12"], result
    assert result["error_codes"] == [tb_coverage.NO_DATA]


def test_coverage_asks_the_consolidated_table_for_the_group():
    _, coverage, _ = _read("3", {1, 2, 3})
    (sql, params), = coverage
    assert f"FROM {CONS}" in sql
    assert params["param_ce0"] == "ZZG"


def test_the_rule_is_pure():
    assert tb_coverage.no_consolidated_error("ZZG", 2026, (5,), {("ZZG", 2026, 3)}) == REFUSED_P5
    assert tb_coverage.no_consolidated_error("ZZG", 2026, (3, 4, 5), {("ZZG", 2026, 3)}) is None
    # another group's rows do not count
    assert tb_coverage.no_consolidated_error("ZZG", 2026, (3,), {("ZZH", 2026, 3)}) == (
        "No consolidated data for ZZG 2026 P3")
    # the actuals wording is unchanged
    assert tb_coverage.no_tb_error("ZZ01", 2024, (5,), set()) == (
        "No trial balance for ZZ01 2024 P5")


def test_hierarchy_read_has_no_consolidated_scenario():
    # Parity: the node read cannot answer a consolidated period, so it cannot
    # answer one past the data either.
    spec = importlib.util.spec_from_file_location(
        "_host_hq_632", os.path.join(APP_DIR, "hierarchy_query.py"))
    hq = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hq)
    assert "consolidated" not in hq.HIERARCHY_SCENARIO_CONFIG
