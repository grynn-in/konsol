"""Give an existing site the consolidated balance Measures (konsol#607).

``period_end_amount`` and ``ytd_amount`` ship in ``defaults/measure.json`` and
are listed on the ``consolidated`` Dataset in ``defaults/dataset.json``. Defaults
seed only a site that lacks the row (konsol#230), and patches run before
``after_migrate`` installs defaults, so an existing site needs this patch.

- A Measure is inserted from the shipped row only when absent. One that exists,
  in any status, is left as the site has it: a site that unpublished it keeps
  it unpublished.
- The ``consolidated`` Dataset gets the missing fact_measures rows only while
  it still reads the shipped table. A site that repointed it is left alone and
  the migrate log names the table. A site without the Dataset gets the seed
  from ``install_defaults``. ``default_measure`` is never changed.
- The Measure aggregation cache is cleared so the new measures resolve at once.

Idempotent: a second run finds the Measures and the rows already there. Nothing
commits here; the migrate run does.
"""
import json
import os

import frappe

DATASET = "consolidated"
SHIPPED_TABLE = "epm_gold.gold_consolidated_fact"
MEASURES = ["period_end_amount", "ytd_amount"]
CACHE_KEY = "epm_measure_aggregations"  # konsol.measure_registry._CACHE_KEY

_DEFAULTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "defaults")


def execute():
    with open(os.path.join(_DEFAULTS, "measure.json"), encoding="utf-8") as fh:
        shipped = {r["name"]: r for r in json.load(fh)}

    for name in MEASURES:
        if not frappe.db.exists("Measure", name):
            frappe.get_doc(shipped[name]).insert(ignore_permissions=True)

    if frappe.db.exists("Dataset", DATASET):
        table = frappe.db.get_value("Dataset", DATASET, "clickhouse_table")
        if table != SHIPPED_TABLE:
            print(f"konsol#607: Dataset {DATASET} reads {table}, not the shipped {SHIPPED_TABLE}; "
                  f"left as the site set it. List {', '.join(MEASURES)} on it once that table "
                  "carries the columns.")
        else:
            doc = frappe.get_doc("Dataset", DATASET)
            have = {r.measure for r in doc.fact_measures}
            missing = [m for m in MEASURES if m not in have]
            if missing:
                for m in missing:
                    doc.append("fact_measures", {"measure": m})
                doc.save(ignore_permissions=True)

    frappe.cache().delete_value(CACHE_KEY)
