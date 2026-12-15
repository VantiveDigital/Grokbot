# Proposal: record which ad each enquiry came from

**Nothing here is applied.** It is the smallest change that would make ad-level results possible.

## Where the trail breaks today

| Step | Website form | Form inside Meta |
|---|---|---|
| Ad link | `utm_content` names the ad | Meta holds the ad id and lead id |
| `/book` page | Reads `fbclid`. Live code ignores `utm_content` | Not visited |
| Site `api/call-me` | Sends a server `Lead` event and forwards the form, no ad | Not used |
| Groundwork `call_requests` | Stores the click cookie value. Live table has no `ad` column | No row: arrives through the GHL lead webhook |
| GHL contact | Same contact id, no ad | Contact made by GHL. Whether the Meta lead id survives is unverified |
| Onboarding, Stripe | Linked by contact, then customer | Same |

Most of the website fix was already written on 21 November and is not live:

- Site repo, uncommitted: `src/components/jobsheet/BookingForm.tsx` and `src/app/api/call-me/route.ts` pass `utm_content` as `ad`.
- `Desktop/groundwork`: `src/lib/os/leads/call-me.ts` and `supabase/migrations/20261121000100_call_request_ad.sql`.
- The live Groundwork source, `groundwork-top3-fix`, has neither.

## Order, once Nik approves

1. Migration, before any code. The column is optional, so current forms keep working:

```sql
alter table call_requests add column if not exists ad text check (ad ~ '^[A-Za-z0-9_-]{1,60}$');
```

2. Groundwork: move only the `ad` parts of `call-me.ts` into the live branch. Do not deploy the older checkout.
3. Site: ship the two changed files. A bad or missing tag is dropped and the form still sends.
4. Keep a private list of `utm_content` to ad id. One tag per ad, never reused. The engine then checks the ad id against the account and its running dates.

Later, only if needed: a first-touch store for visits before the form, and a retry key so one form sent twice is one request.
No new question for the tradesperson and no new booking step. If someone declines tracking, the source is recorded as unavailable.

## Roll back

Ship the previous site and Groundwork builds. Leave the column in place: it is optional and nothing depends on it. Delete no rows and resend no events.

## Proof

`test_levels_never_claim_more_than_the_evidence`, `test_ad_outside_account_or_dates_is_not_credited` and the companion fixture cover how a tagged, untagged,
wrong or late ad is treated. The live page itself has not been tested.
