# Where a Fractor receive actually spends its time

**Evidence class: `laptop-profile`** — Python reference implementation, Apple M-series
arm64, macOS, `cc` (Apple clang 21), single process, BLAS pinned to one thread. These
are **ratios on one machine, not a real-time budget**; per `CLAUDE.md`, real-time
feasibility is a Pi + port question and nothing here bounds it.

Measured 2026-09-13 as Phase 3 groundwork (`docs/design.md` §7 Phase 3.2/3.3).

> **RESTATED 2026-09-13, later the same day.** The original table was invalidated twice over —
> by the matched-filter windowing change, and by T/2 becoming the station default — and has now
> been re-measured against both. The numbers below the Headline are the *restated* ones unless a
> row says otherwise; where an original figure is quoted for comparison it is labelled.
>
> **Restated measurement**: rungs 8/2/0 × {symbol-spaced, T/2}, `--reps 9`, **two full passes**
> run strictly sequentially, `time.process_time()`, BLAS pinned, load average 5.65 → 4.18 across
> the set. Pass-to-pass spread ≤3%. Every decode bit-exact against its sidecar.
>
> | rung | symbol-spaced | T/2 (**shipped default**) |
> |---|---|---|
> | 8 (anchor) | 0.1563 / 0.1534 s | **0.1600 / 0.1585 s** |
> | 2 (8PSK) | 0.1131 / 0.1177 s | **0.1177 / 0.1165 s** |
> | 0 (16QAM r3/4) | 0.1214 / 0.1213 s | **0.1212 / 0.1184 s** |
>
> **T/2 is nearly free** — +2.5% on the anchor, a wash at rung 0. The concern that the shipped
> two-samples-per-symbol default would inflate every per-slot cost does not survive measurement.
>
> **Do not compare these absolutes to the original 0.334 s / 0.279 s to compute a speedup.** The
> two sets were taken on different days under different load, and this project has already
> published one cross-conditions ratio that was wrong (1.83× for a real 1.44×). The defensible
> figure for the windowing change is the **paired, interleaved, same-process 1.58–1.71×** — and
> that itself holds only *at a capture-to-burst ratio of 17.7–19.8×*, falling to 1.00–1.02× when
> the burst fills the capture.

## Headline

> **Synchronization still dominates a single-frame receive; FEC is ~1%.**
> The single hottest kernel is **`_fine_timing`'s strided PN correlation at 36–37%**,
> and the **RRC matched filter is second at 41% across its four call sites**, of which
> `_detect_bb` alone — the one pass deliberately left at full capture length — is **28.7%**.

This inverts the assumption the phase plan is written around, and the 2026-09-13 restatement
then inverted part of it again. `design.md` §7 Phase 2 treats the turbo equalizer ↔ LDPC loop
as "the actual novel/hard work"; measured, the turbo equalizer is 5–7.7% and LDPC
belief-propagation is 0.4–1.6%. **Porting the LDPC decoder first would optimise ~1% of the
receive path** — that conclusion is unchanged and is the durable finding here.

What *did* change: the original table named the RRC matched filter the hottest kernel at
56.8–59.6%, which is why the scaffold in `src/` spends three of its six golden vectors on
`fractor_fir_cf64`. After the matched-filter windowing change, the filter is 41.0% (rung 8) /
40.0% (rung 2) and **`_fine_timing` is the new leader**. The corpus happens to cover it
already (`ftc_*` vectors, `fractor_fine_timing_corr`), but "port the FIR first" is no longer
what this profile says.

**One caveat before that becomes an argument for porting.** `_fine_timing` is 0.440 s *self*
time out of 0.523 s cumulative — ~84% in its own bytecode, not in the NumPy calls beneath it.
It is a Python `for` loop over candidate offsets doing a strided gather plus a 120-point
`np.vdot` each pass, and it recomputes `sps * np.arange(preamble_len)` every iteration. That
is the profile of an **un-vectorised formulation**, which a single strided matrix product might
capture without leaving Python at all. Until that is tried and measured, this row is not
evidence for a port — it is evidence that one kernel is written badly. See §9 kill criterion 1.

## Method

Three real saved two-radio captures (real SSB chain, both directions), decoded through
the shipping `arq.phy.RungLink.receive_burst`. Every decode was verified **bit-exact**
against its transmitted-bits sidecar before its profile was accepted.

| case | rung | direction | capture | samples | audio | k | bit-exact |
|---|---|---|---|---|---|---|---|
| r8 | 8 (BPSK r1/2, the anchor) | IC-7300 → TX-500 | `conf_r8_t0` | 368640 | 7.68 s | 972 | yes |
| r2 | 2 (8PSK) | TX-500 → IC-7300 | `conf_r2_t0` | 325632 | 6.78 s | 972 | yes |
| r0 | 0 (16QAM r3/4, top rung) | TX-500 → IC-7300 | `conf_r0_t0` | 325632 | 6.78 s | 1458 | yes |

Exact commands (from the repo root):

```bash
# Subsystem profile. RESTATED RUN (2026-09-13): reps=9, BOTH receive paths, two full
# passes so the spread is reported rather than a single central value. Strictly
# sequential -- parallel timing runs manufacture the contention they then measure.
# `--t2` selects receive_burst_fs, the station default since the T/2 owner gate; without
# it you profile a receiver the deployable no longer runs.
for PASS in A B; do
  for MODE in "" "--t2"; do
    for R in 8 2 0; do
      OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
        ./.venv/bin/python rust/tools/profile_rx.py --rung $R --reps 9 $MODE
    done
  done
done
# (the original table was produced with --reps 5, one pass, symbol-spaced only)

# per-call-site attribution of the FIR cost (monkeypatched np.convolve)
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  ./.venv/bin/python rust/tools/convsites.py
```

Timing is `time.process_time`. `cProfile` overhead was measured, not assumed: an
un-profiled reference timing runs first, and the profiled self-time total is
**1.05–1.08×** it, so the attribution below is not distorted by instrumentation.

Attribution method: `cProfile` self-time (`tottime`), with every non-repo leaf
(NumPy/SciPy builtins such as `numpy._core._multiarray_umath.correlate`)
**redistributed to the repo functions that called it**, weighted by the cumulative
time each caller drew. Self-time sums to 100% with no double counting, which
`cumtime` alone cannot do for nested calls. Unattributable residue was 0.0%.

## Subsystem breakdown (% of decode)

**Restated 2026-09-13** on the T/2 path (the shipped default), post-windowing. The original
columns are kept beneath for comparison, because the *difference* between them is the clearest
statement of what the windowing change did.

| subsystem (restated, T/2) | r8 | r2 | r0 |
|---|---|---|---|
| **Sync: fine timing** (`_fine_timing`/`_interp`/`_timing_score`) | **36.2%** | **44.9%** | **42.1%** |
| **Sync: Schmidl-Cox detect** (`_detect_bb`) | **28.0%** | **32.3%** | **33.8%** |
| Sync: CFO refine + wrap-candidate scan | 9.7% | 4.6% | 4.8% |
| Sync: acquire/receive driver (`_complete_acquire`) | 5.9% | 2.7% | 2.7% |
| Sync: Schmidl-Cox metric (`modem/acquisition.py`) | 4.7% | 5.0% | 5.1% |
| Sync: sample-clock drift tracking | 2.4% | — | — |
| **— synchronization subtotal —** | **~87%** | **~90%** | **~89%** |
| Turbo equalizer (MMSE soft-IC) | 7.7% | 5.2% | 5.3% |
| Channel estimation (LS) | 2.0% | — | — |
| Resampling / FIR (`scipy.signal`) | 1.2% | 1.5% | 1.5% |
| FFT | 0.7% | 0.9% | — |
| **LDPC belief-propagation** | **0.4%** | — | **1.6%** |

Absolute per-decode cost (un-profiled `process_time`, T/2, two passes): **r8 0.1600 / 0.1585 s,
r2 0.1177 / 0.1165 s, r0 0.1212 / 0.1184 s.**

Two shifts matter. **`_complete_acquire` fell 19.2% → 5.9%** — that is exactly the call windowing
bounded, and it is the single clearest confirmation the change did what it claimed. And **fine
timing overtook the matched filter**, not because it got slower but because the filter got
cheaper; see the Headline's caveat about it being an un-vectorised loop rather than an
irreducible kernel.

<details><summary>Original columns (pre-windowing, symbol-spaced) — superseded, kept for the delta</summary>

| subsystem | r8 | r2 | r0 |
|---|---|---|---|
| Sync: CFO refine + wrap-candidate scan | 25.0% | 24.3% | 23.4% |
| Sync: fine timing (preamble cross-correlation) | 24.7% | 26.6% | 24.7% |
| Sync: Schmidl-Cox detect (`_detect_bb`) | 19.7% | 20.7% | 20.2% |
| Sync: acquire/receive driver (`_complete_acquire` re-filter) | 19.2% | 20.5% | 19.7% |
| Sync: Schmidl-Cox metric | 3.3% | 3.1% | 2.9% |
| Sync: sample-clock drift tracking | 1.7% | 0.4% | 0.4% |
| — synchronization subtotal — | 93.6% | 95.6% | 91.3% |
| Turbo equalizer | 2.8% | 1.3% | 2.9% |
| LDPC belief-propagation | 0.3% | 0.7% | 2.4% |

Absolute per-decode cost then: r8 0.333 s, r2 0.280 s, r0 0.295 s. **Do not difference these
against the restated absolutes to compute a speedup** — different day, different load.

</details>

LDPC cost rises with rung (0.3% → 2.4%) exactly as expected: rung 0 is the top rung
with the largest block (k=1458) and a high-rate QC-LDPC that needs more BP iterations.
Even at its worst it is **2.4%**.

## The hottest kernel, by call site

`np.convolve` (complex×real, 401 real RRC taps) — `numpy` dispatches it to the
`_multiarray_umath.correlate` builtin. Per single-frame decode:

**Restated 2026-09-13** (T/2, post-windowing), from `rust/tools/convsites.py`:

| call site | calls | input length | time (r8) | % of decode |
|---|---|---|---|---|
| `_detect_bb` — **full capture, untouched by design** | 1 | 368640 | 0.0437 s | **28.7%** |
| `_complete_acquire` — **windowed** | 1 | **71121** | 0.0082 s | 5.4% |
| `_refine_cfo` — **windowed** | 1 | **63601** | 0.0077 s | 5.0% |
| `_resolve_cfo_wrap` | 3 | 7840 | 0.0028 s | 1.8% |
| **total** | **6** | | **0.0624 s** | **41.0%** |

Rung 2 agrees: **40.0%**. Originally these were three full-length passes at 18.5–18.6% each,
**56.8%** total (r8) / 59.6% (r2); the two windowed sites now run on 71k and 64k samples
instead of 369k, which is the windowing change doing exactly what it claimed.

**The hottest kernel is now `OTALink._fine_timing`, not the filter** — 36.2% of the decode as a
subsystem (with `_interp`/`_timing_score`), ~0.048 s of it in `_fine_timing` itself. It runs
**four times** per decode (once per CFO wrap candidate, plus once in `_complete_acquire`).

**But it is not an irreducible kernel.** It is 0.440 s self time of 0.523 s cumulative — ~84% in
its own bytecode rather than in NumPy — because it loops over candidate offsets doing a strided
gather plus a 120-point `np.vdot` each pass, recomputing `sps * np.arange(preamble_len)` every
iteration. Replacing the loop with one gather and a single matrix–vector product, measured on the
four real calls of a rung-8 decode: **10.4× / 13.1× / 11.3× / 12.5×, bit-identical** (same
`best_s`, correlation within 1e-9). That is **~0.048 s → ~0.004 s, about 27% of the whole receive
path, without leaving Python.**

**Those two kernels are ~65% of the receive path** (36–37% + 28.7%), and neither involves the
FEC. Read that alongside the previous paragraph before treating it as a case for porting: one of
the two is currently large because of how it is written, not because of what it computes.

Confidence: **high**, and higher for the restated figures than the original ones. Three
independent captures across three rungs and two radio directions agree within a few points; the
matched-filter share comes from direct per-call-site timing (`convsites.py`, a monkeypatched
`np.convolve`), not from inference over a profile tree; cProfile overhead is bounded at
1.05–1.08×; and the restated run was taken twice end to end with **≤3% pass-to-pass spread**,
at load average 5.65 falling to 4.18.

Two limits on that confidence, both load-bearing. The absolutes are **not** comparable with the
original table's — different day, different load — so the windowing speedup is quoted from the
paired same-process measurement (1.58–1.71×) and never by differencing these numbers. And every
figure here is one capture per rung: three captures is enough to see that the rungs agree, and
not enough to characterise variation *within* a rung.

Geometry the kernels run at: `sps=20`, RRC `401` taps (`span=10`, `beta=0.35`,
unit-energy), `carrier_hz=1500`, `audio_fs=48000`, `symbol_rate=2400`, acquisition
preamble `ls=16 m=16` (256 symbols), turbo PN preamble `120` symbols,
`cfo_wrap_candidates=1` (⇒ 3 hypotheses).

## Two findings worth flagging — finding 1 has since been built and shipped

**1. The capture is matched-filtered three times at full length. — BUILT AND SHIPPED, same day.**
The prediction below was acted on: `_complete_acquire` and `_refine_cfo` are now windowed to the
span actually consumed, `_detect_bb` is deliberately untouched, and the change is bit-exact
across 96 single-frame and 12 multi-frame decodes (`max_abs_diff = 0.0`). Commit `9dc5ee2`.

It went through the gate this section asked for, and the measured outcome is close to the
prediction: `_complete_acquire` fell **19.2% → 5.9%** of the decode, and total `np.convolve`
cost fell from 56.8% to **41.0%** at rung 8. The predicted "~37% of the whole decode" was
optimistic — the realised saving is smaller because `_detect_bb` alone is 28.7% and was never a
candidate. The speedup, stated with its operating point: **1.58–1.71× at a capture-to-burst
ratio of 17.7–19.8×, falling to 1.00–1.02× when the burst fills the capture.**

The original text follows, unchanged, because the prediction is worth keeping next to the result:

> The r8 capture is 7.68 s of audio; one rung-8 frame is ~1.3 s of airtime. `_detect_bb`
> genuinely needs the whole window (it is searching for the preamble). But `_complete_acquire`
> and `_refine_cfo` each re-filter the **entire** capture after a de-rotation, while everything
> downstream indexes only the located frame's own span. Windowing those two re-filters to the
> frame extent would remove ~2/3 of the FIR cost — **~37% of the whole decode** — in Python,
> before any C is written.

**2. The arithmetic volume is well above the §5 estimate.** Three full-length calls is
3 × 368640 × 401 ≈ **4.4 × 10⁸ complex×real MACs per single-frame decode**, against a
rung-8 frame airtime of ~1.3 s. `design.md` §5 sizes the real-time budget at
"~100 MFLOPS-equivalent". The matched filter alone, as currently structured, is
roughly an order of magnitude past that. I am flagging the arithmetic count, which is
exact; I am **not** claiming the Pi cannot do it — finding 1 removes most of this,
the RRC is symmetric (foldable, halving the multiplies), the filter is real (2 flops
per tap, not 6), and an FFT overlap-save restructure is available. That is Phase 3.3's
actual question and it cannot be answered on this machine.

## Relation to the port PRD

[`docs/reference/prd_rust_port.md`](../docs/reference/prd_rust_port.md) (Proposed, unsigned)
specifies this work as its **Stage 0**, which it marks as instrument work and explicitly
ungated: *"Apportion one `receive_burst` among the §4.1 kernels. Nothing is ported before
its share is measured"*, and *"Build the golden-vector harness and freeze the corpus."*
Both are now done for the coherent family. What the measurement says about the PRD's own
open items:

**§9 kill criterion 2 — "the per-kernel split is flat" — is NOT met, but by less than before.**
Restated, the split is still peaked: the top kernel is **36–37%** (`_fine_timing`) and the top
two are **~65%** (adding `_detect_bb`'s matched filter at 28.7%). The original reading was
56.8–59.6% for one and ~76% for two. On this criterion the port remains viable — with the
caveat in the Headline that the new leader is an un-vectorised Python loop, and a kernel that
is merely written badly is not a kernel that needs a different language.

**§9 kill criterion 1 — "dominated by slot count, not per-slot cost" — is not refuted, and the
2026-09-13 work supports it considerably more strongly than "mildly".** Everything that dominates
here (matched filter, Schmidl-Cox, fine timing, CFO search) is work the receiver does *per
window*, driven by window length, not by how many payload bits arrived — the same mechanism as
the PRD's §1.3 and the acquisition-gate work.

What changed is that the reading stopped being an inference about the profile's *shape* and
became two measured results. **Two independent optimisations, both pure Python, both bit-exact on
the decoder's outputs, neither touching a kernel's arithmetic:**

| change | what it did | decode speedup |
|---|---|---|
| matched-filter windowing | stopped filtering empty air | 1.58–1.71× *at 17.7–19.8× capture-to-burst* |
| `_fine_timing` vectorisation | stopped looping where a matmul served | 1.39× (r8 T/2), 1.57× (r0 T/2) |

Both are the signature criterion 1 predicts: cost driven by how much work the receiver is *asked
to do*, not by how fast each operation runs. **Rung 8 on the shipped T/2 path now decodes in
115 ms**, against `M4_PER_SLOT_S = 0.07 s` — a gap of **1.64×**, where §1.4 was written around
4.8×. Most of the discrepancy the PRD set out to reconcile turned out to be removable work rather
than a disagreement about what the constant measures.

Do not read the two speedups as compounding to a single figure — they were measured at different
times, and multiplying ratios across conditions is how this project published 1.83× for a real
1.44×. The 115 ms is a direct measurement and needs no such arithmetic.

**This is still not a recommendation to cancel the port**, which is the owner's call under Q1.
Two things genuinely favour porting: criterion 2 is not met (the split is still peaked, ~65% in
two kernels), and none of this touches the Pi, where the real-time question actually lives. But
the honest state is that the *measured* case for a port is weaker than when this PRD was written,
and the remaining candidates should be exhausted first — window sizing, the acquisition gate and
the streaming receiver all still exist in some state today.

**One candidate was named here and has been measured out — with a lesson attached.** An earlier
revision of this section listed `_wide_fine_timing` in `modem/turbo_robust_acq.py` as the same
scalar-scan shape awaiting the same treatment. **It is not a candidate, and the reasoning that put
it here was wrong.** It is not on the robust crawl path at all: rungs 16/17/18 are served by
`modem/split_baud.py`, confirmed three ways — `RungLink(16/17/18)` all build `SplitBaudLink`, a
bit-exact rung-16 decode contains zero frames from `turbo_robust_acq`, and the module is absent
from the station's import closure. The reachability register already carries it `parked`
(`scripts/tests/reachability.py`). On the one path that does call it, it is **0.11% of a decode**,
called once over ~1080 offsets against a decode dominated by the equalizer — where its sibling was
36–37%, called four times over ~5360 offsets. Same shape, three orders of magnitude less leverage.

The lesson is the reusable part: **that claim was made from code shape without checking the call
path**, and it then sat in two documents as a port candidate. A kernel's shape says what a
transformation *would* do; only the call path says whether it is worth doing.

**And a suspect is removed from the turnaround investigation.** A real rung-16 crawl decode of
14.6 s of audio completes in **31 ms**, ~60% of it in a single already-vectorised `c_einsum` in
`modem/fsk_acquisition.py`. Establishment riding the deep rungs is therefore *not* a contributor to
the slot overruns — it is three orders of magnitude below a coherent-rung decode.

**§4.1 undercounted the matched filter — and the count has since changed again.** §4.1 lists
"two O(N·401) direct `np.convolve` passes per ungated window". As originally measured it was
**three full-length passes** (`_detect_bb`, `_complete_acquire`, `_refine_cfo`) plus three short
windowed ones in the wrap scan — six calls, 56.8% of the decode.

**Restated after the windowing change:** one full-length pass (`_detect_bb`, deliberately
untouched) plus five windowed ones, still six calls, now **41.0%** of the decode at rung 8 and
40.0% at rung 2. Bit-exact across 96 single-frame and 12 multi-frame decodes, window-vs-full
`max_abs_diff = 0.0`. So §4.1's count was low, and the correction to it is now itself historical;
41% is the figure Stage 0 should carry.

**§6 Stage 1 ordering should be revisited against the PRD's own rule.** Stage 1 proposes
the BP decoder first, on the grounds that it is the most self-contained and most
repeated. Both are true, and it is measured here at **0.3–2.4%** of the receive path.
Porting it first satisfies "most testable" but not "nothing is ported before its share is
measured", now that the share is known.

**§1.4's anchor discrepancy — partially resolved, and the rest explicitly not.** The PRD
flags `M4_PER_SLOT_S = 0.07` s against a measured 0.334 s `receive_burst` as 4.8× apart
with "no measurement in this repo separating them". This profile separates the two
candidate quantities:

| quantity | r8 | r2 | r0 |
|---|---|---|---|
| whole `receive_burst`, **restated 2026-09-13 (T/2, post-windowing)** | **0.160 s** | **0.117 s** | **0.121 s** |
| whole `receive_burst`, original (pre-windowing, symbol-spaced) | 0.333 s | 0.280 s | 0.295 s |
| turbo decode proper (equalizer + LDPC + demap + channel est + driver) | **0.017 s** | **0.008 s** | **0.021 s** |

The turbo-decode-proper row is **unchanged by design**: windowing removed synchronization work
only, so the payload-side cost should not move, and it does not (~0.018 s at r8 restated).

So `0.07` is still **neither** quantity — but the gap has narrowed on one side. It is ~4× larger
than the turbo decode, and **2.2× smaller** than a whole `receive_burst`, where the original
reading was 4–5× smaller. Most of the discrepancy §1.4 flags was synchronization work that has
since been removed rather than a disagreement about what the constant means.

**The window-length hypothesis below now looks better than when it was written, and still is not
proven.** Two clean points gave a fixed cost plus ~0.030 s per second of window, extrapolating to
~0.14 s at a rung-8 frame's 1.317 s of airtime. The restated measurement on a 7.68 s capture is
0.160 s. Those are consistent, but this is still two points extrapolated outside their range, and
the agreement is with a *different* quantity than the one extrapolated. It remains a hypothesis;
the purpose-built swept capture set described below is still the right next measurement.

The obvious candidate explanation is window length — these captures are 6.8–7.7 s while
a rung-8 frame is 1.317 s of airtime, and the sync cost scales with the window while the
payload cost does not. **I tried to measure that and could not, so I am not claiming
it.** The attempt (`rust/tools/window_scaling.py`, kept so these numbers are reproducible,
not because it succeeded) cropped the r8 capture to
shorter windows, but the capture carries signal across its whole 7.68 s, so cropping does
not isolate a single frame: every window below 6.0 s failed to decode and took a
different code path, giving non-monotonic timings (0.305 s at 2.0 s, 0.151 s at 3.0 s).
The only two clean, bit-exact points (6.00 s → 0.2816 s; 7.68 s → 0.3319 s) are
consistent with a fixed cost plus ~0.030 s per second of window, which would extrapolate
to ~0.14 s at a 1.3 s window — but **two points is not a sweep, and that extrapolates
outside the measured range**, so it is a hypothesis, not a result.

Resolving §1.4 properly needs a purpose-built capture set with a known single frame and a
controlled amount of leading/trailing silence, swept over window length. That is the
right next Stage 0 measurement and it is not done here.

## Recommendation

**Superseded by the 2026-09-13 restatement.** The original recommendation was to port
`fractor_fir_cf64` first, on the strength of its 56.8–59.6% share — which is why `src/` and three
of the six golden vectors are built around it. After windowing, the ordering has changed.

**`_fine_timing` was vectorised, and it worked — the profile's leader is gone.** The loop over
candidate offsets is now one strided gather and a single matrix–vector product. Measured paired
and interleaved in one process, BLAS pinned, 9 reps, medians:

| operating point | kernel | **whole `receive_burst`** |
|---|---|---|
| rung 8, T/2 (station default), 1 frame | 48.06 → 3.78 ms (**12.7×**) | 159.3 → **115.0 ms** (**1.39×**) |
| rung 8, symbol-spaced | 48.00 → 3.72 ms (12.9×) | 154.6 → 109.2 ms (1.42×) |
| rung 0, T/2 | 44.13 → 2.09 ms (**21.1×**) | 117.6 → **75.1 ms** (**1.57×**) |

**Quote the decode number, not the kernel number**: 1.39–1.57×, not 12.7–21.1×. The kernel and
decode savings agree within 1 ms per row, which is the cross-check that the win is real rather
than drift. Transient memory is 15.4 MB at rung 8 for the index and gather, capped by the window
geometry rather than by capture length.

Gate: all 6 decodes (3 captures × both receive paths) identical on bits, `converged`, `snr4k_db`,
`frame_start`, `cfo_hz`, `gated`, `clock_ppm`; `best_s` identical on 24/24 real calls; suite exit
0; sim gate 5/5 bit-exact with a clean close. **One deliberate exception**: the correlation
*value* differs by ≤7.1e-15 (~1 ULP), because a vectorised reduction cannot reproduce 5360
separate `zdotc` calls' summation order — four formulations were tried and none does. `best_c`
only ranks CFO-wrap candidates, where the measured margin is 3.9×, so it cannot flip that branch.
Reduction order is specification-level for the port (`prd_rust_port.md` §5), so this is recorded
rather than waved through.

The remaining ordering, if a port still happens: `fractor_fir_cf64` (now the largest kernel at
41% across four sites, of which `_detect_bb` is 28.7% and is the only one still at full capture
length), then `fractor_fine_timing_corr` — which is now ~3% rather than 36% and has largely
stopped being worth porting.

Do **not** start with the LDPC decoder or the turbo equalizer. They are the intellectually
interesting part of the system and, restated, **0.4–1.6%** and **5–7.7%** of its runtime. That
conclusion is the one thing here that has survived every revision.

Golden vectors for both kernels are in `rust/vectors/` (see `rust/tools/dump_vectors.py`);
the harness that checks them is `rust/test/test_vectors.c` — the pre-gate C scaffold, kept
rather than rewritten (see [`README.md`](README.md)), since Stage 0 is a kill gate and no
Rust has been written.
