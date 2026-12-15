# Preparing Nik for client calls

Use the same Python environment as the existing scripts. Run from the checkout root.
Keep the real clients.json and data directory local and ignored. Do not use the example registry for real calls.

    python scripts/call_brief.py --client CLIENT_SLUG

This reads only saved client_stats and report_due results. It never refreshes them, spends money or sends anything.
Run after the existing weekly stats and daily report checks. A brief needs the per-client stats file
and today's all-client schedule. Treat stats over seven days old, metrics ending over ten days ago,
or a schedule over twelve hours old as incomplete. These are pilot settings.

Exit 1 means verify missing data first. Exit 3 means review the listed items. Exit 0 means no flags in the available checks.
Keep the brief internal. Check GHL for actual delivery, conversations and job quality before speaking to a client.
Ask Nik for any relevant WhatsApp context. Nik handles all contact.

Supply only the relevant environment variables per job. Stripe prefers STRIPE_RESTRICTED_KEY.
Onboarding prefers SUPABASE_READONLY_URL. Legacy variables are accepted if the newer ones are absent.
The scripts do not load a desktop credentials file automatically.
Run python scripts/check_db_access.py for a zero-row database check and python -m unittest discover -s tests for offline tests.
