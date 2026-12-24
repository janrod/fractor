# C-disp: dropping the Doppler gate is falsified; delay floors the whole coherent ladder (2026-10-10)

Dated record; not edited after the fact. Owner decision 2026-10-10: copy Mercury (drop the Doppler
gate on rungs 0–4) **if** its protosim falsifier does not fire
([`prd_delay_spread_gate_2026-10-09.md`](../reference/prd_delay_spread_gate_2026-10-09.md) §5). It fired.

## 1. Every coherent rung on long-delay channels (`passband-sim`)

`run_coherent_dispersion_sweep.py`, station chain, shipped receiver, two equal paths, 0.5 Hz
spread, 64 blocks per cell; FER at +10 / +20 / +30 dB@4k. Cells: `results/disp_all_2026-10-10/`.

| rung | 2.8 ms apart | 4.2 ms apart |
|---|---|---|
| 0 | 0.91 / 0.78 / 0.78 | 0.91 / 0.81 / 0.81 |
| 2 | 0.80 / 0.64 / 0.59 | 0.78 / 0.69 / 0.62 |
| 3 | 0.45 / 0.36 / 0.33 | 0.48 / 0.41 / 0.39 |
| 5 | 0.61 / 0.45 / 0.38 | 0.72 / 0.55 / 0.41 |
| 6 | 0.59 / 0.47 / 0.47 | 0.61 / 0.53 / 0.50 |
| 4 | 0.22 / 0.22 / 0.17 | 0.25 / 0.28 / 0.17 |
| 7 | 0.17 / 0.11 / 0.12 | 0.27 / 0.19 / 0.22 |
| 8 | 0.08 / 0.05 / 0.02 | 0.25 / 0.09 / 0.11 |
| 22 | 0.02 / 0.02 / 0.00 | 0.06 / 0.03 / 0.00 |

Every rung above 8 floors at 17–81% even at +30 dB, the ungated "moderate-safe" rungs 5–7 too.

## 2. The protosim A/B (`sim`)

`run_cdisp_protosim.py`, 23 scenarios × 8 seeds, paired, gate on (today) / off, median goodput.
`dop1-static+N` = a non-dispersive path with a known 1 Hz Doppler; `disp4-static+N` = the same with
the measured 4.2 ms per-rung loss above (protosim `isi_rung_loss`; robust rungs assumed unaffected).

| scenario | gate on | gate off | off / on |
|---|---|---|---|
| static+12 | 1641 | 1795 | 1.09 |
| static+4 | 969 | 1064 | 1.10 |
| drift+10-at−6dB/h | 1583 | 1768 | 1.12 |
| fade+6-to−6@10s | 124 | 175 | 1.41 |
| fade+6-to−13@10s | 40 | 74 | 1.86 |
| fade+6-to-0@8s | 229 | 196 | **0.86** |
| dop1-static+8 / +14 / +20 | 1230 / 1436 / 1454 | 1024 / 1428 / 2115 | **0.83** / 0.99 / 1.45 |
| disp4-static+8 / +14 / +20 | 820 / 507 / 664 | 683 / 299 / 237 | **0.83 / 0.59 / 0.36** |

The rest of the matrix is within ±2% or delivers nothing in either arm (`results/cdisp_ab_2026-10-10.json`).

## Reading

* **The falsifier fired** (five scenarios ≥ 10% worse): the gate is **kept**. Without it the
  selector reaches rungs 0–4 where they would work (most of the matrix gains 6–86%), but on a
  long-delay path delivery feedback does not step down fast enough and the session keeps paying
  for 17–81% frame loss (−17…−64%).
* Together with §1 this is the case for **option B, a delay-spread signal for the whole coherent
  ladder** — the Doppler gate both blocks the calm rungs where they work and leaves rungs 5–7
  unguarded where they fail.
* PRD Step 2 on the same selector (rung-1 method, SNR −25…+30 × Doppler × regime): rung 5 is picked
  at +13…+30 dB and rung 6 at +9…+12.5 whenever the Doppler is unknown or 1 Hz, rung 7 at +3…+8.5 in
  every slow case, rung 20 at 416 grid points incl. every fast-fading case — **none retires**; 5–7
  can only go once something other than the Doppler gate keeps the calm rungs safe.
