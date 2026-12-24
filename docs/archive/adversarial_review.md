# Adversarial red-team review (2026-08-24, repo @ a1b4ed8)

A hostile external review commissioned to stress every headline claim the way a
PACTOR/VARA/ARDOP engineer would, to make sure nothing was overlooked. Six independent
reviewers (information theory, HF propagation, OFDM/single-carrier architecture, benchmark
honesty, coding theory, experimental metrology) each read the docs + code, re-derived the
link budgets against Shannon, and **re-ran the reproduction scripts**. This is the standing
record of what they found. Numbers live in [`RESULTS.md`](../RESULTS.md); this doc is the
critique register, not a second home for figures.

## Bottom line

The physics and the simulator are sound — nobody laid a glove on the underlying
engineering. No Shannon violations in sim, the 4 kHz AWGN calibration is correct, the K=15
code is the published optimum, every headline number reproduces on demand, and a fresh-seed
probe found no cherry-picking. **The entire attack surface is presentation, not physics:**
the comparison table staples mutually-exclusive best-case configs into a parity no single
configuration achieves; genie-synchronized sim numbers are presented without the
acquisition discount our own docs already measured; and a few field/hardware results report
the favorable instrument or transmitter. None of this ends the project. It ends the current
headline framing.

## What survived (credibility anchors — keep these)

- AWGN→SNR@4k calibration is exactly right; no double-counted processing gain (`channel_sim/awgn.py`).
- No headline sim number sits below a Shannon limit; ceiling rungs are an ordinary 2.7–3.7 dB above constrained capacity.
- Shipped K=7–15 convolutional codes are the published optima (d_free=18 at K=15, recomputed independently).
- The FreeDV interleaver-vs-Doppler trap does **not** apply to the floor mode (non-coherent → no channel estimate to go stale). Sought and failed.
- Every number reproduces digit-for-digit; a fresh-seed rerun of the −30 dB cell came back 0/48. No fabrication.

## Ranked findings

Severity: KILL (ends the claim as framed) / SERIOUS / DENT. Kind: physics vs framing.
"Converge" = independent reviewers who hit it (high = strong signal).

| # | Finding | Sev | Kind | Conv |
|---|---|---|---|---|
| 1 | **The vs-PACTOR-4 table staples mutually-exclusive configs.** No single config does two of {8.8 ms equalization, 7881 bps, −20 dB floor}: 8.8 ms is "matched" only by the FSK floor where delay = 0.1 symbol (nothing equalized); 7881 bps runs `n_taps=3` on pure AWGN; the floor is a third waveform. PACTOR-4's column is one shipping box. | KILL (table) | framing | 5/6 |
| 2 | **"7881 bps = 1.43×" is pure-AWGN, never multipath, in 35% more bandwidth.** Per-Hz it is **1.06×** (2.43 vs 2.30 bps/Hz); at +9.8 dB PACTOR-4 is 34% *more* efficient. 64-QAM has never decoded through fading even in sim; the fading ladder tops at 16-QAM (~3164 bps = 57% of PACTOR-4). The rung is not in the selectable rate ladder (caps 4344). Net stop-and-wait goodput **measured at 203–450 bps** (see the closed item below; the earlier ≈2–3 kbps was the optimistic cost model). | KILL (throughput) | both | 4/6 |
| 3 | **"−30 dB, 10 dB below PACTOR-4" is 85% airtime / 15% coding.** 25.2 dB narrowbanding + 19.8 dB repetition + 3 dB rate. Operating Eb/N0 = +18 dB — **8.7 dB worse per bit than WSPR**, which holds −30 dB@4k at 7.5× the rate with real sync. Deep rungs are 1.8–4.4 h frames under genie sync + stationarity held ~25× beyond Watterson validity. Honest version: WSPR-class depth on a channel WSPR can't use. | KILL (as a beat/capability claim) | framing | 5/6 |
| 4 | **The E2 SSB-chain floor brushes the Shannon limit — instrument optimism.** "Decodes −4.7/−5 dB" for rate-1/2 BPSK LDPC whose constrained limit is −5.05 dB@4k. Script gives sim floor −4 dB; −5 dB decodes 0/12 — the "−5" edge is not reproducible. A 1.51 s burst measured in a 2.5 s window = up to +2.2 dB flattery → real chain reads *better than ideal AWGN* (backwards). 64-QAM decodes on-air "+13 dB," below its +13.8 sim threshold — same tell. | KILL (the "≈0 dB SSB penalty") | measurement | 2/6 |
| 5 | **The "−20 dB matched" cell omits the acquisition discount we measured.** Floor sensitivity = genie timing + genie CFO + genie noise-variance. Our own `docs/archive/acquisition_progress.md`: self-acquiring floor ≈ −17/−18 dB; below −18 dB no acquisition is demonstrated at all → the −28/−30 rows are detector+code bounds with no receiver attached. `docs/archive/floor_mode_rethink.md`'s "live and no-genie" is false as written. | SERIOUS | framing | 4/6 |
| 6 | **Impulsive QRN poisons the decision-directed CSI loop — a mechanism, not a caveat.** Real low-band night noise is sferic-dominated (non-Gaussian). Every LLR/BP/Chase-combine path assumes Gaussian; the beachhead promotes confident LLRs to pilots → one crash manufactures confidently-wrong pilots and poisons the estimate, razor-thin margin. No blanker/clipper/erasure anywhere in `fec/`. Predicts non-graceful failure on first real low-band contact. | SERIOUS | physics | 2/6 |
| 7 | **The 1.8× compression ratio was trained on the test set.** Winning method is a DEFLATE dict (`_HAM_DICT`) containing the corpus's own tokens (`Duluth`, `146.520`, `1800Z`…). Held-out corpus: ~1.44–1.54× → ~11–12 kbps, a wash vs PACTOR-4's fielded 10.5k. Reproduced independently 3×. | SERIOUS | method | 3/6 |
| 8 | **The "adaptive-rate ARQ capstone over real RF" is a replay from cache.** Frames crossed RF once at high SNR into `/tmp/capstone_cache.npy`; the fade schedule, retransmits, and SNR feedback are software in-process. The adaptive behavior never crossed RF. Tagged `RF-bench`. | SERIOUS | framing | 1/6 |
| 9 | **"Coherent RF penalty ~1 dB" reports the favorable transmitter.** The clone-TX capture still fails below ~+18 dB from genuine LO phase noise (our own bench doc: "not an engineering gap"). Penalty is 1–18 dB, hardware-dependent; RESULTS reports the good unit. | SERIOUS | framing | 1/6 |
| 10 | **False clause in a quotable sentence:** `speed_ceiling_ota.md` — "5644 bps at +24 dB matching PACTOR-4 at less SNR" — +24 > +17. Only the sim +15.8 figure is "at less SNR." | SERIOUS | error | 1/6 |
| — | **Structural gap:** the channel sim has never been validated against an external reference (the promised MIL-STD-188-110A multipath curve) in the delay×Doppler regime where every floor claim lives — only flat-Rayleigh/AWGN closed forms. Joint dispersive-fading behavior rests on internal unit tests alone. | SERIOUS | validation | 1/6 |

## The deepest finding — the architecture bet

The coherent single-carrier turbo PHY — the thing the project bet on — is provably confined
to a box by our own documents: bounded below by a CSI-bootstrap wall at ~−7 dB on fast
fading (`docs/archive/fast_fading_analysis.md`: "effectively fundamental"), above by a
frequency-selective outage tail past 16-QAM (`docs/archive/floor_mode_rethink.md`: "fundamental, not an
estimation gap"), and on the Doppler axis at 7 ms/30 Hz ("fundamental to windowed
estimation"). Everything outside the box was ceded to the non-coherent FSK mode or exists
only on AWGN. So the "very complicated" turbo equalizer's validated domain is the easy
middle (BPSK→16-QAM, slow-to-moderate fading) — exactly where pilot-tracked OFDM with a
one-tap-per-carrier equalizer also works, for free, degrading gracefully through the fades
that frame-kill single-carrier. Single-carrier remains a defensible *trade* (no CP/PAPR tax,
constructive multipath recombination); it is not the demonstrated *win* the framing implies.

## Defensive experiments — results (2026-08-24)

**#5 confirmed — the genie acquisition discount is real.** Self-acquiring floor
(`run_floor_ota_validation.py`, real timing+CFO acquisition, no genie, 3 bps rung, flutter,
60 frames/pt): −14 dB 2/60 · −16 dB 7/60 · −18 dB 13/60 · **−20 dB 55/60** · −22 dB 60/60.
The genie claim is "3 bps error-free at −20" (0/60); with real acquisition −20 dB is 92% FER.
Honest self-acquiring floor: error-free ≈ −14 dB (~6 dB discount), ARQ-usable (~20% FER) ≈
−18 dB — matching `docs/archive/acquisition_progress.md`. CFO ±40 Hz costs ~nothing. "−20 dB matched" is
genie-sync; the real number is ~−18 dB ARQ-grade.

**#7 confirmed — compression trained on the test set.** Shipped codec on the benchmark
`HAM_TEXT`: 1.83× (winner `DEFLATE_DICT`); no-dict best-of 1.44×. On a held-out same-genre
corpus (no `_HAM_DICT` tokens): **1.50×** — the dictionary's +27% lift collapses to +4%.
Honest effective throughput ≈ **11.8 kbps, not 14.4**. Rebuild `_HAM_DICT` from a disjoint
corpus; quote ~11.8 kbps.

**#6 real but narrow, and fixed — the full impulsive-noise study.** Synthetic Gaussian-mixture
noise at matched average SNR@4k, demod always handed the average `nv`. Four experiments:
- **#6 (floor, i.i.d. vs burst).** i.i.d. impulses (Vd up to 9.1 dB): identical to AWGN,
  error-free to −20, *better* at the cliff — the whole-burst interleave + R=6 + LDPC eats
  isolated impulse-samples. 20 ms **bursts** (Vd 4.9–9.1): the −20 dB floor evaporates (29/40
  at −16 dB moderate; 40/40 all-SNR hard). Mechanism: a burst concentrates impulse energy in
  one symbol → non-coherent energy detector emits a confident-wrong LLR → the repetition
  **sum**-combiner (least impulse-robust) is swamped by one κ=1000 wrong look.
- **#6b (burst-length knee).** Fixing impulse-fraction and sweeping burst length isolates
  concentration. Knee is sharp: ≤2.5 ms (≤3% of a symbol) survives (0/40); 5 ms is the knee;
  ≥10 ms (≥12% of a symbol) is total collapse. **A bare sferic rings ~250 µs → 0.5 sample →
  survives.** Power-line/switching bursts (~1–2 ms) survive. Only crash-trains / clustered
  strokes / sustained QRM (10–100 ms) are fatal. So the floor mode is robust to *individual*
  sferics; the threat is impulse energy sustained past ~5–10% of a symbol.
- **#6c (fix, validated).** A one-line bounded-influence combiner — `clip(looks, ±10)` before
  the repetition sum — restores the floor under a fatal 20 ms burst (40/40 → **0/40**) at
  **zero cost to the clean AWGN floor** (0/40). Clip too hard (±2) and legitimate LLRs clip
  and the clean floor breaks — so a sweet spot exists, and it's wide. `fec/` has no such
  combiner today.
- **#6d (coherent mode).** The propagation reviewer's named mechanism (confident-wrong decision
  → poisoned decision-directed CSI) does **not** produce catastrophe: flutter BPSK r1/2 at
  Eb/N0 8–10 dB is 0/32 under AWGN, i.i.d., and 5 ms bursts; only a 20 ms burst at 8 dB nicks
  it (3/32), erased by 2 dB of margin. Pilot anchoring + turbo/LDPC + positive operating SNR
  limit the damage.

**Net:** #6 is real but narrow — a floor-mode sustained-burst combiner gap, cheaply fixed,
not a broad "Gaussian receiver breaks on real noise." Individual sferics are fine in both
modes. The deep-floor Sensitivity rows should still carry a `sim (Gaussian/short-impulse
noise)` qualifier until the storm-night recording confirms real sferic burst-lengths land
below the 5 ms knee (expected: they do).

**RSPdx band capture (2026-08-24/25, 80 m + full HF scan, antenna outdoors).** Quiet-night
4 kHz band noise reads **Gaussian** across all 10 bands (Vd ~1 dB, no crashes). **BUT the
antenna failed a validity check (2026-08-25 ~04:20 JST):** with a fully-validated receive chain
(jt9 decodes synthetic FT8 pushed through the real IQ→audio demod; RSPdx freq-cal perfect,
WWV/10 MHz carrier at −2 Hz), **zero real FT8 decoded on 14.074 or 7.074** across fresh 60 s +
cached captures, both ports, both sidebands, 90+ time-aligned windows — bands that should be
full of FT8. Waterfalls show broadband noise, no FT8 traces. The antenna receives strong
carriers + noise (position/freq-dependent) but is **too insensitive for weak signals** — a
connection/coupling/counterpoise/active-power fault, not the SDR or software.

**Antenna fixed + validated (2026-08-25 ~05:00 JST).** After the user reseated/improved the
antenna, **7.074 decoded real FT8 DX** — YT2YZ/DS2MGT, JA2KVD/UA0LQE, RU4HU/DS3AEL,
ON4AOI/JF6CKV at SNR −12 to −17 dB (FT8-band audio 1–5 dB flat → 20 dB peak-median). The
antenna now delivers weak external signals → **external-noise-limited on 40 m, gate PASSED**.

**Consequence for the noise conclusions:** last night's Gaussian-noise captures were on the
*compromised* antenna, so their absolute levels are suspect (and the 80 m level can't be
compared across the two nights — 22:00 nighttime vs 05:00 pre-dawn is a time-of-day confound).
The **Gaussian, no-sferics character re-confirms on the good antenna** (4 kHz-slice Vd 1.06 dB
now), and with FT8 DX decoding we're now confidently external-limited on 40 m — so the AWGN-
methodology defense is restored, but should be re-baselined with a clean cross-band noise scan
on the validated antenna at a fixed time. The storm-night #6 capture is now **unblocked**.

**Record→inject pipeline built + validated.** `exp_realnoise_pipeline.py`
(`load_real_noise()`: capture → tune to a quiet offset → decimate to symbol rate →
unit-power noise stream → inject at target variance). Validated: real 80 m band noise
(Vd 1.12 dB) injected into the coherent link reproduces the synthetic-AWGN BER/FER exactly
(0/32 vs 0/32 at Eb/N0 6 & 8 dB) — real quiet-band noise *is* AWGN for the modem. Thursday
is turnkey: swap the storm capture for `band_80m.iq`, same call, tests #6 with real sferics.

**Real-noise-on-modem experiments (2026-08-25, ~16:46 JST daytime pass, validated laptop
RSPdx + passive magloop).** Antenna re-validated across the whole spectrum — FT8 DX decoded on
20 m (CX1T, Uruguay), 17 m (3D2USU, Fiji), 15 m (JA), 6 m (JL1, Es); FM pilot +66 dB. Then three
experiments ran the **coherent turbo modem on the real captured band noise** (40 s captures →
~200 frames fit the 0.19 s coherent frame; the 5-min floor frame does not, so floor-mode real
noise still needs a long storm capture):
- **Real HF noise ≈ AWGN.** Injecting each band's quietest 4 kHz slice at matched SNR decodes
  *identically* to synthetic AWGN (0/30 at Eb/N0 6 dB every band; same transition curve). Even
  the mildly non-Gaussian bands (12 m Vd 1.27, 6 m Vd 1.32) show no penalty. **Upgrades the floor
  from `sim (AWGN)` toward real-noise-validated (quiet band)** — the empirical counterpoint to #6:
  the AWGN assumption holds for real quiet-band noise (matches #6a's "only sustained bursts hurt").
- **Today's only band anomaly is a carrier, not impulse.** The 12 m elevated Vd traced to a strong
  narrowband carrier (+45 kHz, 37 dB peak-to-median) — co-channel QRM, not sferics. Harmless as
  noise; the subject of the next test.
- **Real co-channel QRM tolerance ≈ +6 dB SIR, hard cliff** (novel). Overlaying that real 37 dB
  carrier on the Fractor waveform (coherent BPSK r1/2, Eb/N0 10, flutter) and sweeping SIR: 0/30
  fail down to +6 dB SIR, 17/30 at +3 dB, 30/30 at 0 dB. Fractor must be ~6 dB stronger than an
  in-band interferer, and it fails as an **outage cliff** (works at +6, dead at 0). Quantifies the
  VARA reviewer's finding #6(b) with real interference: single-carrier can't excise a narrowband
  interferer the way OFDM+bit-loading drops drowned bins — the anti-OFDM bet converts co-channel
  QRM into an outage cliff instead of graceful rate loss. Workable (+6 dB is fine, ARQ recovers),
  but a measured real-data cost the project didn't have a number for before.
  Scripts: `exp_realnoise_bands.py`, `exp_realnoise_qrm.py`.
- **QRM cliff FIXED — shipped mitigation.** Frequency-domain excision (`modem/excision.py`,
  `TurboLinkConfig.excise_qrm`): null received FFT bins > `excise_thresh_db` (9 dB) above the
  median before equalizing — single-carrier dropping the drowned bins, OFDM-style. On the real
  37 dB carrier it **moves the cliff from ~+6 dB SIR to ~0 dB SIR** (a ~6 dB gain): +3 dB
  17/30→**0/30**, 0 dB 30/30→**3/30**, with **zero cost to a clean channel** (nulls only the few
  30 dB noise outliers, 0/30). Runs out at SIR ≤ −3 dB (interferer > signal — excision can't
  help; ARQ's job). Off by default; unit + end-to-end tested (`modem/tests/test_excision.py`,
  full suite green). **No performance regression / clean-channel-neutral:** with the default
  (off), the speed ceiling (5554/7005/7881 bps) and breakpoint thresholds (good ~4 dB,
  others ~6 dB) reproduce exactly; with excision *on* and no interferer, the flutter link is
  unchanged at the error-free floor (off vs on both 0/40 at Eb/N0 ≥ 6 dB, threshold still
  ~6 dB) — the only difference is a sub-dB, statistically-marginal wobble mid-transition
  (nulling ~15 noise-outlier bins), absorbed before the operating point. That's why it's
  off by default: flip it on when QRM is expected, at ~no cost where the link runs. Genuinely
  *wideband* co-channel interference still wants an interference-aware (noise+interference
  whitening) MMSE equalizer — the remaining, larger improvement. So finding #6b is now:
  measured weakness, **shipped narrowband fix**, one open wideband refinement.

**Still pending:**
- **Storm-night recording** (real #6, gold standard). On a storm night record a ≥6-min 80/40 m
  capture (long enough for a 3 bps floor frame), run it through the pipeline, and **measure the
  real sferic burst-length distribution vs the 5 ms knee** from #6b — the one measurement that
  decides whether the deep-floor Sensitivity rows keep a noise-model asterisk. Next storm window
  ~Thu 2026-08-27.
- **Recalibrate E2** (#4). Sim side **confirmed** (fine grid, 40 trials): floor = **−4 dB**
  (62% at −4, 0% at −5), ~1 dB above the −5.05 dB BPSK finite-length Shannon limit — so the
  published "−5" edge is not reproducible and the real chain reading better than −4 was the
  cropped-window artifact. Real side needs a **re-captured** E2 frame (none committed): measure
  burst power over the actual nonzero extent (not a 2.5 s crop), ≥50 trials/pt, calibrated
  attenuator instead of the modem's own SNR estimate (valid only >~4 dB).
- **Net goodput, honestly** (firms up #2/#3) — **CLOSED, and the estimate was wrong.** The cost
  model is fixed (`arq.two_station_sim.CostModel`): a frame is charged a whole padded k-bit
  block plus the measured 0.1067 s acquisition preamble, and every turnaround is charged. The
  model reproduces the PHY's measured on-air time to 0.0 ms. Measured stop-and-wait goodput is
  **203–450 bps**, not the analytical ~2–3 kbps — that estimate assumed a 72-bit ACK and a free
  turnaround, and the honest number is ~7× lower. Turnaround alone is 27–59% of airtime. See
  [`RESULTS.md`](../RESULTS.md) "Link-layer goodput" and `scripts/run_goodput_cost_model.py`.
- **HW-in-the-loop goodput vs VARA** (settles the architecture bet). Delivered goodput over
  15 min incl. retries, over Watterson playback (CCIR Poor + Flutter), +20 → −5 dB. Needs VARA
  (Windows/proprietary) — the Fractor half can run in-repo once the goodput cost model is fixed.

## Do the findings change what we claim? (staged revisions — need sign-off)

Yes — six claims need correction, all toward honesty, none fatal. Every "after" number is
measured or re-derived above. These are staged, not applied: they touch outward-facing
source-of-truth (`RESULTS.md`, `docs/reference/comparison.md`, `docs/README.md`) and want a human call.

1. **Throughput vs PACTOR-4 — drop "1.43×", use spectral efficiency.**
   - Before (`RESULTS.md:67`): "7881 bps … (1.43× PACTOR-4's 5512 bps raw, at less SNR)".
   - After: "7881 bps @ +15.8 dB in ~3.24 kHz (RRC 0.35) = **2.43 bps/Hz vs PACTOR-4's 2.30
     — a ~6% spectral-efficiency edge in sim**; the raw-bps ratio is 1.43× only because the
     signal occupies 35% more bandwidth." (AWGN, no multipath — see #2.)

2. **Effective-on-text — 14.4 → ~11.8 kbps.**
   - Before (`RESULTS.md:68`): "~14.4 kbps effective … 7881 × ~1.8× best-of compression".
   - After: "~11.8 kbps effective on **held-out** text (1.50×); the 1.83×/14.4 figure used a
     dictionary trained on the test corpus. Compressed-vs-compressed this is ~a wash with
     PACTOR-4's fielded 10.5 kbps." Rebuild `_HAM_DICT` from a disjoint corpus.

3. **Floor "matched" — add the acquisition qualifier.**
   - Before (`RESULTS.md:100`): "Low-SNR floor | −20 dB | **matched** (−20/−21) …".
   - After: "matched at **−18 dB self-acquiring** (measured, ~20% FER ARQ point), −14 dB
     error-free self-acquiring, −20/−21 dB genie-sync. PACTOR-4's −20 is a self-acquiring
     link figure." (Self-acquire measured: 55/60 FER at −20.)

4. **Deep floor — reframe "10 dB below PACTOR-4".**
   - Before (`RESULTS.md:100`, `floor_mode_rethink.md:430`): "−30 dB … 10 dB below PACTOR-4 …
     WSPR/JT territory".
   - After: "reaches a simulated −30 dB at 0.06 bps — **WSPR-class depth (−30 dB@4k = WSPR's
     −28@2.5k) on 10 Hz flutter that WSPR's 683 ms symbols cannot survive**. It is 85% airtime
     (Eb/N0 ≈ +18 dB, ~9 dB less power-efficient per bit than WSPR), not a coding advance, and
     needs genie sync + multi-hour frames — a waveform bound, not yet a link." Add a
     frame-duration column to the deep rungs.

5. **Speed ceiling — flag it's AWGN-only.**
   - Before (`RESULTS.md` speed table): rungs tagged `sim`.
   - After: tag `sim (AWGN, no multipath)` and add: "64-QAM has not decoded through fading
     anywhere; the error-free **fading** ceiling is 16-QAM r3/4 (~3164 bps sound-card bench)."

6. **ARQ capstone — clarify the cache replay.**
   - Before (`RESULTS.md:83`): "Full adaptive-rate ARQ end-to-end | `RF-bench`".
   - After: "each PHY frame crossed real RF once (bit-exact); the **adaptive sequencing
     (fade schedule, retransmit, SNR feedback) was replayed in software** over the cached
     captures — not a live adaptive RF run." Consider a distinct tag (`RF-bench (replay)`).

7. **E2 SSB-chain floor — −5 → −4 dB.**
   - Before (`RESULTS.md:37-38`): "both decode to −4 to −5 dB", "breakpoint ≈ −5 dB … on the
     sim curve".
   - After: "sim floor = **−4 dB** (fine grid, 40 trials; 0% decode at −5), ~1 dB above the
     BPSK finite-length Shannon limit (−5.05 dB@4k). The real SSB-chain penalty is ≤1 dB
     **pending a recalibrated measurement** — the earlier −5 edge came from a 2.5 s power
     window around a 1.5 s burst (up to +2.2 dB flattery), which made the real chain read
     better than ideal AWGN."

**What does *not* change (the review also found strengths — keep these):** the sim physics is
sound (no Shannon violations, calibration correct); the ~6% bps/Hz edge is real in sim; the
unique wide adaptive span is real; the floor mode is now *measured* robust to individual
sferics and short QRM (defends the AWGN methodology for the common case); a quiet HF band
really is Gaussian (measured across all 10 bands); and the one real noise vulnerability has a
validated one-line fix. The maturity gap ("no real HF yet") was already stated honestly.

**Positioning shift, in one line each:**
- **vs PACTOR-4:** from "1.4× faster, 10 dB deeper" to "**comparable spectral efficiency
  (~6% edge in sim), uniquely wide adaptive span, open + $3 hardware**; deep-floor mode hits
  WSPR-class depth on fast-fading paths the beacon modes can't use." Maturity gap unchanged.
- **vs VARA:** the single-carrier bet is a defensible **trade**, not a demonstrated win — with a
  measured cost and a fix: raw co-channel QRM tolerance ≈ +6 dB SIR (hard cliff), **recovered to
  ~0 dB SIR by the shipped excision notch** (`excise_qrm`), closing most of the gap to OFDM for
  narrowband interferers; genuinely wideband QRM still favors OFDM/bit-loading. Don't claim
  "comparable-to-faster" until the HW-in-the-loop goodput test (Watterson playback, delivered
  goodput incl. retries) exists — the one experiment that would actually settle
  single-carrier-turbo vs OFDM, and it has never been run.

## The honest headline that survives all six

> An open, single-carrier HF PHY with a uniquely wide adaptive span, ~6% better spectral
> efficiency than PACTOR-4 in simulation, and WSPR-class floor depth on fast-fading channels
> the weak-signal modes can't use — validated in simulation and on clean independently-clocked
> hardware, not yet on a real ionospheric path, with deep-floor acquisition still the open
> engineering item.
