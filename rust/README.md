# `rust/` — Phase 3 groundwork: porting the receive hot path

> **PAUSED 2026-09-13 (owner decision, `../docs/reference/prd_rust_port.md` §10 Q1).** Stages 1+
> do not proceed until the turn-protocol orchestration failure is understood. The reasoning, in
> one line: the port would optimise the half of the system that already works. The PHY is proven
> — 270/270 frames bit-exact through two real receive chains, and an untimed lockstep exchange
> delivered 3533/3533 bytes with a clean close — while the failures sit in turn-taking, where five
> of six failed-receive captures contain *silence* and the sixth decodes offline at every tap
> count. Per-slot decode cost has meanwhile halved twice over in pure Python (0.334 s → 0.115 s).
> Stage 0's unfinished outputs (a Pi `cpu_factor`, a stratified corpus) remain worth having, and
> nothing here should be read as the port being cancelled.

> **2026-10-20, owner: the port starts on parts already determined stable** (`docs/DECISIONS.md`). Each part is a
> standalone crate under `crates/`, checked bit-exact against Python golden vectors and not wired into the station:
> `crates/fractor_fec` (Stage 1, the min-sum LDPC decoder; vectors `vectors/bp/` from `tools/dump_bp_vectors.py`;
> `cargo test --release`) and `crates/fractor_modem` (Stage 2, the T/2 equalizer, tolerance tier; vectors `vectors/eq/`
> from `tools/dump_eq_vectors.py`). The C files below remain the pre-gate scaffold.

> **Directory renamed from `c/` on 2026-09-13 by owner gate: the port target is Rust, not C**
> (`docs/reference/prd_rust_port.md`, header). The `.c` sources, `Makefile` and `include/` here
> are the **pre-gate C scaffold**, kept rather than rewritten because Stage 0 is a kill gate and
> rewriting kernels before it reports would be building port artefacts ahead of the decision to
> port. Everything that carries evidence — `PROFILE.md`, `vectors/`, `tools/` — is Python or raw
> float64 and therefore language-agnostic; it stands unchanged.

**This is a scaffold and a measurement, not a modem.** Nothing here is wired into the
Python stack, nothing imports it, and no station can reach it. It exists to answer one
question with evidence — *which kernel should Phase 3 port first?* — and to give that
kernel a build, a contract, and golden vectors before anyone writes DSP.

Phase 3 context: `docs/design.md` §7 Phase 3 (real-time port to Pi 4), and Phase 1.6's
standing rule that Python and C outputs are cross-checked on the same test vectors
before the C path is trusted.

**Relation to [`docs/reference/prd_rust_port.md`](../docs/reference/prd_rust_port.md).** That PRD
(Proposed, unsigned) specifies this work as its **Stage 0**, which it marks as instrument
work and explicitly ungated: *"Apportion one `receive_burst` among the §4.1 kernels.
Nothing is ported before its share is measured"* and *"Build the golden-vector harness and
freeze the corpus."* This directory is that stage's output and nothing more — no kernel is
implemented, nothing is bound to Python, and none of the PRD's owner questions (Q1–Q10,
including the seam and the binding mechanism) are answered or pre-empted here.
`PROFILE.md` §"Relation to the port PRD" reports what the measurement says about the
PRD's own open items, including its §1.4 anchor discrepancy and its §9 kill criteria.

## The finding

See [`PROFILE.md`](PROFILE.md) for the full measurement. In one line:

> Synchronization is **91–96%** of a single-frame receive; the LDPC decoder is
> **0.3–2.4%**. The hottest single kernel is the **RRC matched filter** (complex×real
> 401-tap full convolution) at **56.8–59.6%**, measured when it ran three times at full capture
> length — since superseded: a windowing change bounds two of those three to the span actually
> consumed, leaving one (`_detect_bb`). Re-measure this share rather than quoting it
> per `receive_burst`.

So the recommended first port is the FIR, not the FEC.

## Layout

```
rust/
  PROFILE.md            the profile, its method, and the two flagged findings
  README.md             this file
  Makefile              C99, libm only
  include/fractor_dsp.h the kernel contracts
  src/fir.c             STUB - complex x real full convolution (hottest kernel)
  src/fine_timing.c     STUB - strided PN-preamble correlation (second hottest)
  test/test_vectors.c   golden-vector runner: PASS/FAIL + max abs/rel error
  tools/dump_vectors.py generates the golden vectors from the Python reference
  tools/profile_rx.py   the subsystem profiler used for PROFILE.md
  tools/convsites.py    per-call-site attribution of the FIR cost
  vectors/              6 golden cases, 2.07 MB, + manifest.json + index.tsv
```

## Build and test

```bash
cd rust
make          # builds build/test_vectors
make test     # runs it against vectors/  -> currently FAILS, by design
make clean
```

Requires only a C99 compiler and libm. Verified with Apple clang 21 on arm64 macOS
with `-Wall -Wextra -Wpedantic` (no warnings).

## What is and is not implemented

| | status |
|---|---|
| Profile of the real receive path | **done**, on three real two-radio captures |
| Kernel contracts (`include/fractor_dsp.h`) | **done** |
| Golden vectors + manifest | **done**, 6 cases |
| Vector test harness | **done**, and self-validated (below) |
| `fractor_fir_cf64` | **STUB — returns zeros** |
| `fractor_fine_timing_corr` | **STUB — returns zeros** |
| Everything else (equalizer, LDPC, acquisition, framing, ARQ, audio I/O) | not started |

`make test` **fails right now, and that is the intended state.** The stubs return
zeros, so the harness reports `max|err|` equal to the full signal magnitude:

```
tolerance (absolute): 1.0000e-09

  fir_r8_ic7300_to_tx500   max|err| = 7.7964e-01  max rel = 1.0000e+00  ...  FAIL
  ftc_r8_ic7300_to_tx500   max|err| = 3.2019e+01  max rel = 1.0000e+00  ...  FAIL
  ...
  0 passed, 6 failed
```

Do not make this pass by relaxing the tolerance. Make it pass by implementing the
kernels in `src/`.

### The harness was checked in both directions

A failing harness proves nothing on its own — a runner that always fails looks
identical to one that works. So a correct reference implementation of both kernels was
compiled against the same `test/test_vectors.c` (kept **outside** this tree, so the
committed scaffold still fails honestly) and run against the same vectors:

```
  fir_r8_ic7300_to_tx500   max|err| = 1.4437e-15  max rel = 5.8113e-15  PASS
  ftc_r8_ic7300_to_tx500   max|err| = 1.7764e-14  max rel = 1.4297e-14  PASS
  ... 6 passed, 0 failed
```

So the harness detects a wrong answer *and* accepts a right one, and the tolerance is
loose enough for legitimate floating-point reordering and tight enough to catch a real
bug.

## Golden vectors

Regenerate (from the repo root, with the repo venv):

```bash
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  ./.venv/bin/python rust/tools/dump_vectors.py
```

Format: raw little-endian IEEE-754 float64; complex arrays are interleaved `(re, im)`,
which is byte-identical to NumPy `complex128` on a little-endian host, so C reads them
with `fread` and no conversion. `manifest.json` is the source of truth (shapes, dtypes,
scaling, provenance, tolerance rationale); `index.tsv` is a mechanically derived
flattening of it so the C runner needs no JSON parser. The runner checks endianness and
`sizeof(double)` at startup and refuses to run rather than produce nonsense.

Six cases: both kernels × three captures (rungs 8, 2, 0; both radio directions).
**Each capture's full decode is verified bit-exact against its transmitted-bits
sidecar before any vector is written** — the dumper refuses to emit vectors from an
unverified decode.

### Tolerance: 1e-9 absolute, and why it is not bit-exactness

These kernels are exactly specified sums, so a correct C implementation can differ from
NumPy only in floating-point **summation order**. Measured worst reorder discrepancy
across the dumped cases: **8.9e-16**. The reference implementation above landed at
1e-15…1e-14. `1e-9` leaves ~5 orders of headroom over that noise while still failing
loudly on any genuine error — a wrong tap order, an off-by-one in the full-convolution
bounds, or a missing conjugate all produce errors of order the signal itself (see the
stub's `max|err| = 1.0` relative).

**Bit-exactness is deliberately not claimed.** It would be achievable only by fixing the
accumulation order to match NumPy's, which would forbid exactly the optimisations
(fold-the-symmetric-filter, SIMD, FFT overlap-save) that the port exists to enable.
If a future implementation *does* want bit-exactness as a stronger check, that is a
separate, tighter gate — not this one.

## Caveats

- Everything here is measured on one laptop (Apple M-series arm64). **Timing is a
  ratio, never a real-time budget** (`CLAUDE.md`); the Pi question is Phase 3.3 and
  cannot be answered on this machine.
- The captures are real over-the-air SSB-chain recordings but are **session-local
  session-scratchpad files, now copied into `captures/` (7.8 MB, byte-identical) so the
  generator is reproducible; `tools/dump_vectors.py` anchors on that path and honours
  `FRACTOR_CAPTURE_ROOT`. Whether those 7.8 MB get tracked in git is an open owner call. The
  committed `vectors/` are the durable artifact. Anyone regenerating on a fresh machine
  must repoint `CAPTURE_ROOT`.
- The profile covers the **coherent QAM family** (rungs 0–8) decoding a single frame per
  `receive_burst`. The floor/robust crawl families and multi-frame bursts are not
  profiled; a multi-frame burst amortises acquisition over several frames, so the
  sync share should *fall* there — unmeasured, and worth measuring before sizing the port.
- `PROFILE.md` flags two findings (a triple full-length re-filter, and an arithmetic
  volume well above `design.md` §5's estimate). Both are design-touching and are
  **flagged, not acted on** — per `CLAUDE.md` they need an owner gate.
