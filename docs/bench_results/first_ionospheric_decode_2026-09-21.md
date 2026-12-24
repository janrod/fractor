# First bit-exact Fractor frame decoded over an ionospheric path

**2026-09-21, 05:20Z.** Evidence class `real-HF`.

## The result

One transmission. Station JA1CALL (PM95tq, IC-7300, HF20X vertical), 14.118 MHz
PKTUSB, **80 W**, **rung 18 `robust-crawl-hold`** — one 96-bit frame, 45.8 s
key-down, measured 46.2 s.

Three receivers decoded it **bit-exact**:

| receiver | path | bit-exact |
|---|---|---|
| loganlake_bc (Logan Lake, BC) | **7633 km** | 1/1 |
| chelan_wa (Lake Chelan, WA) | **7836 km** | 1/1 |
| halfmoonbay (KFS, California) | **8294 km** | 1/1 |
| daegu (Korea) | 994 km | 0/1 |

The three that decoded are exactly the three that heard the pulsed presence test
earlier the same hour — the North American west coast was the live footprint,
and Korea was not, whatever the distance ladder suggests.

## Controls

A 96-bit exact match is 2^-96 by chance, but the instrument was wrong four
separate times today, so:

* **after key-off** — same recordings, window past the burst: **0/4** bit-exact.
* **cross-session** — rung 18 decoded against **14 recordings from three
  sessions where rung 18 was never transmitted**: **0/14**. Zero false positives.
* **wrong payload** — the decoded bits match `frame_bits(18, k, 0)` and none of
  four never-transmitted payloads.

One control failed and was itself the bug: a window labelled "first 10 s, before
key-on" was 56 s long starting at zero and therefore contained the burst. It is
not evidence of anything and is recorded here so the log is not read as a
warning it never was.

## Why rung 18, and why the earlier rungs could not work

The rung was chosen by **matching the measured SNR to the ladder's floor**,
which is the step that should have come first and did not. The known rung-2
reception at daegu correlated 0.127; for a normalised matched filter
`SNR = rho^2/(1-rho^2)`, giving **~-18 dB**. Against the ladder:

| rung | floor | vs -18 dB |
|---|---|---|
| 8 `turbo-bpsk-803bps` | 0 dB | 18 dB short |
| 16 `robust-crawl-establish` | -11 dB | 7 dB short |
| 17 `robust-crawl-deep` | -17 dB | marginal |
| **18 `robust-crawl-hold`** | **-20 dB** | **2 dB margin** |

Rung 16 was flown first and failed; it was picked for being the shortest crawl
rung rather than for matching the measured SNR.

## What made it possible

The decode does **not** go through `align_known_signal`. That correlator exists
to give the channel extraction a precise lag, and it integrates coherently
across the whole burst — on a path whose coherence time is of order a second, a
45.8 s coherent correlation discards ~16 dB. Rung 18's correlation is 0.005
(+2.9 sd at daegu, +2.2 at loganlake_bc): by that measure the burst is barely
there. The ladder's own acquisition, which is built for fading paths, decoded it
anyway. **Correlation is not the gate; the receiver is.**

Four rate/carrier defects were fixed the same hour to get here, all one root
cause — module constants true only of the coherent rungs. The crawl rungs render
at **4 kHz centred near 369 Hz**, not 48 kHz at 1500 Hz:
`run_active_sounding.build_audio` (transmit), `reference_baseband` and
`recording_to_audio` (receive). Before the first of those, rung 16 was keyed at
12x speed with its carrier at 18 kHz, above the SSB filter — keyed, logged, and
radiating essentially nothing.

## What this does not establish

One frame, one direction, one moment, 96 bits at rung 18's rate. No channel
parameter was extracted (correlation is far below `MIN_CORRELATION`), no link
was closed, no ARQ ran, and nothing here says a session would complete. It says
the waveform survives a real ionospheric path and the receiver recovers it
exactly.

Session `results/active_sounding/20260921T052017Z`.

---

## Ladder ceiling per path, 2026-09-21 05:20–05:52Z

Five single-frame transmissions, 80 W, 14.118 MHz. Every decode uses the
ladder's own acquisition; every row has a clean post-key-off null.

| rung | floor | frame | daegu 994 km | BC/WA 7633–7836 km | California ~8300 km |
|---|---|---|---|---|---|
| 16 `crawl-establish` | −11 dB | 14.6 s | **1/1** | 0/1 | 0/1 |
| 17 `crawl-deep` | −17 dB | 27.1 s | 0/1 | 0/2 | **pointreyes 2/2, halfmoonbay 1/2** |
| 18 `crawl-hold` | −20 dB | 45.8 s | 0/1 | **loganlake 1/1, chelan 1/1** | **halfmoonbay 1/1** |
| 0–8 coherent | 0…+16 dB | 0.7–1.7 s | 0 | 0 | 0 |

**The ladder behaves as designed on a real path.** The 994 km path carries the
fastest crawl rung, the 7600–8300 km paths carry the deeper ones, and no
coherent rung closes anywhere — consistent with every receiver sitting far below
rung 8's 0 dB floor.

**Repeatability is per-path and partial.** Rung 17 to Point Reyes decoded on both
attempts; the same transmission decoded at halfmoonbay once in two. A single
decode is not a link, and this is the first measurement of that distinction on
air: pointreyes 2/2, halfmoonbay 1/2, chelan/loganlake/norcal/oregon/montana 0/2.

**A correlation-derived SNR is biased low and must not drive rung choice.**
`rho^2/(1-rho^2)` on the daegu rung-2 correlation gave −18 dB, yet daegu decoded
rung 16, whose floor is −11 dB. The correlator integrates coherently across the
whole burst, so on a path with ~1 s coherence it underestimates by the ratio of
burst length to coherence time. Pick rungs from decode outcomes, not from rho.

---

## The ladder's simulated SNR floors hold on a real ionospheric path

Every successful decode reports its own measured SNR@4k
(`SplitBaudRxInfo.snr4k_inburst_db`), so the `sim`-derived floors in
`DEFAULT_LADDER` can be checked directly against real HF. 23 receptions across
four transmissions, 80 W, 14.118 MHz:

| rung | published floor | lowest SNR that decoded | margin | highest SNR that failed |
|---|---|---|---|---|
| 16 `crawl-establish` | −11 dB | **−10.5 dB** | **+0.5** | −17.4 dB |
| 17 `crawl-deep` | −17 dB | **−18.2 dB** | **−1.2** | −18.3 dB |
| 18 `crawl-hold` | −20 dB | **−19.4 dB** | **+0.6** | −22.2 dB |

Rung 17's boundary is 0.1 dB wide on this data: it decoded at −18.2 and failed
at −18.3. All seven decodes fall between +8.0 and −1.2 dB of their own rung's
floor.

**Caveat, stated rather than buried.** The "highest SNR that failed" column is
weaker evidence than the decode column: a failed acquisition (metric ≈ 0.60,
no lock) is estimating noise, not the path, so its SNR figure is not a
measurement of what arrived. The decode column stands on its own — those
receivers locked, and the SNR is measured in-burst against a known waveform.

**Why this matters beyond the crawl rungs.** The published corpus for this
project is `sim`, built on a Watterson channel whose Doppler spectrum was
measured wrong (`measured_vs_gaussian_2026-09-19.md`) and whose stationarity
assumption does not survive contact (`sounding_diurnal_2026-09-19.md`). Both
findings left open how much the simulated *SNR floors* could be trusted. For
the three crawl rungs, on this path, on this day: to about a dB.

Not established: anything about rungs 0–15, which did not close here; any
claim about the floors' accuracy at other Doppler spreads or delay spreads;
and the floors as *goodput* predictions, since a single frame is not a session.

## Superseded by this section

Two earlier statements in this session's logs were wrong and are corrected here:
rung 16 was reported as failing (it decoded at daegu, on a capture dismissed on
correlation alone), and daegu's SNR was estimated at −18 dB from
`rho^2/(1-rho^2)` (it measures **−10.5 dB** when the receiver actually locks).

---

## The rung ceiling moves within the hour

Rung 16 was transmitted twice, 54 minutes apart, 80 W, same dial. Measured
SNR@4k at the same receivers:

| receiver | 05:03Z | 05:57Z | change |
|---|---|---|---|
| **daegu** | **−10.5 dB — DECODED** | **−17.4 dB — failed** | **−6.9 dB** |
| chelan_wa | −18.0 | −18.1 | −0.1 |
| halfmoonbay | −18.2 | −16.7 | +1.5 |
| loganlake_bc | −17.4 | −18.6 | −1.2 |

Daegu crossed rung 16's −11 dB floor: +0.5 dB above it at 05:03, 6.4 dB below
it at 05:57. Nothing about the station changed. The second attempt added eight
more receivers (pointreyes, norcal, oregon, montana, fairbanks ×2, hawaii,
chiba) and **none decoded**, all sitting between −15.3 and −19.3 dB.

Point Reyes shows the same on a shorter baseline: −9.0 and −11.3 dB on rung 17
at 05:44 and 05:49, then −15.3 dB at 05:57.

**This is `sounding_diurnal_2026-09-19.md`'s stationarity result on a live
link.** That campaign found no path stayed inside one CCIR band over three
hours while being steady within a capture — "stationary over minutes, moving
tens of times over the hour". Here the movement is measured with the actual
waveform, against the actual ladder, and it is large enough to cross a rung
boundary in under an hour.

**The operational consequence.** A rung chosen from an SNR measured 54 minutes
ago is chosen for a channel that no longer exists. `RateController.observe`
exists for exactly this, and this is the first on-air measurement of the rate
of change it has to track: ~7 dB/hour on the 994 km path, ~5 dB in ten minutes
on the 8300 km path. Neither figure is a sweep — each is two or three samples
on one day — so treat them as the order of magnitude, not the number.

---

## A fresh SNR reading does predict the ceiling

06:04Z, rung 18, 80 W, twelve receivers. Seven minutes earlier the whole roster
measured −15.3 to −19.3 dB on the rung-16 attempt, against rung 18's −20 dB
floor. Prediction: the strongest should close.

**4 of 11 decoded** — chelan_wa, halfmoonbay, loganlake_bc and pointreyes, which
are exactly the four strongest. Nulls clean on all eleven.

Rung 18 is also the repeatable rung on this path: **chelan_wa 2/2, halfmoonbay
2/2, loganlake_bc 2/2** across the 05:20Z and 06:04Z transmissions, against
rung 17's 1/2 at halfmoonbay. Point Reyes decoded rung 18 for the first time,
having previously taken rung 17 twice.

So the ceiling tracks the measured SNR rather than the clock, which is the
property rate control depends on — the channel moves (7 dB/hour, above) but it
moves *legibly*.

## The multi-frame burst cannot be tested on this path

Every transmission in this campaign has carried **one frame**. "One acquisition
per key-down across many frames" is bench-proven (Stage 1, 55/55) and is the
property `arq/turn.py`'s burst protocol rests on, but it has never been tested
over an ionospheric path — and it cannot be, here:

| family | rungs | max frames per key-down | SNR needed |
|---|---|---|---|
| coherent turbo | 0–8 | **64** | 0 … +16 dB |
| non-coherent floor | 9–15 | 1 | −18 … −26 dB |
| robust crawl | 16–18 | 1 | −11 … −20 dB |

`RungLink.transmit_burst` refuses more than one frame on a floor or crawl rung
(`max_burst_frames=1`), by design. The only rungs that accept a burst are the
coherent ones, which need 18 dB more than this path delivers. **The burst
property is untestable on air until a coherent rung closes** — a different
antenna, a different band, or a much shorter path, not a longer key-down.

Recorded because the obvious next experiment is not available, and the reason
is a property of the ladder rather than of the session.

---

## Re-measure at 06:27Z — the floors are conservative by 1–2 dB

Rung 16 again, 80 W, ten receivers. Point Reyes decoded it at **−12.8 dB, 1.8 dB
BELOW the published −11 dB floor** — the first rung-16 decode by anything other
than daegu, and at 8300 km rather than 994 km.

| receiver | SNR@4k | vs floor | decoded |
|---|---|---|---|
| **pointreyes** | **−12.8** | **−1.8** | **yes** |
| montana | −14.8 | −3.8 | no |
| fairbanks | −15.0 | −4.0 | no |
| loganlake_bc | −16.2 | −5.2 | no |
| chelan_wa | −16.3 | −5.3 | no |
| hawaii | −16.8 | −5.8 | no |
| chiba | −17.4 | −6.4 | no |
| halfmoonbay | −17.6 | −6.6 | no |
| oregon | −18.5 | −7.5 | no |
| fairbanks2 | −18.8 | −7.8 | no |

With this, every decode in the campaign sits within **2 dB of its rung's floor,
and the two boundary cases are both BELOW it**:

| rung | published floor | lowest SNR that decoded | margin |
|---|---|---|---|
| 16 | −11 dB | **−12.8** | **−1.8** |
| 17 | −17 dB | −18.2 | −1.2 |
| 18 | −20 dB | −19.4 | +0.6 |

So the `sim`-derived floors are accurate to about 2 dB on a real ionospheric
path and are, if anything, **slightly conservative** — the waveform decodes a
little below where the simulation says it should. Supersedes the earlier
statement in this document that rung 16's lowest decode was −10.5 dB.

**Point Reyes has now decoded rungs 16, 17 and 18** — the entire playable set
— from one station, one antenna, one band. Its path improved 2.5 dB (−15.3 to
−12.8) over the same half hour in which daegu's fell, so the movement is
per-path and not a station-side effect.

---

## Every decode, 2026-09-21

All at **80 W, 14.118 MHz PKTUSB**, one **96-bit** frame per key-down, JA1CALL
(PM95tq) into a single HF20X vertical. Every row is bit-exact against the
transmitted payload with a clean post-key-off null.

| # | UTC | rung | receiver | path | SNR@4k | vs floor | metric |
|---|---|---|---|---|---|---|---|
| 1 | 05:03 | 16 | daegu | 994 km | −10.5 | +0.5 | 0.924 |
| 2 | 05:20 | 18 | loganlake_bc | 7633 km | −15.7 | +4.3 | 0.770 |
| 3 | 05:20 | 18 | chelan_wa | 7836 km | −18.6 | +1.4 | 0.699 |
| 4 | 05:20 | 18 | halfmoonbay | 8294 km | −19.4 | +0.6 | 0.719 |
| 5 | 05:44 | 17 | pointreyes | 8216 km | −11.3 | +5.7 | 0.821 |
| 6 | 05:44 | 17 | halfmoonbay | 8294 km | −18.2 | **−1.2** | 0.651 |
| 7 | 05:49 | 17 | pointreyes | 8216 km | −9.0 | +8.0 | 0.882 |
| 8 | 06:04 | 18 | pointreyes | 8216 km | +2.0 | +22.0 | 0.976 |
| 9 | 06:04 | 18 | halfmoonbay | 8294 km | −5.0 | +15.0 | 0.983 |
| 10 | 06:04 | 18 | chelan_wa | 7836 km | −13.8 | +6.2 | 0.730 |
| 11 | 06:04 | 18 | loganlake_bc | 7633 km | −19.0 | +1.0 | 0.763 |
| 12 | 06:27 | 16 | pointreyes | 8216 km | −12.8 | **−1.8** | 0.889 |

**12 decodes, 1152 bits delivered over the ionosphere, 12/12 bit-exact.**

Rung 18's floor is now bracketed twice over: **lowest decode −19.4 dB, highest
failure −20.3 dB** (fairbanks2, 06:04), so the published −20 dB sits inside a
0.9 dB window.

**SNR is not comparable across rungs.** Point Reyes reads +2.0 dB on rung 18 at
06:04 and −12.8 dB on rung 16 at 06:27. Part of that is the band moving, but
`snr4k_inburst_db` is estimated against each rung's own signal structure and may
carry a per-rung bias. Comparisons *within* a rung — which is what the floor
validation rests on — are sound; comparisons across rungs are not, and no claim
here depends on one.

---

## Does the reported SNR mean the same thing on every rung? (tested, no)

The on-air data raised a doubt about rate control: `snr_q` is what the peer maps
straight to a rung, and Point Reyes reported **+2.0 dB measured on rung 18** and
**−12.8 dB on rung 16** twenty-three minutes later. If `snr4k_inburst_db` were
rung-dependent, a report measured on one family would command the wrong rung on
the other.

Tested by injecting a **known** SNR@4k (`channel_sim.add_snr4k_noise`, the repo's
own 4 kHz convention), decoding, and reading what `AdaptiveLink._window_snr`
would put on the wire after quantization. `sim`.

| family | rungs | mean \|bias\| | worst |
|---|---|---|---|
| coherent | 0, 2, 4, 6, 8 | **0.05 dB** | 0.33 dB |
| crawl | 16, 17, 18 | **0.22 dB** | 0.33 dB |

**The hypothesis is falsified: the wire report tracks truth to ≤0.33 dB on both
families.** The Point Reyes swing was the band moving, not the estimator. Rate
control can trust the number.

**What the test did find is worth guarding.** The two families report through
different attributes and each has one that lies:

| rung | `snr4k_db` | `snr4k_inburst_db` |
|---|---|---|
| 8 (coherent) | accurate | **nan** |
| 18 (crawl) | **+4.4 dB optimistic** | accurate |

`_window_snr` already prefers the in-burst value when the CRC validated the frame
and falls back to the gap estimate otherwise (owner gate 2026-09-15), which is
correct on both. Collapsing it to one attribute — the obvious "simplification" —
would make the station report ~4.4 dB too high on **every** crawl rung, and the
peer would select a rung it cannot decode. Pinned by
`arq/tests/test_link_inburst_snr.py::test_the_wire_snr_tracks_truth_on_both_rung_families`
and `::test_the_crawl_gap_estimate_alone_would_be_optimistic`.

**One thing this does not test:** the report is measured under AWGN here. Whether
it stays unbiased under the fading and real HF noise measured elsewhere in this
repo is a separate question, and the on-air numbers are consistent with it but do
not establish it.
