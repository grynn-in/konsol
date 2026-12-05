"""Consolidation Group carries the Consolidation Policy and the declared
accounts (konsolidat#198, design 1 and 1a).

The group root is where policy is configured, with no defaults: the JSON gets
a Consolidation Policy tab (Framework / Goodwill and Costs / Acquisition
Accounts), `goodwill_method` keeps its name and becomes the NCI Measurement,
and the controller refuses an incomplete policy once the group has a Business
Combination and an account that is not a Published leaf of the chart. Every
policy value and account code travels to `epm_gold.consolidation_groups`
through CH_FIELD_MAP, in the DDL's column order (the DDL itself is pinned in
test_write_through_contract.py).
"""
import ast
import contextlib
import importlib.util
import json
import os
import sys
import types

import konsol.consolidation_policy_model as P

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(APP_DIR, "consolidation", "doctype", "consolidation_group")
JSON_PATH = os.path.join(FOLDER, "consolidation_group.json")
PY_PATH = os.path.join(FOLDER, "consolidation_group.py")

ROOT_ONLY = "eval:doc.is_group"

#: The warehouse columns from `nci_measurement` on, in DDL order.
NEW_COLUMNS = (
    "nci_measurement", "accounting_framework", "framework_note", "goodwill_treatment",
    "goodwill_amortisation_years", "acquisition_costs_treatment", "measurement_period",
    "bargain_purchase",
) + tuple(f for f in P.ACCOUNT_FIELDS if f != "exit_gain_loss_account") + (
    # konsolidat#171: added after the accounts, where _ADDED_COLUMNS puts it on
    # an existing table, so a fresh table and an upgraded one have the same
    # column order. konsolidat#335 then appends exit_gain_loss_account,
    # konsol#552 budget_exit_treatment, and konsolidat#209 the declared
    # materiality floor last.
    "partial_period_treatment", "exit_gain_loss_account", "budget_exit_treatment",
    "materiality_floor",
)

SELECT_OPTIONS = {
    "accounting_framework": "IFRS\nUS GAAP\nLocal",
    "goodwill_method": "partial\nfull",
    "goodwill_treatment": "Impairment only\nAmortise",
    "acquisition_costs_treatment": "Expense\nCapitalise",
    "measurement_period": "Off\n12 months",
    "bargain_purchase": "Recognise gain\nRefuse",
    "partial_period_treatment": "\nWhole period\nPro-rate by days\nStub trial balance",
}


def _meta():
    with open(JSON_PATH) as f:
        return json.load(f)


def _fields():
    return {f["fieldname"]: f for f in _meta()["fields"]}


def _source():
    with open(PY_PATH) as f:
        return f.read()


def _body(source, name):
    """The text of one method, up to the next def."""
    return source.split(f"def {name}(")[1].split("\n    def ")[0]


# --- the JSON ---------------------------------------------------------------

def test_goodwill_method_keeps_its_name_and_is_the_nci_measurement():
    """The column and the fieldname stay (dbt reads it); the label says what
    it measures, and there is no default — policy is chosen, not assumed."""
    f = _fields()["goodwill_method"]
    assert f["fieldtype"] == "Select"
    assert f["label"] == P.LABELS["goodwill_method"] == "NCI Measurement"
    assert f["options"] == "partial\nfull"
    assert "default" not in f
    # PR #202 review, finding 9: the description names the option as the
    # Select spells it, so "full" here is the value the user picks.
    assert f["description"] == (
        "Partial: NCI at its share of fair-value net assets. Full: NCI at fair value, "
        "goodwill includes its share. Under US GAAP set NCI Measurement to full.")
    assert "set NCI Measurement to full" in f["description"]
    assert "to Full" not in f["description"]


def test_the_policy_lives_in_its_own_tab_in_four_labelled_sections():
    fields = _meta()["fields"]
    order = [f["fieldname"] for f in fields]
    by_name = {f["fieldname"]: f for f in fields}
    tab = by_name["tab_policy"]
    assert tab["fieldtype"] == "Tab Break" and tab["label"] == "Consolidation Policy"
    tab_at = order.index("tab_policy")
    sections = [(order.index(f["fieldname"]), f["label"]) for f in fields
                if f["fieldtype"] == "Section Break" and order.index(f["fieldname"]) > tab_at]
    # konsol#117 pair 1 (task D): the Method Declarations child table is the
    # fourth section, after the accounts (test_consolidation_method_declaration.py).
    assert [label for _i, label in sections] == [
        "Framework", "Goodwill and Costs", "Acquisition Accounts", "Method Declarations"]
    framework_at, costs_at, accounts_at, declarations_at = [i for i, _l in sections]
    # each field sits in its section, after the tab
    assert framework_at < order.index("accounting_framework") < order.index("framework_note") < costs_at
    for fn in ("goodwill_treatment", "goodwill_amortisation_years", "acquisition_costs_treatment",
               "measurement_period", "bargain_purchase", "partial_period_treatment"):
        assert costs_at < order.index(fn) < accounts_at, fn
    for fn in P.ACCOUNT_FIELDS:
        assert accounts_at < order.index(fn) < declarations_at, fn
    # the settings that stay in the Settings section are not in the tab
    for fn in ("goodwill_method", "ic_difference_account", "ic_difference_tolerance"):
        assert order.index(fn) < tab_at, fn


def test_framework_fields():
    fields = _fields()
    fw = fields["accounting_framework"]
    assert fw["fieldtype"] == "Select" and fw["options"] == SELECT_OPTIONS["accounting_framework"]
    assert fw["depends_on"] == ROOT_ONLY
    note = fields["framework_note"]
    assert note["fieldtype"] == "Small Text"
    assert note["mandatory_depends_on"] == 'eval:doc.accounting_framework=="Local"'
    assert note["depends_on"] == ROOT_ONLY


def test_goodwill_and_costs_fields():
    fields = _fields()
    for fn in ("goodwill_treatment", "acquisition_costs_treatment", "measurement_period", "bargain_purchase", "partial_period_treatment"):
        assert fields[fn]["fieldtype"] == "Select", fn
        assert fields[fn]["options"] == SELECT_OPTIONS[fn], fn
        assert fields[fn]["depends_on"] == ROOT_ONLY, fn
    years = fields["goodwill_amortisation_years"]
    assert years["fieldtype"] == "Int"
    assert years["mandatory_depends_on"] == 'eval:doc.goodwill_treatment=="Amortise"'
    assert years["depends_on"] == ROOT_ONLY


def test_select_options_are_exactly_the_rule_modules():
    """The UI and the rule module agree on every allowed value, so a value the
    form offers is never one validate() refuses."""
    fields = _fields()
    allowed = {
        "accounting_framework": P.FRAMEWORKS, "goodwill_method": P.NCI,
        "goodwill_treatment": P.GOODWILL_TREATMENTS, "acquisition_costs_treatment": P.COST_TREATMENTS,
        "measurement_period": P.MEASUREMENT_PERIODS, "bargain_purchase": P.BARGAIN,
        "partial_period_treatment": P.PARTIAL_PERIOD_TREATMENTS,
    }
    blank_first = {"partial_period_treatment"}   # declared, never defaulted (live A/B 5 Dec 2026)
    for fn, options in allowed.items():
        assert fields[fn]["options"].split("\n") == ([""] if fn in blank_first else []) + list(options), fn


def test_the_nine_declared_accounts_link_to_the_chart():
    fields = _fields()
    for fn in P.ACCOUNT_FIELDS:
        f = fields[fn]
        assert f["fieldtype"] == "Link" and f["options"] == "Main Account", fn
        assert f["label"] == P.LABELS[fn], fn
        assert f.get("description"), f"{fn}: say what is posted there"
        assert f["depends_on"] == ROOT_ONLY, fn


def test_the_settlement_account_is_labelled_for_all_deal_cash():
    """The group settles ALL deal cash on `disposal_proceeds_account`
    (disposal proceeds in, acquisition costs out), so the form calls it the
    Deal Settlement Account. The fieldname and warehouse column keep their
    spelling: the DDL is pinned in both repos."""
    f = _fields()["disposal_proceeds_account"]
    assert f["label"] == "Deal Settlement Account" == P.LABELS["disposal_proceeds_account"]
    assert f["description"] == (
        "Where the group settles deal cash: disposal proceeds are debited here "
        "and acquisition costs credited here.")


def test_labels_match_the_rule_module_and_nothing_is_required_or_defaulted():
    """The sentences validate() throws name the fields by these labels. Nothing
    is `reqd`: the policy is required once the group has a deal, which the
    controller enforces; and nothing has a default."""
    fields = _fields()
    for fn in P.POLICY_FIELDS + P.ACCOUNT_FIELDS:
        assert fields[fn]["label"] == P.LABELS[fn], fn
        assert not fields[fn].get("reqd"), fn
        assert "default" not in fields[fn], fn


# --- the controller ---------------------------------------------------------

class Refused(Exception):
    pass


def _load():
    frappe = types.ModuleType("frappe")

    def throw(msg, *a, **k):
        raise Refused(msg)

    frappe.throw = throw
    nested = types.ModuleType("frappe.utils.nestedset")
    # F8: on_trash calls super().on_trash() (Frappe's tree check); the stub
    # records that it ran so a test can see the order.
    nested.NestedSet = type("NestedSet", (), {
        "on_trash": lambda self, *a, **k: self.__dict__.setdefault("_tree_checked", []).append(True),
    })
    ch = types.ModuleType("konsol.clickhouse")
    ch.after_commit_once = ch.sync_doctype_after_commit = ch.sync_table = lambda *a, **k: None
    stubs = {"frappe": frappe, "frappe.utils": types.ModuleType("frappe.utils"),
             "frappe.utils.nestedset": nested, "konsol.clickhouse": ch}
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("cg_policy_under_test", PY_PATH)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


M = _load()


def test_ch_field_map_follows_the_ddl_column_order():
    """CH_FIELD_MAP is {warehouse column: doctype field}, in the DDL's order;
    the write-through sends values positionally."""
    items = list(M.ConsolidationGroup.CH_FIELD_MAP.items())
    assert items[:6] == [
        ("consolidation_group", "consolidation_group"), ("data_area_id", "data_area_id"),
        ("entity_name", "entity_name"), ("reporting_currency", "reporting_currency"),
        ("ic_difference_account", "ic_difference_account"),
        ("ic_difference_tolerance", "ic_difference_tolerance"),
    ]
    # konsol#226: the column nci_measurement is read from goodwill_method.
    assert items[6] == ("nci_measurement", "goodwill_method")
    assert items[7:] == [(c, c) for c in NEW_COLUMNS[1:]]
    assert [c for c, _f in items[6:]] == list(NEW_COLUMNS)


def _ddl_columns(table):
    """The column names of one `_REFERENCE_TABLE_DDL` table, read from
    clickhouse.py's source (the dict is a literal; importing the module needs
    frappe and requests)."""
    with open(os.path.join(APP_DIR, "clickhouse.py")) as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and getattr(node.targets[0], "id", None) == "_REFERENCE_TABLE_DDL"):
            ddl = ast.literal_eval(node.value)[table]
            break
    else:
        raise AssertionError("_REFERENCE_TABLE_DDL not found in clickhouse.py")
    inside = ddl[ddl.index("(") + 1:ddl.rindex(") ENGINE")]
    return [part.split()[0] for part in inside.split(",")]


def test_field_map_reads_real_fields_into_real_columns():
    """konsol#226: the sync SELECTs each VALUE from MariaDB and writes it to
    its KEY in ClickHouse, so every value is a doctype field and every key a
    warehouse column. The reversed nci_measurement pair made every sync fail
    with "Unknown column 'nci_measurement'", and reconcile_all swallowed it."""
    fields = set(_fields())
    columns = _ddl_columns(M.ConsolidationGroup.CH_TABLE)
    assert M.ConsolidationGroup.CH_TABLE == "epm_gold.consolidation_groups"
    assert "nci_measurement" in columns and "goodwill_method" in fields
    field_map = M.ConsolidationGroup.CH_FIELD_MAP
    not_fields = [v for v in field_map.values() if v not in fields]
    assert not not_fields, f"CH_FIELD_MAP values that are not doctype fields: {not_fields}"
    not_columns = [k for k in field_map if k not in columns]
    assert not not_columns, f"CH_FIELD_MAP keys that are not warehouse columns: {not_columns}"


def test_validate_runs_the_policy_check_guarded_on_the_deal_table():
    """P3 creates Business Combination later; until then (and on a stack mid
    migrate) the table may not exist, so has_deals is read only when it does."""
    src = _source()
    assert "self._validate_policy()" in _body(src, "validate")
    body = _body(src, "_validate_policy")
    assert "policy_problems(" in body
    assert 'table_exists("Business Combination")' in body
    assert '"Business Combination"' in body and '"docstatus": ["<", 2]' in body


def test_a_disposal_is_a_deal_too_behind_the_same_guard():
    """PR #202 review, finding 8: a group whose only deal is a Business
    Disposal needs its policy (the disposal posts to the declared accounts)
    just as one with a Business Combination does, and the table is read only
    when it exists, for the same migrate reason."""
    body = _body(_source(), "_validate_policy")
    assert 'table_exists("Business Disposal")' in body
    assert '"Business Disposal"' in body


@contextlib.contextmanager
def _facts(deal_table=True, deals=(), accounts=None, disposal_table=True, disposals=()):
    """What the check reads: whether the deal tables exist, which groups have
    a live Business Combination (`deals`) or Business Disposal (`disposals`),
    and the chart (`accounts`: code → (status, is_group); None means the
    chart must not be read)."""
    reads = []
    tables = {"Business Combination": deal_table, "Business Disposal": disposal_table}
    live = {"Business Combination": ("BC", deals), "Business Disposal": ("BD", disposals)}

    def table_exists(name):
        return tables.get(name, True)

    def exists(doctype, filters=None):
        assert doctype in live, doctype
        assert tables[doctype], f"{doctype} was read although its table does not exist"
        assert filters["docstatus"] == ["<", 2], filters
        prefix, groups = live[doctype]
        return f"{prefix}-{filters['consolidation_group']}" if filters["consolidation_group"] in groups else None

    def get_value(doctype, name, fields):
        assert doctype == "Main Account" and accounts is not None, "the chart was read"
        reads.append(name)
        return accounts.get(name)

    M.frappe.db = types.SimpleNamespace(table_exists=table_exists, exists=exists, get_value=get_value)
    yield reads


IFRS_PARTIAL = {
    "accounting_framework": "IFRS",
    "goodwill_method": "partial",
    "goodwill_treatment": "Impairment only",
    "acquisition_costs_treatment": "Expense",
    "measurement_period": "Off",
    "bargain_purchase": "Recognise gain",
    "partial_period_treatment": "Whole period",
}


def _root(is_group=1, data_area_id="", **values):
    d = M.ConsolidationGroup()
    d.consolidation_group = "ZZGRP"
    d.is_group, d.data_area_id = is_group, data_area_id
    for k, v in values.items():
        setattr(d, k, v)
    return d


def _refused(d, needle):
    try:
        d._validate_policy()
    except Refused as e:
        assert needle in str(e), str(e)
        return
    raise AssertionError(f"not refused: {needle}")


def test_an_empty_policy_is_fine_until_the_group_has_a_deal():
    with _facts(deals=()):
        _root()._validate_policy()
    with _facts(deal_table=False):
        _root()._validate_policy()
    with _facts(deals={"ZZGRP"}):
        _refused(_root(), "Consolidation Policy: Accounting Framework is required once the group has a Business Combination")


def test_a_group_with_only_a_disposal_needs_its_policy_too():
    """Finding 8: `has_deals` counts Business Disposal rows as well."""
    with _facts(deals=(), disposals={"ZZGRP"}):
        _refused(_root(), "Consolidation Policy: Accounting Framework is required")
    # another group's disposal is not this group's deal
    with _facts(deals=(), disposals={"ZZOTHER"}):
        _root()._validate_policy()
    # the disposal table may not exist yet (mid migrate): not read, not a deal
    with _facts(deals=(), disposal_table=False, disposals={"ZZGRP"}):
        _root()._validate_policy()
    # neither table yet
    with _facts(deal_table=False, disposal_table=False, deals={"ZZGRP"}, disposals={"ZZGRP"}):
        _root()._validate_policy()
    # a complete policy passes whichever kind of deal the group has
    with _facts(deals=(), disposals={"ZZGRP"}, accounts=None):
        _root(**IFRS_PARTIAL)._validate_policy()


def test_the_framework_constrains_the_choices():
    with _facts():
        _refused(_root(**dict(IFRS_PARTIAL, accounting_framework="US GAAP")),
                 "US GAAP measures non-controlling interest at fair value")
        _refused(_root(**dict(IFRS_PARTIAL, goodwill_treatment="Amortise")), "IFRS does not amortise goodwill")
        _refused(_root(**dict(IFRS_PARTIAL, accounting_framework="Local")), "must carry a Framework Note")
        _root(**dict(IFRS_PARTIAL, accounting_framework="US GAAP", goodwill_method="full"))._validate_policy()


def test_a_set_account_must_be_a_published_leaf_of_the_chart():
    chart = {"1800": ("Published", 0), "1000": ("Published", 1), "1900": ("Draft", 0)}
    with _facts(accounts=chart) as reads:
        _root(**IFRS_PARTIAL, goodwill_account="1800")._validate_policy()
        assert reads == ["1800"]
        _refused(_root(**IFRS_PARTIAL, goodwill_account="1000"),
                 'Goodwill Account "1000" is not a Published leaf')
        _refused(_root(**IFRS_PARTIAL, nci_account="1900"),
                 'Non-controlling Interest Account "1900" is not a Published leaf')
        _refused(_root(**IFRS_PARTIAL, investment_account="9999"),
                 'Investment in Subsidiaries Account "9999" is not a Published leaf')
    # blank accounts are not looked up: they become required only per deal
    with _facts(accounts=None):
        _root(**IFRS_PARTIAL)._validate_policy()


def test_only_a_group_node_carries_a_policy():
    """The fields are shown on group nodes only (depends_on is_group); an
    entity leaf is not checked, whatever the deal table says."""
    with _facts(deals={"ZZGRP"}, accounts=None):
        _root(is_group=0, data_area_id="ZZA")._validate_policy()


# --- F8 (#290): a node an Ownership Period names cannot vanish or re-key -------
#
# Ownership Period.consolidation_group is Data, not a Link (a node's name is
# CG-{group}-{entity}), so Frappe's link check never sees it. Deleting the node,
# or changing the pair that names it, leaves ownership that covers nothing.

#: What frappe.get_all answers for Ownership Period: (group, entity) → rows.
#: Each row is (name, docstatus). The stub applies the controller's filters.
_OPS = {
    ("ZZGRP", "ZZA"): [("OP-ZZGRP-ZZA-2025-01-01", 1)],
    ("ZZGRP", ""): [("OP-ZZGRP--2025-01-01", 0)],
}


@contextlib.contextmanager
def _ownership(ops=None):
    """Stub frappe.get_all for Ownership Period. A blank entity must be asked
    for with ["is", "not set"]: a blank Link is NULL, so {"data_area_id": ""}
    would match no group node (the trap ownership_period._BLANK names)."""
    ops = _OPS if ops is None else ops
    asked = []

    def get_all(doctype, filters=None, pluck=None, **k):
        assert doctype == "Ownership Period", doctype
        asked.append(filters)
        entity = filters["data_area_id"]
        if entity == ["is", "not set"]:
            entity = ""
        else:
            assert isinstance(entity, str) and entity, f"blank entity not asked as is-not-set: {entity!r}"
        assert filters["docstatus"] == ["<", 2], filters
        rows = [n for n, ds in ops.get((filters["consolidation_group"], entity), []) if ds < 2]
        assert pluck == "name", pluck
        return rows

    old = getattr(M.frappe, "get_all", None)
    M.frappe.get_all = get_all
    M.frappe.db = types.SimpleNamespace(exists=lambda *a, **k: None,
                                        table_exists=lambda *a, **k: False)
    try:
        yield asked
    finally:
        if old is None:
            del M.frappe.get_all
        else:
            M.frappe.get_all = old


def _node(group="ZZGRP", entity="ZZA", is_group=0, before=None):
    d = M.ConsolidationGroup()
    d.name = f"CG-{group}-{entity}"
    d.consolidation_group, d.data_area_id, d.is_group = group, entity, is_group
    d.reporting_currency = "EUR" if (is_group or not entity) else ""
    d.ic_difference_account, d.ic_difference_tolerance = "", 0
    d.get_doc_before_save = lambda: before
    return d


def _refusal(fn):
    try:
        fn()
    except Refused as e:
        return str(e)
    raise AssertionError("not refused")


def test_f8_deleting_a_node_an_ownership_period_names_is_refused_naming_it():
    with _ownership():
        d = _node()
        msg = _refusal(d.on_trash)
    assert msg == (
        "Consolidation Group node CG-ZZGRP-ZZA is named by Ownership Period "
        "OP-ZZGRP-ZZA-2025-01-01. Cancel or delete those periods first: deleting "
        "the node would leave ownership that covers nothing.")


def test_f8_a_draft_period_blocks_the_delete_too_and_a_blank_entity_is_asked_as_not_set():
    with _ownership() as asked:
        msg = _refusal(_node(entity="", is_group=1).on_trash)
    assert "OP-ZZGRP--2025-01-01" in msg
    assert asked[-1]["data_area_id"] == ["is", "not set"]


def test_f8_a_node_no_period_names_is_deleted_after_the_tree_check():
    # only a cancelled period names it: cancelled ownership covers nothing anyway
    with _ownership({("ZZGRP", "ZZA"): [("OP-ZZGRP-ZZA-2024-01-01", 2)]}):
        d = _node()
        d.on_trash()
    assert d._tree_checked == [True]
    with _ownership({}):
        d = _node(entity="ZZB")
        d.on_trash()
    assert d._tree_checked == [True]


def _saved(group="ZZGRP", entity="ZZA"):
    return types.SimpleNamespace(consolidation_group=group, data_area_id=entity)


def test_f8_changing_the_group_of_a_saved_node_a_period_names_is_refused():
    with _ownership():
        d = _node(group="ZZNEW", before=_saved())
        msg = _refusal(d.validate)
    assert msg == (
        "Consolidation Group node CG-ZZNEW-ZZA is named by Ownership Period "
        "OP-ZZGRP-ZZA-2025-01-01 as ZZGRP / ZZA. Cancel or delete those periods "
        "first: changing the node's group or entity would leave ownership that "
        "covers nothing.")


def test_f8_changing_the_entity_of_a_saved_node_a_period_names_is_refused():
    with _ownership():
        d = _node(entity="ZZB", before=_saved())
        msg = _refusal(d.validate)
    assert "OP-ZZGRP-ZZA-2025-01-01 as ZZGRP / ZZA" in msg


def test_f8_a_group_node_rekey_is_refused_and_blank_spellings_are_no_change():
    with _ownership() as asked:
        d = _node(group="ZZNEW", entity="", is_group=1, before=_saved(entity=None))
        msg = _refusal(d.validate)
    assert "OP-ZZGRP--2025-01-01 as ZZGRP / (group node)" in msg
    assert asked[-1]["data_area_id"] == ["is", "not set"]
    # None before and "" now is the same blank entity: not a re-key, nothing read
    with _ownership() as asked:
        _node(entity="", is_group=1, before=_saved(entity=None)).validate()
    assert asked == []


def test_f8_a_new_node_an_unchanged_node_and_an_unnamed_rekey_pass():
    with _ownership() as asked:
        _node(before=None).validate()                 # new: nothing to orphan
        _node(before=_saved()).validate()             # unchanged pair
        assert asked == []
    with _ownership({}):
        _node(group="ZZNEW", before=_saved()).validate()   # nobody names the old pair


def test_partial_period_treatment_has_no_default_and_says_what_each_value_does():
    """konsolidat#171: declared by the group, never chosen by konsol. No default,
    no mandatory flag (it is required once a Business Combination exists, by
    validate()), and the help text names each value and the even-accrual assumption."""
    f = _fields()["partial_period_treatment"]
    assert f["label"] == P.LABELS["partial_period_treatment"] == "Partial Period Treatment"
    assert "default" not in f and not f.get("reqd")
    desc = f["description"]
    for text in ("Whole period", "Pro-rate by days", "Stub trial balance", "even accrual", "acquisition date"):
        assert text in desc, text


def test_partial_period_treatment_is_the_fourth_to_last_warehouse_column():
    """konsolidat#335, konsol#552 and konsolidat#209 each appended one column after it."""
    assert NEW_COLUMNS[-4] == "partial_period_treatment"
    assert _ddl_columns("epm_gold.consolidation_groups")[-4] == "partial_period_treatment"
    assert _source().count('"partial_period_treatment": "partial_period_treatment"') == 1


def test_exit_gain_loss_account_is_declared_optional_and_the_third_to_last_warehouse_column():
    """konsolidat#335: the account an Ownership Period's bare end posts to. Not
    reqd here (konsol#K2 adds the conditional requirement); may equal the
    disposal account. konsol#552 and konsolidat#209 appended one column each."""
    assert NEW_COLUMNS[-3] == "exit_gain_loss_account"
    assert _ddl_columns("epm_gold.consolidation_groups")[-3] == "exit_gain_loss_account"
    assert _source().count('"exit_gain_loss_account": "exit_gain_loss_account"') == 1
    assert P.ACCOUNT_FIELDS[-1] == "exit_gain_loss_account"
    assert P.LABELS["exit_gain_loss_account"] == "Exit Gain/Loss Account"
    f = _fields()["exit_gain_loss_account"]
    assert f["fieldtype"] == "Link" and f["options"] == "Main Account" and not f.get("reqd")
    assert f["label"] == "Exit Gain/Loss Account"
    assert f["description"] == (
        "Posts the gain or loss when an Ownership Period ends without a Business "
        "Disposal (konsolidat#335). May be the same account as the disposal gain/loss account.")


def test_budget_exit_treatment_is_declared_after_partial_period_without_default():
    """konsol#552 K2: a Select on the root, no default, not reqd (the build
    refuses blank when an exit falls in an approved budget year)."""
    names = [f["fieldname"] for f in _meta()["fields"]]
    assert names.index("budget_exit_treatment") == names.index("partial_period_treatment") + 1
    f = _fields()["budget_exit_treatment"]
    assert f["fieldtype"] == "Select"
    assert f["label"] == P.LABELS["budget_exit_treatment"] == "Budget Exit Treatment"
    assert f["options"] == "\nFollow ownership\nAs approved, scope line"
    assert f["depends_on"] == ROOT_ONLY
    assert "default" not in f and not f.get("reqd")
    assert f["description"] == (
        "How the budget treats an entity that leaves the group inside a budget year "
        "(konsol#552). Follow ownership: the budget derecognises the entity at its exit, "
        "like actuals. Required by the build when an exit falls in a year with an approved "
        "Budget Cycle. 'As approved, scope line' is not built yet.")


def test_save_refuses_as_approved_scope_line_by_its_sentence():
    with _facts(deals=()):
        _root(budget_exit_treatment="Follow ownership")._validate_policy()
        _root(budget_exit_treatment="")._validate_policy()
        _refused(_root(budget_exit_treatment="As approved, scope line"),
                 'Budget Exit Treatment "As approved, scope line" is not built yet')


def test_materiality_floor_is_the_last_warehouse_column():
    """konsolidat#209 option B (Deepak Pai, 27 Nov 2026): the root's declared floor
    is last in the column map, the DDL and _ADDED_COLUMNS; konsol#552 K3's
    budget_exit_treatment moves to second to last."""
    assert NEW_COLUMNS[-1] == "materiality_floor"
    assert NEW_COLUMNS[-2] == "budget_exit_treatment"
    cols = _ddl_columns("epm_gold.consolidation_groups")
    assert cols[-1] == "materiality_floor" and cols[-2] == "budget_exit_treatment"
    assert _source().count('"materiality_floor": "materiality_floor"') == 1
    assert _source().count('"budget_exit_treatment": "budget_exit_treatment"') == 1


# --- konsolidat#209: the group's materiality floor ----------------------------

def test_materiality_floor_is_declared_on_the_root_without_default():
    """konsolidat#209 (policy Deepak Pai, 18 Sep 2026; mechanism option B,
    27 Nov 2026): a Float on the group's node without an entity, beside the
    intercompany tolerance it must not overload, no default. Blank means half
    the smallest unit of the reporting currency, which the help text says."""
    names = [f["fieldname"] for f in _meta()["fields"]]
    assert names.index("materiality_floor") == names.index("ic_difference_tolerance") + 1
    assert names.index("materiality_floor") < names.index("tab_policy")
    f = _fields()["materiality_floor"]
    assert f["fieldtype"] == "Float"
    assert f["label"] == "Materiality Floor"
    # read where consolidation reads the reporting currency: the node with no entity
    assert f["depends_on"] == "eval:!doc.data_area_id"
    assert "default" not in f and not f.get("reqd")
    for phrase in ("konsolidat#209", "reporting currency", "Leave blank", "half the smallest unit",
                   "ISO Currency", "gold_materiality_floor", "zero-decimal", "three-decimal"):
        assert phrase in f["description"], phrase


def _floor_refused(d, needle):
    try:
        d._validate_materiality_floor()
    except Refused as e:
        assert needle in str(e), str(e)
        return
    raise AssertionError(f"not refused: {needle}")


def test_a_materiality_floor_belongs_to_the_group_node_without_an_entity():
    """The warehouse reads the floor from the root row (data_area_id = ''),
    as it does the reporting currency and the intercompany settings; a value
    anywhere else would be ignored silently, so it is refused there."""
    _root(materiality_floor=0.5)._validate_materiality_floor()
    _root(materiality_floor=0)._validate_materiality_floor()
    _root(materiality_floor=None)._validate_materiality_floor()
    # an entity row, and a group node that also carries an entity
    _root(is_group=0, data_area_id="ZZA", materiality_floor=0)._validate_materiality_floor()
    _floor_refused(_root(is_group=0, data_area_id="ZZA", materiality_floor=0.5), "node without an entity")
    _floor_refused(_root(is_group=1, data_area_id="ZZA", materiality_floor=0.5), "node without an entity")


def test_a_negative_materiality_floor_is_refused():
    _floor_refused(_root(materiality_floor=-0.01), "cannot be negative")


def test_validate_runs_the_materiality_floor_check():
    src = _source()
    assert "self._validate_materiality_floor()" in src
    assert src.index("def validate(self):") < src.index("self._validate_materiality_floor()")


# --- konsol#552 K7: a root's budget policy also requests the scenarios build --

BUDGET_POLICY_FIELDS = ("budget_exit_treatment", "partial_period_treatment", "exit_gain_loss_account",
                        "disposal_gain_loss_account", "nci_account")


@contextlib.contextmanager
def _build_requests():
    """konsol.tasks stubbed: yields the (doctype, name, method, scope)
    requests the controller makes itself (scope None is the mapped one, which
    hooks.py requests on every save)."""
    made = []
    tasks = types.ModuleType("konsol.tasks")
    tasks.queue_consolidation_build = lambda doc, method, scope=None: made.append(
        (doc.doctype, doc.name, method, scope))
    saved = sys.modules.get("konsol.tasks")
    sys.modules["konsol.tasks"] = tasks
    try:
        yield made
    finally:
        if saved is None:
            sys.modules.pop("konsol.tasks", None)
        else:
            sys.modules["konsol.tasks"] = saved


def _saved_group(changed=(), parent=None, new=False):
    """A group as on_update sees it: ``changed`` are the fields whose value
    differs from the saved copy (Frappe's has_value_changed)."""
    d = _root(parent_consolidation_group=parent)
    d.doctype, d.name = "Consolidation Group", "CG-ZZGRP-"
    d.has_value_changed = lambda field: field in changed
    d.budget_exit_treatment = "Follow ownership"   # a root with a policy
    d.get_doc_before_save = lambda: None if new else _Before(d, changed)
    return d


class _Before:
    """The saved copy: a changed field held another value, the rest the same."""

    def __init__(self, doc, changed):
        self._doc, self._changed = doc, changed

    def get(self, field):
        return "ZZOLD" if field in self._changed else getattr(self._doc, field, None)


def test_a_root_policy_change_also_requests_the_scenarios_build():
    """The budget reads these five from the root, and its consolidated layers
    are in the scenarios domain, which the consolidation build (requested by
    hooks.py) does not reach. Each one alone adds the request."""
    for field in BUDGET_POLICY_FIELDS:
        with _build_requests() as made:
            _saved_group(changed=(field,))._request_budget_rebuild("on_update")
        assert made == [("Consolidation Group", "CG-ZZGRP-", "on_update", "scenarios")], (field, made)


def test_the_five_fields_are_the_ones_the_warehouse_receives():
    """A guard on the list: each is a real field and a synced column."""
    assert set(BUDGET_POLICY_FIELDS) <= set(_fields())
    assert set(BUDGET_POLICY_FIELDS) <= set(M.ConsolidationGroup.CH_FIELD_MAP.values())
    assert tuple(M.ConsolidationGroup.BUDGET_POLICY_FIELDS) == BUDGET_POLICY_FIELDS


def test_an_unrelated_group_change_adds_no_scenarios_request():
    with _build_requests() as made:
        _saved_group(changed=("entity_name", "reporting_currency", "goodwill_method",
                              "ic_difference_account", "goodwill_account"))._request_budget_rebuild("on_update")
        _saved_group(changed=())._request_budget_rebuild("on_update")
    assert made == []


def test_an_entity_node_never_requests_it():
    """dbt reads a policy from every group node that names no entity; a node
    that names an entity (or is not a group) is no policy root, even if one of
    the five fields somehow changed on it."""
    with _build_requests() as made:
        d = _saved_group(changed=BUDGET_POLICY_FIELDS)
        d.data_area_id = "ZZ01"
        d._request_budget_rebuild("on_update")
    assert made == []


def test_a_blank_entity_is_a_policy_root_whatever_is_group_says():
    """dbt reads every row with data_area_id = '' as a policy root."""
    with _build_requests() as made:
        e = _saved_group(changed=BUDGET_POLICY_FIELDS)
        e.is_group = 0
        e.budget_exit_treatment = "Follow ownership"
        e._request_budget_rebuild("on_update")
    assert len(made) == 1


def test_a_new_group_with_every_policy_field_blank_requests_nothing():
    """has_value_changed is True for a new document, but an all-blank row
    contributes nothing to dbt or to the fingerprint."""
    with _build_requests() as made:
        d = _saved_group(changed=BUDGET_POLICY_FIELDS, new=True)
        d.budget_exit_treatment = ""
        d._request_budget_rebuild("on_update")
    assert made == []


def test_clearing_the_last_policy_field_of_a_saved_root_still_requests_it():
    with _build_requests() as made:
        d = _saved_group(changed=("budget_exit_treatment",))
        d.budget_exit_treatment = ""
        d._request_budget_rebuild("on_update")
    assert len(made) == 1


def test_a_sub_group_policy_change_requests_it_too():
    """dbt reads every group code's own row with data_area_id = '': a
    sub-group (a parent, no entity) is a policy root like the top one."""
    with _build_requests() as made:
        _saved_group(changed=BUDGET_POLICY_FIELDS, parent="ZZGRP")._request_budget_rebuild("on_update")
    assert made == [("Consolidation Group", "CG-ZZGRP-", "on_update", "scenarios")]


def test_on_update_makes_the_request_and_a_delete_does_not():
    """on_update calls it, once, and a delete does not."""
    assert "self._request_budget_rebuild(" in _body(_source(), "on_update")
    assert "_request_budget_rebuild" not in _body(_source(), "after_delete")


def test_the_fingerprint_hashes_the_same_policy_fields_the_group_requests_a_rebuild_for():
    """One list in two places: a field the budget reads must both rebuild it
    and mark an Approved Budget stale."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "epm", "budget_fingerprint_model.py")
    spec = importlib.util.spec_from_file_location("bfm_for_policy_pin", path)
    model = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(model)
    assert tuple(model.POLICY_FIELDS) == tuple(M.ConsolidationGroup.BUDGET_POLICY_FIELDS)


def test_partial_period_treatment_offers_a_blank_first_option():
    """A Select with no blank option defaults to its first value: a new group
    (a sub-group too) was saved 'Whole period' though the field says "no
    default", and the budget fingerprint then hashed that row, staling every
    Approved Budget (live A/B, 5 Dec 2026)."""
    assert _fields()["partial_period_treatment"]["options"].startswith("\n")


def test_null_to_blank_on_the_first_save_after_migrate_requests_nothing():
    """A new column reads NULL in the saved copy and '' on the form: Frappe's
    has_value_changed calls that a change; the budget does not (live A/B)."""
    with _build_requests() as made:
        d = _saved_group(changed=BUDGET_POLICY_FIELDS)
        d.get_doc_before_save = lambda: type("B", (), {"get": lambda self, f: None})()
        for f in BUDGET_POLICY_FIELDS:
            setattr(d, f, "")
        d._request_budget_rebuild("on_update")
    assert made == []
