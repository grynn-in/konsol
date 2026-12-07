"""Ownership Period — the ONE place ownership lives.

PRD-9: effective date ranges for ownership changes
PRD-11: step acquisitions (acquisition_price, fair_value_adjustment, goodwill)
PRD-12: disposals (disposal_date, disposal_price)

F2: Consolidation Group no longer carries ownership_pct or consolidation_method.
A group's share of a subsidiary changes on a date, and a doctype field cannot say
when — so ownership was in two grains with no rule about which won, and the dbt
side invented one that read a genuine 0% as "unset".

A period is a **link** of the ownership graph (konsol#117, option A, Deepak Pai
7 Nov 2026): how much of the **owned node** ``(consolidation_group,
data_area_id)`` the **owner node** ``owner_node`` holds, from ``effective_date``
until ``end_date``. The owned node is the same pair that names a Consolidation
Group document, so a sub-group is ownable too — leave ``data_area_id`` blank for
a group node. The owner is any node of the same hierarchy: an entity node or a
pure group node ("the group as the notional holder"). Root nodes are 100% by
construction and take no period: nobody owns the top.

The owner is pre-filled with the owned node's tree parent when left blank. That
is the one default in the design: it is visible on the form, named in the
field's description, and refused when the parent is not a node. A node may
have several owners; the links into it over any one date sum to at most 100%.
The graph has no cycles: a link whose owned node already holds, directly or
through other links, its owner is refused naming the ring (design §3), until
a treasury-share rule is decided on konsol#117.
"""
import datetime

import frappe
from frappe.model.document import Document
from frappe.utils import getdate

from konsol.clickhouse import after_commit_once, sync_doctype_after_commit
from konsol.consolidation_policy_model import LABELS, required_accounts
from konsol.fiscal_structure_model import MAX_DATE, MIN_DATE
from konsol.ownership_graph_model import end_is_exit, exit_and_return_in_one_period, ownership_edges, path_between, reentry_after_exit
from konsol.period_status import assert_open_between, first_period_affected

# ClickHouse's Date type holds 1970-01-01 .. 2149-06-06 and CLAMPS anything
# outside it without complaining, so a period dated 1900 or 9999 would say one
# thing in Frappe and another in the warehouse. A blank end_date is the normal
# "still open" case and is written as the column's own default; an explicit date
# has to be representable. The range is fiscal_structure_model's, the one
# definition the Consolidation Method Declaration rules read too (PR #449
# review, finding 7).
_CH_DATE_MIN = MIN_DATE.isoformat()
_CH_DATE_MAX = MAX_DATE.isoformat()
_OPEN_ENDED = _CH_DATE_MAX

# data_area_id is a Link, and a blank Link is stored as NULL — so {"data_area_id":
# ""} matches nothing and every lookup below would silently miss every group
# node. ["is", "not set"] renders as `IS NULL OR = ''` and matches both
# spellings (the same trap that made Dimension Mapping's uniqueness guard inert,
# konsol #112).
_BLANK = ["is", "not set"]

#: The deal figures (konsolidat#198). They are filled by the Business
#: Combination that opens a period or the Business Disposal that closes it,
#: under ``frappe.flags.from_business_combination``; typed here they would be a
#: second, unreviewed source for the same numbers.
DEAL_DATE_FIELDS = ("acquisition_date", "disposal_date")
DEAL_AMOUNT_FIELDS = ("is_first_acquisition", "acquisition_price", "fair_value_adjustment",
                      "is_disposal", "disposal_price")
DEAL_FIELDS = DEAL_DATE_FIELDS + DEAL_AMOUNT_FIELDS


def _deal_value(field, value):
    """Compared normalised: the saved document comes from the database (ints,
    floats, date objects, NULL as None) while the form posts strings and "",
    and "0" versus 0, or "" versus None, is not a change."""
    if value in (None, ""):
        return None if field in DEAL_DATE_FIELDS else 0.0
    if field in DEAL_DATE_FIELDS:
        return getdate(value)
    return float(value)


def queue_build_request(doc, method, scope):
    """konsol#552 K7: hooks.py requests the mapped "consolidation" build on
    submit and cancel; the budget's ownership-exit layer is in the scenarios
    domain, so the controller requests that too, through the same call EPM
    Fiscal Year's status move uses (queue_consolidation_build with a scope: a
    job after the commit, its job_id carrying the scope, a Build Approval
    debounced per scope, so neither request swallows the other). No field is
    allow_on_submit, so submit and cancel are the only changes after
    submission. Imported here: tasks.py imports the Airbyte client."""
    from konsol.tasks import queue_consolidation_build

    queue_consolidation_build(doc, method, scope=scope)


def _pct(value):
    """A percentage as typed: 80 for 80.0, 10.5 for 10.5."""
    return f"{float(value or 0):g}"


def _regular_period_of(date):
    """The code ("FY2026 P3") of the declared Regular period holding
    ``date``, or None: the periods the warehouse judges ownership by."""
    if date is None:
        return None
    rows = frappe.db.sql(
        "SELECT y.fiscal_year, p.fiscal_period FROM `tabEPM Fiscal Year Period` p "
        "JOIN `tabEPM Fiscal Year` y ON y.name = p.parent "
        "WHERE p.parentfield = 'periods' AND p.period_type = 'Regular' "
        "AND p.start_date <= %s AND p.end_date >= %s ORDER BY p.start_date LIMIT 1",
        (date, date))
    return f"FY{rows[0][0]} P{rows[0][1]}" if rows else None


def _period_start_containing(date):
    """The first day of the declared Regular period holding ``date``, or None."""
    rows = frappe.db.sql(
        "SELECT p.start_date FROM `tabEPM Fiscal Year Period` p "
        "JOIN `tabEPM Fiscal Year` y ON y.name = p.parent "
        "WHERE p.parentfield = 'periods' AND p.period_type = 'Regular' "
        "AND p.start_date <= %s AND p.end_date >= %s ORDER BY p.start_date LIMIT 1",
        (date, date))
    return getdate(rows[0][0]) if rows else None


def _date_or_none(value):
    """A blank end date is "open-ended", never today (``getdate(None)`` is today)."""
    return getdate(value) if value not in (None, "") else None


def owner_fields(owner):
    """The three columns derived from an owner node (``consolidation_group``,
    ``data_area_id``): its group, its entity code (None for a group node) and
    the label the autoname and the refusal sentences use, the entity code else
    the group code. One place, pure: ``_resolve_owner`` derives them on every
    save and the ``add_owner_to_ownership_periods`` patch derives them for
    every period written before the owner existed (#117 pair 1, design §9).
    ``owner`` is a row as ``frappe.db.get_value(as_dict=True)`` or
    ``frappe.get_all`` hands it back (attribute read), or None when
    ``owner_node`` names no node: then all three are blank."""
    if not owner:
        return {"owner_group": None, "owner_data_area_id": None, "owner_label": None}
    entity = owner.data_area_id or None
    return {
        "owner_group": owner.consolidation_group,
        "owner_data_area_id": entity,
        "owner_label": entity or owner.consolidation_group,
    }


#: The four columns every node read below asks for.
_NODE_FIELDS = ["name", "consolidation_group", "data_area_id", "parent_consolidation_group"]


def node_by_name(name):
    """The Consolidation Group node ``name`` names, as a row with
    ``_NODE_FIELDS``, or None (a blank name is None too)."""
    if not name:
        return None
    return frappe.db.get_value("Consolidation Group", name, _NODE_FIELDS, as_dict=True)


def node_by_key(group, entity):
    """The Consolidation Group node ``(group, entity)`` names — the entity's
    node in that group, or the group's own node when ``entity`` is blank — as
    a row with ``_NODE_FIELDS``, or None. The one node-by-key read: this
    doctype's ``_node``, the cycle walk, the Business Combination's acquired
    node and the Business Disposal's disposed node all go through it (PR #449
    review, findings 8 and 9)."""
    return frappe.db.get_value(
        "Consolidation Group",
        {"consolidation_group": group, "data_area_id": entity or _BLANK},
        _NODE_FIELDS, as_dict=True,
    )


def node_root(node):
    """The name of the root of the hierarchy ``node`` sits in, by walking
    tree parents (a NestedSet has no cycles; the live tree is six deep at
    most)."""
    seen = set()
    while node.parent_consolidation_group and node.name not in seen:
        seen.add(node.name)
        parent = node_by_name(node.parent_consolidation_group)
        if parent is None:
            break
        node = parent
    return node.name


def owner_refusal(owner_node, owned, owned_label, field="Owner Node"):
    """§1 refusal 1 (#117) as one sentence, or None when ``owner_node`` may
    own ``owned``: the owner is a node, is not the owned node, and sits under
    the same root. One helper for every document that names an owner of a
    node: this doctype's ``_validate_owner`` (``field`` "Owner Node"), the
    Business Combination's Acquirer Node and the Business Disposal's Disposer
    Node, which throw the sentence in their own name. ``owned`` is the owned
    node's row (``_NODE_FIELDS``) or None when it does not exist yet (a deal
    drafted before the tree has the node): then only the owner's existence
    can be checked; ``owned_label`` names the owned node in the sentence
    (its entity code, else its group code). A blank owner is the mandatory
    check's to refuse, not this helper's."""
    owner = node_by_name(owner_node)
    if owner is None:
        return f"{field} {owner_node} is not a Consolidation Group node."
    if owned is None:
        return None
    if owner.name == owned.name:
        return (f"`{owned_label}` cannot own itself: {field} {owner.name} is the owned node. "
                f"Name the node that holds the share.")
    owner_root, owned_root = node_root(owner), node_root(owned)
    if owner_root != owned_root:
        return (f"{field} {owner.name} is under root {owner_root}, not under {owned_root} "
                f"like `{owned_label}`: an owner is a node of the same hierarchy as the node "
                f"it owns.")
    return None


def _resync_closure():
    """Rebuild the link closure (``epm_staging.consolidation_ancestry``) and
    the flat hierarchy after a link is submitted or cancelled.

    The closure is built from the LINKS (konsol#117 pair 1), but only the
    group's own ``on_update`` queued the rebuild: a link submitted after the
    tree existed left every path on the tree parent, so an owner that is
    another entity (Mini Holding AG owning its subsidiaries on demo-ext-simple,
    8 Nov 2026) resolved to 0% / method ``none`` and
    ``assert_ownership_chain_complete`` stopped the build until
    ``reconcile_all`` ran by hand. Same dedupe key as the group's registration
    (``consolidation_hierarchy``), so a transaction that touches both queues
    one rebuild. The group controller is imported here, when the callback
    runs after the commit, so this module never imports the tree controller
    at load (the stub harnesses load it alone)."""
    from konsol.consolidation.doctype.consolidation_group.consolidation_group import ConsolidationGroup
    ConsolidationGroup.resync_staging()


class OwnershipPeriod(Document):
    CH_TABLE = "epm_staging.ownership_periods"
    CH_FIELD_MAP = {
        "consolidation_group": "consolidation_group",
        "data_area_id": "data_area_id",
        # #117 pair 1: the owner node's group and entity code, resolved from
        # owner_node on every save (``_resolve_owner``). The columns are task
        # C's DDL (fixed names, ``tasks-117-pair1.md``); until it lands a sync
        # fails on the missing columns and the live table is left as it was.
        "owner_group": "owner_group",
        "owner_data_area_id": "owner_data_area_id",
        "effective_date": "effective_date",
        "end_date": "end_date",
        "ownership_pct": "ownership_pct",
        "consolidation_method": "consolidation_method",
        "acquisition_date": "acquisition_date",
        "is_first_acquisition": "is_first_acquisition",
        "acquisition_price": "acquisition_price",
        "fair_value_adjustment": "fair_value_adjustment",
        "disposal_date": "disposal_date",
        "disposal_price": "disposal_price",
        "is_disposal": "is_disposal",
    }

    def before_insert(self):
        """Frappe v16 names a document after ``before_insert`` and before
        ``validate``, so the owner (and ``owner_label``, which ``autoname``
        reads) is resolved here first."""
        self._resolve_owner()

    def autoname(self):
        """``OP-{owner}-{owned}-{effective_date}``: the owner's label, then the
        owned node's (its entity code, else its group code). Run by Frappe for
        a NEW row only; the 329 names written before the owner existed stay
        (design §1). A ``format:`` autoname on ``data_area_id`` dropped a
        sub-group's code, so two sub-group periods from one owner and date
        collided (PR #449 review, finding 3).

        The date is written as ISO whatever shape it was posted in (a
        ``dd-mm-yyyy`` or a datetime gave a differently shaped name for the
        same link and date, so the collision guard did not hold), and a
        period whose owner has no label is refused by sentence, never named
        ``OP-None-…`` (PR #459 re-review, finding F)."""
        if not self.owner_label:
            self._resolve_owner()
        if not self.owner_label:
            why = (f"Owner Node {self.owner_node} is not a Consolidation Group node" if self.owner_node
                   else f"it has no Owner Node and `{self._owned_label()}` has no tree parent to pre-fill one from")
            frappe.throw(f"Cannot name this Ownership Period: {why}, so there is no owner label to "
                         f"name it by. Choose the node that holds the share.")
        if not self.effective_date:
            frappe.throw("Cannot name this Ownership Period without its Effective Date.")
        self.name = f"OP-{self.owner_label}-{self._owned_label()}-{getdate(self.effective_date).isoformat()}"

    def before_validate(self):
        """On every save: a cleared owner is pre-filled again, and the derived
        fields follow an edited owner."""
        self._resolve_owner()

    def validate(self):
        self._validate_deal_fields_untouched()
        self._validate_node_exists()
        self._validate_owner()
        self._validate_no_cycle()
        self._validate_pct_range()
        self._validate_dates_representable()
        self._check_no_gaps_or_overlaps()
        self._check_total_issued()
        self._validate_exit_account()

    def before_submit(self):
        self._validate_reentry()

    def _validate_reentry(self):
        """konsolidat#335 F4: a live period that starts after the entity left
        the group (an exit, or a full disposal) is an acquisition (IFRS 3);
        nothing else brings its balances back. Refuse it unless a submitted
        Business Combination of the entity is dated on its start. A group
        node holds no entity and is not checked. The rule is
        ``ownership_graph_model.reentry_after_exit``."""
        start = _date_or_none(self.get("effective_date"))
        entity = self.get("data_area_id") or None
        if start is None or not entity:
            return
        others = frappe.get_all(
            "Ownership Period",
            filters={"consolidation_group": self.consolidation_group, "data_area_id": entity,
                     "docstatus": 1, "name": ["!=", self.get("name") or ""]},
            fields=["effective_date", "end_date", "consolidation_method", "is_disposal"])
        disposals = frappe.get_all(
            "Business Disposal",
            filters={"consolidation_group": self.consolidation_group, "disposed_entity": entity, "docstatus": 1},
            fields=["disposal_date", "retained_interest_pct"])
        deals = frappe.get_all(
            "Business Combination",
            filters={"consolidation_group": self.consolidation_group, "acquired_entity": entity, "docstatus": 1},
            fields=["acquisition_date"])
        new = {"effective_date": start, "consolidation_method": self.get("consolidation_method")}
        rows = [{"effective_date": _date_or_none(r.effective_date), "end_date": _date_or_none(r.end_date),
                 "consolidation_method": r.consolidation_method, "is_disposal": getattr(r, "is_disposal", 0)}
                for r in others]
        sales = [{"disposal_date": _date_or_none(r.disposal_date), "retained_interest_pct": r.retained_interest_pct}
                 for r in disposals]
        same = exit_and_return_in_one_period(new, rows, sales, _regular_period_of)
        if same is not None:
            end, code = same
            frappe.throw(
                f"Ownership of `{self._owned_label()}` ends on {end.isoformat()} and starts again on "
                f"{start.isoformat()} inside the same period {code}; the warehouse consolidates by period, "
                f"so it sees no exit. Either make the new period continuous (start "
                f"{(end + datetime.timedelta(days=1)).isoformat()}, a successor) or start it in a later "
                f"period with a Business Combination.")
        found = reentry_after_exit(new, rows, sales, [_date_or_none(r.acquisition_date) for r in deals])
        if found is None:
            return
        left, is_exit = found
        how = "without a Business Disposal" if is_exit else "through a Business Disposal"
        frappe.throw(
            f"`{self._owned_label()}` left the group on {left.isoformat()} {how}; "
            f"re-entering it on {start.isoformat()} is an acquisition and needs a Business Combination "
            f"dated {start.isoformat()}. Record the Business Combination (it creates this period), "
            f"then submit.")

    def _validate_exit_account(self):
        """konsolidat#335: a link whose end takes its node out of the group
        derecognises what it carried, and the balance lands on the root's
        exit account. Refuse the end until the root declares it. Whether the
        end is an exit is ``ownership_graph_model.end_is_exit``, the rule the
        warehouse posts the exit journal on (review F6): read from the node's
        other submitted periods and the entity's submitted Business
        Disposals, never from ``supersedes``. The successor path end-dates
        its predecessor with db_set and never reaches validate.

        konsol asks for the exit account on EVERY exit because it
        cannot see carried balances (they live in the warehouse); the
        warehouse requires the account only when balances are carried
        (konsolidat#358, X12). An exit refused here may post nothing there."""
        end = _date_or_none(self.get("end_date"))
        if end is None:
            return
        entity = self.get("data_area_id") or None
        others = frappe.get_all(
            "Ownership Period",
            filters={"consolidation_group": self.consolidation_group, "data_area_id": entity or _BLANK,
                     "docstatus": 1, "name": ["!=", self.get("name") or ""]},
            fields=["effective_date", "end_date", "consolidation_method"])
        # a sub-group's sale is no sale of the entities under it (the
        # warehouse matches the disposed entity), so a group node has none
        disposals = frappe.get_all(
            "Business Disposal",
            filters={"consolidation_group": self.consolidation_group, "disposed_entity": entity,
                     "docstatus": 1},
            fields=["disposal_date", "retained_interest_pct"]) if entity else []
        link = {"end_date": end, "consolidation_method": self.get("consolidation_method"),
                "is_disposal": self.get("is_disposal")}
        others = [{"effective_date": _date_or_none(r.effective_date), "end_date": _date_or_none(r.end_date),
                   "consolidation_method": r.consolidation_method} for r in others]
        disposals = [{"disposal_date": _date_or_none(r.disposal_date),
                      "retained_interest_pct": r.retained_interest_pct} for r in disposals]
        if not end_is_exit(link, others, disposals):
            return
        node = self._node()
        root = node_root(node) if node else self.consolidation_group
        fields = required_accounts(None, {"kind": "exit"})
        declared = frappe.db.get_value("Consolidation Group", root, ["consolidation_group", *fields], as_dict=True)
        for field in fields:
            if not getattr(declared, field, None):
                frappe.throw(
                    f"{LABELS[field]} is not declared on the group root '{getattr(declared, "consolidation_group", None) or root}'. "
                    f"`{self._owned_label()}` leaves the group on {end.isoformat()} without a Business Disposal: "
                    f"no other submitted period holds it the next day, and the derecognised balance needs "
                    f"that account. Declare it on the Consolidation Group root, then save again."
                )

    def before_cancel(self):
        """Cancel only while every period this ownership covers is open (#136):
        the span is ``cancel_span()``, one rule shared with the deal documents
        that undo a period in their own name."""
        start, end, exclusive = self.cancel_span()
        assert_open_between(start, end, action="cancel an ownership period", end_exclusive=exclusive)

    def cancel_span(self):
        """The declared periods a cancel of this period changes, as
        ``(start, end_or_None, end_exclusive)`` for ``assert_open_between``:
        from the first period its effective date affects until its end date
        or the next submitted period on the same (owner, owned) edge,
        whichever comes first (the warehouse takes the latest effective_date
        <= the period per link, so from the first declared period on or after
        the next period's start this one is no longer read — that bound is
        exclusive), and open-ended with neither.

        One rule, computed here: a Business Combination cancelling or
        clearing the period it started gates the same span with its own
        sentence (PR #202 third review, finding 2). Two spans disagreed
        before — the deal's ran to "today" for an open-ended period, so a
        closed period after today passed its gate and was refused by this
        one, in the wrong document's words.
        """
        next_start = frappe.db.get_value(
            "Ownership Period",
            {"consolidation_group": self.consolidation_group, "data_area_id": self.data_area_id,
             "owner_node": self.owner_node,
             "docstatus": 1, "effective_date": [">", self.effective_date], "name": ["!=", self.name]},
            "effective_date", order_by="effective_date asc")
        end, exclusive = getdate(self.end_date) if self.end_date else None, False
        if next_start:
            next_first = first_period_affected(next_start)
            if next_first is not None and (end is None or end >= next_first):
                end, exclusive = next_first, True
        return getdate(self.effective_date), end, exclusive

    def on_submit(self):
        self._end_predecessor()
        sync_doctype_after_commit(self.doctype, self.CH_TABLE, self.CH_FIELD_MAP)
        after_commit_once(("consolidation_hierarchy",), _resync_closure)
        queue_build_request(self, "on_submit", scope="scenarios")

    def on_cancel(self):
        self._restore_predecessor()
        sync_doctype_after_commit(self.doctype, self.CH_TABLE, self.CH_FIELD_MAP)
        after_commit_once(("consolidation_hierarchy",), _resync_closure)
        queue_build_request(self, "on_cancel", scope="scenarios")

    # -- ownership change (#305-Q1-1, Deepak Pai 7 Oct 2026) -------------------
    #
    # Approving a change end-dates the period it supersedes to the change's
    # effective_date - 1 day; a cancel restores the end date the draft stored
    # (``superseded_end_date``, blank = open-ended). Rejected: Q1-2 (cancel and
    # amend the current period) and Q1-3 (changes only through a Business
    # Combination / Disposal). The predecessor's end date is written with
    # ``db_set`` and re-synced after the commit; the deal-field guard is not
    # involved (end_date is not a deal field).

    def _end_predecessor(self):
        name = self.get("supersedes")
        if not name:
            return
        predecessor = frappe.get_doc("Ownership Period", name, for_update=True)
        stored, now = _date_or_none(self.get("superseded_end_date")), _date_or_none(predecessor.get("end_date"))
        if stored != now:
            frappe.throw(
                f"{name} changed since this change was drafted: its end date is now "
                f"{now or 'open'}, the draft recorded {stored or 'open'}. Delete this draft "
                f"and record the change again from the current ownership."
            )
        self._write_predecessor_end(predecessor, getdate(self.effective_date) - datetime.timedelta(days=1))

    def _restore_predecessor(self):
        name = self.get("supersedes")
        if not name or not frappe.db.exists("Ownership Period", name):
            # nothing superseded, or the predecessor was deleted since: no end to give back
            return
        predecessor = frappe.get_doc("Ownership Period", name, for_update=True)
        if int(predecessor.get("docstatus") or 0) == 2:
            # cancelled since (review S16): it is the audit trail, never written again
            return
        restored = _date_or_none(self.get("superseded_end_date"))
        start, end = getdate(predecessor.effective_date), restored or getdate(_OPEN_ENDED)
        later = [
            op for op in frappe.get_all(
                self.doctype,
                filters={"consolidation_group": self.consolidation_group,
                         "data_area_id": self.data_area_id or _BLANK,
                         "owner_node": self.owner_node, "docstatus": 1,
                         "name": ["!=", self.name]},
                fields=["name", "effective_date"], limit_page_length=0)
            if op.name != name and start < getdate(op.effective_date) <= end
        ]
        if later:
            frappe.throw(
                f"Cancelling this change gives {name} back its end date ({restored or 'open'}), "
                f"which would overlap " + ", ".join(sorted(op.name for op in later))
                + ". Cancel the later period(s) first."
            )
        self._write_predecessor_end(predecessor, restored)

    def _write_predecessor_end(self, predecessor, end_date):
        predecessor.db_set("end_date", end_date)
        sync_doctype_after_commit(self.doctype, self.CH_TABLE, self.CH_FIELD_MAP)

    # -- End holding (konsol#762, option A) -------------------------------------
    #
    # Chosen under the standing rule, NOT by the product owner: an "End holding"
    # action that end-dates a submitted period (the later exit of a retained
    # associate, a bare subsidiary link). Rejected on the issue: B (Business
    # Disposal of an associate, comes with konsolidat#436), C (a 0% successor
    # means "held no more"), D (message only). The proceeds of a sale are not
    # recorded here: the exit derecognises the carrying amount with no proceeds.

    def end_holding(self, end_date, reason):
        """End this submitted period on ``end_date`` (``db_set``, never a save
        of a submitted document), sync the warehouse and request the build
        after the commit, and record who/when/old end/new end/why as a Comment.
        No commit here: the request commits."""
        reason = (reason or "").strip()
        new_end = _date_or_none(end_date)
        if new_end is None:
            frappe.throw("End Date is required.")
        if not reason:
            frappe.throw("A reason is required: say why this holding ends.")
        if int(self.get("docstatus") or 0) != 1:
            frappe.throw(f"Only a submitted Ownership Period can be ended; {self.name} is not submitted.")
        old_end = _date_or_none(self.get("end_date"))
        if old_end is not None:
            # only an open-ended period: shortening a dated one could open a gap before a successor
            # that starts the day after its old end, or move the exit of the deal or change that ended it
            frappe.throw(
                f"{self.name} already ends on {old_end.isoformat()}. End holding ends an open-ended "
                f"period only; to change a dated end, cancel and amend what set it.")
        if new_end < getdate(self.effective_date):
            frappe.throw(
                f"End Date {new_end.isoformat()} is before the period's Effective Date "
                f"{getdate(self.effective_date).isoformat()}.")
        # the span the shortening changes: from the period holding the new end
        # (the exit lands there) to the old end, or every later period
        assert_open_between(_period_start_containing(new_end) or new_end, None, action="end a holding")
        # a locking read of the node's other submitted periods: REPEATABLE READ
        # would miss one committed since this transaction's first read
        later = frappe.db.sql(
            "SELECT `name`, `effective_date` FROM `tabOwnership Period` "
            "WHERE `consolidation_group` = %s AND IFNULL(`data_area_id`, '') = %s AND `owner_node` = %s "
            "AND `docstatus` = 1 AND `name` != %s AND `effective_date` > %s AND `effective_date` <= %s "
            "ORDER BY `effective_date` FOR UPDATE",
            (self.consolidation_group, self.data_area_id or "", self.owner_node, self.name,
             new_end, getdate(_OPEN_ENDED)), as_dict=True)
        if later:
            frappe.throw(
                f"{', '.join(op.name for op in later)} starts after {new_end.isoformat()} on the same node. "
                f"Ending {self.name} on {new_end.isoformat()} would leave a gap before it. "
                f"Cancel or end the later period(s) first.")
        self.db_set("end_date", new_end)
        sync_doctype_after_commit(self.doctype, self.CH_TABLE, self.CH_FIELD_MAP)
        after_commit_once(("consolidation_hierarchy",), _resync_closure)
        # db_set fires no doc_events hook, so the consolidation build that the hooks.py trigger
        # gives a submit (the exit journal) is requested here, with the scenarios one on_submit asks for
        queue_build_request(self, "end_holding", scope="consolidation")
        queue_build_request(self, "end_holding", scope="scenarios")
        self.add_comment(
            "Info",
            f"Holding ended by {frappe.session.user} at {frappe.utils.now()}: end date "
            f"{old_end.isoformat() if old_end else 'open'} to {new_end.isoformat()}. Reason: {reason}")

    def after_delete(self):
        """after_delete, not on_trash: on_trash runs before the row is gone, so
        the full-table re-send put it straight back (#120)."""
        sync_doctype_after_commit(self.doctype, self.CH_TABLE, self.CH_FIELD_MAP)

    # -- validation ---------------------------------------------------------

    def _validate_deal_fields_untouched(self):
        """The deal fields belong to the deal documents (konsolidat#198 P8).

        A Business Combination computes the price and the fair value
        adjustments from declared consideration and acquired balances, under
        approval; a Business Disposal does the same for the disposal. Those
        documents write the figures onto this period under
        ``frappe.flags.from_business_combination`` (create, update-and-submit,
        or ``db_set`` on a submitted period — and the reset to blanks when a
        disposal is cancelled). A patch (``frappe.flags.in_patch``) carries old
        rows across. Any other change to them is refused: a new period may not
        carry deal figures, and a saved one may not have them edited.
        """
        if frappe.flags.from_business_combination or frappe.flags.in_patch:
            return
        before = self.get_doc_before_save()
        changed = [
            field for field in DEAL_FIELDS
            if _deal_value(field, self.get(field))
            != _deal_value(field, before.get(field) if before is not None else None)
        ]
        if changed:
            frappe.throw(
                "Record the acquisition as a Business Combination (or the disposal as a Business Disposal); these fields are filled from it."
            )

    def _node(self):
        """The owned Consolidation Group node, as a ``_NODE_FIELDS`` row (the
        row ``owner_refusal`` documents), or None."""
        return node_by_key(self.consolidation_group, self.data_area_id)

    def _validate_node_exists(self):
        """A period must describe a real node, and not a root.

        Ownership is now the only grain, so a period naming a node that does not
        exist is silently ignored by every consumer — the failure mode this
        doctype exists to remove. A root node has no parent to own it; its
        chain share is 100% by construction and a period on it would never be
        read by anything (see ConsolidationGroup.build_rows: a chain holds only
        the nodes strictly BELOW the ancestor).
        """
        node = self._node()
        if not node:
            where = f"entity '{self.data_area_id}'" if self.data_area_id else "the group node"
            frappe.throw(
                f"No Consolidation Group node '{self.consolidation_group}' / "
                f"{where}. Create the node first — an Ownership Period for a "
                f"node that does not exist is read by nothing."
            )
        if not node.parent_consolidation_group:
            frappe.throw(
                f"'{self.consolidation_group}' is a root group: nobody owns the "
                f"top of a hierarchy, so it is 100% by construction and an "
                f"Ownership Period on it would never be applied."
            )

    # -- the owner (#117 pair 1) ---------------------------------------------

    def _owner(self):
        """The Consolidation Group node ``owner_node`` names, or None."""
        return node_by_name(self.owner_node)

    def _resolve_owner(self):
        """Pre-fill a blank owner with the owned node's tree parent (the one
        default, named on the field), then derive ``owner_group``,
        ``owner_data_area_id`` and ``owner_label`` from the owner node.

        Runs in ``before_insert`` (v16 names the document right after it, and
        the autoname reads ``owner_label``) and in ``before_validate`` (so an
        edited owner never leaves a stale label or warehouse column). An owner
        that names no node leaves the three blank; ``_validate_owner`` refuses
        it by name.
        """
        if not self.owner_node:
            node = self._node()
            if node and node.parent_consolidation_group:
                self.owner_node = node.parent_consolidation_group
        for field, value in owner_fields(self._owner()).items():
            setattr(self, field, value)

    def _owned_label(self):
        """How the owned node is named in a sentence: its entity code, else
        its group code (as ``owner_label`` does for the owner)."""
        return self.data_area_id or self.consolidation_group

    def _validate_owner(self):
        """§1 refusal 1, by ``owner_refusal`` (one helper, shared with the
        deals): the owner is a node, is not the owned node, and sits under
        the same root. A blank owner is the mandatory check's to refuse
        (after ``_resolve_owner`` found no parent to pre-fill it with)."""
        if not self.owner_node:
            return
        sentence = owner_refusal(self.owner_node, self._node(), self._owned_label())
        if sentence:
            frappe.throw(sentence)

    # -- no cycles (#117 pair 1, design §3) ------------------------------------

    #: The second sentence of the cycle refusal, one place.
    CYCLE_TAIL = "Cross-holdings are refused until a treasury-share rule is decided (konsol#117)."

    def _validate_no_cycle(self):
        """§1 refusal 3: this link may not close a ring.

        From the OWNED node, follow the outgoing edges and refuse when the
        OWNER node is reached, naming every node on the path owner → owned →
        … → owner. The self-link is the one-node case and ``_validate_owner``
        has already refused it.

        The edges are ``ownership_graph_model.ownership_edges`` — the ONE
        rule ``ConsolidationGroup.build_rows`` reads too (PR #459 re-review,
        finding A), fed the submitted links plus this document's own edge, so
        a ring the reconcile would raise OwnershipCycle on is exactly the
        ring refused here: a node a submitted link names (owner set and a
        node) is owned by that owner, any other node by its tree parent
        (finding B: a submitted row with a blank or dangling owner is not a
        link, and the tree edge stands). The other non-cancelled DRAFTS are
        tentative edges: walked, so a ring through a draft is refused before
        it is submitted (undated: a link that ended years ago still closes
        the ring), but never standing in for a tree edge, since a draft may
        still be deleted. The build-time backstop is ``build_rows`` (a
        repeated node on a path raises) and dbt's
        ``assert_ownership_paths_acyclic``.

        Two links saved concurrently could each pass the walk under REPEATABLE
        READ: a plain read in a transaction reads the snapshot its first read
        established, so it can miss a link committed since (CLAUDE.md). The
        check first takes the serialising lock the group uses for its
        difference account (Ownership Period's ``tabDocType`` row FOR UPDATE,
        the pattern at consolidation_group.py:183), so the second save waits
        for the first to commit, then reads every non-cancelled link ONCE with
        a locking read, which sees the latest committed rows — never per
        visited node, never a second lock over the submitted rows (finding
        C). The nodes are read once, plainly: the walk's race is over the
        links; a concurrent tree edit is the group controller's to guard, and
        a locking read of every node would contend with its NestedSet writes.
        Lock order is the same everywhere a period is written (the deals
        insert or submit a period, whose validate takes this lock, before
        they touch another period's row), so the whole-table read cannot
        deadlock with them.
        """
        if not self.owner_node:
            return
        owner, owned = self._owner(), self._node()
        if owner is None or owned is None or owner.name == owned.name:
            return   # refused by name already (``_validate_node_exists``, ``_validate_owner``)
        frappe.db.sql("SELECT `name` FROM `tabDocType` WHERE `name` = %s FOR UPDATE",
                      ("Ownership Period",))
        links = self._other_links_for_update()
        nodes = frappe.get_all("Consolidation Group", fields=_NODE_FIELDS,
                               limit_page_length=0, order_by="name asc")
        own = {"owner_node": owner.name, "consolidation_group": self.consolidation_group,
               "data_area_id": self.data_area_id}
        edges = ownership_edges(
            nodes,
            [link for link in links if int(link.docstatus or 0) == 1] + [own],
            tentative=[link for link in links if int(link.docstatus or 0) != 1],
        )
        trail = path_between(edges, owned.name, owner.name)
        if trail is None:
            return
        by_name = {node.name: node for node in nodes}
        ring = [owner.data_area_id or owner.consolidation_group, self._owned_label()] + [
            by_name[name].data_area_id or by_name[name].consolidation_group for name in trail]
        frappe.throw(
            "This link would close a cycle: " + " → ".join(f"`{label}`" for label in ring)
            + ". " + self.CYCLE_TAIL
        )

    def _other_links_for_update(self):
        """Every non-cancelled Ownership Period but this document's own
        stored row, as link rows (owned node, owner, docstatus), read FOR
        UPDATE: one statement per validate."""
        query = ("SELECT `name`, `consolidation_group`, `data_area_id`, `owner_node`, `docstatus` "
                 "FROM `tabOwnership Period` WHERE `docstatus` != 2")
        values = []
        if self.name:
            query += " AND `name` != %s"
            values.append(self.name)
        return frappe.db.sql(query + " FOR UPDATE", tuple(values), as_dict=True)

    def _validate_pct_range(self):
        if self.ownership_pct is None or not (0 <= float(self.ownership_pct) <= 100):
            frappe.throw(
                f"ownership_pct must be between 0 and 100 (got {self.ownership_pct}). "
                f"0 is allowed and means 0 — it is not a way to say 'unknown'."
            )

    #: the old doctype default for "open ended", which ClickHouse cannot hold
    _LEGACY_OPEN = "9999-12-31"

    def _validate_dates_representable(self):
        """Refuse a date ClickHouse would silently clamp.

        Every date on this doctype is synced into a ClickHouse Date column, whose
        range is 1970-01-01 .. 2149-06-06. Outside it the value is clamped with
        no error, so the document and the warehouse quietly disagree — and an
        ownership period is exactly where that matters.
        """
        # end_date used to default to 9999-12-31 as a way of saying "open".
        # Blank says the same thing and is representable, so translate the old
        # sentinel rather than rejecting every row written before F2. Any OTHER
        # out-of-range date is a mistake and is refused.
        if self.end_date and str(self.end_date).startswith(self._LEGACY_OPEN):
            self.end_date = None

        lo, hi = getdate(_CH_DATE_MIN), getdate(_CH_DATE_MAX)
        for field in ("effective_date", "end_date", "acquisition_date", "disposal_date"):
            value = self.get(field)
            if not value:
                continue
            if not (lo <= getdate(value) <= hi):
                frappe.throw(
                    f"{field} {value} is outside the range the warehouse can "
                    f"store ({_CH_DATE_MIN} to {_CH_DATE_MAX}); it would be "
                    f"silently clamped. Use a date inside that range — "
                    f"{_CH_DATE_MIN} means 'as long as there has been data' and "
                    f"a blank end_date means 'still open'."
                )

    def _check_no_gaps_or_overlaps(self):
        """PRD-9: no two live periods may cover the same date for one link.

        The link is the (owner, owned) edge (#117 pair 1): two owners may hold
        one node over the same dates, those are two links; one owner twice is
        an overlap. Load-bearing since F2: two overlapping periods of one link
        would both match the ASOF lookup and fan every fact row out. Dates are
        normalised with getdate() on both sides — frappe.get_all returns date
        objects while the document's own field is a string, and comparing the
        two raises.
        """
        if not self.effective_date:
            return
        start = getdate(self.effective_date)
        end = getdate(self.end_date or _OPEN_ENDED)
        if end < start:
            frappe.throw(
                f"end_date {self.end_date} is before effective_date {self.effective_date}."
            )
        others = frappe.get_all(
            self.doctype,
            filters={
                "consolidation_group": self.consolidation_group,
                "data_area_id": self.data_area_id or _BLANK,
                "owner_node": self.owner_node,
                "name": ["!=", self.name],
                "docstatus": ["!=", 2],
            },
            fields=["name", "effective_date", "end_date", "docstatus"],
            limit_page_length=0,
            order_by="modified desc",
        )
        supersedes = self.get("supersedes")
        # #305-Q1-1: the period this change supersedes is exempt ONLY when it is
        # submitted, belongs to this link (``others`` holds only this edge's
        # periods), starts before this change and covers its first day — the
        # period approval ends at effective_date - 1. Anything else it names
        # is checked like any other period.
        predecessor = next(
            (op for op in others
             if supersedes and op.name == supersedes and int(op.docstatus or 0) == 1
             and getdate(op.effective_date) < start <= getdate(op.end_date or _OPEN_ENDED)),
            None)
        for op in others:
            if predecessor is not None and op.name == predecessor.name:
                continue
            if start <= getdate(op.end_date or _OPEN_ENDED) and end >= getdate(op.effective_date):
                frappe.throw(
                    f"Ownership period overlaps with {op.name} "
                    f"({op.effective_date} to {op.end_date or 'open'})"
                )
        if not supersedes:
            return
        if predecessor is None:
            frappe.throw(
                f"{supersedes} cannot be superseded by this change: a change supersedes the "
                f"approved Ownership Period of the same node that starts before "
                f"{self.effective_date} and covers that day."
            )
        # Review S6: a change takes over the rest of its predecessor's span, so it
        # ends where the predecessor ended (``superseded_end_date``, blank = open).
        # Any other end date would make the change's effect say one span and the
        # warehouse hold another.
        stored = _date_or_none(self.get("superseded_end_date"))
        if _date_or_none(self.end_date) != stored:
            frappe.throw(
                f"{self.name} supersedes {supersedes}, so it ends where {supersedes} ended "
                f"({stored or 'open'}): clear or correct End Date."
            )
        later = sorted((op for op in others if getdate(op.effective_date) > start),
                       key=lambda op: getdate(op.effective_date))
        if later:
            frappe.throw(
                f"A change cannot go between two existing periods: {later[0].name} starts "
                f"{later[0].effective_date}, after {self.effective_date}. Change the latest period instead."
            )

    def _check_total_issued(self):
        """§1 refusal 4 (#117): the links into one node whose windows overlap
        this one must not sum past 100%.

        Checked at every date this period covers where the set of other
        holders changes (its own start and each other link's start inside it):
        the holders covering that date are summed, and the largest total is the
        one named, with the window where those holders all hold.

        The holders are the SUBMITTED links into the node, plus this document:
        the graph the warehouse reads, as it would stand once this document is
        submitted. A draft is not a link yet, so another party's draft is
        neither counted nor allowed to end the period it ``supersedes`` — it
        may still be deleted, and a share accepted on its strength would
        stand past 100% (PR #459 re-review, finding D; #449 finding 4 let any
        draft's ``supersedes`` cut). That draft's own approval runs this check
        against whatever is submitted by then. A predecessor ends the day
        before the earliest successor that names it, among this document and
        the submitted successors (a submitted successor's approval has already
        written exactly that end date; the earliest wins when rows written
        before that rule carry several, finding E). Runs after
        ``_check_no_gaps_or_overlaps``, which has already vouched for this
        document's own predecessor.
        """
        if not self.effective_date:
            return
        start = getdate(self.effective_date)
        end = getdate(self.end_date or _OPEN_ENDED)
        rows = frappe.get_all(
            self.doctype,
            filters={
                "consolidation_group": self.consolidation_group,
                "data_area_id": self.data_area_id or _BLANK,
                "name": ["!=", self.name],
                "docstatus": 1,
            },
            fields=["name", "owner_label", "ownership_pct", "effective_date", "end_date", "supersedes"],
            limit_page_length=0,
            order_by="effective_date asc",
        )
        # predecessor name -> the day before its EARLIEST successor starts
        ended_by_successor = {}
        for successor in list(rows) + [self]:
            predecessor = getattr(successor, "supersedes", None)
            if predecessor:
                cut = getdate(successor.effective_date) - datetime.timedelta(days=1)
                earlier = ended_by_successor.get(predecessor)
                ended_by_successor[predecessor] = cut if earlier is None else min(earlier, cut)

        def ends(op):
            own = getdate(op.end_date or _OPEN_ENDED)
            cut = ended_by_successor.get(op.name)
            return min(own, cut) if cut is not None else own

        others = [op for op in rows
                  if start <= ends(op) and end >= getdate(op.effective_date)]
        if not others:
            return
        points = sorted({start} | {getdate(op.effective_date) for op in others
                                   if start < getdate(op.effective_date) <= end})
        worst, holders = None, []
        for point in points:
            covering = [op for op in others if getdate(op.effective_date) <= point <= ends(op)]
            total = sum(float(op.ownership_pct or 0) for op in covering)
            if worst is None or total > worst[1]:
                worst, holders = (point, total), covering
        point, total = worst
        if round(total + float(self.ownership_pct or 0), 6) <= 100:
            return
        # the window where every named holder holds: from the point to the
        # earliest end among them, open when none ends
        closed = [ends(op) for op in holders if ends(op) < getdate(_OPEN_ENDED)]
        until = min(closed).isoformat() if closed else "open"
        listed = ", ".join(
            f"`{op.owner_label}` {_pct(op.ownership_pct)}%"
            for op in sorted(holders, key=lambda op: (-float(op.ownership_pct or 0), op.owner_label or "")))
        frappe.throw(
            f"`{self._owned_label()}` is already {_pct(total)}% owned in {point.isoformat()}..{until} "
            f"({listed}); this {_pct(self.ownership_pct)}% would exceed 100%."
        )


@frappe.whitelist(methods=["POST"])
def end_holding(name, end_date, reason):
    """End a submitted Ownership Period on ``end_date`` (konsol#762, option A,
    chosen under the standing rule, not by the product owner). Needs the right
    to submit an Ownership Period: the approver ends a holding, as the approver
    starts one."""
    doc = frappe.get_doc("Ownership Period", name, for_update=True)
    if not doc.has_permission("submit"):
        frappe.throw("Not permitted: ending a holding needs the right to submit an Ownership Period.",
                     frappe.PermissionError)
    doc.end_holding(end_date, reason)
    return {"name": doc.name, "end_date": str(doc.end_date)}
