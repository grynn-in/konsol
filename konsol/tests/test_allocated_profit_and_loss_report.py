"""Allocated Profit and Loss: each department's profit and loss after allocation
(konsol#269 option E, stage B; Deepak Pai, 2 Dec 2026).

The numbers are the warehouse's: konsolidat's ``gold_cost_allocation_pnl``
holds one row per (scenario, entity, year, period, allocation dimension,
member, account) with Booked (the scenario trial balance projected onto the
dimension), Allocated (the sum of every approved run's lines, live and
frozen) and After = Booked + Allocated, plus the runs that touched the row.
The report lays one slice out as a tree: member (indent 0), its accounts
(indent 1), and a "Profit after allocation" line per member that is -(sum of
After) over its profit-and-loss accounts, so profit reads positive
(konsol#562, Deepak Pai, 18 Nov 2026). A blank member shows as "Unassigned"
(konsol#111). Year to Date sums periods 1..P.

The report:
- opens with ``frappe.only_for`` on a literal role tuple and writes nothing
  (it runs on a GET);
- reads ClickHouse through ``ch_read.rows`` only, every value bound as a query
  parameter and every read asking for quoted decimals; it interpolates no
  identifier at all (the dimension is a column value in this model);
- refuses an entity outside the user's scope (``allowed_entity_codes``)
  without naming it;
- never shows a silent zero: no built model, no approved run in the slice,
  more than one dimension and none chosen, a dimension or member with no rows,
  are each a message.

Host-run under a stub frappe and a fake ch_read that applies the SQL's own
predicates, as test_cost_allocation_result_report.py (PR #630) does.
"""
import ast
import importlib.util
import json
import os
import re
import sys
import types
from decimal import Decimal

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORT_DIR = os.path.join(APP_DIR, "epm", "report", "allocated_profit_and_loss")
REPORT_PY = os.path.join(REPORT_DIR, "allocated_profit_and_loss.py")
REPORT_JSON = os.path.join(REPORT_DIR, "allocated_profit_and_loss.json")
REPORT_JS = os.path.join(REPORT_DIR, "allocated_profit_and_loss.js")
SIDEBAR = os.path.join(APP_DIR, "epm", "sidebar", "planning", "planning.json")
DESK_LABELS = os.path.join(APP_DIR, "desk_labels.py")
HANDBOOK = os.path.join(APP_DIR, "handbook_pages", "cost-allocation.md")
BUILD_MODEL_FIXTURE = os.path.join(APP_DIR, "fixtures", "build_model.json")

NAME = "Allocated Profit and Loss"
#: The report's ref_doctype is Scenario, which grants ``report`` to these
#: four (test_report_roles_can_report.py); an Entity Accountant reads their
#: own entities (the scope test below).
ROLES = {"EPM Admin", "EPM Analyst", "EPM User", "Entity Accountant"}

TABLE = "epm_gold.gold_cost_allocation_pnl"
DIM, OTHER = "dim_zz", "dim_other"
SLICE = {"entity": "ZZ01", "scenario": "ZZ Actual", "fiscal_year": 2026, "fiscal_period": 3}


def _row(member, account, booked, allocated, runs, period=3, entity="ZZ01", dimension=DIM,
         currency="EUR", year=2026):
    booked, allocated = Decimal(booked), Decimal(allocated)
    return {"scenario_id": "ZZ Actual", "data_area_id": entity, "fiscal_year": year,
            "fiscal_period": period, "allocation_dimension": dimension, "member": member,
            "main_account": account, "currency": currency, "booked": str(booked),
            "allocated": str(allocated), "after": str(booked + allocated), "runs": list(runs)}


# ── the worked example of the handbook (Step-Down, Sender's Own Accounts) ────
# IT 1,000 and HR 400 on 6000 -> Sales 875, Ops 525; IT and HR 0. Revenue 4000
# (Sales -5,000, a credit) is touched by no run and passes through; 50 on 6100
# sits on a blank member (Unassigned).
RUN1 = "ZZ-CAR-1"
PNL = [
    _row("IT", "ZZ6000", "1000", "-1000", [RUN1]),
    _row("HR", "ZZ6000", "400", "-400", [RUN1]),
    _row("Sales", "ZZ6000", "0", "875", [RUN1]),
    _row("Ops", "ZZ6000", "0", "525", [RUN1]),
    _row("Sales", "ZZ4000", "-5000", "0", []),
    _row("", "ZZ6100", "50", "0", []),
    # period 2 of the same slice, for Year to Date (a second run)
    _row("IT", "ZZ6000", "900", "-900", ["ZZ-CAR-0"], period=2),
    _row("Sales", "ZZ6000", "0", "600", ["ZZ-CAR-0"], period=2),
    _row("Ops", "ZZ6000", "0", "300", ["ZZ-CAR-0"], period=2),
    _row("Sales", "ZZ4000", "-4000", "0", [], period=2),
    # period 4 allocates on two dimensions
    _row("IT", "ZZ6000", "100", "-100", ["ZZ-CAR-4A"], period=4),
    _row("Sales", "ZZ6000", "0", "100", ["ZZ-CAR-4A"], period=4),
    _row("North", "ZZ6000", "100", "-100", ["ZZ-CAR-4B"], period=4, dimension=OTHER),
    _row("South", "ZZ6000", "0", "100", ["ZZ-CAR-4B"], period=4, dimension=OTHER),
    # period 5: a run that touched a balance sheet account (1500)
    _row("IT", "ZZ6000", "100", "-90", ["ZZ-CAR-5"], period=5),
    _row("IT", "ZZ1500", "0", "-10", ["ZZ-CAR-5"], period=5),
    _row("Ops", "ZZ6000", "0", "90", ["ZZ-CAR-5"], period=5),
    _row("Ops", "ZZ1500", "0", "10", ["ZZ-CAR-5"], period=5),
    # another entity, same period: never in ZZ01's slice
    _row("IT", "ZZ6000", "9999", "-9999", ["ZZ-CAR-X"], entity="ZZ02"),
    _row("Ops", "ZZ6000", "0", "9999", ["ZZ-CAR-X"], entity="ZZ02"),
]

#: Scope amended 5 Dec 2026 (review of #410/#653): once a run exists in any
#: period of the year, the model covers every TB period of that (scenario,
#: entity, year, dimension); a period with no run has allocated 0, runs [],
#: after = booked. FY2025: P1 and P3 allocate, P2 does not.
Y = 2025
YEAR = [
    _row("IT", "ZZ6000", "1000", "-1000", ["ZZ-CAR-Y1"], period=1, year=Y),
    _row("Sales", "ZZ6000", "0", "1000", ["ZZ-CAR-Y1"], period=1, year=Y),
    _row("Sales", "ZZ4000", "-3000", "0", [], period=1, year=Y),
    _row("IT", "ZZ6000", "800", "0", [], period=2, year=Y),
    _row("Sales", "ZZ4000", "-2500", "0", [], period=2, year=Y),
    _row("IT", "ZZ6000", "1200", "-1200", ["ZZ-CAR-Y3"], period=3, year=Y),
    _row("Sales", "ZZ6000", "0", "1200", ["ZZ-CAR-Y3"], period=3, year=Y),
    _row("Sales", "ZZ4000", "-3500", "0", [], period=3, year=Y),
]
PNL = PNL + YEAR

ACCOUNTS = {"ZZ6000": "Profit and Loss", "ZZ6100": "Profit and Loss", "ZZ4000": "Profit and Loss",
            "ZZ1500": "Balance Sheet"}


class _Dict(dict):
    def __getattr__(self, k):
        return self.get(k)


class _Denied(Exception):
    pass


class _Site:
    def __init__(self, allowed=None, rows=None, fail=None, labels=None, accounts=None):
        self.allowed = allowed  # None = unrestricted
        self.table = list(PNL if rows is None else rows)
        self.fail = fail
        self.labels = {DIM: "Cost Center", OTHER: "Region"} if labels is None else labels
        self.accounts = dict(ACCOUNTS if accounts is None else accounts)
        self.reads = []
        self.settings = []
        self.only_for = []
        self.writes = []
        self.get_alls = []

    # -- the fake warehouse: applies the SQL's own predicates, so a dropped
    #    predicate lets a foreign row through and a test fails ----------------

    def _slice(self, sql, params):
        period = re.search(r"fiscal_period (<=|=) \{fiscal_period:UInt8\}", sql)
        assert period, sql
        op = period.group(1)
        for holder in ("scenario_id = {scenario:String}", "data_area_id = {entity:String}",
                       "fiscal_year = {fiscal_year:UInt16}"):
            assert holder in sql, holder
        out = []
        for r in self.table:
            if (r["scenario_id"], r["data_area_id"], r["fiscal_year"]) != (
                    params["scenario"], params["entity"], int(params["fiscal_year"])):
                continue
            if op == "=" and r["fiscal_period"] != int(params["fiscal_period"]):
                continue
            if op == "<=" and r["fiscal_period"] > int(params["fiscal_period"]):
                continue
            if "allocation_dimension = {dimension:String}" in sql and \
                    r["allocation_dimension"] != params["dimension"]:
                continue
            if "member = {member:String}" in sql and r["member"] != params["member"]:
                continue
            out.append(r)
        return out

    def _dimensions(self, rows):
        """One row per dimension and period of the slice: its rows, and how
        many of them a run touched (0 = no approved run allocates that period)."""
        found = sorted({(r["allocation_dimension"], r["fiscal_period"]) for r in rows})
        return [{"allocation_dimension": d, "fiscal_period": p,
                 "n": sum(1 for r in rows if (r["allocation_dimension"], r["fiscal_period"]) == (d, p)),
                 "allocated_rows": sum(1 for r in rows
                                       if (r["allocation_dimension"], r["fiscal_period"]) == (d, p)
                                       and r["runs"])}
                for d, p in found]

    def _grouped(self, rows):
        groups = {}
        for r in rows:
            g = groups.setdefault((r["member"], r["main_account"]), {
                "booked": Decimal(0), "allocated": Decimal(0), "after": Decimal(0), "runs": set(),
                "currencies": set()})
            for f in ("booked", "allocated", "after"):
                g[f] += Decimal(r[f])
            g["runs"].update(r["runs"])
            g["currencies"].add(r["currency"])
        out = []
        for key in sorted(groups):
            g = groups[key]
            out.append({"member": key[0], "main_account": key[1], "booked_sum": str(g["booked"]),
                        "allocated_sum": str(g["allocated"]), "after_sum": str(g["after"]),
                        "run_list": sorted(g["runs"]), "currencies": sorted(g["currencies"])})
        return out

    def rows(self, sql, params=None, settings=None, timeout=None):
        params = dict(params or {})
        self.reads.append((sql, params))
        self.settings.append(dict(settings or {}))
        if self.fail:
            raise self.fail
        assert "FORMAT" not in sql, "ch_read.rows adds FORMAT JSON itself"
        assert TABLE in sql, sql
        rows = self._slice(sql, params)
        if "GROUP BY allocation_dimension" in sql:
            return self._dimensions(rows)
        if "GROUP BY member, main_account" in sql:
            return self._grouped(rows)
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

        def get_all(doctype, filters=None, fields=None, *a, **k):
            site.get_alls.append((doctype, filters, fields))
            if doctype == "Main Account":
                wanted = set(filters["name"][1])
                return [_Dict(name=n, statement_section=s) for n, s in site.accounts.items()
                        if n in wanted]
            raise AssertionError("unexpected get_all: " + doctype)

        def get_value(doctype, name, field=None, *a, **k):
            if doctype == "Dimension" and field == "label":
                return site.labels.get(name)
            raise AssertionError("unexpected get_value: %s %s" % (doctype, field))

        frappe.only_for = only_for
        frappe.throw = throw
        frappe.get_all = get_all
        frappe.get_doc = forbidden
        frappe.db = types.SimpleNamespace(set_value=forbidden, sql=forbidden, commit=forbidden,
                                          get_value=get_value)
        frappe.whitelist = lambda *a, **k: (lambda f: f)
        return frappe

    def run(self, filters=None):
        frappe = self._frappe()
        ch_read = types.ModuleType("konsol.close.ch_read")
        ch_read.rows = self.rows
        ch_read.not_built = lambda e: "UNKNOWN_TABLE" in str(e)
        perms = types.ModuleType("konsol.entity_permissions")
        perms.allowed_entity_codes = lambda user=None: (None if self.allowed is None else set(self.allowed))
        stubs = {"frappe": frappe, "konsol.close.ch_read": ch_read, "konsol.entity_permissions": perms}
        import konsol
        import konsol.close
        saved = {k: sys.modules.get(k) for k in stubs}
        saved_attrs = (getattr(konsol.close, "ch_read", None), getattr(konsol, "entity_permissions", None))
        sys.modules.update(stubs)
        konsol.close.ch_read = ch_read
        konsol.entity_permissions = perms
        try:
            spec = importlib.util.spec_from_file_location("allocated_profit_and_loss_t", REPORT_PY)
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
                                 (konsol, "entity_permissions", saved_attrs[1])):
                if v is None:
                    if hasattr(mod, attr):
                        delattr(mod, attr)
                else:
                    setattr(mod, attr, v)
        columns, data = out[0], out[1]
        return columns, data, (out[2] if len(out) > 2 else None)


def _lines(data):
    return [(r["indent"], r["line"]) for r in data]


def _at(data, line, indent=None, under=None):
    """The row labelled ``line`` (at ``indent``, under the member ``under``)."""
    for r in data:
        if r["line"] != line or (indent is not None and r["indent"] != indent):
            continue
        if under is not None and r.get("parent_key") != "m:" + under:
            continue
        return r
    raise AssertionError("no row %r" % line)


# ── the tree ────────────────────────────────────────────────────────────────

def test_the_tree_is_member_then_accounts_then_profit_with_a_total():
    site = _Site()
    columns, data, message = site.run(SLICE)
    assert [c["fieldname"] for c in columns] == ["line", "main_account", "booked", "allocated",
                                                 "after", "runs"]
    assert columns[0]["label"] == "Cost Center / Account"   # the dimension by its label
    assert _lines(data) == [
        (0, "HR"), (1, "ZZ6000"), (1, "Profit after allocation"),
        (0, "IT"), (1, "ZZ6000"), (1, "Profit after allocation"),
        (0, "Ops"), (1, "ZZ6000"), (1, "Profit after allocation"),
        (0, "Sales"), (1, "ZZ4000"), (1, "ZZ6000"), (1, "Profit after allocation"),
        (0, "Unassigned"), (1, "ZZ6100"), (1, "Profit after allocation"),
        (0, "Total"), (1, "Profit after allocation"),
    ]
    assert site.writes == []


def test_members_carry_their_sums_and_accounts_their_rows():
    _, data, _ = _Site().run(SLICE)
    it = _at(data, "IT", 0)
    assert (it["booked"], it["allocated"], it["after"]) == (1000.0, -1000.0, 0.0)
    sales = _at(data, "Sales", 0)
    assert (sales["booked"], sales["allocated"], sales["after"]) == (-5000.0, 875.0, -4125.0)
    acc = _at(data, "ZZ6000", 1, under="Sales")
    assert (acc["booked"], acc["allocated"], acc["after"]) == (0.0, 875.0, 875.0)
    assert acc["main_account"] == "ZZ6000" and acc["parent_key"] == "m:Sales"
    assert it["main_account"] is None and it["parent_key"] is None
    assert it["key"] == "m:IT" and acc["key"] == "a:Sales/ZZ6000"


def test_profit_after_allocation_reads_positive():
    """konsol#562: profit positive. Sales booked a 5,000 credit (revenue) and
    received 875 of cost: profit before 5,000, after 4,125. IT's 1,000 of
    cost leaves it at 0."""
    _, data, _ = _Site().run(SLICE)
    sales = _at(data, "Profit after allocation", 1, under="Sales")
    assert (sales["booked"], sales["allocated"], sales["after"]) == (5000.0, -875.0, 4125.0)
    it = _at(data, "Profit after allocation", 1, under="IT")
    assert (it["booked"], it["allocated"], it["after"]) == (-1000.0, 1000.0, 0.0)
    assert sales["_profit"] == 1 and sales["parent_key"] == "m:Sales"


def test_the_total_conserves_the_cost_and_says_so():
    _, data, message = _Site().run(SLICE)
    total = _at(data, "Total", 0)
    assert total["_total"] == 1
    assert (total["booked"], total["allocated"], total["after"]) == (-3550.0, 0.0, -3550.0)
    profit = data[-1]
    assert profit["line"] == "Profit after allocation" and profit["parent_key"] == "m:Total"
    assert (profit["booked"], profit["allocated"], profit["after"]) == (3550.0, 0.0, 3550.0)
    assert "conserved" in message.lower() and "0.00" in message
    assert "EUR" in message   # the currency of the slice
    assert "debit" in message.lower() and "positive" in message.lower()


def test_the_messages_profit_figures_equal_the_total_profit_row():
    """CA-RPT-B live test (5 Dec 2026): the message said "-3,600.00 after
    allocation" while the Total profit row showed 3,600. Both are the same
    number, profit positive."""
    _, data, message = _Site().run(SLICE)
    profit = data[-1]
    assert profit["line"] == "Profit after allocation" and profit["parent_key"] == "m:Total"
    assert profit["after"] == 3550.0 and profit["booked"] == 3550.0
    assert "profit reads positive: 3,550.00 after allocation, 3,550.00 before" in message
    assert "-3,550.00 after allocation" not in message
    # the Total row itself stays debit-positive (After -3,550.00): only the profit figures flip
    assert "Total After -3,550.00" in message


def test_a_blank_member_is_unassigned_and_sorted_last():
    _, data, message = _Site().run(SLICE)
    members = [r["line"] for r in data if r["indent"] == 0]
    assert members == ["HR", "IT", "Ops", "Sales", "Unassigned", "Total"]
    row = _at(data, "Unassigned", 0)
    assert row["key"] == "m:" and row["booked"] == 50.0
    assert "Unassigned" in message and "#111" in message


def test_runs_are_listed_per_account_and_united_per_member():
    _, data, message = _Site().run({**SLICE, "year_to_date": 1})
    acc = _at(data, "ZZ6000", 1, under="Sales")
    assert acc["runs"] == "ZZ-CAR-0, ZZ-CAR-1"
    assert _at(data, "ZZ4000", 1, under="Sales")["runs"] == ""
    assert _at(data, "Sales", 0)["runs"] == "ZZ-CAR-0, ZZ-CAR-1"
    assert _at(data, "Total", 0)["runs"] == "ZZ-CAR-0, ZZ-CAR-1"
    assert "ZZ-CAR-0, ZZ-CAR-1" in message


# ── the reads: every value bound ────────────────────────────────────────────

def test_the_slice_is_bound_never_interpolated():
    site = _Site()
    site.run(SLICE)
    assert len(site.reads) == 2
    for sql, params in site.reads:
        assert TABLE in sql
        for holder in ("scenario_id = {scenario:String}", "data_area_id = {entity:String}",
                       "fiscal_year = {fiscal_year:UInt16}", "fiscal_period = {fiscal_period:UInt8}"):
            assert holder in sql, holder
        assert params["scenario"] == "ZZ Actual" and params["entity"] == "ZZ01"
        assert (params["fiscal_year"], params["fiscal_period"]) == (2026, 3)
        for value in ("ZZ Actual", "ZZ01", "2026", "dim_zz", "`"):
            assert value not in sql, value
    dims, rows = site.reads
    assert "GROUP BY allocation_dimension, fiscal_period" in dims[0]
    assert "countIf(notEmpty(runs)) AS allocated_rows" in dims[0]
    assert "allocation_dimension = {dimension:String}" in rows[0] and rows[1]["dimension"] == DIM
    assert "GROUP BY member, main_account" in rows[0]
    # aliases differ from the columns they sum (CYCLIC_ALIASES)
    assert "sum(booked) AS booked_sum" in rows[0] and "sum(after) AS after_sum" in rows[0]
    assert "member = {member:String}" not in rows[0]


def test_year_to_date_sums_periods_one_to_p():
    site = _Site()
    _, data, message = site.run({**SLICE, "year_to_date": 1})
    for sql, _ in site.reads:
        assert "fiscal_period <= {fiscal_period:UInt8}" in sql
        assert "fiscal_period = {fiscal_period:UInt8}" not in sql
    it = _at(data, "IT", 0)
    assert (it["booked"], it["allocated"], it["after"]) == (1900.0, -1900.0, 0.0)
    assert _at(data, "Sales", 0)["after"] == -9000.0 + 875.0 + 600.0
    assert "year to date" in message.lower() and "1" in message and "3" in message


def test_every_read_asks_clickhouse_for_quoted_decimals():
    """booked, allocated and after are Decimal(38,16): FORMAT JSON writes them
    as bare numbers unless quoted, and json.loads would read floats."""
    site = _Site()
    site.run(SLICE)
    assert len(site.settings) == 2
    for s in site.settings:
        assert str(s.get("output_format_json_quote_decimals")) == "1", s


# ── the dimension ───────────────────────────────────────────────────────────

def test_one_dimension_in_the_slice_is_taken_without_a_filter():
    site = _Site()
    _, data, message = site.run(SLICE)
    assert data and "dim_zz" not in message   # named by label, not column
    assert "Cost Center" in message


def test_two_dimensions_and_none_chosen_is_a_message_naming_them():
    site = _Site()
    _, data, message = site.run({**SLICE, "fiscal_period": 4})
    assert data == []
    assert len(site.reads) == 1   # the dimensions read only
    assert "Cost Center" in message and "Region" in message and "Dimension" in message


def test_a_chosen_dimension_selects_its_slice():
    site = _Site()
    columns, data, message = site.run({**SLICE, "fiscal_period": 4, "allocation_dimension": OTHER})
    assert columns[0]["label"] == "Region / Account"
    assert [r["line"] for r in data if r["indent"] == 0] == ["North", "South", "Total"]
    assert site.reads[1][1]["dimension"] == OTHER


def test_a_dimension_the_slice_does_not_allocate_on_is_a_message():
    site = _Site()
    _, data, message = site.run({**SLICE, "allocation_dimension": OTHER})
    assert data == [] and len(site.reads) == 1
    assert "Region" in message and "Cost Center" in message


def test_a_dimension_without_a_label_is_named_by_its_name():
    site = _Site(labels={})
    columns, _, _ = site.run(SLICE)
    assert columns[0]["label"] == "dim_zz / Account"


# ── the member filter ───────────────────────────────────────────────────────

def test_a_member_filter_binds_the_member_and_shows_that_member_only():
    site = _Site()
    _, data, _ = site.run({**SLICE, "member": "Sales"})
    assert [r["line"] for r in data if r["indent"] == 0] == ["Sales", "Total"]
    sql, params = site.reads[1]
    assert "member = {member:String}" in sql and params["member"] == "Sales"
    assert "Sales" not in sql


def test_unassigned_as_a_member_filter_means_the_blank_member():
    site = _Site()
    _, data, _ = site.run({**SLICE, "member": "Unassigned"})
    assert [r["line"] for r in data if r["indent"] == 0] == ["Unassigned", "Total"]
    assert site.reads[1][1]["member"] == ""


def test_a_member_with_no_rows_is_a_message():
    site = _Site()
    _, data, message = site.run({**SLICE, "member": "Legal"})
    assert data == []
    assert "Legal" in message and "no row" in message.lower()


# ── states: never a silent zero ─────────────────────────────────────────────

def test_missing_filters_are_a_message_and_no_read():
    site = _Site()
    for drop in ("entity", "scenario", "fiscal_year", "fiscal_period"):
        filters = {k: v for k, v in SLICE.items() if k != drop}
        _, data, message = site.run(filters)
        assert data == [] and site.reads == [], drop
        assert message and "Choose" in message, drop


def test_a_year_with_no_run_at_all_is_a_message():
    """FY2024 has no run in any period, so the model holds no row for it
    (scope amended 5 Dec 2026): a message, not an empty table."""
    site = _Site()
    for filters in ({**SLICE, "fiscal_year": 2024}, {**SLICE, "fiscal_year": 2024, "year_to_date": 1}):
        site.reads.clear()
        _, data, message = site.run(filters)
        assert data == [] and len(site.reads) == 1, filters
        assert "no approved" in message.lower() and "warehouse build" in message.lower(), filters


# ── periods no run allocates (scope amended 5 Dec 2026) ─────────────────────

def test_year_to_date_keeps_the_booked_of_a_period_no_run_allocates_and_names_it():
    """FY2025 P1 and P3 allocate, P2 does not. Year to Date at P3 sums all
    three periods' Booked (P2's 800 and -2,500 included) and the message says
    P2 has no approved run and its booked is shown as is."""
    site = _Site()
    _, data, message = site.run({**SLICE, "fiscal_year": Y, "fiscal_period": 3, "year_to_date": 1})
    it = _at(data, "IT", 0)
    assert (it["booked"], it["allocated"], it["after"]) == (3000.0, -2200.0, 800.0)
    assert _at(data, "ZZ4000", 1, under="Sales")["booked"] == -9000.0
    assert _at(data, "Total", 0)["allocated"] == 0.0
    assert _at(data, "Sales", 0)["runs"] == "ZZ-CAR-Y1, ZZ-CAR-Y3"
    assert "P2: no approved run, booked shown as is" in message
    assert "P1" not in message.split("P2:")[1].split(".")[0]   # only P2 is named
    assert "conserved" in message.lower()   # P1 and P3 did allocate


def test_a_single_period_no_run_allocates_shows_booked_as_after_and_says_so():
    site = _Site()
    _, data, message = site.run({**SLICE, "fiscal_year": Y, "fiscal_period": 2})
    it = _at(data, "IT", 0)
    assert (it["booked"], it["allocated"], it["after"]) == (800.0, 0.0, 800.0)
    sales = _at(data, "ZZ4000", 1, under="Sales")
    assert (sales["booked"], sales["allocated"], sales["after"]) == (-2500.0, 0.0, -2500.0)
    assert all(r["runs"] == "" for r in data)
    assert "no approved run allocates fy2025 p2" in message.lower()
    assert "shown as is" in message.lower()
    # never imply the rows were allocated
    assert "conserved" not in message.lower()
    assert "runs' lines" not in message.lower()
    assert "Run:" not in message and "Runs:" not in message


def test_a_single_period_a_run_allocates_does_not_mention_missing_runs():
    _, _, message = _Site().run({**SLICE, "fiscal_year": Y, "fiscal_period": 3})
    assert "no approved run" not in message.lower()
    assert "ZZ-CAR-Y3" in message


def test_not_built_is_a_message_not_an_empty_table():
    site = _Site(fail=Exception("Code: 60. DB::Exception: (UNKNOWN_TABLE)"))
    _, data, message = site.run(SLICE)
    assert data == []
    assert message and "not been built" in message


def test_any_other_failure_is_raised_not_read_as_no_rows():
    site = _Site(fail=Exception("Code: 241. (MEMORY_LIMIT_EXCEEDED)"))
    try:
        site.run(SLICE)
    except Exception as e:  # noqa: BLE001
        assert "could not be read" in str(e)
    else:
        raise AssertionError("raised")


def test_an_unconserved_slice_says_by_how_much():
    rows = [_row("IT", "ZZ6000", "1000", "-1000", [RUN1]), _row("Sales", "ZZ6000", "0", "900", [RUN1])]
    _, data, message = _Site(rows=rows).run(SLICE)
    assert _at(data, "Total", 0)["allocated"] == -100.0
    assert "conserved" not in message.lower()
    assert "-100.00" in message and "allocation tests" in message


# ── balance sheet accounts a run touched ────────────────────────────────────

def test_a_balance_sheet_account_is_shown_but_left_out_of_profit_and_named():
    site = _Site()
    _, data, message = site.run({**SLICE, "fiscal_period": 5})
    assert _at(data, "ZZ1500", 1, under="Ops")["after"] == 10.0
    assert _at(data, "ZZ1500", 1, under="Ops")["_balance_sheet"] == 1
    ops = _at(data, "Profit after allocation", 1, under="Ops")
    assert ops["after"] == -90.0   # 6000 only; 1500 is not profit
    it = _at(data, "Profit after allocation", 1, under="IT")
    assert it["after"] == -10.0    # 100 - 90 of cost left on 6000
    assert _at(data, "Ops", 0)["after"] == 100.0   # the member total still has it
    assert data[-1]["after"] == -100.0             # the total's profit: 6000 only
    assert "ZZ1500" in message and "Balance Sheet" in message
    assert site.get_alls and site.get_alls[0][0] == "Main Account"
    assert set(site.get_alls[0][1]["name"][1]) == {"ZZ6000", "ZZ1500"}


def test_the_account_sections_are_not_read_when_there_are_no_rows():
    site = _Site()
    site.run({**SLICE, "fiscal_period": 9})
    assert site.get_alls == []


# ── an Entity Accountant's scope ────────────────────────────────────────────

def test_a_scoped_user_sees_their_entity():
    site = _Site(allowed={"ZZ01"})
    _, data, _ = site.run(SLICE)
    assert _at(data, "Total", 0)["after"] == -3550.0


def test_a_scoped_user_naming_another_entity_is_refused_without_naming_it():
    site = _Site(allowed={"ZZ01"})
    try:
        site.run({**SLICE, "entity": "ZZ02"})
    except _Denied as e:
        assert "ZZ02" not in str(e), str(e)
    else:
        raise AssertionError("refused")
    assert site.reads == []


def test_a_user_with_no_entity_reads_nothing():
    site = _Site(allowed=set())
    _, data, message = site.run(SLICE)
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
    assert set(roles) == ROLES | {"System Manager"}
    for write in (".insert(", ".save(", ".submit(", ".cancel(", "db.set_value", "db.commit",
                  "frappe.enqueue", "delete_doc", "db.sql", "clickhouse.execute"):
        assert write not in source, write
    # no identifier is interpolated: the dimension is a column value here, so
    # no backtick-quoted column is built anywhere (docstrings aside)
    assert "`" not in re.sub(r'"""[\s\S]*?"""', "", source)
    site = _Site()
    site.run(SLICE)
    assert site.only_for and set(site.only_for[0]) == ROLES | {"System Manager"}
    assert site.writes == []


# ── the Desk wiring ─────────────────────────────────────────────────────────

def test_report_json():
    with open(REPORT_JSON, encoding="utf-8") as fh:
        r = json.load(fh)
    assert r["doctype"] == "Report" and r["name"] == r["report_name"] == NAME
    assert r["report_type"] == "Script Report" and r["is_standard"] == "Yes"
    assert r["module"] == "EPM"
    assert r["ref_doctype"] == "Scenario"
    assert {x["role"] for x in r["roles"]} == ROLES
    assert r.get("add_total_row", 0) == 0   # the Total row is the report's own
    assert os.path.exists(os.path.join(REPORT_DIR, "__init__.py"))


def test_report_js_is_a_tree_with_the_filters():
    with open(REPORT_JS, encoding="utf-8") as fh:
        js = fh.read()
    assert f'frappe.query_reports["{NAME}"]' in js
    for field in ("entity", "scenario", "fiscal_year", "fiscal_period", "year_to_date",
                  "allocation_dimension", "member"):
        assert f'fieldname: "{field}"' in js, field
    assert js.count("reqd: 1") == 4
    assert 'options: "Entity"' in js and 'options: "Scenario"' in js and 'options: "Dimension"' in js
    assert 'fieldtype: "Check"' in js
    assert "tree: true" in js
    assert 'name_field: "key"' in js and 'parent_field: "parent_key"' in js
    assert "initial_depth:" in js
    assert "frappe.call" not in js and "frappe.xcall" not in js


def test_linked_from_the_allocation_section_of_the_planning_sidebar():
    with open(SIDEBAR, encoding="utf-8") as fh:
        sidebar = json.load(fh)
    links = [(i.get("link_type"), i.get("link_to")) for i in sidebar["items"]]
    assert ("Report", NAME) in links
    assert links.index(("Report", NAME)) > links.index(("DocType", "Cost Allocation Run"))
    item = next(i for i in sidebar["items"] if i.get("link_to") == NAME)
    assert item["label"] == NAME and item["type"] == "Link"
    assert sidebar["modified"] >= "2026-12-05 00:00:00.000000"
    with open(DESK_LABELS, encoding="utf-8") as fh:
        assert f'"{NAME}": "{NAME}"' in fh.read()


def test_the_build_model_fixture_holds_the_pnl_model_in_the_allocation_domain():
    with open(BUILD_MODEL_FIXTURE, encoding="utf-8") as fh:
        rows = {r["model_name"]: r for r in json.load(fh)}
    row = rows["gold_cost_allocation_pnl"]
    assert row["build_domain"] == "allocation" and row["name"] == "gold_cost_allocation_pnl"
    assert row["doctype"] == "Build Model"


def test_the_handbook_reads_the_allocated_profit_and_loss():
    with open(HANDBOOK, encoding="utf-8") as fh:
        page = fh.read()
    assert "## Reading the result" in page
    section = page.split("## Reading the result", 1)[1].split("\n## ", 1)[0]
    assert "Allocated Profit and Loss" in section
    for word in ("Booked", "Allocated", "After", "Profit after allocation", "Year to Date", "Unassigned"):
        assert word in section, word
    for number in ("875", "525"):
        assert number in section, number
