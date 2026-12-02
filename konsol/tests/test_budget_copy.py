"""konsol/budget_copy.py: Copy Entries From a cancelled Budget Cycle (konsol#527).

Deepak Pai, 27 Nov 2026, Q22 c. copy_entries(cycle, source) checks, in order,
the user's permissions, the target Cycle (locked first: a draft in its first
state), that the target holds no Budget Entry (a locking read), and the
source (budget_copy_model.source_problems), all before any read of the
source's entries. It then builds the source's table (copy_table), judges it
with budget_intake.plan as any upload, and inserts one Budget Entry per
group, stamped Copy. budget_copy imports frappe, so it is loaded against
stubs; plan is a stub that groups the table it is given and, judging whole
slices, refuses a Year-to-date slice that does not state periods 1..max (Q21),
as the real plan does.
"""
import ast
import contextlib
import importlib.util
import os
import sys
import types
from collections import namedtuple

import pytest

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY_PATH = os.path.join(APP_DIR, "budget_copy.py")

TARGET, SOURCE = "BC-2027-B", "BC-2027-A"
YTD = "Year-to-date movement"
Key = namedtuple("Key", "scenario fiscal_year data_area_id layer fiscal_period")


class D(dict):
    """frappe._dict: a dict read by key or attribute."""
    __getattr__ = dict.get


class Denied(Exception):
    pass


class Invalid(Exception):
    pass


def _cycle(name, docstatus, scenario="BUD", year=2027, scenario_type="budget", as_of=None):
    return {"name": name, "docstatus": docstatus, "scenario_id": scenario, "scenario_type": scenario_type,
            "fiscal_year": year, "as_of_date": as_of}


def _entry(name, entity, layer, period, basis="Period movement"):
    return {"name": name, "data_area_id": entity, "layer": layer, "fiscal_period": period,
            "fiscal_year": 2027, "scenario_id": "BUD", "amount_basis": basis, "currency": "EUR"}


def _line(parent, idx, account, debit=0.0, credit=0.0, **dims):
    return dict({"parent": parent, "idx": idx, "main_account": account, "debit": debit, "credit": credit,
                 "description": ""}, **dims)


class FakeEntry:
    def __init__(self, state, log, **kw):
        self.__dict__.update(kw)
        self._state, self._log = state, log
        self.lines = []
        self.name = f"BENT-{kw['cycle']}-{kw['data_area_id']}-{kw['layer']}-{kw['fiscal_period']}"

    def set(self, field, value):
        setattr(self, field, list(value))

    def append(self, field, row):
        getattr(self, field).append(dict(row))

    def insert(self):
        flags = sys.modules["frappe"].flags
        self._log.append(("insert", self.name, bool(flags.get("budget_entry_judged")),
                          bool(flags.get("budget_entry_ytd_at_end"))))
        self._state.inserted.append(self)
        return self


@pytest.fixture
def env(monkeypatch):
    log = []
    state = types.SimpleNamespace(
        can_create=True, unreadable=set(),
        cycles={TARGET: _cycle(TARGET, 0), SOURCE: _cycle(SOURCE, 2)},
        target_pending=False, target_entries=[],
        entries=[_entry("E-1", "E1", "base", 1), _entry("E-2", "E1", "base", 2)],
        lines=[_line("E-1", 1, "4000", debit=100.0, dim_region="NORTH"), _line("E-1", 2, "5000", credit=40.0),
               _line("E-2", 1, "4000", debit=110.0)],
        dims=["dim_product", "dim_region"],
        plan_calls=[], refuse=set(), deny=set(), plan_cycle=None, inserted=[], empty_deny=set(),
        entry_denial_calls=[])

    frappe = types.ModuleType("frappe")

    def throw(msg, exc=None, *a, **k):
        raise (exc or Invalid)(msg)

    def has_permission(doctype, ptype=None, doc=None, **k):
        log.append(("has_permission", doctype, ptype, doc))
        if doctype == "Budget Entry":
            return state.can_create
        return doc not in state.unreadable

    def exists(doctype, name):
        assert doctype == "Budget Cycle"
        return name in state.cycles

    def get_value(doctype, name, fields, as_dict=False, **k):
        assert doctype == "Budget Cycle" and as_dict
        log.append(("read cycle", name))
        row = state.cycles.get(name)
        return D({f: row[f] for f in fields}) if row else None

    def sql(query, values=None, **k):
        assert "FOR UPDATE" in query and "tabBudget Entry" in query, query
        log.append(("lock entries", values[0]))
        return [(n,) for n in state.target_entries]

    def get_values(doctype, filters, fields, as_dict=False, order_by=None, **k):
        assert as_dict and order_by, "every list read states its order"
        log.append(("read", doctype, filters, order_by))
        if doctype == "Budget Entry":
            assert filters == {"cycle": SOURCE}, filters
            return [D({f: e[f] for f in fields}) for e in state.entries]
        assert doctype == "Budget Entry Line" and filters.get("cycle") == SOURCE, (doctype, filters)
        return [D({f: ln.get(f) for f in fields}) for ln in state.lines]

    def get_doc(arg):
        assert isinstance(arg, dict) and arg.pop("doctype") == "Budget Entry"
        return FakeEntry(state, log, **arg)

    frappe.throw = throw
    frappe.PermissionError = Denied
    frappe.ValidationError = Invalid
    frappe.whitelist = lambda **kw: (lambda fn: setattr(fn, "_whitelist", kw) or fn)
    frappe.has_permission = has_permission
    frappe.get_doc = get_doc
    frappe.flags = {}
    frappe.db = types.SimpleNamespace(exists=exists, get_value=get_value, sql=sql, get_values=get_values,
                                      commit=lambda: log.append(("commit",)))

    entry_mod = types.ModuleType("konsol.epm.doctype.budget_entry.budget_entry")
    entry_mod.CycleNotDraftError = type("CycleNotDraftError", (Invalid,), {})

    def assert_cycle_draft(cycle, action="changed", **k):
        log.append(("lock cycle", cycle))
        if cycle not in state.cycles:
            raise Invalid(f"Budget Cycle {cycle} does not exist.")
        if state.cycles[cycle]["docstatus"] != 0:
            raise entry_mod.CycleNotDraftError(f"Budget Cycle {cycle} is approved")
        if state.target_pending:
            raise entry_mod.CycleNotDraftError(f"Budget Cycle {cycle} is Pending Approval")
    entry_mod.assert_cycle_draft = assert_cycle_draft

    def _flag(key):
        @contextlib.contextmanager
        def scope():
            was = frappe.flags.get(key)
            frappe.flags[key] = True
            try:
                yield
            finally:
                frappe.flags[key] = was
        return scope
    entry_mod.judged_by_writer = _flag("budget_entry_judged")
    entry_mod.ytd_judged_at_end = _flag("budget_entry_ytd_at_end")

    line_mod = types.ModuleType("konsol.epm.doctype.budget_entry_line.budget_entry_line")
    line_mod.budget_dimension_fields = lambda: list(state.dims)

    intake = types.ModuleType("konsol.budget_intake")

    def plan(table, *, form_basis, form_as_of, name_lines, whole_slices):
        state.plan_calls.append({"table": table, "form_basis": form_basis, "form_as_of": form_as_of,
                                 "name_lines": name_lines, "whole_slices": whole_slices})
        log.append(("plan",))
        header, groups, bases = table[0], {}, {}
        for raw in table[1:]:
            row = dict(zip(header, raw))
            key = Key(row["scenario"], int(row["fiscal_year"]), row["data_area_id"], row["layer"],
                      int(row["fiscal_period"]))
            groups.setdefault(key, []).append(
                dict({k: v for k, v in row.items() if k in ("main_account", "description") or k.startswith("dim_")},
                     debit=float(row["debit"]), credit=float(row["credit"]), line=None))
            bases[key] = row.get("amount_basis") or "Period movement"
        stated = {}
        for key in groups:
            if bases[key] == YTD:
                stated.setdefault((key.data_area_id, key.layer), set()).add(key.fiscal_period)
        report = []
        for key, rows in groups.items():
            errors = [f"refused {key.data_area_id} P{key.fiscal_period}"] if key in state.refuse else []
            denials = [f"denied {key.data_area_id} P{key.fiscal_period}"] if key in state.deny else []
            periods = stated.get((key.data_area_id, key.layer))
            if whole_slices and periods and set(range(1, max(periods) + 1)) - periods:
                errors.append(f"Year-to-date lines for {key.data_area_id} {key.layer} have a gap")
            report.append({"scenario": key.scenario, "fiscal_year": key.fiscal_year, "entity": key.data_area_id,
                           "layer": key.layer, "fiscal_period": key.fiscal_period, "rows": len(rows),
                           "errors": errors + denials, "denials": denials, "ok": not (errors or denials),
                           "cycle": state.plan_cycle or TARGET, "currency": "EUR",
                           "amount_basis": bases[key], "as_of_date": dict(zip(header, table[1])).get("as_of_date", "")})
        return {"groups": groups, "report": report, "ok": all(i["ok"] for i in report)}
    intake.plan = plan

    def entry_denials(entity, layer):
        state.entry_denial_calls.append((entity, layer))
        return [f"may not write {entity} {layer}"] if (entity, layer) in state.empty_deny else []
    intake.entry_denials = entry_denials
    intake.assert_ytd_slices_complete = lambda slices: log.append(("ytd at end", sorted(slices)))

    for name, mod in {"frappe": frappe, "konsol.budget_intake": intake,
                      "konsol.epm.doctype.budget_entry.budget_entry": entry_mod,
                      "konsol.epm.doctype.budget_entry_line.budget_entry_line": line_mod}.items():
        monkeypatch.setitem(sys.modules, name, mod)
    spec = importlib.util.spec_from_file_location("_budget_copy_under_test", PY_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return types.SimpleNamespace(mod=mod, state=state, log=log)


def _source_reads(log):
    return [e for e in log if e[0] == "read"]


def _refused(env, exc, *needles):
    with pytest.raises(exc) as raised:
        env.mod.copy_entries(TARGET, SOURCE)
    for n in needles:
        assert n in str(raised.value), (n, str(raised.value))
    assert _source_reads(env.log) == [], "refused before any read of the source's entries"
    assert env.state.inserted == []
    return raised


# ── A: guards ────────────────────────────────────────────────────────────


def test_copy_entries_is_post_only():
    with open(PY_PATH) as f:
        tree = ast.parse(f.read())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "copy_entries")
    whitelist = [d for d in fn.decorator_list if isinstance(d, ast.Call) and ast.unparse(d.func) == "frappe.whitelist"]
    assert len(whitelist) == 1
    assert {k.arg: ast.literal_eval(k.value) for k in whitelist[0].keywords} == {"methods": ["POST"]}


def test_no_create_permission_is_refused(env):
    env.state.can_create = False
    _refused(env, Denied, "Budget Entry")
    assert not any(e[0] == "lock cycle" for e in env.log)


def test_an_unreadable_source_is_refused(env):
    env.state.unreadable = {SOURCE}
    _refused(env, Denied, SOURCE)
    assert not any(e[0] == "lock cycle" for e in env.log)


def test_an_unreadable_target_is_refused(env):
    env.state.unreadable = {TARGET}
    _refused(env, Denied, TARGET)


def test_write_permission_on_the_cycle_is_not_asked(env):
    env.state.target_entries = ["X"]   # stop after the guards
    with pytest.raises(Invalid):
        env.mod.copy_entries(TARGET, SOURCE)
    asked = [(e[1], e[2]) for e in env.log if e[0] == "has_permission"]
    assert ("Budget Entry", "create") in asked
    assert ("Budget Cycle", "read") in asked
    assert not any(d == "Budget Cycle" and p != "read" for d, p in asked), asked


def test_the_cycle_is_locked_first_then_its_entries(env):
    env.state.target_entries = ["X"]
    with pytest.raises(Invalid):
        env.mod.copy_entries(TARGET, SOURCE)
    db = [e for e in env.log if e[0] in ("lock cycle", "lock entries", "read cycle", "read")]
    assert db[0] == ("lock cycle", TARGET), db
    assert db[1] == ("lock entries", TARGET), db


def test_an_approved_target_is_refused(env):
    env.state.cycles[TARGET]["docstatus"] = 1
    _refused(env, Invalid, TARGET)


def test_a_pending_target_is_refused(env):
    env.state.target_pending = True
    _refused(env, Invalid, "Pending Approval")


def test_a_target_that_holds_entries_is_refused(env):
    env.state.target_entries = ["BENT-1", "BENT-2"]
    _refused(env, Invalid, f"Budget Cycle {TARGET} already holds 2 Budget Entries: copy into an empty Cycle, "
                           "or delete them first.")


@pytest.mark.parametrize("change, needle", [
    (lambda s: s.cycles.pop(SOURCE), f"Budget Cycle {SOURCE} does not exist."),
    (lambda s: s.cycles[SOURCE].update(docstatus=1), "only a cancelled Cycle can be copied from"),
    (lambda s: s.cycles[SOURCE].update(docstatus=0), "only a cancelled Cycle can be copied from"),
    (lambda s: s.cycles[SOURCE].update(scenario_id="FC"), "is of scenario FC"),
    (lambda s: s.cycles[SOURCE].update(fiscal_year=2026), "is of FY2026"),
])
def test_each_source_problem_is_refused(env, change, needle):
    change(env.state)
    _refused(env, Invalid, needle)


def test_copying_into_itself_is_refused(env):
    with pytest.raises(Invalid) as raised:
        env.mod.copy_entries(TARGET, TARGET)
    # A draft target is not a cancelled source: refused on its state first.
    assert "only a cancelled Cycle can be copied from" in str(raised.value)
    assert _source_reads(env.log) == []


def test_two_source_problems_are_both_named(env):
    env.state.cycles[SOURCE].update(scenario_id="FC", fiscal_year=2026)
    raised = _refused(env, Invalid)
    assert "is of scenario FC" in str(raised.value) and "is of FY2026" in str(raised.value)


# ── B: the write ─────────────────────────────────────────────────────────


def test_the_source_is_read_after_the_guards_in_a_stated_order(env):
    env.mod.copy_entries(TARGET, SOURCE)
    kinds = [e[0] for e in env.log if e[0] in ("lock cycle", "lock entries", "read")]
    assert kinds[:2] == ["lock cycle", "lock entries"] and kinds[2:] == ["read", "read"], kinds
    reads = _source_reads(env.log)
    assert [r[1] for r in reads] == ["Budget Entry", "Budget Entry Line"]
    assert all(r[3] for r in reads)


def test_plan_is_called_as_a_whole_slice_table_without_file_lines(env):
    env.mod.copy_entries(TARGET, SOURCE)
    (call,) = env.state.plan_calls
    # Not whole slices: the copy also writes the source's empty entries, which
    # plan never sees, so Year-to-date is judged on what is saved, at the end.
    assert (call["form_basis"], call["form_as_of"], call["name_lines"], call["whole_slices"]) == \
        ("", None, False, False)
    header = call["table"][0]
    assert "as_of_date" not in header
    # Only the dimensions a line uses are columns.
    assert "dim_region" in header and "dim_product" not in header


def test_the_inserted_entries_carry_the_stamps_and_lines(env):
    out = env.mod.copy_entries(TARGET, SOURCE)
    assert out == {"entries": 2, "lines": 3, "empty_entries": 0}
    e1, e2 = env.state.inserted
    for e in (e1, e2):
        assert (e.cycle, e.data_area_id, e.layer, e.source, e.copied_from_cycle) == \
            (TARGET, "E1", "base", "Copy", SOURCE)
        assert not e.budget_upload
        assert (e.currency, e.amount_basis) == ("EUR", "Period movement")
    assert (e1.fiscal_period, e2.fiscal_period) == (1, 2)
    assert [(ln["main_account"], ln["debit"], ln["credit"], ln.get("dim_region")) for ln in e1.lines] == \
        [("4000", 100.0, 0.0, "NORTH"), ("5000", 0.0, 40.0, "")]
    assert [ln["main_account"] for ln in e2.lines] == ["4000"]


def test_entries_are_inserted_as_judged_and_ytd_is_judged_at_the_end(env):
    env.mod.copy_entries(TARGET, SOURCE)
    inserts = [e for e in env.log if e[0] == "insert"]
    assert inserts and all(judged and at_end for _, _, judged, at_end in inserts), inserts
    assert env.log[-1] == ("ytd at end", [(TARGET, "E1", "base")])
    assert ("commit",) not in env.log, "the request commits"


def test_a_forecast_carries_the_targets_as_of_date(env):
    for name in (TARGET, SOURCE):
        env.state.cycles[name].update(scenario_type="forecast")
    env.state.cycles[TARGET]["as_of_date"] = "2027-03-31"
    env.state.cycles[SOURCE]["as_of_date"] = "2026-12-31"   # another round: accepted (Q1)
    env.mod.copy_entries(TARGET, SOURCE)
    (call,) = env.state.plan_calls
    assert call["form_as_of"] == "2027-03-31"
    header = call["table"][0]
    i = header.index("as_of_date")
    assert {row[i] for row in call["table"][1:]} == {"2027-03-31"}


def test_one_refused_group_inserts_nothing(env):
    env.state.refuse = {Key("BUD", 2027, "E1", "base", 2)}
    with pytest.raises(Invalid) as raised:
        env.mod.copy_entries(TARGET, SOURCE)
    assert "Entity E1, layer base, period 2: refused E1 P2" in str(raised.value)
    assert env.state.inserted == []


def test_a_denial_is_a_permission_error(env):
    env.state.refuse = {Key("BUD", 2027, "E1", "base", 1)}
    env.state.deny = {Key("BUD", 2027, "E1", "base", 2)}
    with pytest.raises(Denied) as raised:
        env.mod.copy_entries(TARGET, SOURCE)
    assert "denied E1 P2" in str(raised.value) and "refused" not in str(raised.value)
    assert env.state.inserted == []


def test_a_group_resolved_to_another_cycle_is_refused(env):
    env.state.plan_cycle = "BC-OTHER"
    with pytest.raises(Invalid) as raised:
        env.mod.copy_entries(TARGET, SOURCE)
    assert "BC-OTHER" in str(raised.value)
    assert env.state.inserted == []


# ── C: empty entries are copied (review finding 1) ───────────────────────


def _ytd(env):
    for e in env.state.entries:
        e["amount_basis"] = YTD


def test_an_empty_middle_ytd_period_is_copied_not_refused(env):
    env.state.entries.insert(1, _entry("E-M", "E1", "base", 2, basis=YTD))
    env.state.entries[2]["fiscal_period"] = 3
    _ytd(env)
    out = env.mod.copy_entries(TARGET, SOURCE)
    assert out == {"entries": 3, "lines": 3, "empty_entries": 1}
    by_period = {e.fiscal_period: e for e in env.state.inserted}
    assert sorted(by_period) == [1, 2, 3]
    empty = by_period[2]
    assert empty.lines == []
    assert (empty.cycle, empty.data_area_id, empty.layer, empty.source, empty.copied_from_cycle) == \
        (TARGET, "E1", "base", "Copy", SOURCE)
    assert (empty.currency, empty.amount_basis) == ("EUR", YTD)
    assert not empty.budget_upload
    inserts = [e for e in env.log if e[0] == "insert"]
    assert all(judged and at_end for _, _, judged, at_end in inserts), inserts
    assert env.log[-1] == ("ytd at end", [(TARGET, "E1", "base")])


def test_an_empty_last_period_is_copied(env):
    env.state.entries.append(_entry("E-3", "E1", "base", 3))
    _ytd(env)
    out = env.mod.copy_entries(TARGET, SOURCE)
    assert out == {"entries": 3, "lines": 3, "empty_entries": 1}
    last = next(e for e in env.state.inserted if e.fiscal_period == 3)
    assert last.lines == [] and last.amount_basis == YTD


def test_an_empty_entry_of_another_slice_is_judged_at_the_end(env):
    env.state.entries.append(_entry("E-9", "E2", "adj", 1))
    env.mod.copy_entries(TARGET, SOURCE)
    assert env.log[-1] == ("ytd at end", [(TARGET, "E1", "base"), (TARGET, "E2", "adj")])


def test_an_empty_entry_is_judged_for_access(env):
    env.state.entries.append(_entry("E-9", "E2", "adj", 4))
    env.state.empty_deny = {("E2", "adj")}
    with pytest.raises(Denied) as raised:
        env.mod.copy_entries(TARGET, SOURCE)
    assert "Entity E2, layer adj, period 4: may not write E2 adj" in str(raised.value)
    assert env.state.inserted == []
    assert env.state.entry_denial_calls == [("E2", "adj")]


def test_a_denied_empty_entry_wins_over_a_refused_group(env):
    env.state.refuse = {Key("BUD", 2027, "E1", "base", 1)}
    env.state.entries.append(_entry("E-9", "E2", "adj", 4))
    env.state.empty_deny = {("E2", "adj")}
    with pytest.raises(Denied) as raised:
        env.mod.copy_entries(TARGET, SOURCE)
    assert "may not write E2 adj" in str(raised.value) and "refused" not in str(raised.value)
    assert env.state.inserted == []


def test_a_source_of_empty_entries_only_is_copied_without_a_plan(env):
    env.state.lines = []
    out = env.mod.copy_entries(TARGET, SOURCE)
    assert out == {"entries": 2, "lines": 0, "empty_entries": 2}
    assert env.state.plan_calls == []
    assert [e.lines for e in env.state.inserted] == [[], []]
    assert env.state.entry_denial_calls == [("E1", "base"), ("E1", "base")]


def test_a_source_with_no_entries_is_refused(env):
    env.state.entries, env.state.lines = [], []
    with pytest.raises(Invalid) as raised:
        env.mod.copy_entries(TARGET, SOURCE)
    assert "holds no Budget Entry" in str(raised.value)
    assert env.state.plan_calls == [] and env.state.inserted == []
