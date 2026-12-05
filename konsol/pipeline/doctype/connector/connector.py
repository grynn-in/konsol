"""Connector — registry of live ERP connector instances.

Records the ERP connector instances a site runs: the legal entities
served, per-connector dimension column mappings, and the sync status Build
Governance preflight reads. It does NOT drive dbt's ``erp_sources``: a
connector being enabled says nothing about its raw data having landed, and
which ERPs the build unions is a committed engineering decision in
dbt_project.yml (#139). config_service.list_erp_sources reports the
registry's view, read-only.
"""
import frappe
from frappe.model.document import Document

from konsol.connector_credentials import build_extract_config, build_writeback_config

# Informational source label per ERP type (from the roadmap connector table).
_AIRBYTE_SOURCE = {
    "d365_fo": "Airbyte D365 F&O (OData)",
    "d365_bc": "Airbyte D365 BC (REST/OData)",
    "sap_s4": "Airbyte SAP S/4HANA (OData)",
    "sap_ecc": "Airbyte SAP ECC (RFC/IDoc)",
    "sap_b1": "Airbyte SAP B1 (Service Layer)",
    "erpnext": "Airbyte ERPNext (Frappe REST)",
}


class Connector(Document):

    def validate(self):
        # Derived, read-only helpers kept in sync with erp_type.
        self.dbt_adapter_prefix = f"stg_{self.erp_type}" if self.erp_type else ""
        self.airbyte_source = _AIRBYTE_SOURCE.get(self.erp_type, "")

    def get_extract_config(self):
        """Airbyte-source-shaped extract profile for this connector."""
        return build_extract_config(self)

    def get_writeback_config(self):
        """Runtime write-back profile for this connector."""
        return build_writeback_config(self)

    @frappe.whitelist()
    def test_extract_connection(self):
        """Validate extract credentials against the live ERP."""
        from konsol.extract_check import check_extract_connection

        extract_config = build_extract_config(self)
        ok, message = check_extract_connection(extract_config, self.erp_type)
        return {
            "ok": ok,
            "message": message,
            "connector_name": self.connector_name,
        }

    @frappe.whitelist()
    def test_writeback_connection(self):
        """Validate write-back credentials against the live ERP."""
        from konsol.extract_check import check_writeback_connection

        writeback_config = build_writeback_config(self)
        ok, message = check_writeback_connection(writeback_config, self.erp_type)
        return {
            "ok": ok,
            "message": message,
            "connector_name": self.connector_name,
        }

    @frappe.whitelist()
    def provision_airbyte(self):
        """Test extract creds, then upsert Airbyte source + connection."""
        from konsol.airbyte_service import provision_connector_airbyte

        return provision_connector_airbyte(self.name)