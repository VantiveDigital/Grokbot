"""GBP performance + reviews helpers (read-only). Port of Groundwork src/lib/gbp/client.ts."""
from datetime import date

from . import google as g

METRICS = {
    "CALL_CLICKS": "calls",
    "WEBSITE_CLICKS": "websiteClicks",
    "BUSINESS_DIRECTION_REQUESTS": "directions",
    "BUSINESS_IMPRESSIONS_DESKTOP_SEARCH": "searchViews",
    "BUSINESS_IMPRESSIONS_MOBILE_SEARCH": "searchViews",
    "BUSINESS_IMPRESSIONS_DESKTOP_MAPS": "mapViews",
    "BUSINESS_IMPRESSIONS_MOBILE_MAPS": "mapViews",
}
FIELDS = ["calls", "websiteClicks", "directions", "searchViews", "mapViews"]


def fetch_daily(location, start, end):
    """fetchDailyMetrics: one row per day; trailing days after the last reported value dropped."""
    params = [("dailyMetrics", m) for m in METRICS]
    for key, d in (("startDate", start), ("endDate", end)):
        params += [(f"dailyRange.{key}.year", d.year), (f"dailyRange.{key}.month", d.month), (f"dailyRange.{key}.day", d.day)]
    j = g.get(f"{g.PERFORMANCE}/{location}:fetchMultiDailyMetricsTimeSeries", params)
    by, reported = {}, set()
    series = ((j.get("multiDailyMetricTimeSeries") or [{}])[0].get("dailyMetricTimeSeries") or [])
    for s in series:
        field = METRICS.get(s.get("dailyMetric"))
        for p in (s.get("timeSeries") or {}).get("datedValues") or []:
            dt = p["date"]
            day = f"{dt['year']}-{dt['month']:02d}-{dt['day']:02d}"
            row = by.setdefault(day, {"date": day, **{f: 0 for f in FIELDS}})
            if p.get("value") is not None:
                row[field] += int(p["value"])
                reported.add(day)
    last = max(reported) if reported else ""
    return sorted((r for r in by.values() if r["date"] <= last), key=lambda r: r["date"])


def sum_range(days, frm, to, hides=False):
    rows = [d for d in days if frm <= d["date"] <= to]
    out = {f: sum(r[f] for r in rows) for f in FIELDS}
    if hides:
        out["directions"] = 0
    out["actions"] = out["calls"] + out["websiteClicks"] + out["directions"]
    out["views"] = out["searchViews"] + out["mapViews"]
    out["days"] = len(rows)
    out["from"], out["to"] = frm, (rows[-1]["date"] if rows else frm)
    return out


def months_from_days(days, hides=False):
    """Calendar-month rollup like gbp_metrics (covered_to = last day present)."""
    months = {}
    for d in days:
        k = d["date"][:7] + "-01"
        m = months.setdefault(k, {"month": k, **{f: 0 for f in FIELDS}, "coveredTo": d["date"]})
        for f in FIELDS:
            m[f] += d[f]
        m["coveredTo"] = max(m["coveredTo"], d["date"])
    out = []
    for k in sorted(months):
        m = months[k]
        if hides:
            m["directions"] = 0
        m["actions"] = m["calls"] + m["websiteClicks"] + m["directions"]
        out.append(m)
    return out


def account_location_path(account, location):
    return f"{account}/{location}"


def list_v4(path, key, pages=5):
    out, tok = [], None
    for _ in range(pages):
        p = {"pageSize": 100 if key != "reviews" else 50}
        if key == "reviews":
            p["orderBy"] = "updateTime desc"
        if tok:
            p["pageToken"] = tok
        j = g.get(f"{g.V4}/{path}/{key if key != 'mediaItems' else 'media'}", p)
        out += j.get(key, [])
        tok = j.get("nextPageToken")
        if not tok:
            break
    return out, j


STAR = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5}


def list_reviews(account, location, pages=10):
    path = account_location_path(account, location)
    out, tok, last = [], None, {}
    for _ in range(pages):
        p = {"pageSize": 50, "orderBy": "updateTime desc"}
        if tok:
            p["pageToken"] = tok
        last = g.get(f"{g.V4}/{path}/reviews", p)
        out += last.get("reviews", [])
        tok = last.get("nextPageToken")
        if not tok:
            break
    return out, last.get("totalReviewCount"), last.get("averageRating")
