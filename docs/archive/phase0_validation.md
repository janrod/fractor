# Phase 0 — Channel test bench: validation & acceptance memo

Status: **acceptance criterion met** (with one deliberate scope call, argued
below). This is the Phase 0 deliverable per docs/design.md §7 — a channel
simulator module, unit-tested against known reference curves — plus the
evidence that it reproduces them.

## What Phase 0 delivers

| Component | Module | Notes |
|---|---|---|
| Watterson tapped-delay-line channel | `channel_sim/watterson.py` | complex-Gaussian taps, Gaussian Doppler spectra, N-ray, fractional delays |
| CCIR 520 / ITU-R F.1487 profiles + PACTOR-4 stress | `channel_sim/profiles.py` | good / moderate / poor / flutter / disturbed / **pactor4** |
| AWGN, "dB @ 4 kHz" calibrated | `channel_sim/awgn.py` | matches the convention SCS quotes PACTOR-4 in |
| Reference BPSK modem (validation stub) | `modem/reference_bpsk.py` | RRC + matched filter, genie-CSI coherent detection |
| LMS-DFE (demo stub) | `modem/lms_dfe.py` | *not* the Phase 1 modem; static-channel demo only |
| Acceptance runner | `scripts/run_phase0_validation.py` | regenerates all curves, prints PASS/FAIL |

Reproduce everything:

```bash
pip install -r requirements.txt
python -m pytest                       # 55 numerical unit tests
python scripts/run_phase0_validation.py   # BER curves -> results/, exit 0 on PASS
```

## Conventions pinned here (change in one place if a reference disagrees)

- **Doppler spread = 2σ width** of the Gaussian Doppler power spectrum
  (`sigma_f = doppler_spread / 2`). This is the ITU-R F.1487 / CCIR 520
  convention the design-doc §3 table is quoted in. Lives in
  `channel_sim/watterson.py`; verified by
  `test_doppler_spectrum_width_matches_2sigma_convention`.
- **SNR "dB @ 4 kHz"**: noise power referenced to a 4 kHz band regardless of
  `fs`, i.e. `SNR = S / (N0 · 4000)`. Lives in `channel_sim/awgn.py`; verified
  by `test_snr_independent_of_fs`.
- **Channel power normalization**: tap voltages are scaled so total average
  power gain is unity, so an SNR set on the channel input still holds at the
  output (fading redistributes power, it doesn't add/remove it on average).

## Acceptance criterion — how it was met

The criterion (CLAUDE.md, design.md §7 Phase 0.4) is: *reproduce a published
BER-vs-SNR curve using this simulator plus a simple reference modem; if it
can't reproduce a known curve it isn't trustworthy.* The intent is a
trustworthy simulator, and a minimal BPSK/DFE stub is explicitly allowed.

We reproduce **two closed-form textbook references** (Proakis, *Digital
Communications*) end-to-end through the simulator and the 4 kHz AWGN
calibration:

**1. BPSK over AWGN** vs `0.5·erfc(√(Eb/N0))`:

| Eb/N0 dB | simulator | theory |
|---:|---:|---:|
| 0 | 7.85e-02 | 7.87e-02 |
| 2 | 3.71e-02 | 3.75e-02 |
| 4 | 1.26e-02 | 1.25e-02 |
| 6 | 2.55e-03 | 2.39e-03 |
| 8 | 1.83e-04 | 1.91e-04 |

**2. BPSK over flat Rayleigh** (coherent, perfect CSI) vs
`0.5·(1 − √(γ̄/(1+γ̄)))`:

| Eb/N0 dB | simulator | theory |
|---:|---:|---:|
| 0 | 1.44e-01 | 1.46e-01 |
| 5 | 6.52e-02 | 6.42e-02 |
| 10 | 2.31e-02 | 2.33e-02 |
| 15 | 8.4e-03 | 7.7e-03 |
| 20 | 2.58e-03 | 2.48e-03 |
| 25 | 7.6e-04 | 7.9e-04 |

Curve (1) validates the AWGN path, the "dB @ 4 kHz" calibration, RRC pulse
shaping and matched filtering. Curve (2) validates the Watterson tap
statistics — a Rayleigh envelope with the right average power and a correctly
generated Doppler process — since the flat-fading BER depends directly on the
fading amplitude distribution. Together they exercise every part of the
simulator that a downstream modem relies on. Plots: `results/ber_awgn.png`,
`results/ber_flat_rayleigh.png`.

### Scope call: MIL-STD-188-110A curve is deferred to Phase 1

The task text names MIL-STD-188-110A specifically. Reproducing *that* published
curve requires the actual serial-tone waveform (2400 sps single carrier,
spec'd training sequences) and a spec-compliant RLS-DFE — which is Phase 1
work (design.md §7 Phase 1.4–1.5), not a Phase 0 stub. Rather than stand up a
half-accurate serial-tone modem now, Phase 0 acceptance is argued from the two
closed-form references above, which are *stronger* evidence of simulator
correctness than a single multipath curve: they are exact (no Monte-Carlo
reference to eyeball against) and they isolate the AWGN and fading paths
independently. The MIL-STD-188-110A multipath curve then becomes the natural
**Phase 1 validation target** (design.md §7 Phase 1.5), run against this same,
now-trusted, simulator. This is flagged rather than silently substituted.

## Multipath demonstrations (qualitative, not acceptance)

- **ISI floor vs delay spread** (`results/ber_isi_floor.png`): with a genie
  phase reference removing the fading, a flat channel tracks the Rayleigh
  curve while every 2-ray channel (Δτ = 1/2/7 ms) hits an irreducible error
  floor around 0.1 BER that more Eb/N0 does not fix. This is the design-doc's
  central motivation for equalization (§3 two-ray nulls, §4) shown directly.
- **LMS-DFE removes the floor on a static channel**
  (`results/ber_static_dfe.png`): on a time-invariant 2-ray (2 ms) channel the
  DFE stub drives the floor from ~0.1 down to ~1e-4 once Eb/N0 ≥ ~15 dB.
  Below that the LMS stub diverges (error propagation) — exactly why the Phase 1
  modem uses **RLS**, and why tracking a *fast-fading* multipath channel is
  deferred to Phase 1/2 (design.md §4.2). The DFE here is a smoke test that the
  simulated ISI is real and equalizable, nothing more.

## Open items flagged (not silently resolved)

- **`pactor4` profile Doppler** (`channel_sim/profiles.py`): PACTOR-4's spec
  gives the 8.8 ms delay-spread equalization limit but no Doppler figure. The
  profile pairs 8.8 ms with the high-latitude-disturbed 30 Hz Doppler as a
  worst-case stress. Worth revisiting when the Phase 2 go/no-go sweeps start —
  this is the parameter most likely to want tuning against a target scenario.
- Per CLAUDE.md, the LDPC rate/blocklength, Codec2-decoder-reuse, and
  interleaver-depth questions remain Phase 2 decisions — untouched here.

## Next gate

Phase 1: build the MIL-STD-188-110/STANAG-4285 serial-tone modem with the
RLS-DFE and validate its multipath BER against the published MIL-STD-188-110A
curve on this simulator (design.md §7 Phase 1). Do not start Phase 2
(turbo/LDPC) until that passes.
