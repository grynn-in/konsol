"""Give an existing site the allocated P&L Measures and Dataset (konsol#269 stage C).

``booked_amount``, ``allocated_amount`` and ``after_amount`` ship in
``defaults/measure.json`` and the ``allocated_pnl`` Dataset over
``epm_gold.gold_cost_allocation_pnl_fact`` in ``defaults/dataset.json``.
Defaults seed only a site that lacks the row (konsol#230), and patches run
before ``after_migrate`` installs defaults, so an existing site gets them here.

- Each is inserted from the shipped row only when absent. One that exists, in
  any status or shape, is left as the site has it: the semantic model is
  site-owned (konsol#230), so a Dataset a site already made under this name
  is never overwritten.
- The Dataset ships no dimension (decided 17 Sep 2026). The site declares its
  allocation dimension on it and marks it required; the Handbook page Cost
  allocation, "Allocated P&L in Excel", says how.
- The Measure aggregation cache is cleared so the new measures resolve at once.

Idempotent: a second run finds every row there. Nothing commits here; the
migrate run does.
"""
import json
import os

import frappe

MEASURES = ["booked_amount", "allocated_amount", "after_amount"]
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
        frappe.get_doc(_shipped("dataset.json")[DATASET]).insert(ignore_permissions=True)

    frappe.cache().delete_value(CACHE_KEY)
