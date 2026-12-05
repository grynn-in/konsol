"""Fiscal Period — the site's period labels, quarters and halves.

Read at build time by konsol.dbt_config._build_fiscal_vars and passed to dbt
as ``--vars`` (konsol#167, option A, decided by Deepak Pai, 27 Nov 2026); a
save writes no file. The next build carries the change.
"""
from frappe.model.document import Document


class FiscalPeriod(Document):
    pass
