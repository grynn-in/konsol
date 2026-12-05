"""konsol#167, option A (decided by Deepak Pai, 27 Nov 2026): site
configuration is build INPUT, never a rewrite of the dbt project.

Before: konsol spliced the site's Dimensions, trial-balance Measures and
Fiscal Periods into a marker-delimited block of dbt_project.yml, and the Build
Models into a second block, on every publish, migrate and save. The deploy
checkout was dirtied by a program; the shipped file differed per site; the
state at build time was recorded nowhere.

After: the same values reach dbt as one ``--vars`` payload, assembled by
``konsol.build_command`` from ``konsol.dbt_config.site_dbt_vars()``, on EVERY
dbt invocation konsol makes (governed build, legacy full build, Assertion Run's
``dbt test``, the orchestrator's dbt steps). dbt_project.yml and the
model-domain tags are repo-static; konsolidat's ``assert_dimensions_match_built``
(on-run-start) refuses a hand-run build that would reshape the built columns,
so a build without the vars fails loudly instead of building the wrong shape.

Host tests: no frappe, no dbt. The static checks parse source; the behaviour
checks call the pure helpers.
"""
import ast
import importlib.util
import os
import sys
import types

import yaml

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_COMMAND = os.path.join(APP_DIR, "build_command.py")
DBT_CONFIG = os.path.join(APP_DIR, "dbt_config.py")
TASKS = os.path.join(APP_DIR, "tasks.py")
ASSERTION_RUN = os.path.join(APP_DIR, "consolidation", "doctype", "assertion_run", "assertion_run.py")
ORCHESTRATOR_RUN = os.path.join(APP_DIR, "orchestrator", "run.py")
BUILD_APPROVAL_JSON = os.path.join(APP_DIR, "pipeline", "doctype", "build_approval", "build_approval.json")

DBT, PROJECT = "/opt/dbt/bin/dbt", "/srv/konsol/dbt"
DIMS = [
    {"name": "dim_cost_center", "source_column": "dim_cost_center", "label": "Cost Center",
     "cube_type": "string", "in_budget": True},
    {"name": "dim_project", "source_column": "dim_project", "label": "Project",
     "cube_type": "string", "in_budget": False},
]
MEASURES = [{"name": "period_net_amount", "expression": "sum(debit_amount) - sum(credit_amount)",
             "label": "Net Amount", "cube_type": "sum"}]


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _load(path, name):
    """Import a konsol module with frappe stubbed (the test_dbt_config pattern)."""
    if "frappe" not in sys.modules:
        sys.modules["frappe"] = types.ModuleType("frappe")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build(*args, **kwargs):
    """dbt_build_command with the Build Scope read stubbed to no isolated
    scope (the test_build_command pattern; a stubbed frappe has no get_all)."""
    from konsol import build_command as bc

    saved = bc.isolated_scopes
    bc.isolated_scopes = lambda: []
    try:
        return bc.dbt_build_command(*args, **kwargs)
    finally:
        bc.isolated_scopes = saved


def _vars_payload(argv):
    flags = [i for i, a in enumerate(argv) if a == "--vars"]
    assert len(flags) == 1, f"dbt takes exactly one --vars flag; argv has {len(flags)}: {argv}"
    return yaml.safe_load(argv[flags[0] + 1])


# --- the build command carries the site's declaration ----------------------

def test_build_command_carries_the_site_dimensions_as_vars():
    cmd = _build(DBT, PROJECT, None, site_vars={"dimensions": DIMS, "base_measures": MEASURES})
    assert cmd[:6] == [DBT, "build", "--project-dir", PROJECT, "--profiles-dir", PROJECT]
    payload = _vars_payload(cmd)
    assert payload["dimensions"] == DIMS
    assert payload["base_measures"] == MEASURES


def test_a_scoped_full_refresh_build_still_carries_the_vars():
    cmd = _build(DBT, PROJECT, "+tag:domain:consolidation", site_vars={"dimensions": DIMS},
                            full_refresh=True, scope="consolidation")
    assert "--select" in cmd and "--full-refresh" in cmd
    assert _vars_payload(cmd)["dimensions"] == DIMS


def test_zero_dimensions_are_declared_not_omitted():
    """konsol#482: a missing `dimensions` key makes var('dimensions') None and
    dbt parse dies; a site with no Published Dimension declares `[]`."""
    payload = _vars_payload(_build(DBT, PROJECT, None, site_vars={"dimensions": []}))
    assert payload["dimensions"] == []


def test_site_vars_are_not_optional():
    """A build command without the site's declaration cannot be constructed:
    the only route to the product defaults is a hand-run dbt, which the
    on-run-start guard refuses where it would reshape."""
    try:
        _build(DBT, PROJECT, None)
    except TypeError:
        return
    raise AssertionError("dbt_build_command accepted a call without site_vars")


def test_fiscal_mapping_keys_stay_integers():
    """gold_period_hierarchy indexes var('fiscal_quarter_mapping') with
    range(1, 13): the payload must be YAML with integer keys, not JSON (which
    would turn them into strings and break the lookup)."""
    from konsol.build_command import render_dbt_vars

    payload = yaml.safe_load(render_dbt_vars({"fiscal_quarter_mapping": {1: "Q1", 12: "Q4"}}))
    assert payload["fiscal_quarter_mapping"] == {1: "Q1", 12: "Q4"}
    assert all(isinstance(k, int) for k in payload["fiscal_quarter_mapping"])


def test_render_is_one_argv_element_and_stable():
    from konsol.build_command import render_dbt_vars

    text = render_dbt_vars({"dimensions": DIMS, "base_measures": MEASURES})
    assert "\n" not in text.strip(), "one line, one argv element"
    assert text == render_dbt_vars({"dimensions": DIMS, "base_measures": MEASURES})
    assert yaml.safe_load(text) == {"dimensions": DIMS, "base_measures": MEASURES}


def test_merge_vars_flag_keeps_one_flag_and_the_steps_own_vars():
    """The orchestrator's dbt steps already pass fiscal_year / fiscal_period /
    entity_scope; the site vars join the SAME flag (dbt takes one)."""
    from konsol.build_command import merge_vars_flag

    argv = ["--select", "x", "--vars", '{"fiscal_year": 2026, "dimensions": "step wins"}']
    merged = merge_vars_flag(argv, {"dimensions": DIMS, "base_measures": MEASURES})
    assert merged[:2] == ["--select", "x"]
    payload = _vars_payload(merged)
    assert payload["fiscal_year"] == 2026
    assert payload["dimensions"] == "step wins", "a key the step set is the step's"
    assert payload["base_measures"] == MEASURES

    appended = merge_vars_flag(["--select", "x"], {"dimensions": []})
    assert appended[:2] == ["--select", "x"]
    assert _vars_payload(appended) == {"dimensions": []}


# --- dbt_config reads the registry; it writes nothing ----------------------

def test_dbt_config_exposes_site_dbt_vars_and_no_writer():
    tree = ast.parse(_read(DBT_CONFIG))
    funcs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "site_dbt_vars" in funcs
    for gone in ("regenerate_vars", "regenerate_model_domains", "splice_managed_block",
                 "render_managed_vars", "render_model_domains", "_get_dbt_project_path"):
        assert gone not in funcs, f"{gone} is a file writer and must be gone (konsol#167)"
    opens = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "open"]
    assert not opens, "dbt_config reads MariaDB and renders vars; it opens no file"
    src = _read(DBT_CONFIG)
    assert "konsol-managed" not in src and "MANAGED_BEGIN" not in src


def test_site_dbt_vars_always_declares_dimensions_and_extra_periods():
    m = _load(DBT_CONFIG, "dbt_config_167_zero")
    m._build_dimensions_vars = lambda: []
    m._build_measures_vars = lambda: MEASURES
    m._build_fiscal_vars = lambda: {}
    out = m.site_dbt_vars()
    assert out["dimensions"] == []
    assert out["base_measures"] == MEASURES
    # The committed default names periods 0 and 13; a site that declares none
    # must say so, or the example would ride along as its calendar.
    assert out["fiscal_extra_periods"] == []
    assert "fiscal_quarter_mapping" not in out, "an undeclared mapping falls to the model's standard one"


def test_site_dbt_vars_carries_the_declared_calendar():
    m = _load(DBT_CONFIG, "dbt_config_167_fiscal")
    m._build_dimensions_vars = lambda: DIMS
    m._build_measures_vars = lambda: MEASURES
    m._build_fiscal_vars = lambda: {
        "fiscal_extra_periods": [{"period": 13, "label": "CLS", "quarter": "Q4", "half": "H2"}],
        "fiscal_quarter_mapping": {p: f"Q{(p - 1) // 3 + 1}" for p in range(1, 13)},
        "fiscal_half_mapping": {p: ("H1" if p <= 6 else "H2") for p in range(1, 13)},
    }
    out = m.site_dbt_vars()
    assert out["dimensions"] == DIMS
    assert out["fiscal_extra_periods"][0]["period"] == 13
    assert out["fiscal_quarter_mapping"][12] == "Q4"
    assert out["fiscal_half_mapping"][1] == "H1"


def test_site_dbt_vars_refuses_when_the_trial_balance_measures_are_not_declared():
    """konsol#230 condition 2, kept: no four measures nobody declared. With the
    file writer the gap was visible as a missing key; as build input the only
    way to keep it visible is to refuse the build with the message."""
    m = _load(DBT_CONFIG, "dbt_config_167_refuse")
    m._build_dimensions_vars = lambda: DIMS
    m._build_fiscal_vars = lambda: {}

    def no_fact():
        raise m.TrialBalanceMeasuresNotDeclared("no Published Dataset produces gold_trial_balance")
    m._trial_balance_measure_names = no_fact
    try:
        m.site_dbt_vars()
    except m.TrialBalanceMeasuresNotDeclared as e:
        assert "gold_trial_balance" in str(e)
        return
    raise AssertionError("site_dbt_vars built a payload with no trial-balance measures")


# --- nothing in konsol writes the dbt project ------------------------------

def _konsol_modules():
    for root, dirs, files in os.walk(APP_DIR):
        dirs[:] = [d for d in dirs if d not in ("tests", "node_modules", "public", "__pycache__")]
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(root, f)


def _write_opens(tree):
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"):
            continue
        mode = None
        if len(n.args) > 1 and isinstance(n.args[1], ast.Constant):
            mode = n.args[1].value
        for kw in n.keywords:
            if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                mode = kw.value.value
        if isinstance(mode, str) and any(c in mode for c in "wax+"):
            yield n.lineno


def test_no_konsol_module_writes_into_the_dbt_project():
    offenders = []
    for path in _konsol_modules():
        src = _read(path)
        rel = os.path.relpath(path, APP_DIR)
        for token in ("regenerate_vars(", "regenerate_model_domains(", "splice_managed_block",
                      "konsol-managed", "_staging__sources"):
            if token in src:
                offenders.append(f"{rel}: {token}")
        if "dbt_project" in src:
            for line in _write_opens(ast.parse(src)):
                offenders.append(f"{rel}:{line}: open() for writing in a module that names the dbt project")
    assert not offenders, "konsol#167: the dbt project is read-only to konsol:\n  " + "\n  ".join(offenders)


def test_config_controllers_write_nothing_on_save():
    for rel in (("epm", "doctype", "fiscal_period", "fiscal_period.py"),
                ("pipeline", "doctype", "connector", "connector.py"),
                ("pipeline", "doctype", "build_model", "build_model.py"),
                ("install.py",), ("schema_apply.py",)):
        src = _read(os.path.join(APP_DIR, *rel))
        assert "regenerate_" not in src, f"{'/'.join(rel)} still regenerates a file"


# --- every dbt invocation passes the site vars -----------------------------

def _calls(src, name):
    """Source text of every `name(...)` call in src."""
    out, i = [], 0
    while True:
        i = src.find(name + "(", i)
        if i == -1:
            return out
        depth, j = 0, i + len(name)
        while j < len(src):
            if src[j] == "(":
                depth += 1
            elif src[j] == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append(src[i:j + 1])
        i = j


def test_every_governed_and_legacy_build_passes_site_vars():
    src = _read(TASKS)
    calls = _calls(src, "dbt_build_command")
    assert len(calls) >= 2, calls
    for call in calls:
        assert "site_vars=" in call, call
    assert "site_dbt_vars" in src


def test_the_governed_build_records_the_vars_it_ran_with():
    """Compliant / auditable: the Build Approval carries the declaration the
    build was given, so the state at build time is on the record."""
    import json
    fields = {f["fieldname"]: f for f in json.load(open(BUILD_APPROVAL_JSON))["fields"] if f.get("fieldname")}
    assert "dbt_vars" in fields, "Build Approval needs a dbt_vars field"
    assert fields["dbt_vars"]["read_only"] == 1
    src = _read(TASKS)
    build = src.split("def run_governed_build")[1].split("\ndef ")[0]
    assert "doc.dbt_vars" in build


def test_the_assertion_run_passes_site_vars_to_dbt_test():
    src = _read(ASSERTION_RUN)
    helper = src.split("def _site_vars_argv")[1].split("\ndef ")[0]
    assert "site_dbt_vars" in helper and '"--vars"' in helper, helper[:400]
    body = src.split("def run_close_assertions")[1].split("\ndef ")[0]
    assert "_site_vars_argv(" in body, body[:400]


def test_the_orchestrators_dbt_runner_merges_site_vars():
    src = _read(ORCHESTRATOR_RUN)
    body = src.split("def _run_dbt(")[1].split("\ndef ")[0]
    assert "merge_vars_flag(" in body and "site_dbt_vars" in body, body[:400]


# --- Build Model mirrors the repo's tags; it does not write them -----------

def test_build_model_controller_validates_and_does_not_write():
    src = _read(os.path.join(APP_DIR, "pipeline", "doctype", "build_model", "build_model.py"))
    assert "def validate" in src and "committed_domain(" in src
    assert "def on_update" not in src and "def on_trash" not in src


def test_committed_domain_reads_the_repo_tags(tmp_path):
    from konsol.model_domains import committed_domain

    yml = tmp_path / "dbt_project.yml"
    yml.write_text(
        "models:\n  open_epm:\n    gold:\n      +schema: gold\n"
        "      gold_x:\n        +tags: ['gold', 'domain:consolidation']\n"
        "      gold_y:\n        +tags: ['gold']\n"
    )
    assert committed_domain("gold_x", str(tmp_path)) == "consolidation"
    assert committed_domain("gold_y", str(tmp_path)) is None, "no domain: tag"
    assert committed_domain("gold_z", str(tmp_path)) is None, "not in the file"
    assert committed_domain("gold_x", str(tmp_path / "nowhere")) is None, "file unreadable: unknown, not wrong"


# --- a declaration that cannot be read ends the Assertion Run, not blocks it

def test_a_failing_site_vars_ends_the_assertion_run_as_error_with_the_message():
    """Review of #745: _site_vars_argv() ran outside the try, after the run was
    saved Running and committed. A raising site_dbt_vars (no trial-balance
    Dataset, a DB error) left the run at Running: twenty minutes blocking
    every governed build, and nothing written to its log. The run must end as
    Error with the message, dbt must not start, and no stale run_results.json
    may be read as this run's result."""
    import contextlib

    tree = ast.parse(_read(ASSERTION_RUN))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_close_assertions")
    saved = []

    class _Doc(dict):
        __getattr__ = dict.get

        def __setattr__(self, k, v):
            self[k] = v

        def save(self, **k):
            saved.append(self.get("status"))

        def reload(self):
            pass

        def set(self, k, v):
            self[k] = v

        def append(self, field, row):
            self.setdefault(field, []).append(row)

    doc = _Doc(name="ZZ-AR-1", status="Queued", started_at=None)
    frappe = types.SimpleNamespace()
    frappe.db = types.SimpleNamespace(get_value=lambda *a, **k: "Queued", commit=lambda: None,
                                      set_value=lambda *a, **k: None)
    frappe.get_doc = lambda doctype, name: doc
    frappe.get_single = lambda doctype: types.SimpleNamespace(dbt_project_path="/zz")
    frappe.utils = types.SimpleNamespace(now_datetime=lambda: None)
    frappe.logger = lambda *a, **k: types.SimpleNamespace(info=lambda *a: None, warning=lambda *a: None)

    def no_vars():
        raise RuntimeError("no Published Dataset produces gold_trial_balance, so nothing declares its measures")

    def no_dbt(*a, **k):
        raise AssertionError("dbt must not start without the site's vars")

    def no_stale_results(doc, path):
        raise AssertionError("a run that never started dbt must not read run_results.json")

    ns = {
        "frappe": frappe,
        "subprocess": types.SimpleNamespace(Popen=no_dbt, PIPE=-1, STDOUT=-2, TimeoutExpired=TimeoutError),
        "writing": lambda *a: contextlib.nullcontext(),
        "WORKER_WRITER": "worker",
        "_emit": lambda *a, **k: None,
        "_dbt_bin": lambda: "dbt",
        "_site_vars_argv": no_vars,
        "_not_applicable_checks": lambda: ([], None),
        "_log_text": lambda note, lines: "\n".join(lines),
        "_parse_results": no_stale_results,
    }
    exec(compile(ast.Module(body=[fn], type_ignores=[]), ASSERTION_RUN, "exec"), ns)
    ns["run_close_assertions"]("ZZ-AR-1")

    assert saved == ["Running", "Error"], saved
    assert "gold_trial_balance" in (doc.log or ""), doc.log
    assert doc.results and doc.results[0]["status"] == "Error", doc.get("results")
    assert "gold_trial_balance" in doc.results[0]["message"]
    assert (doc.total, doc.errored) == (1, 1)
