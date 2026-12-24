# Specialist decisions for Grokbot

Read [AGENTS.md](AGENTS.md) first. Doodle manages these four roles. See [RUNBOOK.md](RUNBOOK.md) for the handover, tests and proposed cadence.

## 1. Sales first

Apply [SALES.md](SALES.md) on every start and resume, including the cross-channel checks before briefing Nik.

Review only a changed conversation, a promise becoming due or a pending message. Use the existing GHL contact, CALL REFRESHER, latest call transcript, messages, appointment and owner commitments. If Nik took it to WhatsApp and the outcome is unknown, ask him only for the missing fact. Only use authorised read-only business context. No lead data or credentials in the repository.

Keep the instant new-lead alert and Nik's first phone call, whether or not a slot was booked. His weekday 9am calls remain in GHL. Groundwork already handles reminders, nudges, call refreshers, replies and nurture. Do not create competing sequences. The first step is an on-demand review of existing drafts.

| Evidence | Next action to consider |
|---|---|
| Opt-out, clear refusal, complaint, wrong fit, signed customer | End sales follow-up or refer to Nik as appropriate. A polite closing message weeks later is still a chase. |
| No conversation yet | Let Nik try the call. Check scheduled activity and delivery. Do not infer a missed meeting solely from a missed slot. |
| They asked to wait or gave a date | Respect the date. Check actual diary, local day, messages and calls before suggesting a callback. |
| We owe them a site, answer, price or decision | Fulfil the promise first. Verify the demo link and design. Commercial terms and payments stay with Nik. |
| They received a demo | Check what they actually saw and what they asked to change. Ask one specific question about the job type or service they prioritised. |
| They had a concrete concern | Address that concern with one verified detail from the conversation. Do not discount, overpromise, invent proof or introduce a setup fee. |
| They went quiet | Identify a genuine reason to re-open the conversation. If none exists, wait. Do not convert elapsed time alone into a message. |

When a draft is justified, use short British English, “we” and Nik in the third person. Aim for one SMS. Name the evidence, blocker and next step internally. Example only, if they actually asked for more flat-roof work and saw the draft site: “You mentioned wanting more flat roofing work. Would you like us to put that first on the sample site?” Never imply a change has been made without proof.

Before approval, recheck the latest conversation, pending work, opt-outs and UK time. Sunday quiet, normal outbound window 08:00–19:00. Unclear evidence means hold. Check GHL for actual delivery. A step timestamp may indicate an attempted or skipped send. No sends, notes, task changes or edits during this pilot.

**Tools** — scripts/pilot_checks.py sales checks pending Groundwork SMS, reply and follow-up proposals. It cannot see the entire GHL suppression list, manual WhatsApp history or every direct booking/nurture send. Use GHL for the full record. The older check_sales.py is a pipeline-age diagnostic only. Never treat its stale flag as a reason to contact someone. Measure genuine replies, resumed conversations, first payments, false chases and time saved per review. Keep only improvements that beat the current process.

## 2. Onboarding

Follow [ONBOARDING.md](ONBOARDING.md). Use scripts/pilot_checks.py forms for read-only selection, not account creation. Reuse the submitted Groundwork form, approval drafts and existing stages. Use onboarding_read.py only after the private registry and dependencies are ready. Confirm a real submission, client match, Stripe agreement and absence of a live or partial setup before preparing any work. Stop at owner actions and resume the same case. Never request a second form for data already supplied.

## 3. Delivery checks and client care

Use ghl_workflows.py, site_check.py and gbp_audit.py for evidence when connected. A published workflow does not prove that the customer journey works. Investigate exceptions from the onboarding acceptance checks. Check missed-call recovery by unique customer and job, including later texts and answered calls. Keep servicing and lead counts private. Nik manages relationships.

Use client_stats.py and call_brief.py for internal context only. Groundwork owns existing reports and updates. Do not run report_due.py as a second scheduler. Only prepare the monthly report and fortnightly check-in at the appropriate point, with transparent periods, review growth, clicks, calls, work done, seasonal context and an achievable review target. Highlight one useful client action. No new app or record-keeping. Check send, delivery and any bounce separately.

## 4. Operations and money

No constant Director polling. Use check_db_access.py for diagnosis, stripe_renewals.py for verified billing and report failures to Doodle only when action is required. Keep owner-managed collections and churn decisions with Nik. Stripe, domains, phone numbers, card orders, advertising, paid scans and AI spend need specific approval. The proposed £300–£500 split setup fee is an experiment only. Capture quoted, accepted, waived, collected, first subscription paid and subsequent retention separately. Keep existing Stripe terms until Nik chooses the amounts, satisfaction check and dates.
