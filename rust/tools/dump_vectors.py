#!/usr/bin/env python3
"""Dump golden (input -> expected output) vectors for the hot receive kernels.

Phase 3 groundwork (docs/design.md §7 Phase 3.2 / 1.6: "Python and C outputs
cross-checked bit-identical on the same test vectors before trusting the C path").

The kernels dumped here are the two the profile (rust/PROFILE.md) names as the receive
hot path, measured on real saved two-radio captures:

  1. ``fir_cf64``          complex x real "full" convolution -- the RRC matched
                           filter. 57-60% of a single-frame decode, run three times
                           at full capture length per receive_burst.
  2. ``fine_timing_corr``  the strided PN-preamble correlation trace that
                           ``OTALink._fine_timing`` maximises. ~19% of a decode,
                           run four times per receive_burst (once per CFO wrap
                           candidate plus once in _complete_acquire).

Together they are ~76% of the receive cost, and neither depends on the FEC.

This script imports the repo read-only; it modifies nothing. Outputs land in
``rust/vectors/`` as raw little-endian float64 (complex stored interleaved re,im)
plus ``manifest.json``. ``index.tsv`` is a mechanically derived flattening of the
same manifest, written so the C test runner needs no JSON parser -- the manifest
stays the human/Python-readable source of truth.

Usage (from the repo root, with the repo venv)::

    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
        ./.venv/bin/python rust/tools/dump_vectors.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

# Saved two-radio captures (real SSB chain, both directions). Each has a sibling
# ``_bits.npy`` holding the transmitted message bits, so the decode that produced
# these vectors is verified bit-exact before anything is written.
# Source captures for the golden corpus, anchored on THIS file so the generator is reproducible.
#
# This used to point at a session-scoped scratchpad, which meant the committed vectors could never
# be regenerated or extended once that temp directory vanished -- and a corpus that cannot be
# rebuilt cannot serve as the decision-equality oracle `prd_rust_port.md` §5 requires. Fixed
# 2026-09-13 by copying the six files the generator actually reads (three `_rx.npy` + their
# `_bits.npy` sidecars, 7.8 MB, verified byte-identical) into `rust/captures/`.
#
# STILL OPEN: the corpus covers three CLEAN real captures from one radio pair and two kernels
# (`fir_cf64`, `fine_timing_corr`). §5 wants it stratified across clean / at-the-waterfall /
# below-floor / empty-air, and since the T/2 owner gate it must also cover `turbo_eq_fs` -- that
# is the path the deployable now runs. Extending it is Stage 0 work.
CAPTURE_ROOT = os.environ.get(
    "FRACTOR_CAPTURE_ROOT",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "captures") + "/")
CASES = [
    # (case name, rung index, capture path stem)
    ("r8_ic7300_to_tx500", 8, CAPTURE_ROOT + "ic7300_to_tx500_rung8/conf_r8_t0"),
    ("r2_tx500_to_ic7300", 2, CAPTURE_ROOT + "tx500_to_ic7300/conf_r2_t0"),
    ("r0_tx500_to_ic7300", 0, CAPTURE_ROOT + "tx500_to_ic7300/conf_r0_t0"),
]

# Window the FIR input rather than dumping the whole 369k-sample capture: the
# kernel is shift-invariant, so a 16384-sample window exercises it identically
# while keeping the committed vector set well under the 5 MB budget.
FIR_WINDOW = 16384


def w_c128(path: str, a: np.ndarray) -> int:
    """Write a complex array as interleaved little-endian float64. Returns count."""
    a = np.ascontiguousarray(np.asarray(a, dtype=np.complex128))
    inter = np.empty(a.size * 2, dtype="<f8")
    inter[0::2] = a.real
    inter[1::2] = a.imag
    inter.tofile(path)
    return int(a.size)


def w_f64(path: str, a: np.ndarray) -> int:
    a = np.ascontiguousarray(np.asarray(a, dtype="<f8"))
    a.tofile(path)
    return int(a.size)


def naive_fir_full(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """Reference FIR in the accumulation order a straightforward C loop uses.

    Used only to *justify the tolerance*: it computes the same mathematical result
    as ``np.convolve`` with a different summation order, so the discrepancy between
    them bounds what a correct C implementation may legitimately differ by.
    """
    nx, nh = x.size, h.size
    y = np.zeros(nx + nh - 1, dtype=np.complex128)
    for n in range(y.size):
        k0 = max(0, n - nx + 1)
        k1 = min(nh - 1, n)
        acc = 0.0 + 0.0j
        for k in range(k0, k1 + 1):
            acc += x[n - k] * h[k]
        y[n] = acc
    return y


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(REPO, "c", "vectors"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    from arq.phy import RungLink

    manifest = {
        "format": "raw little-endian IEEE-754 float64; complex = interleaved (re,im)",
        "generator": "rust/tools/dump_vectors.py",
        "source": "real two-radio SSB captures; each decode verified bit-exact first",
        "kernels": {
            "fir_cf64": {
                "signature": "void fractor_fir_cf64(const double *x, size_t nx, "
                             "const double *h, size_t nh, double *y)",
                "semantics": "full-mode convolution, ny = nx + nh - 1, "
                             "y[n] = sum_k x[n-k]*h[k] over valid k; "
                             "x complex interleaved, h real, y complex interleaved",
                "reference": "numpy.convolve(x, h) with x complex128, h float64",
            },
            "fine_timing_corr": {
                "signature": "void fractor_fine_timing_corr(const double *mf, size_t nmf, "
                             "const double *tpre, size_t plen, size_t sps, size_t lo, "
                             "size_t hi, double *out)",
                "semantics": "for s in [lo,hi): out[s-lo] = |sum_j conj(tpre[j]) * "
                             "mf[s + sps*j]| for j in [0,plen); mf and tpre complex "
                             "interleaved, out real",
                "reference": "modem/otalink.py OTALink._fine_timing inner loop "
                             "(abs(np.vdot(tpre, mf[idx])))",
            },
        },
        "cases": [],
    }

    for name, rung, stem in CASES:
        rx = np.load(stem + "_rx.npy").astype(float)
        want_bits = np.load(stem + "_bits.npy")
        rl = RungLink(rung)
        res, _info = rl.receive_burst(rx, 1, fs=rl.fs)
        got = res[0].bits
        bit_exact = got is not None and got.size == want_bits.size and np.array_equal(
            got, want_bits)
        if not bit_exact:
            raise SystemExit(f"{name}: capture did not decode bit-exact; refusing to "
                             f"dump vectors from an unverified decode")

        ota = rl.ota
        pm = ota.pm
        rrc = np.asarray(pm.rrc, dtype=float)

        # --- reproduce the receive front end exactly as OTALink._detect does ---
        audio = np.asarray(rx, dtype=float)
        t = np.arange(audio.size)
        bb = audio * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs))

        # ---------------- kernel 1: the RRC matched filter ---------------- #
        # Take the window from the middle of the burst so it holds real signal,
        # not the leading keying silence.
        start = max(0, bb.size // 2 - FIR_WINDOW // 2)
        xw = np.ascontiguousarray(bb[start:start + FIR_WINDOW])
        yw = np.convolve(xw, rrc)

        base = f"fir_{name}"
        nx = w_c128(os.path.join(args.out, base + "_x.bin"), xw)
        nh = w_f64(os.path.join(args.out, base + "_h.bin"), rrc)
        ny = w_c128(os.path.join(args.out, base + "_y.bin"), yw)

        # Tolerance justification, measured rather than asserted: recompute a short
        # prefix in the naive C accumulation order and report the disagreement.
        probe_n = 512
        y_probe = naive_fir_full(xw[:probe_n], rrc)
        ref_probe = np.convolve(xw[:probe_n], rrc)
        reorder_err = float(np.max(np.abs(y_probe - ref_probe)))
        yscale = float(np.max(np.abs(yw))) or 1.0

        manifest["cases"].append({
            "kernel": "fir_cf64", "name": base, "rung": rung,
            "capture": os.path.basename(stem), "bit_exact_decode": True,
            "nx": nx, "nh": nh, "ny": ny,
            "x": base + "_x.bin", "h": base + "_h.bin", "y": base + "_y.bin",
            "x_dtype": "complex128", "h_dtype": "float64", "y_dtype": "complex128",
            "y_max_abs": yscale,
            "summation_reorder_err": reorder_err,
            "note": "x is a 16384-sample window of the downconverted baseband; "
                    "h is the 401-tap unit-energy RRC (sps=20, span=10, beta=0.35)",
        })

        # ------------- kernel 2: the fine-timing correlation trace ------------- #
        bb2, acq = ota._detect(audio)
        mf_full, _info2 = ota._complete_acquire(bb2, acq)
        cfg = ota.turbo.cfg
        sps = pm.sps
        plen = int(cfg.preamble_len)
        tpre = ota.turbo._pn(plen, 0).astype(complex)
        coarse = int(acq.timing)
        centre = coarse + ota.preamble_symbols * sps
        lo = max(0, coarse - 4 * sps)
        hi = centre + 8 * sps
        # Clamp hi so every s in [lo,hi) has its whole strided window inside mf --
        # this is the repo loop's ``if idx[-1] >= mf.size: break`` made explicit, so
        # the C kernel needs no break logic.
        max_s = mf_full.size - 1 - sps * (plen - 1)
        hi = int(min(hi, max_s + 1))
        if hi <= lo:
            raise SystemExit(f"{name}: degenerate fine-timing window")
        # Rebase to 0 so the dumped mf slice is exactly what the kernel indexes.
        need = (hi - 1) + sps * (plen - 1) + 1
        mf_slice = np.ascontiguousarray(mf_full[lo:need])
        trace = np.array([
            abs(np.vdot(tpre, mf_slice[s + sps * np.arange(plen)]))
            for s in range(hi - lo)
        ], dtype=float)

        base2 = f"ftc_{name}"
        nmf = w_c128(os.path.join(args.out, base2 + "_mf.bin"), mf_slice)
        npre = w_c128(os.path.join(args.out, base2 + "_tpre.bin"), tpre)
        nout = w_f64(os.path.join(args.out, base2 + "_y.bin"), trace)

        manifest["cases"].append({
            "kernel": "fine_timing_corr", "name": base2, "rung": rung,
            "capture": os.path.basename(stem), "bit_exact_decode": True,
            "nmf": nmf, "plen": npre, "sps": int(sps), "lo": 0, "hi": int(hi - lo),
            "n_out": nout,
            "mf": base2 + "_mf.bin", "tpre": base2 + "_tpre.bin", "y": base2 + "_y.bin",
            "mf_dtype": "complex128", "tpre_dtype": "complex128", "y_dtype": "float64",
            "y_max_abs": float(np.max(np.abs(trace))) or 1.0,
            "argmax": int(np.argmax(trace)),
            "note": "mf/lo/hi are rebased to 0; tpre is the turbo frame's "
                    "non-repeating PN preamble (BPSK +/-1 carried as complex)",
        })

    # Tolerance: the largest summation-reorder discrepancy seen, with headroom.
    worst = max(c.get("summation_reorder_err", 0.0) for c in manifest["cases"])
    scale = max(c["y_max_abs"] for c in manifest["cases"])
    manifest["tolerance"] = {
        "abs": 1e-9,
        "rationale": (
            "These kernels are exactly specified sums, so a correct C implementation "
            "differs from NumPy only by floating-point summation ORDER. Measured "
            f"worst reorder discrepancy across the dumped cases: {worst:.3e} against a "
            f"peak output magnitude of {scale:.3e}. Bit-exactness is therefore NOT "
            "required and should not be claimed; 1e-9 absolute leaves several orders "
            "of headroom over the observed reorder noise while still failing loudly "
            "on any real algorithmic error (a wrong tap order, an off-by-one in the "
            "full-convolution bounds, or a missing conjugate all produce errors of "
            "order the signal itself)."),
    }

    with open(os.path.join(args.out, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")

    # Derived flat index so the C runner needs no JSON parser.
    lines = ["# generated by rust/tools/dump_vectors.py -- derived from manifest.json",
             "# fir_cf64\tname\tnx\tnh\tny\tx\th\ty",
             "# fine_timing_corr\tname\tnmf\tplen\tsps\tlo\thi\tn_out\tmf\ttpre\ty",
             f"tolerance\t{manifest['tolerance']['abs']:.6e}"]
    for c in manifest["cases"]:
        if c["kernel"] == "fir_cf64":
            lines.append("\t".join(["fir_cf64", c["name"], str(c["nx"]), str(c["nh"]),
                                    str(c["ny"]), c["x"], c["h"], c["y"]]))
        else:
            lines.append("\t".join(["fine_timing_corr", c["name"], str(c["nmf"]),
                                    str(c["plen"]), str(c["sps"]), str(c["lo"]),
                                    str(c["hi"]), str(c["n_out"]), c["mf"],
                                    c["tpre"], c["y"]]))
    with open(os.path.join(args.out, "index.tsv"), "w") as fh:
        fh.write("\n".join(lines) + "\n")

    total = sum(os.path.getsize(os.path.join(args.out, f))
                for f in os.listdir(args.out))
    print(f"wrote {len(manifest['cases'])} cases to {args.out}")
    print(f"total vector bytes: {total} ({total / 1e6:.2f} MB)")
    print(f"tolerance: abs {manifest['tolerance']['abs']:.1e} "
          f"(worst measured reorder discrepancy {worst:.3e})")


if __name__ == "__main__":
    main()
