"""TDD tests for Pipeline Build Governance system.

Tests structural contracts via AST parsing — no Frappe runtime needed.
These tests define the API that tasks.py, api.py, install.py, and the
Build Approval doctype must satisfy.
"""
import ast
import importlib.util
import json
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASKS_PATH = os.path.join(APP_DIR, "tasks.py")
API_PATH = os.path.join(APP_DIR, "api.py")
INSTALL_PATH = os.path.join(APP_DIR, "install.py")
HOOKS_PATH = os.path.join(APP_DIR, "hooks.py")
PBR_DIR = os.path.join(APP_DIR, "pipeline", "doctype", "build_approval")
PBR_JSON = os.path.join(PBR_DIR, "build_approval.json")
PBR_PY = os.path.join(PBR_DIR, "build_approval.py")
EPM_SETTINGS_JSON = os.path.join(
    APP_DIR, "pipeline", "doctype", "epm_settings", "epm_settings.json"
)

# The 9 doctypes that trigger builds on save
TRIGGER_DOCTYPES = [
    "Consolidation Group",
    "Consolidation Journal",
    "Ownership Period",
    "Historical Equity Rate",
    "IC Elimination Rule",
    "IC Balance",
    # konsol#110: a functional-currency change alters what consolidation
    # translates from
    "Entity",
    "Trial Balance Submission",
    # konsol#306, #305-D2-10: approving or cancelling a deal is a
    # consolidation input too; nothing rebuilt after one before this.
    "Business Combination",
    "Business Disposal",
    # K9b (konsol#269): a submitted Cost Allocation Run is an input to the
    # isolated allocation scope.
    "Cost Allocation Run",
]

VALID_SCOPES = {"staging", "actuals", "scenarios", "consolidation", "reporting", "full", "allocation"}
VALID_RISK_LEVELS = {"low", "medium", "high"}
VALID_WORKFLOW_STATES = {
    "Draft", "Pending Review", "Approved", "Running",
    "Completed", "Failed", "Cancelled",
}


def _parse(path):
    with open(path) as f:
        return ast.parse(f.read())


def _read(path):
    with open(path) as f:
        return f.read()


BUILD_SCOPE_FIXTURE = os.path.join(APP_DIR, "fixtures", "build_scope.json")


def _isolated_scope_names(path=BUILD_SCOPE_FIXTURE):
    """Build Scopes flagged isolated=1 (K9a, K9c): built only by their own scope."""
    with open(path) as f:
        return {row["name"] for row in json.load(f) if row.get("isolated") == 1}


def _consolidation_inputs(triggers, build_map, isolated_scopes):
    """Triggers whose build scope is not isolated: an isolated scope rebuilds
    only its own models, so its trigger is not a consolidation input (K9c)."""
    return [t for t in triggers if build_map[t]["scope"] not in isolated_scopes]


def _func_names(tree):
    return [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]


# ===================================================================
# 1. DOCTYPE_BUILD_MAP in tasks.py
# ===================================================================

def test_doctype_build_map_exists():
    """tasks.py must define DOCTYPE_BUILD_MAP dict."""
    content = _read(TASKS_PATH)
    assert "DOCTYPE_BUILD_MAP" in content


def test_doctype_build_map_covers_all_trigger_doctypes():
    """DOCTYPE_BUILD_MAP must contain every trigger doctype."""
    tree = _parse(TASKS_PATH)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "DOCTYPE_BUILD_MAP":
                    if isinstance(node.value, ast.Dict):
                        keys = []
                        for k in node.value.keys:
                            if isinstance(k, ast.Constant):
                                keys.append(k.value)
                        for dt in TRIGGER_DOCTYPES:
                            assert dt in keys, f"Missing doctype in map: {dt}"
                        return
    assert False, "DOCTYPE_BUILD_MAP assignment not found as a dict literal"


def test_doctype_build_map_values_have_scope():
    """Each entry in DOCTYPE_BUILD_MAP must specify a 'scope' key."""
    content = _read(TASKS_PATH)
    assert "'scope'" in content or '"scope"' in content


# ===================================================================
# 2. Preflight check in tasks.py
# ===================================================================

def test_preflight_check_exists():
    """tasks.py must define _preflight_check function."""
    funcs = _func_names(_parse(TASKS_PATH))
    assert "_preflight_check" in funcs


def test_preflight_check_references_raw_dependent_tags():
    """_preflight_check must reference raw-dependent scopes."""
    content = _read(TASKS_PATH)
    # Must check at least actuals scope
    assert "actuals" in content
    assert "staging" in content


# ===================================================================
# 3. run_governed_build in tasks.py
# ===================================================================

def test_run_governed_build_exists():
    """tasks.py must define run_governed_build function."""
    funcs = _func_names(_parse(TASKS_PATH))
    assert "run_governed_build" in funcs


def test_run_governed_build_uses_dbt_build_command():
    """run_governed_build builds its argv via konsol.build_command.dbt_build_command
    (which adds --indirect-selection cautious to scoped builds, konsol#195),
    not an inline --select literal."""
    content = _read(TASKS_PATH)
    build = content.split("def run_governed_build")[1].split("\ndef ")[0]
    assert "dbt_build_command(" in build
    assert '"--select"' not in build


def test_run_governed_build_passes_full_refresh_from_the_approval():
    """konsol#261: publish/unpublish request a full-scope governed build.
    Its incremental gold models (append strategy, pre_hook DELETE) rebuild
    against the OLD schema without --full-refresh and are left at 0 rows
    (measured: 47,308 -> 0, no self-heal). Decision (Deepak Pai, 19 Sep 2026,
    option A): a full_refresh Check field on Build Approval — explicit and
    visible on the row an approver signs off, not inferred from scope.
    run_governed_build must read doc.full_refresh and pass it into
    dbt_build_command."""
    content = _read(TASKS_PATH)
    build = content.split("def run_governed_build")[1].split("\ndef ")[0]
    assert "doc.full_refresh" in build, (
        "run_governed_build must read full_refresh off the Build Approval "
        "it is running, not infer it from scope"
    )
    assert "dbt_build_command(" in build
    call_start = build.index("dbt_build_command(")
    depth, end = 0, None
    for i in range(call_start + len("dbt_build_command"), len(build)):
        ch = build[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    call_args = build[call_start:end + 1]
    assert "full_refresh" in call_args, (
        f"dbt_build_command(...) call must pass full_refresh=doc.full_refresh: {call_args}"
    )


def test_run_governed_build_references_domain_tags():
    """run_governed_build must reference domain: tag prefix."""
    content = _read(TASKS_PATH)
    assert "domain:" in content


def test_run_governed_build_creates_linked_pipeline_run():
    """Governed builds must create a Pipeline Run linked to the PBR."""
    content = _read(TASKS_PATH)
    build = content.split("def run_governed_build")[1].split("\ndef ")[0]
    assert "_create_governed_pipeline_run" in build
    assert "_finalize_governed_pipeline_run" in build
    assert "build_approval" in content.split("def _create_governed_pipeline_run")[1].split("\ndef ")[0]


# ===================================================================
# 4. on_consolidation_doc_update refactored
# ===================================================================

def test_on_consolidation_doc_update_exists():
    """tasks.py must still have on_consolidation_doc_update."""
    funcs = _func_names(_parse(TASKS_PATH))
    assert "on_consolidation_doc_update" in funcs


def test_on_consolidation_doc_update_uses_build_map():
    """on_consolidation_doc_update must reference DOCTYPE_BUILD_MAP."""
    tree = _parse(TASKS_PATH)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "on_consolidation_doc_update":
            body_src = ast.dump(node)
            assert "DOCTYPE_BUILD_MAP" in body_src
            return
    assert False, "on_consolidation_doc_update not found"


# ===================================================================
# 5. Build Approval doctype
# ===================================================================

def test_pbr_doctype_dir_exists():
    """build_approval directory must exist."""
    assert os.path.isdir(PBR_DIR)


def test_pbr_json_exists():
    """build_approval.json must exist."""
    assert os.path.isfile(PBR_JSON)


def test_pbr_json_valid():
    """build_approval.json must be valid JSON."""
    with open(PBR_JSON) as f:
        data = json.load(f)
    assert data["name"] == "Build Approval"


def test_pbr_has_autoname():
    """Build Approval must have autoname BAPR-.##### (renamed from PBR-)."""
    with open(PBR_JSON) as f:
        data = json.load(f)
    assert data.get("autoname") == "BAPR-.#####"


def test_pbr_has_required_fields():
    """Build Approval must have all governance fields."""
    with open(PBR_JSON) as f:
        data = json.load(f)
    field_names = {f["fieldname"] for f in data["fields"] if "fieldname" in f}

    required = {
        "build_scope", "risk_level", "trigger_source",
        "trigger_doctype", "trigger_docname",
        "workflow_state", "requested_by",
        "started_at", "completed_at", "duration_seconds",
        "build_output", "error_message", "preflight_result",
    }
    missing = required - field_names
    assert not missing, f"Missing fields: {missing}"


def test_pbr_build_scope_options():
    """build_scope must include all valid scopes."""
    with open(PBR_JSON) as f:
        data = json.load(f)
    for field in data["fields"]:
        if field.get("fieldname") == "build_scope":
            options = set(field["options"].split("\n"))
            assert VALID_SCOPES.issubset(options), f"Missing scopes: {VALID_SCOPES - options}"
            return
    assert False, "build_scope field not found"


def test_pbr_workflow_state_options():
    """workflow_state must include all valid states."""
    with open(PBR_JSON) as f:
        data = json.load(f)
    for field in data["fields"]:
        if field.get("fieldname") == "workflow_state":
            options = set(field["options"].split("\n"))
            assert VALID_WORKFLOW_STATES.issubset(options), (
                f"Missing states: {VALID_WORKFLOW_STATES - options}"
            )
            return
    assert False, "workflow_state field not found"


def test_pbr_has_sync_info_fields():
    """Build Approval must show Airbyte sync info."""
    with open(PBR_JSON) as f:
        data = json.load(f)
    field_names = {f["fieldname"] for f in data["fields"] if "fieldname" in f}
    sync_fields = {"sync_status_display", "sync_rows_display", "sync_time_display"}
    missing = sync_fields - field_names
    assert not missing, f"Missing sync info fields: {missing}"


def test_pbr_records_why_it_auto_approved_and_only_konsol_sets_it():
    """konsol#305-D2-10: the reason an approval auto-approved its build is on
    the row, read-only, and never copied onto a duplicate (S03b)."""
    with open(PBR_JSON) as f:
        data = json.load(f)
    fields = [f for f in data["fields"] if "fieldname" in f]
    names = [f["fieldname"] for f in fields]
    assert "auto_approve_reason" in names, "Build Approval has no auto_approve_reason"
    field = fields[names.index("auto_approve_reason")]
    assert field["fieldtype"] == "Small Text"
    assert field["label"] == "Auto-Approved Because"
    assert field.get("read_only") == 1
    assert field.get("no_copy") == 1
    assert "konsol#305-D2-10" in field.get("description", "")
    assert names.index("auto_approve_reason") == names.index("trigger_docname") + 1


def test_pbr_controller_exists():
    """build_approval.py controller must exist."""
    assert os.path.isfile(PBR_PY)


def test_pbr_controller_has_on_update():
    """Controller must implement on_update for workflow transitions."""
    funcs = _func_names(_parse(PBR_PY))
    assert "on_update" in funcs or "before_save" in funcs


# ===================================================================
# 6. EPM Settings — Airbyte sync status fields
# ===================================================================

def test_epm_settings_has_sync_status_fields():
    """EPM Settings must have Airbyte sync tracking fields."""
    with open(EPM_SETTINGS_JSON) as f:
        data = json.load(f)
    field_names = {f["fieldname"] for f in data["fields"] if "fieldname" in f}

    required = {"last_airbyte_sync_at", "last_airbyte_sync_status", "last_airbyte_sync_rows"}
    missing = required - field_names
    assert not missing, f"Missing EPM Settings fields: {missing}"


# ===================================================================
# 7. Airbyte webhook in api.py
# ===================================================================

def test_airbyte_webhook_exists():
    """api.py must define airbyte_sync_complete function."""
    funcs = _func_names(_parse(API_PATH))
    assert "airbyte_sync_complete" in funcs


def test_airbyte_webhook_updates_settings():
    """airbyte_sync_complete must reference EPM Settings."""
    content = _read(API_PATH)
    assert "EPM Settings" in content


# ===================================================================
# 8. Roles in install.py
# ===================================================================

def test_install_has_create_roles():
    """install.py must define create_roles (after_install and after_migrate call it)."""
    funcs = _func_names(_parse(INSTALL_PATH))
    assert "create_roles" in funcs


def test_install_creates_epm_roles():
    """create_roles must create EPM User, EPM Analyst, EPM Admin (the full
    list is pinned by test_role_access)."""
    content = _read(INSTALL_PATH)
    for role in ("EPM User", "EPM Analyst", "EPM Admin"):
        assert role in content, f"Missing role: {role}"


# ===================================================================
# 9. Hooks — after_migrate
# ===================================================================

def test_hooks_has_after_migrate():
    """hooks.py must register after_migrate hook."""
    content = _read(HOOKS_PATH)
    assert "after_migrate" in content


# ===================================================================
# 10. PBR controller — on_update state machine contracts
# ===================================================================

def test_pbr_auto_approve_uses_administrator():
    """Auto-approve must set approved_by to 'Administrator', not 'System'."""
    content = _read(PBR_PY)
    assert '"System"' not in content, "approved_by must not use 'System' (orphan Link value)"
    assert '"Administrator"' in content, "approved_by should use 'Administrator'"


def test_pbr_before_save_handles_all_draft_paths():
    """before_save must handle both low-risk (auto-approve) and high-risk (pending review)."""
    tree = _parse(PBR_PY)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "before_save":
            body_src = ast.dump(node)
            assert "risk_level" in body_src, "before_save must check risk_level"
            assert "Pending Review" in body_src, "high-risk path must transition to Pending Review"
            assert "Approved" in body_src, "low-risk path must transition to Approved"
            return
    assert False, "before_save not found"


def test_pbr_before_save_sets_workflow_state():
    """before_save must set self.workflow_state directly (no db_set hack)."""
    tree = _parse(PBR_PY)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "before_save":
            body_src = ast.dump(node)
            assert "workflow_state" in body_src, (
                "before_save must set self.workflow_state directly"
            )
            return
    assert False, "before_save not found"


def test_pbr_on_update_has_no_db_set():
    """on_update must NOT use db_set — state transitions belong in before_save."""
    tree = _parse(PBR_PY)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "on_update":
            body_src = ast.dump(node)
            assert "db_set" not in body_src and "set_value" not in body_src, (
                "on_update must not use db_set/set_value — use before_save instead"
            )
            return
    assert False, "on_update not found"


def test_pbr_on_update_enqueues_build_on_approved():
    """on_update must enqueue build when state reaches Approved."""
    tree = _parse(PBR_PY)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "on_update":
            body_src = ast.dump(node)
            assert "_enqueue_build" in body_src, (
                "on_update must call _enqueue_build on Approved state"
            )
            return
    assert False, "on_update not found"


# ===================================================================
# 11. Airbyte webhook — auth contract
# ===================================================================

def test_airbyte_webhook_allows_guest():
    """airbyte_sync_complete must use allow_guest=True for webhook access."""
    content = _read(API_PATH)
    # Find the decorator before airbyte_sync_complete
    idx = content.find("def airbyte_sync_complete")
    assert idx > 0
    decorator_region = content[max(0, idx - 200):idx]
    assert "allow_guest=True" in decorator_region, (
        "Webhook must allow_guest=True so Airbyte can call without session"
    )


def test_airbyte_webhook_checks_secret():
    """airbyte_sync_complete must verify X-Webhook-Secret for guest requests."""
    content = _read(API_PATH)
    assert "X-Webhook-Secret" in content or "webhook_secret" in content, (
        "Webhook must check shared secret for unauthenticated requests"
    )


# ===================================================================
# Build Scope doctype as the runtime source of truth
# ===================================================================

def test_tasks_has_build_scope_lookups():
    """tasks.py must expose doctype-preferring domain lookups."""
    tree = ast.parse(_read(TASKS_PATH))
    func_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    assert "_scope_selector" in func_names
    assert "_raw_dependent_scopes" in func_names


def test_tasks_reads_build_scope_doctype():
    """The lookups must consult the Build Scope doctype."""
    content = _read(TASKS_PATH)
    assert '"Build Scope"' in content


def test_scope_selector_uses_upstream_deps():
    """Reporting/consolidation scopes must use '+' selectors from SCOPE_SELECTOR."""
    src = _read(TASKS_PATH)
    scope_block = src.split("SCOPE_SELECTOR = ")[1].split("\n\n")[0]
    assert '"+tag:domain:reporting"' in scope_block
    assert '"+tag:domain:consolidation"' in scope_block
    selector_fn = src.split("def _scope_selector")[1].split("\ndef ")[0]
    assert "SCOPE_SELECTOR.get(scope)" in selector_fn


def test_governed_build_uses_scope_selector_helper():
    """run_governed_build must select via _scope_selector, not the raw dict."""
    content = _read(TASKS_PATH)
    build = content.split("def run_governed_build")[1].split("\ndef ")[0]
    assert "_scope_selector(" in build


def test_preflight_uses_raw_dependent_helper():
    """_preflight_check must gate via _raw_dependent_scopes()."""
    content = _read(TASKS_PATH)
    pre = content.split("def _preflight_check")[1].split("\ndef ")[0]
    assert "_raw_dependent_scopes()" in pre


def test_build_model_links_to_build_scope():
    """Build Model.build_domain must be a Link to Build Scope (single source)."""
    path = os.path.join(
        APP_DIR, "pipeline", "doctype", "build_model", "build_model.json")
    doc = json.loads(_read(path))
    bd = next(f for f in doc["fields"] if f["fieldname"] == "build_domain")
    assert bd["fieldtype"] == "Link"
    assert bd["options"] == "Build Scope"


def test_every_hooks_trigger_doctype_has_a_build_mapping():
    """Enumerated from hooks.py itself, not from this file's list. Trial Balance
    Submission sat in _dbt_trigger_doctypes with no DOCTYPE_BUILD_MAP entry, so
    every trigger logged "No build mapping" and returned; F8's rebuild on
    submit and cancel never fired, and a hand-maintained list here did not
    notice (#110 re-review)."""
    hooks_src = _read(os.path.join(os.path.dirname(TASKS_PATH), "hooks.py"))
    block = hooks_src.split("_dbt_trigger_doctypes = [")[1].split("]")[0]
    triggers = [ln.strip().strip('",') for ln in block.splitlines()
                if ln.strip().startswith('"')]
    assert triggers, "no trigger doctypes parsed from hooks.py"
    tree = _parse(TASKS_PATH)
    build_map = next(ast.literal_eval(n.value) for n in ast.walk(tree)
                     if isinstance(n, ast.Assign) and any(
                         isinstance(t, ast.Name) and t.id == "DOCTYPE_BUILD_MAP" for t in n.targets))
    missing = [t for t in triggers if t not in build_map]
    assert not missing, f"trigger doctypes with no build mapping: {missing}"


def test_every_consolidation_input_reaches_the_consolidated_numbers():
    """konsol#306, #305-D2-10: approving or changing a consolidation input
    must request a build that reaches gold_fully_consolidated_tb, not stop at
    "staging". Covers every doctype in hooks._dbt_trigger_doctypes plus
    Entity (konsol#110: its build is requested from the controller, not
    doc_events, but DOCTYPE_BUILD_MAP still carries its scope).

    NUMBERS_SCOPES is loaded from freshness_model.py by path rather than
    copied here, so this test tracks what "reaches the numbers" means instead
    of asserting its own stale guess of it."""
    hooks_src = _read(os.path.join(os.path.dirname(TASKS_PATH), "hooks.py"))
    block = hooks_src.split("_dbt_trigger_doctypes = [")[1].split("]")[0]
    triggers = [ln.strip().strip('",') for ln in block.splitlines()
                if ln.strip().startswith('"')]
    assert triggers, "no trigger doctypes parsed from hooks.py"

    model_path = os.path.join(os.path.dirname(TASKS_PATH), "close", "freshness_model.py")
    spec = importlib.util.spec_from_file_location(
        "freshness_model_for_build_governance_test", model_path)
    freshness_model = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(freshness_model)

    tree = _parse(TASKS_PATH)
    build_map = next(ast.literal_eval(n.value) for n in ast.walk(tree)
                     if isinstance(n, ast.Assign) and any(
                         isinstance(t, ast.Name) and t.id == "DOCTYPE_BUILD_MAP" for t in n.targets))

    # K9c (konsol#269): triggers on an isolated Build Scope (Cost Allocation
    # Run -> allocation) are not consolidation inputs; derived from the fixture.
    consolidation_inputs = _consolidation_inputs(
        triggers, build_map, _isolated_scope_names()) + ["Entity"]
    wrong = {dt: build_map[dt]["scope"] for dt in consolidation_inputs
             if build_map[dt]["scope"] not in freshness_model.NUMBERS_SCOPES}
    assert not wrong, (
        "doctypes whose build never reaches the consolidated numbers: "
        f"{wrong}"
    )


def test_isolated_build_scope_trigger_is_not_a_consolidation_input():
    """K9c (konsol#269): a trigger whose DOCTYPE_BUILD_MAP scope is an
    isolated Build Scope is not a consolidation input; a trigger on a
    non-isolated scope still is. Stubs only: the real mapping is checked by
    test_every_consolidation_input_reaches_the_consolidated_numbers."""
    build_map = {
        "Isolated Doc": {"scope": "allocation", "risk": "low"},
        "Plain Doc": {"scope": "consolidation", "risk": "low"},
    }
    triggers = ["Isolated Doc", "Plain Doc"]
    assert _consolidation_inputs(triggers, build_map, ["allocation"]) == ["Plain Doc"]
    assert _consolidation_inputs(triggers, build_map, []) == ["Isolated Doc", "Plain Doc"]


def test_isolated_scopes_are_read_from_the_build_scope_fixture():
    """K9c: the isolated set comes from fixtures/build_scope.json isolated=1."""
    isolated = _isolated_scope_names()
    assert "allocation" in isolated
    assert "consolidation" not in isolated


# ===================================================================
# konsolidat#199: preflight refuses claimed batches with no Amount Basis.
# Every trial-balance row was read as a period movement; a batch that
# never declared its basis would still be normalised wrongly downstream,
# so a raw-dependent build must not start while one is claimed.
# ===================================================================
import sys  # noqa: E402
import types  # noqa: E402

NO_COLUMN = "epm_raw.trial_balance_submission_control has no amount_basis column: run bench migrate"


def _func_source(name):
    src = _read(TASKS_PATH)
    tree = ast.parse(src)
    node = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name), None)
    assert node is not None, f"tasks.py has no {name}"
    return ast.get_source_segment(src, node)


def test_batches_without_basis_asks_for_the_latest_claim_per_batch():
    """The control table is ReplacingMergeTree(claimed_at): Set Amount Basis
    re-claims, so the LATEST claim per batch decides, never any older row."""
    body = _func_source("_batches_without_basis")
    assert "argMax(amount_basis, claimed_at)" in body
    assert "GROUP BY batch_id" in body
    assert "epm_raw.trial_balance_submission_control" in body
    # an old stack whose control table has no amount_basis column yet
    assert "except Exception" in body and "return None" in body


def _batches(text=None, error=None):
    """_batches_without_basis() lifted from tasks.py, run against a stub
    konsol.clickhouse whose execute returns ``text`` or raises ``error``."""
    src = _read(TASKS_PATH)
    tree = ast.parse(src)
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_batches_without_basis"]
    assert nodes, "tasks.py has no _batches_without_basis"

    def execute(sql, params=None):
        if error is not None:
            raise error
        return text

    ch = types.ModuleType("konsol.clickhouse")
    ch.execute = execute
    saved = sys.modules.get("konsol.clickhouse")
    sys.modules["konsol.clickhouse"] = ch
    try:
        ns = {}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), TASKS_PATH, "exec"), ns)
        return ns["_batches_without_basis"]()
    finally:
        if saved is None:
            sys.modules.pop("konsol.clickhouse", None)
        else:
            sys.modules["konsol.clickhouse"] = saved


def test_batches_without_basis_returns_names_and_count():
    """ClickHouse answers one TSV row: the count, then up to five names."""
    names, count = _batches("3\tTBS-00001,TBS-00002,TBS-00003")
    assert count == 3 and names == ["TBS-00001", "TBS-00002", "TBS-00003"]
    # nothing claimed: execute() strips the trailing tab of "0\t"
    assert _batches("0") == ([], 0)
    assert _batches("") == ([], 0)


def test_batches_without_basis_is_none_when_the_column_is_missing():
    err = RuntimeError("Code: 47. DB::Exception: Missing columns: 'amount_basis' (UNKNOWN_IDENTIFIER)")
    assert _batches(error=err) is None
    # ClickHouse phrases the missing-column error differently by version
    assert _batches(error=RuntimeError("Missing columns: 'amount_basis' while processing query")) is None
    assert _batches(error=RuntimeError("Unknown identifier: amount_basis")) is None
    assert _batches(error=RuntimeError("Code: 47. Unknown expression identifier `amount_basis` (UNKNOWN_IDENTIFIER)")) is None


def test_batches_without_basis_reports_any_other_error_as_an_error():
    """PR #201 review, finding 4: only a missing column may become "run bench
    migrate". A refused connection, a timeout or an unrelated ClickHouse error
    comes back as ("error", text) so the refusal can say what actually failed."""
    assert _batches(error=ConnectionError("refused")) == ("error", "refused")
    kind, text = _batches(error=RuntimeError("Code: 241. DB::Exception: Memory limit exceeded"))
    assert kind == "error" and "Memory limit exceeded" in text
    # an unknown-identifier error about some OTHER column is not "run bench migrate"
    kind, text = _batches(error=RuntimeError("Code: 47. Missing columns: 'claimed_by' (UNKNOWN_IDENTIFIER)"))
    assert kind == "error" and "claimed_by" in text
    # the text is bounded: a ClickHouse stack trace must not become the preflight message
    kind, text = _batches(error=RuntimeError("x" * 5000))
    assert kind == "error" and len(text) == 200


def test_basis_refusal_names_the_real_error():
    body = _func_source("_basis_refusal")
    assert "could not read the amount bases of the claimed batches: " in body
    assert '"error"' in body


def test_raw_data_check_refuses_batches_without_a_basis():
    # konsolidat#199 (K6b): the refusal lives in _basis_refusal(rows), which
    # check_raw_data_available calls first
    assert "_basis_refusal(rows)" in _func_source("check_raw_data_available")
    body = _func_source("_basis_refusal")
    assert "_batches_without_basis()" in body
    assert NO_COLUMN in body
    assert "have no Amount Basis (e.g. " in body
    assert "Trial Balance Submission list" in body and "Set Amount Basis" in body
    assert "before building" in body


def test_raw_data_check_asks_for_the_basis_only_after_the_rows_check_passes():
    """The rows check is the raw-data question; with no claimed rows there is
    nothing whose basis could be missing. With claimed rows the basis is
    checked before any other gate (konsolidat#199, K6b)."""
    body = _func_source("check_raw_data_available")
    rows_at = body.index("_trial_balance_rows()")
    basis_at = body.index("_basis_refusal(rows)")
    assert rows_at < basis_at
    # K6b used to add "and before the skip_airbyte_sync short-circuit and every
    # other gate". konsol#200 removed those, so the ordering it protected is now
    # the whole function: rows, then basis, then the verdict. Asserted as that.
    assert "skip_airbyte_sync" not in body and "_connector_sync_gate" not in body, body
    assert basis_at < body.index("if rows:"), body
    # and _basis_refusal itself asks nothing when no rows are claimed
    helper = _func_source("_basis_refusal")
    assert helper.index("if not rows") < helper.index("_batches_without_basis()")


# ===================================================================
# K9b (konsol#269): the allocation scope is wired end to end. Its Build Model
# rows must render the managed block lines konsolidat's dbt_project.yml holds
# (hand-edited in konsolidat W3; konsol regenerates the block and must match).
# ===================================================================
DBT_CONFIG_PATH = os.path.join(APP_DIR, "dbt_config.py")
BUILD_MODEL_FIXTURE = os.path.join(APP_DIR, "fixtures", "build_model.json")
BUILD_SCOPE_FIXTURE = os.path.join(APP_DIR, "fixtures", "build_scope.json")
HOOKS_PY = os.path.join(APP_DIR, "hooks.py")

# konsolidat repo, dbt_project/dbt_project.yml, managed model domains block,
# the allocation group (hand edit, konsolidat W3). Verbatim.
KONSOLIDAT_ALLOCATION_LINES = [
    "      # --- Domain: allocation ---",
    "      gold_cost_allocation:",
    "        +tags: ['gold', 'domain:allocation']",
    "      gold_cost_allocation_absorption:",
    "        +tags: ['gold', 'domain:allocation']",
    "      gold_cost_allocation_absorption_frozen:",
    "        +tags: ['gold', 'domain:allocation']",
    "      gold_cost_allocation_frozen:",
    "        +tags: ['gold', 'domain:allocation']",
    # konsol#269 option E, final stage: the allocated P&L at group level, at the CTB's rate and share
    "      gold_cost_allocation_group_pnl:",
    "        +tags: ['gold', 'domain:allocation']",
    # konsol#269 option E, stage B: each department's P&L after allocation
    "      gold_cost_allocation_pnl:",
    "        +tags: ['gold', 'domain:allocation']",
    # konsol#657 option A: the allocated P&L rolled up to reporting hierarchy
    # nodes, rebuilt with the fact when a run is approved
    "      gold_cost_allocation_pnl_at_hierarchy_node:",
    "        +tags: ['gold', 'domain:allocation']",
    # konsol#269 option E, stage C: the view K.EPM reads the allocated P&L from
    "      gold_cost_allocation_pnl_fact:",
    "        +tags: ['gold', 'domain:allocation']",
]


def _render_model_domains():
    """konsol/dbt_config.py loaded with frappe stubbed (the test_dbt_config pattern)."""
    if "frappe" not in sys.modules:
        sys.modules["frappe"] = types.ModuleType("frappe")
    spec = importlib.util.spec_from_file_location("dbt_config_k9b", DBT_CONFIG_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.render_model_domains


def _build_model_mapping():
    with open(BUILD_MODEL_FIXTURE) as f:
        return {row["model_name"]: row["build_domain"] for row in json.load(f)}


def _allocation_group(rendered):
    lines = rendered.split("\n")
    start = lines.index("      # --- Domain: allocation ---")
    end = start + 1
    while end < len(lines) and lines[end].startswith("      ") and not lines[end].startswith("      # --- Domain:") \
            and not lines[end].startswith("      # --- END"):
        end += 1
    return lines[start:end]


def test_allocation_build_models_render_konsolidats_hand_edit():
    mapping = _build_model_mapping()
    assert mapping["gold_cost_allocation"] == "allocation", mapping.get("gold_cost_allocation")
    assert mapping["gold_cost_allocation_frozen"] == "allocation", mapping.get("gold_cost_allocation_frozen")
    rendered = _render_model_domains()(mapping)
    assert _allocation_group(rendered) == KONSOLIDAT_ALLOCATION_LINES


def test_allocation_scope_is_registered_as_isolated_in_the_build_scope_fixture():
    with open(BUILD_SCOPE_FIXTURE) as f:
        rows = {row["name"]: row for row in json.load(f)}
    assert rows["allocation"]["isolated"] == 1
    assert rows["allocation"]["requires_raw_data"] == 0


def test_cost_allocation_run_maps_to_the_allocation_scope_at_low_risk():
    build_map = _module_literal_from(TASKS_PATH, "DOCTYPE_BUILD_MAP")
    assert build_map["Cost Allocation Run"] == {"scope": "allocation", "risk": "low"}, build_map.get("Cost Allocation Run")


def test_the_allocation_selector_is_its_own_domain_tag():
    selector = _module_literal_from(TASKS_PATH, "SCOPE_SELECTOR")
    assert selector["allocation"] == "tag:domain:allocation"


def test_cost_allocation_run_requests_its_build_from_the_coefficients_write_not_a_doc_event():
    """RF4, RF10: the build reads the coefficients in staging, so the run's
    after-commit coefficient write requests it once they are in. A doc_events
    trigger would race the write.
    Business Combination stays a doc_events trigger."""
    with open(HOOKS_PY) as f:
        tree = ast.parse(f.read())
    trigger = next(
        n.value for n in tree.body
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "_dbt_trigger_doctypes" for t in n.targets)
    )
    listed = [e.value for e in trigger.elts if isinstance(e, ast.Constant)]
    assert "Cost Allocation Run" not in listed, listed
    assert "Business Combination" in listed, listed


def _module_literal_from(path, name):
    with open(path) as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {path}")
