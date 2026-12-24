"""One read in Doodle's existing morning pass. Never run a paid scan here."""
SQL = """
select c.slug, p.place_id is not null linked, p.state, p.starts, p.review_conflict,
       p.recorded_at is not null captured, p.rank_tracking, p.completed_at < now()-interval '18 days' stale,
       case when jsonb_typeof(l.gbp_profile->'serviceItems')='array'
            then jsonb_array_length(l.gbp_profile->'serviceItems') end services,
       exists(select 1 from onboardings o where o.client_id=c.id and o.submitted_at is not null) submitted,
       exists(select 1 from onboardings o where o.client_id=c.id and o.submitted_at is not null
              and jsonb_typeof(o.drafts->'servicePlan')='object') planned
from clients c left join locations l on l.client_id=c.id and l.is_primary
left join search_plan p on p.location_id=l.id
where c.status in ('active','setting_up') and coalesce(c.billing_status::text,'') not in ('canceled','cancelled')
order by c.slug
"""


def check_rows(rows):
    items = []
    for r in rows:
        issues = []
        if not r["linked"]:
            issues.append("verify listing")
        if r["linked"] and not r["captured"]:
            issues.append("capture starting profile")
        if r["rank_tracking"] and (r["starts"] != 5 or r["state"] != "ready" or r["stale"]):
            issues.append(f"{r['starts'] or 0}/5 baselines, {r['state'] or 'check setup'}" +
                          (", overdue" if r["stale"] else ""))
        if r["review_conflict"]:
            issues.append("Google review counts disagree")
        if r["services"] is None or r["services"] < 28:
            issues.append("verify service coverage" if r["services"] is None else
                          f"{r['services']} services, " + ("check approved plan" if r["planned"] else "prepare service research"))
        if issues:
            items.append({"slug": r["slug"], "checks": issues})
    return {"items": items}


def readiness():
    from pilot_checks import read
    return check_rows(read(SQL, ()))
