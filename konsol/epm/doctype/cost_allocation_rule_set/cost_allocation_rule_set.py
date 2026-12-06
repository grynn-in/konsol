"""Cost Allocation Rule Set: who allocates what to whom (konsol#269, K4).

validate builds the pure model's RuleSet from the document and lists every
error in one refusal. The frappe reads are small helpers so tests can stub them.

Phase 2b-2 (Q5 = 5B, Deepak Pai 13 Nov 2026; Q1, Q4 and Q6 = A, 27 Nov 2026):
each rule has a basis. Share of Pool splits the sender's whole pool; Declared
Rate charges a rate per driver unit, held on the Rates table by step in dated
windows that may not overlap. A Declared Rate step needs Declared Allocation
Account mode, because the charge is credited to the sender on that account.

konsol#755: a Cost Pool Account (or an account under a pool heading) and the
Allocation Account may not be intercompany (Main Account.allow_ic): consolidation
eliminates those balances, so the group view would count the allocated cost
twice. Checked on an Active save; the run re-checks at its approval. An Account
Set driver is not checked: nothing is posted on its accounts.

konsol#757 review M3 and m5: under Declared Allocation Account mode the Cost
Pool Accounts (their posting accounts) and the Allocation Account must
translate at one method (Main Account.fx_method; blank is closing), because an
allocation reclassifies amounts already translated and must create no exchange
difference (IAS 21; the year-end close's rule, konsolidat#259-1); and the
Allocation Account may not be a Balance Sheet account, which the consolidation
retranslates. Active saves only; the run re-checks both at its approval.
"""
from fractions import Fraction

import frappe
from frappe.model.document import Document

from konsol import cost_allocation_model as model


def _dimension_state(dimension):
    """(status, in_budget) of a Dimension, (None, 0) when it does not exist."""
    row = frappe.db.get_value("Dimension", dimension, ["status", "in_budget"], as_dict=True)
    if not row:
        return (None, 0)
    return (row.get("status"), row.get("in_budget") or 0)


def _dimension_members(dimension):
    """Member values of a dimension (shared helper: no page cap, no user check)."""
    from konsol.cost_allocation_members import dimension_members

    return dimension_members(dimension)


def _driver_dimensions(drivers):
    """{driver: dimension} for the named Cost Allocation Drivers that exist."""
    if not drivers:
        return {}
    rows = frappe.get_all("Cost Allocation Driver", filters={"name": ["in", list(drivers)]},
                          fields=["name", "dimension"])
    return {r["name"]: r["dimension"] for r in rows}


def _intercompany_under(accounts):
    """{declared account: [intercompany accounts it covers]} for the named Main
    Accounts that declare allow_ic, or have an account under them that does
    (nested set lft/rgt). A leaf with allow_ic names itself; a heading answers
    the allow_ic leaves under it in tree order; a clean account is left out,
    and so is an unknown one (the Link check refuses that) (konsol#755)."""
    out = {}
    for acc in accounts:
        row = frappe.db.get_value("Main Account", acc, ["lft", "rgt", "allow_ic"], as_dict=True)
        if not row:
            continue
        if row.allow_ic:
            out[acc] = [acc]
            continue
        found = frappe.get_all("Main Account",
                               filters={"allow_ic": 1, "lft": [">=", row.lft], "rgt": ["<=", row.rgt]},
                               pluck="name", order_by="lft")
        if found:
            out[acc] = found
    return out


def _translation_facts_under(accounts):
    """{declared account: {"leaves": [(posting account, fx_method), ...],
    "statement_section": the declared account's}} for the named Main Accounts.
    A posting account answers itself; a heading answers the posting accounts
    under it in tree order (nested set lft/rgt); an unknown account is left out
    (the Link check refuses that) (konsol#757 review M3, m5)."""
    out = {}
    for acc in accounts:
        row = frappe.db.get_value("Main Account", acc,
                                  ["lft", "rgt", "is_group", "fx_method", "statement_section"], as_dict=True)
        if not row:
            continue
        if row.is_group:
            leaves = frappe.get_all("Main Account",
                                    filters={"is_group": 0, "lft": [">=", row.lft], "rgt": ["<=", row.rgt]},
                                    fields=["name", "fx_method"], order_by="lft")
            out[acc] = {"leaves": [(l.name, l.fx_method) for l in leaves],
                        "statement_section": row.statement_section}
        else:
            out[acc] = {"leaves": [(acc, row.fx_method)], "statement_section": row.statement_section}
    return out


def _rows(table):
    return [r.as_dict() if hasattr(r, "as_dict") else dict(r.__dict__) for r in table or []]


class CostAllocationRuleSet(Document):
    def validate(self):
        errors = self._dimension_errors()
        if not errors:
            errors = self._model_errors()
        errors += self._intercompany_errors()
        errors += self._translation_errors()
        if errors:
            frappe.throw("<br>".join(errors))

    def _translation_errors(self):
        """konsol#757 review M3, m5 and round 2 m-d: under Declared Allocation
        Account mode, every posting account of the Cost Pool Accounts and the
        Allocation Account translate at one method (blank fx_method is
        closing), the Allocation Account is not a Balance Sheet account, and it
        does not translate at the historical rate (no trial balance row, no
        tranche: the group view would have no rate for it). Both legs of an
        allocation are amounts the consolidation has already translated, so a
        rate difference between them would be an exchange difference the
        allocation invents (IAS 21); the warehouse's conserved check names such
        a slice and both rates, and this refuses it before a run exists.
        Active saves only, as the intercompany rule: a Draft or Inactive rule
        set from before this rule stays editable. One chart read for the pool
        and the allocation account together; Sender's Own Accounts is not
        checked (a line stays on its account, so both legs translate alike)."""
        if getattr(self, "status", None) != "Active":
            return []
        if getattr(self, "receiver_account_mode", None) != model.DECLARED_ACCOUNT:
            return []
        allocation = getattr(self, "allocation_account", None) or None
        if not allocation:
            return []
        pool = [r["main_account"] for r in _rows(getattr(self, "accounts", None)) if r.get("main_account")]
        asked = list(dict.fromkeys(pool + [allocation]))
        facts = _translation_facts_under(asked)
        alloc = facts.get(allocation) or {"leaves": [], "statement_section": ""}
        alloc_method = alloc["leaves"][0][1] if alloc["leaves"] else ""
        errors = model.translation_method_errors(
            {a: facts[a]["leaves"] for a in pool if a in facts}, allocation, alloc_method)
        bs = model.balance_sheet_allocation_account_error(allocation, alloc.get("statement_section"))
        if bs:
            errors.append(bs)
        hist = model.historical_allocation_account_error(allocation, alloc_method)
        if hist:
            errors.append(hist)
        return errors

    def _intercompany_errors(self):
        """konsol#755: a Cost Pool Account (or an account under a pool heading)
        and the Allocation Account may not be intercompany. Consolidation
        eliminates those balances, so allocated cost on one would be counted
        twice in the group view, or show a cost the group does not have. One
        chart read for the pool and the allocation account together; the
        Account Set drivers are not checked (their accounts are a statistic,
        nothing is posted on them).

        Active saves only (review m1 on konsol#756): a run needs an Active rule
        set, so that is where the group view is at stake. A Draft or Inactive
        save is allowed, so a rule set from before this rule can be edited and
        retired; activating it is refused until the account is changed."""
        if getattr(self, "status", None) != "Active":
            return []
        pool = [r["main_account"] for r in _rows(getattr(self, "accounts", None)) if r.get("main_account")]
        allocation = getattr(self, "allocation_account", None) or None
        asked = list(dict.fromkeys(pool + ([allocation] if allocation else [])))
        if not asked:
            return []
        ic = _intercompany_under(asked)
        return model.intercompany_account_errors(
            {a: ic[a] for a in pool if a in ic},
            allocation if allocation in ic else None)

    def _dimension_errors(self):
        status, in_budget = _dimension_state(self.allocation_dimension)
        errors = []
        if status != "Published":
            errors.append(f"Dimension {self.allocation_dimension} is {status or 'not found'}; "
                          "a cost allocation rule set needs a Published dimension.")
        elif not in_budget:
            errors.append(f"Dimension {self.allocation_dimension} is not In Budget; "
                          "a cost allocation rule set needs a dimension marked Include in Budget (In Budget).")
        return errors

    def _model_errors(self):
        """Structure (the model's validate), the rules' bases and rate rows
        (rate_errors) and, when those pass, a Reciprocal closed loop, in one
        list. A Declared Rate step under Reciprocal is allowed here: the run
        computes it (a rate sender leaves the linear system and acts as an exit)."""
        rules = [{"step": r["step"], "sender_member": r["sender_member"], "driver": r["driver"],
                  "basis": r.get("basis")}
                 for r in _rows(self.rules)]
        receivers = [{"step": r["step"], "receiver_member": r["receiver_member"]}
                     for r in _rows(self.receivers)]
        rates = [{"step": r["step"], "rate": r.get("rate"), "effective_from": r.get("effective_from"),
                  "effective_to": r.get("effective_to")}
                 for r in _rows(getattr(self, "rates", None))]
        from konsol.cost_allocation_members import MemberReadError

        try:
            members = _dimension_members(self.allocation_dimension)
        except MemberReadError as exc:
            return [f"Cost Allocation Rule Set: {exc}"]
        rs = model.RuleSet(
            entity=self.entity,
            dimension=self.allocation_dimension,
            method=self.method,
            receiver_account_mode=self.receiver_account_mode,
            allocation_account=self.allocation_account or "",
            rules=[{k: r[k] for k in ("step", "sender_member", "driver")} for r in rules],
            receivers=receivers,
            dimension_members=members,
            driver_dimensions=_driver_dimensions(sorted({r["driver"] for r in rules})),
        )
        errors = model.validate(rs)
        errors += model.rate_errors(rules, rates, self.receiver_account_mode)
        if not errors and rs.method == model.RECIPROCAL:
            errors += self._closed_loop_errors(rules, receivers)
        return errors

    def _closed_loop_errors(self, rules, receivers):
        """Refuse at save a Reciprocal loop whose cost can never leave. Whether
        a receiver is reachable depends on weights only through "positive", so
        equal weights decide it with no statistics: if even those cannot exit,
        no statistic can. A loop that only zero statistics close is refused at
        Compute (compute_weights_on builds the coefficient rows) and again at
        submit.

        ``rules`` carry their basis: a Declared Rate sender is an exit for the
        model (its outflow is fixed by its rate, so it is outside the linear
        system), as at Compute. The check runs only after rate_errors has
        validated the real rates, so each rate step gets a placeholder rate of
        1 and one unit per receiver: enough for reachability, which does not
        depend on their values. A rule without a basis is Share of Pool, the
        field's default, as in rate_errors."""
        steps = model.build_steps(
            [dict(r, basis=r.get("basis") or model.SHARE_OF_POOL,
                  rate=Fraction(1) if r.get("basis") == model.DECLARED_RATE else None)
             for r in rules],
            receivers)
        weights = {(st.step, r): Fraction(1, len(st.receivers)) for st in steps for r in st.receivers}
        units = {(st.step, r): Fraction(1) for st in steps if st.basis == model.DECLARED_RATE
                 for r in st.receivers}
        try:
            model.reciprocal_coefficients(steps, weights, units)
        except model.CostAllocationError as exc:
            return exc.errors
        return []
