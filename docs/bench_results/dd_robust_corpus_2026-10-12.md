# The decision-directed robust receiver replayed on the real-HF corpus (2026-10-12)

Dated record; not edited after the fact. Evidence class `real-HF`: offline replay of every KiwiSDR
capture of a rung 16/19/20/21 block in `results/active_sounding/`. That is 578 (session, receiver)
captures, 1346 blocks and 2558 frames, 2026-09-19 … 2026-10-10. Harness
`scripts/run_dd_robust_corpus.py`; rows `results/dd_robust_corpus/rows_2026-10-12.json`. It follows
[`genie_phase_robust_2026-10-12.md`](genie_phase_robust_2026-10-12.md) (`sim`) and feeds the build
proposal in [`prd_fst4_robust_rung_2026-10-12.md`](../reference/prd_fst4_robust_rung_2026-10-12.md)
§5a. No session's `decodes.json` was written.

**Arms, paired per block.** Both run today's sounding decoder (`decode_block`: rig passband,
blanking, per-frame window union).
* `shipped`: the decoder as committed.
* `dd`: the same call with `SplitBaudLink.decode_soft` replaced by the shipped decode followed by
  the prototype's 3 DD passes, verbatim from `run_genie_phase_robust.py`.

**Known-good check: passes.** `shipped` reproduces the stored decodes on all 1346 blocks exactly.

**Falsifier, written before the run.**
* As a drop-in decode, `dd` must lose no frame `shipped` finds. Otherwise it may ship only as a
  CRC-arbitrated fallback.
* If it gains no frame, the `sim` gain has not transferred.

**Result: drop-in fails, the fallback transfers.**

| rung | blocks | frames keyed | shipped | dd | gained | lost | shipped ∪ dd |
|---|---|---|---|---|---|---|---|
| 16 | 837 | 1442 | 639 | 739 | 122 | 22 | 761 (+19%) |
| 19 | 217 | 529 | 103 | 109 | 6 | 0 | 109 (+6%) |
| 20 | 264 | 528 | 23 | 27 | 4 | 0 | 27 (+17%) |
| 21 | 28 | 59 | 21 | 22 | 1 | 0 | 22 (+5%) |
| all | 1346 | 2558 | 786 | 897 | 133 | 22 | **919 (+17%)** |

* The gains come from 23 receivers across 52 sessions.
* 4 gained frames (all rung 16) sit in a block beside one with the same rung and payload, the trap
  `corpus_rescore_2026-10-12.md` names. Counted conservatively, the gain is 129 (+16%).
* All 22 losses are rung 16, 20 of them in the October 40 m sky sessions. As a fallback tried only
  after the shipped decode fails, they cannot occur.

**Reading.**
* The `sim` gain transfers to real ionospheric captures.
* It transfers most on rung 16 (`robust-crawl-establish`). In `sim` that rung
  gained 2.0 dB.
* Rungs 19/20/21 decoded few frames in this corpus with either arm (103 / 23 / 21 shipped), so
  their gains are small in absolute terms; why (path, SNR spread) was not analysed.

**Costs this does not measure.**
* In the station, the frame CRC arbitrates each extra decode. Up to 3 more CRC trials per failed
  window raise the false-accept chance by at most 3 × 2⁻¹⁶ per failed window for the 16-bit frame
  CRC (`arq/frame.py` `_CRC_BITS`). That is a bound, not a measurement.
* Idle-receive CPU and the protosim price are the PRD §5a falsifiers still to run.
