# The shipped ladder's fading error floor is a two-symbol timing defect, not physics

**Evidence class:** `passband-sim` (every arm but `symbol_rate`, which is `sim`). Nothing
here has been on the air.
**Date:** 2026-09-22. **Harness:** `scripts/run_shipped_genie_ladder.py`.
**Data:** `results/shipped_genie_ladder.json`, `results/shipped_genie_delay.json`
(gitignored, as this repo does for results).

## Why this was run

[`sync_loss_under_fading_2026-09-22.md`](sync_loss_under_fading_2026-09-22.md) ran a ladder
of genie receivers on the **mid-ladder DS-spread family** at R=8 and found **+7.5…+8.8 dB of
recoverable receiver work at every channel point**, flat over Doppler 0.1→1 Hz and delay
spread 0.5→2 ms, with no irreducible outage. That had only ever been measured on the spread
family. **Rung 8 — the anchor every session opens on — had never been asked the question.**

So the same decomposition was run on the shipped coherent rungs **8, 4 and 0** (the anchor,
a mid rung, the top), through `arq.phy.RungLink`: the deployable's own path, not a hand-built
link. That is the consolidation rule and it is load-bearing here — a genie ladder run against
a hand-wired link would measure that link's deficiency and publish it as the ladder's.

## The answer, first

**The shipped rungs do not lose the mid-ladder's 8 dB of *floor*. They lose something
larger and much more specific: a residual error floor of 22–43% on `ccir_moderate` that no
SNR clears, and the true frame start removes all of it.**

Residual FER on `ccir_moderate` pooled over the **top five SNR points** of each rung's grid
— well above every waterfall — 160 paired frames per arm, McNemar on the same audio:

| rung | SNR@4k band | shipped | + true frame start | AWGN control (shipped) | only-shipped / only-genie | p |
|---|---|---|---|---|---|---|
| **8** turbo-bpsk-803bps | +8…+16 | **0.238** | 0.056 (0.000 with true CFO too) | 0.000 | 0 / 29 | 3.7e-09 |
| **4** turbo-good-qpsk-1984bps | +10…+18 | **0.219** | **0.000** | 0.000 | 0 / 35 | 5.8e-11 |
| **0** turbo-good-16qam-r34-5554bps | +28…+36 | **0.425** | **0.000** | 0.006 | 0 / 68 | 6.8e-21 |

Every discordant frame runs one way. There is not a single frame at any of the three rungs
where the shipped receiver decodes and the genie-timing receiver does not.

`CLAUDE.md` records this floor as physics — *"rung 8, the anchor every session opens on, has
an irreducible fading error floor that no SNR clears"* ([`measured_channel_2026-09-20.md`](measured_channel_2026-09-20.md),
7% at `ccir_good`, 16–29% from 0.5 Hz up). **It is not irreducible.** It is the receiver
anchoring the frame two symbols late.

## How much of the 8 dB, per rung, on `ccir_moderate`

Recoverable receiver work = shipped floor − `genie_channel` floor, at the ladder's own
criterion (lowest SNR@4k whose delivery and every point above it is ≥ 0.55, interpolated),
32 frames/point:

| rung | recoverable on `ccir_moderate` | recoverable on `awgn` | irreducible with every genie |
|---|---|---|---|
| mid-ladder spread R=8 (published) | +8.5 dB | +0.0 dB | 0.0 dB |
| **8** turbo-bpsk-803bps | **+2.2 dB** (lower bound) | +0.1 dB | +2.2 dB |
| **4** turbo-good-qpsk-1984bps | **+2.3 dB** | +0.4 dB | +1.5 dB |
| **0** turbo-good-16qam-r34-5554bps | **+24.9 dB** (lower bound) | +0.0 dB | +2.8 dB |

Read those three numbers with the FER table above, not instead of it. At rungs 8 and 0 the
shipped arm's delivery never exceeds 0.84 and 0.75 anywhere on a grid running to +16 and
+36 dB@4k, so what it has is a **plateau, not a waterfall**, and a "floor" read off a
0.55 criterion is the lowest grid point that happened to sit above the line. Both are lower
bounds; rung 0's in particular is a number about where a plateau wanders, and the honest
statement of rung 0 is the FER one: **0.425 against 0.000, at +28 to +36 dB@4k.**

Two things follow for the mid-ladder comparison. On **floor dB** the shipped rungs 8 and 4
lose about a quarter of what the spread family loses, so that family does have a problem of
its own. On **delivered frames above the waterfall** the shipped rungs are worse off, because
the spread family's 8 dB is a waterfall shift while this is an error floor that rate control
cannot climb out of.

## Sanity, read before anything else

**+24 dB@4k on AWGN, all seven arms, all three rungs: 32/32.**

## The full paired ladder

Frames per point 32, paired on identical seeds across arms, every passband arm decoding the
**same** received audio array. `best` is the arm's highest delivery anywhere on the grid —
the guard against reading a plateau as a waterfall.

### rung 8 — turbo-bpsk-803bps (k=972, 1.452 s of stream)

| arm | awgn floor | awgn best | `ccir_moderate` floor | moderate best | moderate stage |
|---|---|---|---|---|---|
| passband (as shipped) | −4.7 dB | 1.00 | −0.5 dB | 0.84 | — |
| + exact noise variance | −4.7 | 1.00 | −0.4 | 0.84 | −0.1 dB |
| + timing tracker off | −4.7 | 1.00 | −0.4 | 0.84 | +0.0 dB |
| **+ the true frame start** | −4.7 | 1.00 | −1.9 | **1.00** | **+1.5 dB** |
| + the true carrier offset | −4.9 | 1.00 | −2.1 | 1.00 | +0.2 dB |
| + the true channel taps | −4.9 | 1.00 | −2.7 | 1.00 | +0.6 dB |
| no passband chain (symbol rate) | −4.9 | 1.00 | −3.0 | 1.00 | +0.3 dB |

### rung 4 — turbo-good-qpsk-1984bps (k=972, 0.588 s of stream)

| arm | awgn floor | `ccir_moderate` floor | moderate best | moderate stage |
|---|---|---|---|---|
| passband (as shipped) | −0.9 dB | +2.5 dB | 0.91 | — |
| + exact noise variance | −1.0 | +2.5 | 0.91 | +0.0 dB |
| + timing tracker off | −0.9 | +2.5 | 0.91 | +0.0 dB |
| **+ the true frame start** | −1.0 | +1.2 | **1.00** | **+1.3 dB** |
| + the true carrier offset | −1.0 | +1.2 | 1.00 | +0.0 dB |
| + the true channel taps | −1.3 | +0.2 | 1.00 | +0.9 dB |
| no passband chain (symbol rate) | −1.2 | +1.1 | 1.00 | −0.9 dB |

### rung 0 — turbo-good-16qam-r34-5554bps (k=1458, 0.315 s of stream)

| arm | awgn floor | `ccir_moderate` floor | moderate best | moderate stage |
|---|---|---|---|---|
| passband (as shipped) | +7.1 dB | *(plateau, no floor)* | **0.75** | — |
| + exact noise variance | +7.2 | *(plateau)* | 0.75 | −0.2 dB |
| + timing tracker off | +7.1 | *(plateau)* | 0.72 | +0.0 dB |
| **+ the true frame start** | +7.1 | +10.4 | **1.00** | **+24.6 dB** |
| + the true carrier offset | +7.1 | +10.4 | 1.00 | +0.0 dB |
| + the true channel taps | +7.1 | +9.9 | 1.00 | +0.5 dB |
| no passband chain (symbol rate) | +7.1 | +12.7 | 1.00 | −2.8 dB |

Note the shape common to all three: **on AWGN every arm lands within 0.4 dB of the shipped
one.** The whole passband chain — acquisition, CFO, timing, channel estimation — costs
essentially nothing on a non-selective channel at any of the three constellations. It is
selectivity that breaks it, and one stage takes almost all of the damage.

Rung 0's declared `snr_floor_db` is +12.0 and rung 8's is 0.0. Those are goodput crossovers,
not error-free floors (`arq/rate_control.py` says so in its own comment); nothing above quotes
one as a floor.

## The mechanism, named and then tested

### The shipped receiver anchors the frame on the *second* path

`timing_err_symbols`, signed, is the recovered frame start minus the true one. On
`ccir_moderate` at every SNR above each rung's waterfall:

| rung | early frac | **late frac** | **late median (symbols)** | awgn late frac |
|---|---|---|---|---|
| 8, +4…+16 dB@4k | 0.00 | 0.44–0.62 | **2.00–2.04** | 0.00 |
| 4, +4…+18 dB@4k | 0.00 | 0.31–0.66 | **2.00–2.04** | 0.00 |
| 0, +4…+36 dB@4k | 0.00 | 0.28–0.75 | **1.96–2.04** | 0.00 |

`ccir_moderate` is 1 ms of delay spread, and at the shipped 2000 Bd **1 ms is exactly 2.00
symbols**. Two equal-power Rayleigh taps: the later one is the stronger one about half the
time, `OTALink._fine_timing` takes the argmax of the PN correlation, and about half the
frames anchor on the second arrival. On AWGN the same estimator is exact on 100% of frames.

### Why two symbols late is fatal and two symbols early is free

The equalizer's channel model is **causal**: `y[k] = Σ_l h[k,l]·x[k−l]` for
`l = 0…n_taps−1`. A start that is too **early** makes the receiver read `x[k−d]`, which the
model represents exactly — the energy just moves to tap `d`. A start that is too **late**
makes it read `x[k+d]`, a **negative delay no tap count can represent**. `n_taps` is 6 at all
three rungs, so widening the equalizer does not touch this.

Leg OFFSET displaces the frame start of an otherwise fully-genie receiver, on AWGN well above
each rung's waterfall, 32 frames/point:

| displacement (symbols) | −4 | −3 | −2 | −1 | 0 | **+1** | +2 | +3 | +4 |
|---|---|---|---|---|---|---|---|---|---|
| rung 8 @ +8 dB@4k | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 | **0/32** | 0/32 | 0/32 | 0/32 |
| rung 4 @ +12 dB@4k | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 | **0/32** | 0/32 | 0/32 | 0/32 |
| rung 0 @ +20 dB@4k | 32/32 | 32/32 | 32/32 | 32/32 | 32/32 | **0/32** | 0/32 | 0/32 | 0/32 |

Four symbols early is free at every rung. **One symbol late is total.** The cliff sits exactly
where the causal model puts it.

### The falsification test: the loss arrives with the second path

If the reading is right, the loss must **appear with a resolvable second path** and be absent
when the two paths are not separated by a whole symbol. Leg DELAY sweeps delay spread at fixed
0.5 Hz Doppler, 0.0 ms meaning flat Rayleigh (taps co-located), 32 frames/point, at the same
high SNRs:

| delay spread | 0.00 ms | 0.25 ms | 0.50 ms | 1.00 ms | 2.00 ms |
|---|---|---|---|---|---|
| **in symbols** | 0.00 | 0.50 | 1.00 | 2.00 | 4.00 |
| **measured late median (symbols)** | — | **0.62–0.73** | **1.00–1.04** | **2.00** | **4.00** |
| rung 8 shipped / genie timing | 24 / 26 | 29 / 30 | 26 / 29 | 20 / 30 | 23 / 32 |
| rung 4 shipped / genie timing | 29 / 29 | 30 / 30 | 27 / 32 | 27 / 32 | 27 / 32 |
| rung 0 shipped / genie timing | 29 / 29 | 25 / 23 | 21 / 32 | 18 / 32 | 19 / 30 |

Two things, and they are the whole argument:

1. **The late anchor is the delay spread, to two decimal places.** 0.5 symbols of delay gives
   0.62–0.73 symbols of late anchor, 1 symbol gives 1.00–1.04, 2 gives 2.00, 4 gives 4.00. It
   is not jitter that happens to be positive; it is the second path.
2. **The loss is zero below one symbol of delay spread and arrives at exactly one symbol.**
   On flat Rayleigh the shipped arm equals the genie-timing arm at all three rungs (24/26,
   29/29, 29/29) and at half a symbol it still does (29/30, 30/30, 25/23 — the genie is
   *behind* at rung 0 there). At 1.00 ms the shipped arm is 20, 27 and 18 against 30, 32
   and 32.

The reading survived the test that would have killed it. A loss present at zero delay spread
would have falsified it; there is none.

## Which arms were reachable on the coherent path, and which were not

All of them. Adapting the spread harness's arms to `RungLink` needed no new PHY and no
subclass:

* **`genie_channel` is a shipped entry point.** `modem.turbo_qam.QAMTurboLink.demodulate`
  already takes `genie_hser` (its perfect-CSI diagnostic bound) and already skips the
  decision-directed refresh when it is given, so this family needs none of the
  `GenieChannelLink` subclassing the spread ladder does on `TurboLink`. Pinned by a test that
  hands in a deliberately wrong channel and requires the decode to fail.
* **`passband` is the deployable's own call** — `RungLink.receive_burst(audio, 1)` on audio
  emitted by `RungLink.transmit_burst`, brackets included. Arms 2–4 are a reconstruction of
  that path with one thing changed each, and the reconstruction is checked against the
  deployable frame for frame at every selftest point.
* **`symbol_rate`** replaces the spread ladder's `chip_rate`: the same turbo link with the
  fade applied at 2000 Bd and no passband chain.

Three differences from the spread harness are worth stating because they are candidates for
why the two families differ:

| | mid-ladder spread R=8 | shipped rungs 0/4/8 |
|---|---|---|
| frame | 8.06 s | 0.315 / 0.588 / 1.452 s |
| acquisition preamble | `ota_m` = 64 (0.512 s) | `ota_m` = 16 (0.128 s) |
| `fine_cfo` stage | **off** | **on**, 0.75 s coherence-bounded baseline |

**Not run, and why.** The spread ladder's leg FIX (a multi-lag CFO estimator) and leg CFO
(residual-CFO tolerance) were not run here: the `genie_cfo` stage is worth +0.2 dB at rung 8
and +0.0 dB at rungs 4 and 0, and the shipped estimator's median error on `ccir_moderate` is
0.09–0.22 Hz across every point measured. There is nothing in that stage to fix on these
rungs — which is itself a difference from the spread family, where CFO was the largest term
and the frame was 5–25× longer. The one residue: at rung 8, the longest of the three, a CFO
**wrap** (a whole `fs/(ls·sps)` = 125 Hz alias step) still lands on 0–16% of `ccir_moderate`
frames at high SNR, which is why rung 8 is the only rung whose genie-timing arm does not
reach FER 0.000 (0.056) and needs the true CFO as well.

## What follows

1. **The ladder's `ccir_moderate` error floor is a receiver defect and it is named.** Do not
   treat 16–43% residual FER on a selective path as the channel. Any published number that
   rests on it — the FER surface's fading columns, `expected_fer`, the OLLA offset's
   documented failure to rest at zero because *"the top rung's measured FER clamps at
   0.0703"* ([`olla_error_floor_2026-09-20.md`](olla_error_floor_2026-09-20.md)) — is
   measuring this defect, not the ionosphere.
2. **The obvious fix is receiver-only and costs nothing on AWGN: anchor early.** Leg OFFSET
   says a start up to 4 symbols early is free at every rung, so biasing `_fine_timing` toward
   the **first** significant correlation peak rather than the argmax — or simply anchoring a
   fixed 2–3 symbols early and letting the causal taps carry the delay — is available at no
   measured cost. **This is a design change to shipped receive code and it is an owner gate
   (CLAUDE.md: Research → Solution → Review → Gate → Code). Nothing here builds it.** The
   research step is done; the solution, the cost side (a fixed early bias spends taps that a
   long real delay spread may want — the shipped `n_taps` is 6 and the target is 8.8 ms = 17.6
   symbols) and the adversarial review are not.
3. **The mid-ladder family's 8 dB is still partly its own.** Rungs 8 and 4 lose +2.2 and
   +2.3 dB of floor where R=8 loses +8.5, on the same channel and the same criterion. Whatever
   the remaining ~6 dB is, the shipped rungs do not have it, and the three differences
   tabulated above (frame length, `ota_m`, `fine_cfo` off) are where to look.
4. **There is a real irreducible term here that the spread family does not have**: +1.5 to
   +2.8 dB between `genie_channel` on AWGN and on `ccir_moderate`. A 0.315–1.452 s frame spans
   0.4–1.7 coherence times at 0.5 Hz against the spread frame's ~9, so it has little time
   diversity and a genuine outage. That part is physics and no receiver reaches it.

## Threats to validity

* 32 frames/point on a 2 dB grid: floor terms carry ±2 dB, and the ordering is firmer than the
  magnitudes. The FER table and the offset/delay legs do not depend on the grid.
* Rung 8's and rung 0's shipped `ccir_moderate` arms are **plateaus, not waterfalls**, so
  their "recoverable dB" are lower bounds derived from a criterion the arm barely crosses.
  Quote the FER numbers in preference.
* One channel family (two-path CCIR, Gaussian Doppler) and one Doppler (0.5 Hz) outside leg
  DELAY. Doppler has not been swept here; the spread ladder found the analogous loss flat in
  Doppler, and leg DELAY's mechanism is a delay-domain one, so this is expected not to matter —
  **expected, not measured**.
* Genie arms bound what is *available*, not what a real estimator can reach. The +24.6 dB
  timing stage at rung 0 is an upper bound on any timing fix, not a promise.
* `passband-sim` throughout. A real receive chain adds AGC, a crystal filter and a real
  ionospheric delay profile, and nothing here has been on the air. The measured HF paths this
  project has ([`first_ionospheric_decode_2026-09-21.md`](first_ionospheric_decode_2026-09-21.md))
  could not reach a coherent rung at all, so this is not yet checkable on air.
