"""Every key a shipped Measure row sets is a Measure field (konsol#607 review).

Frappe keeps only a DocType's own columns on insert, so a key the Measure
DocType lacks (a `description`, say) is silently dropped on the site: the
tests that read defaults/measure.json pass while no site ever shows it.
"""
import json
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCTYPE = os.path.join(APP_DIR, "epm", "doctype", "measure", "measure.json")
DEFAULTS = os.path.join(APP_DIR, "defaults", "measure.json")
STANDARD = {"doctype", "name", "docstatus", "owner", "modified", "creation", "modified_by", "idx"}


def test_every_shipped_measure_key_is_a_measure_field():
    with open(DOCTYPE, encoding="utf-8") as fh:
        fields = {f["fieldname"] for f in json.load(fh)["fields"]}
    with open(DEFAULTS, encoding="utf-8") as fh:
        rows = json.load(fh)
    unknown = sorted({(r.get("name") or r.get("measure_name"), k)
                      for r in rows for k in r if k not in fields and k not in STANDARD})
    assert not unknown, f"keys the Measure DocType does not have (dropped on insert): {unknown}"
