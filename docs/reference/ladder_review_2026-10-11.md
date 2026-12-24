# Ladder review against Mercury (2026-10-11)

A review of the shipped ladder for consistency of design, asked by the owner ("I want to make
sure that our engineering is clean and systematic and intentional"), against Mercury
(`Rhizomatica/mercury@mercuryv2` dee652f, 2026-10-10, read from source; GPL-3, a design
reference only) and the incumbents of [`prior_art_phy.md` §15](prior_art_phy.md#15-the-ladder-against-mercury-and-the-incumbents-2026-10-09).
It extends [`prd_engineered_ladder_2026-10-09.md`](prd_engineered_ladder_2026-10-09.md), whose
principle P5 (one code family per region) had no step. Owner gate the same day: "Copy the three
things then do the things you'd do in the order" (`DECISIONS.md`).

## Verdict

The architecture is the incumbent shape (a coherent family over a non-coherent M-FSK family, as
PACTOR-4, Mercury, MIL-STD and VARA all split) and is already more uniform than Mercury's in its
waveform. The accretion is in what was added while chasing G1:

1. **Three LDPC constructions on eight coherent rungs**: 802.11n n = 1944 (rungs 3/6/7/8), the
   custom QC of `fec/qc_ldpc.py` (rung 0 r3/4 n = 1944; rungs 23/24 r1/2 n = 7776), NR base graph 2
   (rung 22). Two constructions and one codeword length before 2026-10-08; three of each after.
2. **Codeword length chosen per rung** by session sweeps, where N4's own results read as one rule
   in seconds (below).
3. **Two numbers per rung**: a hand-entered `snr_floor_db` (rungs 0–8 still the 2400 Bd values,
   up to 4.5 dB from the chain crossing) and two pricing surfaces (genie-timed for rungs 0/3/6/7,
   chain for 8/22/23/24; −0.6 … +0.9 dB apart).
4. **The wire table**: `rate_idx` in append order, rung names carrying 2400 Bd rates, 11 of 25
   indices unselectable, and the floor family's code live for seven rungs nothing selects.
5. **The robust payload in two generations**: rungs 16/17 on the original 120 Hz phase-stepping
   BFSK payload, rungs 18–21 on the 1/T phase-continuous comb; and no rule for robust bandwidth.

## Mercury, fairly

| | Mercury | Fractor | cleaner |
|---|---|---|---|
| widths | six, 200–2100 Hz, narrowing as it descends | coherent one (2648 Hz); robust 612–1634 Hz, no rule | Fractor on top, Mercury at the bottom |
| codes, selectable rungs | 5 matrices for 7 rungs, separate codec2 designs, shared in pairs | 4 constructions for 14 rungs | neither is one family |
| steps (`inferred`) | bottom three 55/58/74 bps; middle 3.5× and 3.2× | 1.4–2.0× per step from 2678 to 56.5 bps | Fractor |
| transmitter | QAM16C2 unclipped (PAPR ≈ 10 dB) beside clipped modes | one natural-peak cap | Fractor |
| dead modes | deleted ("dropped rather than left in the tree as a dead mode") | 11 of 25 indices; floor family live | Mercury |
| number per mode | one switch threshold | declared floor, chain crossing, genie or chain pricing | Mercury |
| data unit | one 24-byte piece under a Reed–Solomon erasure code (the in-session carousel) | the rung's block size, re-cut on every rate change | Mercury |

The three things to copy: delete dead modes, one number per mode, a data unit independent of the
rung. Not to copy: their codes, which are as mixed as ours.

## The codeword-duration observation (hypothesis)

*Superseded the same day: falsified ([`duration_rule_2026-10-11.md`](../bench_results/duration_rule_2026-10-11.md)).
Its rung-3 prediction was already contradicted on `good` by data this review should have read.
Outcomes of every step: [`DECISIONS.md`](../DECISIONS.md) and BACKLOG L-cons.*

| N4 twin | codeword duration | outcome (`sim`, protosim, burst 16, own regime) |
|---|---|---|
| rung 5 → 24, 4× | 0.42 → 1.45 s | 1.10–1.74× faster, none slower |
| rung 4 → 23, 4× | 0.59 → 2.23 s | 1.35–1.98× faster, none slower |
| rung 7, 4× | 0.77 → 3.06 s | 1.10–1.80× at +4…+8 dB; 0.90× at +2 dB with 3 kB |
| rung 4, 8× | 0.59 → 4.45 s | failed |
| rung 8, 4× | 1.45 → 5.81 s | mixed, 0.84× at +4 dB with 20 kB |

MIL-STD-188-110 sizes its interleaver in seconds (0.6 / 4.8 s, `prior_art_phy.md` §11); sizing
the LDPC codeword itself is the improvement. Hypothesis: a target of ≈ 1.5–2.5 s on the
slow-fading classes. Predictions: rungs 3 and 6 gain from 4×; rung 7 wants 2× (1.53 s) rather than
4×; rungs 8 and 22 stay. Falsifier: rung 6's 4× twin slower anywhere in the twins protosim
harness, or rung 7's 2× twin not beating its 4× at +2 dB with 3 kB.

## The order adopted

A. Delete dead modes (the floor family; indices kept reserved until the v5 renumbering).
B. One number per rung: `snr_floor_db` is the measured crossing; every coherent rung chain-priced.
C. A rung-independent data unit (research, PRD, build default-off, measure).
Then: 1 (= B); 2 the NR base-graph-1 instrument; 3 the duration test; 4 the v5 wire package if 2
and 3 pass; 5 rung 17 onto the comb and a robust width rule. Progress and outcomes are recorded
against each step in [`prd_engineered_ladder_2026-10-09.md`](prd_engineered_ladder_2026-10-09.md).
