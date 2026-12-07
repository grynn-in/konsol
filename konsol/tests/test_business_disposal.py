"""Business Disposal (konsolidat#198, design 2a): the disposal is a declared
input, the policy lives on the Consolidation Group root, and only the
accounting mechanics are programmed. Host-run.

Three parts: the JSON shape (parent, Proceeds child, workflow, INSTALLED), the
pure ``konsol.business_disposal_model`` (totals and the refusal sentences), and
the controller loaded by file path against a stub frappe (the pattern of
test_business_combination.py): an in-memory site with declared periods, the
group root, Closing rates, the chart and the entity's Ownership Periods, that
records what the controller writes (the closed period, syncs, the flag).
"""
import datetime
import importlib
import importlib.util
import json
import os
import re
import sys
import types
from decimal import Decimal

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(APP_DIR)
DOCTYPE_DIR = os.path.join(APP_DIR, "consolidation", "doctype")
PATH = os.path.join(DOCTYPE_DIR, "business_disposal", "business_disposal.py")

HEADER_TABLE = "epm_staging.business_disposals"
CHILD_TABLE = "epm_staging.business_disposal_proceeds"
CHILD_FOLDER = "business_disposal_proceeds"
CHILD_NAME = "Business Disposal Proceeds"


# -- the JSON shape ------------------------------------------------------------

def _json(folder, filename=None):
    path = os.path.join(DOCTYPE_DIR, folder, (filename or folder) + ".json")
    with open(path) as f:
        return json.load(f)


def _fields(doc):
    return {f["fieldname"]: f for f in doc["fields"]}


def test_every_doctype_folder_is_a_package_with_json_and_controller():
    for folder in ("business_disposal", CHILD_FOLDER):
        base = os.path.join(DOCTYPE_DIR, folder)
        for name in ("__init__.py", folder + ".json", folder + ".py"):
            assert os.path.exists(os.path.join(base, name)), f"{folder}/{name} missing"


def test_business_disposal_header_shape():
    doc = _json("business_disposal")
    assert doc["name"] == "Business Disposal"
    assert doc["doctype"] == "DocType"
    assert doc["module"] == "Consolidation"
    assert doc["is_submittable"] == 1
    assert doc.get("istable", 0) == 0
    assert doc["autoname"] == "format:BD-{consolidation_group}-{disposed_entity}-{disposal_date}"
    assert doc["title_field"] == "disposed_entity"
    assert doc["track_changes"] == 1


def test_deal_tab_carries_the_declared_inputs():
    fields = _fields(_json("business_disposal"))
    assert fields["tab_deal"]["fieldtype"] == "Tab Break"
    expected = {
        "consolidation_group": ("Data", None),
        "disposed_entity": ("Link", "Entity"),
        "disposal_date": ("Date", None),
        "share_disposed_pct": ("Percent", None),
        "proceeds_currency": ("Link", "ISO Currency"),
    }
    for fn, (ftype, options) in expected.items():
        assert fields[fn]["fieldtype"] == ftype, fn
        assert fields[fn].get("reqd") == 1, f"{fn} is always required"
        if options:
            assert fields[fn]["options"] == options, fn
    # Must be 0: said by a sentence on validate, never by a default.
    retained = fields["retained_interest_pct"]
    assert retained["fieldtype"] == "Percent"
    assert retained.get("reqd", 0) == 0
    assert "default" not in retained
    assert "Must be 0" not in retained["description"]
    assert "not supported yet" not in retained["description"]
    assert fields["share_disposed_pct"]["label"] == "Share Sold %"
    assert "sold" in fields["share_disposed_pct"]["description"].lower()
    assert fields["ownership_period"]["fieldtype"] == "Link"
    assert fields["ownership_period"]["options"] == "Ownership Period"
    assert fields["ownership_period"]["read_only"] == 1


def test_retained_interest_section_on_the_disposal_tab():
    doc = _json("business_disposal")
    fields = _fields(doc)
    order = [f["fieldname"] for f in doc["fields"]]
    section = fields["retained_interest_section"]
    assert section["fieldtype"] == "Section Break" and section["label"] == "Retained Interest"
    assert section["depends_on"] == "eval:doc.retained_interest_pct > 0"
    tab_result_at = order.index("tab_result")
    assert order.index("tab_deal") < order.index("retained_interest_section") < tab_result_at
    mandatory = 'eval:doc.retained_interest_pct > 0'
    expected = {
        "retained_interest_method": ("Select", None),
        "retained_interest_fair_value": ("Currency", None),
        "retained_interest_currency": ("Link", "ISO Currency"),
        "retained_ownership_period": ("Link", "Ownership Period"),
    }
    for fn, (ftype, options) in expected.items():
        f = fields[fn]
        assert f["fieldtype"] == ftype, fn
        assert f.get("options") == options or options is None, fn
        assert f.get("description"), f"{fn}: help text"
        assert f["label"] == f["label"].title().replace("Of", "of") or f["label"][0].isupper(), fn
        assert order.index("retained_interest_section") < order.index(fn) < tab_result_at, fn
    assert fields["retained_interest_method"]["options"] == "\nequity\nnone"
    for fn in ("retained_interest_method", "retained_interest_fair_value", "retained_interest_currency"):
        assert fields[fn]["mandatory_depends_on"] == mandatory, fn
        assert not fields[fn].get("reqd"), fn
        assert "default" not in fields[fn], fn
    assert fields["retained_ownership_period"]["read_only"] == 1
    # the group-currency figure sits with the proceeds on the Result tab
    group_fv = fields["retained_interest_fair_value_group"]
    assert group_fv["fieldtype"] == "Currency" and group_fv["read_only"] == 1
    assert order.index("tab_result") < order.index("retained_interest_fair_value_group")


def test_proceeds_table_and_read_only_result():
    fields = _fields(_json("business_disposal"))
    assert fields["proceeds"]["fieldtype"] == "Table"
    assert fields["proceeds"]["options"] == CHILD_NAME
    assert fields["proceeds"]["reqd"] == 1, "a disposal has at least one proceeds line"
    assert fields["tab_result"]["fieldtype"] == "Tab Break"
    assert fields["total_proceeds"]["fieldtype"] == "Currency"
    assert fields["total_proceeds"]["read_only"] == 1
    assert "default" not in fields["total_proceeds"]
    # The proceeds land on the group's Deal Settlement Account (the field is
    # still `disposal_proceeds_account`; the label moved with its meaning).
    assert "Deal Settlement Account" in fields["total_proceeds"]["description"]
    assert "Disposal Proceeds Account" not in fields["total_proceeds"]["description"]


def test_status_is_the_workflow_state_and_the_document_can_be_amended():
    doc = _json("business_disposal")
    fields = _fields(doc)
    assert fields["status"]["fieldtype"] == "Select"
    assert fields["status"]["options"] == "Draft\nPending Approval\nApproved\nCancelled"
    assert fields["status"]["read_only"] == 1
    assert fields["description"]["fieldtype"] == "Small Text"
    assert fields["amended_from"]["fieldtype"] == "Link"
    assert fields["amended_from"]["options"] == "Business Disposal"
    assert fields["amended_from"]["read_only"] == 1
    for f in fields.values():
        assert "default" not in f or f["fieldname"] == "status", f["fieldname"]
    roles = {p["role"]: p for p in doc["permissions"]}
    assert roles["EPM Admin"]["submit"] == 1 and roles["EPM Admin"]["cancel"] == 1
    assert roles["EPM Analyst"]["create"] == 1 and roles["EPM Analyst"].get("submit", 0) == 0
    assert roles["EPM User"].get("write", 0) == 0


def test_reopen_data_records_what_the_period_held_before_the_close():
    """PR #202 finding 4: cancelling the approval must give the Ownership
    Period back what it held before the disposal closed it, not blank it. The
    approval records those values on the disposal in a hidden, read-only
    section; the cancel restores exactly them."""
    doc = _json("business_disposal")
    fields = _fields(doc)
    assert fields["reopen_section"]["fieldtype"] == "Section Break"
    assert fields["reopen_section"]["label"] == "Reopen Data"
    assert fields["reopen_section"]["hidden"] == 1
    expected = {"previous_end_date": "Date", "previous_is_disposal": "Check",
                "previous_disposal_date": "Date", "previous_disposal_price": "Currency"}
    order = [f["fieldname"] for f in doc["fields"]]
    for fn, ftype in expected.items():
        assert fields[fn]["fieldtype"] == ftype, fn
        assert fields[fn]["read_only"] == 1, f"{fn} is set by the approval"
        assert fields[fn]["no_copy"] == 1, f"{fn} belongs to this approval, not an amendment"
        assert order.index(fn) > order.index("reopen_section"), fn
        assert "before" in fields[fn]["description"].lower(), fn


def test_proceeds_child_fields():
    doc = _json(CHILD_FOLDER)
    assert doc["name"] == CHILD_NAME
    assert doc["module"] == "Consolidation"
    assert doc["istable"] == 1
    assert doc.get("is_submittable", 0) == 0
    fields = _fields(doc)
    assert fields["component"]["fieldtype"] == "Select"
    assert fields["component"]["options"] == "Cash\nDeferred\nContingent\nOther"
    assert fields["component"]["reqd"] == 1
    assert fields["amount"]["fieldtype"] == "Currency" and fields["amount"]["reqd"] == 1
    assert fields["currency"]["fieldtype"] == "Link" and fields["currency"]["options"] == "ISO Currency"
    assert fields["currency"]["reqd"] == 1
    assert fields["settlement_date"]["fieldtype"] == "Date" and fields["settlement_date"].get("reqd", 0) == 0
    assert fields["description"]["fieldtype"] == "Data" and fields["description"].get("reqd", 0) == 0


def test_workflow_copies_the_approval_shape_and_is_installed():
    wf = _json("business_disposal", "business_disposal_workflow")
    assert wf["doctype"] == "Workflow"
    assert wf["document_type"] == "Business Disposal"
    assert wf["workflow_name"] == "Business Disposal Workflow"
    assert wf["is_active"] == 1
    assert wf["workflow_state_field"] == "status"
    states = {s["state"]: s for s in wf["states"]}
    assert set(states) == {"Draft", "Pending Approval", "Approved", "Cancelled"}
    assert states["Draft"]["doc_status"] == "0" and states["Draft"]["allow_edit"] == "EPM Analyst"
    assert states["Pending Approval"]["doc_status"] == "0" and states["Pending Approval"]["allow_edit"] == "EPM Admin"
    assert states["Approved"]["doc_status"] == "1" and states["Approved"]["allow_edit"] == "EPM Admin"
    transitions = {(t["state"], t["action"]): t["next_state"] for t in wf["transitions"]}
    assert transitions == {("Draft", "Send for Approval"): "Pending Approval",
                           ("Pending Approval", "Reject"): "Draft",
                           ("Pending Approval", "Approve"): "Approved"}
    with open(os.path.join(APP_DIR, "workflows.py")) as f:
        src = f.read()
    installed = re.findall(r'"([^"]+)"', src.split("INSTALLED = (")[1].split(")")[0])
    assert "Business Disposal" in installed
    assert "Business Combination" in installed and "Consolidation Journal" in installed


def test_a_cancelled_disposal_is_marked_cancelled():
    """Frappe's `set_workflow_state_on_action` writes the state whose
    `doc_status` is "2" when a document is cancelled; without one the disposal
    keeps saying "Approved" after its cancel (PR #202 finding 2). Cancel drives
    the state, so no transition leads into it."""
    wf = _json("business_disposal", "business_disposal_workflow")
    cancelled = [s for s in wf["states"] if s["doc_status"] == "2"]
    assert len(cancelled) == 1, "exactly one cancelled state"
    assert cancelled[0]["state"] == "Cancelled"
    assert cancelled[0]["allow_edit"] == "EPM Admin"
    assert not [t for t in wf["transitions"] if t["next_state"] == "Cancelled"], "cancel is not a transition"
    assert "Cancelled" in _fields(_json("business_disposal"))["status"]["options"].split("\n")


# -- the pure model --------------------------------------------------------------

def _model():
    return importlib.import_module("konsol.business_disposal_model")


ROOT_IFRS = {
    "name": "ZZG", "consolidation_group": "ZZG", "reporting_currency": "EUR",
    "accounting_framework": "IFRS", "framework_note": "", "goodwill_method": "partial",
    "goodwill_treatment": "Impairment only", "goodwill_amortisation_years": 0,
    "acquisition_costs_treatment": "Expense", "measurement_period": "Off",
    "bargain_purchase": "Recognise gain", "partial_period_treatment": "Whole period",
    "goodwill_account": "ZZ1800", "fair_value_adjustment_account": "ZZ1810",
    "investment_account": "ZZ1500", "nci_account": "ZZ3900",
    "bargain_purchase_gain_account": "ZZ4900", "disposal_gain_loss_account": "ZZ4950",
    "disposal_proceeds_account": "ZZ1900", "goodwill_amortisation_expense_account": "",
    "acquisition_costs_account": "ZZ6900",
}
HEADER = {"consolidation_group": "ZZG", "disposed_entity": "ZZE", "disposal_date": "2025-12-31",
          "share_disposed_pct": 80, "retained_interest_pct": 0, "proceeds_currency": "EUR"}
CASH_9000 = [{"component": "Cash", "amount": 9000, "currency": "EUR"}]
ROOT_RETAINED = dict(ROOT_IFRS, retained_interest_account="ZZ1600")
EUR_ONLY = lambda currency: 1.0 if currency == "EUR" else None  # noqa: E731


def _facts(**over):
    facts = {"current_holding_pct": 80, "rate_to_group": EUR_ONLY, "is_published_leaf": lambda a: True}
    facts.update(over)
    return facts


def test_totals_sums_the_proceeds_translated_by_the_callback():
    m = _model()
    rate = lambda c: {"EUR": 1.0, "USD": 0.9}[c]  # noqa: E731
    lines = [{"component": "Cash", "amount": 8000, "currency": "EUR"},
             {"component": "Deferred", "amount": 1000, "currency": "USD"},
             {"component": "Contingent", "amount": 100}]  # no currency: the header's
    result = m.totals(HEADER, lines, rate)
    assert result["total_proceeds"] == Decimal("9000.00")
    assert isinstance(result["total_proceeds"], Decimal)


def test_totals_refuses_a_currency_with_no_rate_by_name():
    m = _model()
    try:
        m.totals(HEADER, [{"component": "Cash", "amount": 1, "currency": "USD"}], EUR_ONLY)
    except ValueError as e:
        assert "USD" in str(e)
    else:
        raise AssertionError("expected ValueError")


EQUITY_REFUSAL = ("ZZE is held at the equity method in ZZG on 2025-12-31; disposing of an associate is not "
                  "supported yet (konsolidat#310 K2.4).")


def test_a_disposal_of_an_entity_held_at_the_equity_method_is_refused_by_name():
    # Standing rule (refuse/report principle), NOT Deepak Pai's pick: konsolidat#310 K2.4c-S. The disposal
    # journal derecognises neither the equity-method investment nor a kept stake, so the proceeds would
    # book as pure gain. Refused like a joint operation until an associate disposal is built.
    m = _model()
    found = m.problems(HEADER, CASH_9000, ROOT_IFRS, _facts(holding_method="equity"))
    assert any(EQUITY_REFUSAL in sentence for sentence in found), found
    for method in ("full", "proportional", "", None):
        assert not any("equity method" in sentence
                       for sentence in m.problems(HEADER, CASH_9000, ROOT_IFRS, _facts(holding_method=method)))
    # a fact the controller did not give is no refusal (the other tests build facts without it)
    assert not any("equity method" in s for s in m.problems(HEADER, CASH_9000, ROOT_IFRS, _facts()))


def test_a_full_disposal_at_the_current_holding_has_no_problems():
    m = _model()
    assert m.problems(HEADER, CASH_9000, ROOT_IFRS, _facts()) == []
    # A disposal with no proceeds is a real case (the warehouse names it by a warning).
    zero = [{"component": "Cash", "amount": 0, "currency": "EUR"}]
    assert m.problems(HEADER, zero, ROOT_IFRS, _facts()) == []


def test_at_least_one_proceeds_line_and_no_negative_amount():
    m = _model()
    found = m.problems(HEADER, [], ROOT_IFRS, _facts())
    assert any("at least one Proceeds line" in s for s in found), found
    found = m.problems(HEADER, [{"component": "Cash", "amount": -5, "currency": "EUR"}], ROOT_IFRS, _facts())
    assert any("Proceeds line 1 (Cash)" in s and "below 0" in s for s in found), found


RETAINED = dict(HEADER, share_disposed_pct=60, retained_interest_pct=20,
                retained_interest_method="equity", retained_interest_fair_value=360,
                retained_interest_currency="EUR")


def test_a_disposal_that_keeps_an_interest_is_accepted_when_share_plus_retained_is_the_holding():
    m = _model()
    assert m.problems(RETAINED, CASH_9000, ROOT_RETAINED, _facts()) == []
    for method in ("equity", "none"):
        assert m.problems(dict(RETAINED, retained_interest_method=method), CASH_9000, ROOT_RETAINED, _facts()) == []
    assert not any("not supported yet" in s for s in m.problems(RETAINED, CASH_9000, ROOT_RETAINED, _facts()))


def test_share_plus_retained_must_equal_the_holding():
    m = _model()
    found = m.problems(dict(RETAINED, retained_interest_pct=10), CASH_9000, ROOT_RETAINED, _facts())
    assert any("Share Sold 60% plus Retained Interest 10% must equal the group's current holding "
               "of 80% in ZZE" in s for s in found), found
    # no retained interest: the share sold alone must be the holding
    found = m.problems(dict(HEADER, share_disposed_pct=60), CASH_9000, ROOT_IFRS, _facts())
    assert any("Share Sold 60% plus Retained Interest 0% must equal" in s for s in found), found


def test_a_negative_retained_interest_is_refused():
    m = _model()
    found = m.problems(dict(RETAINED, retained_interest_pct=-5), CASH_9000, ROOT_RETAINED, _facts())
    assert any("Retained Interest must not be below 0" in s for s in found), found


def test_a_retained_interest_needs_a_method_a_fair_value_and_a_currency():
    m = _model()
    found = m.problems(dict(RETAINED, retained_interest_method=""), CASH_9000, ROOT_RETAINED, _facts())
    assert any("Retained Interest Method is required when an interest is retained (equity or none)" in s
               for s in found), found
    found = m.problems(dict(RETAINED, retained_interest_method="fvtpl"), CASH_9000, ROOT_RETAINED, _facts())
    assert any('Retained Interest Method "fvtpl" is not one of equity, none' in s for s in found), found
    found = m.problems(dict(RETAINED, retained_interest_fair_value=None), CASH_9000, ROOT_RETAINED, _facts())
    assert any("Retained Interest Fair Value is required when an interest is retained" in s for s in found), found
    found = m.problems(dict(RETAINED, retained_interest_fair_value=-1), CASH_9000, ROOT_RETAINED, _facts())
    assert any("Retained Interest Fair Value must not be below 0" in s for s in found), found
    found = m.problems(dict(RETAINED, retained_interest_currency=""), CASH_9000, ROOT_RETAINED, _facts())
    assert any("Retained Interest Currency is required when an interest is retained" in s for s in found), found


def test_with_no_retained_interest_a_currency_left_set_is_refused():
    """PR #759 finding 3: the currency goes with a retained interest only."""
    m = _model()
    found = m.problems(dict(HEADER, retained_interest_currency="EUR"), CASH_9000, ROOT_IFRS, _facts())
    assert any("Retained Interest Currency must be blank when Retained Interest % is 0" in s
               for s in found), found
    assert m.problems(dict(HEADER, retained_interest_currency=""), CASH_9000, ROOT_IFRS, _facts()) == []


def test_a_fair_value_of_zero_is_allowed():
    m = _model()
    assert m.problems(dict(RETAINED, retained_interest_fair_value=0), CASH_9000, ROOT_RETAINED, _facts()) == []


def test_with_no_retained_interest_a_method_or_fair_value_left_set_is_refused():
    m = _model()
    found = m.problems(dict(HEADER, retained_interest_method="equity"), CASH_9000, ROOT_IFRS, _facts())
    assert any("Retained Interest Method must be blank when Retained Interest % is 0" in s for s in found), found
    found = m.problems(dict(HEADER, retained_interest_fair_value=100), CASH_9000, ROOT_IFRS, _facts())
    assert any("Retained Interest Fair Value must be blank when Retained Interest % is 0" in s
               for s in found), found
    assert m.problems(dict(HEADER, retained_interest_method="", retained_interest_fair_value=0),
                      CASH_9000, ROOT_IFRS, _facts()) == []


def test_the_retained_interest_account_is_required_when_an_interest_is_retained():
    m = _model()
    root = dict(ROOT_RETAINED, retained_interest_account="")
    found = m.problems(RETAINED, CASH_9000, root, _facts())
    assert any("Retained Interest Account is required" in s for s in found), found
    # a plain full disposal does not need it
    assert m.problems(HEADER, CASH_9000, dict(ROOT_IFRS, retained_interest_account=""), _facts()) == []


PRORATE_REFUSAL = (
    "Business Disposal: Disposing of a partly owned subsidiary part-way through a period is not "
    "supported yet under Pro-rate by days; set Partial Period Treatment to Whole period or "
    "dispose of it at a period end."
)


def test_a_partly_owned_subsidiary_disposed_mid_period_under_prorate_is_refused_by_name():
    m = _model()
    root = dict(ROOT_RETAINED, partial_period_treatment="Pro-rate by days")
    facts = _facts(current_holding_pct=80, disposal_period_end="2025-12-31")
    header = dict(RETAINED, disposal_date="2025-12-15")
    assert PRORATE_REFUSAL in m.problems(header, CASH_9000, root, facts)
    # at the period end, wholly owned, or another treatment: not refused
    assert PRORATE_REFUSAL not in m.problems(dict(header, disposal_date="2025-12-31"), CASH_9000, root, facts)
    full = dict(HEADER, share_disposed_pct=100, disposal_date="2025-12-15")
    assert PRORATE_REFUSAL not in m.problems(full, CASH_9000, root, _facts(current_holding_pct=100,
                                             disposal_period_end="2025-12-31"))
    whole = dict(root, partial_period_treatment="Whole period")
    assert PRORATE_REFUSAL not in m.problems(header, CASH_9000, whole, facts)
    # the period end is unknown: the rule cannot fire (the controller always supplies it)
    assert PRORATE_REFUSAL not in m.problems(header, CASH_9000, root, _facts(current_holding_pct=80))


def test_totals_translates_the_retained_fair_value_at_the_closing_rate():
    m = _model()
    rate = lambda c: {"EUR": 1.0, "USD": 0.9}[c]  # noqa: E731
    header = dict(RETAINED, retained_interest_fair_value=400, retained_interest_currency="USD")
    result = m.totals(header, CASH_9000, rate)
    assert result["retained_interest_fair_value_group"] == Decimal("360.00")
    # nothing retained: zero, and no rate is needed for a blank currency
    assert m.totals(HEADER, CASH_9000, rate)["retained_interest_fair_value_group"] == Decimal("0.00")
    try:
        m.totals(dict(header, retained_interest_currency="GBP"), CASH_9000, rate)
    except (ValueError, KeyError):
        pass
    else:
        raise AssertionError("expected a refusal for a currency with no rate")
    try:
        m.totals(header, CASH_9000, EUR_ONLY)
    except ValueError as e:
        assert "USD" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_the_share_must_equal_the_groups_current_holding():
    m = _model()
    found = m.problems(dict(HEADER, share_disposed_pct=60), CASH_9000, ROOT_IFRS, _facts(current_holding_pct=80))
    assert any("60" in s and "80" in s and "current holding" in s for s in found), found
    found = m.problems(HEADER, CASH_9000, ROOT_IFRS, _facts(current_holding_pct=None))
    assert any("no Ownership Period" in s and "ZZE" in s and "2025-12-31" in s for s in found), found
    for bad in (0, -1, 101, None, ""):
        found = m.problems(dict(HEADER, share_disposed_pct=bad), CASH_9000, ROOT_IFRS, _facts(current_holding_pct=bad))
        assert any("Share Sold must be above 0 and at most 100" in s for s in found), (bad, found)


def test_the_policy_and_the_disposal_accounts_are_checked():
    m = _model()
    root = dict(ROOT_IFRS, accounting_framework="", disposal_gain_loss_account="")
    found = m.problems(HEADER, CASH_9000, root, _facts())
    assert any("Accounting Framework is required once the group has a Business Combination" in s
               for s in found), found
    assert any("Gain or Loss on Disposal Account (P&L) is required" in s for s in found), found
    # The goodwill and proceeds accounts are needed too; the acquisition-only ones are not.
    root = dict(ROOT_IFRS, goodwill_account="", disposal_proceeds_account="", nci_account="",
                fair_value_adjustment_account="")
    found = m.problems(HEADER, CASH_9000, root, _facts())
    assert any("Goodwill Account is required" in s for s in found), found
    assert any("Deal Settlement Account is required" in s for s in found), found
    assert not any("Non-controlling" in s or "Fair Value Adjustment Account" in s for s in found), found
    # An account that is not a Published leaf is named.
    found = m.problems(HEADER, CASH_9000, ROOT_IFRS, _facts(is_published_leaf=lambda a: a != "ZZ1900"))
    assert any("ZZ1900" in s for s in found), found


# -- the controller under a stub frappe ----------------------------------------

class Refused(Exception):
    pass


class _Doc:
    def __init__(self, **kw):
        self.db_sets = []
        self.__dict__.update(kw)

    def get(self, key, default=None):
        return getattr(self, key, default)

    def db_set(self, field, value, *a, **k):
        setattr(self, field, value)
        self.db_sets.append((field, value))


def _getdate(value):
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    return datetime.date.fromisoformat(str(value)[:10])


def _reject_reason_stub():
    rr = types.ModuleType("konsol.close.reject_reason")
    rr.refuse_reasonless_reject = lambda doc: None
    return rr


def _load():
    frappe = types.ModuleType("frappe")
    frappe.whitelist = lambda *a, **k: (lambda fn: fn)

    def throw(msg, *a, **k):
        raise Refused(msg)

    frappe.throw = throw
    frappe._ = lambda s: s
    frappe.ValidationError = type("ValidationError", (Exception,), {})
    frappe.flags = types.SimpleNamespace(from_business_combination=False)
    model = types.ModuleType("frappe.model")
    document = types.ModuleType("frappe.model.document")
    document.Document = _Doc
    utils = types.ModuleType("frappe.utils")
    utils.getdate = _getdate
    ch = types.ModuleType("konsol.clickhouse")
    ch.sync_doctype_after_commit = lambda *a, **k: None
    ch.after_commit_once = lambda *a, **k: None
    ps = types.ModuleType("konsol.period_status")
    ps.assert_open = lambda *a, **k: None
    # imported by ownership_period.py, whose owner helper the disposal shares
    ps.assert_open_between = lambda *a, **k: None
    ps.first_period_affected = lambda *a, **k: None
    ps.PeriodNotDeclared = type("PeriodNotDeclared", (frappe.ValidationError,), {})
    gr = types.ModuleType("konsol.group_rates")
    gr.true_rate = lambda quote, per: float(Decimal(str(quote or 0)) / int(per or 1))
    gr.actuals_rate_set = lambda: "ACTUAL"
    gr.approved_quotes = lambda *a, **k: {}  # each _Site installs its own on M
    # konsol#529: before_cancel sets the workflow's docstatus-2 state through
    # this helper; it has its own tests (test_cancelled_workflow_state.py).
    wfs = types.ModuleType("konsol.workflows")
    wfs.set_cancelled_state = lambda doc: None

    stubs = {"frappe": frappe, "frappe.model": model, "frappe.model.document": document,
             "frappe.utils": utils, "konsol.clickhouse": ch, "konsol.period_status": ps,
             "konsol.group_rates": gr, "konsol.workflows": wfs,
             # konsol#310: the reject-reason rule has its own tests
             # (test_deal_reject_reason.py); here it lets every save through.
             "konsol.close.reject_reason": _reject_reason_stub()}
    konsol_pkg = sys.modules.get("konsol")
    if konsol_pkg is None or not hasattr(konsol_pkg, "__path__"):
        stubs["konsol"] = types.ModuleType("konsol")
        stubs["konsol"].__path__ = [APP_DIR]
    saved = {k: sys.modules.get(k) for k in stubs}
    for name in [n for n in sys.modules
                 if n.startswith(("konsol.consolidation.doctype.business_disposal",
                                  "konsol.consolidation.doctype.ownership_period"))]:
        del sys.modules[name]
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("bd_under_test", PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        # konsol.tasks reaches frappe; the build request has its own test below.
        mod.queue_build_request = lambda doc, method, scope=None: None
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


M = _load() if os.path.exists(PATH) else None


class _Row(dict):
    __getattr__ = dict.get


def _match(row, filters):
    for field, cond in filters.items():
        have = row.get(field)
        if isinstance(cond, (list, tuple)):
            op, want = cond
            if op == "is":
                if (want == "not set") != (have in (None, "")):
                    return False
                continue
            if have is None:
                return False
            if field.endswith("_date"):
                have, want = _getdate(have), _getdate(want)
            ok = {"<": have < want, "<=": have <= want, ">": have > want,
                  ">=": have >= want, "!=": have != want, "=": have == want}[op]
            if not ok:
                return False
        elif field.endswith("_date") and have is not None:
            if _getdate(have) != _getdate(cond):
                return False
        elif have != cond:
            return False
    return True


PERIOD_DEC_2025 = {"fiscal_year": 2025, "fiscal_period": 12, "period_code": "P12",
                   "period_type": "Regular", "start_date": "2025-12-01", "end_date": "2025-12-31"}
#: name -> (status, is_group, account_type)
ACCOUNTS = {"ZZ1800": ("Published", 0, "Asset"), "ZZ4950": ("Published", 0, "Revenue"),
            "ZZ1900": ("Published", 0, "Asset"), "ZZ1600": ("Published", 0, "Asset")}
HOLDING_80 = {"name": "OP-ZZG-ZZE-2020-01-01", "consolidation_group": "ZZG", "data_area_id": "ZZE",
              "effective_date": "2020-01-01", "end_date": None, "ownership_pct": 80,
              "consolidation_method": "full", "docstatus": 1}


class _OwnershipPeriodDoc(_Doc):
    CH_TABLE = "epm_staging.ownership_periods"
    CH_FIELD_MAP = {"consolidation_group": "consolidation_group", "data_area_id": "data_area_id"}


class _Site:
    def __init__(self, *, periods=None, root=None, rates=None, accounts=None, ownership=None,
                 disposals=None, nodes=None, declarations=()):
        #: Consolidation Method Declaration child rows of the root (konsol#117 pair 3 D)
        self.declarations = [dict(d) for d in declarations]
        #: Consolidation Group nodes by name (#117 pair 1 F); the root row is the group node.
        self.nodes = {n["name"]: dict(n) for n in (nodes or ())}
        self.periods = [dict(p) for p in (periods if periods is not None else [PERIOD_DEC_2025])]
        self.root = dict(ROOT_IFRS) if root is None else root
        self.rates = dict(rates or {})  # (from, to, fy, fp) -> (quote, quoted_per)
        self.accounts = dict(ACCOUNTS if accounts is None else accounts)
        self.ownership = [dict(o) for o in (ownership if ownership is not None else [HOLDING_80])]
        #: the other Business Disposal documents on the site: {name, ownership_period, docstatus}
        self.disposals = [dict(d) for d in (disposals or [])]
        self.synced, self.opened, self.flag_at_write, self.loaded = [], [], [], []
        #: konsolidat#310 S5: periods the controller created, and the order of
        #: every write to a period (insert, submit, cancel, db_set)
        self.created, self.events = [], []
        site = self
        M.frappe.flags = types.SimpleNamespace(from_business_combination=False)
        M.frappe.db = types.SimpleNamespace(sql=self._sql, get_value=self._get_value, exists=self._exists)
        M.frappe.get_all = self._get_all
        M.approved_quotes = self._approved_quotes
        M.frappe.get_doc = self._get_doc
        M.sync_doctype_after_commit = lambda dt, table, fm: site.synced.append((dt, table, tuple(fm)))
        M.after_commit_once = lambda *a, **k: None
        M.assert_open = lambda fy, fp, action="run": site.opened.append((fy, fp, action))

    def _approved_quotes(self, fiscal_year, fiscal_period, rate_type):
        """group_rates.approved_quotes (konsol#592 T19): a deal is actuals, at
        the Closing rate; every other read of a rate is a failure."""
        assert rate_type == "Closing", rate_type
        return {(f, t): float(Decimal(str(q or 0)) / int(per or 1))
                for (f, t, y, p), (q, per) in self.rates.items() if (y, p) == (fiscal_year, fiscal_period)}

    def _sql(self, query, values=None, as_dict=False):
        assert "`tabEPM Fiscal Year Period`" in query and "`tabEPM Fiscal Year`" in query, query
        date = _getdate(values["d"] if isinstance(values, dict) else values[0])
        rows = [_Row(p) for p in self.periods if _getdate(p["start_date"]) <= date <= _getdate(p["end_date"])]
        if "<> 'Closing'" in query:
            # the step-window lookup: assert the clauses it sends, then apply them
            assert "AND p.period_type <> 'Closing' AND p.start_date <= %(d)s AND p.end_date >= %(d)s" in query, query
            rows = [r for r in rows if r["period_type"] != "Closing"]
        rows.sort(key=lambda p: (p["period_type"] != "Regular", _getdate(p["start_date"])))
        return rows[:1]

    def _get_value(self, doctype, filters, fieldname=None, as_dict=False, **k):
        if doctype == "Consolidation Group":
            if isinstance(filters, str):           # a node by name (the owner helper)
                node = self.nodes.get(filters)
                return _Row(node) if node else None
            if filters.get("data_area_id") not in (None, "", ["is", "not set"]):
                node = next((n for n in self.nodes.values()
                             if n["consolidation_group"] == filters["consolidation_group"]
                             and n["data_area_id"] == filters["data_area_id"]), None)
                return _Row(node) if node else None
            if filters.get("consolidation_group") != self.root["consolidation_group"]:
                # another group's own node (no entity): the project's lookup by group + blank entity
                assert filters.get("data_area_id") == ["is", "not set"], filters
                node = next((n for n in self.nodes.values()
                             if n["consolidation_group"] == filters["consolidation_group"]
                             and not n["data_area_id"]), None)
                return node["name"] if node else None
            return _Row(self.root) if as_dict else self.root.get(fieldname)
        if doctype == "Main Account":
            row = self.accounts.get(filters)
            if not row:
                return None
            values = dict(zip(("status", "is_group", "account_type"), row))
            if isinstance(fieldname, (list, tuple)):
                return tuple(values[f] for f in fieldname)
            return values[fieldname]
        if doctype == "Business Disposal":
            for row in self.disposals:
                if _match(row, filters):
                    return row.get(fieldname) if isinstance(fieldname, str) else _Row(row)
            return None
        raise AssertionError(f"unexpected get_value on {doctype}")

    def _get_all(self, doctype, filters=None, fields=None, order_by=None, limit_page_length=None, **k):
        if doctype == "Consolidation Method Declaration":
            return [_Row(r) for r in self.declarations if _match(r, filters or {})]
        if doctype == "Ownership Period":
            rows = [_Row(r) for r in self.ownership if _match(r, filters or {})]
            if order_by:
                field, _, direction = order_by.partition(" ")
                rows.sort(key=lambda r: _getdate(r[field]) if field.endswith("_date") else (r.get(field) or ""),
                          reverse=direction.strip().lower() == "desc")
            return rows[:limit_page_length] if limit_page_length else rows
        raise AssertionError(f"unexpected get_all on {doctype}")

    def _exists(self, doctype, name=None, **k):
        assert doctype == "Ownership Period", doctype
        filters = dict(name) if isinstance(name, dict) else {"name": name}
        return next((row["name"] for row in self.ownership if _match(row, filters)), None)

    def _get_doc(self, doctype, name=None):
        if isinstance(doctype, dict):
            return self._new_doc(dict(doctype))
        assert doctype == "Ownership Period", doctype
        for row in self.ownership:
            if row["name"] == name:
                doc = _OwnershipPeriodDoc(**row)
                site = self
                original = doc.db_set

                def db_set(field, value, *a, **k):
                    site.flag_at_write.append(M.frappe.flags.from_business_combination)
                    site.events.append(("db_set", doc.name, field))
                    original(field, value)

                def cancel():
                    site.flag_at_write.append(M.frappe.flags.from_business_combination)
                    site.events.append(("cancel", doc.name))
                    doc.docstatus = 2
                    next(r for r in site.ownership if r["name"] == doc.name)["docstatus"] = 2

                doc.db_set = db_set
                doc.cancel = cancel
                self.loaded.append(doc)
                return doc
        raise AssertionError(f"no Ownership Period {name}")

    def _new_doc(self, fields):
        """``frappe.get_doc({...})``: a new Ownership Period. ``insert`` names
        it as the period's ``autoname`` would (``…-1`` when it amends a
        cancelled one) and adds it to the site; ``submit`` marks it submitted."""
        assert fields.pop("doctype") == "Ownership Period", fields
        doc = _OwnershipPeriodDoc(**fields)
        site = self

        def insert(*a, **k):
            site.flag_at_write.append(M.frappe.flags.from_business_combination)
            date = _getdate(doc.effective_date).isoformat()
            doc.name = (f"{doc.amended_from}-1" if doc.get("amended_from")
                        else f"OP-{doc.owner_node}-{doc.data_area_id}-{date}")
            doc.docstatus = 0
            site.ownership.append({**{k: v for k, v in doc.__dict__.items() if k != "db_sets"}})
            site.events.append(("insert", doc.name))
            return doc

        def submit(*a, **k):
            site.flag_at_write.append(M.frappe.flags.from_business_combination)
            doc.docstatus = 1
            next(r for r in site.ownership if r["name"] == doc.name)["docstatus"] = 1
            site.events.append(("submit", doc.name))

        doc.insert, doc.submit = insert, submit
        self.created.append(doc)
        return doc


def _deal(**over):
    fields = dict(
        name="BD-ZZG-ZZE-2025-12-31", doctype="Business Disposal", docstatus=0,
        consolidation_group="ZZG", disposed_entity="ZZE", disposal_date="2025-12-31",
        share_disposed_pct=80, retained_interest_pct=0, proceeds_currency="EUR",
        proceeds=[dict(r) for r in CASH_9000], amended_from=None, ownership_period=None,
    )
    fields.update(over)
    return M.BusinessDisposal(**fields)


def _refused(fn):
    try:
        fn()
    except Refused as e:
        return str(e)
    raise AssertionError("expected the controller to refuse")


def test_validate_computes_the_total_proceeds():
    _Site()
    deal = _deal()
    deal.validate()
    assert deal.total_proceeds == 9000.0


def test_validate_translates_the_retained_fair_value_and_accepts_a_retained_disposal():
    _Site(root=dict(ROOT_RETAINED))
    deal = _deal(share_disposed_pct=60, retained_interest_pct=20, retained_interest_method="equity",
                 retained_interest_fair_value=360, retained_interest_currency="EUR")
    deal.validate()
    assert deal.retained_interest_fair_value_group == 360.0


def test_validate_refuses_a_partly_owned_mid_period_disposal_under_prorate():
    _Site(root=dict(ROOT_RETAINED, partial_period_treatment="Pro-rate by days"))
    message = _refused(_deal(disposal_date="2025-12-15").validate)
    assert "not supported yet under Pro-rate by days" in message


JOINT_OPERATION = dict(HOLDING_80, name="OP-ZZG-ZZE-2020-01-01", owner_node="CG-ZZG-",
                       ownership_pct=50, consolidation_method="proportional")


def test_a_disposal_of_a_joint_operation_is_refused_by_name():
    _Site(ownership=[JOINT_OPERATION])
    message = _refused(_deal(share_disposed_pct=50).validate)
    assert ("ZZE is held as a joint operation (OP-ZZG-ZZE-2020-01-01, proportional, 50%): a disposal "
            "of a joint operation is not implemented (IFRS 11.21A). "
            "Record the change as an Ownership Period.") in message


def test_a_disposal_of_a_fully_held_entity_is_not_refused_as_a_joint_operation():
    _Site()
    _deal().validate()


EQUITY_HOLDING = dict(HOLDING_80, name="OP-ZZG-ZZE-2020-01-01", consolidation_method="equity", ownership_pct=30)


def test_validate_refuses_a_disposal_of_an_associate_held_at_the_equity_method():
    # Standing rule, NOT Deepak Pai's pick (konsolidat#310 K2.4c-S): the controller passes the holding's method.
    _Site(ownership=[EQUITY_HOLDING])
    message = _refused(_deal(share_disposed_pct=30).validate)
    assert EQUITY_REFUSAL in message


DECLARATION = {"parent": "ZZG", "parenttype": "Consolidation Group", "data_area_id": "ZZE",
               "consolidation_method": "proportional", "effective_date": "2020-01-01", "end_date": None}
REFUSE_TAIL = "is not implemented (IFRS 11.21A). Record the change as an Ownership Period."


def test_a_draft_proportional_period_refuses_the_disposal_and_says_it_is_a_draft():
    _Site(ownership=[dict(JOINT_OPERATION, docstatus=0)])
    message = _refused(_deal(share_disposed_pct=50).validate)
    assert ("ZZE is held as a joint operation (OP-ZZG-ZZE-2020-01-01, proportional, 50%, Draft period): "
            "a disposal of a joint operation " + REFUSE_TAIL) in message


def test_a_proportional_declaration_refuses_the_disposal():
    _Site(declarations=[DECLARATION])
    message = _refused(_deal().validate)
    assert ("ZZE is declared a joint operation of ZZG (Method Declaration, proportional, from 2020-01-01): "
            "a disposal of a joint operation " + REFUSE_TAIL) in message


def test_a_none_declaration_does_not_refuse_the_disposal():
    _Site(declarations=[dict(DECLARATION, consolidation_method="none")])
    _deal().validate()


def test_a_joint_operation_period_that_ended_before_the_disposal_does_not_refuse_it():
    _Site(ownership=[dict(JOINT_OPERATION, end_date="2025-06-30"), dict(HOLDING_80, name="OP-ZZG-ZZE-2025-07-01", effective_date="2025-07-01")])
    _deal().validate()


def test_a_joint_operation_that_ended_in_the_disposals_own_period_is_refused_in_the_disposals_words():
    _Site(ownership=[dict(JOINT_OPERATION, end_date="2025-12-01"),
                     dict(HOLDING_80, name="OP-ZZG-ZZE-2025-12-31", effective_date="2025-12-31")])
    message = _refused(_deal().validate)
    assert ("ZZE was a joint operation until 2025-12-01 (OP-ZZG-ZZE-2020-01-01, proportional): a disposal "
            "shortly after a joint operation ended " + REFUSE_TAIL) in message


def test_the_step_window_reaches_back_to_the_first_day_of_the_previous_period_and_no_further():
    periods = [dict(PERIOD_DEC_2025, fiscal_period=11, period_code="P11", start_date="2025-11-01",
                    end_date="2025-11-30"), PERIOD_DEC_2025]
    holding = dict(HOLDING_80, name="OP-ZZG-ZZE-2025-12-31", effective_date="2025-12-31")
    _Site(periods=periods, ownership=[dict(JOINT_OPERATION, end_date="2025-11-01"), holding])
    assert "a disposal shortly after a joint operation ended" in _refused(_deal().validate)
    _Site(periods=periods, ownership=[dict(JOINT_OPERATION, end_date="2025-10-31"), holding])
    _deal().validate()


def test_a_later_full_declaration_over_an_older_open_proportional_one_does_not_refuse_the_disposal():
    _Site(declarations=[DECLARATION, dict(DECLARATION, consolidation_method="full", effective_date="2025-06-01")])
    _deal().validate()


def test_a_proportional_declaration_on_an_ancestor_group_refuses_the_disposal_naming_that_group():
    _Site(nodes=[{"name": "ZZG", "consolidation_group": "ZZG", "data_area_id": "",
                  "parent_consolidation_group": "IMPORTED-ZZP"},
                 {"name": "IMPORTED-ZZP", "consolidation_group": "ZZP", "data_area_id": "",
                  "parent_consolidation_group": None}],
           declarations=[dict(DECLARATION, parent="IMPORTED-ZZP")])
    message = _refused(_deal().validate)
    assert "ZZE is declared a joint operation of ZZP (Method Declaration, proportional, from 2020-01-01)" in message


def test_validate_translates_a_deferred_line_at_the_periods_closing_rate():
    _Site(rates={("USD", "EUR", 2025, 12): (90, 100)})  # 0.90 EUR per USD, quoted per 100
    deal = _deal(proceeds=[{"component": "Cash", "amount": 8000, "currency": "EUR"},
                           {"component": "Deferred", "amount": 1000, "currency": "USD"}])
    deal.validate()
    assert deal.total_proceeds == 8900.0


def test_validate_refuses_a_missing_closing_rate_naming_the_period():
    _Site()
    message = _refused(_deal(proceeds=[{"component": "Cash", "amount": 1, "currency": "USD"}]).validate)
    assert "USD" in message and "Closing" in message and "P12" in message and "2025" in message


def test_validate_refuses_a_date_no_declared_period_covers():
    _Site()
    message = _refused(_deal(disposal_date="2027-03-31").validate)
    assert "2027-03-31" in message and "declared" in message.lower()


def test_validate_refuses_a_group_without_a_root():
    _Site()
    message = _refused(_deal(consolidation_group="ZZ-NOWHERE").validate)
    assert "ZZ-NOWHERE" in message


def test_validate_throws_the_models_sentences():
    _Site()
    message = _refused(_deal(share_disposed_pct=60, retained_interest_pct=10, retained_interest_method="equity",
                             retained_interest_fair_value=1, retained_interest_currency="EUR").validate)
    assert "plus Retained Interest 10% must equal" in message
    _Site()
    message = _refused(_deal(share_disposed_pct=60).validate)
    assert "current holding" in message and "80" in message
    site = _Site()
    site.root["disposal_gain_loss_account"] = ""
    message = _refused(_deal().validate)
    assert "Gain or Loss on Disposal Account (P&L) is required" in message


def test_validate_reads_the_holding_from_the_period_covering_the_disposal_date():
    ended = dict(HOLDING_80, end_date="2024-12-31")
    later = {"name": "OP-ZZG-ZZE-2026-01-01", "consolidation_group": "ZZG", "data_area_id": "ZZE",
             "effective_date": "2026-01-01", "end_date": None, "ownership_pct": 100, "docstatus": 1}
    _Site(ownership=[ended, later])
    message = _refused(_deal().validate)
    assert "no Ownership Period" in message
    # A draft or cancelled period is not a holding.
    _Site(ownership=[dict(HOLDING_80, docstatus=0)])
    assert "no Ownership Period" in _refused(_deal().validate)
    # The latest submitted period at or before the date wins.
    stepped = {"name": "OP-ZZG-ZZE-2023-01-01", "consolidation_group": "ZZG", "data_area_id": "ZZE",
               "effective_date": "2023-01-01", "end_date": None, "ownership_pct": 100, "docstatus": 1}
    _Site(ownership=[dict(HOLDING_80, end_date="2022-12-31"), stepped])
    _deal(share_disposed_pct=100).validate()


def test_before_submit_asserts_the_disposal_period_is_open_and_the_accounts_still_declared():
    site = _Site()
    deal = _deal()
    deal.validate()
    deal.before_submit()
    assert site.opened and site.opened[0][:2] == (2025, 12)
    assert "business disposal" in site.opened[0][2]
    site.root["disposal_proceeds_account"] = ""
    message = _refused(deal.before_submit)
    assert "Deal Settlement Account is required" in message

    def closed(fy, fp, action="run"):
        raise Refused(f"Cannot {action}: fiscal period {fp} of FY{fy} is closed.")

    M.assert_open = closed
    assert "closed" in _refused(deal.before_submit)


def test_on_submit_closes_the_ownership_period_under_the_flag_and_links_it():
    site = _Site()
    deal = _deal()
    deal.validate()
    deal.on_submit()
    assert len(site.loaded) == 1
    period = site.loaded[0]
    written = dict(period.db_sets)
    assert str(written["end_date"]) == "2025-12-31"
    assert written["is_disposal"] == 1
    assert str(written["disposal_date"]) == "2025-12-31"
    assert written["disposal_price"] == 9000.0
    assert site.flag_at_write and all(site.flag_at_write)
    assert M.frappe.flags.from_business_combination is False
    assert ("ownership_period", "OP-ZZG-ZZE-2020-01-01") in deal.db_sets
    assert ("Ownership Period", "epm_staging.ownership_periods") in [s[:2] for s in site.synced]


def test_on_submit_closes_the_linked_period_rather_than_the_one_matched_by_date():
    """A migrated disposal (P9) links its source Ownership Period; the approval
    closes that one, not whichever period ``_current_holding`` finds by date
    (P9b). A link to a period deleted since falls back to the current holding."""
    linked = {"name": "OP-ZZG-ZZE-2019-06-01", "consolidation_group": "ZZG", "data_area_id": "ZZE",
              "effective_date": "2019-06-01", "end_date": "2025-12-31", "ownership_pct": 80,
              "consolidation_method": "full", "docstatus": 1}
    site = _Site(ownership=[HOLDING_80, linked])
    deal = _deal(ownership_period="OP-ZZG-ZZE-2019-06-01")
    deal.validate()
    deal.on_submit()
    assert [p.name for p in site.loaded] == ["OP-ZZG-ZZE-2019-06-01"]
    written = dict(site.loaded[0].db_sets)
    assert str(written["end_date"]) == "2025-12-31"
    assert written["is_disposal"] == 1
    assert written["disposal_price"] == 9000.0
    assert site.flag_at_write and all(site.flag_at_write)
    assert M.frappe.flags.from_business_combination is False
    assert ("ownership_period", "OP-ZZG-ZZE-2019-06-01") in deal.db_sets

    site = _Site()
    deal = _deal(ownership_period="OP-ZZG-ZZE-1999-01-01")  # deleted since
    deal.validate()
    deal.on_submit()
    assert [p.name for p in site.loaded] == ["OP-ZZG-ZZE-2020-01-01"]
    assert ("ownership_period", "OP-ZZG-ZZE-2020-01-01") in deal.db_sets


def test_on_submit_ignores_a_linked_period_that_is_not_submitted():
    """PR #202 finding 3: only a submitted Ownership Period is a holding. A link
    to a cancelled or Draft period falls back to the current holding, as the
    Business Combination does."""
    for docstatus in (2, 0):
        stale = {"name": "OP-ZZG-ZZE-2019-06-01", "consolidation_group": "ZZG", "data_area_id": "ZZE",
                 "effective_date": "2019-06-01", "end_date": None, "ownership_pct": 80,
                 "consolidation_method": "full", "docstatus": docstatus}
        site = _Site(ownership=[HOLDING_80, stale])
        deal = _deal(ownership_period="OP-ZZG-ZZE-2019-06-01")
        deal.validate()
        deal.on_submit()
        assert [p.name for p in site.loaded] == ["OP-ZZG-ZZE-2020-01-01"], docstatus
        assert ("ownership_period", "OP-ZZG-ZZE-2020-01-01") in deal.db_sets, docstatus


def test_on_cancel_restores_what_the_period_held_before_the_close():
    """PR #202 finding 4: the period the disposal closed may already have had
    an end date (an ownership step planned after the disposal date); the
    cancel gives it back exactly what the approval recorded, not blanks."""
    planned = dict(HOLDING_80, end_date="2026-06-30", is_disposal=0, disposal_date=None, disposal_price=0)
    site = _Site(ownership=[planned])
    deal = _deal()
    deal.validate()
    deal.on_submit()
    recorded = dict(deal.db_sets)
    assert str(recorded["previous_end_date"]) == "2026-06-30"
    assert recorded["previous_is_disposal"] == 0
    assert recorded["previous_disposal_date"] is None
    assert recorded["previous_disposal_price"] == 0
    # The close itself is still written.
    assert str(dict(site.loaded[0].db_sets)["end_date"]) == "2025-12-31"

    del site.flag_at_write[:]
    deal.on_cancel()
    period = site.loaded[-1]
    assert period.name == "OP-ZZG-ZZE-2020-01-01"
    restored = period.db_sets[-4:]
    assert str(restored[0][1]) == "2026-06-30" and restored[0][0] == "end_date"
    assert restored[1] == ("is_disposal", 0)
    assert restored[2] == ("disposal_date", None)
    assert restored[3] == ("disposal_price", 0)
    assert site.flag_at_write and all(site.flag_at_write)
    assert M.frappe.flags.from_business_combination is False


def test_a_migrated_disposal_records_the_open_state_so_its_cancel_reopens_the_holding():
    """PR #202 third review 1: a migrated Draft Disposal (P9) links a period the
    legacy figures already closed (is_disposal 1, end_date = disposal_date).
    Recording THOSE as previous_* would make its cancel write the closure back,
    and nothing could ever reopen the holding (the period's deal fields are
    read-only; a fresh Disposal is refused as a second sale). Cancel means the
    sale did not happen: when this document is the one recorded against the
    closed period, the approval records the OPEN state."""
    site = _Site(ownership=[CLOSED_80])
    deal = _deal(ownership_period="OP-ZZG-ZZE-2020-01-01")
    deal.validate()
    deal.on_submit()
    recorded = dict(deal.db_sets)
    assert recorded["previous_end_date"] is None
    assert recorded["previous_is_disposal"] == 0
    assert recorded["previous_disposal_date"] is None
    assert recorded["previous_disposal_price"] == 0
    # The close is (re)written from this document's figures.
    written = dict(site.loaded[0].db_sets)
    assert str(written["end_date"]) == "2025-12-31" and written["is_disposal"] == 1

    del site.flag_at_write[:]
    deal.on_cancel()
    period = site.loaded[-1]
    assert period.name == "OP-ZZG-ZZE-2020-01-01"
    assert period.db_sets[-4:] == [("end_date", None), ("is_disposal", 0),
                                   ("disposal_date", None), ("disposal_price", 0)]
    assert site.flag_at_write and all(site.flag_at_write)
    assert M.frappe.flags.from_business_combination is False


def test_a_closure_another_disposal_recorded_is_not_this_documents_to_reopen():
    """The open-state rule applies only to the document recorded against the
    closed period: with no link, or when another approved Disposal links it,
    what the period holds is what a cancel gives back (finding 4 unchanged).
    (``validate`` refuses both cases; ``on_submit`` still records faithfully.)"""
    site = _Site(ownership=[CLOSED_80])
    deal = _deal()  # no link: not the record of that closure
    deal.on_submit()
    recorded = dict(deal.db_sets)
    assert str(recorded["previous_end_date"]) == "2025-12-31"
    assert recorded["previous_is_disposal"] == 1
    assert str(recorded["previous_disposal_date"]) == "2025-12-31"
    assert recorded["previous_disposal_price"] == 9000.0

    other = dict(APPROVED_BD, name="BD-ZZG-ZZE-2025-12-31-OTHER")
    site = _Site(ownership=[CLOSED_80], disposals=[other])
    deal = _deal(ownership_period="OP-ZZG-ZZE-2020-01-01")
    deal.on_submit()
    recorded = dict(deal.db_sets)
    assert recorded["previous_is_disposal"] == 1
    assert str(recorded["previous_end_date"]) == "2025-12-31"


def test_before_cancel_refuses_when_a_later_ownership_period_exists():
    """PR #202 finding 4: reopening a period under a later submitted period of
    the same node would overlap it; the later one goes first."""
    closed = dict(HOLDING_80, end_date="2025-12-31", is_disposal=1,
                  disposal_date="2025-12-31", disposal_price=9000)
    later = {"name": "OP-ZZG-ZZE-2026-01-01", "consolidation_group": "ZZG", "data_area_id": "ZZE",
             "effective_date": "2026-01-01", "end_date": None, "ownership_pct": 100, "docstatus": 1}
    _Site(ownership=[closed, later])
    message = _refused(_deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01").before_cancel)
    assert "Cancel the later Ownership Period(s) first" in message
    assert "OP-ZZG-ZZE-2026-01-01" in message
    # A later Draft or cancelled period, or another entity's period, does not block.
    others = [dict(later, docstatus=0), dict(later, name="OP-ZZG-ZZE-2026-02-01", docstatus=2),
              dict(later, name="OP-ZZG-ZZX-2026-01-01", data_area_id="ZZX")]
    site = _Site(ownership=[closed, *others])
    _deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01").before_cancel()
    assert site.opened and site.opened[0][:2] == (2025, 12)


def test_on_cancel_reopens_the_ownership_period_it_closed():
    """Cancelling an approved disposal undoes what its approval did: the period
    it ended is open again and the entity is no longer disposed of (P7b)."""
    site = _Site()
    deal = _deal()
    deal.validate()
    deal.on_submit()
    assert deal.ownership_period == "OP-ZZG-ZZE-2020-01-01"
    del site.synced[:]
    del site.flag_at_write[:]
    deal.on_cancel()
    assert len(site.loaded) == 2, "on_cancel loads the linked Ownership Period"
    period = site.loaded[-1]
    assert period.name == "OP-ZZG-ZZE-2020-01-01"
    assert period.db_sets[-4:] == [("end_date", None), ("is_disposal", 0),
                                   ("disposal_date", None), ("disposal_price", 0)]
    assert site.flag_at_write and all(site.flag_at_write), "the reset goes through the guard"
    assert M.frappe.flags.from_business_combination is False
    assert ("Ownership Period", "epm_staging.ownership_periods",
            tuple(_OwnershipPeriodDoc.CH_FIELD_MAP)) in site.synced
    # Reopened before the disposal itself leaves the warehouse.
    synced = [s[0] for s in site.synced]
    assert synced.index("Ownership Period") < synced.index("Business Disposal")


def test_on_cancel_skips_a_period_that_no_longer_exists_and_without_a_link():
    site = _Site()
    deal = _deal(ownership_period="OP-ZZG-ZZE-1999-01-01")  # deleted since
    deal.on_cancel()
    assert site.loaded == []
    assert M.frappe.flags.from_business_combination is False
    assert ("Business Disposal", HEADER_TABLE) in [s[:2] for s in site.synced], "still synced"
    site = _Site()
    _deal(ownership_period=None).on_cancel()
    assert site.loaded == []
    assert not any(s[0] == "Ownership Period" for s in site.synced)


def test_submit_cancel_and_delete_sync_the_header_and_the_child():
    expected = {("Business Disposal", HEADER_TABLE), (CHILD_NAME, CHILD_TABLE)}
    for hook in ("on_submit", "on_cancel", "after_delete"):
        site = _Site()
        deal = _deal()
        deal.validate()
        getattr(deal, hook)()
        assert expected <= {s[:2] for s in site.synced}, hook


def test_before_cancel_asserts_the_disposal_period_is_open():
    site = _Site()
    _deal().before_cancel()
    assert site.opened and site.opened[0][:2] == (2025, 12)
    assert "cancel" in site.opened[0][2]


# -- one holding, one disposal (PR #202 second review B2) ----------------------

#: HOLDING_80 as an approved disposal on 2025-12-31 leaves it.
CLOSED_80 = dict(HOLDING_80, end_date="2025-12-31", is_disposal=1,
                 disposal_date="2025-12-31", disposal_price=9000)
#: The approved disposal that closed it.
APPROVED_BD = {"name": "BD-ZZG-ZZE-2025-12-31", "ownership_period": "OP-ZZG-ZZE-2020-01-01", "docstatus": 1}
CLOSED_BY_SENTENCE = ("OP-ZZG-ZZE-2020-01-01 is already closed by Business Disposal BD-ZZG-ZZE-2025-12-31. "
                      "Cancel that disposal first, or amend it.")


def test_validate_refuses_a_second_disposal_of_a_holding_another_disposal_closed():
    """A holding is sold once. A second disposal of a period an approved
    Business Disposal already closed is refused by name — whether the second
    one finds the holding by date or links the same period (a migrated Draft
    whose period a hand-made disposal closed in the meantime)."""
    _Site(ownership=[CLOSED_80], disposals=[APPROVED_BD])
    message = _refused(_deal(name="BD-ZZG-ZZE-2025-12-31-1").validate)
    assert CLOSED_BY_SENTENCE in message
    _Site(ownership=[CLOSED_80], disposals=[APPROVED_BD])
    message = _refused(_deal(name="BD-MIGRATED-ZZE", ownership_period="OP-ZZG-ZZE-2020-01-01").validate)
    assert CLOSED_BY_SENTENCE in message


def test_a_disposal_is_not_blocked_by_itself_or_by_one_that_is_not_approved():
    # A Draft or a cancelled disposal of the same holding is no disposal yet / any more.
    for docstatus in (0, 2):
        _Site(ownership=[HOLDING_80], disposals=[dict(APPROVED_BD, docstatus=docstatus)])
        _deal(name="BD-ZZG-ZZE-2025-12-31-1").validate()
    # Its own approval closed the period and linked it: the approved document still validates.
    _Site(ownership=[CLOSED_80], disposals=[APPROVED_BD])
    _deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01").validate()


def test_validate_refuses_a_new_disposal_of_a_holding_closed_without_a_document():
    """A period closed before Business Disposal existed (is_disposal set, no
    document behind it) is not sold again by a fresh disposal; the Draft the
    migration made for that closure links the period and IS its record, so
    that one — and only that one — saves and approves."""
    _Site(ownership=[CLOSED_80])
    message = _refused(_deal().validate)
    assert "OP-ZZG-ZZE-2020-01-01 is already closed" in message
    assert "no Business Disposal records it" in message
    assert "2025-12-31" in message
    _Site(ownership=[CLOSED_80])
    _deal(ownership_period="OP-ZZG-ZZE-2020-01-01").validate()


def test_validate_measures_the_share_against_the_linked_period_when_it_is_submitted():
    """The holding validate reads is the one the approval will close: the
    linked submitted period first, the current holding by date otherwise."""
    linked = {"name": "OP-ZZG-ZZE-2019-06-01", "consolidation_group": "ZZG", "data_area_id": "ZZE",
              "effective_date": "2019-06-01", "end_date": "2025-12-31", "ownership_pct": 100,
              "consolidation_method": "full", "docstatus": 1}
    _Site(ownership=[HOLDING_80, linked])
    _deal(share_disposed_pct=100, ownership_period="OP-ZZG-ZZE-2019-06-01").validate()
    _Site(ownership=[HOLDING_80, linked])
    message = _refused(_deal(share_disposed_pct=80, ownership_period="OP-ZZG-ZZE-2019-06-01").validate)
    assert "current holding" in message and "100" in message


def test_field_maps_follow_the_ddl_column_order():
    assert M.BusinessDisposal.CH_TABLE == HEADER_TABLE
    assert tuple(M.BusinessDisposal.CH_FIELD_MAP) == (
        "name", "consolidation_group", "disposed_entity", "disposal_date", "share_disposed_pct",
        "retained_interest_pct", "proceeds_currency", "total_proceeds", "ownership_period",
        "retained_interest_fair_value", "retained_interest_currency", "retained_interest_method",
        "retained_ownership_period")
    child = M.BusinessDisposal.CHILD_CONTROLLERS[CHILD_NAME]
    assert child.CH_TABLE == CHILD_TABLE
    assert tuple(child.CH_FIELD_MAP) == ("parent", "idx", "component", "amount", "currency",
                                         "settlement_date", "description")
    assert all(k == v for k, v in child.CH_FIELD_MAP.items())
    assert child.CH_SYNC_FILTERS == {"docstatus": 1}, "only approved disposals' lines reach the warehouse"


def test_source_keeps_the_hooks_clean():
    with open(PATH) as f:
        src = f.read()
    assert "frappe.flags.from_business_combination = True" in src
    assert "frappe.flags.from_business_combination = False" in src
    assert "def on_submit" in src and "def on_cancel" in src and "def after_delete" in src
    assert "self.save()" not in src
    assert "frappe.db.commit" not in src
    assert HEADER_TABLE in src and f'"{CHILD_NAME}"' in src


# -- #117 pair 1 F: the disposal names the disposer ---------------------------------
# Option A (Deepak Pai, 7 Nov 2026): a node may have several owners, so a
# disposal says whose holding is sold (``disposer_node``, a Consolidation
# Group node), pre-filled from the disposed node's tree parent when blank (the
# one default, visible on the form). The holding ``validate`` measures against
# and ``on_submit`` closes is that owner's link. The refusals are the
# Ownership Period's owner sentences through one shared helper, in this
# document's name and naming its field.

def _cg(name, group, entity, parent):
    return {"name": name, "consolidation_group": group, "data_area_id": entity,
            "parent_consolidation_group": parent}


TREE_117 = [_cg("CG-ZZG-", "ZZG", None, None), _cg("CG-ZZG-ZZE", "ZZG", "ZZE", "CG-ZZG-"),
            _cg("CG-ZZG-ZZB", "ZZG", "ZZB", "CG-ZZG-"), _cg("CG-ZZOTHER-", "ZZOTHER", None, None)]
# ZZB's 20% link is "full" here: the test is about which link is measured; an "equity" holding is refused (K2.4c-S).
ROOT_HOLDS_80 = dict(HOLDING_80, owner_node="CG-ZZG-", owner_label="ZZG")
ZZB_HOLDS_20 = {"name": "OP-ZZB-ZZE-2020-01-01", "consolidation_group": "ZZG", "data_area_id": "ZZE",
                "owner_node": "CG-ZZG-ZZB", "owner_label": "ZZB", "effective_date": "2020-01-01",
                "end_date": None, "ownership_pct": 20, "consolidation_method": "full", "docstatus": 1}


def test_117f_disposer_node_is_a_required_visible_link_beside_the_disposed_entity():
    doc = _json("business_disposal")
    fields = _fields(doc)
    order = [f["fieldname"] for f in doc["fields"]]
    f = fields["disposer_node"]
    assert f["fieldtype"] == "Link" and f["options"] == "Consolidation Group"
    assert f["label"] == "Disposer Node"
    assert f.get("reqd") == 1, "every disposal says whose holding is sold"
    assert not f.get("read_only") and not f.get("hidden") and not f.get("allow_on_submit")
    assert order.index("disposed_entity") < order.index("disposer_node") < order.index("disposal_date")
    desc = f.get("description", "")
    assert "pre-filled" in desc.lower() and "parent" in desc.lower(), desc
    assert "disposer_node" not in M.BusinessDisposal.CH_FIELD_MAP, "not a warehouse column"
    with open(os.path.join(DOCTYPE_DIR, "business_disposal", "business_disposal.js")) as fh:
        js = fh.read()
    assert "disposer_node" in js and "parent_consolidation_group" in js and "disposed_entity" in js


def test_117f_a_blank_disposer_is_prefilled_from_the_disposed_nodes_tree_parent():
    _Site(nodes=TREE_117)
    deal = _deal()
    deal.before_validate()
    assert deal.disposer_node == "CG-ZZG-"
    deal = _deal(disposer_node="CG-ZZG-ZZB")
    deal.before_validate()
    assert deal.disposer_node == "CG-ZZG-ZZB"
    _Site(nodes=[n for n in TREE_117 if n["name"] != "CG-ZZG-ZZE"])
    deal = _deal()
    deal.before_validate()
    assert not deal.get("disposer_node")


def test_117f_the_disposer_is_refused_by_the_ownership_periods_sentences_in_the_disposals_name():
    _Site(nodes=TREE_117)
    assert _refused(_deal(disposer_node="CG-ZZG-ZZE").validate) == (
        "Business Disposal: `ZZE` cannot own itself: Disposer Node CG-ZZG-ZZE is the owned node. "
        "Name the node that holds the share.")
    assert _refused(_deal(disposer_node="CG-ZZ_TYPO-").validate) == (
        "Business Disposal: Disposer Node CG-ZZ_TYPO- is not a Consolidation Group node.")
    assert _refused(_deal(disposer_node="CG-ZZOTHER-").validate) == (
        "Business Disposal: Disposer Node CG-ZZOTHER- is under root CG-ZZOTHER-, not under "
        "CG-ZZG- like `ZZE`: an owner is a node of the same hierarchy as the node it owns.")


def test_117f_the_holding_sold_is_the_disposers_link():
    """Two owners hold ZZE: the root 80%, ZZB 20%. The disposer's own link is
    the holding measured and closed; the other owner's is untouched."""
    site = _Site(nodes=TREE_117, ownership=[ROOT_HOLDS_80, ZZB_HOLDS_20])
    deal = _deal(share_disposed_pct=20, disposer_node="CG-ZZG-ZZB")
    deal.validate()
    deal.on_submit()
    assert [p.name for p in site.loaded] == ["OP-ZZB-ZZE-2020-01-01"]
    assert ("ownership_period", "OP-ZZB-ZZE-2020-01-01") in deal.db_sets
    # measured against the disposer's holding, not the node's other one
    _Site(nodes=TREE_117, ownership=[ROOT_HOLDS_80, ZZB_HOLDS_20])
    message = _refused(_deal(share_disposed_pct=80, disposer_node="CG-ZZG-ZZB").validate)
    assert "current holding" in message and "20" in message
    site = _Site(nodes=TREE_117, ownership=[ROOT_HOLDS_80, ZZB_HOLDS_20])
    deal = _deal(share_disposed_pct=80, disposer_node="CG-ZZG-")
    deal.validate()
    deal.on_submit()
    assert [p.name for p in site.loaded] == ["OP-ZZG-ZZE-2020-01-01"]

def test_a_proportional_declaration_ending_on_the_deal_date_still_refuses_via_the_window_start():
    _Site(declarations=[dict(DECLARATION, end_date="2025-12-31")])
    assert "is declared a joint operation of ZZG" in _refused(_deal().validate)


def test_a_proportional_declaration_superseded_by_a_full_one_before_the_window_starts_does_not_refuse():
    _Site(declarations=[DECLARATION, dict(DECLARATION, consolidation_method="full", effective_date="2025-11-15")])
    _deal().validate()


def test_a_proportional_declaration_superseded_inside_the_window_still_refuses():
    _Site(declarations=[DECLARATION, dict(DECLARATION, consolidation_method="full", effective_date="2025-12-10")])
    assert "is declared a joint operation of ZZG" in _refused(_deal().validate)


def test_submit_and_cancel_request_the_scenarios_build():
    """The disposal ends and reopens the Ownership Period with db_set, so the
    period's own on_submit/on_cancel never run; the budget's ownership-exit
    layer is in the scenarios domain, so the disposal requests that build."""
    _Site()
    requests = []
    M.queue_build_request = lambda doc, method, scope=None: requests.append((doc.doctype, method, scope))
    deal = _deal()
    deal.validate()
    deal.on_submit()
    assert requests == [("Business Disposal", "on_submit", "scenarios")]
    del requests[:]
    deal.on_cancel()
    assert requests == [("Business Disposal", "on_cancel", "scenarios")]


# -- konsolidat#310 S5: the retained interest's successor Ownership Period -----------
# Q2 B (Deepak Pai, 22 Nov 2026; build answers 5 Dec 2026): a disposal that
# keeps a stake closes the holding on the disposal date, as a full disposal
# does, and starts a successor period for the kept stake on the next day, at
# the retained %, under the declared method. Cancel undoes both, successor first.

SUCCESSOR = "OP-CG-ZZG-ZZE-2026-01-01"


def _retained_deal(**over):
    fields = dict(share_disposed_pct=60, retained_interest_pct=20, retained_interest_method="equity",
                  retained_interest_fair_value=360, retained_interest_currency="EUR",
                  disposer_node="CG-ZZG")
    fields.update(over)
    return _deal(**fields)


def _retained_site(**over):
    return _Site(root=dict(ROOT_RETAINED), ownership=[dict(HOLDING_80, owner_node="CG-ZZG")], **over)


def test_on_submit_with_a_retained_interest_inserts_and_submits_the_successor():
    site = _retained_site()
    deal = _retained_deal()
    deal.on_submit()
    assert len(site.created) == 1
    successor = site.created[0]
    assert successor.owner_node == "CG-ZZG"
    assert successor.consolidation_group == "ZZG" and successor.data_area_id == "ZZE"
    assert _getdate(successor.effective_date) == datetime.date(2026, 1, 1)
    assert successor.get("end_date") is None, "open-ended, as the closed period had been"
    assert successor.ownership_pct == 20.0
    assert successor.consolidation_method == "equity"
    assert successor.get("supersedes") is None, "the disposal ends the holding itself"
    # the holding is closed first, then the successor is inserted and submitted
    kinds = [e[0] for e in site.events]
    assert kinds.index("insert") > max(i for i, k in enumerate(kinds) if k == "db_set")
    assert site.events[-2:] == [("insert", SUCCESSOR), ("submit", SUCCESSOR)]
    # created under the deal's flag, like a Business Combination's period
    assert site.flag_at_write and all(site.flag_at_write)
    assert M.frappe.flags.from_business_combination is False
    assert ("retained_ownership_period", SUCCESSOR) in deal.db_sets
    assert ("ownership_period", "OP-ZZG-ZZE-2020-01-01") in deal.db_sets


def test_the_successor_takes_the_declared_method_none_as_none():
    """An IFRS 9 stake (method none) is still a link at the retained %: the
    warehouse reads it as held, not consolidated, and not an exit."""
    site = _retained_site()
    _retained_deal(retained_interest_method="none").on_submit()
    assert site.created[0].consolidation_method == "none"


def test_the_successor_ends_where_the_closed_period_had_ended():
    """A holding that already ended after the disposal date (a planned step)
    hands that end to the successor; the closed period itself ends on the
    disposal date."""
    site = _Site(root=dict(ROOT_RETAINED),
                 ownership=[dict(HOLDING_80, owner_node="CG-ZZG", end_date="2026-06-30")])
    _retained_deal().on_submit()
    assert str(site.created[0].end_date) == "2026-06-30"


def test_the_successor_falls_back_to_the_closed_periods_owner_when_no_disposer_is_set():
    site = _retained_site()
    _retained_deal(disposer_node=None).on_submit()
    assert site.created[0].owner_node == "CG-ZZG"


def test_a_reapproved_disposal_amends_its_cancelled_successor():
    """Approve, cancel, amend, approve: the first successor still holds the
    name, so the new one is recorded as its amendment (as Business Combination
    does for the period it creates)."""
    cancelled = {"name": SUCCESSOR, "consolidation_group": "ZZG", "data_area_id": "ZZE",
                 "owner_node": "CG-ZZG", "effective_date": "2026-01-01", "end_date": None,
                 "ownership_pct": 20, "consolidation_method": "equity", "docstatus": 2}
    site = _Site(root=dict(ROOT_RETAINED), ownership=[dict(HOLDING_80, owner_node="CG-ZZG"), cancelled])
    deal = _retained_deal()
    deal.on_submit()
    assert site.created[0].amended_from == SUCCESSOR
    assert ("retained_ownership_period", SUCCESSOR + "-1") in deal.db_sets


def test_no_successor_when_nothing_is_retained():
    site = _Site()
    deal = _deal()
    deal.on_submit()
    assert site.created == []
    # always written: an amend copies the field even with no_copy, so a stale
    # link from the amended-from disposal is cleared (PR #759 finding 1b)
    assert ("retained_ownership_period", None) in deal.db_sets
    assert not any(e[0] in ("insert", "submit", "cancel") for e in site.events)


def test_on_cancel_cancels_the_successor_first_then_reopens_the_closed_period():
    site = _retained_site()
    deal = _retained_deal()
    deal.on_submit()
    del site.events[:]
    del site.flag_at_write[:]
    deal.on_cancel()
    assert site.events[0] == ("cancel", SUCCESSOR)
    reopen = [e for e in site.events[1:] if e[0] == "db_set"]
    assert reopen and all(e[1] == "OP-ZZG-ZZE-2020-01-01" for e in reopen)
    assert len(reopen) == len(site.events) - 1
    assert site.flag_at_write and all(site.flag_at_write)
    assert M.frappe.flags.from_business_combination is False
    assert next(r for r in site.ownership if r["name"] == SUCCESSOR)["docstatus"] == 2


def test_on_cancel_skips_a_successor_already_cancelled_or_gone():
    site = _retained_site()
    deal = _retained_deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01",
                          retained_ownership_period="OP-GONE")
    deal.on_cancel()
    assert not any(e[0] == "cancel" for e in site.events)
    cancelled = {"name": SUCCESSOR, "consolidation_group": "ZZG", "data_area_id": "ZZE",
                 "owner_node": "CG-ZZG", "effective_date": "2026-01-01", "docstatus": 2}
    site = _Site(root=dict(ROOT_RETAINED), ownership=[dict(HOLDING_80, owner_node="CG-ZZG"), cancelled])
    _retained_deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01",
                   retained_ownership_period=SUCCESSOR).on_cancel()
    assert not any(e[0] == "cancel" for e in site.events)


def test_before_cancel_does_not_count_its_own_successor_as_a_later_period():
    closed = dict(HOLDING_80, owner_node="CG-ZZG", end_date="2025-12-31", is_disposal=1,
                  disposal_date="2025-12-31", disposal_price=9000)
    successor = {"name": SUCCESSOR, "consolidation_group": "ZZG", "data_area_id": "ZZE",
                 "owner_node": "CG-ZZG", "effective_date": "2026-01-01", "end_date": None,
                 "ownership_pct": 20, "consolidation_method": "equity", "docstatus": 1}
    site = _Site(root=dict(ROOT_RETAINED), ownership=[closed, successor])
    _retained_deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01",
                   retained_ownership_period=SUCCESSOR).before_cancel()
    assert site.opened
    # any OTHER later period still refuses, and the successor is not named
    later = dict(successor, name="OP-CG-ZZG-ZZE-2026-07-01", effective_date="2026-07-01")
    _Site(root=dict(ROOT_RETAINED), ownership=[closed, successor, later])
    message = _refused(_retained_deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01",
                                      retained_ownership_period=SUCCESSOR).before_cancel)
    assert "OP-CG-ZZG-ZZE-2026-07-01" in message
    assert SUCCESSOR not in message


def test_the_retained_ownership_period_field_is_not_copied():
    """PR #759 finding 1a: a duplicate must not carry another deal's successor."""
    assert _fields(_json("business_disposal"))["retained_ownership_period"].get("no_copy") == 1


def test_on_submit_clears_a_stale_link_when_nothing_is_kept():
    """Finding 1b: amend-to-full copies the link even with no_copy; the
    approval overwrites it."""
    _retained_site()
    deal = _deal(retained_ownership_period=SUCCESSOR)
    deal.on_submit()
    assert ("retained_ownership_period", None) in deal.db_sets


def test_a_duplicated_full_disposal_neither_cancels_nor_excludes_another_deals_successor():
    """Finding 1c: BD-B (full disposal, linking BD-A's successor) is not the
    parent of OP-X: its cancel leaves OP-X alone and the later-period gate
    still names it."""
    closed = dict(HOLDING_80, owner_node="CG-ZZG", end_date="2025-12-31", is_disposal=1,
                  disposal_date="2025-12-31", disposal_price=9000)
    successor = {"name": SUCCESSOR, "consolidation_group": "ZZG", "data_area_id": "ZZE",
                 "owner_node": "CG-ZZG", "effective_date": "2026-01-01", "end_date": None,
                 "ownership_pct": 20, "consolidation_method": "equity", "docstatus": 1}
    # starts 2026-03-01, not the day after BD-B's disposal
    successor = dict(successor, effective_date="2026-03-01")
    site = _Site(root=dict(ROOT_RETAINED), ownership=[closed, successor])
    bd_b = _deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01",
                 disposer_node="CG-ZZG", retained_ownership_period=SUCCESSOR)
    bd_b.on_cancel()
    assert not any(e[0] == "cancel" for e in site.events)
    assert next(r for r in site.ownership if r["name"] == SUCCESSOR)["docstatus"] == 1
    message = _refused(bd_b.before_cancel)
    assert SUCCESSOR in message
    # another owner is not this deal's successor either
    site = _Site(root=dict(ROOT_RETAINED), ownership=[closed, dict(successor, owner_node="CG-OTHER")])
    _retained_deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01",
                   retained_ownership_period=SUCCESSOR).on_cancel()
    assert not any(e[0] == "cancel" for e in site.events)


def test_before_cancel_names_a_later_disposal_of_the_kept_stake():
    """Finding 2: BD-2 sold the kept stake (links OP-X); BD-1 cannot be
    cancelled before it, and the sentence says so."""
    closed = dict(HOLDING_80, owner_node="CG-ZZG", end_date="2025-12-31", is_disposal=1,
                  disposal_date="2025-12-31", disposal_price=9000)
    successor = {"name": SUCCESSOR, "consolidation_group": "ZZG", "data_area_id": "ZZE",
                 "owner_node": "CG-ZZG", "effective_date": "2026-01-01", "end_date": "2026-06-30",
                 "ownership_pct": 20, "consolidation_method": "equity", "docstatus": 1,
                 "is_disposal": 1}
    other = {"name": "BD-ZZG-ZZE-2026-06-30", "ownership_period": SUCCESSOR, "docstatus": 1}
    _Site(root=dict(ROOT_RETAINED), ownership=[closed, successor], disposals=[other])
    deal = _retained_deal(docstatus=1, ownership_period="OP-ZZG-ZZE-2020-01-01",
                          retained_ownership_period=SUCCESSOR)
    message = _refused(deal.before_cancel)
    assert "BD-ZZG-ZZE-2026-06-30" in message and "cancel" in message.lower()
    # a cancelled later disposal does not block
    _Site(root=dict(ROOT_RETAINED), ownership=[closed, successor],
          disposals=[dict(other, docstatus=2)])
    deal.before_cancel()
