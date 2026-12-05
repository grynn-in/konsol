"""The argv for a governed dbt build (konsol#195), and the site's ``--vars``.

dbt's default ``--indirect-selection eager`` selects a test when ANY of its
parents is selected, so a scoped build ran tests whose other parents it had not
built and they failed against empty tables. ``cautious`` selects a test only
when ALL of its parents are selected, so a scoped build tests just what it
built.

A full build has no selector and is unchanged: no ``--select``, no
``--indirect-selection``.

konsol#167 (option A, decided by Deepak Pai, 27 Nov 2026): site configuration
is build INPUT. The site's Published Dimensions, trial-balance Measures and
Fiscal Periods used to be spliced into a marker-delimited block of
dbt_project.yml on every publish and migrate, dirtying the deploy checkout and
making the shipped file differ per site. They now travel as one ``--vars``
payload on every dbt invocation konsol makes; dbt_project.yml stays
repo-static with product defaults, and konsolidat's on-run-start
``assert_dimensions_match_built`` refuses a hand-run build that would reshape
the built columns at those defaults. ``render_dbt_vars`` renders the payload
as YAML, not JSON: ``gold_period_hierarchy`` indexes
``var('fiscal_quarter_mapping')`` with integer periods, and JSON would turn
the keys into strings.

This module imports no frappe.
"""
import yaml


def isolated_scopes():
    """Names of the Build Scopes flagged ``isolated`` (K9a, konsol#269).

    The only frappe read in this module; host tests stub it. Where frappe is
    not importable (host tests, pure planning) there are no scopes to read.
    A database error is not caught.
    """
    try:
        import frappe
    except ImportError:
        return []
    return frappe.get_all("Build Scope", filters={"isolated": 1}, pluck="name", order_by="name asc")


def isolated_excludes(scope):
    """``--exclude tag:domain:<s>`` for every isolated scope ``s`` other than ``scope``.

    An isolated scope is built only by its own scope; every other build
    (full, chart, consolidation, ...) excludes it. Pure given ``isolated_scopes``.
    """
    argv = []
    for s in isolated_scopes():
        if s != scope:
            argv.extend(["--exclude", f"tag:domain:{s}"])
    return argv


def render_dbt_vars(mapping):
    """Render ``mapping`` as the one-line YAML string dbt's ``--vars`` takes. Pure.

    YAML flow style, keys in the order given (dbt_config builds them in a
    stable order), one line so it is one argv element and one log line.
    Integer keys stay integers; strings that need quoting are quoted.
    """
    text = yaml.safe_dump(dict(mapping), default_flow_style=True, sort_keys=False,
                          allow_unicode=True, width=float("inf"))
    return text.strip()


def merge_vars_flag(argv, mapping):
    """Return ``argv`` with ``mapping`` merged into its single ``--vars`` flag. Pure.

    dbt takes ONE ``--vars`` flag. The orchestrator's dbt steps already pass
    ``fiscal_year`` / ``fiscal_period`` / ``entity_scope``; the site vars join
    the same payload. A key the step set is the step's: ``mapping`` fills in
    what the flag does not already carry. Without a flag, one is appended.
    """
    argv = list(argv)
    for i, flag in enumerate(argv):
        if flag == "--vars" and i + 1 < len(argv):
            existing = yaml.safe_load(argv[i + 1]) or {}
            argv[i + 1] = render_dbt_vars({**dict(mapping), **existing})
            return argv
    argv.extend(["--vars", render_dbt_vars(mapping)])
    return argv


def dbt_build_command(dbt_bin, project_path, selector, *, site_vars, full_refresh=False, scope=None):
    """Return a new argv list for ``dbt build`` on ``project_path``.

    ``selector`` is a dbt selector (``"+tag:domain:consolidation"``) or
    ``None``/``""`` for a full build.

    ``site_vars`` (konsol#167) is the site's declaration,
    ``konsol.dbt_config.site_dbt_vars()``, emitted as ``--vars``. Keyword-only
    and required: a build command without it cannot be constructed, so the
    only route to the product defaults is a hand-run dbt.

    ``full_refresh`` (konsol#261) appends ``--full-refresh``. Incremental gold
    models use ``incremental_strategy='append'`` with a pre_hook ``DELETE``;
    after a schema change that delete-then-append fails on a column-count
    mismatch and leaves the table at 0 rows, and only a full refresh rebuilds
    it from scratch. Defaults to ``False`` so every existing caller is
    unchanged.

    ``scope`` is the requested Build Scope (None for a full build); isolated
    scopes other than it are excluded.
    """
    cmd = [dbt_bin, "build", "--project-dir", project_path, "--profiles-dir", project_path]
    if selector:
        cmd.extend(["--select", selector, "--indirect-selection", "cautious"])
    cmd.extend(isolated_excludes(scope))
    if full_refresh:
        cmd.append("--full-refresh")
    cmd.extend(["--vars", render_dbt_vars(site_vars)])
    return cmd
