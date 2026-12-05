"""konsolidat#302 (Deepak Pai, 27 Nov 2026, option A): the Measure
``ytd_net_amount`` is life-to-date (a running sum with no year in its
partition), so it is renamed ``cumulative_balance``. Rejected: relabel only,
two measures, repoint.

Defaults seed only a site that lacks the row, and patches run before
after_migrate installs defaults, so this moves the stored rows: it inserts
``cumulative_balance`` from the old row (a site's own expression, cube_type
and status are kept; the label changes only if it is still the shipped one),
points every Dataset row at it, then deletes the old Measure. A fresh install
has no old row and gets the new one from the defaults.

There is no alias: a formula naming ``ytd_net_amount`` is refused by the read
path with a message that names the new measure. Idempotent.
"""
import frappe

OLD = "ytd_net_amount"
NEW = "cumulative_balance"
OLD_LABEL = "YTD Net Amount"
NEW_LABEL = "Cumulative Balance (life-to-date)"
CACHE_KEY = "epm_measure_aggregations"  # konsol.measure_registry._CACHE_KEY


def execute():
    if not frappe.db.table_exists("Measure"):
        return
    if frappe.db.exists("Measure", OLD):
        if not frappe.db.exists("Measure", NEW):
            old = frappe.db.get_value(
                "Measure", OLD, ["expression", "label", "cube_type", "status"], as_dict=True)
            frappe.get_doc({
                "doctype": "Measure", "name": NEW, "measure_name": NEW,
                "expression": old.expression,
                "label": NEW_LABEL if old.label == OLD_LABEL else old.label,
                "cube_type": old.cube_type, "status": old.status,
            }).insert(ignore_permissions=True)
        _repoint_datasets()
        frappe.delete_doc("Measure", OLD, ignore_permissions=True, force=True)
        frappe.db.commit()
    frappe.cache().delete_value(CACHE_KEY)


def _repoint_datasets():
    if not frappe.db.table_exists("Dataset"):
        return
    for row in frappe.get_all("Dataset", fields=["name"], limit_page_length=0):
        doc = frappe.get_doc("Dataset", row.name)
        changed = False
        have = {r.measure for r in doc.fact_measures}
        for r in list(doc.fact_measures):
            if r.measure == OLD:
                if NEW in have:
                    doc.remove(r)
                else:
                    r.measure = NEW
                    have.add(NEW)
                changed = True
        for field in ("default_measure", "reroute_measure"):
            if getattr(doc, field) == OLD:
                setattr(doc, field, NEW)
                changed = True
        if changed:
            doc.save(ignore_permissions=True)
