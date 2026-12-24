# A long fade stays on the rung it can least afford (2026-11-12)

Dated record; not edited after the fact. Owner 2026-11-12: "measure this first", then "proceed with step 2
then 1". Written as a proposal with its falsifier before the arms ran; the falsifier fired on every arm (below), so
nothing went to the gate. Protosim, `sim`.

## Research: what holds the session on rung 7

The −13 dB fade guard (`test_at_minus_13_short_control_delivers_during_the_fade_without_crossing`, strict xfail since
the v8 flip, [record](v8_flip_2026-11-11.md)) asks that each of 8 seeds move 100 B while
`fade+6-to--13@10s` is down. At −13 dB on `moderate`, rung 7 loses 69% of its frames; rungs 14, 5 and 6 lose 1% or
less (protosim's FER model). Traced at every DATA key-down, 8 seeds, on v7 (`174dbbc`) and v8 (`523fe58`):

1. **The S2 mirror keys every rung-7 data burst; the silence walk keys none.** The responder's lean control rides
   rung 7 (gate 13's cap), the initiator's `_peer_fade_mirror` reads that as the peer's descent, and
   `fade_fallback_rung` overrides `tx_rung`. In half of those key-downs (v8 72 of 146, v7 118 of 216) the selector,
   on a fresh report, already commanded a deeper rung (5, once 14). The mirror held the sender shallower than the
   receiver asked, which Mercury's element 2 forbids: a fallback only goes down.
2. **The report is 2–7 dB pessimistic, and the silence term is why.** The responder's in-fade reports split into its
   measurement, −12.1 to −14.2 dB (protosim's estimator is truth + N(0, 1 dB)), the FER-driven OLLA, −0.5 to −1.5 dB,
   and the silence term, −1.5 to −7 dB. The term builds while the link dies on rungs 13 and 8, and `note_decode`
   keeps it on a decode at a slower rung (the G4 flap guard). On every seed the measurement alone maps to rung 14;
   the report maps to rung 5, the 96-bit family, so the burst in flight must be re-cut.
3. **The guard passed on v7 by luck.** v7 keyed about 18 one-frame turns 31 s apart; v8 keys about 10 of 1–3 frames
   31–108 s apart. At a 31% hit rate v7 always landed a block (108–432 B); v8 lands none on 2 seeds. Rung 14 at
   28 bps would carry about 2 kB in the 580 s window.

The incumbents: Mercury books a silent slot as an ordinary failure in its one outer loop, so the next decode corrects
it like any other outcome ([prior art](../reference/prior_art_arq.md), "The fade cliff"); PACTOR and VARA let the receiver
command the speed (CS4/CS5, ACK2/ACK3). None keeps a separate silence correction that outlives a decode.

## Solution

- **C1, downgrade only.** `tx_rung` keys the deeper (by floor) of the fade fallback and the selector's command.
  The mirror still pulls a sender down; it never holds one above the rung a fresh report commands. Baseline:
  Mercury element 2. A one-line change; no wire change.
- **C2, the silence term ends at a decode that carries a measurement.** `note_decode` clears the silence term on
  every own-session decode with a fresh SNR, whatever its rung, so the report is the measurement plus the FER-driven
  OLLA. Baseline: Mercury's single loop (silence is evidence until a decode measures the path). Cost: G4's flap guard
  goes; the FER-driven OLLA still carries the dead rung's loss record.

Measured first as a what-if: C1 alone moves more data in the fade on 6 of 8 seeds (1301 → 1995 B in all) but one
seed moves 30 B and the median delivery is 787 s against 728 s (1.08×). That fails, so C1 is not proposed alone.

## Falsifier, written before the arms run

Arms: shipped (`523fe58`), C2, C1 + C2. Protosim, `--ack-model detected`, 16 seeds (seed0 1): the 15 cells of
`recovery_order_2026-11-11/main_probes`. An arm fails if:

- any cell delivers on fewer seeds than shipped, or violates an invariant;
- any cell's median delivery time exceeds 1.03× shipped;
- on `fade+6-to--13@10s`, seeds 0–7 under the guard's own measurement: any seed moves under 1000 B between 30 s and
  610 s (half rung 14's rate over the window, the requirement restated);
- the blast radius fails, G4's flap tests among it (`select_tests.py --worktree --run`).

A pass goes to the owner for the gate; nothing merges before it. A fail is recorded here and the guard stays a
strict xfail.

## Result: the falsifier fires on every arm; nothing goes to the gate

Shipped reproduces `dc1ce08`'s `main_probes` on all 15 cells, seed for seed (the arms are what-if patches on
`523fe58`, `results/fade_rung_lock_2026-11-12/`).

The guard clause, seeds 0–7, bytes moved between 30 s and 610 s of `fade+6-to--13@10s`:

| arm | bytes per seed | fails |
|---|---|---|
| shipped | 5, 216, 0, 108, 324, 216, 432, 0 | the bar (and the old 100 B guard) |
| C1 alone | 251, 158, 30, 128, 343, 246, 191, 648 | the bar; −13 dB median 787 s against 728 s (1.08×) |
| C2 | 5, 216, 0, 108, 5, 545, 432, 648 | the bar |
| C1 + C2 | 648, 545, 0, 437, 5, 545, 540, 648 | the bar; seed 2 raises (below) |

The cells (16 seeds, median delivery s):

| cell | shipped | C2 |
|---|---|---|
| fade +6 → −18, 600 s (and its `-for600s` twin) | 16/16, 917.5 | 16/16, 693.3 (0.756×) |
| fade +6 → −18, 300 s | 16/16, 415.8 | 16/16, 358.3 (0.862×) |
| fade +6 → −6 | 16/16, 681.2 | 16/16, 611.2 (0.897×) |
| fade +6 → −13 | 16/16, 734.9 | 16/16, 701.6 (0.955×) |
| **fade +6 → −18, 1200 s** | **3/16**, 1547.4 | **0/16** |
| the other nine (static, drift, h6, loss, vanish, fade to 0, static −2 / −15 robust) | | identical |

- **C2 fails one clause, on the 1200 s blackout.** Every C2 seed gives up at 989–991 s, as the 900 s hold runs out
  inside a blackout that outlasts it. On shipped 13 do the same and three survive past the lift (seeds 12, 15, 16).
  The blackout is longer than the hold by construction, so those three were never promised. Why C2 removes them is
  not traced. Everywhere else C2 is identical or faster, by up to 24% on the fades.
- **C1 + C2 raises** `a burst cut at k=96 reached rung 14 (k=972)` on seed 2, with the rule at `tx_rung` and again
  with it inside `fade_fallback_rung`. C1 consults the selector, and transmit moves its inputs after the refit has
  cut the burst. That is the hazard the `_peer_tx_rung` setter documents. With honest reports the selector
  straddles rung 14 (k = 972) and rung 5 (k = 96), so the two reads disagree. A real C1 would have to freeze the
  rung per key-down; as measured it is not safe.
- **The bar was set near the ceiling, a lesson for the next one.** Rung 14 carries one 972-bit block in about 35 s.
  Half-duplex turns with replies leave roughly half the window to data, so about 1 kB is the most any arm could move
  in 580 s, which is the bar itself. The best seeds reached 648 B. The verdict does not rest on it: every arm also
  fails another clause, or moves under 100 B on some seed.

Next, not built: trace why C2 loses the three blackout survivors. If that is fixable, C2 returns with a guard
restated against the half-duplex ceiling. C1 is dropped.
