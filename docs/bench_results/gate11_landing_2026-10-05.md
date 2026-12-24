# Gate 11 (opt3) landed, with the lead-list reorder

**Owner gate 11, taken 2026-09-28:** opt3 = timing from every known symbol (`pilotT`) plus
list-decoding over the channel-estimate leads (`fbAll`). It never landed then; it sat as a WIP commit.
**Landed 2026-10-05** with a structural change the owner chose the same day (the "reorder", probe 4).
Evidence classes: `passband-sim` and `real-HF` as marked.

## The defect found on landing, and what failed to fix it

Rebased onto today's `main`, the suite passed 4013 tests and one hung. A `par_bench` session that
takes 24 s ran for more than 35 minutes and never finished.

**The cause.** `fbAll` turns every failed decode into `1 + tap_lead_max` = 5 full turbo decodes. A
streaming receiver fails decodes by design: wrong-rung passes of its multi-rung plan, empty slots past
a burst, and long listen windows that decode nothing (86 slots in that session). The simulator charges
receive CPU as session time, so the session spiralled. The 09-28 measurement could not see this. Its
×1.00 median CPU was per *decoded* frame in the chain harness, which never decodes an empty slot.

Four fixes were measured and rejected before the one that landed:

* **An LLR-magnitude "frame present" gate: falsified.** On rungs 8/4/0, empty slots read a mean
  |channel LLR| up to 8.96 / 10.17 / **44.5**, against 2.34 / 2.92 / 6.69 for real frames the
  fallback rescues. `scripts/run_opt3_empty_slot_gate.py`.
* **A second sweep gated on CFAR ≥ 30 (the Chase-feed threshold): lost 284 rung-0 frames.** A real
  rung-0 frame at +14 dB@4k on `moderate` read 4.5, so the sweep never fired.
* **A sweep probing slot 0 only: lost 30 frames.** These were 4-frame bursts whose first slots faded
  while later slots needed an alternate lead.
* **A sweep that re-ran the shipped lead on every slot: doubled the work.** On 86-slot empty windows
  it repeated decodes that had already failed.

## What landed (`modem/otalink.py` `_LeadProof`, `arq/link.py` `receive`)

The station's multi-rung receiver (`AdaptiveLink`) decodes in this order:

1. **Every rung of its plan at the shipped lead first.**
2. **The alternate leads at once, on a proven rung.** The first slot that converges proves the rung;
   earlier failed slots are then retried at the alternates.
3. **A second sweep only if no pass decoded anything.** It tries only the alternates, never the
   failed shipped lead, on the first 4 slots, and does not re-feed Chase.

Direct `RungLink` callers keep gate 11's full list: harnesses, the chain surface and the sounding
decoders.

## Evidence

**Decodes through `AdaptiveLink.receive` (`passband-sim`).** `scripts/run_gate11_reorder_ab.py`:
real CRC-framed DATA bursts of 1 and 4 frames, rungs 8/4/0 × `flutter`/`moderate`/`good` × 4 SNRs
at each knee × 32 blocks. Paired on identical audio.

| arm | frames | turbo passes | against gate 11 as approved |
|---|---|---|---|
| `main` (no opt3) | 3968 | 10504 | loses 281, gains 28 (p ≈ 1e-53) |
| gate 11 as approved | 4221 | 15811 | — |
| reorder, probe 2 | 4191 | 14579 | loses 30 (p ≈ 2e-9) |
| **reorder, probe 4 (landed)** | **4221** | 16392 | **0 discordant** |
| reorder, probe 8 | 4221 | 16392 | 0 discordant |

Gate 11's gain over today's receiver is **+6.4% of frames**. It is largest on fast fading: rung 4
`flutter` goes from 212 to **327 (+54%)**, and rung 8 `flutter` from 543 to 599.

**Session cost (`passband-sim`).** In the session that hung, turbo decodes are **514 with the
reorder against 510 on `main`**. Probe 2 gives 422 and probe 8 gives 638. Profiled CPU is 53.3 s on
the branch against 59.5 s on `main`. Wall time in this simulator follows load and the session's own
trajectory, so it is not quoted.

**Real on-air corpus (`real-HF`).** `redecode_coherent_captures.py`, 102 receiver captures, 1659
frame slots:

| receiver | frames decoded | against the pre-09-27 receiver |
|---|---|---|
| `main` (no opt3) | 99 | +57 / −0 |
| opt3 | 100 | +58 / −0 |
| `main`, T/2 | 104 | +62 / −0 |
| opt3, T/2 | 105 | +63 / −0 |

Not one real frame is lost. The harness's own consistency check reported 1 of 402 old-receiver blocks
decoding differently from its stored record (rung 8, philippines, 2026-09-27). That is unrelated to
opt3, most likely a frame at threshold after the 2026-09-30 decoder precision change.

**Full suite on the landed tree:** 4031 passed, 3 skipped, 14 xfailed, 0 failures (`-n 8`).

**Station-chain FER column, regenerated with opt3 (`passband-sim`, 2026-10-05).**
`scripts/run_surface_through_chain.py`, arm C only, 405 cells: 9 coherent rungs × good/moderate/awgn
× 15 SNRs (−2…+26 dB@4k) × 256 blocks, same seeds as the 2026-09-28 column. Every one of the 27
rung × channel rows decodes at least as many blocks as before: **80 411 against 79 493 (+918,
+1.2%)**. The fading rows gain most (rung 0 `good` +101, `moderate` +77; rung 1 +74/+80). AWGN gains
0–30 per row. `arq/fer_surface_chain.py` now carries this column. Its LEGACY and BASEBAND rows are
unchanged. The comparison is by block count per row; the 09-28 per-block outcomes are not on this
machine, so no block-level McNemar was run.

## Not done

* **Bench evidence (`RF-bench`, 2026-10-05).** See the bench note of the same date.
* **Bursts longer than 4 frames whose first 4 slots are all lost** are not probed in the second sweep.
