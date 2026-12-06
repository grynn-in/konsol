"""Patch resync_dataset_mirrors (konsol#658 follow-up), host-run.

Dataset's hidden JSON mirrors `measures` and `dimensions` are rebuilt from the
child rows on every save since konsol#741. A site can still carry a mirror
that drifted before that: `retire_variance_favorable_measure` deleted the
`variance_analysis` Dataset Measure row directly, so its mirror kept
`variance_favorable` (found on two example stacks, 5 Dec 2026). This patch
rebuilds every Dataset's mirrors from its child rows, without a save, and
prints each Dataset it changes; a site already in step is a no-op.

A stub frappe holds an in-memory site.
"""
import importlib.util
import json
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCH_PY = os.path.join(APP_DIR, "patches", "resync_dataset_mirrors.py")
PATCHES_TXT = os.path.join(APP_DIR, "patches.txt")
MODULE = "konsol.patches.resync_dataset_mirrors"


class _Site:
    def __init__(self, datasets, measure_rows, dimension_rows):
        self.datasets = datasets            # name -> {"measures": str, "dimensions": str}
        self.rows = {"Dataset Measure": measure_rows, "Dataset Dimension": dimension_rows}
        self.writes = []
        self.printed = []

    def frappe(self):
        site = self
        fr = types.ModuleType("frappe")

        def get_all(doctype, fields=None, **kw):
            if doctype == "Dataset":
                return [types.SimpleNamespace(name=n, **v) for n, v in sorted(site.datasets.items())]
            return [types.SimpleNamespace(**r) for r in site.rows[doctype]]

        def set_value(doctype, name, values, update_modified=True):
            assert doctype == "Dataset" and update_modified is False
            site.writes.append((name, dict(values)))
            site.datasets[name].update(values)

        fr.get_all = get_all
        fr.db = types.SimpleNamespace(table_exists=lambda dt: True, set_value=set_value)
        fr.clear_cache = lambda **kw: None
        fr.cache = types.SimpleNamespace(delete_value=lambda *a, **k: None)
        return fr


def _run(site):
    saved = sys.modules.get("frappe")
    sys.modules["frappe"] = site.frappe()
    try:
        spec = importlib.util.spec_from_file_location("_host_resync", PATCH_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.print = lambda *a, **k: site.printed.append(" ".join(str(x) for x in a))
        mod.execute()
    finally:
        if saved is None:
            sys.modules.pop("frappe", None)
        else:
            sys.modules["frappe"] = saved


def _drifted_site():
    return _Site(
        datasets={
            "variance_analysis": {
                "measures": json.dumps(["actual_amount", "variance_abs", "variance_favorable"]),
                "dimensions": "[]",
            },
            "gl_journal_entries": {
                "measures": json.dumps(["amount"]),
                "dimensions": json.dumps(["department"]),
            },
            "zz_no_rows": {"measures": json.dumps(["gone"]), "dimensions": json.dumps(["dim_gone"])},
        },
        measure_rows=[
            {"parent": "variance_analysis", "measure": "variance_abs"},
            {"parent": "variance_analysis", "measure": "actual_amount"},
            {"parent": "gl_journal_entries", "measure": "amount"},
        ],
        dimension_rows=[{"parent": "gl_journal_entries", "dimension": "department"}],
    )


def test_patch_is_registered_after_the_retire_patches():
    lines = [l.strip() for l in open(PATCHES_TXT, encoding="utf-8")]
    assert MODULE in lines
    assert lines.index(MODULE) > lines.index("konsol.patches.retire_variance_favorable_measure")


def test_stale_mirror_is_rebuilt_from_the_child_rows():
    site = _drifted_site()
    _run(site)
    assert json.loads(site.datasets["variance_analysis"]["measures"]) == ["actual_amount", "variance_abs"]
    assert site.datasets["zz_no_rows"] == {"measures": "[]", "dimensions": "[]"}


def test_dataset_already_in_step_is_not_written():
    site = _drifted_site()
    _run(site)
    assert "gl_journal_entries" not in [name for name, _ in site.writes]


def test_each_change_is_printed_by_name_with_the_names_dropped():
    site = _drifted_site()
    _run(site)
    out = "\n".join(site.printed)
    assert "variance_analysis" in out and "variance_favorable" in out
    assert "zz_no_rows" in out and "dim_gone" in out


def test_rerun_is_a_no_op():
    site = _drifted_site()
    _run(site)
    site.writes.clear()
    _run(site)
    assert site.writes == []
