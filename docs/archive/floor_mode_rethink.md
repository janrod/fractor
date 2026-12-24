# Floor-mode rethink — a hybrid PHY, non-coherent at the deep-SNR floor

This memo banks the hardest learning of the project and acts on it. It records
*why* the coherent single-carrier turbo PHY cannot reach −20 dB @ 4 kHz through
fast fading, and the architecture change that does.

## The learning (from docs/archive/fast_fading_analysis.md)

The coherent turbo core is validated and strong: it reaches PACTOR-4's −20 dB @
4 kHz floor on **stable/slow paths** (the regime PACTOR-4 quotes its figure in),
and resolves 8.8 ms delay spread. But on **fast fading** (10 Hz flutter) at deep
SNR it hits a wall we chased to the bottom:

- Detection is fine (genie CSI decodes to −20 dB even on flutter).
- Estimation is fine *given correct symbols* (data-aided decodes to −18 dB at
  R=64, extrapolating to −20 at R=128).
- **The CSI bootstrap is the wall.** The live decision-directed loop stalls at
  ~−6 to −7 dB, because every way to decode the first symbols needs a channel
  estimate over the 8.8 ms ISI, and pilot-only CSI is a razor's width too poor
  (relerr ≈ 0.87 vs the ≈ 0.81 needed). There is *no coherent foothold*: spreading,
  repetition, differential, and every seeding trick are defeated by the delay
  spread. See fast_fading_analysis.md §§6–9 for the full autopsy.

The right reading of that wall: **insisting on a coherent, wideband waveform at
the floor is the mistake.** That is not how deep-SNR HF is actually done.

## The rethink — non-coherent narrowband at the floor

Every real weak-signal HF mode reaches deep SNR with **non-coherent narrowband
M-FSK**: WSPR at −28 dB, JT65 at −24 dB, FT8 at −21 dB (all in a 2.5 kHz
reference). FSK is **energy detection per tone** — it needs **no channel
estimate**. The fading just scales tone energy; the delay spread just colours the
tone. Neither breaks non-coherent detection, so the CSI-bootstrap wall simply
does not exist for it.

So the project's PHY should be a **hybrid / speed-tiered** design, which is also
how PACTOR and the MIL-STD serial-tone family are structured:

- **Mid-rate & high-rate modes:** the validated coherent single-carrier turbo PHY
  (`modem/turbo_link.py`, `modem/otalink.py`). Its strength is throughput on
  good-to-moderate channels and −20 dB on *stable* paths.
- **Deep-SNR floor mode:** a **non-coherent narrowband FSK** waveform
  (`modem/fsk_floor.py`), matched to how deep-SNR HF is actually done — the mode
  you drop to when the coherent loop can no longer hold the link.

The turbo core is not wasted or wrong; it is the wrong tool *specifically at the
fast-fading floor*, and now it has a partner that owns that corner.

## Validation (`scripts/run_floor_mode_validation.py`)

A first-cut non-coherent BFSK (baud ≈ 12, tones spaced 400 Hz — wider than the
≈ 114 Hz multipath coherence bandwidth for 8.8 ms, so a fade null cannot take out
both tones: frequency diversity), demodulated by square-law energy detection into
per-bit LLRs for the project's existing 802.11n rate-1/2 LDPC. Message-BER floor
(BER 0 down to), 8.8 ms 2-ray:

| channel | coherent turbo (live) | **non-coherent FSK floor** |
|---|---|---|
| stable 0.1 Hz | −20 dB (R=128) | ≈ −18 dB |
| **10 Hz flutter** | **≈ −6 to −7 dB** | **≈ −16 to −17 dB** |
| AWGN | — | ≈ −20 dB |

Two decisive facts about the plain-BFSK first cut: on flutter it reached
≈ −16/−17 dB (≈ 10 dB deeper than the coherent turbo's −6/−7 dB — the bootstrap
wall is gone), and flutter stopped being special (stable and flutter within a
couple dB, where the coherent loop lost ~13 dB to flutter). The non-coherent
floor's limit is *AWGN sensitivity + a small fading penalty*, not a coherence
wall.

## Reaching −20 dB on flutter — done (repetition/time diversity)

The step from −16/−17 to −20 was standard weak-signal engineering, and the
cheapest lever did it. On flutter the symbol must stay under the ~100 ms fading
coherence time, so baud is pinned near 12 (M-ary FSK at fixed baud *hurts* — it
packs more bits into the same symbol energy, costing Eb, with no room to lower
baud). The flutter channel then behaves as **fully-interleaved Rayleigh**: its
floor ≈ AWGN floor + a fixed fading penalty. So the move is to lower the *AWGN*
floor at fixed baud by lowering the effective code rate — **interleaved
repetition**: send each coded bit R times, scattered across the whole burst (time
diversity over independent fades), and combine the copies' LLRs.

`scripts/run_floor_mode_validation.py --repeat 4` (baud 12, ~1.5 info bps — a
WSPR-class floor rate), 8.8 ms 2-ray, message-BER (BER 0 down to):

| channel | R=1 | R=2 | **R=4 (~1.5 bps)** |
|---|---|---|---|
| AWGN | −20 dB | −23 dB | ~−24 dB |
| stable 0.1 Hz | −18 dB | −20/−21 dB | ~−22 dB |
| **10 Hz flutter** | −16/−17 dB | −18/−19 dB | **−21 dB (FER 0)** |

**Rigorously verified (40-frame FER, not single-frame BER — the review's audit
note):** at R=4 on 10 Hz flutter over 8.8 ms delay, the floor mode gives **FER 0/40
at both −20 and −21 dB @ 4 kHz**, and −22 dB is the ragged edge (FER 8/40 = 0.20).
So the **verified flutter floor is −21 dB, and −20 dB is reached with ~1 dB of
margin** — landing exactly on the review's ideal-plus-implementation prediction of
−21.5 dB. (An earlier coarse pass reported "BER 0 at −22"; that was single-frame
luck at the threshold, corrected here.) Sanity: at −20 dB / 1.5 bps that is Eb/N0
≈ +14 dB, above the non-coherent-Rayleigh threshold with R=4 diversity, and
conservative versus WSPR (−28 dB with 4-FSK + a K=32 code) — headroom remains.

## Honest bottom line

- **−20 dB @ 4 kHz is reached on 10 Hz flutter** (verified FER 0/40 at −20 and
  −21 dB; floor −21 dB) by the non-coherent FSK floor mode with R=4 repetition —
  the monkey's headline target, on the hard fading channel, live and no-genie.
- It is also reached on stable/AWGN (deeper still, ≤ −22/−24 dB), and the coherent
  turbo core independently holds −20 dB on stable paths at much higher throughput.
- The architecture is **hybrid**: coherent single-carrier turbo for mid/high rate,
  non-coherent narrowband FSK for the −20 dB floor. Headroom remains (4-FSK, a
  weak-signal-grade code, a proper non-coherent soft LLR) to go deeper still.

That is the monkey's resolution: not a better estimator and not the bootstrap — a
*different waveform for the floor*, plus the diversity that fading always demands.

## Review (independent, Fable) — the result is sound, with two corrections

An independent information-theoretic review (Monte-Carlo MI thresholds for
non-coherent FSK with exact Rayleigh/AWGN LLRs) **retro-predicts all five measured
floors to within ~0.5 dB** — nothing is broken, and the −20/flutter result is real
with margin. It also corrected the *explanation* in two places, which matter for
the next steps:

- **Why R=4 was necessary (not optional).** At r=1/2, baud 12, the *ideal* MI
  floor on flutter is −19.4 dB — so my original rate-1/2 config was
  **information-theoretically incapable** of −20 dB on flutter, the cleanest
  explanation of where the plain BFSK stuck. Repetition to eff-rate 1/8 (R=4)
  moves the ideal floor to ≈ −21.5 dB, giving the −20 dB result ~1.5 dB of margin.
  Budget: measured = ideal MI floor + Doppler smear (−1.76 dB at baud 12) + code
  gap (~1.5 dB, min-sum + finite length). Every measured point lands on that sum.
- **Two mis-attributions, corrected.** (1) The 400 Hz tone spacing gives **~0 dB**
  diversity on flutter — in energy detection the wrong bin is noise-only, so wide
  spacing helps nothing per bit; the deep-floor diversity comes from
  coding+interleaving across fades (free on 10 Hz flutter, which time-decorrelates
  the symbols). (2) The stable floor being *worse* than AWGN (−18 vs −20) is **not**
  a Rayleigh penalty — the static 2-ray channel is a non-ergodic *outage* channel
  (tone gains frozen for the whole frame); per-symbol **frequency hopping** (steps
  > the ~114 Hz coherence BW) converts it to the ergodic curve and should pull
  stable down toward the flutter floor. Also: the square-law LLR is **already
  essentially optimal** on Rayleigh (≤ 0.08 dB from the true ln-I0 LLR, and moot
  under scale-invariant min-sum) — not a lever.

### −20 dB at higher throughput — the M-ary + sum-product build

Acting on the review's plan, two levers were built and measured, and they push
−20 dB on flutter up to higher throughput:

- **8-FSK BICM** (`NoncoherentFSK(m=8)`, max-log per-bit LLRs), done at *fixed*
  info rate by lowering the code rate — the correct comparison the earlier
  confounded M-ary test missed. ~+1.5 dB over BFSK at fixed bps in-sim (short of
  the ~2.5 dB ideal — the max-log BICM loss + the r=1/2+repetition penalty).
- **Exact sum-product decoding** (`BPDecoder(method="sumproduct")`) — ~0.5–1 dB
  over normalized min-sum near threshold (verified: BER 2.55e-2 vs 3.93e-2 at
  Eb/N0 = 1 dB).

The **flutter floor vs throughput** (definitive FER, 60 frames), 8-FSK /
sum-product, versus the 1.5 bps BFSK floor mode:

| info rate | config | −19 dB flutter | −20 dB flutter | −21 dB flutter |
|---|---|---|---|---|
| ~1.5 bps | BFSK, R=4 | FER 0 | **FER 0/40** | FER 0/40 |
| **~3 bps** | **8-FSK, baud 12, R=6** | **FER 0/60** | **FER 0/60** | FER 0.57 |
| ~3 bps | 8-FSK, baud 24, R=12 | FER 1.7 % | FER 3.3 % | cliff (1.0) |
| ~6 bps | 8-FSK, R=6 | — | fails | — |

Two honest reads. At **1.5 bps** the floor is **rock-solid to −21 dB** (FER 0/40).
At **3 bps — double the rate — −20 dB is now reached *error-free*** (FER 0/60 at
both −19 and −20, a partial link at −21 at FER 0.57, cliff by −22). This closes the
"last ~1 dB" the earlier 3 bps config left open, and it came from a **baud /
repetition rebalance, not a new code**: at fixed info rate, moving from baud 24 /
R=12 to **baud 12 / R=6** trades away Doppler-smear headroom (worse at baud 12) for
per-symbol processing gain (2× the dwell energy), and on this operating point the
processing gain wins by ~1 dB — the earlier "baud ≈ 24 is smear-optimal" reasoning
over-weighted the smear. The paired 60-frame run is decisive: baud 12 / R=6 gives
FER 0/60 at −20 where baud 24 / R=12 gives 2/60, and degrades *gracefully* at −21
(0.57) where baud 24 cliffs (1.0). `scripts/run_floor_mode_validation.py` now
defaults to baud 12 for the 3 bps mode.

**A true low-rate code (repeat-accumulate) was built and tested — and it does *not*
help the fading floor.** The hypothesis was that replacing r=1/2 LDPC + repetition
with a genuine low-rate code would buy the ~1 dB the review estimates. A clean
regular-RA turbo code was built (repeat → interleave → accumulate, decoded by an
**accumulator-BCJR ↔ repetition-SISO** turbo loop; the earlier "decodes at chance"
prototype was an *integration* bug, not the accumulator SISO — the BCJR is correct,
its extrinsic matches hard-differencing exactly). On **AWGN** it does win, by
~0.4 dB at rate 1/12 (error-free at Eb/N0 ≈ 1.0–1.2 dB vs ≈ 1.5 dB for LDPC-1/2 +
R=6). But on **10 Hz flutter at 3 bps it is a wash-to-worse**: paired 30-frame FER,
RA ties LDPC+rep at −20 (both 0/30) and is **markedly worse at −21** (RA 1.0 vs
LDPC+rep 0.30). The fading floor is an outage regime that rewards a **graceful
waterfall tail**; RA's sharper threshold gives no tail, so its AWGN coding gain does
not carry to the flutter cliff. The RA code is therefore *not* integrated — the
3 bps error-free floor came from the config rebalance instead. Frequency hopping
helps only the *stable* channel (a non-ergodic outage effect, ~0 dB on flutter).
Reaching 6 bps at −20 remains open, and is now a modulation/rate question (more
tones, or accepting an ARQ-grade FER), not a decoder-gain question.

### Throughput ladder — the floor mode is rate-adaptive, ~1.5 bps per dB

Chasing "6 bps at −20" turned up the more useful picture: the floor mode is not a
single point but a **rate-adaptive family**. Trading FSK order M against code rate
(repetition R) slides the error-free floor smoothly in SNR. Measured on 10 Hz
flutter / 8.8 ms delay (30-frame FER, `scripts/run_floor_throughput_ladder.py`):

| SNR@4kHz | max **error-free** info rate | config |
|---|---|---|
| −18 dB | **6.0 bps** | 16-FSK, R=4 |
| −19 dB | **~4.5–4.8 bps** | 8/16-FSK, R=4/5 |
| −20 dB | **3.0 bps** | 8-FSK, R=6 |
| −21 dB | **1.5 bps** | BFSK, R=4 |

≈ **1.5 bps per dB** near the floor. This is the floor-mode analogue of PACTOR-4's
speed levels and directly sets the rate-control table for the eventual mode
controller: read the SNR, pick the highest rung that closes. Each rung has a sharp
cliff ~1 dB below its error-free floor (e.g. 6 bps: 0/30 at −18, 0.53 at −19), so a
few-percent-FER ARQ operating point sits ~0.5 dB below the error-free entry.

Two levers were needed to characterise the high-rate rungs, and one bound them:

- **Higher-order M-FSK** (the intended lever): more tones give more coded bits/symbol
  *and* room for more repetition at fixed rate. It works up to **16-FSK**, then
  reverses — **32- and 64-FSK are *worse*** at 6 bps. Two causes: (1) the max-log
  BICM per-bit LLR subtracts a `max` over ~M/2 *noise-only* tone bins whose expected
  value grows with M (a real non-coherent-FSK penalty), and (2) fitting many tones in
  the SSB channel forces the spacing down until the tone bank spans more than the
  ~114 Hz multipath coherence bandwidth. 16-FSK is the sweet spot for the 6 bps rung.
- **Full-log (log-sum-exp) BICM** (`demodulate_llr(..., soft="full")`) — the exact
  non-coherent soft metric, replacing the `max` with a log-sum-exp over each label
  subset. This removes the max-over-noise-bins penalty and is the correct choice for
  M ≥ 16 (at M = 8 it is within noise of max-log). It is a real but small lever
  (~0.5 dB at high M) — enough to make the ladder clean, not enough to reach 6 bps at
  −20. The square-law-energy → log-sum-exp metric is what the deep-SNR literature uses.

**Bound:** 6 bps at −20 dB is *not* reachable with this architecture (M-FSK + LDPC-1/2
+ repetition), confirmed across M ∈ {8,16,32,64} and both demods. Getting there would
need a fundamentally stronger code (and the RA experiment above shows a sharper-
waterfall code makes the *outage* floor worse, not better). The honest deliverable is
the ladder: **at −20 dB you get 3 bps error-free; every dB of headroom above −20 buys
~1.5 bps more, up to 6 bps at −18 dB.**

### Below −20 dB — beating PACTOR-4 at fractional bit rates

The ladder runs the other way too. PACTOR-4 quotes its floor at −20 dB; the project's
brief is to *match or beat* it. Trading rate **down** below 1.5 bps — more interleaved
repetition = more time diversity over independent flutter fades — walks the error-free
floor well past −20 dB into JT65/WSPR territory. Measured (flutter 10 Hz / 8.8 ms,
full-log BFSK, `scripts/run_deep_floor.py`):

| info rate | R | error-free floor |
|---|---|---|
| 1.50 bps | 4 | −21 dB |
| 0.75 bps | 8 | −23 dB |
| 0.375 bps | 16 | **−25 dB** |
| 0.19 bps | 32 | **−26 dB** (−27 dB ARQ-grade) |

≈ **2 dB deeper per rate-halving**, so the floor mode **beats PACTOR-4's −20 dB by up
to ~6 dB** on the hard fading channel — landing between JT65 (−24) and WSPR (−28), the
non-coherent weak-signal modes it is modelled on. The trend **saturates** toward
≈ −26/−27 dB for BFSK + LDPC-1/2 + repetition: once the burst is long enough to be
fully fade-decorrelated, more repetition stops adding independent diversity and the
base code's AWGN sensitivity is the wall. (The error-free floor is
bandwidth-referenced and **fs-invariant** — the −21 dB R=4 floor is identical at
fs = 2000/4000/8000, and the −25 dB R=16 floor is confirmed at the full 8 kHz rate —
so the deep sweep runs at a reduced fs purely for speed.)

**Bottom line on the monkey:** the non-coherent floor mode is a rate-adaptive family
spanning **6.0 bps at −18 dB down to 0.19 bps at −26 dB** (LDPC-1/2 base code) on 10 Hz
flutter over 8.8 ms delay — it *matches* PACTOR-4 (3 bps error-free at −20) and *beats*
it by up to ~6 dB at the deep end, on the fast-fading channel that was the project's
whole research risk. −26 dB is the LDPC base-code wall; the next section breaks it to
**−30 dB** with a K=15 convolutional code. Canonical numbers: `RESULTS.md`.

### Past the −26 dB base-code wall — the convolutional code breaks it to −30 dB

−26 dB is the wall of the BFSK + **LDPC-1/2** + repetition recipe specifically — not a
fundamental limit. Four levers to push it toward WSPR's −28 dB were built and measured on
the deep flutter floor. The three easy *waveform* substitutes (higher-order M-FSK,
frequency hopping, an RA low-rate code) all **fail** — they pin the LDPC wall as a
*code* limit, not something a knob turns. The fourth, a **stronger base code** (K=13 →
K=15 convolutional), **breaks it**, walking the error-free floor down to **−30 dB** (see
`RESULTS.md`). The levers in turn:

- **Higher-order M-FSK — wash-to-worse.** At a fixed 0.375 bps on flutter, M = 2/4/8
  all floor at −25 dB, and **M = 8 is worse** (FER 0.80 at −26 dB vs BFSK's 0.20).
  Holding the info rate forces higher M to spend 2–3× more repetition, dropping the
  per-symbol SNR into the region where the non-coherent noise-bin penalty (which grows
  with M) overtakes the M-ary orthogonal-efficiency gain. The AWGN-regime intuition
  that "bigger M is more power-efficient per bit" does not survive the fixed-rate +
  fading + non-coherent combination. (This also retires the "4-FSK diversity" idea
  floated earlier as an open lever — measured, it is not one here.)
- **Per-symbol frequency hopping — marginal, floor unchanged.** The 2-ray channel has
  nulls every ~114 Hz; hopping the tone frequency (steps > coherence BW) samples
  different H(f) for frequency diversity. It trims the FER *tail* (stable −18 dB:
  13/20 vs 17/20; flutter −16 dB: 11/20 vs 18/20) but does **not** move the error-free
  floor on either channel. Reason: a fractional-bps frame is minutes long, so even
  0.1 Hz "stable" Doppler already decorrelates it in *time* — the added frequency
  diversity is second-order. Not worth the complexity to integrate.
- **A true low-rate code (repeat-accumulate) — worse, again.** RA rate 1/32 vs
  LDPC-1/2 + R=16 (both 0.375 bps) on flutter: LDPC+rep is error-free at −24 and −25 dB
  where RA fails outright (FER 8/15, then 15/15). Same verdict as at 3 bps — the
  accumulator lacks the clean per-copy diversity combining that explicit repetition
  gives on a fading channel, and its sharper waterfall has no graceful tail. A low-rate
  code does not beat repetition here. (Prototyped in exploration; not integrated.)

- **A long convolutional code (K=13, soft Viterbi) — moves the wall ~1 dB.** The
  weak-signal-code lever, built and measured: `fec/convolutional.py` (general rate-1/n
  encoder + soft-input Viterbi, self-validated via a computed `free_distance`) and
  `modem/conv_floor_link.py` (`ConvFloorLink` — the deep-floor recipe with the base
  code swapped, everything else identical), compared by
  `scripts/run_conv_floor_experiment.py`. At matched info bits and matched effective
  rate on 10 Hz flutter / 8.8 ms:

  | rung | SNR@4k | LDPC-1/2 + rep | conv K=13 + rep |
  |---|---|---|---|
  | R=16 (0.38 bps) | −26 | 0.08 | 0.08 (wash) |
  | R=32 (0.19 bps) | −27 | 0.17–0.33 | **0.00** |
  | R=32 (0.19 bps) | −28 | 0.75 | **0.25** (ARQ-grade) |

  At lighter repetition the two are a wash; at the **highest-diversity rung the
  convolutional code wins ~1 dB** — the error-free flutter floor moves **−26 → −27 dB**
  and −28 becomes ARQ-recoverable (0.25 vs 0.75). The reason is the outage-regime tail:
  once time diversity is saturated, what remains is the base code's deep-noise
  behaviour, and a long convolutional code decoded by soft Viterbi degrades *gracefully*
  (no error floor, gentle FER slope) where the LDPC has a sharper cliff. The gain is
  from **constraint length, not rate**: at fixed K, lowering the rate leaves the Eb/N0
  coding gain ≈ unchanged (rate·d_free ≈ const), which is exactly *why* plain repetition
  saturates. K=9 → K=13 is what closes the gap and then edges ahead (K=9 alone is a wash
  or slightly behind LDPC). The RA result above stands — that was a *fixed-rate* code, not
  a longer register. The Viterbi state count 2^(K−1) is the cost ceiling (~K=13–14 for
  exact decoding).

- **Verified — and sharpened — through the real passband audio chain.** The table above
  is the initial complex-baseband sweep (10–12 frames). `run_conv_floor_experiment.py
  --passband` re-runs the A/B through the floor mode's real SSB-audio chain
  (`√2·Re(faded)` + real AWGN at the `fs/2` noise convention, `modem/fsk_passband.py`),
  and a paired-seed Monte-Carlo (same channel+noise realization for both codes) at
  **N=48 frames/point, fs=2000** (inside the validated fs-invariance range) makes the
  result statistically clean (Wilson 95% CIs):

  | rung | SNR@4k | LDPC-1/2 + rep | conv K=13 + rep |
  |---|---|---|---|
  | R=32 (0.19 bps) | −26 | 2/48 [0.01, 0.14] | **0/48 [0.00, 0.07]** |
  | R=32 (0.19 bps) | −27 | 4/48 [0.03, 0.20] | **0/48 [0.00, 0.07]** |
  | R=32 (0.19 bps) | −28 | 34/48 [0.57, 0.82] | **16/48 [0.22, 0.47]** |
  | R=16 (0.38 bps) | −26 | 4/48 [0.03, 0.20] | 6/48 [0.06, 0.25] (wash) |

  On real audio the convolutional code is **error-free (0/48) at both −26 and −27 dB**,
  where LDPC is not (2/48, 4/48) — so the **error-free flutter floor is −27 dB for conv
  vs −26 dB for LDPC**, a clean ~1 dB. At −28 dB the two CIs **do not overlap** (conv
  [0.22, 0.47] vs LDPC [0.57, 0.82]) — a statistically significant advantage, conv
  ARQ-recoverable (~33 %) where LDPC is mostly dead (~71 %). At the lighter R=16 rung the
  CIs overlap heavily (no significant difference), confirming the edge is a
  high-diversity effect. The deep floor also comes through a real **sound-card rate**
  unchanged — at fs=12000 both codes are error-free at −20 dB (R=4). So the ~1 dB
  convolutional gain is a real property of the code on real audio, not a symbol-sim or
  small-sample artifact.

- **Climbing the constraint-length ladder — K=15 halves the −28 dB FER.** The gain axis
  is constraint length, so the next step is a longer register. `fec/convolutional.py`
  gains an `is_catastrophic()` check (a zero-output cycle through a nonzero state), and a
  small random generator search (`find_gens`, validated by `free_distance` +
  `is_catastrophic` — no reliance on a printed table) finds the **K=15 rate-1/2 optimum
  (0o75063, 0o56711), d_free=18**. On the same paired-seed audio A/B (R=32, real
  passband, N=48), stepping K=13 → K=15 at the −28 dB point cuts the convolutional FER
  **16/48 → 7/48 [0.07, 0.27]** (LDPC 34/48) — the extra d_free (16 → 18) roughly halves
  the deep-floor error rate. −28 dB is now firmly ARQ-grade with K=15 (though still not
  0/48 error-free); the error-free floor stays −27 dB, but the margin there widens. Decode
  cost is 2^(K−1) = 16384 states (4× K=13), still far below the per-frame channel cost at
  these fractional-bps rungs.

- **Error-free −28 dB REACHED — K=15 breaks through where LDPC saturates.** The
  constraint-length step and the rate lever combine: the LDPC ladder saturates at
  −26/−27 (more repetition beyond full diversity only adds correlated looks — measured:
  LDPC at R=40 and R=48 is still **12/48 and 14/48 at −28 dB**, it does not improve),
  but the K=15 convolutional code's graceful deep-noise tail keeps converting extra
  diversity into depth. On the paired-seed **real passband audio** A/B (N=48, 10 Hz
  flutter / 8.8 ms), **K=15 + R=40 (≈0.15 bps) is error-free at −28 dB: 0/48 [0.00,
  0.07]**, confirmed at R=48 (≈0.125 bps, also 0/48) — against LDPC's 12–14/48 at the
  same rungs. So −28 dB error-free on fast fading is met on real audio with an exact
  Viterbi code, no Fano decoder required; it needed the *stronger register* (K=15,
  d_free=18) — the LDPC base code cannot get there at any repetition tried.

- **And −29, and −30 dB, with more diversity — a convolutional deep-floor ladder.**
  Trading rate down keeps walking the error-free floor deeper, one dB at a time (≈1 dB
  per ~1.5× repetition), all K=15 on the real passband audio chain, N=48, paired seeds:

  | error-free floor | config | info rate | conv FER | LDPC (same rung) |
  |---|---|---|---|---|
  | −28 dB | K=15, R=40 | ≈0.15 bps | 0/48 [0.00, 0.07] | 12/48 |
  | −29 dB | K=15, R=64 | ≈0.09 bps | 0/48 [0.00, 0.07] | 19/48 |
  | **−30 dB** | **K=15, R=96** | **≈0.06 bps** | **0/48 [0.00, 0.07]** | (LDPC dead) |

  The **−30 dB point is confirmed at fs=2000** (the validated fs-invariance range, not
  just the faster fs=1000 exploration): 0/48 error-free. That is **10 dB below PACTOR-4's
  −20**, into WSPR/JT weak-signal territory, with an exact Viterbi code. (These are
  hard-test numbers: the frame is the full k=972 LDPC-comparable block — 20× a WSPR
  message — so a realistic short weak-signal payload would floor deeper still.) The floor
  keeps yielding to diversity because 10 Hz flutter decorrelates fast, so even a very long
  burst carries many independent fades; the eventual wall is the K=15 base code's AWGN
  sensitivity, i.e. its d_free.

- **Can we buy speed *at* the floor? Where we sit vs Shannon, and why M-FSK doesn't
  help.** The floor and the throughput are two points on one rate-vs-SNR curve. At −30 dB
  @ 4 kHz the Shannon capacity is **≈5.8 bps**, but the floor mode runs at **0.06 bps** —
  a **~100× (≈20 dB) gap**; the operating Eb/N0 is ~18 dB against Shannon's −1.59 dB
  limit. Almost all of that gap is the price of running **without channel knowledge**:
  non-coherent detection plus the diversity a CSI-free fading link needs. (The coherent
  turbo mode, where CSI is available, sits *near* capacity — ~700 bps at ~+0.8 dB
  SNR@4k — which is the whole point of the hybrid split; WSPR/JT are ~equally far from
  capacity, for the same CSI-free reason.) The obvious throughput lever — **higher-order
  M-FSK** (log₂M bits/symbol) — was re-tested with the strong K=15 code and **loses at
  the deep floor**, confirming the earlier LDPC result: at −28 dB the fastest error-free
  config is M=2 at ≈0.15 bps (R=40), while **M=4 needs R=96 (0.12 bps)** and **M=8 fails
  even at R=64 (0/48 → 48/48)**. The max-log/full-log noise-bin penalty at deep per-symbol
  SNR (a metric taken over M−1 noise-only bins whose mean grows with M) overwhelms the
  M-ary throughput gain. So M-FSK order is *not* a speed-at-floor lever; M=2 is optimal at
  the floor, and buying speed there would need a fundamentally more efficient
  (coherent/CSI-based) waveform — which is the coherent mode's job, not the floor's.

- **The stronger-register lever is blocked at d_free=18 without an optimum-code table.**
  A random generator search (`find_conv_generators.py`, 2000 samples at K=17) finds
  d_free=18 codes readily but never d_free≥19 — the optimum high-K generators are too
  rare to hit randomly. So going deeper *at a fixed rate* (rather than by spending more
  airtime) needs published optimum-distance-spectrum generators or a structured search,
  or the K≈32 Fano decoder — tracked as future work. The **rate lever reached −30 without
  it.**

**Conclusion (updated).** −26 dB was the floor of the BFSK + **LDPC-1/2** + repetition
recipe. Swapping the base code for a **K=13 → K=15 rate-1/2 convolutional code** and
spending rate walks the error-free flutter floor down a clean ladder — **−28 dB**
(R=40, ≈0.15 bps), **−29 dB** (R=64, ≈0.09 bps), **−30 dB** (R=96, ≈0.06 bps,
confirmed at fs=2000) — all audio-verified 0/48, **10 dB below PACTOR-4's −20 and into
WSPR/JT territory**, where the LDPC base code lags badly (12–19/48 at the same rungs)
and its own error-free floor stalls around −26/−27. The easy waveform
substitutes (more tones, frequency hopping, RA) do not move the wall; a *stronger
register* does, and the outage regime rewards its graceful tail. Going deeper still (−29
and below) is the same axis — more diversity and/or larger d_free (K≈17–19 Viterbi with
optimum generators, or K≈32 Fano) — now with the −28 dB result as proof the axis
carries. (Note: a random generator search caps at d_free=18 for K≥15; reaching d_free≥19
needs optimum-code tables or a smarter search, tracked as future work.)

## The ceiling — higher-order coherent turbo (`modem/turbo_qam.py`)

The floor is one end of the rate ladder; the *ceiling* is the other, and closing the
speed gap toward PACTOR-4 lives there — on the **good/slow channels where CSI is easy
and SNR is high**, exactly where the deep-floor logic above does *not* apply. The BPSK
`TurboLink` runs the coherent mode at 1 bit/symbol; its MMSE soft-IC turbo equalizer,
though, is **constellation-agnostic** — conditioned on the transmitted symbol it yields
`x̂ ≈ μ·x + CN(0, μ(1−μ))`, an equivalent-AWGN observation of the symbol whatever the
alphabet. So the same validated equalizer carries **QPSK / 8-PSK / 16-QAM** (2/3/4
bits/symbol) with only alphabet-specific map/soft-symbol/demap pieces
(`modem/constellation.py`, Gray-labelled, unit energy, max-log **BICM-ID** demap that
couples the bits sharing a symbol — the reason higher-order modulation *needs* the turbo
iteration). `QAMTurboLink` is that link; the loop is identical to the BPSK one
(pilot-LS + interpolation → equalize (soft-IC, return `x̂,μ`) → `z=x̂/μ`, `n0=(1−μ)/μ`
→ constellation demap → LDPC → re-interleave extrinsic → soft symbols → DD channel
re-estimate).

**Measured ladder** (`scripts/run_qam_ladder.py`, rate-1/2 LDPC, 2400 baud, real
Watterson fading, error-free = FER 0/6):

| Mode  | bits/sym | good (bps) | error-free ≥ | moderate (bps) | error-free ≥ |
|-------|----------|-----------|--------------|----------------|--------------|
| BPSK  | 1 | 828  | 4 dB  | 782  | 4 dB  |
| QPSK  | 2 | 1531 | 4 dB  | 1447 | 4 dB  |
| 8-PSK | 3 | 2144 | 10 dB | 2032 | 10 dB |
| 16-QAM| 4 | 2657 | 16 dB | 2519 | 12 dB |

**QPSK is essentially free over BPSK** — same Es/N0 threshold, ~1.85× the throughput
(the rate-1/2 code has enough margin at these SNRs that doubling bits/symbol costs
nothing on a good channel). 8-PSK (~2.6×) and 16-QAM (~3.2×) then trade a few dB of SNR
for speed as expected, and the turbo iteration is doing real work climbing in (16-QAM
@ 8 dB static: BER 0.12→0.10→0.06→0.02→0.008→0 over six iterations). This is the
coherent link's ~3× headroom above its BPSK baseline — the ceiling that pairs with the
non-coherent floor to give the hybrid PHY PACTOR-4-class **speed** where the channel
allows it and PACTOR-4-class **sensitivity** where it doesn't. The `RateController`
(`arq/rate_control.py`) folds these QPSK/8-PSK/16-QAM rungs onto the top of its ladder
above the BPSK turbo rung (regime `slow` only, safe geometry). (Validated:
`modem/tests/test_turbo_qam.py`, `modem/tests/test_constellation.py`.)

### Pushing the ceiling further — two more speed levers

The modulation-order ladder above rides the fixed rate-1/2 code and a Doppler-conservative
frame. Two further levers push peak throughput on the good/slow channels:

**1. Leaner framing (free, good-channel).** The baseline frame (200-symbol preamble,
16-symbol pilots every 48 data symbols) spends ~13 % of the frame on preamble and ~23 % on
pilots. On a *good* path (0.1 Hz Doppler → coherence time of seconds → thousands of coherent
symbols) the pilots can be far sparser and the acquisition preamble shorter. Trimming to a
60-symbol preamble and 12-symbol pilots every 96 data symbols lifts throughput **with no SNR
cost**: QPSK 1531 → 1984 bps, 16-QAM 2657 → 3703 bps (both still error-free). Pushing to
`pilot 8 / block 240` reaches QPSK 2201 / 16-QAM 4181 bps on the good channel. The catch is
regime: on *moderate* (0.5 Hz) the sparse pilots go stale and 16-QAM develops a fading-outage
tail (never reaches error-free), so lean framing is a good-channel optimization to be **gated
on a Doppler estimate** — the controller ladder itself uses a safe (moderate-robust) geometry.

**2. Rate-compatible puncturing (`fec/puncturer.py`).** Higher code rate from the one rate-1/2
mother code: transmit only `n_kept` of the 1944 coded bits (parity dropped, systematic always
kept), decoder fills the punctured positions with zero-LLR erasures. Effective rate `k/n_kept`.
On the good channel (lean framing) this opens a **top rung**: 16-QAM at **rate 3/5** (n_kept
1620) reaches **4344 bps, error-free from Es/N0 ≈ 16–18 dB** — +17 % over 16-QAM rate-1/2. But
the lever saturates: **rate 3/4** (n_kept 1296) hits an **LDPC error floor** — it never cleanly
closes even at 26 dB, because dropping 2/3 of the parity leaves belief propagation too little to
work with. So puncturing this mother code is good to ~3/5 and no further; reaching rate 3/4+
would need a purpose-built higher-rate base matrix (802.11n has them; only rate-1/2 is tabulated
here). Puncturing is also good-channel-only for the same Doppler reason as lean framing (16-QAM
r=3/5 shows a fading-outage tail on moderate).

**Net ceiling (good, slow channel, N=16 FER):** BPSK 1002 → QPSK 1944 → 8-PSK 2859 → 16-QAM
3703 → 16-QAM r=3/5 4344 bps, spanning SNR@4k ≈ 0 → 14 dB — ~4× headroom above the BPSK
baseline. `scripts/run_qam_ladder.py` maps it.

### Unlocking the good-channel rates — Doppler estimation (`modem/doppler.py`)

The good-channel levers above are gated on knowing the path *is* good, i.e. on measuring the
fading rate. `modem/doppler.py` does it from the pilot-cluster channel snapshots the turbo
receiver already produces (`QAMTurboLink.channel_snapshots`): a tap's temporal autocorrelation
is Gaussian in lag for a Gaussian Doppler spectrum, `R(mτ) = R(0)·exp(−2π²σ_f²(mτ)²)`, so
fitting `ln|R(mτ)|` vs `(mτ)²` over the lags (m ≥ 1 only — white estimation noise inflates just
R(0)) gives the 2σ spread `fd = √(2α)/π`. Using `|R|` makes it immune to a bulk Doppler *shift*.
One frame's ~20 snapshots are too few (a single fading realization is high-variance), so a
`DopplerTracker` accumulates snapshots across the continuous run; with ~20 frames (~11 s at
2400 baud) the estimate cleanly separates the regimes — **good 0.1 Hz → 0.03 (p90 0.12),
moderate 0.5 Hz → 0.45, poor 1.0 Hz → 0.96** through the real pilot-LS path
(`scripts/run_doppler_validation.py`). The controller gates the lean/punctured rungs at
`GOOD_DOPPLER_HZ = 0.15`, and treats an unknown Doppler as *locked* (moderate-safe) — so
under-accumulation only delays unlocking, never mis-selects. The full ladder
`arq/rate_control.py` now selects: BPSK→16-QAM on the moderate-safe rungs, and, once a good
path is confirmed, the lean/punctured rungs up to 4344 bps.

### Closing the speed gap to PACTOR-4 — 64-QAM + a purpose-built high-rate LDPC

The rungs above ride the rate-1/2 code and top out at 16-QAM (4 bits/symbol). PACTOR-4's
headline is **5512 bps @ ~+17 dB AWGN** (design.md §4.1). Two levers close it — and the
comparison is on **AWGN**, the channel PACTOR-4 quotes its speed on (on fading, high rates
have an irreducible outage tail that ARQ recovers, as PACTOR-4's speed levels also do):

**1. 64-QAM (`modem/constellation.py:qam64`)** — 6 bits/symbol, Gray on each 8-PAM axis. On
AWGN with lean framing, 64-QAM rate-1/2 reaches 5254 bps but needs SNR@4k ≈ 9.8 dB, and its
punctured variants error-floor (same wall as puncturing the rate-1/2 code).

**2. A purpose-built high-rate QC-LDPC (`fec/qc_ldpc.py`)** — the key. At a fixed throughput a
*lower constellation with a real high-rate code is more SNR-efficient than a high constellation
with a low-rate code*, and a real code reaches rates puncturing can't. `make_qc_ldpc` builds a
clean-sheet lifted-protograph QC-LDPC (bi-diagonal parity + random info part, circulant shifts
chosen 4-cycle-free for girth ≥ 6, every property measured not assumed) at any rate. The
rate-3/4 code waterfalls to FER 0 by Eb/N0 ≈ 3.5 dB on AWGN — where the *punctured* rate-3/4
error-floored.

**Measured AWGN ceiling (`scripts/run_highrate_ldpc_validation.py`, error-free SNR@4k):**

| Mode | bps | vs PACTOR-4 | err-free SNR@4k |
|------|-----|-------------|-----------------|
| 16-QAM r1/2 | 3703 | 0.67× | +5.8 dB |
| 16-QAM r3/4 | 5554 | 1.01× | +9.8 dB |
| 64-QAM r1/2 | 5254 | 0.95× | +9.8 dB |
| 64-QAM r2/3 | 7005 | 1.27× | +13.8 dB |
| 64-QAM r3/4 | **7881** | **1.43×** | +15.8 dB |

So we **match** PACTOR-4's 5512 bps at **7 dB less SNR** (16-QAM r3/4 @ +9.8 vs +17), and at
PACTOR-4's own +17 dB we run **64-QAM r3/4 = 7881 bps, 1.43×** its raw throughput. The
higher-rate code is the enabler: it is 2 dB more efficient than brute-force 64-QAM r1/2 and
unlocks the 7000+ bps rungs puncturing couldn't reach. `build_qam_link(config)` constructs any
of these (constellation × code rate, codes cached).

**The high-rate outage tail is a *fundamental fade outage*, not estimation — diagnosed with
the genie method (`scripts/run_outage_diagnosis.py`).** These top rungs are error-free on AWGN
but keep a small outage tail on the good (0.1 Hz, **frequency-selective**: two equal Rayleigh
taps at 0.5 ms → a ~2 kHz notch moving through the 2400 Hz band) fading channel even at high
SNR. Rerunning the identical fading frames with progressively perfect channel knowledge
(`QAMTurboLink.demodulate(..., genie_data_syms=...)` = perfect decisions; `genie_hser=...` =
channel fit to the *noiseless* faded signal) settles *why*: at 16-QAM r3/4 (N=20, Es/N0 18–30)
**real FER [1,0,2,1,1,1,1] ≈ data-aided ≈ perfect-CSI [1,0,2,1,0,1,1]** — perfect CSI removes
essentially **zero** outages — and the failing frames are the low-power ones (avg frame power
0.51 vs 1.08 for decoded frames). So the receiver's estimation is already near-optimal; the tail
is a deep frequency-selective fade the rate can't ride through. The lever is therefore **diversity
(down-rate: more coding/interleaving across the fade), not better CSI** — exactly what the rate
ladder provides (BPSK→16-QAM r1/2 are error-free on the same channel). This confirms the ceiling
rungs are correctly ARQ-recovered on fading (as PACTOR-4's speed levels also are), and rules out
Wiener/Kalman/denser-pilot estimation as a way to make them error-free — a load-bearing negative
result.

### Compression — the effective-throughput lever (`arq/compression.py`)

PACTOR-4's 10,500 bps figure is its ~5.5 kbps raw carrying **compressed** text (PMC). Same
lever: `arq/compression.py` compresses the whole message before framing (best-of DEFLATE /
DEFLATE-with-a-shared-ham-dictionary / BZ2 / LZMA, self-describing, never expands), wired into
`ArqSession` (a header `compressed` flag rides the DATA frames; the responder decompresses). On
representative ham traffic it runs **~1.5× on short messages (dictionary-primed, PMC-style),
~2–4× on longer text**. Net: at +17 dB, 7881 bps × ~1.8× ≈ **14.4 kbps effective on text** —
past PACTOR-4's 10,500. **The throughput gap is closed and reversed**; the remaining work is
the over-the-air hardware validation.
