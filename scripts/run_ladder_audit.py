#!/usr/bin/env python3
"""Does every rung of `DEFAULT_LADDER` earn its place? — the WS-P ladder audit harness.

This is an **instrument**, not a build (``CLAUDE.md``, "Design discipline": building a
harness to answer a question *is* the Research step). It reads `arq.rate_control` and
`arq.phy` and writes nothing back; every ladder change it motivates is an owner gate.

Two questions, two modes:

``--facts``
    One row per rung: emitted frame airtime, whether :func:`arq.phy.selectable_rungs`
    admits it, and its **information rate as a share of Shannon capacity in its own
    occupied bandwidth at its declared floor**. The bandwidth is *measured* off emitted
    audio by :func:`modem.spectrum.occupied_bandwidth` at the −26 dB convention (what VARA
    and ARDOP quote, and what 47 CFR §97.3(a)(8) defines amateur bandwidth as) — not from
    ``symbol_rate * (1 + beta)``, which describes an untruncated filter (``modem/spectrum.py``).
    A bandwidth claim without its convention cannot be checked, so the convention is in
    every column header.

    The Shannon reference: a rung's declared floor is an SNR **@ 4 kHz**, so the SNR in its
    own band is ``snr4k + 10*log10(4000 / B)`` and the capacity is ``B * log2(1 + snr_B)``.
    That convention reproduces PACTOR-4's single published point (5512 bps @ +17 dB AWGN in
    2400 Hz = 35.9%), which is the cross-check :func:`shannon_efficiency` is pinned against
    in ``scripts/tests/test_run_ladder_audit.py``.

``--argmax``
    Is each rung ever the **expected-goodput argmax** on the shipped FER surface? Selection
    runs on expected goodput over `arq.fer_surface` (``RateController(criterion="goodput")``),
    not on the declared floor, so "rung v4-1's floor is worse than rung 0's at a lower rate" is
    not by itself evidence that rung v4-1 is dominated. This mode answers the question the
    surface can answer with no new sweep: over every (channel, SNR) point of the shipped
    grid, which rung wins, and which rungs never win anywhere. Reported two ways — the bare
    surface argmax, and what the deployed selector (`AdaptiveLink`'s controller, restricted
    to :func:`arq.phy.session_rungs`) actually returns.

(The ``--recut`` / ``--verify`` / ``--cap-sweep`` modes re-cut the floor family to shorter
frames; they went with that family, deleted 2026-10-11.)

Usage::

    python scripts/run_ladder_audit.py --facts
    python scripts/run_ladder_audit.py --argmax

See ``docs/bench_results/ladder_audit_2026-09-22.md``.
"""

from __future__ import annotations

# BLAS threads pinned BEFORE numpy (CLAUDE.md, "Measurement discipline"): the sweeps fan out
# with multiprocessing and NumPy otherwise starts its own pool inside every worker.
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from arq.airtime import CostModel  # noqa: E402
from arq.fer_surface import SNR_GRID_DB as COH_SNR_GRID  # noqa: E402
from arq.fer_surface import CHANNELS as _COH_CHANNELS  # noqa: E402
from arq.fer_surface_crawl import CHANNELS as _CRAWL_CHANNELS  # noqa: E402
from arq.fer_surface_crawl import FER_SURFACE as CRAWL_FER_SURFACE  # noqa: E402
from arq.phy import (MAX_FRAME_AIRTIME_S, MAX_ROBUST_FRAME_AIRTIME_S,  # noqa: E402
                     rung_airtime_s, selectable_rungs, session_rungs)
from arq.rate_control import DEFAULT_LADDER, RateController, expected_fer  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402
from modem.spectrum import occupied_bandwidth  # noqa: E402

#: The coherent family's symbol rate, read from the shipped constant rather than written
#: (``scripts/tests/test_shipped_symbol_rate.py``). Every coherent rung's occupied bandwidth
#: and every airtime below is a function of it.
SYMBOL_RATE = SHIPPED_SYMBOL_RATE

#: The reference noise bandwidth every `snr_floor_db` on the ladder is quoted in (SNR@4k).
SNR_REF_BW_HZ = 4000.0

#: PACTOR-4's single published (rate, SNR, bandwidth) point — the efficiency cross-check.
#: 5512 bps at +17 dB AWGN in 2400 Hz (`docs/reference/par_scorecard.md` dimension 2,
#: evidence class `their-spec`). Reproducing 35.9% from it is what pins the convention.
PACTOR4_POINT = (5512.0, 17.0, 2400.0)


# ---------------------------------------------------------------------------- #
# Shannon efficiency
# ---------------------------------------------------------------------------- #
def shannon_capacity_bps(bw_hz: float, snr4k_db: float,
                         ref_bw_hz: float = SNR_REF_BW_HZ) -> float:
    """Shannon capacity of a band ``bw_hz`` wide at an SNR quoted **at ``ref_bw_hz``**.

    The ladder quotes every floor as SNR@4k — a signal power against the noise in 4 kHz.
    Narrowing the receiver to the signal's own band ``B`` collects the same signal power
    against ``B/4000`` of that noise, so the in-band SNR is ``snr4k + 10*log10(4000/B)``.
    Skipping that conversion understates a narrow rung's efficiency by exactly the
    processing gain it is built on — 11.5 dB at crawl rung 6 — which would make the crawl
    family look like a spectral disaster rather than a deliberate trade.
    """
    if bw_hz <= 0:
        return float("nan")
    snr_in_band_db = snr4k_db + 10.0 * math.log10(ref_bw_hz / bw_hz)
    return bw_hz * math.log2(1.0 + 10.0 ** (snr_in_band_db / 10.0))


def shannon_efficiency(info_bps: float, bw_hz: float, snr4k_db: float) -> float:
    """``info_bps`` as a fraction of Shannon capacity in ``bw_hz`` at this SNR@4k floor."""
    c = shannon_capacity_bps(bw_hz, snr4k_db)
    return float("nan") if not c else info_bps / c


# ---------------------------------------------------------------------------- #
# Measured occupied bandwidth, per PHY family
# ---------------------------------------------------------------------------- #
def measured_bw26_hz(rate_idx: int, symbols: int = 20000, seed: int = 7) -> dict[str, float]:
    """−26 dB / 99% / −3 dB occupied bandwidth of a rung's emitted audio, measured.

    Measured over **tens of thousands of symbols of continuous modulation**, never off one
    keyed burst: a single burst carries the preamble and the keying transients and its PSD is
    too short to average, and reading a burst's PSD as the waveform's geometry is exactly the
    error a 2026-09-20 session made and briefly recorded as a finding (``CLAUDE.md``, open
    questions). So this builds a long modulated stream from the rung's own modulator and
    excludes the keying brackets.
    """
    plan = DEFAULT_LADDER[rate_idx]
    rng = np.random.default_rng(seed)
    if plan.turbo_config is not None:
        from modem.passband import PassbandModem
        from modem.turbo_qam import build_qam_link
        link = build_qam_link(plan.turbo_config)
        pm = PassbandModem()
        chunks, n = [], 0
        while n < symbols:
            syms, _meta = link.modulate(rng.integers(0, 2, link.code.k))
            chunks.append(np.asarray(syms))
            n += len(syms)
        audio = pm.to_audio(np.concatenate(chunks))
        fs = pm.audio_fs
    else:
        from modem.split_baud import SplitBaudLink
        link = SplitBaudLink(plan.robust_config)
        # The crawl waveform is split-baud (a low-baud FSK preamble in front of a low-baud
        # payload), and its OCCUPIED width is the whole emitted frame's, preamble included —
        # the preamble is not a transient here, it is part of the waveform's geometry. Key
        # several frames and strip the silence brackets rather than the modulation.
        bursts = [np.asarray(link.transmit(rng.integers(0, 2, link.message_bits)))
                  for _ in range(4)]
        audio = np.concatenate([_strip_silence(b) for b in bursts])
        fs = link.cfg.fs
    return occupied_bandwidth(audio, fs)


def _strip_silence(burst: np.ndarray, thresh: float = 1e-6) -> np.ndarray:
    """Trim the leading/trailing keying silence off an emitted burst (amplitude only)."""
    x = np.asarray(burst, dtype=float)
    nz = np.flatnonzero(np.abs(x) > thresh * max(np.abs(x).max(), 1e-30))
    return x[nz[0]:nz[-1] + 1] if nz.size else x


# ---------------------------------------------------------------------------- #
# --facts
# ---------------------------------------------------------------------------- #
def rung_facts(bw_symbols: int = 20000) -> list[dict]:
    """One dict per rung: airtime, selectability, measured bandwidth, Shannon efficiency."""
    cost = CostModel()
    sel = set(selectable_rungs())
    sess = session_rungs()
    out = []
    for i, plan in enumerate(DEFAULT_LADDER):
        if plan.mode == "reserved":
            continue
        bw = measured_bw26_hz(i, symbols=bw_symbols)
        air = rung_airtime_s(i, cost)
        cap = MAX_ROBUST_FRAME_AIRTIME_S if plan.mode == "robust" else MAX_FRAME_AIRTIME_S
        out.append({
            "idx": i, "name": plan.name, "mode": plan.mode,
            "info_bps": plan.info_bps, "snr_floor_db": plan.snr_floor_db,
            "frame_airtime_s": air, "airtime_cap_s": cap,
            "airtime_over_cap": air / cap,
            "selectable": i in sel, "in_session_ladder": i in sess,
            "fer_key": plan.fer_key, "block_bits": plan.block_bits or cost.k,
            "bw26_hz": bw["bw26_hz"], "bw99_hz": bw["bw99_hz"], "bw3_hz": bw["bw3_hz"],
            "shannon_pct": 100.0 * shannon_efficiency(plan.info_bps, bw["bw26_hz"],
                                                      plan.snr_floor_db),
            "bps_per_hz": plan.info_bps / bw["bw26_hz"],
        })
    return out


def print_facts(rows: list[dict]) -> None:
    p4_rate, p4_snr, p4_bw = PACTOR4_POINT
    print(f"\n=== Ladder facts — {len(rows)} rungs, {SYMBOL_RATE:.0f} Bd coherent family ===")
    print("bandwidth: MEASURED -26 dB width of continuously modulated audio "
          "(modem.spectrum, the VARA/ARDOP and 47 CFR 97.3(a)(8) convention)")
    print("Shannon %: info_bps / (B * log2(1 + snr_B)), snr_B = snr_floor@4k + "
          "10log10(4000/B)  [evidence class: sim / passband-sim geometry]")
    print(f"reference: PACTOR-4 {p4_rate:.0f} bps @ +{p4_snr:.0f} dB AWGN in {p4_bw:.0f} Hz "
          f"= {100 * shannon_efficiency(p4_rate, p4_bw, p4_snr):.1f}% (their-spec)\n")
    hdr = (f"{'#':>2} {'name':<32} {'mode':<7} {'bps':>8} {'floor':>7} {'frame s':>9} "
           f"{'cap':>6} {'sel':>4} {'B-26':>7} {'B-99':>7} {'bps/Hz':>7} {'Shannon':>8}")
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        print(f"{r['idx']:>2} {r['name']:<32} {r['mode']:<7} {r['info_bps']:>8.1f} "
              f"{r['snr_floor_db']:>+7.1f} {r['frame_airtime_s']:>9.2f} "
              f"{r['airtime_cap_s']:>6.0f} {'yes' if r['selectable'] else 'NO':>4} "
              f"{r['bw26_hz']:>7.0f} {r['bw99_hz']:>7.0f} {r['bps_per_hz']:>7.3f} "
              f"{r['shannon_pct']:>7.1f}%")


# ---------------------------------------------------------------------------- #
# --argmax
# ---------------------------------------------------------------------------- #
#: The (channel, Doppler) pairs the two shipped surfaces were measured on. The Doppler is what
#: :func:`arq.rate_control._curve_channel` maps back onto the channel, so pricing a rung here is
#: pricing it on the curve the controller would read.
SURVEY_PATHS = (("good", 0.1), ("moderate", 0.5), ("poor", 1.0), ("flutter", 10.0))

# The paths must be exactly the union of what the two shipped surfaces were measured on, minus
# the crawl-only `static`, which is not a propagation channel. Asserted here rather than
# assumed: a channel added to either surface and not to this tuple would silently drop a whole
# column of the audit, which is how a "never wins anywhere" verdict becomes wrong.
_EXPECTED_PATHS = set(_COH_CHANNELS) | (set(_CRAWL_CHANNELS) - {"static"})
assert {c for c, _ in SURVEY_PATHS} == _EXPECTED_PATHS, (
    f"SURVEY_PATHS {sorted(c for c, _ in SURVEY_PATHS)} no longer matches the shipped "
    f"surfaces {sorted(_EXPECTED_PATHS)}")


def surface_argmax(burst_frames: int = 16, step_db: float = 0.25,
                   lo_db: float = -35.0, hi_db: float = 26.0) -> dict:
    """Which rung is the expected-goodput argmax, over the whole measured SNR range.

    Three readings, because they answer different questions and disagree:

    * ``unrestricted`` — :meth:`RateController.select_stateless` over the **whole 19-rung
      ladder**, airtime caps ignored. This is the one that decides whether a rung earns its
      place *as a rung*: if the ladder's own selection rule never wants it even when nothing
      stops it, nothing else will.
    * ``selector`` — the same call on the **session ladder** (:func:`arq.phy.session_rungs`),
      i.e. what the deployed `AdaptiveLink` actually flies.
    * ``surface`` — the bare argmax over rungs that HAVE a measured curve on that channel,
      with no eligibility rule in the way. This is "does the measurement ever prefer it".

    Swept on a 0.25 dB grid over −35…+26 dB@4k — the union of the crawl surface's range and
    the coherent one's — on every (channel, Doppler) pair the two surfaces were measured on,
    in both fading regimes. A coarse grid can miss a rung that only wins in a 1 dB sliver,
    and missing one would turn a "retire it" recommendation into a wrong one (``CLAUDE.md``:
    sweep, don't sample).
    """
    grid = np.arange(lo_db, hi_db + 1e-9, step_db)
    full = RateController(criterion="goodput", burst_frames=burst_frames)
    sess = sorted(session_rungs())
    sess_ctl = RateController(ladder=tuple(DEFAULT_LADDER[i] for i in sess),
                              criterion="goodput", burst_frames=burst_frames)
    sess_index = {DEFAULT_LADDER[i].name: i for i in sess}
    full_index = {p.name: i for i, p in enumerate(DEFAULT_LADDER)}

    unrestricted: dict[int, list] = {i: [] for i in range(len(DEFAULT_LADDER))}
    selector: dict[int, list] = {i: [] for i in range(len(DEFAULT_LADDER))}
    surface: dict[int, list] = {i: [] for i in range(len(DEFAULT_LADDER))}

    for channel, dop in SURVEY_PATHS:
        for fast in (False, True):
            tag = f"{channel}/{'fast' if fast else 'slow'}"
            for snr in grid:
                s = float(snr)
                # The bare-surface argmax is regime-independent (a curve is a curve), so it is
                # counted once, on the slow pass, rather than twice.
                #
                # Below +4 dB@4k a COHERENT curve is not a measurement: `expected_fer` clamps
                # to the grid bottom, and an all-zero row like `wide-qpsk-r12` then reads FER
                # 0.0 at −35 dB. `RateController._priced_on_curve` guards exactly this (review
                # 2026-08-29 T6) and a bare argmax must guard it too, or rung v4-4 collects 670
                # "wins" in a band where nothing about it was ever measured. The crawl grid IS
                # measured to FER 1.0 on every rung, so its bottom clamp is honest and needs
                # no guard.
                if not fast:
                    scored = [(full.goodput_bps(p, s, channel), i)
                              for i, p in enumerate(DEFAULT_LADDER)
                              if expected_fer(p, s, channel) is not None
                              and (p.fer_key in CRAWL_FER_SURFACE or s >= COH_SNR_GRID[0])]
                    if scored:
                        surface[max(scored)[1]].append((tag, s))
                unrestricted[full_index[
                    full.select_stateless(s, fast_fading=fast, doppler_hz=dop).name]
                ].append((tag, s))
                selector[sess_index[
                    sess_ctl.select_stateless(s, fast_fading=fast, doppler_hz=dop).name]
                ].append((tag, s))
    return {"grid": [float(x) for x in grid], "paths": [f"{c}/{d}" for c, d in SURVEY_PATHS],
            "unrestricted": unrestricted, "selector": selector, "surface": surface,
            "burst_frames": burst_frames, "session_rungs": sess}


def _span(wins: list) -> str:
    if not wins:
        return "—"
    by_tag: dict[str, list[float]] = {}
    for tag, s in wins:
        by_tag.setdefault(tag, []).append(s)
    return "; ".join(f"{t} {min(v):+.2f}..{max(v):+.2f}" for t, v in sorted(by_tag.items()))


def print_argmax(res: dict) -> None:
    n_pts = len(res["grid"]) * len(res["paths"]) * 2
    print("\n=== Goodput argmax over both shipped FER surfaces ===")
    print(f"{len(res['grid'])} SNR points x {len(res['paths'])} paths x 2 regimes = {n_pts} "
          f"points, {res['grid'][0]:+.1f}..{res['grid'][-1]:+.1f} dB@4k on "
          f"{res['grid'][1] - res['grid'][0]:.2f} dB steps, burst {res['burst_frames']} frames")
    print("paths: " + ", ".join(res["paths"]) + "   [evidence class: sim — "
          "arq/fer_surface.py + arq/fer_surface_crawl.py]")
    print(f"session ladder = {res['session_rungs']}\n")
    hdr = (f"{'#':>2} {'name':<32} {'unrestr':>8} {'session':>8} {'surface':>8}  "
           f"where it wins unrestricted")
    print(hdr)
    print("-" * (len(hdr) + 30))
    for i, plan in enumerate(DEFAULT_LADDER):
        u, s, f = res["unrestricted"][i], res["selector"][i], res["surface"][i]
        print(f"{i:>2} {plan.name:<32} {len(u):>8} {len(s):>8} {len(f):>8}  {_span(u)}")
    never = [i for i in range(len(DEFAULT_LADDER))
             if not res["unrestricted"][i] and not res["selector"][i] and not res["surface"][i]]
    print(f"\nnever chosen and never the argmax, at ANY point of either surface, in either "
          f"regime, with the airtime caps REMOVED:\n  "
          f"{[(i, DEFAULT_LADDER[i].name) for i in never]}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--facts", action="store_true", help="per-rung table + Shannon efficiency")
    ap.add_argument("--argmax", action="store_true", help="goodput argmax over the surface")
    ap.add_argument("--bw-symbols", type=int, default=20000,
                    help="symbols of continuous modulation per bandwidth measurement")
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args(argv)

    if not any([args.facts, args.argmax]):
        args.facts = args.argmax = True

    out: dict = {"symbol_rate": SYMBOL_RATE,
                 "max_frame_airtime_s": MAX_FRAME_AIRTIME_S,
                 "max_robust_frame_airtime_s": MAX_ROBUST_FRAME_AIRTIME_S,
                 "selectable_rungs": selectable_rungs(),
                 "session_rungs": session_rungs()}

    if args.facts:
        rows = rung_facts(args.bw_symbols)
        print_facts(rows)
        out["facts"] = rows
    if args.argmax:
        res = surface_argmax()
        print_argmax(res)
        out["argmax"] = {k: ({str(i): len(w) for i, w in v.items()}
                             if k in ("unrestricted", "selector", "surface") else v)
                         for k, v in res.items()}
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(out, indent=2, default=str))
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
