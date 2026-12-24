# Decode speed: where a floor decode spends its time, and six decision-identical wins — 2026-09-29

**Why now.** On the 0 dB bench the responder took ~2.9 s to answer a burst (localize ~1.07 s,
decode 1–3 s over 13–16 slots) against a sender listen window of 3.08 s, so every 1.99 s coded
reply arrived too late (`ack_detected_bench_2026-09-29.md`). Owner: *"we are on very fast hardware
— this shouldn't take 2.9 seconds"*; *"attack the problem at its core, the way we design the
functions"*.

**Instrument.** `scripts/profile_floor_decode.py` reproduces the station's receive of an 8-frame
rung-8 burst (`AdaptiveLink(frac_spaced=True, n_taps=12)`, streaming slot count from the span) and
cProfiles it; `scripts/validate_fast_convolve.py` decodes a 96-window corpus (rungs 0/4/5/8, +20…−3
dB, T/2 and symbol-spaced, 3 seeds, 4 frames each) twice in separate processes and compares every
decision (decoded bits of every slot, SNR report, slots, passes). Process time, threads pinned;
ratios on this Mac, not a Pi budget.

**What the profile said.** SNR is not the cost: 8 frames in a tight window decode in 0.53 s at +20
dB and at −3 dB alike. The cost is window length and the code's shape — a 13-slot window takes
~3× a 9-slot one with every frame decoding — split three ways: the receive matched filter as a
direct `np.convolve` (0.37 s), 4368 small MMSE solves issued one at a time from a Python loop, and
the LDPC decoder's `ufunc.at` scatters.

| change | switch to restore | decisions vs before it |
|---|---|---|
| receive matched filters by overlap-add FFT (`modem.passband.rx_convolve`) | `FRACTOR_DIRECT_CONV=1` | 0 differences / 96 windows |
| T/2 MMSE design: one stacked `np.linalg.solve` for all blocks | `FRACTOR_EQ_LOOP=1` | 0 / 96 (outputs equal to 1e-14) |
| BP decoder without `ufunc.at` (`bincount`, `minimum.reduceat`) | `FRACTOR_BP_LEGACY=1` | 0 / 96; identical bits and iteration counts over 300 random decodes |
| channel estimate: one two-RHS `lstsq` for both T/2 branches | `FRACTOR_DD_TWO_LSTSQ=1` | 0 / 96 (1e-16) |
| timing tracker: all candidate offsets in one 2-D interp | `FRACTOR_TRACK_LOOP=1` | 0 / 96 (metric bit-identical) |
| **stop at the burst's announced `burst_len`** (`AdaptiveLink._burst_len_of`) | `FRACTOR_NO_BURST_STOP=1` | 0 / 96 |

**"Decision-identical" means over the corpus, not everywhere (corrected 2026-09-30).** The outputs
agree to rounding (≤ 1e-14 once the FFT runs in double; float32 capture audio had put it at ~1e-6
until `rx_convolve` promoted its inputs). Iterative decoding is chaotic at its threshold, though, so
a frame sitting exactly on the edge can flip. The merge suite found one: rung 3 at +1 dB in
`test_g4_a_dead_rung_is_left_and_never_re_commanded`, which decoded 0/9 on the direct path and
1–2/9 on the FFT path. That test now runs at −0.5 dB, where both paths agree.

**The structural one is the last.** The listen window is sized for the longest burst, so a burst
shorter than the window leaves slots of noise, and each ran a *failing* turbo decode to its
iteration limit — far dearer than a frame that converges in a few iterations. `_slot_extent_skip`
already skips empty tail slots by energy, but near the floor it (rightly) refuses to call a slot
empty, which is exactly where the bench responder was slow. Every frame v4 carries `burst_len`, so
once any frame of the burst decodes (converged + CRC), the slots past it are not decoded. It saves
nothing when no frame decodes; a skipped slot also no longer feeds noise to a Chase accumulator
(not exercised by the corpus, which builds a fresh link per window).

**Result, corpus decode process time (96 windows):** original **84.2 s** → first three 67.8 →
lstsq/tracker 62.3 → burst stop **45.9 s (−45% overall)**. Long window (rung 8, T/2 12 taps,
3 s pad each side, 12 slots), median of 3:

| burst | SNR | original tree | now |
|---|---|---|---|
| 8 frames | +20 dB | ~1.2 s | **0.18 s** |
| 8 frames | −2 dB | ~1.55 s | **0.21 s** |
| 8 frames | −4 dB (5–8 of 8 decode) | ~2.2 s | 0.66 s |
| 2 frames | −2 dB | 0.69 s (after the first five) | **0.09 s** |

("original" long-window figures are the 13-slot, 0.6 s-pad runs above; same order, not paired.)
Process time on this Mac, threads pinned, measured while a full test suite ran — ratios, not a Pi
budget. What this does to the bench's ~2.9 s reply latency at 0 dB is the thing to fly: the decode
share of it should fall several-fold, the localise share (~1 s) is untouched.

**Prior art — where the order-of-magnitude wins are.**
- *Layered (serial) LDPC schedule*: converges in ~half the iterations of the flooding schedule the
  decoder uses today ([arXiv 2510.01019](https://www.arxiv.org/pdf/2510.01019),
  [IEEE 4533261](https://ieeexplore.ieee.org/document/4533261/)). Receiver-only but changes decisions
  → measure FER, owner gate.
- *Reduced-complexity MMSE turbo equalization*: replace per-block covariance inverses with time
  averages (matrix-inversion-lemma iterations); frequency-domain turbo EQ grows ~log N but needs a
  cyclic prefix/unique word — a waveform change
  ([Dong, MILCOM 2006](http://web.ecs.baylor.edu/faculty/dong/paper/dong_milcom2006_1207.pdf)).
- *Implementation language*: FreeDV's OFDM modem (Octave-designed, C-deployed, LDPC) decodes at
  ~15% of one early-Raspberry-Pi core ([OZ9AEC](https://www.oz9aec.net/technology/dv/raspberry-pi-model-b-as-freedv-modem),
  [codec2 README_ofdm](https://github.com/drowe67/codec2/blob/main/README_ofdm.md)) — the case for the
  Rust port (G4, `prd_rust_port.md`), which this Python work de-risks rather than replaces.
