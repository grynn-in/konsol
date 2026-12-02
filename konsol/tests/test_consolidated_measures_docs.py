"""konsol#607 KB4 and KB5: the add-in and the handbook name the consolidated measures.

K.EPM's `measure` tooltip lists the three measures of the `consolidated`
Dataset and says what a movement is; the add-in handbook page has a short
"Consolidated measures" section naming all three.
"""
import json
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FUNCTIONS = os.path.join(APP_DIR, "public", "excel-addin", "functions.json")
PAGE = os.path.join(APP_DIR, "handbook_pages", "excel-addin.md")

MEASURES = ("consolidated_amount", "period_end_amount", "ytd_amount")


def _epm_measure_description():
    with open(FUNCTIONS, encoding="utf-8") as fh:
        spec = json.load(fh)
    (epm,) = [f for f in spec["functions"] if f["name"] == "EPM"]
    (param,) = [p for p in epm["parameters"] if p["name"] == "measure"]
    return param["description"]


def test_epm_measure_description_names_the_three_consolidated_measures():
    text = _epm_measure_description()
    for name in MEASURES:
        assert name in text, name
    assert "movement" in text


def test_epm_measure_description_is_the_agreed_wording():
    assert _epm_measure_description() == (
        "Measure; blank = the Dataset's default. consolidated: "
        "consolidated_amount (default) = the period's movement; "
        "period_end_amount = balance at period end, from inception; "
        "ytd_amount = movement from the year's first period to this period.")


def test_handbook_page_has_a_consolidated_measures_section_naming_all_three():
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    assert "\nConsolidated measures" in page or "## Consolidated measures" in page
    section = page.split("Consolidated measures", 1)[1]
    for name in MEASURES:
        assert name in section, name
