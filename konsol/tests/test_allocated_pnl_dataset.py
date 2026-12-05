"""konsol#269 option E, stage C: the allocated P&L ships as a Dataset for K.EPM.

Three Measures read konsolidat's ``gold_cost_allocation_pnl_fact`` view:
``booked_amount`` (the trial balance), ``allocated_amount`` (what the approved
runs moved) and ``after_amount`` (booked + allocated), all plain sums. The
``allocated_pnl`` Dataset lists them and reads like ``forecast_accuracy``:
entity currency, has_scenario_id on, no layer, no shipped dimensions (a site
declares its allocation dimension on it and marks it required). The view is a
Build Model in the allocation domain. The read-path stub mirrors the cube
types so a host test sees the same reading.

Option A was taken under the standing HMD rule on 5 Dec 2026 (konsol#269
comment 7429879861); it is not Deepak Pai's own pick.
"""
import importlib.util
import json
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEASURES = os.path.join(APP_DIR, "defaults", "measure.json")
DATASETS = os.path.join(APP_DIR, "defaults", "dataset.json")
BUILD_MODELS = os.path.join(APP_DIR, "fixtures", "build_model.json")
STUB = os.path.join(APP_DIR, "tests", "read_path_stub.py")

TABLE = "epm_gold.gold_cost_allocation_pnl_fact"
MODEL = "gold_cost_allocation_pnl_fact"

#: measure -> (expression, label), the contract's three. The read path
#: aggregates the column named after the measure (PR #656 review B1), so the
#: view exposes these names as columns and the expression says so.
PNL_MEASURES = {
    "booked_amount": ("sum(booked_amount)", "Booked"),
    "allocated_amount": ("sum(allocated_amount)", "Allocated"),
    "after_amount": ("sum(after_amount)", "After Allocation"),
}


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _measure(name):
    rows = [r for r in _load(MEASURES) if r.get("doctype") == "Measure" and r.get("name") == name]
    assert len(rows) == 1, f"{len(rows)} Measure rows named {name!r}"
    return rows[0]


def _dataset(name):
    rows = [r for r in _load(DATASETS) if r.get("doctype") == "Dataset" and r.get("name") == name]
    assert len(rows) == 1, f"{len(rows)} Dataset rows named {name!r}"
    return rows[0]


def test_pnl_measures_ship_published_sums():
    for name, (expression, label) in PNL_MEASURES.items():
        row = _measure(name)
        assert row["measure_name"] == name
        assert row["expression"] == expression, name
        assert row["label"] == label, name
        assert row["cube_type"] == "sum", name
        assert row["status"] == "Published", name


def test_allocated_pnl_dataset_reads_the_fact_view_like_forecast_accuracy():
    ds = _dataset("allocated_pnl")
    accuracy = _dataset("forecast_accuracy")
    assert ds["fact_name"] == "allocated_pnl"
    assert ds["label"] == "Allocated P&L (Entity Currency)"
    assert ds["source_type"] == accuracy["source_type"]
    assert ds["clickhouse_table"] == TABLE
    assert ds["dbt_model"] == MODEL
    assert ds["scenario_key"] == "allocated_pnl"
    assert ds["has_scenario_id"] == 1
    assert ds["has_layer"] == 0
    assert ds["status"] == "Published"
    assert ds["generates_source"] == 0
    assert ds["default_measure"] == "after_amount"
    assert [r["measure"] for r in ds["fact_measures"]] == list(PNL_MEASURES)
    # No shipped dimensions (decided 17 Sep 2026): the site declares its own.
    assert ds["fact_dimensions"] == []
    assert not ds.get("reroute_measure") and not ds.get("reroute_table")
    assert "allocation dimension" in ds["grain"] and "required" in ds["grain"]


def test_every_dataset_scenario_key_is_still_unique():
    keys = [r["scenario_key"] for r in _load(DATASETS) if r.get("doctype") == "Dataset"]
    assert len(keys) == len(set(keys)), keys


def test_fact_view_is_a_build_model_in_the_allocation_domain():
    rows = [r for r in _load(BUILD_MODELS) if r.get("model_name") == MODEL]
    assert len(rows) == 1, rows
    assert rows[0]["name"] == MODEL
    assert rows[0]["build_domain"] == "allocation"


def _stub_measures():
    spec = importlib.util.spec_from_file_location("_read_path_stub_269c", STUB)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.DEFAULT_MEASURES


def test_read_path_stub_has_the_pnl_measures_as_sums():
    stub = _stub_measures()
    for name in PNL_MEASURES:
        assert stub[name] == "sum", name
