"""Profile a real Fractor receive from a saved capture.

Single process, BLAS pinned to 1 thread (set by the caller's env before numpy import).
Reports (a) raw cProfile cumtime/tottime tables and (b) a subsystem collapse in which
every non-repo leaf (numpy/scipy builtins) has its self-time redistributed to the repo
callers that invoked it, so the subsystem shares sum to 100% of profiled self-time.
"""
from __future__ import annotations

import argparse
import cProfile
import json
import marshal
import os
import pstats
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

# Anchored on this file, not a session scratchpad. The captures were copied into
# `rust/captures/` on 2026-09-13 (byte-identical) precisely so this instrument stays runnable;
# sourcing a profile from a temp directory made the numbers unreproducible the moment the
# session ended. `FRACTOR_CAPTURE_ROOT` overrides, as in dump_vectors.py.
BASE = os.environ.get(
    "FRACTOR_CAPTURE_ROOT",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "captures") + "/")

CAPTURES = {
    8: BASE + "ic7300_to_tx500_rung8/conf_r8_t0",
    2: BASE + "tx500_to_ic7300/conf_r2_t0",
    0: BASE + "tx500_to_ic7300/conf_r0_t0",
}


def classify(filename: str, funcname: str) -> str | None:
    """Map a profiled function to a subsystem, or None if it is a non-repo leaf."""
    f = filename.replace("\\", "/")
    if "/fec/bp_decoder.py" in f:
        return "LDPC belief-propagation"
    if "/fec/" in f:
        return "FEC other (encode/interleave/puncture)"
    if "/modem/turbo_eq" in f:
        return "Turbo equalizer (MMSE soft-IC)"
    if "/modem/constellation.py" in f:
        return "Constellation map/demap/soft-symbol"
    if "/modem/channel_est.py" in f:
        return "Channel estimation (LS)"
    if "/modem/acquisition.py" in f or "/modem/turbo_robust_acq.py" in f:
        return "Acquisition / Schmidl-Cox"
    if "/modem/passband.py" in f:
        return "Passband up/downconversion"
    if "/modem/snr.py" in f or "/modem/spectrum.py" in f:
        return "SNR / spectrum measurement"
    if "/modem/otalink.py" in f:
        if funcname in ("_fine_timing", "_interp", "_timing_score"):
            return "Sync: fine timing (preamble cross-correlation)"
        if funcname in ("_track_timing",):
            return "Sync: sample-clock drift tracking"
        if funcname in ("_refine_cfo", "_search", "_resolve_cfo_wrap", "_cfo_capture_hz"):
            return "Sync: CFO refine + wrap-candidate scan"
        if funcname in ("_detect", "_detect_bb", "would_gate", "_gate_fires"):
            return "Sync: Schmidl-Cox detect (otalink)"
        if funcname in ("_whiten", "_subtract_tones"):
            return "QRM excision / prewhiten"
        if funcname in ("_estimate_snr", "_noise_var_for"):
            return "SNR / spectrum measurement"
        return "Sync: acquire/receive driver"
    if "/modem/turbo_qam" in f:
        # Channel-tracking helpers inside the QAM link are their own cost centre.
        if funcname in ("_dd_channel", "_interp_channel", "channel_snapshots"):
            return "Channel estimation (LS)"
        return "Turbo loop driver (turbo_qam)"
    if "/modem/" in f:
        return "Modem other"
    if "/arq/" in f:
        return "ARQ / RungLink glue"
    if "/scipy/signal" in f:
        return "Resampling / FIR (scipy.signal)"
    if "fft" in f.lower():
        return "FFT"
    return None


def is_fft_leaf(filename: str, funcname: str) -> bool:
    s = (filename + "|" + funcname).lower()
    return "fft" in s or "pocketfft" in s


def subsystem_collapse(stats: pstats.Stats) -> tuple[dict[str, float], float, float]:
    """Redistribute unclassified leaf self-time onto repo callers.

    stats.stats maps func -> (cc, nc, tt, ct, callers); callers maps caller_func ->
    (cc, nc, tt, ct) where ct is the cumulative time this caller drew from this func.
    """
    raw = stats.stats
    self_time = {func: raw[func][2] for func in raw}
    total_self = sum(self_time.values())

    # Build reverse edges weighted by the cumulative time each caller drew.
    callers_of: dict[tuple, dict[tuple, float]] = {}
    for func, (_cc, _nc, _tt, _ct, callers) in raw.items():
        w = {}
        for caller, rec in (callers or {}).items():
            ct = rec[3] if isinstance(rec, tuple) else float(rec)
            if ct > 0:
                w[caller] = ct
        callers_of[func] = w

    pending = dict(self_time)
    assigned: dict[str, float] = {}
    unattributable = 0.0

    for _ in range(64):
        moved = False
        nxt: dict[tuple, float] = {}
        for func, t in pending.items():
            if t <= 0:
                continue
            fname, _lineno, funcname = func
            sub = classify(fname, funcname)
            if sub is None and is_fft_leaf(fname, funcname):
                sub = "FFT"
            if sub is not None:
                assigned[sub] = assigned.get(sub, 0.0) + t
                continue
            w = callers_of.get(func, {})
            tot = sum(w.values())
            if not w or tot <= 0:
                unattributable += t
                continue
            for caller, cw in w.items():
                nxt[caller] = nxt.get(caller, 0.0) + t * (cw / tot)
            moved = True
        pending = nxt
        if not moved or not pending:
            break
    unattributable += sum(v for v in pending.values() if v > 0)
    return assigned, total_self, unattributable


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rung", type=int, default=3)
    ap.add_argument("--reps", type=int, default=5)
    ap.add_argument("--out", default=None)
    # The deployable has run T/2 since the 2026-09-13 owner gate, so `receive_burst_fs` at two
    # samples per symbol is the path that actually flies. Profiling only the symbol-spaced path
    # measures a receiver the station no longer uses -- which, together with the matched-filter
    # windowing change, is why the committed PROFILE.md is stale. RungLink dispatches on
    # frac_spaced internally, so this selects the real path rather than rebuilding one.
    ap.add_argument("--t2", action="store_true",
                    help="profile the T/2 fractionally-spaced path (the station default)")
    args = ap.parse_args()

    import numpy as np
    from arq.phy import RungLink

    path = CAPTURES[args.rung]
    rx = np.load(path + "_rx.npy").astype(float)
    want = np.load(path + "_bits.npy")
    rl = RungLink(args.rung, frac_spaced=args.t2)

    # Warm caches (LDPC construction, constellation tables) outside the measurement.
    res, _ = rl.receive_burst(rx, 1, fs=rl.fs)
    ok = res[0].bits is not None and np.array_equal(res[0].bits, want)

    # Un-profiled reference timing.
    t0 = time.process_time()
    for _ in range(args.reps):
        rl.receive_burst(rx, 1, fs=rl.fs)
    plain = (time.process_time() - t0) / args.reps

    prof = cProfile.Profile()
    prof.enable()
    for _ in range(args.reps):
        rl.receive_burst(rx, 1, fs=rl.fs)
    prof.disable()

    st = pstats.Stats(prof)
    assigned, total_self, unattr = subsystem_collapse(st)
    profiled = total_self / args.reps

    path_label = "T/2 receive_burst_fs (STATION DEFAULT)" if args.t2 else "symbol-spaced receive_burst"
    print(f"=== rung {args.rung}  k={rl.k}  fs={rl.fs:g}  rx={rx.size} samples "
          f"({rx.size / rl.fs:.2f} s audio)  bit-exact={ok} ===")
    print(f"    path: {path_label}   loadavg at start: {os.getloadavg()}")
    print(f"reps={args.reps}  un-profiled process_time/decode = {plain:.4f} s")
    print(f"                  profiled   self-time/decode     = {profiled:.4f} s "
          f"(cProfile overhead {profiled / plain:.2f}x)")
    print()
    print("--- subsystem collapse (self-time, leaves redistributed to repo callers) ---")
    rows = sorted(assigned.items(), key=lambda kv: -kv[1])
    for name, t in rows:
        print(f"  {t / args.reps:8.4f} s  {100 * t / total_self:5.1f}%  {name}")
    if unattr > 1e-9:
        print(f"  {unattr / args.reps:8.4f} s  {100 * unattr / total_self:5.1f}%  "
              f"(unattributable)")
    print(f"  {'-' * 60}")
    print(f"  {total_self / args.reps:8.4f} s  100.0%  TOTAL")
    print()
    print("--- top 25 by cumulative time ---")
    st.sort_stats("cumulative").print_stats(25)
    print("--- top 25 by self (tot) time ---")
    st.sort_stats("tottime").print_stats(25)

    if args.out:
        with open(args.out, "wb") as fh:
            marshal.dump({"rung": args.rung, "plain_s": plain,
                          "profiled_self_s": profiled,
                          "subsystems": {k: v / args.reps for k, v in assigned.items()},
                          "unattributable_s": unattr / args.reps,
                          "bit_exact": bool(ok)}, fh)
        print(json.dumps({"rung": args.rung, "plain_s": round(plain, 4),
                          "bit_exact": bool(ok)}))


if __name__ == "__main__":
    main()
