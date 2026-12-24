# Coherent OTA depth squeeze — the limiter is tap over-fitting, not phase noise (2026-08-23)

Bench backlog item #3 (`docs/archive/project_tracker.md`). Goal: push the *coherent* BPSK link deeper in SNR
over real RF (free-running crystals), on the good capture (`/tmp/rx_freerun.iq`, skirt 0.567). Method:
noise-sweep the real-RF-captured frame (`inject_snr4k`, N=12–16) through the full receiver, varying
*receiver-side* settings (the captured symbols are fixed, so this isolates decode config from the frame).

## Finding 1 — matching n_taps to the channel recovers ~2 dB (the squeeze)

The premise (a new per-frame phase tracker) was **wrong**: the existing pilot + decision-directed
estimator already tracks the phase-noise wander (the complex channel tap absorbs phase). The real
limiter is **`n_taps` over-fitting a near-flat channel** — the default `n_taps=8` fits noise into ~6
empty delay taps, and the equalizer injects that noise back into the output.

```
SNR@4k:          +8   +4   +2   +0   -1   -2      (FER, N=16)
n_taps=1        4/16 4/16 4/16 9/16 14/16 16/16
n_taps=2        3/16 3/16 2/16 7/16 15/16 16/16   <- optimal for this (flat) channel
n_taps=3        3/16 3/16 2/16 8/16 15/16 16/16
n_taps=4        3/16 3/16 3/16 12/16 16/16 16/16

real-RF n_taps=8 : breaks at +1..+2 dB
real-RF n_taps=2 : floors at ~0 dB           => ~2 dB gain
sim (pristine)   : floors at -1 dB           => real-RF penalty now ~1 dB
```

Tap-thresholding the **DD** stage (`dd_tap_threshold` 0.15/0.30 on n_taps=8) does **not** substitute —
the **pilot-LS** interpolation is the bottleneck (it solves 8-tap LS at every cluster; the empty taps'
noise is already in). Only reducing `n_taps` itself (fewer LS DOF) recovers the gain. So the fix is
**match `n_taps` to the channel's delay spread** — 2 on the flat 915 MHz bench; more on real HF
multipath (which is why the default is 8).

**SHIPPED — adaptive tap selection** (`TurboLinkConfig.auto_taps`, `modem/turbo_link.py`): per frame,
estimate the pilot delay-power profile, keep the causal prefix of taps clearing *both* a fraction of the
peak *and* several × the noise floor (measured from the high-delay tail, so rising per-tap noise at low
SNR can't masquerade as taps), floored at 2 (RRC + fractional timing always spill the peak into ≥2 taps).
Validated: on the real-RF capture it auto-selects **L=2 and exactly matches fixed n_taps=2** (recovers the
full ~2 dB, floor +2 → ~0 dB); on a 3-ray multipath sim it keeps the significant echoes and decodes
identically to fixed n_taps=8 (safe). Off by default (== fixed n_taps); 403 tests pass incl. a new
`test_auto_taps_matches_channel_and_is_safe`. A channel-adaptive receiver sets `n_taps` generously (the
max) and turns this on.

## Finding 2 — the second ~2 dB was the timing TRACKER, not acquisition (SHIPPED)

The first guess (a low Schmidl-Cox metric on failures ⇒ acquisition mislock) was **wrong**. A precise
diagnosis: at every SNR down to −1 dB, **timing mislock is 0/20** — `frame_start` lands dead-on (the low
metric is a symptom of the noise realization, not a mistiming). Yet full-receive still failed 4–9/20 at
+4…0 dB. Forcing the exact frame start with **genie timing** (no tracker) decodes **0/20 down to 0 dB**,
breaking only at −1 (the sim floor). The one moving part between them is the **pilot-aided timing
*tracker*** (`_track_timing`, an LS drift ramp `a + b·k`). Toggling it is decisive:

```
SNR@4k:              +6   +4   +2   +0   -1
track_timing=True :  3/20 4/20 7/20 9/20 20/20
track_timing=False:  0/20 0/20 0/20 0/20 10/20   <- floor +2 -> ~0 dB, high-SNR floor gone
```

Cause: the frame's real drift is **sub-sample** (−7.6 ppm × ~3600 symbols ≈ 0.55 samples end-to-end), so
the tracker (built for two sound cards many ppm apart over long frames) has nothing real to track and its
LS ramp just fits pilot noise → corrupts the symbol positions.

**SHIPPED — self-validating gate** (`OTALink.receive` + `_timing_score`, `modem/otalink.py`): estimate
the ramp, but apply it only if it **improves the per-run pilot correlation** vs the fixed grid (scored as
per-run coherent magnitudes — phase-robust). It gates the tracker out when there is nothing to track
(recovers the floor + kills the high-SNR floor) and keeps it on genuine multi-ppm drift
(`test_clock_drift_tracked` 500/1000/1500 ppm still pass). New test
`test_timing_tracker_gated_off_without_drift`; 403 tests pass.

## Net (both fixes shipped)

Coherent BPSK over real RF now floors at **~0 dB SNR@4k** (was +2), ~1 dB from the sim floor, with the
high-SNR error floor eliminated — from two shipped, default-safe receiver fixes: **adaptive tap
selection** (`auto_taps`, Finding 1) and the **self-validating timing-tracker gate** (Finding 2). The
coherent link is **not phase-noise-limited on a good frame** — the earlier ~18 dB wall was the *marginal*
clone-TX frame (skirt 0.52) compounded by tap over-fitting and a spurious drift ramp. Acquisition was
*not* the limiter here (timing exact); the recurring "acquisition" theme is real for the floor mode but
this coherent floor was estimator/tracker over-fitting. Reproduce: `t9_taps` / `t10_track` methods.
