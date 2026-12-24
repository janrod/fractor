# G1 gap decomposition — the fading-channel ceiling per coherent rung (2026-10-22)

**Evidence class:** `theory` (the ceiling, Monte Carlo over `channel_sim`'s own tap process) beside
the existing `passband-sim` chain surface (the floors). Instrument: `scripts/run_g1_ceiling.py`.
BACKLOG "Later": *a gap decomposition for the coherent rungs' G1 shortfall (outage, receiver vs
genie, code)*.

## The question

G1 scores each coherent rung's `info_bps` against AWGN capacity at its FER ≤ 0.10 crossing on its
own fading regime. On a fading channel no system reaches AWGN capacity at FER 0.10: a codeword that
spans few coherence times is in outage in a deep fade, whatever its code. So the G1 shortfall
mixes two things, the channel and the implementation. This record separates them.

## Method, fixed before the sweep ran

For each coherent rung on each of `good` and `moderate`:

* **Ceiling.** The channel is `channel_sim`'s two-path equal-power Watterson profile (taps from
  `gaussian_doppler_process`, the generator every FER surface uses; total mean power 1, the
  transmit-power SNR convention). One realisation spans one codeword, `RungLink.burst_frame_period_s`
  (emitter truth: the block with its pilots). Its mutual information with Gaussian input, flat
  over the rung's −26 dB bandwidth `B`, is `B · mean_{t,f} log2(1 + snr_B |H(t,f)|²)`. The ceiling
  `S_out` is the SNR@4k at which that falls below `info_bps` in 10% of realisations: the lowest
  floor any receiver and any code could declare at FER ≤ 0.10 at this rate, block length and channel.
* **Shannon minimum** `S_sh`: the SNR@4k at which `info_bps` equals AWGN capacity in `B`.
* **Measured floors**, from `run_g1_scoring.score`: the fading floor `S_f` and the AWGN floor `S_a`
  (chain surface, shipped receiver).

Derived, all in dB:

* channel loss `S_out − S_sh` — what the fade costs a perfect system;
* AWGN implementation loss `L_a = S_a − S_sh` — code, constellation, pilots, framing, receiver;
* fading implementation loss `L_f = S_f − S_out`;
* **excess `E = L_f − L_a`** — what the receiver and code lose to the fade beyond what capacity says
  the fade must cost. Unharvested diversity, channel tracking, the equalizer on a selective channel.
* the best G1 score any system could reach at this rate and block, `info_bps / C(S_out)`.

## The decision rule, written before any number was read

* A rung **has a fading lever worth a PRD** if `E ≥ 2 dB` and `E ≥` its dB short of 30%: the excess
  alone would carry it over the bar.
* If `E < 1 dB` on every rung, the remaining G1 gap is the AWGN implementation loss plus the
  channel. Further fading work is a dead end, and the only lever left is the AWGN-level chain (code,
  pilots, framing), which P2 and the codeword sweeps have already priced.
* Between those, the rung is reported with its numbers and no verdict.
* A rung whose ideal score `info_bps / C(S_out)` is under 30% **cannot meet G1 at its rate and block
  length on that channel with any receiver**, and is reported as such.

Self-test first: with the Doppler at 0 and the delay at 0 (flat AWGN), `S_out` must equal `S_sh`
to 0.05 dB; on a single Rayleigh tap held static over the block, the 10% outage SNR must match the
closed form `S_sh + 10·log10(−1/ln 0.9)` (+9.77 dB, exact at every rate) to 0.3 dB.

## Results (`theory` ceiling, `passband-sim` floors; 8000 codewords per cell, seed 1)

Self-test passed first: the flat channel reproduces the Shannon minimum to 0.00 dB at three rates,
the static Rayleigh tap reproduces the +9.77 dB closed form to ±0.1 dB at 40 000 draws (both signs,
so noise, not bias), and the coded-modulation tables meet QPSK = 2 × BPSK(−3 dB) to 0.002 bit,
saturate at log2 M and meet Gaussian at −15 dB to ≤ 2.7%. `python scripts/run_g1_ceiling.py
--self-test`; pinned in `scripts/tests/test_g1_instruments.py`.

**Added after the first run, before its verdicts were read as findings.** The first table showed E
rising with constellation load (near 0 on the half-loaded rungs, +4.3 on 16-QAM r3/4). One plausible
cause is the Gaussian-input ceiling itself: it lets a strong bin carry unbounded bits, which no
finite constellation can. So a second ceiling uses each rung's own constellation (coded-modulation
capacity per bin at 2000 Bd, averaged over the Nyquist band; a multicarrier form, an approximation
for a single carrier with a turbo equalizer). The rule is applied to both. **The hypothesis is
falsified:** `E CM` is within 0.4 dB of `E` on every rung.

Own regime only (both regimes: `python scripts/run_g1_ceiling.py`):

| rung | const, block | short of 30% | ceiling Gauss / CM dB@4k | channel loss (Gauss) | ideal % C (Gauss / CM) | AWGN floor | fading floor | L_a | L_f | **E** / E CM | rule |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 15 | 64-QAM r2/3, 0.77 s | at the bar (30.0%) | +11.9 / +14.4 | 6.9 | 55.1 / 47.1% | +11.0 | +23.7 | 6.0 | 11.8 | **+5.8** / +5.7 | meets 30% (by 0.02 dB) |
| 0 | 16-QAM r3/4, 0.32 s | 2.2 | +8.4 / +10.2 | 6.5 | 49.6 / 42.9% | +7.1 | +17.9 | 5.2 | 9.5 | **+4.3** / +4.0 | **lever** |
| 1 | 8-PSK r1/2, 0.40 s | 2.5 | +3.9 / +4.9 | 6.2 | 40.8 / 36.6% | +0.9 | +9.3 | 3.3 | 5.4 | **+2.1** / +1.8 | between |
| 2 | 8-PSK r1/2, 0.53 s | 4.3 | +1.7 / +2.4 | 5.7 | 40.3 / 36.8% | +0.5 | +8.5 | 4.4 | 6.7 | **+2.3** / +2.0 | between |
| 12 | 16-QAM r1/2 4×, 1.45 s | 1.8 | +2.7 / +3.7 | 4.4 | 52.3 / 46.3% | +5.2 | +9.7 | 6.9 | 7.0 | **+0.1** / −0.2 | no lever |
| 11 | QPSK r1/2 4×, 2.23 s | 1.4 | +1.4 / +2.1 | 5.6 | 40.6 / 36.8% | −0.8 | +5.2 | 3.3 | 3.8 | **+0.4** / +0.2 | no lever |
| 13 | QPSK r1/2 4×, 2.82 s | 1.5 | −2.1 / −1.4 | 3.3 | 54.5 / 48.6% | −0.7 | +3.4 | 4.7 | 5.4 | **+0.7** / +0.3 | no lever |
| 3 | BPSK r1/2, 1.45 s | 3.8 | −4.9 / −3.8 | 4.0 | 44.4 / 35.7% | ≤ −2.0 | +1.0 | ≤ 7.0 | 6.0 | **≥ −1.0** | unknown (AWGN floor censored) |
| 10 | BPSK NR r1/4, 2.82 s | 4.3 | −9.2 / −8.7 | 2.8 | 54.3 / 48.5% | ≤ −2.0 | ≤ −2.0 | ≤ 10.0 | ≤ 7.2 | ? | unknown (both censored) |

Rungs 0, 1 and 15 are on `good`, the rest on `moderate`. Ceiling 95% intervals are ±0.1–0.2 dB (full table).

## What it says

1. **No coherent rung is barred from 30% by the channel.** Every rung's ideal score on its own regime is
   36–55% (constellation-constrained) at its rate and block length, so the bar is reachable in
   principle everywhere. This corrects the 2026-10-22 conversation's quick estimate, which held the
   channel static over the codeword and put the low-SNR rungs within 0.4–1 dB of their ceiling. With
   real block spans on `moderate`, rungs 3 and 10 have 44–54% ideal scores.
2. **The 4× twins 11 / 12 / 13 have no fading lever** (E ≤ 0.7 dB). On fading they lose only
   what their AWGN chain loses. Their 1.4–1.8 dB to the bar is AWGN-level implementation loss, 3.3–6.9 dB
   of it: the code, pilots, preamble and constellation. On rungs 12/13 the dense pilots (20 per 48)
   are measured load-bearing on fading (P2, [record](pilot_diet_2026-09-23.md)). By the rule, fading work on
   these rungs is a dead end.
3. **Rung 0 has a real 4 dB lever by the rule** (E +4.3, E CM +4.0, both ≥ its 2.2 dB gap). The
   2026-10-04 full-genie decomposition ([record](genie_ladder_shipped_rx_2026-10-04.md), `moderate`, a different
   delivery criterion) gives timing plus channel estimation ≤ 1.9 dB on this rung. That leaves ~2 dB
   structural. *Hypothesis, not measured:* r3/4 on a frequency-selective channel. A high-rate code
   cannot bridge the coded bits lost in a spectral notch, which the ceiling's ideal joint detector
   can. 4× codewords on rung 0 gained nothing on `good` (2026-10-10), which fits that reading.
4. **Rung 15 reaches 30.0% on `good`** at its +23.7 dB floor, 0.02 dB inside the bar. It is not in
   RESULTS' G1 table. Its E (+5.8) is the largest on the ladder, the same pattern as rung 0.
5. **Rungs 1 and 2 (8-PSK r1/2, short code) sit between**: E ≈ 2 dB, less than their 2.5 / 4.3 dB gap.
   Rung 2 is never the selected rung on `moderate` (RESULTS shape table).
6. **Rungs 3 and 10 are unresolved** because the chain surface's AWGN column stops at −2 dB. An AWGN row
   below −2 dB for these two rungs resolves them.

**Verdict on the question that started this:** G1 on the coherent family is not a dead horse in
principle, but most of it is for fading work. The one live fading lever is on the high-rate end
(rung 0, and rung 15 by the same pattern), worth ~2–4 dB against a 2.2 dB gap. Its next step is a
diagnosis, not a build: the rung-0 genie arms on `good`, and a same-rate lower-code-rate arm.
