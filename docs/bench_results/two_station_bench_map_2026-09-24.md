# The bench has one usable direction, and the other has no SNR axis at all

**2026-09-24** · `RF-bench` (FTX-1F ↔ IC-7300, both into dummy loads, AirSpy HF+ between them,
28.580 MHz PKTUSB, ~5 W each) · `scripts/bench/two_station_bench/drive_knee.py`,
`rung_trials.py`

## Verdict

**Run the decode campaign FTX-1F → IC-7300. The reverse direction cannot produce a
decode-rate-versus-SNR curve on this bench**, because the FTX-1F's receive chain holds its
output level constant and pins the reported SNR near +4 dB regardless of what is transmitted.

| direction | transmit knee | receiver behaviour | usable SNR span |
|---|---|---|---|
| IC-7300 → FTX-1F | 0.05 | **pins at 28.4 dB tone SNR from drive 0.012 up** | ~3 dB — unusable |
| FTX-1F → IC-7300 | 0.20 | tracks drive dB-for-dB, 0.01–0.10 | **20.6 dB, down to −2.1 dB** |

## The forward direction: three independent measurements, one conclusion

Stepped 1500 Hz tones, keyed once, lock-in per step, AirSpy as the clean reference.

* **Drive is not an axis.** A 26 dB audio-drive sweep produced in-burst SNR@4k of
  +4.0, +6.0, +0.7, +0.6, +3.1 dB — no trend — while RXpk moved only 13 dB (0.309 → 0.066).
* **Preamp is not an axis.** AMP2 → AMP1 → IPO is 12.8 dB of level and **3.4 dB** of SNR.
* **The attenuator settles it.** Engaging the FTX's 12 dB front-end pad moved RXpk by
  **1.5 dB** (0.309 → 0.259) and left SNR unchanged. A real pad into a linear receiver drops
  the level by the pad. Something is restoring the gain.

The Mac side is excluded: the FTX codec sits at a fixed −18.0 dB and the IC-7300's at 0.0 dB,
neither muted (`codec_level`), and a fixed gain cannot compress. The compression is in the
radio. Hamlib reports `AGC 0` on this rig and the hardware does not behave as though AGC is
off — **so `l AGC` on the FTX-1F is not a trustworthy readback**, and neither is `l ATT`: any
commanded value reads back 12, and during a PREAMP ladder the pad did not engage at all while
still reporting a value.

This reproduces the 2026-09-11/12 finding from the other side. That session concluded the
FTX-1F's *transmit* chain is clean (48/48 bit-exact into the TX-500) and *"the fault is its
receiver alone"*. Here the same radio is the only receiver of the pair without a usable
dynamic range.

## The reverse direction is the instrument

`TX=ftx1f RX=ic7300`, tone SNR@4k at the IC-7300:

| drive | 0.01 | 0.02 | 0.05 | 0.10 | 0.20 | 0.45 | 0.90 |
|---|---|---|---|---|---|---|---|
| IC-7300 tone SNR@4k | **−2.1** | 4.2 | 12.2 | 18.5 | 22.2 | 23.4 | 23.2 |
| meas − ideal | +13.7 | +14.1 | +14.1 | +14.4 | +12.1 | +6.2 | 0.0 |

Constant `meas − ideal` is linearity. It holds from 0.01 to 0.10; the FTX's transmit knee is
**0.20**. That is a 20.6 dB monotonic span reaching −2.1 dB tone SNR, which is the band rungs
16/17/18 are declared in.

Confirmed with real decodes rather than tones — rung 16, one frame per key-down, in-burst
SNR@4k as the receiver itself reports it:

| digital peak | 0.15 | 0.08 | 0.04 | 0.02 | 0.01 |
|---|---|---|---|---|---|
| in-burst SNR@4k | +9.0 | +3.8 | −2.0 | −7.4 | **−13.6** |
| decoded | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 |

Each halving of drive is **−5.6 dB**, monotonic over 22.6 dB. RXpk flattens at the bottom
(0.023 → 0.020) because the capture peak is noise-dominated there while the SNR estimate keeps
tracking, which is the expected behaviour and not a saturation.

**Rung 16 decoded at −13.6 dB, 2.6 dB below its declared −11.0 floor**, so its waterfall is
deeper than this bracket reaches. That is the same direction as every real-path observation of
this rung (deepest on air ≈−17 dB@4k, 5–6 dB below floor; deepest stable decode −16.9, re-scored per frame 2026-09-27, `corpus_redecode_per_frame_2026-09-27.md`).

**Do not carry these drive numbers to another session.** `drive_knee.py` carries that warning
for a reason — the IC-7300's USB MOD level is front-panel state no CAT command reads, and it
was raised 60 → 80 during this session, which is why its transmit knee sits at 0.05 here.

## Two fixes to the shared bench primitive

* **`bench_rigs.Rig` could key without the band-plan interlock.** `ptt()` is a bare CAT
  command, which is exactly the one-off-script bypass that keyed 14.050 and 14.300 on
  2026-09-21. `assert_dial_legal()` now reads the dial **back off the rig** and runs
  `radio.band_plan.check_transmit`, and `keyed_capture` calls it before every key-down.
  Verified to pass 28.580 and to refuse 14.050 (CW-exclusive) and 14.300 (MMSN). Ten
  harnesses in this directory share that primitive.
* **`rung_trials.py`** replaces an ad-hoc harness that recorded through `sd.rec`. Three
  defects worth naming because each scored a working link as a dead one: `decode_repeats`
  slices the single-frame families from `audio[0]`, so a capture with lead-in silence
  truncates every frame (onset detection added); `receive_burst` returns `RungRx` records and
  comparing one to a bit array is always `False`; and a rung's own `fs` must be resampled
  rather than played as 48 kHz. It carries `--selftest`, which decodes a known-good input
  through the full capture path — 1/1 on rungs 16, 17 and 18 — before anything is keyed.

## Method note

Every instrument used here already existed in `docs/bench_results/two_station_bench/` and was
rebuilt from scratch by hand first, in `/tmp`, including a rediscovery of the
`sd.play`/`sd.rec` shared-global-stream bug that this directory's README documents in its
first section. The codec mapping was also derived by trial and got inverted twice, while
`bench_rigs.py`'s docstring states it: FTX-1F is `"USB Audio Device"` with 2 inputs, the
IC-7300 is `"USB Audio CODEC"` split across a 2-in and a 0-in entry. **Read this directory's
README before keying anything on this bench.**

## Rung 16 decode curve — 72 key-downs, and the declared floor is ~4 dB conservative

`RF-bench`, FTX-1F → IC-7300, 5.0 W, 28.580 MHz PKTUSB, one frame per key-down, payload
`frame_bits(16, 96, 0)` scored bit-exact. Drive is the SNR axis (see above); the reported SNR
is the receiver's own `snr4k_inburst_db`, averaged over the level because a single reading
scatters ±1 dB.

| digital peak | mean SNR@4k | sd | range | decoded | rate | Wilson 95% |
|---|---|---|---|---|---|---|
| 0.012 | −11.9 | 0.6 | −12.9…−10.0 | **24/24** | 100% | [86%, 100%] |
| 0.010 | −13.27 | 0.40 | −14.0…−12.5 | **12/12** | 100% | [76%, 100%] |
| 0.0085 | −14.78 | 0.60 | −15.7…−14.0 | **12/12** | 100% | [76%, 100%] |
| 0.0072 | −16.27 | 0.52 | −17.1…−15.4 | **7/12** | 58% | [32%, 81%] |
| 0.006 | −17.03 | 0.53 | −17.9…−16.2 | **4/12** | 33% | [14%, 61%] |

Deepest decode **−17.12 dB@4k**; shallowest failure −16.14 dB. The 0.012 row is two
independent 12-trial runs at the same setting, which agree exactly (12/12 and 12/12).

**Under the ladder's own FER ≤ 0.10 gate this bench puts rung 16's floor near −15 dB@4k
against a declared −11.0.** That is the same direction and roughly the same size as every
real-path observation of this rung (deepest on air ≈−17 dB@4k, 5–6 dB below floor), now
reproduced under controlled conditions rather than inferred from opportunistic receivers.

**The transition is broad, not a cliff.** −16.1 dB both decoded and failed at level 4;
−17.1 dB both decoded and failed at level 5. Outcomes are probabilistic across at least
2 dB, which is why the single-shot bracket that preceded this run read 1/1 at −13.6 and
0/1 at −17.6 and would have supported a much sharper claim than the data allows. It is also
the shape `cliff_width_2026-09-23.md` predicts for a crawl rung on a slowly-fading path.

**Caveat on the deepest row.** The drive→SNR axis saturates near −17.5 dB: peaks from 0.006
down to 0.0015 all report −17.3…−18.4 dB with RXpk pinned at ~0.020, because the signal is
buried and the estimator floors. The 0.006 row's x-value is therefore an upper bound on how
weak the signal actually was, and no level below it is measurable on this bench.

## Rung 18 — the robust-establishment claim, 24 key-downs instead of one

Same bench, same axis. Rung 18 (`robust-crawl-hold`, 2.56 bps, declared floor −20.0 dB@4k,
45.8 s per key-down).

| digital peak | mean SNR@4k | decoded | rate | Wilson 95% |
|---|---|---|---|---|
| 0.010 | ≈ −14.1 | **12/12** | 100% | [76%, 100%] |
| 0.006 | ≈ −18.0 | **12/12** | 100% | [76%, 100%] |

Deepest decode **−18.7 dB@4k**, 1.3 dB above the declared floor. **Not one failure in 24.**

This is what the row needed. `robust_establish_on_air_2026-09-24.md` proved
`--robust-establish` on hardware from **a single CONNECT decoded at −14.6 dB@4k**; that SNR
now appears as one sample among twenty-four, and the rung is 100% a further 3.4 dB down.

**What this does NOT establish.** The drive axis saturates near −17.5 dB on this coupling, so
rung 18's waterfall is below anything reachable here: these 24 trials **bound** its floor from
above rather than locating it. A rung that never fails has no measurable transition, and
claiming one from 24/24 would repeat the error this whole session was spent undoing.


## The harness's own biggest weakness, stated for whoever runs it next

**Drive → SNR is per-waveform, and the batch assumed it was per-link.** At a fixed digital peak
of 0.20 the measured SNR@4k spans **6 dB across rungs**: rung 1 reads +5.5, rung 8 +8.3, rung 0
+10.0, rung 2 +10.4, rung 3 +11.5. It does not track constellation — rungs 0, 1 and 2 are all
16-QAM and span 4.5 dB. In the robust family the same thing: at peak 0.025, rung 20 reads
−2.4 dB and rung 21 reads **+1.9**.

Levels for `batch_all_rungs.sh` were chosen from one rung's calibration applied to all of them,
so several points landed far from where they were aimed — rung 21's three levels sat ~9 dB above
its declared floor, and five coherent rungs have their real transition somewhere inside an
unmeasured ~9 dB gap between grid points.

**The fix, for the next run:** key one short burst per rung first, read `snr4k_db` /
`snr4k_inburst_db` back, and place that rung's levels from *its own* drive→SNR map. It costs one
key-down per rung and would have turned most of tonight's 100%/0% steps into real curves. The
points that did resolve — rungs 16, 18, 20 — are exactly the ones whose levels were bracketed
from measured data rather than from a declaration or a borrowed calibration.


## Reading the SNR axis: two traps, both hit tonight

**1. Failed-block SNR is undefined for the split-baud family.** `SplitBaudLink` measures
`snr4k_inburst_db` against `payload.symbol_tones(message)` — the tones the DECODED message
re-encodes to — and its own comment says the link layer reports it only for a CRC-valid frame.
On a failure the message is garbage and the figure describes tones that were never sent. Rung 21
returned −9.2…−12.1 dB on failures whose decoded siblings all read −2.2. `rung_trials.py` now
records `snr_valid` per block and averages decoded blocks only.

**2. Decoded-only SNR is biased HIGH at low yield.** Having excluded the failures, the survivors
are not a fair sample: only frames that saw a favourable channel decode, and they report their own
good SNR. Rung 20 at **8% yield reported −2.0 dB** where its own drive calibration puts the level
at **≈−10.0 dB** — an 8 dB error in the flattering direction, on the deepest point of a curve.

**The rule that follows:** take the SNR from a point whose yield is high (≳90%), and place the
other levels by **drive extrapolation** from it (−5.6 dB per halving on this bench, measured).
Quote a decoded-only mean as the level's SNR only where the yield is high enough that the
survivors are the whole population.


## The bench held stable for four hours, and RXpk is not a level meter

Within-point SNR spread (standard deviation over decoded blocks) across 26 points, 20:03 to
23:15: **0.08 to 0.99 dB**, with the coherent rungs at 0.15-0.39 and no trend over the session.
Mean RXpk for a given rung and drive is likewise steady throughout. Cross-point comparisons in
this dataset are not compromised by drift.

**But RXpk stops tracking drive below about peak 0.04**, because the capture peak there is noise
rather than signal: rung 20 reads 0.0233 at peak 0.040 and 0.0214 at 0.025 — 0.75 dB apart for
4.1 dB of drive. Use RXpk as a clipping check, never as a level indicator, at these depths. The
SNR estimate on a decoded frame is the level measurement; RXpk is not.


## Receive-only band check: no intermittent interferer, one stationary spur

`qrm_check.py`, 90 s with both radios unkeyed (it refuses to run if either is keyed). **0 of 90
one-second slices were carrier-like** (>20 dB peak over median in 300-2700 Hz), so the bench has
no intermittent interferer and QRM does not explain the block-to-block variability seen on the
mid-ladder rungs.

It did show a **stationary spur near 1484 Hz** (sometimes 1543 Hz) at a steady 15-18 dB over the
band median — just under the flag threshold, present in every slice. Being stationary it cannot
produce intermittent failures, but it sits mid-band where the M-ary combs are, and it is worth
knowing about before anyone attributes a narrowband effect to the waveform.

## Transmit power: the registry cannot see which battery is fitted

The FTX-1F makes **6 W on its internal battery and 10 W on an external supply**, both at
RFPOWER 1.0, and CAT reports only the 0-1 fraction. `bench_rigs` defaults to the 6 W scale, so
on 2026-09-24 a whole session was logged as "4.98 W" (RFPOWER 0.83 x 6.0) while the external pack
was fitted and the radio was really making **8.3 W** — spotted by the owner on the front-panel
meter, not by anything in software. Under the 10 W cap throughout, so not a safety breach, but
every wattage in that session's logs is wrong.

Set `FTX1F_SCALE_W=10` when running from external power. And note the swap itself is a data
confound: 6 W against 10 W is **2.2 dB**, so points either side of a battery change are not on
the same axis.

**A battery change also makes CAT unreadable for a while, and the interlock fail-closes** — six
levels (rungs 19 and 17) refused to key with "cannot read transmit power over CAT ... refusing to
key" and had to be re-run. That is the guard behaving correctly: a radio whose state cannot be
confirmed does not get keyed.


## SIGTERM mid-key-down leaves the radio TRANSMITTING

`keyed_capture` drops PTT in a `finally` **inside its playback thread**, and verifies it after
joining. A `SIGTERM` to the parent can kill it before that thread unwinds: on 2026-09-24,
stopping a run mid-burst left `ftx1f` reading **`ptt=1`**, and it was only cleared because the
next thing run was an explicit `unkey_verified()`.

**So: never stop a keyed run and walk away.** Stop it, then immediately read PTT back on both
rigs and re-assert `ptt(False)` until the readback is 0. Better still, stop at a level boundary.
`bench_rigs.Rig.unkey_verified()` does the right thing and should be the last call of any
interrupted session.

## Level placement must be probed per rung — rungs 17 and 19 were never measured because of this

Rung 19's levels were placed from another rung's calibration and landed **~20 dB** above its
floor; rung 17's landed **~21 dB** above its own (+4.5 dB@4k at peak 0.010, where rung 16 — the
SAME crawl family at the SAME drive — reads −13.3). Both rungs went unmeasured on 2026-09-24 as
a result.

**Do this first, for each rung, before choosing levels:**

    python rung_trials.py --rung N --blocks 1 --per-key 1 --peak 0.01   # read the SNR back

then place that rung's levels from its own number at −5.6 dB per halving. Starting points for
the two that still need measuring, derived from their measured offsets:

| rung | declared floor | measured | suggested peaks |
|---|---|---|---|
| 17 | −17.0 | +4.5 dB @ peak 0.010 (ONE block — see below) | re-probe before choosing |
| 19 | −10.0 | +10.2 dB @ peak 0.015 (ONE block — **retracted**) | 0.015, 0.010, 0.0072 (the originals) |

**CORRECTION 2026-09-25.** Both figures above came from a SINGLE block recorded immediately
before those levels aborted, when a battery change made the FTX-1F's CAT unreadable and the
power interlock fail-closed. Re-measured on 2026-09-25 with two blocks on a healthy bench,
rung 19 reads **+8.7 dB at peak 0.015** (both blocks within 0.2 dB) on a bench that is ~19 dB
hotter than 2026-09-24 — i.e. about **−11 dB** in 2026-09-24 terms, against its −10.0 floor.
**Rung 19's original levels were well placed after all**, and the "recalibrated" peaks
0.004/0.0025/0.0015 published here would have put it 10+ dB BELOW its floor. Retracted.

The lesson stands but its example was wrong: **a single block taken next to a disturbance is
not a calibration.** Probe with at least two blocks, and check they agree, before deriving
levels from the result.


## Record the RECEIVER's settings too — a restart moved the bench ~11 dB

On 2026-09-25, after both radios were restarted, rung 8 at peak 0.20 measured **+19.2 dB@4k**
against **+8.34 dB** for the identical rung and drive the night before; rung 7 read +19.3 against
+8.68. RXpk went 0.044 to 0.134. Power does not explain it — both sessions ran the FTX-1F on
external supply at RFPOWER 0.833, and external-vs-internal is only 2.2 dB in any case.

**The receive chain is the unexamined variable, and it was never recorded.** The 2026-09-24
preflight characterised the transmitter thoroughly (drive knee, linear region, PAPR) and logged
nothing about the receiver beyond its codec. The IC-7300 read `PREAMP 0, ATT 0, AGC 3 (slow),
RF 1.0, AF 0.004` on 2026-09-25, with RF gain at maximum the obvious candidate for an 11 dB
change, but with no prior reading there is nothing to compare it against.

**Log these at the start of every session, for BOTH rigs:** `RFPOWER`, `PREAMP`, `ATT`, `AGC`,
`RF`, `AF`, `SWR`, dial and mode. A transmitter-only preflight leaves half the link
uncharacterised, and absolute SNR figures are not comparable across sessions without it.


## The grid wastes airtime below the cliff — use a cliff-seeking schedule

A fixed 12-block level that is entirely below a rung's cliff spends its whole budget
re-confirming 0%. On 2026-09-25 rung 19's third level ran 0/4 in its first four blocks and had
eight more to go; on 2026-09-24 rungs 1, 2, 5 and 0 each spent two full levels (128 frames) on
confirmed zeros, and rung 2's second and third levels were both 0/64.

**A better schedule for the same airtime:**

1. Probe each rung with 2 blocks to get ITS drive→SNR map (never borrow another rung's — the
   spread across rungs at one drive is up to 6 dB on the coherent family and ~18 dB across
   families).
2. Place the first level at the declared floor.
3. **Stop a level early once it is 0/4 or 12/12** — neither can move far with eight more blocks,
   and the Wilson interval is already tight enough to classify the point.
4. Spend the freed blocks on levels that came back *partial*, which are the only ones that
   locate a transition.

Applied to 2026-09-24 this would have freed roughly 400 frames of confirmed-zero airtime — more
than enough to have measured rungs 17 and 19 in that session instead of losing them.
