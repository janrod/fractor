# Algorithms first, acquisition: the anchor's receive 1.49× faster than the base (2026-11-06)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max, one thread, BLAS pinned). It
follows [`wsr_algorithms_first_2026-11-06.md`](wsr_algorithms_first_2026-11-06.md) the same night: changes A–G left
rungs 3 and 10 only 1.12–1.14× faster, because about 60% of their receive is acquisition. The method, corpora and
baseline are that record's.


| | change | exactness | the component |
|---|---|---|---|
| H | The CFO derotations (the wrap scan's candidates, the completion and the refinement), `modem.passband.phase_ramp`: by blocks, `exp(−jω(lo + bB))·exp(−jωk)`, so n complex exponentials become n multiplies and about 2√n exponentials | to the rounding the direct form carries in ω·t (≈1e-12 at CFO frequencies) | 13.7× on 250 000 samples |
| I | The residual-CFO grid search's periodogram factored on its uniform grid: two small exponential tables and one matrix product instead of points × K exponentials (`_grid_periodogram`) | 4e-15 relative, the same argmax | 6× |

Both corpora decide identically with H and I: 0 of 180 and 0 of 144 windows differ.

Decode CPU on the shipped corpus's rungs, the tree before H and I (`c225674`, A–G) and after, alternated three times:

| rung | A–G | A–I | ratio | from the base |
|---|---|---|---|---|
| 3 | 2.03 s | 1.71 s | 0.84× | 2.54 → 1.71 s, 0.67× |
| 10 | 3.89 s | 3.39 s | 0.87× | 4.88 → 3.39 s, 0.69× |
| 13 | 10.85 s | 10.32 s | 0.95× | |
| 0 | 4.67 s | 4.56 s | 0.98× | |

The anchor's receive is now 1.49× faster than on the base tree, at these operating points.
