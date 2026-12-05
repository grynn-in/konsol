"""Stubs for the registries the read path consults (konsol#251).

A read used to need neither. It now asks for two declarations:

- **the fiscal calendar** (``EPM Fiscal Year Period``) for which periods a
  token like ``13``, ``CLS`` or ``FY`` means for that year, instead of
  clamping to a hardcoded 1-12;
- **the measure registry** (``Measure.cube_type``) for how a measure combines
  across periods, instead of summing everything.

Both are read through ``frappe.cache()``, so a host test driving
``epm_value``, ``epm_batch``, ``_batch_query_clickhouse`` or the hierarchy
query has to model a cache and those two doctypes. The shapes are declared
once here. A test that wants a different calendar or a different aggregation
passes its own to ``install``.
"""
import types

# The measures the shipped Datasets register, all of them plain sums. Enough
# for any test that does not care about aggregation and only needs the lookup
# to succeed.
DEFAULT_MEASURES = {
    "period_net_amount": "sum",
    "period_debit": "sum",
    "period_credit": "sum",
    "transaction_count": "sum",
    "cumulative_balance": "last",
    "period_amount": "sum",
    "annual_amount": "sum",
    "variance_abs": "sum",
    "variance_amount": "sum",
    "variance_pct": "avg",
    "actual_amount": "sum",
    "budget_amount": "sum",
    "consolidated_amount": "sum",
    "period_end_amount": "last",
    "ytd_amount": "last",
    "cash_flow_amount": "sum",
    "driver_value": "sum",
    "booked_amount": "sum",
    "allocated_amount": "sum",
    "after_amount": "sum",
}


class MemoryCache:
    """``frappe.cache()`` for a host test: a dict that ignores the TTL, plus
    the hash commands the sync-failure record uses (konsol#177).

    Per instance, not shared: a cached registry leaking from one test into the
    next would let a test pass on another's stub. Hand ONE instance to two
    module loads to model two processes of one site sharing its Redis.
    """

    def __init__(self):
        self._store = {}
        self.hashes = {}

    def get_value(self, key):
        return self._store.get(key)

    def set_value(self, key, value, expires_in_sec=None):
        self._store[key] = value

    def hset(self, name, key, value, shared=False):
        self.hashes.setdefault(name, {})[key] = value

    def hget(self, name, key, generator=None, shared=False):
        return self.hashes.get(name, {}).get(key)

    def hdel(self, name, keys, shared=False):
        for key in (keys if isinstance(keys, (list, tuple)) else (keys,)):
            self.hashes.get(name, {}).pop(key, None)

    def hgetall(self, name):
        # Redis hands field names back as bytes (frappe decodes them with
        # safe_decode); so does this stub, so a caller that forgets is caught.
        return {k.encode(): v for k, v in self.hashes.get(name, {}).items()}


def measure_rows(measures=None):
    """Rows as ``frappe.get_all("Measure", ...)`` returns them."""
    return [
        types.SimpleNamespace(measure_name=name, cube_type=cube_type)
        for name, cube_type in (measures or DEFAULT_MEASURES).items()
    ]


def calendar_rows():
    """A year of the calendar the live site declares: OPN, P01-P12, CLS.

    Deliberately the shape that has a closing period, so a test that resolves
    ``FY`` proves FY excludes it rather than passing because nothing was
    declared beyond 12.
    """
    rows = [{"fiscal_period": 0, "period_code": "OPN",
             "period_type": "Opening", "quarter": ""}]
    for p in range(1, 13):
        rows.append({
            "fiscal_period": p,
            "period_code": "P%02d" % p,
            "period_type": "Regular",
            "quarter": "Q%d" % ((p - 1) // 3 + 1),
        })
    rows.append({"fiscal_period": 13, "period_code": "CLS",
                 "period_type": "Closing", "quarter": ""})
    return rows


def install(fake_frappe, measures=None, calendar=None):
    """Give a fake frappe module a cache, a Measure registry and a calendar.

    Wraps any ``get_all`` already on the module, so a test that stubs its own
    doctypes keeps its assertions: only the two doctypes the read path added
    are intercepted.
    """
    inner = getattr(fake_frappe, "get_all", None)
    rows = measure_rows(measures)
    periods = calendar_rows() if calendar is None else calendar

    def get_all(doctype=None, *args, **kwargs):
        if doctype == "Measure":
            return list(rows)
        if doctype == "EPM Fiscal Year Period":
            return [dict(r) for r in periods]
        if inner is None:
            return []
        return inner(doctype, *args, **kwargs)

    fake_frappe.get_all = get_all
    fake_frappe.cache = MemoryCache
    return fake_frappe


# ── the trial-balance coverage lookup (konsol#401) ──────────────────────────
#
# An actuals read now first asks epm_gold.gold_trial_balance which (entity,
# year, period) hold a trial balance, and refuses a cell with none. A fake
# ClickHouse that answers every statement with the same data reply would
# answer that lookup with data rows too. A harness that is not testing
# coverage answers it with ``all_loaded``: every period its requests ask for.

def is_tb_coverage(sql):
    """Whether ``sql`` is the coverage lookup, not a data query."""
    return "SELECT DISTINCT data_area_id, fiscal_year, fiscal_period " in sql


def all_loaded(reqs, entities=None):
    """The coverage reply holding every (entity, year, period) ``reqs`` ask
    for. ``entities`` adds those entities for every such year and period, for
    a wildcard read whose rows name no entity."""
    rows = set()
    for r in reqs:
        for p in r.get("periods", ()):
            for e in [r.get("entity", "")] + list(entities or ()):
                rows.add((e, int(r["year"]), int(p)))
    return "".join(f"{e}\t{y}\t{p}\n" for e, y, p in sorted(rows))
