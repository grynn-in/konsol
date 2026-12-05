"""Give an existing site the allocated P&L Measures and Dataset (konsol#269 stage C).

``booked_amount``, ``allocated_amount`` and ``after_amount`` ship in
``defaults/measure.json`` and the ``allocated_pnl`` Dataset over
``epm_gold.gold_cost_allocation_pnl_fact`` in ``defaults/dataset.json``.
Defaults seed only a site that lacks the row (konsol#230), and patches run
before ``after_migrate`` installs defaults, so an existing site gets them here.

- Each is inserted from the shipped row only when absent. One that exists, in
  any status or shape, is left as the site has it: the semantic model is
  site-owned (konsol#230), so a Dataset a site already made under this name
  is never overwritten. A site Dataset that already carries scenario_key
  ``allocated_pnl`` under another name is kept too, and the migrate log names
  it: two Datasets with one scenario key would make the read ambiguous.
- The Dataset ships no dimension (decided 17 Sep 2026). The site declares its
  allocation dimension on it and marks it required; the Handbook page Cost
  allocation, "Allocated P&L in Excel", says how.
- Dataset Dimension ``required`` used to be documentation ("grain column");
  from this release a read that does not give a required dimension is
  refused. Every existing row with the flag is printed, naming its Dataset
  and dimension, so a site sees which reads will start refusing.
- A read naming no scenarioId on a Dataset with has_scenario_id over a table
  no scenario rule covers used to add the scenarios together; from this
  release it is refused (konsol.api._scenario_needed_error). Every existing
  Dataset the rule would refuse is printed, with the same predicate the read
  path uses, so a site sees which formulas must now name scenarioId.
- The Measure aggregation cache is cleared so the new measures resolve at once.

Idempotent: a second run finds every row there. Nothing commits here; the
migrate run does.
"""
import json
import os

import frappe

from konsol.api import _scenario_needed_error

MEASURES = ["booked_amount", "allocated_amount", "after_amount"]
#: What _scenario_needed_error reads of a Dataset row.
_SCENARIO_RULE_FIELDS = ["name", "fact_name", "has_scenario_id", "default_measure",
                         "clickhouse_table", "reroute_measure", "reroute_table"]
DATASET = "allocated_pnl"
CACHE_KEY = "epm_measure_aggregations"  # konsol.measure_registry._CACHE_KEY

_DEFAULTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "defaults")


def _shipped(filename):
    with open(os.path.join(_DEFAULTS, filename), encoding="utf-8") as fh:
        return {r["name"]: r for r in json.load(fh)}


def execute():
    measures = _shipped("measure.json")
    for name in MEASURES:
        if not frappe.db.exists("Measure", name):
            frappe.get_doc(measures[name]).insert(ignore_permissions=True)

    if not frappe.db.exists("Dataset", DATASET):
        holders = frappe.get_all(
            "Dataset", filters={"scenario_key": DATASET}, pluck="name", limit_page_length=0)
        if holders:
            print(f"konsol#269: Dataset {', '.join(holders)} already carries scenario_key "
                  f"{DATASET}; the shipped {DATASET} Dataset is not added beside it.")
        else:
            frappe.get_doc(_shipped("dataset.json")[DATASET]).insert(ignore_permissions=True)

    for row in frappe.get_all(
            "Dataset Dimension", filters={"parenttype": "Dataset", "required": 1},
            fields=["parent", "dimension"], order_by="parent asc, idx asc",
            limit_page_length=0):
        print(f"konsol#269: Dataset {row['parent']} marks dimension {row['dimension']} "
              f"required; from this release a K.EPM read of it that does not give "
              f"{row['dimension']} is refused.")

    for fact in frappe.get_all("Dataset", fields=_SCENARIO_RULE_FIELDS,
                               order_by="name asc", limit_page_length=0):
        if fact.name == DATASET:
            continue  # the Dataset the rule is for, added above
        why = _scenario_needed_error(fact, fact.default_measure or "")
        if why:
            print(f"konsol#269: Dataset {fact.fact_name}: from this release a K.EPM read "
                  f"of it that names no scenarioId is refused. {why}")

    frappe.cache().delete_value(CACHE_KEY)
