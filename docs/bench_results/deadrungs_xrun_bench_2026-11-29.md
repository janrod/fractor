# Dead rungs (2s) and the xrun instrument (2t) flown on the bench (2026-11-29)

Owner 2026-11-29: merge dead rungs and fly them on the next bench (`DECISIONS.md`); read the xrun counts on the next
bench (BACKLOG 2t). `main` `be7bc562`, detached in `~/Dev/fractor-bench` on both stations and read back clean.
IC-7300 on the Mac mini, FTX-1F on the bench-b, both into dummy loads; the laptop orchestrated through the jump host.
Driver `~/fractor-bench-data/2026-11-29_bench/refly.zsh` (legs W2, XS2), the same rig settings as the morning's legs in
`connect_4b_short_2026-11-29.md`. Evidence class `RF-bench`.

## Registration (13:47, before either leg keyed)

| id | fires if |
|---|---|
| B1 | any session not bit-exact within its cap |
| B2 | either W2 session longer than 900 s (`main` before the fix: s333 1,095 s, s334 1,435 s) |
| B3 | any streaming rx record without `cap_xruns`, or any `turn_timing` record without `out_xruns` |
| H | any PTT read-back not 0 after a session, or a Traceback in any output |

W2: 28.580 MHz, weak path (the morning's `setW`), fresh named calls, s341 IC-7300 calls, s342 FTX-1F calls, 3072 B,
cap 1500 s, every window dumped. XS2: 50.535 MHz (owner's yes for the band), strong path, fresh named calls, s343/s345
FTX-1F calls, s344/s346 IC-7300 calls, 20000 B random, cap 900 s. One change at 16:15, before XS2 keyed: dump-all off
for XS2 (copying one weak session's dumps through the jump host took more than 15 min; the xrun counts are in the logs
and a failed window still dumps). Keyed two-way tone check before each band (6 m, 16:19: 26.1 dB and 31.1 dB, PASS).

## Sessions

Goodput is payload bits over the span from the initiator's first CONNECT to its session record (`cref_score.py`).

| session | band, caller | robust read at callee | rungs flown | span | goodput | retransmits | bit-exact |
|---|---|---|---|---|---|---|---|
| s341 | 10 m weak, IC-7300 | -10.4 dB | 7 throughout | 309 s | 79 bps | 0 | yes |
| s342 | 10 m weak, FTX-1F | -12.8 dB | 14 (six single-frame bursts), close on 5 | 414 s | 59 bps | 0 | yes |
| s343 | 6 m, FTX-1F | +16.6 dB | 12, then 11 | 154 s | 1042 bps | 8 | yes |
| s344 | 6 m, IC-7300 | +6.6 dB | 10 first, then 12 | 106 s | 1510 bps | 0 | yes |
| s345 | 6 m, FTX-1F | +18.0 dB | 12 | 106 s | 1513 bps | 0 | yes |
| s346 | 6 m, IC-7300 | +8.2 dB | 3 first, then 12 | 105 s | 1530 bps | 0 | yes |

Every first CONNECT was answered. Every initiator key-down got a reply. The IC-7300's low robust read at the FTX-1F
(+6.6, +8.2 dB against +16.6, +18.0 the other way) is the C-ref over-read side already known from the morning.

## Verdicts

| id | reading | verdict |
|---|---|---|
| B1 | 6 of 6 bit-exact within their caps | holds |
| B2 | s341 309 s, s342 414 s (the morning's same path on `main` before the fix: 1,095 s and 1,435 s, 13 and 9 retransmits) | holds |
| B3 | all 117 streaming rx records carry `cap_xruns`, every one 0; the FTX-1F's 47 key-downs carry `out_xruns` = 0; the IC-7300's 47 key-downs carry `out_xruns` = None | fires by its letter on the IC-7300's key-downs: its playback is not on the duplex stream, so no count exists (known before the run, not written into the bar) |
| H | PTT 0 after all 12 session ends; 0 Tracebacks | holds |

## What it says

The weak path that took 18-24 min for 3 kB in the morning took 5-7 min, at 0 retransmits, and s342 flew rung 14
cleanly at -12.8 dB where s334 lost frames on it. One pair is not a sweep: rung 14 held on this flight, so the ledger
had nothing to kill, and the speed-up cannot be credited to dead rungs from these two sessions alone (the path, not the
code, may have differed). It shows no regression on the weak path, and the strong path is unchanged at 1.5 kbps on
rung 12.

The xrun instrument works: no capture dropped a block on any of 117 windows, so no slip like s325's occurred, and
2t's question (which side) stays open until one recurs. The IC-7300's output side is not instrumented.
