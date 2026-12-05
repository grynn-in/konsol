"""konsol#657 review (MAJOR 2): a Reporting Hierarchy publish also requests the
allocation build when the site has an approved Cost Allocation Run.

The allocated P&L rollup (gold_cost_allocation_pnl_at_hierarchy_node) is
domain:allocation, an isolated scope: every other build excludes it
(build_command.isolated_excludes), so the reporting build a publish requests
leaves the rollup on the OLD tree while konsol validates the node against the
new one, and a new group node read 0.0 with nothing to show why. So
ReportingHierarchy._request_rebuild requests the reporting scope as before and,
when any Cost Allocation Run is approved (docstatus 1), the allocation scope
too, through the same request_governed_rebuild path (a Build Approval that
commits with the publish and enqueues after the commit; debounced per scope,
so once per transaction). With no approved run there is nothing to rebuild and
no second request.

Host-run: the real governed_reference.py and reporting_hierarchy.py on stub
frappe / clickhouse / schema_lifecycle modules.
"""
import importlib.util
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _controller(run_approved, requests):
    """ReportingHierarchy loaded against a stub site where
    ``frappe.db.exists("Cost Allocation Run", {"docstatus": 1})`` is
    ``run_approved``; every request_governed_rebuild call lands in ``requests``
    as (action, scope)."""
    def exists(doctype, filters=None):
        assert doctype == "Cost Allocation Run", doctype
        assert filters == {"docstatus": 1}, filters
        return "ZZ-CAR-1" if run_approved else None

    fake = types.ModuleType("frappe")
    fake.db = types.SimpleNamespace(exists=exists)
    fake.whitelist = lambda *a, **k: (lambda fn: fn)
    fake.throw = lambda msg, *a, **k: (_ for _ in ()).throw(AssertionError(msg))
    fake.flags = types.SimpleNamespace(in_install=False, in_import=False, in_migrate=False, in_patch=False)
    document = types.ModuleType("frappe.model.document")
    document.Document = type("Document", (), {})
    clickhouse = types.ModuleType("konsol.clickhouse")
    clickhouse.sync_doctype_after_commit = lambda *a, **k: None
    clickhouse.after_commit_once = lambda *a, **k: None
    clickhouse.sync_table = lambda *a, **k: None
    lifecycle = types.ModuleType("konsol.schema_lifecycle")
    lifecycle.check_epm_admin = lambda: None

    def request_governed_rebuild(doc, action, scope="full"):
        requests.append((action, scope))
        return f"BAPR-{len(requests)}"

    lifecycle.request_governed_rebuild = request_governed_rebuild
    seed = types.ModuleType("konsol.reporting_hierarchy_seed")
    seed.flatten_reporting_hierarchies = lambda fr: []
    stubs = {
        "frappe": fake, "frappe.model": types.ModuleType("frappe.model"),
        "frappe.model.document": document, "konsol.clickhouse": clickhouse,
        "konsol.schema_lifecycle": lifecycle, "konsol.reporting_hierarchy_seed": seed,
    }
    saved = {k: sys.modules.get(k) for k in list(stubs) + ["konsol.governed_reference"]}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(
            "konsol.governed_reference", os.path.join(APP_DIR, "governed_reference.py"))
        governed = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(governed)
        sys.modules["konsol.governed_reference"] = governed
        spec = importlib.util.spec_from_file_location(
            "_host_reporting_hierarchy_657",
            os.path.join(APP_DIR, "epm", "doctype", "reporting_hierarchy", "reporting_hierarchy.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    doc = mod.ReportingHierarchy.__new__(mod.ReportingHierarchy)
    doc.doctype, doc.name = "Reporting Hierarchy", "ZZ_H"
    return mod, doc


def test_publish_requests_the_allocation_build_too_when_a_run_is_approved():
    requests = []
    _, doc = _controller(run_approved=True, requests=requests)
    doc._request_rebuild("Publish")
    assert requests == [("Publish", "reporting"), ("Publish", "allocation")], requests


def test_publish_requests_only_the_reporting_build_with_no_approved_run():
    requests = []
    _, doc = _controller(run_approved=False, requests=requests)
    doc._request_rebuild("Publish")
    assert requests == [("Publish", "reporting")], requests


def test_unpublish_follows_the_same_rule():
    requests = []
    _, doc = _controller(run_approved=True, requests=requests)
    doc._request_rebuild("Unpublish")
    assert requests == [("Unpublish", "reporting"), ("Unpublish", "allocation")], requests


def test_the_scope_name_is_the_allocation_scope_tasks_declares():
    src = open(os.path.join(APP_DIR, "epm", "doctype", "reporting_hierarchy", "reporting_hierarchy.py"),
               encoding="utf-8").read()
    tasks = open(os.path.join(APP_DIR, "tasks.py"), encoding="utf-8").read()
    assert '_ALLOCATION_BUILD_SCOPE = "allocation"' in src
    assert 'ALLOCATION_SCOPE = "allocation"' in tasks
