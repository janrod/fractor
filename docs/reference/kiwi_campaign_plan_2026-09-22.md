# Plan: frame bursts and multi-band decodes over the KiwiSDR network

Written 2026-09-21 after the first ionospheric decodes
([`../bench_results/first_ionospheric_decode_2026-09-21.md`](../bench_results/first_ionospheric_decode_2026-09-21.md)).
Supersedes the receiver selection in `fractor_tx_plan_2026-09-21.md`, which was
written for 20 m and one rung at a time.

## The one thing this campaign is for

**The multi-frame burst is the last untested protocol property, and only a band
change can unlock it.** `max_burst_frames` is 64 on the coherent rungs 0–8 and
**1** on every floor and crawl rung. On 20 m only the crawl rungs closed, so
every transmission so far has carried exactly one frame. "One acquisition per
key-down across many frames" is bench-proven (Stage 1, 55/55) and is what
`arq/turn.py` rests on — and it has never been seen over the ionosphere.

Coherent rungs need **0…+16 dB**. On 20 m we measured **−9…−22 dB**. That gap
does not close with power (80 W is already 9 dB over the 10 W we started at, and
100 W buys 1 dB more). It closes with a **short, strong path** — which means
**NVIS on a lower band**.

## Correction (2026-09-21, after the antenna was named): NVIS is not available

The station's 40 m antenna is a **Diamond HF40FXW: 1.4 m, base-loaded, 7.0–7.2 MHz,
200 W**. At 7.1 MHz a quarter wave is 10.7 m, so this is **0.13 λ** — a short loaded
vertical, and the 20 m HF20X is the same geometry at roughly 0.25 λ.

**That kills the NVIS premise below, and the reason is radiation pattern, not
efficiency.** A 22 km ionospheric path needs radiation at ~88° elevation and a 250 km
path at ~60°; a vertical peaks toward the horizon and has a **null overhead**. Changing
band does not fix a pattern problem. This is also the real reason Tokyo heard nothing on
20 m all day — not only skip zone, but an antenna that does not illuminate a short
ionospheric path at all.

NVIS needs a **horizontal** antenna low over ground (≈0.15–0.25 λ high). The station does
not have one. Until it does, Sessions A and B as originally written cannot work, and the
sections below are retained only so the reasoning is visible.

**What a vertical IS good for**, and what the campaign should use instead:

* **Ground wave.** Vertical polarisation over ground is the whip's strength, and 7 MHz
  ground wave carries much further than 14 MHz. `tokyo` at 22 km may well be reachable
  this way — a *different mechanism* from the NVIS this plan assumed, and worth one test.
* **Low-angle DX.** `daegu` at 994 km needs ~25–30° elevation, which is where a vertical
  actually radiates. So on 40 m the *longer* paths suit this antenna, not the shorter ones.

## The cheaper unlock, on the antenna already up

Re-reading 2026-09-21's own data: at **06:04Z on 20 m**, `pointreyes` measured
**+2.0 dB** SNR@4k (metric 0.976) and `halfmoonbay` **−5.0 dB** (metric 0.983). Rung 8's
floor is **0 dB**. Point Reyes was **above it** — and only rung 18 was sent in that
window, because the session was following a plan rather than the measurement.

So the first attempt at the coherent rungs needs **no antenna change and no band change**:
a rung-8 burst is **6.8 s** of key-down on 20 m, timed to a strong moment. The method is
the one 2026-09-21 established — pulse first, read `snr4k_inburst_db`, then choose the
rung from the measurement rather than from the schedule.

**Revised Session A — 20 m, coherent rungs, timed to a peak.** Dial 14.118 MHz, 80 W,
existing HF20X, receivers `pointreyes,halfmoonbay,chelan_wa,loganlake_bc,norcal,oregon`.

1. `--preflight-only --pulse` — 10 s keyed, 33% duty. **Gate: any receiver ≥ 0 dB.** If
   none reach it, stop and wait; the ceiling moves 5–7 dB/hour, so the window returns.
2. `--rungs 8 --repeats 1` — 1.3 s. First coherent frame over the ionosphere.
3. `--rungs 8 --repeats 4` — 6.8 s. **The burst experiment.**
4. `--rungs 8 --repeats 16` — 28.6 s, Stage 1's bench burst size.
5. `--rungs 0,2,4,6,8 --repeats 4` — 20 frames, 18 s, the coherent ceiling per path.

Point Reyes peaked around 06:00–06:30Z on 2026-09-21; that is a starting guess for when
to look, not a prediction.

## The inversion that made the original plan look attractive (retained, superseded above)

On 20 m a 22 km receiver is *useless*: it sits in the skip zone, which is why
Tokyo heard nothing all day while California decoded at 8294 km. On 40 m and
80 m the same 22 km path is **NVIS — the strongest path available**. Distance
stops being an asset and becomes one.

Confirmed IQ-capable on 40 m (probed 2026-09-21, receive-only):

| receiver | path | role |
|---|---|---|
| `tokyo` | 22 km | NVIS, strongest expected |
| `ja5fp_chiba` | ~40 km | NVIS; a **5–10 MHz** receiver, purpose-built for 40 m |
| `fukushima` | ~250 km | NVIS mid-range |
| `daegu` | 994 km | regional one-hop |

`chiba`, `korea`, `sapporo` hang on 40 m (full, or IQ not permitted). `hokkaido`
is 10–15 MHz only and does not appear below 20 m — `pick_receivers` filters on
band coverage, so its lists are trustworthy.

## Bands: what is open to us

| band | dial | status |
|---|---|---|
| 80 m | 3.535 / 3.560 / 3.750 MHz | **clear** (狭帯域の全電波型式) |
| 40 m | 7.040 / 7.055 / 7.110 / 7.180 MHz | **clear** |
| **30 m** | — | **CLOSED.** The segment caps 占有周波数帯幅 at **2 kHz** and our waveform is **2798 Hz**. `check_transmit` refuses it. Do not plan a 30 m session. |
| 20 m | 14.118 MHz | clear; characterised 2026-09-21 |

All dials verified against `radio.band_plan.check_transmit` at 2798 Hz occupied,
3 kHz emission span. The station reconfigures a single-band whip per band, so
**one band per session** and an antenna change between.

## Session A as originally written — 40 m NVIS (SUPERSEDED: needs a horizontal antenna)

Antenna: 40 m whip. Dial **7.055 MHz**. Power 80 W. Receivers
`tokyo,ja5fp_chiba,fukushima,daegu`.

Timing matters: 40 m NVIS needs foF2 above 7 MHz, which is normally a **daytime**
condition. At night 40 m goes long and skips over Tokyo entirely — that is
Session C, not this one.

Each step gates the next; do not skip ahead on a negative.

1. **Presence + SNR.** Pulsed, `--pulse`, 10 s keyed at 33% duty.
   ```
   --preflight-only --pulse --freq-hz 7055000 --rf-power 0.80 \
       --receivers tokyo,ja5fp_chiba,fukushima,daegu
   ```
   Read `snr4k_inburst_db`, not correlation. **Gate: any receiver above 0 dB**
   puts rung 8 in range.
2. **Rung 8, one frame** — 1.3 s key. `--rungs 8 --repeats 1`. If this decodes,
   the coherent family is open on a real ionospheric path for the first time.
3. **Rung 8, four frames in ONE key-down** — 6.8 s key. `--repeats 4`. **This is
   the actual experiment.** Gate: 4/4 bit-exact with one acquisition.
4. **Rung 8 × 16** — 28.6 s key, matching Stage 1's bench burst size.
5. **Climb the ladder**, `--rungs 0,2,4,6,8 --repeats 4` — 20 frames for 18 s of
   key-down, 43% duty. Establishes the coherent ceiling per path.

Airtime for the whole session is **under a minute of key-down**. Coherent frames
are 0.7–1.7 s against a crawl rung's 45.8 s; if the path supports them this is an
order of magnitude more productive per keyed second than 2026-09-21.

## Session B — 80 m NVIS, night (SUPERSEDED for the same reason)

If 40 m penetrates after dark (foF2 falls to 3–5 MHz), 80 m becomes the NVIS
band. Antenna: 80 m whip. Dial **3.560 MHz**. Same receiver set, same step order.
Run only if Session A's step 1 fails *at night* — during the day 40 m is the
better NVIS choice and needs no second antenna change.

## Session C — 40 m DX and ground wave, night (STILL VALID — suits a vertical)

Same 40 m antenna as Session A, after dark, aimed at the long paths rather than
NVIS: `daegu,pointreyes,halfmoonbay,loganlake_bc,chelan_wa`. Purpose is a
**rung-for-rung comparison against 20 m** on the crawl rungs — whether 7 MHz
delivers more SNR than 14 MHz on the same 8000 km paths at night. Cheap: one
rung-18 frame is 45.8 s, one rung-17 is 27.1 s.

## What each session can falsify

* **A3 fails while A2 passes** — frames decode singly but not in a burst. That
  would be a real finding about acquisition holding across frames on a fading
  path, and the first evidence against the burst protocol's central assumption.
  This is the one worth the airtime.
* **A1 never reaches 0 dB across a whole window** — the coherent rungs are out of
  reach on 20 m with this antenna, and the next lever is the **antenna**, not the
  band or the power: a horizontal wire for NVIS, or a full-size vertical with
  radials for DX. A 1.4 m 0.13 λ loaded whip is roughly where this station's
  budget stops.
* **C: 40 m ground wave reaches `tokyo` at 22 km** — then short-path testing is
  available after all, by a mechanism the plan originally got wrong, and the
  coherent rungs can be exercised on a stable non-ionospheric path. That would be
  the cheapest possible route to the burst experiment.
* **C shows 40 m no better than 20 m on the DX paths** — band choice is not the
  lever for long paths, and the crawl rungs are simply where this station lives
  until the antenna changes.

## Standing rules, carried forward

* The dial is **commanded and read back** before PTT, and the band plan is
  re-checked against the readback (`tune_and_verify`).
* **Close WSJT-X first** — it holds the `tty.` spelling of the same port that the
  station opens as `cu.`; `port_holders` refuses and names it.
* Judge presence by **decode**, never by correlation, and take SNR from
  `snr4k_inburst_db`. A burst correlating 0.005 decoded bit-exact on 2026-09-21.
* A receiver that hangs is **unavailable, not silent** — exclude it, never count
  it as a negative.
* Any script that spawns `kiwirecorder` must reap it; check
  `pgrep -f kiwirecorder` when packing up.
