# The off-surface ceiling: right or costly? It depends on delay spread, which we cannot measure

**Answer: both, and which one decides it is exactly what passive sounding structurally cannot
reach.** Below ~0.5 ms of delay spread the ceiling costs up to **2×**; at 2 ms it is **correct**
and the rungs it excludes collapse entirely. The crossover sits between 0.5 and 1 ms. Nothing
in this campaign can say which side real fast-Doppler paths are on.

**Evidence class:** `sim`, against **measured** fading (one or two taps). The fading is real;
the delays are assumed; the modem is simulated.

## The gap

`arq/fer_surface.py` is measured on two channel classes: `good` (0.1 Hz) and `moderate`
(0.5 Hz). Above 0.5 Hz `arq.rate_control._channel_for` returns `None` — correctly, since
extrapolating a fading curve past its measured range is a guess — and the controller abandons
the goodput criterion for the error-free rule. The consequence is a hard ceiling:

| SNR@4k | fd = 0.10 | fd = 0.30 | fd = 1.00 (off surface) |
|---|---|---|---|
| 14 dB | r0, 5554 bps | r2, 3703 bps | r5, **2757 bps** |
| 18–26 dB | r0, 5554 bps | r0, 5554 bps | r5, **2757 bps** |

The sounding campaign measured how often that applies: **35% of usable captures sat above
0.5 Hz** (median 0.239, p90 1.145, max 2.428 Hz). So roughly a third of observed channel-time
runs on the weaker criterion at 2757 bps regardless of SNR.

*Not* a defect, and checked: rungs 0–4 carry `max_doppler_hz = 0.15`, and under `goodput` the
measured curve deliberately supersedes that proxy gate — which is why goodput beats error-free
in the first place. The binding constraint is the surface's coverage, not the gate.

## What the measurement says

Rungs driven through **measured** fading at fd = 2.05 Hz (four times the surface's ceiling),
200 blocks per point, paired seeding, `run_goodput_selection_campaign`'s own rungs, link
construction and SNR convention. Expected delivered goodput, bps, at 18 / 26 dB:

| delay spread | `lean-16qam-r34` (5554) | `lean-16qam-r12` (3703) | `safe-16qam-r12` (2757) |
|---|---|---|---|
| **0.0 ms** (one tap) | **4832 / 5499** | 3647 / 3703 | 2730 / 2757 |
| 0.3 ms | 3583 / 4610 | 3647 / 3703 | 2716 / 2757 |
| **0.5 ms** | **4638 / 5277** | 3703 / 3703 | 2744 / 2757 |
| 1.0 ms | 1944 / 2611 | **3370 / 3499** | 2744 / 2757 |
| **2.0 ms** | 139 / 167 | 370 / 407 | **2716 / 2744** |

- **≤0.5 ms:** the ceiling costs up to **2.0×**. The excluded top rung carries a 2 Hz channel
  at FER 0.010.
- **1.0 ms:** the top rung has fallen below the ceiling; the *mid* rung still beats it 1.27×.
- **2.0 ms:** the ceiling is **right**. Both lean rungs collapse to FER 0.89–0.97 while
  `safe-16qam-r12` is untouched at 0.015. The `safe` geometry earns its name.

### The one-tap result was an artifact, and nearly shipped as a finding

The first run used a single measured tap and showed a clean **2.0×** at every SNR. That was
reported here as "the ceiling costs 2×" before the two-tap channel existed. It is wrong, or at
least conditional: a flat channel has nothing to equalize, so it **flatters the `lean` framing
geometry**, which trades equalizer capability for payload. Adding 2 ms of delay took the same
rung from FER 0.04 to 1.000.

The caveat was flagged when the one-tap number was first quoted, which is the only reason the
two-tap run happened. It is recorded here rather than deleted.

### A non-monotonic detail that is not noise

`lean-16qam-r34` is **worse at 0.3 ms than at 0.5 ms** (FER 0.355 vs 0.165 at 18 dB, ~5σ at
200 blocks). 0.3 ms at 2400 symbols/s is **0.72 symbols** — a near-half-symbol echo, the known
worst case for a symbol-spaced equalizer, and the reason `--t2` fractional spacing exists in
this repo at all (CLAUDE.md: 1.44× better pre-FEC at a half-symbol echo). The sweep
rediscovered it independently.

## Why this line of enquiry stops here

Which column applies depends on the delay spread that *accompanies* high Doppler on real paths.
**A carrier cannot measure delay spread** — one tone gives one tap, and delay resolution goes
as 1/bandwidth. The two-tap channel here pairs two measured processes at an *assumed* delay; the
fading is real per tap and the geometry is invented.

So the passive method is exhausted on this question by construction. Settling it needs a
transmitted waveform wide enough to resolve delay — which is the active leg
(`docs/reference/prd_channel_sounding.md` §3), and which resolves ~400 µs through a 2.4 kHz SSB
channel: enough to separate the 0.5 ms and 2 ms cases that decide this.

**What that does to the active leg's case.** It is no longer "the next valuable step". It is the
only way to answer a live throughput question worth **up to 2× on 35% of observed
channel-time**, and the answer determines whether a conservative fallback should be relaxed or
kept.

## What must not be concluded

- **Do not relax the ceiling on this evidence.** At 2 ms it is protecting the link from total
  failure, and 2 ms is an ordinary CCIR `poor` figure.
- Absolute FERs here are **not** comparable with `fer_surface.py`: that surface was measured on
  two-path Watterson, these on measured fading with assumed delays.
- One process (fd = 2.05 Hz), one path, one 400 s realisation. The delay sweep is the axis that
  was varied; everything else is a single sample.
- It is a finding, not a licence. No profile, default, ladder entry or surface has been changed.
