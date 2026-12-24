# R-eq: a widened decision-directed fit lifts the coherent floor on long delays (2026-10-10)

Dated record; not edited after the fact. Evidence class `passband-sim` (the station chain of
`scripts/run_coherent_dispersion_sweep.py`: RungLink transmit, Watterson on the analytic passband,
+8 Hz dial, own acquisition, the shipped receiver), paired seeds throughout. Plan, falsifiers
(written before the first sweep) and the full step-by-step log:
[`prd_req_long_delay_2026-10-10.md`](../reference/prd_req_long_delay_2026-10-10.md). Cells:
`results/req_dd_2026-10-10/` (git-ignored). Top goal 3 (owner, 2026-10-10).

## The mechanism

Two equal paths 2.8–6 ms apart. The receiver trains 6 taps (3.0 ms at 2000 Bd) because least
squares on a 12- or 20-symbol pilot run cannot fit more, and its turbo loop re-estimated the channel
from soft decisions at the same 6 taps. Fine timing locks whichever path is stronger in the frame,
so the other arrives up to 12 symbols ahead or behind, outside every window the receiver fits.

## The candidate

Keep the timing and the 6-tap trained first pass; in every decision-directed pass after it fit lags
`−(P + 10) … 11` (`QAMTurboConfig.dd_pre_taps = 10`, `dd_n_taps = 12`; P the adaptive lead) over the
existing 129-symbol window, zero the taps below 0.3 of the largest (`dd_tap_threshold = 0.3`, an
existing knob), and equalize with that estimate. Receiver only: no pilot, frame or wire change.
Baseline copied: soft-decision channel re-estimation in turbo equalizers, sized like PACTOR-4's
16-tap (≈ 9 ms) span; the improvement is reaching both sides of the timing anchor.

## Results (FER, shipped → candidate)

| rung | 2.8 ms, +30 dB | 4.2 ms, +20 dB | 4.2 ms, +30 dB | 6 ms, +30 dB |
|---|---|---|---|---|
| 3 | 0.33 → 0.02 | 0.41 → 0.06 | 0.39 → 0.09 | 0.41 → 0.17 |
| 4 | 0.17 → 0.00 | 0.28 → 0.02 | 0.17 → 0.00 | 0.23 → 0.12 |
| 6 | 0.47 → 0.03 | 0.53 → 0.00 | 0.50 → 0.03 | 0.55 → 0.47 |
| 7 | 0.12 → 0.02 | 0.19 → 0.00 | 0.22 → 0.02 | 0.22 → 0.17 |
| 8 | 0.02 → 0.00 | 0.09 → 0.00 | 0.11 → 0.00 | 0.14 → 0.08 |
| 22 | 0.00 → 0.00 | 0.03 → 0.02 | 0.00 → 0.00 | 0.00 → 0.00 |

64 blocks per cell. On `ccir_moderate`, 256 paired blocks, the FER ≤ 0.10 crossing moves by
−0.26…+0.26 dB on these rungs (3 +8.79 → +8.70, 4 +4.79 → +4.79, 6 +8.38 → +8.54, 7 +4.46 → +4.20,
8 +1.08 → +1.13, 22 −2.32 → −2.06). Receive CPU 0.94× on the full sweep, 1.14× on `moderate`.

**Not for rungs 0, 2, 5.** On the 16-QAM rungs the same fit costs 0.47–0.50 dB on `moderate`
(F2 fired) and does not remove their long-delay floor (0, 2 stay 0.4–0.8 at +30 dB). A second limit,
open.

## Tried and rejected on the way (each measured)

* the widened DD alone, without precursor lags: helps 2.8/4.2 ms by a third to two thirds, not enough;
* a preamble-trained wide first pass: no change (56/64 either way);
* a wider equalizer window, 16 turbo passes, DD block 32 or 4: no change;
* re-anchoring the frame on the first arrival: fixed 4.2 ms, broke 6 ms (19 of 22 frames lost when
  the later path was the stronger);
* an always-on 22-lag fit without the threshold: F2 fired on every rung at low SNR;
* a per-frame gate keeping the wide fit only when a tap survives outside the trained window: halved
  the 16-QAM cost, still over the line.

## On air

Not yet tested on air. The 2026-10-10 daytime flights cannot test it: their rung-16 controls read
−6…−15 dB@4k, below rung 4's and rung 8's floors, and re-decoding them with any arm gains nothing.
An on-air test needs a strong, dispersive path (the 2026-10-09 morning had one).
