"""Group Allocated Profit and Loss: each department's profit and loss after
allocation across a consolidation group, in the group's currency (konsol#269
option E, final stage; option A under the standing rule, 5 Dec 2026).

The numbers are the warehouse's: konsolidat's ``gold_cost_allocation_group_pnl``
holds each entity's allocated P&L translated at the rate and share the
consolidated trial balance applies to that entity and period, one row per
(group, scenario, entity, year, period, allocation dimension, member, account).
The report lays one slice of one group out as the Allocated Profit and Loss
does (member, its accounts, a profit line per member, a Total), and its message
names the entities the figure holds, with method, share and rate, and the
allocated entities it leaves out, with the reason (held at equity, not
consolidated, outside the ownership window, in no group), read from the
allocated P&L and the ownership. A group figure is never read as the whole
group when it is not.

The report:
- opens with ``frappe.only_for`` on a literal role tuple and writes nothing;
- reads ClickHouse through ``ch_read.rows`` only, every value bound, quoted
  decimals asked for, no identifier interpolated;
- refuses a user with assigned entities (``allowed_entity_codes`` not None): a
  group figure mixes entities, so a scoped reader uses the entity report;
- never shows a silent zero: no built model, no row for the group and slice,
  more than one dimension and none chosen, are each a message.

Host-run under a stub frappe and a fake ch_read that applies the SQL's own
predicates, as test_allocated_profit_and_loss_report.py does.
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
REPORT_DIR = os.path.join(APP_DIR, "epm", "report", "group_allocated_profit_and_loss")
REPORT_PY = os.path.join(REPORT_DIR, "group_allocated_profit_and_loss.py")
REPORT_JSON = os.path.join(REPORT_DIR, "group_allocated_profit_and_loss.json")
REPORT_JS = os.path.join(REPORT_DIR, "group_allocated_profit_and_loss.js")
SIDEBAR = os.path.join(APP_DIR, "epm", "sidebar", "planning", "planning.json")
DESK_LABELS = os.path.join(APP_DIR, "desk_labels.py")
HANDBOOK = os.path.join(APP_DIR, "handbook_pages", "cost-allocation.md")

NAME = "Group Allocated Profit and Loss"
#: ref_doctype Scenario grants ``report`` to these; an Entity Accountant is
#: left off on purpose (a group figure mixes entities).
ROLES = {"EPM Admin", "EPM Analyst", "EPM User"}

GROUP_TABLE = "epm_gold.gold_cost_allocation_group_pnl"
PNL_TABLE = "epm_gold.gold_cost_allocation_pnl"
OWN_TABLE = "epm_gold.gold_entity_ownership"
DIM, OTHER = "dim_zz", "dim_other"
SLICE = {"consolidation_group": "ZZG", "scenario": "ZZ Actual", "fiscal_year": 2026, "fiscal_period": 1}


def _row(entity, member, account, booked_local, allocated_local, runs, rate, share, method,
         currency, period=1, dimension=DIM, group="ZZG", year=2026, rate_source="account"):
    b, a = Decimal(booked_local), Decimal(allocated_local)
    f = Decimal(str(rate)) * Decimal(str(share))
    return {"consolidation_group": group, "scenario_id": "ZZ Actual", "data_area_id": entity,
            "fiscal_year": year, "fiscal_period": period, "allocation_dimension": dimension,
            "member": member, "main_account": account, "currency": currency, "group_currency": "USD",
            "consolidation_method": method, "ownership_pct": 0.7 if method == "full" else share,
            "group_share": share, "translation_rate": rate, "rate_source": rate_source,
            "booked_local": str(b), "allocated_local": str(a), "after_local": str(b + a),
            "booked_amount": str(b * f), "allocated_amount": str(a * f), "after_amount": str((b + a) * f),
            "runs": list(runs)}


# ── the hand table of konsolidat's fixture ─────────────────────────────────────
# ZZE1 books in EUR, full (share 1.0), Average 1.1: IT 1,000 -> Sales 600 (6000), Ops 400 (6999);
# revenue 4000 at Sales -5,000. ZZE2 books in USD, proportional at 50%: IT 400 -> Ops 400.
GROUP = [
    _row("ZZE1", "IT", "ZZ6000", "1000", "-1000", ["ZZR1"], 1.1, 1.0, "full", "EUR"),
    _row("ZZE1", "Sales", "ZZ6000", "0", "600", ["ZZR1"], 1.1, 1.0, "full", "EUR"),
    _row("ZZE1", "Ops", "ZZ6999", "0", "400", ["ZZR1"], 1.1, 1.0, "full", "EUR", rate_source="entity_period"),
    _row("ZZE1", "Sales", "ZZ4000", "-5000", "0", [], 1.1, 1.0, "full", "EUR"),
    _row("ZZE2", "IT", "ZZ6000", "400", "-400", ["ZZR2"], 1.0, 0.5, "proportional", "USD"),
    _row("ZZE2", "Ops", "ZZ6000", "0", "400", ["ZZR2"], 1.0, 0.5, "proportional", "USD"),
    _row("ZZE2", "Sales", "ZZ4000", "-2000", "0", [], 1.0, 0.5, "proportional", "USD"),
    # P2 of the same group: a second period for Year to Date, one run
    _row("ZZE1", "IT", "ZZ6000", "900", "-900", ["ZZR3"], 1.1, 1.0, "full", "EUR", period=2),
    _row("ZZE1", "Sales", "ZZ6000", "0", "900", ["ZZR3"], 1.1, 1.0, "full", "EUR", period=2),
    # P4 allocates on two dimensions
    _row("ZZE1", "IT", "ZZ6000", "100", "-100", ["ZZR4A"], 1.1, 1.0, "full", "EUR", period=4),
    _row("ZZE1", "Sales", "ZZ6000", "0", "100", ["ZZR4A"], 1.1, 1.0, "full", "EUR", period=4),
    _row("ZZE1", "North", "ZZ6000", "100", "-100", ["ZZR4B"], 1.1, 1.0, "full", "EUR", period=4, dimension=OTHER),
    _row("ZZE1", "South", "ZZ6000", "0", "100", ["ZZR4B"], 1.1, 1.0, "full", "EUR", period=4, dimension=OTHER),
    # another group: never in ZZG's slice
    _row("ZZE1", "IT", "ZZ6000", "1000", "-1000", ["ZZR1"], 1.3, 1.0, "full", "EUR", group="ZZH"),
]

#: the allocated P&L's (scenario, entity, period, dimension), the view's inputs:
#: ZZE4 (held at equity) and ZZE5 (in no group) allocate too and are not in the view;
#: ZZE6 is consolidated in full with a complete chain but the CTB holds no row for it
#: (the consolidation is not built for the period), so the view has none either
#: (review m1); ZZE2 allocates in P2 too but P2 is outside its ownership window (review m2).
PNL_ENTITIES = [
    ("ZZ Actual", "ZZE1", 1, DIM), ("ZZ Actual", "ZZE2", 1, DIM), ("ZZ Actual", "ZZE4", 1, DIM),
    ("ZZ Actual", "ZZE5", 1, DIM), ("ZZ Actual", "ZZE6", 1, DIM), ("ZZ Actual", "ZZE1", 2, DIM),
    ("ZZ Actual", "ZZE2", 2, DIM), ("ZZ Actual", "ZZE1", 4, DIM), ("ZZ Actual", "ZZE1", 4, OTHER),
]
#: gold_entity_ownership for ZZG: (entity, period) -> (method, has_complete_chain, outside_window)
OWNERSHIP = {
    ("ZZE1", 1): ("full", 1, 0), ("ZZE2", 1): ("proportional", 1, 0), ("ZZE4", 1): ("equity", 1, 0),
    ("ZZE6", 1): ("full", 1, 0),
    ("ZZE1", 2): ("full", 1, 0), ("ZZE2", 2): ("none", 0, 1), ("ZZE1", 4): ("full", 1, 0),
}
ACCOUNTS = {"ZZ6000": "Profit and Loss", "ZZ6999": "Profit and Loss", "ZZ4000": "Profit and Loss"}


class _Dict(dict):
    def __getattr__(self, k):
        return self.get(k)


class _Denied(Exception):
    pass


class _Site:
    def __init__(self, allowed=None, rows=None, fail=None, labels=None, accounts=None):
        self.allowed = allowed  # None = unrestricted
        self.table = list(GROUP if rows is None else rows)
        self.fail = fail
        self.labels = {DIM: "Cost Center", OTHER: "Region"} if labels is None else labels
        self.accounts = dict(ACCOUNTS if accounts is None else accounts)
        self.reads, self.settings, self.only_for, self.writes, self.get_alls = [], [], [], [], []

    # -- the fake warehouse: applies the SQL's own predicates ------------------

    def _in_range(self, period, sql, params):
        m = re.search(r"fiscal_period (<=|=) \{fiscal_period:UInt8\}", sql)
        assert m, sql
        return period <= int(params["fiscal_period"]) if m.group(1) == "<=" else period == int(params["fiscal_period"])

    def _slice(self, sql, params):
        for holder in ("consolidation_group = {group:String}", "scenario_id = {scenario:String}",
                       "fiscal_year = {fiscal_year:UInt16}"):
            assert holder in sql, holder
        out = []
        for r in self.table:
            if (r["consolidation_group"], r["scenario_id"], r["fiscal_year"]) != (
                    params["group"], params["scenario"], int(params["fiscal_year"])):
                continue
            if not self._in_range(r["fiscal_period"], sql, params):
                continue
            if "allocation_dimension = {dimension:String}" in sql and r["allocation_dimension"] != params["dimension"]:
                continue
            if "member = {member:String}" in sql and r["member"] != params["member"]:
                continue
            out.append(r)
        return out

    def _dimensions(self, rows):
        found = sorted({(r["allocation_dimension"], r["fiscal_period"]) for r in rows})
        return [{"allocation_dimension": d, "fiscal_period": p,
                 "n": sum(1 for r in rows if (r["allocation_dimension"], r["fiscal_period"]) == (d, p)),
                 "allocated_rows": sum(1 for r in rows
                                       if (r["allocation_dimension"], r["fiscal_period"]) == (d, p) and r["runs"])}
                for d, p in found]

    def _grouped(self, rows):
        groups = {}
        for r in rows:
            g = groups.setdefault((r["member"], r["main_account"]), {
                "booked": Decimal(0), "allocated": Decimal(0), "after": Decimal(0), "runs": set(), "currencies": set()})
            for f in ("booked", "allocated", "after"):
                g[f] += Decimal(r[f + "_amount"])
            g["runs"].update(r["runs"])
            g["currencies"].add(r["group_currency"])
        return [{"member": k[0], "main_account": k[1], "booked_sum": str(g["booked"]),
                 "allocated_sum": str(g["allocated"]), "after_sum": str(g["after"]),
                 "run_list": sorted(g["runs"]), "currencies": sorted(g["currencies"])}
                for k, g in sorted(groups.items())]

    def _entities(self, rows):
        out = {}
        for r in rows:
            e = out.setdefault(r["data_area_id"], {"method": r["consolidation_method"], "share": r["group_share"],
                                                   "entity_currency": r["currency"], "rates": set()})
            e["rates"].add(r["translation_rate"])
        return [{"data_area_id": k, "method": v["method"], "share": v["share"], "entity_currency": v["entity_currency"],
                 "rates": sorted(v["rates"])} for k, v in sorted(out.items())]

    def _excluded(self, sql, params):
        """As ClickHouse would answer the excluded query: one row per (entity,
        period) of the range the view lacks, the reason of THAT period (review
        m2: never one ownership verdict spread over the range), and 'consolidation
        not built' for an entity consolidated in full that the CTB lacks (m1)."""
        assert "allocation_dimension = {dimension:String}" in sql and OWN_TABLE in sql, sql
        assert "a.fiscal_period AS fiscal_period" in sql, sql
        assert "o.fiscal_period = a.fiscal_period" in sql, sql
        in_view = {(r["data_area_id"], r["fiscal_period"]) for r in self._slice(sql, params)}
        out = []
        for scenario, entity, period, dim in PNL_ENTITIES:
            if scenario != params["scenario"] or dim != params["dimension"] or not self._in_range(period, sql, params):
                continue
            if (entity, period) in in_view:
                continue
            own = OWNERSHIP.get((entity, period))
            if own is None:
                reason = "in no consolidation group for the period"
            elif own[2] == 1:
                reason = "outside the ownership window"
            elif own[1] == 0:
                reason = "ownership chain unresolved"
            elif own[0] == "equity":
                reason = "held at equity"
            elif own[0] == "none":
                reason = "not consolidated"
            else:
                reason = "consolidation not built for this period"
            out.append({"entity": entity, "fiscal_period": period, "reason": reason})
        return sorted(out, key=lambda r: (r["entity"], r["fiscal_period"]))

    def rows(self, sql, params=None, settings=None, timeout=None):
        params = dict(params or {})
        self.reads.append((sql, params))
        self.settings.append(dict(settings or {}))
        if self.fail:
            raise self.fail
        assert "FORMAT" not in sql, "ch_read.rows adds FORMAT JSON itself"
        assert GROUP_TABLE in sql, sql
        if PNL_TABLE in sql:
            return self._excluded(sql, params)
        rows = self._slice(sql, params)
        if "GROUP BY allocation_dimension, fiscal_period" in sql:
            return self._dimensions(rows)
        if "GROUP BY member, main_account" in sql:
            return self._grouped(rows)
        if "GROUP BY data_area_id" in sql:
            return self._entities(rows)
        raise AssertionError("unexpected read: " + sql)

    # -- the stub frappe -------------------------------------------------------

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
                return [_Dict(name=n, statement_section=s) for n, s in site.accounts.items() if n in wanted]
            raise AssertionError("unexpected get_all: " + doctype)

        def get_value(doctype, name, field=None, *a, **k):
            if doctype == "Dimension" and field == "label":
                return site.labels.get(name)
            raise AssertionError("unexpected get_value: %s %s" % (doctype, field))

        frappe.only_for = only_for
        frappe.throw = throw
        frappe.get_all = get_all
        frappe.get_doc = forbidden
        frappe.db = types.SimpleNamespace(set_value=forbidden, sql=forbidden, commit=forbidden, get_value=get_value)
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
        before = set(sys.modules)
        sys.modules.update(stubs)
        konsol.close.ch_read = ch_read
        konsol.entity_permissions = perms
        try:
            spec = importlib.util.spec_from_file_location("group_allocated_profit_and_loss_t", REPORT_PY)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            out = m.execute(filters)
        finally:
            for key in set(sys.modules) - before:
                if key.startswith("konsol.epm.report."):
                    del sys.modules[key]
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


def _at(data, line, indent=None, under=None):
    for r in data:
        if r["line"] != line or (indent is not None and r["indent"] != indent):
            continue
        if under is not None and r.get("parent_key") != "m:" + under:
            continue
        return r
    raise AssertionError("no row %r" % line)


# ── the tree, in group currency ─────────────────────────────────────────────

def test_the_tree_sums_the_entities_in_group_currency():
    site = _Site()
    columns, data, message = site.run(SLICE)
    assert [c["fieldname"] for c in columns] == ["line", "main_account", "booked", "allocated", "after", "runs"]
    assert columns[0]["label"] == "Cost Center / Account"
    it = _at(data, "IT", 0)
    # ZZE1 1,000 EUR at 1.1 = 1,100; ZZE2 400 USD at 50% = 200
    assert (it["booked"], it["allocated"], it["after"]) == (1300.0, -1300.0, 0.0)
    ops = _at(data, "Ops", 0)
    assert (ops["booked"], ops["allocated"], ops["after"]) == (0.0, 640.0, 640.0)   # 440 + 200
    sales = _at(data, "Sales", 0)
    assert (sales["booked"], sales["allocated"], sales["after"]) == (-6500.0, 660.0, -5840.0)
    assert _at(data, "ZZ6999", 1, under="Ops")["after"] == 440.0
    total = _at(data, "Total", 0)
    assert (total["booked"], total["allocated"], total["after"]) == (-5200.0, 0.0, -5200.0)
    assert data[-1]["line"] == "Profit after allocation" and data[-1]["after"] == 5200.0
    assert site.writes == []


def test_the_message_says_the_currency_and_that_the_group_total_is_unchanged():
    _, _, message = _Site().run(SLICE)
    assert "USD" in message and "group's currency" in message
    assert "conserved" in message.lower() and "0.00" in message
    assert "EUR" not in message.split("Entities in this view")[0]   # sums are not in entity currency


def _noisy(entity, member, account, allocated_amount):
    r = _row(entity, member, account, "0", "0", ["ZZR1"], 1.1, 1.0, "full", "EUR")
    r["allocated_amount"] = r["after_amount"] = allocated_amount
    return r


def test_float_noise_in_the_translated_lines_still_reads_conserved():
    """Live test CA-GV, 6 Dec 2026: a pro-rated disposal's translated lines
    (-440.00000000000006 + 110.00000000000001 + 330.00000000000006) leave about
    1e-14, which the warehouse's conserved test accepts under materiality_floor
    (0.005). The report read it as 'Total Allocated 0.00 is not 0'."""
    rows = [_noisy("ZZE1", "IT", "ZZ6000", "-440.00000000000006"),
            _noisy("ZZE1", "Sales", "ZZ6000", "110.00000000000001"),
            _noisy("ZZE1", "Ops", "ZZ6999", "330.00000000000006")]
    _, _, message = _Site(rows=rows).run(SLICE)
    assert "conserved" in message.lower()
    assert "is not 0" not in message


def test_a_total_allocated_past_the_floor_still_reads_not_conserved():
    rows = [_noisy("ZZE1", "IT", "ZZ6000", "-440"), _noisy("ZZE1", "Sales", "ZZ6000", "440.01")]
    _, _, message = _Site(rows=rows).run(SLICE)
    assert "Total Allocated 0.01 is not 0" in message


# ── the entities the figure holds, and those it leaves out ───────────────────

def test_the_entities_in_the_view_are_named_with_method_share_and_rate():
    _, _, message = _Site().run(SLICE)
    assert "Entities in this view" in message
    assert "ZZE1" in message and "full" in message and "100%" in message and "EUR" in message and "1.1" in message
    assert "ZZE2" in message and "proportional" in message and "50%" in message
    assert "consolidated trial balance" in message


def test_the_allocated_entities_not_in_the_view_are_named_with_the_reason():
    site = _Site()
    _, _, message = site.run(SLICE)
    assert "Not in this view" in message
    assert "ZZE4" in message and "equity" in message
    assert "ZZE5" in message and "no consolidation group" in message
    excluded_read = [sql for sql, _ in site.reads if PNL_TABLE in sql]
    assert len(excluded_read) == 1 and OWN_TABLE in excluded_read[0]


def test_a_consolidated_entity_the_ctb_lacks_reads_consolidation_not_built_not_not_consolidated():
    """Review m1: ZZE6 is full, complete chain, inside the window, allocates in
    P1 and has no view row, so the CTB holds no row for it: the consolidation
    was not built for the period. 'not consolidated' would blame the ownership."""
    _, _, message = _Site().run(SLICE)
    assert "ZZE6 (consolidation not built for this period)" in message
    assert "ZZE6 (not consolidated)" not in message


def test_year_to_date_lists_an_excluded_entity_per_period_with_that_periods_reason():
    """Review m2: ZZE2 is in the view in P1 (proportional) and outside the
    window in P2. Year to Date through P2 names it for P2 only, with P2's
    reason, and ZZE4 for P1; one entity's verdict is never spread over the range."""
    _, _, message = _Site().run({**SLICE, "fiscal_period": 2, "year_to_date": 1})
    assert "ZZE2 (P2: outside the ownership window)" in message
    assert "ZZE4 (P1: held at equity)" in message
    assert "ZZE6 (P1: consolidation not built for this period)" in message
    assert "ZZE2 (P1" not in message
    # the stub asserts the read keys ownership and the view per period (a.fiscal_period, o.fiscal_period)


def test_a_slice_whose_entities_are_all_in_the_view_says_so():
    """P4: ZZE1 only, in the view; the period filter is a single period."""
    _, _, message = _Site().run({**SLICE, "fiscal_period": 4, "allocation_dimension": DIM})
    assert "Not in this view" not in message
    assert "every allocated entity" in message.lower()


# ── scope: a group figure is for unrestricted readers ────────────────────────

def test_a_user_with_assigned_entities_is_refused_before_any_read():
    site = _Site(allowed={"ZZE1"})
    try:
        site.run(SLICE)
    except _Denied as e:
        assert "Allocated Profit and Loss" in str(e)   # points at the entity report
        assert "ZZE1" not in str(e)
    else:
        raise AssertionError("refused")
    assert site.reads == []


def test_a_user_with_no_entity_is_refused_too():
    site = _Site(allowed=set())
    try:
        site.run(SLICE)
    except _Denied:
        pass
    else:
        raise AssertionError("refused")
    assert site.reads == []


# ── the reads: every value bound ─────────────────────────────────────────────

def test_the_slice_is_bound_never_interpolated():
    site = _Site()
    site.run(SLICE)
    assert len(site.reads) == 4   # dimensions, rows, entities, excluded
    for sql, params in site.reads:
        assert GROUP_TABLE in sql
        for holder in ("consolidation_group = {group:String}", "scenario_id = {scenario:String}",
                       "fiscal_year = {fiscal_year:UInt16}", "fiscal_period = {fiscal_period:UInt8}"):
            assert holder in sql, holder
        assert params["group"] == "ZZG" and params["scenario"] == "ZZ Actual"
        for value in ("ZZG", "ZZ Actual", "2026", "dim_zz", "`"):
            assert value not in sql, value
    dims, rows, entities, excluded = site.reads
    assert "GROUP BY allocation_dimension, fiscal_period" in dims[0]
    assert "GROUP BY member, main_account" in rows[0] and rows[1]["dimension"] == DIM
    assert "sum(booked_amount) AS booked_sum" in rows[0] and "sum(after_amount) AS after_sum" in rows[0]
    assert "GROUP BY data_area_id" in entities[0]
    assert PNL_TABLE in excluded[0] and OWN_TABLE in excluded[0]


def test_year_to_date_sums_periods_one_to_p():
    site = _Site()
    _, data, message = site.run({**SLICE, "fiscal_period": 2, "year_to_date": 1})
    for sql, _ in site.reads:
        assert "fiscal_period <= {fiscal_period:UInt8}" in sql
    it = _at(data, "IT", 0)
    assert (it["booked"], it["allocated"], it["after"]) == (2290.0, -2290.0, 0.0)   # 1,300 + 990
    assert "year to date" in message.lower()
    assert _at(data, "Sales", 0)["runs"] == "ZZR1, ZZR3"


def test_every_read_asks_clickhouse_for_quoted_decimals():
    site = _Site()
    site.run(SLICE)
    assert site.settings and all(str(s.get("output_format_json_quote_decimals")) == "1" for s in site.settings)


# ── the dimension ───────────────────────────────────────────────────────────

def test_two_dimensions_and_none_chosen_is_a_message_naming_them():
    site = _Site()
    _, data, message = site.run({**SLICE, "fiscal_period": 4})
    assert data == [] and len(site.reads) == 1
    assert "Cost Center" in message and "Region" in message and "Dimension" in message


def test_a_chosen_dimension_selects_its_slice():
    site = _Site()
    columns, data, _ = site.run({**SLICE, "fiscal_period": 4, "allocation_dimension": OTHER})
    assert columns[0]["label"] == "Region / Account"
    assert [r["line"] for r in data if r["indent"] == 0] == ["North", "South", "Total"]


def test_a_member_filter_binds_the_member():
    site = _Site()
    _, data, _ = site.run({**SLICE, "member": "Ops"})
    assert [r["line"] for r in data if r["indent"] == 0] == ["Ops", "Total"]
    sql, params = site.reads[1]
    assert "member = {member:String}" in sql and params["member"] == "Ops" and "Ops" not in sql


# ── states: never a silent zero ─────────────────────────────────────────────

def test_missing_filters_are_a_message_and_no_read():
    site = _Site()
    for drop in ("consolidation_group", "scenario", "fiscal_year", "fiscal_period"):
        filters = {k: v for k, v in SLICE.items() if k != drop}
        _, data, message = site.run(filters)
        assert data == [] and site.reads == [], drop
        assert message and "Choose" in message, drop


def test_a_group_with_no_rows_for_the_slice_is_a_message():
    site = _Site()
    _, data, message = site.run({**SLICE, "consolidation_group": "ZZX"})
    assert data == [] and len(site.reads) == 1
    assert "no" in message.lower() and "warehouse build" in message.lower()
    assert "ZZX" in message


def test_not_built_is_a_message_not_an_empty_table():
    site = _Site(fail=Exception("Code: 60. DB::Exception: (UNKNOWN_TABLE)"))
    _, data, message = site.run(SLICE)
    assert data == [] and message and "not been built" in message


def test_any_other_failure_is_raised_not_read_as_no_rows():
    site = _Site(fail=Exception("Code: 241. (MEMORY_LIMIT_EXCEEDED)"))
    try:
        site.run(SLICE)
    except Exception as e:  # noqa: BLE001
        assert "could not be read" in str(e)
    else:
        raise AssertionError("raised")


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
    # review m6: only_for admits exactly the JSON's roles (System Manager cannot report on Scenario)
    assert set(ast.literal_eval(first.value.args[0])) == ROLES
    for write in (".insert(", ".save(", ".submit(", ".cancel(", "db.set_value", "db.commit",
                  "frappe.enqueue", "delete_doc", "db.sql", "clickhouse.execute"):
        assert write not in source, write
    assert "`" not in re.sub(r'"""[\s\S]*?"""', "", source)
    site = _Site()
    site.run(SLICE)
    assert site.only_for and set(site.only_for[0]) == ROLES


# ── the Desk wiring ─────────────────────────────────────────────────────────

def test_report_json():
    with open(REPORT_JSON, encoding="utf-8") as fh:
        r = json.load(fh)
    assert r["doctype"] == "Report" and r["name"] == r["report_name"] == NAME
    assert r["report_type"] == "Script Report" and r["is_standard"] == "Yes" and r["module"] == "EPM"
    assert r["ref_doctype"] == "Scenario"
    # review m6: the JSON grants the same roles frappe.only_for admits
    assert {x["role"] for x in r["roles"]} == ROLES
    assert r.get("add_total_row", 0) == 0
    assert os.path.exists(os.path.join(REPORT_DIR, "__init__.py"))


def test_report_js_is_a_tree_with_the_filters():
    with open(REPORT_JS, encoding="utf-8") as fh:
        js = fh.read()
    assert f'frappe.query_reports["{NAME}"]' in js
    for field in ("consolidation_group", "scenario", "fiscal_year", "fiscal_period", "year_to_date",
                  "allocation_dimension", "member"):
        assert f'fieldname: "{field}"' in js, field
    assert js.count("reqd: 1") == 4
    assert 'options: "Consolidation Group"' in js and 'options: "Scenario"' in js
    assert "tree: true" in js and 'name_field: "key"' in js and 'parent_field: "parent_key"' in js
    assert "frappe.call" not in js and "frappe.xcall" not in js


def test_linked_from_the_allocation_section_after_the_entity_report():
    with open(SIDEBAR, encoding="utf-8") as fh:
        sidebar = json.load(fh)
    links = [(i.get("link_type"), i.get("link_to")) for i in sidebar["items"]]
    assert ("Report", NAME) in links
    assert links.index(("Report", NAME)) > links.index(("Report", "Allocated Profit and Loss"))
    item = next(i for i in sidebar["items"] if i.get("link_to") == NAME)
    assert item["label"] == NAME and item["type"] == "Link"
    assert sidebar["modified"] >= "2026-12-06 00:00:00.000000"
    with open(DESK_LABELS, encoding="utf-8") as fh:
        assert f'"{NAME}": "{NAME}"' in fh.read()


def test_the_handbook_describes_the_group_report():
    with open(HANDBOOK, encoding="utf-8") as fh:
        page = fh.read()
    section = page.split("## The group view", 1)[1].split("\n## ", 1)[0]
    for word in (NAME, "Consolidation Group", "Booked", "Allocated", "After", "Not in this view"):
        assert word in section, word
