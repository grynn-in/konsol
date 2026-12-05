"""Entity Accountant reads the Cost Allocation Runs of its own entities
(konsol#269, Deepak Pai, 5 Dec 2026: comment 7433815067).

An Entity Accountant may open the Cost Allocation Result report on a run of
one of its entities, so it needs read (and report) on Cost Allocation Run.
Read alone would list every entity's runs: the doctype had no
permission_query_conditions and no has_permission hook. Both are added in
konsol.entity_permissions, keyed on the run's ``entity`` field (fetched from
the rule set, where it is required), the way Close Event is scoped: not
through ENTITY_SCOPED_DOCTYPES, which keys on ``data_area_id``.

Scope follows ``allowed_entity_codes``: an assignment to an entity carries
its sub-tree; an Entity Accountant with no assignment sees nothing; System
Manager and Administrator bypass. Frappe v16 reads a has_permission result as
"allowed" only when it is exactly ``True``.

Host-run: entity_permissions is loaded against a stub frappe whose Entity
tree and run table live in sqlite, so the generated SQL is executed, not
pattern-matched.
"""
import glob
import importlib.util
import json
import os
import re
import sqlite3
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENTITY_PERMISSIONS_PY = os.path.join(APP_DIR, "entity_permissions.py")
HOOKS_PY = os.path.join(APP_DIR, "hooks.py")
RUN_JSON = os.path.join(APP_DIR, "epm", "doctype", "cost_allocation_run", "cost_allocation_run.json")

DOCTYPE = "Cost Allocation Run"

# The Entity tree: ZZ_A holds ZZ_A1 and ZZ_A2; ZZ_B stands alone.
ENTITIES = [("ZZ_A", 1, 6), ("ZZ_A1", 2, 3), ("ZZ_A2", 4, 5), ("ZZ_B", 7, 8)]
# One run per entity, by name.
RUNS = [("CAR-A", "ZZ_A"), ("CAR-A1", "ZZ_A1"), ("CAR-A2", "ZZ_A2"), ("CAR-B", "ZZ_B")]


def _db():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE `tabEntity` (name TEXT, lft INTEGER, rgt INTEGER)")
    con.executemany("INSERT INTO `tabEntity` VALUES (?, ?, ?)", ENTITIES)
    con.execute("CREATE TABLE `tabCost Allocation Run` (name TEXT, entity TEXT)")
    con.executemany("INSERT INTO `tabCost Allocation Run` VALUES (?, ?)", RUNS)
    return con


def _load(user, roles, entities):
    """entity_permissions against a stub frappe. ``entities`` are the codes
    the user's Entity User Permissions name; the tree is ENTITIES."""
    con = _db()
    frappe = types.ModuleType("frappe")
    frappe.PermissionError = type("PermissionError", (Exception,), {})
    frappe.session = types.SimpleNamespace(user=user)
    frappe.get_roles = lambda u=None: list(roles)
    perms = types.ModuleType("frappe.permissions")
    perms.get_user_permissions = lambda u: {"Entity": [{"doc": c} for c in entities]} if entities else {}
    frappe.permissions = perms
    frappe.get_cached_value = lambda *a, **k: 0

    def get_all(doctype, filters=None, fields=None, limit_page_length=None):
        assert doctype == "Entity"
        names = list(filters["name"][1])
        marks = ", ".join("?" for _ in names)
        rows = con.execute(f"SELECT lft, rgt FROM `tabEntity` WHERE name IN ({marks})", names)
        return [types.SimpleNamespace(lft=l, rgt=r) for l, r in rows]

    def sql(query, as_dict=False):
        return [types.SimpleNamespace(name=r[0]) for r in con.execute(query)]

    frappe.get_all = get_all
    frappe.db = types.SimpleNamespace(
        sql=sql,
        escape=lambda v: "'%s'" % str(v).replace("'", "''"),
    )
    mods = {"frappe": frappe, "frappe.permissions": perms}
    saved = {n: sys.modules.get(n) for n in mods}
    sys.modules.update(mods)
    try:
        spec = importlib.util.spec_from_file_location("entity_permissions_for_car_scope", ENTITY_PERMISSIONS_PY)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for n, old in saved.items():
            if old is not None:
                sys.modules[n] = old
            else:
                sys.modules.pop(n, None)
    module._con = con
    return module


def _registered(table):
    """The function hooks.py registers for Cost Allocation Run in ``table``,
    by its name in konsol.entity_permissions, or None when there is no entry."""
    with open(HOOKS_PY) as f:
        src = f.read()
    m = re.search(r'^%s\["%s"\]\s*=\s*"konsol\.entity_permissions\.(\w+)"\s*$' % (table, DOCTYPE),
                  src, re.M)
    return m.group(1) if m else None


def _hook(mod, table):
    name = _registered(table)
    assert name is not None, "hooks.py registers no %s for %s" % (table, DOCTYPE)
    fn = getattr(mod, name, None)
    assert callable(fn), "konsol.entity_permissions has no %s" % name
    return fn


def _visible(mod, condition):
    sql = "SELECT name FROM `tabCost Allocation Run`"
    if condition:
        sql += " WHERE " + condition
    return {r[0] for r in mod._con.execute(sql)}


def _run(entity):
    return types.SimpleNamespace(doctype=DOCTYPE, entity=entity)


# ── the permission row ───────────────────────────────────────────────────────

def _run_permissions():
    with open(RUN_JSON) as f:
        meta = json.load(f)
    return {p["role"]: p for p in meta["permissions"]}


def test_entity_accountant_reads_reports_and_prints_only():
    perms = _run_permissions()
    assert "Entity Accountant" in perms, "no permission row for Entity Accountant"
    row = perms["Entity Accountant"]
    assert row.get("read") == 1 and row.get("report") == 1 and row.get("print") == 1
    for flag in ("write", "create", "submit", "cancel", "delete", "amend", "export", "email",
                 "share", "import"):
        assert not row.get(flag), "Entity Accountant has %s on %s" % (flag, DOCTYPE)
    assert not row.get("permlevel")


def test_the_run_is_not_scoped_through_data_area_id():
    """The run carries ``entity``, not ``data_area_id``; an entry in
    ENTITY_SCOPED_DOCTYPES would generate a condition on a missing column."""
    mod = _load("zz-sm@example.com", ["System Manager"], [])
    assert DOCTYPE not in mod.ENTITY_SCOPED_DOCTYPES
    with open(RUN_JSON) as f:
        fields = {x.get("fieldname") for x in json.load(f)["fields"]}
    assert "entity" in fields and "data_area_id" not in fields


# ── the hooks ────────────────────────────────────────────────────────────────

def test_hooks_register_query_condition_and_has_permission():
    mod = _load("zz-sm@example.com", ["System Manager"], [])
    cond = _hook(mod, "permission_query_conditions")
    check = _hook(mod, "has_permission")
    assert cond is not check


def test_unrestricted_user_gets_no_condition_and_true():
    # An EPM User with no assignment keeps Frappe's "no assignment, no restriction".
    mod = _load("zz-viewer@example.com", ["EPM User"], [])
    cond = _hook(mod, "permission_query_conditions")("zz-viewer@example.com")
    assert cond == ""
    assert _visible(mod, cond) == {"CAR-A", "CAR-A1", "CAR-A2", "CAR-B"}
    check = _hook(mod, "has_permission")
    for entity in ("ZZ_A", "ZZ_B"):
        assert check(_run(entity), "zz-viewer@example.com", "read") is True


def test_entity_accountant_assigned_to_a_sees_a_and_its_subtree_only():
    mod = _load("zz-ea@example.com", ["Entity Accountant"], ["ZZ_A"])
    cond = _hook(mod, "permission_query_conditions")("zz-ea@example.com")
    assert cond, "a scoped reader must get a condition"
    assert "`tabCost Allocation Run`.`entity`" in cond
    assert _visible(mod, cond) == {"CAR-A", "CAR-A1", "CAR-A2"}
    # failure path: without the condition the other entity's run is listed
    assert "CAR-B" in _visible(mod, "")
    check = _hook(mod, "has_permission")
    assert check(_run("ZZ_A"), "zz-ea@example.com", "read") is True
    assert check(_run("ZZ_A2"), "zz-ea@example.com", "read") is True
    assert check(_run("ZZ_B"), "zz-ea@example.com", "read") is False


def test_entity_accountant_with_no_assignment_sees_nothing():
    mod = _load("zz-ea@example.com", ["Entity Accountant"], [])
    cond = _hook(mod, "permission_query_conditions")("zz-ea@example.com")
    assert cond == "1=0"
    assert _visible(mod, cond) == set()
    check = _hook(mod, "has_permission")
    for entity in ("ZZ_A", "ZZ_B"):
        assert check(_run(entity), "zz-ea@example.com", "read") is False


def test_system_manager_bypasses_even_when_assigned():
    for user, roles in (("zz-sm@example.com", ["System Manager", "Entity Accountant"]),
                        ("Administrator", ["Administrator"])):
        mod = _load(user, roles, ["ZZ_A"])
        cond = _hook(mod, "permission_query_conditions")(user)
        assert cond == "", user
        assert _visible(mod, cond) == {"CAR-A", "CAR-A1", "CAR-A2", "CAR-B"}
        assert _hook(mod, "has_permission")(_run("ZZ_B"), user, "read") is True


def test_has_permission_returns_exact_bools():
    """Frappe v16: anything but ``True`` denies, so a set or None on the allow
    path would lock every reader out after the upgrade."""
    cases = [
        (["EPM User"], [], "ZZ_B", True),
        (["Entity Accountant"], ["ZZ_A"], "ZZ_A1", True),
        (["Entity Accountant"], ["ZZ_A"], "ZZ_B", False),
        (["Entity Accountant"], [], "ZZ_A", False),
        (["System Manager"], ["ZZ_A"], "ZZ_B", True),
    ]
    for roles, entities, entity, expected in cases:
        mod = _load("zz-u@example.com", roles, entities)
        got = _hook(mod, "has_permission")(_run(entity), "zz-u@example.com", "read")
        assert got is expected, "roles=%r entities=%r entity=%s returned %r" % (roles, entities, entity, got)


def test_child_tables_follow_the_parent():
    """The run's child tables carry no permissions of their own: Frappe
    reads them through the parent, so the parent's scope is theirs."""
    with open(RUN_JSON) as f:
        meta = json.load(f)
    children = [x["options"] for x in meta["fields"] if x.get("fieldtype") == "Table"]
    assert children, "the run has child tables"
    for child in children:
        snake = child.lower().replace(" ", "_")
        (path,) = glob.glob(os.path.join(APP_DIR, "*", "doctype", snake, snake + ".json"))
        with open(path) as f:
            child_meta = json.load(f)
        assert child_meta.get("istable") == 1, child
        assert not child_meta.get("permissions"), "%s carries its own permissions" % child
