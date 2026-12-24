"""Exact pence, UK dates and penny allocation. No floats."""
import calendar
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from lib.local_seo.util import UK, EngineError, parse_instant


def at(value):
    """An instant. A plain date means UK midnight at the start of that day."""
    if value is None or value == "":
        return None
    if isinstance(value, str) and len(value) == 10:
        return parse_instant(datetime.combine(date.fromisoformat(value), time(), UK))
    return parse_instant(value)


def day(value):
    """The UK calendar day. A plain date keeps its stated meaning."""
    if isinstance(value, str) and len(value) == 10:
        return date.fromisoformat(value)
    return at(value).astimezone(UK).date()


def month(value):
    return day(value).isoformat()[:7]


def pence(value):
    """Round an exact amount half up, away from zero."""
    f = Fraction(value)
    return int((Decimal(f.numerator) / Decimal(f.denominator)).quantize(Decimal(1), ROUND_HALF_UP))


def bps(part, whole):
    return None if not whole else pence(Fraction(part, whole) * 10000)


def allocate(total, weights):
    """Split whole pence by weight. Spare pennies go by largest remainder, then by id, so the parts always add back."""
    weights = {k: Fraction(w) for k, w in weights.items()}
    whole = sum(weights.values())
    if any(w < 0 for w in weights.values()) or whole <= 0:
        raise EngineError("allocation needs positive weights")
    sign, size = (-1 if total < 0 else 1), abs(total)
    exact = {k: size * w / whole for k, w in weights.items()}
    out = {k: int(v) for k, v in exact.items()}
    spare = size - sum(out.values())
    for k in sorted(exact, key=lambda k: (out[k] - exact[k], k))[:spare]:
        out[k] += 1
    return {k: sign * v for k, v in out.items()}


def add_months(start, n, anchor=None):
    """The same day n months on, clamped to month end. Pass the original day so 31 January returns to the 31st."""
    m = start.year * 12 + start.month - 1 + n
    y, mm = divmod(m, 12)
    return date(y, mm + 1, min(anchor or start.day, calendar.monthrange(y, mm + 1)[1]))


def days(n):
    return timedelta(days=n)
