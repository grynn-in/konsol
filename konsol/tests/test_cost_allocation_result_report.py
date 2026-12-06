"""Cost Allocation Result: the Desk report that shows what a run allocated
(konsol#269 option E, stage A; Deepak Pai, 2 Dec 2026).

One approved Cost Allocation Run, four views, every amount in entity currency:

- By Department: member, Booked, Sent, Received, After (= Booked + Sent +
  Received), with a Total row whose After equals its Booked (conservation,
  shown, not assumed);
- By Account: the same per member x account, so a Declared Allocation Account
  run shows the pool account relieved and the allocation account charged;
- Lines: every warehouse line of the run (step, hop, basis, origin, sender,
  receiver, driver, account, coefficient, amount);
- Absorption: the rate senders' pool, received, charged and variance, or a
  message when the run has no Declared Rate step.

The report:
- opens with ``frappe.only_for`` on a literal role tuple and writes nothing
  (it runs on a GET);
- reads ClickHouse through ``ch_read.rows`` only, every value bound as a query
  parameter; the one interpolated identifier, the run's allocation dimension,
  goes through the Run controller's guard (``dimension_column``: a declared
  Dimension name that is a plain identifier), never a second guard;
- refuses a run of an entity outside the user's scope (``allowed_entity_codes``)
  without naming the entity;
- never shows a silent zero: a draft or cancelled run, an approved run the
  build has not reached, and an unbuilt model are each a message.

Host-run under a stub frappe, a fake ch_read and the real Run controller
(its own frappe reads stubbed), as test_forecast_accuracy_report.py does.
"""
import ast
import importlib
import importlib.util
import json
import os
import re
import sys
import types
from decimal import Decimal

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_DIR = os.path.join(APP_DIR, "epm", "report", "cost_allocation_result")
REPORT_PY = os.path.join(REPORT_DIR, "cost_allocation_result.py")
REPORT_JSON = os.path.join(REPORT_DIR, "cost_allocation_result.json")
REPORT_JS = os.path.join(REPORT_DIR, "cost_allocation_result.js")
RUN_DIR = os.path.join(APP_DIR, "epm", "doctype", "cost_allocation_run")
RUN_PY = os.path.join(RUN_DIR, "cost_allocation_run.py")
RUN_JS = os.path.join(RUN_DIR, "cost_allocation_run.js")
RUN_MODULE = "konsol.epm.doctype.cost_allocation_run.cost_allocation_run"
SIDEBAR = os.path.join(APP_DIR, "epm", "sidebar", "planning", "planning.json")
DESK_LABELS = os.path.join(APP_DIR, "desk_labels.py")
HANDBOOK = os.path.join(APP_DIR, "handbook_pages", "cost-allocation.md")

NAME = "Cost Allocation Result"
#: The three EPM roles, and Entity Accountant (konsol#269, Deepak Pai, 5 Dec
#: 2026): it reads and reports Cost Allocation Run, scoped to its own entities
#: (test_cost_allocation_run_entity_scope.py), so it can open the report on
#: their runs (test_report_roles_can_report.py).
ROLES = {"EPM Admin", "EPM Analyst", "EPM User", "Entity Accountant"}
VIEWS = ("By Department", "By Account", "Lines", "Absorption")

LINES = "epm_gold.gold_cost_allocation"
ABSORPTION = "epm_gold.gold_cost_allocation_absorption"
BOOKED = "epm_gold.gold_scenario_trial_balance"

DIM = "dim_zz"
DECLARED = [DIM, "dim_other"]

# ── the worked example of the handbook (Step-Down, Sender's Own Accounts) ────
# IT 1,000 and HR 400 on 6000. Step 1: IT -> HR .2, Sales .5, Ops .3.
# Step 2: HR passes its own 400 and the 200 from IT as Sales 5/8, Ops 3/8.
# Sales ends at 875, Ops at 525; IT and HR at 0; 1,400 is conserved.

RUN1 = "ZZ-CAR-1"
RUN2 = "ZZ-CAR-2"


def _hop(run, step, kind, basis, origin, sender, receiver, coefficient, amount,
         sent_account, received_account, pool_account="ZZ6000", frozen_at=None):
    """The two warehouse lines of one coefficient row: sent (-x at the
    sender) and received (+x at the receiver), as the macro writes them."""
    base = {"run": run, "rule_set": "ZZ Rules", "method": "Step-Down", "scenario_id": "ZZ Actual",
            "data_area_id": "ZZ01", "pool_account": pool_account, "allocation_dimension": DIM,
            "hop_kind": kind, "basis": basis, "origin_member": origin, "sender_member": sender,
            "receiver_member": receiver, "driver": "ZZ Headcount", "fiscal_year": 2026,
            "fiscal_period": 3, "step": step, "coefficient": str(coefficient),
            "origin_amount": "1000", "frozen_at": frozen_at}
    return [
        {**base, "main_account": sent_account, "member": sender, "line_type": "sent",
         "amount": str(-Decimal(amount))},
        {**base, "main_account": received_account, "member": receiver, "line_type": "received",
         "amount": str(Decimal(amount))},
    ]


SHARE, RATE = "Share of Pool", "Declared Rate"

#: Run 1 lines: 7 hops, 14 lines, all on 6000.
LINES1 = (
    _hop(RUN1, 1, "own", SHARE, "IT", "IT", "HR", "0.2", "200", "ZZ6000", "ZZ6000")
    + _hop(RUN1, 1, "own", SHARE, "IT", "IT", "Sales", "0.5", "500", "ZZ6000", "ZZ6000")
    + _hop(RUN1, 1, "own", SHARE, "IT", "IT", "Ops", "0.3", "300", "ZZ6000", "ZZ6000")
    + _hop(RUN1, 2, "own", SHARE, "HR", "HR", "Sales", "0.625", "250", "ZZ6000", "ZZ6000")
    + _hop(RUN1, 2, "own", SHARE, "HR", "HR", "Ops", "0.375", "150", "ZZ6000", "ZZ6000")
    + _hop(RUN1, 2, "pass", SHARE, "IT", "HR", "Sales", "0.125", "125", "ZZ6000", "ZZ6000")
    + _hop(RUN1, 2, "pass", SHARE, "IT", "HR", "Ops", "0.075", "75", "ZZ6000", "ZZ6000")
)

#: Run 2: IT charges 50 per ticket (HR 5, Sales 8, Ops 6) on allocation
#: account 6999, frozen at approval; HR (share, pool 400 on 6000) passes IT's
#: 250 on as Sales 5/8, Ops 3/8. IT's absorption variance: 1000 - 950 = 50.
FROZEN = "2026-11-27 10:00:00"
LINES2 = (
    _hop(RUN2, 1, "own", RATE, "IT", "IT", "HR", "5", "250", "ZZ6999", "ZZ6999", "ZZ6999", FROZEN)
    + _hop(RUN2, 1, "own", RATE, "IT", "IT", "Sales", "8", "400", "ZZ6999", "ZZ6999", "ZZ6999", FROZEN)
    + _hop(RUN2, 1, "own", RATE, "IT", "IT", "Ops", "6", "300", "ZZ6999", "ZZ6999", "ZZ6999", FROZEN)
    + _hop(RUN2, 2, "own", SHARE, "HR", "HR", "Sales", "0.625", "250", "ZZ6000", "ZZ6999", "ZZ6000", FROZEN)
    + _hop(RUN2, 2, "own", SHARE, "HR", "HR", "Ops", "0.375", "150", "ZZ6000", "ZZ6999", "ZZ6000", FROZEN)
    + _hop(RUN2, 2, "pass", RATE, "IT", "HR", "Sales", "3.125", "156.25", "ZZ6999", "ZZ6999", "ZZ6999", FROZEN)
    + _hop(RUN2, 2, "pass", RATE, "IT", "HR", "Ops", "1.875", "93.75", "ZZ6999", "ZZ6999", "ZZ6999", FROZEN)
)

ABSORPTION2 = [
    {"run": RUN2, "rule_set": "ZZ Rules", "method": "Step-Down", "scenario_id": "ZZ Actual",
     "data_area_id": "ZZ01", "fiscal_year": 2026, "fiscal_period": 3, "allocation_dimension": DIM,
     "allocation_account": "ZZ6999", "sender_member": "IT", "step": 1, "rate": "50", "units": "19",
     "pool": "1000", "received": "0", "charged": "950", "variance": "50", "frozen_at": FROZEN},
]

#: The scenario trial balance: the run's pools, plus rows the Booked read must
#: leave out (another period, another entity, an account off the run).
TB = [
    {"scenario_id": "ZZ Actual", "data_area_id": "ZZ01", "fiscal_year": 2026, "fiscal_period": 3,
     "main_account": "ZZ6000", DIM: "IT", "amount": "600"},
    {"scenario_id": "ZZ Actual", "data_area_id": "ZZ01", "fiscal_year": 2026, "fiscal_period": 3,
     "main_account": "ZZ6010", DIM: "IT", "amount": "400"},
    {"scenario_id": "ZZ Actual", "data_area_id": "ZZ01", "fiscal_year": 2026, "fiscal_period": 3,
     "main_account": "ZZ6000", DIM: "HR", "amount": "400"},
    # not the run's: period 4, entity ZZ02, account 7000, a member off the run
    {"scenario_id": "ZZ Actual", "data_area_id": "ZZ01", "fiscal_year": 2026, "fiscal_period": 4,
     "main_account": "ZZ6000", DIM: "IT", "amount": "9999"},
    {"scenario_id": "ZZ Actual", "data_area_id": "ZZ02", "fiscal_year": 2026, "fiscal_period": 3,
     "main_account": "ZZ6000", DIM: "IT", "amount": "9999"},
    {"scenario_id": "ZZ Actual", "data_area_id": "ZZ01", "fiscal_year": 2026, "fiscal_period": 3,
     "main_account": "ZZ7000", DIM: "IT", "amount": "9999"},
    {"scenario_id": "ZZ Actual", "data_area_id": "ZZ01", "fiscal_year": 2026, "fiscal_period": 3,
     "main_account": "ZZ6000", DIM: "Legal", "amount": "9999"},
]


class _Dict(dict):
    def __getattr__(self, k):
        return self.get(k)


def _run_doc(name, docstatus=1, status="Approved", entity="ZZ01", dimension=DIM,
             accounts=("ZZ6000", "ZZ6010"), bases=(SHARE,), amounts="Follow Latest Data",
             mode="Sender's Own Accounts", allocation_account=None):
    return _Dict(
        name=name, doctype="Cost Allocation Run", docstatus=docstatus, status=status,
        entity=entity, scenario="ZZ Actual", fiscal_year=2026, fiscal_period=3,
        rule_set="ZZ Rules", method="Step-Down", allocation_dimension=dimension,
        receiver_account_mode=mode, allocation_account=allocation_account,
        amounts_after_approval=amounts,
        accounts=[_Dict(main_account=a) for a in accounts],
        weights=[_Dict(step=i + 1, basis=b) for i, b in enumerate(bases)],
    )


RUNS = {
    RUN1: _run_doc(RUN1),
    RUN2: _run_doc(RUN2, bases=(RATE, SHARE), amounts="Freeze at Approval",
                   mode="Declared Allocation Account", allocation_account="ZZ6999"),
}


class _Denied(Exception):
    pass


def _quoted(literal):
    """The strings of an Array(String) literal ("['a','b']")."""
    return re.findall(r"'((?:[^'\\]|\\.)*)'", literal or "")


class _Site:
    def __init__(self, allowed=None, runs=None, lines=None, absorption=None, tb=None,
                 fail=None, declared=None, dimension_label="Cost Center"):
        self.allowed = allowed  # None = unrestricted
        self.runs = dict(RUNS if runs is None else runs)
        self.lines = list(LINES1 + LINES2 if lines is None else lines)
        self.absorption = list(ABSORPTION2 if absorption is None else absorption)
        self.tb = list(TB if tb is None else tb)
        self.fail = fail
        self.declared = list(DECLARED if declared is None else declared)
        self.dimension_label = dimension_label
        self.reads = []
        self.settings = []
        self.denied = set()
        self.perm_checks = []
        self.only_for = []
        self.writes = []

    # -- the fake warehouse: applies the SQL's own predicates, so a dropped
    #    predicate lets a foreign row through and a test fails ----------------

    def _lines(self, sql, params):
        rows = [r for r in self.lines if r["run"] == params["run"]]
        if "GROUP BY" not in sql:
            return [{**r, "frozen": r["frozen_at"]} for r in rows]   # frozen_at AS frozen
        by_account = "main_account" in sql.split("FROM")[0]
        groups = {}
        for r in rows:
            key = (r["member"], r["main_account"]) if by_account else (r["member"],)
            g = groups.setdefault(key, {"sent": Decimal(0), "received": Decimal(0), "frozen_at": None})
            g[r["line_type"]] += Decimal(r["amount"])
            g["frozen_at"] = max(filter(None, (g["frozen_at"], r["frozen_at"])), default=None)
        out = []
        for key in sorted(groups):
            g = groups[key]
            row = {"member": key[0], "sent": str(g["sent"]), "received": str(g["received"]),
                   "frozen": g["frozen_at"]}   # max(frozen_at) AS frozen
            if by_account:
                row["main_account"] = key[1]
            out.append(row)
        return out

    def _absorption(self, sql, params):
        return [{**r, "frozen": r["frozen_at"]} for r in self.absorption if r["run"] == params["run"]]

    def _booked(self, sql, params):
        col = re.search(r"SELECT `([^`]*)` AS member", sql)
        assert col, sql
        column = col.group(1)
        accounts, members = set(_quoted(params["accounts"])), set(_quoted(params["members"]))
        by_account = "main_account" in sql.split("FROM")[0]
        groups = {}
        for r in self.tb:
            if (r["scenario_id"], r["data_area_id"], str(r["fiscal_year"]), str(r["fiscal_period"])) != (
                    params["scenario"], params["entity"], str(params["fiscal_year"]),
                    str(params["fiscal_period"])):
                continue
            if r["main_account"] not in accounts or r.get(column) not in members:
                continue
            key = (r[column], r["main_account"]) if by_account else (r[column],)
            groups[key] = groups.get(key, Decimal(0)) + Decimal(r["amount"])
        out = []
        for key in sorted(groups):
            row = {"member": key[0], "booked": str(groups[key])}
            if by_account:
                row["main_account"] = key[1]
            out.append(row)
        return out

    def rows(self, sql, params=None, settings=None, timeout=None):
        params = dict(params or {})
        self.reads.append((sql, params))
        self.settings.append(dict(settings or {}))
        if self.fail:
            raise self.fail
        assert "FORMAT" not in sql, "ch_read.rows adds FORMAT JSON itself"
        # the absorption table's name starts with the lines table's: test it first
        if ABSORPTION in sql:
            return self._absorption(sql, params)
        if LINES in sql:
            return self._lines(sql, params)
        if BOOKED in sql:
            return self._booked(sql, params)
        raise AssertionError("unexpected read: " + sql)

    # -- the stub frappe -----------------------------------------------------

    def _frappe(self):
        site = self
        frappe = types.ModuleType("frappe")
        frappe._dict = lambda d=None: _Dict(d or {})
        frappe.PermissionError = _Denied

        def only_for(roles, message=False):
            site.only_for.append(roles)

        def throw(msg, exc=Exception, *a, **k):
            raise (exc if isinstance(exc, type) else Exception)(msg)

        def forbidden(*a, **k):
            site.writes.append(a)
            raise AssertionError("the report writes nothing")

        def get_all(doctype, *a, **k):
            if doctype == "Dimension":
                return list(site.declared)
            raise AssertionError("unexpected get_all: " + doctype)

        def get_doc(doctype, name):
            assert doctype == "Cost Allocation Run"
            run = site.runs[name]

            def check_permission(ptype="read"):
                site.perm_checks.append((name, ptype))
                if name in site.denied or (site.allowed is not None
                                           and site.runs[name].entity not in site.allowed):
                    # Frappe's own user-permission refusal names the linked entity
                    raise _Denied("You are not allowed to access this Cost Allocation Run record "
                                  "because it is linked to Entity '%s' in field Entity"
                                  % site.runs[name].entity)

            run["check_permission"] = check_permission
            return run

        def exists(doctype, name):
            return name in site.runs if doctype == "Cost Allocation Run" else False

        def get_value(doctype, name, field=None, *a, **k):
            if doctype == "Dimension" and field == "label":
                return site.dimension_label
            if doctype == "Cost Allocation Run" and field == "entity":
                run = site.runs.get(name)
                return run.entity if run else None
            raise AssertionError("unexpected get_value: %s %s" % (doctype, field))

        frappe.only_for = only_for
        frappe.throw = throw
        frappe.get_all = get_all
        frappe.get_doc = get_doc
        frappe.db = types.SimpleNamespace(set_value=forbidden, sql=forbidden, commit=forbidden,
                                          exists=exists, get_value=get_value)
        frappe.whitelist = lambda *a, **k: (lambda f: f)
        return frappe

    def run(self, filters=None):
        frappe = self._frappe()
        ch_read = types.ModuleType("konsol.close.ch_read")
        ch_read.rows = self.rows
        ch_read.not_built = lambda e: "UNKNOWN_TABLE" in str(e)
        perms = types.ModuleType("konsol.entity_permissions")
        perms.allowed_entity_codes = lambda user=None: (None if self.allowed is None else set(self.allowed))
        # The real Run controller, its bench-only imports stubbed, so the
        # report's dimension guard is the controller's own.
        stubs = {"frappe": frappe, "konsol.close.ch_read": ch_read, "konsol.entity_permissions": perms,
                 "konsol.clickhouse": types.ModuleType("konsol.clickhouse"),
                 "konsol.period_status": types.ModuleType("konsol.period_status"),
                 "konsol.workflows": types.ModuleType("konsol.workflows")}
        stubs["konsol.workflows"].set_cancelled_state = lambda doc: None
        if "frappe.model.document" not in sys.modules:
            model = types.ModuleType("frappe.model")
            document = types.ModuleType("frappe.model.document")
            document.Document = type("Document", (), {})
            stubs["frappe.model"], stubs["frappe.model.document"] = model, document

        import konsol
        import konsol.close
        run_pkg = importlib.import_module("konsol.epm.doctype.cost_allocation_run")
        saved = {k: sys.modules.get(k) for k in list(stubs) + [RUN_MODULE]}
        saved_attrs = (getattr(konsol.close, "ch_read", None), getattr(konsol, "entity_permissions", None),
                       getattr(run_pkg, "cost_allocation_run", None))
        sys.modules.update(stubs)
        konsol.close.ch_read = ch_read
        konsol.entity_permissions = perms
        try:
            spec = importlib.util.spec_from_file_location(RUN_MODULE, RUN_PY)
            controller = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(controller)
            sys.modules[RUN_MODULE] = controller
            run_pkg.cost_allocation_run = controller
            spec = importlib.util.spec_from_file_location("cost_allocation_result_t", REPORT_PY)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            out = m.execute(filters)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
            for mod, attr, v in ((konsol.close, "ch_read", saved_attrs[0]),
                                 (konsol, "entity_permissions", saved_attrs[1]),
                                 (run_pkg, "cost_allocation_run", saved_attrs[2])):
                if v is None:
                    if hasattr(mod, attr):
                        delattr(mod, attr)
                else:
                    setattr(mod, attr, v)
        columns, data = out[0], out[1]
        return columns, data, (out[2] if len(out) > 2 else None)


def _by(rows, *keys):
    return {tuple(r[k] for k in keys): r for r in rows}


# ── By Department ───────────────────────────────────────────────────────────

def test_by_department_shows_booked_sent_received_after_and_conserves_the_total():
    site = _Site()
    columns, data, message = site.run({"run": RUN1, "view": "By Department"})
    assert [c["fieldname"] for c in columns] == ["member", "booked", "sent", "received", "after"]
    assert columns[0]["label"] == "Cost Center"   # the run's dimension, by its label
    rows = [(r["member"], r["booked"], r["sent"], r["received"], r["after"]) for r in data]
    assert rows == [
        ("HR", 400.0, -600.0, 200.0, 0.0),
        ("IT", 1000.0, -1000.0, 0.0, 0.0),
        ("Ops", 0.0, 0.0, 525.0, 525.0),
        ("Sales", 0.0, 0.0, 875.0, 875.0),
        ("Total", 1400.0, -1600.0, 1600.0, 1400.0),
    ]
    assert data[-1].get("_total") == 1
    assert message and "1,400.00" in message and "conserved" in message.lower()
    assert site.writes == []


def test_by_department_is_the_default_view():
    _, data, _ = _Site().run({"run": RUN1})
    assert [r["member"] for r in data] == ["HR", "IT", "Ops", "Sales", "Total"]


def test_booked_reads_the_runs_accounts_period_entity_and_members_only():
    """IT's 400 on 6010 (a run account) counts; the 9,999s of another period,
    entity, account or member do not, and the read says so in its predicates."""
    site = _Site()
    site.run({"run": RUN1, "view": "By Department"})
    booked = [(sql, p) for sql, p in site.reads if BOOKED in sql]
    assert len(booked) == 1
    sql, params = booked[0]
    assert "SELECT `dim_zz` AS member" in sql and "GROUP BY `dim_zz`" in sql
    for holder in ("scenario_id = {scenario:String}", "data_area_id = {entity:String}",
                   "fiscal_year = {fiscal_year:UInt16}", "fiscal_period = {fiscal_period:UInt8}",
                   "main_account IN {accounts:Array(String)}", "`dim_zz` IN {members:Array(String)}"):
        assert holder in sql, holder
    assert params["scenario"] == "ZZ Actual" and params["entity"] == "ZZ01"
    assert (params["fiscal_year"], params["fiscal_period"]) == (2026, 3)
    assert sorted(_quoted(params["accounts"])) == ["ZZ6000", "ZZ6010"]
    assert sorted(_quoted(params["members"])) == ["HR", "IT", "Ops", "Sales"]
    for value in ("ZZ Actual", "ZZ01", "ZZ6000", "ZZ-CAR", "2026"):
        assert value not in sql, value


def test_the_lines_read_binds_the_run():
    site = _Site()
    site.run({"run": RUN1, "view": "By Department"})
    sql, params = site.reads[0]
    assert LINES in sql and "run = {run:String}" in sql and params["run"] == RUN1
    assert RUN1 not in sql
    assert "sumIf(amount, line_type = 'sent')" in sql
    assert "sumIf(amount, line_type = 'received')" in sql


# ── By Account ──────────────────────────────────────────────────────────────

def test_by_account_shows_the_pool_account_relieved_and_the_allocation_account_charged():
    site = _Site()
    columns, data, message = site.run({"run": RUN2, "view": "By Account"})
    assert [c["fieldname"] for c in columns] == ["member", "main_account", "booked", "sent",
                                                 "received", "after"]
    rows = _by(data, "member", "main_account")
    assert rows[("HR", "ZZ6000")]["sent"] == -400.0 and rows[("HR", "ZZ6000")]["after"] == 0.0
    assert rows[("HR", "ZZ6999")]["received"] == 250.0 and rows[("HR", "ZZ6999")]["sent"] == -250.0
    # the rate sender keeps its pool on its own accounts, its charge relieves 6999
    assert rows[("IT", "ZZ6000")] == {"member": "IT", "main_account": "ZZ6000", "booked": 600.0,
                                      "sent": 0.0, "received": 0.0, "after": 600.0}
    assert rows[("IT", "ZZ6010")]["booked"] == 400.0
    assert rows[("IT", "ZZ6999")]["sent"] == -950.0 and rows[("IT", "ZZ6999")]["booked"] == 0.0
    assert rows[("Sales", "ZZ6999")]["after"] == 806.25
    assert rows[("Ops", "ZZ6999")]["after"] == 543.75
    total = data[-1]
    assert total["member"] == "Total" and total["booked"] == 1400.0 and total["after"] == 1400.0
    booked_sql = next(sql for sql, _ in site.reads if BOOKED in sql)
    assert "GROUP BY `dim_zz`, main_account" in booked_sql


def test_by_account_rows_are_ordered_by_member_then_account():
    _, data, _ = _Site().run({"run": RUN2, "view": "By Account"})
    keys = [(r["member"], r["main_account"]) for r in data[:-1]]
    assert keys == sorted(keys)


# ── Lines ───────────────────────────────────────────────────────────────────

def test_lines_lists_every_line_of_the_run_in_step_order():
    site = _Site()
    columns, data, _ = site.run({"run": RUN1, "view": "Lines"})
    fields = [c["fieldname"] for c in columns]
    for f in ("step", "hop_kind", "basis", "origin_member", "sender_member", "receiver_member",
              "driver", "main_account", "coefficient", "amount", "line_type", "member"):
        assert f in fields, f
    assert len(data) == 14
    assert data[0]["step"] == 1 and data[-1]["step"] == 2
    first = next(r for r in data if r["sender_member"] == "IT" and r["receiver_member"] == "HR"
                 and r["line_type"] == "sent")
    assert (first["amount"], first["coefficient"], first["hop_kind"], first["basis"]) == (
        -200.0, 0.2, "own", SHARE)
    (sql, params) = site.reads[0]
    assert len(site.reads) == 1
    assert "run = {run:String}" in sql and params == {"run": RUN1}
    assert "ORDER BY step" in sql


# ── Absorption ──────────────────────────────────────────────────────────────

def test_absorption_shows_each_rate_sender():
    site = _Site()
    columns, data, message = site.run({"run": RUN2, "view": "Absorption"})
    assert [c["fieldname"] for c in columns] == ["sender_member", "step", "rate", "units", "pool",
                                                 "received", "charged", "variance"]
    assert data == [{"sender_member": "IT", "step": 1, "rate": 50.0, "units": 19.0, "pool": 1000.0,
                     "received": 0.0, "charged": 950.0, "variance": 50.0}]
    assert message and "under-absorbed" in message
    (sql, params) = site.reads[0]
    assert len(site.reads) == 1 and ABSORPTION in sql and params == {"run": RUN2}


def test_absorption_of_a_run_without_a_rate_step_is_a_message_and_no_read():
    site = _Site()
    _, data, message = site.run({"run": RUN1, "view": "Absorption"})
    assert data == [] and site.reads == []
    assert message and "Declared Rate" in message


def test_absorption_of_a_rate_run_the_build_has_not_reached_says_so():
    site = _Site(absorption=[])
    _, data, message = site.run({"run": RUN2, "view": "Absorption"})
    assert data == []
    assert message and "has not run for this run yet" in message


# ── states: never a silent zero ─────────────────────────────────────────────

def test_no_run_chosen_is_a_message_and_no_read():
    site = _Site()
    _, data, message = site.run({"view": "By Department"})
    assert data == [] and site.reads == []
    assert message and "Cost Allocation Run" in message


def test_a_draft_run_is_a_message_and_no_read():
    site = _Site(runs={"ZZ-CAR-D": _run_doc("ZZ-CAR-D", docstatus=0, status="Pending Approval")})
    _, data, message = site.run({"run": "ZZ-CAR-D"})
    assert data == [] and site.reads == []
    assert message and "Pending Approval" in message and "approv" in message.lower()


def test_a_cancelled_run_is_a_message_and_no_read():
    site = _Site(runs={"ZZ-CAR-X": _run_doc("ZZ-CAR-X", docstatus=2, status="Cancelled")})
    _, data, message = site.run({"run": "ZZ-CAR-X"})
    assert data == [] and site.reads == []
    assert message and "cancelled" in message.lower()


def test_an_approved_run_the_build_has_not_reached_says_so_for_every_amount_view():
    for view in ("By Department", "By Account", "Lines"):
        site = _Site(lines=[])
        _, data, message = site.run({"run": RUN1, "view": view})
        assert data == [], view
        assert message and "has not run for this run yet" in message, view
        assert not any(BOOKED in sql for sql, _ in site.reads), "no Booked read without lines"


def test_a_missing_run_is_refused():
    site = _Site()
    try:
        site.run({"run": "ZZ-NOPE"})
    except Exception as e:  # noqa: BLE001
        assert "does not exist" in str(e)
    else:
        raise AssertionError("refused")
    assert site.reads == []


def test_an_unknown_view_is_refused():
    try:
        _Site().run({"run": RUN1, "view": "Everything"})
    except Exception as e:  # noqa: BLE001
        assert "view" in str(e).lower()
    else:
        raise AssertionError("refused")


def test_not_built_is_a_message_not_an_empty_table():
    site = _Site(fail=Exception("Code: 60. DB::Exception: (UNKNOWN_TABLE)"))
    _, data, message = site.run({"run": RUN1})
    assert data == []
    assert message and "not been built" in message


def test_any_other_failure_is_raised_not_read_as_no_rows():
    site = _Site(fail=Exception("Code: 241. (MEMORY_LIMIT_EXCEEDED)"))
    try:
        site.run({"run": RUN1})
    except Exception as e:  # noqa: BLE001
        assert "could not be read" in str(e)
    else:
        raise AssertionError("raised")


# ── freeze at approval ──────────────────────────────────────────────────────

def test_a_frozen_run_names_its_freeze_and_that_booked_is_today():
    _, data, message = _Site().run({"run": RUN2, "view": "By Department"})
    assert FROZEN in message and "frozen" in message.lower()
    assert "today" in message.lower()


def test_a_follow_latest_data_run_says_so():
    _, _, message = _Site().run({"run": RUN1, "view": "By Department"})
    assert "latest data" in message.lower() and FROZEN not in message


# ── the dimension guard is the Run controller's ─────────────────────────────

def test_an_undeclared_dimension_is_refused_before_any_booked_read():
    site = _Site(runs={RUN1: _run_doc(RUN1, dimension="dim_missing")})
    try:
        site.run({"run": RUN1, "view": "By Department"})
    except Exception as e:  # noqa: BLE001
        assert "not a declared dimension" in str(e)
    else:
        raise AssertionError("refused")
    assert not any(BOOKED in sql for sql, _ in site.reads)


def test_a_declared_dimension_that_is_not_an_identifier_is_refused():
    bad = "dim_zz`; DROP TABLE x; --"
    site = _Site(runs={RUN1: _run_doc(RUN1, dimension=bad)}, declared=[bad])
    try:
        site.run({"run": RUN1, "view": "By Department"})
    except Exception as e:  # noqa: BLE001
        assert "not a declared dimension" in str(e)
    else:
        raise AssertionError("refused")
    assert "DROP" not in json.dumps([s for s, _ in site.reads])


def test_the_report_has_no_dimension_guard_of_its_own():
    """One guard: the controller's dimension_column. The report interpolates no
    identifier it did not get from there."""
    with open(REPORT_PY, encoding="utf-8") as fh:
        source = fh.read()
    assert "dimension_column" in source and "_declared_dimensions" in source
    assert "re.compile" not in source and "_IDENTIFIER" not in source
    with open(RUN_PY, encoding="utf-8") as fh:
        run_source = fh.read()
    assert "def dimension_column(" in run_source
    # build_sender_pool_query goes through the same function
    tree = ast.parse(run_source)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build_sender_pool_query")
    assert "dimension_column(" in ast.unparse(fn)


# ── an Entity Accountant's scope ────────────────────────────────────────────

def test_a_scoped_user_sees_a_run_of_their_entity():
    site = _Site(allowed={"ZZ01"})
    _, data, _ = site.run({"run": RUN1})
    assert [r["member"] for r in data] == ["HR", "IT", "Ops", "Sales", "Total"]


def test_a_scoped_user_naming_a_run_of_another_entity_is_refused_without_naming_it():
    site = _Site(allowed={"ZZ02"})
    try:
        site.run({"run": RUN1})
    except _Denied as e:
        assert "ZZ01" not in str(e), str(e)
    else:
        raise AssertionError("refused")
    assert site.reads == []


def test_a_user_with_no_entity_reads_nothing():
    site = _Site(allowed=set())
    _, data, message = site.run({"run": RUN1})
    assert data == [] and site.reads == []
    assert message and "no entity" in message.lower()


# ── read-only ───────────────────────────────────────────────────────────────

def test_opens_with_a_literal_only_for_and_writes_nothing():
    with open(REPORT_PY, encoding="utf-8") as fh:
        source = fh.read()
    tree = ast.parse(source)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "execute")
    body = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    first = body[0]
    assert isinstance(first, ast.Expr) and isinstance(first.value, ast.Call)
    assert ast.unparse(first.value.func) == "frappe.only_for"
    roles = ast.literal_eval(first.value.args[0])
    # konsol#757 review m6: only_for admits exactly the JSON's roles (System Manager cannot
    # report on Cost Allocation Run, so Frappe refused it before only_for ran)
    assert set(roles) == ROLES
    for write in (".insert(", ".save(", ".submit(", ".cancel(", "db.set_value", "db.commit",
                  "frappe.enqueue", "delete_doc", "db.sql", "clickhouse.execute"):
        assert write not in source, write
    site = _Site()
    site.run({"run": RUN1})
    assert site.only_for and set(site.only_for[0]) == ROLES
    assert site.writes == []


# ── the Desk wiring ─────────────────────────────────────────────────────────

def test_report_json():
    with open(REPORT_JSON, encoding="utf-8") as fh:
        r = json.load(fh)
    assert r["doctype"] == "Report" and r["name"] == r["report_name"] == NAME
    assert r["report_type"] == "Script Report" and r["is_standard"] == "Yes"
    assert r["module"] == "EPM"
    assert r["ref_doctype"] == "Cost Allocation Run"
    # konsol#757 review m6: the JSON grants the same roles frappe.only_for admits
    assert {x["role"] for x in r["roles"]} == ROLES
    assert r.get("add_total_row", 0) == 0   # the Total row is the report's own, per view
    assert os.path.exists(os.path.join(REPORT_DIR, "__init__.py"))


def test_report_js_registers_the_filters():
    with open(REPORT_JS, encoding="utf-8") as fh:
        js = fh.read()
    assert f'frappe.query_reports["{NAME}"]' in js
    assert '"run"' in js and '"Cost Allocation Run"' in js and "reqd: 1" in js
    assert "docstatus: 1" in js   # the Link offers approved runs only
    assert '"view"' in js and '"Select"' in js
    for view in VIEWS:
        assert view in js, view
    assert 'default: "By Department"' in js
    assert "frappe.call" not in js and "frappe.xcall" not in js


def test_the_approved_run_form_opens_the_report():
    with open(RUN_JS, encoding="utf-8") as fh:
        js = fh.read()
    assert "View Result" in js
    assert "docstatus === 1" in js
    assert f'frappe.set_route("query-report", "{NAME}"' in js
    assert "run: frm.doc.name" in js


def test_linked_from_the_allocation_section_of_the_planning_sidebar():
    with open(SIDEBAR, encoding="utf-8") as fh:
        sidebar = json.load(fh)
    links = [(i.get("link_type"), i.get("link_to")) for i in sidebar["items"]]
    assert ("Report", NAME) in links
    assert links.index(("Report", NAME)) == links.index(("DocType", "Cost Allocation Run")) + 1
    item = next(i for i in sidebar["items"] if i.get("link_to") == NAME)
    assert item["label"] == NAME and item["type"] == "Link"
    assert sidebar["modified"] >= "2026-12-02 00:00:00.000000"
    with open(DESK_LABELS, encoding="utf-8") as fh:
        assert f'"{NAME}": "{NAME}"' in fh.read()


def test_the_handbook_names_the_report_and_reads_the_result():
    with open(HANDBOOK, encoding="utf-8") as fh:
        page = fh.read()
    assert page.count("Cost Allocation Result") >= 2
    assert "## Reading the result" in page
    section = page.split("## Reading the result", 1)[1].split("\n## ", 1)[0]
    for word in ("By Department", "By Account", "Lines", "Absorption", "View Result"):
        assert word in section, word
    for number in ("875", "525", "1,400", "50"):
        assert number in section, number
    # line 51's "on the run" now names where
    assert "reported per rate sender, on the run" not in page


# ── review round 1 (PR #630) ────────────────────────────────────────────────

def test_every_read_asks_clickhouse_for_quoted_decimals():
    """amount is Decimal(38,16). FORMAT JSON writes a Decimal as a bare number
    unless output_format_json_quote_decimals is on, and json.loads turns it
    into a float: a 1/3 split then sums to a few 1e-13 off and the
    conservation line reports a difference that is not there."""
    for view, run in (("By Department", RUN1), ("By Account", RUN2), ("Lines", RUN1),
                      ("Absorption", RUN2)):
        site = _Site()
        site.run({"run": run, "view": view})
        assert site.settings, view
        for s in site.settings:
            assert str(s.get("output_format_json_quote_decimals")) == "1", (view, s)


def test_a_run_the_user_may_not_read_is_refused():
    site = _Site()
    site.denied.add(RUN1)
    try:
        site.run({"run": RUN1})
    except _Denied:
        pass
    else:
        raise AssertionError("a run without read permission was shown")
    assert site.reads == []


def test_the_run_is_read_with_the_users_read_permission():
    site = _Site()
    site.run({"run": RUN1})
    assert (RUN1, "read") in site.perm_checks


# ── live test CA-RPT-A (PR #630) ────────────────────────────────────────────

def test_the_scope_refusal_comes_before_frappes_own_permission_message():
    """5c: with a User Permission on Entity that applies to all doctypes,
    Frappe's check_permission refuses first and names the run's entity. The
    report's own scope check must run before the run is loaded."""
    site = _Site(allowed={"ZZ02"})
    try:
        site.run({"run": RUN1})
    except _Denied as e:
        assert "ZZ01" not in str(e), str(e)
    else:
        raise AssertionError("refused")
    assert site.perm_checks == []
    assert site.reads == []


def test_a_cancelled_run_says_its_lines_leave_at_the_next_build():
    site = _Site(runs={RUN1: _run_doc(RUN1, docstatus=2, status="Cancelled")})
    _, _, message = site.run({"run": RUN1})
    assert "leave the warehouse at the next build" in message, message


def test_the_freeze_time_is_labelled_utc():
    site = _Site()
    _, _, message = site.run({"run": RUN2, "view": "Absorption"})
    assert "UTC" in message, message
