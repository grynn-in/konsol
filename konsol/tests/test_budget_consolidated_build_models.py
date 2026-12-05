"""Budget S4b K9 (konsol#348): the consolidated budget models are governed.

konsolidat's `gold_budget_entity_ownership`, `gold_consolidated_budget_tb` and `gold_fully_consolidated_budget`
sit beside `gold_scenario_trial_balance` and the `gold_variance_*` models in
the `scenarios` Build Governance domain. A gold model with no Build Model row
gets no `domain:` tag, is selected by no scoped build and goes stale; CI's
`scripts/check_gold_domains.py` in konsolidat reads the models on disk and
fails on exactly that. These tests pin the rows; the committed tags they
mirror are checked by test_build_model_covers_committed_domains (konsol#167:
konsol no longer renders the tags into dbt_project.yml).
"""
import json
import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_MODEL_FIXTURE = os.path.join(APP_DIR, "fixtures", "build_model.json")

BUDGET_MODELS = ("gold_budget_entity_ownership", "gold_consolidated_budget_tb", "gold_fully_consolidated_budget",
                 # konsol#348 S6 KA7 (pair A): the forecast rounds' relations
                 "gold_forecast_current_round", "gold_forecast_current", "gold_forecast_current_at_hierarchy_node",
                 "gold_latest_estimate", "gold_latest_estimate_current",
                 # konsol#348 S6 KC2 (pair C): the consolidated budget fact and accuracy
                 "gold_consolidated_budget_fact", "gold_forecast_accuracy", "gold_forecast_accuracy_group")

# What konsol writes between the managed markers for the scenarios group once
# both rows exist: alphabetical within the domain, 6-space indent, one tags line.
def _rows():
    with open(BUILD_MODEL_FIXTURE) as f:
        return json.load(f)


def test_consolidated_budget_models_are_build_models_in_the_scenarios_domain():
    by_name = {row["name"]: row for row in _rows()}
    for model in BUDGET_MODELS:
        assert model in by_name, f"{model} is not a Build Model row"
        row = by_name[model]
        assert row["doctype"] == "Build Model", row
        assert row["model_name"] == model, row
        assert row["build_domain"] == "scenarios", row


def test_consolidated_budget_rows_carry_the_same_fields_as_their_siblings():
    by_name = {row["name"]: row for row in _rows()}
    sibling = by_name["gold_scenario_trial_balance"]
    for model in BUDGET_MODELS:
        assert set(by_name[model]) == set(sibling), (model, sorted(by_name[model]))


def test_build_model_fixture_stays_sorted_by_name():
    names = [row["name"] for row in _rows()]
    assert names == sorted(names)
    assert len(names) == len(set(names)), "duplicate Build Model name"

