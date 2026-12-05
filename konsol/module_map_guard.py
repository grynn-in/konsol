"""Refuse a migrate when Frappe's cached module map is stale (konsol#470, option D).

TEMPORARY. Decided by Deepak Pai, 27 Nov 2026 (konsol#470: options A + D).
Remove this module, its ``before_migrate`` entry in hooks.py and
tests/test_module_map_guard.py once every stack is confirmed on Frappe
>= 16.60.0; on that Frappe the guard can never fire.

The bug it guards against: ``frappe.model.sync.sync_for`` walks
``frappe.local.app_modules``, which ``frappe.init`` builds from the Redis key
``app_modules`` left by the previous image. A release that adds a module to
``modules.txt`` therefore registers its Module Def on the first migrate but
never imports that module's doctypes, sidebar or workspace. Frappe fixed this
upstream, frappe/frappe#44902 (first tagged in v16.60.0, 17 Nov 2026): the
map is rebuilt in ``SiteMigration.setUp``, before any ``before_migrate`` hook
runs, so here the map is fresh and the guard is a no-op.

The guard only refuses; it never rebuilds the map. Rebuilding it in konsol
(option B) was rejected as a copy of a fix that already shipped. Clearing the
cache in konsol would hide the stale framework instead of naming it.
"""
import os

APP = "konsol"
FRAPPE_FLOOR = "16.60.0"


class StaleModuleMap(RuntimeError):
    """The migrate was refused: Frappe's cached module map lacks a konsol module."""


def _scrub(txt):
    """``frappe.scrub``: the form ``setup_module_map`` stores module names in."""
    return str(txt).replace(" ", "_").replace("-", "_").lower()


def declared_modules():
    """The modules konsol/modules.txt declares, in its spelling and order."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules.txt")
    with open(path) as f:
        return [line.strip() for line in f if line.strip()]


def stale_modules(declared, app_modules, app=APP):
    """Declared modules that the cached map does not list under ``app``.

    ``app_modules`` is ``frappe.local.app_modules``: ``{app: [scrub(module)]}``.
    An empty result means the map is fresh.
    """
    mapped = set((app_modules or {}).get(app) or [])
    return [m for m in declared if _scrub(m) not in mapped]


def refuse_stale_module_map():
    """``before_migrate`` hook (hooks.py). Raises StaleModuleMap on a stale map."""
    import frappe

    missing = stale_modules(declared_modules(), getattr(frappe.local, "app_modules", None))
    if not missing:
        return None
    site = getattr(frappe.local, "site", None) or "<site>"
    raise StaleModuleMap(
        f"konsol refuses this migrate: Frappe's cached module map is stale. "
        f"Declared in konsol/modules.txt but missing from the map: {', '.join(missing)}. "
        f"On this Frappe the migrate would register the module and skip its doctypes, "
        f"sidebar and workspace (frappe/frappe#44902, fixed in Frappe {FRAPPE_FLOOR}). "
        f"Fix: upgrade Frappe to >= {FRAPPE_FLOOR}, or run "
        f"`bench --site {site} clear-cache` and then `bench --site {site} migrate`. "
        f"(konsol#470)"
    )
