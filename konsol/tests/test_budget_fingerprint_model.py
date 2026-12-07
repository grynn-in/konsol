"""S4 K7 (konsol#348, BUD-11-3): the fingerprint of a Budget Cycle's approved
INPUTS, so an input changed after Approve reads as a mismatch (K8, S4-Q5 a).

``konsol/epm/budget_fingerprint_model.py`` is pure (no frappe, no ClickHouse):
loaded by path like ``konsol/close/fingerprint_model.py``, whose style it
follows. It hashes what the Cycle approved, never the translated numbers (a
Cycle on actual rates would otherwise void every month):

- the approved Constant Rate Sheet of the Cycle's year: its name and its
  rows (konsol#592 D2, Deepak Pai, 22 Nov 2026, replacing BUD-3's Rate Set);
- its Budget Annual Input rows (grain, layer, currency, amount, profile);
- its Budget Entry Lines (grain, debit, credit, basis);
- the Spread Profile weights the annual rows use (an unused profile is not
  an input);
- the approved Historical Equity Rates of the CONSTANT set.

Order-independent (the per-row hashes are summed mod 2**256, never XORed);
changing one amount, one rate or one weight changes it; amounts are
normalised to their stored scale, so 100, 100.0 and "100.00" are one number.
"""
import importlib.util
import os
from decimal import Decimal

import pytest

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_PY = os.path.join(APP_DIR, "epm", "budget_fingerprint_model.py")

_spec = importlib.util.spec_from_file_location("budget_fingerprint_model_under_test", MODEL_PY)
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)


def _annual(account="4000", amount=1200, profile="EVEN", entity="ZZNL", layer="base", currency="EUR", **dims):
    return {"data_area_id": entity, "main_account": account, "layer": layer, "currency": currency,
            "annual_amount": amount, "spread_profile_id": profile, **dims}


def _line(account="5000", debit=100, credit=0, fp=1, entity="ZZNL", layer="base", currency="EUR",
          basis="movement", **dims):
    return {"data_area_id": entity, "fiscal_year": 2027, "fiscal_period": fp, "main_account": account,
            "layer": layer, "currency": currency, "amount_basis": basis, "debit": debit, "credit": credit,
            **dims}


def _weight(fp, weight, profile="EVEN"):
    return {"profile_id": profile, "fiscal_period": fp, "weight": weight}


def _row(rate="1.08", per=1, frm="EUR", to="USD"):
    return {"from_currency": frm, "to_currency": to, "rate": rate, "quoted_per": per}


def _sheet(name="RS-C-2027", rows=None, supersedes=None):
    return {"name": name, "supersedes": supersedes,
            "rows": [_row(), _row(rate="1.30", frm="GBP")] if rows is None else rows}


def _her(rate="1.05", date="2024-01-01", account="3000", entity="ZZNL", group="ZZGRP", to="USD"):
    return {"consolidation_group": group, "data_area_id": entity, "main_account": account,
            "rate_date": date, "to_currency": to, "historical_rate": rate}


def _link(entity="ZZNL", owner_entity="", owner_group="ZZGRP", group="ZZGRP", pct=80, method="full",
          start="2024-01-01", end="9999-12-31", disposal=0, disposal_date="9999-12-31", **over):
    return {"consolidation_group": group, "data_area_id": entity, "owner_group": owner_group,
            "owner_data_area_id": owner_entity, "ownership_pct": pct, "consolidation_method": method,
            "effective_date": start, "end_date": end, "acquisition_date": "2024-01-01",
            "is_first_acquisition": 1, "is_disposal": disposal, "disposal_date": disposal_date,
            "supersedes": "", "superseded_end_date": None, **over}


def _inputs(**over):
    base = dict(
        rate_sheets=[_sheet()],
        annual_inputs=[_annual(), _annual(account="4100", amount=600, profile="SEASONAL")],
        entry_lines=[_line(), _line(fp=2, debit=0, credit=50), _line(account="5100", debit=20)],
        weights=[_weight(p, 1 / 12) for p in range(1, 13)] + [_weight(1, 0.5, "SEASONAL"), _weight(7, 0.5, "SEASONAL")]
        + [_weight(1, 1.0, "UNUSED")],
        historical_rates=[_her(), _her(date="2025-06-30", rate="1.07")],
        ownership_links=[_link(), _link(entity="ZZUS", pct=100)],
        dimensions=(),
    )
    base.update(over)
    return base


def _fp(**over):
    return M.input_fingerprint(**_inputs(**over))


def test_identical_inputs_give_the_same_fingerprint_in_any_order():
    a = _fp()
    rev = {k: (list(reversed(v)) if isinstance(v, list) else v) for k, v in _inputs().items()}
    assert a == M.input_fingerprint(**rev)
    assert a.startswith(M.VERSION + ":") and len(a) == len(M.VERSION) + 1 + 64


def test_one_annual_amount_changes_it():
    changed = _inputs()["annual_inputs"]
    changed[0] = dict(changed[0], annual_amount=1200.01)
    assert _fp(annual_inputs=changed) != _fp()


def test_one_entry_line_amount_changes_it():
    lines = _inputs()["entry_lines"]
    lines[2] = dict(lines[2], debit=20.0001)
    assert _fp(entry_lines=lines) != _fp()
    lines = _inputs()["entry_lines"]
    lines[1] = dict(lines[1], credit=51)
    assert _fp(entry_lines=lines) != _fp()


def test_one_sheet_rate_changes_it_and_so_does_its_unit():
    rows = _sheet()["rows"]
    rows[0] = dict(rows[0], rate="1.080001")
    assert _fp(rate_sheets=[_sheet(rows=rows)]) != _fp()
    rows = _sheet()["rows"]
    rows[0] = dict(rows[0], quoted_per=100)
    assert _fp(rate_sheets=[_sheet(rows=rows)]) != _fp()


def test_a_superseding_constant_sheet_changes_it_even_with_the_same_rates():
    """konsol#592: a correction RS-C-2027-2 supersedes RS-C-2027. Its name and
    the sheet it supersedes are hashed with its rows, so the stamp reads stale
    once the approved sheet is replaced, whatever its rates."""
    assert _fp(rate_sheets=[_sheet(name="RS-C-2027-2", supersedes="RS-C-2027")]) != _fp()


def test_no_constant_sheet_differs_from_one():
    assert _fp(rate_sheets=[]) != _fp()


def test_one_historical_rate_changes_it():
    hers = _inputs()["historical_rates"]
    hers[1] = dict(hers[1], historical_rate="1.070001")
    assert _fp(historical_rates=hers) != _fp()
    hers = _inputs()["historical_rates"] + [_her(date="2026-01-01", rate="1.02")]
    assert _fp(historical_rates=hers) != _fp()


def test_one_used_weight_changes_it_and_an_unused_profiles_weight_does_not():
    weights = _inputs()["weights"]
    weights[0] = dict(weights[0], weight=0.09)
    assert _fp(weights=weights) != _fp()
    weights = _inputs()["weights"]
    weights[-1] = dict(weights[-1], weight=0.25)  # UNUSED: no annual row names it
    assert _fp(weights=weights) == _fp()
    assert _fp(weights=weights[:-1]) == _fp()


def test_there_is_no_rate_set_argument_any_more():
    import inspect

    params = inspect.signature(M.input_fingerprint).parameters
    assert "rate_set" not in params and "exchange_rates" not in params
    assert "rate_sheets" in params


def test_adding_or_removing_a_row_changes_it():
    assert _fp(annual_inputs=_inputs()["annual_inputs"][:1]) != _fp()
    assert _fp(entry_lines=_inputs()["entry_lines"] + [_line(account="5200", debit=1)]) != _fp()
    assert _fp(rate_sheets=[_sheet(rows=_sheet()["rows"][:1])]) != _fp()


def test_a_grain_change_changes_it_even_with_the_same_amounts():
    lines = _inputs()["entry_lines"]
    lines[0] = dict(lines[0], fiscal_period=3)
    assert _fp(entry_lines=lines) != _fp()
    annual = _inputs()["annual_inputs"]
    annual[0] = dict(annual[0], spread_profile_id="SEASONAL")
    assert _fp(annual_inputs=annual) != _fp()
    annual = _inputs()["annual_inputs"]
    annual[0] = dict(annual[0], layer="adjustment")
    assert _fp(annual_inputs=annual) != _fp()


def test_a_declared_dimension_value_is_part_of_the_grain():
    with_dim = _inputs(dimensions=("dim_cost_center",))
    with_dim["annual_inputs"] = [dict(r, dim_cost_center="CC1") for r in with_dim["annual_inputs"]]
    with_dim["entry_lines"] = [dict(r, dim_cost_center="CC1") for r in with_dim["entry_lines"]]
    a = M.input_fingerprint(**with_dim)
    moved = dict(with_dim)
    moved["entry_lines"] = [dict(with_dim["entry_lines"][0], dim_cost_center="CC2")] + with_dim["entry_lines"][1:]
    assert M.input_fingerprint(**moved) != a
    # an undeclared dim_* key on a row is not read: the site's declaration decides
    undeclared = dict(with_dim, dimensions=())
    assert M.input_fingerprint(**undeclared) == M.input_fingerprint(**dict(_inputs()))


def test_numbers_are_compared_at_their_stored_scale():
    annual = _inputs()["annual_inputs"]
    annual[0] = dict(annual[0], annual_amount="1200.00")
    assert _fp(annual_inputs=annual) == _fp()
    annual[0] = dict(annual[0], annual_amount=Decimal("1200.004"))  # Decimal(18,2): rounds to 1200.00
    assert _fp(annual_inputs=annual) == _fp()
    lines = _inputs()["entry_lines"]
    lines[0] = dict(lines[0], debit=Decimal("100.0000"))
    assert _fp(entry_lines=lines) == _fp()
    rows = _sheet()["rows"]
    rows[0] = dict(rows[0], rate=Decimal("1.080000000"))
    assert _fp(rate_sheets=[_sheet(rows=rows)]) == _fp()


def test_two_lines_of_one_grain_are_the_one_number_they_sum_to():
    """Entry lines aggregate per grain, as the warehouse sums them: a line split
    in two is the same budget, two lines trading amounts is not."""
    lines = _inputs()["entry_lines"]
    first = lines.pop(0)
    lines += [dict(first, debit=60), dict(first, debit=40)]
    assert _fp(entry_lines=lines) == _fp()
    a = [_line(account="5000", debit=10), _line(account="5100", debit=20)]
    b = [_line(account="5000", debit=20), _line(account="5100", debit=10)]
    assert _fp(entry_lines=a) != _fp(entry_lines=b)


def test_a_null_amount_raises_naming_the_row():
    annual = _inputs()["annual_inputs"]
    annual[0] = dict(annual[0], annual_amount=None)
    with pytest.raises(ValueError) as info:
        _fp(annual_inputs=annual)
    assert "NULL" in str(info.value) and "4000" in str(info.value)
    rows = _sheet()["rows"]
    rows[0] = dict(rows[0], rate=None)
    with pytest.raises(ValueError):
        _fp(rate_sheets=[_sheet(rows=rows)])


def test_no_inputs_is_still_a_fingerprint_and_the_recipe_is_v5():
    empty = M.input_fingerprint([], [], [], [], [], [])
    assert empty.startswith(M.VERSION + ":")
    assert empty != M.input_fingerprint([_sheet(rows=[])], [], [], [], [], [])
    assert empty != _fp()
    # v3: the Constant sheet replaced the Rate Set (konsol#592); every v2 stamp reads stale
    # v4: the group root's budget policy (konsol#552 K6); v5: retained-interest inputs (konsol#660 T8)
    assert M.VERSION == "v5"


def test_the_model_is_pure_and_sums_not_xors():
    with open(MODEL_PY) as f:
        source = f.read()
    assert "import frappe" not in source and "clickhouse" not in source.lower()
    assert " ^ " not in source and "^=" not in source, "sum the per-row hashes, never XOR them"


# ---- ownership (konsol#552, Deepak Pai, 18 Nov 2026) ---------------------------------

def test_an_added_ownership_link_of_a_cycle_entity_changes_it():
    links = _inputs()["ownership_links"] + [_link(entity="ZZNL", pct=10, start="2026-01-01")]
    assert _fp(ownership_links=links) != _fp()
    assert _fp(ownership_links=[]) != _fp()


def test_a_changed_end_date_changes_it():
    links = _inputs()["ownership_links"]
    links[0] = dict(links[0], end_date="2027-06-30")
    assert _fp(ownership_links=links) != _fp()


def test_a_disposal_percentage_or_method_change_changes_it():
    for change in ({"is_disposal": 1, "disposal_date": "2027-03-31"}, {"ownership_pct": 79.99},
                   {"consolidation_method": "equity"}):
        links = _inputs()["ownership_links"]
        links[0] = dict(links[0], **change)
        assert _fp(ownership_links=links) != _fp(), change


def test_link_order_does_not_change_it_and_pct_scale_is_normalised():
    links = _inputs()["ownership_links"]
    assert _fp(ownership_links=list(reversed(links))) == _fp()
    links[0] = dict(links[0], ownership_pct="80.00")
    assert _fp(ownership_links=links) == _fp()


def test_a_link_of_an_entity_outside_the_cycle_changes_it_too():
    """Every approved link counts. If ZZHOLD owns a Cycle entity but has no budget
    rows itself, ZZHOLD's exit changes only ZZHOLD's link. That exit must still
    make the stamp stale (#552 review). The rule is conservative: any ownership
    change marks every approved Cycle stale."""
    links = _inputs()["ownership_links"] + [_link(entity="ZZXX", pct=5)]
    assert _fp(ownership_links=links) != _fp()


def test_a_link_whose_owner_is_a_cycle_entity_counts():
    links = _inputs()["ownership_links"] + [_link(entity="ZZXX", owner_entity="ZZNL", owner_group="")]
    assert _fp(ownership_links=links) != _fp()


# ---- the group root's budget policy (konsol#552 K6, 5 Dec 2026, Q6 a) -----------------

def _root(**over):
    return {"consolidation_group": "ZZGRP", "budget_exit_treatment": "Follow ownership",
            "partial_period_treatment": "Pro-rate by days", "exit_gain_loss_account": "8100",
            "disposal_gain_loss_account": "8300", "nci_account": "3500",
            "retained_interest_account": "3600", **over}


@pytest.mark.parametrize("field,new", [("budget_exit_treatment", "As approved"),
                                       ("partial_period_treatment", "Whole period"),
                                       ("exit_gain_loss_account", "8200"),
                                       ("disposal_gain_loss_account", "8400"),
                                       ("nci_account", "3600"),
                                       ("retained_interest_account", "3700")])
def test_each_policy_field_of_the_group_root_changes_it(field, new):
    base = _fp(group_policy=[_root()])
    assert base != _fp(group_policy=[_root(**{field: new})])
    assert base != _fp(group_policy=[_root(**{field: ""})]), "an emptied field is a change too"


def test_an_unrelated_group_field_does_not_change_it():
    base = _fp(group_policy=[_root()])
    assert base == _fp(group_policy=[_root(entity_name="Renamed", reporting_currency="GBP",
                                          goodwill_method="Full")])


def test_the_policy_is_in_the_fingerprint_at_all():
    assert _fp(group_policy=[_root()]) != _fp(group_policy=[])


def test_a_second_root_and_the_row_order():
    a, b = _root(), _root(consolidation_group="ZZOTHER")
    assert _fp(group_policy=[a, b]) == _fp(group_policy=[b, a])
    assert _fp(group_policy=[a, b]) != _fp(group_policy=[a])


# ---- round 2: an all-blank root contributes nothing; the shared predicate ----------------

def test_a_root_with_every_policy_field_blank_changes_nothing():
    blank = {"consolidation_group": "ZZSUB", **{f: "" for f in M.POLICY_FIELDS}}
    assert _fp(group_policy=[_root(), blank]) == _fp(group_policy=[_root()])
    assert _fp(group_policy=[blank]) == _fp(group_policy=[])


def test_the_policy_root_rule_is_a_blank_entity_whatever_is_group_says():
    assert M.is_policy_root({"data_area_id": ""}) and M.is_policy_root({"data_area_id": None})
    assert M.is_policy_root({"data_area_id": "", "is_group": 0})
    assert not M.is_policy_root({"data_area_id": "ZZ01", "is_group": 1})


def test_has_policy_is_any_non_blank_field():
    assert not M.has_policy({})
    assert not M.has_policy({f: "" for f in M.POLICY_FIELDS})
    assert M.has_policy({"nci_account": "3500"})


def test_the_policy_field_labels_are_listed_from_the_fields():
    assert set(M.POLICY_LABELS) == set(M.POLICY_FIELDS)
    text = M.policy_field_list()
    assert all(M.POLICY_LABELS[f].lower() in text.lower() for f in M.POLICY_FIELDS)


# ---- konsol#660 T8, recipe v5: retained-interest inputs ------------------------------
# Q4 (a) of the HMD on konsol#660, built under the standing rule, not chosen by
# the product owner.

def _disposal(**over):
    return {"name": "BD-0001", "consolidation_group": "ZZGRP", "disposed_entity": "ZZNL",
            "disposal_date": "2027-03-31", "retained_interest_pct": 30,
            "retained_interest_fair_value": 360, "retained_interest_currency": "USD",
            "retained_interest_method": "equity", **over}


@pytest.mark.parametrize("field,new", [("retained_interest_pct", 25),
                                       ("retained_interest_fair_value", 361),
                                       ("retained_interest_currency", "EUR"),
                                       ("retained_interest_method", "none")])
def test_each_retained_interest_field_of_a_business_disposal_changes_it(field, new):
    base = _fp(business_disposals=[_disposal()])
    assert base != _fp(business_disposals=[_disposal(**{field: new})])
    assert base != _fp(business_disposals=[])


def test_only_the_retained_fair_value_changing_changes_it():
    assert _fp(business_disposals=[_disposal(retained_interest_fair_value="360.00")]) == \
        _fp(business_disposals=[_disposal(retained_interest_fair_value=360)])
    assert _fp(business_disposals=[_disposal(retained_interest_fair_value=360.01)]) != \
        _fp(business_disposals=[_disposal()])
    # a 3-decimal currency (KWD, BHD) moves the stake by 0.001: hashed at the journal precision, 4 places (#353 C)
    assert _fp(business_disposals=[_disposal(retained_interest_fair_value=360.001)]) != \
        _fp(business_disposals=[_disposal()])


def test_only_the_retained_interest_account_changing_changes_it():
    assert _fp(group_policy=[_root(retained_interest_account="3700")]) != _fp(group_policy=[_root()])


def test_retained_interest_account_is_a_policy_field():
    assert "retained_interest_account" in M.POLICY_FIELDS
    assert "retained_interest_account" in M.POLICY_LABELS


def test_business_disposal_order_does_not_change_it():
    a, b = _disposal(), _disposal(name="BD-0002", disposed_entity="ZZUS")
    assert _fp(business_disposals=[a, b]) == _fp(business_disposals=[b, a])
