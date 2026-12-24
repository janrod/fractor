# What today's coherent receiver leaves on the table: the genie ladder, re-run with the shipped receiver

**Evidence class:** `passband-sim` (`symbol_rate` arm `sim`).
**Harness:** `scripts/run_shipped_genie_ladder.py --frames 32 --jobs 4`. Self-test passes on the
current receiver: frame starts predicted to the sample, front end reproduced to 1e-15, mirror
agreeing with `RungLink.receive_burst` 6/6.
**Raw data:** `results/genie_ladder_2026-10-04/` (gitignored; the harness regenerates it).

## Why it was re-run, and the arm that had to be added

The ladder dates from 2026-09-22, before the per-frame channel-estimate alignment (owner gate
2026-09-27) and the peak acquisition gate (2026-09-28). Its `passband` arm asks for
`RungLink(rung, tap_lead_max=0)` **on purpose**: the causal fit its offset leg reasons about.

A plain re-run therefore measured the **pre-2026-09-27 receiver**. It reproduced the old
late-anchor defect: on `moderate` the legacy arm loses 1.1–1.4 dB on rungs 8/4 and **23 dB** on
rung 0. That answers nothing about today's station.

The `shipped_rx` arm (added 2026-10-04) decodes the same audio through the bare `RungLink(rung)`,
the receiver the station flies. Every genie arm is cumulative on top of the causal path, as before.

## Result — `ccir_moderate`, floor at 0.55 delivery, 32 paired frames per point

| rung | shipped | + genie timing | + genie channel | recoverable total | AWGN floor | irreducible with every genie |
|---|---|---|---|---|---|---|
| 8 `bpsk` (anchor) | −1.9 dB | −2.1 (0.2) | −2.7 (0.6) | **0.8 dB** | −4.7 | 2.2 dB |
| 4 `qpsk` | +1.4 | +1.2 (0.2) | +0.2 (1.0) | **1.2 dB** | −1.0 | 1.5 dB |
| 0 `16qam r3/4` | +11.8 | +10.4 (**1.4**) | +9.9 (0.5) | **1.9 dB** | +7.1 | 2.8 dB |

On AWGN the shipped receiver equals every genie to ≤ 0.3 dB on all three rungs.

**Delay leg** (0.5 Hz Doppler, 0–2 ms spread, +8/+12/+20 dB): the shipped receiver matches genie
timing at every spread, e.g. 30–32/32 at +20 dB. The legacy causal fit falls to 18–19/32 at
1–2 ms. **The late-anchor defect is fully absorbed by the alignment.**

## What it means

* **Timing is solved on BPSK/QPSK (≤ 0.2 dB) but still costs 1.4 dB on 16-QAM.** The residual is
  rung 0's, and it is the largest single receiver term left.
* **Channel estimation is worth 0.5–1.0 dB on every rung.** That is the genie-tap gain over the
  shipped decision-directed estimate.
* **Recoverable receiver work is therefore 0.8–1.9 dB.** The irreducible fading loss, 1.5–2.8 dB,
  is larger than it on rungs 4 and 0, and about equal to it on rung 8.
* **The knee gap is mostly not receiver work.** CLAUDE.md quotes the chain's FER ≤ 0.10 crossings
  as 2–6 dB above the genie *surface* rows (`acq_gate_validation_2026-09-28.md`). That compares
  the chain against the baseband campaign at a different criterion. The receiver can account for
  at most ~2 dB of it, so the remainder sits in the baseband surface's own conditioning: the S→B
  config gap, noise referencing, and the knee's shape at FER 0.10 against 0.55. This was not
  measured here, and is the next question.

## Limits

* 32 frames per point on a 2 dB grid.
* One channel (`moderate`) plus AWGN.
* Three rungs; rungs 1–3 and 5–7 not run.

## Follow-up: is rung 0's 1.4 dB timing loss in the lead tolerance? A little (2026-10-04)

`scripts/run_rung0_tap_lead_tol.py`: rung 0 rebuilt at `tap_lead_tol` 0.02 (shipped), 0.005 and
0.001, all decoding the same station-chain audio. Settings: 96 blocks per cell, `moderate` and
`good`, +10 … +18 dB. Instrument only; the receiver is unchanged.

**Falsifier, written first:** no paired movement means the residual is not in lead selection.
**It did not fire.**

| tolerance | frames won | frames lost | exact McNemar p |
|---|---|---|---|
| 0.005 | 11 | 0 | ≈ 0.001 |
| 0.001 | 20 | 1 | ≈ 2e-5 |

Pooled over 960 frames. Real, but small: about +2% of frames, perhaps 0.2–0.3 dB of the 1.4 dB.
The rest is outside lead selection, most likely sub-symbol fine timing. Gate 11's
known-symbol timing (opt3) targets exactly that and is being landed next. **Re-measure rung 0
after it lands, before acting on this tolerance**, which would be a gated default change.
