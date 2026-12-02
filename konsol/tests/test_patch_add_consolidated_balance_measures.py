"""konsol#607 KB3: an existing site gains the two consolidated balance Measures.

Defaults seed only a site that lacks the row (#230) and patches run before
after_migrate installs defaults, so ``add_consolidated_balance_measures``
inserts the missing Measures and lists them on the ``consolidated`` Dataset.
Host-run under a stub frappe.
"""
import builtins
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH_PY = os.path.join(APP_DIR, "patches", "add_consolidated_balance_measures.py")
PATCHES_TXT = os.path.join(APP_DIR, "patches.txt")
TABLE = "epm_gold.gold_consolidated_fact"
NEW = ["period_end_amount", "ytd_amount"]


class _Doc:
    def __init__(self, site, data):
        self.site, self.data = site, dict(data)
        self.fact_measures = [types.SimpleNamespace(**r) for r in data.get("fact_measures", [])]

    def __getattr__(self, k):
        try:
            return self.__dict__["data"][k]
        except KeyError:
            raise AttributeError(k)

    def append(self, field, row):
        assert field == "fact_measures"
        self.fact_measures.append(types.SimpleNamespace(**row))

    def insert(self, **kw):
        self.site.measures[self.data["name"]] = dict(self.data)
        self.site.inserts.append(self.data["name"])

    def save(self, **kw):
        self.site.saves += 1
        self.site.dataset["fact_measures"] = [{"measure": r.measure} for r in self.fact_measures]


class _Site:
    def __init__(self, measures=None, dataset="shipped"):
        self.measures = dict(measures or {})
        if dataset == "shipped":
            dataset = {"clickhouse_table": TABLE, "default_measure": "consolidated_amount",
                       "fact_measures": [{"measure": "consolidated_amount"}]}
        self.dataset = dataset
        self.inserts, self.saves, self.printed, self.deleted = [], 0, [], []

    def run(self):
        site = self
        frappe = types.ModuleType("frappe")

        class DB:
            def exists(self, doctype, name):
                if doctype == "Measure":
                    return name in site.measures
                return site.dataset is not None and name == "consolidated"

            def get_value(self, doctype, name, field):
                assert doctype == "Dataset" and name == "consolidated"
                return site.dataset.get(field) if site.dataset is not None else None

        class Cache:
            def delete_value(self, key):
                site.deleted.append(key)

        def get_doc(*a):
            if isinstance(a[0], dict):
                return _Doc(site, a[0])
            assert a == ("Dataset", "consolidated"), a
            return _Doc(site, site.dataset)

        frappe.db = DB()
        frappe.cache = lambda: Cache()
        frappe.get_doc = get_doc
        saved = sys.modules.get("frappe")
        sys.modules["frappe"] = frappe
        real_print = builtins.print
        builtins.print = lambda *a, **k: site.printed.append(" ".join(str(x) for x in a))
        try:
            spec = importlib.util.spec_from_file_location("add_cbm_t", PATCH_PY)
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


def _measures(site):
    return [r["measure"] for r in site.dataset["fact_measures"]]


def test_inserts_measures_and_appends_rows_saved_once():
    site = _Site().run()
    assert site.inserts == NEW
    assert _measures(site) == ["consolidated_amount"] + NEW
    assert site.saves == 1
    assert site.dataset["default_measure"] == "consolidated_amount"


def test_measures_come_from_the_shipped_defaults():
    with open(os.path.join(APP_DIR, "defaults", "measure.json"), encoding="utf-8") as fh:
        shipped = {r["name"]: r for r in json.load(fh)}
    site = _Site().run()
    for n in NEW:
        assert site.measures[n] == shipped[n]


def test_repointed_dataset_is_untouched_and_named():
    ds = {"clickhouse_table": "epm_gold.zz_site_fact", "default_measure": "consolidated_amount",
          "fact_measures": [{"measure": "consolidated_amount"}]}
    site = _Site(dataset=ds).run()
    assert site.inserts == NEW
    assert site.saves == 0
    assert _measures(site) == ["consolidated_amount"]
    assert any("epm_gold.zz_site_fact" in p and "consolidated" in p for p in site.printed), site.printed


def test_absent_dataset_is_skipped():
    site = _Site(dataset=None).run()
    assert site.inserts == NEW
    assert site.saves == 0


def test_second_run_changes_nothing():
    site = _Site().run()
    site.inserts.clear()
    site.saves = 0
    site.run()
    assert site.inserts == [] and site.saves == 0
    assert _measures(site) == ["consolidated_amount"] + NEW


def test_existing_unpublished_measure_is_left_alone():
    site = _Site(measures={"ytd_amount": {"name": "ytd_amount", "status": "Unpublished"}}).run()
    assert site.inserts == ["period_end_amount"]
    assert site.measures["ytd_amount"]["status"] == "Unpublished"
    assert "ytd_amount" in _measures(site)


def test_measure_cache_key_is_deleted():
    assert _Site().run().deleted == ["epm_measure_aggregations"]


def test_patch_is_registered():
    # Registered exactly once. Its position is free: it depends on no earlier
    # patch, and pinning it last would fail the moment any later patch lands.
    with open(PATCHES_TXT, encoding="utf-8") as fh:
        lines = [l.strip() for l in fh if l.strip()]
    assert lines.count("konsol.patches.add_consolidated_balance_measures") == 1
