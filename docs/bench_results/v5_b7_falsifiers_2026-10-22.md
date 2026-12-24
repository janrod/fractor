# W-v5 B7: every falsifier re-run once on v5 — all hold (2026-10-22)

Dated record; not edited after the fact. Evidence class `sim` (protosim; 16 paired seeds a cell; `moderate` for the
robust cells; sessions up to 3 h). Step B7 of the v5 bump ([PRD §4](../reference/prd_wire_v5_2026-10-13.md)): each
falsifier within its written bar, and a miss would have stopped the bump. Rows are in `results/v5_b7_2026-10-22/`.

## The bump's own falsifier: the standing matrix, v5 against v4

The baseline is `3f0150f`, the head before B3: frame v4, without B4's defaults, on the same renumbered ladder.
The instrument is `scripts/run_v5_bump_matrix.py`. Its rule was written in the docstring before either run: every
scenario's v5 median goodput is ≥ 0.98× v4's, with no fewer completions and no invariant failures.

| scenario | v4 done | v5 done | v5 / v4 median goodput |
|---|---|---|---|
| the nine coherent and deep-fade scenarios | 16/16 each | 16/16 each | 1.000 each |
| static −15 dB robust | 16/16, 0.96 bps | 16/16, 2.18 bps | 2.271 |

**It holds.** Protosim prices frames statistically, so B3's version nibble cannot move a coherent cell; the gain is
B4's.

## Item 3, the compact deep DATA frame (`scripts/run_v5_item3_compact.py`)

This leg ran with tiered control and the addressed CONNECT on. It was first run on a defective harness, fixed in
`c728744` (the defect is described under "Instrument defect" below), and re-run.

| bar (owner, 2026-10-17) | v5 | 2026-10-19, before v5 |
|---|---|---|
| 600 B at −17 dB completes on ≥ 12/16 seeds within 3 h | 16/16, median 43.4 min | 16/16, 47.7 min |
| 600 B at −16 dB, median ≤ 33 min | **25.9 min**, holds | 37.5 min, missed |
| no shallower cell or matrix scenario < 0.98× or fewer completions | none | — |
| zero invariant failures | 0 | — |

The arm with compact DATA off completes 0/16 at −17, −18 and −20 dB for 600 B. With 60 B, compact DATA is
2.8–3.2× faster at −17 to −20 dB.

**The −16 dB bar now holds.** The owner accepted item 3 into v5 on 2026-10-21 despite its 37.5-minute miss. With
H-ctl's cheaper control beside it, the cell reads 25.9 min.

## Item 4, the addressed CONNECT (`scripts/run_v5_item4_addressed.py`, re-run on the fixed harness)

- **Paired cells.** The standing matrix, the deep fades and two deep cells (600 B at −15 and −20 dB) are each
  16/16 and 1.000×.
- **The wrong target.** The arm calling JA1ZZZ ran 128 sessions: 0 established and 0 CONNECT_ACKs keyed.
- **Invariants.** Zero failures. **It holds.**

## H-ctl, tiered robust control (`scripts/run_hctl_falsifier.py`)

| cell | shipped / tiered median | speed-up | bar |
|---|---|---|---|
| 3 kB, −5 / −8 / −12 / −15 dB | 681/343, 775/436, 970/660, 1399/1374 s | 1.99 / 1.78 / 1.47 / 1.02 | ≥ 1.3 / 1.3 / 1.05 / 0.98 |
| 60 B, −5 … −20 dB | — | 3.48 … 1.10 | ≥ 0.98 |
| 3 kB, −20 dB | neither arm completes in 3 h (0/0) | — | no fewer completions: holds |
| the standing matrix and deep fades | — | 1.000 each | ≥ 0.98 |

Zero invariant or integrity failures. **It holds.** The end-to-end leg (`passband-sim`, the station's own streaming
receiver) is in [`v5_b4_protocol_2026-10-22.md`](v5_b4_protocol_2026-10-22.md): 0.76× / 0.82× session time at
−15 / −20 dB.

## Instrument defect, found and fixed during B7

Since B4, `TurnConfig` defaults `compact_deep_data` and `addressed_connect` to True. Protosim forwarded them to the
session only when the scenario set them True, so an arm that turned one off still had it on in the session:
- item 3's shipped arm chunked compact payloads while its link keyed v5 frames, giving 134 corrupted deliveries;
- item 4's shipped arm was silently addressed.

Both legs were re-run after the fix (`c728744`). The H-ctl leg and the standing matrix were unaffected: neither
turns compact DATA or the addressed CONNECT off. The two B4 tests that build a pre-v5 arm were re-verified with
identical figures.

## Next

Delete the three library switches, which existed only as these baseline arms; then B8 on the bench.
