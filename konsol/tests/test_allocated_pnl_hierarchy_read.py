"""konsol#657 option A: a hierarchy-node read of the allocated P&L.

Decided 5 Dec 2026 under the standing rule (product, configurable, not
opinionated), not Deepak Pai's own pick: the ``allocated_pnl`` Dataset gets a
rollup table of its own, konsolidat's ``gold_cost_allocation_pnl_at_hierarchy_node``,
and a fifth entry in HIERARCHY_SCENARIO_CONFIG reads it, the way the budget
read reads ``gold_budget_at_hierarchy_node``. Three rules ride with it:

- the hierarchy's axis must be an in_budget dimension, as for budget, forecast
  and variance: the allocation dimensions are the budget dimensions;
- a read naming no scenario_id is refused, as the flat read is
  (api._scenario_needed_error): the fact keeps one set of rows per scenario
  (the actual and the budget runs) and no rule picks one, so a blank would add
  them together;
- a dimension the Dataset marks required is satisfied by the node when it is
  the hierarchy's own axis (the node IS the department), and naming that axis
  as a filter beside the node is refused rather than read as 0 (the rollup
  blanks the axis column at every node).

Host-run: hierarchy_query and api on a stub frappe and a fake ClickHouse.
"""
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLE = "epm_gold.gold_cost_allocation_pnl_at_hierarchy_node"
MEASURES = {"booked_amount", "allocated_amount", "after_amount"}

_spec = importlib.util.spec_from_file_location(
    "_read_path_stub_apnl_h", os.path.join(APP_DIR, "tests", "read_path_stub.py"))
read_path_stub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(read_path_stub)


class _Throw(Exception):
    pass


class _D(dict):
    __getattr__ = dict.get


def _load(path, name, stubs):
    saved = {k: sys.modules.get(k) for k in stubs}
    before = set(sys.modules)
    sys.modules.update(stubs)
    spec = importlib.util.spec_from_file_location(name, os.path.join(APP_DIR, path))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        _restore(saved, before)
        raise
    return mod, (saved, before)


def _restore(saved, before):
    for key in set(sys.modules) - before:
        if key.split(".")[0] in ("frappe", "konsol"):
            del sys.modules[key]
    for k, mod in saved.items():
        if mod is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = mod


# ── the config entry ─────────────────────────────────────────────────────────

def test_allocated_pnl_reads_its_own_rollup_table():
    from konsol.hierarchy_query import HIERARCHY_SCENARIO_CONFIG as cfg

    entry = cfg["allocated_pnl"]
    assert entry["table"] == TABLE
    assert entry["measures"] == MEASURES
    assert entry["has_scenario_id"] is True
    assert not entry.get("has_layer")
    # no rule picks a scenario for this table: the read must name one
    assert entry["needs_scenario_id"] is True
    # the allocation dimensions are the budget dimensions
    assert entry["in_budget_axis"] is True
    # a wildcard read spanning two currencies is refused, never summed
    # (review MAJOR 3; budget/forecast/variance keep the gap: konsol#751)
    assert entry["one_currency"] is True
    assert not any(cfg[k].get("one_currency") for k in ("actuals", "budget", "forecast", "variance"))


def test_the_budget_axis_rule_is_declared_on_the_config_not_a_name_list():
    from konsol.hierarchy_query import HIERARCHY_SCENARIO_CONFIG as cfg

    assert {k for k, v in cfg.items() if v.get("in_budget_axis")} == {
        "budget", "forecast", "variance", "allocated_pnl"}
    assert not cfg["actuals"].get("in_budget_axis")
    src = open(os.path.join(APP_DIR, "hierarchy_query.py"), encoding="utf-8").read()
    assert 'in ("budget", "forecast", "variance")' not in src


def test_the_dataset_and_the_config_agree_on_the_measures():
    with open(os.path.join(APP_DIR, "defaults", "dataset.json"), encoding="utf-8") as fh:
        row = next(r for r in json.load(fh) if r["name"] == "allocated_pnl")
    from konsol.hierarchy_query import HIERARCHY_SCENARIO_CONFIG as cfg

    assert {m["measure"] for m in row["fact_measures"]} == cfg["allocated_pnl"]["measures"]
    assert row["has_scenario_id"] == 1 and cfg["allocated_pnl"]["has_scenario_id"] is True


def test_the_rollup_is_a_build_model_in_the_allocation_domain():
    with open(os.path.join(APP_DIR, "fixtures", "build_model.json"), encoding="utf-8") as fh:
        rows = {r["model_name"]: r for r in json.load(fh)}
    row = rows["gold_cost_allocation_pnl_at_hierarchy_node"]
    assert row["build_domain"] == "allocation"
    assert row["name"] == "gold_cost_allocation_pnl_at_hierarchy_node"


# ── validate_hierarchy_read: the axis must be an in_budget dimension ─────────

def _validate(axis, budget_dims, scenario="allocated_pnl"):
    """validate_hierarchy_read over a published tree ZZ_H on ``axis`` holding
    leaf ZZ_SALES, with ``budget_dims`` the in_budget dimension names."""
    def get_value(doctype, filters, fields, as_dict=False):
        if fields == "hierarchy_name":
            return "ZZ_H"
        return _D(name="ZZ_H", dimension=axis, status="Published")

    def get_all(doctype, filters=None, fields=None, **_kw):
        return [_D(member_code="ZZ_SALES", member_label="Sales", is_group=0,
                   effective_from="2020-01-01", effective_to=None)]

    utils = types.ModuleType("frappe.utils")
    utils.today = lambda: "2026-03-31"
    fake = types.SimpleNamespace(get_all=get_all, utils=utils,
                                 db=types.SimpleNamespace(get_value=get_value))
    grain = types.ModuleType("konsol.epm.budget_grain")
    grain.budget_dimension_names = lambda: list(budget_dims)
    hq, state = _load("hierarchy_query.py", "_host_hq_657_v",
                      {"frappe": fake, "konsol.epm.budget_grain": grain})
    try:
        return hq.validate_hierarchy_read("ZZ_H", "ZZ_SALES", scenario)
    finally:
        _restore(*state)


def test_a_hierarchy_read_of_allocated_pnl_on_a_budget_dimension_is_accepted():
    info, err = _validate("department", ["department"])
    assert err is None, err
    assert info["hierarchy_name"] == "ZZ_H"
    assert info["member_code"] == "ZZ_SALES" and info["dimension"] == "department"


def test_a_hierarchy_read_of_allocated_pnl_on_a_non_budget_axis_is_refused():
    info, err = _validate("business_unit", ["department"])
    assert info is None
    assert err == (
        "Hierarchy axis 'business_unit' is not supported for scenario "
        "'allocated_pnl' (requires in_budget dimensions: department). "
        "Use actuals for this hierarchy, or rebuild the hierarchy on a budget dimension.")


def test_budget_keeps_the_same_axis_rule():
    _, err = _validate("business_unit", ["department"], scenario="budget")
    assert err and "Hierarchy axis 'business_unit'" in err and "'budget'" in err
    _, err = _validate("department", ["department"], scenario="budget")
    assert err is None, err


# ── batch_query_hierarchy: the scenario is named, never summed ───────────────

#: The worked example at the leaf (konsol#269 stage C; cost-allocation.md):
#: Sales' after_amount on account 6000 is 875, its share of IT and HR.
_ROWS = [
    {"scenario_id": "ZZ_ACT", "after_amount": 875.0},
    {"scenario_id": "ZZ_BUD", "after_amount": 900.0},
]


def _hierarchy(rows, scenarios=("ZZ_ACT", "ZZ_BUD"), currencies=("ZZC",)):
    """batch_query_hierarchy over ``rows`` (dicts overriding a default
    allocated_pnl request at node ZZ_SALES). Returns (result, [sql], [params]).

    ``currencies`` is what the fake warehouse holds under the node; it answers
    the currencies column (ClickHouse's TabSeparated array, ``['ZZC','ZZD']``)
    only when the SQL asks for it."""
    queries, params_seen = [], []

    def get_all(doctype, filters=None, pluck=None, fields=None, **kw):
        if doctype == "Scenario":
            return sorted(scenarios)
        raise AssertionError(doctype)

    fake = types.ModuleType("frappe")
    fake.get_all = get_all
    read_path_stub.install(fake)
    fake.log_error = lambda *a, **k: None
    fake.get_traceback = lambda: ""
    stubs = {
        "frappe": fake,
        "konsol.clickhouse": types.SimpleNamespace(get_connection=lambda: {}),
        "konsol.entity_permissions": types.SimpleNamespace(
            entity_read_scope=lambda entity, allowed, wildcard=False: (None, None)),
    }
    hq, state = _load("hierarchy_query.py", "_host_hq_657_q", stubs)
    try:
        def fake_query(sql, params, ch_settings):
            queries.append(sql)
            params_seen.append(params)
            kept = [r for r in _ROWS
                    if "scenario_id = {sid:String}" not in sql
                    or r["scenario_id"] == params["param_sid"]]
            if not kept:
                return ""
            key = "2026\tZZ6000" if "data_area_id" not in sql.split(" FROM ")[0] else "ZZ01\t2026\tZZ6000"
            line = f"{key}\t{sum(r['after_amount'] for r in kept)}"
            if "as currencies" in sql:
                line += "\t[" + ",".join(f"'{c}'" for c in currencies) + "]"
            return line + "\n"

        hq._clickhouse_query = fake_query
        reqs = []
        for row in rows:
            req = {"entity": "ZZ01", "year": 2026, "periods": (3,), "account": "ZZ6000",
                   "scenario": "allocated_pnl", "hierarchy_name": "ZZ_H",
                   "hierarchy_node": "ZZ_SALES", "measure": "after_amount",
                   "scenario_id": "ZZ_ACT"}
            req.update(row)
            reqs.append(req)
        return hq.batch_query_hierarchy(reqs, allowed_entities=None), queries, params_seen
    finally:
        _restore(*state)


def test_a_named_scenario_reads_the_rollup_for_that_scenario_only():
    result, queries, params = _hierarchy([{}])
    assert not result.get("errors"), result
    assert result["values"] == [875.0]
    (sql,) = queries
    assert f"FROM {TABLE} " in sql
    assert "sum(after_amount)" in sql
    assert "AND scenario_id = {sid:String}" in sql
    assert params[0]["param_sid"] == "ZZ_ACT"
    assert "hierarchy_member_code = {node:String}" in sql
    # no layer on this table, so no layer clause even when a layer is given
    result, queries, _ = _hierarchy([{"layer": "base"}])
    assert not result.get("errors"), result
    assert "layer" not in queries[0]


def test_a_blank_scenario_is_refused_before_any_query_never_summed():
    """Before the rule: one query with no scenario filter, 875 + 900 = 1775."""
    for blank in ("", None):
        result, queries, _ = _hierarchy([{"scenario_id": blank}])
        assert queries == [], queries
        assert result["values"] == [None]
        (err,) = result["errors"]
        assert err == (
            "Hierarchy scenario 'allocated_pnl' keeps one set of rows per scenario "
            "and this read names none, so the scenarios would be added together. "
            "Give scenarioId (the scenario the rows were built on).")


def test_a_blank_scenario_fails_only_its_own_row():
    result, queries, _ = _hierarchy([{"scenario_id": ""}, {}])
    assert result["values"] == [None, 875.0]
    assert result["errors"][0] and result["errors"][1] is None
    assert len(queries) == 1


def test_each_measure_is_the_column_summed():
    for measure in sorted(MEASURES):
        result, queries, _ = _hierarchy([{"measure": measure}])
        assert not result.get("errors"), (measure, result)
        assert f"sum({measure})" in queries[0], queries[0]


def test_a_wildcard_read_spanning_two_currencies_is_refused_naming_them():
    """Review MAJOR 3: a wildcard entity read groups without data_area_id, so
    two entities in two currencies would be added together. Before the rule
    the fake read 875 as one number."""
    result, queries, _ = _hierarchy([{"entity": "*"}], currencies=("ZZC", "ZZD"))
    assert len(queries) == 1
    assert "arraySort(groupUniqArrayIf(currency, currency != '')) as currencies" in queries[0], queries[0]
    assert result["values"] == [None]
    assert result["errors"] == [
        "Hierarchy scenario 'allocated_pnl' at node 'ZZ_SALES' holds ZZC, ZZD for the "
        "entities read: amounts in two currencies never sum. Name one entity."]


def test_a_wildcard_read_in_one_currency_reads_the_number():
    result, queries, _ = _hierarchy([{"entity": "*"}], currencies=("ZZC",))
    assert not result.get("errors"), result
    assert result["values"] == [875.0]
    # a named entity keeps its guard too (one currency per entity by rule)
    result, _, _ = _hierarchy([{}], currencies=("ZZC", "ZZD"))
    assert result["errors"] == [
        "Hierarchy scenario 'allocated_pnl' at node 'ZZ_SALES' holds ZZC, ZZD for entity "
        "'ZZ01': amounts in two currencies never sum. Check the entity's trial balance currencies."]


def test_an_unknown_scenario_id_is_refused_as_on_every_table():
    result, queries, _ = _hierarchy([{"scenario_id": "ZZ_NOPE"}])
    assert queries == []
    assert result["errors"] == [
        "Scenario 'ZZ_NOPE' does not exist, so there is nothing to read for it."]


# ── api: a required dimension that is the axis is met by the node ────────────

def _api(datasets):
    """api with _get_fact answering ``datasets``: scenario -> (dimensions,
    required dimensions)."""
    fake = types.ModuleType("frappe")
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
    api, state = _load("api.py", "_host_api_657", stubs)

    def get_fact(fact=None, scenario=None):
        found = datasets.get(scenario)
        if found is None:
            return None
        dims, required = found
        return types.SimpleNamespace(fact_name=f"zz_{scenario}", dimensions=json.dumps(dims),
                                     required_dimensions=list(required))

    api._get_fact = get_fact
    return api, state


def test_a_required_dimension_that_is_the_hierarchy_axis_is_met_by_the_node():
    api, state = _api({"allocated_pnl": (["department"], ["department"])})
    try:
        # the flat rule, unchanged: no axis, the required dimension is missing
        err = api._hierarchy_dimension_error("allocated_pnl", set())
        assert err and "requires dimension(s) department" in err, err
        # the node is a department: the requirement is met
        assert api._hierarchy_dimension_error("allocated_pnl", set(), axis="department") is None
        # another required dimension is still required
        api._get_fact = lambda fact=None, scenario=None: types.SimpleNamespace(
            fact_name="zz_two", dimensions=json.dumps(["department", "cost_center"]),
            required_dimensions=["department", "cost_center"])
        err = api._hierarchy_dimension_error("allocated_pnl", set(), axis="department")
        # exactly the other dimension is missing: the axis is not in the list
        assert err == (
            "Dataset 'zz_two' requires dimension(s) cost_center, which this read does "
            "not give. Name them in 'dimensions' with one value each, e.g. "
            '{"dimensions": {"cost_center": "<member>"}}; a blank value is not given.'), err
        assert api._hierarchy_dimension_error(
            "allocated_pnl", {"cost_center"}, axis="department") is None
    finally:
        _restore(*state)


def test_naming_the_axis_beside_the_node_is_refused_not_read_as_zero():
    api, state = _api({"allocated_pnl": (["department"], ["department"]),
                       "budget": (["department"], [])})
    try:
        for scenario in ("allocated_pnl", "budget"):
            err = api._hierarchy_dimension_error(scenario, {"department"}, axis="department")
            assert err == (
                "Dimension 'department' is the hierarchy's own axis: the node already "
                "names it. Drop department from 'dimensions', or drop the node for a "
                "flat read."), (scenario, err)
    finally:
        _restore(*state)


def test_both_hierarchy_call_sites_pass_the_axis():
    src = open(os.path.join(APP_DIR, "api.py"), encoding="utf-8").read()
    calls = [c[:200] for c in src.split("_hierarchy_dimension_error(")[1:]
             if not c.startswith("scenario, dim_names")]
    assert len(calls) == 2, len(calls)
    for call in calls:
        assert 'axis=info.get("dimension")' in call, call


def test_a_slice_with_no_trial_balance_currency_is_not_a_second_currency():
    """Re-review M1: gold_cost_allocation_pnl gives currency '' to an
    entity-period slice with no trial-balance rows. '' next to the entity's
    currency is one currency, not two: the read gives the number."""
    result, queries, _ = _hierarchy([{}], currencies=("", "ZZC"))
    assert not result.get("errors"), result
    assert result["values"] == [875.0]
    result, _, _ = _hierarchy([{"entity": "*"}], currencies=("", "ZZC"))
    assert result["values"] == [875.0], result
