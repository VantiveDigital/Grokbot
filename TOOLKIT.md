# VANTIVE toolkit, by bot

Scripts live in `/home/box/vantive/scripts/` and are listed in `scripts/README.md`.

- **Running a script:** `venv/bin/python scripts/<name>.py`, from `/home/box/vantive`.
- **Start with [AGENTS.md](AGENTS.md)**. Use [RUNBOOK.md](RUNBOOK.md) for triggers. This is a legacy reference only. Ignore historical timing and outbound suggestions.
- **Safety:** the checks are read-only. They never send, edit, delete or spend.
- **Who acts:** bots report to Doodle. Nothing goes to Nik or a client directly.
- **What is already true about the data:**
  - Everything is saved as dated JSON under `data/<script>/<slug>/`, so earlier runs can be compared.
  - Groundwork's data can be unreliable, so cross-check it against these scripts.

## Sales
- **On demand** `check_sales.py`
- **What the output means:**
  - The warm count leaves out the bulk stages: SMS Outreach, Cold Call, Long Term Nurture and Not Interested.
  - "Went quiet" means a warm lead hasn't moved stage or been updated for 7 days or more. The freshest ones are listed first.
  - "Unread inbound" lists calls or texts in VANTIVE GHL that haven't been opened.
- **What to do next:**
  - Before drafting anything, check the lead's WhatsApp chat and GHL history.
  - Tailor the draft to past calls; Nik phones every lead himself.
  - Send the draft to Doodle.

## Onboarding
- Read [ONBOARDING.md](ONBOARDING.md) and [RC1.md](RC1.md) before every case. Check the installed version and preserve legacy exceptions.
- **On demand** `check_onboarding.py`
- **What it covers, for each trial or onboarding client:**
  - Google verification
  - Services on the profile (target about 32, matching the website)
  - Website vs profile name, phone and postcode (`nap_check`)
  - Standard GHL workflows, including missed-call text-back (`ghl_workflows`)
  - Onboarding form complete (`onboarding_read`)
  - Report phone on file
  - Trial ending within 7 days
- **Useful scripts:**
  - `gbp_services.py --client X --site-services "a,b,..."` compares the profile's services with the site's.
  - `onboarding_read.py --client X --full` gives the full form answers. The form is the source of truth.
- **What to do next:** send one batched change list per client to Doodle. Edits go into the GHL version of the site only.

## Client Care
- **On demand** `check_client_care.py`
  - It refreshes `report_due` (every 12 hours) and `client_stats` (weekly, which takes a few minutes).
- **What the output means:**
  - **Reports due:** listed for the next 7 days. Monthly reports are due 5 days before the Stripe renewal, and the fortnightly text 14 days later.
  - **Flags:** calls down 30% or more; missed calls not texted back; unreplied reviews.
- **What to do next:**
  - **For a due report:**
    1. Run `monthly_report.py --client X`. It writes JSON, an HTML page, a PNG, and an SMS draft in `report.sms.draft`.
    2. Check the numbers.
    3. Doodle sends it. The scripts never send anything.
  - **When a report can't go out yet:** "no report phone" or "billing unpaid" means it has to wait for Doodle first.
  - **When missed calls weren't texted back** check current publication, recent contact history, cooldown, delivery and forwarding. Do not count repeated misses within the same 24-hour cooldown as separate failures.

## Google & Web
- **On demand** `check_google_web.py`
  - `gbp_audit` and `site_check` refresh every 24 hours.
  - `nap_check` and `gsc_performance` refresh every 72 hours.
- **What the output means:**
  - **Profile score:** 0 to 100 from `gbp_audit`.
  - **Fixes listed:** verification, services, posts, hours and website.
  - **Site problems:** the site is down, http doesn't redirect to https, the SSL certificate has under 14 days left, or the site is slow.
  - **Mismatches:** name, phone or postcode differ between the site and the profile.
  - **Search Console:** clicks down 30% or more.
- **What to do next:**
  - Send Doodle one batched fix list per client.
  - Ask for Search Console to be added for any site that isn't in it.
  - A Google 403 means the profile isn't verified.

## Ads
- **On demand** `check_ads.py`
- **What the output means:**
  - New and interested leads in the Facebook Ads pipeline, plus ad leads that went quiet.
  - Ad-billing failures seen in Nik's inbox in the last 30 days.
  - No ads API is connected, so spend and cost per lead are unknown.
- **What to do next:** hand leads to Sales with context, and flag billing failures to Doodle.

## Money & Inbox
- **On demand** `check_money_inbox.py`
- **What the output means:**
  - **Stripe:** live if `STRIPE_SECRET_KEY` is set; otherwise it uses the last export from the Stripe connector, with its age shown. Refresh the export with the connector.
  - **Billing flags:** unpaid or past-due accounts, trials converting within 7 days, cancellations, and subscriptions that don't match a client.
  - **Inbox:** a dry-run triage of Nik's inbox: what's urgent this week and what could be archived.
  - **DataForSEO:** balance alarms.
- **What to do next:**
  - Billing is Nik's call; go through Doodle.
  - For the inbox tidy, run `gmail_triage.py --apply` only after Doodle says OK.
    - It only adds one of Nik's labels and archives.
    - It never deletes, trashes or sends.
  - Use `--overrides file.json` to correct individual emails.

## Ops & QA
- **On demand** `check_ops_qa.py`
- **What it checks:**
  - Env keys that are missing (names only).
  - A GHL token missing for any client.
  - How fresh each script's data is.
  - Data sources that are failing, e.g. a Google 403.
  - Missed-call text-back not published.
  - A website that is down.
  - Blanks in `clients.json`.
  - DataForSEO balance and spend since the last check.
- **What to do next:**
  - Fix stale data by running the script it names.
  - Report broken access to Doodle, with the reason.

## Research
- **On demand** `check_research.py`
- **What the output means:** clients with no tracked keywords, no search-volume data, or a map scan that is missing or older than 35 days. It also suggests `keyword_volumes` commands to run.
- **What to do next:**
  - Paid runs need Doodle's OK, and `--max-cost` is mandatory.
  - Keyword volumes cost about $0.09 per task.
  - A 7x7 map scan costs about $0.10 to $0.30. Run `map_grid.py --estimate-only` first.
  - `map_grid.py --render file.json` re-draws the heatmap for free.

## SEO
- **On demand** `check_seo.py`
- **What the output means:**
  - Map points where the client is in the top 3, from the latest scan.
  - Services on the profile below about 32, and fewer than 2 extra categories.
  - Search impressions with no clicks.
  - No target keywords chosen yet.
- **What to do next:**
  - Pick services and keywords using local DataForSEO data (local SEO is the main driver).
  - Keep the site and profile services the same.
  - Send Doodle one batched change list.

## Director (Doodle)
- **On demand** `check_director.py`
- **What it does:** re-runs any bot check whose digest is older than 12 hours, then prints the top items for each bot plus one next action each.
- **What to do next:** decide, then delegate. Only decisions and urgent items go to Nik, batched together.

## Client success checks

Read-only evidence, one private record per client, unsent drafts and an exceptions list. See [docs/client-success.md](docs/client-success.md).

## Local SEO engine (offline candidate, not in use)

`local_seo.py` plans searches and compares map scans from saved records. No network, spend or sending. Do not schedule it. See [docs/local_seo/README.md](docs/local_seo/README.md).

`acquisition.py` checks ad spend against enquiries, signups and cash from saved records. No network, spend or sending. Do not schedule it. See [docs/acquisition/README.md](docs/acquisition/README.md).

`finance_intel.py` explains plan value, collections, costs and 13-week cash from saved records. No network, charges or sending. Do not schedule it. See [docs/finance/README.md](docs/finance/README.md).
