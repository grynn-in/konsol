"""konsol#757 review M3 and m5: an allocation moves cost between accounts that
translate at one method, and onto a profit-and-loss account.

IAS 21: an allocation reclassifies amounts the consolidation has already
translated, so it must create no exchange difference. That is the line the
codebase drew for the year-end close (konsolidat#259-1): the close moves
translated amounts and leaves no CTA. A rule set whose Cost Pool Accounts
translate at the average rate and whose Declared Allocation Account the chart
leaves at closing would send a leg at one rate and receive it at another; the
group view's conserved test names the slice and both rates (its backstop, kept
at error), and this refuses the rule set before a run exists.

The method is Main Account.fx_method; blank counts as closing, the core's rule
for an undeclared account. Only the Declared Allocation Account mode is
checked: under Sender's Own Accounts a line stays on its account, so both legs
translate alike whatever the pool mixes.

m5: a Balance Sheet account (Statement Section) cannot be the Allocation
Account: the consolidation retranslates a balance sheet account at each
closing rate (konsolidat#257), so the group view's booked amount on it could
never tie to the CTB. Refused at the rule set, re-checked at the run.

Round 2, m-d: an Allocation Account declared at the historical rate cannot be
the Allocation Account either, even when the pool is historical too (so the
one-method rule is quiet): a historical rate is the tranche the equity
movement that posted the balance carries, and a Declared Allocation Account no
trial balance row ever touched has no consolidated row and no tranche, so
gold_cost_allocation_group_pnl leaves its lines out (rate_source
'unresolved') and the allocation no longer nets to zero in group currency.
Same three gates, same report.

Three places refuse, one reports, as konsol#755 did for intercompany accounts:
the Rule Set at an Active save, the Run at its approval (one FOR UPDATE re-read
of the chart serves the intercompany rule and this one), and a report-only
patch that names existing rule sets and approved runs the gates would refuse.
The pure messages are tested on plain dicts; the controllers load by file path
against a stub frappe (the pattern of test_cost_allocation_intercompany.py).
"""
import importlib.util
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EPM_DIR = os.path.join(APP_DIR, "epm", "doctype")
RS_PY = os.path.join(EPM_DIR, "cost_allocation_rule_set", "cost_allocation_rule_set.py")
RUN_PY = os.path.join(EPM_DIR, "cost_allocation_run", "cost_allocation_run.py")
PATCH_ID = "konsol.patches.report_mixed_translation_methods_in_allocation_rules"
PATCH_PY = os.path.join(APP_DIR, "patches", "report_mixed_translation_methods_in_allocation_rules.py")
HANDBOOK = os.path.join(APP_DIR, "handbook_pages", "cost-allocation.md")

ONE_METHOD = ("An allocation reclassifies amounts the consolidation has already translated, so it must "
              "create no exchange difference (IAS 21; the rule the year-end close follows, konsolidat#259-1): "
              "every account it moves cost on must translate at one method.")


# -- pure: the messages ----------------------------------------------------------

def test_model_blank_fx_method_counts_as_closing():
    from konsol import cost_allocation_model as m
    assert m.translation_method("") == "closing"
    assert m.translation_method(None) == "closing"
    assert m.translation_method(" Average ") == "average"


def test_model_is_quiet_when_pool_and_allocation_account_share_a_method():
    from konsol import cost_allocation_model as m
    assert m.translation_method_errors({"6000": [("6000", "average")], "7000": [("7000", "average")]},
                                       "6999", "average") == []
    # blank and closing are the same method
    assert m.translation_method_errors({"1500": [("1500", "")]}, "1599", "closing") == []
    # no Declared Allocation Account: nothing to compare
    assert m.translation_method_errors({"6000": [("6000", "average")], "7000": [("7000", "closing")]},
                                       None, None) == []


def test_model_names_every_account_with_its_method_when_they_differ():
    from konsol import cost_allocation_model as m
    errs = m.translation_method_errors({"6000": [("6010", "average"), ("6020", "average")]}, "6999", "")
    assert errs == [
        "Cost Pool Accounts and the Allocation Account translate at different methods: "
        "6010 (average), 6020 (average) under 6000; Allocation Account 6999 (closing, no Fx Method declared). "
        + ONE_METHOD + " Declare one Fx Method for them on the chart, or choose an Allocation Account "
        "at the pool's method."]


def test_model_names_a_pool_that_mixes_methods_on_its_own():
    """Two pool accounts at different methods can never both match one allocation account."""
    from konsol import cost_allocation_model as m
    errs = m.translation_method_errors({"6000": [("6000", "average")], "7000": [("7000", "closing")]},
                                       "6999", "average")
    assert len(errs) == 1
    assert errs[0].startswith("Cost Pool Accounts and the Allocation Account translate at different methods: "
                              "6000 (average); 7000 (closing); Allocation Account 6999 (average). ")


def test_model_refuses_a_balance_sheet_allocation_account():
    from konsol import cost_allocation_model as m
    assert m.balance_sheet_allocation_account_error("1500", "Balance Sheet") == (
        "Allocation Account 1500 is a Balance Sheet account (Statement Section). An allocation moves "
        "profit-and-loss cost, and the consolidation retranslates a balance sheet account at each closing "
        "rate (konsolidat#257), so the group view could never tie it to the consolidated trial balance. "
        "Choose a Profit and Loss account.")
    assert m.balance_sheet_allocation_account_error("6999", "Profit and Loss") is None
    assert m.balance_sheet_allocation_account_error("6999", "") is None
    assert m.balance_sheet_allocation_account_error(None, "Balance Sheet") is None


HISTORICAL = ("Allocation Account 6999 translates at the historical rate (Fx Method). A historical rate is the "
              "tranche of the equity movement that posted the balance, read back from the consolidated trial "
              "balance; a Declared Allocation Account no trial balance row ever touched has no consolidated row "
              "and no tranche, so the group view would have to leave its lines out and the allocation would not "
              "net to zero in group currency. Declare the account at Average or Closing on the chart, or choose "
              "an Allocation Account at the pool's method.")


def test_model_refuses_a_historical_rate_allocation_account():
    from konsol import cost_allocation_model as m
    assert m.historical_allocation_account_error("6999", "historical") == HISTORICAL
    # the method is read as translation_method reads it
    assert m.historical_allocation_account_error("6999", " Historical ") == HISTORICAL
    assert m.historical_allocation_account_error("6999", "average") is None
    assert m.historical_allocation_account_error("6999", "") is None
    assert m.historical_allocation_account_error(None, "historical") is None


# -- Rule Set: refused at an Active save ------------------------------------------

class _Refused(Exception):
    pass


class _Row:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def as_dict(self):
        return dict(self.__dict__)


class _ThrowingFrappe:
    def throw(self, message, *args, **kwargs):
        raise _Refused(message)


def _install_document_stub():
    if "frappe.model.document" in sys.modules:
        return

    class Document:
        pass
    model = types.ModuleType("frappe.model")
    document = types.ModuleType("frappe.model.document")
    document.Document = Document
    sys.modules.setdefault("frappe", types.ModuleType("frappe"))
    sys.modules["frappe.model"] = model
    sys.modules["frappe.model.document"] = document


def _rs_module(chart=None, members=("IT", "HR", "Sales", "Ops")):
    """The rule set controller with its reads stubbed. ``chart`` is what the
    chart answers per declared account: {account: {"leaves": [(leaf, fx_method)],
    "statement_section": ...}}; an account not in it is a posting account at
    the average rate in the Profit and Loss."""
    _install_document_stub()
    spec = importlib.util.spec_from_file_location("cost_allocation_rule_set_757", RS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.frappe = _ThrowingFrappe()
    module._dimension_state = lambda dim: ("Published", 1)
    module._dimension_members = lambda dim: set(members)
    module._driver_dimensions = lambda names: {n: "dim_zz" for n in names}
    module._intercompany_under = lambda accounts: {}
    module.asked = []
    chart = chart or {}

    def translation_facts_under(accounts):
        module.asked.append(list(accounts))
        return {a: dict(chart.get(a, {"leaves": [(a, "average")], "statement_section": "Profit and Loss"}))
                for a in accounts}
    module._translation_facts_under = translation_facts_under
    return module


def _rs_doc(module, **over):
    doc = module.CostAllocationRuleSet.__new__(module.CostAllocationRuleSet)
    doc.name = "CARS-00001"
    doc.rule_set_name = "ZZ Shared Services"
    doc.status = "Active"
    doc.entity = "ZZE"
    doc.allocation_dimension = "dim_zz"
    doc.method = "Step-Down"
    doc.receiver_account_mode = "Declared Allocation Account"
    doc.allocation_account = "6999"
    doc.accounts = [_Row(main_account="6000"), _Row(main_account="7000")]
    doc.rules = [_Row(step=1, sender_member="IT", driver="ZZ Head", basis="Share of Pool"),
                 _Row(step=2, sender_member="HR", driver="ZZ Head", basis="Share of Pool")]
    doc.receivers = [_Row(step=1, receiver_member="HR"), _Row(step=1, receiver_member="Sales"),
                     _Row(step=2, receiver_member="Sales"), _Row(step=2, receiver_member="Ops")]
    doc.rates = []
    for k, v in over.items():
        setattr(doc, k, v)
    return doc


def _refusal(doc):
    try:
        doc.validate()
    except _Refused as exc:
        return str(exc)
    return None


def test_rule_set_saves_when_pool_and_allocation_account_translate_alike():
    m = _rs_module()
    assert _refusal(_rs_doc(m)) is None
    # the chart was asked about every pool account and the allocation account, once
    assert m.asked == [["6000", "7000", "6999"]]


def test_rule_set_refuses_an_allocation_account_left_at_closing_against_an_average_pool():
    m = _rs_module(chart={"6999": {"leaves": [("6999", "")], "statement_section": "Profit and Loss"}})
    msg = _refusal(_rs_doc(m))
    assert msg == ("Cost Pool Accounts and the Allocation Account translate at different methods: "
                   "6000 (average); 7000 (average); Allocation Account 6999 (closing, no Fx Method declared). "
                   + ONE_METHOD + " Declare one Fx Method for them on the chart, or choose an Allocation "
                   "Account at the pool's method.")


def test_rule_set_names_the_leaves_under_a_pool_heading():
    m = _rs_module(chart={"6000": {"leaves": [("6010", "average"), ("6020", "historical")],
                                   "statement_section": "Profit and Loss"}})
    msg = _refusal(_rs_doc(m))
    assert msg and "6010 (average), 6020 (historical) under 6000" in msg


def test_rule_set_refuses_a_balance_sheet_allocation_account_naming_it():
    m = _rs_module(chart={"1500": {"leaves": [("1500", "average")], "statement_section": "Balance Sheet"}})
    msg = _refusal(_rs_doc(m, allocation_account="1500"))
    assert msg and msg.startswith("Allocation Account 1500 is a Balance Sheet account (Statement Section).")
    assert "Choose a Profit and Loss account." in msg


def test_rule_set_lists_the_method_and_balance_sheet_problems_in_one_throw():
    m = _rs_module(chart={"1500": {"leaves": [("1500", "closing")], "statement_section": "Balance Sheet"}})
    msg = _refusal(_rs_doc(m, allocation_account="1500"))
    assert msg and "translate at different methods" in msg and "is a Balance Sheet account" in msg
    assert msg.count("<br>") == 1, msg


def test_rule_set_refuses_a_historical_rate_allocation_account_even_against_a_historical_pool():
    """The one-method rule is quiet (every account historical); the historical rule is not."""
    chart = {a: {"leaves": [(a, "historical")], "statement_section": "Profit and Loss"}
             for a in ("6000", "7000", "6999")}
    m = _rs_module(chart=chart)
    msg = _refusal(_rs_doc(m))
    assert msg == HISTORICAL


def test_rule_set_lists_the_method_and_historical_problems_in_one_throw():
    m = _rs_module(chart={"6999": {"leaves": [("6999", "historical")], "statement_section": "Profit and Loss"}})
    msg = _refusal(_rs_doc(m))
    assert msg and "translate at different methods" in msg and "Allocation Account 6999 (historical)" in msg
    assert HISTORICAL in msg
    assert msg.count("<br>") == 1, msg


def test_rule_set_does_not_check_senders_own_accounts_mode():
    """A line stays on its own account, so both legs translate alike whatever the pool mixes."""
    m = _rs_module(chart={"7000": {"leaves": [("7000", "closing")], "statement_section": "Profit and Loss"}})
    doc = _rs_doc(m, receiver_account_mode="Sender's Own Accounts", allocation_account="")
    assert _refusal(doc) is None
    assert m.asked == []


def test_rule_set_saves_a_legacy_mixed_rule_set_while_not_active():
    for status in ("Draft", "Inactive"):
        m = _rs_module(chart={"6999": {"leaves": [("6999", "")], "statement_section": "Balance Sheet"}})
        assert _refusal(_rs_doc(m, status=status)) is None, status
        assert m.asked == [], status


def test_rule_set_translation_read_walks_the_account_tree():
    """The real helper: a posting account answers itself; a heading answers the
    posting accounts under it by nested set (lft/rgt); each with its fx_method;
    the declared account's own Statement Section rides along; an unknown
    account (the Link check refuses that) is left out."""
    _install_document_stub()
    spec = importlib.util.spec_from_file_location("cost_allocation_rule_set_757_read", RS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    chart = {"6000": {"lft": 1, "rgt": 8, "is_group": 1, "fx_method": "", "statement_section": "Profit and Loss"},
             "6010": {"lft": 2, "rgt": 3, "is_group": 0, "fx_method": "average", "statement_section": "Profit and Loss"},
             "6020": {"lft": 4, "rgt": 5, "is_group": 0, "fx_method": "", "statement_section": "Profit and Loss"},
             "6030": {"lft": 6, "rgt": 7, "is_group": 0, "fx_method": "historical", "statement_section": "Profit and Loss"},
             "1500": {"lft": 9, "rgt": 10, "is_group": 0, "fx_method": "closing", "statement_section": "Balance Sheet"}}
    calls = []

    def get_value(doctype, name, fields, as_dict=False):
        assert doctype == "Main Account" and as_dict
        row = chart.get(name)
        return types.SimpleNamespace(**row) if row else None

    def get_all(doctype, filters=None, fields=None, order_by=None, **k):
        assert doctype == "Main Account" and order_by == "lft" and set(fields) == {"name", "fx_method"}
        calls.append(filters)
        lo, hi = filters["lft"][1], filters["rgt"][1]
        return [types.SimpleNamespace(name=n, fx_method=r["fx_method"])
                for n, r in sorted(chart.items(), key=lambda kv: kv[1]["lft"])
                if r["is_group"] == filters["is_group"] and lo <= r["lft"] and r["rgt"] <= hi]
    module.frappe = types.SimpleNamespace(db=types.SimpleNamespace(get_value=get_value), get_all=get_all)
    assert module._translation_facts_under(["6000", "1500", "9999"]) == {
        "6000": {"leaves": [("6010", "average"), ("6020", ""), ("6030", "historical")],
                 "statement_section": "Profit and Loss"},
        "1500": {"leaves": [("1500", "closing")], "statement_section": "Balance Sheet"}}
    # the tree is walked for the heading only
    assert [c["lft"][1] for c in calls] == [1]


# -- Run: refused at submit from one locked chart read ----------------------------

def _k8_world():
    from konsol.tests import test_cost_allocation_run as rt
    _install_document_stub()
    sys.modules["frappe"].whitelist = lambda *a, **k: (lambda fn: fn)
    w = rt._World()
    return rt, w, rt._k8(w)


def _run_with_accounts(rt, module, **over):
    accounts = [rt._Row(main_account="6000", declared_account="6000"),
                rt._Row(main_account="6010", declared_account="6000"),
                rt._Row(main_account="7000", declared_account="7000")]
    return rt._k8_run(module, accounts=accounts, allocation_account="6999",
                      receiver_account_mode="Declared Allocation Account", **over)


def test_run_submit_reads_the_chart_once_for_update_with_both_rules_facts():
    rt, w, m = _k8_world()
    w.fx_methods.update({"6000": "average", "6010": "average", "7000": "average", "6999": "average"})
    _run_with_accounts(rt, m).before_submit()
    reads = [(q, v) for q, v in w.sql if "`tabMain Account`" in q]
    assert len(reads) == 1
    q, v = reads[0]
    assert "FOR UPDATE" in q and "allow_ic" in q and "fx_method" in q and "statement_section" in q
    assert sorted(v["names"]) == ["6000", "6010", "6999", "7000"]


def test_run_submit_refuses_an_allocation_account_whose_method_changed_since_the_rule_set_was_saved():
    rt, w, m = _k8_world()
    w.fx_methods.update({"6000": "average", "6010": "average", "7000": "average", "6999": "closing"})
    msg = rt._refused(_run_with_accounts(rt, m).before_submit)
    assert msg.startswith("Cost Allocation Run: CAR-00001: rule set ZZ Rules moves cost between accounts "
                          "that translate at different methods. ")
    assert "6000 (average), 6010 (average) under 6000; 7000 (average); Allocation Account 6999 (closing)." in msg
    assert msg.endswith("Change the rule set or the chart, then recompute the weights.")


def test_run_submit_refuses_an_allocation_account_that_became_balance_sheet():
    rt, w, m = _k8_world()
    w.fx_methods.update({"6000": "average", "6010": "average", "7000": "average", "6999": "average"})
    w.statement_sections["6999"] = "Balance Sheet"
    msg = rt._refused(_run_with_accounts(rt, m).before_submit)
    assert "Allocation Account 6999 is a Balance Sheet account (Statement Section)." in msg


def test_run_submit_refuses_an_allocation_account_that_became_historical():
    rt, w, m = _k8_world()
    w.fx_methods.update({"6000": "historical", "6010": "historical", "7000": "historical", "6999": "historical"})
    msg = rt._refused(_run_with_accounts(rt, m).before_submit)
    assert msg.startswith("Cost Allocation Run: CAR-00001: rule set ZZ Rules names an Allocation Account at the "
                          "historical rate. ")
    assert HISTORICAL in msg
    assert msg.endswith("Change the rule set or the chart, then recompute the weights.")


def test_run_submit_in_senders_own_accounts_mode_checks_no_method():
    rt, w, m = _k8_world()
    w.fx_methods.update({"6000": "average", "6010": "closing", "7000": "historical"})
    accounts = [rt._Row(main_account="6000", declared_account="6000"),
                rt._Row(main_account="6010", declared_account="6000"),
                rt._Row(main_account="7000", declared_account="7000")]
    rt._k8_run(m, accounts=accounts, allocation_account=None,
               receiver_account_mode="Sender's Own Accounts").before_submit()


# -- patch: report, change nothing -------------------------------------------------

def test_patch_is_registered_in_patches_txt():
    lines = [l.strip() for l in open(os.path.join(APP_DIR, "patches.txt"))]
    assert PATCH_ID in lines
    assert os.path.exists(PATCH_PY)


def _run_patch(site, missing_tables=(), missing_columns=()):
    """``site``: {doctype: [row dicts]}. Returns (printed lines, logged errors, writes, reads)."""
    frappe = types.ModuleType("frappe")
    log = types.SimpleNamespace(printed=[], logged=[], writes=[], reads=[])

    def get_all(doctype, filters=None, fields=None, pluck=None, **k):
        log.reads.append(doctype)
        rows = []
        for r in site.get(doctype, []):
            ok = True
            for key, want in (filters or {}).items():
                if isinstance(want, list) and want[0] == "in":
                    ok = ok and r.get(key) in want[1]
                else:
                    ok = ok and r.get(key) == want
            if ok:
                rows.append(dict(r))
        return [r[pluck] for r in rows] if pluck else rows

    class DB:
        def table_exists(self, doctype):
            return doctype not in missing_tables

        def has_column(self, doctype, column):
            return (doctype, column) not in missing_columns

        def sql(self, *a, **k):
            log.writes.append(a)
            return []

        def set_value(self, *a, **k):
            log.writes.append(a)

    frappe.get_all = get_all
    frappe.db = DB()
    frappe.log_error = lambda title=None, message=None, **k: log.logged.append((title, message))
    saved = sys.modules.get("frappe")
    sys.modules["frappe"] = frappe
    try:
        spec = importlib.util.spec_from_file_location("fx_alloc_patch_under_test", PATCH_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.frappe = frappe
        mod.print = lambda *a: log.printed.append(" ".join(str(x) for x in a))
        mod.execute()
    finally:
        if saved is None:
            sys.modules.pop("frappe", None)
        else:
            sys.modules["frappe"] = saved
    return log


_CHART = [{"name": "6000", "lft": 1, "rgt": 6, "is_group": 1, "fx_method": "", "statement_section": "Profit and Loss"},
          {"name": "6010", "lft": 2, "rgt": 3, "is_group": 0, "fx_method": "average", "statement_section": "Profit and Loss"},
          {"name": "6020", "lft": 4, "rgt": 5, "is_group": 0, "fx_method": "average", "statement_section": "Profit and Loss"},
          {"name": "7000", "lft": 7, "rgt": 8, "is_group": 0, "fx_method": "average", "statement_section": "Profit and Loss"},
          {"name": "6999", "lft": 9, "rgt": 10, "is_group": 0, "fx_method": "", "statement_section": "Profit and Loss"},
          {"name": "6998", "lft": 11, "rgt": 12, "is_group": 0, "fx_method": "average", "statement_section": "Profit and Loss"},
          {"name": "1500", "lft": 13, "rgt": 14, "is_group": 0, "fx_method": "average", "statement_section": "Balance Sheet"},
          {"name": "6996", "lft": 15, "rgt": 16, "is_group": 0, "fx_method": "historical", "statement_section": "Profit and Loss"},
          {"name": "6997", "lft": 17, "rgt": 18, "is_group": 0, "fx_method": "historical", "statement_section": "Profit and Loss"}]


def _site(**over):
    site = {
        "Main Account": _CHART,
        "Cost Allocation Rule Set": [
            {"name": "CARS-00001", "rule_set_name": "ZZ Mixed", "status": "Active",
             "receiver_account_mode": "Declared Allocation Account", "allocation_account": "6999"},
            {"name": "CARS-00002", "rule_set_name": "ZZ Clean", "status": "Active",
             "receiver_account_mode": "Declared Allocation Account", "allocation_account": "6998"},
            {"name": "CARS-00003", "rule_set_name": "ZZ Own", "status": "Active",
             "receiver_account_mode": "Sender's Own Accounts", "allocation_account": None},
            {"name": "CARS-00004", "rule_set_name": "ZZ Balance Sheet", "status": "Inactive",
             "receiver_account_mode": "Declared Allocation Account", "allocation_account": "1500"},
            {"name": "CARS-00005", "rule_set_name": "ZZ Historical", "status": "Active",
             "receiver_account_mode": "Declared Allocation Account", "allocation_account": "6997"},
        ],
        "Cost Allocation Rule Set Account": [
            {"parent": "CARS-00001", "main_account": "6000"},
            {"parent": "CARS-00002", "main_account": "7000"},
            {"parent": "CARS-00003", "main_account": "7000"},
            {"parent": "CARS-00004", "main_account": "7000"},
            {"parent": "CARS-00005", "main_account": "6996"},
        ],
        "Cost Allocation Run": [
            {"name": "CAR-00001", "rule_set": "CARS-00001", "docstatus": 1,
             "receiver_account_mode": "Declared Allocation Account", "allocation_account": "6999"},
            {"name": "CAR-00002", "rule_set": "CARS-00002", "docstatus": 1,
             "receiver_account_mode": "Declared Allocation Account", "allocation_account": "6998"},
            {"name": "CAR-00004", "rule_set": "CARS-00004", "docstatus": 0,
             "receiver_account_mode": "Declared Allocation Account", "allocation_account": "1500"},
            {"name": "CAR-00005", "rule_set": "CARS-00005", "docstatus": 1,
             "receiver_account_mode": "Declared Allocation Account", "allocation_account": "6997"},
        ],
        "Cost Allocation Run Account": [
            {"parent": "CAR-00001", "main_account": "6010", "declared_account": "6000"},
            {"parent": "CAR-00001", "main_account": "6020", "declared_account": "6000"},
            {"parent": "CAR-00002", "main_account": "7000", "declared_account": "7000"},
            {"parent": "CAR-00004", "main_account": "7000", "declared_account": "7000"},
            {"parent": "CAR-00005", "main_account": "6996", "declared_account": "6996"},
        ],
    }
    site.update(over)
    return site


def test_patch_names_each_rule_set_and_approved_run_the_gates_would_refuse_and_changes_nothing():
    log = _run_patch(_site())
    assert log.writes == []
    assert len(log.logged) == 1
    title, message = log.logged[0]
    assert title == "report_mixed_translation_methods_in_allocation_rules"
    assert "\n".join(log.printed) == message
    assert ("CARS-00001 (ZZ Mixed, Active): Cost Pool Accounts and the Allocation Account translate at "
            "different methods: 6010 (average), 6020 (average) under 6000; Allocation Account 6999 "
            "(closing, no Fx Method declared)." in message)
    assert "CARS-00004 (ZZ Balance Sheet, Inactive): Allocation Account 1500 is a Balance Sheet account" in message
    # round 2, m-d: a historical pool and allocation account pass the one-method rule and are named here
    assert ("CARS-00005 (ZZ Historical, Active): Allocation Account 6997 translates at the historical rate "
            "(Fx Method)." in message)
    assert "CARS-00002" not in message and "CARS-00003" not in message
    # approved runs only: the draft CAR-00004 is refused at its own submit
    assert "CAR-00001 (rule set CARS-00001): Cost Pool Accounts and the Allocation Account translate" in message
    assert "CAR-00005 (rule set CARS-00005): Allocation Account 6997 translates at the historical rate" in message
    assert "CAR-00002" not in message and "CAR-00004" not in message
    assert "Nothing was changed" in message
    assert "3 rule set(s)" in message and "2 approved run(s)" in message
    assert "onto a Balance Sheet account, or onto an account at the historical rate" in message


def test_patch_returns_early_when_a_table_or_column_is_missing():
    for table in ("Cost Allocation Rule Set", "Cost Allocation Rule Set Account",
                  "Cost Allocation Run", "Cost Allocation Run Account", "Main Account"):
        log = _run_patch(_site(), missing_tables=(table,))
        assert log.reads == [] and log.logged == [] and log.writes == [], table
        assert log.printed == ["report_mixed_translation_methods_in_allocation_rules: skipped, "
                               "table %s does not exist yet (it is created by the model sync "
                               "that follows the patches); run the report after migrate if needed."
                               % table], table
    for doctype, column in (("Cost Allocation Run Account", "declared_account"), ("Main Account", "fx_method"),
                            ("Cost Allocation Rule Set", "receiver_account_mode")):
        log = _run_patch(_site(), missing_columns=((doctype, column),))
        assert log.reads == [] and log.logged == [] and log.writes == [], column
        assert log.printed == ["report_mixed_translation_methods_in_allocation_rules: skipped, column "
                               "%s of %s does not exist yet (it is added by the model sync that follows "
                               "the patches); run the report after migrate if needed." % (column, doctype)]


def test_patch_is_quiet_when_every_rule_set_translates_at_one_method():
    chart = [dict(r, fx_method="average", statement_section="Profit and Loss") for r in _CHART]
    log = _run_patch(_site(**{"Main Account": chart}))
    assert log.logged == [] and log.writes == []
    assert log.printed == ["report_mixed_translation_methods_in_allocation_rules: every cost allocation "
                           "rule set and approved run moves cost between accounts of one translation "
                           "method, onto a Profit and Loss account at the average or closing rate."]


# -- Handbook -----------------------------------------------------------------------

def test_handbook_group_view_section_states_the_one_method_rule():
    with open(HANDBOOK, encoding="utf-8") as f:
        text = f.read()
    section = text.split("## The group view", 1)[1].split("\n## ", 1)[0]
    assert "IAS 21" in section and "Fx Method" in section
    assert "refuse" in section.lower() and "Balance Sheet" in section
    # round 2, m-d: the historical-rate allocation account is named as refused
    assert "historical" in section.lower()
    # round 2, m-c: the close identity is qualified as in the core
    assert "pro-rated deal period" in section and "share change" in section
