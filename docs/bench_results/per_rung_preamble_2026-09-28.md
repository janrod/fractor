# The preamble is sized per rung: rung 16 goes to L48, rung 18 to L384, 19/20/21 are staged

**Evidence class:** `passband-sim` · `ccir_moderate` + the crawl surface's 8 Hz dial offset, 1.0 s of
noise before and 0.5 s after each frame, own acquisition, never genie timing · the shipped receiver
(`link_for("<rung>-L<n>")`, i.e. `RungLink(rung, preamble_len=n)` → `SplitBaudLink.receive`) · paired
seeds across preamble lengths · 128 seeds at every point, confirmed at 384–640 pooled seeds at the
decision points
**Harness:** `scripts/run_per_rung_preamble.py` · raw: `results/per_rung_preamble/*.json`
**Owner gates this executes:** 9 (the preamble is sized per rung) and 7 (P9's L384 candidate as a
flyable arm), `docs/devlog.md` "Owner gates taken 2026-09-28".

## The rule, as gated

> The shortest preamble with P(acquire) ≥ 0.98 at the rung's own declared floor, measured with T7's
> acquire-vs-decode split on the shipped receiver.

T7 (`scripts/run_acquire_vs_decode.py`) calls a reception *acquired* when the acquirer's metric
clears a threshold calibrated per link against a noise-only control at 5% false-acquire, because
`SplitBaudRxInfo.metric` is an argmax and always returns something. That is the gate's definition
and the rule is applied to it (**P(acq)**). A metric over threshold is not proof the timing is right,
so P9's definition is reported beside it (**P(acqT)**: timing within a quarter preamble symbol of the
truth). Each (rung, preamble) arm gets its own threshold from its own 128–512 noise-only receptions
of the same length; thresholds are never pooled across arms.

## Falsifiers, written before the sweep ran

They are in the harness docstring, committed with it.

* **F1.** If rung 16 at L48 does not reach P(acquire) ≥ 0.98 at −11.0 dB over ≥ 128 seeds, the rule
  does not pick L48 and the flip is not made, whatever the on-air tie said. **Did not fire:** 0.991
  (threshold) / 0.984 (timing) over 640 pooled seeds.
* **F2.** If any rung's P(acquire) at L192 is below 0.98 at its own floor, the shipped constant is
  not even sized for the rung it is carried on. **Fired, on rung 18:** 0.951 / 0.961 at −20.0 dB over
  384 seeds. Rung 18's own preamble is short for its own floor.
* **F3.** If L48 on rungs 19/20/21 changes the payload FER at the floor (paired, p < 0.05), a
  shorter preamble is not free on the payload side. **Fired on rung 19** (FER 0.108 against 0.066,
  64:37, p = 0.009, 640 seeds). **Not on 20 or 21** at 512 pooled seeds. It also fired, unasked,
  **on rung 16** (below).
* **F5 (added after the flip exposed the edge lock, before the re-run).** If the acquirer guard
  moves any decode or acquisition outcome at the floors, it is not neutral. **Did not fire:**
  0 of 12 544 receptions changed.
* **F4.** The harness is trusted only if every arm decodes a known-good input. **Held:** all 24
  (rung, preamble) arms at +10 dB@4k on the same channel, FER 0.000 with timing acquired on every
  trial (`results/per_rung_preamble/sanity.json`).

## The measurement

At each rung's declared floor. P(acq) threshold / timing, P(decode | acquire) on the threshold
definition, FER, paired against the same rung at L192 (`L192-only : arm-only`, exact McNemar).
n is pooled over independent seed sets (the 128-seed sweep, seeds 0–127, plus a confirm leg from
seed 1000 with a fresh noise control).

| rung | floor | preamble | key-down s | n | P(acq) | P(acqT) | P(dec\|acq) | FER | vs L192 |
|---|---|---|---|---|---|---|---|---|---|
| 16 | −11.0 | **L48** | 8.56 | 640 | 0.991 | 0.984 | 0.957 | 0.048 | 31:11, p = 0.003 |
| | | L96 | 10.57 | 640 | 1.000 | 1.000 | 0.970 | 0.030 | 19:11, p = 0.20 |
| | | L192 | 14.60 | 640 | 1.000 | 1.000 | 0.983 | 0.017 | — |
| | | L384 | 22.67 | 128 | 1.000 | 1.000 | 0.984 | 0.016 | (unpaired) |
| 17 | −17.0 | L48 | 21.04 | 128 | 0.727 | 0.734 | 0.849 | 0.344 | 40:7, p = 1e-6 |
| | | L96 | 23.05 | 128 | 0.953 | 0.961 | 0.910 | 0.125 | 14:9, p = 0.41 |
| | | **L192** | 27.08 | 128 | 1.000 | 1.000 | 0.914 | 0.086 | — |
| | | L384 | 35.15 | 128 | 1.000 | 1.000 | 0.938 | 0.062 | 7:10, p = 0.63 |
| 18 | −20.0 | L48 | 39.76 | 128 | 0.336 | 0.281 | 0.512 | 0.734 | (unpaired) |
| | | L96 | 41.77 | 128 | 0.773 | 0.742 | 0.879 | 0.273 | (unpaired) |
| | | L192 | 45.80 | 384 | 0.951 | 0.961 | 0.970 | 0.055 | — |
| | | **L384** | 53.87 | 384 | 1.000 | 1.000 | 0.987 | 0.013 | 5:21, p = 0.002 |
| 19 | −11.0 | L48 | 19.52 | 640 | 0.998 | 0.967 | 0.894 | 0.108 | 64:37, p = 0.009 |
| | | **L96** | 21.53 | 640 | 1.000 | 1.000 | 0.941 | 0.059 | 35:39, p = 0.73 |
| | | L192 | 25.56 | 640 | 1.000 | 1.000 | 0.934 | 0.066 | — |
| | | L384 | 33.63 | 128 | 1.000 | 1.000 | 0.977 | 0.023 | (unpaired) |
| 20 | −2.0 | **L48** | 7.22 | 512 | 1.000 | 1.000 | 0.934 | 0.066 | 33:20, p = 0.10 |
| | | L96 | 9.23 | 512 | 1.000 | 1.000 | 0.955 | 0.045 | 23:21, p = 0.88 |
| | | L192 | 13.26 | 512 | 1.000 | 1.000 | 0.959 | 0.041 | — |
| | | L384 | 21.33 | 128 | 1.000 | 1.000 | 0.961 | 0.039 | (unpaired) |
| 21 | −7.0 | **L48** | 12.12 | 512 | 1.000 | 0.994 | 0.883 | 0.117 | 52:42, p = 0.35 |
| | | L96 | 14.13 | 512 | 1.000 | 1.000 | 0.906 | 0.094 | 43:45, p = 0.92 |
| | | L192 | 18.16 | 512 | 1.000 | 1.000 | 0.902 | 0.098 | — |
| | | L384 | 26.23 | 128 | 1.000 | 1.000 | 0.914 | 0.086 | (unpaired) |

One dB below each floor (128 seeds, `results/per_rung_preamble/sweep.json`) says the same thing more
loudly on the two deep rungs: rung 17 at L48 acquires 0.547 at −18, rung 18 at L192 acquires 0.867 at
−21 and 0.750 at −22 where L384 holds 1.000 and 0.977 (FER 0.094 against 0.227 at −21, 9:26,
p = 0.006) — P9's acquisition-ceiling finding, reproduced on the shipped rung 18 geometry.

## What the rule picks, per rung

| rung | rule (threshold) | rule (timing) | decision |
|---|---|---|---|
| 16 | **L48** | **L48** | **shipped now** (gate 9 plus the 2026-09-27 on-air tie) |
| 17 | L192 | L192 | unchanged |
| 18 | **L384** | **L384** | **shipped** on the owner gate that followed (F2 fired: its own L192 fails the rule) |
| 19 | L48 | **L96** | staged; the A/B arm to fly is `19-L96` (and `19-L48`) |
| 20 | L48 | L48 | staged; fly `20-L48` |
| 21 | L48 | L48 | staged; fly `21-L48` |

Three findings the rule by itself does not show.

1. **On rung 19 the two acquisition definitions disagree, and the one the gate names is the looser.**
   At L48 the metric clears its noise threshold 0.998 of the time while the timing is right only
   0.967 of the time: about 3% of receptions lock a peak that beats noise at the wrong place. That
   shows up where it matters — FER 0.108 against L192's 0.066, significantly worse, and over the
   floor's own FER ≤ 0.10. L96 holds both definitions at 1.000 and has no FER cost (35:39). So the
   measured choice for rung 19 is **L96** (21.53 s, −16%), with L48 flyable beside it. At the
   2026-09-24 sweep's 32 trials this was invisible.
2. **A short preamble costs payload FER even where it acquires.** Rung 16 at L48 decodes 0.957 of
   what it acquires against L192's 0.983, and the FER difference is significant (31:11, p = 0.003).
   It stays inside the floor's criterion (0.048 ≤ 0.10), and at 8.56 s against 14.60 s the delivered
   frames per keyed second are **1.65×** L192's ((1 − 0.048)/8.556 against (1 − 0.017)/14.604). The
   mechanism is not established; the candidate is the fine CFO estimate, which is taken coherently
   over the preamble (P12) and gets a quarter as much of it at L48. Stated as a hypothesis.
3. **A 128-seed sample can show a payload cost that 384 fresh seeds do not.** Rung 21 at L48 read
   19:6 (p = 0.015) against L192 on the first 128 seeds and 33:36 (p = 0.81) on the next 384. Pooled
   it is 52:42, p = 0.35. Every staged decision here rests on the pooled number, and rung 21's two
   arms both sit on the FER 0.10 line at the declared floor (0.117 / 0.098), which is where an A/B on
   air will be least informative.

## What changed for rung 16

`ROBUST_CRAWL_RUNGS[16]["preamble_len"]` 192 → **48**. Everything downstream reads it:

| quantity | L192 (before) | L48 (now) | where |
|---|---|---|---|
| key-down (emitter truth) | 14.604 s | **8.556 s** (−41%) | `SplitBaudLink.total_airtime_s`; `OperatingPoint.frame_airtime_s` in `arq/rate_control.py` |
| −26 dB width, 8 seeds × 20 frames, nperseg 8192 | 850.1 Hz (reproduced) | **618.8 Hz** | `run_ladder_profile.BW_SPLIT_BAUD_HZ` (seeds 100–107; data-dependent at L48, 600.1 on seeds 0–7) |
| 99% width | 941.8 Hz | ~901 Hz | this doc |
| info rate | 15.38 bps | 15.38 bps | payload-only, unchanged |
| crawl FER surface row | measured at L192 | **re-measured at L48** | `arq/fer_surface_crawl.py`, below |

The −26 dB width falls ~230 Hz because the preamble's phase-discontinuous 120 Hz comb is what set the
old edges, and there is a quarter as much of it. The shape table (`run_ladder_profile.py --markdown`)
regenerates identical row for row: rung 16 is not the selected rung at any of its grid points, which
rung 19 (−8…−13) and rung 17 (−15…−17) own. Under the goodput selector (block pricing, `moderate`) rung 16's own window grows from −14.1…−13.4 dB at L192 to **−15.0…−13.1 dB** at L48, and under payload pricing it keeps −15.0…−14.5 dB where at L192 it had none — `arq/tests/test_payload_bit_pricing.py` tripped on exactly that and is re-pinned.

**L192 stays flyable as the named control arm `16-L192`**, and the corpus stays decodable. Every
robust block keyed before today was L192 and its manifest does not record a preamble, so re-decoding
the 63-session corpus with `link_for(16)` would now search each capture for a 48-symbol preamble the
radio never sent and score it a failure of the path. Two changes close that: `run_active_sounding`
records `preamble_len` in every split-baud manifest block from now on, and `decode_sounding_session`
decodes `link_for(keyed_spec(block))`, which re-points an integer robust rung at its recorded
preamble, or at L192 when the block predates recording it (`active_sounding_plan.keyed_spec`,
`LEGACY_ROBUST_PREAMBLE_LEN`). The payload is unchanged either way: `frame_bits` keys on the manifest
rung. Tested in `scripts/tests/test_preamble_variant_key.py`.

### The rung-16 crawl-surface row, re-measured at L48

Same harness, grid, channels, block counts and common random numbers as the rows it sits beside
(`scripts/run_crawl_fer_surface.py --rungs 16`, 400 blocks on and beside every waterfall point, 100
elsewhere). Only rung 16's row was re-run; it is spliced into `arq/fer_surface_crawl.py` by a new
`--splice-into` option that emits the measured rows with the file's own checks and swaps them in, so
every other row is byte-identical (asserted by diffing the modules). Raw blocks:
`results/crawl_surface_r16_L48/`.

| channel | FER ≤ 0.10 from (L192 → L48) | FER at −11 | at −12 | at −13 | at −14 |
|---|---|---|---|---|---|
| static | −15.0 → −15.0 | 0.000 → 0.000 | 0.000 → 0.000 | 0.000 → 0.003 | 0.000 → 0.018 |
| good | −9.5 → −8.5 | 0.175 → 0.259 | 0.228 → 0.301 | 0.343 → 0.443 | 0.418 → 0.513 |
| **moderate** | **−12.0 → −11.5** | **0.023 → 0.044** | 0.093 → 0.114 | 0.143 → 0.215 | 0.313 → 0.369 |
| poor | −13.0 → −12.5 | 0.005 → 0.006 | 0.028 → 0.038 | 0.068 → 0.114 | 0.285 → 0.305 |
| flutter | −13.5 → −13.5 | 0.000 → 0.001 | 0.000 → 0.011 | 0.013 → 0.041 | 0.125 → 0.179 |

The L48 row carries **800 blocks at every waterfall point** (100 elsewhere), twice the L192 rows'
400. It was first emitted at 400 and then extended on the same seeds, because the suite's
model-vs-implementation spot check read flutter −15.0 at 0.63 against 0.53 and 0.545 on two fresh
400-block seed ranges — a sampling excursion (the 800-block value is 0.598), not a decode change.

The surface harness and the preamble harness are independent code paths over the same channel and
they agree at the declared floor: `moderate` −11.0 reads **0.044** here against **0.048** above.
The FER ≤ 0.10 crossing moves 0 to 1.0 dB shallower (0.5 dB on the declaration channel), and the
declared −11.0 still holds on `moderate`. On `good` the L192 row already crossed at −9.5, 1.5 dB above
the declared floor; L48 makes that 2.5 dB. That is the existing slow-fading optimism
(`preamble_floor_per_rung_2026-09-24.md` "Limits") made 1 dB worse, and the selector now prices it
from the row rather than from the floor.

## What changed for rung 18 (owner gate 2026-09-28, after gate 9)

The rule picks L384 for rung 18 and F2 fired on it: its own L192 acquires 0.951 (threshold) /
0.961 (timing) at its −20.0 dB floor over 384 seeds, under the rule's 0.98. L384 acquires 1.000 on
both and cuts FER 0.055 → 0.013 (paired 5:21, p = 0.002). The owner took it the same day.
`ROBUST_CRAWL_RUNGS[18]["preamble_len"]` 192 → **384**.

| quantity | L192 (before) | L384 (now) | where |
|---|---|---|---|
| DATA key-down (emitter truth) | 45.804 s | **53.868 s** (+8.06 s, +18%) — inside the 64 s robust cap | `OperatingPoint.frame_airtime_s` |
| −26 dB width, seeds 100–107 × 20 frames | 287.1 Hz (reproduced) | **422.7 Hz** (404.8–428.7, data-dependent) | `BW_SPLIT_BAUD_HZ` |
| 99% width | 388.9 Hz | 512.6 Hz | this doc |
| crawl FER surface row | measured at L192 | **re-measured at L384** | below |

The width grows, the opposite of rung 16: at 25 baud the payload's own lines are narrow, so the
preamble's phase-discontinuous 120 Hz comb sets the −26 dB edges and twice as much of it widens them
(P9's L384 arms read 619–643 Hz for the same reason). Legal everywhere with a wide margin.

**`18-L192` stays flyable as the control arm** and is the re-decode path for every rung-18 block in
the corpus: a legacy block with no recorded preamble resolves to `18-L192` through `keyed_spec`.
Tested in `scripts/tests/test_preamble_variant_key.py`.

### Rung 18 is also the robust CONTROL rung: what L384 does to it

`arq/link.py` builds every robust control link from the rung's own config (`_robust_ctl_link` →
`RungLink(rung, message_len=…)`; `robust_ctl_preamble` overrides only rung 19's short-control
geometry), so the control frames on rung 18 move with the data frame, on both ends and in protosim,
with no code change:

| control route | before | after |
|---|---|---|
| CONNECT / CONNECT_ACK (rung 18, 232-bit block) | 94.764 s | **102.828 s** |
| lean control below −17 dB (rung 18, 96-bit block) | 45.804 s | **53.868 s** |
| lean control at or above −17 dB (rung 17, 96-bit) | 27.084 s | unchanged |
| short control during a fade (`19-L48-k96`) | 4.16 s | unchanged |

Every window that has to hold one of these frames is derived from the link rather than a constant,
checked site by site:

* `AdaptiveLink.rung_worst_frame_airtime_s(18)` (the max over rung 18's DATA and control links) reads
  **102.828 s**; it prices `airtime_of_rate`, `commanded_frame_airtime_s` and `_listen_for`.
* The cold-start seed a robust-capable station opens with (`station_v0_03.build`,
  `wallclock_sim.build_stations`) is the max over the ladder: **102.828 s**, and a cold responder's
  `_recovery_listen()` exceeds it (asserted in `arq/tests/test_wallclock_sim.py` and
  `arq/tests/test_turn.py` against the link's own figure, not a literal).
* The station's PTT watchdog bound is `1.5 × (max(max_burst_s, worst frame) + CW ID) + 5`, from the
  same worst frame, so it grows with it (about 1.5 × 102.8 s plus the ID, ~165–170 s).
* The streaming receiver's arena is sized from the listen window it is given.

So no window stops covering the longer frame, and there was no defect to fix. The cost is real and
is the owner's to weigh: a deep establishment now keys **102.8 s** per CONNECT attempt (+8.1 s), and
a session held below −17 dB pays +8.1 s per lean control key-down. One model constant is not
re-measured: `arq/rx_window_model.CAL_FRAME_S[18]` (45.804 s) is the frame its carrier-drop offsets
were measured on, and a longer emission on the rung is scaled by length — a stated model step,
owned by the rate-control work.

The robust-only session guard (`test_robust_only_session_is_byte_identical_after_the_fs_change`,
ladder [16, 17, 18] at −17 dB, seed 3) moved 44 → 36 key-downs and was re-pinned with the
decomposition in the test: rung 16's L48 is what moves it (S2 no longer falls to rung 18, and the
session flies rung 17 throughout); rung 18's L384 adds 24.4 s over three establishment key-downs.
Why the shorter rung-16 frame stops S2 firing on that ladder is not traced.

### The rung-18 crawl-surface row, re-measured at L384

Same harness, grid, channels, seeds and block counts (400 on and beside every waterfall point, 100
elsewhere) as the rows beside it; only rung 18's row was re-run and spliced in, and every row but 16
and 18 is byte-identical to before (asserted). Raw blocks: `results/crawl_surface_r18_L384/`.

| channel | FER ≤ 0.10 from (L192 → L384) | FER at −19 | at −20 | at −21 | at −22 | at −23 |
|---|---|---|---|---|---|---|
| static | −21.5 → −21.5 | 0.000 → 0.000 | 0.005 → 0.000 | 0.020 → 0.005 | 0.228 → 0.147 | 0.850 → 0.733 |
| good | −17.5 → **−19.0** | 0.195 → 0.083 | 0.318 → 0.175 | 0.487 → 0.355 | 0.735 → 0.532 | 0.845 → 0.790 |
| **moderate** | **−20.0 → −20.5** | 0.025 → 0.000 | **0.065 → 0.013** | 0.225 → 0.102 | 0.613 → 0.458 | 0.912 → 0.828 |
| poor | −20.5 → −21.0 | 0.000 → 0.000 | 0.025 → 0.005 | 0.160 → 0.083 | 0.598 → 0.463 | 0.940 → 0.895 |
| flutter | −20.5 → −20.5 | 0.000 → 0.000 | 0.018 → 0.007 | 0.253 → 0.190 | 0.797 → 0.718 | 0.995 → 0.985 |

**The declared −20.0 dB floor holds, with margin**: on `moderate`, the declaration channel, FER at
−20.0 is 0.013 (the preamble harness, an independent code path, read 0.013 too) and the FER ≤ 0.10
crossing moves 0.5 dB deeper, to −20.5. L384 is better or equal at every point on every channel, and
most on slow fading: `good` gains 1.5 dB, which is the acquisition ceiling P9 found showing up where
fades are longest. The price is the +8.06 s per key-down, charged by the selector through
`frame_airtime_s`.

### The shape table, regenerated on both changes

`python scripts/run_ladder_profile.py --markdown` (the CLAUDE.md shape table; `ccir_moderate`,
`delivered = info_bps × (1 − FER)`) moves in three rows and nowhere else:

| SNR@4k | before | after |
|---|---|---|
| −15 | rung 17, 5 bps, FER 0.00, 5 delivered, 3.1% of C | **rung 16**, 15 bps, FER 0.56, 7 delivered, 4.0% |
| −20 | rung 18, FER 0.07, 2 delivered, 4.4% | rung 18, FER **0.01**, 3 delivered, 4.6% |
| −22 | rung 18, FER 0.61, 1 delivered, 2.8% | rung 18, FER **0.46**, 1 delivered, 3.9% |

The −15 row is rung 16's shorter key-down winning the goodput comparison against rung 17 at a FER
of 0.56 — the selector's cost model charges the loss (`KEYDOWN_LOSS_COST`), and that is its
verdict, not a new claim about rung 16's floor. CLAUDE.md's copy of the table is not edited here;
it should be regenerated when this branch merges.


## The edge lock: a defect the flip exposed, fixed in the receiver

Making rung 16 L48 turned `test_extract_block_decodes_a_synthetic_flight[16]` red: a +30 dB
synthetic KiwiSDR capture with 3 s of lead decoded 0/3. Traced, it is two defects, neither caused by
L48 and both made worse by it.

**1. The split-baud acquirer locks on the edge of a strong burst.** Its metric is the *fraction* of
a window's energy on the preamble tones, which is blind to how much of the window is signal. At high
SNR a window lying almost entirely in the quiet lead, whose last few symbols clip the burst and
happen to match the pattern, scores within 1e-3 of 1 and can beat the true alignment. Measured
(`--leg edge`, AWGN, 24 seeds a cell, burst decoded bit-exact, `results/per_rung_preamble/edge.json`):

| link | lead | −5 dB | +5 dB | +15 dB | +30 dB | with the guard |
|---|---|---|---|---|---|---|
| `16` (L48) | 3 s | 24/24 | 24/24 | 24/24 | **15/24** | 24/24 everywhere |
| `16` (L48) | 10 s | 24/24 | 24/24 | **16/24** | **0/24** | 24/24 everywhere |
| `16-L192` | 10 s | 24/24 | 24/24 | 24/24 | **11/24** | 24/24 everywhere |
| `19` (L192, shipped) | 10 s | 24/24 | 24/24 | 24/24 | **1/24** | 24/24 everywhere |
| `18` (L192, shipped) | 10 s | 24/24 | 24/24 | 24/24 | **8/24** | 24/24 everywhere |
| `19-L48`, `20-L48`, `21-L48` | 10 s | 24/24 | 24/24 | 15–19/24 | **0/24** | 24/24 everywhere |
| `18-L384` | 10 s | 24/24 | 24/24 | 24/24 | 24/24 | 24/24 |

So the defect is on every shipped robust rung today — a strong peer, a bench exchange into dummy
loads, or a close KiwiSDR behind a long capture guard loses the frame — and a short preamble brings
it from +30 dB down to +15. **Fixed as a receiver-only defect fix** (`FSKAcquirer.min_energy_spread`,
armed at 0.25 by `SplitBaudConfig.acq_min_energy_spread`): a candidate window whose median per-symbol
energy is under a quarter of its mean holds the burst in only a few symbols and is masked before the
argmax. A true preamble window has signal in every symbol (under Rayleigh fading the median of |h|²
is ~0.69 of its mean), and near the floors noise dominates every symbol, so the guard cannot fire
where the ladder lives. **Falsifier, stated before the re-run: if any decode or acquisition outcome
at the floors moves, the guard is not neutral where it must be.** It did not fire: every sweep and
confirm leg above was re-run with the guard on, same seeds, and **0 of 12 544 fading-channel
receptions changed their decode or their acquisition outcome**, and no noise-calibrated threshold
moved (`results/per_rung_preamble/preguard/` holds the pre-guard files). The floor rungs 9–15 keep
the historical acquirer (`min_energy_spread = 0.0`, bit-identical). The rung-16 surface row was
measured before the guard; at ≤ +4 dB with a 1 s lead it is in the regime shown neutral above.
`modem/tests/test_acquisition_edge_lock.py`.

**2. The sounding analysis trusted its correlator's lag.** `extract_sounding_channel.extract_block`
aligns the whole block by correlation and slices repeats off that lag. Repeats of a single-frame rung
differ only in payload, and at L48 the correlator landed exactly one 8.556 s frame late (lag 138 672
against 36 000 at 12 kHz, correlation 0.499 from the two overlapping repeats), so every slice held the
next repeat's payload. Fixed the way its own low-correlation branch already works — *the receiver is
the gate*: when the rung's own acquisition reads more frames bit-exact than the lag-sliced decode,
that result stands and the disagreement is written into the block's `note`. The extractor also builds
the link from `keyed_spec(block)`, like the decoder.

## The flyable arms

No rung is added and no `rate_idx` moves. All are keyed by name through `run_active_sounding.py` /
`fly_session.py --rungs`, and decoded by `decode_sounding_session.py` under the same name.

| name | what | key-down s | −26 dB Hz | 99% Hz | purpose |
|---|---|---|---|---|---|
| `16` | rung 16, L48 (shipped) | 8.56 | 618.8 | 901.0 | — |
| `16-L192` | rung 16 at its pre-gate preamble | 14.60 | 850.1 | 941.8 | control arm |
| `19-L96`, `19-L48` | rung 19 staged | 21.53, 19.52 | 1198.9, 1202.8 | 1098.7, 1095.9 | A/B vs `19` |
| `20-L48` | rung 20 staged | 7.22 | 1671.4 | 1605.9 | A/B vs `20` |
| `21-L48` | rung 21 staged | 12.12 | 904.9 | 815.2 | A/B vs `21` |
| `18` | rung 18, L384 (shipped) | 53.87 | 422.7 | 512.6 | — |
| `18-L192` | rung 18 at its pre-gate preamble | 45.80 | 287.1 | 388.9 | control arm |
| **`p9-L384`** | P9's `pre-r18air-L384-m8-R2` (gate 7) | **45.76** | **643.1** | **429.0** | A/B vs `18` |

Widths are means over 8 payload seeds × 20 frames at nperseg 8192, the `BW_SPLIT_BAUD_HZ`
convention (seeds 0–7 for the arms; rung 16's declared 618.8 is the table's own seeds 100–107,
and its L48 width is data-dependent, 600.1 on seeds 0–7). `p9-L384` reproduces P9's published 643 Hz exactly; every arm is far inside the US
2.8 kHz (−26 dB) and the JA 3 kHz (99%) limits.

**`p9-L384` is P9's arm byte for byte**: `scripts/arm_link.py` resolves the alias to
`run_p9_constant_airtime.ARMS_BY_KEY["pre-r18air-L384-m8-R2"]` and builds it with P9's own `build`
(asserted sample-identical). Its emission passes `radio.band_plan.check_transmit` at 14.118 and
21.130 MHz with its measured 99% width and its −26 dB upper edge as the span. A render → `ccir_moderate`
+ 8 Hz at +10 dB@4k → decode round trip through the session decoder's link is bit-exact on both
repeats. `scripts/tests/test_p9_flyable_arm.py`. Its bench floor is −22.5 dB@4k against rung 18's
−20.0 at the same 96-bit block and 45.8 s (`p9_constant_airtime_2026-09-28.md`); the on-air check is
what gate 7 asks for next.

## Declared preamble + evidence, in the scorecard

`docs/reference/ladder_scorecard.md` now carries a "Declared preamble + evidence" table generated by
`scripts/ladder_scorecard.py` from `ROBUST_CRAWL_RUNGS` and these result files, one row per robust
rung plus the P9 arm. Only its status column is a literal, because it records a decision.
`modem/tests/test_split_baud.py::test_every_robust_rung_declares_its_measured_preamble` pins the
declared values, so a later change to any of them has to pass through that table first.

## What this does not establish

* **One channel.** Every number is `ccir_moderate` with an 8 Hz offset. The 2026-09-24 sweep's
  caveat stands: on `good` the robust floors are optimistic by 0.5–3.0 dB and acquisition may move
  with them. The re-measured rung-16 surface row carries all five channels for the payload side.
* **Nothing on air for 19/20/21 or `p9-L384`.** They are staged for exactly that reason. The rung-16
  flip rests on one on-air A/B (6/16 against 4/16, a tie) plus this bench.
* **Receiver AGC and a real acquirer's CPU at L384** are not measured.
* **The rule is acquisition-only and that is not enough on its own.** Rung 19 shows a preamble can
  clear it and still break the floor's FER criterion. The pairing against L192 is reported beside
  every row so that is visible; a future rung's declaration should cite both.

## Reproduce

```
python scripts/run_per_rung_preamble.py --leg sanity --seeds 8 --jobs 3
python scripts/run_per_rung_preamble.py --leg sweep --seeds 128 --control 128 --jobs 3
python scripts/run_per_rung_preamble.py --leg sweep --rungs 16 19 --preambles 48 96 192 --offsets 0 \
    --seeds 512 --control 512 --seed0 1000 --jobs 3 --out results/per_rung_preamble/confirm_16_19.json
python scripts/run_per_rung_preamble.py --leg sweep --rungs 18 --preambles 192 384 --offsets 0 \
    --seeds 256 --control 256 --seed0 1000 --jobs 3 --out results/per_rung_preamble/confirm_18.json
python scripts/run_per_rung_preamble.py --leg sweep --rungs 20 21 --preambles 48 96 192 --offsets 0 \
    --seeds 384 --control 384 --seed0 1000 --jobs 3 --out results/per_rung_preamble/confirm_20_21.json
python scripts/run_per_rung_preamble.py --leg edge --seeds 24 --jobs 3
python scripts/run_per_rung_preamble.py --leg report          # pools every file above
python scripts/run_crawl_fer_surface.py --out results/crawl_surface_r16_L48 --rungs 16 --procs 3
python scripts/run_crawl_fer_surface.py --out results/crawl_surface_r16_L48 \
    --splice-into arq/fer_surface_crawl.py --note "..."
python scripts/ladder_scorecard.py > docs/reference/ladder_scorecard.md
```

~26 000 receptions for the preamble sweep and its confirm legs (run twice, pre- and post-guard), ~35 min at 3 workers on a shared
12-core Mac under load 12–17; the surface row another ~1 h.
