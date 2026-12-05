"""Dataset keeps its hidden JSON mirrors equal to the child tables (konsol#658).

`measures` and `dimensions` mirror `fact_measures` and `fact_dimensions`; the
read path (`api._get_fact_dimensions`) reads the mirror. Removing the last row
used to leave the old names in the mirror, so the read path still accepted a
dimension the site had removed. The mirror is now always rebuilt from the
child rows, `[]` included.

Host-run: dataset.py on a stub frappe.
"""
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_dataset_class():
    class _Document:
        pass

    frappe = types.ModuleType("frappe")
    frappe.whitelist = lambda *a, **k: (lambda fn: fn)
    frappe.throw = lambda msg, *a, **k: (_ for _ in ()).throw(Exception(msg))
    frappe.flags = types.SimpleNamespace()
    model = types.ModuleType("frappe.model")
    document = types.ModuleType("frappe.model.document")
    document.Document = _Document
    lifecycle = types.ModuleType("konsol.schema_lifecycle")
    lifecycle.apply_and_rebuild = lambda *a, **k: None
    lifecycle.check_epm_admin = lambda *a, **k: None
    stubs = {"frappe": frappe, "frappe.model": model,
             "frappe.model.document": document,
             "konsol.schema_lifecycle": lifecycle}
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(
            "_host_dataset_mirror",
            os.path.join(APP_DIR, "epm", "doctype", "dataset", "dataset.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return mod.Dataset


def _dataset(measures=(), dimensions=(), measures_json="[]", dimensions_json="[]"):
    ds = _load_dataset_class()()
    ds.fact_measures = [types.SimpleNamespace(measure=m) for m in measures]
    ds.fact_dimensions = [types.SimpleNamespace(dimension=d) for d in dimensions]
    ds.measures = measures_json
    ds.dimensions = dimensions_json
    return ds


def test_populated_child_rows_are_mirrored_sorted():
    ds = _dataset(measures=["b", "a"], dimensions=["y", "x"])
    ds._sync_json_fields()
    assert json.loads(ds.measures) == ["a", "b"]
    assert json.loads(ds.dimensions) == ["x", "y"]


def test_removing_the_last_dimension_row_clears_the_mirror():
    ds = _dataset(dimensions=[], dimensions_json='["dim_x"]')
    ds._sync_json_fields()
    assert ds.dimensions == "[]"


def test_removing_the_last_measure_row_clears_the_mirror():
    ds = _dataset(measures=[], measures_json='["m_old"]')
    ds._sync_json_fields()
    assert ds.measures == "[]"


def test_unset_mirror_with_no_rows_is_an_empty_list():
    ds = _dataset(measures_json=None, dimensions_json=None)
    ds._sync_json_fields()
    assert ds.measures == "[]" and ds.dimensions == "[]"
