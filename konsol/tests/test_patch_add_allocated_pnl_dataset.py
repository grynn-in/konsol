"""konsol#269 stage C: an existing site gains the allocated P&L Measures and Dataset.

Defaults seed only a site that lacks the row (#230) and patches run before
after_migrate installs defaults, so ``add_allocated_pnl_dataset`` inserts the
three Measures and the ``allocated_pnl`` Dataset when absent, from the shipped
rows, and never overwrites what a site holds. Host-run under a stub frappe.
"""
import builtins
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH_PY = os.path.join(APP_DIR, "patches", "add_allocated_pnl_dataset.py")
PATCHES_TXT = os.path.join(APP_DIR, "patches.txt")
NEW = ["booked_amount", "allocated_amount", "after_amount"]
DATASET = "allocated_pnl"


def _shipped(filename):
    with open(os.path.join(APP_DIR, "defaults", filename), encoding="utf-8") as fh:
        return {r["name"]: r for r in json.load(fh)}


class _Doc:
    def __init__(self, site, data):
        self.site, self.data = site, dict(data)

    def insert(self, **kw):
        store = self.site.measures if self.data["doctype"] == "Measure" else self.site.datasets
        store[self.data["name"]] = dict(self.data)
        self.site.inserts.append((self.data["doctype"], self.data["name"]))


class _Site:
    def __init__(self, measures=None, datasets=None):
        self.measures = dict(measures or {})
        self.datasets = dict(datasets or {})
        self.inserts, self.saves, self.deleted = [], 0, []

    def run(self):
        site = self
        frappe = types.ModuleType("frappe")

        class DB:
            def exists(self, doctype, name):
                return name in (site.measures if doctype == "Measure" else site.datasets)

        class Cache:
            def delete_value(self, key):
                site.deleted.append(key)

        def get_doc(*a):
            assert isinstance(a[0], dict), a  # the patch loads nothing to save it
            return _Doc(site, a[0])

        frappe.db = DB()
        frappe.cache = lambda: Cache()
        frappe.get_doc = get_doc
        saved = sys.modules.get("frappe")
        sys.modules["frappe"] = frappe
        real_print = builtins.print
        builtins.print = lambda *a, **k: None
        try:
            spec = importlib.util.spec_from_file_location("add_apd_t", PATCH_PY)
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


def test_inserts_the_three_measures_then_the_dataset():
    site = _Site().run()
    assert site.inserts == [("Measure", n) for n in NEW] + [("Dataset", DATASET)]


def test_rows_come_from_the_shipped_defaults():
    site = _Site().run()
    measures, datasets = _shipped("measure.json"), _shipped("dataset.json")
    for n in NEW:
        assert site.measures[n] == measures[n], n
    assert site.datasets[DATASET] == datasets[DATASET]


def test_an_existing_dataset_is_left_as_the_site_has_it():
    own = {"doctype": "Dataset", "name": DATASET, "clickhouse_table": "epm_gold.zz_site_view",
           "fact_measures": [{"measure": "after_amount"}]}
    site = _Site(datasets={DATASET: own}).run()
    assert site.inserts == [("Measure", n) for n in NEW]
    assert site.datasets[DATASET] == own


def test_an_existing_measure_is_left_alone_in_any_status():
    site = _Site(measures={"after_amount": {"name": "after_amount", "status": "Inactive"}}).run()
    assert [n for d, n in site.inserts if d == "Measure"] == ["booked_amount", "allocated_amount"]
    assert site.measures["after_amount"]["status"] == "Inactive"


def test_second_run_changes_nothing():
    site = _Site().run()
    site.inserts.clear()
    site.run()
    assert site.inserts == []


def test_measure_cache_key_is_deleted():
    assert _Site().run().deleted == ["epm_measure_aggregations"]


def test_patch_is_registered_once():
    with open(PATCHES_TXT, encoding="utf-8") as fh:
        lines = [l.strip() for l in fh if l.strip()]
    assert lines.count("konsol.patches.add_allocated_pnl_dataset") == 1
