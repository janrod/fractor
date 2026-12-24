# A data-aided in-burst SNR for the coherent rungs, prototyped: falsifier 1 holds, falsifier 2 fires as written (2026-11-23)

Dated record; not edited after the fact. Evidence class `sim`. Research for
[`prd_coherent_inburst_snr_2026-11-23.md`](../reference/prd_coherent_inburst_snr_2026-11-23.md) (draft, owner's gate);
nothing is built into the receiver. Script [`scripts/inburst_snr_proto.py`](../../scripts/inburst_snr_proto.py), run on
the Mac mini (main `2f6fc66`'s modem code, which no frame-driven step changes), 10 workers, BLAS pinned. Data:
`results/inburst_snr_2026-11-23/sweep{1,2}.jsonl` (untracked).

## The trial

Nine coherent rungs (0, 1, 2, 3, 10, 11, 12, 13, 15), each at 0, 4, 8, 12, 16, 20, 25 dB@4k, eight seeds, through AWGN
with an 8 Hz CFO (`radio.tnc.make_hf_channel`) and the CCIR `good`, `moderate`, `poor` Watterson profiles
(`channel_sim.profiles.make_profile`, single shot): 2016 frames keyed by `RungLink` (the symbol-spaced path, not the
station's T/2 default) and received by `RungLink.receive_burst`; 1583 decoded to the transmitted message. On each:

- `gap`: the shipped report (the frame keeps its full lead silence, so the 151 ms rule never withholds it);
- `inburst`: the demodulator's input refitted against the transmitted stream (what a CRC-valid frame re-encodes to)
  by the link's own per-block LS estimator (`QAMTurboLink._dd_channel`), the residual's variance (x N/(N−L)) as noise
  and the fitted power as signal, moved from the symbol band to 4 kHz by 10 log10(Rs/4000), the gap rule's own band;
  no constant fitted;
- `genie`: the channel's label, the average SNR.

## Results

**Sweep 1 (the link's default fit: its own lag window, weak taps zeroed).** AWGN agreed (median inburst − gap
−0.16…+0.05 dB per rung); every fading cell read 1–20 dB low. Diagnosed, not tuned: acquisition can lock to the later
of two paths, leaving the earlier one as a precursor outside the fit's lags, and the fit's tap threshold zeroes a weak
echo, so both count as noise. **Sweep 2** fits four extra lags before and after the link's own taps, with the
threshold off. This change was made after seeing sweep 1, and a spot check on 12 rung-3 frames preceded sweep 2.

| rung | AWGN: med ib−gap / p90 \|ib−gap\| | `good` | `moderate` | `poor` (med ib−gap / p90) |
|---|---|---|---|---|
| 0 | −0.02 / 0.25 | −0.12 / 0.46 | −0.27 / 0.88 | −0.38 / 2.41 |
| 1 | +0.05 / 0.27 | −0.08 / 0.38 | +0.04 / 0.81 | −0.04 / 1.89 |
| 2 | +0.12 / 0.32 | +0.12 / 0.44 | +0.16 / 0.64 | −0.11 / 1.85 |
| 3 | +0.09 / 0.24 | +0.02 / 0.39 | +0.04 / 0.74 | +0.04 / 1.75 |
| 10 | +0.05 / 0.22 | +0.04 / 0.32 | +0.01 / 0.67 | −0.08 / 1.71 |
| 11 | +0.06 / 0.23 | −0.01 / 0.39 | +0.02 / 0.59 | −0.09 / 1.76 |
| 12 | +0.02 / 0.21 | −0.10 / 0.31 | −0.09 / 0.80 | −0.25 / 2.19 |
| 13 | +0.06 / 0.21 | +0.06 / 0.42 | +0.01 / 0.65 | −0.13 / 1.86 |
| 15 | −0.05 / 0.37 | −0.14 / 0.45 | −0.39 / 1.01 | −1.56 / 3.04 (9 frames) |

- **Falsifier 1 holds** on every rung: medians within ±0.3 dB (−0.05…+0.12), p90 within 1.0 dB (0.21–0.37).
- **Falsifier 2 fires as written, on both clauses.** Against the genie's average SNR, the in-burst median misses
  ±0.5 dB on 20 of 27 fading cells and misses by more than the gap estimate does on 17. The clause was written against
  the wrong reference: a frame sees its own fade, not the average, and the gap estimate itself misses ±0.5 dB on 15 of
  the 27. Against the gap estimate, the scale the selector is calibrated on, the in-burst median sits within ±0.4 dB on
  26 of 27 fading cells; the exception is rung 15 on `poor` (−1.56 dB, 9 frames). The per-frame spread on `poor`
  (p90 1.7–3.0 dB) is the residual's model error on a 1 Hz, 2 ms channel.
- **Not measured:** the T/2 path the station runs, falsifiers 3–5 (no receiver change exists), real HF.

## What follows

The method reads the gap estimate's scale on AWGN from first principles, and tracks it on fading to the median
except on rung 15 `poor`. Falsifier 2 as registered fires. Whether to re-register it against the gap estimate rather
than the average-SNR genie is the owner's call, with the gate; a re-registered bar has to be written before any further
sweep.

## Addendum, same day 15:05: the station's T/2 path

Run after the record above, nothing in it changed. The same trial on `RungLink(frac_spaced=True)`, the station's
default receive path (`--t2`): both half-symbol branches refitted by `modem.turbo_qam_fs._dd_channel_fs` with the same
widened lags and no threshold, the residual of the branch carrying the most fitted power taken (the on-time sample).
Data `results/inburst_snr_2026-11-23/sweep3_t2.jsonl`, 1574 decoded frames of 2016. Against the gap estimate: AWGN
medians −0.04…+0.12 dB, p90 0.21–0.36 dB on every rung (falsifier 1 holds); fading medians within ±0.45 dB on 26 of 27
cells, rung 15 `poor` −1.56 dB (5 frames). The symbol-spaced caveat above is closed; falsifiers 3–5 remain unmeasured.
