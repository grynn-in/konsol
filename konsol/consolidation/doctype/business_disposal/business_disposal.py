"""Business Disposal: one document per loss of control (konsolidat#198).

Three layers, kept apart on purpose (design 2a):

* the **disposal is a declared input** — this document's lines: what was
  received for the holding, and on which date control was lost;
* the **policy is configured**, once, on the Consolidation Group node named
  by ``consolidation_group`` (the group root carries the Consolidation Policy
  and the declared accounts the disposal journal posts to, design 1/1a);
* the **mechanics are programmed** in the pure, host-tested
  ``konsol.business_disposal_model``: this controller looks the facts up (the
  declared period the disposal date falls in, the period's Closing group
  rates, the chart, the entity's current Ownership Period) and feeds them in.
  The gain or loss itself is measured downstream by the consolidation journal
  (design 5) from the entity's balances at the disposal date.

The disposal names the **disposer** (#117 option A, Deepak Pai 7 Nov 2026):
a node may have several owners, so ``disposer_node``, the Consolidation
Group node whose holding is sold, says which link the disposal measures
against and closes. It is pre-filled from the disposed node's tree parent
when blank (the one default, visible on the form and in the field's
description) and refused by the Ownership Period's own owner sentences
(``owner_refusal``), in this document's name.

Lifecycle: ``before_validate`` pre-fills the disposer; ``validate`` computes
the Result and throws the model's sentences, and holds to one holding, one
disposal: a period an approved disposal already
closed is not sold again until that disposal is cancelled or amended;
``before_submit`` re-checks the period is open and the accounts are declared;
``on_submit`` closes the entity's Ownership Period on the disposal date, starts
a successor period for a retained interest (konsolidat#310 Q2 B) and writes
the approved disposal to the warehouse. Submit = approval (the
workflow); cancel only while the disposal period is open and no later
Ownership Period of the entity has been approved since (the retained
interest's own successor aside), and it cancels that successor, then gives the
Ownership Period the approval closed back what it held before. Nothing here
saves the document from a hook or commits.
"""
import datetime

import frappe
from frappe.model.document import Document
from frappe.utils import getdate

from konsol.business_disposal_model import problems, totals
from konsol.clickhouse import sync_doctype_after_commit
from konsol.joint_operation_model import joint_operation_problem
from konsol.close.reject_reason import refuse_reasonless_reject
from konsol.consolidation.doctype.business_disposal_proceeds.business_disposal_proceeds import (
    BusinessDisposalProceeds,
)
from konsol.consolidation.doctype.ownership_period.ownership_period import (
    node_by_key,
    owner_refusal,
    queue_build_request,
)
from konsol.consolidation_policy_model import (
    ACCOUNT_FIELDS,
    POLICY_FIELDS,
    account_problems,
    required_accounts,
)
from konsol.group_rates import approved_quotes
from konsol.period_status import PeriodNotDeclared, assert_open
from konsol.workflows import set_cancelled_state

#: A blank Link is stored as NULL: match both spellings (see Ownership Period).
_BLANK = ["is", "not set"]

_PREFIX = "Business Disposal: "

#: The disposal as ``required_accounts`` reads it: goodwill, gain/loss, proceeds.
_DEAL = {"kind": "disposal"}

#: Reopen Data field on the disposal -> the Ownership Period field it mirrors.
#: The approval records the period's values here before closing it; the
#: cancel writes exactly these back (PR #202 finding 4).
_REOPEN_FIELDS = {
    "previous_end_date": "end_date",
    "previous_is_disposal": "is_disposal",
    "previous_disposal_date": "disposal_date",
    "previous_disposal_price": "disposal_price",
}

#: Retained Interest Method on the disposal -> the successor Ownership
#: Period's consolidation_method (konsolidat#310 Q2 B). Both are values the
#: period accepts: ``equity`` an associate or joint venture (IAS 28), ``none``
#: a stake held as a financial asset (IFRS 9) — a live link at the retained %
#: that consolidates nothing.
_RETAINED_METHODS = {"equity": "equity", "none": "none"}


def _period_value(field, value):
    """An Ownership Period deal value as ``db_set`` should write it: a blank
    date is None (not ""), the flag an int, the price a float."""
    if field == "is_disposal":
        return int(value or 0)
    if field == "disposal_price":
        return float(value or 0)
    return value or None


class BusinessDisposal(Document):
    CH_TABLE = "epm_staging.business_disposals"
    CH_FIELD_MAP = {
        "name": "name",
        "consolidation_group": "consolidation_group",
        "disposed_entity": "disposed_entity",
        "disposal_date": "disposal_date",
        "share_disposed_pct": "share_disposed_pct",
        "retained_interest_pct": "retained_interest_pct",
        "proceeds_currency": "proceeds_currency",
        "total_proceeds": "total_proceeds",
        "ownership_period": "ownership_period",
        # konsolidat#310 S1: the retained interest a disposal keeps; last.
        "retained_interest_fair_value": "retained_interest_fair_value",
        "retained_interest_currency": "retained_interest_currency",
        "retained_interest_method": "retained_interest_method",
        "retained_ownership_period": "retained_ownership_period",
    }
    #: child doctype -> its controller (CH_TABLE / CH_FIELD_MAP): the child
    #: table is its own doctype in the warehouse, keyed (parent, idx).
    CHILD_CONTROLLERS = {
        "Business Disposal Proceeds": BusinessDisposalProceeds,
    }

    # -- lifecycle -----------------------------------------------------------

    def before_validate(self):
        self._resolve_disposer()

    def validate(self):
        # konsol#310: a Reject without approval_api.reject's reason is
        # refused before anything else is computed.
        refuse_reasonless_reject(self)
        period = self._disposal_period()
        root = self._root()
        self._validate_disposer()
        self._joint_operation_problem(root.get("name"))

        rate_to_group = self._rate_to_group(root.get("reporting_currency"), period)
        try:
            result = totals(self, self._lines(), rate_to_group)
        except ValueError as e:  # a proceeds currency with no Closing rate
            frappe.throw(
                f"{_PREFIX}{e} ({period['period_code']} of FY{period['fiscal_year']}): "
                f"approve a Statutory Rate Sheet with a Closing rate to {root.get('reporting_currency')} for it."
            )
        self.total_proceeds = float(result["total_proceeds"])
        self.retained_interest_fair_value_group = float(result["retained_interest_fair_value_group"])

        holding = self._holding()
        facts = {
            "current_holding_pct": holding["ownership_pct"] if holding else None,
            "holding_method": holding.get("consolidation_method") if holding else None,
            "totals": result,
            "disposal_period_end": period["end_date"],
            "is_published_leaf": self._is_published_leaf,
        }
        found = problems(self, self._lines(), root, facts)
        found += self._closed_holding_problems(holding)
        if found:
            frappe.throw("<br>".join(found))

    def before_submit(self):
        """Approval: the disposal period is still open, and the accounts the
        disposal journal posts to are still declared on the root (it may have
        changed since the disposal was saved)."""
        period = self._disposal_period()
        assert_open(period["fiscal_year"], period["fiscal_period"],
                    action="approve a business disposal")
        root = self._root()
        deal = dict(_DEAL, retained_pct=self.get("retained_interest_pct"))
        found = account_problems(root, required_accounts(root, deal), self._is_published_leaf)
        if found:
            frappe.throw("<br>".join(found))

    def on_submit(self):
        closed = self._close_ownership_period()
        self._start_retained_ownership_period(closed)
        self._sync()
        # The period changes by db_set, so its own on_submit/on_cancel may not
        # run: request the budget's (scenarios) build from the deal too.
        queue_build_request(self, "on_submit", scope="scenarios")

    def before_cancel(self):
        period = self._disposal_period()
        assert_open(period["fiscal_year"], period["fiscal_period"],
                    action="cancel a business disposal")
        self._assert_successor_not_disposed()
        self._assert_no_later_ownership_period()
        # After the gates: the installed workflow's docstatus-2 state (#529).
        set_cancelled_state(self)

    def on_cancel(self):
        # The successor goes first: it starts the day after the period the
        # reopen gives back its end, so the two would overlap.
        self._cancel_retained_ownership_period()
        self._reopen_ownership_period()
        self._sync()
        queue_build_request(self, "on_cancel", scope="scenarios")

    def after_delete(self):
        """after_delete, not on_trash: on_trash runs before the row is gone,
        so the full-table re-send put it straight back (#120)."""
        self._sync()

    # -- facts the model needs ---------------------------------------------

    def _lines(self):
        return list(self.get("proceeds") or [])

    def _disposal_period(self):
        """The declared fiscal period the disposal date falls in (konsol#189:
        periods are declared rows of an EPM Fiscal Year, never ``date.month``).
        A Regular period wins over an Opening/Closing/Adjustment period that
        shares the date. No period → refused."""
        rows = frappe.db.sql(
            "SELECT y.fiscal_year, p.fiscal_period, p.period_code, p.period_type, p.end_date "
            "FROM `tabEPM Fiscal Year Period` p "
            "JOIN `tabEPM Fiscal Year` y ON y.name = p.parent "
            "WHERE p.parentfield = 'periods' AND p.start_date <= %(d)s AND p.end_date >= %(d)s "
            "ORDER BY (p.period_type <> 'Regular'), p.start_date LIMIT 1",
            {"d": getdate(self.disposal_date)},
            as_dict=True,
        )
        if not rows:
            frappe.throw(
                f"{_PREFIX}no declared fiscal period covers {self.disposal_date}: "
                "declare it in EPM Fiscal Year before recording the disposal.",
                PeriodNotDeclared,
            )
        row = rows[0]
        return {
            "fiscal_year": int(row["fiscal_year"]),
            "fiscal_period": int(row["fiscal_period"]),
            "period_code": row["period_code"],
            "end_date": row["end_date"],
        }

    def _root(self):
        """The group node of ``consolidation_group`` (no entity): it carries
        the Consolidation Policy and the declared accounts (design 1/1a) and
        the reporting currency the proceeds are measured in."""
        fields = ["name", "reporting_currency", *POLICY_FIELDS, *ACCOUNT_FIELDS]
        root = frappe.db.get_value(
            "Consolidation Group",
            {"consolidation_group": self.consolidation_group, "data_area_id": _BLANK},
            fields,
            as_dict=True,
        )
        if not root:
            frappe.throw(
                f"{_PREFIX}no Consolidation Group node '{self.consolidation_group}' without an "
                "entity: the group root carries the Consolidation Policy the disposal is measured under."
            )
        return root

    # -- the disposer (#117 pair 1) -------------------------------------------

    def _disposed_node(self):
        """The Consolidation Group node of the disposed entity in this group,
        or None when the tree does not have it."""
        return node_by_key(self.consolidation_group, self.disposed_entity)

    def _resolve_disposer(self):
        """Pre-fill a blank disposer with the disposed node's tree parent: the
        one default, named on the field. No node, or a root without a parent:
        left blank for the mandatory check (the form offers the same
        pre-fill, business_disposal.js)."""
        if self.get("disposer_node"):
            return
        node = self._disposed_node()
        if node and node.parent_consolidation_group:
            self.disposer_node = node.parent_consolidation_group

    def _validate_disposer(self):
        """The Ownership Period's owner rule (§1 refusal 1), in this
        document's name and naming its field: the disposer is a node, not the
        disposed node, under the same root. Blank is the mandatory check's."""
        if not self.get("disposer_node"):
            return
        sentence = owner_refusal(self.disposer_node, self._disposed_node(), self.disposed_entity,
                                 field="Disposer Node")
        if sentence:
            frappe.throw(_PREFIX + sentence)

    def _declared_methods(self, node_name):
        """Every method the node declares for this deal's entity (all
        methods: the rule keeps only the latest one effective by the date)."""
        return frappe.get_all(
            "Consolidation Method Declaration",
            filters={"parent": node_name, "parenttype": "Consolidation Group", "data_area_id": self.disposed_entity},
            fields=["consolidation_method", "effective_date", "end_date"],
            order_by="effective_date desc",
            limit_page_length=0,
        )

    def _ancestor_group_nodes(self, root_name):
        """(group, own node name) of every group above this one: walk
        parent_consolidation_group from the group's root to the top. A
        sub-group's entity is also reached through its ancestors' policy."""
        seen, found, node = {root_name}, [], root_name
        while node:
            row = frappe.db.get_value("Consolidation Group", node,
                                      ["parent_consolidation_group"], as_dict=True)
            parent = row and row.get("parent_consolidation_group")
            if not parent or parent in seen:
                break
            seen.add(parent)
            above = frappe.db.get_value("Consolidation Group", parent, ["consolidation_group"], as_dict=True)
            group = above and above.get("consolidation_group")
            own = group and frappe.db.get_value(
                "Consolidation Group", {"consolidation_group": group, "data_area_id": _BLANK}, "name")
            if own:
                found.append((group, own))
            node = parent
        return found

    def _step_window_start(self):
        """The first day of the fiscal period before the deal's period (the
        non-Closing one ending the day before it starts); the deal's own
        period start when none is declared; None when no period covers the
        date (refused elsewhere)."""
        sql = ("SELECT p.start_date, p.period_type FROM `tabEPM Fiscal Year Period` p "
               "JOIN `tabEPM Fiscal Year` y ON y.name = p.parent "
               "WHERE p.parentfield = 'periods' AND p.period_type <> 'Closing' "
               "AND p.start_date <= %(d)s AND p.end_date >= %(d)s "
               "ORDER BY (p.period_type <> 'Regular'), p.start_date LIMIT 1")
        current = frappe.db.sql(sql, {"d": getdate(self.disposal_date)}, as_dict=True)
        if not current:
            return None
        start = getdate(current[0]["start_date"])
        previous = frappe.db.sql(sql, {"d": start - datetime.timedelta(days=1)}, as_dict=True)
        return getdate(previous[0]["start_date"]) if previous else start

    def _joint_operation_problem(self, root_name):
        """Refuse a deal into / out of a joint operation by name (konsol#117
        pair 3, review finding D): IFRS 11.21A is not implemented. Reads the
        entity's Ownership Periods in this group, draft or submitted, of any
        owner, and the group's Consolidation Method Declarations; the rule is
        konsol.joint_operation_model. dbt's assert_acquisition_accounts_declared
        / assert_disposal_accounts_declared are the backstop for anything this
        check cannot see."""
        periods = [row for row in frappe.get_all(
            "Ownership Period",
            filters={"consolidation_group": self.consolidation_group, "data_area_id": self.disposed_entity,
                     "docstatus": ["<", 2], "consolidation_method": "proportional",
                     "effective_date": ["<=", self.disposal_date]},
            fields=["name", "ownership_pct", "effective_date", "end_date", "docstatus"],
            order_by="effective_date desc",
            limit_page_length=0,
        )]
        declarations = [(self.consolidation_group, self._declared_methods(root_name))]
        for group, node in self._ancestor_group_nodes(root_name):
            declarations.append((group, self._declared_methods(node)))
        sentence = joint_operation_problem(self.disposed_entity, self.disposal_date, "a disposal of",
                                           "a disposal shortly after a joint operation ended", self._step_window_start(), periods, declarations)
        if sentence:
            frappe.throw(_PREFIX + sentence)

    def _link_filters(self):
        """The disposer's link into the disposed node: the filters the period
        lookups below share. A blank disposer (a disposal saved before the
        field existed, or in a host test) matches any owner, as before."""
        filters = {"consolidation_group": self.consolidation_group,
                   "data_area_id": self.disposed_entity}
        if self.get("disposer_node"):
            filters["owner_node"] = self.disposer_node
        return filters

    @staticmethod
    def _rate_to_group(group_currency, period):
        """Closing rate to the group currency at the disposal period, as the
        model's callback: 1.0 for the group currency, None when no approved
        Closing rate exists on a Statutory Rate Sheet (the model refuses by name)."""
        def rate(currency):
            if not currency or currency == group_currency:
                return 1.0
            # konsol#592 T19: a deal is actuals, at the period's approved Closing rate
            return approved_quotes(period["fiscal_year"], period["fiscal_period"], "Closing").get(
                (currency, group_currency))
        return rate

    def _holding(self):
        """The holding being disposed of, as ``{name, ownership_pct,
        is_disposal, disposal_date}`` or None: the submitted period this
        disposal already links (a migrated disposal links its source period;
        an amendment carries its original's link) wins over the one found by
        date. ``validate`` measures against it and ``on_submit`` closes it —
        the same period, so the sentences a person reads and the period the
        approval writes agree."""
        return self._linked_period() or self._current_holding()

    def _current_holding(self):
        """The disposer's submitted Ownership Period of the entity covering
        the disposal date (the latest effective_date at or before it, still
        open or ending on or after it), as a dict, or None: that is the
        holding being disposed of. Another owner's link is another holding
        (#117 pair 1)."""
        rows = frappe.get_all(
            "Ownership Period",
            filters={**self._link_filters(), "docstatus": 1,
                     "effective_date": ["<=", self.disposal_date]},
            fields=["name", "ownership_pct", "effective_date", "end_date", "is_disposal", "disposal_date",
                    "consolidation_method"],
            order_by="effective_date desc",
            limit_page_length=1,
        )
        if not rows:
            return None
        row = rows[0]
        if row.end_date and getdate(row.end_date) < getdate(self.disposal_date):
            return None
        return {"name": row.name, "ownership_pct": row.ownership_pct,
                "is_disposal": row.is_disposal, "disposal_date": row.disposal_date,
                "consolidation_method": row.consolidation_method}

    def _closed_holding_problems(self, holding):
        """One holding, one disposal (PR #202 second review B2). A period an
        APPROVED Business Disposal already closed is not sold again by another
        document: that disposal is cancelled or amended instead. A period
        closed with no document behind it (``is_disposal`` set before Business
        Disposal existed) is sold only by the Draft the migration linked to it
        — that Draft IS the record of the closure, so a link to the period
        marks this document as its own closure's record; the same link is what
        an approved disposal and its amendment carry. A fresh disposal of such
        a period is refused: two documents for one sale."""
        if not holding:
            return []
        other = self._other_disposal_of(holding["name"])
        if other:
            return [
                f"{_PREFIX}{holding['name']} is already closed by Business Disposal {other}. "
                "Cancel that disposal first, or amend it."
            ]
        if int(holding.get("is_disposal") or 0) and self.get("ownership_period") != holding["name"]:
            return [
                f"{_PREFIX}{holding['name']} is already closed (disposed of on "
                f"{holding.get('disposal_date')}) and no Business Disposal records it; "
                "submit the Business Disposal migrated for that closure instead of a new one."
            ]
        return []

    def _other_disposal_of(self, period_name):
        """The name of an approved Business Disposal other than this document
        that links ``period_name``, or None."""
        filters = {"ownership_period": period_name, "docstatus": 1}
        if self.name:
            filters["name"] = ["!=", self.name]
        return frappe.db.get_value("Business Disposal", filters, "name")

    @staticmethod
    def _is_published_leaf(account):
        row = frappe.db.get_value("Main Account", account, ["status", "is_group"])
        return bool(row) and row[0] == "Published" and not row[1]

    # -- what the approval does ----------------------------------------------

    def _close_ownership_period(self):
        """The disposal ends the entity's Ownership Period on the disposal
        date (design 2a) and carries the disposal's figures onto it. Those
        fields are set only from here (``frappe.flags.from_business_combination``
        lets them through the Ownership Period's guard); a submitted period is
        written with ``db_set`` and re-synced itself.

        The period this disposal already links (a migrated disposal links its
        source period) wins over the one found by date; a blank or stale link
        falls back to the current holding (``_holding``)."""
        holding = self._holding()
        if not holding:
            frappe.throw(
                f"{_PREFIX}{self.disposed_entity} has no Ownership Period in "
                f"{self.consolidation_group} covering {self.disposal_date} any more; "
                "save the disposal again."
            )
        fields = {
            "end_date": self.disposal_date,
            "is_disposal": 1,
            "disposal_date": self.disposal_date,
            "disposal_price": float(self.get("total_proceeds") or 0),
        }
        frappe.flags.from_business_combination = True
        try:
            period = frappe.get_doc("Ownership Period", holding["name"])
            # Record what the period held BEFORE the close, so a cancel can
            # give it back exactly that (it may already have carried an end
            # date: an ownership step planned after the disposal date).
            previous = {theirs: period.get(theirs) for theirs in _REOPEN_FIELDS.values()}
            if self._records_the_closure_of(period):
                # The period is already closed and this document IS its
                # record (a Disposal the migration made for a closure the
                # legacy figures wrote, PR #202 third review 1). Cancel means
                # the sale did not happen, so what it gives back is the OPEN
                # holding — not the closure this approval merely re-states.
                previous = dict.fromkeys(_REOPEN_FIELDS.values())
            for mine, theirs in _REOPEN_FIELDS.items():
                self.db_set(mine, _period_value(theirs, previous[theirs]))
            for field, value in fields.items():
                period.db_set(field, value)
            sync_doctype_after_commit("Ownership Period", period.CH_TABLE, period.CH_FIELD_MAP)
        finally:
            frappe.flags.from_business_combination = False
        self.db_set("ownership_period", period.name)
        return period

    def _start_retained_ownership_period(self, closed):
        """A retained interest (konsolidat#310 Q2 B, IFRS 10.B98): the
        disposer keeps a stake, so the link continues from the day after the
        disposal at the retained %, under the declared method. The period
        starts open-ended, or ends where the closed period had ended (a step
        planned after the disposal date). It is inserted and submitted under
        the deal's flag, as Business Combination creates its period; its own
        hooks sync it and request its builds after the commit. Not
        ``supersedes``: the disposal has already ended the holding itself.
        A cancelled successor from an earlier approval of this deal (approve,
        cancel, amend, approve) still holds the name, so the new one is its
        amendment."""
        retained = float(self.get("retained_interest_pct") or 0)
        if retained <= 0:
            # Always written: an amend copies the field even with no_copy.
            self.db_set("retained_ownership_period", None)
            return
        method = _RETAINED_METHODS.get(self.get("retained_interest_method") or "")
        if not method:
            frappe.throw(
                f"{_PREFIX}Retained Interest Method '{self.get('retained_interest_method') or ''}' has no "
                "Ownership Period method: choose equity or none."
            )
        disposal_date = getdate(self.disposal_date)
        start = disposal_date + datetime.timedelta(days=1)
        previous_end = self.get("previous_end_date")
        end = getdate(previous_end) if previous_end and getdate(previous_end) > disposal_date else None
        owner = self.get("disposer_node") or closed.get("owner_node")
        new_period = {
            "doctype": "Ownership Period",
            "consolidation_group": self.consolidation_group,
            "data_area_id": self.disposed_entity,
            "owner_node": owner,
            "effective_date": start,
            "end_date": end,
            "ownership_pct": retained,
            "consolidation_method": method,
        }
        cancelled = self._cancelled_successor(owner, start)
        if cancelled:
            new_period["amended_from"] = cancelled
        frappe.flags.from_business_combination = True
        try:
            period = frappe.get_doc(new_period)
            period.insert()
            period.submit()
        finally:
            frappe.flags.from_business_combination = False
        self.db_set("retained_ownership_period", period.name)

    def _cancelled_successor(self, owner, start):
        """The latest CANCELLED Ownership Period of this link starting on
        ``start``, or None. Latest by creation, as Business Combination reads
        it: amendments are named …-1, …-2, and as text …-9 sorts above …-10."""
        rows = frappe.get_all(
            "Ownership Period",
            filters={"consolidation_group": self.consolidation_group, "data_area_id": self.disposed_entity,
                     "owner_node": owner, "effective_date": start, "docstatus": 2},
            fields=["name"],
            order_by="creation desc",
            limit_page_length=1,
        )
        return rows[0].name if rows else None

    def _own_successor(self):
        """The name of the submitted Ownership Period this deal started for
        its kept stake, or None. The link alone is not proof (a duplicate or
        an amend can carry another deal's): it must be this link's period
        starting the day after the disposal, as
        ``_start_retained_ownership_period`` builds it."""
        name = self.get("retained_ownership_period")
        if not name or not self.get("disposal_date"):
            return None
        filters = {**self._link_filters(), "name": name, "docstatus": 1,
                   "effective_date": getdate(self.disposal_date) + datetime.timedelta(days=1)}
        return frappe.db.exists("Ownership Period", filters)

    def _later_disposal_of_successor(self, name):
        """The name of an approved Business Disposal other than this one that
        links ``name`` (as its holding, or as its own kept stake), or None."""
        for field in ("ownership_period", "retained_ownership_period"):
            filters = {field: name, "docstatus": 1}
            if self.name:
                filters["name"] = ["!=", self.name]
            found = frappe.db.get_value("Business Disposal", filters, "name")
            if found:
                return found
        return None

    def _cancel_retained_ownership_period(self):
        """Undo ``_start_retained_ownership_period``: cancel the successor
        while it is still submitted. Its own ``before_cancel`` keeps the
        closed-period gate over the periods it covers; its own ``on_cancel``
        re-syncs it. None, deleted or already cancelled: skip (the cancel
        must still go through)."""
        name = self._own_successor()
        if not name:
            return
        frappe.flags.from_business_combination = True
        try:
            frappe.get_doc("Ownership Period", name).cancel()
        finally:
            frappe.flags.from_business_combination = False

    def _records_the_closure_of(self, period):
        """True when ``period`` is already closed (``is_disposal``) and this
        document is the one recorded against that closure: it links the period
        and no OTHER approved Business Disposal does (``validate`` refuses a
        second one; ``_closed_holding_problems``). Its cancel then reopens the
        holding instead of writing the closure back."""
        if not int(period.get("is_disposal") or 0):
            return False
        if self.get("ownership_period") != period.name:
            return False
        return not self._other_disposal_of(period.name)

    def _linked_period(self):
        """The Ownership Period this disposal links (``ownership_period``), as
        ``{name, ownership_pct, is_disposal, disposal_date}``, when it still
        exists and is submitted (only a submitted period is a holding, as the
        Business Combination reads it); a blank, deleted, Draft or cancelled
        link → None (the current holding is used)."""
        name = self.get("ownership_period")
        if not name:
            return None
        rows = frappe.get_all(
            "Ownership Period",
            filters={"name": name, "docstatus": 1},
            fields=["name", "ownership_pct", "is_disposal", "disposal_date", "consolidation_method"],
            limit_page_length=1,
        )
        if not rows:
            return None
        row = rows[0]
        return {"name": row.name, "ownership_pct": row.ownership_pct,
                "is_disposal": row.is_disposal, "disposal_date": row.disposal_date,
                "consolidation_method": row.consolidation_method}

    def _assert_successor_not_disposed(self):
        """A later disposal of the kept stake sits on the successor: this
        cancel would cancel the successor under it (Frappe's back-link error).
        Refuse by name instead."""
        successor = self._own_successor()
        other = self._later_disposal_of_successor(successor) if successor else None
        if other:
            frappe.throw(
                f"{_PREFIX}{other} disposes of the stake this disposal kept ({successor}). "
                f"Cancel {other} first."
            )

    def _assert_no_later_ownership_period(self):
        """Reopening the closed period under a LATER submitted Ownership
        Period of the same node would make the two overlap (the disposal
        ended the holding; a later period is a fresh one). The later period
        is cancelled first — by whoever decides the disposal never happened.
        The retained interest's successor is not such a period: this cancel
        cancels it itself (``_cancel_retained_ownership_period``)."""
        filters = {**self._link_filters(), "docstatus": 1, "effective_date": [">", self.disposal_date]}
        successor = self._own_successor()
        if successor:
            filters["name"] = ["!=", successor]
        later = frappe.get_all(
            "Ownership Period",
            filters=filters,
            fields=["name"],
            order_by="effective_date asc",
        )
        if later:
            frappe.throw(
                f"{_PREFIX}Cancel the later Ownership Period(s) first: "
                + ", ".join(row.name for row in later)
            )

    def _reopen_ownership_period(self):
        """Cancelling the approval undoes what ``_close_ownership_period`` did:
        the linked Ownership Period gets back exactly the values the approval
        recorded in the Reopen Data section (its end date, disposal flag, date
        and price as they stood before the close), so a period that already
        ended after the disposal date ends there again rather than being left
        open. Same flag, same ``db_set`` route, its own re-sync. A period
        deleted since is nothing to reopen: skip, do not throw (the cancel
        must still go through)."""
        name = self.get("ownership_period")
        if not name or not frappe.db.exists("Ownership Period", name):
            return
        fields = {
            theirs: _period_value(theirs, self.get(mine))
            for mine, theirs in _REOPEN_FIELDS.items()
        }
        frappe.flags.from_business_combination = True
        try:
            period = frappe.get_doc("Ownership Period", name)
            for field, value in fields.items():
                period.db_set(field, value)
            sync_doctype_after_commit("Ownership Period", period.CH_TABLE, period.CH_FIELD_MAP)
        finally:
            frappe.flags.from_business_combination = False

    # -- warehouse -----------------------------------------------------------

    def _sync(self):
        """Header and the child table, once, after the commit."""
        sync_doctype_after_commit(self.doctype, self.CH_TABLE, self.CH_FIELD_MAP)
        for doctype, controller in self.CHILD_CONTROLLERS.items():
            sync_doctype_after_commit(doctype, controller.CH_TABLE, controller.CH_FIELD_MAP)
