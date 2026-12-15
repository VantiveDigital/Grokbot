#!/usr/bin/env python3
"""Sort Nik's Gmail inbox with plain rules (non-AI port of Groundwork's inbox triage).

Each inbox email gets a category (urgent, needs_reply, fyi, newsletter, junk, check) and one of
Nik's own labels (To respond, Receipts and invoices, Security, Support, Notifications, Marketing,
Admin; only labels that exist in the mailbox; never creates labels). fyi/newsletter/junk leave the
inbox (archived); urgent, needs_reply and check stay. Hard signals as Groundwork: bulk headers
(List-Unsubscribe / Precedence bulk|list) are newsletters unless a strong rule says urgent/fyi; no-reply
senders never become needs_reply. Also lists conversations Nik already replied to (last message is
his, SENT) for archiving, like Groundwork's syncHandled.
Bot judgement: --overrides file.json {"<message id>": {"category": "...", "label": "..."}}.

DRY-RUN IS THE DEFAULT: nothing changes. --apply only ADDS one label and removes INBOX (archive).
Never deletes, trashes, spams, sends or drafts.
Usage:
  venv/bin/python scripts/gmail_triage.py [--max 100] [--overrides o.json] [--apply]
Writes data/gmail_triage/_all/<date>.json (subjects/senders only, no bodies).
"""
import argparse
import os
import re
import sys
from email.utils import parseaddr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import google  # noqa: E402
from lib.common import load_json, redact, save_json  # noqa: E402

MAILBOX_LABELS = ["To respond", "Receipts and invoices", "Security", "Support", "Notifications", "Marketing", "Admin"]
NO_REPLY = re.compile(r"(^|[._-])(no-?reply|do-?not-?reply|notifications?|mailer-daemon|bounce)([._-]|@)", re.I)
FREEMAIL = re.compile(r"@(gmail|googlemail|hotmail|outlook|live|yahoo|icloud|me|aol|btinternet|sky|talktalk|virginmedia)\.", re.I)
ARCHIVE = {"fyi", "newsletter", "junk"}
# (category, label, confidence, sender regex or None, subject regex) - first match wins
RULES = [
    ("urgent", "Receipts and invoices", 0.9, None, r"fail|unsuccessful|declined|past due|overdue|final demand|couldn.?t (process|charge)|unable to (charge|process)|card (has )?expir|insufficient|balance (is )?(running )?low|low balance|upgraded to a paid"),
    ("urgent", "Security", 0.85, None, r"suspend|disabled|restricted|at risk|policy violation|unusual activity|unresolved security|verification video"),
    ("urgent", "Notifications", 0.8, None, r"exceeded|quota|approaching your limits|service disruption|ends on|will end|expir(es|ing)|deadline|action required|important\]"),
    ("needs_reply", "To respond", 0.75, r"^(?!.*(no-?reply|notifications?@|mailer-daemon))", r"^\s*(re|fwd?):"),
    ("fyi", "Security", 0.85, None, r"security alert|sign.?in|new (device|login)|verification code|verify your|confirm your|one.?time (code|password)|password|2.?step|two.?factor|\b2fa\b|login code|permissions"),
    ("fyi", "Receipts and invoices", 0.85, None, r"receipt|invoice|payment (received|confirmation|successful)|your (payment|order)|order confirm|subscription (renewed|confirmation)|billing statement|refund"),
    ("fyi", "Notifications", 0.85, r"business.?profile|google\.com$|businessprofile", r"review|profile|business|insights|performance|manage"),
    ("fyi", "Admin", 0.7, None, r"terms of service|privacy policy|policy update|updates? to our terms|agreement|contract|pricing update"),
    ("fyi", "Support", 0.7, r"support|help|zendesk|intercom|freshdesk", r"ticket|case|request #|\[#|support"),
    ("newsletter", "Marketing", 0.7, None, r"webinar|newsletter|% off|sale\b|deal|offer|discount|black friday|cyber monday|free trial|last chance|introducing|what.?s new|digest|survey|feedback|tips|improve|capacity for|grow your"),
]


def headers(msg):
    return {h["name"].lower(): h["value"] for h in (msg.get("payload") or {}).get("headers", [])}


def classify(m):
    h = headers(m)
    name, email = parseaddr(h.get("from", ""))
    subj = h.get("subject", "")
    bulk = bool(h.get("list-unsubscribe") or re.search(r"bulk|list", h.get("precedence", ""), re.I))
    noreply = bool(NO_REPLY.search(email or ""))
    hit = None
    for cat, label, conf, sender, srx in RULES:
        if sender and not re.search(sender, email or "", re.I):
            continue
        if re.search(srx, subj, re.I):
            hit = (cat, label, conf, "rule")
            break
    if not hit:
        if bulk:
            hit = ("newsletter", "Marketing", 0.7, "bulk header")
        elif noreply:
            hit = ("fyi", "Notifications", 0.65, "no-reply sender")
        elif FREEMAIL.search(email or "") or "Re:" in subj[:4]:
            hit = ("needs_reply", "To respond", 0.65, "person, not bulk")
        else:
            hit = ("check", None, 0.0, "no rule")
    cat, label, conf, why = hit
    # Groundwork hard signals
    if bulk and cat not in ("urgent", "fyi", "junk", "newsletter"):
        cat, label, why = "newsletter", "Marketing", why + "+bulk"
    if cat == "needs_reply" and noreply:
        cat, label = "fyi", "Notifications"
    return {"id": m["id"], "thread": m["threadId"], "from": f"{name} <{email}>" if name else email, "subject": subj[:140],
            "date": h.get("date", "")[:31], "bulk": bulk, "category": cat, "label": label, "confidence": conf, "why": why,
            "has_own_label": None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=100)
    ap.add_argument("--overrides")
    ap.add_argument("--apply", action="store_true", help="add one label and archive (remove INBOX) only")
    a = ap.parse_args()
    G = google.GMAIL
    labels = {l["name"]: l["id"] for l in google.get(G + "/labels").get("labels", [])}
    own = [n for n in MAILBOX_LABELS if n in labels]
    own_ids = {labels[n] for n in own}
    ids, page = [], None
    while len(ids) < a.max:
        j = google.get(G + "/messages", {"q": "in:inbox", "maxResults": min(100, a.max - len(ids)), **({"pageToken": page} if page else {})})
        ids += [x["id"] for x in j.get("messages", [])]
        page = j.get("nextPageToken")
        if not page:
            break
    overrides = load_json(a.overrides) if a.overrides else {}
    items, handled = [], []
    for mid in ids:
        m = google.get(f"{G}/messages/{mid}", {"format": "metadata", "metadataHeaders": ["From", "Subject", "Date", "List-Unsubscribe", "Precedence"]})
        it = classify(m)
        it["has_own_label"] = bool(own_ids & set(m.get("labelIds", [])))
        if mid in overrides:
            it.update({k: v for k, v in overrides[mid].items() if k in ("category", "label")}, why="bot override", confidence=1.0)
        if it["label"] and it["label"] not in labels:
            it["label"] = None
        items.append(it)
    # conversations Nik already answered: last message in the thread is SENT
    for t in {i["thread"] for i in items if i["category"] not in ARCHIVE}:
        th = google.get(f"{G}/threads/{t}", {"format": "minimal"})
        msgs = th.get("messages", [])
        if msgs and "SENT" in msgs[-1].get("labelIds", []):
            handled.append(t)
    archive_threads = {i["thread"] for i in items if i["category"] in ARCHIVE} | set(handled)
    keep_threads = {i["thread"] for i in items if i["category"] not in ARCHIVE and i["thread"] not in handled}
    plan = {"label": [(i["id"], i["label"]) for i in items if i["label"] and not i["has_own_label"]],
            "archive_messages": [i["id"] for i in items if i["thread"] in archive_threads and i["thread"] not in keep_threads or (i["thread"] in handled)]}
    done = {"labelled": 0, "archived": 0, "errors": 0}
    if a.apply:
        for mid, lab in plan["label"]:
            try:
                google.gmail_modify(f"/messages/{mid}/modify", {"addLabelIds": [labels[lab]]})
                done["labelled"] += 1
            except Exception:
                done["errors"] += 1
        for mid in plan["archive_messages"]:
            try:
                google.gmail_modify(f"/messages/{mid}/modify", {"removeLabelIds": ["INBOX"]})
                done["archived"] += 1
            except Exception:
                done["errors"] += 1
    by = {}
    for i in items:
        by[i["category"]] = by.get(i["category"], 0) + 1
    path = save_json("gmail_triage", "_all", {"mode": "apply" if a.apply else "dry-run", "labels_in_mailbox": sorted(labels),
                                             "own_labels_used": own, "items": items, "replied_threads": handled, "plan": plan, "done": done})
    print(f"Gmail triage ({'APPLIED' if a.apply else 'dry run, nothing changed'}): {len(items)} inbox emails")
    print(f"  Nik's labels found: {', '.join(own) or 'none'} (missing: {', '.join(n for n in MAILBOX_LABELS if n not in labels) or 'none'})")
    print("  " + ", ".join(f"{k} {v}" for k, v in sorted(by.items(), key=lambda x: -x[1])))
    print(f"  plan: label {len(plan['label'])}, archive {len(plan['archive_messages'])} ({len(handled)} conversations you already replied to)")
    for i in [x for x in items if x["category"] == "urgent"][:5]:
        print(f"  URGENT: {i['subject'][:70]} ({i['from'][:40]})")
    if a.apply:
        print(f"  done: {done}")
    print(f"  saved {path}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("gmail_triage failed: " + redact(e)[:200])
        sys.exit(1)
