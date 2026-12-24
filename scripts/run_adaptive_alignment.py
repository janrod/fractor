#!/usr/bin/env python3
"""Can the coherent receiver choose its channel-estimate alignment PER FRAME, and keep the
genie-timing gain without the channel-dependent loss that killed the fixed lead?

The question
------------
Every CCIR profile in ``channel_sim`` is two equal-power taps, so the PN-correlation argmax
anchors the frame on the SECOND path about half the time, and the causal channel estimate
cannot hold the first (``docs/bench_results/shipped_rung_genie_ladder_2026-09-22.md``: the
true frame start takes rung 3's `ccir_moderate` residual 0.238 → 0.056, rung v4-4 0.219 →
0.000, rung 0 0.425 → 0.000). A FIXED ``tap_lead = 2`` recovers `moderate` and is WORSE
than none on `poor` (0.516 vs 0.281, ``tap_lead_column_2026-09-23.md``), so a fixed default
was refused. This harness measures the per-frame rule — ``QAMTurboConfig.tap_lead_max`` /
``QAMTurboLink.select_tap_lead`` — against that whole history, paired, through
:class:`arq.phy.RungLink` (the station's own link) with a carrier offset, as the C2b chain
did.

The arms (all receiver-only; every arm decodes the SAME received audio array)
-----------------------------------------------------------------------------
==============  ===================================================================
``shipped``     ``RungLink(rung)`` as it ships: the strictly causal fit, lead 0.
``select``      ``tap_lead_max=4``: one decode at the lead the frame's own preamble
                selects (energy capture over lags −4…5 at 6 taps).
``fallback``    ``tap_lead_max=4, tap_lead_fallback=True``: the shipped pass first,
                the selected lead only where it fails to converge.
==============  ===================================================================

Pairing: the RNG is seeded on ``(seed, rung, channel, trial, snr)`` and never on the arm,
so every arm sees identical message, fade, CFO and noise, and the paired counts support an
exact McNemar test rather than a difference of two FERs.

Legs
----
``sanity``   +24 dB@4k on AWGN, every rung, every arm — must be all-decoded before any
             other number is read (CLAUDE.md: never trust a harness that has not decoded
             a known-good input). Also asserts zero receive-path exceptions.
``repro``    Reproduce the published numbers this rests on, on THIS harness, before the
             new arms are trusted: rung 3 / `ccir_moderate` / +8…+16 dB@4k / 0 Hz CFO,
             where ``shipped_rung_genie_ladder`` reports 0.238 shipped and 0.056 with the
             true frame start. The genie arm is that harness's own ``run_frame``, called on
             the same seeds; its ``passband`` arm must agree with our ``shipped`` frame for
             frame (it is the same ``RungLink.receive_burst`` on the same array).
``ladder``   The sweep: rungs 0/v4-4/3 × awgn/good/moderate/poor × five SNRs × N frames,
             8 Hz CFO, all four arms.
``cpu``      Receive CPU per arm, ``time.process_time`` with BLAS pinned, one process,
             interleaved, on a fading cell where the fallback fires and an AWGN cell where
             it does not. Reported as a ratio to ``shipped`` with its spread.
``t2``       The station's own ``--t2`` receiver (``frac_spaced=True``): the same ladder,
             paired the same way, at the shipped 6 taps or at ``--taps 12`` (the station's
             default span). Runs its own +24 dB sanity gate first — a T/2 link is a different
             receiver and the symbol-spaced sanity leg does not license reading it.

Nothing here ships: no default moves, ``DEFAULT_LADDER`` is untouched, and every arm is a
constructor argument of ``RungLink``.

Evidence class: ``passband-sim`` throughout. Nothing here has been on the air.

Usage::

    python scripts/run_adaptive_alignment.py --leg sanity,repro
    python scripts/run_adaptive_alignment.py --leg ladder --frames 160 --jobs 3
    python scripts/run_adaptive_alignment.py --leg cpu
    python scripts/run_adaptive_alignment.py --leg t2 --frames 160 --jobs 3 --out results/adaptive_alignment_t2.json
    python scripts/run_adaptive_alignment.py --leg t2 --taps 12 --frames 160 --jobs 3 --out results/adaptive_alignment_t2_taps12.json
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
from scipy.signal import hilbert  # noqa: E402
from scipy.stats import binomtest  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from channel_sim import get_profile  # noqa: E402
from channel_sim.awgn import add_snr4k_noise, tx_power  # noqa: E402
from channel_sim.watterson import WattersonChannel  # noqa: E402

#: The receiver arms, as `RungLink` keyword arguments. Receiver-only, every one. `shipped` is
#: the PRE-2026-09-27 receiver the document was measured with (causal fit); since that day's
#: owner gate the bare `RungLink` carries the fallback alignment, so `shipped` is spelled out
#: rather than left as `{}`.
ARMS: dict[str, dict] = {
    "shipped": {"tap_lead_max": 0},
    "select": {"tap_lead_max": 4},
    "fallback": {"tap_lead_max": 4, "tap_lead_fallback": True},
}
ARM_ORDER = tuple(ARMS)

#: The tolerance leg's arms (F5): `select` at the shipped 0.05 against tighter tolerances.
#: `tap_lead_tol` is a `QAMTurboConfig` field, not a `RungLink` argument — a bench knob,
#: not a station one — so `_link` applies it to the built link's config.
TOL_ARMS: dict[str, dict] = {
    "shipped": {"tap_lead_max": 0},
    "select": {"tap_lead_max": 4},
    "select_tol02": {"tap_lead_max": 4, "_tol": 0.02},
    "select_tol01": {"tap_lead_max": 4, "_tol": 0.01},
}
TOL_SNRS: dict[int, tuple[float, ...]] = {8: (-2.0, 4.0, 8.0), 0: (14.0, 18.0, 24.0)}

CHANNELS: tuple[str, ...] = ("awgn", "good", "moderate", "poor")

#: SNR@4k per rung: the rung's own waterfall and the plateau above it, where the fading
#: residual lives (the genie ladder pooled rung 3 over +8…+16, rung v4-4 over +10…+18, rung 0
#: over +28…+36; the sweep here reaches into each). 8 Hz CFO throughout, as the C2b chain.
SNRS: dict[int, tuple[float, ...]] = {
    8: (-2.0, 0.0, 4.0, 8.0, 12.0),
    4: (2.0, 4.0, 8.0, 12.0, 16.0),
    0: (10.0, 14.0, 18.0, 24.0, 30.0),
}
RUNGS: tuple[int, ...] = (3, 11, 0)
CFO_HZ = 8.0
SANITY_SNR_DB = 24.0

_CHAN_CODE = {c: i for i, c in enumerate(("awgn", "good", "moderate", "poor"))}
_LINKS: dict = {}


def _link(rung: int, arm: str, frac_spaced: bool, n_taps: int | None = None):
    """The arm's `RungLink`. ``n_taps=None`` is the rung's shipped span (6 on every coherent
    rung); the station flies ``--t2 --taps 12`` by default, so the T/2 leg is run at both."""
    from dataclasses import replace

    from arq.phy import RungLink
    key = (rung, arm, frac_spaced, n_taps)
    if key not in _LINKS:
        # Every arm of this document was measured on the LEGACY coarse-acquisition energy
        # gate; the ladder default moved to the peak-relative gate on 2026-09-28
        # (`acq_gate_validation_2026-09-28.md`), so the arms name it explicitly here rather
        # than in each table entry.
        # Likewise the PN-preamble timing: owner gate 11 (2026-09-28) moved the bare rung to
        # the `opt3` front end (`rung8_flutter_floor_2026-09-28.md`), after this document.
        kw = {"acq_gate": "legacy", "fine_timing_ref": "preamble", "tap_lead_fallback_all": False,
              **dict(ARMS.get(arm, TOL_ARMS.get(arm)))}
        tol = kw.pop("_tol", None)
        link = RungLink(rung, frac_spaced=frac_spaced, n_taps=n_taps, **kw)
        if tol is not None:
            link.ota.turbo.cfg = replace(link.ota.turbo.cfg, tap_lead_tol=float(tol))
        _LINKS[key] = link
    return _LINKS[key]


def make_rx(link, chan: str, snr: float, cfo_hz: float, rng: np.random.Generator):
    """One keyed frame → CFO via the analytic signal → fade → 4 kHz-referenced noise.

    The chain harness's construction, kept identical: CFO and the complex channel both
    ride the ANALYTIC signal (a real signal times a complex exponential leaves an image
    that cancels the wanted signal), and the SNR references the transmit power BEFORE the
    fade (R3), so the outage is not divided out.
    """
    msg = rng.integers(0, 2, link.k).astype(int)
    audio = np.asarray(link.transmit_burst([msg]), dtype=float)
    fs = float(link.fs)
    p_tx = tx_power(audio)
    an = hilbert(audio)
    if cfo_hz:
        an = an * np.exp(2j * np.pi * cfo_hz * np.arange(audio.size) / fs)
    if chan != "awgn":
        an = WattersonChannel(get_profile(chan), fs=fs, rng=rng).apply(an)
    faded = np.real(an).astype(np.float32)
    rx, _ = add_snr4k_noise(faded, p_tx, snr, fs, rng)
    return msg, np.asarray(rx, dtype=np.float32)


def decode(link, rx: np.ndarray, msg: np.ndarray) -> dict:
    got, info = link.receive_burst(rx, 1)
    r = got[0]
    bits = np.asarray(r.bits)[:link.k] if (r is not None and r.bits is not None) else None
    turbo = link.ota.turbo
    return {
        "ok": bool(bits is not None and np.array_equal(bits, msg)),
        "conv": bool(r is not None and r.converged),
        "exc": bool(info is None),          # receive path raised: an API error, not a miss
        "lead": int(getattr(turbo, "_tap_lead_chosen", 0)),
        "fb": bool(getattr(turbo, "_tap_lead_fallback_used", False)),
    }


def _task(t: tuple) -> dict:
    rung, chan, snr, lo, hi, seed, cfo_hz, frac_spaced, arms, n_taps = t
    frames = []
    for trial in range(lo, hi):
        rng = np.random.default_rng((seed, _v4(rung), _CHAN_CODE[chan], trial, int(snr * 10) + 1000))
        link0 = _link(rung, arms[0], frac_spaced, n_taps)
        msg, rx = make_rx(link0, chan, snr, cfo_hz, rng)
        frames.append({a: decode(_link(rung, a, frac_spaced, n_taps), rx, msg) for a in arms})
    return {"rung": rung, "chan": chan, "snr": snr, "frames": frames}


def _run(tasks: list, jobs: int) -> list[dict]:
    t0 = time.time()
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=8) as pool:
            out = pool.map(_task, tasks, chunksize=1)
    else:
        out = [_task(t) for t in tasks]
    print(f"    ({time.time() - t0:.0f} s wall on {jobs} workers)")
    return out


def _tasks(rungs, chans, snrs_of, n_frames, seed, cfo_hz, frac_spaced, arms, chunk=32,
           n_taps=None):
    tasks = []
    for rung in rungs:
        for chan in chans:
            for snr in snrs_of(rung):
                for lo in range(0, n_frames, chunk):
                    tasks.append((rung, chan, float(snr), lo, min(n_frames, lo + chunk),
                                  seed, cfo_hz, frac_spaced, tuple(arms), n_taps))
    return tasks


def mcnemar_p(win: int, lose: int) -> float:
    """Exact two-sided McNemar on the discordant pairs (binomial, p = 0.5)."""
    n = win + lose
    if n == 0:
        return 1.0
    return float(binomtest(min(win, lose), n, 0.5).pvalue)


def aggregate(rows: list[dict], arms) -> list[dict]:
    """Merge chunks into (rung, chan, snr) cells with per-arm counts and paired stats."""
    cells: dict = {}
    for r in rows:
        cells.setdefault((r["rung"], r["chan"], r["snr"]), []).extend(r["frames"])
    out = []
    for (rung, chan, snr), frames in sorted(cells.items(), key=lambda kv: (-kv[0][0], kv[0][1], kv[0][2])):
        cell = {"rung": rung, "chan": chan, "snr": snr, "n": len(frames), "arms": {}}
        base = [f[arms[0]] for f in frames]
        for a in arms:
            fa = [f[a] for f in frames]
            ok = np.array([x["ok"] for x in fa])
            ok0 = np.array([x["ok"] for x in base])
            win, lose = int(np.sum(ok & ~ok0)), int(np.sum(~ok & ok0))
            leads = np.bincount([x["lead"] for x in fa], minlength=5)[:5]
            cell["arms"][a] = {
                "decoded": int(ok.sum()), "fer": float(1.0 - ok.mean()),
                "exc": int(sum(x["exc"] for x in fa)),
                "win": win, "lose": lose, "p": mcnemar_p(win, lose),
                "lead_hist": [int(v) for v in leads],
                "fallback_used": int(sum(x["fb"] for x in fa)),
                "outcomes": [int(v) for v in ok],
            }
        out.append(cell)
    return out


def print_cells(cells: list[dict], arms) -> None:
    print(f"\n{'rung':>4} {'chan':>9} {'SNR':>6} {'n':>4} | " +
          " | ".join(f"{a:>22}" for a in arms))
    print("     (decoded  FER  win/lose  p)   lead histogram P=0..4 for the adaptive arms")
    for c in cells:
        parts = []
        for a in arms:
            s = c["arms"][a]
            if a == arms[0]:
                parts.append(f"{s['decoded']:>4}/{c['n']:<4} {s['fer']:.3f}          ")
            else:
                parts.append(f"{s['decoded']:>4}/{c['n']:<4} {s['fer']:.3f} {s['win']:>3}/{s['lose']:<3} {s['p']:.3f}")
        lh = "  ".join(f"{a}:{c['arms'][a]['lead_hist']}" for a in arms
                       if "tap_lead_max" in (ARMS.get(a) or TOL_ARMS.get(a) or {}))
        print(f"{c['rung']:>4} {c['chan']:>9} {c['snr']:>+6.1f} {c['n']:>4} | " + " | ".join(parts) + f"   {lh}")


def pooled(cells: list[dict], arms, rung: int, chan: str, snrs) -> dict:
    """Pool cells of one (rung, chan) over ``snrs`` — paired, so win/lose add."""
    sel = [c for c in cells if c["rung"] == rung and c["chan"] == chan and c["snr"] in snrs]
    n = sum(c["n"] for c in sel)
    out = {"rung": rung, "chan": chan, "snrs": list(snrs), "n": n, "arms": {}}
    for a in arms:
        dec = sum(c["arms"][a]["decoded"] for c in sel)
        win = sum(c["arms"][a]["win"] for c in sel)
        lose = sum(c["arms"][a]["lose"] for c in sel)
        out["arms"][a] = {"decoded": dec, "fer": 1.0 - dec / n if n else float("nan"),
                          "win": win, "lose": lose, "p": mcnemar_p(win, lose)}
    return out


# --------------------------------------------------------------------------- #
# Legs
# --------------------------------------------------------------------------- #
def leg_sanity(jobs: int, seed: int, frac_spaced: bool = False,
               n_taps: int | None = None) -> list[dict]:
    """+24 dB@4k on AWGN, every rung, every arm: all decoded, no exceptions, or stop."""
    tasks = _tasks(RUNGS, ("awgn",), lambda r: (SANITY_SNR_DB,), 8, seed, CFO_HZ, frac_spaced,
                   ARM_ORDER, chunk=8, n_taps=n_taps)
    cells = aggregate(_run(tasks, jobs), ARM_ORDER)
    print_cells(cells, ARM_ORDER)
    bad = [(c["rung"], a) for c in cells for a in ARM_ORDER
           if c["arms"][a]["decoded"] != c["n"] or c["arms"][a]["exc"]]
    if bad:
        raise SystemExit(f"SANITY FAILED: {bad} — a known-good input did not decode on every "
                         f"arm; nothing else in this file may be read")
    print(f"  sanity: every arm decodes every frame at +24 dB@4k on AWGN, 0 exceptions"
          f" ({'T/2' if frac_spaced else 'symbol-spaced'}, taps {n_taps or 'shipped'})")
    return cells


def _genie_module():
    spec = importlib.util.spec_from_file_location(
        "_genie", _REPO / "scripts" / "run_shipped_genie_ladder.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_genie"] = mod
    spec.loader.exec_module(mod)
    return mod


def _repro_task(t: tuple) -> dict:
    """One `repro` chunk: the genie harness's own frames, decoded by its arms AND ours."""
    snr, lo, hi, base = t
    g = _genie_module()
    from arq.phy import RungLink
    profile = g.CHANNELS["moderate"]
    links = {a: RungLink(3, **ARMS[a]) for a in ARM_ORDER}
    ref = RungLink(3)
    frames = []
    for i in range(lo, hi):
        ms, fsd, ns = base + 11 * i, base + 101 * i + 7, base + 211 * i + 13
        row = g.run_frame(8, profile, snr, ms, fsd, ns, arms=("passband", "genie_timing"))
        msg, _lead, _clean, noisy = g.make_frame(ref, profile, snr, ms, fsd, ns)
        f = {a: decode(links[a], np.asarray(noisy, dtype=np.float32), msg) for a in ARM_ORDER}
        f["genie_passband"] = {"ok": bool(row["arms"]["passband"]["decoded"]), "conv": True,
                               "exc": False, "lead": 0, "fb": False}
        f["genie_timing"] = {"ok": bool(row["arms"]["genie_timing"]["decoded"]), "conv": True,
                             "exc": False, "lead": 0, "fb": False}
        frames.append(f)
    return {"rung": 8, "chan": "moderate/0Hz", "snr": snr, "frames": frames}


def leg_repro(jobs: int, n_frames: int) -> list[dict]:
    """Rung 3 / ccir_moderate / +8…+16 / 0 Hz CFO on the genie harness's own frames."""
    snrs = (8.0, 10.0, 12.0, 14.0, 16.0)
    tasks = []
    for i, snr in enumerate(snrs):
        base = 50000 + 1000 * (9 + i)          # the genie ladder's own seed base for +8…+16
        for lo in range(0, n_frames, 8):
            tasks.append((snr, lo, min(n_frames, lo + 8), base))
    t0 = time.time()
    if jobs > 1:
        with Pool(jobs, maxtasksperchild=4) as pool:
            rows = pool.map(_repro_task, tasks, chunksize=1)
    else:
        rows = [_repro_task(t) for t in tasks]
    print(f"    ({time.time() - t0:.0f} s wall on {jobs} workers)")
    arms = ARM_ORDER + ("genie_passband", "genie_timing")
    cells = aggregate(rows, arms)
    print_cells(cells, arms)
    # The genie harness's `passband` arm IS RungLink(8).receive_burst on the same array, so
    # it must agree with `shipped` on every frame — the mirror check that licenses reading
    # the genie column against ours.
    mism = sum(int(f["shipped"]["ok"] != f["genie_passband"]["ok"]) for r in rows for f in r["frames"])
    pool_ = pooled(cells, arms, 8, "moderate/0Hz", snrs)
    print(f"\n  pooled +8…+16 dB@4k, {pool_['n']} frames: " +
          ", ".join(f"{a} FER {pool_['arms'][a]['fer']:.3f}" for a in arms))
    print(f"  shipped vs genie-harness passband mismatches: {mism} (must be 0)")
    print(f"  published (shipped_rung_genie_ladder_2026-09-22.md): shipped 0.238, genie timing 0.056")
    return [{"cells": cells, "pooled": pool_, "mismatches": mism}]


def leg_ladder(jobs: int, n_frames: int, seed: int, rungs, chans, frac_spaced=False,
               arms=ARM_ORDER, snrs=SNRS, n_taps=None) -> list[dict]:
    tasks = _tasks(rungs, chans, lambda r: snrs[r], n_frames, seed, CFO_HZ, frac_spaced, arms,
                   n_taps=n_taps)
    cells = aggregate(_run(tasks, jobs), arms)
    print_cells(cells, arms)
    print("\n  pooled per (rung, channel), all SNRs — paired vs shipped:")
    for rung in rungs:
        for chan in chans:
            p = pooled(cells, arms, rung, chan, snrs[rung])
            print(f"   rung {rung:>2} {chan:>9} n={p['n']:>4}: " + "  ".join(
                f"{a} {p['arms'][a]['fer']:.3f} ({p['arms'][a]['win']}/{p['arms'][a]['lose']} p={p['arms'][a]['p']:.2g})"
                for a in arms))
    return cells


def leg_cpu(n_frames: int, seed: int) -> dict:
    """Receive CPU per arm, one process, interleaved, process_time, BLAS pinned."""
    import platform
    points = ((8, "moderate", 8.0), (8, "awgn", 12.0), (0, "moderate", 18.0), (0, "awgn", 24.0))
    out = {"platform": platform.platform(), "machine": platform.machine(), "points": []}
    arms = ("shipped", "select", "fallback")
    for rung, chan, snr in points:
        links = {a: _link(rung, a, False) for a in arms}
        times = {a: [] for a in arms}
        oks = {a: 0 for a in arms}
        for trial in range(n_frames):
            rng = np.random.default_rng((seed, _v4(rung), _CHAN_CODE[chan], trial, int(snr * 10) + 1000))
            msg, rx = make_rx(links["shipped"], chan, snr, CFO_HZ, rng)
            order = arms if trial % 2 == 0 else arms[::-1]
            for a in order:
                t0 = time.process_time()
                d = decode(links[a], rx, msg)
                times[a].append(time.process_time() - t0)
                oks[a] += d["ok"]
        ts = {a: np.asarray(times[a]) for a in arms}
        ratio = {a: ts[a] / ts["shipped"] for a in arms}
        row = {"rung": rung, "chan": chan, "snr": snr, "n": n_frames,
               "decoded": oks,
               "median_s": {a: float(np.median(ts[a])) for a in arms},
               "ratio_median": {a: float(np.median(ratio[a])) for a in arms},
               "ratio_iqr": {a: [float(np.percentile(ratio[a], 25)), float(np.percentile(ratio[a], 75))] for a in arms},
               "ratio_mean": {a: float(ts[a].sum() / ts["shipped"].sum()) for a in arms}}
        out["points"].append(row)
        print(f"  rung {rung} {chan:>9} {snr:+.0f} dB@4k, {n_frames} frames: " + "  ".join(
            f"{a} {row['median_s'][a]*1e3:.0f} ms x{row['ratio_median'][a]:.2f} "
            f"[{row['ratio_iqr'][a][0]:.2f},{row['ratio_iqr'][a][1]:.2f}] (sum x{row['ratio_mean'][a]:.2f}, {oks[a]}/{n_frames})"
            for a in arms))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--leg", default="sanity,repro,ladder,cpu")
    ap.add_argument("--frames", type=int, default=160)
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--seed", type=int, default=20260927)
    ap.add_argument("--rungs", default=",".join(str(r) for r in RUNGS))
    ap.add_argument("--chans", default=",".join(CHANNELS))
    ap.add_argument("--taps", type=int, default=None, metavar="N",
                    help="equalizer span for the t2 leg (RungLink(n_taps=N)); default None = "
                         "the rung's shipped 6. The station flies --t2 --taps 12, so run both.")
    ap.add_argument("--out", default="results/adaptive_alignment.json")
    args = ap.parse_args(argv)
    legs = [s.strip() for s in args.leg.split(",") if s.strip()]
    rungs = tuple(int(r) for r in args.rungs.split(","))
    chans = tuple(c.strip() for c in args.chans.split(","))
    out: dict = {"seed": args.seed, "cfo_hz": CFO_HZ, "frames": args.frames, "arms": ARMS,
                 "evidence_class": "passband-sim", "taps": args.taps}
    for leg in legs:
        print(f"\n=== leg {leg}")
        if leg == "sanity":
            out["sanity"] = leg_sanity(args.jobs, args.seed)
        elif leg == "repro":
            out["repro"] = leg_repro(args.jobs, 32)
        elif leg == "ladder":
            out["ladder"] = leg_ladder(args.jobs, args.frames, args.seed, rungs, chans)
        elif leg == "t2":
            # The station's own receiver (`--t2`, `frac_spaced=True`), at the shipped span or
            # at `--taps`. Its own F0(a) first: a T/2 link is a different receiver, so the
            # symbol-spaced sanity leg does not license reading it.
            key = "t2" if args.taps is None else f"t2_taps{args.taps}"
            out[f"{key}_sanity"] = leg_sanity(args.jobs, args.seed, frac_spaced=True,
                                              n_taps=args.taps)
            out[key] = leg_ladder(args.jobs, args.frames, args.seed, rungs, chans,
                                  frac_spaced=True, n_taps=args.taps)
        elif leg == "cpu":
            out["cpu"] = leg_cpu(32, args.seed)
        elif leg == "tol":
            # F5: a FRESH seed (the hypothesis was formed on the ladder leg's frames).
            out["tol"] = leg_ladder(args.jobs, args.frames, args.seed + 1,
                                    tuple(r for r in rungs if r in TOL_SNRS), chans,
                                    arms=tuple(TOL_ARMS), snrs=TOL_SNRS)
        else:
            raise SystemExit(f"unknown leg {leg}")
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(f"\nwrote {args.out}")
    return 0


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    raise SystemExit(main())
