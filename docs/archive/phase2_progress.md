# Phase 2 — Turbo equalization: progress memo

Status: **the core is built and validated on static channels.** The FEC engine
and the MMSE soft-IC turbo equalizer both work and are unit-tested; the turbo
loop demonstrably resolves severe ISI. What remains before the go/no-go gate is
integration with the *fading* Watterson channel (+ channel estimation) and the
−20 dB breakpoint sweep (§7 Phase 2.5/2.6).

> Decisions behind this phase (made with the user): NumPy belief-propagation
> decoder (not Codec2's C decoder — Phase 3 speed option); structured 802.11n
> QC-LDPC (802.11n over DVB-S2 because DVB-S2's 16200/64800-bit blocks are too
> long for ARQ latency); interleaver depth kept a *swept* parameter tied to
> Doppler, not fixed.

## What's built

| Component | Module | design.md |
|---|---|---|
| 802.11n rate-1/2 LDPC codec | `fec/ldpc.py`, `fec/wifi_matrices.py` | §7 Phase 2.2 |
| Min-sum belief-propagation decoder | `fec/bp_decoder.py` | §7 Phase 2.2 |
| Interleaver (seeded, depth = parameter) | `fec/interleaver.py` | §7 Phase 2.4 |
| MMSE soft-IC turbo equalizer (SISO) | `modem/turbo_eq.py` | §7 Phase 2.1 |
| Turbo loop driver (eq ↔ decoder) | `modem/turbo_eq.py` | §7 Phase 2.3 |
| Validation runners | `scripts/run_ldpc_validation.py`, `scripts/run_turbo_validation.py` | |

Run:

```bash
python scripts/run_ldpc_validation.py    # LDPC AWGN waterfall
python scripts/run_turbo_validation.py   # turbo gain on Proakis B
python -m pytest fec modem               # unit tests
```

## Validation

### LDPC codec (standalone, AWGN)
Encode/decode roundtrips; girth-6 verified (also the base-matrix transcription
check); AWGN waterfall thresholds at ~1.3 dB Eb/N0 with ~5.5 dB coding gain over
uncoded BPSK — the known 802.11n rate-1/2 behavior, which confirms the code and
decoder empirically. Details in the Phase 2.2 commit.

### Turbo equalizer (three closed-form limits)
The SISO equalizer is pinned by limits that catch any error:
- **no-ISI** channel → AWGN BER (matches `0.5·erfc(√(Es/N0))`);
- **iteration 0** (no a priori) → exactly a plain MMSE linear equalizer;
- **perfect a priori** → perfect interference cancellation (BER → 0).

Getting the soft-IC alignment right was the hard part — two bugs (a
convolution-vs-correlation filter-convention mismatch, and an L−1 decision-delay
offset) were caught precisely because the genie limit demands BER 0.

### Turbo loop (mechanism, static ISI)
On Proakis B `[0.407, 0.815, 0.407]` (a deep-spectral-null benchmark), rate-1/2
LDPC, interleaved:

| Eb/N0 | one-shot (it1) | turbo (it≥2) |
|---:|---:|---:|
| 6 dB | 7.7e-2 | 1.6e-2 (it3) |
| 7 dB | 1.9e-2 | **0** |
| 8 dB | 1.1e-3 | **0** |

Turbo iterations drive the error rate to zero ~2 dB earlier than a single pass;
the convergence curve at 6 dB falls 6.8e-2 → 2.8e-2 → 1.9e-2 → 8e-3 over the
first four iterations, then saturates — textbook turbo behavior. Below ~5 dB the
loop is under threshold and diverges (expected). The residual gap to the
ISI-free LDPC bound (~1.5 dB) is the cost of Proakis B's null; a linear turbo
equalizer narrows but does not fully close it.

## First fading integration (partial — the informative part)

`modem/channel_est.py` (least-squares channel estimation from training) plus
`scripts/run_fading_turbo_validation.py` give a first end-to-end run on the
*fading* Watterson channel: estimate the symbol-spaced channel from a leading
preamble, then turbo equalize/decode the data with that single estimate held
constant over the frame. Result (message BER, 6 turbo iters, ~1 s frame):

| CCIR profile | Doppler | turbo BER (4–14 dB) |
|---|---|---|
| good | 0.1 Hz | 0 (quasi-static, resolves cleanly) |
| moderate | 0.5 Hz | 0 |
| poor | 1 Hz | ~0.06–0.19 (marginal) |
| flutter | 10 Hz | ~0.5 (fails) |
| disturbed | 30 Hz | ~0.5 (fails) |

This is exactly the expected boundary: a single channel estimate is fine while
the channel is ~constant over a frame (slow fading) and goes stale under fast
fading — the FreeDV-700D problem (design.md §3). Channel estimation itself is
validated (`modem/tests/test_channel_est.py`): error scales as expected with
training length and SNR. (Runs at symbol rate, not through the RRC chain — an
intentional simplification to validate the *algorithm* on fading multipath.)

## Not yet done (the path to the go/no-go gate)

1. **Channel *tracking* for fast fading** (the main remaining engineering). Feed
   per-midamble channel estimates (the serial-tone frame already carries them)
   tracked/interpolated across the frame into a *time-varying* turbo equalizer,
   so flutter/disturbed stop failing. This is what turns the partial result
   above into a usable fast-fading modem.
2. **Interleaver depth vs Doppler sweep** (§7 Phase 2.4): with fading in the
   loop, sweep interleaver depth against Doppler coherence time — the direct fix
   for the FreeDV 700D trap (design.md §3).
3. **The −20 dB breakpoint sweep** (§7 Phase 2.5/2.6): SNR sweep across the full
   CCIR + PACTOR-4 channel set → BER/PER curves → compare to PACTOR-4's published
   floor. **This is the project's actual go/no-go decision** and does not exist
   yet.
4. Soft-output *DFE* variant / exact (per-symbol) MMSE, higher-order modulation —
   optimizations to consider only if the linear turbo equalizer's breakpoint
   curve is close but not competitive.

## Honest note

The hard, novel part the design doc warned about ("very complicated") is the
turbo equalizer, and its *mechanism* now works and is validated. But "works on a
known static ISI channel" is a necessary, not sufficient, condition — the
go/no-go answer requires it holding up on the fading channel at low SNR, which
is the next block of work. Nothing here yet says the project beats PACTOR-4;
it says the machinery to *ask* that question is now in place.
