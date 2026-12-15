"""Billing-month cycles. Port of Groundwork src/lib/reports/cycle.ts."""
import calendar
from datetime import date, timedelta


def _anchor_in(y, m, anchor):
    while m < 0:
        m += 12
        y -= 1
    while m > 11:
        m -= 12
        y += 1
    last = calendar.monthrange(y, m + 1)[1]
    return date(y, m + 1, min(anchor, last))


def cycle_containing(day, anchor):
    d = date.fromisoformat(day)
    start = _anchor_in(d.year, d.month - 1, anchor)
    if start > d:
        start = _anchor_in(d.year, d.month - 2, anchor)
    nxt = _anchor_in(start.year, start.month, anchor)
    return {"start": start.isoformat(), "end": (nxt - timedelta(days=1)).isoformat()}


def previous_cycle(c, anchor):
    return cycle_containing((date.fromisoformat(c["start"]) - timedelta(days=1)).isoformat(), anchor)


def cycles_between(frm, to, anchor):
    out, c = [], cycle_containing(to, anchor)
    while c["end"] >= frm and len(out) < 24:
        out.append(c)
        c = previous_cycle(c, anchor)
    return out


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def cycle_label(frm, to):
    f, t = date.fromisoformat(frm), date.fromisoformat(to)
    if (f.year, f.month) == (t.year, t.month):
        return f"{f.day} to {t.day} {t.strftime('%B %Y')}"
    return f"{f.day} {MONTHS[f.month - 1]} to {t.day} {MONTHS[t.month - 1]} {t.year}"
