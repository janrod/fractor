# PRD — an FST4-shaped robust rung (BACKLOG N4, the robust half of G1)

**Status: owner gate 2026-10-12 — option B** (port into existing rungs, no wire change first); B(ii)'s
genie-phase falsifier passed 2026-10-12; FST4's joint detection does not port to the wide-span
payloads, a decision-directed coherent receiver does (prototype, §6), and transfers to real-HF captures (+17% frames as a fallback). §5a built 2026-10-12 (owner go), opt-in: falsifiers 1 and 3 pass, 2 unrun. No rung, default or wire format has changed. Owner direction 2026-10-12: "follow the waveform proposal, the whole shebang from
research".

## 1. Why this exists

G1's robust half is scored against an FST4-shaped arm. Built and measured on 2026-10-12, that arm —
FST4's embedded-sync frame with our (240,100) LDPC, joint detection and OSD — reaches 10.1% of
Shannon on `moderate` key-down and beats every robust rung on that metric (best: rung 19, 9.6%)
([`fst4_arm_grade_2026-10-12.md`](../bench_results/fst4_arm_grade_2026-10-12.md)). The question here is
whether Fractor should fly such a waveform.

## 2. Research — what the incumbents do and what this repo knows

* **FST4/FST4W** (WSJT-X; QEX 2020): 160 symbols, 40 sync in five embedded 8-symbol arrays (sync
  energy 0.25), 4-GFSK at 1/T, a (240,101) LDPC with a 24-bit CRC, BP + OSD, multi-symbol block
  detection; timing from a shared clock (±1 s), sync spent only on refinement (`prior_art_phy.md`
  §1.1, §7.1, §11). Q65 and FT8 share the pattern (Costas sync through the frame, short LDPC, OSD).
* **This repo:** the robust rungs acquire blind on a front-loaded split-baud preamble (L48–L384,
  2–16 s), carry a K = 9 r1/3 convolutional payload (k = 96 control rungs 16–18, k = 972 data rungs
  19–21), and detect single symbols non-coherently. P9 found FST4's code no better than ours at k ≈ 100
  (its F4 fired); P11 measured per-rung preamble sizing; `prior_art_phy.md` §11 found our sync
  overhead at the incumbents' level on rung 19 (32% vs FST4's 25%) but not on rungs 20/21.
* **Step 0, run 2026-10-12** ([record](../bench_results/fst4_blind_2026-10-12.md)): the arm keeps its
  advantage under blind acquisition (0.33 dB cost, 0 false decodes in 64 noise windows). On energy per
  bit, though, **rung 19 already beats it (9.02 vs 9.29 dB Eb/N0)**; the arm's G1 lead is partly its
  15 Hz bandwidth. It does beat the deep control rungs: rung 18 by 0.8 dB, rung 17 by 1.3 dB, and
  reaches 1.35 dB deeper than rung 18 at 12% less rate. Rungs 20/21 lose mostly to preamble overhead.

## 3. Options

| | what | baseline copied | gain (measured / hypothesis) | cost |
|---|---|---|---|---|
| A | **An FST4-shaped deep control rung** in place of rung 18 (and an FST4-30 shape for rung 17): embedded sync, 4-GFSK, joint detection, OSD, our 96-bit frame | FST4 | measured: −24.05 vs −22.7 dB floor, Eb/N0 −0.8 dB vs rung 18; occupies 15 Hz instead of 643 | **wire change** (new `rate_idx`, new waveform; W-frz); a new embedded-sync detector in continuous receive and the crawl-detector path; robust establishment and control (CONNECT rides 18/17) re-pointed; OSD's false-decode risk on our CRC-16 frame unmeasured |
| B | **Port the components into the existing rungs, no wire change first**: (i) P11's shorter preambles on 19/20/21 (staged, sky A/B); (ii) joint multi-symbol detection on the M-FSK payloads (receiver-only, `prior_art_phy.md` §7.1) | FST4's detector; P11 | (i) measured in sim: rung 20 13.3 → 7.2 s key-down at no paired payload cost; (ii) hypothesis 1.2–2.5 dB, its genie-phase falsifier scoped | (i) a preamble-length change is a waveform change for the receiver set (P11's gate); (ii) receiver CPU (metric stage 8–32×) |
| C | **Restate G1's robust yardstick**: score on Eb/N0 at FER ≤ 0.10 (or % C in a common reference band) instead of % C in the rung's own band | — | removes the narrowband bias the table shows | a target restatement (owner) |

## 4. Recommendation

**B, then decide A on its numbers; and C.** B buys most of what the arm shows (rungs 20/21's loss is
preamble; rung 19 is already the arm's equal on energy per bit) without a wire change. A is a real
but narrow gain (0.8–1.3 dB on the control rungs) at the highest integration cost in the robust
stack; revisit it after B and after the wire freeze (W-frz) decides whether a v5 bundle is coming.
C makes G1 measure what it means.

## 5. Falsifiers, written before any run

* **B(ii) joint detection:** the genie-phase arm on rungs 19/21 (`prd_g1_path_2026-10-07.md` §4(c))
  must move the `moderate` floor ≥ 1.0 dB, else joint detection cannot deliver its predicted 1.2 dB
  and B(ii) closes.
* **A, if chosen:** the FST4-shaped control rung, with our CRC-16 frame and OSD, must show a
  false-decode rate ≤ 1e-4 per noise window over ≥ 10 000 windows, reach FER ≤ 0.10 ≥ 1.0 dB below
  rung 18 under blind acquisition, and not slow robust establishment in protosim (CONNECT
  time-to-establish ≤ 1.1× today at −15/−18/−20 dB); any miss and it stays an instrument.

## 5a. B(ii) build proposal: a decision-directed fallback in the robust receiver (built 2026-10-12, opt-in)

* **Baseline copied:** coded M-ary orthogonal modulation decoded iteratively, from the "De-modulation
  of MOK" patent family (`prior_art_phy.md` §7.1). The loop is non-coherent decode → channel from
  decisions → coherent re-demodulation. The station's own shape is copied too:
  `RungLink._receive_robust_retiming`, a second decode only when the first fails its frame CRC.
* **Improvement:** the channel is fitted across the tone set as a few delay taps over a sliding
  window, the coherent family's DD fit applied to a tone comb. That is what makes it work where
  FST4's block sum fails (§6).
* **Shape:** shipped decode, then the timing retry, then up to 3 DD passes. Each is accepted only on
  a valid frame CRC. A frame an earlier stage decodes is returned untouched, so it cannot lose one.
  No wire change; receiver-only.
* **Cost side:**
  * CPU: +0.5–0.8× of a robust decode, on failed windows only.
  * Continuous receive: the crawl burst detector's false detections each pay it once.
  * The ladder's robust floors are measured crossings, so they move once it ships. Re-measuring
    them is a programme-B step and changes selection.
  * The Pi budget (G4) gets heavier on failed windows.
* **Falsifiers, written 2026-10-12 before the build:**
  1. The crawl surface re-measured with the station receiver must put rungs 20/21's floors ≥ 1.0 dB
     deeper on `moderate` (128 seeds).
  2. Robust establishment in protosim must not slow: CONNECT time-to-establish ≤ 1.0× today at
     −15/−18/−20 dB (32 seeds).
  3. Idle continuous receive's CPU must rise ≤ 10% on a noise-only hour (`process_time`, laptop).
  4. The real-HF corpus replay must gain frames
     ([`run_dd_robust_corpus.py`](../../scripts/run_dd_robust_corpus.py)).

  Any miss and it stays a prototype.

## 6. Evidence log

* 2026-10-12: the FST4-shaped arm built and brought toward FST4 grade
  ([`fst4_arm_2026-10-12.md`](../bench_results/fst4_arm_2026-10-12.md),
  [`fst4_arm_grade_2026-10-12.md`](../bench_results/fst4_arm_grade_2026-10-12.md)); Step 0 blind
  acquisition and the Eb/N0 comparison ([`fst4_blind_2026-10-12.md`](../bench_results/fst4_blind_2026-10-12.md)).
* 2026-10-12: B(ii)'s falsifier passed. The coherent ceiling on `moderate` is 1.86 dB (rung 19) and
  3.08 dB (rung 21) below the shipped floors, and genie sync buys nothing. FST4-style block
  detection loses on rungs 19–21: phase-reset tones over a 0.7–1.1 kHz span see a different channel
  phase per tone. A decision-directed coherent receiver (shipped decode → re-encode → 8-tap channel
  fit across tones over 0.3 s → coherent re-detect, 3 passes) gains 0.78 / 2.25 / 2.70 / 2.0 dB on
  rungs 19/21/20/16, holds on `ccir_poor`, and costs 1.5–1.8× receive CPU (laptop). It gains
  nothing on 17/18, where block detection gains 0.2–0.7 dB
  ([`genie_phase_robust_2026-10-12.md`](../bench_results/genie_phase_robust_2026-10-12.md)). Next,
  before any gate: the passband chain and a protosim price (acquisition misses are already in the FER).
* 2026-10-12: real-HF replay of the DD receiver on 578 corpus captures, rungs 16/19/20/21. As a
  fallback it decodes 919 frames against the shipped 786 (+17%; +122 on rung 16). As a drop-in it
  loses 22 (rung 16), so §5a's CRC-arbitrated shape is the only one. Falsifier 4 of §5a passes
  ([`dd_robust_corpus_2026-10-12.md`](../bench_results/dd_robust_corpus_2026-10-12.md)).
* 2026-10-12: §5a built (owner: "Ok, continue"), opt-in as `--robust-dd-retry`. Falsifier 1 fired on
  its first run: rung 20 gained only +0.78 dB because the build ran DD on the re-timed payload. Fixed
  to the measured order, and on the same seeds it passes: +2.12 / +0.81 / +2.83 / +2.66 dB on rungs
  16/19/20/21, 0 paired losses. Falsifier 3 passes (idle CPU +2.6%, laptop). Falsifier 2 is unrun:
  protosim prices robust frames from shipped-receiver surface rows
  ([`dd_retry_2026-10-12.md`](../bench_results/dd_retry_2026-10-12.md)).
* 2026-10-13, written before the run: with the payload 3 ms early against its preamble (as real SSB
  radios deliver it; `robust_payload_timing_2026-10-01.md`), the retry must still move rungs 20/21's
  `moderate` floors ≥ 1.0 dB with 0 paired losses. Its second pass runs on the re-timed payload; if
  that misses, the gain is a property of perfect timing only.
* 2026-10-13, the early-payload check (`EARLY_MS=3`, `moderate`, 128 paired seeds,
  `results/dd_retry_surface/early3ms_2026-10-13.json`): rung 20 −3.24 → −5.98 dB (+2.74), rung 21
  −7.24 → −9.80 (+2.56), 0 paired losses. Passes: the retry's gain survives the timing skew real
  radios add, because its second base is the re-timed payload.
* 2026-10-13, the short control frame (rung 19, k = 96, short preamble; `AdaptiveLink._robust_ctl_link`,
  real KEEPALIVE frames, `moderate`, 128 paired seeds, a scratch instrument; rows
  `results/dd_retry_surface/short_control_2026-10-13.json`): FER ≤ 0.10 crossing −9.43 → −10.76 dB
  (+1.33), FER 0.01–0.14 lower across the transition, 0 paired losses. Robust establishment's control
  path gains too.
* 2026-10-13, end to end in the real-DSP two-station simulator (`arq.wallclock_sim`, robust-only ladder
  20/21/19/16/17/18, robust establishment, `ccir_moderate` + 8 Hz, 3 seeds; a scratch instrument).
  At −8 dB and −11 dB without the retry every session is bit-exact. With it, at −11 dB, seeds 1 and 3
  each recover one rung-19 frame by the retry, so 8 → 6 keydowns and 404 / 420 → 368 s, also
  bit-exact with clean closes.
  It found a harness trap, now fixed: setting `AdaptiveLink.robust_dd_retry` after the links were
  built left the cached links off, so the setter now propagates (the station sets it at
  construction and was unaffected).
