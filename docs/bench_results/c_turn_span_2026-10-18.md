# C-turn, the span check: bench, price and protosim on one quantity (2026-10-18)

Dated record; not edited after the fact. Evidence classes as marked. It answers the caveat in
[`c_turn_bench_2026-10-17.md`](c_turn_bench_2026-10-17.md): before C-price acts, confirm that
protosim's "2.1–3.4 s per direction change" counts the same span as the bench figure.

**The quantity.** Dead air per direction change: one station's burst end to the other station's next
burst start. It is exactly the term the selector prices as `turnaround_s` (0.5 s); the price's turn is
burst + turnaround + ACK airtime + turnaround (`arq/airtime.py` `cycle_s`, `keydown_cycle_s`), so the
reply's own airtime is charged separately.

| source | how measured | n | median | p90 / range |
|---|---|---|---|---|
| bench, runs 4–6 (`RF-bench`) | station logs: consecutive `tx` of one station, minus both stations' keyed time, ÷ 2 | 32 | **0.39 / 0.43 / 0.51 s** (runs 4 / 5 / 6) | 0.27–0.53, one 1.32 at run 6's close |
| bench, the replier's own span | `reply_latency_s` (peer burst end → own PTT confirmed) | 65 | 0.54 s | p90 0.76 |
| the selector's price | `turnaround_s` | — | **0.50 s** | — |
| protosim (`sim`) | the `WallClockSim` timeline: a `tx` `t_end` to the other station's next `tx` | 286 | **0.64 s** | p90 0.85–1.13 (static +3 / +6 dB, 6 / 20 kB, 8 seeds each, all delivered) |

Protosim's parts on one turn (`+6 dB`, 6 kB, seed 1): key-down tail 0.15 s, burst-end detection
0.20 s, decode 0.14–0.35 s, key-up 0.15 s. The bench's: release 0.06–0.14 s, burst end to resolve
0.10–0.18 s, decode 0.05–0.29 s, PTT on 0.003–0.065 s plus about 0.2 s of audio start.

**What the 2.1–3.4 s was.** It matches the airtime of the one-frame reply on the two control rungs
(rung 8 2.0 s, rung 25 3.4 s), not the dead air. The 2026-10-12 "under-priced turn" counted the
acknowledgement's key-down inside the gap, which the price already charges.

**Reading.** On the same span the price (0.50 s) sits within the bench's range and closest to it;
protosim (0.64 s) is about 1.5× the bench, mildly pessimistic. **C-price: the price's turnaround term
needs no correction.** The 2026-10-12 low-FER over-statement that motivated C-turn
([`turn_price_validation_2026-10-12.md`](turn_price_validation_2026-10-12.md)) is therefore not the turn's
fixed cost, and its cause is still open. Protosim's turn constants can be trimmed toward the bench as
an instrument correction; that moves every protosim verdict a little and is a separate step.

Instrument: the protosim leg is `scratchpad/proto_gap.py` (session scratchpad), which hooks
`WallClockSim.__init__` to read the timeline. A first version priced airtime from the `RungLink`
burst model, which is shorter than protosim's own `airtime_s`, and read 1.05 s; that number is wrong
and was replaced by the timeline read above.
