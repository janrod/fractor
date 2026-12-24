# B: one number per rung, priced on one surface (2026-10-11)

Dated record; not edited after the fact. Evidence class `sim` (protosim) on the faithful channel
(`fer_source = "chain"`: every coherent rung's frame outcomes replayed from its measured station-chain
row), burst cap 16, 8 paired seeds, median goodput. Harness `scripts/run_one_number_protosim.py`, rows
`results/ladder_consistency_2026-10-11/one_number_full.json` (git-ignored). Owner gate: the ladder
consistency programme ([review](../reference/ladder_review_2026-10-11.md)).

## The change

* **One surface.** The selector priced rungs 0/3/6/7 on the genie-timed surface and 8/22/23/24 on the
  station chain (`"shipped+rung8"`, −0.6 … +0.9 dB apart at FER 0.10). It now prices every coherent
  rung on its chain row (`"chain"`).
* **One number.** `snr_floor_db` was typed by hand; rungs 0–8 still carried their 2400 Bd values, up to
  5.9 dB from the measurement. Every floor is now the rung's FER ≤ 0.10 crossing on its own regime
  (`good` for the calm rungs, `moderate` otherwise) from the row the selector prices it on
  (`arq.rate_control.measured_floor`), held equal by a test. Largest moves: rung 0 +12.0 → +17.9,
  rung 3 +6.0 → +9.3, rung 23 +2.0 → +5.2, rung 7 +2.0 → +4.7, rung 20 −2.0 → −3.3 dB@4k.

## Falsifier (written before the run) and arms

An arm is adopted only if no scenario's median goodput is ≥ 10% below `before` and no scenario
completes fewer sessions. Arms: `before` (shipped+rung8, hand floors), `chain_only` (chain pricing,
hand floors; added after a one-seed known-good pass showed the unknown-Doppler row moving both ways),
`after` (chain pricing, measured floors). Scenarios: static `good` (+2…+26, Doppler 0.1 Hz),
`moderate` (−8…+20, 0.5 Hz), unknown Doppler (−4…+16), two fades; 3 kB and 20 kB; 52 in all.

## Results

| arm | worst ratio | best ratio | fewer completions | verdict |
|---|---|---|---|---|
| chain_only | 1.00 | 1.20 (`good` +18 dB, 20 kB) | none | **passes** |
| after | 0.93 (unknown Doppler, 0 dB, 20 kB) | 1.20 (`good` +18 dB, 20 kB) | none | **passes** |

Where they move: `good` +14…+18 dB 1.12–1.20× in both arms (rung 0/24 priced on what the station's
receiver does); unknown Doppler +0…+8 dB 0.93–1.11× in `after` only, where the floors decide (no
curve prices a coherent rung without a Doppler). Every other scenario 1.00×.

## Reading

Both changes are adopted. The chain caveat stands: those rows carry `moderate` fade losses nobody has
explained, and protosim replays the same rows as its channel, so this measures the value of pricing on
the receiver the station runs given those rows. One behavioural consequence, pinned by
`test_on_the_chain_surface_the_offset_rests_near_minus_three_db`: rung 0's chain row on `good` floors at
2–3% FER above +22 dB (the genie row reached zero), so the outer loop rests near −3 dB there; the
sessions above at +22/+26 dB on `good` are unchanged (1.00×).
