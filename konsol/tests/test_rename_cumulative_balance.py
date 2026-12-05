"""konsolidat#302 (option A, Deepak Pai, 27 Nov 2026): the Measure
``ytd_net_amount`` is life-to-date, so it is renamed ``cumulative_balance``.

Covers the shipped defaults, the patch for existing sites (idempotent, and a
no-op on a fresh install), and the refusal of the old name with a message that
names the new one. Host-run under stub frappe.
"""
import builtins
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH_PY = os.path.join(APP_DIR, "patches", "rename_ytd_net_amount_to_cumulative_balance.py")
PATCHES_TXT = os.path.join(APP_DIR, "patches.txt")
OLD, NEW = "ytd_net_amount", "cumulative_balance"
OLD_LABEL, NEW_LABEL = "YTD Net Amount", "Cumulative Balance (life-to-date)"


def _json(name):
    with open(os.path.join(APP_DIR, "defaults", name), encoding="utf-8") as fh:
        return json.load(fh)


# --- shipped defaults -------------------------------------------------------

def test_shipped_measure_is_cumulative_balance_with_the_new_label():
    rows = {r["name"]: r for r in _json("measure.json")}
    assert OLD not in rows
    assert rows[NEW]["measure_name"] == NEW
    assert rows[NEW]["label"] == NEW_LABEL
    assert rows[NEW]["cube_type"] == "last"
    assert rows[NEW]["expression"] == "argMax(cumulative_balance, fiscal_period)"


def test_shipped_datasets_name_no_old_measure():
    text = json.dumps(_json("dataset.json"))
    assert OLD not in text
    gl = next(d for d in _json("dataset.json") if d.get("name") == "gl_journal_entries")
    assert gl["reroute_measure"] == NEW
    assert {r["measure"] for r in gl["fact_measures"]} >= {NEW}


def test_the_patch_is_registered():
    with open(PATCHES_TXT, encoding="utf-8") as fh:
        assert "konsol.patches.rename_ytd_net_amount_to_cumulative_balance" in fh.read()


# --- the patch ---------------------------------------------------------------

class _Row(types.SimpleNamespace):
    pass


class _Site:
    def __init__(self, measures, datasets):
        self.measures = {k: dict(v) for k, v in measures.items()}
        self.datasets = {k: json.loads(json.dumps(v)) for k, v in datasets.items()}
        self.saves, self.deleted_cache = 0, []

    def run(self):
        site = self
        frappe = types.ModuleType("frappe")

        class DB:
            def table_exists(self, t):
                return True

            def exists(self, doctype, name):
                return name in (site.measures if doctype == "Measure" else site.datasets)

            def get_value(self, doctype, name, fields, as_dict=False):
                assert doctype == "Measure"
                return types.SimpleNamespace(**site.measures[name])

            def commit(self):
                pass

        class MeasureDoc:
            def __init__(self, data):
                self.data = data

            def insert(self, **kw):
                site.measures[self.data["name"]] = dict(self.data)

        class DatasetDoc:
            def __init__(self, name):
                self.name = name
                d = site.datasets[name]
                self.fact_measures = [_Row(**r) for r in d["fact_measures"]]
                self.default_measure = d.get("default_measure")
                self.reroute_measure = d.get("reroute_measure")

            def save(self, **kw):
                site.saves += 1
                d = site.datasets[self.name]
                d["fact_measures"] = [vars(r) for r in self.fact_measures]
                d["default_measure"] = self.default_measure
                d["reroute_measure"] = self.reroute_measure

        def get_doc(*a):
            if isinstance(a[0], dict):
                assert a[0]["doctype"] == "Measure"
                return MeasureDoc(a[0])
            assert a[0] == "Dataset", a
            return DatasetDoc(a[1])

        def get_all(doctype, **kw):
            assert doctype == "Dataset"
            return [types.SimpleNamespace(name=n) for n in site.datasets]

        def delete_doc(doctype, name, **kw):
            assert doctype == "Measure"
            del site.measures[name]

        class Cache:
            def delete_value(self, key):
                site.deleted_cache.append(key)

        frappe.db = DB()
        frappe.get_doc = get_doc
        frappe.get_all = get_all
        frappe.delete_doc = delete_doc
        frappe.cache = lambda: Cache()
        saved = sys.modules.get("frappe")
        sys.modules["frappe"] = frappe
        real_print = builtins.print
        builtins.print = lambda *a, **k: None
        try:
            spec = importlib.util.spec_from_file_location("rename_cb_t", PATCH_PY)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            m.execute()
        finally:
            builtins.print = real_print
            if saved is None:
                sys.modules.pop("frappe", None)
            else:
                sys.modules["frappe"] = saved
        return self


def _old_site(label=OLD_LABEL, expression="argMax(cumulative_balance, fiscal_period)"):
    measures = {
        OLD: {"doctype": "Measure", "name": OLD, "measure_name": OLD, "expression": expression,
              "label": label, "cube_type": "last", "status": "Published"},
        "period_net_amount": {"name": "period_net_amount", "measure_name": "period_net_amount",
                              "expression": "x", "label": "Net Amount", "cube_type": "sum",
                              "status": "Published"},
    }
    datasets = {
        "gl_journal_entries": {
            "fact_measures": [{"measure": "period_net_amount", "required": 1},
                              {"measure": OLD, "required": 0}],
            "default_measure": OLD, "reroute_measure": OLD},
        "budget_input": {"fact_measures": [{"measure": "period_net_amount", "required": 0}],
                         "default_measure": "period_net_amount", "reroute_measure": None},
    }
    return _Site(measures, datasets)


def test_patch_renames_measure_and_dataset_rows():
    site = _old_site().run()
    assert OLD not in site.measures
    assert site.measures[NEW]["label"] == NEW_LABEL
    assert site.measures[NEW]["cube_type"] == "last"
    gl = site.datasets["gl_journal_entries"]
    assert [r["measure"] for r in gl["fact_measures"]] == ["period_net_amount", NEW]
    assert gl["fact_measures"][0]["required"] == 1
    assert gl["default_measure"] == NEW and gl["reroute_measure"] == NEW
    assert site.saves == 1  # budget_input does not name it
    assert site.deleted_cache


def test_a_label_the_site_customised_is_kept():
    site = _old_site(label="Closing balance").run()
    assert site.measures[NEW]["label"] == "Closing balance"


def test_second_run_changes_nothing():
    site = _old_site().run()
    snap = json.dumps([site.measures, site.datasets], sort_keys=True)
    site.saves = 0
    site.run()
    assert json.dumps([site.measures, site.datasets], sort_keys=True) == snap
    assert site.saves == 0


def test_fresh_install_without_the_old_row_is_a_no_op():
    site = _Site({}, {"gl_journal_entries": {"fact_measures": [{"measure": NEW}],
                                             "default_measure": None, "reroute_measure": NEW}})
    site.run()
    assert site.measures == {} and site.saves == 0


# --- the read path -----------------------------------------------------------

def _resolve(measure):
    spec = importlib.util.spec_from_file_location(
        "_gen_t302", os.path.join(APP_DIR, "tests", "test_api_generalisation.py"))
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    ds = gen._dataset("zz_gl", "", ["period_net_amount", NEW])
    return gen._resolve(ds, measure)


def test_old_name_is_refused_and_names_the_new_measure():
    fact_doc, err, _ = _resolve(OLD)
    assert fact_doc is None
    assert f"'{OLD}'" in err and f"'{NEW}'" in err and "renamed" in err, err


def test_new_name_is_accepted():
    fact_doc, err, filled = _resolve(NEW)
    assert err is None, err
    assert filled == NEW
