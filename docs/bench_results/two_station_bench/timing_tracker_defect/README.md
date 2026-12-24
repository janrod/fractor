# Defect: `_track_timing` adopts statistically-zero timing slopes on dispersive channels

**Proposed fix, not applied.** This changes receiver behaviour on air and adds a config default, so it
is the owner's call. The diff is `otalink.diff`; the scripts are the evidence behind it.

## The fault

`OTALink._track_timing` (modem/otalink.py) fits a least-squares line through one timing offset per
known run — for rungs 0–4 that is 7 points (a 72-symbol preamble run plus six 12-symbol pilot runs)
across a 630-symbol frame. On a dispersive receive channel those per-run offsets scatter for
data-dependent reasons (reproduced identically on an impairment-free rebuild, so it is not noise):

| capture set | std of the 7 per-run offsets (samples, sps=20) |
|---|---|
| TX-500 → FTX-1F (~5–6 symbol smear) | 3.88 / 3.86 |
| TX-500 → IC-7300 | 1.88 |
| FTX-1F → TX-500 | 0.97 |

A line through that scatter has a slope of hundreds of ppm whose t-statistic is ~1 — statistically
zero. `_timing_score` cannot reject it because the ramp is scored **in-sample**, on the same pilots it
was fitted to, so it wins by +0.0…+1.8 % on about a third of captures. The adopted ramp then slides
the sampling instants by up to ±6 samples (0.3 symbol) across the frame and breaks 16QAM r3/4.
It is not specific to the fractionally spaced path: `receive_burst` and `receive_burst_fs` share it.

## Cause, not symptom

Disabling the tracker turns failing frames into clean ones: 140 → 0, 54 → 0, 131 → 0 errors. In sim
against the measured FTX channel with a true clock offset of **0 ppm**, the shipping code adopted a
spurious slope (+434…+453 ppm) on 18 of 48 decodes and **17 of those 18 failed, against 0 of the 30
where it was not adopted**. Flat AWGN adopts nothing (0/48) — which is why the existing self-gate test
never caught this.

## The fix

Adopt the slope only when it clears its own t-statistic (`track_slope_t_min = 4`); when it does not,
keep the mean offset. The offset is what actually carries a burst — with the tracker fully off,
8-frame bursts at 100 ppm drop to 85/96 — so the patch preserves it. Genuine drift passes easily
(t = 6.6…9.2 at 30 ppm on rung 8, 4.5…18 at 200 ppm on rung 0).

Measured, shipping → patched: 3 of 48 real captures recovered and **none lost** (T/2 n20 10/12 → 12/12);
sim FTX twin at 0 ppm 7/12 → 12/12 and 8-frame bursts 82/96 → 96/96; at a genuine +60 ppm 72/96 → 96/96.

## Verification status (be precise about this)

What is verified: the three otalink-related test files pass under the patch (42 tests, including
`test_clock_drift_tracked` at 500/−1000/1500 ppm), and the before/after decode counts above were
produced with the exact diff loaded as `modem.otalink`.

Also verified, in an isolated worktree with the patch applied (`modem/otalink.py` in the main tree was
never touched):

- **Full test suite: exit code 0**, 0 FAILED/ERROR lines, 100 % of tests run.
- **Station sim gate (`scripts/run_station_sim.py`): exit code 0** — 5/5 SNR points delivered
  bit-exact, closed cleanly, believable SNR (0 SNR-gate failures, 0 rows with <3 finite reports), the
  rung climbing 803 → 5554 bps across +2…+22 dB.

One note on how that was established, because it bit me twice: pytest here reaches `[100%]` and then
exits **without emitting its `N passed` summary line**, so any check that greps for that text reports a
false negative (it cost two runs and one wrong "the suite came back clean"). The **exit code** is the
authoritative signal — gate on `$?`, not on the summary text.

## Before merging, two housekeeping points

The in-code comment in `otalink.diff` quotes "13 of 14 adopted frames failed … 0 of 34 non-adopted"
and "about half the time", from an earlier pass; the final measured figures are **17 of 18 adopted
failed, 0 of 30 non-adopted**, adopted on **14 of 48** captures (about a third). Reconcile the comment
with the numbers above before this lands — the conclusion is unchanged either way.

The `track_slope_t_min` default changes on-air receive behaviour, which is why this is staged as a
proposal rather than applied: it wants the owner's go/no-go, plus a decision on whether it is reachable
as a config or simply the new behaviour.

## Open

`T = 4` comes from 12 twin seeds plus 48 captures (largest spurious |t| seen: 3.01); the tail beyond
that sample is unmeasured, and confirmation on a fresh capture set needs the bench. Why a 12-symbol
pilot run's peak wanders ~4 samples through a 5–6 symbol channel is a hypothesis (ISI from adjacent
unknown data into a short correlation), consistent with the scatter scaling with dispersion but not
decomposed further. This is independent of the FTX-1F overload finding in the parent README: with the
tracker off, that radio's raw rung-0 capture still fails on the overload residual.
