"""konsol.dbt_config: the site's dbt vars, read from the registry.

konsol#167, option A (decided by Deepak Pai, 27 Nov 2026): the module used to
splice these values into dbt_project.yml; it now returns them for
konsol.build_command to pass as --vars. test_167_site_vars_build_input.py pins
the build side; these tests pin what the reader returns.
"""
import ast
import importlib.util
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DBT_CONFIG_PATH = os.path.join(APP_DIR, "dbt_config.py")


def _load():
    """Import dbt_config with frappe stubbed, the test_budget_grain pattern.

    `sys.path.insert(APP_DIR); from dbt_config import ...` was used here, and
    dbt_config imports frappe at module level — so on any host without Frappe
    (the CI runner, this bench) every test that did it raised
    ModuleNotFoundError and the runner counted it as a missing dependency, not
    a failure. That is how test_dbt_config_round_trip went on "passing" for
    months while importing a function that no longer exists.
    """
    if "frappe" not in sys.modules:
        sys.modules["frappe"] = types.ModuleType("frappe")
    spec = importlib.util.spec_from_file_location(
        "dbt_config_under_test", DBT_CONFIG_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dbt_config_module_exists():
    assert os.path.exists(DBT_CONFIG_PATH)


def test_dbt_config_exposes_site_dbt_vars_and_no_file_writer():
    with open(DBT_CONFIG_PATH) as f:
        tree = ast.parse(f.read())
    func_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    assert "site_dbt_vars" in func_names
    assert "print_site_dbt_vars" in func_names, "what a deploy script calls through bench execute"
    for gone in ("regenerate_vars", "regenerate_model_domains", "_apply_model_domains",
                 "render_model_domains", "render_managed_vars", "splice_managed_block"):
        assert gone not in func_names, gone


def test_dbt_config_reads_the_registry_not_a_file():
    with open(DBT_CONFIG_PATH) as f:
        content = f.read()
    assert '"Dimension"' in content and '"Measure"' in content and '"Fiscal Period"' in content
    assert '"Dataset"' in content, "the trial-balance Dataset names the measures at the GL grain"
    assert '"Build Model"' not in content, "Build Model mirrors the committed tags; nothing renders it"
    assert "dbt_project_path" not in content and "open(" not in content, "no path to the file, no file"


def test_site_dbt_vars_orders_its_keys_stably():
    """The rendered payload is one log line and the Build Approval's record;
    the same declaration must render the same text."""
    m = _load()
    m._build_dimensions_vars = lambda: [{"name": "dim_a"}]
    m._build_measures_vars = lambda: [{"name": "period_net_amount"}]
    m._build_fiscal_vars = lambda: {"fiscal_quarter_mapping": {1: "Q1"}, "fiscal_half_mapping": {1: "H1"},
                                    "fiscal_extra_periods": [{"period": 0}]}
    assert list(m.site_dbt_vars()) == ["dimensions", "base_measures", "fiscal_extra_periods",
                                       "fiscal_quarter_mapping", "fiscal_half_mapping"]


def test_build_measures_vars_no_longer_swallows_the_refusal():
    """konsol#230 condition 2 under konsol#167: with the file writer, a missing
    base_measures key was visible in dbt_project.yml; as build input a missing
    key would fall back to the committed product defaults. So the refusal
    propagates and the build fails with the message instead."""
    with open(DBT_CONFIG_PATH) as f:
        content = f.read()
    tree = ast.parse(content)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_build_measures_vars")
    handlers = [h for n in ast.walk(fn) if isinstance(n, ast.Try) for h in n.handlers]
    assert not handlers, "no except around _trial_balance_measure_names()"


def test_ownership_exit_journal_is_a_consolidation_build_model():
    """gold_ownership_exit_journal (konsolidat#335) needs a Build Model entry,
    or the generated dbt_project.yml gives it no domain."""
    import json
    path = os.path.join(APP_DIR, "fixtures", "build_model.json")
    with open(path) as f:
        rows = {r["name"]: r for r in json.load(f)}
    row = rows.get("gold_ownership_exit_journal")
    assert row is not None
    assert row["model_name"] == "gold_ownership_exit_journal"
    assert row["build_domain"] == "consolidation"


def test_ownership_exits_is_an_actuals_build_model():
    """gold_ownership_exits (konsolidat#335, X22) materialises the exit events
    once; the actuals scope rebuilds gold_consolidated_trial_balance by tag
    only, and the CTB reads it, so it must be in the actuals domain."""
    import json
    path = os.path.join(APP_DIR, "fixtures", "build_model.json")
    with open(path) as f:
        rows = {r["name"]: r for r in json.load(f)}
    row = rows.get("gold_ownership_exits")
    assert row is not None
    assert row["model_name"] == "gold_ownership_exits"
    assert row["build_domain"] == "actuals"
