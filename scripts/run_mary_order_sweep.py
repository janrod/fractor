#!/usr/bin/env python3
"""How much M-ary is left? — sweep the mid-ladder payload's FSK order, m = 8 -> 64.

The question
------------
``docs/bench_results/midladder_split_acq_2026-09-22.md`` shipped a mid-ladder rung whose
winning lever was **payload order**: m=2 -> m=4 bought **4 dB of floor at a fixed 56.0 bps**
on ``ccir_moderate``, and m=4 -> m=8 roughly another dB. It stopped at m=8 and said why --
"payload order caps at m = 8 -- Nyquist at ``fs = 4000``... Not swept."

``docs/reference/prior_art_phy.md`` §2 computes what is left, from the exact non-coherent
orthogonal-FSK union expansion at ``P_b = 1e-5`` on AWGN:

===========================  =====  =====  =====  =====  =====  =====
M                              2      4      8     16     32     64
Eb/N0 at P_b = 1e-5 (dB)     13.35  10.61   9.09   8.08   7.33   6.75
gain over M/2 (dB)             --    2.75   1.51   1.02   0.75   0.58
===========================  =====  =====  =====  =====  =====  =====

**2.34 dB from m=8 to m=64, on paper.** This harness measures what is actually there, on
the fading channel the rung was built for, through the rung's own acquisition.

The two walls, and how they are cleared
---------------------------------------
* **Nyquist.** ``m`` tones from ``f0 = 300`` at spacing ``s`` reach ``300 + s*(m-1)``. At the
  shipped ``s = 120`` the payload order caps at m = 8 (top tone 1140; m = 16 would sit at
  2100, past Nyquist at ``fs = 4000``).
* **Orthogonality.** Non-coherent M-FSK tones are orthogonal for ``s >= 1/T`` -- and *exactly*
  orthogonal when ``s = k/T`` (``modem/fsk_floor.py``; widening past 1/T adds **no** per-bit
  diversity for energy detection, ``floor_mode_rethink.md`` §review).

Those two together are the whole geometry answer, and it is **not** "raise ``fs``". At the
mid-ladder payload baud of 57.143 the shipped 120 Hz comb is **2.1x wider than orthogonality
needs**, and at a fixed info rate the baud *falls* as the order rises (m=64 carries 6 bits a
symbol, so it keys at 57.143*3/6 = 28.571 Bd), which narrows the minimum spacing again.
Spending that slack instead of bandwidth:

============  ====  ======  =========  =========  ========  =========
arm            m     fs      baud       spacing    top tone  info bps
============  ====  ======  =========  =========  ========  =========
m8-shipped     8    4000    57.143     120.000     1140.0    56.68
m8-narrow      8    4000    57.143      57.143      700.0    56.68
m16            16   4000    43.011      43.011      945.2    56.88
m16-wide       16   4000    43.011      86.022     1590.3    56.88
m32            32   4000    34.188      34.188     1359.8    56.51
m64            64   8000    28.571      28.571     2100.0    56.68
m8-fs8k        8    8000    57.143      57.143      700.0    56.68
============  ====  ======  =========  =========  ========  =========

So **m=16 and m=32 are free at the deployed ``fs = 4000``** -- they cost tone-comb slack, not
sample rate. Only m=64 needs ``fs = 8000`` (top tone 2100 against a 2000 Hz Nyquist), which
the SSB chain already runs and ``arq.phy._resample`` already bridges. ``m8-fs8k`` is the
control that says whether ``fs`` itself moves the floor, and ``m16-wide`` the control that
says whether narrowing the comb costs anything.

What is held, and what is not
-----------------------------
Held: the **acquisition preamble, bit-identical** (L192, m=2, pre-baud 23.8095, spacing
120 Hz, same pattern seed -- the only component in this project with `real-HF` evidence);
``k9_r13``; ``message_len`` 972; R1; ``f0 = 300``; ``soft="full"``; the keying brackets; the
info rate (56.5-56.9 bps, <=0.7% spread) and the airtime (25.4-25.6 s).

At ``fs = 8000`` the preamble is pinned to ``pre_baud = 4000/168`` so
:func:`modem.split_baud._drift_free_pre_baud` snaps to ``sps = 336`` -- exactly twice the
fs=4000 rung's 168 -- and the emitted preamble is the **same waveform at twice the sample
rate** rather than the 24.096 Bd one a bare ``pre_baud=24.0`` request would have snapped to.
Asserted in :func:`leg_geometry`, not assumed.

Not held: the payload's order, its baud (which *must* fall to hold the rate) and its tone
spacing. That is the lever under test.

The legs
--------
* **``geometry``** -- the table above, computed from the built links, plus the preamble
  bit-identity and orthogonality assertions. Runs first; it is cheap and it is what every
  other leg's validity rests on.
* **``sanity``** -- every arm at +10 dB@4k. A measurement harness that has not decoded a
  known-good input is not to be trusted (CLAUDE.md); a non-error-free arm here is a harness
  defect, not a result.
* **``sweep``** -- FER vs SNR@4k on ``ccir_moderate``, own acquisition (never genie), >=32
  seeds/point, **paired across arms**: arm *i* and arm *j* see the same message seed and the
  same channel seed at every point, so an arm-to-arm difference is not a seed difference.
  Run it again at >=128 seeds to confirm: the last sweep's 32-seed order INVERTED at 128
  (0.094 -> 0.117 missed while 0.125 -> 0.070 passed), so 32 seeds is a screen, not a result.
* **``bandwidth``** -- the -26 dB occupied width off the real generated payload audio over
  >=40 000 symbols of continuous modulation, never one keyed burst (the 2026-09-20 error).
  47 CFR §97.3(a)(8) measures amateur bandwidth at -26 dB and §97.307 caps data at 2800 Hz
  on 160-10 m (USA; a compliance claim carries its jurisdiction). **A variant that clears
  the FER gate and busts the bandwidth is not a variant.**
* **``keydown``** -- frame airtime against ``arq.phy.MAX_ROBUST_FRAME_AIRTIME_S`` and
  delivered bits per key-down against the m=8 baseline's 38.10.

Detection is measured, not asserted. ``acq_ok`` is ``|timing - lead_samples| <= payload
sps/4`` -- a timing error large enough to move the payload origin by a quarter symbol is a
failed acquisition whatever the correlation metric says. (The receiver is the gate, not the
correlator: a burst correlating 0.005 has decoded bit-exact here before.)

Evidence class: ``passband-sim`` -- real generated audio through a Watterson channel, own
acquisition. It is a channel-sim result, never an on-air one.
"""

from __future__ import annotations

import os

# BLAS threads pinned BEFORE numpy: the pool fans out with multiprocessing and NumPy then
# starts its own thread pool inside each worker. Pinning made an identical workload 2.4x
# faster back to back, and the effect grows with core count (CLAUDE.md).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import multiprocessing as mp  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from dataclasses import asdict, dataclass  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arq.phy import MAX_ROBUST_FRAME_AIRTIME_S  # noqa: E402
from channel_sim.profiles import make_profile  # noqa: E402
from modem.spectrum import occupied_bandwidth, papr_db  # noqa: E402
from modem.split_baud import SplitBaudConfig, SplitBaudLink, rung_config  # noqa: E402

PROFILE = "ccir_moderate"      # 1 ms delay spread, 0.5 Hz Doppler -- the rung's channel
SANITY_SNR_DB = 10.0           # the known-good input every arm must decode
GATE_FER = 0.10                # non-negotiable: what separates a gear from a hack
BASELINE_KEY = "m8-shipped"    # the published rung: 56.68 bps, -10.0 dB@4k, FER 0.070
FS8K_BASELINE_KEY = "m8-fs8k"  # the same order at fs=8000 -- m64's paired control
BASELINE_DELIVERED_BPS = 38.10

#: 47 CFR §97.307 data cap on 160-10 m, measured per §97.3(a)(8) at -26 dB. USA only.
FCC_BW26_LIMIT_HZ = 2800.0
#: The coherent family's measured -26 dB width at 2000 Bd, beta 0.35 -- the channel budget
#: this rung shares (`decision_occupied_bandwidth_2026-09-21.md`).
COHERENT_BW26_HZ = 2648.0

F0_HZ = 300.0                  # shipped split-baud low tone
PRE_SPACING_HZ = 120.0         # shipped preamble comb -- NEVER swept (see module docstring)
PRE_SPS_FS4000 = 168           # the fs=4000 rung's drift-free preamble sps
PRE_BAUD = 4000.0 / PRE_SPS_FS4000   # 23.809523... -- pinned so fs=8000 snaps to sps=336


# =========================================================================== #
# The arms.
# =========================================================================== #
@dataclass(frozen=True)
class Arm:
    """One payload geometry behind the unchanged L192 binary preamble.

    ``payload_sps`` is named in samples rather than baud because it is the integer the
    waveform actually keys at (``NoncoherentFSK`` rounds ``fs/baud``), and because the
    orthogonal-minimum tone spacing is exactly ``fs/sps``. Naming the baud instead would
    leave the spacing a rounded approximation of 1/T rather than 1/T.
    """

    key: str
    payload_m: int
    payload_sps: int
    spacing_mult: float = 1.0     # tone spacing in units of 1/T (1.0 = orthogonal minimum)
    fs: float = 4000.0
    phase_continuous: bool = True  # snap f0 to a whole number of cycles per symbol
    conv_code: str = "k9_r13"
    message_len: int = 972
    repeat: int = 1
    spacing_hz: float | None = None   # explicit override (the shipped 120 Hz arm)

    @property
    def baud(self) -> float:
        return self.fs / self.payload_sps

    @property
    def spacing(self) -> float:
        if self.spacing_hz is not None:
            return self.spacing_hz
        return self.spacing_mult * self.baud

    @property
    def f0(self) -> float:
        """Payload lowest tone.

        ``phase_continuous`` snaps it up to the first whole number of cycles per symbol at
        or above the shipped 300 Hz. With the spacing already an integer multiple of 1/T,
        that makes **every** tone complete whole cycles in one symbol, so the modulator's
        per-symbol phase restart is no longer a step -- and the ladder of splatter lines at
        multiples of the baud, which is what actually sets this family's -26 dB width,
        disappears. Costs 1-43 Hz of upward shift and nothing else.
        """
        if not self.phase_continuous:
            return F0_HZ
        return float(np.ceil(F0_HZ / self.baud) * self.baud)


#: The swept family. Info rate is held to 56.5-56.9 bps and airtime to 25.4-25.6 s across
#: every arm, so an arm-to-arm floor difference is an *order* difference.
#:
#: The ``-d`` arms are the phase-**d**iscontinuous controls (``f0`` left at the shipped
#: 300 Hz): same order, same comb, same rate, so a ``-d`` vs continuous difference is the
#: f0 snap and nothing else. They exist because the snap is a spectral change and it must be
#: shown to cost no FER before its bandwidth win can be claimed.
#:
#: ``m8-shipped`` cannot have a continuous twin: at ``tone_spacing = 120`` and sps 70,
#: ``120*T = 2.1`` is not an integer, so no ``f0`` makes that comb continuous.
ARMS: tuple[Arm, ...] = (
    Arm("m8-shipped", 8, 70, fs=4000.0, spacing_hz=120.0, phase_continuous=False),
    Arm("m8-narrow", 8, 70, fs=4000.0),
    Arm("m8-narrow-d", 8, 70, fs=4000.0, phase_continuous=False),
    Arm("m16", 16, 93, fs=4000.0),
    Arm("m16-wide", 16, 93, spacing_mult=2.0, fs=4000.0),
    Arm("m32", 32, 117, fs=4000.0),
    Arm("m32-d", 32, 117, fs=4000.0, phase_continuous=False),
    Arm("m8-fs8k", 8, 140, fs=8000.0),
    # m32 at fs=8000 as well, so the m32 -> m64 step is a PAIRED measurement rather than an
    # inference across sample rates: `make_profile(..., fs=fs, seed=s)` draws a different
    # fade at 4000 and at 8000, so m64 (which needs 8000) can only be differenced against
    # arms at 8000.
    Arm("m32-fs8k", 32, 234, fs=8000.0),
    Arm("m64", 64, 280, fs=8000.0),
    Arm("m64-d", 64, 280, fs=8000.0, phase_continuous=False),
)


def build(a: Arm) -> SplitBaudLink:
    """Arm -> link. Everything not named in ``Arm`` is the shipped split-baud geometry."""
    return SplitBaudLink(SplitBaudConfig(
        message_len=a.message_len, payload_baud=a.baud, repeat=a.repeat,
        conv_code=a.conv_code, payload_m=a.payload_m, payload_tone_spacing=a.spacing,
        payload_f0=a.f0, fs=a.fs, m=2, preamble_len=192, pre_baud=PRE_BAUD,
        f0=F0_HZ, tone_spacing=PRE_SPACING_HZ,
    ))


def arms_for(keys: list[str] | None) -> list[Arm]:
    if not keys:
        return list(ARMS)
    by_key = {a.key: a for a in ARMS}
    missing = [k for k in keys if k not in by_key]
    if missing:
        raise SystemExit(f"unknown arm(s) {missing}; have {sorted(by_key)}")
    return [by_key[k] for k in keys]


# =========================================================================== #
# One trial. Paired seeds: the seed index fixes both the message and the channel, so
# arm A and arm B at the same (snr, seed) see the same bits and the same fade.
# =========================================================================== #
def _trial(job: tuple[Arm, float, int]) -> tuple:
    arm, snr_db, seed = job
    link = build(arm)
    msg = np.random.default_rng(7000 + seed).integers(0, 2, link.message_bits)
    channel = make_profile(PROFILE, fs=arm.fs, snr4k_db=snr_db, seed=100 + seed)
    rx = channel(link.transmit(msg))
    decoded, info = link.receive(rx)
    lead = int(round(link.cfg.lead_silence_s * arm.fs))
    terr = int(info.timing) - lead
    return (arm.key, snr_db, int(np.any(decoded != msg)), terr,
            int(abs(terr) <= link.fsk.sps // 4), float(info.metric))


def run_points(jobs: list, n_jobs: int) -> list[tuple]:
    """Fan the trials out, terminating the pool **by handle** on any exit path.

    The pool is closed in a ``finally`` so an interrupt kills the children this process
    owns, by handle -- never a pattern match against the process table.
    """
    if n_jobs <= 1:
        return [_trial(j) for j in jobs]
    # No `maxtasksperchild`: these trials monkeypatch nothing and share no state (every one
    # builds its own link from its own RNG), so respawning a worker per task would buy
    # nothing and cost a full interpreter+NumPy start each time -- multiprocessing defaults
    # to *spawn* on macOS, which made that overhead the dominant term at ~0.15 s/trial.
    pool = mp.Pool(n_jobs)
    try:
        return pool.map(_trial, jobs, chunksize=8)
    finally:
        pool.terminate()
        pool.join()


def aggregate(results: list[tuple]) -> dict[tuple[str, float], dict]:
    agg: dict[tuple[str, float], dict] = {}
    for key, snr, fe, terr, ok, metric in results:
        a = agg.setdefault((key, snr),
                           {"n": 0, "fe": 0, "acq": 0, "terr": [], "metric": []})
        a["n"] += 1
        a["fe"] += fe
        a["acq"] += ok
        a["terr"].append(terr)
        a["metric"].append(metric)
    for a in agg.values():
        a["fer"] = a["fe"] / a["n"]
        a["acq_ok"] = a["acq"] / a["n"]
        a["timing_err_median"] = float(np.median(a["terr"]))
        finite = [m for m in a["metric"] if np.isfinite(m)]
        a["metric_mean"] = float(np.mean(finite)) if finite else float("nan")
        del a["terr"], a["metric"]
    return agg


def floor_of(rows: dict[float, float], fer_max: float = GATE_FER) -> float:
    """Deepest swept SNR whose FER is at or under ``fer_max`` (NaN if none is).

    A *contiguous* floor: the deepest point of the run of passing SNRs that reaches down
    from the top, so a single lucky deep point below a failing one cannot be read as a
    floor (the crawl family's boundary-fragility lesson, ``robust_crawl_floor_confirm.md``).
    """
    floor = float("nan")
    for snr in sorted(rows, reverse=True):
        if rows[snr] <= fer_max:
            floor = snr
        else:
            break
    return floor


# =========================================================================== #
# Legs.
# =========================================================================== #
def leg_geometry(arms: list[Arm]) -> dict:
    """The geometry table, computed from the built links -- plus the two invariants.

    Asserted here rather than claimed in prose: (a) every arm's emitted **preamble** is
    bit-identical to the fs=4000 rung's -- same effective baud, same pattern, and at
    fs=8000 exactly twice the sample count; (b) every arm's payload tone comb is inside
    Nyquist, and the ``spacing_mult=1`` arms are *exactly* orthogonal (Gram matrix = I).
    """
    ref = build(ARMS[0])
    rows = []
    for a in arms:
        link = build(a)
        fsk = link.payload.fsk
        tones = fsk.tone_hz
        gram = np.abs(fsk._tones @ fsk._tones.conj().T) / fsk.sps
        off = float(np.abs(gram - np.eye(a.payload_m)).max())
        ratio = a.fs / ref.cfg.fs
        pre_same = bool(
            link.effective_pre_baud == ref.effective_pre_baud
            and np.array_equal(link.pattern, ref.pattern)
            and link.preamble_samples == int(round(ref.preamble_samples * ratio))
            and link._pre_fsk.m == ref._pre_fsk.m == 2
            and link._pre_fsk.tone_spacing == ref._pre_fsk.tone_spacing)
        rows.append({
            "key": a.key, "payload_m": a.payload_m, "fs": a.fs,
            "payload_sps": fsk.sps, "baud": round(fsk.effective_baud, 4),
            "spacing_hz": round(fsk.tone_spacing, 4),
            "spacing_over_1_over_T": round(fsk.tone_spacing / fsk.effective_baud, 4),
            "top_tone_hz": round(float(tones[-1]), 1),
            "tone_span_hz": round(float(tones[-1] - tones[0]), 1),
            "nyquist_hz": a.fs / 2,
            "inside_nyquist": bool(tones[-1] < a.fs / 2),
            "max_offdiag_tone_correlation": round(off, 9),
            "orthogonal": bool(off < 1e-9),
            "info_bps": round(link.info_bps, 2),
            "n_symbols": link.n_symbols,
            "payload_s": round(link.payload_samples / a.fs, 3),
            "preamble_s": round(link.preamble_samples / a.fs, 3),
            "airtime_s": round(link.total_airtime_s, 3),
            "under_robust_cap": bool(link.total_airtime_s <= MAX_ROBUST_FRAME_AIRTIME_S),
            "preamble_bit_identical_to_shipped": pre_same,
            "acq_timing_grid_drift_samples": link.acq_timing_grid_drift_samples,
        })
    bps = [r["info_bps"] for r in rows]
    return {
        "rows": rows,
        "info_bps_spread_pct": round(100 * (max(bps) - min(bps)) / min(bps), 2),
        "all_preambles_bit_identical":
            all(r["preamble_bit_identical_to_shipped"] for r in rows),
        "all_inside_nyquist": all(r["inside_nyquist"] for r in rows),
        "all_drift_free": all(r["acq_timing_grid_drift_samples"] == 0 for r in rows),
    }


def leg_sanity(arms: list[Arm], seeds: int, n_jobs: int) -> dict:
    """Every arm decodes a known-good input, reported before any other number."""
    jobs = [(a, SANITY_SNR_DB, s) for a in arms for s in range(seeds)]
    agg = aggregate(run_points(jobs, n_jobs))
    return {
        "snr4k_db": SANITY_SNR_DB, "seeds": seeds, "arms": len(arms),
        "all_error_free": all(v["fer"] == 0.0 for v in agg.values()),
        "rows": [{"key": k, "fer": v["fer"], "acq_ok": v["acq_ok"],
                  "timing_err_median": v["timing_err_median"],
                  "metric_mean": round(v["metric_mean"], 4)}
                 for (k, _s), v in sorted(agg.items())],
    }


def _fer_threshold_db(fer: dict[float, float], target: float = GATE_FER) -> float:
    """SNR at which FER crosses ``target``, linearly interpolated between swept points.

    The 1 dB sweep grid quantises a floor to 1 dB, which is coarser than the differences
    under test (theory predicts 0.58-1.02 dB per order step). This reads the crossing off
    the two bracketing points instead, so a 0.4 dB difference is visible as 0.4 dB. It is
    an interpolation, not a new measurement: quote it with the grid it came from.
    """
    pts = sorted(fer.items(), reverse=True)     # high SNR first
    for (s_hi, f_hi), (s_lo, f_lo) in zip(pts, pts[1:]):
        if f_hi <= target <= f_lo and f_lo > f_hi:
            return s_hi + (s_lo - s_hi) * (target - f_hi) / (f_lo - f_hi)
    return float("nan")


def _mcnemar(a_err: np.ndarray, b_err: np.ndarray) -> dict:
    """Exact paired McNemar on two arms' per-seed error flags at one SNR.

    The arms are seed-paired -- same message, same fade -- so the discordant pairs are the
    whole evidence and an unpaired test would throw most of it away. Two-sided exact
    binomial on the discordant count.
    """
    from scipy.stats import binomtest
    b = int(np.sum((a_err == 1) & (b_err == 0)))    # a failed, b did not
    c = int(np.sum((a_err == 0) & (b_err == 1)))
    if b + c == 0:
        return {"b": 0, "c": 0, "p": 1.0}
    return {"b": b, "c": c,
            "p": float(binomtest(b, b + c, 0.5, alternative="two-sided").pvalue)}


def leg_sweep(arms: list[Arm], snrs: list[float], seeds: int, n_jobs: int,
              raw_out: Path | None = None) -> dict:
    jobs = [(a, snr, s) for a in arms for snr in snrs for s in range(seeds)]
    t0 = time.time()
    results = run_points(jobs, n_jobs)
    agg = aggregate(results)
    # Per-seed error flags, keyed (arm, snr) -> vector indexed by seed, for the paired test.
    err: dict[tuple[str, float], np.ndarray] = {}
    for (a, snr, seed), (key, _s, fe, *_rest) in zip(jobs, results):
        err.setdefault((key, snr), np.zeros(seeds, dtype=int))[seed] = fe
    rows = []
    for a in arms:
        link = build(a)
        per = {snr: agg[(a.key, snr)]["fer"] for snr in snrs if (a.key, snr) in agg}
        rows.append({
            "key": a.key, **asdict(a),
            "info_bps": round(link.info_bps, 2),
            "airtime_s": round(link.total_airtime_s, 3),
            "delivered_bps_per_keydown": round(link.message_bits / link.total_airtime_s, 2),
            "fer": {f"{s:g}": round(per[s], 4) for s in sorted(per)},
            "acq_ok": {f"{s:g}": round(agg[(a.key, s)]["acq_ok"], 3) for s in sorted(per)},
            "floor_db": floor_of(per),
            "fer10_threshold_db": round(_fer_threshold_db(per), 3),
            "payload_f0_hz": round(a.f0, 3),
            "payload_spacing_hz": round(a.spacing, 3),
        })
    # Gains are read against a baseline at the SAME `fs`, because the seed pairing does not
    # cross a sample rate: `make_profile(..., fs=fs, seed=s)` draws a different fade
    # realisation at 4000 and at 8000, so an fs=8000 arm minus an fs=4000 arm is part fade
    # difference. `m8-fs8k` exists to be m64's paired control for exactly that reason.
    base_by_fs = {r["fs"]: r for r in rows if r["key"] in (BASELINE_KEY, FS8K_BASELINE_KEY)}
    by_key = {r["key"]: r for r in rows}
    for r in rows:
        base = base_by_fs.get(r["fs"])
        r["baseline_key"] = base["key"] if base else None
        if base is None or not np.isfinite(base["floor_db"]) or not np.isfinite(r["floor_db"]):
            r["floor_gain_vs_baseline_db"] = None
        else:
            r["floor_gain_vs_baseline_db"] = round(base["floor_db"] - r["floor_db"], 2)
        if base is not None and np.isfinite(r["fer10_threshold_db"]) \
                and np.isfinite(base["fer10_threshold_db"]):
            r["fer10_gain_vs_baseline_db"] = round(
                base["fer10_threshold_db"] - r["fer10_threshold_db"], 3)
        else:
            r["fer10_gain_vs_baseline_db"] = None
        # Paired McNemar against the same-fs baseline, per SNR: is the difference real?
        if base is not None and base["key"] != r["key"]:
            r["paired_vs_baseline"] = {
                f"{s:g}": _mcnemar(err[(base["key"], s)], err[(r["key"], s)])
                for s in sorted(per)}
    # The f0-snap control pairs: does making the comb phase-continuous cost any FER?
    continuity = []
    for cont, disc in (("m8-narrow", "m8-narrow-d"), ("m32", "m32-d"), ("m64", "m64-d")):
        if cont in by_key and disc in by_key:
            continuity.append({
                "continuous": cont, "discontinuous": disc,
                "fer10_shift_db": round(by_key[disc]["fer10_threshold_db"]
                                        - by_key[cont]["fer10_threshold_db"], 3),
                "per_snr": {f"{s:g}": _mcnemar(err[(disc, s)], err[(cont, s)])
                            for s in snrs},
            })
    if raw_out is not None:
        raw_out.write_text(json.dumps(
            {"seeds": seeds, "snrs": snrs,
             "err": {f"{k[0]}@{k[1]:g}": v.tolist() for k, v in err.items()}}))
    return {"profile": PROFILE, "seeds": seeds, "snrs": snrs, "trials": len(jobs),
            "wall_s": round(time.time() - t0, 1),
            "phase_continuity_controls": continuity, "rows": rows}


def leg_bandwidth(arms: list[Arm], min_symbols: int = 40_000) -> dict:
    """-26 dB occupied width off the real generated payload audio, >=40 000 symbols.

    Measured from **waveform geometry over tens of thousands of symbols**, never from one
    keyed burst -- a single burst carries the preamble and the keying transients and gives a
    PSD too short to resolve, which is how a 2026-09-20 session recorded the opposite of the
    truth. The payload is measured on its own because the payload is what changed; the
    preamble is the shipped m=2 L192 comb (two tones, 120 Hz apart) and is narrower.
    """
    rows = []
    for a in arms:
        link = build(a)
        rng = np.random.default_rng(11)
        need = int(np.ceil(min_symbols / link.n_symbols))
        payload = np.concatenate([
            link.payload.modulate(rng.integers(0, 2, link.message_bits))
            for _ in range(need)])
        audio = np.sqrt(2.0) * np.real(payload)
        # Welch resolution is fs/nperseg, so nperseg scales with fs or the fs=8000 arms
        # would be measured on a 2x coarser grid than the fs=4000 ones and the widths would
        # not be comparable. 4096 at fs=4000 is what the baseline was measured with.
        nperseg = int(round(4096 * a.fs / 4000.0))
        bw = occupied_bandwidth(audio, a.fs, nperseg=nperseg)
        rows.append({
            "key": a.key, "payload_m": a.payload_m, "fs": a.fs,
            "symbols": int(need * link.n_symbols), "welch_nperseg": nperseg,
            "welch_res_hz": round(a.fs / nperseg, 3),
            "bw26_hz": round(bw["bw26_hz"], 1), "bw99_hz": round(bw["bw99_hz"], 1),
            "bw3_hz": round(bw["bw3_hz"], 1), "papr_db": round(papr_db(audio), 2),
            "top_tone_hz": round(float(link.payload.fsk.tone_hz[-1]), 1),
            "under_fcc_2800": bool(bw["bw26_hz"] <= FCC_BW26_LIMIT_HZ),
            "under_coherent_2648": bool(bw["bw26_hz"] <= COHERENT_BW26_HZ),
        })
    return {"jurisdiction": "USA 47 CFR 97.3(a)(8) -26 dB, 97.307 cap 2800 Hz on 160-10 m",
            "rows": rows}


def _finite(x: float, nd: int = 2) -> float | None:
    """Round, or ``None`` for a non-finite value (a NaN/Inf literal is not valid JSON)."""
    return round(float(x), nd) if np.isfinite(x) else None


#: Message seed for the flight WAV. The decoder re-derives the payload from this seed, so
#: the capture can be checked bit-exact without the bits travelling with the recording --
#: the same construction `run_active_sounding.py` uses for its transmitted reference.
FLIGHT_MSG_SEED = 0x5AFE


def flight_message(link: SplitBaudLink) -> np.ndarray:
    return np.random.default_rng(FLIGHT_MSG_SEED).integers(0, 2, link.message_bits)


def leg_wav(arm: Arm, out_wav: Path) -> dict:
    """Write ONE self-contained key-down to a WAV, and say what it is.

    **This transmits nothing.** It writes a file. Every keying path in this project goes
    through ``radio.band_plan.check_transmit`` on the dial the rig **reads back**, and this
    script has no radio in it at all — the operator keys the file through the interlocked
    path, and the ``emission_span_hz`` below is what that check needs.

    The burst is the ordinary :meth:`SplitBaudLink.transmit` output: ``lead 0.2 s | L192
    preamble | one payload block | tail 0.1 s``. Acquisition, CFO, noise variance and the
    decode all come from that one recording, so a receive-only SDR is enough and there is no
    return path, no handshake and no ARQ state -- exactly how rungs 4/5/6 earned their
    `real-HF` evidence on 2026-09-21.
    """
    from radio.wav import write_wav
    link = build(arm)
    msg = flight_message(link)
    audio = link.transmit(msg)
    scale = write_wav(out_wav, audio, arm.fs)
    return {
        "arm": arm.key, "wav": str(out_wav), "fs": arm.fs, "wav_scale": round(scale, 3),
        "keydown_s": round(audio.size / arm.fs, 3),
        "message_bits": link.message_bits, "message_seed": FLIGHT_MSG_SEED,
        "info_bps": round(link.info_bps, 2),
        "payload_m": arm.payload_m, "payload_f0_hz": round(arm.f0, 3),
        "payload_spacing_hz": round(arm.spacing, 3), "payload_baud": round(arm.baud, 4),
        "top_tone_hz": round(arm.f0 + arm.spacing * (arm.payload_m - 1), 1),
        # What `radio.band_plan.check_transmit` must be given: the -26 dB width measured off
        # >=40 000 symbols of this payload (`--leg bandwidth`), not the tone span.
        "emission_span_hz_source": "scripts/run_mary_order_sweep.py --leg bandwidth",
        "decode_with": (f"scripts/run_mary_order_sweep.py --leg decode --arm {arm.key} "
                        f"--wav <capture.wav>"),
    }


def leg_decode(arm: Arm, wav: Path) -> dict:
    """Decode a captured recording of the flight WAV, bit-exact against the known message.

    Resamples the capture to the arm's ``fs`` when a receiver hands back a different rate
    (a KiwiSDR delivers 12 kHz), then runs the link's own acquisition -- never a genie. The
    verdict is the **decode**, not the correlation metric: a burst correlating 0.005 has
    decoded bit-exact in this project before, so `bit_exact` is the gate and `metric` is
    diagnostics.
    """
    from scipy.signal import resample_poly

    from radio.wav import read_wav
    link = build(arm)
    audio, fs_in = read_wav(wav)
    if abs(fs_in - arm.fs) > 1e-6:
        g = np.gcd(int(round(fs_in)), int(round(arm.fs)))
        audio = resample_poly(audio, int(round(arm.fs)) // g, int(round(fs_in)) // g)
    decoded, info = link.receive(audio)
    msg = flight_message(link)
    nerr = int(np.sum(decoded != msg))
    return {
        "arm": arm.key, "wav": str(wav), "capture_fs": fs_in, "decoded_at_fs": arm.fs,
        "bit_exact": nerr == 0, "bit_errors": nerr, "message_bits": link.message_bits,
        "acq_metric": round(float(info.metric), 4), "timing": int(info.timing),
        "cfo_hz": round(float(info.cfo_hz), 3),
        # `null` rather than a non-finite literal: a NaN/Inf in a JSON file is not JSON, and
        # a NaN SNR is a real state here (too little leading silence to trust the estimate).
        "snr4k_db": _finite(info.snr4k_db),
        "snr4k_inburst_db": _finite(info.snr4k_inburst_db),
    }


def leg_keydown(arms: list[Arm]) -> dict:
    """Airtime against the cap, and delivered bits per key-down against the baseline."""
    r16 = SplitBaudLink(rung_config(4, message_len=96, fs=4000.0))
    rows = []
    for a in arms:
        link = build(a)
        d = link.message_bits / link.total_airtime_s
        rows.append({
            "key": a.key, "info_bps": round(link.info_bps, 2),
            "preamble_s": round(link.preamble_samples / a.fs, 3),
            "payload_s": round(link.payload_samples / a.fs, 3),
            "keydown_s": round(link.total_airtime_s, 3),
            "under_robust_cap": bool(link.total_airtime_s <= MAX_ROBUST_FRAME_AIRTIME_S),
            "bits_per_keydown": link.message_bits,
            "delivered_bps_per_keydown": round(d, 2),
            "vs_baseline_delivered": round(d / BASELINE_DELIVERED_BPS, 3),
            "vs_rung16_delivered": round(d / (r16.message_bits / r16.total_airtime_s), 2),
        })
    return {"cap_s": MAX_ROBUST_FRAME_AIRTIME_S,
            "baseline_delivered_bps": BASELINE_DELIVERED_BPS,
            "rung16": {"info_bps": round(r16.info_bps, 2),
                       "keydown_s": round(r16.total_airtime_s, 3),
                       "delivered_bps_per_keydown":
                           round(r16.message_bits / r16.total_airtime_s, 2)},
            "rows": rows}


# =========================================================================== #
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--leg", default="geometry",
                    choices=("geometry", "sanity", "sweep", "bandwidth", "keydown",
                             "wav", "decode"))
    ap.add_argument("--wav", type=Path, default=None,
                    help="wav: file to write; decode: capture to read")
    ap.add_argument("--arm", action="append", default=None,
                    help="restrict to these arms (default: all)")
    ap.add_argument("--seeds", type=int, default=32)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--snrs", type=float, nargs="+",
                    default=[-8.0, -9.0, -10.0, -11.0, -12.0, -13.0, -14.0, -15.0])
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--raw-out", type=Path, default=None,
                    help="sweep only: dump the per-seed error flags for re-analysis")
    args = ap.parse_args(argv)

    arms = arms_for(args.arm)
    if args.leg == "geometry":
        result = leg_geometry(arms)
    elif args.leg == "sanity":
        result = leg_sanity(arms, args.seeds, args.jobs)
    elif args.leg == "sweep":
        result = leg_sweep(arms, sorted(args.snrs, reverse=True), args.seeds, args.jobs,
                           raw_out=args.raw_out)
    elif args.leg == "bandwidth":
        result = leg_bandwidth(arms)
    elif args.leg in ("wav", "decode"):
        if len(arms) != 1:
            raise SystemExit(f"--leg {args.leg} takes exactly one --arm")
        if args.wav is None:
            raise SystemExit(f"--leg {args.leg} needs --wav")
        result = (leg_wav(arms[0], args.wav) if args.leg == "wav"
                  else leg_decode(arms[0], args.wav))
    else:
        result = leg_keydown(arms)

    text = json.dumps(result, indent=1)
    if args.out:
        args.out.write_text(text)
        print(f"wrote {args.out}")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
