"""A Dataset Dimension marked `required` is enforced on reads (konsol#269 stage C).

The flag shipped with the Dataset Dimension child table and was serialised by
config_service, but no read path looked at it: a K.EPM read of the allocated
P&L that named no dimension would have added every department together. Now
a read that does not give every required dimension of its Dataset is refused,
on the flat path (``_resolve_and_validate``, which epm_value and the flat rows
of epm_batch go through) and on the hierarchy path
(``_hierarchy_dimension_error``), with a message naming the Dataset and the
missing dimensions. A blank value is not given: the add-in and
``_extract_batch_dimensions`` drop blanks before the check.

The flag lives on the child rows only (the ``dimensions`` JSON mirror holds
names), so ``_get_fact`` attaches them to the row it returns as
``required_dimensions``; a Dataset that declares no dimension costs no lookup.

Host-run: api.py on a stub frappe.
"""
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _ValidationError(Exception):
    pass


def _load_api(get_all=None):
    fake = types.ModuleType("frappe")
    fake.whitelist = lambda *a, **k: (lambda fn: fn)
    fake.throw = lambda msg, exc=_ValidationError, **kw: (_ for _ in ()).throw(exc(msg))
    fake.ValidationError = _ValidationError
    fake.PermissionError = type("PermissionError", (Exception,), {})
    fake.logger = lambda: types.SimpleNamespace(warning=lambda *a, **k: None)
    fake.local = types.SimpleNamespace()  # one request's memo (review m2)
    if get_all is not None:
        fake.get_all = get_all
    utils = types.ModuleType("frappe.utils")
    utils.now_datetime = lambda: None
    fake.utils = utils
    stubs = {"frappe": fake, "frappe.utils": utils,
             "konsol.clickhouse": types.SimpleNamespace(
                 connection_url=lambda s: "", get_connection=lambda: {})}
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(
            "_host_api_required_dims", os.path.join(APP_DIR, "api.py"))
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return api


def _fact(required=(), declared=("department", "region"), name="allocated_pnl"):
    return types.SimpleNamespace(
        fact_name=name, scenario_key=name, default_measure="after_amount",
        measures=json.dumps(["after_amount"]), dimensions=json.dumps(list(declared)),
        required_dimensions=list(required))


def _api_with(fact):
    api = _load_api()
    api._get_fact = lambda fact=None, scenario=None, _f=fact: _f
    api._get_fact_by_scenario = lambda scenario, _f=fact: _f
    api._published_measures = lambda: {"after_amount"}
    return api


# ── the flat path ────────────────────────────────────────────────────────────

def test_flat_read_without_a_required_dimension_is_refused_naming_both():
    api = _api_with(_fact(required=["department"]))
    fact, err = api._resolve_and_validate(None, "allocated_pnl", "", [])
    assert fact is None
    assert err and "'allocated_pnl'" in err and "department" in err, err
    assert "region" not in err  # declared, not required: not missing


def test_flat_read_giving_the_required_dimension_passes():
    api = _api_with(_fact(required=["department"]))
    fact, err = api._resolve_and_validate(None, "allocated_pnl", "", ["department"])
    assert err is None, err
    assert fact.fact_name == "allocated_pnl"


def test_flat_read_names_only_the_required_dimensions_it_lacks():
    api = _api_with(_fact(required=["department", "region"]))
    _, err = api._resolve_and_validate(None, "allocated_pnl", "", ["region"])
    assert err and "department" in err, err
    assert "region" not in err  # given, so not missing


def test_a_blank_value_counts_as_not_given():
    api = _api_with(_fact(required=["department"]))
    dims = api._extract_batch_dimensions({"dimensions": {"department": ""}})
    _, err = api._resolve_and_validate(None, "allocated_pnl", "", dims.keys())
    assert err and "department" in err, err


def test_a_dataset_requiring_nothing_reads_as_before():
    api = _api_with(_fact(required=[]))
    fact, err = api._resolve_and_validate(None, "allocated_pnl", "", [])
    assert err is None and fact is not None


def test_an_undeclared_dimension_is_still_the_first_refusal():
    # The existing message names the allowed set, which fixes both mistakes.
    api = _api_with(_fact(required=["department"]))
    _, err = api._resolve_and_validate(None, "allocated_pnl", "", ["dim_zz"])
    assert err and err.startswith("Invalid dimension 'dim_zz'"), err


def test_a_fact_row_without_the_attribute_requires_nothing():
    # Older stubs (and a frappe._dict column the query did not select) read
    # None here; the pin on _get_fact below is what keeps production honest.
    api = _load_api()
    assert api._required_dimensions(types.SimpleNamespace(fact_name="x")) == set()


# ── the hierarchy path ───────────────────────────────────────────────────────

def test_hierarchy_read_without_a_required_dimension_is_refused():
    api = _api_with(_fact(required=["department"]))
    err = api._hierarchy_dimension_error("allocated_pnl", set())
    assert err and "'allocated_pnl'" in err and "department" in err, err
    assert api._hierarchy_dimension_error("allocated_pnl", {"department"}) is None
    err = api._hierarchy_dimension_error("allocated_pnl", {"region"})
    assert err and "department" in err, err


def test_hierarchy_required_check_uses_the_per_batch_cache():
    calls = []
    fact = _fact(required=["department"])
    api = _load_api()

    def get_fact(fact=None, scenario=None, _f=fact):
        calls.append((fact, scenario))
        return _f

    api._get_fact = get_fact
    cache = {}
    assert api._hierarchy_dimension_error("allocated_pnl", set(), cache)
    assert api._hierarchy_dimension_error("allocated_pnl", {"department"}, cache) is None
    assert calls == [(None, "allocated_pnl")]


def test_hierarchy_read_with_no_dataset_and_no_dimensions_is_still_allowed():
    api = _load_api()
    api._get_fact = lambda fact=None, scenario=None: None
    assert api._hierarchy_dimension_error("budget", set()) is None


# ── _get_fact attaches the flag from the child rows ──────────────────────────

class _Row(dict):
    """frappe._dict: a dict whose missing attributes read None."""

    def __getattr__(self, key):
        return self.get(key)

    def __setattr__(self, key, value):
        self[key] = value


def _site(dimensions, child_rows):
    """A stub get_all for one Dataset and its Dataset Dimension rows; every
    call is recorded as (doctype, filters)."""
    calls = []

    def get_all(doctype, filters=None, fields=None, pluck=None, **kw):
        calls.append((doctype, dict(filters or {})))
        if doctype == "Dataset":
            return [_Row(fact_name="allocated_pnl", scenario_key="allocated_pnl",
                         clickhouse_table="epm_gold.gold_cost_allocation_pnl_fact",
                         has_scenario_id=1, has_layer=0, measures=json.dumps(["after_amount"]),
                         dimensions=json.dumps(dimensions), default_measure="after_amount",
                         reroute_table=None, reroute_column=None, reroute_measure=None)]
        if doctype == "Dataset Dimension":
            assert pluck == "dimension"
            return [r["dimension"] for r in child_rows if r["required"] == filters.get("required")]
        raise AssertionError(doctype)

    return get_all, calls


def test_get_fact_attaches_the_required_dimensions_from_the_child_rows():
    get_all, calls = _site(["department", "region"],
                           [{"dimension": "department", "required": 1},
                            {"dimension": "region", "required": 0}])
    api = _load_api(get_all)
    fact = api._get_fact(fact="allocated_pnl")
    assert fact.required_dimensions == ["department"]
    assert api._required_dimensions(fact) == {"department"}
    (_, dataset_filters), (child, child_filters) = calls
    assert child == "Dataset Dimension"
    assert child_filters["parent"] == "allocated_pnl"
    assert child_filters["parenttype"] == "Dataset"
    assert child_filters["required"] == 1


def test_get_fact_by_scenario_attaches_them_too():
    get_all, _ = _site(["department"], [{"dimension": "department", "required": 1}])
    api = _load_api(get_all)
    assert api._get_fact_by_scenario("allocated_pnl").required_dimensions == ["department"]
    assert api._get_fact(scenario="allocated_pnl").required_dimensions == ["department"]


def test_the_child_lookup_is_made_once_per_request_and_dataset():
    # PR #656 review m2: epm_batch resolves the Dataset per row, so the
    # required rows are memoised on frappe.local for the request.
    get_all, calls = _site(["department"], [{"dimension": "department", "required": 1}])
    api = _load_api(get_all)
    for _ in range(3):
        assert api._get_fact(fact="allocated_pnl").required_dimensions == ["department"]
    assert api._get_fact_by_scenario("allocated_pnl").required_dimensions == ["department"]
    assert [d for d, _ in calls].count("Dataset Dimension") == 1, calls
    assert [d for d, _ in calls].count("Dataset") == 4


def test_a_dataset_save_forgets_the_memo_so_the_next_read_requeries():
    # Re-review 2: a long-lived process that toggles `required` on a Dataset
    # and then reads must not see the list it memoised before the save.
    get_all, calls = _site(["department"], [{"dimension": "department", "required": 1}])
    api = _load_api(get_all)
    api._get_fact(fact="allocated_pnl")
    api._get_fact(fact="allocated_pnl")
    assert [d for d, _ in calls].count("Dataset Dimension") == 1
    api.clear_required_dimensions_memo()
    api._get_fact(fact="allocated_pnl")
    assert [d for d, _ in calls].count("Dataset Dimension") == 2
    api.clear_required_dimensions_memo()  # nothing memoised: no error
    # The Dataset controller clears it on every save (validate; the
    # controller is pinned to have no on_update, test_fact_registry).
    with open(os.path.join(APP_DIR, "epm", "doctype", "dataset", "dataset.py"), encoding="utf-8") as fh:
        src = fh.read()
    validate = src.split("    def validate(self):", 1)[1].split("\n    def ", 1)[0]
    assert "self._forget_read_memo()" in validate, validate
    forget = src.split("    def _forget_read_memo(self):", 1)[1].split("\n    def ", 1)[0]
    assert "from konsol.api import clear_required_dimensions_memo" in forget
    assert "clear_required_dimensions_memo()" in forget


def test_a_dataset_declaring_no_dimension_costs_no_child_lookup():
    get_all, calls = _site([], [])
    api = _load_api(get_all)
    fact = api._get_fact(fact="allocated_pnl")
    assert fact.required_dimensions == []
    assert [d for d, _ in calls] == ["Dataset"]


def test_both_read_endpoints_go_through_the_checks():
    with open(os.path.join(APP_DIR, "api.py"), encoding="utf-8") as fh:
        src = fh.read()
    value = src.split("def epm_value(")[1].split("\n@frappe.whitelist")[0]
    batch = src.split("def epm_batch(")[1].split("\n@frappe.whitelist")[0]
    for block in (value, batch):
        assert "_resolve_and_validate(" in block
        assert "_hierarchy_dimension_error(" in block
    resolve = src.split("def _resolve_and_validate(")[1].split("\ndef ")[0]
    hierarchy = src.split("def _hierarchy_dimension_error(")[1].split("\ndef ")[0]
    assert "_missing_required_dimensions_error(" in resolve
    assert "_missing_required_dimensions_error(" in hierarchy
