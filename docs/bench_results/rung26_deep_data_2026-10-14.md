# Rung 26, the deep data rung, lands (2026-10-14)

Dated record; not edited after the fact. Evidence class `sim` (crawl harness, protosim). Owner gate
2026-10-14 ("build it"); PRD [`prd_deep_data_2026-10-13.md`](../reference/prd_deep_data_2026-10-13.md);
Step 0 [`p9_deep_data_step0_2026-10-13.md`](p9_deep_data_step0_2026-10-13.md).

**What it is.** Rung 19's waveform at half the keying rate, appended as `rate_idx` 26 (nothing renumbers):
* 32-FSK at 4000/234 = 17.09 Bd with the spacing at 1/T, and f0 307.69 Hz (18 whole cycles per symbol);
* rung 19's L192 preamble, the k9_r13 convolutional code and a 972-bit block;
* a 42.76 s key-down, 28.26 bps `info_bps`, about 20.7 bps of user payload.

**Measured.**

| | value |
|---|---|
| crawl-surface rows, shipped receiver, `run_crawl_fer_surface.py --rungs 26` (rows `results/crawl_rows_r26/`) | FER ≤ 0.10 from −16.63 (static) / −12.96 (good) / **−14.43 (moderate)** / −14.69 (poor) / −13.68 (flutter) dB@4k |
| declared floor | **−14.4** dB@4k, the measured `moderate` crossing (the programme-B rule); rung 19's is −11.2 |
| with the DD retry (Step 0, `moderate`) | −15.27 dB@4k |
| −26 dB bandwidth | **688.6 Hz** (20 frames, nperseg 8192; 575.0 Hz at 99%), half rung 19's |
| G1, key-down, own band | **12.0%** at the shipped crossing, 14.4% with the DD retry: the best robust rung (rung 19 12.4% with the retry), inside the strict FST4 bar's estimated 11.6–16.3% |

**Priced in sessions** (`scripts/run_rung26_protosim.py`, 16 paired seeds; rows
`results/rung26/protosim_2026-10-14.json`). The landing falsifier was written in the PRD before the run:
≥ 1.5× in two of −13…−16 dB, no scenario < 0.95×, zero violations. **Passes.**

| robust 3 kB, `moderate` | delivered without / with | median goodput with |
|---|---|---|
| −12 dB | 16 / 16 | 20.4 bps (1.03×) |
| −13 dB | 6 / 16 | 20.1 bps |
| −14 dB | 0 / 16 | 20.1 bps |
| −15 dB | 0 / 16 | 14.7 bps |
| −16 dB | 0 / 7 | — |

* `good` −13 dB went from 9/16 to 16/16 delivered (7.5×), and `good` −15 from 0 to 15/16.
* `poor` −13 / −15 went from 3 and 0 to 16/16 each.
* Robust −15 dB 60 B ran 4.4× faster.
* The standing matrix was 1.000×, and the deep fades read 1.000–1.064×.

**The trades, stated.**
* **Rung 16 loses its goodput window.** Rung 26 owns −16…−12 dB. Rung 16 keeps its real-path evidence
  (to 9212 km), its place on the ladder and in every robust listen set, so both selector-bypass paths
  still reach it. Rung 26 has no real-HF evidence yet.
* **The S2 fade walk was made single-crossing.** With rung 26 in the plain floor order, the walk went
  19 → 16 → 26: 972 → 96 → 972, crossing the block-size boundary twice. `AdaptiveLink._fade_walk` now
  takes the 972-bit rungs first, then only the 96-bit rungs deeper than the deepest of them:
  [20, 21, 19, 26, 17, 18].
* **One residual, traced and not fixed.** On the 20 kB fade to −6 dB, 63 of 64 sessions deliver against
  64 of 64 without rung 26, the same seed (8) in both runs; median +1.3%.
  * After the fade the responder keeps transmitting on coherent rung 8, which the initiator cannot
    hear at −6 dB, so the initiator walks deeper on silence.
  * Meanwhile the responder listens on the rungs it commanded, which miss the initiator's rung-19
    frames; the session gives up at 1120 s.
  * The single-crossing walk does not change it. It is an S2 coordination case, filed in BACKLOG.
