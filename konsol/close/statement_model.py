"""Statement model, pure: which periods feed each column, the amount per
heading (N48), and the statement itself — sign, columns, CTA, current-year
result, residual (N49) (konsol#305 Wave 4; stories 8.1, D2-4; #305-W4-1 1c,
W4-7 7a).

Imports nothing from frappe or konsol. Loaded by path in
konsol/tests/test_close_statement_model.py, mirroring
konsol/tests/test_fiscal_status_model.py.

Amounts are summed as Decimal (``Decimal(str(amount))``), quantized only
once, at the end — so 0.10 + 0.20 sums to 0.30 exactly, the same convention
as journal_model.py. They are quantized to the reporting currency's minor
unit (``ISO Currency.minor_unit``: 0 for JPY, 2 for USD, 3 for BHD), which
the caller passes in; there is no default (konsol#354, chosen under Deepak
Pai's standing rule of 5 Nov 2026). An undeclared one raises
``STATEMENT_CURRENCY_PRECISION_UNDECLARED``.

``heading_amounts`` (N48) carries no display sign: every amount there stays
a net DEBIT movement or balance. ``statement`` (N49) applies the display
sign:

- Profit and Loss: one section-wide flip (``-net_debit``) — income
  positive, costs negative (the SPA brackets negatives).
- Balance Sheet (#305-W4-2 2a-ii, AMENDED 4 Oct — W4-E3 debit-positive is
  WITHDRAWN): liabilities and equity are POSITIVE too. Each BS heading's
  own side comes from its Main Account ``normal_balance`` (Debit ->
  unflipped; Credit -> flipped); a BS heading with a blank
  ``normal_balance`` is never defaulted — ``statement`` raises, naming every
  such heading (``STATEMENT_HEADING_SIDE_UNDECLARED``).
- The "Unmatched residual" line stays in net-debit (unflipped) terms. That
  is deliberate, not an oversight: with assets displayed unflipped and
  liabilities/equity displayed flipped, ``assets_display - (liabilities +
  equity)_display`` equals the net-debit residual exactly (see the proof in
  ``test_close_statement_model.py``'s balanced fixture), so no second flip
  is needed to keep "assets = liabilities + equity" true after 2a-ii.
"""
import importlib.util as _importlib_util
import os as _os
from decimal import Decimal


def _load_period_name():
    """konsol/close/period_name.py loaded by path (konsol#305 review-w5): the
    one "FY2025 P07" format, reachable even under the host tests' stub
    ``konsol.close`` package."""
    path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "period_name.py")
    spec = _importlib_util.spec_from_file_location("konsol_close_period_name", path)
    module = _importlib_util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.period_name


period_name = _load_period_name()


#: The reporting currency's minor unit is not a whole number of decimal
#: places (konsol#354): refused, never rounded to a guessed 2.
STATEMENT_CURRENCY_PRECISION_UNDECLARED = "statement_currency_precision_undeclared"

#: Main Account ``statement_section`` options (main_account.json).
PL = "Profit and Loss"
BS = "Balance Sheet"
SECTIONS = (PL, BS)

#: The budget's balancing plug: ``adjustment_type`` of the one row per
#: (entity, period) that gold_fully_consolidated_budget writes so a budget
#: with no balancing entry foots (konsolidat; its ``main_account`` is the
#: literal 'UNBALANCED'). Decided konsol#348 S5-Q3 (a): its own bucket and
#: Balance Sheet line, counted in the residual. Actuals rows never carry it.
UNBALANCED = "unbalanced"
#: The plug's literal ``main_account``, whatever the row's adjustment type.
UNBALANCED_ACCOUNT = "UNBALANCED"
#: The literal account the translation difference posts on (not a chart code).
CTA_ACCOUNT = "CTA"


def _dec(amount):
    return Decimal(str(amount))


def places(minor_unit):
    """``minor_unit`` as a number of decimal places, or ``ValueError``
    (prefixed ``STATEMENT_CURRENCY_PRECISION_UNDECLARED``) when it is not a
    whole number >= 0. A bool or a string is not one."""
    if isinstance(minor_unit, bool) or not isinstance(minor_unit, int) or minor_unit < 0:
        raise ValueError(
            "%s: the reporting currency has no Minor Unit (got %r); declare it on "
            "its ISO Currency." % (STATEMENT_CURRENCY_PRECISION_UNDECLARED, minor_unit))
    return minor_unit


def _round(amount, minor_unit):
    return float(amount.quantize(Decimal(1).scaleb(-minor_unit)))


def period_keys(period_rows, key):
    """``{"current", "comparison", "ytd", "cumulative_to"}`` for ``key``.

    ``period_rows`` are ``fiscal_calendar.fiscal_period_rows()`` dicts
    (keys include ``fiscal_year``, ``fiscal_period``, ``period_type``).
    ``key`` is ``(fiscal_year, fiscal_period)``; it must be declared in
    ``period_rows`` or this raises ``ValueError`` naming it.

    - ``comparison``: the previous Regular period in key order (calendar
      order, since ``(fiscal_year, fiscal_period)`` already sorts that
      way). A Regular P1 compares to the previous FY's last Regular
      period (#305-W4-7 7a). ``None`` when no earlier Regular period is
      declared.
    - ``ytd``: the keys of the same FY with key <= ``current``, Opening
      included, the Closing period excluded unless it is ``current``
      itself (otherwise YTD after P13 would always be 0).
    - ``cumulative_to``: ``current`` — the caller's upper bound for a BS
      cumulative balance (every declared row with key <= cumulative_to,
      Opening and Closing included).
    """
    declared = {(row["fiscal_year"], row["fiscal_period"]): row for row in period_rows}
    if key not in declared:
        raise ValueError(f"{key} is not a declared period")

    fiscal_year, fiscal_period = key

    regular_keys = sorted(
        k for k, row in declared.items() if row.get("period_type") == "Regular"
    )
    comparison = None
    for candidate in regular_keys:
        if candidate < key:
            comparison = candidate
        else:
            break

    ytd = []
    for k in sorted(declared):
        if k[0] != fiscal_year or k > key:
            continue
        row = declared[k]
        if row.get("period_type") == "Closing" and k != key:
            continue
        ytd.append(k)

    return {
        "current": key,
        "comparison": comparison,
        "ytd": ytd,
        "cumulative_to": key,
    }


def heading_amounts(rows, accounts, keys, minor_unit):
    """Sum ``rows`` whose key is in ``keys`` into statement buckets.

    ``rows`` are ``{"fiscal_year", "fiscal_period", "main_account",
    "adjustment_type", "amount", "null_rows"}`` (N51's grouped read).
    ``accounts`` is ``{code: {"account_name", "parent_account", "is_group",
    "statement_section", "lft"}}`` of the Published chart, headings
    included. ``keys`` is an iterable of ``(fiscal_year, fiscal_period)``.

    Returns ``{"headings", "no_heading", "not_in_chart", "cta",
    "unbalanced", "pl_total"}``:
      - ``headings``: ``{heading_code: amount}`` — a leaf's heading is its
        ``parent_account``.
      - ``no_heading``: ``{section: amount}`` — a Published leaf with a
        blank ``parent_account`` (live: ``99 NET INCOME``, P&L).
      - ``not_in_chart``: ``{code: amount}`` — a code not in ``accounts``,
        or posted to a heading (``is_group``); CTA and unbalanced rows are
        excluded from this bucket even though their ``main_account`` is the
        literal ``"CTA"`` / ``"UNBALANCED"``, which is never a chart code.
      - ``cta``: the sum of rows with ``adjustment_type == "cta"`` or the
        literal account ``CTA``.
      - ``unbalanced``: the sum of rows with ``adjustment_type ==
        "unbalanced"`` or the literal account ``UNBALANCED`` (the exit layer
        posts its reversal there) — the budget's balancing plug
        (gold_fully_consolidated_budget writes one per entity and period;
        konsol#348 S5-Q3 a). Actuals rows never carry it, so it is 0 there.
      - ``pl_total``: the Profit and Loss section sum (headings +
        no_heading), used by N49 for the current-year result.

    A row with ``null_rows`` truthy, or ``amount is None``, raises
    ``ValueError`` naming the account and period — it is never read as 0.
    No row whose key is in ``keys`` is ever dropped: it lands in exactly
    one bucket (``cta``, ``unbalanced`` and the other buckets are mutually
    exclusive). Amounts are rounded to ``minor_unit`` decimal places
    (``places``).
    """
    minor_unit = places(minor_unit)
    keys = set(keys)

    headings = {}
    no_heading = {}
    not_in_chart = {}
    cta_total = Decimal("0")
    unbalanced_total = Decimal("0")

    for row in rows:
        key = (row["fiscal_year"], row["fiscal_period"])
        if key not in keys:
            continue

        code = row["main_account"]
        if row.get("null_rows"):
            raise ValueError(
                f"{code} {row['fiscal_year']}/{row['fiscal_period']}: "
                "has null rows, amount cannot be read as 0"
            )
        if row["amount"] is None:
            raise ValueError(
                f"{code} {row['fiscal_year']}/{row['fiscal_period']}: "
                "amount is None, cannot be read as 0"
            )
        amount = _dec(row["amount"])

        # konsol#654: the account decides, not the adjustment type. The exit,
        # NCI and disposal journals also post on the literal 'CTA' account.
        if row.get("adjustment_type") == "cta" or code == CTA_ACCOUNT:
            cta_total += amount
            continue
        # The plug's literal account decides too: the exit layer posts its
        # reversal on 'UNBALANCED' as ownership_exit.
        if row.get("adjustment_type") == UNBALANCED or code == UNBALANCED_ACCOUNT:
            unbalanced_total += amount
            continue

        entry = accounts.get(code)
        if entry is None or entry.get("is_group"):
            not_in_chart[code] = not_in_chart.get(code, Decimal("0")) + amount
            continue

        parent = entry.get("parent_account")
        if parent:
            headings[parent] = headings.get(parent, Decimal("0")) + amount
        else:
            section = entry.get("statement_section")
            no_heading[section] = no_heading.get(section, Decimal("0")) + amount

    pl_total = no_heading.get(PL, Decimal("0"))
    for heading, amount in headings.items():
        heading_entry = accounts.get(heading) or {}
        if heading_entry.get("statement_section") == PL:
            pl_total += amount

    return {
        "headings": {k: _round(v, minor_unit) for k, v in headings.items()},
        "no_heading": {k: _round(v, minor_unit) for k, v in no_heading.items()},
        "not_in_chart": {k: _round(v, minor_unit) for k, v in not_in_chart.items()},
        "cta": _round(cta_total, minor_unit),
        "unbalanced": _round(unbalanced_total, minor_unit),
        "pl_total": _round(pl_total, minor_unit),
        # The same totals unrounded, for sums that must be rounded once at
        # the end (the residual): summing the rounded parts above turned up
        # to five half-cents of noise into a red "Unmatched residual".
        "exact": {
            "headings": dict(headings),
            "no_heading": dict(no_heading),
            "not_in_chart": dict(not_in_chart),
            "cta": cta_total,
            "unbalanced": unbalanced_total,
            "pl_total": pl_total,
        },
    }


def heading_order(accounts):
    """``{PL: [codes], BS: [codes]}``: heading codes by ``lft`` (chart
    order, never alphabetical — a heading with no ``statement_section``
    raises ``ValueError`` naming it)."""
    order = {PL: [], BS: []}
    for code, entry in accounts.items():
        if not entry.get("is_group"):
            continue
        section = entry.get("statement_section")
        if section not in SECTIONS:
            raise ValueError(f"{code} has no statement_section")
        order[section].append((entry["lft"], code))

    return {section: [code for _, code in sorted(codes)] for section, codes in order.items()}


# -- the statement (N49) -----------------------------------------------------

#: #305-W4-2 2a-ii, AMENDED 4 Oct. Text given verbatim in the decision.
LEGEND = (
    "Profit and loss: income positive, costs in brackets. "
    "Balance sheet: assets, liabilities and equity positive."
)

#: A BS heading with no declared ``normal_balance`` (Debit/Credit): never a
#: silent default (#305-W4-2 2a-ii).
STATEMENT_HEADING_SIDE_UNDECLARED = "statement_heading_side_undeclared"

NET_RESULT_LABEL = "Net result"
_NO_HEADING_LABEL = "No heading"
_NOT_IN_CHART_LABEL = "Not in the group chart"
#: konsol#348 S5-Q3 (a): the budget's plug, shown as its own line in
#: net-debit terms and counted in the residual, so a budget balance sheet
#: with no balancing entry foots to a residual of 0 and a plug that is wrong
#: still shows as a residual.
UNBALANCED_LABEL = "Unbalanced budget (no balancing entry)"
_RESIDUAL_LABEL = "Unmatched residual"
#: The cent by which separately rounded parts miss the rounded residual:
#: shown as its own line so the breakdown foots, never called unexplained.
ROUNDING_LABEL = "Rounding"
_CTA_INCLUDES_LABEL = "of which currency translation (CTA)"
_RESULT_INCLUDES_LABEL = "of which current-year result"
_CTA_NOT_PLACED = "CTA not placed (declare the CTA account)"
_RESULT_NOT_PLACED = "Current-year result not placed (declare the current-year result account)"


def _period_label(key):
    return period_name(*key)


def _keys_up_to(period_rows, upto):
    """Every declared key <= ``upto`` (Opening and Closing included — the
    tuple order is already calendar order, N48 facts)."""
    return {
        (row["fiscal_year"], row["fiscal_period"])
        for row in period_rows
        if (row["fiscal_year"], row["fiscal_period"]) <= upto
    }


def _any_row_at(rows, keys):
    return any((row["fiscal_year"], row["fiscal_period"]) in keys for row in rows)


def _current_year_result_raw(rows, accounts, period_rows, key, minor_unit, exact=False):
    """The P&L YTD total (net debit, unflipped) at ``key`` — the same FY's
    keys only, never the full BS cumulative history (#305-W4-7 7a).
    ``exact=True`` returns the unrounded Decimal, for the residual."""
    ytd_keys = period_keys(period_rows, key)["ytd"]
    amounts = heading_amounts(rows, accounts, ytd_keys, minor_unit)
    return amounts["exact"]["pl_total"] if exact else amounts["pl_total"]


def _heading_exact(ha_cum, code, mult, with_cta, result, minor_unit):
    """A BS heading's displayed amount: its unrounded total, plus the
    unrounded CTA when the CTA is placed under it, plus the current-year
    result (as displayed) when that is, signed and rounded once."""
    exact = ha_cum["exact"]
    total = exact["headings"].get(code, Decimal("0"))
    if with_cta:
        total += exact["cta"]
    if result is not None:
        total += _dec(result)
    return _round(mult * total, minor_unit)


def _residual_exact(ha_cum, bs_order, result_exact, cta_placed, result_placed):
    """The BS residual, net debit, as an UNROUNDED Decimal (round it once):
    every BS heading, BS rows with no heading, rows not in the chart, the
    budget's unbalanced plug (konsol#348 S5-Q3 a; 0 on actuals), plus the
    CTA and the current-year result when each is placed."""
    exact = ha_cum["exact"]
    total = sum((exact["headings"].get(code, Decimal("0")) for code in bs_order), Decimal("0"))
    total += exact["no_heading"].get(BS, Decimal("0"))
    total += sum(exact["not_in_chart"].values(), Decimal("0"))
    total += exact["unbalanced"]
    if cta_placed:
        total += exact["cta"]
    if result_placed:
        total += result_exact
    return total


def _bs_heading_sides(bs_order, accounts):
    """``{code: +1|-1}`` for every BS heading in ``bs_order``: +1 (shown
    as-is) for ``normal_balance`` Debit, -1 (flipped) for Credit. A blank
    ``normal_balance`` is a setup gap — raises ``ValueError`` naming every
    such heading, never a silent default (#305-W4-2 2a-ii, AMENDED 4 Oct)."""
    sides = {}
    missing = []
    for code in bs_order:
        side = (accounts.get(code) or {}).get("normal_balance")
        if side == "Debit":
            sides[code] = 1
        elif side == "Credit":
            sides[code] = -1
        else:
            missing.append(code)
    if missing:
        raise ValueError(
            "%s: %s have no normal_balance declared; declare Debit or "
            "Credit on each before the balance sheet can show its side."
            % (STATEMENT_HEADING_SIDE_UNDECLARED, ", ".join(missing))
        )
    return sides


def _pl_line(kind, label_or_heading_entry, cur_raw, comp_raw, ytd_raw, is_heading, minor_unit):
    cur = round(-cur_raw, minor_unit)
    comp = round(-comp_raw, minor_unit) if comp_raw is not None else None
    ytd = round(-ytd_raw, minor_unit)
    line = {
        "kind": kind,
        "current": cur,
        "comparison": comp,
        "variance": round(cur - comp, minor_unit) if comp is not None else None,
        "ytd": ytd,
        # Every P&L line (heading, no_heading, net_result) gets the same
        # section-wide -1 flip applied above — declare it on every one of
        # them, not only headings (S8: a consumer must never guess a line's
        # sign from its kind).
        "sign": -1,
    }
    if is_heading:
        line["heading"] = label_or_heading_entry[0]
        line["heading_name"] = label_or_heading_entry[1]
    else:
        line["label"] = label_or_heading_entry
    return line


def statement(rows, accounts, period_rows, key, declared, minor_unit):
    """Both statement sections, ready to show (konsol#305 N49; #305-W4-1
    1c, W4-2 2a-ii AMENDED 4 Oct, W4-3 3a, W4-7 7a).

    ``rows``/``accounts`` are ``heading_amounts``' inputs; ``period_rows``
    and ``key`` are ``period_keys``' inputs; ``accounts`` additionally
    carries ``normal_balance`` on every BS heading (Debit/Credit — a blank
    one raises, see ``_bs_heading_sides``). ``declared`` is N41's
    ``close_policy_model.statement_accounts(...)`` result. ``minor_unit``
    is the reporting currency's ``ISO Currency.minor_unit``: every amount is
    rounded to it (konsol#354); an undeclared one raises (``places``).

    Returns ``{"legend", "periods": {"current", "comparison",
    "comparison_note"}, "sections": [{"section", "lines"}, ...], "gap",
    "minor_unit"}``.
    Nothing here is ever balanced silently: an undeclared CTA/current-year
    result account is placed nowhere (named in the residual's
    ``explained``), a code outside the chart is its own line, and a missing
    comparison period is ``None`` with a note, never 0.
    """
    minor_unit = places(minor_unit)
    periods = period_keys(period_rows, key)
    current, comparison = periods["current"], periods["comparison"]
    order = heading_order(accounts)

    # -- Profit and Loss: this period / comparison / variance / YTD --------
    ha_current = heading_amounts(rows, accounts, {current}, minor_unit)
    comparison_keys = {comparison} if comparison is not None else set()
    has_comparison_row = comparison is not None and _any_row_at(rows, comparison_keys)
    ha_comparison = heading_amounts(rows, accounts, comparison_keys, minor_unit) if has_comparison_row else None
    ha_ytd = heading_amounts(rows, accounts, periods["ytd"], minor_unit)

    if comparison is None:
        comparison_note = "No earlier period declared"
    elif not has_comparison_row:
        comparison_note = "No rows in the warehouse for %s" % _period_label(comparison)
    else:
        comparison_note = None

    pl_lines = []
    for code in order[PL]:
        entry = accounts[code]
        cur_raw = ha_current["headings"].get(code, 0.0)
        comp_raw = ha_comparison["headings"].get(code, 0.0) if ha_comparison else None
        ytd_raw = ha_ytd["headings"].get(code, 0.0)
        pl_lines.append(_pl_line("heading", (code, entry.get("account_name")),
                                  cur_raw, comp_raw, ytd_raw, is_heading=True, minor_unit=minor_unit))

    no_heading_cur = ha_current["no_heading"].get(PL, 0.0)
    no_heading_ytd = ha_ytd["no_heading"].get(PL, 0.0)
    no_heading_comp = ha_comparison["no_heading"].get(PL, 0.0) if ha_comparison else None
    if no_heading_cur or no_heading_ytd or no_heading_comp:
        pl_lines.append(_pl_line("no_heading", _NO_HEADING_LABEL,
                                  no_heading_cur, no_heading_comp, no_heading_ytd,
                                  is_heading=False, minor_unit=minor_unit))

    pl_lines.append(_pl_line(
        "net_result", NET_RESULT_LABEL,
        ha_current["pl_total"],
        ha_comparison["pl_total"] if ha_comparison else None,
        ha_ytd["pl_total"],
        is_heading=False,
        minor_unit=minor_unit,
    ))

    # -- Balance Sheet: cumulative this period / comparison / variance -----
    bs_order = order[BS]
    sides = _bs_heading_sides(bs_order, accounts)

    cum_current_keys = _keys_up_to(period_rows, periods["cumulative_to"])
    ha_cum_current = heading_amounts(rows, accounts, cum_current_keys, minor_unit)

    cum_comparison_keys = _keys_up_to(period_rows, comparison) if comparison is not None else set()
    has_comparison_cum_rows = comparison is not None and _any_row_at(rows, cum_comparison_keys)
    ha_cum_comparison = heading_amounts(rows, accounts, cum_comparison_keys, minor_unit) if has_comparison_cum_rows else None

    cta_cur = ha_cum_current["cta"]
    cta_comp = ha_cum_comparison["cta"] if ha_cum_comparison else None

    result_cur = _current_year_result_raw(rows, accounts, period_rows, current, minor_unit)
    result_comp = (
        _current_year_result_raw(rows, accounts, period_rows, comparison, minor_unit)
        if ha_cum_comparison else None
    )

    cta_account, result_account = declared.get("cta_account"), declared.get("result_account")
    cta_heading = (accounts.get(cta_account) or {}).get("parent_account") if cta_account else None
    result_heading = (accounts.get(result_account) or {}).get("parent_account") if result_account else None

    # BS heading raw totals, restricted to BS codes only — the cumulative
    # key window spans the whole history, so ``ha_cum_current["headings"]``
    # also carries P&L heading totals that must never leak into the BS
    # residual (an engineering call, N49: heading_amounts has no section
    # filter, by design — N48 is shared with the P&L "this period" read).
    bs_raw_cur = {code: ha_cum_current["headings"].get(code, 0.0) for code in bs_order}
    bs_raw_comp = (
        {code: ha_cum_comparison["headings"].get(code, 0.0) for code in bs_order}
        if ha_cum_comparison else None
    )

    bs_lines = []
    for code in bs_order:
        entry = accounts[code]
        mult = sides[code]
        raw_cur = bs_raw_cur[code]
        raw_comp = bs_raw_comp[code] if bs_raw_comp is not None else None
        includes = []
        if code == cta_heading:
            raw_cur += cta_cur
            if raw_comp is not None:
                raw_comp += (cta_comp or 0.0)
            includes.append({
                "kind": "cta", "label": _CTA_INCLUDES_LABEL,
                "current": round(mult * cta_cur, minor_unit),
                "comparison": round(mult * cta_comp, minor_unit) if cta_comp is not None else None,
            })
        if code == result_heading:
            raw_cur += result_cur
            if raw_comp is not None:
                raw_comp += (result_comp or 0.0)
            includes.append({
                "kind": "current_year_result", "label": _RESULT_INCLUDES_LABEL,
                "current": round(mult * result_cur, minor_unit),
                "comparison": round(mult * result_comp, minor_unit) if result_comp is not None else None,
            })
        # The line's own amount, rounded ONCE from the unrounded heading and
        # CTA plus the current-year result as displayed: the same sum
        # drill_model checks its drill against (summing the parts after each
        # was rounded left equity a cent off its drill, live 5 Nov).
        cur = _heading_exact(ha_cum_current, code, mult, code == cta_heading,
                             result_cur if code == result_heading else None, minor_unit)
        comp = (_heading_exact(ha_cum_comparison, code, mult, code == cta_heading,
                               (result_comp or 0.0) if code == result_heading else None, minor_unit)
                if raw_comp is not None else None)
        line = {
            "kind": "heading", "heading": code, "heading_name": entry.get("account_name"),
            "current": cur, "comparison": comp,
            "variance": round(cur - comp, minor_unit) if comp is not None else None,
            "sign": mult,
        }
        if includes:
            line["includes"] = includes
        bs_lines.append(line)

    no_heading_bs_cur = ha_cum_current["no_heading"].get(BS, 0.0)
    no_heading_bs_comp = ha_cum_comparison["no_heading"].get(BS, 0.0) if ha_cum_comparison else None
    if no_heading_bs_cur:
        bs_lines.append({
            "kind": "no_heading", "label": _NO_HEADING_LABEL,
            "current": round(no_heading_bs_cur, minor_unit),
            "comparison": round(no_heading_bs_comp, minor_unit) if no_heading_bs_comp is not None else None,
            "variance": (round(no_heading_bs_cur - no_heading_bs_comp, minor_unit)
                         if no_heading_bs_comp is not None else None),
            # Net-debit terms, unflipped (same convention as the residual,
            # S8) — declared, not merely absent.
            "sign": 1,
        })

    not_in_chart_cur = ha_cum_current["not_in_chart"]
    # ``None`` only when the comparison period itself wasn't loaded; an
    # empty dict (the comparison loaded but had no not-in-chart rows) is a
    # real, loaded zero, never "not loaded" (S8).
    not_in_chart_comp = ha_cum_comparison["not_in_chart"] if ha_cum_comparison else None
    if not_in_chart_cur:
        total_cur = round(sum(not_in_chart_cur.values()), minor_unit)
        total_comp = round(sum(not_in_chart_comp.values()), minor_unit) if not_in_chart_comp is not None else None
        bs_lines.append({
            "kind": "not_in_chart", "label": _NOT_IN_CHART_LABEL,
            "codes": sorted(not_in_chart_cur),
            "current": total_cur, "comparison": total_comp,
            "variance": round(total_cur - total_comp, minor_unit) if total_comp is not None else None,
        })

    # -- the budget's unbalanced plug: its own line, net-debit terms (S5-Q3 a)
    # Shown only when it is non-zero in a loaded period; actuals rows carry
    # no ``unbalanced`` adjustment_type, so their statement has no such line.
    unbalanced_cur = ha_cum_current["unbalanced"]
    unbalanced_comp = ha_cum_comparison["unbalanced"] if ha_cum_comparison else None
    if unbalanced_cur or unbalanced_comp:
        bs_lines.append({
            "kind": UNBALANCED, "label": UNBALANCED_LABEL,
            "current": round(unbalanced_cur, minor_unit),
            "comparison": round(unbalanced_comp, minor_unit) if unbalanced_comp is not None else None,
            "variance": (round(unbalanced_cur - unbalanced_comp, minor_unit)
                         if unbalanced_comp is not None else None),
            # Net-debit terms, unflipped, like the BS no_heading line and the
            # residual it is counted in — declared, not merely absent.
            "sign": 1,
        })

    # -- residual: the sum of the BS lines, net-debit terms, unflipped -----
    # Built from the UNROUNDED totals and rounded once; summing the rounded
    # parts turned rounding noise into a red "Unmatched residual (0.01)".
    result_exact_cur = _current_year_result_raw(rows, accounts, period_rows, current, minor_unit, exact=True)
    residual_exact = _residual_exact(ha_cum_current, bs_order, result_exact_cur,
                                     bool(cta_account), bool(result_account))
    residual_raw = _round(residual_exact, minor_unit)

    explained = []
    explained_exact = Decimal("0")
    if not cta_account:
        explained.append({"label": _CTA_NOT_PLACED, "amount": round(-cta_cur, minor_unit)})
        explained_exact -= ha_cum_current["exact"]["cta"]
    if not result_account:
        explained.append({"label": _RESULT_NOT_PLACED, "amount": round(-result_cur, minor_unit)})
        explained_exact -= result_exact_cur
    if not_in_chart_cur:
        explained.append({"label": _NOT_IN_CHART_LABEL, "amount": round(sum(not_in_chart_cur.values()), minor_unit)})
        explained_exact += sum(ha_cum_current["exact"]["not_in_chart"].values(), Decimal("0"))

    # The comparison residual, same formula, net-debit terms — ``None``
    # only when the comparison period itself wasn't loaded (S8: the
    # residual line carried no comparison at all).
    residual_comp = None
    if bs_raw_comp is not None:
        residual_comp = _round(_residual_exact(
            ha_cum_comparison, bs_order,
            _current_year_result_raw(rows, accounts, period_rows, comparison, minor_unit, exact=True),
            bool(cta_account), bool(result_account)), minor_unit)

    residual_line = {
        "kind": "residual", "label": _RESIDUAL_LABEL,
        "current": residual_raw, "comparison": residual_comp,
    }
    if residual_raw:
        residual_line["explained"] = explained
        residual_line["unexplained"] = _round(residual_exact - explained_exact, minor_unit)
        rounding = round(residual_raw - sum(e["amount"] for e in explained)
                         - residual_line["unexplained"], minor_unit)
        if rounding:
            explained.append({"label": ROUNDING_LABEL, "amount": rounding})
    bs_lines.append(residual_line)

    return {
        "legend": LEGEND,
        "periods": {"current": current, "comparison": comparison, "comparison_note": comparison_note},
        "sections": [
            {"section": PL, "lines": pl_lines},
            {"section": BS, "lines": bs_lines},
        ],
        "gap": declared.get("gap"),
        "minor_unit": minor_unit,
    }
