"""konsol#755: an intercompany account cannot carry allocated cost.

Consolidation eliminates intercompany balances. An allocation that moves cost
on one (a pool account, or the Declared Allocation Account) would show in the
allocated P&L an amount the group view counts twice or does not have at all.
The flag is Main Account.allow_ic, the flag the intercompany partner rule reads
(decision 2 Oct 2026: a gate plus a data rule).

Three places refuse, one place does not:

- Cost Allocation Rule Set, at save: a Cost Pool Account that is intercompany,
  or a group whose descendants include one, and an intercompany Allocation
  Account. The message names the account and the field.
- Cost Allocation Run, at submit (the approval): the snapshotted pool accounts
  and the allocation account are re-read FOR UPDATE, so an account that became
  intercompany after the rule set was saved refuses the run, naming the
  account and the rule set.
- Cost Allocation Driver (Account Set source): not refused. A driver reads the
  accounts' balances as a statistic to split the pool by; nothing is moved on
  them and nothing of them reaches the allocated P&L, so an intercompany
  balance there is the entity's own policy, not a group-view error.

The pure messages are tested on plain dicts; the controllers load by file path
against a stub frappe, the pattern of test_cost_allocation_rates.py and the K8
world of test_cost_allocation_run.py. The patch runs against a recording stub.
"""
import importlib.util
import os
import re
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EPM_DIR = os.path.join(APP_DIR, "epm", "doctype")
RS_PY = os.path.join(EPM_DIR, "cost_allocation_rule_set", "cost_allocation_rule_set.py")
DRIVER_PY = os.path.join(EPM_DIR, "cost_allocation_driver", "cost_allocation_driver.py")
RUN_PY = os.path.join(EPM_DIR, "cost_allocation_run", "cost_allocation_run.py")
PATCH_ID = "konsol.patches.report_intercompany_accounts_in_allocation_rules"
PATCH_PY = os.path.join(APP_DIR, "patches", "report_intercompany_accounts_in_allocation_rules.py")
HANDBOOK = os.path.join(APP_DIR, "handbook_pages", "cost-allocation.md")

ELIMINATED = ("Consolidation eliminates intercompany balances, so cost moved on one would be "
              "counted twice at group level, or show a cost the group does not have.")


# -- pure: the messages ----------------------------------------------------------

def test_model_names_an_intercompany_pool_leaf_and_the_field():
    from konsol import cost_allocation_model as m
    assert m.INTERCOMPANY_ELIMINATED == ELIMINATED
    errs = m.intercompany_account_errors({"6010": ["6010"]})
    assert errs == ["Cost pool account 6010 is an intercompany account (Allow Intercompany). "
                    + ELIMINATED + " Remove it from Cost Pool Accounts."]


def test_model_names_the_intercompany_descendants_of_a_pool_group():
    from konsol import cost_allocation_model as m
    errs = m.intercompany_account_errors({"6000": ["6010", "6020"]})
    assert errs == ["Cost pool account 6000 includes intercompany accounts 6010, 6020 "
                    "(Allow Intercompany). " + ELIMINATED
                    + " Name the accounts under 6000 that are not intercompany instead."]
    one = m.intercompany_account_errors({"6000": ["6010"]})
    assert one[0].startswith("Cost pool account 6000 includes intercompany account 6010 ")


def test_model_names_an_intercompany_allocation_account():
    from konsol import cost_allocation_model as m
    assert m.intercompany_account_errors({}, allocation_account="6999") == [
        "Allocation Account 6999 is an intercompany account (Allow Intercompany). " + ELIMINATED
        + " Choose an account that is not intercompany."]


def test_model_lists_every_problem_in_pool_order_then_the_allocation_account():
    from konsol import cost_allocation_model as m
    errs = m.intercompany_account_errors({"7000": ["7000"], "6000": ["6010"]}, allocation_account="6999")
    assert [re.search(r"\b\d{4}\b", e).group() for e in errs] == ["7000", "6000", "6999"]
    assert m.intercompany_account_errors({}) == []


# -- Rule Set: refused at save ---------------------------------------------------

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


def _rs_module(ic_under=None, members=("IT", "HR", "Sales", "Ops")):
    """The rule set controller with its reads stubbed. ``ic_under`` is what the
    chart answers: {declared account: [intercompany accounts under it]}."""
    _install_document_stub()
    spec = importlib.util.spec_from_file_location("cost_allocation_rule_set_755", RS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.frappe = _ThrowingFrappe()
    module._dimension_state = lambda dim: ("Published", 1)
    module._dimension_members = lambda dim: set(members)
    module._driver_dimensions = lambda names: {n: "dim_zz" for n in names}
    module.asked = []

    def intercompany_under(accounts):
        module.asked.append(list(accounts))
        return {a: list(ic_under[a]) for a in accounts if a in (ic_under or {})}
    module._intercompany_under = intercompany_under
    # konsol#757 M3/m5: every account a posting account at the average rate, in the P&L
    module._translation_facts_under = lambda accounts: {
        a: {"leaves": [(a, "average")], "statement_section": "Profit and Loss"} for a in accounts}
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


def test_rule_set_saves_when_no_pool_or_allocation_account_is_intercompany():
    m = _rs_module(ic_under={})
    assert _refusal(_rs_doc(m)) is None
    # the chart was asked about every pool account and the allocation account, once
    assert m.asked == [["6000", "7000", "6999"]]


def test_rule_set_refuses_an_intercompany_pool_account_naming_it():
    m = _rs_module(ic_under={"7000": ["7000"]})
    msg = _refusal(_rs_doc(m))
    assert msg == ("Cost pool account 7000 is an intercompany account (Allow Intercompany). "
                   + ELIMINATED + " Remove it from Cost Pool Accounts.")


def test_rule_set_refuses_a_pool_group_with_an_intercompany_descendant():
    """A group account includes its descendants, so the pool would move the
    intercompany leaf's balance although the leaf is never named."""
    m = _rs_module(ic_under={"6000": ["6010"]})
    msg = _refusal(_rs_doc(m))
    assert msg and msg.startswith("Cost pool account 6000 includes intercompany account 6010 ")
    assert "Name the accounts under 6000 that are not intercompany instead." in msg


def test_rule_set_refuses_an_intercompany_allocation_account():
    m = _rs_module(ic_under={"6999": ["6999"]})
    msg = _refusal(_rs_doc(m))
    assert msg == ("Allocation Account 6999 is an intercompany account (Allow Intercompany). "
                   + ELIMINATED + " Choose an account that is not intercompany.")


def test_rule_set_does_not_ask_about_a_blank_allocation_account():
    m = _rs_module(ic_under={})
    doc = _rs_doc(m, receiver_account_mode="Sender's Own Accounts", allocation_account="")
    assert _refusal(doc) is None
    assert m.asked == [["6000", "7000"]]


def test_rule_set_saves_a_legacy_intercompany_pool_while_not_active():
    """Review m1 (konsol#756): a rule set saved before this rule must stay
    editable, if only to retire it. A run needs an Active rule set, so the check
    applies to an Active save only; Draft and Inactive save and ask the chart nothing."""
    for status in ("Draft", "Inactive"):
        m = _rs_module(ic_under={"7000": ["7000"], "6999": ["6999"]})
        assert _refusal(_rs_doc(m, status=status)) is None, status
        assert m.asked == [], status


def test_rule_set_refuses_activation_while_an_intercompany_account_is_named():
    m = _rs_module(ic_under={"7000": ["7000"]})
    msg = _refusal(_rs_doc(m, status="Active"))
    assert msg and msg.startswith("Cost pool account 7000 is an intercompany account")


def test_rule_set_lists_intercompany_problems_with_the_model_problems_in_one_throw():
    m = _rs_module(ic_under={"7000": ["7000"]})
    doc = _rs_doc(m, receivers=[_Row(step=1, receiver_member="HR")])
    msg = _refusal(doc)
    assert msg and "Step 2 has no receiver." in msg
    assert "Cost pool account 7000 is an intercompany account" in msg
    assert msg.count("<br>") == 1, msg


def test_rule_set_intercompany_read_walks_the_account_tree():
    """The real helper: a leaf with allow_ic names itself; a heading answers the
    allow_ic accounts under it by nested set (lft/rgt); a clean account or an
    unknown one (the Link check refuses that) is left out."""
    _install_document_stub()
    spec = importlib.util.spec_from_file_location("cost_allocation_rule_set_755_read", RS_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    chart = {"6000": {"lft": 1, "rgt": 8, "allow_ic": 0},
             "6010": {"lft": 2, "rgt": 3, "allow_ic": 1},
             "6020": {"lft": 4, "rgt": 5, "allow_ic": 0},
             "6030": {"lft": 6, "rgt": 7, "allow_ic": 1},
             "7000": {"lft": 9, "rgt": 10, "allow_ic": 1},
             "8000": {"lft": 11, "rgt": 12, "allow_ic": 0}}
    calls = []

    def get_value(doctype, name, fields, as_dict=False):
        assert doctype == "Main Account" and as_dict
        row = chart.get(name)
        return types.SimpleNamespace(**row) if row else None

    def get_all(doctype, filters=None, pluck=None, order_by=None, **k):
        assert doctype == "Main Account" and pluck == "name" and order_by == "lft"
        calls.append(filters)
        lo, hi = filters["lft"][1], filters["rgt"][1]
        return [n for n, r in sorted(chart.items(), key=lambda kv: kv[1]["lft"])
                if r["allow_ic"] == filters["allow_ic"] and lo <= r["lft"] and r["rgt"] <= hi]
    module.frappe = types.SimpleNamespace(db=types.SimpleNamespace(get_value=get_value), get_all=get_all)
    assert module._intercompany_under(["6000", "7000", "8000", "9999"]) == {
        "6000": ["6010", "6030"], "7000": ["7000"]}
    # the tree is walked for headings and clean leaves only; an allow_ic leaf names itself
    assert [c["lft"][1] for c in calls] == [1, 11]


# -- Driver: an Account Set driver is not refused --------------------------------

def test_driver_account_set_reads_an_intercompany_account_without_refusing():
    """Decision (konsol#755): a driver's accounts are read as a statistic to
    split the pool by; nothing moves on them and nothing of them reaches the
    allocated P&L. Whether intercompany revenue should drive a split is the
    entity's policy. The controller therefore has no intercompany read, and
    this test pins that: add one only with the decision revisited."""
    with open(DRIVER_PY) as f:
        source = f.read()
    assert "allow_ic" not in source and "intercompany" not in source.lower()
    # review m3: the exemption's reason, worded the same everywhere it is given
    for path in (RS_PY, RUN_PY, PATCH_PY, os.path.join(APP_DIR, "cost_allocation_model.py")):
        with open(path) as f:
            text = f.read()
        assert "reaches the allocated P&L" not in text, path
        assert "nothing is posted on them" in text, path


# -- Run: refused at submit when an account became intercompany -------------------

def _k8_world():
    from konsol.tests import test_cost_allocation_run as rt
    _install_document_stub()
    # the module-level @frappe.whitelist runs at import; give the stub one
    sys.modules["frappe"].whitelist = lambda *a, **k: (lambda fn: fn)
    w = rt._World()
    return rt, w, rt._k8(w)


def _run_with_accounts(rt, module, **over):
    accounts = [rt._Row(main_account="6000", declared_account="6000"),
                rt._Row(main_account="6010", declared_account="6000"),
                rt._Row(main_account="7000", declared_account="7000")]
    return rt._k8_run(module, accounts=accounts, allocation_account="6999",
                      receiver_account_mode="Declared Allocation Account", **over)


def test_run_submit_passes_and_locks_the_accounts_when_none_is_intercompany():
    rt, w, m = _k8_world()
    _run_with_accounts(rt, m).before_submit()
    reads = [(q, v) for q, v in w.sql if "`tabMain Account`" in q]
    assert len(reads) == 1
    q, v = reads[0]
    # konsol#757: one locked read serves this rule and the translation rules
    assert "FOR UPDATE" in q and "allow_ic" in q
    assert sorted(v["names"]) == ["6000", "6010", "6999", "7000"]


def test_run_submit_refuses_a_pool_account_that_became_intercompany_naming_run_and_rule_set():
    rt, w, m = _k8_world()
    w.ic_accounts.add("6010")
    msg = rt._refused(_run_with_accounts(rt, m).before_submit)
    assert msg.startswith("Cost Allocation Run: CAR-00001: rule set ZZ Rules names an account "
                          "that is now intercompany. ")
    assert "Cost pool account 6000 includes intercompany account 6010 (Allow Intercompany)." in msg
    assert msg.endswith("Change the rule set, then recompute the weights.")


def test_run_submit_refuses_an_allocation_account_that_became_intercompany():
    rt, w, m = _k8_world()
    w.ic_accounts.add("6999")
    msg = rt._refused(_run_with_accounts(rt, m).before_submit)
    assert "Allocation Account 6999 is an intercompany account (Allow Intercompany)." in msg


def test_run_submit_lists_every_intercompany_account_once():
    rt, w, m = _k8_world()
    w.ic_accounts.update({"7000", "6999"})
    msg = rt._refused(_run_with_accounts(rt, m).before_submit)
    assert "Cost pool account 7000 is an intercompany account" in msg
    assert "Allocation Account 6999 is an intercompany account" in msg
    assert msg.count("Allow Intercompany") == 2


def test_run_submit_without_snapshotted_accounts_reads_no_chart():
    """A run before Compute refuses earlier (no weights); a run with weights but
    no account rows has nothing to ask the chart about."""
    rt, w, m = _k8_world()
    w.ic_accounts.add("6000")
    rt._k8_run(m).before_submit()
    assert not [q for q, _v in w.sql if "`tabMain Account`" in q]


# -- patch: report, change nothing -------------------------------------------------

def test_patch_is_registered_in_patches_txt():
    lines = [l.strip() for l in open(os.path.join(APP_DIR, "patches.txt"))]
    assert PATCH_ID in lines
    assert os.path.exists(PATCH_PY)


def _run_patch(site, missing_tables=(), has_declared_account=True):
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
            assert (doctype, column) == ("Cost Allocation Run Account", "declared_account")
            return has_declared_account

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
        spec = importlib.util.spec_from_file_location("ic_alloc_patch_under_test", PATCH_PY)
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


_CHART = [{"name": "6000", "lft": 1, "rgt": 8, "allow_ic": 0},
          {"name": "6010", "lft": 2, "rgt": 3, "allow_ic": 1},
          {"name": "6020", "lft": 4, "rgt": 5, "allow_ic": 0},
          {"name": "7000", "lft": 9, "rgt": 10, "allow_ic": 1},
          {"name": "6999", "lft": 11, "rgt": 12, "allow_ic": 0},
          {"name": "8000", "lft": 13, "rgt": 14, "allow_ic": 0}]


def _site(**over):
    site = {
        "Main Account": _CHART,
        "Cost Allocation Rule Set": [
            {"name": "CARS-00001", "rule_set_name": "ZZ Shared", "status": "Active", "allocation_account": "6999"},
            {"name": "CARS-00002", "rule_set_name": "ZZ Clean", "status": "Active", "allocation_account": None},
            {"name": "CARS-00003", "rule_set_name": "ZZ Direct IC", "status": "Inactive", "allocation_account": "7000"},
        ],
        "Cost Allocation Rule Set Account": [
            {"parent": "CARS-00001", "main_account": "6000"},
            {"parent": "CARS-00002", "main_account": "8000"},
            {"parent": "CARS-00003", "main_account": "8000"},
        ],
        "Cost Allocation Run": [
            {"name": "CAR-00001", "rule_set": "CARS-00001", "docstatus": 1, "allocation_account": "6999"},
            {"name": "CAR-00002", "rule_set": "CARS-00002", "docstatus": 1, "allocation_account": None},
            {"name": "CAR-00003", "rule_set": "CARS-00003", "docstatus": 0, "allocation_account": "7000"},
        ],
        "Cost Allocation Run Account": [
            {"parent": "CAR-00001", "main_account": "6000", "declared_account": "6000"},
            {"parent": "CAR-00001", "main_account": "6010", "declared_account": "6000"},
            {"parent": "CAR-00002", "main_account": "8000", "declared_account": "8000"},
            {"parent": "CAR-00003", "main_account": "8000", "declared_account": "8000"},
        ],
    }
    site.update(over)
    return site


def test_patch_names_each_rule_set_and_approved_run_on_an_intercompany_account_and_changes_nothing():
    log = _run_patch(_site())
    assert log.writes == []
    assert len(log.logged) == 1
    title, message = log.logged[0]
    assert title == "report_intercompany_accounts_in_allocation_rules"
    assert "\n".join(log.printed) == message
    # rule sets: the group pool 6000 covers 6010; the Inactive set's allocation account 7000
    assert "CARS-00001 (ZZ Shared, Active): Cost pool account 6000 includes intercompany account 6010" in message
    assert "CARS-00003 (ZZ Direct IC, Inactive): Allocation Account 7000 is an intercompany account" in message
    assert "CARS-00002" not in message
    # approved runs only: the draft CAR-00003 is refused at its own submit
    assert "CAR-00001 (rule set CARS-00001): Cost pool account 6000 includes intercompany account 6010" in message
    assert "CAR-00002" not in message and "CAR-00003" not in message
    assert "Nothing was changed" in message
    assert "2 rule set(s)" in message and "1 approved run(s)" in message


def test_patch_returns_early_when_an_allocation_table_is_missing():
    """Review M1 (konsol#756): patches.txt has no post_model_sync section, so the
    patch runs before the schema sync. A site upgrading from before the allocation
    doctypes must not abort its migrate: one line says why, nothing is read."""
    for table in ("Cost Allocation Rule Set", "Cost Allocation Rule Set Account",
                  "Cost Allocation Run", "Cost Allocation Run Account"):
        log = _run_patch(_site(), missing_tables=(table,))
        assert log.reads == [] and log.logged == [] and log.writes == [], table
        assert log.printed == ["report_intercompany_accounts_in_allocation_rules: skipped, "
                               "table %s does not exist yet (it is created by the model sync "
                               "that follows the patches); run the report after migrate if needed."
                               % table], table


def test_patch_returns_early_before_the_run_account_snapshot_has_a_declared_account():
    """A site from before 2b-1 has Cost Allocation Run Account without declared_account."""
    log = _run_patch(_site(), has_declared_account=False)
    assert log.reads == [] and log.logged == [] and log.writes == []
    assert log.printed == ["report_intercompany_accounts_in_allocation_rules: skipped, column "
                           "declared_account of Cost Allocation Run Account does not exist yet "
                           "(it is added by the model sync that follows the patches); run the "
                           "report after migrate if needed."]


def test_patch_is_quiet_when_no_account_is_intercompany():
    chart = [dict(r, allow_ic=0) for r in _CHART]
    log = _run_patch(_site(**{"Main Account": chart}))
    assert log.logged == [] and log.writes == []
    assert log.printed == ["report_intercompany_accounts_in_allocation_rules: no cost allocation "
                           "rule set or approved run names an intercompany account."]


def test_patch_is_quiet_when_rules_name_no_intercompany_account():
    site = _site()
    site["Cost Allocation Rule Set"] = site["Cost Allocation Rule Set"][1:2]
    site["Cost Allocation Rule Set Account"] = site["Cost Allocation Rule Set Account"][1:2]
    site["Cost Allocation Run"] = site["Cost Allocation Run"][1:2]
    site["Cost Allocation Run Account"] = site["Cost Allocation Run Account"][2:3]
    log = _run_patch(site)
    assert log.logged == [] and log.writes == []
    assert log.printed[0].endswith("names an intercompany account.")


# -- handbook ----------------------------------------------------------------------

def test_handbook_has_an_intercompany_section_that_states_the_rule():
    with open(HANDBOOK) as f:
        text = f.read()
    assert "## Intercompany accounts" in text
    section = text.split("## Intercompany accounts", 1)[1].split("\n## ", 1)[0]
    assert "Allow Intercompany" in section
    assert "refuse" in section.lower()
    assert "approv" in section.lower()          # the run's approval re-checks
    assert "driver" in section.lower()          # the Account Set driver is not refused
    # review m2: an already-approved run is not re-checked; the migrate patch reports it
    assert "already approved" in section and "report" in section
    # review m3: a Declared Rate charge is rate x driver units, booked on the Allocation
    # Account (checked); the exemption is that nothing is posted on the driver's accounts
    assert "nothing is posted on them" in section
    assert "reaches the allocated P&L" not in section
