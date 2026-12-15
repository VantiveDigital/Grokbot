# Grokbot restart and low-cost routines

**15 December update** Read [LIVE.md](LIVE.md) first for current morning checks and restart verification. It supersedes the proposed schedule below.

Read [AGENTS.md](AGENTS.md) first. These are proposed host settings. Publishing the repo starts nothing. No script here supplies an internet-facing endpoint, runs a model, controls a Grok schedule or sends sales texts.

## Tuesday checks

Use the existing trusted Python environment from the checkout root. The host needs Python 3.10+, UK time zone data, its private client registry for client tools and a restricted database connection for these checks. Never copy a desktop secrets file into Git. Verify access on the actual host. Local availability proves nothing about the box.

    python -m unittest discover -s tests
    python scripts/check_db_access.py
    python scripts/morning_calls.py
    python scripts/pilot_checks.py sales

For submissions run `python scripts/pilot_checks.py forms --since <ISO-time-with-offset>` using the last successful intake checkpoint. If unknown, reconcile privately against the previous handover before setting it. IDs are private. Output is for internal review only. Keep external evidence in its source system.

Morning and pilot checks return 0 for empty, 3 for review and 1 for an incomplete read. Never interpret failure as empty. A truncated batch needs manual reconciliation before advancing the checkpoint. Recheck each held proposal in GHL. A flag does not block any live sender.

## Proposed host routing in Europe/London

| Trigger | Script work | Model work |
| --- | --- | --- |
| Weekdays 08:45 before Nik's 09:00 calls | morning_calls.py once, include overnight and weekend requests | One Doodle pass if there is work. No separate Sales briefing. |
| Eligible inbound GHL SMS | Verified event, coalesce, reread, deduplicate | Sales for the latest eligible turn only |
| Form submitted | Read submitted rows once, overlap last successful checkpoint. If no event source, one daily fallback while needed | Onboarding on new case or changed blocker |
| Trial or owner commitment due | One daily script while deadlines exist. Check scheduled work already in Groundwork | Operations only for changes needing action |
| Client health | Reuse report calendar and weekly stats, check approaching deadlines, failed deliveries and changed risk | Client Success on exception or due preparation |
| Ads, research, deeper QA | Only on request or relevant failure | Doodle assigns one scoped question |

Avoid paid model timers that merely run a script. Prefer host events and ordinary scheduled processes. No extra polling overnight. If the host cannot run scripts separately, combine checks into the existing morning pass. Do not run check_director.py as a routine. Track script runs, actual model wakes, duplicate suppressions, credits and commercial outcomes for a week before changing cadence.

### Passing results to the host

1. Capture each successful check's private JSON. Feed it on stdin to `python scripts/wake.py morning`, `sales` or `forms` respectively. Use a persistent state directory on one host. For optional care and ops adapters supply an items array with one stable ref and current issue per item. Exclude changing timestamps. Do not pipe a human-readable digest.
2. Exit 0 means silent. Exit 3 returns a role with changed zero-based indexes into the original items. Null indexes mean one whole morning review or one event. Exit 4 means schedule a non-AI recheck or defer to the next morning list. Exit 1 means incomplete. Aggregate identical failures once for Operations.
3. The gate records hashes for 90 days, one morning per UK weekday. It is a duplicate filter, not proof of processing. Persist source events before filtering, retain routing output until acknowledged, and reconcile unacknowledged work after interruption. Do not retry by blindly replaying a send. Test with isolated state. No production wake adapter is included.
4. For the morning list, verify the GHL diary, DND, notes, calls, messages, promises, demos, forms, client status and available business WhatsApp before deciding. The SQL returns candidates only. Include active leads missing from the database after checking GHL. An “other” task can be non-sales work. A booked lead may still need Nik's intro. Respect time requests. Combine duplicates and order by promised time and urgency. A missing source is a coverage gap.

**Example format, fictional**

- Sam · 09:15 · Requested callback. Confirm the areas he covers.
- Jo · after 11 · Saw the draft. Ask which service should lead.

## Inbound sales cutover

Checked 14 December. Two published agency workflows use Customer Replied. “Doodle - inbound reply webhook” targets the existing Cursor integration. “Inbound SMS Webhook Trigger” targets Groundwork's `/api/webhooks/ghl-lead`. The local source for that route builds a demo and queues a draft. There is separate `/api/webhooks/lead-reply` code. No corresponding reply-send proposals were found in the check. Verify actual deployed versions, filters, delivery logs, downstream handlers, costs and any other native responder before drawing conclusions. Do not add a third route.

- Trace a previously processed message by ID end to end. Verify a single authorised sender and a rollback path. Keep existing alerts, booked reminders and nurture separate. No live change in this handover.
- Use an authenticated receiver, validate agency location, inbound direction, SMS channel and unique contact and message IDs. Acknowledge promptly after durable capture. Never feed raw webhook fields as eligibility. Discard service calls, system events, outbound echoes and duplicate deliveries.
- Wait about 25 seconds from the **latest** inbound so rapid messages become one turn. Work from server receipt time. Have the trusted adapter supply JSON with contact, message_id, received_epoch (Unix seconds), latest_inbound and eligible booleans to `python scripts/wake.py reply`. Both booleans must be independently verified true. Re-read after the wait. Stale events over five minutes need review. Sunday and outside 08:00–19:00 UK defer. Keep immediate new-lead alerts.
- Enforce opt-outs immediately upstream. Stop on DND, refusal, existing customer, booked automation conflict, owner involvement, missing context, unanswered promise or another pending reply. Route ready-to-buy leads, complaints, pricing, terms, guarantees and human requests to Doodle for Nik. No chasing from elapsed time alone.
- After verified cutover, Sales may answer routine VANTIVE prospect SMS questions autonomously. Use one short useful reply in British English. No fake typing, invented proof or impersonation. Recheck eligibility, newest inbound ID, recent outbound, owner activity and suppression immediately before sending. Atomically reserve the message ID across senders. Verify delivery. Hold ambiguous outcomes. Pause on duplicate or unexpected activity.
- Before activation, test opt-out, concurrent owner reply, burst, replay, restart, delayed events, missing history, signed customer and wrong location. The offline unit tests cover only local logic. Verify end-to-end with an approved test contact. Roll back to the last verified single sender on failure.
