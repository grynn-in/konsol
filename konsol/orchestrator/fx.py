"""FX surfacing: read view + query builder (PRD-18, konsolidat#91 B/C).

Surfaces the group's GOVERNED exchange rates to the konsol-exec SPA: the
approved Rate Sheet rates (konsol#103, #592) konsol publishes to
``epm_staging.group_exchange_rates``, each the true rate, units of
``to_currency`` per 1 ``from_currency``, one per fiscal period and rate type.
One source of truth for FX rates (decided 13 Sep 2026): these are the rates
translation uses. The ERP feed (``epm_silver.silver_exchange_rates``) is not
shown as "the rates" anywhere; it is only an input to Pre-fill from ERP.

- :func:`build_fx_query` is the **pure testable core**. It builds an
  injection-safe ``SELECT`` over the governed table, filterable by from/to
  currency, as-of date (a period applies from its first day), rate type,
  source and rate set (konsol#348: every rate names its Rate Set; the SPA's
  "the rates" are the set flagged Is Actuals, which :func:`get_fx_rates`
  fills in when no set is asked for). Currency codes are validated against ``^[A-Z]{3}$`` and every other
  filter against a strict allow-list pattern, so no caller-supplied value
  reaches the SQL string unchecked.
- :func:`normalize_fx_rows` shapes raw ClickHouse result rows (tuples + a
  column-name header) into the canonical ``{from, to, rate, as_of, type,
  source}`` dicts the SPA consumes, tolerating the empty case.
- :func:`get_fx_rates` is the frappe/ClickHouse-bound ``@whitelist()`` API.
  Like the rest of the orchestrator core this module imports on the host
  **without** frappe: the ``whitelist`` decorator degrades to a no-op and the
  ``from konsol.clickhouse import execute`` call lives inside the function.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence

try:  # frappe only exists inside a bench; host pytest must still import this module
    import frappe

    whitelist = frappe.whitelist
except Exception:  # pragma: no cover - host import path (no bench)

    def whitelist(*dargs, **dkwargs):
        def deco(fn):
            return fn

        return deco


# The governed rates konsol publishes (konsol#103): true rates, one source.
FX_TABLE = "epm_staging.group_exchange_rates"

# The `source` every row carries: governed by konsol (Rate Sheet).
GOVERNED_SOURCE = "konsol"

# The date a fiscal period's rate applies from: the declared calendar row's
# start_date (konsol#189) — a period exists only if EPM Fiscal Year declared
# it, so this is an INNER JOIN against epm_staging.fiscal_periods, never
# guessed month arithmetic.
FISCAL_PERIODS_TABLE = "epm_staging.fiscal_periods"

# fiscal_periods is TRUNCATE+INSERTed on every EPM Fiscal Year save (#189 row
# 70f); two concurrent resyncs can leave a period twice, which would double
# every joined rate. Join a one-row-per-period subquery instead of the raw
# table so a duplicate row is collapsed, never multiplied.
FISCAL_PERIODS_DEDUP_SQL = (
    f"(SELECT fiscal_year, fiscal_period, min(start_date) AS start_date "
    f"FROM {FISCAL_PERIODS_TABLE} GROUP BY fiscal_year, fiscal_period)"
)

# Validation patterns — every caller-supplied filter must match one of these
# before it is interpolated, so the query is injection-safe.
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9 _.-]+$")


def _validate_currency(code) -> str:
    """Return the upper-cased 3-letter ISO code or raise ``ValueError``."""
    s = str(code).strip().upper()
    if not _CURRENCY_RE.match(s):
        raise ValueError(
            f"invalid currency code: {code!r} (expected 3 uppercase letters)"
        )
    return s


def _validate_date(value) -> str:
    """Return an ISO ``YYYY-MM-DD`` date string or raise ``ValueError``."""
    s = str(value).strip()
    if not _DATE_RE.match(s):
        raise ValueError(f"invalid as-of date: {value!r} (expected YYYY-MM-DD)")
    return s


def _validate_token(value, what: str) -> str:
    """Return a safe alphanumeric token or raise ``ValueError``."""
    s = str(value).strip()
    if not _TOKEN_RE.match(s):
        raise ValueError(f"invalid {what}: {value!r}")
    return s


def build_fx_query(filters: Optional[Dict] = None) -> str:
    """Build an injection-safe ``SELECT`` over :data:`FX_TABLE`.

    ``filters`` may carry any of ``from_currency`` / ``to_currency`` (3-letter
    ISO codes), ``as_of`` (``YYYY-MM-DD``: periods starting on or before it),
    ``rate_type`` and ``source``. Each value is validated before interpolation;
    a value that fails its pattern raises ``ValueError`` (no unchecked value
    ever reaches the SQL string). An empty / ``None`` ``filters`` yields the
    unfiltered query.
    """
    filters = filters or {}
    where: List[str] = []

    fc = filters.get("from_currency")
    if fc:
        where.append(f"from_currency = '{_validate_currency(fc)}'")

    tc = filters.get("to_currency")
    if tc:
        where.append(f"to_currency = '{_validate_currency(tc)}'")

    asof = filters.get("as_of")
    if asof:
        where.append(f"as_of <= '{_validate_date(asof)}'")

    rt = filters.get("rate_type")
    if rt:
        where.append(f"rate_type = '{_validate_token(rt, 'rate type')}'")

    src = filters.get("source")
    if src:
        where.append(f"source = '{_validate_token(src, 'source')}'")

    rs = filters.get("rate_set")
    if rs:
        where.append(f"rate_set = '{_validate_token(rs, 'rate set')}'")

    sql = (
        "SELECT from_currency, to_currency, rate, as_of, rate_type, source, rate_set\n"
        "FROM (\n"
        "    SELECT\n"
        "        from_currency,\n"
        "        to_currency,\n"
        "        rate,\n"
        "        fp.start_date AS as_of,\n"
        "        rate_type,\n"
        f"        '{GOVERNED_SOURCE}' AS source,\n"
        "        rate_set\n"
        f"    FROM {FX_TABLE}\n"
        f"    INNER JOIN {FISCAL_PERIODS_DEDUP_SQL} AS fp\n"
        "        USING (fiscal_year, fiscal_period)\n"
        ") AS fx"
    )
    if where:
        sql += "\nWHERE " + " AND ".join(where)
    sql += "\nORDER BY from_currency, to_currency, as_of"
    return sql


# Map raw / aliased ClickHouse column names to the canonical output keys.
_NORMALIZE_MAP = {
    "from_currency": "from",
    "to_currency": "to",
    "rate": "rate",
    "exchange_rate": "rate",
    "as_of": "as_of",
    "valid_from": "as_of",
    "rate_type": "type",
    "exchange_rate_type": "type",
    "source": "source",
    "rate_set": "rate_set",
}
_OUT_KEYS = ("from", "to", "rate", "as_of", "type", "source", "rate_set")


def normalize_fx_rows(rows: Optional[Sequence], cols: Optional[Sequence]) -> List[Dict]:
    """Shape raw CH result rows + a column-name header into canonical dicts.

    Each output dict carries all of ``{from, to, rate, as_of, type, source}``
    (missing columns default to ``None``). Tolerant of an empty / ``None``
    ``rows`` (→ ``[]``).
    """
    rows = rows or []
    cols = list(cols or [])
    out: List[Dict] = []
    for row in rows:
        rowdict = dict(zip(cols, row))
        rec = {k: None for k in _OUT_KEYS}
        for col, val in rowdict.items():
            key = _NORMALIZE_MAP.get(col)
            if key:
                rec[key] = val
        out.append(rec)
    return out


@whitelist(methods=["GET"])
def get_fx_rates(**filters) -> List[Dict]:
    """Read-only: return the FX rates for the SPA, filtered + normalized.

    Builds the safe query via :func:`build_fx_query`, runs it against ClickHouse
    (``konsol.clickhouse.execute``, function-local import so the host core stays
    frappe-free) with ``TabSeparatedWithNames`` so the header gives us the
    column names, then shapes the rows via :func:`normalize_fx_rows`.

    konsol#348: with no ``rate_set`` asked for, the rates are the set flagged
    Is Actuals (refused by name while none is flagged); never every set.
    """
    from konsol.clickhouse import execute
    from konsol.group_rates import actuals_rate_set

    filters = dict(filters or {})
    if not filters.get("rate_set"):
        filters["rate_set"] = actuals_rate_set()
    sql = build_fx_query(filters)
    raw = execute(sql + "\nFORMAT TabSeparatedWithNames")
    lines = (raw or "").splitlines()
    if not lines:
        return []
    cols = lines[0].split("\t")
    rows = [line.split("\t") for line in lines[1:] if line]
    return normalize_fx_rows(rows, cols)
