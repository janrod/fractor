# Multi-receiver passive sounding campaign — 2026-09-18/19 overnight

**Evidence class:** `real-HF`, with the scope line read first.

**Scope.** This measures **channels**, over real ionospheric paths, with GPS-disciplined
receiving equipment. It is not a Fractor link result: nothing was transmitted, nothing decoded,
no rung exercised. Fractor's own `real-HF` rows stay empty — that is the active leg's job
(`docs/reference/prd_channel_sounding.md` §3).

**The honest summary.** The deliverable is a set of **calibrated instruments**, each with a
measured false-alarm rate. The measurements are real but secondary, because nine apparent
findings died to their own controls before anything survived — see "What the controls killed".
Read any number here together with its guard.

## Method

One transmitter's carrier, captured simultaneously on GPS-disciplined public KiwiSDR
receivers, repeated on an interval. Every receiver hearing a given time station is the far end
of a different path from that one transmitter, so the roster is a distance ladder of real
paths obtained without transmitting anything (PRD §5.1).

- Harness `scripts/run_sounding_campaign.py`; analysis `scripts/analyze_sounding_campaign.py`;
  recomputation from raw IQ `scripts/reanalyze_sounding_captures.py`.
- Transmitter **BPM** (Pucheng, China) on 10.000 and 5.000 MHz; **RWM** (Taldom) on 9.996 MHz
  in session A only, for the reason in §RWM below.
- AGC **off** at fixed gain, noise blanker off, IQ with GNSS timestamps, raw captures kept.
- Three sessions: **A** 14:35–15:05 UTC (8 receivers, RWM + BPM10), **B** 15:07–15:57
  (8 receivers, BPM10 + BPM5), **C** from 15:57 (the four receivers that ever produced a
  usable capture, 400 s captures). Five of the original eight never produced one; each failure
  costs a 270 s timeout, so session C traded roster breadth for depth.

**66 captures, 51 usable (77%).** Rejections: 7 `offset`, 3 `no_carrier`, 3 `thin`,
1 `short`, 1 `disagree`. Median independent fades per usable capture: **118**. Raw IQ kept
(843 MB), and every figure here is recomputed from it by
`scripts/reanalyze_sounding_captures.py` rather than taken from the campaign's own log — three
sessions, and recomputation moved four spread figures by more than 2× against what the code
running at the time recorded.

**One global sanity check worth stating first.** Envelope coefficient of variation across all
51 usable captures: **median 0.525**, against the Rayleigh closed form of 0.523. That is the
AGC check (PRD §8.1) passing on the whole corpus, not one capture.

## Results

### Every path moved, including the quiet one

The headline, and the one that needs no absolute calibration — it is a ratio of a path against
itself.

| path | km | captures | range (Hz) | ratio |
|---|---|---|---|---|
| BPM10 → philippines (equatorial) | 3018 | 10 | 0.027 – 2.428 | **88.8×** |
| BPM10 → fairbanks (auroral) | 7096 | 10 | 0.028 – 1.996 | **71.9×** |
| BPM10 → tokyo (mid-latitude) | 2707 | 10 | 0.033 – 0.873 | **26.6×** |
| BPM5 → tokyo | 2707 | 9 | 0.056 – 0.716 | 12.8× |
| BPM5 → philippines | 3018 | 9 | 0.209 – 1.333 | 6.4× |

Over roughly three hours, **no path stayed inside a single CCIR profile band.** The equatorial
and auroral paths each crossed from below `good` (0.1 Hz) to above `poor` (1.0 Hz). Even the
quiet mid-latitude path — the one that spent most of the night at 0.03–0.08 Hz — reached
0.873 Hz. Figure: `results/plots/spread_vs_round.png`.

Watterson's paper claims validity while conditions are stationary, over windows of about ten
minutes. On this evidence the profiles describe *moments*, not paths.

**Within one capture, by contrast, the channel is much steadier.** The best-supported record in
the set — 400 s auroral, 2131 independent fades — gave an interquartile window ratio of 1.30
against a static-channel floor of 1.15. So: **stationary over minutes, moving by tens of times
over the hour.** That is a usable engineering statement — a session lasting a few minutes sees
a fixed channel; the rate controller's seed does not survive to the next session.

### The Doppler spectrum is not Gaussian

`channel_sim.watterson` gives every tap a Gaussian-shaped Doppler spectrum. Nothing in this
repo had checked it against a real path.

Against a control matched in width (a *true* Gaussian process scores non-zero, and more as it
widens, because a fixed analysis band resolves a wide spectrum less well):

| σ (Hz) | control | measured | ratio |
|---|---|---|---|
| 0.18 | 0.007 | 0.042 | 6× |
| 0.40 | 0.023 | 0.166–0.168 | 7× |
| 0.65 | 0.028 | 0.222–0.238 | 8× |
| 0.92 | 0.039 | 0.215–0.230 | 6× |
| 1.20 | 0.051 | 0.220–0.252 | 4–5× |

Every width, every path, both carrier frequencies, including the quiet mid-latitude path.
Median residual 0.178 against a control of 0.044.

**And it is the diffuse spectrum, not a specular line.** A specular component — which
Watterson's Rayleigh taps have no term for — would be the gentler explanation. It does not fit:
the correlation between residual and Rician K is +0.22 across 27 captures, and the **fifteen
captures with K = 0.00**, no detectable dominant ray at all, still score 2.1–7.5× their control
(median 5.6). The Rician captures sit slightly higher (7.2), consistent with a line adding to
the departure rather than causing it.

### What the wrong shape costs: correlation decays faster than the model says

The operational form of the same finding, and no longer a hypothesis. The lag-domain
correlation `|R(τ)|` is what decides whether a channel estimate is still valid a pilot later,
so it is measured directly against the closed form the whole repo uses,
`exp(-2π²σ_f²τ²)`, with `σ_f` from the same fit the station's own estimator performs. Lags are
in coherence times so paths of different speed compare.

| lag | measured / predicted (median, n=32) | range |
|---|---|---|
| 0.25 Tc | **0.85** | 0.34–1.00 |
| 0.50 Tc | **0.78** | 0.37–1.03 |
| 1.00 Tc | **0.84** | 0.51–1.01 |

**The control is what stops this being circular**: σ comes from fitting a Gaussian to the very
`|R|` the ratio is then taken against, so the pipeline could return a bias by construction. Fed
a genuinely Gaussian process it returns **0.99–1.01** at every lag, across spreads 0.06–2.0 Hz
(10 seeds per point, 400 s records).

So at half a coherence time the model predicts 0.84 and the channel delivers about **0.66** —
roughly 20% less correlation than simulated, and the ratio is at or below 1.0 in nearly every
capture. Pilot spacing and the rate-control surfaces were both tuned against the model that
predicts 0.84. Whether that margin matters is a sim question (`modem.carrier_channel.
correlation_vs_gaussian` is the measurement; the experiment would replay a measured spectrum
against the shipped pilot spacing), and its conclusion would be a separate gate.

### Doppler shift is not zero

Every `channel_sim` profile sets the per-tap shift to exactly 0.000. Measured, with the
estimator's statistical error combined with a 0.03 Hz systematic floor:

- |shift|: n=51, median **0.305 Hz**, p90 0.858 Hz, max 1.631 Hz.
- **42 of 51 captures show a shift at ≥3σ.** The largest are +1.378 Hz on the auroral path and
  +1.142 Hz on the equatorial one; one auroral capture reads +1.045 Hz with the spectral peak
  independently at +1.02 Hz.

**What this does *not* mean.** A bulk shift is exactly what the receiver's CFO tracking
removes. It matters only if two hops arrive with *different* shifts, which no single correction
fits — and there is **no evidence of that**: every clean capture shows a single Doppler mode at
0.2 Hz resolution. That is a null result on the row that would actually hurt, and mildly good
news for the design.

### Distance

`results/plots/spread_vs_distance.png`. With spread on a given path moving by up to 88× within
the campaign, a spread-against-distance surface built from a few hours of captures is not
meaningful, and none is claimed. What the ladder did establish is that the *variability* differs
by path type — equatorial and auroral paths swung 70–90×, the mid-latitude path 27×, and the
mid-latitude path spent most of the night an order of magnitude quieter than the others.

## What the controls killed

Nine apparent findings, each of which looked publishable:

| claim | control | truth |
|---|---|---|
| "spread 10.298 Hz, shift 8.718 Hz" | carrier presence 10.9 dB | empty channel, pure noise |
| RWM spread 13.162 Hz | passband sweep | 0.284 Hz — the rest was its own 10 Hz pulse train |
| "4.1× within-capture change" | fades per window < 1 | estimator scatter |
| "2–4 Doppler modes, 0.15–1.9 Hz apart" | known single-mode channel gave a median of **four** | periodogram noise |
| "37606× non-stationarity" | — | division by a zero spread ("no fading seen") |
| "269× within-capture change" | 38 windows steady at 1.6–2.5 Hz | two dropout windows driving max/min |
| shift −3.830 Hz at 115σ | peak at −39 Hz | an interferer inside the passband |
| shift −2.987 Hz | peak +0.80 vs shift −2.99 | a weaker coherent interferer rotating the autocorrelation |
| spreads of 27.9 and 34.7 Hz (24 h corpus) | ±5·fd did not fit inside the analysis band | empty channel — see below |

The guards those produced are in `modem/carrier_channel.py` and
`scripts/run_carrier_doppler.py`, each with its measured false-alarm rate as a test.

### The ninth, and why the presence gate did not catch it

Two captures in the 24 h diurnal corpus reported **27.9 Hz and 34.7 Hz**, and both cleared the
20 dB presence gate at 20.8 and 21.4 dB. Read back from the raw IQ, the Thailand record sits
**flat at −76 dB across all ten tenths of its 300 s** and spreads its gain-process power evenly
over the full ±100 Hz band. There is no carrier in it at all.

Driven from synthetic ground truth, the failure is **a cliff, not a slope**. The spread
estimator is *exact down to −15 dB gain SNR* and completely unmoved by added white noise —
noise contributes a delta at lag zero while the fit reads the decay over nonzero lags. Below
about −20 dB it shatters, and on pure noise it returns anywhere in **0–92 Hz** (median 10.2,
60 realisations) depending only on which realisation it saw.

`carrier_presence_db` did not catch this because it measures peak-over-median spectral density
— *is there a narrow spectral peak* — and a receiver birdie is one. It was never a
carrier-presence test on a spurry SDR, and raising its threshold would not have fixed it.

**The guard that works is a resolution criterion, not a signal-quality one**
(`modem.carrier_channel.spread_is_resolvable`): a credible spread must leave ±5·fd inside the
band that measured it, so `fd ≤ gain_fs/10` — 20 Hz at the 200 Hz gain rate, 10 Hz at 100 Hz.
It is exact and has no tuned threshold. The corpus's widest real spread is 2.757 Hz, so the
gate clears the data by 7×.

**It is a partial defence, and nothing downstream may treat it as more.** It catches 38% of
pure-noise records; 28% of them report something under 3 Hz that no test can distinguish from
a measurement. "Passed the gate" means *this failure was not detected*, never *this is a
carrier*.

Four other candidate guards were built and rejected, recorded here so they are not retried:
envelope cv (rejects genuine Rician paths and still admits the bad records), spectral
concentration inside ±fd (depends on the very fd under suspicion, and contradicts this
campaign's own non-Gaussian finding), the same concentration scored as a multiple of the
white-noise fraction (depends on fd/band, so one threshold means different things at different
spreads — it would have rejected a genuine 30 Hz auroral path), and spectral flatness (a
continuum with no gap, and the real bad records score *below* the synthetic cliff because a
receiver's passband is not white).

**The method limit this exposes.** A 200 Hz gain process cannot measure a CCIR `disturbed`
path (30 Hz); that needs `gain_fs ≥ 300`, which is not free — the gain process then integrates
proportionally more noise, and on WWV/WWVH it would fold the 100 Hz subcarrier into the fading.
Within this campaign's band the ceiling is 20 Hz and nothing real came near it.

## Defects found, all on real data

| Defect | Symptom |
|---|---|
| `carrier_gain` returned the sample rate where it promised `dt_s` | every estimate scaled by 720 000× |
| `read_iq_wav` kept only the last `data` chunk | kiwirecorder writes one `kiwi`+`data` pair **per 512-sample block**; 512 samples of a million were reported as the whole record |
| `rician_k` returned `None` for ordinary Rayleigh paths | γ = 2 is the family's edge and sampling noise straddles it |
| quality gate counted snapshots | rate-dependent; a narrow passband yields few snapshots of a good capture |
| `MIN_SNAPSHOTS` compared against *raw IQ samples* in two tests | 512 raw samples is ~4 snapshots, not 512 |
| newest capture file taken, not largest | kiwirecorder can write more than one per session |
| round indices collide across sessions | one session's round 0 shared a time bucket with another's |
| the session tag was a filename *stem* | three sessions recomputed into their own directories all produced `captures_recomputed.jsonl`, collapsing them back into one series — the same collision arriving by another door |

## RWM, and why the "unambiguous" frequency was the unusable one

RWM was chosen for being unshared, while 10.000 MHz was flagged as a superposition risk (BPM,
WWV and WWVH share it). It inverted: **RWM's 10 Hz pulse train sits 3.8 dB below its carrier**,
so the default ±50 Hz passband read 13.162 Hz where the path measures 0.284. BPM measures
−45 dB at 10 Hz — clean. The passband is per-station now. RWM was also inaudible on nearly
every path (presence 11–20 dB), so session B replaced it with BPM 5 MHz.

The 5/10 MHz pairing was proposed as a physics cross-check (Doppler scales with carrier
frequency). It is **confounded** and should not be read as one: the carriers are captured in
sequence about 20 minutes apart, and these paths move by more than 10× on that timescale. Doing
it properly needs both frequencies captured simultaneously.

## What this can and cannot say

- It **cannot** say anything about delay spread. A carrier is one tone; delay resolution goes
  as 1/bandwidth. That is structural, and is what the active leg exists for.
- It **cannot** speak to ARQ, turn-taking or orchestration.
- **Path attribution on shared frequencies is not certain.** Rows state the station *aimed at*,
  never the one heard.
- Receiver siting is not our siting: a KiwiSDR's noise floor is not a deployed station's.
- Absolute spread values below ~20 independent fades are indicative only; 9 of 38 usable
  captures are in that class and are marked.

## Operating conditions

Captures truncate on a congested link: at 23:30 local in Japan a 150 s request returned
14–58 s; after local midnight the same request returned 83–91 s, and 400 s requests completed
in full. The GNSS stamps show short records are *contiguous* — they stop early and lose nothing
mid-stream — which is what makes them usable. One capture stalled and resumed repeatedly
(83.7 s of audio spanning 93.4 s, 162 small gaps); `contiguous_runs` recovered a 44.2 s clean
stretch from it rather than discarding the record.

## Follow-up: does any of this cost the modem?

Answered for the spectrum-shape finding, in
[`measured_vs_gaussian_2026-09-19.md`](measured_vs_gaussian_2026-09-19.md): **no measurable
cost, bounded under ~0.15 dB.** The captured processes were replayed against the Watterson
channel of the same 2-sigma width, paired on identical messages and noise; the FER difference
over 48 points is −0.0020 ± 0.0056. So the model's shape assumption is wrong about the
ionosphere and harmless to this receiver at rung 8 — which strengthens the published curves.

**The stationarity finding has NOT been chased the same way**, and it is the one more likely
to bite: a profile describes a moment, and rate control assumes a path holds still. That
experiment is not yet built.

## Next

- **Simultaneous two-frequency capture** to make the scaling check mean something.
- **A long capture during an active equatorial episode** (post-sunset local, 20:00–01:00) —
  when the path is at 1.3 Hz a 60 s record supports the within-capture test, which is the
  strongest form of the non-stationarity result.
- **The sim experiment** the non-Gaussian result motivates: replay a measured spectrum against
  the pilot spacing and see whether channel estimates go stale faster than the Gaussian model
  predicts.
