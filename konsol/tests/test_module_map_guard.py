"""konsol#470, option D (decided by Deepak Pai, 27 Nov 2026): a ``before_migrate``
guard that refuses a migrate when Frappe's cached module map is stale.

The bug: ``frappe.model.sync.sync_for`` walks ``frappe.local.app_modules``,
which ``frappe.init`` built from the Redis key of the previous image. A release
that adds a module to ``modules.txt`` registers its Module Def on the first
migrate but never imports the module's doctypes, sidebar or workspace. Frappe
fixed it upstream (frappe/frappe#44902, first in v16.60.0) by rebuilding the
map in ``SiteMigration.setUp``, before any ``before_migrate`` hook runs. On
such a Frappe the guard sees a fresh map and is a no-op; on an older Frappe it
refuses loudly, naming the module and the fix. Option B, rebuilding the map
in konsol, was rejected: the guard must never repair the map itself.

Temporary code: remove the guard, this file and the hook once every stack is
confirmed on Frappe >= 16.60.0 (the removal condition recorded on #470).
"""
import ast
import os
import sys
import types

import pytest

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(APP_DIR))

from konsol import module_map_guard as guard  # noqa: E402

DECLARED = ["Pipeline", "EPM", "Consolidation", "Structure"]


def test_stale_map_names_the_modules_missing_from_it():
    app_modules = {"frappe": ["core", "desk"], "konsol": ["pipeline", "epm", "consolidation"]}
    assert guard.stale_modules(DECLARED, app_modules) == ["Structure"]


def test_fresh_map_is_a_no_op():
    app_modules = {"konsol": ["pipeline", "epm", "consolidation", "structure"]}
    assert guard.stale_modules(DECLARED, app_modules) == []


def test_app_absent_from_the_map_reports_every_declared_module():
    assert guard.stale_modules(DECLARED, {"frappe": ["core"]}) == DECLARED
    assert guard.stale_modules(DECLARED, None) == DECLARED


def test_comparison_uses_frappe_scrub_form():
    """``setup_module_map`` stores ``scrub(module)``: lower case, spaces and
    hyphens as underscores (frappe/__init__.py). A map holding the scrubbed
    name is fresh; declared names are reported in their modules.txt spelling."""
    assert guard.stale_modules(["Cost Allocation", "Close-Run"],
                               {"konsol": ["cost_allocation", "close_run"]}) == []
    assert guard.stale_modules(["Cost Allocation"], {"konsol": []}) == ["Cost Allocation"]


def test_declared_modules_come_from_modules_txt():
    with open(os.path.join(APP_DIR, "modules.txt")) as f:
        expected = [line.strip() for line in f if line.strip()]
    assert guard.declared_modules() == expected
    assert "Consolidation" in expected  # the file is the real one, not a stub


def _fake_frappe(monkeypatch, app_modules):
    fake = types.ModuleType("frappe")
    fake.local = types.SimpleNamespace(app_modules=app_modules, site="example.local")
    fake.scrub = lambda txt: str(txt).replace(" ", "_").replace("-", "_").lower()
    monkeypatch.setitem(sys.modules, "frappe", fake)
    return fake


def test_hook_refuses_a_stale_map_naming_module_and_fix(monkeypatch):
    declared = guard.declared_modules()
    scrubbed = [guard._scrub(m) for m in declared]
    _fake_frappe(monkeypatch, {"konsol": scrubbed[:-1]})  # last module not yet mapped
    with pytest.raises(guard.StaleModuleMap) as exc:
        guard.refuse_stale_module_map()
    message = str(exc.value)
    assert declared[-1] in message
    assert declared[0] not in message  # only the missing module is named
    assert "16.60" in message
    assert "clear-cache" in message
    assert "example.local" in message
    assert "#470" in message


def test_hook_passes_on_a_fresh_map(monkeypatch):
    scrubbed = [guard._scrub(m) for m in guard.declared_modules()]
    _fake_frappe(monkeypatch, {"konsol": scrubbed, "frappe": ["core"]})
    assert guard.refuse_stale_module_map() is None


def test_hook_never_rebuilds_the_map(monkeypatch):
    """Option B (konsol rebuilds the map) was rejected: a stale map is refused,
    not repaired, so the map the hook saw is the map it leaves behind."""
    app_modules = {"konsol": []}
    fake = _fake_frappe(monkeypatch, app_modules)
    with pytest.raises(guard.StaleModuleMap):
        guard.refuse_stale_module_map()
    assert fake.local.app_modules == {"konsol": []}
    src = open(os.path.join(APP_DIR, "module_map_guard.py")).read()
    assert "setup_module_map(" not in src
    assert "clear_cache(" not in src


def test_hooks_py_registers_the_guard_as_before_migrate():
    tree = ast.parse(open(os.path.join(APP_DIR, "hooks.py")).read())
    before_migrate = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "before_migrate" for t in node.targets):
            before_migrate = ast.literal_eval(node.value)
    assert before_migrate is not None, "hooks.py has no before_migrate"
    assert "konsol.module_map_guard.refuse_stale_module_map" in before_migrate
