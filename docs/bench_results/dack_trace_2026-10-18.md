# The detected ACK at depth is missed on timing: replies land 6–38 s into the window (2026-10-18)

Dated record; not edited after the fact. BACKLOG H-dack20: after the 2026-10-17 false-detection fix the
detected ACK was heard 18/18 at −11 and −15 dB but 3/41 at −20 dB ([record](dack_depth_2026-10-17.md)).
This traces why. Evidence class `passband-sim` (the station's full-ladder session of
`scripts/run_dack_depth.py`: 1500 B, real audio through `RadioChannel`, AWGN, the streaming receiver
with the crawl detector), plus `sim` detector checks on the station's own `DackPhy.detect`. The sim is
deterministic: the traced seeds reproduced their committed rows exactly (seed 3 at −20 dB: 36 key-downs,
2214 s; seed 1: 54, 2884.5 s). Harnesses: `scripts/run_dack_trace.py` (one session, every key-down,
searched span and window stop), `scripts/run_dack_power.py` (the arms below, reading rule written before
the run); rows `results/dack_power/runs.json`.

SNR labels are the coherent anchor's (see the last section): at −20 dB the robust frames arrive at about
−13.4 dB, the detected ACK at −20.3 dB.

## The detector is sound at its design point

`DackPhy.detect` on a synthetic 24 576-chip ACK 1 s into its window, AWGN at the sim's noise convention:
**16/16** correct at −20 dB@4k, 16/16 at −17 dB, no wrong code.

## Where the keyed ACKs landed (two −20 dB sessions, every key-down and searched span logged)

| seed | keyed | length / route | start inside the listener's span | heard |
|---|---|---|---|---|
| 3 | 5 | 8192 chips / rung 26, all 5 | +10.5, +24.0, +28.6, +32.6, +33.8 s | 0 |
| 1 | 7 | 8192 / rung 26 ×6; 24 576 / rung 17 ×1 | +5.7 … +38.2 s; the 24 576 one at +1.7 s | 1 (the +1.7 s one) |

The listener searches the first `DackPhy.search_s` = 3.0 s of the span it is handed, a width sized from
the bench's rung-8 replies (median 0.66–0.70 s, [record](reply_arrival_2026-09-29.md)). At depth 11 of
12 ACKs began 5.7–38.2 s in. A coded ACK is decoded wherever it lands in the span; the detected one is
looked for only where a prompt reply would be.

**Why the reply is late.** The responder resolves the initiator's rung-26 DATA burst at its window
ceiling, not at the burst's end: in seed 3, 12 of its 13 in-session windows that heard a frame stopped
at or past the ceiling (77.5 s), ~30 s after the burst, each with 2 crawl-detector decodes and 0 hits.
The decode at the ceiling then finds the handoff, so the window reports `end_of_turn`. The O2 detector
schedules a decode at the end of every candidate geometry of the detected preamble, shortest first, and
gate 12's damage bound (owner, 2026-10-05: 2 decodes a window, a miss drops the whole detection) spends
both on candidates that end while rung 26's 42.6 s frame is still on the air. Rung 26 landed after the
bound. The crawl detector itself finds a rung-26 burst 12/12 at −15 … −10 dB. Measured in
[`crawl_expected_end_2026-10-18.md`](crawl_expected_end_2026-10-18.md).

## A second fault: sized for a power it is not keyed at

`AdaptiveLink.transmit` sizes the ACK with `chips_for_floor(floor of the route rung)`; here rung 26
(−14.4 dB@4k), so 8192 chips, the −15 dB design point. The floor is measured on rung 26's own emission
and the design point on the ACK's, and the station does not key them at the same power (`sim`, the
waveforms as keyed):

| emission (natural drive, no `--tx-peak`) | peak at the card | average power vs rung 8 |
|---|---|---|
| rung 8 burst (the sim's band-floor reference) | 0.315 | 0 dB |
| detected ACK (any length) | 0.314 | −0.3 dB |
| robust burst, rungs 16–26 | 0.570 | +6.6 dB |

`cap_natural_drive` scales a robust burst's 1.414 peak to 0.45 at the rung's own 4 kHz, and the resample
to the card (`play()`; the sim's `RadioChannel.emit`) lifts it to 0.57. So on the natural drive the ACK
keys 6.9 dB under the robust frame whose floor sized it; with `--tx-peak` (one peak for every key-down)
about 1.8 dB under, its higher PAPR.

## Separating the two (6 seeds; the coded and shipped rows are the committed ones)

| dB@4k | arm | completes | median session | detected ACKs heard | detector CPU / session (M2 Max) |
|---|---|---|---|---|---|
| −11 | coded / shipped | 6/6 / 6/6 | 820 / 825 s | — / 18/18 | — |
| −11 | sized / wide / wide_sized | 6/6 each | 824 / 825 / 824 s | 18/18 each | 3 / 4 / 7 s |
| −15 | coded / shipped | 6/6 / 6/6 | 936 / 942 s | — / 18/18 | — |
| −15 | sized / wide / wide_sized | 6/6 each | 941 / 942 / 941 s | 18/18 each | 6 / 9 / 18 s |
| −20 | coded | 6/6 | 3622 s | — | — |
| −20 | shipped | 6/6 | 2427 s | 3/41 | — |
| −20 | **sized** (the length corrected, the 3 s search) | **4/6** | 2507 s | 14/47 | 20 s |
| −20 | **wide** (every lag of the span, the shipped length) | 6/6 | **2128 s** | **18/19** | 250 s |
| −20 | wide_sized | 6/6 | 2112 s | 17/18 | 282 s |

`wide` tiles the span with the shipped 3 s search, the false-alarm budget split over the tiles, so the
total per window is the shipped one; it is a bound, not a design.

## Verdict, by the rule written first

* **Timing binds**: `wide_sized` hears 94% at −20 dB, `sized` 30%.
* **Sizing does not bind on AWGN**: `wide` hears 95% with the 8192-chip length, 5 dB under its design
  point; the design points are P(detect) ≥ 0.99 on `ccir_moderate`, and AWGN is kinder. On fading the
  6.9 dB gap is unmeasured.
* **Sizing alone does harm**: the longer ACKs are still missed, and 2 of 6 sessions fail (one ends
  undelivered at 2657 s, one reaches the 6000 s cap). It does not land.
* **Hearing the ACK pays**: `wide` finishes 0.88× the shipped median and 0.59× coded at −20 dB, and
  every arm is within 0.5% of shipped at −11 and −15. But a whole-span search costs 250 s of detector
  CPU a session (12× the shipped search), not affordable on a Pi.

So the fix belongs at the late reply, not in the detector. The companion record measures it
([`crawl_expected_end_2026-10-18.md`](crawl_expected_end_2026-10-18.md)): decoding at the commanded
rung's end brings the reply to 3.2 s after the burst at −20 dB, still past a 3 s search, and with a 6 s
search the ACK is heard 18/18 and the session takes 0.54× the shipped one. Both touch owner choices
(gate 12's damage bound; the search width).

## Side findings

* **The full-ladder session sim's SNR label is the coherent anchor's.** `RadioChannel` sets its band
  floor from the first emission (the initiator's rung-8 CONNECT), so robust frames run 6.6 dB above the
  label on the natural drive (1.5 dB with `--tx-peak`), while protosim prices every rung at the label.
  Records since the 2026-10-07 drive cap that read a robust session "at −X dB" ran its robust frames
  6.6 dB higher: continuous receive at "a true −15 dB" (2026-10-09), gate 12's −9 … −17 dB, R-anchor's
  −13 / −15 dB, the detected ACK's −11 … −20 dB. Their A/B comparisons stand (both arms shared the label);
  their depths do not read as robust floors.
* **The drive cap misses its own target.** `cap_natural_drive` is meant to key a robust burst "at the top
  of the coherent family's peak range" (≤ 0.43). Applied before the resample it leaves 0.57 at the card,
  2.5 dB hotter in peak than any coherent burst. The PA emission (A1) was measured at `--tx-peak 0.066`,
  and the README's drive advice ("ALC just deflecting") does not name `--tx-peak`, so a station on the
  natural drive has never had its robust emission measured.
