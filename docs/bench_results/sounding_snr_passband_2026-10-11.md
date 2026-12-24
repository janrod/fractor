# The sounding decoder gets the rig's receive passband: +34 dB SNRs explained, 37 frames recovered (2026-10-11)

Dated record; not edited after the fact. Evidence class `real-HF` (the 19 sky sessions of
2026-10-09, KiwiSDR IQ captures) for the decodes; the mechanism is shown on the captures themselves.
BACKLOG T-sd ("the coherent gap-SNR fallback prints +15…+34 dB on some decodes").

## The mechanism

Block 7 of session am1 (rung 22) read +33.8 dB at tokyo and +31.9 dB at ecoh, 17 km apart, while
our signal sat at the noise floor (block 6: burst −63 dB = gap −65 dB). Power per block at both
receivers: a strong −30 dB signal switches on and off on its own schedule (on before 72 s, off
83–98 s, on 98–115 s …), identically at both — a neighbouring station. Its spectrum sits at
+4845 Hz in the ±6 kHz IQ capture; our band (+100…+3000 Hz) is unchanged by it (−104/−105 dB in
both windows), which is why the frame still decoded. It switched on just after block 7's key-on, so
the coherent receiver's gap ahead of the frame was quiet and its burst window held the neighbour.
`modem.snr.estimate_snr4k_db` subtracts the gap's broadband variance from the burst's broadband
power — only the noise side is band-limited (`noise_band_hz`) — so the neighbour counted as ours.

A station never sees that neighbour: its rig's SSB filter passes ~100–3000 Hz. The decoder fed the
receiver the whole capture.

## The fix (instrument)

`extract_sounding_channel.rx_passband`: the rig's passband, +100…+3000 Hz of IQ, raised-cosine
edges, applied in `recording_to_audio`. `decode_sounding_session.decode_block` now tries up to four
windows — passband with the other keyings blanked, passband unblanked, then both wideband — only
while frames are missing, and keeps every bit-exact frame (a payload match cannot happen by chance).
Block 7 now reads −1.9 (tokyo) and +2.7 dB (ecoh), still bit-exact.

## Falsifiers, written before each re-decode, and the results

Same decoder, 19 sessions, 2026-10-09; `results/tsd_passband_2026-10-11/{off,union}/`:

* **The filter alone must lose no frame — fired:** 37 gained, 3 lost (marginal: in-burst −6 … −3 dB,
  two of them a wrong carrier alias), all at tokyo. A first comparison against the stored
  `decodes.json` was discarded: it changed the receiver as well (the trap of
  [`sounding_decoder_neighbours_2026-10-09.md`](sounding_decoder_neighbours_2026-10-09.md)).
* **The per-frame union must lose none and keep the gains — held:** 0 lost, 37 gained (remote
  receivers: rung 16 +17, rung 22 +12, **rung 4 +8**; ecoh 11, gnss 8, tokyo 8, jp1odj 6, kobe 4).
* **Decoded SNRs must become plausible — held:** decoded gap-method SNRs at remote receivers now
  max +7.7 dB, p90 +2.9, median −0.2 (they reached +34).

## Not done

The stored `decodes.json` were not rewritten: the scorecard scores each session with the receiver
that wrote it, and re-scoring the corpus with today's decoder is an owner decision (BACKLOG T-sd).
The rung-4 frames bear on its RRL 7 (it needed 5 more). The station-side half — the same
broadband signal power in the station's SNR report, for a neighbour inside the rig's passband — is
BACKLOG S-oob, measure first.
