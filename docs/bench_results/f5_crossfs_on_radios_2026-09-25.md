# F5 on the radios: the answer is not in this data, and the reason is that the bench moved

**2026-09-25** · `RF-bench` (FTX-1F → IC-7300, dummy loads, 28.580 MHz PKTUSB, IC-7300 ATT 20 dB,
FTX-1F on external power) · `two_station_bench/session_h_crossfs.sh`, `session_i_crossfs_ab.sh`

This is a negative methodological result. It is written up because the failure mode — comparing
tonight's sessions against last night's numbers on a bench that had moved 3.7 dB — is the same
class of error as the ones this repo keeps paying for, and the corrected calibration is worth
having.

## What F5 was for

PRD falsifier F5: *does the ladder descend when robust rungs are actually available?* Every
hardware session before this ran with the station's default ladder filter, which keeps only the
anchor's sample rate and so had reduced the ladder to `[8…0]` — no robust rung to descend to.
`ALLOW_CROSS_FS=1` was added to `two_station_exchange.py` to pass `--allow-cross-fs` at both
ends, and the ladder does then hold all fifteen rungs:
`[8, 7, 6, 5, 4, 3, 2, 1, 0, 20, 21, 19, 16, 17, 18]`. That much worked and is the one durable
piece of the exercise.

## What was run, and why it says nothing

Three levels at tx-peak 0.083 / 0.06 / 0.04, 3 kB, cross-fs. All three: `delivered=0B`,
`retx=0`, `rung_changes=0`, `tx_rung_final=8`, `peer_snr=None`, both ends `rc=1` at ~65 s. Read
against the reference session — 8 kB delivered bit-exact at peak 0.083 with `retx=12` — that
looks like the cross-fs ladder destroying the link.

**It is not.** Three checks, in the order they should have been run:

1. **The flag does not touch the receiver.** The station dumps every failed window. Feeding the
   three dumps to a coherent-only `AdaptiveLink` and a cross-fs one gives byte-identical results
   — 0 frames, `passes=1`, `capture_fs=48000` in both. `capture_fs` is `max(fs)` over the
   ladder, which is 48 kHz either way, and rung 8 was keyed throughout, so the two-rate wiring
   was never exercised.
2. **The dumps contain no burst at all.** Envelope peak/median is **1.1** across every window —
   flat noise, not a weak signal.
3. **An 8 kB cross-fs session then completed**, `rc=0` both ends, 149.9 s, `rung_changes=1`.
   Same flag, same drive.

So the flag is exonerated and the nulls are the bench, not the ladder.

## The bench moved 3.7 dB, and that invalidates the comparison

Measured after the fact with `rung_trials.py`, rung 8, FTX-1F → IC-7300:

| tx-peak | SNR@4k median | spread | decodes |
|---|---|---|---|
| 0.083 | **+2.7 dB** | +2.4…+3.2 (0.8 dB) | 8/8 |
| 0.060 | −0.4 dB | −0.5…−0.3 | 6/6 |
| 0.045 | −3.1 dB | −3.3…−2.8 | 6/6 |
| 0.035 | — | — | **0/6**, Wilson 95% [0%, 39%] |

The bench is **stable** — 0.8 dB over eight key-downs, no trend. But peak 0.083 put the
responder at **−1.0 dB** in the reference session last night and puts it at **+2.7 dB** now:
the FTX-1F moved from internal to external power between the two. **Every number I compared
against was measured on a different link.** At +2.7 dB the link is above rung 8's floor and in
the clean regime, which is why the 8 kB run sailed through, climbed, and showed `retx=0`; the
"recovering" regime that F5 needs is now near peak 0.060, not 0.083.

The decodes at −3.1 dB, 6/6, are rung 8 working 3.1 dB below its declared 0.0 floor — the
conservative-floor finding again, on a third link. And the step from 0.045 to 0.035 takes it
from 6/6 to **0/6**: about 1.4 dB of drive covering the whole transition from clean to nothing,
which reproduces the ~1.5 dB cliff width of `arq_recovery_and_the_fade_cliff_2026-09-25.md` on
a link 3.7 dB hotter. That narrowness is *why* a single un-repeated session at a drive near the
edge is a coin toss rather than a measurement.

## The bench is ~24 dB asymmetric, and the session reports are right

A session's `peer_snr` is the *peer's* report, so the two stations' lines describe opposite
directions. Read carelessly they look like a 24 dB swing between consecutive runs. They are not:

* IC-7300 hearing the FTX-1F (20 dB pad in line): **+3.0 dB** reported, against the instrument's
  **+2.7 dB** — agreement to 0.3 dB, which cross-validates the session estimator and
  `rung_trials` against each other.
* FTX-1F hearing the IC-7300 (no pad, AMP2 on): **+27.0 dB**.

Only one direction carries the pad, so the directions are not comparable and never were. This
is the evidence for the standing bench rule that measurements run **FTX-1F → IC-7300 only**.

## What would answer F5 on hardware

Paired arms in one session, alternated, ladder the only variable, at a drive in the recovering
regime — peak 0.060 by tonight's calibration, re-measured before the run rather than assumed.
`f5_paired.sh` is written for exactly that. **It has not been run**: the sim answer arrived
first and is stronger, because it can hold the channel fixed in a way a bench into dummy loads
cannot — `c1_the_descent_budget_2026-09-25.md`.

## The rule this cost

A reference number is only a reference while the bench that produced it is unchanged. The
operating point must be **re-measured on the night**, not inherited — the same shape as
"no ratio without its operating point", one level up: no *comparison* without a re-measured
baseline.
