# Night bench: first calls, today's merges on air, DS4 (2026-12-05 night, `RF-bench`)

**Owner, 2026-12-05 ~22:00:** "putting up bench, it's ready. You have 7 hours, fully autonomous ride"; "Switch off radios
after bench done". **Driver and data:** `~/fractor-bench-data/2026-12-05_night` (`k.zsh`, its header the registration,
written 22:03 before any key-down; `fc.py` the first-call scorer; `ds3ppp.py`). Tree on both stations `c554a33e`
(`main`: option A 2aa, the reworked 2ab, 2z, 2m, 4m, 4c), 0 dirty. 28.580 MHz into dummy loads, the stations reached
through the Tailscale jump host; the FTX-1F on external power (12.1 V throughout).

## Block F: the strong first calls, and today's merges on air

The s385/s390 question: two IC-initiated first CONNECTs at the strong level went unanswered on 2026-12-04/05, neither
window dumped. setS10 levels, tone check 22:05 (IC->FTX +19.8, FTX->IC +21.0 dB@4k), 3072 B, cap 600 s, every window
dumped, a fresh responder each session.

| sessions | init | first call answered | delivered | retransmits | data rungs | longest overlap |
|---|---|---|---|---|---|---|
| s400-s405 | IC | 6 of 6 | 6 of 6 bit-exact, 73-82 s | 0 | 3, 10, 12 | 0.02 s |
| s406-s407 | FTX | 2 of 2 | 2 of 2 bit-exact | 0 | 12 | 0.00 s |

- **F1 is not met** (2 or more of 6 IC first calls unanswered would have reproduced it): s385's and s390's misses do not
  recur on `main` at the strong level. Both of those sessions ran with the owner's coreaudiod restart loop armed, s390
  on the first dead-content fix; their cause stays unknown, now without a reproduction.
- **F2 holds**: every session bit-exact within 600 s; H, X2 and B3 hold, 0 capture xruns, 0 tracebacks, PTT 0 after
  each.
- One idle window (s400) spent its first two crawl decodes on a detection inside the initiator's drive-calibration
  ramp (window time 45.9 s; the ramp ends at 50.0 s), then heard the real CONNECT (keyed at 51.3 s) 0.6 s after it ended:
  harmless.

## Block D: DS4, option A on air at depth

setE (IC 0.004 / FTX 0.05, ATT 20 / 12) read IC->FTX -8.9, FTX->IC -14.8 dB@4k at 22:59; the FTX-1F at its 0.05 floor
and the IC-7300's ATT at its maximum, so the -17 to -19 aim was out of reach (logged in `k.zsh` before any D key-down).
3072 B, cap 1800 s, every window dumped. Rigs powered off at 23:53 (PTT 0 on both), the owner's instruction.

| session | init | FTX->IC / IC->FTX median (dB@4k) | result | key-downs | retx | data rungs | answers (code / frame), heard |
|---|---|---|---|---|---|---|---|
| s410 | IC | -14.9 (to -16.7) / -9.3 | bit-exact | 4 | 0 | 7 | 0 / 5, 5 heard |
| s411 | FTX | -14.8 (to -16.3) / -9.8 | bit-exact, 426 s | 8 | 0 | 14 | 3 / 6, 9 heard |
| s412 | IC | -14.6 (to -19.0) / -9.8 | bit-exact | 4 | 0 | 7 | 0 / 5, 5 heard |
| s413 | FTX | -15.8 (to -16.6) / -10.1 | bit-exact | 8 | 0 | 14 | 3 / 6, 9 heard |

- **DS4 holds** (`ds4.py`, written 23:01 before any D session ended): 28 answers, none unheard where the keyer's robust
  frames were heard in an adjacent window. Under option A the FTX-1F's answers on its deep route (rung 5, -14 to -19
  dB@4k at the IC-7300) went out as frames and were all heard; the IC-7300's answers on its rung-7 route keyed the
  24576-chip code (6 of 6 heard) or a rung-7 frame.
- DS3''' (7.6 dB) on the same sessions: 4 counted, 4 heard, interval [4, 4], holds.
- 0 capture or output xruns, 0 false detected-ACK drops, 0 tracebacks, no key-down overlap; X2 and B3 hold.
