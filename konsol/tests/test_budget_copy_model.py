"""Copy Entries From a cancelled Budget Cycle: the pure rules (konsol#527).

Deepak Pai, 27 Nov 2026, Q22 c. A forecast source of another round is accepted
(Q1, standing rule). Pure: no frappe.
"""
import unittest

from konsol import budget_copy_model as M


def cycle(name="BC-2", docstatus=2, scenario="BUD", year=2026, **kw):
    return dict(name=name, docstatus=docstatus, scenario_id=scenario, fiscal_year=year, **kw)


TARGET = cycle("BC-1", 0)


class TestSourceProblems(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(M.source_problems(TARGET, cycle()), [])

    def test_missing(self):
        self.assertEqual(M.source_problems(TARGET, None, source_name="BC-9"),
                         ["Budget Cycle BC-9 does not exist."])

    def test_approved(self):
        self.assertEqual(M.source_problems(TARGET, cycle(docstatus=1)),
                         ["Budget Cycle BC-2 is approved: only a cancelled Cycle can be copied from."])

    def test_draft(self):
        self.assertEqual(M.source_problems(TARGET, cycle(docstatus=0)),
                         ["Budget Cycle BC-2 is a draft: only a cancelled Cycle can be copied from."])

    def test_itself(self):
        self.assertEqual(M.source_problems(cycle("BC-2", 2), cycle("BC-2", 2)),
                         ["A Budget Cycle cannot be copied into itself."])

    def test_scenario(self):
        self.assertEqual(M.source_problems(TARGET, cycle(scenario="FC")),
                         ["Budget Cycle BC-2 is of scenario FC, this Cycle is of scenario BUD."])

    def test_year(self):
        self.assertEqual(M.source_problems(TARGET, cycle(year=2025)),
                         ["Budget Cycle BC-2 is of FY2025, this Cycle is of FY2026."])

    def test_forecast_other_round_accepted(self):
        t = cycle("FC-1", 0, "FC", as_of_date="2026-06-30")
        s = cycle("FC-0", 2, "FC", as_of_date="2026-03-31")
        self.assertEqual(M.source_problems(t, s), [])

    def test_several_reported_together(self):
        self.assertEqual(len(M.source_problems(TARGET, cycle(scenario="FC", year=2025))), 2)


def entry(name, entity="E1", layer="Base", period=1, **kw):
    return dict(name=name, data_area_id=entity, layer=layer, fiscal_period=period,
                fiscal_year=2026, scenario="BUD", amount_basis="Period", currency="USD", **kw)


def line(parent, idx, account="4000", debit=0, credit=0, **kw):
    return dict(parent=parent, idx=idx, main_account=account, debit=debit, credit=credit, **kw)


FIXED = ["scenario", "layer", "data_area_id", "fiscal_year", "fiscal_period",
         "main_account", "debit", "credit", "currency"]


class TestCopyTable(unittest.TestCase):
    def test_shape(self):
        rows, skipped = M.copy_table([entry("A")], [line("A", 1, debit=10.5, description="x")], [])
        self.assertEqual(rows[0], FIXED + ["description", "amount_basis"])
        self.assertEqual(rows[1], ["BUD", "Base", "E1", "2026", "1", "4000", "10.5", "0", "USD",
                                   "x", "Period"])
        self.assertEqual(skipped, 0)

    def test_plain_decimals(self):
        rows, _ = M.copy_table([entry("A")], [line("A", 1, debit=1e-7, credit=12345678.9)], [])
        self.assertEqual(rows[1][6], "0.0000001")
        self.assertEqual(rows[1][7], "12345678.9")

    def test_order(self):
        entries = [entry("B", "E2", "Base", 1), entry("A", "E1", "Base", 2),
                   entry("C", "E1", "Base", 1), entry("D", "E1", "Adj", 3)]
        lines = [line("B", 1), line("A", 2, "2"), line("A", 1, "1"), line("C", 1), line("D", 1)]
        rows, _ = M.copy_table(entries, lines, [])
        keys = [(r[2], r[1], r[4]) for r in rows[1:]]
        self.assertEqual(keys, [("E1", "Adj", "3"), ("E1", "Base", "1"), ("E1", "Base", "2"),
                                ("E1", "Base", "2"), ("E2", "Base", "1")])
        self.assertEqual([r[5] for r in rows[3:5]], ["1", "2"])

    def test_period_sorts_numerically(self):
        rows, _ = M.copy_table([entry("A", period=10), entry("B", period=2)],
                               [line("A", 1), line("B", 1)], [])
        self.assertEqual([r[4] for r in rows[1:]], ["2", "10"])

    def test_only_used_dims(self):
        dims = ["dim_a", "dim_b", "dim_c"]
        rows, _ = M.copy_table([entry("A")], [line("A", 1, dim_a="X", dim_b=None),
                                              line("A", 2, dim_a="", dim_c="Z")], dims)
        self.assertEqual([c for c in rows[0] if c.startswith("dim_")], ["dim_a", "dim_c"])
        self.assertEqual(rows[1][-2:], ["X", ""])
        self.assertEqual(rows[2][-2:], ["", "Z"])

    def test_no_as_of_column_by_default(self):
        rows, _ = M.copy_table([entry("A")], [line("A", 1)], [])
        self.assertNotIn("as_of_date", rows[0])

    def test_as_of(self):
        rows, _ = M.copy_table([entry("A")], [line("A", 1), line("A", 2)], [], as_of="2026-06-30")
        self.assertEqual(rows[0][-1], "as_of_date")
        self.assertEqual([r[-1] for r in rows[1:]], ["2026-06-30"] * 2)

    def test_empty_entries_skipped_and_counted(self):
        rows, skipped = M.copy_table([entry("A"), entry("B", period=2)], [line("A", 1)], [])
        self.assertEqual(len(rows), 2)
        self.assertEqual(skipped, 1)

    def test_all_empty(self):
        self.assertEqual(M.copy_table([entry("A")], [], []), ([], 1))


def item(entity="E1", layer="Base", period=1, errors=(), denials=()):
    return dict(entity=entity, layer=layer, fiscal_period=period, errors=list(errors),
                denials=list(denials))


class TestRefusalMessage(unittest.TestCase):
    def test_prefix(self):
        report = {"report": [item(errors=["Account 9 is unknown."])]}
        self.assertEqual(M.refusal_message(report),
                         ("Entity E1, layer Base, period 1: Account 9 is unknown.", False))

    def test_accepts_bare_list(self):
        self.assertEqual(M.refusal_message([item(errors=["x"])])[0],
                         "Entity E1, layer Base, period 1: x")

    def test_ok_items_ignored(self):
        self.assertEqual(M.refusal_message({"report": [item()]}), ("", False))

    def test_denial_wins_and_stands_alone(self):
        report = {"report": [item(errors=["bad", "no access"], denials=["no access"]),
                             item("E2", errors=["worse"])]}
        message, denied = M.refusal_message(report)
        self.assertTrue(denied)
        self.assertEqual(message, "Entity E1, layer Base, period 1: no access")

    def test_no_denial_flag(self):
        self.assertFalse(M.refusal_message({"report": [item(errors=["bad"])]})[1])

    def test_cap(self):
        report = {"report": [item(errors=[f"e{i}" for i in range(25)])]}
        lines = M.refusal_message(report)[0].split("\n")
        self.assertEqual(len(lines), 21)
        self.assertEqual(lines[-1], "and 5 more")

    def test_exactly_cap_has_no_tail(self):
        report = {"report": [item(errors=[f"e{i}" for i in range(20)])]}
        self.assertNotIn("more", M.refusal_message(report)[0])


if __name__ == "__main__":
    unittest.main()
