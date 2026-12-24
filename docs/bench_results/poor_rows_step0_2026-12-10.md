# The `poor` rows (C-poor Step 0): the harness reproduces, P0 fires on rung 1, and rung 0's row would over-price the station's receiver by 3 dB (2026-12-10, `passband-sim`)

Dated record; not edited after the fact. Step 0 of the `poor`-row PRD
([PRD](../reference/prd_poor_row_2026-12-10.md) §5), GO 2026-12-10 (owner, "proceed with the recs", `b2e46118`), its
known-good bar and P0 written before the run.

## What ran

`scripts/run_surface_through_chain.py` on `main` `b2e46118` (the 4 ms / 1 Hz channel a harness mapping added in that
commit), arm C, 256 blocks a point, the shipped grid (−2 to +26 dB@4k in 2 dB steps). The bench-b (`~/Dev/fb-cpoor`)
ran 17:30–20:32: every coherent rung at +30 dB AWGN, then every coherent rung on `poor` (1 Hz, 2 ms) and rungs 1, 11
and 13 on `watterson_4ms_1hz`, two pools of three. The Mac mini added rung 10's `poor` points at −6 and −4 dB, below
the grid (same commit). Logs and the driver: `~/fractor-bench-data/2026-12-10_cpoor/`; every row's points and
crossing: [`poor_rows_2026-12-10.json`](poor_rows_2026-12-10.json). Crossings are FER 0.10 by `fer_crossing_db`.

Arm C is the bare symbol-spaced `RungLink`, the receiver every shipped chain row is priced on. The station receives on
the T/2 receiver (`frac_spaced=True`). Step 0c decoded each block on both
([record](fast_fading_step0c_2026-12-09.md)); the PRD's reference table quotes its T/2 crossings.

## Known-good

- Every coherent rung decoded 8 of 8 at +30 dB AWGN.
- Rungs 1, 11 and 13 reproduce Step 0c's `poor` crossings within the 0.3 dB bar: +8.48, +2.62, +2.29 against +8.62,
  +2.81, +2.40 (−0.14, −0.19, −0.11). The bar quoted Step 0c's T/2 crossings; against its `sym` decodes of the same
  seeds, every rung both runs share reproduces to the hundredth (rungs 0, 1, 2, 3, 10, 11, 13).

## The rows

| rung | `poor`, `sym` (this run) | `poor`, T/2 (Step 0c) | T/2 − `sym` | FER above the crossing |
|---|---|---|---|---|
| 0 | +16.42 | +19.40 | **+2.98** | 0.008 from +24 dB |
| 1 | +8.48 | +8.62 | +0.14 | 0 from +16 dB |
| 2 | +8.09 | +8.19 | +0.10 | ≤ 0.008 |
| 3 | −0.24 | +0.29 | +0.53 | ≤ 0.016 |
| 10 | −3.73 | −3.65 | +0.08 | ≤ 0.023 |
| 11 | +2.62 | +2.81 | +0.19 | ≤ 0.012 |
| 12 | +8.94 | — (Step 0b's arm, not the rung) | — | ≤ 0.016 |
| 13 | +2.29 | +2.40 | +0.11 | ≤ 0.019 |
| 15 | +23.16, the first point under 0.10 on a floor | never | — | 0.055–0.078 at +24/+26; Step 0c's `sym` 0.07–0.10 to +38 dB |

Rung 15 has no usable `poor` row: its FER flattens near 0.06–0.10 and Step 0c's longer `sym` row never leaves that
band, so +23.16 is a grid point on the floor, not a waterfall.

## P0 (registered: rung 1's or rung 11's 4 ms crossing more than 2.0 dB above its `poor` crossing)

| rung | `poor` (2 ms) | 4 ms / 1 Hz | gap |
|---|---|---|---|
| 1 | +8.48 | +14.38 | **+5.90, fires** |
| 11 | +2.62 | +4.57 | +1.95, holds by 0.05 dB |
| 13 | +2.29 | +2.25 | −0.04 |

Rung 1's 4 ms row flattens into a floor of FER 0.03–0.11 from +12 to +26 dB; at 256 blocks its +12 and +14 dB points
(0.109, 0.113) sit within a standard error of 0.10, so its crossing lies between about +12 and +14.4 dB, more than
2 dB above `poor` either way. The 4× codewords (rungs 11 and 13) carry the extra 2 ms; 8PSK at k = 2418 does not. As
registered, Step 1's 4 ms cells decide whether the outer loop carries the gap.

## What this says

- The rows are measured and reproducible; Step 0's deliverable stands for rungs 1, 2, 3, 10, 11, 12 and 13.
- **Rung 0 on `poor` is a receiver gap, not a channel one.** The station's T/2 receiver needs 2.98 dB more than the
  `sym` row the selector would price, where every other rung's gap is 0.08–0.53 dB. Mapped as the PRD proposes,
  (0.5, 1.0] Hz would offer rung 0 about 3 dB early. This is the first measured case where the `sym`-priced rows
  and the station's receiver part by more than half a dB.
- Rung 15 cannot be priced on `poor`; it stays gated there.
- Rung 1 is dispersion-limited at 1 Hz with 4 ms of spread, as it was on 40 m after 07:40 JST.

## Owner calls

1. P0 fired: Step 1's 4 ms cells decide, as registered (Step 1 waits on B1's landing call).
2. Rung 0 at (0.5, 1.0] Hz: keep it gated there, or price it on its T/2 row. Recommended: keep it gated; pricing on a
   T/2 row is a convention change for every row and its own PRD.
3. Rung 15 stays gated on `poor` (no row to price).
