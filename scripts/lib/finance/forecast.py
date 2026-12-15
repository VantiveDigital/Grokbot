"""Dated cash calendar, growth model and offer sums. Trials and arrears are scenario lines, never banked cash."""
from fractions import Fraction

from .money import add_months, at, day, days, pence
from .recurring import next_renewals, per_month, today_of

CASES = ("evidenced", "trials_convert", "stress")


def stepped(opening, reserve, moves):
    """Movements already in order. The low matters more than the close."""
    cash = low = opening
    for m in moves:
        cash += m
        low = min(low, cash)
    return {"minimum": low, "closing": cash, "shortfall": None if reserve is None else max(0, reserve - low)}


def fee_for(book, customer, gross, cfg):
    """The last fee this customer was really charged at this price, else a labelled estimate."""
    seen = []
    for (_, k), e in book["entries"].items():
        parent = book["paid"].get(e.get("parent")) if k == "fee" else None
        if parent and customer and parent.get("customer") == customer and parent["signed_minor"] == gross:
            seen.append((at(e["occurred_at"]), -e["signed_minor"]))
    if seen:
        return max(seen)[1], False
    return pence(Fraction(gross * cfg["fee_estimate_bps"], 10000)) + cfg["fee_estimate_fixed_minor"], True


def lines(view, rows, invoices, book, cfg, start, end):
    """Every expected bank movement with its certainty. Anything without a date is listed apart."""
    out, undated = [], []
    items = {(i["subscription"], i["item"]): i for i in view["contract_items"]}
    for r in rows:
        if r["group"] not in ("active", "trial") or r["monthly_minor"] is None:
            continue
        i, live = items[(r["subscription"], r["item"])], r["group"] == "active"
        certainty, label, first = ("expected", "renewal", i.get("renews_on")) if live else ("conditional", "trial_payment", i.get("trial_end"))
        if not first or i["interval"] != "month" or i.get("interval_count", 1) != 1:
            undated.append({"ref": r["subscription"], "kind": label, "minor": r["monthly_minor"], "certainty": certainty})
            continue
        for d in next_renewals(day(first), end, i.get("billing_day")):
            # A renewal before the start has either been collected or is already in a payout: never count it again.
            lands = d + days(cfg["settlement_days"])
            if (live and d < start) or (r["ends_on"] and d >= day(r["ends_on"])) or not start <= lands < end:
                continue
            gross = pence(per_month(i, d))
            fee, guessed = fee_for(book, r["customer"], gross, cfg)
            out.append({"day": lands, "ref": f"{r['subscription']}@{d}", "kind": label, "minor": gross - fee, "certainty": certainty, "fee_estimated": guessed})
    for p in view["payouts"]:
        if p["state"] in ("pending", "in_transit"):
            line = {"ref": p["payout"], "kind": "payout_in_transit", "minor": p["minor"], "certainty": "expected"}
            if p.get("arrives") and start <= day(p["arrives"]) < end:
                out.append({"day": day(p["arrives"]), **line})
            else:
                undated.append(line)
    undated += [{"ref": i["invoice"], "kind": "open_invoice", "minor": i["remaining_minor"], "certainty": "conditional"} for i in invoices["rows"]
                if i["state"] == "open" and i["remaining_minor"]]
    for p in view["plan"]:
        if not p.get("first"):
            undated.append({"ref": p["ref"], "kind": "plan", "minor": p["minor"], "certainty": p["certainty"]})
            continue
        first, stop = day(p["first"]), min(end, day(p["until"]) + days(1)) if p.get("until") else end
        if p["every"] == "month":
            dates = next_renewals(first, stop)
        elif p["every"] == "once":
            dates = [first] if first < stop else []
        else:
            dates = [first + days(n) for n in range(0, max(0, (stop - first).days), 1 if p["every"] == "day" else 7)]
        out += [{"day": d, "ref": p["ref"], "kind": p.get("commitment") or "plan", "minor": p["minor"], "certainty": p["certainty"]} for d in dates if d >= start]
    return sorted(out, key=lambda m: (m["day"], m["minor"] > 0, m["ref"], m["minor"])), undated


def calendar(opening, start, weeks, moves, reserve):
    """7-day rows from the start day. Money out goes before money in on the same day."""
    known, cash, table = opening is not None, opening or 0, []
    low, low_on, driver, breach = cash, start, None, None
    moves = sorted(moves, key=lambda m: (m["day"], m["minor"] > 0, m["ref"], m["minor"]))
    for w in range(weeks):
        a, b = start + days(7 * w), start + days(7 * (w + 1))
        row, least, inward, outward = {"week": w + 1, "from": a.isoformat()}, cash, 0, 0
        begin = cash
        for m in (m for m in moves if a <= m["day"] < b):
            cash += m["minor"]
            inward, outward = inward + max(0, m["minor"]), outward + min(0, m["minor"])
            least = min(least, cash)
            if cash < low:
                low, low_on, driver = cash, m["day"], m["ref"]
            if known and reserve is not None and cash < reserve and breach is None:
                breach = {"day": m["day"].isoformat(), "short_minor": reserve - cash, "driver": m["ref"]}
        row.update({"in": inward, "out": outward, "net_so_far": cash - (opening or 0)})
        # Without a bank balance only the movement is honest.
        row.update(opening=begin if known else None, closing=cash if known else None, lowest=least if known else None,
                   headroom=least - reserve if known and reserve is not None else None)
        table.append(row)
    return {"rows": table, "lowest_minor": low if known else None, "lowest_net_movement_minor": low - (opening or 0), "lowest_on": low_on.isoformat(), "driver": driver,
            "first_breach": breach, "reserve_minor": reserve, "shortfall_minor": max(0, reserve - low) if known and reserve is not None else None}


def select(all_lines, case, cfg):
    moves = [m for m in all_lines if m["certainty"] == "expected" or case == "trials_convert"]
    if case == "stress":
        moves = [{**m, "day": m["day"] + days(cfg["stress_delay_days"])} if m["minor"] > 0 else m for m in moves]
    return moves


def cash(view, rows, invoices, book, cfg, previous=None):
    start = today_of(view) + days(1)
    end = start + days(7 * cfg["horizon_weeks"])
    position, reserve = view.get("bank_position") or {}, (view.get("owner") or {}).get("reserve_minor")
    opening = position.get("available_minor")
    stale = opening is not None and day(position["observed_at"]) != start - days(1)
    if stale:
        opening = None  # a balance from another day would hide or repeat whatever has moved since
    all_lines, undated = lines(view, rows, invoices, book, cfg, start, end)
    cases = {c: calendar(opening, start, cfg["horizon_weeks"], select(all_lines, c, cfg), reserve) for c in CASES}
    blockers = [n for n, bad in (("bank_balance", opening is None), ("reserve", reserve is None), ("planned_outflows", not (view["sources"].get("plan") or {}).get("complete")),
                                 ("undated_obligation", any(u["minor"] < 0 for u in undated))) if bad]
    changes = [(a["net_so_far"] - b["net_so_far"], a["from"]) for a, b in zip(cases["evidenced"]["rows"], previous or []) if a["from"] == b["from"]]
    return {"from": start.isoformat(), "to": (end - days(1)).isoformat(), "opening_minor": opening, "balance_out_of_date": stale, "cases": cases, "undated": undated,
            "blockers": blockers, "assumed_lines": sorted(p["ref"] for p in view["plan"] if p.get("assumed")), "fees_estimated": any(m.get("fee_estimated") for m in all_lines),
            "largest_adverse_change": min([c for c in changes if c[0] < 0], default=None), "lines": [{**m, "day": m["day"].isoformat()} for m in all_lines],
            "claim": "Planned movement only. Available cash is unknown." if blockers else "Forecast from a dated bank balance."}


def plans_needed(value, price, targets):
    out = []
    for t in targets:
        n = max(0, -(-(t - value) // price))
        out.append({"target_minor": t, "gap_minor": max(0, t - value), "plans": n, "ending_minor": value + n * price})
    return out


def growth(view, rows, cfg, scenarios):
    """Value at the close of each month. Each stage rate is applied once, with its own delay."""
    items = {(i["subscription"], i["item"]): i for i in view["contract_items"]}
    months = [add_months(today_of(view).replace(day=1), n) for n in range(1, cfg["model_months"] + 1)]
    priced = [r for r in rows if r["monthly_minor"] is not None]

    def value(group, end):
        """Exact value of current plans in force on a day. A trial counts from its first payable date."""
        return sum((per_month(items[(r["subscription"], r["item"])], end) for r in priced if r["group"] == group and not (r["ends_on"] and day(r["ends_on"]) <= end)
                    and (group != "trial" or r["trial_end"] and day(r["trial_end"]) <= end)), Fraction(0))

    out = {}
    for name, s in scenarios.items():
        rate = {k: Fraction(str(s.get(k, 0))) for k in ("requests", "request_to_signup", "signup_to_paid", "trial_to_paid", "monthly_loss")}
        if any(not 0 <= rate[k] <= 1 for k in rate if k != "requests"):
            raise ValueError("a share must be between 0 and 1")
        kept, clients, waiting, due, table = Fraction(1), Fraction(0), Fraction(0), {}, []
        for n, first in enumerate(months):
            end = add_months(first, 1) - days(1)
            kept, clients = kept * (1 - rate["monthly_loss"]), clients * (1 - rate["monthly_loss"])
            waiting += rate["requests"] * rate["request_to_signup"]
            launched = waiting if s.get("setup_slots") is None else min(waiting, Fraction(s["setup_slots"]))
            waiting -= launched
            due[n + s.get("months_to_pay", 1)] = launched * rate["signup_to_paid"]
            clients += due.get(n, 0)
            parts = value("active", end) * kept, value("trial", end) * rate["trial_to_paid"] * kept, clients * cfg["plan_price_minor"]
            table.append({"month": first.isoformat()[:7], "existing_minor": pence(parts[0]), "current_trials_minor": pence(parts[1]), "new_clients_minor": pence(parts[2]),
                          "total_minor": pence(sum(parts)), "setups_waiting_tenths": pence(waiting * 10)})
        reach = {}
        for t in cfg["targets_minor"]:
            hit = next((i for i, r in enumerate(table) if r["total_minor"] >= t), None)
            reach[str(t)] = None if hit is None else {"first_month": table[hit]["month"], "held_next_month": table[hit + 1]["total_minor"] >= t if hit + 1 < len(table) else None}
        out[name] = {"rows": table, "targets": reach, "assumptions": s}
    return out


def offer(control, variant):
    """Both arms keep everyone first assigned to them, including waived fees and people who said no."""
    out = {}
    for name, a in (("control", control), ("variant", variant)):
        setup, service = sum(a.get("setup_paid_minor", [])), sum(a.get("service_paid_minor", []))
        known = a.get("mature") and a.get("eligible") and None not in (a.get("costs_minor"), a.get("refunds_minor"))
        out[name] = {"setup_minor": setup, "receipts_minor": setup + service, "paying_monthly_minor": service,
                     "setup_still_owed_minor": None if a.get("setup_agreed_minor") is None else a["setup_agreed_minor"] - setup - a.get("setup_waived_minor", 0),
                     "contribution_per_eligible_minor": pence(Fraction(setup + service - a["refunds_minor"] - a["costs_minor"], a["eligible"])) if known else None}
    c, v = out["control"], out["variant"]
    sure = None not in (c["contribution_per_eligible_minor"], v["contribution_per_eligible_minor"])
    return {**out, "receipts_difference_minor": v["receipts_minor"] - c["receipts_minor"], "monthly_difference_minor": v["paying_monthly_minor"] - c["paying_monthly_minor"],
            "verdict": "compare_with_uncertainty" if sure else "not_established"}


def reinvest(result, owner, cfg, extra=()):
    """Can dated extra spend be carried? extra: [(day, negative pence)]. The acquisition build still picks the campaign."""
    owner = owner or {}
    missing = result["blockers"] + [k for k in ("spend_cap_left_minor", "setup_slots", "acquisition_supported", "open_failures") if owner.get(k) is None]
    if missing:
        return {"decision": "hold", "reason": "inputs_missing", "missing": missing, "room_minor": None}
    start, asked = day(result["from"]), -sum(m for _, m in extra)
    base = [{**m, "day": day(m["day"])} for m in result["lines"]] + [{"day": d, "minor": m, "ref": "extra_spend", "certainty": "expected"} for d, m in extra]
    short = {c: calendar(result["opening_minor"], start, cfg["horizon_weeks"], select(base, c, cfg), result["cases"][c]["reserve_minor"])["shortfall_minor"]
             for c in ("evidenced", "stress")}
    limits = {"spend_cap": owner["spend_cap_left_minor"], **{f"cash_{c}": result["cases"][c]["lowest_minor"] - result["cases"][c]["reserve_minor"] for c in short}}
    for name, stop in (("setup_slots", owner["setup_slots"] <= 0), ("acquisition", not owner["acquisition_supported"]), ("service_failures", owner["open_failures"] > 0)):
        if stop:
            limits[name] = 0
    room, tightest = min((v, k) for k, v in limits.items())
    ok = room > 0 and room >= asked and not any(short.values())
    return {"decision": "review_possible" if ok else "hold", "reason": None if ok else "limit_reached", "tightest": tightest, "room_minor": max(0, room),
            "asked_minor": asked, "shortfall_after": short}
