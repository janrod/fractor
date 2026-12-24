# T/2 on the deployed BPSK station waveform — and why it is not adopted (2026-08-27)

Evidence class: **`passband-sim`** (real acquisition / CFO / matched-filter chain, echo and
noise injected in the audio domain; no hardware).

The fractionally-spaced (T/2) receiver was built and proven on the QAM ladder and on real
sound cards ([`soundcard_frac_spaced.md`](soundcard_frac_spaced.md): 0/24 vs 22/24 under a
half-symbol echo at 16-QAM r7/8). The station that actually flies runs a *different* link —
`TurboLink` BPSK r1/2 — so none of that transfers by assertion. This is the measurement on the
waveform the radio will emit.

## The correction that made it possible

An earlier session recorded that wiring T/2 into the station "requires moving the station onto
the QAM PHY (a substantive change)". **That is wrong.** The T/2 equalizer core
(`modem/turbo_eq_fs.equalize_time_varying_fs`) is signature-compatible with the symbol-spaced
`equalize_time_varying`, LLR return included; only `modem/turbo_qam_fs.py`'s *wrapper* is
QAM-specific. `TurboLink.demodulate_fs` is therefore the same frame, code, spreading, pilots,
decoder and turbo schedule with one line changed — the existing pilot-LS and decision-directed
estimators run per polyphase branch, because each branch is an ordinary symbol-rate stream
through its own channel.

It is **receiver-only**: the transmitter is untouched, so a T/2 station and a symbol-spaced one
emit a bit-identical stream and interoperate, and one end of a live link may enable it alone
(`test_t2_and_symbol_spaced_decode_the_same_transmission`). That is the same property that let
the wide equalizer geometry ship.

## Result 1 — the resonance is real on this waveform, pre-FEC

Pre-FEC coded BER, read off `channel_llr` (the equalizer's output before any decoder feedback).
Echo amplitude 0.9, SNR@4k 2 dB, `n_taps` 8, 5 frames/point
(`scripts/run_frac_spaced_station_prefec.py`):

| echo delay (T) | symbol-spaced | T/2 | ratio |
|---|---|---|---|
| 0.00 | 0.0152 | 0.0181 | 0.84× |
| 0.25 | 0.0150 | 0.0165 | 0.91× |
| **0.50** | **0.0498** | **0.0347** | **1.44×** |
| 0.75 | 0.0824 | 0.1063 | 0.78× |
| 1.00 | 0.0508 | 0.0756 | 0.67× |
| 1.25 | 0.0356 | 0.0583 | 0.61× |
| 1.50 | 0.0692 | 0.0652 | 1.06× |

T/2 wins **only** at the half-symbol resonance, and loses 0.61–0.91× everywhere else. The loss
is the documented cost: T/2 fits two branch channels from the *same* pilot symbols, spending
estimation accuracy to buy fractional-delay immunity.

## Result 2 — post-FEC, the rate-1/2 code absorbs all of it

Delivery, same waveform, echo amplitude 0.9, SNR@4k 2 dB, `n_taps` 8, 8 frames/point
(`scripts/run_frac_spaced_station.py`), including a 4.8-symbol delay ≈ **2 ms**, a realistic HF
delay spread:

| echo delay (T) | symbol-spaced | T/2 |
|---|---|---|
| 0.00 | 8/8 | 8/8 |
| 0.50 | 8/8 | 8/8 |
| 1.50 | 8/8 | 8/8 |
| 4.80 (2 ms) | 7/8 | 7/8 |

Identical, point for point. A harder probe — echo amplitude 0.95 and **1.0** (a true spectral
null) at SNR@4k 0 and 2 dB, `n_taps` 8, 6 frames/point
(`scripts/run_frac_spaced_station_probe.py`) — pushes both receivers off 100% and still finds no
separation: **symbol-spaced 42/48, T/2 43/48**, matching at 7 of 8 points and one frame ahead at
the eighth. A tie, not a case for adoption.

## Verdict: built, tested, switchable, **not** adopted

At BPSK r1/2 the code hides the resonance the equalizer suffers, and away from the resonance
T/2 costs margin. So `--t2` exists on station v0.02 and defaults **off**. It is there for an
on-air A/B, and it is the receiver that should be reached for the moment the station moves to
the high-rate rungs, where the sound-card bench already measured it decisive.

The deferral decision the earlier session reached was right. Its stated reason was not, and that
matters: the capability is now in the tree, tested, and one flag away, rather than behind a PHY
port that was never actually required.

## Method notes (one of them earned)

- **The 4 kHz reference band is load-bearing.** The first version of this harness added AWGN
  over the full 48 kHz passband without the `(fs/2)/4000` factor, so every point measured
  **7.78 dB easier than its label** — enough to put both receivers at zero pre-FEC errors and
  make the comparison vacuous. The published numbers use the project convention
  (`radio.tnc.make_hf_channel`); `awgn_sigma()` in the sweep script is the shared implementation.
- **`n_taps` is a separate axis from fractional delay** and must not be confused with it. At a
  1.5-symbol echo, widening the tap budget 2 → 8 took symbol-spaced from 0.152 to 0.069 pre-FEC
  BER — **2.2×, far larger than anything T/2 does**. The station pins `n_taps=2`, which is right
  for a flat bench path and cannot span real HF multipath; see the open question in `CLAUDE.md`.
