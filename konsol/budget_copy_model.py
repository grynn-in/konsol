"""Copy Entries From a cancelled Budget Cycle: the pure rules (konsol#527).

Deepak Pai, 27 Nov 2026, Q22 c. A forecast source of another round (a different
as_of_date) is accepted: Q1, standing rule. Pure: no frappe, so the host tests
run it directly. The writer reads the source's Budget Entries, builds the table
here and hands it to budget_intake.plan, which judges it as any upload.
"""
from decimal import Decimal

#: Messages listed before the rest are counted.
CAP = 20

_FIXED = ["scenario", "layer", "data_area_id", "fiscal_year", "fiscal_period",
          "main_account", "debit", "credit", "currency"]
_STATE = {0: "a draft", 1: "approved"}


def source_problems(target, source, source_name=None):
    """Why `source` cannot be copied into `target`; [] when it can.

    Each is a dict {name, docstatus, scenario_id, fiscal_year}; `source` is
    None when not found, then `source_name` (what was asked for) is named.
    """
    if source is None:
        return [f"Budget Cycle {source_name} does not exist."]
    name = source["name"]
    # Before the state check: the target is always a draft, so a self-copy
    # would otherwise read as "is a draft" (live test, 5 Dec 2026).
    if name == target["name"]:
        return ["A Budget Cycle cannot be copied into itself."]
    if source["docstatus"] != 2:
        state = _STATE.get(source["docstatus"], "not cancelled")
        return [f"Budget Cycle {name} is {state}: only a cancelled Cycle can be copied from."]
    problems = []
    if source["scenario_id"] != target["scenario_id"]:
        problems.append(f"Budget Cycle {name} is of scenario {source['scenario_id']}, "
                        f"this Cycle is of scenario {target['scenario_id']}.")
    if source["fiscal_year"] != target["fiscal_year"]:
        problems.append(f"Budget Cycle {name} is of FY{source['fiscal_year']}, "
                        f"this Cycle is of FY{target['fiscal_year']}.")
    return problems


def _amount(value):
    """Plain decimal notation, as budget_entry._amount writes it."""
    return format(Decimal(repr(float(value or 0))), "f")


def copy_table(entries, lines, dims, as_of=None):
    """The source's entries as a budget table for budget_intake.plan.

    `entries`: dicts {name, data_area_id, layer, fiscal_period, fiscal_year,
    scenario, amount_basis, currency} (Budget Entry header fields). `lines`:
    dicts {parent (the entry's name), idx, main_account, debit, credit,
    description, <dim_*>}. `dims`: the dimension column names in column order.

    Returns (rows, empty). rows[0] is the header: the fixed intake
    columns, description and amount_basis when any line/entry has one, the
    dim_* columns at least one line uses, and as_of_date when `as_of` is
    given (its value on every row). Then one row per line, ordered by (entity,
    layer, period, idx); rows is [] when no entry has a line.

    `empty` are the entries with no lines, in the same (entity, layer,
    period) order. A table has no row for them, so the writer copies them
    itself: an empty entry states its period, and a Year-to-date slice states
    every period from 1 to its last (Q21), so dropping one would leave a gap
    or lose a period (konsol#527 review).
    """
    by_parent = {}
    for ln in lines:
        by_parent.setdefault(ln["parent"], []).append(ln)
    ordered = sorted(entries, key=lambda e: (e["data_area_id"], e["layer"], int(e["fiscal_period"]), e["name"]))
    kept = [e for e in ordered if by_parent.get(e["name"])]
    empty = [e for e in ordered if not by_parent.get(e["name"])]
    if not kept:
        return [], empty
    used = [d for d in dims if any(ln.get(d) for e in kept for ln in by_parent[e["name"]])]
    has_description = any(ln.get("description") for e in kept for ln in by_parent[e["name"]])
    has_basis = any(e.get("amount_basis") for e in kept)
    header = (list(_FIXED) + (["description"] if has_description else [])
              + (["amount_basis"] if has_basis else []) + used
              + (["as_of_date"] if as_of else []))
    rows = [header]
    for e in kept:
        for ln in sorted(by_parent[e["name"]], key=lambda x: x["idx"]):
            row = [e["scenario"], e["layer"], e["data_area_id"], str(e["fiscal_year"]),
                   str(e["fiscal_period"]), ln["main_account"], _amount(ln.get("debit")),
                   _amount(ln.get("credit")), e.get("currency") or ""]
            if has_description:
                row.append(ln.get("description") or "")
            if has_basis:
                row.append(e.get("amount_basis") or "")
            row += [ln.get(d) or "" for d in used]
            if as_of:
                row.append(as_of)
            rows.append(row)
    return rows, empty


def refusal_message(report):
    """(message, has_denial) for a budget_intake.plan report that is not ok.

    `report` is plan()'s dict or its "report" list: items with entity, layer,
    fiscal_period, errors and denials (denials are also in errors). Each
    message is prefixed "Entity E, layer L, period P: ". When any item has a
    denial, only denials are listed and has_denial is True: the caller raises
    PermissionError. Otherwise every error is listed, has_denial False. At
    most CAP messages, then "and N more". "" when nothing is wrong.
    """
    items = report["report"] if isinstance(report, dict) else report
    denied = any(i.get("denials") for i in items)
    key = "denials" if denied else "errors"
    messages = []
    for i in items:
        prefix = f"Entity {i['entity']}, layer {i['layer']}, period {i['fiscal_period']}: "
        messages += [prefix + m for m in i.get(key) or []]
    # One entry's lines repeat its denial; list each message once, in order.
    messages = list(dict.fromkeys(messages))
    extra = len(messages) - CAP
    messages = messages[:CAP]
    if extra > 0:
        messages.append(f"and {extra} more")
    return "\n".join(messages), denied
