"""T7 (konsol#527): the Budget Cycle form offers "Copy Entries From..." on an
empty draft Cycle, and the dialog posts to konsol.budget_copy.copy_entries.
Reads the JS as text, like test_budget_upload_js.py."""
import os
import re

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS_PATH = os.path.join(APP_DIR, "epm", "doctype", "budget_cycle", "budget_cycle.js")


def _js():
    with open(JS_PATH) as f:
        return f.read()


def test_js_binds_budget_cycle_form():
    assert 'frappe.ui.form.on("Budget Cycle"' in _js()


def test_js_calls_copy_entries_by_post():
    assert re.search(
        r'method:\s*"konsol\.budget_copy\.copy_entries",\s*type:\s*"POST"', _js()
    )


def test_js_passes_cycle_and_source_args():
    content = _js()
    assert re.search(r"cycle:\s*frm\.doc\.name", content)
    assert re.search(r"source:\s*\w+", content)


def test_js_button_label():
    assert 'frm.add_custom_button(__("Copy Entries From' in _js()


def test_js_source_filters():
    content = _js()
    assert re.search(r"docstatus:\s*2", content)
    assert re.search(r"scenario_id:\s*frm\.doc\.scenario_id", content)
    assert re.search(r"fiscal_year:\s*frm\.doc\.fiscal_year", content)


def test_js_source_defaults_to_amended_from():
    assert re.search(r"default:\s*frm\.doc\.amended_from", _js())


def test_js_source_help_text():
    assert (
        "Copies its Budget Entries and lines into this Cycle through the same checks "
        "as an upload. Budget Annual Inputs are not copied."
    ) in _js()


def test_js_button_guard():
    content = _js()
    assert "frm.is_new()" in content
    assert re.search(r"frm\.doc\.docstatus\s*===?\s*0", content)
    # konsol#527 review 2: the first state is the server's judgement over the
    # installed workflow, never a state name in the client.
    assert "frm.doc.__onload" in content and "cycle_in_first_state" in content
    assert "workflow_state" not in content
    assert '"Draft"' not in content
    assert 'frappe.model.can_create("Budget Entry")' in content


def test_js_guard_checks_empty_cycle():
    assert "entry_count" in _js()


def test_js_alert_reports_empty_entries():
    # konsol#527 review 1: empty source entries are copied, and the alert says how many.
    content = _js()
    assert "out.empty_entries" in content
    assert "skipped_empty" not in content
