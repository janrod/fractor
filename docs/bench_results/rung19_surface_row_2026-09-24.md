# Rung 19's crawl-surface row — the −11.0 bench figure reproduces, and `good` is the worst channel

**Evidence class:** `sim` (passband, own acquisition, 8 Hz CFO).
`scripts/run_crawl_fer_surface.py --rungs 19 --channels moderate good poor flutter --blocks 128`.
Raw blocks in `results/crawl_surface_r19/`.

## Why it was measured

Rung 19 shipped with `fer_key=None` — no row in `arq/fer_surface_crawl.py` — so its **floor was
its only selection mechanism**. When the 2026-09-24 owner gate re-declared that floor
−11.0 → −10.0, it landed one dB from rung 16's −11.0, and `run_station_sim`'s derived deep-band
SNR tolerance collapsed 2.0 → 0.5 dB: half the new rung gap, and *tighter than the mid band*,
inverting the invariant that a tolerance never tightens as the channel worsens.

Choosing a different floor would have dodged that. Measuring the row removes the requirement
instead: with a curve, selection is on measured goodput rather than on a one-dB floor difference.

## The row

| channel | Doppler | FER ≤ 0.10 | FER ≤ 0.02 | shape through the floor |
|---|---|---|---|---|
| `good` | 0.1 Hz | **−9.5** | −7.0 | −11:0.27 −10:0.11 −9:0.06 −8:0.02 |
| `moderate` | 0.5 Hz | **−11.0** | −10.5 | −12:0.29 −11:0.07 −10:0.00 |
| `poor` | 1 Hz | −11.0 | −10.5 | −12:0.23 −11:0.05 −10:0.00 |
| `flutter` | 10 Hz | −11.5 | −10.5 | −12:0.27 −11:0.02 −10:0.00 |

**The −11.0 bench floor reproduces exactly on `moderate`**, the channel it was declared on
(FER 0.076 over 512 seeds originally; FER 0.07 at −11.0 here over 128 blocks). That measurement
was never wrong — what did not survive contact with the air was the *claim built on it*, that
rung 19 holds rung 16's floor.

**`good` is the worst channel for this rung, by 1.5 dB**, and it is the odd one out in shape as
well as threshold: a broad shallow ramp (0.27 → 0.02 across three dB) where the other three
fall off a cliff (0.29 → 0.00 across two). That is the same slow-fading signature measured twice
elsewhere the same night — `cliff_width_2026-09-23.md` (transition width is monotone in fade
rate) and `burst_position_2026-09-23.md` (positional decay appears only on slow channels). One
frame under 0.1 Hz sees essentially one fade state, so its outcome is a draw from the fade
distribution rather than a threshold crossing.

**That matters for the declared floor**, because a 21 MHz DX path is slow-fading. On the channel
class that resembles our real paths, rung 19 needs **−9.5** for FER ≤ 0.10. The gate's −10.0 sits
between `good` and `moderate` — marginally generous on the slowest paths, and far better founded
than the −11.0 it replaced, which is beaten on every channel except `good` and is 1.5 dB optimistic
there.

## What is NOT done here

**Nothing is emitted into `arq/fer_surface_crawl.py` and no `OperatingPoint.fer_key` is set.**
A key pointing at a row that does not exist is worse than no key, and wiring rung 19 alone would
leave rungs 20/21 still pricing on their floors — a mixed regime inside one family. Rungs 20 and
21 are being measured on the same grid; wiring all three together is a **selection-behaviour
change and therefore an owner gate**.

When that lands, the deep-band tolerance question resolves on its own: selection stops depending
on a one-dB floor difference, and `test_the_schedule_is_total_and_any_tightening_is_earned` can
go back to asserting plain monotonicity.
