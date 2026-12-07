"""konsol#269 option E, final stage: the allocated P&L at group level ships as a
Dataset for K.EPM, a Build Model row and a patch.

konsolidat's ``gold_cost_allocation_group_pnl`` holds each entity's allocated
P&L translated into the group's currency at the rate and share the
consolidated trial balance applies (konsolidat#426). On this side:

- the ``allocated_group_pnl`` Dataset reads it with the three existing P&L
  Measures (``booked_amount``, ``allocated_amount``, ``after_amount``: the
  table names its group-currency columns after them, so a read sums the column
  named after the Measure), has_scenario_id on, no layer, no shipped dimension;
- the read path binds the entity slot to ``consolidation_group`` for that
  table (``api._ENTITY_SLOT_COLUMN``, the ``forecast_accuracy_group``
  precedent), so a K.EPM read gives the group code and anything else is refused
  by name;
- the model is a Build Model in the allocation domain, and
  ``test_build_governance`` pins the konsolidat block line;
- the patch ``add_allocated_group_pnl_dataset`` inserts the Dataset (and the
  Measures, when a site lacks them) from the shipped rows, never overwrites a
  site's own, and skips when a site Dataset already carries the scenario key.

Option A was chosen under the standing rule (konsol#269, comment 7445742050),
not by Deepak Pai. Host-run: files, a stub frappe, no site.
"""
import builtins
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEASURES = os.path.join(APP_DIR, "defaults", "measure.json")
DATASETS = os.path.join(APP_DIR, "defaults", "dataset.json")
BUILD_MODELS = os.path.join(APP_DIR, "fixtures", "build_model.json")
API_PY = os.path.join(APP_DIR, "api.py")
PATCH_PY = os.path.join(APP_DIR, "patches", "add_allocated_group_pnl_dataset.py")
PATCHES_TXT = os.path.join(APP_DIR, "patches.txt")
HANDBOOK = os.path.join(APP_DIR, "handbook_pages")

DATASET = "allocated_group_pnl"
TABLE = "epm_gold.gold_cost_allocation_group_pnl"
MODEL = "gold_cost_allocation_group_pnl"
PNL_MEASURES = ("booked_amount", "allocated_amount", "after_amount")


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _dataset(name):
    rows = [r for r in _load(DATASETS) if r.get("doctype") == "Dataset" and r.get("name") == name]
    assert len(rows) == 1, f"{len(rows)} Dataset rows named {name!r}"
    return rows[0]


# ── the Dataset ──────────────────────────────────────────────────────────────

def test_the_group_dataset_reads_the_group_table_with_the_pnl_measures():
    ds = _dataset(DATASET)
    entity = _dataset("allocated_pnl")
    assert ds["fact_name"] == DATASET and ds["scenario_key"] == DATASET
    assert ds["label"] == "Allocated P&L (Group Currency)"
    assert ds["source_type"] == entity["source_type"]
    assert ds["clickhouse_table"] == TABLE and ds["dbt_model"] == MODEL
    assert ds["has_scenario_id"] == 1 and ds["has_layer"] == 0
    assert ds["status"] == "Published" and ds["generates_source"] == 0
    assert ds["default_measure"] == "after_amount"
    assert [r["measure"] for r in ds["fact_measures"]] == list(PNL_MEASURES)
    # the same Measures as the entity Dataset: the table's columns carry their names
    assert [r["measure"] for r in entity["fact_measures"]] == list(PNL_MEASURES)
    # no shipped dimension (decided 17 Sep 2026): the site declares its own and marks it required
    assert ds["fact_dimensions"] == []
    assert not ds.get("reroute_measure") and not ds.get("reroute_table")
    grain = ds["grain"].lower()
    for word in ("consolidation group", "group's currency", "required", "scenario"):
        assert word in grain, word


def test_every_dataset_scenario_key_is_still_unique():
    keys = [r["scenario_key"] for r in _load(DATASETS) if r.get("doctype") == "Dataset"]
    assert len(keys) == len(set(keys)), keys


def test_the_measures_it_lists_are_shipped():
    shipped = {r["name"] for r in _load(MEASURES) if r.get("doctype") == "Measure"}
    for name in PNL_MEASURES:
        assert name in shipped, name


# ── the Build Model ───────────────────────────────────────────────────────────

def test_the_group_model_is_a_build_model_in_the_allocation_domain():
    rows = [r for r in _load(BUILD_MODELS) if r.get("model_name") == MODEL]
    assert len(rows) == 1, rows
    assert rows[0]["name"] == MODEL and rows[0]["doctype"] == "Build Model"
    assert rows[0]["build_domain"] == "allocation"


# ── the read path: the entity slot is the group ──────────────────────────────

def _api_module():
    """api.py on a stub frappe (the test_allocated_pnl_read pattern), restored after."""
    fake = types.ModuleType("frappe")
    fake.whitelist = lambda *a, **k: (lambda fn: fn)
    fake.local = types.SimpleNamespace()
    utils = types.ModuleType("frappe.utils")
    utils.now_datetime = lambda: None
    fake.utils = utils
    stubs = {"frappe": fake, "frappe.utils": utils,
             "konsol.clickhouse": types.SimpleNamespace(connection_url=lambda s: "", get_connection=lambda: {})}
    saved = {k: sys.modules.get(k) for k in stubs}
    before = set(sys.modules)
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("_host_api_agpnl", API_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for key in set(sys.modules) - before:
            if key.split(".")[0] in ("frappe", "konsol"):
                del sys.modules[key]
        for k, m in saved.items():
            if m is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = m
    return mod


def test_the_read_path_binds_the_entity_slot_to_the_consolidation_group():
    api = _api_module()
    assert api._ENTITY_SLOT_COLUMN[TABLE] == "consolidation_group"
    assert TABLE in api._GROUP_SLOT_TABLES
    # the precedent keeps its binding
    assert api._ENTITY_SLOT_COLUMN["epm_gold.gold_forecast_accuracy_group"] == "consolidation_group"


# ── the patch ─────────────────────────────────────────────────────────────────

class _Doc:
    def __init__(self, site, data):
        self.site, self.data = site, dict(data)

    def insert(self, **kw):
        store = self.site.measures if self.data["doctype"] == "Measure" else self.site.datasets
        store[self.data["name"]] = dict(self.data)
        self.site.inserts.append((self.data["doctype"], self.data["name"]))


class _Site:
    def __init__(self, measures=None, datasets=None, missing_tables=()):
        self.measures = dict(measures or {})
        self.datasets = dict(datasets or {})
        self.missing_tables = set(missing_tables)
        self.inserts, self.deleted, self.printed, self.exists_asked = [], [], [], []

    def run(self):
        site = self
        frappe = types.ModuleType("frappe")

        class DB:
            def exists(self, doctype, name):
                site.exists_asked.append((doctype, name))
                return name in (site.measures if doctype == "Measure" else site.datasets)

            def table_exists(self, doctype):
                return doctype not in site.missing_tables

        class Cache:
            def delete_value(self, key):
                site.deleted.append(key)

        def get_doc(*a):
            assert isinstance(a[0], dict), a  # the patch loads nothing to save it
            return _Doc(site, a[0])

        def get_all(doctype, filters=None, fields=None, pluck=None, **kw):
            assert doctype == "Dataset" and pluck == "name", (doctype, pluck)
            assert set(filters or {}) == {"scenario_key"}, filters
            return sorted(n for n, d in site.datasets.items()
                          if d.get("scenario_key") == filters["scenario_key"])

        frappe.db = DB()
        frappe.cache = lambda: Cache()
        frappe.get_doc = get_doc
        frappe.get_all = get_all
        saved = sys.modules.get("frappe")
        sys.modules["frappe"] = frappe
        real_print = builtins.print
        builtins.print = lambda *a, **k: site.printed.append(" ".join(str(x) for x in a))
        try:
            spec = importlib.util.spec_from_file_location("add_agpd_t", PATCH_PY)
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


def _shipped(filename):
    return {r["name"]: r for r in _load(os.path.join(APP_DIR, "defaults", filename))}


def test_patch_inserts_the_missing_measures_then_the_dataset_from_the_shipped_rows():
    site = _Site().run()
    assert site.inserts == [("Measure", n) for n in PNL_MEASURES] + [("Dataset", DATASET)]
    assert site.datasets[DATASET] == _shipped("dataset.json")[DATASET]
    for n in PNL_MEASURES:
        assert site.measures[n] == _shipped("measure.json")[n], n


def test_patch_leaves_a_site_that_has_the_measures_and_dataset_alone():
    own = {"doctype": "Dataset", "name": DATASET, "clickhouse_table": "epm_gold.zz_site_table"}
    measures = {n: {"name": n, "status": "Inactive"} for n in PNL_MEASURES}
    site = _Site(measures=measures, datasets={DATASET: own}).run()
    assert site.inserts == []
    assert site.datasets[DATASET] == own
    assert all(site.measures[n]["status"] == "Inactive" for n in PNL_MEASURES)


def test_patch_skips_the_dataset_and_says_so_when_a_site_dataset_holds_the_scenario_key():
    own = {"doctype": "Dataset", "name": "zz_group", "scenario_key": DATASET,
           "clickhouse_table": "epm_gold.zz_site_table"}
    site = _Site(measures={n: {"name": n} for n in PNL_MEASURES}, datasets={"zz_group": own}).run()
    assert site.inserts == []
    assert DATASET not in site.datasets
    assert any("zz_group" in p and DATASET in p for p in site.printed), site.printed


def test_patch_clears_the_measure_cache_and_runs_twice_without_change():
    site = _Site().run()
    assert site.deleted == ["epm_measure_aggregations"]
    site.inserts.clear()
    site.run()
    assert site.inserts == []


def test_patch_skips_with_one_line_when_the_dataset_table_does_not_exist_yet():
    """Review m7: patches.txt has no post_model_sync section, so on a site from
    before the Dataset doctype the patch runs before the table exists. One line,
    nothing read, nothing inserted; after_migrate's defaults seed the row."""
    for table in ("Dataset", "Measure"):
        site = _Site(missing_tables=(table,)).run()
        assert site.inserts == [] and site.exists_asked == [] and site.deleted == [], table
        assert site.printed == ["add_allocated_group_pnl_dataset: skipped, table %s does not exist yet "
                                "(it is created by the model sync that follows the patches); the shipped "
                                "defaults seed the Dataset after migrate." % table], table


def test_patch_is_registered_once_after_the_entity_dataset_patch():
    with open(PATCHES_TXT, encoding="utf-8") as fh:
        lines = [l.strip() for l in fh if l.strip()]
    assert lines.count("konsol.patches.add_allocated_group_pnl_dataset") == 1
    assert lines.index("konsol.patches.add_allocated_group_pnl_dataset") > \
        lines.index("konsol.patches.add_allocated_pnl_dataset")


# ── the Handbook ──────────────────────────────────────────────────────────────

def _page(slug):
    with open(os.path.join(HANDBOOK, f"{slug}.md"), encoding="utf-8") as fh:
        return fh.read()


def test_the_cost_allocation_page_has_a_group_view_section():
    page = _page("cost-allocation")
    assert "## The group view" in page
    section = page.split("## The group view", 1)[1].split("\n## ", 1)[0]
    for word in ("Group Allocated Profit and Loss", "consolidated trial balance", "rate", "share",
                 "full", "proportional", "equity", "excluded", "allocated_group_pnl", "actual"):
        assert word in section, word
    # the hand table's numbers: 1,000 EUR at 1.1 is 1,100; 400 USD at 50% is 200
    for number in ("1,100", "200"):
        assert number in section, number


def test_the_excel_page_lists_the_group_word_and_says_the_entity_slot_is_the_group():
    page = _page("excel-addin")
    words = page.split("`scenario` is a word that picks what to read", 1)[1].split("\n", 1)[0]
    assert "`allocated_group_pnl`" in words, words
    section = page.split("## Allocated P&L in Excel", 1)[1].split("\n## ", 1)[0]
    assert "allocated_group_pnl" in section
    assert "group" in section.lower() and "Consolidation Group" in section
    assert '"allocated_group_pnl"' in section  # a formula with the word
