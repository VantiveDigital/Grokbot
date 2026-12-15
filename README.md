# VANTIVE | Grokbot

**15 December update** Read [LIVE.md](LIVE.md) first for current morning checks and restart verification. It supersedes the proposed schedule below.

**Tuesday restart** — read [SALES.md](SALES.md) and [RUNBOOK.md](RUNBOOK.md) before any sales action. Groundwork owns scheduled follow-ups. Never replay the pause or duplicate a live sender.

Onboarding starts with [AGENTS.md](AGENTS.md), [ONBOARDING.md](ONBOARDING.md) and the [December RC1 installation and test sheet](RC1.md). Read these on every resumed case too.

**Start with [AGENTS.md](AGENTS.md)** for the five roles and restart instructions. [RUNBOOK.md](RUNBOOK.md) describes the proposed routines and reply checks. This is a repository handover only. The older toolkit below describes individual utilities.

Plain non-AI scripts that VANTIVE's Grok Bots call to save usage. AI only does judgement and writing.

## Rules

- No secrets in code (environment variables only).
- Read-only unless the script says otherwise.
- See RUNBOOK.md for test scope. New checks use stdout and private local state.

`scripts/morning-data.py` writes its last-run time to `/home/box/vantive/state/morning-data-last-run.txt` and needs `requests`.
Per-bot usage is in `TOOLKIT.md`. `clients.example.json` shows the structure of `clients.json`, which stays on the box.

Plain, tested, non-AI Python. Every VANTIVE bot can run these and read the short output (15 lines or
fewer). The AI only does judgement and writing.

- **Run with:** `/home/box/vantive/venv/bin/python /home/box/vantive/scripts/<script>.py ...`
- **Output:** each run saves a dated JSON file to `/home/box/vantive/data/<script>/<client-slug or _all>/<YYYY-MM-DD>.json`. A second run on the same day writes `-2`, `-3` and so on; files are **never overwritten**.
- **Clients:** `/home/box/vantive/clients.json` (slug, ids, phones, Stripe, grid centre). It is filled in from the APIs. A blank means "not known", never a guess. The generator is `/workspace/vantive-scripts-build/make_clients.py`.
- **Shared code:** `scripts/lib/`
  - `common.py`: paths, saving, secret redaction, dates
  - `google.py`: OAuth, GET only, plus a guarded Gmail modify
  - `ghl.py`: GET plus `/contacts/search` only
  - `dfs.py`: balance check, budget, paid calls never retried
  - `gbp.py`, `grid.py`, `heatmap.py`, `cycle.py`, `report.py` (Groundwork rules ported), `checks.py` (the per-bot runners)
- **Secrets:** env vars only (`GOOGLE_*`, `GBP_REFRESH_TOKEN`, `DATAFORSEO_*`, `GHL_VANTIVE_PIT`, `GHL_TOKEN_<locationId>`, optional `STRIPE_SECRET_KEY`, `SUPABASE_CONNECTION_STRING`, `PAGESPEED_API_KEY`). They are never printed, and everything saved is passed through `redact()`.

## Hard rules built into the code

- **No sending.** No script sends SMS, email or chat messages, and none creates drafts.
- **No edits.** Nothing edits a Google profile or a GHL account.
- **No deletes, no charges.** Nothing deletes anything anywhere, and nothing charges anything.
- **Gmail triage is limited.** `gmail_triage.py` is the only writer. It only does anything with `--apply`, and even then it can only *add* one of Nik's labels and remove INBOX (archive). `lib/google.gmail_modify` refuses TRASH or SPAM, refuses any other label removal, and refuses any non-modify path.
- **DataForSEO spend is capped.**
  - Paid scripts need `--max-cost`.
  - They check the free `/appendix/user_data` balance first.
  - They refuse when the estimate is over the cap.
  - They stop at the cap mid-run.
  - They never retry a paid call.
- **Checks never pay.** The `check_*` scripts never run a paid script, and they never run triage with `--apply`.

## Core scripts

| Script | What it does | Call | Inputs | Output (data/...) | Used by |
|---|---|---|---|---|---|
| `morning-data.py` | Morning task-list data from VANTIVE GHL | `morning-data.py [--days 14]` | GHL_VANTIVE_PIT | morning-data | Director |
| `gbp_performance.py` | Google profile calls taps, website clicks, directions, views (daily, by month) | `--client daz-roofing [--days 30 \| --from --to] [--history-months 18]` | GBP API | gbp_performance/<slug> | Client Care, Google & Web |
| `map_grid.py` | **PAID.** Map-pack rank grid (Groundwork runScan port) + colour heatmap PNG | `--client X --keyword "roofer accrington" --max-cost 0.30 [--size 7 --radius 5] [--estimate-only] [--render file.json]` | DataForSEO, postcodes.io | map_grid/<slug> (.json + .png) | SEO, Research |
| `ghl_activity.py` | Calls to the business line, enquiries, missed calls, text-backs, forms, live chats | `--client X [--days 30 \| --from --to]` | GHL_TOKEN_<loc> | ghl_activity/<slug> | Client Care |
| `gbp_reviews.py` | Reviews, new in window, unreplied, featured quote, review goal | `--client X [--since --until] [--grid file]` | GBP v4 | gbp_reviews/<slug> | Client Care |
| `monthly_report.py` | Monthly report JSON + HTML page + PNG + SMS draft (nothing sent) | `--client X [--month YYYY-MM] [--perf/--grid/--reviews/--ghl file]` | latest files above | monthly_report/<slug> | Client Care |
| `report_due.py` | Who is due a report/fortnightly text (5 days before Stripe renewal; text 14 days later; Sunday to Saturday; first report after 28 days) | `[--days 7] [--client X] [--stripe-json file]` | clients.json | report_due/_all | Client Care, Director |
| `client_stats.py` | **Weekly** stats + flags (calls down 30%+, missed not texted back, broken sources) | `[--client X] [--skip-ghl]` | GBP + GHL | client_stats/<slug> and _all | Client Care, Ops & QA |
| `keyword_volumes.py` | **PAID.** Google Ads monthly search volume, town first then UK (~$0.09/task) | `--client X --keywords "a,b" --max-cost 0.10` | DataForSEO | keyword_volumes/<slug> | Research, SEO |
| `gbp_services.py` | Categories, services (vs ~32), service area, phone, address, website; optional vs site list | `--client X [--site-services file.txt\|"a,b"]` | GBP API | gbp_services/<slug> | SEO, Onboarding |
| `nap_check.py` | Website vs profile: name, phone, postcode (renders JS sites in Chrome) | `--client X \| --all [--url]` | GBP + site | nap_check/<slug> | Google & Web, Onboarding |
| `stripe_renewals.py` | Subscriptions, MRR, next renewal, report day | `[--from-json subs.json --customers-json cus.json]` (live if STRIPE_SECRET_KEY) | Stripe | stripe_renewals/_all | Money & Inbox |
| `onboarding_read.py` | Onboarding forms (groundwork.onboardings), SELECT only, matched to clients | `[--client X] [--from-json rows.json] [--full]` | SUPABASE_CONNECTION_STRING or MCP export | onboarding_read/<slug or _all> | Onboarding |
| `gmail_triage.py` | Sort Nik's inbox by rules: one of his labels; archive fyi/newsletter/junk; **dry run by default** | `[--max 100] [--overrides o.json] [--apply]` | Gmail | gmail_triage/_all | Money & Inbox |

## Extra read-only scripts (tools review)

| Script | What it does | Call | Output | Used by |
|---|---|---|---|---|
| `gsc_performance.py` | Search Console clicks, impressions, position, top queries (28d vs 28d) | `[--client X] [--days 28]` | gsc_performance/<slug> | SEO, Google & Web |
| `site_check.py` | Site up, https, SSL days left, response time, title/description, tel link, chat seen; `--psi` speed (needs PAGESPEED_API_KEY) | `[--client X] [--psi]` | site_check/<slug> | Google & Web, Ops & QA |
| `gbp_audit.py` | Profile health score: verification, description, hours, categories, services, website, photos, posts, review replies | `[--client X]` | gbp_audit/<slug> | Google & Web, Onboarding, SEO |
| `vantive_pipeline.py` | VANTIVE pipeline by stage, warm leads gone quiet, won/lost 30d, unread inbound | `[--stale 7]` | vantive_pipeline/_all | Sales, Ads |
| `ghl_workflows.py` | Standard workflows published per sub-account (MCTB, Conversation AI, forms, reviews...) | `[--client X]` | ghl_workflows/<slug> | Onboarding, Ops & QA |
| `dfs_balance.py` | DataForSEO balance + spend since last check, alarm under $5 / over $2 | `[--min 5 --max-spend 2]` | dfs_balance/_all | Ops & QA, Research |

## Per-bot entry points (read-only digests)

`check_sales.py`, `check_onboarding.py`, `check_client_care.py`, `check_google_web.py`, `check_ads.py`,
`check_money_inbox.py`, `check_ops_qa.py`, `check_research.py`, `check_seo.py` and `check_director.py`.

- **What they do:** each one reads the latest saved data, re-runs a script only when its data is stale, and prints "Needs attention" and "Next actions".
- **Where the digest goes:** each digest is saved to `data/check_<bot>/_all/`.
- **More detail:** `/home/box/vantive/TOOLKIT.md` covers when to run each one and what to do with the output.
