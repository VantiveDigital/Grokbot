# Acquisition intelligence (offline release candidate)

Reads a saved snapshot and says what the ad account can and cannot prove. It never calls a service, changes a
budget, sends an event or contacts anyone. Not scheduled and not used by any bot. Read [HANDOVER.md](HANDOVER.md) to audit it.

```
python scripts/acquisition.py replay --fixture tests/fixtures/acquisition
python scripts/acquisition.py reconcile --offline --as-of 2026-12-15
python scripts/acquisition.py shadow-events --offline
python scripts/acquisition.py brief --offline
python scripts/acquisition.py ops-items --offline | python scripts/wake.py ops
python scripts/acquisition.py schema
```

Exit 0 complete and quiet, 3 review, 1 incomplete or error. stdout is JSON, stderr is one short redacted line.
`ops-items` returns 0 whenever it could write its list, because the list itself carries the result.

## Dates

- `--as-of 2026-12-14` means everything known by the end of that UK day. Clock changes are respected.
- A full instant with an offset also works. With neither, the snapshot's own `default_as_of` is used, so a replay never drifts.
- `--occurred-before` restates an earlier period with what is known at `--as-of`. The run is labelled `restated`.
- A figure read after the cut-off is dropped. Asking for 14 December from a snapshot read on 15 December gives gaps, on purpose.
- A delivery day read before that UK day ended is provisional and blocks the decision.

## Files

| Where | What |
|---|---|
| `<VANTIVE_PRIVATE_DIR>/data/acquisition/snapshots/*.json` | Inputs. The last file by name is used |
| `<VANTIVE_PRIVATE_DIR>/data/acquisition/runs/<run_id>/` | `manifest.json`, `funnel.json`, `attribution.csv`, `event_diff.json`, `experiments.md`, `brief.md` |
| `<VANTIVE_PRIVATE_DIR>/data/acquisition/latest_success.json` | Moves only for a complete run |

A run folder is written once. Saving is refused if an email, UK phone number, click id or key is found in any output.
Field definitions: [schemas/snapshot.json](schemas/snapshot.json).

## Rules worth knowing

- **New business:** first eligible request in the window, not a past client. Two owners of one business count once.
- **Joins:** exact verified links only. A shared phone or email is listed for a person to check, never merged.
- **Ad credit:** first verified paid touch in the 30 days before the first request. 7 and 28 days and last paid touch are shown as sensitivities. A click tag proves Meta, not which ad.
- **Unknown is not zero:** a source, stage or cost nobody recorded gives `null`.
- **Cash:** one entry per transaction id. Setup money is never a service payment. Refunds go back to the payment they reverse.
- **Cost per payer is media only** and provisional until signups pass their first due date plus grace.
- **No ad is ever named the winner.** Delivery ratios are listed for diagnosis.

Defaults in `scripts/lib/acquisition/config.py` (7-day payment grace, 10 mature signups, 80% of enquiries tied to an ad, weekday
9 to 6 calling hours) are proposals for Nik, not facts. Override with `--config FILE`.
