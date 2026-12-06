"""Give an existing site the group-level allocated P&L Dataset (konsol#269 option E, final stage).

The ``allocated_group_pnl`` Dataset, over ``epm_gold.gold_cost_allocation_group_pnl``,
ships in ``defaults/dataset.json`` with the three P&L Measures stage C shipped
(``booked_amount``, ``allocated_amount``, ``after_amount``: the group table names
its group-currency columns after them). Defaults seed only a site that lacks the
row (konsol#230), and patches run before ``after_migrate`` installs defaults,
so an existing site gets the Dataset here.

- The Dataset is inserted from the shipped row only when absent. One that
  exists, in any shape, is left as the site has it: the semantic model is
  site-owned (konsol#230). A site Dataset that already carries scenario_key
  ``allocated_group_pnl`` under another name is kept too, and the migrate log
  names it: two Datasets with one scenario key would make the read ambiguous.
- The Measures are inserted when absent (a site that skipped the stage C patch),
  and never touched when present.
- The Dataset ships no dimension (decided 17 Sep 2026). The site declares its
  allocation dimension on it and marks it required, as on ``allocated_pnl``.
- The Measure aggregation cache is cleared so the measures resolve at once.

Idempotent: a second run finds every row there. Nothing commits here; the
migrate run does. patches.txt has no post_model_sync section, so on a site from
before the Dataset or Measure doctype the patch runs before the table exists:
it says so in one line and does nothing, and after_migrate's defaults seed the
row (review m7).
"""
import json
import os

import frappe

MEASURES = ["booked_amount", "allocated_amount", "after_amount"]
DATASET = "allocated_group_pnl"
CACHE_KEY = "epm_measure_aggregations"  # konsol.measure_registry._CACHE_KEY

_DEFAULTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "defaults")


def _shipped(filename):
    with open(os.path.join(_DEFAULTS, filename), encoding="utf-8") as fh:
        return {r["name"]: r for r in json.load(fh)}


PATCH = "add_allocated_group_pnl_dataset"


def execute():
    for table in ("Dataset", "Measure"):
        if not frappe.db.table_exists(table):
            print(f"{PATCH}: skipped, table {table} does not exist yet (it is created by the model sync "
                  "that follows the patches); the shipped defaults seed the Dataset after migrate.")
            return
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

    frappe.cache().delete_value(CACHE_KEY)
