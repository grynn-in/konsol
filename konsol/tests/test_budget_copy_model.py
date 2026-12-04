"""Copy Entries From a cancelled Budget Cycle: the pure rules (konsol#527).

Deepak Pai, 27 Nov 2026, Q22 c. A forecast source of another round is accepted
(Q1, standing rule). Pure: no frappe.
"""
from konsol import budget_copy_model as M


def assert_eq(got, want):
    assert got == want, (got, want)


def cycle(name="BC-2", docstatus=2, scenario="BUD", year=2026, **kw):
    return dict(name=name, docstatus=docstatus, scenario_id=scenario, fiscal_year=year, **kw)


TARGET = cycle("BC-1", 0)


def test_valid():
    assert_eq(M.source_problems(TARGET, cycle()), [])

def test_missing():
    assert_eq(M.source_problems(TARGET, None, source_name="BC-9"),
                     ["Budget Cycle BC-9 does not exist."])

def test_approved():
    assert_eq(M.source_problems(TARGET, cycle(docstatus=1)),
                     ["Budget Cycle BC-2 is approved: only a cancelled Cycle can be copied from."])

def test_draft():
    assert_eq(M.source_problems(TARGET, cycle(docstatus=0)),
                     ["Budget Cycle BC-2 is a draft: only a cancelled Cycle can be copied from."])

def test_itself():
    assert_eq(M.source_problems(cycle("BC-2", 2), cycle("BC-2", 2)),
                     ["A Budget Cycle cannot be copied into itself."])

def test_itself_as_draft():
    # The real case: the target is always a draft, so the self check must come
    # before the "only a cancelled Cycle" check (live test 5 Dec 2026).
    assert_eq(M.source_problems(cycle("BC-1", 0), cycle("BC-1", 0)),
                     ["A Budget Cycle cannot be copied into itself."])

def test_scenario():
    assert_eq(M.source_problems(TARGET, cycle(scenario="FC")),
                     ["Budget Cycle BC-2 is of scenario FC, this Cycle is of scenario BUD."])

def test_year():
    assert_eq(M.source_problems(TARGET, cycle(year=2025)),
                     ["Budget Cycle BC-2 is of FY2025, this Cycle is of FY2026."])

def test_forecast_other_round_accepted():
    t = cycle("FC-1", 0, "FC", as_of_date="2026-06-30")
    s = cycle("FC-0", 2, "FC", as_of_date="2026-03-31")
    assert_eq(M.source_problems(t, s), [])

def test_several_reported_together():
    assert_eq(len(M.source_problems(TARGET, cycle(scenario="FC", year=2025))), 2)


def entry(name, entity="E1", layer="Base", period=1, **kw):
    return dict(name=name, data_area_id=entity, layer=layer, fiscal_period=period,
                fiscal_year=2026, scenario="BUD", amount_basis="Period", currency="USD", **kw)


def line(parent, idx, account="4000", debit=0, credit=0, **kw):
    return dict(parent=parent, idx=idx, main_account=account, debit=debit, credit=credit, **kw)


FIXED = ["scenario", "layer", "data_area_id", "fiscal_year", "fiscal_period",
         "main_account", "debit", "credit", "currency"]


def test_shape():
    rows, empty = M.copy_table([entry("A")], [line("A", 1, debit=10.5, description="x")], [])
    assert_eq(rows[0], FIXED + ["description", "amount_basis"])
    assert_eq(rows[1], ["BUD", "Base", "E1", "2026", "1", "4000", "10.5", "0.0", "USD",
                               "x", "Period"])
    assert_eq(empty, [])

def test_plain_decimals():
    rows, _ = M.copy_table([entry("A")], [line("A", 1, debit=1e-7, credit=12345678.9)], [])
    assert_eq(rows[1][6], "0.0000001")
    assert_eq(rows[1][7], "12345678.9")

def test_order():
    entries = [entry("B", "E2", "Base", 1), entry("A", "E1", "Base", 2),
               entry("C", "E1", "Base", 1), entry("D", "E1", "Adj", 3)]
    lines = [line("B", 1), line("A", 2, "2"), line("A", 1, "1"), line("C", 1), line("D", 1)]
    rows, _ = M.copy_table(entries, lines, [])
    keys = [(r[2], r[1], r[4]) for r in rows[1:]]
    assert_eq(keys, [("E1", "Adj", "3"), ("E1", "Base", "1"), ("E1", "Base", "2"),
                            ("E1", "Base", "2"), ("E2", "Base", "1")])
    assert_eq([r[5] for r in rows[3:5]], ["1", "2"])

def test_period_sorts_numerically():
    rows, _ = M.copy_table([entry("A", period=10), entry("B", period=2)],
                           [line("A", 1), line("B", 1)], [])
    assert_eq([r[4] for r in rows[1:]], ["2", "10"])

def test_only_used_dims():
    dims = ["dim_a", "dim_b", "dim_c"]
    rows, _ = M.copy_table([entry("A")], [line("A", 1, dim_a="X", dim_b=None),
                                          line("A", 2, dim_a="", dim_c="Z")], dims)
    assert_eq([c for c in rows[0] if c.startswith("dim_")], ["dim_a", "dim_c"])
    assert_eq(rows[1][-2:], ["X", ""])
    assert_eq(rows[2][-2:], ["", "Z"])

def test_no_as_of_column_by_default():
    rows, _ = M.copy_table([entry("A")], [line("A", 1)], [])
    assert "as_of_date" not in rows[0]

def test_as_of():
    rows, _ = M.copy_table([entry("A")], [line("A", 1), line("A", 2)], [], as_of="2026-06-30")
    assert_eq(rows[0][-1], "as_of_date")
    assert_eq([r[-1] for r in rows[1:]], ["2026-06-30"] * 2)

def test_shape_returns_no_empty_entries():
    assert_eq(M.copy_table([entry("A")], [line("A", 1)], [])[1], [])

def test_an_empty_middle_period_is_returned_not_dropped():
    # konsol#527 review: a Year-to-date slice states periods 1..max, and an
    # entry with no lines states its period. The copy is faithful: the empty
    # entry is handed back for the writer to copy too.
    a, b, c = entry("A", period=1), entry("B", period=2), entry("C", period=3)
    rows, empty = M.copy_table([c, b, a], [line("A", 1), line("C", 1)], [])
    assert_eq([r[4] for r in rows[1:]], ["1", "3"])
    assert_eq(empty, [b])

def test_an_empty_last_period_is_returned():
    a, b = entry("A", period=1), entry("B", period=2)
    rows, empty = M.copy_table([a, b], [line("A", 1)], [])
    assert_eq(len(rows), 2)
    assert_eq(empty, [b])

def test_empty_entries_are_in_key_order():
    entries = [entry("B", "E2", period=1), entry("A", "E1", period=10), entry("C", "E1", period=2)]
    assert_eq([e["name"] for e in M.copy_table(entries, [], [])[1]], ["C", "A", "B"])

def test_all_empty():
    a = entry("A")
    assert_eq(M.copy_table([a], [], []), ([], [a]))


def item(entity="E1", layer="Base", period=1, errors=(), denials=()):
    return dict(entity=entity, layer=layer, fiscal_period=period, errors=list(errors),
                denials=list(denials))


def test_prefix():
    report = {"report": [item(errors=["Account 9 is unknown."])]}
    assert_eq(M.refusal_message(report),
                     ("Entity E1, layer Base, period 1: Account 9 is unknown.", False))

def test_accepts_bare_list():
    assert_eq(M.refusal_message([item(errors=["x"])])[0],
                     "Entity E1, layer Base, period 1: x")

def test_ok_items_ignored():
    assert_eq(M.refusal_message({"report": [item()]}), ("", False))

def test_denial_wins_and_stands_alone():
    report = {"report": [item(errors=["bad", "no access"], denials=["no access"]),
                         item("E2", errors=["worse"])]}
    message, denied = M.refusal_message(report)
    assert denied
    assert_eq(message, "Entity E1, layer Base, period 1: no access")

def test_repeated_message_listed_once():
    # Live test 5 Dec 2026: a denial for an entry with 2 lines was listed twice.
    report = {"report": [item(denials=["no access", "no access"]),
                         item(denials=["no access"]),
                         item("E2", denials=["no access"])]}
    assert_eq(M.refusal_message(report)[0],
              "Entity E1, layer Base, period 1: no access\nEntity E2, layer Base, period 1: no access")

def test_no_denial_flag():
    assert not M.refusal_message({"report": [item(errors=["bad"])]})[1]

def test_cap():
    report = {"report": [item(errors=[f"e{i}" for i in range(25)])]}
    lines = M.refusal_message(report)[0].split("\n")
    assert_eq(len(lines), 21)
    assert_eq(lines[-1], "and 5 more")

def test_exactly_cap_has_no_tail():
    report = {"report": [item(errors=[f"e{i}" for i in range(20)])]}
    assert "more" not in M.refusal_message(report)[0]


# ── review 3: copy_table's output read by the real split_table ─────────────
# test_budget_copy's plan stub zips the header itself and takes any column;
# this reads the real table through the real budget file contract.


def _declared(name):
    return {"dimension_name": name, "status": "Published", "in_budget": 1, "in_trial_balance": 0}


def test_the_table_reads_through_the_real_split_table():
    from decimal import Decimal

    from konsol import budget_bulk_model as B

    ytd = "Year-to-date movement"
    entries = [entry("A", period=1), entry("B", period=2)]
    for e in entries:
        e.update(scenario="FC", amount_basis=ytd)
    lines = [line("A", 1, "4000", debit=1234.5, description="Rent", dim_project="P1"),
             line("A", 2, "5000", credit=0.1),
             line("B", 1, "4000", debit=2469.0, dim_project="P2")]
    rows, empty = M.copy_table(entries, lines, ["dim_project", "dim_region"], as_of="2026-06-30")
    assert_eq(empty, [])
    groups = B.split_table(rows, [_declared("dim_project")])
    assert_eq(list(groups), [("FC", 2026, "E1", "Base", 1), ("FC", 2026, "E1", "Base", 2)])
    p1, p2 = groups.values()
    a, b = p1
    assert_eq((a["main_account"], a["debit"], a["credit"]), ("4000", Decimal("1234.5"), Decimal("0")))
    assert_eq((b["main_account"], b["debit"], b["credit"]), ("5000", Decimal("0"), Decimal("0.1")))
    assert all(isinstance(r[k], Decimal) for r in (a, b, p2[0]) for k in ("debit", "credit"))
    assert_eq((a["description"], b["description"]), ("Rent", ""))
    assert_eq((a["dim_project"], b["dim_project"], p2[0]["dim_project"]), ("P1", "", "P2"))
    assert "dim_region" not in a, "an unused dimension is no column"
    for row in (a, b, p2[0]):
        assert_eq((row["amount_basis"], row["as_of_date"], row["currency"]), (ytd, "2026-06-30", "USD"))
    assert_eq(B.group_as_of(p1), ("2026-06-30", None))
    assert_eq(B.group_basis(p2), ytd)

