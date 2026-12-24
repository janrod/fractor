# N4: longer codewords on rungs 2 and 3, and 64-QAM r2/3, through the chain (2026-10-10, evening)

Dated record; not edited after the fact. Evidence class `passband-sim`, the harness and method of
[`g1_chain_diversity_2026-10-10.md`](g1_chain_diversity_2026-10-10.md) (station chain, T/2 receiver,
128 paired blocks per cell; codes now built through `modem.turbo_qam.get_code`'s `"<rate>@z<lift>"`,
bit-identical to the cached ones). Cells `results/g1_chain_2026-10-10/cells_r23.jsonl`. Owner:
"follow your recs".

## FER ≤ 0.10 crossings (dB@4k)

| arm | `good` shipped → 4× / 8× | `moderate` shipped → 4× / 8× |
|---|---|---|
| rung 2 (16-QAM r1/2) | +11.70 → +11.44 / +11.77 | +12.12 → **+9.54 / +9.25** |
| rung 3 (8PSK r1/2) | +9.37 → +9.68 / +9.28 | +8.90 → **+7.71 / +6.99** |
| 64-QAM r2/3 (rung 0's frame) | **+23.48** → +24.28 (4× only) | +26.62 → **+22.57** |

## Reading

* **On `good`, a longer codeword helps only rung 4** (QPSK, −0.92 / −1.98 dB): rungs 0, 2 and 3 gain
  nothing there. Under the 2026-10-10 G1 scoring (rungs 0–4 on `good`) this lever cannot carry rungs
  0/2/3 to 30% (they need 2.2 / 2.4 / 2.5 dB); a 1–2 s codeword is still one fade at 0.1 Hz.
* **On `moderate` the lever is large** (rung 2 −2.6…−2.9, rung 3 −1.2…−1.9, 64-QAM r2/3 −4.1 dB), but
  rungs 0–4 are Doppler-gated off `moderate`. The rungs that fly there, 5–8, are the next measurement.
* **64-QAM r2/3 on the shipped code is a clean top-rung candidate on `good`**: FER ≤ 0.10 from
  +23.5 dB, 0.03 at +26…+29 — about 4460 bps delivered against rung 0's 3890 (+15%), without r5/6's
  0.11–0.20 floor ([`qam_top_2026-10-10.md`](qam_top_2026-10-10.md)).
