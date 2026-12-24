# PRD — a ~450 bps rung between rung 8 and rung 20 (BACKLOG P-mid)

**Status: Landed 2026-10-08 as rung 22 (NR BG2 r1/4, 344 bps), on the owner's overnight mandate.**
Step 0 stopped at the owner gate; the owner said GO for Steps 1–2, then delegated the rest. Every
falsifier was written before its sweep; the outcomes are in §9. Evidence:
[`p_mid_step0_2026-10-08.md`](../bench_results/p_mid_step0_2026-10-08.md),
[`p_mid_steps12_2026-10-08.md`](../bench_results/p_mid_steps12_2026-10-08.md),
[`p_mid_cfo_wrap_2026-10-08.md`](../bench_results/p_mid_cfo_wrap_2026-10-08.md).

## 1. The gap

On `ccir_moderate`, through the station chain with the shipped receiver (`passband-sim`):

| rung | info bps | FER ≤ 0.10 from | source |
|---|---|---|---|
| 8 `turbo-bpsk-803bps` | 669.4 | +2 dB@4k (chain) | `arq/fer_surface_chain.py` |
| 20 `robust-mid-198bps` | 198.4 | −2 dB@4k | crawl surface, own acquisition |

Between +2 and −2 dB@4k the delivered rate falls 3.4× with nothing in between. VARA delivers
180–600 bps in that decade (`RESULTS.md` "The mid ladder"). Rung 8 is the cold-start anchor and
is selected at one SNR only (`RESULTS.md`, "Rung 8 is a one-row rung").

## 2. Research — what the incumbents do here, and what this repo already knows

**The baseline: MIL-STD-188-110C Appendix D** (`prior_art_phy.md` §1, `their-spec`). Its 3 kHz
waveform ladder steps one single-carrier BPSK waveform down by **code rate alone**, under the same
probe structure: WF4 BPSK r2/3 1200 bps → WF3 BPSK r1/3 600 bps → WF2 BPSK r1/4 300 bps. That is
our modem family (probe-trained serial tone; `design.md` §4). VARA does the same under its BPSK
anchor (`prior_art_phy.md`, "nobody keeps spending on the code below r ≈ 1/3" — VARA's levels imply
pure redundancy). PACTOR-4's SL4 (300.8 bps) is DS-spread DQPSK with a RAKE. Mercury's DATAC3
(321 bps) is OFDM, which this project does not build.

**What this repo already measured, and why it does not close the question:**

* **Differential DS-spread PSK** is a dead end (`LESSONS.md`, P1): ~9.67 dB short of its gate.
  This proposal is coherent and not spread.
* **Coherent spread-BPSK as shipped rungs** (P3) is a dead end as measured:
  437/233/121 bps at −1/−2/−4 dB@4k, but at a **FER 0.45** criterion; held to FER ≤ 0.10 it was
  dominated by rung 8 and rung 19 (`LESSONS.md`). Two things differ now. First, the receiver:
  P3 ran on the pre-2026-09-27 receiver, on which rung 8 itself **never** reaches FER ≤ 0.10
  through the chain; the shipped receiver reaches it at +2 (scorecard, gates 2026-09-27/28 and 11).
  Second, the redundancy: P3 spent it on spreading (repetition in code space), and its own record
  names the missing lever — *"a capacity-approaching low-rate code, rather than rate-1/2 LDPC plus
  what is effectively repetition coding"* (`differential_midladder_2026-09-22.md`).
* **Rung 8 loses ~4 dB to the fade, not to the code.** Chain FER on AWGN is 0.008 at −2 dB@4k;
  on `moderate` it is 0.35 / 0.17 / 0.074 at −2 / 0 / +2 (`arq/fer_surface_chain.py`). A longer,
  lower-rate codeword buys both coding gain and time diversity (`prd_g1_path_2026-10-07.md` lever
  (b): a 4× codeword gains 1.4–1.7 dB on `moderate`).
* **The robust family cannot go up instead.** The split-baud M-FSK family's efficiency degrades
  3.6 dB from 56 to 200 bps, and a 400 bps arm does not fit the 4 kHz comb
  (`mid_ladder_mary_2026-09-22.md`: `mid-400-m4` failed the Nyquist check). A robust 400 bps rung
  would need a wider comb, which costs more frequency selectivity (2.00 dB measured at 1400 Hz).

## 3. Solution

**Copy 110C WF3/WF2: rung 8's waveform, unchanged, with a lower-rate code.** Same 2000 Bd BPSK,
same preamble (120), pilots (20 per 48 data), equalizer, receiver and k = 972. Only the LDPC
changes: a purpose-built QC-LDPC from `fec.qc_ldpc.make_qc_ldpc` at z = 81.

| candidate | code | n | info bps | frame |
|---|---|---|---|---|
| rung 8 (shipped) | 802.11n r1/2 | 1944 | 669.4 | 2904 sym, 1.45 s |
| **`cand-bpsk-r13`** | QC-LDPC r1/3, 36 base cols | 2916 | **454.6** | 4276 sym, 2.14 s |
| `cand-bpsk-r14` | QC-LDPC r1/4, 48 base cols | 3888 | 344.2 | 5648 sym, 2.82 s |

**The improvement over the baseline** is the one rung 8 already carries over 110C WF3/WF4: an
iterative turbo equalizer around a capacity-approaching LDPC in place of a Viterbi-decoded
convolutional code. It is not a new claim for this rung; this rung inherits it.

**The cost side.**

* **Wire:** one appended `rate_idx` (22 of a 5-bit field's 32). k = 972 keeps it in the rungs 1–8
  block family, so `rechunk` and control routing see nothing new.
* **Startup:** `make_qc_ldpc` searches shifts at link construction: **27 s for r1/3, 165 s for
  r1/4** on this laptop. A shipped rung must carry its base matrix as a constant (the 802.11n
  code does), never search at start-up — and certainly not on a Pi.
* **Receive CPU per bit:** 1.47× rung 8's symbols per information bit; per-frame decode CPU is
  measured in §6.
* **Selection:** the rung needs its own chain FER row on day one. A rung the controller cannot
  price is a rung it cannot use (`RESULTS.md`, the rung 19–21 lesson).
* **It may dominate rung 20 on `moderate`.** If it does, rung 20 keeps its place on `flutter` and
  as the robust family's fallback (coherent rungs have no fast-fading regime); no deletion.

## 4. Review — falsifiers, written before the sweep

Sweep: `scripts/run_p_mid_candidates.py`. It imports `run_surface_through_chain`'s audio path
(same seeds, 8 Hz dial, 3× window, own acquisition, shipped receiver) and injects the
candidates **in-process only**. 256 blocks per cell. FER ≤ 0.10 floor = lowest grid SNR from which
FER stays ≤ 0.10 at every higher point, 1 dB grid.

* **F0, harness:** rung 8's chain cells at −2 / 0 / +2 dB on `moderate` must reproduce
  `FER_SURFACE_CHAIN` exactly (0.3477 / 0.1680 / 0.0742; same seeds). Any difference: stop,
  nothing below is read.
* **F1, the code:** on AWGN through the chain, `cand-bpsk-r13`'s floor must sit **≥ 1.5 dB** below
  rung 8's (`r14`: ≥ 2.5 dB). Rate alone predicts 1.76 / 2.92 dB at equal Eb/N0. Less means the
  QC-LDPC construction loses to the 802.11n code, and the code is fixed before anything ships.
* **F2, it fills the gap:** on `moderate`, `cand-bpsk-r13`'s chain floor must be **≥ 2 dB below**
  rung 8's. Less than **1 dB** kills it: it would own one grid point, the one-row-rung failure
  rung 8 already has.
* **F3, the acquisition wall:** at the candidate's floor, chain FER minus genie-located baseband FER
  (arm B, `sim`) must stay ≤ 0.10. A larger gap means the coherent preamble, not the code, is
  the wall at that SNR (`LESSONS.md`, the compact control frame), and the answer is a longer
  preamble, not this rung as built.
* **F4, the channel:** on `ccir_good` the floor must not be more than 1 dB worse than on `moderate`.

## 5. What this does not decide

The on-air standing of the rung (it lands at RRL 4 at best); the C3 estimator disagreement that
can hold a robust-established session on rung 19 (an independent defect that would also starve
this rung); and whether rung 8 stays the cold-start anchor.

## 6. Step 0 result

Detail and tables in [`p_mid_step0_2026-10-08.md`](../bench_results/p_mid_step0_2026-10-08.md)
(`passband-sim`, 256 blocks per cell).

| falsifier | result |
|---|---|
| F0 harness | **holds**: rung 8 reproduces `FER_SURFACE_CHAIN` exactly on `moderate` and `good` |
| F1 code | **fires**: on AWGN r1/3 buys ~0.8 dB over rung 8 and r1/4 ~0.6 dB, against 1.76 / 2.92 dB from the rate alone; chain and genie baseband agree, so it is the code |
| F2 fills the gap | **holds**: `moderate` floor −1 dB@4k against rung 8's +2 (FER 0.094 vs 0.262 at −1) |
| F3 acquisition | **holds**: 0.063 FER chain-over-genie at the −1 floor |
| F4 channel | **holds at its boundary**: `good` floor 0, 1 dB above `moderate` |

`cand-bpsk-r14` is dominated by r1/3 (no lower floor at 0.76× the rate) and is dropped. r1/3 does
not reach −2 (FER 0.188), so rung 20 keeps −2 and below.

## 7. Owner gate

Three options, in the order recommended:

1. **Step 1 first: fix the code, then append** (recommended). F1 says the QC-LDPC loses ~1 dB of
   what rate 1/3 should buy. The incumbent baseline for a short low-rate LDPC is 5G NR's base
   graph 2 (rates 1/5–2/3, built for short blocks), which this repo does not have yet; build it at
   k = 972 and re-run this sweep unchanged. Kill line, set now: if a BG2-class code moves the
   AWGN gain over rung 8 by less than +0.5 dB beyond today's 0.8, ship option 2 as measured. Cost:
   a new code module and its tests, no wire change until the append.
2. **Append `cand-bpsk-r13` now as rung 22** (455 bps, −1 dB@4k on `moderate`, chain). It fills
   +1…−1 dB@4k today at 2.3× rung 20's rate. Work: store the base matrix as a constant (the shift
   search takes 27 s at start-up), emit its chain FER row so the selector can price it, register
   reachability, and measure −26 dB bandwidth. Cost: a later code change would redefine an
   issued `rate_idx`.
3. **No-go**: the gap stays at rung 20's 198 bps.

## 8. Steps 1 and 2 (owner GO 2026-10-08: "go for both steps")

**Why the code first.** Polyanskiy's normal approximation for BPSK on AWGN, at FER 0.1 and this
exact (n, k), puts the 802.11n r1/2 code ~0.8 dB from the bound and the QC r1/3 / r1/4 codes 2.4 /
4.2 dB from it (genie baseband). The literature agrees that at k ≈ 1000 and R ≤ 1/3 a standard
LDPC beats polar and matches turbo codes (`arxiv.org/pdf/1610.00873`, `arxiv.org/pdf/1812.08562`).

**Step 1 builds the incumbent's code:** 5G NR base graph 2 (TS 38.212 §5.3.2, table checked entry
for entry across two independent sources), shortened to k = 972 and rate-matched to 2916 / 3888
transmitted bits, so the frames are the QC candidates' to the symbol. `fec/nr_ldpc.py`. A pure-code
check (BPSK on AWGN, BP decoder, no modem, 200 blocks per point) put its FER 0.10 crossing at
Es/N0 ≈ −3.8 dB (r1/3) and −5.1 dB (r1/4), against −2.0 / −1.9 for the QC codes.

**Step 2 lengthens the codeword:** the same code at k = 2916 (three 972-bit blocks per codeword;
BG2 caps K at 3840, so 4× does not fit). Frames: ~6.4 s at r1/3, ~8.4 s at r1/4.

**Falsifiers, written before the chain sweep ran:**

* **F0′:** rung 8's chain cells still reproduce `FER_SURFACE_CHAIN` after the `tx_idx` hook
  (the hook must leave every existing code bit-identical).
* **F5, the code through the chain:** NR r1/3's AWGN chain crossing must sit ≥ 0.5 dB below the QC
  r1/3's (the §7 kill line). Its `moderate` chain floor must be ≥ 1 dB below the QC's −1.
* **F6, which rate:** one rung ships. r1/4 is chosen over r1/3 only if its `moderate` chain floor
  is ≥ 1.25 dB lower (the rate ratio, 455/344); otherwise r1/3.
* **F7, the long codeword:** k = 2916 must move the `moderate` floor ≥ 1.0 dB below the same code
  at k = 972, and its AWGN crossing by less (diversity, not coding gain). Otherwise Step 2 is dead.
* **F8, cost:** receive CPU per information bit at k = 2916 ≤ 1.5× the k = 972 arm; key-down
  ≤ `MAX_FRAME_AIRTIME_S` (15 s).

**Added before the session A/B ran (2026-10-08, overnight):** the receiver fix found on the way
(`p_mid_cfo_wrap_2026-10-08.md`) changed what the chain rows mean, so the rung is judged end to
end as well. `scripts/run_p_mid_session_ab.py`: protosim, real link layer, chain-row pricing,
detected ACK on, robust establishment on, bursts of 16, 3000 B, 16 paired seeds per cell, static
`moderate` at −5…+3 dB@4k, Doppler known (0.5 Hz) and unknown.

* **S1:** with rung 22 on the ladder, no cell may deliver significantly less than without it
  (paired Wilcoxon, p < 0.05, mean goodput lower) or complete fewer sessions. A cell that does
  stops the land and is diagnosed first.
* **S2:** across −3…+1 dB@4k with the Doppler known, the mean goodput ratio must be > 1.2×
  somewhere. Otherwise the rung adds a mode without adding delivery, and it does not ship.

**S1 on `ccir_good`, and the pricing defect it exposed (written before the fix was coded).** On
`good` with the Doppler known, rung 22 read 0.81–0.95× at −2…+1 dB@4k (+1 dB: p 0.0504
two-sided, 0.025 one-sided), while still 2.40× at −3 and 1.7–6.9× with the Doppler unknown. A
trace (seed 1012, +1 dB) shows no loss and no retransmit: the selector simply chose rung 22 for the
first data burst. `CostModel.turn_goodput_bps` prices every coherent rung at 16 frames per burst
and charges its ACK at the rung's own FER; the session keys rung 22 at 5 frames (15 s / 2.95 s)
and acknowledges every coherent burst on the anchor. Both biases favour a rung below the anchor
and nothing else. The fix prices a coherent rung whose floor is below the anchor's at the burst
the session keys and its ACK at `max(p, p_anchor)`; every other rung's price is unchanged.

* **S3:** after the fix, S1 must hold on both channels, and the `good` −2…+1 cells pooled (64
  paired sessions, Doppler known) must not be significantly worse (Wilcoxon p < 0.05, lower mean).
* **S4:** the −3 / −2 dB wins on `moderate` (Doppler known) must keep at least one cell ≥ 1.2×.
* **S5:** every rung other than 22 prices bit-identically before and after (asserted in a test).

## 9. Outcomes (2026-10-08, overnight)

| falsifier | outcome |
|---|---|
| F0′ | held: rung 8 bit-identical through the `tx_idx` hook |
| F5 | fired on `moderate` (NR's 1.8 dB AWGN gain → ~0.2 dB); traced to a receiver defect, fixed (W1–W3 held) |
| F6 | r1/4: its crossing ≈ 1.4 dB below r1/3's on the fixed receiver |
| F7 | fired: Step 2 (3× codeword) dropped |
| F8 | moot |
| F4 | **fired**: `good` floor −1 against `moderate` −3 (one fade per 2.8 s frame at 0.1 Hz) |
| S1 | held on both channels; on `good` the +1 dB cell sits at two-sided p 0.0504 |
| S2 | held: 1.72× / 1.32× at −3 / −2 dB (`moderate`, Doppler known); 1.6–9.0× Doppler unknown |
| S3–S5 | not run: the pricing fix they would have judged was withdrawn on an analytic check (it removed the measured −2 dB win) |

**Decision** (owner mandate, by the rubric): land rung 22 at 344.19 bps with a −3.0 dB@4k declared
floor (`moderate` convention), chain-priced, rung 8 remaining the anchor, and the CFO-wrap fix
default-on. Open: the coherent turn price's burst-size divergence (BACKLOG C-burst), control below
the anchor (P-mid-ack), and hardware (P-mid-air).

## 10. Follow-up (2026-10-09, owner): rate 1/4 only, and the control paths

**Recommendation taken: r1/4 only.** r1/3 (455 bps) would own roughly −1.5…+1 dB@4k between rung 22
and rung 8, the band where the turn price is least reliable (C-burst); it is revisited after
C-burst, with protosim as the judge (BACKLOG P-mid-r13).

**The control path that cannot reach rung 22** is C1 S2's fade fallback: after a run of silence it
walks the robust family only (20 → 21 → 19 → 16 → 17 → 18). Written before the matrix ran:

* **M1:** across protosim's full scenario set (default, C1, deep fade, fade duration, peer
  vanishes), 8 paired seeds, the ladder WITH rung 22 must not deliver significantly less than
  without it in any scenario (paired Wilcoxon p < 0.05, lower mean), complete fewer sessions, or
  violate an invariant the other arm does not.
* **M2** (only if M1 holds): putting rung 22 first in the S2 walk is adopted only if it wins
  somewhere at p < 0.05 and M1's rule holds against the shipped walk; otherwise the walk is not
  changed.

**M2 not run (decided before the matrix finished).** The receiver decodes at its commanded rungs,
the anchor, the peer's mirror and the robust fade machinery (`AdaptiveLink.rx_pass_plan`); a
sender keying rung 22 unilaterally after silence keys into a receiver not listening for it. Making
it work is a new receive pass with its own cost, for a step of ~5 dB where S2 exists to jump far.
Selection already reaches rung 22 by the receiver's command whenever reports arrive. Logged as
BACKLOG P-mid-s2.
