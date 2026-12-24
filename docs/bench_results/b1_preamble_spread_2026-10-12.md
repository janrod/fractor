# C-disp option B's falsifier fires on the 2026-10-09 captures (2026-10-12)

Dated record; not edited after the fact. Evidence class `real-HF` (the 2026-10-09 40 m KiwiSDR
captures), processed offline. Harness `scripts/run_b1_preamble_spread.py`; rows
`results/b1_preamble_2026-10-12/rows.json`. PRD [`prd_delay_spread_gate_2026-10-09.md`](../reference/prd_delay_spread_gate_2026-10-09.md)
(owner 2026-10-09: research and design only; this is an offline instrument, nothing in the station).

**Falsifier, written in the PRD before any run (§5 B):** the estimator fails if it does not separate
the 07:30 flights (rung 4 decoded) from the 08:30+ flights — the gap between their medians smaller
than the estimator's spread within a flight.

**The estimator, station-feasible.** The full-reference extractor (`extract_sounding_channel`)
measures no channel on these weak captures: every coherent block falls under its correlation
threshold (`no_signal`), the A-ds blocker. So the estimate uses only what a station has for a frame
it may not decode: the receiver's own acquisition, then a least-squares fit of 24 taps (lead 4,
12 ms at 2000 Bd) over the 72-symbol preamble, the per-tap noise floor subtracted, and the energy
outside the best 6-tap window (the shipped span) in dB. 694 of 697 block × receiver estimates.

| SNR cut (dB@4k) | early ≤ 07:45 JST: n, median, IQR | late ≥ 08:30: n, median, IQR |
|---|---|---|
| all | 77, −2.9, −4.0…−2.4 | 334, −3.0, −5.0…−2.4 |
| ≥ −3 | 32, −2.8, −3.8…−2.4 | 112, −4.2, −7.0…−2.6 |
| ≥ 0 | 18, −2.7, −3.4…−2.3 | 40, −2.7, −3.9…−2.3 |

**Fired:** no separation at any SNR cut (the late flights read *less* dispersive at ≥ −3 dB).

**What it does separate, and why that is not enough.** The 6 decoded frames read −8.8 … −15.1 dB
(rms 1.9–3.6 symbols) against −2.7 dB for failed frames at the same SNR. A failed frame's preamble
fit cannot tell a dispersed channel from an acquisition locked on noise, so the separation is not
evidence of dispersion. And the premise has weakened: with today's decoder (rig passband + union,
`sounding_snr_passband_2026-10-11.md`) rung 4 decodes in both windows (07:29–07:37 ×3, 08:30–08:31
×3, 09:16–09:32 ×3), not only before 07:45.

**So:** C-disp option B is falsified as specified on these captures; with A (re-run 2026-10-11) and B2
also out, what gates the coherent rungs on a dispersive path is an on-air question — a strong,
known-dispersive path where frames are present and decodable (BACKLOG R-eq's on-air test).
