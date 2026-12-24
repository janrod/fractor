"""Research prototype for prd_coherent_inburst_snr_2026-11-23.md, falsifiers 1-2 (`sim`, 2026-11-23). Not a receiver.

One coherent frame per trial is keyed through ``RungLink`` (the symbol-spaced path), passed through AWGN
(``radio.tnc.make_hf_channel``, 8 Hz CFO) or a Watterson profile (``channel_sim.profiles.make_profile``, single shot),
and received by ``RungLink.receive_burst``. For each frame that decodes to the transmitted message (the CRC-valid case,
where the estimator would report), three SNRs (dB@4k):

* ``gap``: the shipped report (the frame keeps its full 0.3 s lead silence, so the gap rule never withholds it);
* ``inburst``: the PRD's data-aided estimate. The demodulator's input ``y`` is captured; the transmitted stream ``x``
  (preamble, pilots and data: what a CRC-valid frame re-encodes to) is fitted to it by the link's own per-block
  least-squares channel estimator (``QAMTurboLink._dd_channel``, the data-aided form its genie path uses); noise is the
  residual's variance (scaled by N/(N-L) for the fit's degrees of freedom per block), signal the fitted power; the
  ratio is converted from the symbol band to the 4 kHz reference by ``10 log10(Rs / 4000)``, the gap method's own band
  rule (``modem.otalink._snr_estimates``: N0 measured in the -3 dB band, which is the symbol rate);
* ``genie``: the channel's label (AWGN referenced to the pre-channel active power, as the channel sets it).

Writes one JSON line per decoded frame and prints, per rung and channel, the median and p90 of inburst - gap and the
median bias of each estimator against the genie. Usage: ``FRACTOR_REPO=<tree> python inburst_snr_proto.py --out x.jsonl
[--jobs N]``. Pin BLAS threads; run on an idle machine.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"
REPO = os.environ.get("FRACTOR_REPO") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

import numpy as np  # noqa: E402

COHERENT = (0, 1, 2, 3, 10, 11, 12, 13, 15)
SNRS = (0.0, 4.0, 8.0, 12.0, 16.0, 20.0, 25.0)
CHANNELS = ("awgn", "ccir_good", "ccir_moderate", "ccir_poor")
SEEDS = tuple(range(1, 9))
FIT_PRE, FIT_POST = 4, 4       # extra lags fitted before the first and after the last of the link's own taps


def inburst_snr4k(turbo, y: np.ndarray, meta: dict, msg: np.ndarray, symbol_rate: float) -> float:
    """The PRD's estimate on one decoded frame: the stream refitted by the link's own data-aided LS, residual as noise."""
    import dataclasses
    stream, _m = turbo.modulate(msg)
    n = int(meta["n"])
    y = np.asarray(y, dtype=complex)[:n]
    # A noise estimate needs the channel model to hold every path: lags -FIT_PRE .. n_taps + FIT_POST - 1 (acquisition
    # can lock to a later, stronger path, leaving the earlier as a precursor), and no tap thresholding (a zeroed weak
    # echo would be counted as noise). sweep1 (default lead, threshold on) read 1-20 dB low on every fading cell.
    P = FIT_PRE
    cfg0 = turbo.cfg
    try:
        turbo.cfg = dataclasses.replace(cfg0, dd_tap_threshold=0.0)
        h = turbo._dd_channel(y, stream, n, lead=P, n_taps=int(cfg0.n_taps) + FIT_POST)
    finally:
        turbo.cfg = cfg0
    L = h.shape[1]
    yhat = np.zeros(n, dtype=complex)
    for j, lag in enumerate(range(-P, L - P)):
        xs = np.zeros(n, dtype=complex)
        if lag >= 0:
            xs[lag:] = stream[:n - lag]
        else:
            xs[:n + lag] = stream[-lag:]
        yhat += h[:, j] * xs
    rows = slice(L, n - P)
    r = y[rows] - yhat[rows]
    fit_rows = 2 * int(turbo.cfg.dd_window)          # each block's fit reads centre +- dd_window
    dof = fit_rows / max(1.0, fit_rows - L)
    noise = float(np.mean(np.abs(r) ** 2)) * dof
    sig = float(np.mean(np.abs(yhat[rows]) ** 2))
    if noise <= 0 or sig <= 0:
        return float("nan")
    return 10.0 * np.log10(sig / noise) + 10.0 * np.log10(symbol_rate / 4000.0)


def inburst_snr4k_t2(turbo, y0, y1, meta: dict, msg: np.ndarray, symbol_rate: float) -> float:
    """The T/2 path's estimate: both half-symbol branches refitted against the stream by the link's own per-block LS
    (``modem.turbo_qam_fs._dd_channel_fs``, the same widened lags and no threshold), the residual of the branch that
    carries the most fitted power (the on-time sample, the symbol-spaced path's equivalent)."""
    import dataclasses
    from modem.turbo_qam_fs import _dd_channel_fs
    stream, _m = turbo.modulate(msg)
    n = int(meta["n"])
    ys = (np.asarray(y0, dtype=complex)[:n], np.asarray(y1, dtype=complex)[:n])
    P = FIT_PRE
    cfg0 = turbo.cfg
    try:
        turbo.cfg = dataclasses.replace(cfg0, dd_tap_threshold=0.0)
        hs = _dd_channel_fs(turbo, ys[0], ys[1], stream, n, lead=P, n_taps=int(cfg0.n_taps) + FIT_POST)
    finally:
        turbo.cfg = cfg0
    best = None
    for y, h in zip(ys, hs):
        L = h.shape[1]
        yhat = np.zeros(n, dtype=complex)
        for j, lag in enumerate(range(-P, L - P)):
            xs = np.zeros(n, dtype=complex)
            if lag >= 0:
                xs[lag:] = stream[:n - lag]
            else:
                xs[:n + lag] = stream[-lag:]
            yhat += h[:, j] * xs
        rows = slice(L, n - P)
        fit_rows = 2 * int(cfg0.dd_window)
        noise = float(np.mean(np.abs(y[rows] - yhat[rows]) ** 2)) * fit_rows / max(1.0, fit_rows - L)
        sig = float(np.mean(np.abs(yhat[rows]) ** 2))
        if noise > 0 and sig > 0 and (best is None or sig > best[0]):
            best = (sig, noise)
    if best is None:
        return float("nan")
    return 10.0 * np.log10(best[0] / best[1]) + 10.0 * np.log10(symbol_rate / 4000.0)


def trial(args: tuple) -> dict | None:
    rung, chan, snr, seed = args[:4]
    t2 = bool(args[4]) if len(args) > 4 else False
    builtin = bool(args[5]) if len(args) > 5 else False
    truth = bool(args[6]) if len(args) > 6 else False
    gap_ms = args[7] if len(args) > 7 else None
    if builtin:
        return trial_builtin(rung, chan, snr, seed, t2, truth, gap_ms)
    import modem.turbo_qam_fs as ol     # the T/2 demodulator, imported by OTALink._demodulate_fs at call time
    import modem.turbo_qam as tq
    from arq.phy import RungLink
    from channel_sim.profiles import make_profile
    from radio.tnc import make_hf_channel

    cap: dict = {}
    orig = tq.QAMTurboLink.demodulate

    def spy(self, y, meta, *a, **kw):
        out = orig(self, y, meta, *a, **kw)
        cap.update(y=np.asarray(y, dtype=complex).copy(), meta=meta, turbo=self, ok=bool(out.converged))
        return out

    orig_fs = ol.demodulate_fs

    def spy_fs(link, y0, y1, meta, *a, **kw):
        out = orig_fs(link, y0, y1, meta, *a, **kw)
        cap.update(y0=np.asarray(y0, dtype=complex).copy(), y1=np.asarray(y1, dtype=complex).copy(), meta=meta,
                   turbo=link)
        return out

    tq.QAMTurboLink.demodulate = spy
    ol.demodulate_fs = spy_fs
    try:
        rl = RungLink(rung, frac_spaced=t2)
        rng = np.random.default_rng(1000 * rung + seed)
        msg = rng.integers(0, 2, rl.k)
        tx = rl.transmit_burst([msg])
        if chan == "awgn":
            ch = make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=snr, seed=seed)
        else:
            ch = make_profile(chan, rl.fs, snr4k_db=snr, seed=seed, single_shot=True)
        y = ch(np.concatenate([tx, np.zeros(int(0.3 * rl.fs))]))
        rx, _info = rl.receive_burst(y, 1)
    finally:
        tq.QAMTurboLink.demodulate = orig
        ol.demodulate_fs = orig_fs
    if rx[0].bits is None or not np.array_equal(rx[0].bits, msg) or not ("y0" in cap if t2 else "y" in cap):
        return None
    rs = float(rl.ota.pm.symbol_rate)
    ib = (inburst_snr4k_t2(cap["turbo"], cap["y0"], cap["y1"], cap["meta"], msg, rs) if t2
          else inburst_snr4k(cap["turbo"], cap["y"], cap["meta"], msg, rs))
    gap = float(rx[0].snr4k_db)
    return dict(rung=rung, chan=chan, snr=snr, seed=seed, gap=round(gap, 3) if np.isfinite(gap) else None,
                inburst=round(float(ib), 3) if np.isfinite(ib) else None, rs=rs)


def frame_truth_snr4k(clean: np.ndarray, noisy: np.ndarray, active: slice, fs: float) -> float:
    """The frame's true SNR@4k in the gap method's own convention (``modem.snr.estimate_snr4k_db``): the noiseless
    received frame's mean power over its active span, over the actual noise's one-sided density (white to Nyquist, as
    the channel adds it) times 4 kHz. ``clean`` is the same channel realization with no noise added."""
    noise = np.asarray(noisy, dtype=float) - np.asarray(clean, dtype=float)
    sig = float(np.mean(np.asarray(clean, dtype=float)[active] ** 2))
    n0 = float(np.mean(noise ** 2)) / (fs / 2.0)
    return float(10.0 * np.log10(sig / (n0 * 4000.0))) if sig > 0 and n0 > 0 else float("nan")


def trial_builtin(rung, chan, snr, seed, t2, truth: bool = False, gap_ms: float | None = None) -> dict | None:
    """The same trial on the receiver as built (step 11): the frame's own ``RungRx.inburst_snr4k()``, no wrapping."""
    from arq.phy import RungLink
    from channel_sim.profiles import make_profile
    from radio.tnc import make_hf_channel
    rl = RungLink(rung, frac_spaced=t2)
    if not hasattr(rl.receive_burst(np.zeros(int(0.5 * rl.fs)), 1)[0][0], "inburst_snr4k"):
        raise RuntimeError("--builtin needs a tree with the step-11 receiver (FRACTOR_REPO)")
    rng = np.random.default_rng(1000 * rung + seed)
    msg = rng.integers(0, 2, rl.k)
    tx = rl.transmit_burst([msg])
    if gap_ms is not None:                       # a capture that opened gap_ms before the preamble (the window edge)
        active0 = tx[np.flatnonzero(tx)[0]:]
        tx = np.concatenate([np.zeros(int(round(float(gap_ms) / 1000.0 * rl.fs))), active0])
    def channel(level):
        return (make_hf_channel(rl.fs, cfo_hz=8.0, snr4k_db=level, seed=seed) if chan == "awgn"
                else make_profile(chan, rl.fs, snr4k_db=level, seed=seed, single_shot=True))
    x = np.concatenate([tx, np.zeros(int(0.3 * rl.fs))])
    y = channel(snr)(x)
    rx, _info = rl.receive_burst(y, 1)
    if rx[0].bits is None or not np.array_equal(rx[0].bits, msg):
        return None
    ib, gap = rx[0].inburst_snr4k(), float(rx[0].snr4k_db)
    out = dict(rung=rung, chan=chan, snr=snr, seed=seed, gap=round(gap, 3) if np.isfinite(gap) else None,
               inburst=round(float(ib), 3) if np.isfinite(ib) else None, rs=float(rl.ota.pm.symbol_rate))
    if truth:
        nz = np.flatnonzero(x)
        active = slice(int(nz[0]), int(nz[-1]) + 1)
        t = frame_truth_snr4k(channel(None)(x), y, active, float(rl.fs))
        out["truth"] = round(t, 3) if np.isfinite(t) else None
    return out


def summarize(rows: list[dict]) -> None:
    from collections import defaultdict
    by = defaultdict(list)
    for r in rows:
        by[(r["rung"], r["chan"])].append(r)
    print(f"{'rung':>4} {'chan':9} {'n':>4} {'med ib-gap':>10} {'p90 |ib-gap|':>12} {'med ib-genie':>12} {'med gap-genie':>13}")
    for (rung, chan), rs in sorted(by.items()):
        d = [x["inburst"] - x["gap"] for x in rs if x["inburst"] is not None and x["gap"] is not None]
        bi = [x["inburst"] - x["snr"] for x in rs if x["inburst"] is not None]
        bg = [x["gap"] - x["snr"] for x in rs if x["gap"] is not None]
        if not d:
            continue
        print(f"{rung:>4} {chan:9} {len(rs):>4} {np.median(d):>10.2f} {np.percentile(np.abs(d), 90):>12.2f} "
              f"{np.median(bi):>12.2f} {np.median(bg):>13.2f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--rungs", default=",".join(map(str, COHERENT)))
    ap.add_argument("--channels", default=",".join(CHANNELS))
    ap.add_argument("--t2", action="store_true", help="the station's fractionally spaced (T/2) receive path")
    ap.add_argument("--builtin", action="store_true", help="read the step-11 receiver's own in-burst SNR")
    ap.add_argument("--seeds", default=None, help="first-last (inclusive), e.g. 9-16; default 1-8")
    ap.add_argument("--truth", action="store_true", help="with --builtin: each frame's true SNR (noiseless rerun)")
    ap.add_argument("--gap-ms", type=float, default=None, help="audio before the preamble, ms (the gap rule needs 151)")
    a = ap.parse_args()
    seeds = SEEDS if a.seeds is None else tuple(range(int(a.seeds.split("-")[0]), int(a.seeds.split("-")[1]) + 1))
    jobs = [(int(r), c, s, sd, a.t2, a.builtin, a.truth, a.gap_ms) for r in a.rungs.split(",")
            for c in a.channels.split(",") for s in SNRS for sd in seeds]
    if a.jobs > 1:
        from multiprocessing import get_context
        with get_context("spawn").Pool(a.jobs, maxtasksperchild=8) as pool:
            rows = [r for r in pool.imap_unordered(trial, jobs, chunksize=2) if r is not None]
    else:
        rows = [r for r in map(trial, jobs) if r is not None]
    with open(a.out, "w") as fh:
        fh.writelines(json.dumps(r) + "\n" for r in rows)
    print(f"{len(rows)} decoded frames of {len(jobs)} trials")
    summarize(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
