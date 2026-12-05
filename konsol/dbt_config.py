"""The site's dbt vars: what konsol passes to every dbt run as ``--vars``.

Reads the Published Dimensions, the trial-balance Dataset's Measures and the
Fiscal Periods from Frappe and returns them as the mapping dbt's
``var('dimensions')``, ``var('base_measures')``, ``var('fiscal_extra_periods')``,
``var('fiscal_quarter_mapping')`` and ``var('fiscal_half_mapping')`` read.

konsol#167, option A (decided by Deepak Pai, 27 Nov 2026): site configuration
is build INPUT, never an edit of the dbt project. This module used to splice
these values into a marker-delimited block of dbt_project.yml (and the Build
Models' domain tags into a second block) on every publish, migrate and save:
the deploy checkout was dirtied by a program, the shipped file differed per
site, and the state at build time was recorded nowhere. Now
``konsol.build_command`` renders ``site_dbt_vars()`` as one ``--vars`` payload
on every dbt invocation konsol makes, dbt_project.yml stays repo-static with
product defaults (``dimensions: []`` and the shipped measures and calendar),
and konsolidat's on-run-start ``assert_dimensions_match_built`` refuses a
hand-run build that would reshape the built columns at those defaults.

``erp_sources`` is deliberately NOT here: a connector being enabled says
nothing about its data having ever landed, so which ERPs the build trusts
stays a deliberate, committed engineering decision in dbt_project.yml (#139).

This module reads MariaDB and opens no file; it imports nothing that reaches
ClickHouse (test_measure_published_applies_schema pins both).
"""
import frappe


def _build_dimensions_vars():
    """Build dimensions list from Dimension doctype."""
    docs = frappe.get_all(
        "Dimension",
        filters={"status": "Published"},
        fields=["dimension_name", "source_column", "label", "cube_type",
                "in_budget"],
        order_by="dimension_name asc",
        limit_page_length=0,
    )
    dimensions = []
    for d in docs:
        dim = {
            "name": d.dimension_name,
            "source_column": d.source_column,
            "label": d.label,
            "cube_type": d.cube_type or "string",
            "in_budget": bool(d.in_budget),
        }
        dimensions.append(dim)
    return dimensions


# Fact whose measures define `base_measures` (the GL trial-balance grain).
_TRIAL_BALANCE_DBT_MODEL = "gold_trial_balance"

class TrialBalanceMeasuresNotDeclared(Exception):
    """No published trial-balance Dataset declares any measure (konsol#230).

    A plain Exception, deliberately, not frappe.ValidationError: this class is
    built at import time, and several tests load this module against a stub
    frappe that has no ValidationError — subclassing it broke the import rather
    than any behaviour. It never reaches a user-facing boundary either:
    _build_measures_vars() is the only caller and always catches it.

    Raised instead of quietly substituting a hardcoded set. Since konsol#230
    made Datasets retirable, a site can retire the trial-balance Dataset on
    purpose; inventing four measures nobody declared and passing them to dbt
    would make that choice look like it had not been made.
    """


def _build_measures_vars():
    """Build base_measures for the GL trial-balance grain.

    `base_measures` feeds `measure_select()` in `gold_trial_balance`, which emits
    each measure's `expression` directly over `silver_gl_entries`. So it must be
    exactly the measures of the trial-balance fact (the Dataset that produces
    `gold_trial_balance`) — NOT every published Measure. Measures belonging to
    other facts (budget/variance/driver grains) reference columns absent from
    `silver_gl_entries` and would break the dbt build (UNKNOWN_IDENTIFIER) if
    emitted here. The fact registry is the single source of truth for which
    measures live at this grain.
    """
    # konsol#230 condition 2: refuse loudly. _trial_balance_measure_names
    # raises TrialBalanceMeasuresNotDeclared instead of inventing four measures
    # nobody declared, and site_dbt_vars() lets it through: the build that
    # asked for the vars fails with the message. With the file writer the gap
    # was visible as a missing key in dbt_project.yml; as build input, a
    # missing key would fall back to the committed product defaults, which is
    # the silent substitution the decision forbids (konsol#167).
    measure_names = _trial_balance_measure_names()

    # Never an empty filter: an empty measure_names used to drop the filter
    # altogether and return EVERY published measure, which is the same silent
    # substitution by another route. _trial_balance_measure_names raises
    # instead of returning empty, so this list is always non-empty here.
    filters = {"status": "Published", "measure_name": ["in", measure_names]}

    docs = frappe.get_all(
        "Measure",
        filters=filters,
        fields=["measure_name", "expression", "label", "cube_type"],
        order_by="measure_name asc",
        limit_page_length=0,
    )
    return [
        {
            "name": d.measure_name,
            "expression": d.expression,
            "label": d.label,
            "cube_type": d.cube_type or "sum",
        }
        for d in docs
    ]


def _trial_balance_measure_names():
    """Names of the measures actually computed in the trial-balance dbt model.

    These are the GL-grain measures of the published trial-balance fact, MINUS
    any measure that fact reroutes to a different table. A rerouted measure is
    served from elsewhere at query time (e.g. cumulative_balance is read from
    gold_balance_sheet.cumulative_balance, a column absent from
    silver_gl_entries) and is NOT computable in gold_trial_balance, so it must
    not enter base_measures.

    Raises TrialBalanceMeasuresNotDeclared rather than falling back to a
    hardcoded set (konsol#230 condition 2). Each message names what is missing.
    """
    if not frappe.db.table_exists("Dataset"):
        raise TrialBalanceMeasuresNotDeclared(
            "the Dataset doctype is not installed yet, so the trial-balance "
            "measures cannot be read")

    fact = frappe.get_all(
        "Dataset",
        filters={"dbt_model": _TRIAL_BALANCE_DBT_MODEL, "status": "Published"},
        fields=["name", "reroute_measure"],
        limit_page_length=1,
        order_by="modified desc",
    )
    if not fact:
        raise TrialBalanceMeasuresNotDeclared(
            f"no Published Dataset produces {_TRIAL_BALANCE_DBT_MODEL}, so nothing "
            "declares which measures that model computes. Publish the "
            "trial-balance Dataset, or leave base_measures unwritten on purpose.")

    names = frappe.get_all(
        "Dataset Measure",
        filters={"parent": fact[0].name, "parenttype": "Dataset"},
        pluck="measure",
        order_by="idx asc",
    )
    rerouted = fact[0].reroute_measure
    if rerouted:
        names = [n for n in names if n != rerouted]
    if not names:
        raise TrialBalanceMeasuresNotDeclared(
            f"Dataset {fact[0].name} produces {_TRIAL_BALANCE_DBT_MODEL} but declares "
            "no measures at this grain"
            + (f" (every one it had is rerouted to {rerouted})" if rerouted else "")
            + ". Add a Dataset Measure, or retire the Dataset.")
    return names


def _build_fiscal_vars():
    """Build fiscal vars from Fiscal Period doctype.

    Returns dict with:
        - fiscal_extra_periods: list for periods 0, 13, 14
        - fiscal_quarter_mapping: dict {period: quarter} for 1-12
        - fiscal_half_mapping: dict {period: half} for 1-12
    """
    docs = frappe.get_all(
        "Fiscal Period",
        fields=["fiscal_period", "label", "quarter", "half"],
        order_by="fiscal_period asc",
        limit_page_length=0,
    )

    extra_periods = []
    quarter_mapping = {}
    half_mapping = {}

    for d in docs:
        p = int(d.fiscal_period)
        if p < 1 or p > 12:
            extra_periods.append({
                "period": p,
                "label": d.label,
                "quarter": d.quarter,
                "half": d.half,
            })
        else:
            quarter_mapping[p] = d.quarter
            half_mapping[p] = d.half

    result = {}
    if extra_periods:
        result["fiscal_extra_periods"] = extra_periods
    if quarter_mapping:
        result["fiscal_quarter_mapping"] = quarter_mapping
    if half_mapping:
        result["fiscal_half_mapping"] = half_mapping
    return result



def site_dbt_vars():
    """The site's declaration as the mapping dbt's ``--vars`` takes.

    Keys, in a stable order:

    - ``dimensions``: always present, ``[]`` when the site declares none.
      konsolidat's macros iterate ``var('dimensions')``, and a MISSING key
      makes that None, so dbt parse dies in stg_gl_entries ("'NoneType'
      object is not iterable"). Found on the first zero-dimension site
      (8 Nov 2026); the committed block hid it with example dimensions
      (konsol#482).
    - ``base_measures``: the trial-balance Dataset's measures. Raises
      TrialBalanceMeasuresNotDeclared when none is declared (konsol#230
      condition 2); the caller's build fails with the message.
    - ``fiscal_extra_periods``: always present, ``[]`` when the site declares
      no period outside 1..12. The committed default names periods 0 and 13
      as an example, so an undeclared key would ride that example along as
      the site's calendar.
    - ``fiscal_quarter_mapping`` / ``fiscal_half_mapping``: present when the
      site declares Fiscal Periods 1..12; absent, gold_period_hierarchy's own
      default is the standard mapping (Q1 = 1..3, H1 = 1..6), the same the
      committed file carries.

    Rendering (YAML, one line) is ``konsol.build_command.render_dbt_vars``.
    """
    out = {"dimensions": _build_dimensions_vars()}
    out["base_measures"] = _build_measures_vars()
    fiscal = _build_fiscal_vars()
    out["fiscal_extra_periods"] = fiscal.get("fiscal_extra_periods", [])
    for key in ("fiscal_quarter_mapping", "fiscal_half_mapping"):
        if key in fiscal:
            out[key] = fiscal[key]
    return out


def print_site_dbt_vars():
    """Print ``site_dbt_vars()`` as dbt's ``--vars`` string, for a shell.

    ``bench --site <site> execute konsol.dbt_config.print_site_dbt_vars`` is
    how a deploy or demo script outside konsol builds at the site's declaration
    (konsolidat deploy.sh step 5, docker/demo/demo.sh). Prints rather than
    returns: ``bench execute`` prints a return value through json.dumps, which
    would quote the string and turn the integer period keys into strings.
    Returns None so bench prints nothing else.
    """
    from konsol.build_command import render_dbt_vars

    print(render_dbt_vars(site_dbt_vars()))
