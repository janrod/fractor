# Algorithms first: the coherent receive faster in Python, every decision unchanged (2026-11-06)

Dated record; not edited after the fact. Evidence class `sim` (laptop, Apple M2 Max, one thread, BLAS pinned). The
owner's call for the Pi path (DECISIONS 2026-10-21): look for algorithmic wins of the Woodbury kind in Python before
porting more to Rust. The Amdahl estimate put a straight port at about 3.5×, short of the 4× the Pi needs
([`rust_amdahl_2026-10-21.md`](rust_amdahl_2026-10-21.md)).

## Method

- **Profile.** cProfile over `AdaptiveLink._decode_at` only (receive, not transmit) on
  `scripts/validate_fast_convolve.py`'s windows: four frames, T/2, flat and with a 1.1 ms second path at 0.5.
- **Decisions.** Every change must leave every receiver decision unchanged:
  - the decoded bits of every slot, the rung used, the slots and passes, and the SNR report (within 1e-3 dB);
  - over the shipped-ladder corpus (`CORPUS=shipped`: nine coherent rungs × +20 … −3 dB × flat/path × 2 seeds,
    180 windows);
  - and over a second corpus the changes were not tuned on (`CORPUS=wide`: other seeds, +15/+7/+2/−1 dB,
    144 windows).
  - The baseline is a worktree at `88e0211`.
- **Timing.** Process time, sequential, base and new trees alternated (A B A B).

## The changes

| | change | exactness | the component, on captured inputs |
|---|---|---|---|
| A | The Chase combiners at a rung share one LDPC decoder. Each used to build its own from the dense parity-check matrix (~69 ms on the 4× codes), and the combiners clear on every acknowledgement | identical (the decoder keeps no state between calls) | one construction per rung per link |
| B | Min-sum check update and syndrome on the contiguous per-check runs: parity by XOR-reduceat, counts by reduceat, edges by `repeat` instead of gathers through the check index | bit-identical to the form it replaced | decode 1.20–1.42× on the five shipped codes |
| C | `_sym_logpriors` accumulates bit by bit instead of summing an (n, b, M) selection | bit-identical | soft symbol + demap 2.2× on 16/64-QAM, 1.4–1.6× on QPSK/8-PSK |
| D | The T/2 equalizer's block designs through the banded Woodbury system. Hᴴ·H is Hermitian with bandwidth L−1: formed from the branches' tap correlations and solved by a banded Cholesky, no dense H built | exact algebra; equal to the dense solve to ~1e-14 | design 1.6× (rung 3) to 2.5× (rung 12) |
| E | The equalizer's soft cancellation and filter bank as one sliding-window contraction per branch (was ~120 shifted vector ops a call) | the same terms; r − ŷ formed before the filter | with D, the whole equalizer 1.75× (rung 3), 2.4× (rung 12), 2.15× (rung 15) |
| F | The decision-directed channel fit solves its blocks together: the normal equations when cond(AᴴA) < 1e6 (error ≤ 2e-10 relative), else a stacked SVD with lstsq's rank rule | agrees with one lstsq per block to 4e-15 on captured inputs | 4.0× |

Each has a test that pins its arithmetic against the form it replaced:

- `fec/tests/test_bp_runs_exact.py`
- `modem/tests/test_constellation.py`
- `modem/tests/test_eq_banded.py`, including edge geometries
- `modem/tests/test_dd_channel_blocks.py`, including rank-deficient blocks
- `arq/tests/test_chase_shared_decoder.py`

## Decisions

| corpus | windows | frames decoded, base → new | decisions that differ |
|---|---|---|---|
| shipped | 180 | 463 → 463 | 0 |
| wide | 144 | 374 → 374 | 0 |

## The whole receive

Decode process time over the shipped corpus, both trees run twice in turn: base 132.8 s and 132.7 s, new 83.0 s and
82.5 s. That is **0.62× overall (1.61× faster)** at the corpus's operating points: +20 … −3 dB, flat and a 1.1 ms
second path, four-frame bursts, T/2. The timing covers A–F.

A seventh change, G, landed after the timing ran: the receive downconverter's phasor is cached and sliced, and one
array serves every rung. It is bit-identical to computing each span (`modem/tests/test_passband.py`), and both corpora
still decide identically with it. Its saving, about 3.7 ms per 250 000 samples on each repeat use, is not in the
table.

| rung | base | new | ratio |
|---|---|---|---|
| 3 (BPSK, anchor) | 2.54 s | 2.26 s | 0.89× |
| 10 (BPSK, NR r1/4) | 4.88 s | 4.25 s | 0.87× |
| 13 (QPSK 4×) | 15.87 s | 11.20 s | 0.71× |
| 11 (QPSK 4×, lean) | 17.87 s | 11.87 s | 0.66× |
| 2 (8-PSK) | 8.62 s | 5.77 s | 0.67× |
| 1 (8-PSK, lean) | 10.37 s | 6.71 s | 0.65× |
| 12 (16-QAM 4×) | 32.51 s | 18.73 s | 0.58× |
| 0 (16-QAM r3/4) | 8.00 s | 4.77 s | 0.60× |
| 15 (64-QAM) | 32.11 s | 17.18 s | 0.54× |

The two BPSK rungs gain least: their receive is about 62–65% acquisition, which none of A–F touches. In the new
tree's profile, acquisition on rung 3 is:

- the matched filter, 20% (six a window: the full-capture detector, three CFO-wrap candidates, the completion, the
  refinement);
- the CFO refinement's grid and derotation, 14%;
- Schmidl–Cox, 9%.

The equalizer, now banded, is 18%.

## The real-time envelope

`passband-sim`. `scripts/run_realtime_envelope.py --seeds 3 --reps 3` on both trees, with A–G: one `RungLink.receive_burst` per
burst, at each rung's floor + 3 dB, eight frames on a coherent rung, one on a robust rung. The figure is CPU seconds
per second of airtime, quoted as × real time.

| rungs | base | new |
|---|---|---|
| 15 (64-QAM, the slowest) | 11.8× | 22.2× |
| 0 (16-QAM r3/4) | 26.2× | 41.7× |
| 1, 2, 10–13 | 49.6–65.7× | 79.3–96.8× |
| 3 (anchor) | 67.0× | 91.6× |
| robust 4–9, 14 | 90–234× | 88–235× (unchanged: nothing here touches them) |

Every frame decoded in both trees: 24/24 per coherent rung, 3/3 per robust rung.

## What it does to the Pi estimate

This repeats the 2026-10-21 Amdahl estimate on the new tree. Each kernel already ported to Rust is costed at the
lesser of:

- the new Python time; or
- the old Python time divided by the Rust ratio measured then (equalizer 3.5×, LDPC 3.6×, demap 2.9× on 64-QAM and
  3.9× on 16-QAM, matched filter 1.7×).

Everything else stays at the new Python time. The component times are cProfile cumulative over 12 windows a rung
(+4/+10/+20 dB, flat and path, two seeds):

| rung | base total | new Python alone | new Python + the Rust kernels | 2026-10-21 estimate |
|---|---|---|---|---|
| 3 | 1.45 s | 1.25× | ≈ 1.6× | 1.3× |
| 12 | 11.19 s | 1.78× | ≈ 3.2× | 1.5× |
| 15 | 15.42 s | 1.91× | ≈ 3.3× | 2.6× |

cProfile charges each Python-level call, so it overstates the new code's many small calls (the banded Cholesky
loop): the "new" columns are conservative. The unprofiled whole-receive ratios above (rung 12 1.73×, rung 15 1.87×)
agree for the QAM rungs.

The Pi's 4× is still not in sight on the anchor. Rung 3's remaining time is about 60% acquisition:

- the detector's full-capture matched filter and Schmidl–Cox;
- the CFO-wrap scan;
- the completion's and the refinement's windowed matched filters;
- the fine-timing search.

Both acquisition modules have been stable since 2026-10-21. That makes acquisition the next target, either
algorithmically or as the next Rust port. These figures are an estimate for the owner's Stage 0 call, not a
measurement on a Pi.
