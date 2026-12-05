"""Business Combination: one document per acquisition of control (konsolidat#198).

Three layers, kept apart on purpose (design 2a):

* the **deal is a declared input** — this document's lines: what was paid,
  the balance sheet acquired, the costs of acquiring it;
* the **policy is configured**, once, on the Consolidation Group node named
  by ``consolidation_group`` (the group root carries the Consolidation
  Policy and the declared accounts, design 1/1a); the deal may elect its
  own NCI measurement (IFRS 3.19, konsol#205) and keeps a read-only copy of
  the one it was measured under;
* the **mechanics are programmed** in the pure, host-tested
  ``konsol.business_combination_model``: this controller looks the facts up
  (the declared period the acquisition date falls in, the period's Closing
  group rates, the chart, the entity's trial balances) and feeds them in.

The deal names the **acquirer** (#117 option A, Deepak Pai 7 Nov 2026):
``acquirer_node``, the Consolidation Group node that bought the share, is
pre-filled from the acquired node's tree parent when blank (the one default,
visible on the form and in the field's description) and becomes the owner of
the Ownership Period the approval creates; without it a deal could not say
which group member bought. It is refused by the Ownership Period's own owner
sentences (``owner_refusal``), in this deal's name.

Lifecycle: ``before_validate`` pre-fills the acquirer; ``validate`` computes
the Result fields and throws the model's sentences (a Fair Value Adjustment
Total the lines miss only warns on a Draft); ``before_submit`` re-checks the period is open and the required
accounts are declared, and refuses that mismatch; ``on_submit`` creates (or links) the Ownership Period
the acquisition starts and writes the approved deal to the warehouse; an
amendment is allowed only inside the policy's 12-month measurement period.
Submit = approval (the workflow); cancel only while the acquisition period and
every period the holding covers are open and no approved Business Disposal
has sold the holding since, and it undoes the approval's Ownership Period:
cancelled again when this deal created it, its deal fields cleared when it
pre-existed. Every refusal speaks of this deal by name. Nothing here saves
the document from a hook or commits.
"""
from decimal import Decimal

import datetime

import frappe
from frappe.model.document import Document
from frappe.utils import add_months, getdate, nowdate

from konsol.business_combination_model import derive_acquired_balances, problems, split_by_weights, totals
from konsol.clickhouse import execute, sync_doctype_after_commit
from konsol.joint_operation_model import joint_operation_problem
from konsol.close.reject_reason import refuse_reasonless_reject
from konsol.consolidation.doctype.business_combination_acquired_balance.business_combination_acquired_balance import (  # noqa: E501
    BusinessCombinationAcquiredBalance,
)
from konsol.consolidation.doctype.business_combination_consideration.business_combination_consideration import (  # noqa: E501
    BusinessCombinationConsideration,
)
from konsol.consolidation.doctype.business_combination_cost.business_combination_cost import (
    BusinessCombinationCost,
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
from konsol.period_status import PeriodNotDeclared, assert_open, assert_open_between
from konsol.workflows import set_cancelled_state

#: The Result fields ``validate`` fills from the model, in the form's order.
RESULT_FIELDS = (
    "total_consideration",
    "net_assets_acquired",
    "fair_value_adjustments",
    "goodwill",
    "bargain_purchase_gain",
    "nci_at_acquisition",
    "costs_expensed",
)

#: A blank Link is stored as NULL: match both spellings (see Ownership Period).
_BLANK = ["is", "not set"]

#: What ``_ensure_ownership_period`` writes onto a pre-existing period, and
#: the blanks ``_undo_ownership_period`` gives it back (in the same order).
_DEAL_FIELD_RESET = {
    "acquisition_date": None,
    "is_first_acquisition": 0,
    "acquisition_price": 0,
    "fair_value_adjustment": 0,
}

_PREFIX = "Business Combination: "
_CENT = Decimal("0.01")

#: The body of ``policy_problems()``'s US GAAP rule, and the deal's own field.
_US_GAAP_NCI = "US GAAP measures non-controlling interest at fair value"
_NCI_OVERRIDE_LABEL = "NCI Measurement for This Deal"


class BusinessCombination(Document):
    CH_TABLE = "epm_staging.business_combinations"
    CH_FIELD_MAP = {
        "name": "name",
        "consolidation_group": "consolidation_group",
        "acquired_entity": "acquired_entity",
        "acquisition_date": "acquisition_date",
        "share_acquired_pct": "share_acquired_pct",
        "consideration_currency": "consideration_currency",
        "total_consideration": "total_consideration",
        "net_assets_acquired": "net_assets_acquired",
        "fair_value_adjustments": "fair_value_adjustments",
        "goodwill": "goodwill",
        "bargain_purchase_gain": "bargain_purchase_gain",
        "nci_at_acquisition": "nci_at_acquisition",
        "ownership_period": "ownership_period",
        # konsol#204: the measurement in force and the minority's declared fair value
        "nci_measurement": "nci_measurement",
        "nci_fair_value": "nci_fair_value",
    }
    #: child doctype -> its controller (CH_TABLE / CH_FIELD_MAP); each child
    #: table is its own doctype in the warehouse, keyed (parent, idx).
    CHILD_CONTROLLERS = {
        "Business Combination Consideration": BusinessCombinationConsideration,
        "Business Combination Acquired Balance": BusinessCombinationAcquiredBalance,
        "Business Combination Cost": BusinessCombinationCost,
    }

    # -- lifecycle -----------------------------------------------------------

    def before_validate(self):
        self._resolve_acquirer()

    def validate(self):
        # konsol#310: a Reject without approval_api.reject's reason is
        # refused before anything else is computed.
        refuse_reasonless_reject(self)
        period = self._acquisition_period()
        root = self._root()
        self._validate_acquirer()
        self._joint_operation_problem(root.get("name"))
        # konsol#205 (IFRS 3.19): each deal may elect its NCI measurement; blank
        # takes the group's. The model measures with the value in force.
        self.nci_measurement = self.get("nci_measurement_override") or root.get("goodwill_method") or ""
        policy = dict(root, goodwill_method=self.nci_measurement)
        # PR #209 review 2: the Acquired Balance Sheet is in the entity's own
        # currency; the model translates it like the consideration.
        self.entity_currency = self._entity_currency()

        rate_to_group = self._rate_to_group(root.get("reporting_currency"), period)
        try:
            result = totals(self, self._lines("consideration"), self._lines("acquired_balances"),
                            self._lines("costs"), policy, rate_to_group, self._is_equity)
        except ValueError as e:  # a consideration, cost or entity currency with no Closing rate
            frappe.throw(
                f"{_PREFIX}{e} ({period['period_code']} of FY{period['fiscal_year']}): "
                f"approve a Statutory Rate Sheet with a Closing rate to {root.get('reporting_currency')} for it."
            )
        for field in RESULT_FIELDS:
            setattr(self, field, float(result[field]))

        facts = {
            "has_tb_before": self._has_tb_before(period),
            "totals": result,
            "is_equity": self._is_equity,
            "is_published_leaf": self._is_published_leaf,
        }
        found = problems(self, self._lines("consideration"), self._lines("acquired_balances"),
                         self._lines("costs"), policy, facts)
        found = self._us_gaap_nci_problems(root, found)
        found += self._amendment_problems(root)
        if found:
            frappe.throw("<br>".join(found))
        # PR #209 review 2: a Draft must save a new Fair Value Adjustment Total
        # before Get Balances from Trial Balance places it on the lines, so the
        # mismatch only warns here; before_submit refuses it at approval.
        if not self.get("docstatus"):
            for warning in self._fva_total_problems():
                frappe.msgprint(warning, title="Fair Value Adjustment Total", indicator="orange")

    def _us_gaap_nci_problems(self, root, found):
        """US GAAP measures NCI at fair value (konsol#205): a deal measured
        partial under a US GAAP group is refused with the group rule's wording,
        once, in this deal's name. The model's policy check sees the value in
        force and reports it as the Consolidation Policy's; when this deal's
        override is what says partial, that sentence is replaced by one that
        names the field to change."""
        if root.get("accounting_framework") != "US GAAP" or self.nci_measurement != "partial":
            return found
        if not self.get("nci_measurement_override"):
            return found  # the group's own value: the policy sentence already speaks
        kept = [p for p in found if _US_GAAP_NCI not in p]
        return kept + [f"{_PREFIX}{_US_GAAP_NCI}; set {_NCI_OVERRIDE_LABEL} to Full."]

    def _fva_total_problems(self):
        """A declared Fair Value Adjustment Total is what the lines' fair value
        adjustments must add up to (konsol#207); blank or zero declares none."""
        declared = Decimal(str(self.get("fair_value_adjustment_total") or 0))
        if not declared:
            return []
        placed = sum((Decimal(str(row.get("fair_value_adjustment") or 0))
                      for row in self._lines("acquired_balances")), Decimal(0))
        if abs(placed - declared) <= Decimal("0.005"):
            return []
        return [
            f"{_PREFIX}Fair value adjustments on the Acquired Balance Sheet add up to "
            f"{placed.quantize(_CENT):.2f}; the declared Fair Value Adjustment Total is "
            f"{declared.quantize(_CENT):.2f}."
        ]

    def before_submit(self):
        """Approval: the acquisition period is still open, the accounts this
        deal posts to are still declared on the root (it may have changed
        since the deal was saved), and the lines' fair value adjustments add
        up to the declared Fair Value Adjustment Total (a Draft save only
        warns about that)."""
        period = self._acquisition_period()
        assert_open(period["fiscal_year"], period["fiscal_period"],
                    action="approve a business combination")
        root = self._root()
        found = account_problems(root, required_accounts(root, self._deal()), self._is_published_leaf)
        found += self._fva_total_problems()
        found += self._step_acquisition_problems()
        if found:
            frappe.throw("<br>".join(found))

    def on_submit(self):
        self._ensure_ownership_period()
        self._sync()
        # The period changes by db_set, so its own on_submit/on_cancel may not
        # run: request the budget's (scenarios) build from the deal too.
        queue_build_request(self, "on_submit", scope="scenarios")

    def before_cancel(self):
        period = self._acquisition_period()
        assert_open(period["fiscal_year"], period["fiscal_period"],
                    action="cancel a business combination")
        self._assert_not_sold()
        self._assert_holding_span_open()
        # After the gates: the installed workflow's docstatus-2 state (#529).
        set_cancelled_state(self)

    def _assert_holding_span_open(self):
        """Undoing the approval cancels or clears the Ownership Period it
        started, and that changes every declared period the period covers.
        Gating the acquisition period alone let the cancel run into the
        period's own ``before_cancel``, whose refusal speaks of "an ownership
        period" and never of the deal the person is cancelling (PR #202
        second review B5); the same span check runs here first, in this
        deal's name. The span is the period's own ``cancel_span()`` — to its
        end date, to the next period's first declared period (exclusive), or
        open-ended — not a second rule kept here (third review, finding 2: a
        span of "acquisition date to today" passed where the period's then
        refused, or refused where the period's would allow). Only a submitted
        linked period is undone, so only then is there a span."""
        name = self.get("ownership_period")
        if not name or not frappe.db.exists("Ownership Period", {"name": name, "docstatus": 1}):
            return
        period = frappe.get_doc("Ownership Period", name)
        start, end, exclusive = period.cancel_span()
        assert_open_between(start, end, action=f"cancel Business Combination {self.name}",
                            end_exclusive=exclusive)

    def _assert_not_sold(self):
        """An approved Business Disposal that links this deal's Ownership
        Period sold the holding this deal acquired: undoing the acquisition
        under it would leave a disposal of nothing (PR #202 second review B3).
        The disposal is cancelled first. Guarded by ``table_exists`` as the
        group's ``has_deals`` is: the Disposal doctype may not be installed
        yet on a stack cancelling an older deal mid-migrate."""
        name = self.get("ownership_period")
        if not name or not frappe.db.table_exists("Business Disposal"):
            return
        sold_by = frappe.db.get_value(
            "Business Disposal", {"ownership_period": name, "docstatus": 1}, "name"
        )
        if sold_by:
            frappe.throw(f"{_PREFIX}Business Disposal {sold_by} sold this holding. Cancel it first.")

    def on_cancel(self):
        self._undo_ownership_period()
        self._sync()
        queue_build_request(self, "on_cancel", scope="scenarios")

    def after_delete(self):
        """after_delete, not on_trash: on_trash runs before the row is gone,
        so the full-table re-send put it straight back (#120)."""
        self._sync()

    # -- facts the model needs ---------------------------------------------

    def _lines(self, table):
        return list(self.get(table) or [])

    def _acquisition_period(self):
        """The declared fiscal period the acquisition date falls in (konsol#189:
        periods are declared rows of an EPM Fiscal Year, never ``date.month``).
        A Regular period wins over an Opening/Closing/Adjustment period that
        shares the date. No period → refused."""
        rows = frappe.db.sql(
            "SELECT y.fiscal_year, p.fiscal_period, p.period_code, p.period_type "
            "FROM `tabEPM Fiscal Year Period` p "
            "JOIN `tabEPM Fiscal Year` y ON y.name = p.parent "
            "WHERE p.parentfield = 'periods' AND p.start_date <= %(d)s AND p.end_date >= %(d)s "
            "ORDER BY (p.period_type <> 'Regular'), p.start_date LIMIT 1",
            {"d": getdate(self.acquisition_date)},
            as_dict=True,
        )
        if not rows:
            frappe.throw(
                f"{_PREFIX}no declared fiscal period covers {self.acquisition_date}: "
                "declare it in EPM Fiscal Year before recording the acquisition.",
                PeriodNotDeclared,
            )
        row = rows[0]
        return {
            "fiscal_year": int(row["fiscal_year"]),
            "fiscal_period": int(row["fiscal_period"]),
            "period_code": row["period_code"],
        }

    def _root(self):
        """The group node of ``consolidation_group`` (no entity): it carries
        the Consolidation Policy and the declared accounts (design 1/1a) and
        the reporting currency the Result is measured in."""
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
                "entity: the group root carries the Consolidation Policy the deal is measured under."
            )
        return root

    # -- the acquirer (#117 pair 1) -------------------------------------------

    def _acquired_node(self):
        """The Consolidation Group node of the acquired entity in this group,
        or None while the tree does not have it yet (the Ownership Period the
        approval creates refuses that by name)."""
        return node_by_key(self.consolidation_group, self.acquired_entity)

    def _resolve_acquirer(self):
        """Pre-fill a blank acquirer with the acquired node's tree parent: the
        one default, named on the field. No node, or a root without a parent:
        left blank for the mandatory check (the form offers the same
        pre-fill, business_combination.js)."""
        if self.get("acquirer_node"):
            return
        node = self._acquired_node()
        if node and node.parent_consolidation_group:
            self.acquirer_node = node.parent_consolidation_group

    def _declared_methods(self, node_name):
        """Every method the node declares for this deal's entity (all
        methods: the rule keeps only the latest one effective by the date)."""
        return frappe.get_all(
            "Consolidation Method Declaration",
            filters={"parent": node_name, "parenttype": "Consolidation Group", "data_area_id": self.acquired_entity},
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
        current = frappe.db.sql(sql, {"d": getdate(self.acquisition_date)}, as_dict=True)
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
            filters={"consolidation_group": self.consolidation_group, "data_area_id": self.acquired_entity,
                     "docstatus": ["<", 2], "consolidation_method": "proportional",
                     "effective_date": ["<=", self.acquisition_date]},
            fields=["name", "ownership_pct", "effective_date", "end_date", "docstatus"],
            order_by="effective_date desc",
            limit_page_length=0,
        )]
        declarations = [(self.consolidation_group, self._declared_methods(root_name))]
        for group, node in self._ancestor_group_nodes(root_name):
            declarations.append((group, self._declared_methods(node)))
        sentence = joint_operation_problem(self.acquired_entity, self.acquisition_date, "a business combination into",
                                           "a step from a joint operation to control", self._step_window_start(), periods, declarations)
        if sentence:
            frappe.throw(_PREFIX + sentence)

    def _step_acquisition_problems(self):
        """Refuse a step acquisition by name (konsolidat#348 stopgap).

        TEMPORARY. An entity the group already held (a stake under the equity
        method, or any earlier holding) has an earlier submitted Ownership
        Period. IFRS 3.41-3.42 (equity method to the deal date, derecognise
        the old stake, remeasure it to fair value) is not built, so approving
        the deal would post wrong books and fail no test. Decided 22 Nov 2026
        (Deepak Pai, konsolidat#348, Q1 C with this refusal as the stopgap).
        Delete this method, its call in ``before_submit`` and its tests when
        Q1 C lands. The same rule, in the warehouse, is dbt's
        ``assert_no_step_acquisition``.

        A step is a stake still held immediately before the deal: a period of
        this group and entity, submitted (the warehouse holds only those),
        effective before the acquisition date, with no end date or one on or
        after the day before the deal. An entity fully divested earlier and
        bought again is a fresh acquisition, not refused. The period this deal
        itself links is never earlier, whatever its date (as
        ``_is_first_acquisition``)."""
        filters = {
            "consolidation_group": self.consolidation_group,
            "data_area_id": self.acquired_entity,
            "docstatus": 1,
            "effective_date": ["<", self.acquisition_date],
        }
        linked = self._linked_period()
        if linked:
            filters["name"] = ["!=", linked["name"]]
        rows = frappe.get_all(
            "Ownership Period", filters=filters,
            fields=["name", "ownership_pct", "effective_date", "end_date", "consolidation_method"],
            order_by="effective_date desc", limit_page_length=0,
        )
        day_before = getdate(self.acquisition_date) - datetime.timedelta(days=1)
        held = [r for r in rows if not r.end_date or getdate(r.end_date) >= day_before]
        if not held:
            return []
        row = held[0]
        return [
            f"{_PREFIX}{self.acquired_entity} was already held by {self.consolidation_group} "
            f"(Ownership Period {row.name}, {row.consolidation_method}, {float(row.ownership_pct):g}%, "
            f"from {getdate(row.effective_date)}): step acquisitions are not supported yet (konsolidat#348)."
        ]

    def _validate_acquirer(self):
        """The Ownership Period's owner rule (§1 refusal 1), in this deal's
        name and naming this deal's field: the acquirer is a node, not the
        acquired node, under the same root. Blank is the mandatory check's."""
        if not self.get("acquirer_node"):
            return
        sentence = owner_refusal(self.acquirer_node, self._acquired_node(), self.acquired_entity,
                                 field="Acquirer Node")
        if sentence:
            frappe.throw(_PREFIX + sentence)

    def _entity_currency(self):
        """The acquired entity's Functional Currency: the currency of the
        Acquired Balance Sheet (hand-entered or from the trial balance). Blank
        is refused by name, never taken as the group's."""
        currency = frappe.db.get_value("Entity", self.acquired_entity, "functional_currency")
        if not currency:
            frappe.throw(
                f"{_PREFIX}Entity {self.acquired_entity} has no Functional Currency: the Acquired "
                "Balance Sheet is in the entity's currency and is translated to the group's. "
                "Set it on the Entity."
            )
        return currency

    @staticmethod
    def _rate_to_group(group_currency, period):
        """Closing rate to the group currency at the acquisition period, as the
        model's callback: 1.0 for the group currency, None when no approved
        Closing rate exists on a Statutory Rate Sheet (the model refuses by name)."""
        def rate(currency):
            if not currency or currency == group_currency:
                return 1.0
            # konsol#592 T19: a deal is actuals, at the period's approved Closing rate
            return approved_quotes(period["fiscal_year"], period["fiscal_period"], "Closing").get(
                (currency, group_currency))
        return rate

    def _has_tb_before(self, period):
        """A submitted trial balance of the entity strictly before the
        acquisition period, in (fiscal_year, fiscal_period) order: then Get
        Balances from Trial Balance has something to read (konsol#406: the
        acquired balance sheet is measured at the last period-end before the
        acquisition period, as the warehouse's acquisition journal does; a
        trial balance of the acquisition period itself is not at that cut-off)."""
        base = {"data_area_id": self.acquired_entity, "docstatus": 1}
        return bool(
            frappe.db.exists("Trial Balance Submission",
                             {**base, "fiscal_year": ["<", period["fiscal_year"]]})
            or frappe.db.exists("Trial Balance Submission",
                                {**base, "fiscal_year": period["fiscal_year"],
                                 "fiscal_period": ["<", period["fiscal_period"]]})
        )

    def _cutoff_period(self, period):
        """The declared fiscal period the acquired balance sheet is measured at:
        the latest one strictly before the acquisition ``period`` in
        (fiscal_year, fiscal_period) order, any type (konsol#406). It is the
        last tuple the warehouse's line (0) sums, so for a P1 acquisition it is
        the previous year's Closing period when one is declared (its year-end
        close rows are in the read), else that year's last period. None when no
        declared period precedes the acquisition period."""
        rows = frappe.db.sql(
            "SELECT y.fiscal_year, p.fiscal_period, p.period_code, p.period_type "
            "FROM `tabEPM Fiscal Year Period` p "
            "JOIN `tabEPM Fiscal Year` y ON y.name = p.parent "
            "WHERE p.parentfield = 'periods' "
            "AND (y.fiscal_year < %(y)s OR (y.fiscal_year = %(y)s AND p.fiscal_period < %(p)s)) "
            "ORDER BY y.fiscal_year DESC, p.fiscal_period DESC LIMIT 1",
            {"y": period["fiscal_year"], "p": period["fiscal_period"]},
            as_dict=True,
        )
        if not rows:
            return None
        row = rows[0]
        return {
            "fiscal_year": int(row["fiscal_year"]),
            "fiscal_period": int(row["fiscal_period"]),
            "period_code": row["period_code"],
        }

    @staticmethod
    def _is_equity(account):
        """An acquired balance line is equity when the chart says so — never
        guessed from its amount."""
        return frappe.db.get_value("Main Account", account, "account_type") == "Equity"

    @staticmethod
    def _is_published_leaf(account):
        row = frappe.db.get_value("Main Account", account, ["status", "is_group"])
        return bool(row) and row[0] == "Published" and not row[1]

    def _deal(self):
        """The deal as ``required_accounts`` reads it, from the computed Result."""
        bargain = float(self.get("bargain_purchase_gain") or 0)
        return {
            "kind": "acquisition",
            "share_pct": float(self.share_acquired_pct or 0),
            "goodwill": -bargain if bargain > 0 else float(self.get("goodwill") or 0),
            "has_costs": bool(self._lines("costs")),
        }

    def _amendment_problems(self, root):
        """An amendment re-measures an approved deal: IFRS 3 allows that only
        within the measurement period, which the policy switches on (12
        months from the acquisition date) or off."""
        if not self.get("amended_from"):
            return []
        chosen = root.get("measurement_period") or "blank"
        if chosen != "12 months":
            return [
                f"{_PREFIX}amending an approved deal needs the Consolidation Policy's "
                f"Measurement Period set to 12 months on the group root; it is {chosen}."
            ]
        last_day = add_months(getdate(self.acquisition_date), 12)
        if getdate(nowdate()) > last_day:
            return [
                f"{_PREFIX}the 12-month measurement period for this acquisition ended on "
                f"{last_day}; record later changes as a Consolidation Journal."
            ]
        return []

    # -- what the approval creates -----------------------------------------

    def _ensure_ownership_period(self):
        """The acquisition starts an Ownership Period for the entity on the
        acquisition date (design 2a): update the period this deal already
        links, else create one or link the one already declared for that date,
        and carry the deal's figures onto it. Those fields are set only from
        here (``frappe.flags.from_business_combination`` lets them through the
        Ownership Period's guard).

        The link wins over the date: a migrated deal is dated by its source
        period's own ``acquisition_date``, which may differ from the period's
        ``effective_date``; matching by date would insert a second period
        overlapping the linked one.

        The deal owns the period it created OR submitted (``created``): a
        Draft period the approval submits has no approval behind it but this
        one, so undoing the approval cancels it again rather than leaving a
        submitted period standing with four blanked fields.

        The period is the acquirer's link (#117 pair 1): ``acquirer_node`` is
        written as its ``owner_node`` (created or Draft), and the period
        matched by date is the one of that owner, since another owner's
        period on the same date is another link."""
        existing = self._linked_period() or self._period_on_the_acquisition_date()
        deal_fields = {
            "acquisition_date": self.acquisition_date,
            "is_first_acquisition": int(self._is_first_acquisition(existing)),
            "acquisition_price": float(self.get("total_consideration") or 0),
            "fair_value_adjustment": float(self.get("fair_value_adjustments") or 0),
        }
        node = {"consolidation_group": self.consolidation_group, "data_area_id": self.acquired_entity}
        created = False
        frappe.flags.from_business_combination = True
        try:
            if existing:
                period = frappe.get_doc("Ownership Period", existing["name"])
                if int(existing["docstatus"]) == 0:
                    # A Draft period the approval submits says what the
                    # approved deal says. The deal is the source of the share
                    # and the date even when the Draft was declared by hand
                    # with other values: the approval measured this deal, and
                    # the period it starts must agree with it.
                    period.update({
                        **deal_fields,
                        "ownership_pct": self.share_acquired_pct,
                        "effective_date": self.acquisition_date,
                        "owner_node": self.get("acquirer_node"),
                    })
                    period.submit()
                    created = True
                else:
                    for field, value in deal_fields.items():
                        period.db_set(field, value)
                    sync_doctype_after_commit("Ownership Period", period.CH_TABLE, period.CH_FIELD_MAP)
            else:
                new_period = {
                    "doctype": "Ownership Period",
                    **node,
                    "owner_node": self.get("acquirer_node"),
                    "effective_date": self.acquisition_date,
                    "ownership_pct": self.share_acquired_pct,
                    "consolidation_method": self._consolidation_method(),
                    **deal_fields,
                }
                # A period this node already had on this date and cancelled
                # since (approve → cancel → amend → approve) still holds the
                # format: name; recorded as its amendment, the new one is
                # named after it (…-1) instead of colliding with it.
                cancelled = self._cancelled_period_on_the_acquisition_date()
                if cancelled:
                    new_period["amended_from"] = cancelled
                period = frappe.get_doc(new_period)
                period.insert()
                period.submit()
                created = True
        finally:
            frappe.flags.from_business_combination = False
        self.db_set("ownership_period", period.name)
        if created:
            # Remembered so a cancel knows whether to cancel the period
            # again or merely clear the figures it lent a pre-existing one.
            self.db_set("created_ownership_period", 1)

    def _undo_ownership_period(self):
        """Cancelling the approval undoes what ``_ensure_ownership_period``
        did to the linked Ownership Period. A period this deal CREATED or
        SUBMITTED is cancelled again (its own ``before_cancel`` keeps the
        closed-period gate, its own ``on_cancel`` re-syncs it); a period that
        was already submitted and only received the deal's figures keeps
        standing and gets the four deal fields cleared, with its own re-sync.
        Both under the flag the period's guard reads. No link, or a period
        deleted, Draft or already cancelled since: nothing to undo, skip (the
        cancel must still go through)."""
        name = self.get("ownership_period")
        if not name or not frappe.db.exists("Ownership Period", {"name": name, "docstatus": 1}):
            return
        frappe.flags.from_business_combination = True
        try:
            period = frappe.get_doc("Ownership Period", name)
            if int(self.get("created_ownership_period") or 0):
                period.cancel()
            else:
                for field, value in _DEAL_FIELD_RESET.items():
                    period.db_set(field, value)
                sync_doctype_after_commit("Ownership Period", period.CH_TABLE, period.CH_FIELD_MAP)
        finally:
            frappe.flags.from_business_combination = False

    def _consolidation_method(self):
        """A Business Combination is an acquisition of control, and control is
        presumed with more than half of the voting interest: above 50% the
        entity is fully consolidated. At 50% or below the deal records an
        investee under significant influence, so the period starts as
        equity-accounted; the method on the Ownership Period stays editable
        for the cases (potential voting rights, contractual control) the
        percentage alone does not decide."""
        return "full" if float(self.share_acquired_pct or 0) > 50 else "equity"

    def _linked_period(self):
        """The Ownership Period this deal links (``ownership_period``), as
        ``{name, docstatus}``, when it still exists and is not cancelled; else
        None (a blank or stale link falls back to the date lookup)."""
        linked = self.get("ownership_period")
        if not linked or not frappe.db.exists("Ownership Period", linked):
            return None
        return frappe.db.get_value(
            "Ownership Period",
            {"name": linked, "docstatus": ["<", 2]},
            ["name", "docstatus"],
            as_dict=True,
        )

    def _link_filters(self):
        """The acquirer's link into the acquired node: the period filters the
        date lookups below share. A blank acquirer (a deal saved before the
        field existed, or in a host test) matches any owner, as before."""
        filters = {"consolidation_group": self.consolidation_group,
                   "data_area_id": self.acquired_entity}
        if self.get("acquirer_node"):
            filters["owner_node"] = self.acquirer_node
        return filters

    def _period_on_the_acquisition_date(self):
        """The acquirer's Ownership Period declared for the acquisition date,
        as ``{name, docstatus}``, or None."""
        return frappe.db.get_value(
            "Ownership Period",
            {**self._link_filters(), "effective_date": self.acquisition_date, "docstatus": ["<", 2]},
            ["name", "docstatus"],
            as_dict=True,
        )

    def _cancelled_period_on_the_acquisition_date(self):
        """The name of the latest CANCELLED Ownership Period of this node on
        the acquisition date (an earlier approval of this deal, undone), or
        None. Latest by creation, not by name: the amendments are named …-1,
        …-2, … and as text ``…-9`` sorts above ``…-10``, so the tenth
        re-approval would amend the wrong one and collide (PR #202 third
        review 3). The newest is the last created."""
        rows = frappe.get_all(
            "Ownership Period",
            filters={**self._link_filters(), "effective_date": self.acquisition_date, "docstatus": 2},
            fields=["name"],
            order_by="creation desc",
            limit_page_length=1,
        )
        return rows[0].name if rows else None

    def _is_first_acquisition(self, existing=None):
        """No earlier submitted Ownership Period for this entity in this group.
        The period this deal itself updates is not an earlier one, whatever
        its effective date."""
        filters = {
            "consolidation_group": self.consolidation_group,
            "data_area_id": self.acquired_entity,
            "docstatus": 1,
            "effective_date": ["<", self.acquisition_date],
        }
        if existing:
            filters["name"] = ["!=", existing["name"]]
        return not frappe.db.exists("Ownership Period", filters)

    # -- warehouse -----------------------------------------------------------

    def _sync(self):
        """Header and the three child tables, once, after the commit."""
        sync_doctype_after_commit(self.doctype, self.CH_TABLE, self.CH_FIELD_MAP)
        for doctype, controller in self.CHILD_CONTROLLERS.items():
            sync_doctype_after_commit(doctype, controller.CH_TABLE, controller.CH_FIELD_MAP)


# -- Get Balances from Trial Balance (konsol#207) -------------------------------

#: The acquired entity's balances at the last period-end before the acquisition
#: period, per account: every (fiscal_year, fiscal_period) strictly before it
#: (all years, so a P1 acquisition reads the previous year through its Closing
#: period) summed over the dimensions. The same strict tuple comparison as the
#: warehouse's acquisition journal line (0), konsolidat
#: gold_business_combination_journal (konsol#406); reading the acquisition
#: period too eliminated equity the group P&L still carried. The last column is
#: the latest period with data, for the source note.
_TB_BEFORE_PERIOD_SQL = (
    "SELECT main_account, toFloat64(sum(period_net_amount)), max(is_pnl), "
    "max(fiscal_year * 100 + fiscal_period) "
    "FROM epm_gold.gold_trial_balance "
    "WHERE data_area_id = {entity:String} "
    "AND (fiscal_year < {y:UInt16} OR (fiscal_year = {y:UInt16} AND fiscal_period < {p:UInt16})) "
    "GROUP BY main_account FORMAT TSV"
)


def _read_tb_before(entity, fiscal_year, fiscal_period):
    """``(rows, latest)`` for the periods strictly before ``(fiscal_year,
    fiscal_period)``: ``rows`` as ``derive_acquired_balances`` reads them
    (amount kept as the warehouse's text, so no float rounding creeps in) and
    ``latest`` the highest ``fiscal_year * 100 + fiscal_period`` seen (0 when
    there are no rows)."""
    raw = execute(_TB_BEFORE_PERIOD_SQL, params={
        "param_entity": entity,
        "param_y": str(int(fiscal_year)),
        "param_p": str(int(fiscal_period)),
    })
    rows, latest = [], 0
    for line in (raw or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 4 or not parts[0]:
            continue
        rows.append({"main_account": parts[0], "amount": parts[1], "is_pnl": int(parts[2] or 0)})
        latest = max(latest, int(parts[3] or 0))
    return rows, latest


def _retained_earnings_of_chart(rows, entity, label):
    """The Published Retained Earnings Account of the chart the trial-balance
    rows' accounts belong to (one per chart, konsolidat#199), or None when that
    chart ticks none (the model then names what is missing). A site may carry
    several Published charts, so the account is never taken site-wide (PR #209
    review 3); rows spanning more than one chart are refused naming them. An
    account that is no Main Account, or has no chart, is refused by name first
    (PR #209 review 2, point 2): dropping it would blame a missing Retained
    Earnings Account or fail later on a bare Link error."""
    accounts = sorted({row["main_account"] for row in rows})
    if not accounts:
        return None
    chart_of = {row.name: row.chart_of_accounts for row in frappe.get_all(
        "Main Account", filters={"name": ["in", accounts]}, fields=["name", "chart_of_accounts"],
        limit_page_length=0)}
    unknown = [a for a in accounts if not chart_of.get(a)]
    if unknown:
        named = ", ".join(unknown[:10]) + (f" and {len(unknown) - 10} more" if len(unknown) > 10 else "")
        frappe.throw(
            f"{_PREFIX}The trial balance of {entity} holds accounts the chart does not have: {named}. "
            f"Add them to the chart (Main Account) first."
        )
    charts = sorted(set(chart_of.values()))
    if len(charts) > 1:
        frappe.throw(
            f"{_PREFIX}the trial balance of {entity} through {label} uses accounts of more than one "
            f"Chart of Accounts ({', '.join(charts)}); one trial balance belongs to one chart, whose "
            f"Retained Earnings Account takes the period's result."
        )
    if not charts:
        return None
    retained = frappe.get_all("Main Account", filters={"status": "Published", "is_retained_earnings": 1,
                                                       "chart_of_accounts": charts[0]},
                              pluck="name", limit_page_length=0)
    if len(retained) > 1:
        frappe.throw(
            f"{_PREFIX}more than one Published Main Account of Chart of Accounts {charts[0]} is ticked "
            f"Retained Earnings Account ({', '.join(sorted(retained))}); tick exactly one."
        )
    return retained[0] if retained else None


@frappe.whitelist(methods=["POST"])
def get_balances_from_trial_balance(name):
    """Replace a Draft deal's Acquired Balance Sheet with the acquired
    entity's warehouse trial balance through the last period before the
    acquisition period (konsol#406: the period-end the warehouse's acquisition
    journal measures the entity at; the unclosed result to that date folded
    into the chart's Retained Earnings Account) and place the declared Fair
    Value Adjustment Total: spread by
    the deal's Fair Value Allocation Profile when one is set (konsol#208),
    else on the group's Fair Value Adjustment Account; record where the lines
    came from and save. Returns the number of lines. Nothing is guessed: a
    missing trial balance, a total with no account to put it on, profile
    weights not adding up to 100, rows naming accounts the chart does not
    have, rows from more than one Chart of Accounts, two retained-earnings accounts in the rows' chart, or rows that do not
    balance are refused by name."""
    doc = frappe.get_doc("Business Combination", name)
    doc.check_permission("write")
    if int(doc.get("docstatus") or 0) != 0:
        frappe.throw(f"{_PREFIX}Only a Draft takes its balances from the trial balance.")
    # Pending Approval is docstatus 0 too, but only EPM Admin may edit it there
    # and a server save would not enforce that (PR #209 review 1).
    status = doc.get("status")
    if status != "Draft":
        frappe.throw(f"{_PREFIX}Only a Draft takes its balances from the trial balance; "
                     f"this deal is {status}.")
    period = doc._acquisition_period()
    year, number = period["fiscal_year"], period["fiscal_period"]
    acquisition_label = f"FY{year} P{number}"
    entity = doc.acquired_entity
    cutoff = doc._cutoff_period(period)
    if cutoff is None:
        frappe.throw(f"{_PREFIX}{entity} has no submitted trial balance before {acquisition_label}: "
                     f"no declared fiscal period precedes the acquisition period.")
    label = f"FY{cutoff['fiscal_year']} P{cutoff['fiscal_period']}"
    if not doc._has_tb_before(period):
        frappe.throw(f"{_PREFIX}{entity} has no submitted trial balance through {label}, the last period "
                     f"before the acquisition period {acquisition_label}; the acquired balance sheet is "
                     f"measured at that period-end.")

    fva_total = Decimal(str(doc.get("fair_value_adjustment_total") or 0)).quantize(_CENT)
    fva_lines, placement = [], ""
    profile_name = doc.get("fair_value_allocation_profile")
    if fva_total and profile_name:
        # konsol#208: the profile's weights spread the total, to the cent.
        profile = frappe.get_doc("Fair Value Allocation Profile", profile_name)
        weights = [(line.main_account, line.weight) for line in (profile.lines or [])]
        try:
            fva_lines = split_by_weights(fva_total, weights)
        except ValueError as e:
            frappe.throw(f"{e} (Fair Value Allocation Profile {profile_name})")
        placement = f"spread by profile {profile_name} over {', '.join(a for a, _ in fva_lines)}"
    elif fva_total:
        root = doc._root()
        fva_account = root.get("fair_value_adjustment_account")
        if not fva_account:
            frappe.throw(
                f"{_PREFIX}a Fair Value Adjustment Total of {fva_total:.2f} needs the Consolidation "
                f"Policy's Fair Value Adjustment Account on the group root {root.get('name')}; it is blank."
            )
        fva_lines = [(fva_account, fva_total)]
        placement = f"placed on {fva_account}"

    rows, latest = _read_tb_before(entity, year, number)
    retained_account = _retained_earnings_of_chart(rows, entity, label)
    lines, found = derive_acquired_balances(rows, retained_account, fva_lines, label)
    if found:
        frappe.throw("<br>".join(found))

    doc.set("acquired_balances", [
        {"main_account": line["main_account"], "book_amount": float(line["book_amount"]),
         "fair_value_adjustment": float(line["fair_value_adjustment"]), "note": line["note"]}
        for line in lines
    ])
    latest_year, latest_period = divmod(latest, 100)
    source = (f"Derived {nowdate()} from the warehouse trial balance of {entity} through {label}, "
              f"the last period before the acquisition period {acquisition_label} "
              f"(latest period with data: FY{latest_year} P{latest_period}).")
    if retained_account:
        source += f" The period's result is folded into {retained_account}."
    if fva_lines:
        source += f" Fair value adjustment {fva_total:.2f} {placement}."
    doc.balance_sheet_source = source
    doc.save()
    return len(lines)
