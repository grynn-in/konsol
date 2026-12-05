"""Entity-scoped access: sub-tree filtering built on Frappe User Permissions.

Before this, entity authorization had three holes:

  * It was off by default. ``_resolve_allowed_entities`` returned "unrestricted"
    unless someone set ``EPM Settings.entity_permission_doctype`` — an
    indirection that existed only because there was no Entity DocType to point
    at. There is one now, so the indirection goes.
  * It was exact-match. A controller assigned to GROUP_EMEA saw GROUP_EMEA and
    nothing beneath it, which is not what "responsible for EMEA" means.
  * It only applied where someone remembered to call it. There were no
    ``permission_query_conditions`` at all, so desk list views were never
    filtered — a user who could read Consolidation Group could read every
    entity's rows.

**A deliberate deviation from issue #91.** That issue said absent configuration
should mean "see nothing". It should not. In Frappe, a User Permission is an
opt-in *restriction*: no permission means no restriction, everywhere, in every
app. Inverting that for this one app would lock out every existing site on
upgrade and surprise every admin who knows the convention. The real defect was
the config indirection, not the convention — so the indirection is gone and
User Permissions on Entity now always apply, while their absence still means
unrestricted. Sites wanting deny-by-default get it explicitly via
``EPM Settings.restrict_entities_by_default``.
"""

import frappe

#: Doctypes whose `data_area_id` identifies the entity a row belongs to.
#:
#: Consolidation Journal is deliberately absent (#305-P21-1, Deepak Pai,
#: 27 Sep 2026): journals are group-level work, not entity-scoped, so a
#: single-entity Viewer sees every journal. The header also carries no
#: `data_area_id` (#305-D2-12) — adding it here would generate a query
#: condition on a column that does not exist.
ENTITY_SCOPED_DOCTYPES = (
    "Consolidation Group",
    "Ownership Period",
    # S2-T1: one entity's budget for a (cycle, layer, period).
    "Budget Entry",
    "Historical Equity Rate",
    "Trial Balance Submission",
)

#: Roles that see every entity. Without this an admin can lock themselves out
#: by assigning themselves a single entity.
BYPASS_ROLES = frozenset({"System Manager", "Administrator"})


#: Roles whose holders work on named entities only (F7, 12 Sep 2026). A user
#: holding one of these, and none of GROUP_ROLES, sees NO entity until given
#: one: an Entity Accountant not yet assigned must not see every entity's
#: trial balance. Everyone else keeps Frappe's "no assignment, no restriction".
ENTITY_ONLY_ROLES = frozenset({"Entity Accountant"})

#: Roles that work across the group. Holding one keeps the usual default.
GROUP_ROLES = frozenset({"EPM Admin", "EPM Analyst"})


def _bypasses(user, roles):
    return user == "Administrator" or bool(BYPASS_ROLES & set(roles or []))


def _entity_only(roles):
    roles = set(roles or [])
    return bool(ENTITY_ONLY_ROLES & roles) and not (GROUP_ROLES & roles)


def assigned_entities(user=None):
    """Entities named directly by this user's User Permissions.

    Does not expand the tree — see :func:`allowed_entity_codes`.
    """
    user = user or frappe.session.user
    entries = (frappe.permissions.get_user_permissions(user) or {}).get("Entity") or []
    return {e.get("doc") for e in entries if e.get("doc")}


def _restrict_by_default():
    """Opt-in deny-by-default, for sites that want it. Off unless set."""
    try:
        return bool(frappe.get_cached_value(
            "EPM Settings", "EPM Settings", "restrict_entities_by_default"))
    except Exception:
        # The field may not exist on an older site; absent means off.
        return False


def subtree_codes(codes):
    """Expand entity codes to include everything beneath them.

    "Responsible for EMEA" means EMEA and its entities, so an assignment to a
    roll-up node has to carry its descendants. Uses the nested set — the reason
    Entity is a tree rather than a flat list.
    """
    codes = {c for c in (codes or []) if c}
    if not codes:
        return set()

    bounds = frappe.get_all(
        "Entity", filters={"name": ["in", list(codes)]}, fields=["lft", "rgt"],
        limit_page_length=0,
    )
    if not bounds:
        # Assignments pointing at entities that no longer exist grant nothing,
        # rather than silently granting everything.
        return set()

    # One query, not one per assignment: a descendant sits inside its
    # ancestor's lft/rgt span, so the spans OR together.
    spans = " OR ".join(
        f"(`lft` >= {int(b.lft)} AND `rgt` <= {int(b.rgt)})"
        for b in bounds
        if b.lft is not None and b.rgt is not None
    )
    if not spans:
        return set(codes)

    rows = frappe.db.sql(f"SELECT `name` FROM `tabEntity` WHERE {spans}", as_dict=True)
    return set(codes) | {r.name for r in rows}


def allowed_entity_codes(user=None):
    """Entity codes this user may see, or ``None`` when unrestricted.

    ``None`` means no filtering at all. An empty set means the user may see
    nothing — which is a real answer, not an absent one, and callers must
    distinguish the two.
    """
    user = user or frappe.session.user
    roles = frappe.get_roles(user)
    if _bypasses(user, roles):
        return None

    assigned = assigned_entities(user)
    if not assigned:
        return set() if (_restrict_by_default() or _entity_only(roles)) else None

    return subtree_codes(assigned)


def _in_list_sql(codes):
    escaped = ", ".join(frappe.db.escape(c) for c in sorted(codes))
    return escaped


def _condition_for(field_expr, user):
    """SQL restricting ``field_expr`` to the user's entities, or "" for none."""
    allowed = allowed_entity_codes(user)
    if allowed is None:
        return ""
    if not allowed:
        # No entities: match nothing. Returning "" here would mean "no
        # restriction", which is the opposite of what an empty grant means.
        return "1=0"
    return f"({field_expr} IS NULL OR {field_expr} = '' OR {field_expr} IN ({_in_list_sql(allowed)}))"


def data_area_conditions(doctype, user):
    """permission_query_conditions for a doctype carrying ``data_area_id``.

    Rows with no entity (Consolidation Group's roll-up nodes) stay visible —
    they describe structure, not an entity's data, and hiding them would break
    the tree view for everyone who is scoped.
    """
    return _condition_for(f"`tab{doctype}`.`data_area_id`", user)


def _make_conditions(doctype):
    """Frappe calls permission_query_conditions with `user` only, and registers
    one entry per doctype — so each doctype needs its own bound function."""

    def conditions(user=None):
        return data_area_conditions(doctype, user)

    conditions.__name__ = _hook_name(doctype)
    conditions.__doc__ = f"permission_query_conditions for {doctype}."
    return conditions


def _hook_name(doctype):
    return doctype.lower().replace(" ", "_") + "_conditions"


# Bind one module-level function per entity-scoped doctype, so hooks.py can
# name them and there is no per-call doctype guessing.
for _dt in ENTITY_SCOPED_DOCTYPES:
    globals()[_hook_name(_dt)] = _make_conditions(_dt)
del _dt


def entity_conditions(user):
    """permission_query_conditions for Entity itself."""
    allowed = allowed_entity_codes(user)
    if allowed is None:
        return ""
    if not allowed:
        return "1=0"
    return f"(`tabEntity`.`name` IN ({_in_list_sql(allowed)}))"


def may_see_entity(code, user=None):
    allowed = allowed_entity_codes(user)
    return allowed is None or not code or code in allowed


def has_entity_permission(doc, user=None, permission_type=None):
    """has_permission hook: query conditions cover lists, not opening one doc."""
    code = getattr(doc, "data_area_id", None)
    return may_see_entity(code, user)


def has_entity_doc_permission(doc, user=None, permission_type=None):
    """has_permission hook for Entity itself."""
    return may_see_entity(getattr(doc, "name", None), user)


# Close Event (konsol#305 R01c, #305-W2-9). Its entity lives in `entity`, not
# `data_area_id`, so it is not in ENTITY_SCOPED_DOCTYPES. An event with a blank
# entity is group-level (rates, journals, IC balances) and stays visible; an
# event naming an entity follows the reader's scope. The trail endpoint scopes
# its own get_all; these cover REST and Desk reads.

def close_event_conditions(user=None):
    """permission_query_conditions for Close Event."""
    return _condition_for("`tabClose Event`.`entity`", user)


def has_close_event_permission(doc, user=None, permission_type=None):
    """has_permission hook for Close Event: opening one event."""
    return may_see_entity(getattr(doc, "entity", None), user)


# Cost Allocation Run (konsol#269, Deepak Pai, 5 Dec 2026, comment
# 7433815067): an Entity Accountant reads the runs of its own entities, so it
# can open the Cost Allocation Result report on them. Read alone would list
# every entity's runs: the run's entity lives in `entity` (fetched from the
# rule set, where it is required), not `data_area_id`, so it is scoped here
# the way Close Event is, not through ENTITY_SCOPED_DOCTYPES. The run's child
# tables (weights, accounts, driver accounts) are read through the parent and
# follow its scope.

def cost_allocation_run_conditions(user=None):
    """permission_query_conditions for Cost Allocation Run."""
    return _condition_for("`tabCost Allocation Run`.`entity`", user)


def has_cost_allocation_run_permission(doc, user=None, permission_type=None):
    """has_permission hook for Cost Allocation Run: opening one run."""
    return may_see_entity(getattr(doc, "entity", None), user)


def entity_read_scope(entity, allowed, wildcard=False):
    """The one entity-access rule for a read that goes straight to ClickHouse.

    Those reads never pass through Frappe's permission layer, so each of them
    asks this function: K.EPM flat and hierarchy (epm_value, epm_batch), the
    report and snapshot builders and budget write-back (through
    :func:`assert_entity_access`), and wildcard hierarchy reads
    (``hierarchy_query.batch_query_hierarchy``). konsol#158: before this there
    were three separately written checks.

    ``allowed`` is the reader's :func:`allowed_entity_codes`: None when
    unrestricted, else the set of codes they may see. The caller resolves it
    and passes it in, so a batch asks once rather than once per row; it has no
    default, because a forgotten argument must not mean "unrestricted".
    ``wildcard`` says the read names no entity (a hierarchy read with entity
    '', '*' or 'ALL'); flat reads have no wildcard.

    Returns ``(scope, error)``. ``error`` is None, or the message to refuse the
    read with. ``scope`` matters for a wildcard read only: the sorted codes the
    query must be limited to, or None for no limit. A single-entity read is
    limited by naming its entity, so its scope is always None.

    * Unrestricted reader: ``(None, None)`` for any entity and any wildcard.
    * A single entity: allowed if it is in ``allowed``, else refused with
      "Not permitted to access entity 'X'". A blank entity is not in
      ``allowed``: a restricted reader cannot read the rows that carry no
      entity (unlike :func:`may_see_entity`, where a blank ``data_area_id``
      marks a structural Frappe row).
    * A wildcard: limited to ``allowed``; refused when ``allowed`` is empty,
      so it reads nothing.
    """
    if allowed is None:
        return None, None
    if wildcard:
        if not allowed:
            return None, "Not permitted to access any entity"
        return sorted(allowed), None
    if entity in allowed:
        return None, None
    return None, f"Not permitted to access entity '{entity}'"


def assert_entity_access(code, user=None):
    """Raise PermissionError if the user may not read or write this entity's
    warehouse rows. :func:`entity_read_scope` for one named entity.

    Still needed alongside permission_query_conditions: those only constrain
    Frappe queries, and konsol's warehouse reads go straight to ClickHouse
    where Frappe's permission layer never runs.
    """
    _, error = entity_read_scope(code, allowed_entity_codes(user))
    if error:
        raise frappe.PermissionError(error)
