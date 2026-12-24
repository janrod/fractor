# The deep end below rung 7: rung 14's losses and the rung 7/14 step (2026-11-29)

Status: approved 2026-11-29 (owner: D2, D3, D4 option (a), D5 with the host-mode variant; `DECISIONS.md`); D1 is a defect. Building. **D4 (b) GO 2026-12-02** (owner), slot arithmetic (form 3 below), R10b registered before any run. **Corrected 2026-11-29 19:20:** the host-mode premise below was wrong (see "Correction"); D5's host variant is moot.

Owner 2026-11-29: "go do design" for rung 14's 2-3 dB on-air gap and the rung 7/14 cliff. The research is
[`r14_onair_losses_2026-11-29.md`](../bench_results/r14_onair_losses_2026-11-29.md). Its two findings:

* **There is no waveform gap.** Rung 14 decoded at -14.1 and -13.9 dB@4k on the rigs. Each loss traced has a cause the
  simulators do not model: a capture sample slip mid-frame (3 whole frames), a rung disagreement after the sender's
  fade fallback (3 frames), and receive windows opening mid-frame on the deep path (about 4).
* **The 7/14 step is on par with the incumbents** (2x for 3.2 dB; PACTOR-4 SL1 to SL2 is 1.82x). What costs goodput is
  rung 14's turn: one 972-bit block a turn (0.74 of its raw rate on stack-sim against rung 7's 0.96). (A claim that a
  host gives rung 14 no block was wrong; see "Correction".)

## The items

| id | kind | proven baseline it copies | the improvement | cost |
|---|---|---|---|---|
| D1 | defect (2t) | the capture delivers every sample | find what dropped 1024-sample blocks on the morning's captures; the counters (`cap_xruns`) are in place and read 0 on all 117 afternoon windows | bench time until a slip recurs with a count |
| D2 | receiver | continuous symbol-timing tracking (ARDOP's per-symbol Goertzel/SDFT timing, `design.md` §3.4; every FSK modem's early-late gate) | a robust frame whose CRC fails is re-timed per segment (the instrument's per-4 s timing phase) and decoded again, CRC-gated like the DD retry, so a clean frame costs nothing | a second decode on failed robust frames (CPU on a Pi); none on the wire |
| D3 | receiver | the S2 fade fallback's receiving half (`AdaptiveLink.fade_listen_rungs`: listen on every robust rung) and 4k's "a window that heard nothing decodes its whole span" | arm the fallback listen on the first robust window that decodes nothing, instead of after `fade_fallback_after_silent_windows - 1` silent windows: the sender's walk starts from its own silence, which the receiver cannot see | up to six robust decodes on an empty window, one window earlier (CPU on a Pi); none on the wire |
| D4 | turn timing | ARDOP's IRS answers a frame it failed to decode at that frame's end (NAK timing equals ACK timing) | traced (s334, both stations' wall clocks): after a lost frame the responder replies at its window ceiling (89.4 s from its opening, 46.6 s after the sender's key-up), its 17.7 s rung-5 reply runs past the sender's 53.2 s reply window, the sender misses it and keys its next frame into it (both keyed for 10 s), and the responder's next window opens 10.5 s into that frame; four rounds of this on s334. Fix (a): a robust window whose preamble was located but whose frame failed replies at the located burst's end, as after a decode; (b) the sender's reply window widened to the responder's ceiling reply. Recommendation (a), the incumbent's | a timing change on every failed robust frame; none on the wire |
| D5 | ladder | the turn layer's slot-filling block (`turn_layer.SINGLE_BLOCK_K`, rung 4's 448-bit block, `prd_turn_layer_2026-11-09.md` §3.3) | rung 14 keys one block that fills the 60 s slot (k = 1458: 880 payload symbols, a 59.8 s key-down) in message mode, and the question of a host-mode deep rung is settled (below) | a wire change (rung 14's block size), golden vectors, the chain floors re-measured |

**Correction (2026-11-29 19:20).** The research claimed that behind a host the 45 s whole-turn cap
(`arq/turn_layer.HOST_TURN_CAP_S`) gives rungs 6 and 14 no block, so Pat's sessions fall from rung 7 to rung 4. The
deployable never applies that cap: every caller of `turn_layer.n_max` (`arq/link.py`, `arq/rate_control.py`) uses its
default `host=False`, and only `arq/tests/test_turn_layer.py` asks for `host=True`. Behind a host rung 14 keys its one
block a turn as in message mode, and the TNC's 15 s `BUFFER` refresh keeps Pat's 60 s timeouts satisfied through it.
D5's host-mode variant is therefore moot; the unwired host profile is a separate question (retire it or wire it), raised
with the owner. D5 is the 1458-bit block alone.

## D4 (b): the forms considered (2026-11-29 evening, for the owner)

Real-time stack-sim (the erased-frame cells) traced the residual: a responder that located nothing answers at its silent
ceiling, which is 1.75x its own base (`TurnSession._recovery_listen`, the role asymmetry), and lands within a preamble of
the caller's re-key; the two key into each other. Three forms:

1. **The caller mirrors the responder's ceiling.** Fragile: the responder's base depends on its private fallback state;
   armed, its window prices rung 6's 94.8 s deep CONNECT (`fade_fallback_airtime_s` takes `rung_worst_frame_airtime_s`,
   CONNECT geometries included), about 185 s, so a bound that covers it holds the caller for minutes.
2. **Rule R for an unheard burst** (lateness from the commanded burst's latest end). This is rule Y (a confirmed
   responder only answers), held off on 2026-10-25 when it starved deep fades (1 of 8 sessions moved data at -13 dB).
3. **Slot arithmetic** (recommended): in session on the robust path, a responder that heard nothing answers at a time
   both ends compute from shared facts, its window's opening plus the commanded rung's turn slot (`turn_layer.slot_s`)
   plus the turnaround and guard, and the caller's reply window runs to that instant plus the longest control reply the
   responder may key. The incumbents' fixed timing (an ISS acknowledgement timeout from the frame type alone); the turn
   layer's "time is designed" applied to the silent case.

Found on the way, a defect for either form: a responder whose fallback is armed prices its window on rung 6's deep
CONNECT geometry (94.8 s) in the data phase, where its peer's fallback keys DATA and lean control only.

## Falsifiers (written before any run; each fires as stated)

| id | for | measurement | fires if |
|---|---|---|---|
| R1 | D2 | replay of the morning's dumped windows (`sim` over `RF-bench` audio) | fewer than 2 of s334's 3 slipped whole frames (windows 3, 8, 14) decode |
| R2 | D2, D3 | every dumped window of today's bench (s321-s346), live outcome against the changed receiver | any frame decoded live is lost, or any decode differs in type |
| R3 | D2 | rung 7's and rung 14's chain floors (`passband-sim`, AWGN and `moderate`, 256 seeds a point) | either floor moves by more than 0.2 dB |
| R4 | D2, D3 | robust receive CPU per window over the phase C grid (`stack-sim`, lockstep) | the median over 1.10x of `main`'s, or any window over 1.5x |
| R5 | D3 | replay of s333's windows 6 and 7 | either rung-14 frame fails to decode |
| R6 | D3 | the protosim non-regression set (24 cells x 16 seeds) and phase C (33 pairs) against `main` | fewer sessions delivered on any cell, any cell under 0.97x, or phase C's geomean under 0.98 |
| R7 | D5 | the 1458-bit block's floor through the chain on the five channels (`passband-sim`, 256 seeds a point, the rung-4 step-0 method) | its floor more than 0.5 dB shallower than rung 14's on any channel |
| R9 | D4 | stack-sim with one rung-14 frame erased per session at -12.5 and -13 dB (4 seeds each), and phase C | any key-down overlap past 1 s, the frame after the erased one lost, or phase C's geomean under 0.98 |
| R10 | D4 (b) | real-time stack-sim (no lockstep), the initiator's 4th key-down erased from 12 s, -12.5 dB seeds 1-2 and -13 dB seed 1, the branch with (b) against the base on one machine; and phase C lockstep, 33 pairs | any key-down overlap past 1 s on the branch, any branch session undelivered where the base delivered, the branch's median goodput under the base's on those cells, or phase C's geomean under 0.98 |
| R10b | D4 (b) | R10 on s359's case (`RF-bench` 2026-12-01: the responder located nothing): the initiator's 4th key-down erased from 0 s (`--erase-after A:4:0`, its preamble unheard), -12.5 dB seeds 1-2 and -13 dB seed 1, real time, the branch against `main` `8145e56a` on one machine (the bench-b), two runs at a time; a cell reads (b) only if the base's responder resolved that window at its ceiling (else the cell is reported, not scored) | R10's bars: any key-down overlap past 1 s on the branch, any branch session undelivered where the base delivered, or the branch's median goodput under the base's on those cells |
| R8 | D5 | protosim static -12.5 to -15 dB in 0.5 dB steps, 16 seeds, against `main` | the median goodput under 1.08x on any level below -13 dB, or any level under 0.97x |

## What this forecloses, and what it does not

D2 and D3 change only what a receiver tries after a failure; nothing a station keys changes. D5 changes rung 14's
frame and needs the frame version's vectors re-cut. None of it closes the depth gap to PACTOR-4's SL1 (about 47 bps at
realistically -14 dB against rung 14's 28.3 raw): that is the ladder's efficiency at depth (BACKLOG N4), not this
item.
