"""Behavioural tests for the one write-through mechanism (F3 review).

publish() and reconcile_all() used to decide independently which rows belong in
ClickHouse, and they disagreed: publish() sent Published rows, reconcile sent
every row of a non-submittable doctype, so one `bench migrate` re-filled
epm_staging.cash_flow_categories with Drafts and Inactives that no dbt consumer
filters. These exercise the real functions (with frappe stubbed) rather than
grepping the source, because the bug was in what the code *did*, not in whether
a call site existed.
"""
import datetime
import importlib.util
import os
import sys
import types

from konsol.tests.read_path_stub import MemoryCache

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CH_PATH = os.path.join(APP_DIR, "clickhouse.py")

try:
    import requests  # noqa: F401 — clickhouse.py imports it at module level
except ModuleNotFoundError:  # host runner without requests — runner skips
    raise ImportError("needs requests")


class _Logger:
    def __init__(self):
        self.messages = []

    def warning(self, msg, *a, **k):
        self.messages.append(str(msg))

    error = warning
    info = warning


def _load_clickhouse(controllers=None, docs=None, submittable=()):
    """Load clickhouse.py against a stub frappe and return (module, frappe)."""
    frappe = types.ModuleType("frappe")
    cache = MemoryCache()  # the sync-failure record (konsol#177)
    frappe.cache = lambda: cache
    frappe.flags = types.SimpleNamespace(
        in_install=False, in_import=False, in_migrate=False, in_patch=False)
    frappe._logger = _Logger()
    frappe.logger = lambda: frappe._logger
    frappe.publish_realtime = lambda *a, **k: None
    frappe.get_meta = lambda dt: types.SimpleNamespace(
        is_submittable=1 if dt in submittable else 0)
    frappe.calls = []

    def get_all(doctype, filters=None, fields=None, pluck=None,
                limit_page_length=None, **kw):
        frappe.calls.append({"doctype": doctype, "filters": filters})
        return list((docs or {}).get(doctype, []))

    frappe.get_all = get_all
    frappe.db = types.SimpleNamespace(count=lambda *a, **k: 99)

    model = types.ModuleType("frappe.model")
    base_document = types.ModuleType("frappe.model.base_document")
    base_document.get_controller = lambda dt: (controllers or {})[dt]
    model.base_document = base_document
    frappe.model = model

    # The stubs stay in sys.modules: clickhouse._controller() imports
    # frappe.model.base_document at CALL time (v15 has no frappe.get_controller),
    # so removing them again would make every test here skip with a
    # ModuleNotFoundError instead of running. Each test installs its own set
    # immediately before using it.
    sys.modules.update({"frappe": frappe, "frappe.model": model,
                        "frappe.model.base_document": base_document})
    spec = importlib.util.spec_from_file_location(
        "konsol_clickhouse_under_test", CH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, frappe


class _Governed:
    """A controller that publishes deliberately, like Dimension Mapping."""
    CH_TABLE = "epm_staging.dimension_mappings"
    CH_SYNC_FILTERS = {"status": "Published"}
    CH_FIELD_MAP = {"dimension": "dimension", "entity": "entity"}


class _Submittable:
    CH_TABLE = "epm_staging.ownership_periods"
    CH_FIELD_MAP = {"entity": "entity"}


class _Plain:
    CH_TABLE = "gold.consolidation_groups"
    CH_FIELD_MAP = {"entity": "entity"}


# --- which rows belong in the warehouse: one answer, both paths -------------

def test_declared_filters_win_over_docstatus():
    """A doctype that declares CH_SYNC_FILTERS uses them even if it is
    submittable — the declaration is the governed answer."""
    m, _ = _load_clickhouse(
        controllers={"Dimension Mapping": _Governed},
        submittable=("Dimension Mapping",))
    assert m.resolve_sync_filters("Dimension Mapping") == {"status": "Published"}


def test_submittable_without_declaration_syncs_submitted_only():
    m, _ = _load_clickhouse(
        controllers={"Ownership Period": _Submittable},
        submittable=("Ownership Period",))
    assert m.resolve_sync_filters("Ownership Period") == {"docstatus": 1}


def test_plain_doctype_syncs_everything():
    m, _ = _load_clickhouse(controllers={"Consolidation Group": _Plain})
    assert m.resolve_sync_filters("Consolidation Group") is None


def test_reconcile_uses_the_declared_filters_not_every_row():
    """The bug: reconcile_all synced ALL rows of Dimension Mapping / Cash Flow
    Category because they are not submittable, so a migrate re-filled the table
    with Draft and Inactive rows. Both paths read CH_SYNC_FILTERS now."""
    m, frappe = _load_clickhouse(controllers={"Dimension Mapping": _Governed})
    m.execute = lambda *a, **k: ""
    m.sync_doctype("Dimension Mapping", _Governed.CH_TABLE, _Governed.CH_FIELD_MAP,
                   force=True)
    fetched = [c for c in frappe.calls if c["doctype"] == "Dimension Mapping"]
    assert fetched and fetched[0]["filters"] == {"status": "Published"}


def test_filters_are_copied_not_shared():
    """resolve_sync_filters must not hand out the class attribute itself — a
    caller mutating it would silently change every later sync."""
    m, _ = _load_clickhouse(controllers={"Dimension Mapping": _Governed})
    got = m.resolve_sync_filters("Dimension Mapping")
    got["status"] = "Draft"
    assert _Governed.CH_SYNC_FILTERS == {"status": "Published"}


# --- what reaches the INSERT ------------------------------------------------

def test_unset_fields_insert_the_column_default_never_null():
    """Every one of these columns is non-Nullable in init-db.sql. A literal NULL
    only survives while ClickHouse keeps input_format_null_as_default on; with
    it off the INSERT is rejected AFTER _sync_table_inner has already TRUNCATEd,
    so one publish of a mapping with a blank entity empties the crosswalk.

    Writing '' instead fixes that for String columns and breaks every Date one —
    epm_staging.ownership_periods stopped syncing entirely on the live stack
    because an Ownership Period with no acquisition_date sent '' into a Date.
    DEFAULT means "whatever this column declares" and is right for both."""
    m, _ = _load_clickhouse(
        controllers={"Dimension Mapping": _Governed},
        docs={"Dimension Mapping": [
            {"dimension": "dim_cost_center", "entity": None,
             "modified": datetime.datetime(2026, 9, 11, 8, 0, 0)},
        ]})
    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    m.sync_doctype("Dimension Mapping", _Governed.CH_TABLE, _Governed.CH_FIELD_MAP,
                   force=True)

    inserts = [s for s in sql if s.startswith(f"INSERT INTO {_Governed.CH_TABLE}")]
    assert inserts, sql
    assert "NULL" not in inserts[0], inserts[0]
    assert "('dim_cost_center', DEFAULT)" in inserts[0], inserts[0]


# --- reconcile reports what actually happened -------------------------------

def test_reconcile_records_none_when_the_write_failed():
    """It used to substitute frappe.db.count(doctype) for a failed sync, so a
    reconcile that reached nothing still logged a row count per table and the
    migrate read as a clean repair."""
    m, frappe = _load_clickhouse()
    synced = {}
    m._record(synced, "epm_staging.dimension_mappings", None)
    assert synced == {"epm_staging.dimension_mappings": None}
    assert any("NOT synced" in msg for msg in frappe._logger.messages)

    m._record(synced, "epm_staging.cash_flow_categories", 12)
    assert synced["epm_staging.cash_flow_categories"] == 12


# --- the upgrade path for stacks that predate F3 ----------------------------

def test_reference_tables_are_bootstrapped_before_reconciling():
    """init-db.sql runs only against an empty ClickHouse volume, so every stack
    older than F3 has no epm_staging.dimension_mappings at all and every sync
    fails until someone runs the DDL by hand."""
    m, _ = _load_clickhouse()
    assert set(m._REFERENCE_TABLE_DDL) == {
        "epm_staging.dimension_mappings",
        "epm_staging.cash_flow_categories",
        "epm_staging.reporting_hierarchies",
        # F2: epm_gold.consolidation_groups used to be created by `dbt seed`
        # from the SAME relation konsol writes; the seed is deleted, so this is
        # now the only thing that creates it.
        "epm_gold.consolidation_groups",
        "epm_staging.consolidation_ancestry",
        # konsol#117 pair 1 (task C): the ownership link's owner, and the method
        # a group declares for an entity reached by more than one path; owned
        # here so an existing stack gets the owner/path columns by ALTER
        # (test_ownership_graph_ddl.py)
        "epm_staging.ownership_periods",
        "epm_staging.consolidation_method_declarations",
        # konsol#374: owned here so an existing stack gets to_currency in the
        # sort key (test_her_table_upgrade.py)
        "epm_staging.historical_equity_rates",
        # listed because _RETIRED_COLUMNS ALTERs it — an ALTER against a table
        # that does not exist fails, and so does the sync behind it
        "epm_staging.consolidation_hierarchy",
        # konsolidat#146: these were created by a dbt seed that turned out to be
        # the SAME relation konsol writes. The seeds are deleted, so nothing
        # else creates them. epm_gold.currencies joins them because the ISO list
        # moved into the app as its own doctype.
        "epm_gold.spread_profiles",
        "epm_gold.scenario_definitions",
        "epm_gold.currencies",
        "epm_gold.budget_annual_input",
        # Budget S2 (I3): the raw budget landing table, one row per Budget
        # Entry Line (test_budget_raw_ddl.py)
        "epm_raw.budget_entries",
        # konsol#348 S4-Q2 (a): the approved Budget Cycles, one row each, so
        # the warehouse reads a Cycle's Rate Set (test_budget_cycle_write_through.py)
        "epm_staging.budget_cycles",
        # konsol#348 S6-Q1 (b): a forecast scenario's declared current round per
        # year, so the warehouse picks one round (test_current_forecast_doctype.py)
        "epm_staging.current_forecasts",
        # konsol#110: the entity registry, so a connector-less entity has a
        # currency the consolidation can join on
        "epm_staging.entities",
        # konsol#103: the governed group exchange rates; translation reads
        # only these, so the table must exist before the first approval syncs
        "epm_staging.group_exchange_rates",
        # konsol#348 S4-Q7 (a): which Rate Set is the actuals set, read by the
        # warehouse the way it reads every reference table (test_rate_set.py)
        "epm_staging.rate_sets",
        # konsol#159: the intercompany flag on the group chart
        "epm_staging.intercompany_accounts",
        # konsol#182: the group chart of accounts (Main Account)
        "epm_staging.main_accounts",
        # konsol#189: the declared fiscal periods; konsolidat reads it for
        # period dates
        "epm_staging.fiscal_periods",
        # konsolidat#198: the deal documents (Business Combination, Business
        # Disposal) and their child tables; they must exist before the first
        # approval syncs
        "epm_staging.business_combinations",
        "epm_staging.business_combination_consideration",
        "epm_staging.business_combination_acquired_balances",
        "epm_staging.business_combination_costs",
        "epm_staging.business_disposals",
        "epm_staging.business_disposal_proceeds",
        # konsol#305-D2-11: the journal's warehouse table; konsol owns its DDL
        # so a migrate can add the reversal columns and drop the old one
        "epm_staging.consolidation_adjustments",
        # konsol#269 K1: the cost allocation run, its accounts, weights,
        # coefficients and statistics (test_cost_allocation_ddl.py)
        "epm_staging.cost_allocation_runs",
        "epm_staging.cost_allocation_run_accounts",
        "epm_staging.cost_allocation_run_weights",
        # phase 2b-1 (task C): the Account Set driver's accounts
        "epm_staging.cost_allocation_run_driver_accounts",
        "epm_staging.cost_allocation_coefficients",
        "epm_staging.cost_allocation_statistics",
        "epm_staging.cost_allocation_statistic_values",
    }
    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    m.ensure_reference_tables()
    for db in ("epm_staging", "epm_gold"):
        assert any(s.startswith(f"CREATE DATABASE IF NOT EXISTS {db}") for s in sql), db
    for table in m._REFERENCE_TABLE_DDL:
        assert any(s.startswith(f"CREATE TABLE IF NOT EXISTS {table} (") for s in sql), table


def test_added_columns_reach_tables_that_already_exist():
    """konsol#159. CREATE TABLE IF NOT EXISTS never touches an existing table,
    so a column added later must also be ADDed — and sit at the end of the
    CREATE, so a fresh table and an upgraded one agree."""
    m, _ = _load_clickhouse()
    assert m._ADDED_COLUMNS["epm_raw.trial_balance_submissions"] == [
        ("partner_data_area_id", "String DEFAULT ''")]
    # konsol#159's two came first; konsolidat#198's policy columns follow
    # (pinned in test_the_group_root_carries_its_policy_and_declared_accounts)
    assert [c for c, _t in m._ADDED_COLUMNS["epm_gold.consolidation_groups"]][:2] == [
        "ic_difference_account", "ic_difference_tolerance"]
    ddl = {**m._REFERENCE_TABLE_DDL, **m._RAW_TABLE_DDL}
    for table, cols in m._ADDED_COLUMNS.items():
        body = ddl[table]
        tail = body[:body.index(") ENGINE")]
        assert tail.endswith(", ".join(f"{c} {t}" for c, t in cols)), table
    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    m.ensure_reference_tables()
    for table, cols in m._ADDED_COLUMNS.items():
        create = sql.index(f"CREATE TABLE IF NOT EXISTS {table} {ddl[table]}")
        for c, t in cols:
            assert create < sql.index(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {c} {t}"), (table, c)
    assert "CREATE DATABASE IF NOT EXISTS epm_raw" in sql


CA_TABLE = "epm_staging.consolidation_adjustments"
CA_BODY = (
    "(consolidation_group String, adjustment_type String, journal_id String, "
    "data_area_id String, fiscal_year UInt16, fiscal_period UInt8, "
    "main_account String, debit_amount Decimal(20,4) DEFAULT 0, "
    "credit_amount Decimal(20,4) DEFAULT 0, description String DEFAULT '', "
    "posted_by String DEFAULT '', status String DEFAULT 'Approved', "
    "approved_by String DEFAULT '', approved_at DateTime DEFAULT '1970-01-01 00:00:00', "
    "reversal_journal_id String DEFAULT '', created_at DateTime DEFAULT now(), "
    "reverse_fiscal_year UInt16 DEFAULT 0, reverse_fiscal_period UInt8 DEFAULT 0) "
    "ENGINE = MergeTree() ORDER BY (consolidation_group, journal_id, fiscal_year, "
    "fiscal_period, main_account)")


def test_consolidation_adjustments_names_its_reversal_period():
    """konsol#305-D2-11. The journal names its reversal period: the warehouse
    table replaces auto_reverse_period with reverse_fiscal_year and
    reverse_fiscal_period (0/0 = no reversal). konsol owns the DDL, so a
    migrate creates the table, ADDs the two columns to an existing one, and
    only then DROPs the old column: an upgraded table ends in the fresh shape.
    Keep the body in sync with konsolidat's clickhouse/init-db.sql."""
    m, _ = _load_clickhouse()
    assert m._REFERENCE_TABLE_DDL.get(CA_TABLE) == CA_BODY
    assert "auto_reverse_period" not in m._REFERENCE_TABLE_DDL[CA_TABLE]
    assert m._ADDED_COLUMNS.get(CA_TABLE) == [
        ("reverse_fiscal_year", "UInt16 DEFAULT 0"),
        ("reverse_fiscal_period", "UInt8 DEFAULT 0"),
    ]
    assert m._RETIRED_COLUMNS.get(CA_TABLE) == ["auto_reverse_period"]
    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    m.ensure_reference_tables()
    create = sql.index(f"CREATE TABLE IF NOT EXISTS {CA_TABLE} {CA_BODY}")
    assert "auto_reverse_period" not in sql[create]
    add_year = sql.index(
        f"ALTER TABLE {CA_TABLE} ADD COLUMN IF NOT EXISTS reverse_fiscal_year UInt16 DEFAULT 0")
    add_period = sql.index(
        f"ALTER TABLE {CA_TABLE} ADD COLUMN IF NOT EXISTS reverse_fiscal_period UInt8 DEFAULT 0")
    drop = sql.index(f"ALTER TABLE {CA_TABLE} DROP COLUMN IF EXISTS auto_reverse_period")
    assert create < add_year < drop
    assert create < add_period < drop



# --- konsol#353 option C (Deepak Pai, 5 Nov 2026): journal amounts at 4 places


def _columns_answer(types_by_column):
    """What system.columns returns (TSV: database, table, name, type) for the
    journal table, as clickhouse.execute gives it."""
    return "".join(f"epm_staging\tconsolidation_adjustments\t{c}\t{t}\n"
                   for c, t in types_by_column.items())


def _run_ensure(m, answer):
    sql = []

    def execute(s, params=None):
        sql.append(s)
        return answer if "system.columns" in s else ""
    m.execute = execute
    m.ensure_reference_tables()
    return sql


def test_a_migrate_widens_existing_journal_amounts_to_four_places():
    """CREATE TABLE IF NOT EXISTS never changes a column: an existing
    Decimal(18,2) table is widened with MODIFY COLUMN, after the CREATE."""
    m, _ = _load_clickhouse()
    sql = _run_ensure(m, _columns_answer({"debit_amount": "Decimal(18, 2)",
                                          "credit_amount": "Decimal(18, 2)"}))
    create = sql.index(f"CREATE TABLE IF NOT EXISTS {CA_TABLE} {CA_BODY}")
    for column in ("debit_amount", "credit_amount"):
        alter = sql.index(f"ALTER TABLE {CA_TABLE} MODIFY COLUMN {column} Decimal(20,4) DEFAULT 0")
        assert create < alter, column


def test_a_migrate_asks_first_and_issues_nothing_when_already_wide():
    """An ALTER that changes nothing still rewrites the table's metadata time
    (_sorting_key_upgrade_ddl): a widened or fresh table gets no MODIFY."""
    m, _ = _load_clickhouse()
    for answer in (_columns_answer({"debit_amount": "Decimal(20, 4)",
                                    "credit_amount": "Decimal(20, 4)"}), ""):
        sql = _run_ensure(m, answer)
        assert not [s for s in sql if "MODIFY COLUMN" in s], sql


def test_a_migrate_never_narrows_a_wider_journal_column():
    """A site that holds a wider Decimal keeps it: widening only."""
    m, _ = _load_clickhouse()
    sql = _run_ensure(m, _columns_answer({"debit_amount": "Decimal(38, 6)",
                                          "credit_amount": "Decimal(18, 2)"}))
    modifies = [s for s in sql if "MODIFY COLUMN" in s]
    assert modifies == [f"ALTER TABLE {CA_TABLE} MODIFY COLUMN credit_amount Decimal(20,4) DEFAULT 0"], modifies


def test_a_migrate_never_cuts_whole_digits_from_a_wide_two_place_column():
    """PR #394 review: Decimal(38,2) has 36 whole digits, Decimal(20,4) 16.
    Comparing (scale, precision) ALTERed it to Decimal(20,4), narrower. A
    column with more than 16 whole digits is left alone and named."""
    m, frappe = _load_clickhouse()
    sql = _run_ensure(m, _columns_answer({"debit_amount": "Decimal(38, 2)",
                                          "credit_amount": "Decimal(38, 3)"}))
    assert not [s for s in sql if "MODIFY COLUMN" in s], sql
    warned = [w for w in frappe._logger.messages if "consolidation_adjustments" in w]
    assert any("debit_amount" in w and "Decimal(38, 2)" in w for w in warned), warned
    assert any("credit_amount" in w and "Decimal(38, 3)" in w for w in warned), warned


def test_an_unreachable_clickhouse_does_not_fail_the_migrate_over_the_widening():
    m, _ = _load_clickhouse()

    def execute(s, params=None):
        if "system.columns" in s:
            raise RuntimeError("ClickHouse unreachable")
        return ""
    m.execute = execute
    m.ensure_reference_tables()  # no raise

def test_the_group_root_carries_its_policy_and_declared_accounts():
    """konsolidat#198 (design 1, 1a). The group root's Consolidation Policy
    and its declared accounts travel to the warehouse with the node, so dbt
    reads the policy and never assumes an account code. `goodwill_method`
    syncs as `nci_measurement`. Byte-identical to konsolidat's init-db.sql
    (its DDL tests pin the same string); every new column is also ADDed for
    tables that already exist, in the same order, after konsol#159's two."""
    m, _ = _load_clickhouse()
    table = "epm_gold.consolidation_groups"
    assert m._REFERENCE_TABLE_DDL[table] == (
        "(consolidation_group String, data_area_id String, entity_name String, "
        "reporting_currency String, ic_difference_account String DEFAULT '', "
        "ic_difference_tolerance Float64 DEFAULT 0, nci_measurement String DEFAULT '', "
        "accounting_framework String DEFAULT '', framework_note String DEFAULT '', "
        "goodwill_treatment String DEFAULT '', goodwill_amortisation_years UInt16 DEFAULT 0, "
        "acquisition_costs_treatment String DEFAULT '', measurement_period String DEFAULT '', "
        "bargain_purchase String DEFAULT '', goodwill_account String DEFAULT '', "
        "fair_value_adjustment_account String DEFAULT '', investment_account String DEFAULT '', "
        "nci_account String DEFAULT '', bargain_purchase_gain_account String DEFAULT '', "
        "disposal_gain_loss_account String DEFAULT '', disposal_proceeds_account String DEFAULT '', "
        "goodwill_amortisation_expense_account String DEFAULT '', "
        "acquisition_costs_account String DEFAULT '', partial_period_treatment String DEFAULT '', "
        "exit_gain_loss_account String DEFAULT '', budget_exit_treatment String DEFAULT '', "
        "retained_interest_account String DEFAULT '') "
        "ENGINE = MergeTree ORDER BY (consolidation_group, data_area_id)")
    assert m._ADDED_COLUMNS[table] == [
        ("ic_difference_account", "String DEFAULT ''"),
        ("ic_difference_tolerance", "Float64 DEFAULT 0"),
        ("nci_measurement", "String DEFAULT ''"),
        ("accounting_framework", "String DEFAULT ''"),
        ("framework_note", "String DEFAULT ''"),
        ("goodwill_treatment", "String DEFAULT ''"),
        ("goodwill_amortisation_years", "UInt16 DEFAULT 0"),
        ("acquisition_costs_treatment", "String DEFAULT ''"),
        ("measurement_period", "String DEFAULT ''"),
        ("bargain_purchase", "String DEFAULT ''"),
        ("goodwill_account", "String DEFAULT ''"),
        ("fair_value_adjustment_account", "String DEFAULT ''"),
        ("investment_account", "String DEFAULT ''"),
        ("nci_account", "String DEFAULT ''"),
        ("bargain_purchase_gain_account", "String DEFAULT ''"),
        ("disposal_gain_loss_account", "String DEFAULT ''"),
        ("disposal_proceeds_account", "String DEFAULT ''"),
        ("goodwill_amortisation_expense_account", "String DEFAULT ''"),
        ("acquisition_costs_account", "String DEFAULT ''"),
        ("partial_period_treatment", "String DEFAULT ''"),
        ("exit_gain_loss_account", "String DEFAULT ''"),
        ("budget_exit_treatment", "String DEFAULT ''"),
        ("retained_interest_account", "String DEFAULT ''"),
    ]


def test_reporting_hierarchy_rows_carry_each_tranches_dates():
    """konsol#220. A Reporting Hierarchy member is one dated tranche of its
    code, so the staging row carries the tranche's window as Date32
    (1900-01-01..2299-12-31; Date clamps both ends), an open end being
    2299-12-31. Byte-identical to konsolidat's init-db.sql; both columns sit
    at the end of the CREATE and are ADDed, in that order, to a table that
    already exists."""
    m, _ = _load_clickhouse()
    table = "epm_staging.reporting_hierarchies"
    assert m._REFERENCE_TABLE_DDL[table] == (
        "(hierarchy_name String, dimension String, member_code String, "
        "member_label String, parent_member_code String, is_group UInt8, "
        "hierarchy_level UInt16, path String, effective_from String, "
        "effective_to String, is_default UInt8, status String, "
        "member_effective_from Date32 DEFAULT '1900-01-01', "
        "member_effective_to Date32 DEFAULT '2299-12-31') "
        "ENGINE = MergeTree ORDER BY (hierarchy_name, member_code)")
    assert m._ADDED_COLUMNS[table] == [
        ("member_effective_from", "Date32 DEFAULT '1900-01-01'"),
        ("member_effective_to", "Date32 DEFAULT '2299-12-31'"),
    ]
    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    m.ensure_reference_tables()
    create = sql.index(f"CREATE TABLE IF NOT EXISTS {table} {m._REFERENCE_TABLE_DDL[table]}")
    for c, t in m._ADDED_COLUMNS[table]:
        assert create < sql.index(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {c} {t}"), c


def test_cash_flow_categories_no_longer_carry_a_sign():
    """konsol#197. `Cash Flow Category.sign` was required of the user and read
    by nothing: no dbt model selects it — the cash-flow models read `is_cash`,
    `cf_category` and `cf_line_item` and negate the signed movement
    themselves. The field is gone from the doctype, the chart mirror and the
    fill patch, so the warehouse column goes too: out of the CREATE body (a
    fresh volume never gets it; byte-identical to konsolidat's init-db.sql)
    and into _RETIRED_COLUMNS, so an existing stack's column is ALTERed away
    on the next migrate rather than left defaulting forever."""
    m, _ = _load_clickhouse()
    table = "epm_staging.cash_flow_categories"
    assert m._REFERENCE_TABLE_DDL[table] == (
        "(main_account String, cf_category String, cf_line_item String, "
        "is_cash UInt8, status String) "
        "ENGINE = MergeTree ORDER BY main_account")
    assert m._RETIRED_COLUMNS[table] == ["sign"]

    # nothing may be both created and dropped: the ALTER would undo the CREATE
    body = m._REFERENCE_TABLE_DDL[table]
    created = {c.split()[0] for c in body[1:body.index(") ENGINE")].split(", ")}
    assert "sign" not in created, body
    assert not created & set(m._RETIRED_COLUMNS[table]), (created, table)

    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    m.ensure_reference_tables()
    create = sql.index(f"CREATE TABLE IF NOT EXISTS {table} {body}")
    assert create < sql.index(f"ALTER TABLE {table} DROP COLUMN IF EXISTS sign")


# --- konsolidat#198 (design 2a): the deal documents' warehouse tables --------
# Business Combination / Business Disposal and their child tables write
# through like every other governed doctype, so the tables must exist before
# the first submit: ensure_reference_tables() creates them on migrate, and
# reconcile_all() covers them once the controllers declare CH_TABLE. Each
# body is byte-identical to konsolidat's clickhouse/init-db.sql, whose DDL
# tests pin the same strings; ORDER BY cannot change after the table exists.

def test_business_combinations_table_is_created_on_migrate():
    m, _ = _load_clickhouse()
    assert m._REFERENCE_TABLE_DDL["epm_staging.business_combinations"] == (
        "(name String, consolidation_group String, acquired_entity String, "
        "acquisition_date Date, share_acquired_pct Float64, "
        "consideration_currency String, total_consideration Float64, "
        "net_assets_acquired Float64, fair_value_adjustments Float64, "
        "goodwill Float64, bargain_purchase_gain Float64, "
        "nci_at_acquisition Float64, ownership_period String, "
        "nci_measurement String DEFAULT '', nci_fair_value Float64 DEFAULT 0) "
        "ENGINE = MergeTree ORDER BY name")


def test_business_combinations_carry_the_nci_measurement_and_fair_value():
    """konsol#204: the NCI measurement a deal was measured under and, under
    the full method, the minority's declared fair value travel with the deal;
    both are ADDed to a table that already exists, in the CREATE's order."""
    m, _ = _load_clickhouse()
    assert m._ADDED_COLUMNS["epm_staging.business_combinations"] == [
        ("nci_measurement", "String DEFAULT ''"),
        ("nci_fair_value", "Float64 DEFAULT 0"),
    ]


def test_business_combination_consideration_table_is_created_on_migrate():
    m, _ = _load_clickhouse()
    assert m._REFERENCE_TABLE_DDL["epm_staging.business_combination_consideration"] == (
        "(parent String, idx UInt16, component String, amount Float64, "
        "currency String, settlement_date Date, description String) "
        "ENGINE = MergeTree ORDER BY (parent, idx)")


def test_business_combination_acquired_balances_table_is_created_on_migrate():
    m, _ = _load_clickhouse()
    assert m._REFERENCE_TABLE_DDL["epm_staging.business_combination_acquired_balances"] == (
        "(parent String, idx UInt16, main_account String, book_amount Float64, "
        "fair_value_adjustment Float64, note String) "
        "ENGINE = MergeTree ORDER BY (parent, idx)")


def test_business_combination_costs_table_is_created_on_migrate():
    m, _ = _load_clickhouse()
    assert m._REFERENCE_TABLE_DDL["epm_staging.business_combination_costs"] == (
        "(parent String, idx UInt16, kind String, amount Float64, "
        "currency String, description String) "
        "ENGINE = MergeTree ORDER BY (parent, idx)")


def test_business_disposals_table_is_created_on_migrate():
    m, _ = _load_clickhouse()
    assert m._REFERENCE_TABLE_DDL["epm_staging.business_disposals"] == (
        "(name String, consolidation_group String, disposed_entity String, "
        "disposal_date Date, share_disposed_pct Float64, "
        "retained_interest_pct Float64, proceeds_currency String, "
        "total_proceeds Float64, ownership_period String, "
        "retained_interest_fair_value Float64 DEFAULT 0, retained_interest_currency String DEFAULT '', "
        "retained_interest_method String DEFAULT '', retained_ownership_period String DEFAULT '') "
        "ENGINE = MergeTree ORDER BY name")


def test_business_disposal_proceeds_table_is_created_on_migrate():
    m, _ = _load_clickhouse()
    assert m._REFERENCE_TABLE_DDL["epm_staging.business_disposal_proceeds"] == (
        "(parent String, idx UInt16, component String, amount Float64, "
        "currency String, settlement_date Date, description String) "
        "ENGINE = MergeTree ORDER BY (parent, idx)")


def test_the_control_table_claim_carries_the_amount_basis():
    """konsolidat#199. The claim row says what the batch's amounts ARE (period
    movement, year-to-date movement, period-end balance). Added at the END of
    the CREATE and in _ADDED_COLUMNS, so a fresh table and an upgraded one
    agree; '' on a claim from before the column means "not declared"."""
    m, _ = _load_clickhouse()
    control = "epm_raw.trial_balance_submission_control"
    body = m._RAW_TABLE_DDL[control]
    assert body == (
        "(batch_id String, submission_name String, data_area_id String, "
        "fiscal_year UInt16, fiscal_period UInt8, row_count UInt32, "
        "claimed_at DateTime, amount_basis String DEFAULT '') "
        "ENGINE = ReplacingMergeTree(claimed_at) ORDER BY batch_id")
    assert m._ADDED_COLUMNS[control] == [("amount_basis", "String DEFAULT ''")]
    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    m.ensure_raw_tables()
    alter = f"ALTER TABLE {control} ADD COLUMN IF NOT EXISTS amount_basis String DEFAULT ''"
    assert alter in sql
    assert sql.index(f"CREATE TABLE IF NOT EXISTS {control} {body}") < sql.index(alter)


def test_raw_table_bootstrap_raises_for_a_submission():
    """A submission must never land rows into a table missing a column it
    writes, so ensure_raw_tables raises; the migrate path swallows it."""
    m, _ = _load_clickhouse()

    def boom(*a, **k):
        raise RuntimeError("connection refused")

    m.execute = boom
    try:
        m.ensure_raw_tables()
        assert False, "expected the failure to propagate"
    except RuntimeError:
        pass


def test_retired_columns_are_dropped_not_left_defaulting():
    """A column the writer stopped sending keeps its last value or its default
    forever — an ownership percentage that no longer updates is exactly the
    second source of truth F2 deletes."""
    m, _ = _load_clickhouse()
    assert m._RETIRED_COLUMNS["epm_gold.consolidation_groups"] == [
        "ownership_pct", "consolidation_method"]
    assert m._RETIRED_COLUMNS["epm_staging.consolidation_hierarchy"] == [
        "effective_ownership_pct"]
    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    m.ensure_reference_tables()
    for table, cols in m._RETIRED_COLUMNS.items():
        assert table in m._REFERENCE_TABLE_DDL, (
            f"{table} is ALTERed but never created — the ALTER, and the sync "
            f"behind it, fail on a volume that has never run dbt")
        for col in cols:
            assert f"ALTER TABLE {table} DROP COLUMN IF EXISTS {col}" in sql, (table, col)
        create = sql.index(f"CREATE TABLE IF NOT EXISTS {table} {m._REFERENCE_TABLE_DDL[table]}")
        for col in cols:
            assert create < sql.index(
                f"ALTER TABLE {table} DROP COLUMN IF EXISTS {col}"), (table, col)

    src = open(CH_PATH).read()
    body = src.split("def reconcile_all")[1].split("\ndef ")[0]
    assert "ensure_reference_tables()" in body


def test_bootstrap_ddl_never_fails_a_migrate():
    """ClickHouse being down must not break bench migrate."""
    m, frappe = _load_clickhouse()

    def boom(*a, **k):
        raise RuntimeError("connection refused")

    m.execute = boom
    m.ensure_reference_tables()
    assert any("bootstrap skipped" in msg for msg in frappe._logger.messages)


# --- the shared lifecycle ---------------------------------------------------

def _governed_reference_src():
    with open(os.path.join(APP_DIR, "governed_reference.py")) as f:
        return f.read()


def test_one_sync_call_for_the_whole_lifecycle():
    """Six copies of the filtered sync across two controllers is what let the
    paths drift; there is one now, and the lifecycle methods route through it."""
    src = _governed_reference_src()
    assert "from konsol.clickhouse import sync_doctype_after_commit" in src
    assert src.count("sync_doctype_after_commit(") == 1, "one sync call, not one per lifecycle hook"
    for method in ("def on_update", "def publish", "def unpublish",
                   "def after_delete", "def _resync"):
        assert method in src, method


def test_scripted_insert_of_a_published_row_syncs():
    """`frappe.get_doc({...,"status":"Published"}).insert()` never called
    publish(), so the row sat in Frappe and not in ClickHouse until the next
    migrate reconciled it. on_update covers it; a row that is neither now nor
    previously Published costs nothing."""
    src = _governed_reference_src()
    body = src.split("def on_update")[1].split("\n    @")[0]
    assert "get_doc_before_save()" in body
    assert "self.status == _PUBLISHED" in body
    assert "before.status == _PUBLISHED" in body
    assert "self._resync()" in body


# --- what a value looks like in the INSERT ----------------------------------

def test_datetimes_render_at_one_second_precision():
    """ClickHouse DateTime has one-second resolution and rejects a microsecond
    timestamp with a 400. Frappe's now_datetime() carries microseconds, so
    epm_staging.allocation_runs never reconciled — invisibly, because
    reconcile_all reported frappe.db.count() when a sync returned nothing.
    Reproduced on the running stack: the same row inserts once truncated."""
    m, _ = _load_clickhouse()
    assert m._sql_value(datetime.datetime(2026, 6, 21, 16, 23, 8, 118700)) == \
        "'2026-06-21 16:23:08'"
    assert m._sql_value(datetime.date(2026, 6, 21)) == "'2026-06-21'"


def test_sql_value_still_escapes_and_passes_numbers_raw():
    m, _ = _load_clickhouse()
    assert m._sql_value(None) == "DEFAULT"
    assert m._sql_value(12) == "12"
    assert m._sql_value(1.5) == "1.5"
    assert m._sql_value("O'Brien") == "'O\\'Brien'"
    assert m._sql_value("back\\slash") == "'back\\\\slash'"


def test_both_insert_paths_share_one_value_formatter():
    """sync_table and sync_rows had the same eight-line quoting block copied;
    only one of them can be fixed at a time that way."""
    src = open(CH_PATH).read()
    assert src.count("_sql_value(v) for v in row") == 2
    assert src.count('vals.append("NULL")') == 0


def test_a_date_column_survives_an_unset_field():
    """The regression that took epm_staging.ownership_periods offline: an
    Ownership Period with no acquisition_date. '' is not a Date."""
    m, _ = _load_clickhouse()
    assert m._sql_value(None) != "''"
    assert m._sql_value(None) != "NULL"


def test_no_controller_still_writes_a_deleted_seeds_relation():
    """konsolidat#146: a dbt seed materialises into epm_gold, so a seed and a
    write-through targeting `epm_gold.<same name>` are one ClickHouse table with
    two writers — `dbt seed` and `bench migrate` overwrite each other, and
    publishing the doctype fires the governed build that reverts the publish.

    The three relations whose dbt readers moved to the staging tables have no
    write-through left at all; the two that keep a reader are created here.
    """
    import pathlib

    gone = ("epm_gold.allocation_rules", "epm_gold.ic_elimination_rules",
            "epm_gold.consolidation_adjustments")
    offenders = []
    for path in pathlib.Path(APP_DIR).rglob("*.py"):
        if "/tests/" in str(path) or path.name == "clickhouse.py":
            continue  # clickhouse.py names them in _RETIRED_TABLES, to DROP them
        text = path.read_text()
        for relation in gone:
            # a mention inside a comment explaining the removal is fine
            for line in text.splitlines():
                if relation in line and not line.lstrip().startswith("#"):
                    offenders.append(f"{path.name}: {line.strip()[:70]}")
    assert not offenders, offenders

    # and the only place that may name them is the drop list
    m, _ = _load_clickhouse()
    for relation in gone:
        assert relation in m._RETIRED_TABLES, relation

    m, _ = _load_clickhouse()
    for kept in ("epm_gold.spread_profiles", "epm_gold.scenario_definitions"):
        assert kept in m._REFERENCE_TABLE_DDL, kept


class _StagingOnly:
    """A controller with a field-mapped STAGING table and no gold counterpart."""
    CH_STAGING_TABLE = "epm_staging.ic_elimination_rules"
    CH_STAGING_FIELD_MAP = {"rule_id": "rule_id"}


class _Computed:
    """Rows are computed, so reconcile calls resync_staging()."""
    CH_STAGING_TABLE = "epm_staging.reporting_hierarchies"

    @classmethod
    def resync_staging(cls, force=False):
        return 0


def test_a_staging_only_controller_is_still_reconciled():
    """konsolidat#146 deleted the legacy gold write-through from Allocation
    Rule, IC Elimination Rule and Consolidation Adjustment — and all three
    silently dropped out of reconcile with it, because discovery's staging arm
    required resync_staging() while these carry a plain CH_STAGING_FIELD_MAP.
    Their staging tables would then never be repaired after a fixture import,
    which is the drift reconcile exists for. Caught by wiping
    epm_staging.ic_elimination_rules and finding a migrate did not refill it.

    reconcile_all's body already handled this shape; only the discovery
    predicate did not reach it.
    """
    m, frappe = _load_clickhouse(controllers={
        "IC Elimination Rule": _StagingOnly,
        "Reporting Hierarchy": _Computed,
        "Dimension Mapping": _Governed,
    })
    def get_all(doctype, filters=None, fields=None, pluck=None, **kw):
        if doctype == "Module Def":
            return ["Consolidation"] if pluck else [{"name": "Consolidation"}]
        if doctype == "DocType":
            names = ["IC Elimination Rule", "Reporting Hierarchy", "Dimension Mapping"]
            return names if pluck else [{"name": n} for n in names]
        return []
    frappe.get_all = get_all

    found = m._write_through_doctypes()
    assert "IC Elimination Rule" in found, (
        "a field-mapped staging table with no gold counterpart must reconcile")
    assert "Reporting Hierarchy" in found
    assert "Dimension Mapping" in found


def test_abandoned_relations_are_dropped_not_left_looking_live():
    """konsolidat#146 removed the last writer from six epm_gold relations.
    Nothing truncates a table once its writer is gone, so each would sit there
    holding whichever of `dbt seed` and `bench migrate` wrote last — stale
    configuration that reads as current, which is the confusion this work
    exists to remove."""
    m, _ = _load_clickhouse()
    assert set(m._RETIRED_TABLES) == {
        "epm_gold.allocation_rules",
        "epm_gold.ic_elimination_rules",
        "epm_gold.consolidation_adjustments",
        "epm_gold.allocation_drivers_headcount",
        "epm_gold.allocation_drivers_revenue",
        "epm_gold.allocation_drivers_sqm",
        # konsol#264: cost allocation is removed entirely; all four tables
        # were empty on every live stack.
        "epm_staging.allocation_rules",
        "epm_staging.allocation_drivers",
        "epm_staging.allocation_tiers",
        "epm_staging.allocation_runs",
        # konsol#577: Entity Fiscal Calendar is removed; nothing read the table
        "epm_gold.entity_fiscal_calendars",
    }
    # nothing may be both dropped and created
    assert not set(m._RETIRED_TABLES) & set(m._REFERENCE_TABLE_DDL)
    # the watermark cleanup reads first and only deletes what is there, because
    # ClickHouse logs a mutation for an ALTER ... DELETE even when it matches
    # nothing — six per migrate, forever. Pretend every stamp is present.
    sql = []

    def execute(statement, params=None):
        sql.append(statement)
        if statement.startswith("SELECT DISTINCT table_name"):
            return "\n".join(m._RETIRED_TABLES)
        return ""

    m.execute = execute
    m.ensure_reference_tables()
    for table in m._RETIRED_TABLES:
        assert f"DROP TABLE IF EXISTS {table}" in sql, table
        # the watermark row has to go too, or assert_staging_not_stale reports
        # the frozen stamp as LAGGING and fails every build
        assert any(f"DELETE WHERE table_name = '{table}'" in s for s in sql), table

    # ...and nothing is deleted when no stamp exists
    sql2 = []
    m.execute = lambda statement, params=None: sql2.append(statement) or ""
    m.ensure_reference_tables()
    assert not any("DELETE WHERE table_name" in s for s in sql2), (
        "a no-op ALTER ... DELETE still records a mutation")


def test_a_write_through_controller_deletes_with_after_delete():
    """`sync_doctype` re-sends the whole table from frappe.get_all, and on_trash
    runs BEFORE the row is removed — so syncing there re-publishes the row being
    deleted and the warehouse keeps it. Measured on a pre-existing offender:
    deleting one Spread Profile took Frappe 24 -> 23 and ClickHouse 24 -> 24.

    The rule is already documented in test_connector_registry and
    test_dimension_mapping; the trap is that grepping for precedent finds the
    WRONG answer, because ten controllers use on_trash and four of them appear
    to work (they are submittable, so resolve_sync_filters had already excluded
    the row). Three controllers added in konsolidat#146 copied that pattern.

    KNOWN_BAD is the pre-existing set, tracked in konsol#120. It may shrink,
    never grow.
    """
    import glob
    import json
    import re

    KNOWN_BAD = set()   # emptied by konsol#124; it stays empty

    offenders = set()
    for py in glob.glob(os.path.join(APP_DIR, "*", "doctype", "*", "*.py")):
        if py.endswith("__init__.py"):
            continue
        src = open(py).read()
        if "sync_doctype" not in src and "sync_table" not in src:
            continue
        meta_path = py[:-3] + ".json"
        if not os.path.exists(meta_path):
            continue
        if not re.search(r"def on_trash\b", src):
            continue
        body = src.split("def on_trash")[1].split("\n    def ")[0]
        if not any(token in body for token in ("sync_doctype", "sync_table", "_sync")):
            continue  # on_trash for something else entirely is fine
        offenders.add(json.load(open(meta_path))["name"])

    new = offenders - KNOWN_BAD
    assert not new, (
        f"{sorted(new)} publish to ClickHouse from on_trash — use after_delete, "
        f"which runs after the row is gone. See konsol#120.")
    assert offenders <= KNOWN_BAD


def _drop_db_probe(tables_in_db):
    """Run ensure_reference_tables() with system.tables answering `tables_in_db`.

    Returns (statements issued, warning messages logged).
    """
    m, frappe = _load_clickhouse()
    sql = []

    def execute(statement, params=None):
        sql.append(statement)
        if statement.startswith("SELECT DISTINCT table_name"):
            return ""   # no watermark stamps to clean up
        if statement.startswith("SELECT name FROM system.tables"):
            db = statement.split("database = '")[1].split("'")[0]
            return "\n".join(tables_in_db.get(db, []))
        return ""

    m.execute = execute
    m.ensure_reference_tables()
    return sql, frappe._logger.messages


def test_a_retired_database_is_dropped_only_when_it_is_empty():
    """konsolidat#226: the allocation removal dropped the four
    `epm_staging.allocation_*` tables but left the whole `epm_allocated`
    database behind on every existing stack — removing `CREATE DATABASE` from
    init-db.sql only stops a FRESH volume creating it, and DROP TABLE never
    removes the database.

    The rule this asserts is the safety one: a retired database is dropped
    ONLY when system.tables reports it holds nothing. A bare
    `DROP DATABASE IF EXISTS` issued every migrate would destroy, silently and
    unrecoverably, whatever anyone had since put in a database with that name.
    Delete the emptiness guard and the non-empty case below fails.
    """
    m, _ = _load_clickhouse()
    assert "epm_allocated" in m._RETIRED_DATABASES
    # a database may not be both retired and the home of a table we create
    for relation in (*m._REFERENCE_TABLE_DDL, *m._RAW_TABLE_DDL):
        assert relation.split(".")[0] not in m._RETIRED_DATABASES, relation

    # empty -> dropped
    sql, _ = _drop_db_probe({})
    assert "DROP DATABASE IF EXISTS epm_allocated" in sql
    # the emptiness is established by asking, not assumed
    probe = "SELECT name FROM system.tables WHERE database = 'epm_allocated'"
    assert probe in sql
    assert sql.index(probe) < sql.index("DROP DATABASE IF EXISTS epm_allocated")
    # ...and judged AFTER the retired tables are dropped, so a database whose
    # last tables this same migrate removes is seen empty on that run
    last_drop = max(i for i, s in enumerate(sql) if s.startswith("DROP TABLE"))
    assert sql.index(probe) > last_drop

    # non-empty -> left alone, and said so, naming what it found
    sql, warnings = _drop_db_probe({"epm_allocated": ["scratch", "keepme"]})
    assert not [s for s in sql if s.startswith("DROP DATABASE")], (
        "a database holding tables is not ours to delete")
    kept = [w for w in warnings if "epm_allocated" in w]
    assert kept, "leaving a non-empty retired database must be logged"
    assert "scratch" in kept[0] and "keepme" in kept[0], (
        f"the log must name the tables it found, got: {kept[0]}")


def test_no_unguarded_drop_database_anywhere_in_the_app():
    """Nothing in konsol may issue DROP DATABASE except the guarded cleanup
    above — a stray one in a patch or a script is the same unrecoverable
    mistake with a different author."""
    import pathlib

    offenders = []
    for path in pathlib.Path(APP_DIR).rglob("*.py"):
        if "/tests/" in str(path):
            continue
        for lineno, line in enumerate(path.read_text().splitlines(), 1):
            if "DROP DATABASE" not in line or line.lstrip().startswith("#"):
                continue
            if path.name == "clickhouse.py":
                continue  # the one guarded site, asserted above
            offenders.append(f"{path}:{lineno}: {line.strip()[:70]}")
    assert not offenders, offenders


# --- konsol#305 J05: one writer per warehouse table -------------------------

def _write_through_targets():
    """{table: [owner, ...]} for every string assigned to CH_TABLE or
    CH_STAGING_TABLE in a doctype controller (``*/doctype/*/*.py``)."""
    import ast
    import glob

    owners = {}
    for path in sorted(glob.glob(os.path.join(APP_DIR, "*", "doctype", "*", "*.py"))):
        with open(path) as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            if not any(n in ("CH_TABLE", "CH_STAGING_TABLE") for n in names):
                continue
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                owner = os.path.relpath(path, APP_DIR)
                owners.setdefault(node.value.value, [])
                if owner not in owners[node.value.value]:
                    owners[node.value.value].append(owner)
    return owners


def test_no_two_controllers_write_one_table():
    """konsol#305 J05 (Problems P12). reconcile_all re-syncs every
    write-through doctype with TRUNCATE+INSERT, so two controllers naming one
    table erase each other: the last writer wins, and Consolidation
    Adjustment at 0 rows would empty the journal's rows on every migrate."""
    owners = _write_through_targets()
    assert "epm_staging.consolidation_adjustments" in owners, sorted(owners)
    shared = {table: files for table, files in owners.items() if len(files) > 1}
    assert not shared, shared


def test_the_rates_table_has_one_owner_and_one_publisher():
    """konsol#592 T26: Group Exchange Rate is retired, so Rate Sheet alone
    declares the rates table, and publishes it through group_rates.publish_rates."""
    owners = _write_through_targets()
    assert owners["epm_staging.group_exchange_rates"] == ["consolidation/doctype/rate_sheet/rate_sheet.py"]
    with open(os.path.join(APP_DIR, "consolidation", "doctype", "rate_sheet", "rate_sheet.py")) as f:
        assert "return group_rates.publish_rates(force=force)" in f.read()


def _ddl_column_names(body):
    """Column names of a CREATE body '(c1 T, c2 Decimal(18,2) ...) ENGINE ...'."""
    inner = body[body.index("(") + 1:body.index(") ENGINE")]
    names, depth, current = [], 0, ""
    for ch in inner:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            names.append(current.strip().split()[0])
            current = ""
        else:
            current += ch
    if current.strip():
        names.append(current.strip().split()[0])
    return names


def test_the_journal_writes_only_declared_columns():
    """Every column the journal writes exists in J05a's DDL for the table,
    and in its order; created_at is left to the column's DEFAULT now()."""
    import ast

    cj_path = os.path.join(APP_DIR, "consolidation", "doctype",
                           "consolidation_journal", "consolidation_journal.py")
    with open(cj_path) as fh:
        ctrl = fh.read()
    ast.parse(ctrl)
    # konsolidat#245 option D: the column list is no longer a class attribute,
    # because the declared dimensions are per-site. resync_staging builds it and
    # the rows from ONE tuple (`dims`), which is what stops them diverging —
    # PR #324 review, finding 8, caught that this assertion had gone vacuous
    # when CH_STAGING_COLUMNS stopped being used.
    assert "journal_model.staging_columns(dims)" in ctrl, ctrl[-400:]
    assert "journal_model.staging_rows(headers, lines, declared=dims)" in ctrl, ctrl[-400:]
    assert "CH_STAGING_COLUMNS" not in ctrl, (
        "CH_STAGING_COLUMNS is dead: resync_staging builds the list from the "
        "declared dimensions. Remove it rather than leaving two column lists.")

    jm_path = os.path.join(APP_DIR, "close", "journal_model.py")
    spec = importlib.util.spec_from_file_location("journal_model_for_contract", jm_path)
    jm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jm)

    m, _ = _load_clickhouse()
    declared = _ddl_column_names(m._REFERENCE_TABLE_DDL[CA_TABLE])
    written = list(jm.STAGING_COLUMNS)
    missing = [c for c in written if c not in declared]
    assert not missing, missing
    assert written == [c for c in declared if c != "created_at"]


# --- a field-map value may be a callable (konsol#592 T21) -------------------
#
# After Rate Sheet pair 1, Budget Cycle and its siblings write `rate_set` as
# the constant "CONSTANT": the doctype field is dropped, so the column cannot
# name a doc field. A callable value computes the column from the row.

class _Computed2:
    CH_TABLE = "epm_staging.budget_cycles"
    CH_FIELD_MAP = {"cycle": "cycle", "rate_set": lambda row: "CONSTANT"}
    CH_STAGING_TABLE = "epm_staging.budget_cycles_staging"
    CH_STAGING_FIELD_MAP = {"cycle": "cycle", "label": lambda row: row["cycle"] + "!"}


def _capture_inserts(m):
    sql = []
    m.execute = lambda s, params=None: sql.append(s) or ""
    return sql


def _cycle_docs():
    return {"Budget Cycle": [
        {"cycle": "FY26", "modified": datetime.datetime(2026, 9, 11, 8, 0, 0)}]}


def test_callable_value():
    """sync_doctype_filtered calls a callable with the row and writes its
    result; a string still names a doc field."""
    m, frappe = _load_clickhouse(docs=_cycle_docs())
    sql = _capture_inserts(m)
    m.sync_doctype_filtered("Budget Cycle", "epm_staging.budget_cycles",
                            _Computed2.CH_FIELD_MAP, force=True)
    inserts = [s for s in sql if s.startswith("INSERT INTO epm_staging.budget_cycles")]
    assert inserts, sql
    assert "('FY26', 'CONSTANT')" in inserts[0], inserts[0]


def test_callable_is_never_requested_as_a_database_field():
    """The callable is not a column of the doctype: get_all must not be asked
    for it, or the query fails on a field that does not exist."""
    m, frappe = _load_clickhouse(docs=_cycle_docs())
    asked = []
    orig = frappe.get_all
    frappe.get_all = lambda dt, **kw: asked.append(kw.get("fields")) or orig(dt, **kw)
    _capture_inserts(m)
    m.sync_doctype_filtered("Budget Cycle", "epm_staging.budget_cycles",
                            _Computed2.CH_FIELD_MAP, force=True)
    assert asked == [["cycle", "modified"]], asked


def test_callable_value_through_sync_doctype():
    """sync_doctype (the hook path, and what reconcile calls) passes the map on."""
    m, _ = _load_clickhouse(docs=_cycle_docs(), controllers={"Budget Cycle": _Computed2})
    sql = _capture_inserts(m)
    m.sync_doctype("Budget Cycle", _Computed2.CH_TABLE, _Computed2.CH_FIELD_MAP, force=True)
    assert any("('FY26', 'CONSTANT')" in s for s in sql), sql


def test_callable_value_through_reconcile_for_both_maps():
    """reconcile_all's loop syncs CH_FIELD_MAP and CH_STAGING_FIELD_MAP with
    sync_doctype; a callable works in each."""
    m, _ = _load_clickhouse(docs=_cycle_docs(), controllers={"Budget Cycle": _Computed2})
    sql = _capture_inserts(m)
    m._write_through_doctypes = lambda: ["Budget Cycle"]
    m._reconcile_tables()
    assert any("INTO epm_staging.budget_cycles_sync_tmp " in s and "('FY26', 'CONSTANT')" in s
               for s in sql), sql
    assert any("INTO epm_staging.budget_cycles_staging_sync_tmp " in s and "('FY26', 'FY26!')" in s
               for s in sql), sql


def test_callable_value_through_after_commit_hook_path():
    """sync_doctype_after_commit queues a partial of sync_doctype with the same
    map; running it writes the computed column."""
    m, frappe = _load_clickhouse(docs=_cycle_docs(), controllers={"Budget Cycle": _Computed2})
    queued = []
    frappe.db.after_commit = types.SimpleNamespace(add=queued.append, _functions=queued)
    sql = _capture_inserts(m)
    m.sync_doctype_after_commit("Budget Cycle", _Computed2.CH_TABLE, _Computed2.CH_FIELD_MAP)
    assert len(queued) == 1
    queued[0]()
    assert any("('FY26', 'CONSTANT')" in s for s in sql), sql


def test_string_values_unchanged_beside_a_callable():
    m, _ = _load_clickhouse(docs=_cycle_docs())
    sql = _capture_inserts(m)
    m.sync_doctype_filtered("Budget Cycle", "epm_staging.budget_cycles",
                            {"cycle": "cycle"}, force=True)
    assert any("('FY26')" in s for s in sql), sql
