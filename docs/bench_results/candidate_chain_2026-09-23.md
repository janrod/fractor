# Acquisition and CFO alone do not kill the surface winners

**Evidence class:** `passband-sim`, AWGN. `scripts/run_candidate_through_chain.py`,
16 trials/point, 8 Hz CFO, single frame through `RungLink` (passband modem + own
acquisition preamble + CFO estimation).

## The question

C2b's AWGN column makes `lean-64qam-r34` the decisive goodput winner from +14 dB up —
3988 bps, **1.70×** the error-free pick, 100% of bootstrap resamples. But the surface
prices rungs through `build_qam_link`, which hands the receiver a frame already located.
The deployable has to **find** the frame and remove a carrier offset, and that gap has
killed a surface winner before: `wide-16qam` won the surface and went **0/6**.

So: is the 1.70× an artefact of the surface's easier receiver?

## The result

Through `RungLink` with a real acquisition preamble and 8 Hz of CFO, on AWGN:

| candidate | +10 | +14 | +18 | +22 | +26 |
|---|---|---|---|---|---|
| `lean-16qam-r35` (in-ladder control) | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |
| **`lean-64qam-r34`** | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |
| `wide-16qam-r78` | 16/16 | 16/16 | 16/16 | 15/16 | 16/16 |
| `lean-16qam-r34` | 16/16 | 16/16 | 16/16 | 16/16 | 16/16 |

**Acquisition and CFO are not what kills these candidates.** That removes one hypothesis
for the historic 0/6.

## Calibration, because a harness that has not decoded a known-good input proves nothing

Run against rungs whose floors are declared:

| rung | declared floor | FER ≤ 0.10 here |
|---|---|---|
| 8 | +0.0 | −4 dB |
| 4 | +3.0 | −3 dB |
| 0 | +12.0 | +6 dB |

Every rung decodes **4–6 dB below** its declared floor, consistently. That is the expected
direction and roughly the expected size: **the ladder's floors are declared on
`ccir_moderate` fading and this harness is AWGN.** A consistent offset across three
constellations is the signature of a sound convention; a scattered one would not be.

## What this does NOT establish

**That the 0/6 is overturned.** That result was measured on `good` **fading**, through the
full turn protocol, on a short 4 kB transfer where a retransmit storm exhausts the retry
budget (`STATUS.md`, 2026-09-07). This is a single frame on **AWGN**. The two are different
experiments and the earlier one is not contradicted — it is *narrowed*: whatever killed
`wide-16qam` was fading, the protocol, or the interaction, and **not** acquisition or CFO.

**That a 64-QAM rung should ship.** The AWGN column's 1.70× still applies only where a path
is clean, and 35% of sounding captures sat *above* 0.5 Hz Doppler. The remaining question is
the one this does not answer: these candidates through the chain **on fading**.

## An unreconciled discrepancy, flagged rather than explained away

P5's re-run puts 64-QAM r3/4 error-free at **+15.0 dB@4k on AWGN**; this harness has it
clean at **+10**. Both are AWGN, so the gap is geometry or convention, not channel — the two
harnesses use different block sizes and different SNR derivations (Es/N0 + a −3.01 dB offset
against direct `add_snr4k_noise` on real passband audio). It is **not** the framing preset:
the two `LEAN` dicts differ only in `n_taps` (3 against 4), which has nothing to equalize on
AWGN.

**Two things narrow it, and both point at P5's figure rather than this one.**

*The waterfall here is sharp and in the right place.* On a fine grid `lean-64qam-r34` reads
0/16 at +8 and 16/16 at +10 — a 2 dB cliff, which is what a non-fading channel should give
(`cliff_width_2026-09-23.md` measures `static` as the sharpest column at 0.76–0.87 dB).

*Capacity bounds it.* 64-QAM r3/4 carries 4.5 bits/symbol at 2000 Bd, so **2.25 bit/s/Hz in
4 kHz and Shannon is +5.75 dB@4k**. This harness sits **4.25 dB off capacity** — loose but
ordinary for a practical code with a turbo equalizer. P5's +15.0 would be **9.25 dB off**,
which is a lot for a purpose-built high-rate LDPC.

**Still not reconciled**, and this is a bound, not an answer. Until it is, treat the absolute
SNRs here as provisional and the *ordering* — all four candidates surviving acquisition and
CFO — as the result. The next step is to run both harnesses on one identical config and
compare intermediate quantities (noise variance, Es/N0, post-equalizer SNR) rather than
endpoints; `run_highrate_ldpc_validation`'s own grid also never located 16-QAM r1/2's
waterfall, which suggests its grid, not only its convention, is worth checking.

## A defect found during bring-up

The CFO was first applied as `(real_audio * exp(+j2πft)).real`, which is the sum of an
up-shifted and a down-shifted copy whose image cancels the signal. The in-ladder control
read **0/4 at +22 dB**, a rung that gives 4/4 at 0 Hz CFO and 4/4 once the shift goes
through `hilbert()`. Third occurrence of this class in the repo, and it generalises the
standing note: **any frequency shift of a real signal needs the analytic signal first**, not
only a down-mix. The known-good control is what caught it; without that row the harness
would have reported a plausible, expected-looking, wrong "does not survive the chain".


## On fading, the AWGN winner is last — and the reason is confounded

Same harness, `--profile moderate`, 64 trials/point, 8 Hz CFO.

| candidate | best FER | at |
|---|---|---|
| `safe-bpsk-r12` (rung 8's geometry, the control) | **0.219** | +10 |
| `lean-16qam-r35` | 0.344 | +18 |
| `wide-16qam-r78` | 0.469 | +22 |
| **`lean-64qam-r34`** | **0.609** | +26 |

**Not one reaches the ladder's FER ≤ 0.10 gate at any SNR**, and the ordering is monotonic
in constellation and rate: the rung that wins AWGN by 1.70× is last here, at 0.984 by +6 dB.

### Why this does not by itself condemn 64-QAM

**The control never reaches 0.10 either.** `safe-bpsk-r12` floors at 0.219 and is flat from
+10 to +26 — an error floor, not a waterfall. That is the **two-symbol timing defect**
reproducing faithfully (documented residual for rung 8 on fading: 0.238, collapsing to 0.056
under genie timing). Every absolute number in this table measures that defect as well as the
channel, exactly as `CLAUDE.md`'s health warning says of the surface's fading columns.

**And the defect is not neutral between the candidates — it penalises precisely the rungs
under test.** Genie timing recovers **+2.2 dB on rung 8 (BPSK)** but **+24.9 dB on rung 0
(16-QAM r3/4)**, because the coherent rungs are R=1 so two chips *is* two symbols
(`shipped_rung_genie_ladder_2026-09-22.md`). The observed ordering — BPSK best, 64-QAM worst
— is the same ordering the defect predicts on its own.

So the measurement says: **on the receiver as shipped, 64-QAM r3/4 is unusable on a fading
path.** It does not say the constellation is at fault. The two explanations are confounded,
and the confound favours the receiver.

### Which is exactly why C2b asks for the tap lead as a second column

The real lever named in the timing-defect entry is the **tap alignment of the channel
estimate** — `TurboLink._dd_channel` fits taps `0…n_taps−1` strictly causally, biasing the
receiver into the one direction its own estimator cannot represent, and fitting lags
`−P…L−1−P` instead is a **design gate**. Until that column exists, a fading comparison of
high-constellation candidates cannot separate the waveform from the receiver.

**Practical reading for the gate today:** a 64-QAM rung should not ship. Its 1.70× exists
only on a channel the station has never measured (35% of sounding captures sat *above*
0.5 Hz Doppler), and on the fading channel it is the worst candidate on the receiver we
actually fly. Whether it deserves a second look is a question for after the tap-lead fix,
not before it.
