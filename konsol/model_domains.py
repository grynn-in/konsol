"""The gold models' Build Governance domains, as the dbt project commits them.

konsol#167, option A (decided by Deepak Pai, 27 Nov 2026): the ``domain:``
tags under ``models.open_epm.gold`` in konsolidat's dbt_project.yml are
repo-static and hand-maintained. konsol used to regenerate them from the Build
Model doctype on every save; now Build Model mirrors them, and
``committed_domain`` is what its ``validate`` and the host test
``test_build_model_covers_committed_domains`` compare against.

Imports yaml only (dbt-core and Frappe both bring it); no frappe.
"""
import os

import yaml


def committed_domains(project_path):
    """``{model_name: domain}`` for every gold model the committed project tags.

    ``project_path`` is the dbt project directory (EPM Settings
    ``dbt_project_path``). Returns None when the file cannot be read, so a
    caller can tell "unknown" (dbt on another host, file missing) from "not
    tagged".
    """
    path = os.path.join(project_path, "dbt_project.yml")
    try:
        with open(path, encoding="utf-8") as f:
            project = yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError):
        return None
    gold = (((project.get("models") or {}).get("open_epm") or {}).get("gold")) or {}
    out = {}
    for name, cfg in gold.items():
        if name.startswith("+") or not isinstance(cfg, dict):
            continue
        tags = [t for t in (cfg.get("+tags") or []) if isinstance(t, str) and t.startswith("domain:")]
        if tags:
            out[name] = tags[0].split(":", 1)[1]
    return out


def committed_domain(model_name, project_path):
    """The committed ``domain:`` of ``model_name``, or None when the project
    does not tag it or cannot be read."""
    domains = committed_domains(project_path)
    if not domains:
        return None
    return domains.get(model_name)
