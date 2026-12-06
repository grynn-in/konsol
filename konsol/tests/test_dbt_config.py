"""TDD tests for konsol.dbt_config — dbt_project.yml vars regenerator."""
import ast
import importlib.util
import os
import sys
import types

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DBT_CONFIG_PATH = os.path.join(APP_DIR, "dbt_config.py")
DBT_PROJECT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(APP_DIR)))),
    "open_epm", "dbt_project", "dbt_project.yml"
)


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
    """dbt_config.py must exist."""
    assert os.path.exists(DBT_CONFIG_PATH)


def test_dbt_config_has_regenerate_vars():
    """Must expose regenerate_vars() function."""
    with open(DBT_CONFIG_PATH) as f:
        tree = ast.parse(f.read())
    func_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    assert "regenerate_vars" in func_names


def test_dbt_config_reads_yaml():
    """Must import yaml for YAML handling."""
    with open(DBT_CONFIG_PATH) as f:
        content = f.read()
    assert "yaml" in content.lower()


def test_dbt_config_preserves_non_vars():
    """F3: preservation is structural now — the writer splices ONLY the
    marker-delimited region, so everything else survives byte for byte (the
    old _merge_vars_into_yaml round-tripped the whole file and stripped every
    comment)."""
    m = _load()
    render_managed_vars, splice_managed_block = (
        m.render_managed_vars, m.splice_managed_block)

    doc = (
        "name: open_epm\n"
        "# hand comment\n"
        "vars:\n"
        "  erp_sources:\n"
        "  - d365_fo\n"
        + render_managed_vars({"dimensions": [{"name": "old_dim"}]})
        + "\nmodels:\n  open_epm:\n    gold:\n      +schema: gold\n"
    )
    out = splice_managed_block(
        doc, render_managed_vars({"dimensions": [{"name": "new_dim"}]}))
    assert "new_dim" in out and "old_dim" not in out
    assert "# hand comment" in out
    assert "+schema: gold" in out
    assert "erp_sources" in out

def test_dbt_config_round_trip():
    """Re-splice the real dbt_project.yml's own managed vars: the file must come
    back parseable, with everything outside the markers byte-identical.

    Replaces the _merge_vars_into_yaml round-trip test — F3 deleted that
    function, so this test could only ever ImportError (where a dbt_project
    exists) or return early (everywhere else).
    """
    if not os.path.exists(DBT_PROJECT_PATH):
        return  # dbt_project lives on the Frappe host only

    import yaml
    m = _load()

    with open(DBT_PROJECT_PATH) as f:
        text = f.read()
    if m.MANAGED_BEGIN not in text:
        return  # a checkout predating the managed region

    original = yaml.safe_load(text)
    managed = {k: original["vars"][k]
               for k in m.MANAGED_KEYS if k in original.get("vars", {})}

    out = m.splice_managed_block(text, m.render_managed_vars(managed))
    assert out is not None

    result = yaml.safe_load(out)
    assert result["name"] == original["name"]
    assert result.get("models") == original.get("models")
    # Hand-owned vars survive — the whole point of the surgical writer.
    assert result["vars"].get("erp_sources") == original["vars"].get("erp_sources")
    assert result["vars"].get("cluster_enabled") == original["vars"].get("cluster_enabled")
    # And literally nothing outside the markers moved.
    assert out.split(m.MANAGED_BEGIN)[0] == text.split(m.MANAGED_BEGIN)[0]
    assert out.split(m.MANAGED_END)[-1] == text.split(m.MANAGED_END)[-1]


# --- Gold model -> domain tags ---

def test_dbt_config_has_regenerate_model_domains():
    """Must expose regenerate_model_domains() and the pure _apply_model_domains()."""
    with open(DBT_CONFIG_PATH) as f:
        tree = ast.parse(f.read())
    func_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    assert "regenerate_model_domains" in func_names
    # F3: the whole-file rewriter (_apply_model_domains + yaml.dump) is gone;
    # domains render into their own marker region.
    assert "_apply_model_domains" not in func_names
    assert "render_model_domains" in func_names


def test_regenerate_model_domains_reads_build_model_doctype():
    """regenerate_model_domains must source the mapping from the Build Model doctype."""
    with open(DBT_CONFIG_PATH) as f:
        content = f.read()
    assert '"Build Model"' in content


def test_render_model_domains_tags_and_refusal():
    """F3 replacement for the _apply_model_domains tests: rendering produces
    the same +tags contract, and a file without markers is REFUSED rather than
    rewritten."""
    m = _load()

    out = m.render_model_domains({"gold_x": "consolidation"})
    assert "+tags: ['gold', 'domain:consolidation']" in out
    assert m.splice_managed_block(
        "models: {}", out,
        begin=m.MANAGED_DOMAINS_BEGIN, end=m.MANAGED_DOMAINS_END) is None


def test_regenerate_model_domains_refuses_unsafe_names():
    """A Build Model name that would break out of its YAML scalar must stop the
    write, not corrupt dbt_project.yml."""
    src = open(DBT_CONFIG_PATH).read()
    body = src.split("def regenerate_model_domains")[1]
    assert "except UnsafeDomainMapping" in body
    assert "return" in body.split("except UnsafeDomainMapping")[1]




def test_regenerate_vars_writes_an_empty_dimensions_list(tmp_path):
    """A site that declares no Dimension must get `dimensions: []`, never a
    missing key: konsolidat's macros iterate `var('dimensions')`, and a missing
    key makes it None, so `dbt parse` dies with "'NoneType' object is not
    iterable" in stg_gl_entries (found 8 Nov 2026 on the first zero-dimension
    site, demo-ext-simple; the repo's committed block hid it with example
    dimensions). konsol#482."""
    import yaml
    m = _load()
    project = tmp_path / "dbt_project.yml"
    project.write_text(
        "name: open_epm\nvars:\n  erp_sources: [d365_fo]\n"
        + m.MANAGED_BEGIN + "\n"
        + "  dimensions:\n  - name: dim_cost_center\n    source_column: dim_cost_center\n"
        + m.MANAGED_END + "\n"
    )
    m._get_dbt_project_path = lambda: str(project)
    m._build_dimensions_vars = lambda: []
    m._build_measures_vars = lambda: [{"name": "period_net_amount", "expression": "sum(debit_amount) - sum(credit_amount)"}]
    m._build_fiscal_vars = lambda: {}

    m.regenerate_vars()

    result = yaml.safe_load(project.read_text())
    assert result["vars"]["dimensions"] == []
    assert result["vars"]["erp_sources"] == ["d365_fo"]
    assert result["vars"]["base_measures"][0]["name"] == "period_net_amount"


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


# -- konsol#628: tag only the models the dbt project has ----------------------


def _project(tmp_path, models):
    for rel in models:
        f = tmp_path / "models" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("select 1")
    return str(tmp_path / "dbt_project.yml")


def test_a_build_model_the_project_lacks_is_skipped_and_named(tmp_path):
    """A rollback leaves Build Model rows behind (the fixture only adds); their
    tags must not reach dbt_project.yml, and the skip must be visible."""
    m = _load()
    path = _project(tmp_path, ["gold/gold_a.sql", "gold/sub/gold_b.sql"])
    kept, skipped = m.split_known_models(
        {"gold_a": "consolidation", "gold_b": "scenarios", "gold_gone": "allocation"}, path)
    assert kept == {"gold_a": "consolidation", "gold_b": "scenarios"}
    assert skipped == ["gold_gone"]


def test_without_a_models_folder_nothing_is_skipped(tmp_path):
    """dbt on another host: no models folder beside the yml, so the project's
    models cannot be listed; every row is kept rather than every tag dropped."""
    m = _load()
    kept, skipped = m.split_known_models({"gold_a": "consolidation"}, str(tmp_path / "dbt_project.yml"))
    assert kept == {"gold_a": "consolidation"} and skipped == []


def test_regenerate_model_domains_filters_and_logs_the_skip():
    src = open(DBT_CONFIG_PATH).read()
    body = src.split("def regenerate_model_domains")[1].split("\ndef ")[0]
    assert "split_known_models(" in body
    assert "skipped" in body.split("split_known_models(")[1]


def test_the_skip_is_printed_where_migrate_shows_it(tmp_path, capsys):
    """frappe.logger() drops .warning on a production stack (Frappe logs at
    ERROR unless DEV_SERVER), so the live test found no trace of the skip
    (5 Dec 2026). It is printed, as konsol's other migrate messages are, and
    returned so a caller can report it."""
    import types as _t
    m = _load()
    path = _project(tmp_path, ["gold/gold_a.sql"])
    (tmp_path / "dbt_project.yml").write_text(
        "models:\n" + m.MANAGED_DOMAINS_BEGIN + "\n" + m.MANAGED_DOMAINS_END + "\n")
    m._get_dbt_project_path = lambda: path
    m._build_model_domain_mapping = lambda: {"gold_a": "consolidation", "gold_gone": "allocation"}
    m.frappe = _t.SimpleNamespace(logger=lambda: _t.SimpleNamespace(warning=lambda *a, **k: None))
    assert m.regenerate_model_domains() == ["gold_gone"]
    out = capsys.readouterr().out
    assert "gold_gone" in out and "Build Model" in out, out


def test_the_skip_is_printed_once_per_request(tmp_path, capsys):
    """Fixture import re-saves every Build Model row and each on_update calls
    regenerate: one migrate printed the same line 67 times (live test r2,
    5 Dec 2026). Once per request (frappe.flags), still returned every time."""
    import types as _t
    m = _load()
    path = _project(tmp_path, ["gold/gold_a.sql"])
    (tmp_path / "dbt_project.yml").write_text(
        "models:\n" + m.MANAGED_DOMAINS_BEGIN + "\n" + m.MANAGED_DOMAINS_END + "\n")
    m._get_dbt_project_path = lambda: path
    m._build_model_domain_mapping = lambda: {"gold_a": "consolidation", "gold_gone": "allocation"}
    m.frappe = _t.SimpleNamespace(flags=_t.SimpleNamespace(),
                                  logger=lambda: _t.SimpleNamespace(warning=lambda *a, **k: None))
    for _ in range(3):
        assert m.regenerate_model_domains() == ["gold_gone"]
    assert capsys.readouterr().out.count("gold_gone") == 1
