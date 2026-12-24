# N4: 4× long-code twins of rungs 5, 7, 8 priced as sessions (2026-10-11)

Dated record; not edited after the fact. Evidence class `sim` (protosim) on the faithful channel
(`fer_source = "chain"`, every coherent rung replayed from its measured station-chain row; see
[`qam_protosim_chain_2026-10-11.md`](qam_protosim_chain_2026-10-11.md)), burst cap 16 (the
station's), `moderate` surface, 8 paired seeds, median goodput. Harness
`scripts/run_twins_protosim.py`, rows `results/twins_2026-10-11/` (git-ignored).

## Method

Each twin is rung R's waveform, pilots and receiver with its code at 4× the length (`"1/2@z324"`,
k = 3888), appended in-process, priced on a chain row built from the measured 128-block T/2 cells
of [`rung23_lift4x_2026-10-10.md`](rung23_lift4x_2026-10-10.md) (`moderate`: rung 5 −2.32, rung 7
−1.27, rung 8 −1.90 dB at FER 0.10). Rungs 5 and 7 are retired from selection in their twin's arm
(as rung 4 was for rung 23); rung 8 is the anchor, carries control and stays, so its twin is added
beside it. Falsifier, written before the run: per twin, ≥ 10% better somewhere, none ≥ 10% worse.
Known-good check first: one seed per arm, each twin flown where expected.

## Results (twin arm / ladder, median goodput)

| twin | where it flies | gains | worst cell | verdict |
|---|---|---|---|---|
| rung 5 (16-QAM r1/2) | +12…+18 dB | 1.21–1.74× (20 kB), 1.10× (3 kB) | 1.00× | **passes** |
| rung 7 (QPSK r1/2) | +4…+8 dB | 1.10–1.80× | **0.90×** (+2 dB, 3 kB) | fires, on the line |
| rung 8 (BPSK, beside the anchor) | 0…+4 dB | up to 1.43× (+2 dB, 3 kB) | **0.84×** (+4 dB, 20 kB) | fires |

## Reading

Rung 5's twin is a proposal in rung 23's shape: append it, retire rung 5 from selection, chain-price
it. Rung 7's gains are large but its low edge (+2 dB, where the twin's 2.2 s frame meets rung 7's
crossing) costs a 3 kB transfer 10%; that edge wants understanding before a proposal. Rung 8's twin
beside the anchor is mixed and not proposed. All `sim`; the twins' rows are interpolated from
128-block cells on one channel.
