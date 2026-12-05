"""konsol#588 and konsol#167: the Build Model fixture mirrors the committed
`domain:` tags of konsolidat's dbt_project.yml, in both directions.

Option A of konsol#167 (decided by Deepak Pai, 27 Nov 2026) made the tags
repo-static: konsol no longer regenerates the managed block from the Build
Models, so the fixture is a mirror and this test is what keeps it one. A
model tagged in the yml but missing here shows no scope in the Desk; a Build
Model whose domain differs from the yml promises a scope that does not build
the model (the governed build selects `tag:domain:<scope>` from the yml).

The konsolidat checkout is found through KONSOLIDAT_DBT_PROJECT (a dbt_project
directory, or the dbt_project.yml itself), else ~/Documents/grynn/konsolidat/
repo/dbt_project. The test skips when neither exists; CI that has the repo
must set the variable.
"""
import json
import os
import unittest

from konsol.model_domains import committed_domains

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_MODEL_FIXTURE = os.path.join(APP_DIR, "fixtures", "build_model.json")
DEFAULT_DBT_PROJECT = os.path.expanduser("~/Documents/grynn/konsolidat/repo/dbt_project")

#: Models the committed yml tags but that have no Build Model, by decision.
#: Each needs a reason; one that gains a Build Model fails the test. Empty
#: since konsolidat dropped the stale gold_disposal_adjustments tag.
EXEMPT = {}


def _committed():
    root = os.environ.get("KONSOLIDAT_DBT_PROJECT") or DEFAULT_DBT_PROJECT
    project = root[:-len("/dbt_project.yml")] if root.endswith("dbt_project.yml") else root
    domains = committed_domains(project)
    if domains is None:
        raise unittest.SkipTest(f"konsolidat dbt_project.yml not found under {project}")
    return domains


def _build_models():
    rows = json.load(open(BUILD_MODEL_FIXTURE, encoding="utf-8"))
    return {r["model_name"]: r["build_domain"] for r in rows}


def test_every_committed_domain_tag_has_a_build_model_with_the_same_domain():
    committed = _committed()
    assert len(committed) > 30, f"parsed only {len(committed)} tagged models; the yml layout changed"
    have = _build_models()
    problems = []
    for model, domain in sorted(committed.items()):
        if model in EXEMPT:
            continue
        if model not in have:
            problems.append(f"{model}: tagged domain:{domain} in the yml, no Build Model")
        elif have[model] != domain:
            problems.append(f"{model}: yml says domain:{domain}, Build Model says {have[model]}")
    assert not problems, "Build Model drift (konsol#588):\n  " + "\n  ".join(problems)


def test_every_build_model_is_a_committed_tag():
    """konsol#167: a Build Model row konsolidat does not tag is a promise no
    scope keeps. Add the model under models.open_epm.gold in dbt_project.yml
    first (one domain: tag), then mirror it here."""
    committed = _committed()
    problems = [f"{model}: Build Model says {domain}, the yml has no domain: tag for it"
                for model, domain in sorted(_build_models().items()) if model not in committed]
    assert not problems, "Build Model without a committed tag (konsol#167):\n  " + "\n  ".join(problems)


def test_exemptions_have_no_build_model():
    """An exempt model that gains a Build Model no longer needs the exemption."""
    stale = [m for m in EXEMPT if m in _build_models()]
    assert not stale, f"exemptions no longer needed, remove: {stale}"
