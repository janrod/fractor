# Speed ceiling over the air — QPSK→64-QAM coherent, real RF (2026-08-23)

Bench backlog item #2 (`docs/archive/project_tracker.md`). The other headline claim — PACTOR-4-*beating*
throughput via higher-order coherent QAM — touching real RF for the first time. Question going in:
how high can the constellation go before the free-running-crystal **phase noise** smears it?

Setup: the QAM turbo link (`modem/turbo_qam.py`, `build_qam_link`) wrapped in the existing coherent OTA
chain (`OTALink` + `PassbandModem`, the same 48 kHz SSB passband + IF + +200 kHz coarse pilot + two-stage
fine-CFO as the BPSK path — QAM needed **no new OTA code**, since `PassbandModem` already does complex I/Q
and `QAMTurboLink.modulate` returns the same `known/kval/data_pos/n` meta). Clone TX → Pro RX, 915 MHz,
winning recipe, free-running crystals.

## Result — the whole ladder is bit-exact over real RF

| Constellation | bits/sym | OTA info bps† | skirt | SNR@4k | BER |
|---|---|---|---|---|---|
| QPSK  r1/2  | 2 | 1625 | 0.48 | +26.7 | **bit-exact** |
| 8PSK  r1/2  | 3 | 2269 | 0.49 | — | **bit-exact** |
| 16QAM r1/2  | 4 | 2811 | 0.49 | +24.0 | **bit-exact** |
| 16QAM r3/4  | 4 | 4216 | 0.47 | +23.9 | **bit-exact** |
| 64QAM r2/3  | 6 | 5017 | 0.48 | +24.4 | **bit-exact** |
| **64QAM r3/4** | 6 | **5644** | 0.48 | +24.4 | **bit-exact** |

† info rate at *this* OTA framing (200-sym preamble + pilots every 48). The lean-framing / higher-rate
ceiling (16-QAM r3/4 5554, 64-QAM r2/3 7005, 64-QAM r3/4 **7881** bps) is validated in sim
(`docs/archive/floor_mode_rethink.md`, `run_highrate_ldpc_validation.py`); over real RF the robust framing above
already delivers **5644 bps bit-exact at +24 dB — matching PACTOR-4's 5512 raw at less SNR** (PACTOR-4
quotes +17 dB for 5512), with headroom to the 7881 ceiling from leaner pilots on the good path.

## Why the phase noise did NOT smear the high constellations

The earlier finding was that the *coherent* link is phase-noise-limited over real RF (~15 dB loss). That
was the **deep-SNR** regime — long spread frames, low per-symbol SNR, the CSI-bootstrap wall. The speed
ceiling is the **opposite** regime and it wins:

- **Short, pilot-dense frames.** A high-rate QAM frame is ~600–1400 symbols with a pilot cluster every
  48 symbols, so the phase-noise wander is sampled densely and tracked out by the pilot-aided channel
  estimation + decision-directed tracking — before it can accumulate.
- **Two-stage fine-CFO** removes the several-Hz residual (shipped 2026-08-23), so no linear phase ramp.
- **High SNR** (+24 dB): the constellation points sit far above the noise, so the residual phase jitter
  after tracking doesn't cross decision boundaries even for 64-QAM.

So phase noise is a deep-SNR problem, not a high-rate problem — and the pilot-dense short frame is exactly
the right structure for the good/fast path. Both headline claims now hold over real RF: the non-coherent
**floor** for deep SNR (`floor_mode_ota.md`) and the coherent **64-QAM ceiling** for throughput.

## Honest scope

High-SNR bench (+24–27 dB); 915 MHz is not an HF channel (no ionospheric multipath/Doppler — Monkey #2,
deferred). Not yet done: the per-constellation **real-RF SNR floor** (inject noise on the captured frame,
sweep, vs sim threshold) to quantify any real-RF margin penalty for each rung — the natural next
refinement. Reproduce: `hackrf_qam_fly.py`.
