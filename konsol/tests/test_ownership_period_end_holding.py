"""konsol#762: "End holding" ends a submitted Ownership Period from the Desk.

Option A, chosen under the standing rule (NOT by the product owner): one POST
method that end-dates a submitted period (the later exit of a retained
associate, a bare subsidiary link), reusing the write + warehouse sync of
``_write_predecessor_end``. Refused when the period is not submitted, does not
end after the new date, the date is before it started, the period holding the
date is closed, a later period on the node would leave a gap, or no reason is
given. Recorded as a Comment: who, when, old end, new end, reason.
"""
import datetime
import os
import types

import pytest

from konsol.tests.test_ownership_period import _D, _Refused, _load, _no_flags

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(APP_DIR, "consolidation", "doctype", "ownership_period", "ownership_period.js")
NAME = "OP-ZZG-ZZ01-2025-01-01"


def _holding(over=None, later=(), allowed=True, gate=None, period_start=_D(2025, 12, 1)):
    """A submitted period on ZZG/ZZ01 with ``db_set``, ``add_comment`` and
    ``has_permission`` recorded; ``later`` are (name, effective_date) rows the
    node-wide locking read returns."""
    module = _load(_no_flags())
    log = types.SimpleNamespace(set=[], comments=[], sync=[], build=[], sql=[], gate=[], closure=[])

    class Period(module.OwnershipPeriod):
        def db_set(self, field, value, *a, **k):
            log.set.append((field, value))
            setattr(self, field, value)

        def add_comment(self, kind, text=None, *a, **k):
            log.comments.append((kind, text))

        def has_permission(self, ptype="read", *a, **k):
            log.sql.append(("perm", ptype))
            return allowed

    fields = dict(doctype="Ownership Period", name=NAME, consolidation_group="ZZG", data_area_id="ZZ01",
                  owner_node="CG-ZZG-", effective_date=_D(2025, 1, 1), end_date=None, docstatus=1)
    fields.update(over or {})
    doc = Period(before=None, **fields)

    def sql(query, values=(), **k):
        log.sql.append((query, tuple(values) if not isinstance(values, dict) else values))
        assert "FOR UPDATE" in query, "the node's periods are read with a locking read"
        # like frappe.db.sql: tuples unless as_dict=True (an attribute read on a tuple raises)
        if k.get("as_dict"):
            return [types.SimpleNamespace(name=n, effective_date=d) for n, d in later]
        return [(n, d) for n, d in later]

    module.frappe.db.sql = sql
    module.frappe.get_doc = lambda doctype, name, *a, **k: doc
    module.sync_doctype_after_commit = lambda *a, **k: log.sync.append(a)
    module.after_commit_once = lambda *a, **k: log.closure.append(a)
    module.queue_build_request = lambda d, method, scope=None: log.build.append((d.name, method, scope))
    module.assert_open_between = gate or (lambda *a, **k: log.gate.append((a, k)))
    module._period_start_containing = lambda date: period_start
    module.frappe.session.user = "ZZ-user@example.com"
    module.frappe.utils.now = lambda: "2026-12-07 10:00:00"
    return module, doc, log


def test_ends_an_open_ended_period_writes_syncs_builds_and_records_the_comment():
    module, doc, log = _holding()
    module.end_holding(NAME, "2026-03-31", "Associate sold to a third party")
    assert log.set == [("end_date", _D(2026, 3, 31))]
    assert len(log.sync) == 1 and log.sync[0][0] == "Ownership Period"
    # db_set fires no doc_events hook, so the consolidation build the hooks.py trigger gives a
    # submit is requested here too (the exit journal is in domain:consolidation)
    assert sorted(log.build) == sorted([(NAME, "end_holding", "consolidation"), (NAME, "end_holding", "scenarios")])
    assert log.closure, "the hierarchy closure is resent like on_submit"
    (kind, text), = log.comments
    assert kind == "Info"
    for part in ("ZZ-user@example.com", "open", "2026-03-31", "Associate sold to a third party"):
        assert part in text, (part, text)
    # the period holding the new end date is gated, from its first day to the old end
    (args, _), = log.gate
    assert args[0] == _D(2025, 12, 1) and args[1] is None, args


def test_refuses_a_period_that_already_has_an_end_date():
    # Only an open-ended period is ended here. Shortening a dated one could open a gap before a
    # successor that starts the day after its old end (a window of (new end, old end] misses it), or
    # move the exit of a deal that ended it (a Business Disposal, a superseding change).
    _refused({"end_date": _D(2027, 12, 31)}, end="2026-06-30", fragment="open-ended")
    _refused({"end_date": _D(2026, 3, 31)}, end="2026-03-15",
             later=[("OP-ZZG-ZZ01-2026-04-01", _D(2026, 4, 1))], fragment="open-ended")


def _refused(over=None, end="2026-03-31", reason="Exit", fragment="", **kw):
    module, doc, log = _holding(over, **kw)
    with pytest.raises((_Refused, module.frappe.PermissionError)) as e:
        module.end_holding(NAME, end, reason)
    assert fragment in str(e.value), str(e.value)
    assert log.set == [] and log.sync == [] and log.build == [] and log.comments == [], "nothing written"
    return log


def test_refuses_a_draft_or_cancelled_period():
    for status in (0, 2):
        _refused({"docstatus": status}, fragment="submitted")


def test_refuses_a_period_that_already_ends_on_or_before_the_date():
    _refused({"end_date": _D(2026, 3, 31)}, fragment="open-ended")
    _refused({"end_date": _D(2026, 1, 31)}, fragment="open-ended")


def test_refuses_a_date_before_the_period_started():
    _refused(end="2024-12-31", fragment="before")


def test_refuses_a_missing_reason_or_date():
    _refused(reason="  ", fragment="reason")
    _refused(end="", fragment="End Date")


def test_refuses_without_the_submit_right():
    log = _refused(allowed=False, fragment="submit")
    assert ("perm", "submit") in log.sql


def test_refuses_when_a_closed_period_is_affected():
    def gate(start, end=None, action="run", end_exclusive=False):
        raise _Refused(f"Cannot {action}: it changes fiscal period P3 of FY2026, which is closed.")
    _refused(gate=gate, fragment="end a holding")


def test_refuses_when_a_later_period_on_the_node_would_leave_a_gap():
    log = _refused(later=[("OP-ZZG-ZZ01-2026-07-01", _D(2026, 7, 1))], fragment="OP-ZZG-ZZ01-2026-07-01")


def test_the_node_read_covers_group_entity_and_owner_and_other_periods_only():
    module, doc, log = _holding()
    module.end_holding(NAME, "2026-03-31", "Exit")
    query, values = [c for c in log.sql if "FOR UPDATE" in c[0]][0]
    for column in ("consolidation_group", "data_area_id", "owner_node", "docstatus", "effective_date", "name"):
        assert column in query, column
    assert "ZZG" in values and "ZZ01" in values and "CG-ZZG-" in values and NAME in values


def test_no_commit_and_no_save_in_the_method():
    src = open(os.path.join(APP_DIR, "consolidation", "doctype", "ownership_period", "ownership_period.py")).read()
    body = src.split("def end_holding")[1:]
    assert body, "end_holding exists"
    text = "".join(body)
    assert "db.commit" not in text and "self.save(" not in text and ".save(" not in text
    assert 'frappe.whitelist(methods=["POST"])' in src
    assert "not by the product owner" in src, "the decision's provenance is cited in the code"


def test_the_button_is_on_submitted_open_ended_periods_and_posts():
    js = open(JS).read()
    for part in ("End holding", "docstatus !== 1", "frm.doc.end_date", "end_holding", "Reason", "End Date", "frappe.call", "POST", "reload_doc"):
        assert part in js, part
