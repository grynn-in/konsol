"""Build Model — the Build Governance domain of each gold dbt model.

The domain tags themselves live in konsolidat's dbt_project.yml
(``models.open_epm.gold.<model>: +tags: ['gold', 'domain:<domain>']``), which
the governed build selects with ``tag:domain:<domain>`` (konsol.tasks.
SCOPE_SELECTOR). konsol#167, option A (decided by Deepak Pai, 27 Nov 2026):
those tags are repo-static. Build Model used to regenerate them into the
file on every save; it now mirrors them, so the Desk shows which scope
rebuilds a model and the fixture (konsol/fixtures/build_model.json) is
checked against the committed tags by test_build_model_covers_committed_domains.

A save whose domain differs from the committed tag is refused: the row would
promise a scope that does not build the model. A model the committed file
does not tag yet is allowed (the dbt checkout may lag konsol), and so is a
save where the file cannot be read (dbt on another host). Not checked during
install, migrate or a patch, where the fixture import runs this controller.
"""
import frappe
from frappe.model.document import Document

from konsol.model_domains import committed_domain


def _dbt_project_path():
    return frappe.db.get_single_value("EPM Settings", "dbt_project_path") or ""


class BuildModel(Document):
    # build_domain is a Link to Build Scope, so Frappe enforces that the domain
    # exists — no manual allow-list needed here.

    def validate(self):
        if frappe.flags.in_install or frappe.flags.in_migrate or frappe.flags.in_patch:
            return
        if not self.build_domain:
            return
        committed = committed_domain(self.model_name, _dbt_project_path())
        if committed and committed != self.build_domain:
            frappe.throw(
                f"{self.model_name} is tagged domain:{committed} in the dbt project "
                f"(dbt_project.yml), not {self.build_domain}. The tag in the dbt "
                f"project decides which scope builds the model (konsol#167); change "
                f"it there, then mirror it here.",
                title="Build Model does not match the dbt project",
            )
