# Seven coherent rungs through two real radios — and three rungs sharing a floor do not share a fate

**2026-09-24** · `RF-bench` (FTX-1F → IC-7300, dummy loads, 28.580 MHz PKTUSB, 5.0 W) ·
`docs/bench_results/two_station_bench/batch_all_rungs.sh` + `rung_trials.py`

## What was run

Every coherent rung (0–8) at three transmitter drives, **8 frames per key-down through a single
acquisition** (`max_burst_frames = 64`), 8 key-downs per point = **64 scored frames per point**.
Payloads are `frame_bits(rung, k, i)`, scored bit-exact. Roughly 1600 frames.

**Rungs 9–15 are excluded and that is deliberate**: 162 s per frame at rung 9 rising to 5184 s —
86 minutes — for one frame at rung 15. Twelve trials of rung 15 is 17 hours of continuous
key-down. `ladder_campaign.py` excluded them for the same reason in 2026-09-11.

## Results

| rung | rate | declared floor | ≈+10 dB | ≈0 dB | ≈−7 dB |
|---|---|---|---|---|---|
| 0 | 4629 bps | +12.0 | **66%** (42/64) | 0% | 0% |
| 1 | 3620 bps | +16.0 | 0% — unreachable | 0% | 0% |
| 2 | 3086 bps | +12.0 | **100%** | 0% | 0% |
| 5 | 2298 bps | +12.0 | **100%** | 0% | 0% |
| 3 | 2418 bps | +6.0 | 100% | 80% | 0% |
| 6 | 1820 bps | +8.0 | 100% | **100%** | 0% |
| 4 | 1653 bps | +3.0 | 100% | 83% | 0% |
| 7 | 1269 bps | +2.0 | 100% | 75% | 0% |
| 8 | 669 bps | 0.0 | 100% | 75% | 0% |

## The finding: a shared floor value describes three different waveforms

**Rungs 0, 2 and 5 all declare +12.0 dB@4k. At ~+10 dB they deliver 66%, 100% and 100%.**
Rung 0 is 16-QAM r3/4 lean; rung 2 is 16-QAM r1/2 lean; rung 5 is 16-QAM r1/2 safe. The code
rate and pilot density are doing exactly what they should, and the floor declaration does not
record it. Rung 0's floor looks about right — arguably a shade optimistic — while rungs 2 and 5
beat theirs by 1.6–1.9 dB.

**The largest discrepancy is rung 6: 100% at +2.3 dB against a declared +8.0 — 5.7 dB.** Not one
frame of 64 failed.

**This bears on the dominated-rung finding.** The shape table records rungs 1, 5, 6 and 7 as
never selected at any SNR. Two of those four are the strongest performers here relative to their
own declarations: rung 6 by 5.7 dB, rung 5 perfect where rung 0 (same declared floor) manages
66%. On this channel they are **excluded by their floor values, not by merit** — a testable
alternative to "dominated", and one that needs no radio: re-measure those floors on the fading
surface.

## Three caveats, each load-bearing

**1. This is a flat, zero-Doppler channel.** Two dummy loads a metre apart. The ladder's floors
are declared on `ccir_moderate`, and the lean family carries `max_doppler_hz = 0.15` while the
safe family has no Doppler gate at all — P2 closed negative on precisely this point ("the density
is the regime, not waste"). A bench like this cannot charge the safe rungs for the Doppler
tolerance they are paying for, nor credit the lean rungs' gate. **Nothing here can reorder the
ladder**; it can only say the declarations do not discriminate the way the hardware does.

**2. The three-drive grid brackets DECLARED floors, so it rarely locates real ones.** Five of the
seven rungs have their true transition somewhere inside an unmeasured ~9 dB gap between grid
points (rung 5: perfect at +10.1, nothing at +1). Where a declaration is wrong, the grid straddles
the transition instead of resolving it. Rungs 16 and 18 got proper curves the same evening only
because their levels were bracketed from *measured* data.

**3. Measured SNR at a fixed drive varies up to 6 dB across rungs.** At peak 0.20: rung 1 reads
+5.5 dB, rung 8 +8.3, rung 0 +10.0, rung 2 +10.4, rung 3 +11.5. The spread does not track
constellation — rungs 0, 1 and 2 are all 16-QAM and span 4.5 dB. Same-drive comparisons across
rungs are therefore operational ("at this transmitter setting, what should I send?") and not
waveform-efficiency claims. The rungs 0/2/5 comparison above survives because those three read
within 0.5 dB of each other; **rung 1 cannot be placed on this axis at all**.

**Also:** a coherent rung that fails to acquire can report a garbage SNR (rung 5 returned
−17.6 dB at a drive where sibling blocks read +1 dB). Level means must be taken over **decoded**
blocks only. The rung 16/18 curves were checked against this and are unaffected — their failed
blocks read within 0.32 dB of their decoded ones, because a crawl frame that fails still had a
real signal to measure.

## Incidental

**The multi-frame burst works on real radios.** Every point above is 8 frames behind one
acquisition; rung 8 delivered 64/64 and rung 2, 5, 6 likewise. On air this capability has only
single-session evidence (4/4 and 8/8 to the Philippines and Taiwan, 12/16 at 16 frames).

**Partial bursts appear at the margins** — rung 4 gave 7/8, rung 0 gave 5/8 — reproducing on the
bench what the Philippines 12/16 showed: frames fail individually inside a burst rather than the
burst dying whole. That is the case the SACK layer exists for.

## Consolidated: six of ten measured rungs decode 100% below their declared floor

Every point measured on this bench 2026-09-24, SNR averaged over **decoded blocks only** (a
coherent rung that fails acquisition can report a garbage value — rung 5 returned −17.6 dB at a
drive where sibling blocks read +1 dB, and rung 20 returned an identical −9.5 dB on two separate
failures, which is a fallback rather than a measurement).

| rung | declared floor | best 100% point | margin |
|---|---|---|---|
| 6 | +8.0 | +2.42 dB (64/64) | **−5.6 dB** |
| 16 | −11.0 | −14.78 dB (12/12) | **−3.8 dB** |
| 20 | −2.0 | −5.61 dB (12/12) | **−3.6 dB** |
| 5 | +12.0 | +10.11 dB (64/64) | −1.9 dB |
| 2 | +12.0 | +10.23 dB (64/64) | −1.8 dB |
| 4 | +3.0 | −0.44 dB (53/64, 83%) | −3.4 dB partial |
| 7 | +2.0 | −0.32 dB (48/64, 75%) | −2.3 dB partial |
| 8 | 0.0 | −0.76 dB (48/64, 75%) | −0.8 dB partial |
| 0 | +12.0 | +10.11 dB (42/64, **66%**) | at/above floor |
| 1 | +16.0 | unreachable on this bench | — |
| 18 | −20.0 | −17.84 dB (12/12) | bounded, not located |

**Most of this margin is EXPECTED, and an earlier draft of this section got that wrong.**
Floors are declared on `moderate` fading; two dummy loads a metre apart are a **`static`**
channel. `floors_are_declared_on_the_wrong_channel_2026-09-24.md`, measured the same day,
already gives the static-vs-declared offset for the robust family, and the bench reproduces it:

| rung | sim `static` offset | bench FER ≤ 0.10 crossing | declared | measured offset |
|---|---|---|---|---|
| 16 | **−4.0 dB** | ≈ −15.0 (100% at −14.78, 58% at −16.00) | −11.0 | **−4.0 dB** |

A `sim` column predicting a hardware threshold to a fraction of a dB is a validation of the
crawl surface, not a defect in the ladder. Read the whole table above that way: the margins are
the static-channel offset, not evidence that the declarations are careless.

**What IS new here.** That doc lists as explicitly not established: *"That the coherent family
shares the bias. Rungs 0–8 are priced on `arq/fer_surface.py`, which has only `good` and
`moderate` columns and was not examined here."* There is **no static column for the coherent
rungs at all**, in sim or on hardware. These measurements are the first, and they cannot be
checked against a prediction because none exists.

**The one thing the static offset does not explain** is the spread *between* rungs sharing a
declaration. Rungs 0, 2 and 5 are all declared +12.0 and all sat at +10.1…+10.2 dB — same
channel, same bench, same SNR — and delivered **66% / 100% / 100%**. A common static offset
shifts all three equally; it cannot make one of them fail where the others are perfect. That
difference is the code rate and pilot density doing their job while the floor value records
none of it.

**What follows, and what does not.** This cannot reorder the ladder — static channel, and the
Doppler gate the lean family carries is uncharged here (see caveats above). The evidenced,
radio-free next step is a **`static` column for `arq/fer_surface.py`**, which would let these
numbers be checked against a prediction the way rung 16's just were.

## One unresolved anomaly, recorded rather than smoothed over

**Rung 20 performs BETTER at 3 dB less signal**: 8/12 (67%) at −2.35 dB, then **12/12 (100%) at
−5.61 dB**, then 0% at −10.2. The deep end is monotonic; only the top point is out of place.

Candidates: a transient on the bench during that point (four failures in twelve is a lot for a
transient); level-dependent distortion, though peak 0.040 is far below the FTX's measured 0.20
knee and RXpk was 0.023–0.026; or the identical −9.5 dB readings on two failures masking a
different failure mode. **The 67% point is not trustworthy and should be repeated before either
figure is quoted as a curve.**
