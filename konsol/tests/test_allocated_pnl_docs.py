"""konsol#269 stage C: the Handbook tells a site how to read the allocated P&L in Excel.

Both pages (Excel add-in; Cost allocation) carry an "Allocated P&L in Excel"
section: declare the allocation dimension on the ``allocated_pnl`` Dataset and
mark it required, name the three measures, and show a formula. The add-in's
scenario word list names ``allocated_pnl`` too.
"""
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGES = os.path.join(APP_DIR, "handbook_pages")
HEADING = "## Allocated P&L in Excel"
MEASURES = ("booked_amount", "allocated_amount", "after_amount")


def _page(slug):
    with open(os.path.join(PAGES, f"{slug}.md"), encoding="utf-8") as fh:
        return fh.read()


def _section(page):
    assert HEADING in page, HEADING
    body = page.split(HEADING, 1)[1]
    return body.split("\n## ", 1)[0]


def test_excel_page_section_declares_the_dimension_and_shows_a_formula():
    section = _section(_page("excel-addin"))
    for word in ("allocated_pnl", "required", "Dataset", "=K.EPM(") + MEASURES:
        assert word in section, word
    assert '"allocated_pnl"' in section  # the scenario word in the formula
    assert "refused" in section  # a read naming no dimension


def test_excel_page_says_scenario_id_is_required_not_summed():
    # PR #656 review B2: a blank scenarioId is refused, never every scenario added up.
    section = _section(_page("excel-addin"))
    assert "`scenarioId`" in section and "refused" in section.split("`scenarioId`", 1)[1]
    assert "as an actuals read does" not in section
    assert "reads every scenario" not in section


def test_excel_page_lists_allocated_pnl_among_the_scenario_words():
    page = _page("excel-addin")
    words = page.split("`scenario` is a word that picks what to read", 1)[1].split("\n", 1)[0]
    assert "`allocated_pnl`" in words, words


def test_cost_allocation_page_points_to_excel():
    section = _section(_page("cost-allocation"))
    for word in ("allocated_pnl", "required", "after_amount", "=K.EPM("):
        assert word in section, word
