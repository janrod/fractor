# T3's daemon half: one `--serve` responder answering 300 initiators (2026-12-13/14 night)

Dated record; not edited after the fact (addenda stamped). BACKLOG T3. Run unattended under the owner's overnight
mandate. Evidence class `stack-sim`: the station's own process as a `--serve` responder on the stack-sim medium at
+18.75 dB@4k, 1000 B payloads, a fresh initiator each session (`scripts/stacksim/serve_run.py`), on the Mac mini (Apple
M2 Pro, 32 GB), BLAS pinned. A sampler read the responder's macOS `footprint` and `lsof` count every 60 s. No radio.

## Soak 1: `main` `a1073da9`, before the decoder memory fix

Registered 2026-12-13 22:04 JST before the run, its reading rule stamped 22:33 at session 40 before any end data
(the footprint swung 3.2–4.6 GB sample to sample, so growth is read on the median and the minimum of the samples in
sessions 20–50 against the last 30 sessions). Ran 22:05 to 01:36.

| bar (as registered) | reading | verdict |
|---|---|---|
| every session bit-exact, the responder never exits early | 300 of 300 bit-exact; never exited | holds |
| every PTT release `confirmed` | 301 of 301 | holds |
| footprint grows < 10% (median and minimum) | median 3331 → 7416 MB (+123%), minimum 3025 → 5748 MB (+90%); max 8633 MB | **fires** |
| open fds grow ≤ 5 | 141 → 141 | holds |
| boundary turnaround, last tenth within 10% (or 0.2 s) of the first tenth after session 20 | 0.644 → 0.642 s | holds |
| reported: per-session wall time | median 41.65 s (first 30) → 41.9 s (last 30), max 48.0 | — |
| reported: rigctld starts | 1 | — |
| reported: medium late blocks | 14 | — |

The memory bar fires on the old form: the footprint did not plateau at the 3–5 GB the
[memory record](responder_memory_2026-12-13.md) saw early on; it grew to 5.7–8.6 GB by session 300. That record found
every decoder keeping its code's dense H (8.3 MB, about 25 decoders a session) and a finished session's links waiting
in reference cycles for the cyclic collector, and the fix (`d4c2f6d3`) was merged during this run. What this run does
not separate is whether the old form's growth was those decoders never being collected, or freed memory the macOS
allocator kept (the `footprint` counts dirty pages a process holds, freed or not). Soak 2, on the fix, is the test:
if the growth was the decoders' bytes, it must go with them.

Everything else held over 300 sessions and 3.5 hours: no session failed, no fd or rigctld leaked, and the turnaround
back to listening did not drift.

## Soak 2: `main` after the fix

Registered 2026-12-14 00:18 JST before the run (`RULE.txt` beside the data): 240 sessions, the same bars and reading
rule, and one more, the fix holds on this machine: the footprint median over sessions 20–50 under 1.5 GB. Its first
start (01:39) is void, a harness fault: the chain that was to check out `main` after soak 1 fetched over ssh, which
has no keychain for the HTTPS remote, so it stayed on `a1073da9`, and it ran without Homebrew on its `PATH`, so every
session failed to start `rigctld` (kept in `run_void1/`). Restarted 01:41 on `90b633d5` (pushed to the mini from the
laptop), stamped in `RULE.txt` before any valid data. Result: an addendum below.

Data: `~/fractor-bench-data/2026-12-13_dsoak/` and `2026-12-14_dsoak/` on the mini (`RULE.txt`, `sample.log`,
`run/summary.json`, `mem_read.py`, the reader that applies the rule).

**Addendum 2026-12-14 03:11 JST.** Soak 2 ran to session 80 and was stopped there (02:38) to soak a fix it
had pointed at: on `main` with the decoder fix the footprint is a sawtooth, climbing ~15 MB a session to 1.32 GB and
falling to 0.64 GB when CPython's count-scheduled full collection runs, because each finished session's link stack is
cyclic. Read by its rule at the stop: 80 of 80 bit-exact, fds 141 throughout, sessions 20–50 footprint median 1162 MB
against the last 30's 915 MB (−21%), so the growth bar and the "under 1.5 GB" bar hold; its PTT and turnaround bars need
`serve_run`'s summary, which the interrupted run did not write. The cycles, the fix (a full collection between
sessions) and a second defect found on the way (the station's `rigctld` listening on every interface) are BACKLOG 2ai
([record](session_gc_rigctld_loopback_2026-12-14.md)), merged as `797fea29`. Soak 3, 150 sessions on the fix
(`c6114462`, registered in `2026-12-14_dsoak3/RULE.txt` before its start at 02:38), and the in-process soak on
`3f5589a5` (the bench-b, `run_soak` now reading memory after a collection; the 2026-12-13 run on `a1073da9`
failed its memory bar, 1029 → 5626 MB) are running; their results follow.

**Addendum 2026-12-14 04:34 JST: soak 3 and the in-process soak, both on 2ai's fix.** Soak 3 (the mini, `c6114462`, 150 sessions,
02:38–04:24, read by its registered rule): 150 of 150 bit-exact, the responder never exited, 151 of 151 PTT releases
`confirmed`; footprint median 671 MB over sessions 20–50 against 659 MB over the last 30 (−1.8%; minimum 617 → 423,
−31%), so the growth bar holds, and the fix bar (sessions 20–50 under 1.0 GB) holds at 671 MB; fds 141 throughout;
the boundary turnaround 0.632 s (first tenth after session 20) against 0.609 s (last tenth); wall time a median 41.7 s
a session at both ends, max 47.7; one `rigctld` start; the collection between sessions a median 32 ms (max 52 ms),
324 objects. The in-process soak (the bench-b, `3f5589a5`, `run_soak --hours 1.4`, its own rule): 1340 sessions,
0 failed, live memory 918.5 → 821.0 MB (session 20) → 714.7 MB (−12.9%), fds 5 throughout, gc objects 71594 → 71580,
median CPU flat at both SNRs (+0.1%): passes. So T3's software half holds on `main` from `797fea29`; the rig half
(PTT, USB and CAT over a day on a real rig) stays a bench item.
