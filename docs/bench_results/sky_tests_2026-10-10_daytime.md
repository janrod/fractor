# Sky tests 2026-10-10, daytime: rung 22 rides the dispersive day, rungs 4 and 8 do not

Dated record; not edited after the fact. The morning's sunrise run is
[`sky_tests_2026-10-10.md`](sky_tests_2026-10-10.md); this is the 09:37–11:30 JST continuation
(owner present). IC-7300, 40 m, 100 W; KiwiSDRs ecoh, Okayama 22052, tokyo, tokyo_gnss (`real-HF`).
Per-CQ log: `results/sky_2026-10-10/cq_log.md`; flights `results/sky_2026-10-10/B*`, `C*`.

## What flew

* **Window B (09:37–10:50), 12 flights:** rung-16 control, rung 22 ×8, rung 4 ×8, control; the dial
  alternated 7.0535 / 7.0385 to compare channels. The test of the dispersion sweep's prediction
  (`coherent_dispersion_sweep_2026-10-09.md`): rung 22 decodes in the dispersive daytime, rung 4 does not.
* **Window C (10:50–11:30), 6 flights:** control, rung 22 ×8, rung 8 ×8, control, 7.0535 only.

Our FT8 CQ read +2…+12 dB at ecoh and tokyo through the whole period (2.5 kHz, jt9).

## Results (blocks decoded / attempted, all receivers)

| rung | window B | window C | total |
|---|---|---|---|
| 22 | **3/384** (B3 ecoh, B8 tokyo ×2) | **1/192** (C3 tokyo, −8.4 dB@4k) | **4/576** |
| 4 | 0/384 | — | 0/384 |
| 8 | — | 0/192 | 0/192 |
| 16 (control) | 31/96 | 13/48 | 44/144, −6.0 … −15.6 dB@4k |

* **The prediction held, with small counts:** on the daytime path rung 22 decoded where rungs 4 and 8 never
  did, at controls of −6…−15 dB@4k. Window B's falsifier (rung 22 0 in ≥ 3 flights with ecoh controls
  ≥ −5 dB and LOCK < 20%) did not fire. Rung 22: 33 frames on air in the corpus.
* **Interference across the day:** both channels clean 09:40–10:40 (gap p90 +1…+4 dB, ≤ 4% loud);
  at 10:45 the LOCK signature fired on 7.0385 (ecoh 5/16, tokyo 4/16), a carrier. The sunrise run's
  broadband bursts (06:14–06:50 on 7.0535) were gone.
* **FT8 strength did not predict data decodes:** CQs of +8…+12 dB at a receiver sat beside flights with
  no decode there (B4 ecoh +9, B11 tokyo +12) — the same power-is-not-decodability gap as 2026-10-09,
  with no interference in the gaps to blame this time.

## Reading

Daytime 40 m to these receivers is a rung-22-and-robust channel: the coherent rungs above 22 do not
survive it on air, as the chain sweep says they cannot on 2.8–4.2 ms paths. More daytime flying adds
rung-22 frames slowly (≈ 1 per 4 flights) and moves no other rung; the levers are a delay-spread
signal for the selector (C-disp option B) and the receiver's delay floor (R-eq).
