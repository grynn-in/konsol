"""Consolidation Policy rules (konsol/consolidation_policy_model.py, konsolidat#198):
the group root configures its framework choices with no defaults, every choice
is required once the group has a Business Combination, the framework
constrains the choices, and each deal names the declared accounts it needs."""
import konsol.consolidation_policy_model as M

IFRS_PARTIAL = {
    "accounting_framework": "IFRS",
    "goodwill_method": "partial",
    "goodwill_treatment": "Impairment only",
    "acquisition_costs_treatment": "Expense",
    "measurement_period": "12 months",
    "bargain_purchase": "Recognise gain",
    "partial_period_treatment": "Whole period",
}
US_GAAP_FULL = dict(IFRS_PARTIAL, accounting_framework="US GAAP", goodwill_method="full")
LOCAL_AMORTISE = dict(
    IFRS_PARTIAL,
    accounting_framework="Local",
    framework_note="National GAAP: goodwill amortised over ten years",
    goodwill_treatment="Amortise",
    goodwill_amortisation_years=10,
    acquisition_costs_treatment="Capitalise",
    bargain_purchase="Refuse",
)

ALL_ACCOUNTS = {field: f"ZZ-{i}" for i, field in enumerate(
    ("goodwill_account", "fair_value_adjustment_account", "investment_account", "nci_account",
     "bargain_purchase_gain_account", "disposal_gain_loss_account", "disposal_proceeds_account",
     "goodwill_amortisation_expense_account", "acquisition_costs_account"), start=1)}


def deal(**over):
    base = {"kind": "acquisition", "share_pct": 100, "goodwill": 6720, "has_costs": False}
    base.update(over)
    return base


def test_options_and_field_lists_are_the_design_s():
    assert M.FRAMEWORKS == ("IFRS", "US GAAP", "Local")
    assert M.NCI == ("partial", "full")
    assert M.GOODWILL_TREATMENTS == ("Impairment only", "Amortise")
    assert M.COST_TREATMENTS == ("Expense", "Capitalise")
    assert M.MEASUREMENT_PERIODS == ("Off", "12 months")
    assert M.BARGAIN == ("Recognise gain", "Refuse")
    assert M.PARTIAL_PERIOD_TREATMENTS == ("Whole period", "Pro-rate by days", "Stub trial balance")
    assert M.POLICY_FIELDS == (
        "accounting_framework", "framework_note", "goodwill_method", "goodwill_treatment",
        "goodwill_amortisation_years", "acquisition_costs_treatment", "measurement_period",
        "bargain_purchase", "partial_period_treatment")
    assert M.ACCOUNT_FIELDS == (
        "goodwill_account", "fair_value_adjustment_account", "investment_account", "nci_account",
        "bargain_purchase_gain_account", "disposal_gain_loss_account", "disposal_proceeds_account",
        "goodwill_amortisation_expense_account", "acquisition_costs_account", "exit_gain_loss_account",
        "retained_interest_account")
    assert M.LABELS["retained_interest_account"] == "Retained Interest Account"
    assert M.LABELS["goodwill_method"] == "NCI Measurement"
    assert set(M.LABELS) == set(M.POLICY_FIELDS) | set(M.ACCOUNT_FIELDS) | {"budget_exit_treatment"}


def test_the_settlement_account_is_labelled_for_all_deal_cash():
    """`disposal_proceeds_account` (fieldname and warehouse column pinned) is
    where the group settles every deal's cash, not only disposal proceeds, so
    the sentences name it as the Deal Settlement Account."""
    assert M.LABELS["disposal_proceeds_account"] == "Deal Settlement Account"
    group = dict(ALL_ACCOUNTS, disposal_proceeds_account="")
    found = M.account_problems(group, ["disposal_proceeds_account"], lambda a: True)
    assert len(found) == 1 and "Deal Settlement Account is required" in found[0], found
    assert "Disposal Proceeds Account" not in found[0], found


def test_module_docstring_names_the_three_layers():
    doc = M.__doc__.lower()
    assert "konsolidat#198" in M.__doc__
    for layer in ("input", "policy", "mechanic"):
        assert layer in doc


def test_happy_paths_have_no_problems():
    assert M.policy_problems(IFRS_PARTIAL, has_deals=True) == []
    assert M.policy_problems(US_GAAP_FULL, has_deals=True) == []
    assert M.policy_problems(LOCAL_AMORTISE, has_deals=True) == []


def test_an_empty_policy_is_fine_until_the_group_has_a_deal():
    assert M.policy_problems({}, has_deals=False) == []
    assert M.policy_problems({field: None for field in M.POLICY_FIELDS}, has_deals=False) == []


def test_every_required_policy_field_is_named_once_the_group_has_a_deal():
    problems = M.policy_problems({}, has_deals=True)
    labels = ("Accounting Framework", "NCI Measurement", "Goodwill Treatment",
              "Acquisition Costs Treatment", "Measurement Period", "Bargain Purchase", "Partial Period Treatment")
    assert len(problems) == len(labels)
    for label, sentence in zip(labels, problems):
        assert sentence == (
            f"Consolidation Policy: {label} is required once the group has a Business Combination")
    # the conditional fields are not demanded blindly
    joined = " ".join(problems)
    assert "Framework Note" not in joined and "Amortisation Years" not in joined


def test_a_blank_field_is_only_reported_once():
    problems = M.policy_problems(dict(IFRS_PARTIAL, goodwill_treatment=""), has_deals=True)
    assert problems == [
        "Consolidation Policy: Goodwill Treatment is required once the group has a Business Combination"]


def test_an_unknown_option_names_the_value_and_the_allowed_ones():
    problems = M.policy_problems(dict(IFRS_PARTIAL, bargain_purchase="Ignore"), has_deals=False)
    assert len(problems) == 1
    assert "Bargain Purchase" in problems[0] and '"Ignore"' in problems[0]
    assert "Recognise gain" in problems[0] and "Refuse" in problems[0]

    problems = M.policy_problems(dict(IFRS_PARTIAL, accounting_framework="GAAP"), has_deals=True)
    assert len(problems) == 1
    assert '"GAAP"' in problems[0]
    for allowed in M.FRAMEWORKS:
        assert allowed in problems[0]


def test_us_gaap_requires_full_nci_measurement():
    problems = M.policy_problems(dict(US_GAAP_FULL, goodwill_method="partial"), has_deals=True)
    assert len(problems) == 1
    assert "US GAAP" in problems[0] and "NCI Measurement" in problems[0] and "Full" in problems[0]


def test_ifrs_does_not_amortise_goodwill():
    policy = dict(IFRS_PARTIAL, goodwill_treatment="Amortise", goodwill_amortisation_years=10)
    problems = M.policy_problems(policy, has_deals=True)
    assert len(problems) == 1
    assert "IFRS" in problems[0] and "Goodwill Treatment" in problems[0]
    assert "Impairment only" in problems[0]


def test_ifrs_and_us_gaap_expense_acquisition_costs():
    """konsol#203: IFRS 3.53 and ASC 805-10-25-23 expense acquisition-related
    costs as incurred; only a Local framework may capitalise them."""
    for base in (IFRS_PARTIAL, US_GAAP_FULL):
        framework = base["accounting_framework"]
        problems = M.policy_problems(dict(base, acquisition_costs_treatment="Capitalise"), has_deals=True)
        assert problems == [
            f"Consolidation Policy: {framework} expenses acquisition-related costs as incurred; "
            "set Acquisition Costs Treatment to Expense."], (framework, problems)


def test_local_framework_may_capitalise_acquisition_costs():
    assert LOCAL_AMORTISE["acquisition_costs_treatment"] == "Capitalise"
    problems = M.policy_problems(LOCAL_AMORTISE, has_deals=True)
    assert not any("Acquisition Costs Treatment" in p for p in problems), problems


def test_amortise_needs_at_least_one_year():
    for years in (None, 0, -3, ""):
        problems = M.policy_problems(dict(LOCAL_AMORTISE, goodwill_amortisation_years=years), has_deals=True)
        assert len(problems) == 1, (years, problems)
        assert "Goodwill Amortisation Years" in problems[0] and "Amortise" in problems[0]
        assert "at least 1" in problems[0]


def test_local_framework_needs_a_note():
    for note in (None, "", "   "):
        problems = M.policy_problems(dict(LOCAL_AMORTISE, framework_note=note), has_deals=False)
        assert len(problems) == 1, (note, problems)
        assert "Local" in problems[0] and "Framework Note" in problems[0]


def test_policy_accepts_an_object_with_attributes():
    class Group:
        pass

    group = Group()
    for field, value in US_GAAP_FULL.items():
        setattr(group, field, value)
    assert M.policy_problems(group, has_deals=True) == []
    group.goodwill_method = "partial"
    assert len(M.policy_problems(group, has_deals=True)) == 1


def test_required_accounts_for_a_whole_acquisition():
    assert M.required_accounts(IFRS_PARTIAL, deal()) == [
        "goodwill_account", "fair_value_adjustment_account", "investment_account"]


def test_required_accounts_add_nci_below_full_ownership():
    assert M.required_accounts(IFRS_PARTIAL, deal(share_pct=80)) == [
        "goodwill_account", "fair_value_adjustment_account", "investment_account", "nci_account"]
    assert "nci_account" not in M.required_accounts(IFRS_PARTIAL, deal(share_pct=100))


def test_required_accounts_for_a_bargain_purchase_follow_the_policy():
    recognise = M.required_accounts(IFRS_PARTIAL, deal(goodwill=-500))
    assert "bargain_purchase_gain_account" in recognise
    refuse = M.required_accounts(dict(IFRS_PARTIAL, bargain_purchase="Refuse"), deal(goodwill=-500))
    assert "bargain_purchase_gain_account" not in refuse
    assert "bargain_purchase_gain_account" not in M.required_accounts(IFRS_PARTIAL, deal(goodwill=0))


def test_required_accounts_for_costs_follow_the_treatment():
    expensed = M.required_accounts(IFRS_PARTIAL, deal(has_costs=True))
    assert "acquisition_costs_account" in expensed
    assert "acquisition_costs_account" not in M.required_accounts(IFRS_PARTIAL, deal(has_costs=False))
    capitalised = M.required_accounts(dict(IFRS_PARTIAL, acquisition_costs_treatment="Capitalise"),
                                      deal(has_costs=True))
    assert "acquisition_costs_account" not in capitalised


def test_required_accounts_for_amortised_goodwill():
    amortise = M.required_accounts(LOCAL_AMORTISE, deal())
    assert "goodwill_amortisation_expense_account" in amortise
    assert "goodwill_amortisation_expense_account" not in M.required_accounts(IFRS_PARTIAL, deal())


def test_required_accounts_for_a_disposal():
    required = M.required_accounts(IFRS_PARTIAL, {"kind": "disposal", "share_pct": 100})
    assert required == ["goodwill_account", "disposal_gain_loss_account", "disposal_proceeds_account"]


def test_required_accounts_for_a_disposal_that_keeps_an_interest():
    required = M.required_accounts(IFRS_PARTIAL, {"kind": "disposal", "retained_pct": 30})
    assert required == ["goodwill_account", "disposal_gain_loss_account", "disposal_proceeds_account",
                        "retained_interest_account"]
    for none in (0, None, "", "0"):
        assert "retained_interest_account" not in M.required_accounts(
            IFRS_PARTIAL, {"kind": "disposal", "retained_pct": none})
    assert "retained_interest_account" not in M.required_accounts(IFRS_PARTIAL, deal())


def test_a_blank_retained_interest_account_is_reported_by_label():
    required = M.required_accounts(IFRS_PARTIAL, {"kind": "disposal", "retained_pct": 30})
    problems = M.account_problems(dict(ALL_ACCOUNTS), required, lambda a: True)
    assert len(problems) == 1 and "Retained Interest Account" in problems[0]
    assert M.account_problems(dict(ALL_ACCOUNTS, retained_interest_account="ZZ-9"), required,
                              lambda a: True) == []


def test_required_accounts_keep_the_declared_order():
    required = M.required_accounts(LOCAL_AMORTISE, deal(share_pct=60, goodwill=-1, has_costs=True))
    assert required == [f for f in M.ACCOUNT_FIELDS if f in required]
    assert "goodwill_amortisation_expense_account" in required
    assert "acquisition_costs_account" not in required  # Capitalise
    assert "bargain_purchase_gain_account" not in required  # Refuse


def test_account_problems_are_silent_when_every_account_is_a_published_leaf():
    required = M.required_accounts(IFRS_PARTIAL, deal(share_pct=80))
    assert M.account_problems(ALL_ACCOUNTS, required, lambda acct: True) == []


def test_account_problems_name_a_blank_required_account():
    group = dict(ALL_ACCOUNTS, nci_account="")
    required = M.required_accounts(IFRS_PARTIAL, deal(share_pct=80))
    problems = M.account_problems(group, required, lambda acct: True)
    assert len(problems) == 1
    assert "Non-controlling Interest Account" in problems[0]
    assert "required" in problems[0]


def test_account_problems_name_an_account_that_is_not_a_published_leaf():
    required = M.required_accounts(IFRS_PARTIAL, deal())
    problems = M.account_problems(ALL_ACCOUNTS, required, lambda acct: acct != "ZZ-1")
    assert len(problems) == 1
    assert "Goodwill Account" in problems[0] and '"ZZ-1"' in problems[0]
    assert "Published leaf" in problems[0]


def test_account_problems_only_look_at_the_required_accounts():
    group = {"goodwill_account": "ZZ-1", "fair_value_adjustment_account": "ZZ-2",
             "investment_account": "ZZ-3"}  # every other account blank
    required = M.required_accounts(IFRS_PARTIAL, deal())
    assert M.account_problems(group, required, lambda acct: True) == []
    problems = M.account_problems(group, M.ACCOUNT_FIELDS, lambda acct: True)
    assert len(problems) == len(M.ACCOUNT_FIELDS) - 3


# --- partial_period_treatment (konsolidat#171, decided 18 Sep 2026) -------------

def test_partial_period_treatment_is_required_once_the_group_has_a_business_combination():
    group = {k: v for k, v in IFRS_PARTIAL.items() if k != "partial_period_treatment"}
    assert M.policy_problems(group, has_deals=True) == [
        "Consolidation Policy: Partial Period Treatment is required once the group has a Business Combination"]
    assert M.policy_problems(group, has_deals=False) == []
    assert M.policy_problems(dict(group, partial_period_treatment=""), has_deals=True) == [
        "Consolidation Policy: Partial Period Treatment is required once the group has a Business Combination"]


def test_each_partial_period_treatment_is_accepted():
    for value in ("Whole period", "Pro-rate by days", "Stub trial balance"):
        assert M.policy_problems(dict(IFRS_PARTIAL, partial_period_treatment=value), has_deals=True) == [], value


def test_a_partial_period_treatment_outside_the_three_is_refused():
    problems = M.policy_problems(dict(IFRS_PARTIAL, partial_period_treatment="Daily"), has_deals=False)
    assert len(problems) == 1
    assert "Partial Period Treatment" in problems[0] and '"Daily"' in problems[0]
    for value in ("Whole period", "Pro-rate by days", "Stub trial balance"):
        assert f'"{value}"' in problems[0]


def test_partial_period_treatment_is_independent_of_the_framework():
    """It is a declared choice, not a framework rule: all three values pass under every framework."""
    for base in (IFRS_PARTIAL, US_GAAP_FULL, LOCAL_AMORTISE):
        for value in M.PARTIAL_PERIOD_TREATMENTS:
            assert M.policy_problems(dict(base, partial_period_treatment=value), has_deals=True) == []


def test_required_accounts_for_an_exit_is_the_exit_account_alone():
    """konsolidat#335: a link that ends with no deal needs only the exit account."""
    assert M.required_accounts(IFRS_PARTIAL, {"kind": "exit"}) == ["exit_gain_loss_account"]
    assert M.required_accounts({}, {"kind": "Exit"}) == ["exit_gain_loss_account"]


def test_an_undeclared_exit_account_is_reported_by_label():
    problems = M.account_problems(IFRS_PARTIAL, M.required_accounts(IFRS_PARTIAL, {"kind": "exit"}),
                                  lambda a: True)
    assert len(problems) == 1 and "Exit Gain/Loss Account" in problems[0]
    assert M.account_problems(dict(IFRS_PARTIAL, exit_gain_loss_account="7900"),
                              ["exit_gain_loss_account"], lambda a: True) == []


def test_budget_exit_treatment_values_and_label():
    """konsol#552 step 1: the field is declared on the root but is not a deal-time requirement."""
    assert M.BUDGET_EXIT_TREATMENTS == ("Follow ownership", "As approved, scope line")
    assert M.LABELS["budget_exit_treatment"] == "Budget Exit Treatment"
    assert "budget_exit_treatment" not in M._OPTIONS
    assert "budget_exit_treatment" not in M._REQUIRED_WITH_DEALS


def test_a_blank_budget_exit_treatment_is_allowed_even_with_deals():
    """The build checks it, not save, so a blank value raises no save problem."""
    for blank in (None, "", "   "):
        assert M.budget_exit_problems({"budget_exit_treatment": blank}) == []
    assert M.budget_exit_problems({}) == []
    assert M.policy_problems(dict(IFRS_PARTIAL, budget_exit_treatment=None), has_deals=True) == []


def test_follow_ownership_passes():
    assert M.budget_exit_problems({"budget_exit_treatment": "Follow ownership"}) == []


def test_as_approved_scope_line_is_not_built_yet():
    assert M.budget_exit_problems({"budget_exit_treatment": "As approved, scope line"}) == [
        'Consolidation Policy: Budget Exit Treatment "As approved, scope line" is not built yet '
        '(konsol#552 step 2); choose Follow ownership.']


def test_an_unknown_budget_exit_treatment_names_the_value_and_the_allowed_ones():
    assert M.budget_exit_problems({"budget_exit_treatment": "Pro-rate"}) == [
        'Consolidation Policy: Budget Exit Treatment "Pro-rate" is not one of '
        '"Follow ownership", "As approved, scope line".']


def test_budget_exit_problems_accepts_an_object_with_attributes():
    class Doc:
        budget_exit_treatment = "As approved, scope line"

    assert len(M.budget_exit_problems(Doc())) == 1
    assert M.budget_exit_problems(object()) == []


SIX = ("accounting_framework", "goodwill_method", "goodwill_treatment",
       "acquisition_costs_treatment", "measurement_period", "bargain_purchase")


def test_a_new_group_with_blank_selects_and_a_deal_gets_six_refusals():
    blank = {field: "" for field in SIX}
    found = M.policy_problems(blank, has_deals=True)
    for field in SIX:
        assert f"Consolidation Policy: {M.LABELS[field]} is required once the group has a Business Combination" in found
    assert len([p for p in found if "is required" in p]) == 7  # six plus partial period


def test_blank_selects_without_a_deal_are_not_refused():
    assert M.policy_problems({field: "" for field in SIX}, has_deals=False) == []
