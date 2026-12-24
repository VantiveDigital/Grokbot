"""Private weekly review of the first five terms. No paid lookups or writes."""

SQL = """
select c.slug,k.term,k.priority,s.completed_at,s.point_count,
 count(p.id)::int as samples,
 count(*) filter(where p.observation->'pack'->>'state'='hit')::int as search_hits,
 count(*) filter(where p.observation->'maps'->>'state'='hit')::int as map_hits,
 count(*) filter(where p.observation->'maps'->>'state'='hit'
   and p.observation->'maps'->>'rank' in ('4','5','6','7','8','9','10'))::int as near,
 count(p.id) filter(where p.observation is null or p.observation->'maps'->>'state'='failed'
    or p.observation->'pack'->>'state'='failed')::int as unchecked
from clients c join locations l on c.id=l.client_id and l.is_primary
join lateral (select id,term,priority from keywords where location_id=l.id
              and is_active order by priority,term limit 5) k on true
left join lateral (select id,completed_at,point_count from rank_scans where location_id=l.id
                   and validated is distinct from false and (measured_place is null or measured_place=l.google_place_id)
                   and status='complete' and grid_generation=l.grid_generation
                   order by completed_at desc limit 1) s on true
left join rank_snapshots p on p.scan_id=s.id and p.keyword_id=k.id
where c.slug=any(%s) and c.status='active' and c.rank_tracking
group by c.slug,k.term,k.priority,s.completed_at,s.point_count order by c.slug,k.priority,k.term
"""


def weekly_review(names, read):
    result = {}
    for row in read(SQL, (names,)):
        if row["slug"] not in names:
            continue
        if not row["samples"]:
            action = "await_baseline"
        elif row["unchecked"] or row["point_count"] != row["samples"]:
            action = "verify_measurement"
        elif row["near"]:
            action = "review_service_page_and_matching_projects"
        elif not (row["map_hits"] or row["search_hits"]):
            action = "verify_identity_area_and_service"
        else:
            action = "compare_like_for_like_and_check_enquiries"
        result.setdefault(row["slug"], []).append({
            "term": row["term"], "next": action, "near": row["near"],
            "maps": row["map_hits"], "search": row["search_hits"],
            "scan": row["completed_at"].isoformat() if row["completed_at"] else None,
        })
    return result
