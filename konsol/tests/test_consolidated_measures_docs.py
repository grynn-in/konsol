"""konsol#607 KB4 and KB5: the add-in and the handbook name the consolidated measures.

K.EPM's `measure` tooltip says which kinds of measure exist and points to
the Handbook; the add-in handbook page has a short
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


def test_epm_measure_description_describes_the_kinds_without_naming_codes():
    # konsol#105 Decision 1: each Dataset declares its own default, so the
    # tooltip names no measure code (test_hierarchy_query pins that); it says
    # which kinds exist and points to the Handbook, which lists the codes.
    text = _epm_measure_description()
    for word in ("movement", "period-end", "year-to-date", "Handbook"):
        assert word in text, word
    for name in MEASURES:
        assert name not in text, name


def test_handbook_page_has_a_consolidated_measures_section_naming_all_three():
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    assert "\nConsolidated measures" in page or "## Consolidated measures" in page
    section = page.split("Consolidated measures", 1)[1]
    for name in MEASURES:
        assert name in section, name


def test_handbook_says_a_period_past_the_data_is_refused_not_zero():
    # The page used to say such a read "reads 0" and cited the issue; it now
    # says it is refused, with the message, and carries no issue number.
    with open(PAGE, encoding="utf-8") as fh:
        page = fh.read()
    section = page.split("Consolidated measures", 1)[1].split("\n## ", 1)[0]
    assert "No consolidated data for" in section
    assert "also reads 0" not in section
    assert "konsol#" not in section
