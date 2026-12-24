# The exchange harness reports the PREVIOUS session's result when a station is terminated

**2026-09-25** · `two_station_bench/two_station_exchange.py` · found while running a deliberately
marginal link (session D)

## The defect

Both stations log to **fixed filenames** — `A_ftx1f_init.jsonl`, `A_ic7300_resp.jsonl` — and
**append**. After six runs those files held six sessions each (five timestamp resets). `summarize()`
reads the file and reports the **last `session` record it finds**.

If a station never writes a `session` record — because it was terminated, crashed, or timed out —
its summary silently becomes **the previous run's**.

Measured:

| log | `start` events | `session` records |
|---|---|---|
| `A_ftx1f_init.jsonl` | 6 | 6 |
| `A_ic7300_resp.jsonl` | 6 | **4** |

The responder was terminated in both session D runs (`responder still running 60s after the
initiator exited -- terminating`), wrote no record either time, and both runs printed
**`delivered=3072B done=True keydowns=5 retx=0 ... peer_snr=27.5`** — verbatim session C's line.

## What it hid

Session D deliberately cut the initiator's drive (peak 0.15 → 0.02 → 0.012, −17.5 and −22 dB) to
force frames to fail. It worked. The initiator's own records for those two runs:

```
delivered=0  keydowns=7  retx=0  rung_changes=0  tx_rung_final=8  peer_snr=None
```

No rate report ever arrived, the station never left the anchor rung, and the session desynced —
`initiator rc=1`, responder killed. Six `rxfail` audio dumps were written and only 14 of 65
responder listens heard anything.

**The harness reported that as a 3072-byte success.** A failed session reading as a clean
delivery is the "plausible but wrong" outcome this project treats as the worst kind.

## Why it was nearly missed twice

The stale line is identical **to the digit** to the previous session's, which first looked like
proof of staleness, then like proof of determinism — the turnaround medians in this harness
genuinely are deterministic (ftx1f initiator read 0.659 s in sessions A and C independently), so
"identical numbers" is not by itself diagnostic. The decisive evidence is the **record count**:
six starts, four session records.

## Fixes, in order of value

1. **`summarize()` must read only the CURRENT run's records** — seek to the last `start` event, or
   filter on the session id it launched, and **report an explicit failure when no `session` record
   follows it** rather than falling back.
2. **Put the session id in the log filename** (`A_ic7300_resp_s204.jsonl`). Fixed names plus append
   is what allows cross-run contamination at all.
3. **Treat a terminated station as a failed run** in the harness's own exit status. `initiator rc=1`
   was printed and then contradicted by a success line three rows below it.


## Fixed 2026-09-25, and verified against the logs that produced the false report

`summarize()` now seeks the **last timestamp reset** (t is monotonic within a session) and reads
only records after it, and prints an explicit failure when no `session` record follows:

    session: *** NO SESSION RECORD -- this station did not complete
             (terminated, crashed or timed out). Its result is UNKNOWN, not a success. ***

Re-running it over the very logs that reported session D as a 3072 B success:

| | before the fix | after the fix |
|---|---|---|
| initiator | 16 turnarounds, 10/16 over slot | **6 turnarounds, 0/6 over slot**, median 0.315 s |
| initiator session | — | `delivered=0B keydowns=7 rung_changes=0 peer_snr=None` |
| responder | `delivered=3072B done=True ... peer_snr=27.5` | **NO SESSION RECORD — result UNKNOWN** |

A 3072-byte success becomes a zero-byte failure with an explicit unknown.

**A second contamination the fix exposes:** the initiator's turnaround figures were cross-session
too. Its real numbers for that run are 6 turnarounds at a 0.315 s median, **0/6 over slot** —
under budget, because with no peer replies there was nothing to decode. The 0.577 s median and
10/16 overrun reported at the time were a mix of session C and D records.

The turnaround statistics for sessions A, B and C are unaffected: those stations all completed and
wrote their own session records. Only session D's figures were contaminated, and they should not
be quoted.
