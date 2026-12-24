# The 2026-11-07 coherent captures through the station's own receiver: +16 frames, none lost (2026-11-08)

Dated record; not edited after the fact. Evidence class `real-HF` (KiwiSDR captures of
[`sky_tests_2026-11-07_20m.md`](sky_tests_2026-11-07_20m.md) re-decoded on the laptop). Tool
`scripts/redecode_coherent_captures.py`, arms `shipped,current,t2_current,t2_12_current`, the six coherent sessions
(S2, S3, S5, S7, S8, S9; 37 captures, 152 attempted blocks, 664 frames). Output `results/redecode_coherent_2026-11-07.json`.

## The gate, and a defect in the tool

The first run failed its gate: the arm that wrote `decodes.json` reproduced 147 of 152 blocks; all 5 misses were
marginal rung-2 blocks the live decode had decoded. Cause: since 2026-10-09/11 `decode_sounding_session.decode_block`
decodes each block in up to four windows (other keyings blanked, then not; the rig's passband, then wideband) and
keeps the union, while the re-decode tool sliced one unblanked window. Every coherent frame of the night was found in
the blanked window. **Fixed** (`decode_windows`): a block whose recorded row names its `window` is decoded through
the same windows in every arm; an older row keeps the single slice. After the fix the gate reads **152/152**, and the
`current` arm reproduces exactly the 62 coherent frames the decode files record.

## The receivers

| arm | receiver | frames decoded / 664 |
|---|---|---|
| `shipped` | the legacy bare rung (before the 2026-09-27/28 gates) | 46 |
| `current` | the bare rung today: symbol-spaced, the rung's shipped taps; **what `decodes.json` and the scorecard count** | 62 |
| **`t2_current`** | **the station's receiver: T/2 at the rung's shipped taps** (`--t2` default since 2026-09-13; taps not overridden since the 2026-09-27 gate) | **78** |
| `t2_12_current` | T/2 at 12 taps, the station's default 2026-09-13…27 only | 56 |

* **The station's receiver against the bare rung:** 16 frames won, 0 lost (exact McNemar p ≈ 3·10⁻⁵). Per rung,
  bare → station: rung 1 4 → 7, rung 2 10 → 13, rung 11 20 → 24, rung 12 5 → 7, rung 13 23 → 27; rung 0 0 → 0.
* **12 taps against the station's shipped taps:** 1 won, 23 lost, again on real HF, as on 2026-09-27
  (`adaptive_alignment_2026-09-27.md`).
* **Readiness under the station's receiver:** rung 1 7 frames, 2 receivers, 2 sessions; rung 12 7 frames, 2
  receivers, 1 session; rungs 2, 11 and 13 as before but with more frames. No level moves: the scorecard counts the
  bare rung by design (it is the chain sim's reference receiver), and whether RRL should count the station's receiver
  instead is the owner's call.

## A correction to an earlier record

[`wsr_real_hf_check_2026-11-06.md`](wsr_real_hf_check_2026-11-06.md) calls the `t2_12_current` arm "the station's
receiver: T/2, 12 taps". It is not: the station has run T/2 at the shipped taps since the 2026-09-27 owner gate, and
the tool's own docstring still named 12 taps (now fixed). Its "net 0 on the station's receiver" therefore holds for
the 12-tap arm only. The station's arm (`t2_current`) is re-checked base against head in a follow-on record.
