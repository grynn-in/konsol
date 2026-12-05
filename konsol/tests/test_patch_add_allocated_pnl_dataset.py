"""konsol#269 stage C: an existing site gains the allocated P&L Measures and Dataset.

Defaults seed only a site that lacks the row (#230) and patches run before
after_migrate installs defaults, so ``add_allocated_pnl_dataset`` inserts the
three Measures and the ``allocated_pnl`` Dataset when absent, from the shipped
rows, and never overwrites what a site holds. Host-run under a stub frappe.

PR #656 review: the patch also prints every Dataset Dimension row already
marked required (M1: `required` used to mean "grain column" and now refuses
reads), and skips the Dataset, saying so, when the site already has one with
scenario_key ``allocated_pnl`` under another name (m1).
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
    def __init__(self, measures=None, datasets=None, required_rows=()):
        self.measures = dict(measures or {})
        self.datasets = dict(datasets or {})
        #: existing Dataset Dimension rows with required=1, as (parent, dimension)
        self.required_rows = list(required_rows)
        self.inserts, self.saves, self.deleted, self.printed = [], 0, [], []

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

        def get_all(doctype, filters=None, fields=None, pluck=None, **kw):
            filters = dict(filters or {})
            if doctype == "Dataset Dimension":
                assert filters == {"parenttype": "Dataset", "required": 1}, filters
                return [{"parent": p, "dimension": d} for p, d in site.required_rows]
            if doctype == "Dataset":
                assert pluck == "name" and set(filters) == {"scenario_key"}, filters
                return sorted(n for n, d in site.datasets.items()
                              if d.get("scenario_key") == filters["scenario_key"])
            raise AssertionError(doctype)

        frappe.db = DB()
        frappe.cache = lambda: Cache()
        frappe.get_doc = get_doc
        frappe.get_all = get_all
        saved = sys.modules.get("frappe")
        sys.modules["frappe"] = frappe
        real_print = builtins.print
        builtins.print = lambda *a, **k: site.printed.append(" ".join(str(x) for x in a))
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


def test_a_site_dataset_with_the_scenario_key_under_another_name_is_kept_and_named():
    # review m1: two Datasets with one scenario_key would make the read
    # ambiguous, so the shipped one is not added beside the site's.
    own = {"doctype": "Dataset", "name": "zz_pnl", "scenario_key": DATASET,
           "clickhouse_table": "epm_gold.zz_site_view"}
    site = _Site(datasets={"zz_pnl": own}).run()
    assert site.inserts == [("Measure", n) for n in NEW]
    assert DATASET not in site.datasets
    assert any("zz_pnl" in p and DATASET in p for p in site.printed), site.printed


def test_existing_required_dimension_rows_are_named_for_the_site():
    # review M1: `required` used to be documentation; now it refuses reads.
    site = _Site(required_rows=[("zz_sales", "dim_region"), ("zz_sales", "dim_product")]).run()
    lines = [p for p in site.printed if "zz_sales" in p]
    assert len(lines) == 2, site.printed
    assert any("dim_region" in p for p in lines) and any("dim_product" in p for p in lines)
    assert all("refuse" in p for p in lines), lines


def test_no_required_rows_prints_nothing_about_them():
    site = _Site().run()
    assert not [p for p in site.printed if "refuse" in p], site.printed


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
