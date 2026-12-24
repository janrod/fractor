# Below-band hold instruments — the fade-duration sweep, a vanished peer, and two diagnoses (2026-09-26)

Evidence class: **`sim`** throughout (protosim, measured FER surfaces, `ccir_moderate`). Operating
point for every number: S2 on at the gated N=3 / extra=4, 3000 B of prose (946 wire bytes),
`max_burst` 8, seeds 0–15, fade from +6 dB@4k starting at 10 s over a 2 s ramp. Arms are the
monkeypatches of `scripts/run_short_control_protosim.py`, unchanged: **A** shipped, **B** full-frame
control capped at rung 19, **C** short control everywhere, **D1** short control in band plus the
existing deep robust control below, **D2** short control in band plus B below.

This is instrument work for `prd_short_payload_frame.md` step 3 (b). **Nothing here changes shipped
behaviour and nothing here proposes a design.** The two diagnoses used oracle-gated or one-line
monkeypatches as counterfactuals. They show mechanisms and are not candidate fixes.

## What was built

- `arq/protosim.py`: `fade_duration_scenarios()` (the −18 dB arm held 300 / 600 / 1200 s; horizon
  at duration + 1800 s, so the 600 s member is the standing `fade+6-to--18@10s` bar its name),
  `peer_vanishes_scenarios()` (`vanish@10s`: +6 dB then −40 dB in both directions from 10 s, never
  back; `fade+6-to--13@10s-vanish@300s`: the −13 dB fade, then gone at 300 s), and
  `fade_lift_s()`, so "during the fade" is read off the scenario rather than a 612 s constant. Both
  families are selectable by name and kept out of the default matrix.
- `scripts/run_below_band_hold_instruments.py`: runs the arms on those scenarios over at most four
  worker processes, BLAS pinned. It reports completion during and after the fade, keyed airtime
  summed from the timeline, key-downs, each station's `session-done` time, `gave_up`, invariants,
  and the time from the lift to the first byte delivered after it (F-b4).
- Tests: `arq/tests/test_protosim.py` pins both families' shapes numerically (knots, mid-ramp
  values, lift times, the 600 s member equal to the standing arm, FER > 1 − 1e-15 on every session
  rung at −40 dB). It also pins that a vanished peer ends a shipped session with no invariant
  broken. `scripts/tests/test_below_band_hold_instruments.py` pins the draw-for-draw reproduction
  and the summary arithmetic.

## Reproduction gate

`--scenario fade+6-to--18@10s --arms A,B,C,D1,D2 --seeds 16` reproduces step 2's table exactly:
A 0/16, B 14/16, C 0/16, D1 0/16, D2 14/16 with `liveness@2`. Key-downs and airtime match
`run_short_control_protosim.py` run on the same tree to the printed digit (A 52.0 / 317 s,
B 68.3 / 1268, C 52.0 / 389, D1 74.5 / 2344, D2 60.6 / 936).

## Results (`sim`, 16 seeds per cell)

"during" and "after" are relative to the scenario's lift; a vanish scenario has no lift. End times
are medians over seeds that recorded a `session-done`; "–" means none did.

| scenario | arm | complete | during | after | keyed air s (mean) | key-downs (mean) | lift→first delivery s, median (n) | initiator end s | responder end s | gave_up | invariant failures |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `fade+6-to--18@10s-for300s` | A | 16/16 | 0 | 16 | 374 | 46.1 | 57 (16) | 414 | 473 | 0 | none |
| `fade+6-to--18@10s-for300s` | B | 16/16 | 0 | 16 | 633 | 36.2 | 72 (16) | 681 | 699 | 0 | none |
| `fade+6-to--18@10s-for300s` | C | 16/16 | 0 | 16 | 533 | 48.5 | 49 (16) | 582 | 691 | 0 | none |
| `fade+6-to--18@10s-for300s` | D1 | 9/16 | 0 | 9 | 1149 | 61.1 | 42 (16) | 495 | 609 | 0 | none |
| `fade+6-to--18@10s-for300s` | D2 | 11/16 | 0 | 11 | 1072 | 79.9 | 122 (16) | 777 | 886 | 0 | none |
| `fade+6-to--18@10s-for600s` | A | 0/16 | 0 | 0 | 317 | 52.0 | – (0) | 364 | 1010 | 16 | none |
| `fade+6-to--18@10s-for600s` | B | 14/16 | 0 | 14 | 1268 | 68.3 | 160 (16) | 1157 | 1284 | 0 | none |
| `fade+6-to--18@10s-for600s` | C | 0/16 | 0 | 0 | 389 | 52.0 | – (0) | 437 | 1083 | 16 | none |
| `fade+6-to--18@10s-for600s` | D1 | 0/16 | 0 | 0 | 2344 | 74.5 | 72 (16) | – | – | 0 | none |
| `fade+6-to--18@10s-for600s` | D2 | 14/16 | 0 | 14 | 936 | 60.6 | 87 (14) | 1110 | 1220 | 2 | liveness@2 |
| `fade+6-to--18@10s-for1200s` | A | 0/16 | 0 | 0 | 317 | 52.0 | – (0) | 364 | 1010 | 16 | none |
| `fade+6-to--18@10s-for1200s` | B | 0/16 | 0 | 0 | 955 | 51.2 | – (0) | 1053 | 1699 | 16 | liveness@2 |
| `fade+6-to--18@10s-for1200s` | C | 0/16 | 0 | 0 | 389 | 52.0 | – (0) | 437 | 1083 | 16 | none |
| `fade+6-to--18@10s-for1200s` | D1 | 0/16 | 0 | 0 | 2939 | 87.5 | 30 (16) | – | – | 0 | none |
| `fade+6-to--18@10s-for1200s` | D2 | 0/16 | 0 | 0 | 822 | 51.2 | – (0) | 909 | 1555 | 16 | liveness@2 |
| `vanish@10s` | A | 0/16 | – | – | 317 | 52.0 | – | 364 | 1010 | 16 | none |
| `vanish@10s` | B | 0/16 | – | – | 992 | 52.0 | – | 1054 | 1701 | 16 | none |
| `vanish@10s` | C | 0/16 | – | – | 389 | 52.0 | – | 437 | 1083 | 16 | none |
| `vanish@10s` | D1 | 0/16 | – | – | 939 | 52.0 | – | 993 | 1640 | 16 | none |
| `vanish@10s` | D2 | 0/16 | – | – | 858 | 52.0 | – | 910 | 1556 | 16 | none |
| `fade+6-to--13@10s-vanish@300s` | A | 0/16 | – | – | 315 | 45.7 | – | 717 | 326 | 16 | none |
| `fade+6-to--13@10s-vanish@300s` | B | 0/16 | – | – | 898 | 47.9 | – | 1056 | 1697 | 16 | liveness@2, @4 |
| `fade+6-to--13@10s-vanish@300s` | C | 10/16 | – | – | 328 | 33.5 | – | 358 | 758 | 12 | liveness@0, @9, @11, @13 |
| `fade+6-to--13@10s-vanish@300s` | D1 | 10/16 | – | – | 485 | 33.6 | – | 436 | 881 | 10 | liveness@0, @9, @11, @13 |
| `fade+6-to--13@10s-vanish@300s` | D2 | 10/16 | – | – | 453 | 33.2 | – | 375 | 956 | 12 | liveness@0, @9, @11, @13 |

On the last scenario the 10/16 completions all land during the −13 dB fade, before the peer
vanishes at 300 s. The later give-ups are the DISCONNECT exchange failing into a peer that is gone.

What the sweep says, on these seeds:

- **No arm completes a 1200 s fade at −18 dB.** B, the step-2 "survivor", goes 14/16 → **0/16**:
  its initiator gives up at a median 1053 s, 159 s before the 1212 s lift. B's 600 s result is the
  fit F-b1 warns about. Its budget happens to outlast a 602 s fade and not a 1202 s one.
- **On a 300 s fade shipped is the best arm**: 16/16 at 374 s of air and 57 s from lift to first
  delivery. D1 and D2 *lose* completions there (9/16, 11/16) at about 3× the airtime. Diagnosis
  (i) below explains those losses.
- **Every arm ends when the peer vanishes**, and every initiator gives up. Initiator end: A 364 s,
  C 437, D2 910, D1 993, B 1054. The responder ends a median 646 s (A, C, D2, D1, B) after its
  initiator. The −13-then-vanish arm shows two sessions on B and twelve across C/D1/D2 where the
  responder runs past the 900 s liveness window. Diagnosis (ii) shows these are one mechanism, and
  the same one as D2's `liveness@2`.
- F-b4's reference, B's lift→first delivery, is **72 s at 300 s and 160 s at 600 s**, and is
  undefined at 1200 s because B never recovers.

## Diagnosis (i) — D1's post-lift "stall" is the S2 peer mirror latching both ends on rung 18

The expectation was written before the instrumentation (candidates H-i1 mirror latch, H-i2
block-family boundary / `_ack_synced`, H-i3 report pricing), each with the observation that would
falsify it.

**Observed, per key-down after the lift** (D1, `fade+6-to--18@10s`, seed 0, logged inside
`transmit_rung`). On both ends `fade_fallback_rung == 18`, with the station's own silence walk
`_fade_rung_at(3) == None` and `_consecutive_silent == 0`. The 18 comes entirely from
`_peer_fade_mirror()`, which returns the rung of the peer's last decoded frame. Each end keys
rung 18 because the other's last frame was rung 18. This is a symmetric latch: a decode cannot
release it, because every decode re-reads the other end's rung 18.

- H-i3 is falsified. `_rung_for(_peer_snr)`, the un-faded choice, reads rung 20 or 21 by 718 s
  (report −2.5…+0.5 dB). The pricing wants shallower; the mirror overrides it.
- H-i2 is falsified as the proximate cause. `tx_k == session k == 96` throughout, with no pending
  re-cut. `_ack_synced` alternates normally with each DATA/KEEPALIVE turn.
- It is **not a stall**. Progress advances 1 wire byte per ~93 s round trip (a 45.8 s rung-18 DATA
  frame, then a 45.8 s KEEPALIVE). A k=96 v4 frame has room for 8 payload bits after its header
  and CRC. 66 bytes remain, so completion would take ~6100 s, past the 2400 s horizon. Liveness
  stays clean because it is progressing.

**Counterfactual** (diagnostic only). `_peer_fade_mirror` returns `None` once the scenario's lift
has passed and the station's own silence run is 0. This is oracle-gated on the lift time, so it
is not a design:

| scenario | arm | shipped mirror: complete / lift→complete median / air | mirror released after lift |
|---|---|---|---|
| −18, 300 s | D1 | 9/16 / 43 s / 1149 s | **16/16** / 97 s / 419 s |
| −18, 600 s | D1 | 0/16 / – / 2344 s | **16/16** / 232 s / 854 s |
| −18, 1200 s | D1 | 0/16 / – / 2939 s | **16/16** / 241 s / 1457 s |
| −18, 300 s | D2 | 11/16 / 451 s / 1072 s | **16/16** / 97 s / 395 s |
| −18, 600 s | B | 14/16 / 360 s / 1268 s | 15/16 / 217 s / 848 s |
| −18, 300 s | B | 16/16 / 75 s / 633 s | 16/16 / 53 s / 344 s |

With the mirror released, the stations climb back to rungs 7/8 after the lift, which they never
do otherwise. **B has the same latch, on rung 19**: after the lift both of B's ends read
`mirror == 19` and finish the transfer there, at +6 dB. Rung 19 is k=972, so the 66 B remainder
fits in one frame. The C1 row's block-family reading is right about *why the latch is fatal on
rung 18 and cheap on rung 19*, but the mechanism holding the rung is the mirror, not `_ack_synced`.
The 1200 s D1 row matters too: with the latch removed, D1 completes all three durations, because
it never gave up in the first place (next section).

## Diagnosis (ii) — D2's `liveness@2` is a lone responder whose listen ceiling is 8 × rung 18

The hypothesis was written after one exploratory trace and before three tests, T1–T3.

**Mechanism.** Seed 2's initiator gives up at 609.4 s, 3 s before the 612 s lift. Its windows had
shrunk to ~41 s on rung-16 full-frame KEEPALIVEs. The responder then keys one KEEPALIVE per
~650 s, at 816, 1476 and 2136 s, and is still in session at the horizon. Its listen ceiling is
643.881 s. That is 1.75 (the responder's asymmetry) × (**8** × 45.804 s + 0.5 s turnaround +
1.0 s guard). `_peer_burst_frames` is 8, carried over from the initiator's last announced
coherent DATA burst. S2's `fade_fallback_airtime_s` then widens the per-frame price to rung 18's
worst frame. Every robust rung carries `max_burst_frames = 1`, so this ceiling waits for an
8-frame rung-18 burst that cannot be keyed. A late decode at 563.8 s had also left the
responder's window budget nearly full.

- **T1, arithmetic**: 1.75 × (8 × 45.804 + 0.5 + 1.0) = 643.881 s, equal to the ceiling to the ms.
- **T2, is it a deadlock?** No. With the horizon at 40 000 s the responder gives up at **4115.8 s**,
  3506 s after its peer, and every invariant passes. The give-up budget counts windows and each
  window is 644 s.
- **T3, counterfactual.** `peer_frames` is capped at 1 in `_listen_for` while a fallback airtime
  is set. **All 17 liveness failures in the tables clear**: D2@2 on −18/600 and −18/1200, B@2 on
  −18/1200, B@2 and B@4 on −13-vanish, and C/D1/D2 @0/9/11/13 on −13-vanish. Completion is
  unchanged in every case. Even so, the responder still ends 15–24 min after its initiator
  (for example 1868 s against 609 s). With 83 s windows the budget is still (7 + 4 per
  fallback-rung change) windows. So the responder outliving its peer by ~11 min is structural in
  every arm today; A's responder in `vanish@10s` ends 646 s after its initiator.

This is the same 644 s that step 3 found as "the responder sitting out a 644 s listen ceiling".
Its origin is the 8-frame count from a coherent burst priced at a single-frame robust rung.

## What this contradicts in the step-3 write-up

1. *"B and D1 survive only because each of their windows lasts 25–46 s."* That is incomplete, and
   wrong for D1. Neither B nor D1 comes near the 7-window budget in the 600 s fade: `max retries in
   session` is 2–6 on seeds 0/1/5, against 7 in `vanish@10s`. There are two reasons. S2's
   `fade_fallback_extra_windows = 4` credits 4 windows each time the fallback rung changes during
   the six-rung walk, so the working budget is 7 + 4 × changes. And at −18 dB **rungs 17/18 are
   heard**: D1 logs 14–15 in-fade progress events on seeds 0/1/5 of the 1200 s fade, 1 byte each, and
   every one resets `retries`. So D1 would never give up while rung 18 carries the channel. B's
   budget is spent at a median 1054 s once nothing is heard, which is why B completes a 602 s fade
   and not a 1202 s one.
2. *"Below the band, nothing is heard."* That is true for rung 19 and the coherent family, and
   false for rungs 17 and 18 at −18 dB (rung 18's floor is −20.0). The real problem there is
   that a k=96 frame delivers one wire byte.
3. *"D1 stalls after the lift … consistent with the C1 row's block-family finding."* It is a crawl
   of 1 B per ~93 s, held by the S2 peer mirror on both ends. It is not held by a re-cut waiting
   on `_ack_synced`: no re-cut is pending. The step-3 (b) plan says control "stays in the k=972
   family … which avoids D1's post-lift stall". On these measurements that avoids the *cost* of the
   latch, not the latch. B latches on rung 19 and finishes a +6 dB channel at 57 bps. A larger
   remaining payload would pay that the whole way.
4. *F-b1's bar "at least as often as B"* is vacuous at 1200 s, where B is 0/16. It is demanding at
   300 s, where shipped beats every other arm on completion and airtime. A hold that loses the
   short fade is a regression against A, not only against B.
5. *F-b2's "T_hold plus one window"* has to name **whose** window. The responder's window is
   644 s today on any session that ran a coherent burst before the fade, and in every measured arm
   the responder outlives the initiator by ≥ 646 s.

## Reproduce

    python scripts/run_below_band_hold_instruments.py --scenario fade+6-to--18@10s --arms A,B,C,D1,D2
    python scripts/run_below_band_hold_instruments.py --family sweep --family vanish --arms A,B,C,D1,D2 --out r.json

The per-seed traces and counterfactuals were scratch scripts. They used `why18b.py`'s approach,
logging `AdaptiveLink.transmit_rung`'s inputs and `TurnSession.advance`'s retry count against the
sim clock. Their patches are described above in enough detail to rebuild.
