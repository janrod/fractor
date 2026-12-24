# S-agc, receiver half: two in-burst SNR candidates, both falsified (2026-10-19)

Dated record; not edited after the fact. Evidence: `sim` (AWGN through `RungLink(rung, frac_spaced=True)`) and
`RF-bench` captures (the IC-7300 parallel captures of sessions 131 and 150–153, [`s_agc_2026-10-19.md`](s_agc_2026-10-19.md)).
Owner 2026-10-19: build both S-agc fixes; the receiver half is a noise reference the AGC cannot inflate.

**Falsifiers, written before either run.** F1: on clean AWGN the in-burst estimate agrees with the gap estimate within
±0.5 dB (median) at 0–30 dB on rungs 0, 8, 24, 27, so selection does not move where the gap is right. F2: on the
slow-AGC CONNECT captures it reads within 1.5 dB of the directly measured SNR.

| candidate | F1 (AWGN, in-burst − gap) | F2 (real captures, in-burst − measured) | verdict |
|---|---|---|---|
| A: the equalizer output's error against the decoded symbols | −0.8 … −18.9 dB; saturates at +13…+17 dB whatever the SNR | — | fails F1 |
| B: the decision-directed channel fit's residual on the received samples | +0.3 … +0.6 dB (medians +0.45…+0.5) | −10.0, −10.7, −12.9 dB (reads +12.8…+16.0 against +23.3…+28.9) | fails F2 |

A carries the equalizer's own error floor (channel-estimate error, residual interference, the soft priors folded into
its output). B counts as noise everything the per-block linear channel fit does not model on a real rig path (phase
noise, filtering, nonlinearity), so it would under-report every real path by about 10 dB. Both deleted (retire by deletion).

Also seen and not concluded on: this offline replay's own gap estimate did not reproduce the station's live +32 dB on
two of the windows (it read +22, and +62 on a third), so the window cut here does not reproduce the station's gap;
the live inflation stands on the station's own records and the parallel captures' direct measurement.

What remains for the receiver half (an owner call): a gap taken where the AGC has settled (further from a loud burst,
or a longer gap), or a cap that trusts the gap no further than the rung's own measured ceiling.
