"""Load saved evidence, cut it to what was known, and rebuild paged exports without losing or repeating rows."""
import json
import os

from lib.local_seo.util import EngineError, sha256_of

from . import FIXTURE_VERSION, schemas
from .money import at


def read_raw(path):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    raw.pop("expected", None)  # test answers are never visible to the engine
    return raw


def load(path):
    return schemas.upgrade(read_raw(path))


def is_fixture(raw):
    return raw.get("version") == FIXTURE_VERSION


def view(case, known_before, occurred_before=None):
    """Facts observed strictly before `known_before` and, when restating, that happened before `occurred_before`."""
    known = at(known_before)
    occurred = at(occurred_before) if occurred_before else known
    out = {**case, "known_before": known, "occurred_before": occurred}
    for table in schemas.ROWS:
        rows = [r for r in case.get(table) or [] if (r.get("observed_at") is None or at(r["observed_at"]) < known)
                and (r.get("occurred_at") is None or at(r["occurred_at"]) < occurred)]
        out[table] = newest(rows, schemas.KEYS[table]) if table in schemas.KEYS else rows
    for block in ("processor", "bank_position", "acquisition"):
        b = case.get(block)
        out[block] = b if b and (not b.get("observed_at") or at(b["observed_at"]) < known) else None
    return out


def newest(rows, key):
    """One row per thing: the version observed last. Two different versions seen at the same moment cannot be ordered."""
    best = {}
    for r in sorted(rows, key=lambda r: (at(r["observed_at"]), sha256_of(r))):
        k = tuple(r.get(f) for f in key)
        old = best.get(k)
        if old is not None and at(old["observed_at"]) == at(r["observed_at"]) and old != r:
            raise EngineError(f"two versions of one {key[0]} carry the same time; the export needs checking")
        best[k] = r
    return [best[k] for k in sorted(best, key=str)]


def gaps(case, *names):
    """Named sources that are missing or incomplete, with the reason given by the export."""
    src = case.get("sources") or {}
    return {n: (src.get(n) or {}).get("reason") or ("incomplete" if n in src else "not_supplied") for n in names if not (src.get(n) or {}).get("complete")}


def assemble(pages, checkpoint=None, max_pages=200):
    """Join cursor pages. A page is {"data": [...], "has_more": bool, "after": cursor it was asked for with}.

    The checkpoint moves only after a whole page passes, so a restart neither loses nor repeats a row."""
    state = {"rows": list((checkpoint or {}).get("rows") or []), "cursor": (checkpoint or {}).get("cursor"), "seen": list((checkpoint or {}).get("seen") or []),
             "complete": False, "reason": "no_final_page"}
    ids = {r["id"]: sha256_of(r) for r in state["rows"]}
    for n, page in enumerate(pages):
        if n >= max_pages:
            return {**state, "reason": "page_limit_with_more_records"}
        if not isinstance(page, dict) or page.get("error") or not isinstance(page.get("data"), list) or not isinstance(page.get("has_more"), bool):
            return {**state, "reason": "page_failed"}
        if page.get("after") != state["cursor"]:
            if page.get("after") in state["seen"] or page.get("after") is None:
                continue  # already taken before the restart
            return {**state, "reason": "page_missing"}
        fresh = {}
        for r in page["data"]:
            if not r.get("id"):
                return {**state, "reason": "row_without_id"}
            h = sha256_of(r)
            if {**ids, **fresh}.get(r["id"], h) != h:
                return {**state, "reason": "row_changed_while_reading"}
            fresh[r["id"]] = h
        state["rows"] += [r for r in {r["id"]: r for r in page["data"]}.values() if r["id"] not in ids]
        ids.update(fresh)
        if not page["has_more"]:
            return {**state, "complete": True, "reason": None}
        last = page["data"][-1]["id"] if page["data"] else None
        if last is None or last == state["cursor"] or last in state["seen"]:
            return {**state, "reason": "cursor_repeated"}
        state["seen"], state["cursor"] = [*state["seen"], state["cursor"]], last
    return state
