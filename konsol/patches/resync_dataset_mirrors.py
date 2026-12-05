"""Rebuild every Dataset's hidden JSON mirrors from its child rows
(konsol#658 follow-up).

Since konsol#741 a Dataset save always rebuilds `measures` and `dimensions`
from `fact_measures` and `fact_dimensions`. A mirror that drifted before then
stays wrong until the Dataset is next saved. For example,
`retire_variance_favorable_measure` deleted the `variance_analysis`
Dataset Measure row directly, so that mirror kept `variance_favorable`.

This patch writes the mirror for each Dataset that is out of step, with no
save and so no Dataset hook, and prints the Dataset and the names dropped or
added. A Dataset already in step is not written, so a rerun does nothing.
"""
import json

import frappe


def _names(raw):
    try:
        return sorted(set(json.loads(raw or "[]")))
    except (TypeError, ValueError):
        return None  # unreadable: rewrite from the rows


def execute():
    if not frappe.db.table_exists("Dataset"):
        return
    rows = {"measures": {}, "dimensions": {}}
    for r in frappe.get_all("Dataset Measure", fields=["parent", "measure"]):
        rows["measures"].setdefault(r.parent, set()).add(r.measure)
    for r in frappe.get_all("Dataset Dimension", fields=["parent", "dimension"]):
        rows["dimensions"].setdefault(r.parent, set()).add(r.dimension)

    changed = 0
    for ds in frappe.get_all("Dataset", fields=["name", "measures", "dimensions"]):
        values = {}
        for field in ("measures", "dimensions"):
            want = sorted(rows[field].get(ds.name, ()))
            have = _names(getattr(ds, field))
            if have != want:
                values[field] = json.dumps(want)
                gone = sorted(set(have or ()) - set(want))
                added = sorted(set(want) - set(have or ()))
                print(f"konsol#658: Dataset {ds.name} {field} mirror rebuilt from its rows; "
                      f"dropped {gone or '-'}, added {added or '-'}")
        if values:
            frappe.db.set_value("Dataset", ds.name, values, update_modified=False)
            changed += 1
    if changed:
        frappe.clear_cache(doctype="Dataset")
