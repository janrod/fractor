# B1's slot: rungs 4 and 9 win no goodput band on any price row; rung 2 only while the 1 Hz gate stands (2026-12-10, `sim`)

Dated record; not edited after the fact. Step 2 item 1 of the fast-fading PRD
([PRD](../reference/prd_fast_fading_top_rung_2026-12-09.md) §7.1; owner 2026-12-10, "proceed with all"): the price
table that names the rungs that win no goodput band. The owner picks the slot from it.

## Method

`main` `b3762e88` on the Mac mini (`price_table.py`, `price_table2.py` in `~/fractor-bench-data/2026-12-10_cf/`). For
each channel and each SNR from −25 to +32 dB@4k in 0.25 dB steps, every rung priced with the selector's own
`RateController.goodput_bps` on that channel, admitted at or above its measured floor (`snr_floor_db`), the winner the
argmax. `poor` and `flutter` price the coherent rungs on their floor rules (no coherent row exists there; see
[C-poor](../reference/prd_poor_row_2026-12-10.md)) and the robust rungs on their crawl rows. Three eligibility sets:
all rungs (price only), the Doppler-gated rungs out (Doppler unknown or above 0.5 Hz), and the fast regime (robust
rungs only). A first pass without the floor admission let rungs 3 and 10 win down to −25 dB, because a row's FER is held
at its first grid point below the grid; with it, the low end goes to the robust rungs as the selector intends.

## The table

| rung | info bps | role outside selection | wins a band? |
|---|---|---|---|
| 2 | 1820 | — | none with every rung eligible; 1.25 dB on `poor` and `flutter` only while rungs 1 and 11 are gated |
| 4 | 16.4 | carries the 96-bit robust control frame (`PROTOCOL.md` §4) | none, in every set |
| 9 | 99.2 | none found | none, in every set (in the fast regime rung 8 wins 35.5 dB and rung 7 7.75) |

Every other rung wins at least one band in at least one set. Rung 15 wins from +23.75 dB on every row, but only at a
calibrated drive with `--top-rung` (opt-in), and the bench rigs' receive chains cap the link near +22 dB@4k.

## What it says for the slot

* **Rung 9** is the clean slot: it wins no band on any row or in any regime, and no frame type is tied to it.
* **Rung 4** wins none either, but the robust control frame rides it, so deleting it changes the control path.
* **Rung 15** (arm G's slot, as flown on `stack-sim`) wins the top of every row where its drive allows. Taking it
  gives up the 64-QAM top that the static-top PRD (§8) would make reachable.
* **Rung 2** is the gate's fallback at 1 Hz; if C-poor lands, rung 11 takes that band.

Per §7.1, Step 1's T2 is re-read with the chosen rung deleted before any landing. The S2 fade walk and the dead-rung
list are checked for the chosen rung at landing.
