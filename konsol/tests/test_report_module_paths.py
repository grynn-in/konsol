"""Every konsol report must live where Frappe looks for it.

Frappe loads a Script Report's module from ``frappe.scrub(report_name)``
(frappe/core/doctype/report/report.py ``get_report_module_dotted_path``,
frappe/desk/query_report.py ``get_script``). ``scrub`` only lowercases and
turns spaces and hyphens into underscores, so a name with any other
character ("Allocated P&L" -> ``allocated_p&l``) can never match a folder a
developer would create, and the Desk fails with ModuleNotFoundError while
host tests, which call ``execute()`` directly, stay green (CA-RPT-B live
test of konsol#653, 5 Dec 2026).

Pinned for every ``konsol/*/report/*/*.json`` whose doctype is Report: the
scrubbed name equals the folder name and the .py/.js/.json stems, and the
report JS registers ``frappe.query_reports["<name>"]`` under that exact name.
"""
import glob
import json
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scrub(text):
    """frappe.scrub, as frappe/__init__.py writes it."""
    return text.replace(" ", "_").replace("-", "_").lower()


def _reports():
    out = []
    for path in sorted(glob.glob(os.path.join(APP_DIR, "*", "report", "*", "*.json"))):
        with open(path, encoding="utf-8") as fh:
            try:
                d = json.load(fh)
            except ValueError:
                continue
        if isinstance(d, dict) and d.get("doctype") == "Report":
            out.append((path, d))
    return out


def test_konsol_ships_reports():
    assert len(_reports()) >= 5


def test_every_report_lives_in_the_folder_frappe_scrubs_its_name_to():
    problems = []
    for path, d in _reports():
        folder = os.path.dirname(path)
        folder_name = os.path.basename(folder)
        name = d["name"]
        scrubbed = _scrub(name)
        if d.get("report_name") != name:
            problems.append("%s: report_name %r differs from name %r" % (name, d.get("report_name"), name))
        if scrubbed != folder_name:
            problems.append("%s: scrub -> %r but the folder is %r" % (name, scrubbed, folder_name))
        if os.path.splitext(os.path.basename(path))[0] != scrubbed:
            problems.append("%s: the json stem is not %r" % (name, scrubbed))
        for ext in ("py", "js"):
            if not os.path.exists(os.path.join(folder, "%s.%s" % (scrubbed, ext))):
                problems.append("%s: no %s.%s beside the json" % (name, scrubbed, ext))
    assert not problems, problems


def test_every_report_js_registers_the_report_under_its_exact_name():
    problems = []
    for path, d in _reports():
        folder = os.path.dirname(path)
        js_path = os.path.join(folder, _scrub(d["name"]) + ".js")
        if not os.path.exists(js_path):
            continue  # reported by the folder test
        with open(js_path, encoding="utf-8") as fh:
            js = fh.read()
        if 'frappe.query_reports["%s"]' % d["name"] not in js:
            problems.append("%s: %s does not register frappe.query_reports[\"%s\"]"
                            % (d["name"], os.path.basename(js_path), d["name"]))
    assert not problems, problems
