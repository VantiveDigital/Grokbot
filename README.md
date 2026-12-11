# VANTIVE ops scripts

Plain non-AI scripts that VANTIVE's Grok Bots call to save usage. AI only does judgement and writing.

## Rules

- No secrets in code (environment variables only).
- Read-only unless the script says otherwise.
- Every script is tested on real data before being listed.

## Index

| Script | What it does | Run command | Env vars |
| --- | --- | --- | --- |
| scripts/morning-data.py | Gathers GoHighLevel data for Nik's morning task list (recent conversations, who's waiting on Nik, booking alerts, booked leads, follow-ups due, calls/missed calls) as short plain text, read-only | `python scripts/morning-data.py [--since ISO] [--days N] [--followup-days N] [--no-save]` | GHL_VANTIVE_PIT |

`scripts/morning-data.py` writes its last-run time to `/home/box/vantive/state/morning-data-last-run.txt` and needs `requests`.
