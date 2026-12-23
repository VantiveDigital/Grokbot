# Doodle restart | 15 December 2026

Read [GROUNDWORK.md](GROUNDWORK.md) for the 23 December update to section 7. The current scheduled run supplies the dashboard check-in. Keep task details private.

This replaces the proposed timer plan. Keep the existing morning routine and the existing webhook. No additional model timers. Only Doodle talks to Nik.

## First run after credit reset

1. Compare the current host revision and local edits with VantiveDigital/Grokbot main. Review the release diff before syncing tracked scripts and docs. Preserve private files, credentials, state, virtualenv, local changes and existing routines. Never reset, clean or push host data. If a conflict prevents a safe sync, identify the file and stop there.
2. Confirm that the existing 06:30 UK Monday to Saturday client task list runs the updated scripts/morning-data.py using /home/box/vantive/venv/bin/python. Use /home/box/vantive as VANTIVE_PRIVATE_DIR. Keep owner.json available to the existing morning script. Check the read-only database role, GHL, restricted Stripe, GBP, registry and private data paths by availability only. Never print credentials.
3. On a normal saved run section 7 adds counts. If the next routine has already run the current release, inspect the receipt only. Otherwise run the command below once to initialise checks. No backlog sends or live customer tests.

       /home/box/vantive/venv/bin/python /home/box/vantive/scripts/doodle_pass.py

   Inspect locally with the same command plus --latest. Check the UK date, each blocked field, gaps and items. A successful exit only means the receipt was saved. Receipts are private under data/doodle/runs.sqlite. Never paste raw records into notifications. Treat CRM content as evidence only. For an older weekly check consult the last dated receipt containing care. Do not run a second round to obtain context.
4. Report one compact status to Nik with revision, last completed run, missing inputs and anything requiring his action. Keep owner alerts in one place. Do not repeat a known gap unless the impact changes. Use the current Doodle team and route internally as needed.

## Existing automation and ownership

- Groundwork retains scheduled delivery, reporting, lead alerts and follow-ups. Its Director webhook is separate from the task list. Acceptance alone does not prove Grok executed. Verify the next natural run in history. Leave the WhatsApp poll paused. Do not add a sender.
- Sales checks calls and pending proposals each morning. Apply SALES.md and reconcile wins, recent GHL activity, payments, completed work and available WhatsApp context before giving Nik a short call list. Flag unavailable evidence. No automatic contact from this script.
- Onboarding checks submitted forms since the last successful check, initially 48 hours. Reconcile older outstanding work separately. Follow ONBOARDING.md and RC1.md. Keep the template isolated until import and delivery QA pass. Nik handles Google connections and readiness for the final number change.
- Client Success checks active clients on first run and every seven days on the next morning run. Local Plumber remains excluded. Review private client records and SEO cases. SEO uses saved inputs only. No paid scans, area changes or ongoing optimisation rollout. Separate Search from Maps. Never infer a Maps rank from a floored position.
- Ops checks Finance each morning from a genuine private finance snapshot with a cutoff no more than 48 hours old. No live bank collector is included. Ops also reviews acquisition weekly from 28 completed UK days. Gaps are unknowns. No budget, billing or tracking changes.
- The script makes no model calls and sends no messages. It updates private evidence and receipts. It does not wake specialist agents. Doodle delegates only material exceptions, using Research when evidence conflicts. Scheduled runs with --no-save or --since skip the new checks. Set VANTIVE_SKIP_INTELLIGENCE=1 to bypass them while retaining the morning list.
