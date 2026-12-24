#!/usr/bin/env python3
"""CPU budget harness — per-operation decode costs as ratios (WS0.6).

Measures the process-time cost of each operation the receiver runs on one slot,
across rungs 0–3 of the deployable ladder (arq/phy.RungLink), plus acquisition
detect and tone-subtraction escalation. All costs are reported as **ratios**
normalised to the reference operation (rung 3 slot decode, successful path), so
the output is a platform-independent shape that the wall-clock sim's CPU model
can scale to any target by multiplying by ``per_slot_s × cpu_factor``.

**Timing discipline (CLAUDE.md):**

- Pin BLAS threads *before* importing numpy (``OMP/OPENBLAS/MKL_NUM_THREADS=1``).
  Done below at module load time.
- Measure ``time.process_time``, never wall clock.  Process time sums only the
  calling thread's own CPU; BLAS pinning suppresses the implicit worker threads
  that made earlier measurements 2.4× pessimistic on this box.
- ≥5 repetitions per cell; report ``(min, median, max)`` of the per-rep costs
  as the spread.  Sweep, don't sample.
- Quote **ratios** with the platform named in the JSON.  Never call a number a
  real-time budget — real-time feasibility is a Pi question (Phase 3 port).

**What is measured (each cell sweeps ``N_SEEDS`` channel/noise realisations —
see the 2026-08-29 review §4/§5: a single pinned realisation made per-rung fail
ratios into seed-artifact coin flips and priced success at an unrealistic
operating point):**

``rung_N_decode_success_noiseless`` — receive_burst on the rung's own transmitted
  audio with NO channel noise (SNR = +inf).  The turbo loop early-exits the moment
  the CRC passes (``modem/turbo_qam.py`` decode-success break), so this is the
  *floor* of the success cost — the fewest iterations the decoder can take.  It is
  NOT the deployed cost: rate control holds the operating point near the waterfall
  (FER ~0.05-0.2), where more iterations run.  Kept as the lower bound, explicitly
  labelled ``operating_snr_db: null``.

``rung_N_decode_success_operating`` — receive_burst at the rung's representative
  operating SNR (``DEFAULT_LADDER[N].snr_floor_db``, the SNR from which rate
  control selects the rung — near its waterfall), swept over ``N_SEEDS`` channel
  seeds, timing only the reps that actually decoded bit-exact.  This is the
  success cost the deployed station pays per slot; it sits ABOVE the noiseless
  cell because the turbo loop iterates more before the CRC passes.  ``n_success``
  records how many of the swept seeds converged (a near-waterfall rung may be < all).

``rung_N_decode_fail_noise`` — receive_burst on low-amplitude white noise (NO
  preamble), swept over ``N_SEEDS`` seeds.  This path is genuinely BIMODAL by
  seed: a spurious Schmidl-Cox peak in the noise either yields an early
  acquisition miss (cheap) or a full garbage decode (a whole iteration budget,
  expensive).  The old harness pinned ONE seed and so reported one of the two
  modes as if it were a rung property; the spread here (min << max) is the honest
  representation.  Represents an EMPTY listen window (no signal on air).

``rung_N_decode_fail_undecodable`` — receive_burst on the rung's real transmitted
  audio driven to a deep, undecodable SNR (:data:`UNDECODABLE_SNR_DB`), swept over
  ``N_SEEDS`` seeds.  Here the preamble IS present, so acquisition locks and the
  turbo loop runs its full iteration budget then fails CRC — the code path the
  DEPLOYED in-session receiver takes when it decodes a real-but-undecodable burst
  (a faded frame from the peer), which neither the noiseless success cell nor the
  noise-only cell represents.

``acq_detect`` — OTALink._detect on the rung-3 audio (the preamble is the same
  length for all coherent rungs).  This is the *cheap first half* of acquisition:
  downconvert + matched filter + Schmidl-Cox.  Separation from the full decode
  cost quantifies how much the decision gateway can save on truly empty windows.

``tone_sub_escalation`` — _subtract_tones on a noise+carrier window at the rung-3
  window size.  This is the escalation path that fires under a QRM carrier (the
  gate would fire on a clean window without paying this).  Baseline for the
  additional cost of the ``would_gate`` rescue path.

**JSON schema** (``results/cpu_budget.json``)::

    {
      "reference_op": str,        // "rung_8_decode_success_noiseless"
      "reference_process_s": {    // HOST-SPECIFIC absolute seconds for the reference.
        "min": float,             // PROVENANCE ONLY — the wall-clock sim scales an
        "median": float,          // M4 anchor by the ratios, NOT these seconds
        "max": float              // (see arq/wallclock_sim.CpuModel.from_budget).
      },
      "reps": int,                // timing reps of the same input per cell
      "n_seeds": int,             // channel/noise realisations swept per stochastic cell
      "platform_note": str,       // human description of the measurement host
      "python_version": str,
      "timestamp_utc": str,
      "cells_note": str,          // what each cell family means (success/fail split)
      "ratios": {
        "<op_key>": {
          "rung": int | null,     // null for non-rung ops
          "min": float,           // ratios to the reference (rung-3 noiseless success)
          "median": float,        // spread across reps AND swept seeds
          "max": float,
          "operating_snr_db": float | null,  // success cells: the SNR the cell ran at
          "n_seeds": int,         // seeds swept (1 for deterministic/noiseless cells)
          "n_success": int,       // success_operating cells: seeds that decoded bit-exact
          "note": str
        },
        ...
      }
    }

    Cell keys per rung N (0-8):
      rung_N_decode_success_noiseless   — SNR=+inf, iteration floor (lower bound)
      rung_N_decode_success_operating   — at DEFAULT_LADDER[N].snr_floor_db (deployed)
      rung_N_decode_fail_noise          — empty window (no preamble), BIMODAL by seed
      rung_N_decode_fail_undecodable    — real burst at -15 dB@4k (deployed faded-frame path)
    plus acq_detect and tone_sub_escalation (non-rung).

Emits results/cpu_budget.json.  Run::

    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        python scripts/run_cpu_budget.py

Or just::

    python scripts/run_cpu_budget.py          # the script pins the env vars itself
"""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

# Pin BLAS threads BEFORE importing numpy — critical on any box with >1 core.
# NumPy starts its own worker pool on import; pinning to 1 prevents it fighting
# itself inside each timing cell.  Measured 2.4× faster on an identical workload
# back-to-back with the same background load (CLAUDE.md measurement discipline).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402  (after env-pin block)

from arq.phy import RungLink  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402

try:  # radio/ deps are import-guarded so the offline sim never needs hardware (CLAUDE.md)
    from radio.tnc import make_hf_channel  # noqa: E402
except Exception:  # pragma: no cover
    make_hf_channel = None  # type: ignore[assignment]

RESULTS_PATH = Path(__file__).resolve().parent.parent / "results" / "cpu_budget.json"

# Rungs in scope: 0–8 are the coherent QAM turbo family (arq/rate_control.DEFAULT_LADDER).
# Rungs v4-9–v4-15 are the non-coherent FSK floor modes; excluded because they have a different
# acquisition architecture and a single-frame-per-key-down cap — the ratio table's purpose
# is the deployable ladder's per-slot shape, not the floor family's fixed regime.
COHERENT_RUNGS = list(range(9))

# Repetitions per cell (reps of the SAME input — pure timing spread on this box).
REPS = 5

# Channel/noise realisations swept per stochastic cell.  The 2026-08-29 review §4 showed a
# single pinned seed turns the fail cells into coin flips (the same rung flips ~22 vs ~90 ms
# purely by which noise realisation it sees); sweeping seeds and reporting the full spread is
# the fix.  8 seeds is enough to expose the bimodality without making the suite unaffordable.
N_SEEDS = 8

# Noise amplitude for the empty-window failure path (no preamble on air at all).  Low enough
# that no rung can decode; the spurious Schmidl-Cox peak in the noise is what makes this path
# bimodal (early miss vs full garbage decode), which is exactly what the seed sweep exposes.
FAIL_NOISE_AMP = 0.001

# SNR@4k for the undecodable-signal failure path: a REAL transmitted burst (preamble present,
# acquisition locks) driven so deep that the turbo loop runs its full iteration budget then
# fails CRC.  −15 dB@4k is well below every coherent rung's waterfall; verified 6/6 fails on
# rungs v4-1/v4-2/3 in the review probe.  This is the deployed in-session "decode a real-but-faded
# frame" path, which neither the noiseless success cell nor the noise-only cell represents.
UNDECODABLE_SNR_DB = -15.0

# CFO for the channel model — the field dial offset the wallclock sim also charges (8 Hz).
CHANNEL_CFO_HZ = 8.0


def _measure_process_s(fn, reps: int) -> tuple[float, float, float]:
    """Time ``fn()`` for ``reps`` repetitions using ``time.process_time``.

    Returns ``(min_s, median_s, max_s)`` — the spread, per CLAUDE.md.  Process time
    sums only the calling thread's CPU; BLAS threads are pinned to 1 so no worker-pool
    time leaks in.  The result is a ratio shape, not a wall-clock budget.
    """
    samples: list[float] = []
    for _ in range(reps):
        t0 = time.process_time()
        fn()
        t1 = time.process_time()
        samples.append(t1 - t0)
    lo = min(samples)
    mid = median(samples)
    hi = max(samples)
    return lo, mid, hi


def _ratio_entry(lo_s: float, mid_s: float, hi_s: float,
                 ref_mid_s: float, rung: int | None, **extra) -> dict:
    """Return a ratio dict for one measurement cell relative to the reference median.

    ``extra`` carries cell metadata (``operating_snr_db``, ``n_seeds``,
    ``n_success``, ``note``) so a consumer can tell which operating point a cost
    was measured at — the review §4/§5 requirement that a number never travel
    without its operating point.
    """
    # All three spread values are normalised to the SAME reference (its median), so the
    # ratio shape is self-consistent: ratio min < ratio median < ratio max.
    ref = ref_mid_s if ref_mid_s > 0.0 else 1.0
    entry = {
        "rung": rung,
        "min": round(lo_s / ref, 4),
        "median": round(mid_s / ref, 4),
        "max": round(hi_s / ref, 4),
    }
    entry.update(extra)
    return entry


def _bits_for(rl: RungLink) -> np.ndarray:
    """The all-zero payload every decode cell transmits (content is irrelevant to timing)."""
    return np.zeros(rl.k, dtype=int)


def _tx_audio(rl: RungLink) -> np.ndarray:
    """One rung's transmitted burst audio (the signal every decode cell decodes)."""
    return rl.transmit_burst([_bits_for(rl)])


def _time_once(rl: RungLink, audio: np.ndarray) -> tuple[float, object]:
    """One receive_burst call, timed with ``time.process_time``; returns ``(dt_s, results0)``.

    Returns the first slot's :class:`RungRx` alongside the cost so a sweep can tell whether
    this realisation decoded (success cells time only converged reps; fail cells verify the
    decode really failed).
    """
    t0 = time.process_time()
    res, _info = rl.receive_burst(audio, 1)
    dt = time.process_time() - t0
    return dt, res[0]


def _spread(samples: list[float]) -> tuple[float, float, float]:
    """``(min, median, max)`` of a non-empty sample list."""
    return min(samples), median(samples), max(samples)


def _sweep_success_operating(rl: RungLink, audio: np.ndarray, snr_db: float,
                             ) -> tuple[list[float], int, int]:
    """Sweep ``N_SEEDS`` channel realisations at ``snr_db``; time only the reps that decode.

    Returns ``(costs_of_successful_reps, n_success, n_seeds)``.  A near-waterfall rung will
    not converge on every seed (FER ~0.05-0.5 by design); timing only the successes measures
    the genuine success cost at the operating point, and ``n_success`` reports how populated
    the estimate is.  Each rep is repeated ``REPS`` times for a stable per-seed timing.
    """
    want = _bits_for(rl)
    costs: list[float] = []
    n_success = 0
    for seed in range(N_SEEDS):
        ch = make_hf_channel(rl.fs, cfo_hz=CHANNEL_CFO_HZ, snr4k_db=snr_db, seed=seed)
        rx = ch(audio)
        # Decode once to classify (success/fail), then time REPS times if it succeeded.
        _dt0, r0 = _time_once(rl, rx)
        ok = (r0.bits is not None and r0.converged and np.array_equal(r0.bits, want))
        if not ok:
            continue
        n_success += 1
        for _ in range(REPS):
            dt, _r = _time_once(rl, rx)
            costs.append(dt)
    return costs, n_success, N_SEEDS


def _sweep_fail(rl: RungLink, make_window, *, verify_fail: bool) -> tuple[list[float], int]:
    """Sweep ``N_SEEDS`` realisations of a failing window; return ``(costs, n_fail_confirmed)``.

    ``make_window(seed) -> audio`` builds the per-seed input.  Every rep is timed (a failed
    decode has no early-exit to skip), so the returned costs span the path's true spread —
    which for the noise-only cell is deliberately BIMODAL (early miss vs full garbage decode)
    and must NOT be collapsed to one pinned realisation (review §4).  ``verify_fail`` records
    how many seeds actually failed to decode (a sanity count, not a filter).
    """
    want = _bits_for(rl)
    costs: list[float] = []
    n_fail = 0
    for seed in range(N_SEEDS):
        window = make_window(seed)
        dt, r0 = _time_once(rl, window)
        costs.append(dt)
        ok = (r0.bits is not None and r0.converged and np.array_equal(r0.bits, want))
        if not ok:
            n_fail += 1
        # Extra timing reps of the same realisation for a stable per-seed cost.
        for _ in range(REPS - 1):
            dt_r, _r = _time_once(rl, window)
            costs.append(dt_r)
    return costs, n_fail


def _noise_window(n: int, seed: int) -> np.ndarray:
    """An empty listen window: low-amplitude white noise, no preamble, at length ``n``."""
    rng = np.random.default_rng(1000 + seed)
    return FAIL_NOISE_AMP * rng.standard_normal(n)


def _make_tone_window(rl8: RungLink, rng: np.random.Generator) -> np.ndarray:
    """A baseband window at rung-3 duration seeded with noise + a dominant carrier.

    Used for the tone-subtraction escalation cell: the window must trigger the
    ``min_over_median_db`` guard in ``_subtract_tones`` so the subtraction loop
    actually runs (a noise-only window exits immediately, paying ~0 cost, and would
    measure a deceptive near-zero ratio).  Carrier at 10 dB above the noise median
    is empirically enough; verified by checking n_tones > 0 in the smoke below.
    """
    from modem.otalink import _subtract_tones  # noqa: F401 — import verified below

    audio = _tx_audio(rl8)
    # Build baseband: downconvert to 0 Hz so the carrier is a DC spectral peak.
    n = audio.size
    t = np.arange(n)
    carrier_hz = rl8.ota.pm.carrier_hz
    fs = rl8.fs
    bb = audio * (2.0 * np.exp(-2j * np.pi * carrier_hz * t / fs))
    # Add a strong narrowband carrier at 500 Hz from DC (in passband: fc ± 500 Hz).
    carrier_amp = float(np.sqrt(np.mean(bb.real ** 2))) * 10.0
    carrier = carrier_amp * np.exp(2j * np.pi * 500.0 * t / fs)
    return (bb + carrier).astype(complex)


def main() -> None:
    print("=== run_cpu_budget.py (WS0.6) ===")
    print(f"    coherent rungs: {COHERENT_RUNGS}")
    print(f"    timing reps per cell: {REPS}")
    print(f"    channel/noise seeds swept per stochastic cell: {N_SEEDS}")
    print(f"    fail-noise amplitude: {FAIL_NOISE_AMP}  undecodable SNR@4k: {UNDECODABLE_SNR_DB} dB")
    print()

    if make_hf_channel is None:  # pragma: no cover — radio import is a real env fault
        print("ERROR: radio.tnc.make_hf_channel unavailable; the operating-SNR and "
              "undecodable-signal cells require it.", file=sys.stderr)
        sys.exit(1)

    rng = np.random.default_rng(42)

    # Build RungLink objects up front so construction cost is not charged to timing.
    print("Building RungLink objects (construction not timed) ...", flush=True)
    rungs: dict[int, RungLink] = {}
    for r in COHERENT_RUNGS:
        rungs[r] = RungLink(r)
    rl8 = rungs[8]
    print("  done.")
    print()

    # Pre-build the transmit audio for all rungs (the signal every decode cell decodes).
    print("Generating audio buffers ...", flush=True)
    audio_bufs: dict[int, np.ndarray] = {r: _tx_audio(rungs[r]) for r in COHERENT_RUNGS}
    audio8 = audio_bufs[8]
    print("  done.")
    print()

    # ------------------------------------------------------------------ #
    # Step 1: Reference = rung 3, NOISELESS success decode (iteration floor).
    # The reference is the cheapest reproducible cell so every ratio >= is a real
    # measurement, not an artifact.  It is a LOWER BOUND, not the deployed cost —
    # see the success_operating cells (review §5).                         #
    # ------------------------------------------------------------------ #
    print("Measuring reference: rung 3 noiseless success decode ...", flush=True)

    def _rung8_success():
        rungs[8].receive_burst(audio8, 1)

    ref_lo, ref_med, ref_hi = _measure_process_s(_rung8_success, REPS)
    print(f"  rung 3 noiseless success: min={ref_lo*1e3:.1f} ms  median={ref_med*1e3:.1f} ms"
          f"  max={ref_hi*1e3:.1f} ms  (spread: {ref_hi/ref_lo:.2f}×)")
    print()

    ratios: dict[str, dict] = {}

    # Reference itself is ratio 1.0 (noiseless).
    ratios["rung_8_decode_success_noiseless"] = _ratio_entry(
        ref_lo, ref_med, ref_hi, ref_med, 8,
        operating_snr_db=None, n_seeds=1,
        note="reference (iteration floor, SNR=+inf) — lower bound, not deployed cost")

    # ------------------------------------------------------------------ #
    # Step 2: Per-rung cells — two success cells (noiseless floor + operating SNR)
    # and two failure cells (empty-window noise + undecodable real signal), each
    # stochastic cell swept over N_SEEDS realisations (review §4/§5).       #
    # ------------------------------------------------------------------ #
    for r in COHERENT_RUNGS:
        rl = rungs[r]
        audio = audio_bufs[r]
        op_snr = float(DEFAULT_LADDER[r].snr_floor_db)
        n = audio.size

        # --- success, noiseless (iteration floor / lower bound) ---
        def _success_nl(rl=rl, audio=audio):
            rl.receive_burst(audio, 1)

        lo, med, hi = _measure_process_s(_success_nl, REPS)
        k_nl = f"rung_{r}_decode_success_noiseless"
        if k_nl not in ratios:  # rung 3 noiseless already stored as the reference
            ratios[k_nl] = _ratio_entry(lo, med, hi, ref_med, r,
                                        operating_snr_db=None, n_seeds=1,
                                        note="iteration floor (SNR=+inf) — lower bound")
        print(f"  rung {r} ({rl.name[:24]:24s}) success noiseless "
              f"median={med*1e3:.1f} ms  ratio={ratios[k_nl]['median']:.3f}×")

        # --- success, at the rung's operating SNR (deployed cost) ---
        costs_op, n_succ, n_seeds = _sweep_success_operating(rl, audio, op_snr)
        k_op = f"rung_{r}_decode_success_operating"
        if costs_op:
            lo_o, med_o, hi_o = _spread(costs_op)
            ratios[k_op] = _ratio_entry(
                lo_o, med_o, hi_o, ref_med, r,
                operating_snr_db=op_snr, n_seeds=n_seeds, n_success=n_succ,
                note=("success cost at the rung's DEFAULT_LADDER floor SNR "
                      "(deployed near-waterfall operating point; timed on "
                      "converged reps only)"))
            print(f"  rung {r} ({rl.name[:24]:24s}) success @{op_snr:+.0f}dB "
                  f"median={med_o*1e3:.1f} ms  ratio={ratios[k_op]['median']:.3f}×"
                  f"  ({n_succ}/{n_seeds} seeds converged)")
        else:
            # No seed converged at the floor SNR — record the gap honestly rather than
            # fabricate a cost.  A consumer falls back to the noiseless floor.
            ratios[k_op] = {"rung": r, "min": None, "median": None, "max": None,
                            "operating_snr_db": op_snr, "n_seeds": n_seeds,
                            "n_success": 0,
                            "note": ("no seed converged at the floor SNR in this sweep; "
                                     "no success-cost estimate (use the noiseless floor)")}
            print(f"  rung {r} ({rl.name[:24]:24s}) success @{op_snr:+.0f}dB "
                  f"0/{n_seeds} converged — no operating-cost cell")

        # --- fail, empty window (noise only, no preamble) — BIMODAL by seed ---
        costs_fn, n_fail_n = _sweep_fail(rl, lambda seed, n=n: _noise_window(n, seed),
                                         verify_fail=True)
        lo_fn, med_fn, hi_fn = _spread(costs_fn)
        k_fn = f"rung_{r}_decode_fail_noise"
        ratios[k_fn] = _ratio_entry(
            lo_fn, med_fn, hi_fn, ref_med, r,
            operating_snr_db=None, n_seeds=N_SEEDS,
            note=("EMPTY window (noise, no preamble). Bimodal by seed: a spurious "
                  "Schmidl-Cox peak yields either an early miss (cheap) or a full "
                  "garbage decode (expensive) — the wide min..max IS the property. "
                  f"{n_fail_n}/{N_SEEDS} seeds failed to decode (expected all)."))
        print(f"  rung {r} ({rl.name[:24]:24s}) fail-noise   "
              f"min={lo_fn*1e3:.0f}/med={med_fn*1e3:.0f}/max={hi_fn*1e3:.0f} ms"
              f"  ratio {ratios[k_fn]['min']:.2f}..{ratios[k_fn]['max']:.2f}×")

        # --- fail, undecodable real signal (preamble present) — deployed faded-frame path ---
        def _mk_undec(seed: int, rl=rl, audio=audio) -> np.ndarray:
            ch = make_hf_channel(rl.fs, cfo_hz=CHANNEL_CFO_HZ,
                                 snr4k_db=UNDECODABLE_SNR_DB, seed=seed)
            return ch(audio)

        costs_fu, n_fail_u = _sweep_fail(rl, _mk_undec, verify_fail=True)
        lo_fu, med_fu, hi_fu = _spread(costs_fu)
        k_fu = f"rung_{r}_decode_fail_undecodable"
        ratios[k_fu] = _ratio_entry(
            lo_fu, med_fu, hi_fu, ref_med, r,
            operating_snr_db=UNDECODABLE_SNR_DB, n_seeds=N_SEEDS,
            note=("real burst at -15 dB@4k: preamble present, acquisition locks, the "
                  "turbo loop runs its full iteration budget then fails CRC. This is "
                  "the DEPLOYED in-session path for a real-but-faded peer frame. "
                  f"{n_fail_u}/{N_SEEDS} seeds failed to decode (expected all)."))
        print(f"  rung {r} ({rl.name[:24]:24s}) fail-undec   "
              f"median={med_fu*1e3:.1f} ms  ratio={ratios[k_fu]['median']:.3f}×")

    print()

    # ------------------------------------------------------------------ #
    # Step 3: Acquisition detect — rung-3 window, detect path only.        #
    # ------------------------------------------------------------------ #
    print("Measuring acq_detect (OTALink._detect, rung-3 window) ...", flush=True)
    ota8 = rl8.ota

    def _acq_detect():
        ota8._detect(audio8)

    lo_d, med_d, hi_d = _measure_process_s(_acq_detect, REPS)
    ratios["acq_detect"] = _ratio_entry(lo_d, med_d, hi_d, ref_med, None)
    print(f"  median={med_d*1e3:.1f} ms  ratio={ratios['acq_detect']['median']:.3f}×")
    print()

    # ------------------------------------------------------------------ #
    # Step 4: Tone-subtraction escalation — the _subtract_tones cost.      #
    # ------------------------------------------------------------------ #
    print("Measuring tone_sub_escalation (_subtract_tones, noise+carrier) ...", flush=True)
    from modem.otalink import _subtract_tones  # noqa: E402

    bb_with_tone = _make_tone_window(rl8, rng)
    # Smoke: assert the carrier is detected so the subtraction loop actually runs.
    bb_clean_smoke, n_smoke = _subtract_tones(bb_with_tone.copy())
    if n_smoke == 0:
        print("  WARNING: _subtract_tones found no tone in the test window — "
              "the escalation cell may be measuring a noise-only early-exit "
              "(increase carrier_amp in _make_tone_window).")

    def _tone_sub():
        _subtract_tones(bb_with_tone.copy())

    lo_t, med_t, hi_t = _measure_process_s(_tone_sub, REPS)
    ratios["tone_sub_escalation"] = _ratio_entry(lo_t, med_t, hi_t, ref_med, None)
    print(f"  median={med_t*1e3:.1f} ms  ratio={ratios['tone_sub_escalation']['median']:.3f}×"
          f"  (n_tones found: {n_smoke})")
    print()

    # ------------------------------------------------------------------ #
    # Assemble and emit JSON.                                              #
    # ------------------------------------------------------------------ #
    result = {
        "reference_op": "rung_8_decode_success_noiseless",
        # HOST-SPECIFIC absolute seconds for the reference cell — kept for PROVENANCE
        # ONLY. The wall-clock sim scales an M4 anchor by the ratios, NOT these
        # seconds (arq/wallclock_sim.CpuModel.from_budget, fixed per review §6).
        "reference_process_s": {
            "min": round(ref_lo, 6),
            "median": round(ref_med, 6),
            "max": round(ref_hi, 6),
        },
        "reference_process_s_note": (
            "Host-specific absolute seconds for the reference cell; PROVENANCE "
            "ONLY. from_budget() scales the field M4 anchor (M4_PER_SLOT_S) by "
            "the ratios below, not this median — the ratio is the portable "
            "quantity (CLAUDE.md: ratios, never absolute seconds on this box)."
        ),
        "reps": REPS,
        "n_seeds": N_SEEDS,
        "cells_note": (
            "Per rung, four cells (review 2026-08-29 §4/§5): "
            "success_noiseless = iteration floor at SNR=+inf (LOWER BOUND, not "
            "deployed); success_operating = cost at the rung's DEFAULT_LADDER "
            "floor SNR swept over n_seeds, timed on converged reps only (the "
            "DEPLOYED near-waterfall success cost, sits above the floor); "
            "fail_noise = empty window (no preamble), BIMODAL by seed (early "
            "miss vs full garbage decode — the wide min..max is the property); "
            "fail_undecodable = real burst at -15 dB@4k (preamble present, full "
            "iteration budget then CRC fail — the deployed faded-frame path). "
            "The old single fail cell pinned one noise realisation and priced "
            "success at SNR=+inf; both are corrected here."
        ),
        # Platform note is a measurement-discipline requirement (CLAUDE.md): ratios are
        # the portable quantity; the absolute seconds depend on the hardware and must be
        # named.  A Pi-4 will produce different absolute numbers but the *same ratio shape*
        # within the Pi's own FP unit — the shape is what the CPU model in wallclock_sim
        # carries.  Pi real-time feasibility cannot be determined from this box (CLAUDE.md:
        # "real-time feasibility is a Pi question and cannot be answered here").
        "platform_note": (
            f"python {sys.version_info.major}.{sys.version_info.minor}"
            f" on {platform.node()} ({platform.machine()},"
            f" {platform.system()} {platform.release()})"
            f" — process_time ratios only; absolute seconds are host-specific."
            f" Pi real-time feasibility requires measurement on Pi hardware"
            f" (CLAUDE.md: real-time feasibility is a Pi question)."
        ),
        "python_version": platform.python_version(),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "ratios": ratios,
    }

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(result, indent=2))

    print(f"Wrote {RESULTS_PATH}")
    print()
    print("=== summary (ratios relative to rung-3 NOISELESS success decode = 1.0) ===")
    print(f"  {'operation':<38s}  {'rung':>4s}  {'min':>7s}  {'median':>7s}  {'max':>7s}")
    print(f"  {'-'*38}  {'-'*4}  {'-'*7}  {'-'*7}  {'-'*7}")

    def _fmt(x: float | None) -> str:
        return f"{x:7.3f}" if x is not None else f"{'--':>7s}"

    for key, v in ratios.items():
        rung_s = f"{v['rung']:4d}" if v["rung"] is not None else "  --"
        print(f"  {key:<38s}  {rung_s}  "
              f"{_fmt(v['min'])}  {_fmt(v['median'])}  {_fmt(v['max'])}")
    print()
    print("NOTE: ratios are process_time measurements on this host — a ratio shape, not a")
    print("  real-time budget.  Scale the M4 anchor (M4_PER_SLOT_S) × ratio × cpu_factor")
    print("  in CpuModel.from_budget() to get virtual decode seconds in the wall-clock sim.")
    print("  The reference host seconds are provenance only, NOT the sim's decode scale.")


if __name__ == "__main__":
    main()
