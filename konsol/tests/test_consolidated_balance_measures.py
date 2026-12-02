"""konsol#607 KB1: the consolidated balance Measures ship and list on `consolidated`.

Two Measures read a balance rather than a movement: ``period_end_amount``
(the balance at period end, summed from inception) and ``ytd_amount`` (the
movement from the year's first period to the period read). Both take the
last row per period through ``argMax(..., fiscal_period)`` with cube_type
``last``. The ``consolidated`` Dataset lists all three measures, and its
default stays ``consolidated_amount``. The read-path stub mirrors the shipped
cube types, so a host test sees the same reading.
"""
import importlib.util
import json
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEASURES = os.path.join(APP_DIR, "defaults", "measure.json")
DATASETS = os.path.join(APP_DIR, "defaults", "dataset.json")
STUB = os.path.join(APP_DIR, "tests", "read_path_stub.py")

BALANCE_MEASURES = {
    "period_end_amount": "argMax(period_end_amount, fiscal_period)",
    "ytd_amount": "argMax(ytd_amount, fiscal_period)",
}


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _measure(name):
    rows = [r for r in _load(MEASURES) if r.get("doctype") == "Measure" and r.get("name") == name]
    assert len(rows) == 1, f"{len(rows)} Measure rows named {name!r}"
    return rows[0]


def _consolidated():
    rows = [r for r in _load(DATASETS) if r.get("doctype") == "Dataset" and r.get("name") == "consolidated"]
    assert len(rows) == 1, f"{len(rows)} consolidated Dataset rows"
    return rows[0]


def test_balance_measures_ship_published_last_with_argmax():
    for name, expression in BALANCE_MEASURES.items():
        row = _measure(name)
        assert row["measure_name"] == name
        assert row["expression"] == expression, name
        assert row["cube_type"] == "last", name
        assert row["status"] == "Published", name
        assert row["label"], name
        assert row.get("description"), f"{name} has no description"


def test_period_end_description_names_the_pnl_caveat():
    assert "until the year-end close" in _measure("period_end_amount")["description"]


def test_ytd_description_names_the_opening_period():
    assert "Opening included" in _measure("ytd_amount")["description"]


def test_consolidated_lists_all_three_measures():
    names = [r["measure"] for r in _consolidated()["fact_measures"]]
    assert names == ["consolidated_amount", "period_end_amount", "ytd_amount"]


def test_consolidated_default_measure_unchanged():
    assert _consolidated()["default_measure"] == "consolidated_amount"


def test_consolidated_grain_mentions_dense_table_and_measures():
    grain = _consolidated()["grain"]
    assert "dense" in grain
    assert "three measures" in grain


def _stub_measures():
    spec = importlib.util.spec_from_file_location("_read_path_stub_607", STUB)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.DEFAULT_MEASURES


def test_read_path_stub_has_balance_measures_as_last():
    stub = _stub_measures()
    assert stub["period_end_amount"] == "last"
    assert stub["ytd_amount"] == "last"
