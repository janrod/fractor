# Product PRD — WS-P, the waveform: a frozen ladder someone else could build

**Status: proposal 2026-10-16 — strategic product PRD for the public alpha; owner gate open; nothing
built by it.** One of seven, one per workstream (owner, 2026-10-16: "one PRD per workstream to
articulate what the product is"). The scope contract they refine is
[`alpha_v0.1_spec.md`](alpha_v0.1_spec.md); the backlog they feed is [`../BACKLOG.md`](../BACKLOG.md).

## 1. The product, in one paragraph

The waveform the alpha ships is a **frozen ladder**: one set of rungs that will not renumber, re-point
or change geometry for the life of the 0.1 line. They run from 3.3 bps at −22.7 dB@4k (rung 18) to
4628.6 bps at +17.9 dB@4k (rung 0), or 6750 bps if the 64-QAM candidate lands. Every rung sits inside
2.8 kHz at −26 dB, and each publishes its floor with its evidence class. The ladder is specified well
enough that someone else could build a compatible modem from the document and test vectors alone.
The user never sees a rung: they see that the link keeps working from a whip at −20 dB to a beam at
+25 dB. Today's ladder is on the [scorecard](ladder_scorecard.md).

## 2. Who it serves, and the promise

| promise to a public-alpha user | how it is measured | today |
|---|---|---|
| the link works on whatever path they have | a selectable rung at every SNR from −22.7 to +17.9 dB@4k with no gap wider than the selector can bridge | met in `sim` / `passband-sim`; 7 selectable rungs at RRL 7 on real HF, 9 counting retired 4 and 7 ([scorecard](ladder_scorecard.md)) |
| the emission is legal | ≤ 2.8 kHz at −26 dB through the PA for **every** waveform family it can key | coherent and two robust rungs measured ([record](../bench_results/a1_emission_through_pa_2026-09-27.md)); rungs 22, 26 and the FTX-1F unmeasured |
| what is published is what flies | each rung's floor is its measured FER ≤ 0.10 crossing on the receiver the station runs | floors are on the bare receiver; the station runs T/2 ([step 5](../bench_results/top_rows_t2_2026-10-15.md)) |
| it will not change under them | the v5 wire freezes `rate_idx`, rung geometry and codes | not frozen; W-v5 open |
| a second implementation is possible | golden vectors per rung (bits → symbols → audio) plus a spec complete enough to re-implement | no vectors; `PROTOCOL.md` is v4 |

## 3. Baseline copied, and the improvement

* **Baseline:** the incumbents' ladders ([`prior_art_phy.md`](prior_art_phy.md) §15): a fixed set of
  levels published once (VARA L1–L11, PACTOR-4 SL1–SL10, MIL-STD-188-110C WF0–WF10). Interoperability
  comes from freezing the set, and the top level is reached by constellation density on one symbol
  rate (110C WF10).
* **Improvement, built and measured:** single-carrier turbo equalization with selection on measured
  station-chain FER, and a robust family below every incumbent's floor. Bandwidth-normalized on AWGN,
  coherent rungs 0–8 and 23–25 sit 3.3–7.0 dB from the Shannon bound, against 7.7–13.3 dB for the
  incumbents' published points. That was computed 2026-10-16 from the chain AWGN rows and
  [`prior_art_phy.md`](prior_art_phy.md) §1.2 / §1.3, and the criteria differ (FER ≤ 0.10 against
  BER 1e-5 or a share of frames delivered).

## 4. Alpha scope

**In:**
* the freeze, with its content decided:
  * the 15 selectable rungs;
  * rung 27 if it passes its path (T-qam, [PRD](prd_top_rung_2026-10-14.md) §7);
  * retired rungs (1, 2, 4, 5, 7) and reserved indices (9–15) dropped in the dense v5 renumbering, as the
    owner set on 2026-10-14;
* the stale 2400 Bd rung names fixed at the renumbering (they carry 1.2× the true rate);
* emission measured through the PA for every family it keys, including 64-QAM's higher PAPR if rung 27 lands;
* floors and rows on the station's T/2 receiver (after C-turn; [T/2 pricing PRD](prd_t2_pricing_2026-10-15.md));
* golden vectors and a v5 specification complete enough to re-implement (roadmap Phase 2,
  [`roadmap_worldwide_standard.md`](roadmap_worldwide_standard.md)).

**Out of the alpha:**
* G1's 30% of Shannon, which [`../ARCHITECTURE.md`](../ARCHITECTURE.md) lists as not needed for the
  alpha; N4 continues, but it does not gate the release;
* the Pi (WS-R) and new waveform families;
* 32-QAM and the r1/3 sibling of rung 22 (P-mid-r13, which waits on the turn price).

## 5. Exit criteria for the public alpha

Each is a yes/no, read against the named evidence:
1. T-qam has landed or been falsified on its fresh landing falsifier (step 7), and the ladder's
   content is written down for W-v5.
2. W-v5 is frozen: the dense renumbering, the corrected names, and one version bump.
3. Every keyable family has been measured ≤ 2.8 kHz at −26 dB through a PA (`RF-bench`), on at
   least the IC-7300. The FTX-1F is either measured or listed as unmeasured.
4. Golden vectors exist for every rung and are asserted by the suite.
5. Every published floor names its receiver and its evidence class.

## 6. Outstanding work (IDs in [`../BACKLOG.md`](../BACKLOG.md))

T-qam (steps 3, 6, 4, 7) · R-eq-22 · W-v5 (with the renumber and rename) · P-emit · P-vec · N4 (not
gating) · P-mid-r13 · L-next.

## 7. Owner decisions this PRD needs

* Confirm that N4 (G1's 30%) does not gate the public alpha.
* Confirm that the freeze happens with or without rung 27, depending on its step-7 falsifier, rather
  than waiting for a second attempt.
* R-eq-22: re-test a rung-22-only fallback on fresh seeds, or leave the fit as shipped.

## 8. Risks

* **64-QAM through real codecs.** It failed on $3 codecs in 2026-08
  ([record](../bench_results/audio_bench_2026-08-20.md)). If T-qam-6 fails on the bench rigs, rung 27
  is out, or it needs the parked `hardware_class` gate.
* **Freezing on simulator rows.** The coherent rungs 0, 3, 6 and 23–25 have no frames on real HF.
  The freeze fixes geometry, not floors, so a floor can still move after it on evidence.
