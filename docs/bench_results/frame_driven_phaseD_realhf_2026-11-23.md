# Phase D: the candidate's receiver on the 20 m real-HF corpus — decodes identical, the in-burst SNR's falsifier fires (2026-11-23 night)

Dated record; not edited after the fact. Evidence class `real-HF` (the 2026-11-07 20 m KiwiSDR corpus, 13 sessions, 55
receiver captures with coherent blocks, re-decoded offline on the Mac mini, 5 workers a tree). Plan phase D,
[`frame_driven_completion_plan_2026-11-23.md`](../reference/frame_driven_completion_plan_2026-11-23.md); PRD
[`prd_coherent_inburst_snr_2026-11-23.md`](../reference/prd_coherent_inburst_snr_2026-11-23.md). Tool
`scripts/redecode_coherent_captures.py` with the per-frame in-burst field (`ccae7b4`), the same file in both trees,
arms `shipped` (the gate), `current` (the bare rung), `t2_current` (the station's receiver). Trees: candidate
`a2976b0` (the receive kernels are unchanged through `b8771b4`: later commits touch only `arq/streaming_rx.py`, which
this tool does not import) and main `2f6fc66`. Data `~/fractor-bench-data/phaseD_2026-11-23/` on the Mac mini.

Falsifiers, in the driver's header before the run:

- **D1, decode identity:** wrong if, in `current` or `t2_current`, the candidate fails any frame main decodes bit-exact.
- **D2, SNR on real channels:** on frame 0 of every block decoded bit-exact by the candidate's `t2_current` with a gap
  estimate, in-burst minus gap: wrong if the median lies outside ±0.5 dB or the p90 |difference| exceeds 1.0 dB (S6's
  bar, the gap estimate standing in for truth).

| | result |
|---|---|
| gate (`shipped` against `decodes.json`) | 246 of 246 blocks agree on both trees |
| **D1** | **holds**: frames decoded, candidate / main: `t2_current` 80 / 80, `current` 62 / 62, `shipped` 46 / 46 (of 1134 each); none lost, none gained |
| **D2** | **fires**: 17 frames, median −0.83 dB, p90 \|difference\| 3.37 dB; per block −3.45…+7.56 dB |
| all 76 bit-exact `t2_current` frames against their block's gap | median −0.02 dB, p90 \|difference\| 6.21 dB |
| feature reached | 188 candidate frames carry an in-burst value, main's none |

**What D2 can and cannot say.** In sim the gap estimate read within 0.08 dB of each frame's noiseless truth, which is
why it stood in for truth here. On these captures it is a weaker stand-in: one rung-11 frame decoded bit-exact with its
gap reading −5.63 dB@4k (in-burst +1.93 dB), and the KiwiSDR receivers' noise is not stationary (QRM, AGC, other
stations), so a block's gap need not describe the frame after it. The falsifier fires as written. In the design as
built the in-burst value is used only where the gap rule withholds a report, and here no frame 0 lacked a gap
estimate, so the corpus never exercised that use. The reading stands beside S6's fired tails for the owner's fallback
decision.
