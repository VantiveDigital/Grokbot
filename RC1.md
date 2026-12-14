# VANTIVE | Trade Onboarding RC1

14 December 2026 · Internal installation and acceptance sheet

Use **Vantive - Trade Onboarding - Dec 2026 RC1**, version 1, from Vantive Template in [Account Snapshots](https://app.gohighlevel.com/snapshots). The 28 assets include six workflows and two workflow folders. This release has been inspected in the library. An isolated import and live delivery tests are outstanding. Preserve the November version. Never bulk-load over clients.

## Enter once per account

Use the submitted Groundwork form and confirmed handover details. Set the location name and email in Business Profile. Set Europe/London. Check all seven custom values after import, including any inherited or placeholder data.

| Custom value | Source and check |
| --- | --- |
| Lead Alert Number | Approved test recipient during QA. Switch to the tradesperson’s confirmed mobile for handover and confirm receipt. |
| Company Phone | Public business line routed through this GHL account. Check forwarding separately. |
| Google Reviews URL | Verified profile’s direct review URL. Open both Google Review and Leave a Review and check the business before ordering NFC. |
| Company Landline | Existing verified landline if used. Otherwise leave empty. |
| Company Address | Confirmed business address. Respect service-area privacy. |
| Company Email | Verified enquiry inbox. Keep aligned with Business Profile. |
| Opening Hours | Actual client hours. Reminder hours are a separate workflow setting. |

## Before enabling

For a confirmed RC1 installation, record `"snapshot_profile": "rc1"` in the private client entry. Run `python scripts/ghl_workflows.py --client CLIENT_SLUG --profile rc1` for a fresh inventory. Explicit selection catches even an import with both helpers missing. Automatic detection uses either helper as a clue only. Unknown and older accounts get a basic check. A green inventory never proves delivery. Record pass, fail or untested per scenario, with location, version, event time, evidence reference and owner. Doodle should receive only exceptions and decisions.

1. Check the Jobs Pipeline, Enquiry Message, Enquiry Summary and Job Postcode. Clone the approved AI Studio design separately. Only the intended production site should submit to the form workflow. Map the current job to Enquiry Message.
2. Train **Vantive - Client Website** on this client’s approved domain only. Verify locality, services and callback details. Confirm the model available after GHL’s 15 December migration. Connect **Chat Widget** to this location’s live chat only and install its **Vantive - Trade Enquiries - Chat Only** embed. Do not reuse another location’s embed.
3. Check summary generation after 15 minutes of inactivity and at least three messages. It must save to Enquiry Message and invoke the Conversation AI workflow directly once. No independent widget-tag trigger is needed. Check the workflow target after import.
4. Confirm opt-outs, number verification and forwarding. Disable native missed-call text back. Check the 24h Cooldown and Cancel Reminder helpers are enabled and reference the imported Missed Call Text Back workflow before enabling it. Verify completed inbound call, chat and AI Studio workflows. Keep Voice AI off unless purchased. Use Reputation for review requests. Connect Google and verify Reputation settings separately.

## Acceptance checks

Use authorised test contacts only. Record the event, local time, GHL execution, rendered content and actual delivery. Check the destination account, never just the master.

- Miss twice within minutes. Expect one initial text with the correct account name. Repeat at hour 23 and verify suppression. The next eligible miss after hour 24 should work.
- With no reply, expect one reminder after four hours within 09:00–19:00 Monday to Saturday. The timer expires the reminder at 24 hours. Test a Saturday evening miss.
- Repeat separately with an SMS reply, a completed incoming call, a completed outbound callback, a delivery error and an opt-out. Check no second text follows. Check a reply during an overnight wait too. GHL cannot detect conversations outside its records.
- Test an answered call, a new form, a returning customer with different job details and a completed chat. Check one accurate alert and the correct opportunity. Check a short abandoned chat separately. It may never meet the summary threshold.
- Confirm only the intended business receives alerts, both review links resolve correctly and the bot has no inherited client data. Hold release on any mismatch. Change the Google profile phone last, after Nik confirms readiness.

The source template retains a draft backup named **Archive - Missed Call Text Back - 14 Dec 2026**. Never run it alongside the new workflow. No existing client accounts have received RC1.
