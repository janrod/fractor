# PRD — an engineered ladder (BACKLOG L-prd)

**Status: Approved direction (owner 2026-10-09: "I love the sketched ladder, work towards it").
The target in §3 is the adopted goal; each step in §4 that changes what is keyed comes back to the
owner with its measurement for its own gate. Steps 0 and 1 are approved measurements. No ladder,
wire format or default has changed yet beyond rung 1's retirement (owner gate 2026-10-09).** Research:
[`prior_art_phy.md` §15](prior_art_phy.md#15-the-ladder-against-mercury-and-the-incumbents-2026-10-09)
(modes) and [`prior_art_arq.md`](prior_art_arq.md#frame-parameters-against-mercury-2026-10-09)
(frames); the dispersion evidence is
[`coherent_dispersion_sweep_2026-10-09.md`](../bench_results/coherent_dispersion_sweep_2026-10-09.md).

## 1. Goal

The owner's goal (2026-10-09): **the ladder should read as deliberately engineered, not
accreted.** Concretely, it should meet the six principles the best incumbent ladder
(MIL-STD-188-110C App D, the STANAG 4539 class) meets, and stay ahead of Mercury per bit where it
is ahead today (mid and low rates by 2–6 dB Eb/N0, deep band alone).

## 2. Principles and where the ladder stands

| | principle | Fractor today |
|---|---|---|
| P1 | rungs in rate order; names match parameters | no: `rate_idx` is append order (wire, cannot change); names of rungs 0–8 carry 2400 Bd rates |
| P2 | one criterion, named channel classes, every threshold published | no: three floors per rung (declared, scorecard chain column, G1); 2026-10-11 programme B makes the declared floor the measured crossing |
| P3 | regular steps (≈ 3–4 dB per ≈ 2× rate) | no: 0.3 dB (20/22), 0.7 dB (16/19) |
| P4 | every rung Pareto-optimal on one criterion | no: 5/6/7 tied with 2/3/4 within 0.4 dB at 0.77× the rate; 20 dominated by 22; rung 1 retired |
| P5 | one code family per region | no: 802.11n LDPC, custom QC, NR BG2, conv K=9 (step 7, added 2026-10-11) |
| P6 | control separate from data | partial: control rides rung 8 (+1.3 dB) |

## 3. Proposed target (provisional — Step 0 re-measures every number)

One criterion: FER ≤ 0.10 through the station chain, published for `ccir_moderate` and
`ccir_poor` (2 ms / 1 Hz, the class Mercury and MIL-STD quote).

| step | rate bps | floor dB@4k (moderate) | from |
|---|---|---|---|
| T0 | ≈ 6500 | ≈ +21 (hypothesis) | new 32/64-QAM rung (64-QAM measured 6568 bps at +15 on AWGN) |
| T1 | 4629 | +16.5 | rung 0 |
| T2 | 3086 | +12.0 | rung 2 |
| T3 | 2418 | +8.6 | rung 3 |
| T4 | 1653 | +4.9 | rung 4, re-gated (C-disp) |
| T5 | 669 | +1.3 | rung 8 (anchor) |
| T6 | 344 | −3.0 | rung 22 |
| T7 | 99 | −7.2 | rung 21 |
| T8 | 56.5 | −11.2 | rung 19 |
| T9 | ≈ 20 | ≈ −14.5 | new rung (gap) |
| T10 | ≈ 10 | −17.5 | rung 17, re-pointed (it is at 5.3% of Shannon, rung 18 at 10.7%) |
| T11 | 3.3 | −22.7 | rung 18 |
| control | 15.4 | −11.9 | rung 16 as establish / control only |

Retirement candidates by the rung-1 method (selector sweep, rung kept on the wire): 5, 6, 7, 20.
Display names from the parameters; `rate_idx` unchanged.

## 4. Steps, each with its falsifier (written before the run) and its gate

| step | what | falsifier | gate |
|---|---|---|---|
| 0 | ~~Regenerate the coherent chain surface on today's receiver, `ccir_moderate` + `ccir_poor`; score every rung with `run_g1_scoring.py`'s rule; make the scorecard use that rule~~ **done 2026-10-09**: moderate reproduces within ~0.5 dB; `ccir_poor` floors in [`ladder_floors_2026-10-09.md`](../bench_results/ladder_floors_2026-10-09.md); the scorecard's floor column is one criterion | — (a measurement) | none |
| 1 | ~~12 taps vs the ladder's 6, same audio~~ **done 2026-10-09**: the station runs 6 since the 2026-09-27 gate; 12 is worse everywhere and floors rungs 0–3 on `ccir_poor` (it cannot use the pilot runs) — no default to move ([`ladder_floors_2026-10-09.md`](../bench_results/ladder_floors_2026-10-09.md)) | (as written) | — |
| 2 | ~~Retire 5, 6, 7 (after C-disp) and 20 (after a flutter sweep) by the rung-1 sweep~~ **run 2026-10-10: none retires** — 5/6 are the top rungs whenever the Doppler gate locks the calm family out, 7 is picked in every slow case, 20 is the top rung in every fast-fading case ([`cdisp_protosim_2026-10-10.md`](../bench_results/cdisp_protosim_2026-10-10.md)); revisit after C-disp option B | the selector picks the rung anywhere on the grid | done (none) |
| 3 | ~~Pilot geometry sized to the channel memory (PACTOR-4: 32 known symbols per ~207, 16 taps ≈ 9 ms)~~ **falsified 2026-10-09 as specified**: rung 4 stays at 0.18 / 0.21 at +30 dB on 4.2 / 6 ms ([`prd_delay_spread_gate`](prd_delay_spread_gate_2026-10-09.md) §6); the delay floor sits in the equalizer / estimate structure (BACKLOG R-eq) | rung 4's floor on 4.2 / 6 ms two-path stays > 0.10 at +30 dB, or ≥ 1 dB loss on `moderate` | — |
| 4 | Longer codewords at the top (G1 lever b: 4× gains 1.40 / 1.46 dB on rungs 4 / 0) | as N4's PRD | owner (wire) |
| 5 | Step hysteresis (Mercury: +5 dB and 2 clean ACKs; Fractor 1 dB) and payload per frame scaling with rate | protosim session completion worse | owner |
| 6 | New rungs T0 and T9, re-pointed T10. **T10 done 2026-10-11**: rung 17 on the comb, 16-FSK R1, 10.26 bps, FER 0.047 at −17.5 dB ([record](../bench_results/rung17_repoint_2026-10-11.md)) | as each rung's own PRD | owner (wire) |
| 7 | ~~**One code family (P5)**~~ **fired 2026-10-11**: NR +0.19 … +1.53 dB worse on every rung, CPU to 1.29× ([record](../bench_results/nr_family_chain_2026-10-11.md)); the decoder schedule (layered vs flooding) is the untested suspect. Proposed 2026-10-11 by the [ladder review](ladder_review_2026-10-11.md): every coherent rung on 5G NR LDPC, base graph by TS 38.212 §7.2.2 (`fec.nr_ldpc.make_nr_code`), replacing 802.11n, the custom QC and the separate BG2 path | NR crossing > 0.2 dB worse than the shipped code on any rung's own regime, or receive CPU > 1.2× (`scripts/run_nr_family_chain.py`) | owner (wire; GO 2026-10-11 conditional on the falsifier) |
| 8 | ~~**Codeword length as a rule in seconds**~~ **falsified 2026-10-11**: no window at the FER level on `moderate`, no gain on `good` ([record](../bench_results/duration_rule_2026-10-11.md)). Proposed 2026-10-11: N4's twins read as one window (wins at 1.3–2.3 s of codeword, mixed at 3 s, losses at 4.5–6 s); MIL-STD sizes its interleaver in seconds | rung 6's 4× twin slower anywhere in the twins protosim harness, or rung 7's 2× twin not beating its 4× at +2 dB with 3 kB | owner (wire, with step 7) |

## 5. Costs

Steps 3, 4 and 6 change what is keyed (a new frame geometry under existing or new `rate_idx`);
steps 2 and 5 are selection-only. Nothing here touches the robust family's geometry except T9/T10.
