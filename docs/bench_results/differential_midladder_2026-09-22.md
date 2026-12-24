# Does a differential (non-coherent) family fill the −11…−1 dB@4k hole?

**Verdict: no. WS-P/P1 FAILS its kill gate — by about 10 dB of Eb/N0 — and it is not
close enough for a refinement to rescue.** The best candidate, DQPSK at spreading factor 32, delivers
**62.2 bps at a −6 dB@4k declared floor on `ccir_moderate`**, which is **5.1% of Shannon
in 2648 Hz** where the gate asks for 50%. The route is **not** falsified on the second
threshold (the brief's −6 dB line is met, exactly), but the head-to-head says there is
nothing here to ship: against the coherent DS-spread family measured in the **same
harness, same 32 frames, same channel realisation rule**, differential is **2 dB behind
at 124 bps and tied at 62 bps**. It never wins.

**Evidence class:** `sim` (leg A, chip rate) and `passband-sim` (legs B, X, C, M, through
`modem.otalink.OTALink` at 48 kHz). Nothing here has been on the air.

Waveform `modem/differential_link.py` (registered `parked`). Harness
`scripts/run_differential_rungs.py`. Data `results/differential_rungs.json`,
`results/differential_rungs_legc.json`, `_legm.json`, `_legx.json`.

## Sanity first

Nine rungs, **32/32 frames at +20 dB@4k on AWGN through the full passband chain**, every
one. `sanity_ok` is true for the whole family, so the numbers below are reporting a
modem and not a broken harness. `verdict()` refuses to return anything but `INVALID` if
this row fails, because a floor measured by a broken harness is worse than no floor.

## What was built, and what it copies

`modem/` had **no differential modulation at all**. PACTOR-4's robust levels are
DBPSK/DQPSK at spreading factor 16 (`results/incumbent_reference.json`,
`pactor4.phy.modes`); VARA's levels 1–8 are differential PSK. That is the baseline.

The waveform is `[PN preamble | reference symbol | K spread differential symbols]` at
2000 chips/s. Each symbol is `R` chips of a long PN code times one unit-modulus
differential symbol; the receiver despreads **coherently inside a symbol** (the unknown
`h` factors out of the correlation), then detects **differentially across symbols** (the
channel appears as a positive real scale and cancels), then RAKE-combines the fingers
(summing `z_s·conj(z_{s−1})` per finger weights each by `|h_l|²` — maximal ratio, with
no `h_l` ever estimated).

The improvement over the incumbents' baseline, and it is the reason the numbers below are
as good as they are: the detector emits **soft LLRs with a per-symbol amplitude weight**
into the same 802.11n rate-1/2 LDPC the whole coherent ladder carries, rather than
slicing. A deep fade produces low-confidence LLRs, not confident wrong ones.

Nothing is integrated. `DEFAULT_LADDER` is still 19 rungs and `arq/` is untouched: a PHY
addition is design-gated, and this is the Research step CLAUDE.md exempts.

## The result table

Declared floor = lowest SNR@4k whose delivery, **and every point above it**, is ≥ 0.55 —
the same rule and the same function (`run_midladder_rungs.passband_floor_db`) every
other rung's floor is quoted on. 64 frames/point at chip rate, 32 frames/point passband.

| rung | bps | frame | key-down | in-frame overhead | floor AWGN | **floor moderate** | % Shannon | Eb/N0 |
|---|---|---|---|---|---|---|---|---|
| `dbpsk-r1` *(control)* | 941.4 | 1.03 s | 1.69 s | 5.86% | 0 dB | **none** (0.56 peak at +12) | – | – |
| `dqpsk-r2` *(control)* | 940.9 | 1.03 s | 1.69 s | 5.91% | +2 dB | **none** (0.31 peak) | – | – |
| `dqpsk-r4` | 484.5 | 2.01 s | 2.66 s | 3.09% | 0 dB | **none** (0.28 peak) | – | – |
| `dbpsk-r4` | 246.1 | 3.95 s | 4.61 s | 1.57% | −2 dB | **none** (0.31 peak) | – | – |
| `dqpsk-r8` | 246.0 | 3.95 s | 4.61 s | 1.62% | −4 dB | **+2 dB** | 5.3% | +14.1 dB |
| `dbpsk-r8` | 124.0 | 7.84 s | 8.50 s | 0.82% | −6 dB | **−2 dB** | 4.8% | +13.1 dB |
| `dqpsk-r16` | 123.9 | 7.84 s | 8.50 s | 0.87% | −8 dB | **−2 dB** | 4.8% | +13.1 dB |
| `dbpsk-r16` | 62.2 | 15.62 s | 16.28 s | 0.44% | −8 dB | **−4 dB** | 3.5% | +14.1 dB |
| **`dqpsk-r32`** | **62.2** | 15.63 s | 16.28 s | 0.49% | −10 dB | **−6 dB** | **5.1%** | +12.1 dB |

The gate wants **≥333 bps at −9** or **≥216 bps at −11**. The deepest candidate offers
62 bps at −6.

## The controls, and what they say

### The unspread control (a) — it collapses, and the reason is structural

`dbpsk-r1` is the same code, framing, detector and receiver with **no spreading**. On
AWGN it is fine (0 dB floor, matching its chip-rate leg exactly). On `ccir_moderate` it
never reaches 0.55 delivery **at any SNR on its grid, up to +14 dB@4k** — 0.53 at +14,
0.56 at +12. That is not a sensitivity result, it is a floor: `ccir_moderate`'s 1 ms echo
is **2 chips at 2000 chips/s**, and a DS correlator with a one-chip window has no delay
resolution at all, so there is no RAKE finger to put on the second ray and no equalizer
to cancel it. `DifferentialLink.n_fingers = min(n_taps, R)` records the bound.

**Consequence for the family:** differential detection buys nothing *unless* it is
spread, and the spreading is doing two separate jobs — processing gain, and buying the
delay resolution that replaces the equalizer.

### The coherent control (b) — the thing to beat, measured beside it

Coherent DS-spread BPSK, built by importing `run_midladder_rungs` so it is the same
geometry that produced the published −1/−2/−4 dB@4k row (m=64, fine CFO on). Same 32
frames, same channel, `ccir_moderate`:

| coherent arm | bps | SNR@4k | delivered |
|---|---|---|---|
| R=1 | 776.4 | 0 dB | **22/32 = 0.69** |
| R=1 | 776.4 | +2 dB | 24/32 = 0.75 |
| R=8 | 120.7 | −4 dB | **22/32 = 0.69** |
| R=8 | 120.7 | −2 dB | 27/32 = 0.84 |
| R=16 | 61.4 | −3 dB | 19/32 = 0.59 |
| R=16 | 61.4 | **−6 dB** | **18/32 = 0.56** |
| R=16 | 61.4 | −8 dB | 7/32 = 0.22 |

The R=1 arm at 0 dB@4k delivers 0.69 against the 0.55 the floor rule asks for, which
**reproduces rung 8's declared 0.0 dB floor** — the calibration `run_midladder_rungs`
used for its own passband leg. The two harnesses are measuring the same thing.

### Head-to-head at matched information rate

| rate | coherent DS-spread BPSK | differential | difference |
|---|---|---|---|
| ~776 / 941 bps | R=1, floor **0 dB** | `dbpsk-r1`, **never reaches 0.55** | coherent, by ≥14 dB |
| ~121–124 bps | R=8, floor **−4 dB** | `dqpsk-r16`, floor **−2 dB** | **coherent, by 2 dB** |
| ~61–62 bps | R=16, **0.56 at −6 dB** | `dqpsk-r32`, **0.56 at −6 dB** | **tied** |

**The hypothesis is falsified.** The route was chosen on 2026-09-22 because the coherent
family's residual was diagnosed as "the coherent receiver's dependence on a channel
estimate carried through the fade", and differential detection removes that dependence.
It does remove it — the phase-invariance test is exact — and the family is still not
ahead. The channel estimate was not the binding constraint it was taken for.

## Where the loss actually is: fading × synchronisation, not the chain

Comparing the chip-rate leg and the passband leg **on the same 0.55-delivery criterion**
isolates what the 48 kHz chain costs:

| rung | bps | chip AWGN → passband | chip moderate → passband |
|---|---|---|---|
| `dbpsk-r8` | 124.0 | −6 → −6 (**0 dB**) | −4 → −2 (**2 dB**) |
| `dqpsk-r16` | 123.9 | −8 → −8 (**0 dB**) | −6 → −2 (**4 dB**) |
| `dbpsk-r16` | 62.2 | −10 → −8 (2 dB) | −8 → −4 (**4 dB**) |
| `dqpsk-r32` | 62.2 | −12 → −10 (2 dB) | −10 → −6 (**4 dB**) |

**On AWGN the passband chain is free** — 0 dB for six of the nine rungs, 2 dB for the two
deepest — which is exactly what a CFO-tolerant detector should do and is the strongest
evidence that the waveform and the harness are both sound. **On a fading path it costs
2–4 dB, and the cost grows with depth.** For comparison, the coherent family measured
**4–7 dB** in the same place, so differential does improve this term; it just does not
improve it enough to change the ranking.

The loss is **not** acquisition *misses*. Conditioning on frames that acquired at all
barely moves it: `dqpsk-r32` on `ccir_moderate` at −8 dB@4k delivers 0.25 raw and **0.32
excluding the 7 acquisition misses**, against **1.00 at chip rate**. The frame is found
and then decoded wrong. That is post-acquisition timing and CFO quality across a fade,
which is the same conclusion the coherent family's genie-receiver ladder reached ("the
whole loss is synchronisation").

## Leg M — the acquisition preamble, and a "sweep, don't sample" lesson

`m` repeats of `ls`=16 chips: `10·log10(m/16)` dB of acquisition gain for `16·m/2000` s
of airtime. **At 12 frames/point m=32 beat m=64** at AWGN / `dqpsk-r32` / −8 dB@4k, 12/12
against 7/12, and that finding **reversed at 32 frames**:

| `dqpsk-r32`, −10 dB@4k | m=16 | m=32 | m=64 |
|---|---|---|---|
| AWGN | 11/32 (17 acq-miss) | 14/32 (2) | **24/32 (0)** |
| `ccir_moderate` | 3/32 (16) | 4/32 (6) | 4/32 (9) |

So: on AWGN more preamble is straightforwardly better and the binding term is acquisition
energy; on `ccir_moderate` **`m` buys nothing measurable across 16→64**, which is the same
statement as the post-acquisition column above. Leg B was swept at m=32, and leg M's own
moderate columns are the evidence that re-sweeping at m=64 would not move a declared
floor. The 12-frame figure was a sampling artefact and is recorded here because it nearly
became a finding.

## The pilot diet: real, measured, and worth less than it looks

Rungs 7/8 spend **28.9%** of their symbols on pilots (`pilot_len=20`, `data_block=48`)
because a coherent equalizer needs a channel estimate. This family has **no pilot
clusters at all** — the only in-frame overhead is the timing preamble and one reference
symbol:

**0.44%–1.62% for every rung at R≥4**, against VARA's ~2% and rungs 7/8's 28.9%. The
unspread control pays 5.86%, because the fixed 120-chip preamble is a larger fraction of
a short frame.

**And it bought nothing.** The pilot tax is worth at most `10·log10(1/(1−0.289))` =
**1.48 dB** even at rungs 7/8's ratio — and the mid-ladder coherent family had already cut
it to 2.5% at R=8 by widening `data_block` to 96·R. The non-coherent detection penalty it
is traded against is larger: at matched rate on AWGN, chip-rate error-free floors put
coherent spread BPSK R=8 (121 bps) at −11 dB@4k against `dqpsk-r16` (124 bps) at −8, i.e.
**3 dB — the textbook differential penalty**. P2 (the pilot diet) should be pursued on the
*coherent* rungs, where it is a real 1–1.5 dB, and not used as an argument for going
non-coherent.

Within the family, **DQPSK beats DBPSK at matched information rate** wherever both were
measured (124 bps: −8 vs −6 on AWGN chip-rate; 62 bps: −6 vs −4 passband on moderate),
because DQPSK's despreading window is twice as long at the same rate, so the differential
detector sees twice the pre-detection SNR and pays less squaring loss.

## Leg C — bandwidth and PAPR

Over ≥40 000 chips of continuous modulation (never one keyed burst):

**−26 dB width is 2648.4 Hz for every rung and every modulation**, identical to the
coherent 2000 Bd / β 0.35 geometry: USA 2800 ✓, IARU R1 2700 ✓, Japan's 99%-power figure
2332–2340 Hz against 3000 ✓. A complex constellation does not widen the emission.

PAPR: DBPSK **6.84–6.87 dB**, DQPSK **6.57–7.08 dB**, π/4-DQPSK **6.78–6.87 dB**. So
DQPSK costs up to 0.24 dB of PAPR over DBPSK at the deepest rungs and π/4 rotation
recovers most of it, for free, with no change to the bits. On an SSB PA that is link
margin — but note **this is generated audio; the emission has never been measured through
a PA at any geometry** (G2 / workstream A1).

## The gate is an Eb/N0 gate, and nothing on this ladder is within 5 dB of it

At low SNR the 50%-of-Shannon criterion collapses to a pure Eb/N0 condition, independent
of bandwidth, bit rate, modulation and spreading factor: with `η = bps/B` and
`C = B·log2(1+γ)`, `bps/C → ln2/(Eb/N0)` as `γ → 0`. So the gate **is** "Eb/N0 ≤ 1.42 dB"
asymptotically — 2.14 dB at a −6 floor, 1.79 at −9, 1.67 at −11.
`test_fifty_percent_of_shannon_is_an_ebn0_condition` pins this.

Against that, with every figure in the same column:

| | bps @ floor | % Shannon | Eb/N0 |
|---|---|---|---|
| **the gate** | 333 @ −9 | 50% | **+1.79 dB** |
| rung 8 (shipped anchor) | 803 @ 0 | 22.8% | +7.0 dB |
| coherent spread R=1 (control) | 776 @ 0 | 22.1% | +7.1 dB |
| coherent spread R=8 | 121 @ −4 | 6.7% | +11.2 dB |
| **differential `dqpsk-r32`** | **62 @ −6** | **5.1%** | **+12.1 dB** |
| rung 16 (crawl) | 15.4 @ −11 | 3.6% | +13.2 dB |

Two things follow, and the second is the more important.

1. **The differential family misses the gate by ≈10 dB of Eb/N0** (12.1 against the 2.14 dB a −6 dB floor demands). No spreading factor
   and no modulation choice can close that: spreading *conserves* Eb/N0
   (`modem.robust_mode`), which the measurements confirm — every rung in the family lands
   in a 2 dB band of Eb/N0 (12.1–14.1 dB) across a 16× range of bit rates.
2. **The shipped anchor rung 8 misses it by 5.2 dB**, on the channel it was designed for.
   G1 par is therefore not a mid-ladder problem and never was. The levers that move
   Eb/N0 are the **code** (a capacity-approaching low-rate code, rather than rate-1/2 LDPC
   plus what is effectively repetition coding at the deep end) and **time diversity**
   (a frame that spans several fades), not the constellation.

## Recommendation

1. **Do not ship the differential family as ladder rungs.** It is 2 dB behind the
   coherent DS-spread family at 124 bps and tied at 62 bps, on the same harness. P3
   (ship coherent spread-BPSK at −1/−2/−4) already covers the same ground better, and a
   second family on the wire costs a mode both ends must agree on.
2. **Keep the module, parked.** It is one detector on the existing PHY, it is the only
   non-coherent waveform in the repo, and it is the natural payload for a split-baud frame (below) —
   a differential payload needs no channel estimate, which is exactly what a frame that
   has just been found by a low-baud preamble cannot supply.
3. **The hole's real blocker is the acquisition front end, and it is now measured twice.**
   Both families lose 2–7 dB between a payload that decodes and a receiver that can
   synchronise to it on a fading path, and in neither case is it acquisition *misses*.
   The documented answer is `modem.split_baud`'s long low-baud FSK acquisition preamble
   (−17 dB detection, `prd_robust_mode.md` §2.1) in front of a higher-baud payload; the
   crawl rungs already fly it. **Putting that preamble in front of a spread payload is
   the next thing to build, and it is a design change that needs an owner gate.**
4. **Re-state WS-P/P1's kill gate before anything else is built against it.** As written
   it is an Eb/N0 target that rung 8 misses by 5.2 dB on a clean channel, so it cannot
   discriminate between mid-ladder candidates — every one of them fails it, including the
   ones worth shipping. A gate that everything fails selects nothing. A criterion the
   measurement can actually resolve is *delivered bps at a floor ≤ −9 dB@4k against the
   ladder's current 15.4 bps there*, with % of Shannon reported alongside as the G1
   tracking number it is.
