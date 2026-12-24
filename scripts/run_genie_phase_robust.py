#!/usr/bin/env python3
"""B(ii) falsifier: a genie-phase coherent-detection arm on robust rungs 7 and 9. `sim`.

`prd_fst4_robust_rung_2026-10-12.md` option B(ii) (owner gate 2026-10-12) would port FST4's joint
multi-symbol non-coherent detection into the shipped M-FSK payloads, receiver-only. Joint detection
approaches coherent detection from below, so its gain is bounded by what coherent detection with the
channel GIVEN buys over today's non-coherent detector. `prd_g1_path_2026-10-07.md` §4(c) proposed
measuring that bound before building anything.

**Falsifier, written 2026-10-07 and restated in the PRD before this run:** the genie-phase arm on
rungs 7/9 must move the `moderate` floor (FER <= 0.10 crossing) >= 1.0 dB below the shipped
receiver's, else joint detection cannot deliver its predicted 1.2 dB and B(ii) closes.

Channel and receiver: the crawl surface's own (`run_per_rung_preamble._channel`: `ccir_moderate`,
one realisation per frame, 8 Hz dial offset, 1.0 s lead / 0.5 s tail noise), same message and
fade seeds, so arm `shipped` must reproduce the ladder floors (19: -11.2, 21: -7.2 dB@4k).

Arms, paired per (SNR, seed):

* ``shipped`` -- `SplitBaudLink.receive`: own acquisition, measured noise, non-coherent BICM.
* ``nc_genie`` -- the same non-coherent demodulator and Viterbi, with genie timing, CFO and
  noise variance: what perfect sync alone is worth.
* ``joint1`` / ``joint2`` / ``joint_any`` -- the B(ii) prototype: shipped acquisition and measured
  noise, then joint non-coherent detection over blocks of 1 (scale check, must equal ``shipped``)
  or 2 symbols; ``joint_any`` accepts the first of {shipped, 2-symbol blocks at offsets 0 and 1,
  3-symbol blocks on 8-FSK} that decodes -- an oracle standing in for the frame CRC, as FST4
  validates each pass with its CRC (a real receiver pays a small false-accept cost for it).
* ``coh_genie`` -- coherent ML detection with the faded channel GIVEN: for every symbol and every
  hypothesis tone the noise-free channel output is computed exactly (the same seeded fade run on
  a payload of that tone alone; the channel is linear), and the metric is the full M-bin Gaussian
  log-likelihood ``(2 Re<S_m, r> - ||S_m||^2) / N0``. Exact log-sum-exp BICM, then the shipped
  deinterleaver and Viterbi. The ceiling any joint non-coherent detector can approach.

    python scripts/run_genie_phase_robust.py --seeds 64 --jobs 10 out.json
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from functools import partial  # noqa: E402
from multiprocessing import Pool  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(_REPO), str(_REPO / "scripts")]

ARMS = ("shipped", "nc_genie", "coh_genie", "joint1", "joint2", "joint_any", "dd_coh", "dd_any")
JOINT_SCALE = float(os.environ.get("JOINT_SCALE", "1.0"))
GRID = {7: tuple(np.arange(-16.0, -9.75, 0.5)), 9: tuple(np.arange(-12.0, -5.75, 0.5))}


SKIP_GENIE = os.environ.get("SKIP_GENIE") == "1"   # coh_genie costs M channel runs per frame


def _set_profile() -> None:
    """``PROFILE=<name>`` swaps the crawl harness's channel (robustness legs; default moderate)."""
    import run_per_rung_preamble as P
    if os.environ.get("PROFILE"):
        P.PROFILE = os.environ["PROFILE"]


def _clean_channel(seed: int, fs: float):
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    import run_per_rung_preamble as P
    base = make_profile(P.PROFILE, fs, snr4k_db=None, seed=seed, single_shot=True)
    return compose(base, partial(dial_offset_hz, fs=fs, offset_hz=P.CFO_HZ))


def _lse(a: np.ndarray) -> np.ndarray:
    mx = a.max(1, keepdims=True)
    return mx[:, 0] + np.log(np.exp(a - mx).sum(1))


def joint_llr(r: np.ndarray, fsk, nsym: int, offset: int, N0: float) -> np.ndarray:
    """Bit LLRs from joint non-coherent detection of ``nsym``-symbol blocks starting at ``offset``.

    The payload's tones restart at phase 0 every symbol, so under a channel that is constant over
    the block the matched-filter outputs of the transmitted tones add in phase: the block metric is
    ``|sum_i r[n+i, m_i]|^2`` (FST4's squared-magnitude approximation), scaled so ``nsym = 1`` is
    the shipped metric (``|r|^2/N0`` on the analytic signal, ``N0 = 2 sigma^2 sps``). Symbols outside whole blocks keep the single-symbol metric.
    Exact log-sum-exp BICM per bit. Cost M^(nsym-1) x the shipped metric stage."""
    n_sym, M = r.shape
    b = fsk.bits_per_symbol
    z1 = np.abs(r) ** 2 / N0
    llr = np.empty((n_sym, b))
    for k in range(b):
        zero = fsk._symbits[:, k] == 0
        llr[:, k] = _lse(z1[:, zero]) - _lse(z1[:, ~zero])
    nb = (n_sym - offset) // nsym
    if nb <= 0 or nsym == 1:
        return llr.reshape(-1)
    blk = r[offset:offset + nb * nsym].reshape(nb, nsym, M)
    acc = np.zeros((nb,) + (M,) * nsym, complex)
    for i in range(nsym):
        shape = [nb] + [1] * nsym
        shape[1 + i] = M
        acc = acc + blk[:, i, :].reshape(shape)
    z = JOINT_SCALE * np.abs(acc) ** 2 / (nsym * N0)
    flat = z.reshape(nb, -1)
    hyp = np.array(np.unravel_index(np.arange(M ** nsym), (M,) * nsym)).T     # (M^n, n)
    for i in range(nsym):
        for k in range(b):
            zero = fsk._symbits[hyp[:, i], k] == 0
            llr[offset + i:offset + nb * nsym:nsym, k] = _lse(flat[:, zero]) - _lse(flat[:, ~zero])
    return llr.reshape(-1)


def _decode_tx_llr(pay, llr_tx: np.ndarray) -> np.ndarray:
    llr_tx = llr_tx[:pay._n_coded]
    comb = pay._il.deinterleave(llr_tx).reshape(pay._n_coded_base, pay.cfg.repeat).sum(axis=1)
    return pay.decode_llr(comb)


def _dd_arms(out: dict, ota, y, soft, bits, msg) -> dict:
    """The realisable arms on the shipped acquisition: joint detection and decision-directed."""
    from modem.split_baud import _analytic
    pay, fsk = ota.payload, ota.fsk
    # joint2 / joint_any: shipped acquisition and measured noise, joint non-coherent detection.
    nv = ota._measure_noise(np.asarray(y, float), soft.info.timing)
    ns = ota.payload_samples // fsk.sps
    seg = _analytic(soft.corrected)[soft.data_start:soft.data_start + ns * fsk.sps]
    seg = np.concatenate([seg, np.zeros(ns * fsk.sps - seg.size)])
    rj = seg.reshape(ns, fsk.sps) @ fsk._ref.T
    N0j = 2.0 * nv * fsk.sps
    hits = {}
    passes = [(1, 0), (2, 0), (2, 1)] + ([(3, 0)] if fsk.m <= 8 else [])
    for nsym, off in passes:
        hits[(nsym, off)] = bool(np.array_equal(_decode_tx_llr(pay, joint_llr(rj, fsk, nsym, off, N0j)), msg))
    out["joint1"] = int(hits[(1, 0)])        # the scale check: must match ``shipped``
    out["joint2"] = int(hits[(2, 0)])
    out["joint_any"] = int(out["shipped"] or any(hits.values()))

    # dd_coh: shipped decision -> re-encode -> channel fit across tones -> coherent re-detect
    # (the implementation the station runs, `SplitBaudLink.dd_candidates`).
    cands = list(ota.dd_candidates(soft, bits))
    out["dd_coh"] = int(np.array_equal(cands[-1], msg))
    out["dd_any"] = int(bool(out["shipped"]) or any(np.array_equal(c, msg) for c in cands))

    return out


def trial(job: tuple) -> dict:
    rung, snr, seed = job
    _set_profile()
    import run_per_rung_preamble as P
    from modem.split_baud import _analytic, _derotate_analytic
    link = P._link(str(rung))
    ota = link.ota
    fs = float(ota.cfg.fs)
    pay, fsk = ota.payload, ota.fsk
    msg = np.random.default_rng(7000 + seed).integers(0, 2, link.k)
    lead = int(P.LEAD_NOISE_S * fs)
    x = np.concatenate([np.zeros(lead), ota.transmit(msg), np.zeros(int(P.TAIL_NOISE_S * fs))])
    y = P._channel(snr, 100 + seed, fs)(x)
    out = {"rung": rung, "snr": float(snr), "seed": int(seed)}

    soft = ota.receive_soft(y)
    bits, _info = ota.decode_soft(soft)
    out["shipped"] = int(bits is not None and np.array_equal(np.asarray(bits), msg))

    clean = _clean_channel(100 + seed, fs)
    yc = clean(x)
    noise = y - yc
    sigma2 = float(np.mean(noise ** 2))
    timing = lead + int(round(ota.cfg.lead_silence_s * fs))
    d0 = timing + ota.preamble_samples
    nsamp = ota.payload_samples
    n_sym = nsamp // fsk.sps

    # nc_genie: shipped demodulator at the true timing, the true CFO and the true noise variance.
    rx = _derotate_analytic(_analytic(y), P.CFO_HZ, fs)[d0:d0 + nsamp]
    out["nc_genie"] = int(np.array_equal(pay.decode_llr(pay.coded_llr(rx, sigma2)), msg))

    if SKIP_GENIE:
        out["coh_genie"] = 0
        return _dd_arms(out, ota, y, soft, bits, msg)
    # coh_genie: per-tone noise-free templates through the same fade (linear channel).
    def mf(sig: np.ndarray) -> np.ndarray:
        seg = _analytic(sig)[d0:d0 + n_sym * fsk.sps].reshape(n_sym, fsk.sps)
        return seg @ fsk._ref.T                                         # (n_sym, M)

    r = mf(y)
    N0 = float(np.mean(np.abs(mf(noise)) ** 2))
    S = np.empty((fsk.m, n_sym, fsk.m), complex)                         # [hyp, sym, bin]
    for m in range(fsk.m):
        xm = x.copy()
        xm[d0:d0 + n_sym * fsk.sps] = np.sqrt(2.0) * np.real(np.tile(fsk._tones[m], n_sym))
        S[m] = mf(clean(xm))
    metric = (2.0 * np.real(np.einsum("hnk,nk->nh", np.conj(S), r))
              - np.sum(np.abs(S) ** 2, axis=2).T) / N0                   # (n_sym, M)
    b = fsk.bits_per_symbol
    llr = np.empty((n_sym, b))
    for k in range(b):
        zero = fsk._symbits[:, k] == 0
        llr[:, k] = _lse(metric[:, zero]) - _lse(metric[:, ~zero])
    out["coh_genie"] = int(np.array_equal(_decode_tx_llr(pay, llr.reshape(-1)), msg))
    return _dd_arms(out, ota, y, soft, bits, msg)


def crossing(snrs: list[float], fer: list[float], target: float = 0.10) -> float:
    """Lowest SNR above which FER stays <= target (linear interpolation at the last up-crossing)."""
    pts = sorted(zip(snrs, fer))
    for i in range(len(pts) - 1, -1, -1):
        if pts[i][1] > target:
            if i == len(pts) - 1:
                return float("nan")
            (s0, f0), (s1, f1) = pts[i], pts[i + 1]
            return s0 + (f0 - target) / (f0 - f1) * (s1 - s0)
    return float("-inf")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seeds", type=int, default=64)
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--rungs", default="7,9")
    ap.add_argument("--snrs", default=None, help="override the grid (comma list)")
    a = ap.parse_args()
    rungs = [int(v) for v in a.rungs.split(",")]
    jobs = [(rg, s, sd) for rg in rungs
            for s in ([float(v) for v in a.snrs.split(",")] if a.snrs else GRID[rg])
            for sd in range(a.seeds)]
    with Pool(a.jobs, maxtasksperchild=4) as pool:
        rows = pool.map(trial, jobs, chunksize=1)
    Path(a.out).write_text(json.dumps(rows, indent=1))
    for rg in rungs:
        rr = [r for r in rows if r["rung"] == rg]
        snrs = sorted({r["snr"] for r in rr})
        print(f"\nrung {rg}  FER per arm ({a.seeds} paired seeds)")
        print(f"{'SNR':>7}" + "".join(f"{arm:>11}" for arm in ARMS))
        fer = {arm: [] for arm in ARMS}
        for s in snrs:
            cell = [r for r in rr if r["snr"] == s]
            for arm in ARMS:
                fer[arm].append(1.0 - sum(c[arm] for c in cell) / len(cell))
            print(f"{s:>7.1f}" + "".join(f"{fer[arm][-1]:>11.3f}" for arm in ARMS))
        x = {arm: crossing(snrs, fer[arm]) for arm in ARMS}
        print("FER<=0.10 crossing: " + "  ".join(f"{arm} {x[arm]:+.2f}" for arm in ARMS))
        print(f"dd_coh vs shipped {x['shipped'] - x['dd_coh']:+.2f} dB")
        if not SKIP_GENIE:
            print(f"coh_genie vs shipped {x['shipped'] - x['coh_genie']:+.2f} dB, "
                  f"vs nc_genie {x['nc_genie'] - x['coh_genie']:+.2f} dB -> falsifier "
                  f"{'PASSES (>= 1.0 dB)' if x['shipped'] - x['coh_genie'] >= 1.0 else 'FIRES (< 1.0 dB): B(ii) closes'}")


if __name__ == "__main__":
    main()
