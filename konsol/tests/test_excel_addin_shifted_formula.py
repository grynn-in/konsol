"""A pre-konsol#287 formula whose old cost centre was blank reads and writes
nothing it did not name (konsol#400).

``=K.EPM(e, y, p, a, m, s, "", "D1", "S1")`` has 9 arguments, which fits the
11-parameter signature, so the add-in's arity check never sees it. Its blank
old cost centre leaves ``dimensions`` empty, the old department "D1" lands in
``scenarioId`` and the old scenario "S1" in ``hierarchy``. The add-in cannot
tell. The server must: a value that names no scenario, no hierarchy and no
node is refused by name on every path the add-in calls (epm_batch for K.*,
budget_cell_save for EPMSAVE), never read as another slice and never written.

Host-run: api.py on a stub frappe; the hierarchy and scenario checks are the
real ones.
"""
import importlib.util
import os
import sys
import types

_spec = importlib.util.spec_from_file_location(
    "_read_path_stub_shifted",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "read_path_stub.py"))
read_path_stub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(read_path_stub)

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Invalid(Exception):
    pass


def _throw(msg, exc=_Invalid, **kw):
    raise exc(msg)


class _Row(dict):
    __getattr__ = dict.get


def _frappe(trees=(), members=(), scenarios=()):
    """frappe with Reporting Hierarchies ``trees`` (name -> status), their
    members as (tree, code) and the Scenario ids ``scenarios``."""
    utils = types.ModuleType("frappe.utils")
    utils.now_datetime = lambda: None
    utils.today = lambda: "2026-03-31"
    fake = types.ModuleType("frappe")
    fake.whitelist = lambda *a, **k: (lambda fn: fn)
    fake.throw = _throw
    fake.ValidationError = _Invalid
    fake.PermissionError = type("PermissionError", (Exception,), {})
    fake.utils = utils

    def get_value(doctype, filters, fields, as_dict=False):
        name = filters["hierarchy_name"]
        if fields == "hierarchy_name":
            return name if trees.get(name) == "Published" else None
        if name not in trees:
            return None
        return _Row(name=name, dimension="business_unit", status=trees[name])

    def get_all(doctype, filters=None, fields=None, pluck=None, **kw):
        if doctype == "Scenario":
            return list(scenarios)
        if doctype == "Reporting Hierarchy Member":
            rows = [_Row(member_code=c, member_label=c, is_group=0,
                         effective_from="2017-01-01", effective_to=None)
                    for t, c in members
                    if c == filters["member_code"]
                    and t == filters.get("reporting_hierarchy", t)]
            return [r.get("member_code") for r in rows] if pluck else rows
        if doctype == "Reporting Hierarchy":
            return [n for n, s in trees.items() if s == "Published"]
        raise AssertionError(doctype)

    fake.get_all = get_all
    fake.db = types.SimpleNamespace(get_value=get_value)
    return read_path_stub.install(fake)


def _load(fake):
    status = types.ModuleType("konsol.period_status")
    status.period_dates = lambda y, p: ("2026-03-01", "2026-03-31")
    grain = types.ModuleType("konsol.epm.budget_grain")
    grain.budget_dimension_names = lambda: ["business_unit"]
    stubs = {
        "frappe": fake, "frappe.utils": fake.utils,
        "konsol.period_status": status, "konsol.epm.budget_grain": grain,
        "konsol.clickhouse": types.SimpleNamespace(
            connection_url=lambda s: "", get_connection=lambda: {}),
    }
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    spec = importlib.util.spec_from_file_location(
        "_host_api_k400", os.path.join(APP_DIR, "api.py"))
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    return api, saved


def _restore(saved):
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v


def _refusal(fake, fn):
    api, saved = _load(fake)
    try:
        fn(api)
    except _Invalid as exc:
        return str(exc)
    finally:
        _restore(saved)
    raise AssertionError("the shifted formula was accepted")


def _read(row, fake):
    """epm_batch's row error for ``row``, or None."""
    api, saved = _load(fake)
    try:
        api._get_json_body = lambda: [row]
        api._allowed_entities = lambda: None
        out = api.epm_batch()
    finally:
        _restore(saved)
    return (out.get("errors") or [None])[0]


# K.EPM(e, y, p, a, m, s, "", "D1", "S1"): scenarioId="D1", hierarchy="S1",
# no node.
SHIFTED_READ = {"entity": "ZZE", "year": 2026, "period": 3, "account": "4000",
                "scenario": "actuals", "scenario_id": "D1", "hierarchy": "S1"}


def test_epm_read_with_the_old_scenario_in_the_hierarchy_slot_is_refused():
    err = _read(SHIFTED_READ, _frappe(scenarios=["S1"]))
    assert err and "'S1'" in err and "node" in err, err


def test_epm_read_naming_an_unknown_hierarchy_is_refused_by_name():
    # Old (.., cc, dept, hierarchy, node) -> hierarchy="D1", node="N1".
    row = dict(SHIFTED_READ, scenario_id="", hierarchy="D1", node="N1")
    err = _read(row, _frappe(trees={"MGMT": "Published"}, members=[("MGMT", "N1")]))
    assert err and "'D1'" in err and "not found" in err, err


def test_epm_read_naming_an_unknown_node_is_refused_by_name():
    row = dict(SHIFTED_READ, scenario_id="", hierarchy="MGMT", node="NOPE")
    err = _read(row, _frappe(trees={"MGMT": "Published"}, members=[("MGMT", "N1")]))
    assert err and "'NOPE'" in err and "MGMT" in err, err


def test_epm_read_naming_an_unknown_scenario_id_is_refused_by_name():
    from konsol.hierarchy_query import scenario_id_error

    err = scenario_id_error("D1", has_column=True, known=lambda: {"S1"},
                            label="Dataset 'actuals'")
    assert err and "'D1'" in err and "does not exist" in err, err


# EPMSAVE writes, so a shifted argument must never reach the save.
SHIFTED_SAVE = {"scenario_id": "BUD", "data_area_id": "ZZE", "fiscal_year": 2026,
                "fiscal_period": 3, "main_account": "6100", "amount": 10,
                "layer": "Base", "currency": "USD", "amount_basis": "Period"}


def _save(data, fake):
    def run(api):
        api._budget_entry_dims = lambda: []
        api._judge_budget_cell = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("the cell reached the intake with a shifted argument"))
        api._save_budget_cell(data)
    return _refusal(fake, run)


def test_epmsave_with_a_hierarchy_and_no_node_is_refused_before_any_write():
    err = _save(dict(SHIFTED_SAVE, hierarchy="D1"), _frappe())
    assert "'D1'" in err and "node" in err, err


def test_epmsave_naming_an_unknown_hierarchy_is_refused_by_name():
    err = _save(dict(SHIFTED_SAVE, hierarchy="D1", node="N1"),
                _frappe(trees={"MGMT": "Published"}, members=[("MGMT", "N1")]))
    assert "'D1'" in err and "not found" in err, err


def test_epmsave_naming_an_unknown_node_is_refused_by_name():
    err = _save(dict(SHIFTED_SAVE, hierarchy="MGMT", node="NOPE"),
                _frappe(trees={"MGMT": "Published"}, members=[("MGMT", "N1")]))
    assert "'NOPE'" in err and "MGMT" in err, err


def test_epmsave_naming_an_unknown_scenario_is_refused_by_name():
    # The intake's own rule, the one budget_cell_save reaches (konsol#400).
    from konsol.budget_bulk_model import scenario_problems

    assert scenario_problems("D1", None) == [
        "Scenario D1 is not declared: create it as a Scenario first"]
