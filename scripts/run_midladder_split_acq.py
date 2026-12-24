#!/usr/bin/env python3
"""A mid-ladder rung on the crawl family's acquisition — build the family, then measure it.

The question, and why it is narrow
----------------------------------
``docs/reference/prd_midladder_split_acq_2026-09-22.md`` (owner gate taken 2026-09-22).
``arq.rate_control.DEFAULT_LADDER`` steps from rung 4 ``robust-crawl-establish``
(15.38 bps, −11 dB@4k) to rung 3 ``turbo-bpsk-669bps`` (0 dB@4k), and the first
ionospheric contact (2026-09-21) measured **−9…−22 dB@4k at every receiver**. Three
waveform families have already died in that decade — coherent DS-spread, differential
DS-spread, and rung 3 flown below its floor at FER 0.88 — each one killed by
**acquisition**, not by the payload code (PRD §2.2).

So this harness does not design a new acquisition, a new modulation or a new code. It
**keeps ``modem.split_baud``'s acquisition and lightens its payload**. That preamble
(L192 tone symbols at pre-baud 23.81, ``m=2``) is the only component in this project with
`real-HF` evidence: 12 frames bit-exact to 8294 km on 2026-09-21. Every candidate below
transmits **that preamble, unchanged** — same length, same baud, same order, same pattern
seed — and varies only what rides behind it.

The knobs, and the two walls that bound them
--------------------------------------------
``SplitBaudConfig`` exposes ``payload_baud``, ``repeat``, ``conv_code`` and
``message_len``; this harness adds ``payload_m`` (see below). Two walls bound the grid,
and both are geometry, not taste:

* **Orthogonality.** Non-coherent M-FSK tones are orthogonal only for
  ``tone_spacing ≥ baud`` (``modem.fsk_floor``: "only orthogonality constrains the
  spacing (≥ 1/T ≈ baud)"). The shipped geometry is ``tone_spacing = 120`` Hz, so a
  payload baud above ~120 is buying rate with crosstalk. At baud 200 the inter-tone
  correlation is ``|sinc(0.6)| = 0.51`` — half the wrong tone's energy lands in the
  right bin's decision.
* **Nyquist.** ``m`` tones from ``f0 = 300`` at 120 Hz spacing reach ``300 + 120·(m−1)``;
  at the deployed robust ``fs = 4000`` that caps the payload order at **m = 8**
  (top tone 1140 Hz), because m = 16 would put a tone at 2100 Hz, past Nyquist.

Together they cap a binary payload at ≈120 baud, i.e. ≈60 bps with a rate-1/2 code — and
the measured answer is that a binary payload at that rate **floors at −4 dB@4k** (`k9_r12`,
114.3 Bd, k=384, 55.98 bps, ccir_moderate, 128 seeds), 6 dB short of the gate; all six
binary candidates in the 54–100 bps window run FER 0.59–0.97 at −10 dB@4k. What clears the
gate is M-ary orthogonal signalling, which is why this harness carries ``payload_m``.

``payload_m`` — an existing parameter, newly reachable, acquisition untouched
----------------------------------------------------------------------------
``NoncoherentFSK`` has always been M-ary ("M-ary is the natural throughput extension
(BICM…) and is a parameter hook", ``modem/fsk_floor.py``), and the floor rungs v4-9–v4-15 fly
``m=4``/``m=8`` today. What did not exist is a way to raise the **payload's** order
without raising the **preamble's**, because ``SplitBaudConfig.m`` fed both. The one
source change this work makes is ``SplitBaudConfig.payload_m``, defaulting to ``None`` =
``m``, so every shipped rung is bit-identical (asserted in ``modem/tests/
test_split_baud.py``). With it, a candidate can run an 8-FSK payload behind the *same
binary L192 preamble the ionosphere has already validated*.

The mechanism it buys is per-symbol energy, not cleverness. At a fixed info rate, m=8 at
baud B/3 carries the same bits as m=2 at baud B while giving each non-coherent decision
**three times the symbol energy** — and a square-law detector's loss grows as Es/N0 falls.
Measured in a controlled arm (same code, same block, **same 55.98 bps, airtime
15.22–15.24 s**, only the order varying, 128 seeds/point on ``ccir_moderate``):
**m=2 → m=4 is worth 4 dB of floor, −4 → −8 dB@4k**, and m=4 → m=8 roughly another dB.

The legs
--------
* **``sanity``** — every candidate at +10 dB@4k. A measurement harness that has not
  decoded a known-good input is not to be trusted (CLAUDE.md), so this runs and is
  reported *first*; a candidate that is not error-free here is a harness defect, not a
  result.
* **``sweep``** — FER and detection vs SNR@4k on ``ccir_moderate``, own acquisition
  (never genie — the floor family's −18…−26 dB figures are genie-sync and its real
  self-acquiring floor is ≈−17/−18), ≥32 seeds/point, **paired across arms**: candidate
  *i* and candidate *j* see the same message seed and the same channel seed at every
  point, so an arm-to-arm difference is not a seed difference.
* **``confirm``** — the winner at ≥100 seeds, the standard
  ``robust_crawl_floor_confirm.md`` sets.
* **``bandwidth``** — the −26 dB occupied width off the real generated audio over
  ≥40 000 payload symbols of continuous modulation, never one burst (the 2026-09-20
  error). 47 CFR §97.3(a)(8) measures amateur bandwidth at −26 dB and §97.307 caps data
  at 2800 Hz on 160–10 m; a rung that clears the FER gate and busts that is not a rung.
* **``burst``** — N payload blocks behind ONE preamble, decoded from ONE acquisition, FER
  reported **per position** and with a sample-clock-offset arm, because that is the only
  impairment that accumulates over a key-down. This is the ``max_burst_frames`` question
  made a measurement: rungs 4/5/6 are pinned to 1, which is why the multi-frame burst
  protocol has never been testable on air.
* **``paste``** — the ready-to-paste ``OperatingPoint`` row. It prints; it never edits
  ``DEFAULT_LADDER``, which is a separate owner gate.
* **``keydown``** — frame airtime against ``arq.phy.MAX_ROBUST_FRAME_AIRTIME_S`` and
  **delivered bits per key-down** against rung 4. Rate is the wrong axis on its own:
  rung v4-9 looked faster than crawl 16 on rate and lost on bits per key-down at an 11×
  longer key-down.

Evidence class: ``passband-sim`` — real generated audio through a Watterson channel, own
acquisition, at the deployed robust ``fs = 4000``. It is a channel-sim result, never an
on-air one.
"""

from __future__ import annotations

import os

# BLAS threads pinned BEFORE numpy: the pool fans out with multiprocessing and NumPy then
# starts its own thread pool inside each worker (4 workers x 4 threads on 4 vCPUs). Pinning
# made an identical workload 2.4x faster back to back, and the effect grows with core count.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402
import multiprocessing as mp  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from dataclasses import asdict, dataclass  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arq.phy import MAX_ROBUST_FRAME_AIRTIME_S  # noqa: E402
from channel_sim.profiles import clock_ppm, compose, make_profile  # noqa: E402
from modem.passband import SHIPPED_SYMBOL_RATE  # noqa: E402
from modem.spectrum import occupied_bandwidth, papr_db  # noqa: E402
from modem.split_baud import (SplitBaudConfig, SplitBaudLink,  # noqa: E402
                               _analytic, _derotate_analytic, rung_config)

#: The coherent ladder's symbol rate. This family is non-coherent M-FSK and has no symbol
#: rate of its own, but the **bandwidth budget it must fit inside** is the one the 2000 Bd
#: narrowing bought (`decision_occupied_bandwidth_2026-09-21.md`): 2000·(1+0.35) nominal,
#: 2648 Hz measured at −26 dB. Read from the constant so this harness cannot drift off what
#: we transmit (`scripts/tests/test_shipped_symbol_rate.py`).
SYMBOL_RATE = SHIPPED_SYMBOL_RATE

#: The coherent family's measured −26 dB width at 2000 Bd, β 0.35 — the budget this rung
#: shares a channel with (`decision_occupied_bandwidth_2026-09-21.md`).
COHERENT_BW26_HZ = 2648.0
#: 47 CFR §97.307 data cap on 160–10 m, measured per §97.3(a)(8) at −26 dB. USA only — a
#: compliance claim carries its jurisdiction (CLAUDE.md).
FCC_BW26_LIMIT_HZ = 2800.0

FS = 4000.0                 # the deployed robust/floor rung sample rate
PROFILE = "ccir_moderate"   # 1 ms delay spread, 0.5 Hz Doppler
SANITY_SNR_DB = 10.0        # the known-good input every candidate must decode
RUNG16_BPS = 15.38          # arq.rate_control DEFAULT_LADDER rung 4 info_bps
GATE_BPS = 54.0             # 10% of Shannon in 2648 Hz at −10 dB@4k (PRD §3.2)
GATE_SNR_DB = -10.0
GATE_FER = 0.10

#: Tone geometry, fixed at the shipped split-baud values and NOT swept.
TONE_SPACING_HZ = 120.0
F0_HZ = 300.0


# =========================================================================== #
# The candidate family.
# =========================================================================== #
@dataclass(frozen=True)
class Cand:
    """One payload candidate behind the unchanged L192 binary preamble."""

    conv_code: str
    payload_baud: float
    message_len: int
    payload_m: int
    repeat: int = 1

    @property
    def key(self) -> str:
        return (f"{self.conv_code}-b{self.payload_baud:g}-m{self.payload_m}"
                f"-k{self.message_len}-R{self.repeat}")


def build(c: Cand, fs: float = FS) -> SplitBaudLink:
    """Candidate -> link. Everything not named in ``Cand`` is the shipped geometry."""
    return SplitBaudLink(SplitBaudConfig(
        message_len=c.message_len, payload_baud=c.payload_baud, repeat=c.repeat,
        conv_code=c.conv_code, payload_m=c.payload_m, fs=fs,
        m=2, preamble_len=192, pre_baud=24.0, f0=F0_HZ, tone_spacing=TONE_SPACING_HZ,
    ))


def grid(rate_lo: float, rate_hi: float) -> list[Cand]:
    """The swept family, filtered by the two geometry walls and the rate window.

    Rejects, in order: a payload order whose top tone passes Nyquist at ``fs``; a payload
    baud above the tone spacing (non-orthogonal tones); a frame over the robust airtime
    cap; and a rate outside the window (there is no point measuring 150 bps candidates
    that cannot survive −10 dB, nor sub-gate ones except as controls).
    """
    out: list[Cand] = []
    for pm, code, baud, k, rep in itertools.product(
            (2, 4, 8),
            ("k9_r13", "k7_r13", "k7_r14", "k9_r12", "k7_r12", "k11_r12"),
            (40.0, 50.0, 57.142857, 66.666667, 80.0, 100.0, 114.285714, 133.333333),
            (384, 972),
            (1, 2)):
        if F0_HZ + TONE_SPACING_HZ * (pm - 1) >= FS / 2:
            continue
        if baud > TONE_SPACING_HZ:
            continue
        link = build(Cand(code, baud, k, pm, rep))
        if link.total_airtime_s > MAX_ROBUST_FRAME_AIRTIME_S:
            continue
        if not (rate_lo <= link.info_bps <= rate_hi):
            continue
        out.append(Cand(code, baud, k, pm, rep))
    return out


# =========================================================================== #
# One trial. Paired seeds: the seed index fixes both the message and the channel,
# so arm A and arm B at the same (snr, seed) see the same bits and the same fade.
# =========================================================================== #
def _trial(job: tuple[Cand, float, int]) -> tuple[str, float, int, int, float]:
    cand, snr_db, seed = job
    link = build(cand)
    msg = np.random.default_rng(7000 + seed).integers(0, 2, link.message_bits)
    channel = make_profile(PROFILE, fs=FS, snr4k_db=snr_db, seed=100 + seed)
    rx = channel(link.transmit(msg))
    decoded, info = link.receive(rx)
    return (cand.key, snr_db, int(np.any(decoded != msg)),
            int(np.isfinite(info.metric)), float(info.metric))


def run_points(jobs: list[tuple[Cand, float, int]], n_jobs: int) -> list[tuple]:
    """Fan the trials out, terminating the pool by handle on any exit path.

    The pool is closed in a ``finally`` so an interrupt kills the children this process
    owns, by handle — never a pattern match against the process table.
    """
    if n_jobs <= 1:
        return [_trial(j) for j in jobs]
    pool = mp.Pool(n_jobs, maxtasksperchild=1)
    try:
        return pool.map(_trial, jobs, chunksize=4)
    finally:
        pool.terminate()
        pool.join()


def aggregate(results: list[tuple]) -> dict[tuple[str, float], dict]:
    agg: dict[tuple[str, float], dict] = {}
    for key, snr, fe, det, metric in results:
        a = agg.setdefault((key, snr), {"n": 0, "fe": 0, "det": 0, "metric": []})
        a["n"] += 1
        a["fe"] += fe
        a["det"] += det
        a["metric"].append(metric)
    for a in agg.values():
        a["fer"] = a["fe"] / a["n"]
        a["detect"] = a["det"] / a["n"]
        finite = [m for m in a["metric"] if np.isfinite(m)]
        a["metric_mean"] = float(np.mean(finite)) if finite else float("nan")
        del a["metric"]
    return agg


def floor_of(rows: dict[float, float], fer_max: float = GATE_FER) -> float:
    """Deepest swept SNR whose FER is at or under ``fer_max`` (NaN if none is)."""
    ok = [s for s, fer in rows.items() if fer <= fer_max]
    return min(ok) if ok else float("nan")


# =========================================================================== #
# Legs.
# =========================================================================== #
def leg_sanity(cands: list[Cand], seeds: int, n_jobs: int) -> dict:
    """Every candidate decodes a known-good input, reported before any other number."""
    jobs = [(c, SANITY_SNR_DB, s) for c in cands for s in range(seeds)]
    agg = aggregate(run_points(jobs, n_jobs))
    bad = {k: a["fer"] for (k, _s), a in agg.items() if a["fer"] > 0.0}
    return {"snr4k_db": SANITY_SNR_DB, "seeds": seeds,
            "candidates": len(cands), "all_error_free": not bad, "failures": bad}


def leg_sweep(cands: list[Cand], snrs: list[float], seeds: int, n_jobs: int) -> dict:
    jobs = [(c, snr, s) for c in cands for snr in snrs for s in range(seeds)]
    t0 = time.time()
    agg = aggregate(run_points(jobs, n_jobs))
    rows = []
    for c in cands:
        link = build(c)
        per_snr = {snr: agg[(c.key, snr)]["fer"] for snr in snrs if (c.key, snr) in agg}
        rows.append({
            "key": c.key, **asdict(c),
            "info_bps": round(link.info_bps, 2),
            "airtime_s": round(link.total_airtime_s, 3),
            "delivered_bps_per_keydown": round(c.message_len / link.total_airtime_s, 2),
            "fer": {f"{s:g}": round(per_snr[s], 4) for s in sorted(per_snr)},
            "detect": {f"{s:g}": round(agg[(c.key, s)]["detect"], 3)
                       for s in sorted(per_snr)},
            "floor_db": floor_of(per_snr),
            "clears_gate": bool(link.info_bps >= GATE_BPS
                                and floor_of(per_snr) <= GATE_SNR_DB),
        })
    return {"profile": PROFILE, "fs": FS, "seeds": seeds, "snrs": snrs,
            "trials": len(jobs), "wall_s": round(time.time() - t0, 1), "rows": rows}


def leg_confirm(cand: Cand, snrs: list[float], seeds: int, n_jobs: int) -> dict:
    jobs = [(cand, snr, s) for snr in snrs for s in range(seeds)]
    agg = aggregate(run_points(jobs, n_jobs))
    link = build(cand)
    per_snr = {snr: agg[(cand.key, snr)]["fer"] for snr in snrs}
    return {
        "key": cand.key, **asdict(cand), "profile": PROFILE, "fs": FS, "seeds": seeds,
        "info_bps": round(link.info_bps, 2), "airtime_s": round(link.total_airtime_s, 3),
        "fer": {f"{s:g}": round(per_snr[s], 4) for s in sorted(per_snr)},
        "detect": {f"{s:g}": round(agg[(cand.key, s)]["detect"], 3) for s in sorted(snrs)},
        "floor_db": floor_of(per_snr),
    }


def _burst_trial(job: tuple[Cand, int, float, float, int]) -> tuple:
    """N payload frames behind ONE preamble, decoded from ONE acquisition.

    This is the ``max_burst_frames`` question made a measurement instead of an assertion.
    ``arq.phy.RungLink.max_burst_frames`` returns 1 for every floor-shape rung "because
    its acquisition locates exactly one frame", and that is why the multi-frame burst
    protocol has never been testable on air (rung 3 carries 64 and no coherent rung closes
    at the SNRs a real path offers). But the split-baud payload is a fixed-geometry block:
    once the preamble hands over ``(timing, CFO)``, frame *i* begins at
    ``timing + preamble_samples + i·payload_samples``, with no per-frame re-anchor.

    What that costs is **drift**, and the only thing that accumulates over a key-down is
    the sample-clock offset — hence the ``ppm`` arm. Nothing in ``modem/`` is modified to
    run this: the burst is assembled from the link's own modulator and its own preamble
    tones, exactly as :meth:`SplitBaudLink.transmit` assembles one frame.

    Returns the per-position error flags, so "does frame 8 decode as well as frame 1" is
    answerable rather than averaged away.
    """
    cand, n_frames, snr_db, ppm, seed = job
    link = build(cand)
    fs = FS
    rng = np.random.default_rng(7000 + seed)
    msgs = [rng.integers(0, 2, link.message_bits) for _ in range(n_frames)]
    payload = np.concatenate([link.payload.modulate(m) for m in msgs])
    burst = np.sqrt(2.0) * np.real(np.concatenate([link._pre_tones, payload]))
    tx = np.concatenate([
        np.zeros(int(round(link.cfg.lead_silence_s * fs))), burst,
        np.zeros(int(round(link.cfg.tail_silence_s * fs)))])

    channel = make_profile(PROFILE, fs=fs, snr4k_db=snr_db, seed=100 + seed)
    if ppm:
        channel = compose(channel, lambda b: clock_ppm(b, fs=fs, ppm=ppm))
    rx = channel(tx)

    analytic = _analytic(rx)
    acq = link.acq.acquire(analytic)
    corrected = _derotate_analytic(analytic, acq.cfo_hz, fs)
    noise_var = link._measure_noise(rx, acq.timing)
    start = acq.timing + link.preamble_samples
    nsamp = link.payload_samples
    errs = []
    for i, msg in enumerate(msgs):
        seg = corrected[start + i * nsamp: start + (i + 1) * nsamp]
        if seg.size < nsamp:
            seg = np.concatenate([seg, np.zeros(nsamp - seg.size)])
        errs.append(int(np.any(link.payload.demodulate(seg, noise_var) != msg)))
    return (cand.key, n_frames, snr_db, ppm, tuple(errs),
            int(np.isfinite(acq.metric)))


def leg_burst(cands: list[Cand], n_frames: int, snrs: list[float], ppms: list[float],
              seeds: int, n_jobs: int) -> dict:
    """Per-position FER and key-down geometry for an N-frame burst behind one preamble."""
    jobs = [(c, n_frames, snr, ppm, s)
            for c in cands for snr in snrs for ppm in ppms for s in range(seeds)]
    if n_jobs <= 1:
        res = [_burst_trial(j) for j in jobs]
    else:
        pool = mp.Pool(n_jobs, maxtasksperchild=1)
        try:
            res = pool.map(_burst_trial, jobs, chunksize=2)
        finally:
            pool.terminate()
            pool.join()
    agg: dict[tuple, dict] = {}
    for key, n, snr, ppm, errs, det in res:
        a = agg.setdefault((key, snr, ppm), {"n": 0, "pos": np.zeros(n), "det": 0})
        a["n"] += 1
        a["pos"] += np.asarray(errs, dtype=float)
        a["det"] += det
    rows = []
    for (key, snr, ppm), a in sorted(agg.items()):
        cand = next(c for c in cands if c.key == key)
        link = build(cand)
        airtime = (link.cfg.lead_silence_s + link.cfg.tail_silence_s
                   + link.preamble_samples / FS + n_frames * link.payload_samples / FS)
        per_pos = (a["pos"] / a["n"]).round(4).tolist()
        rows.append({
            "key": key, "n_frames": n_frames, "snr4k_db": snr, "ppm": ppm,
            "seeds": a["n"], "detect": round(a["det"] / a["n"], 3),
            "fer_by_position": per_pos,
            "fer_mean": round(float(np.mean(per_pos)), 4),
            "keydown_s": round(airtime, 2),
            "under_robust_cap": bool(airtime <= MAX_ROBUST_FRAME_AIRTIME_S),
            "delivered_bps_per_keydown": round(n_frames * link.message_bits / airtime, 2),
        })
    return {"profile": PROFILE, "fs": FS, "n_frames": n_frames, "rows": rows}


def leg_bandwidth(cands: list[Cand], min_symbols: int = 40_000) -> list[dict]:
    """−26 dB occupied width off the real generated audio, over ≥40 000 payload symbols.

    Measured from **waveform geometry over tens of thousands of symbols**, never from one
    keyed burst — a single burst includes the preamble and the keying transients and gives
    a PSD too short to resolve, which is how a 2026-09-20 session briefly recorded the
    opposite of the truth. The payload tone stream is generated continuously here; the
    preamble is measured separately because it is a different (lower) baud at m=2.
    """
    out = []
    for c in cands:
        link = build(c)
        rng = np.random.default_rng(11)
        need = int(np.ceil(min_symbols / link.n_symbols))
        payload = np.concatenate([
            link.payload.modulate(rng.integers(0, 2, link.message_bits))
            for _ in range(need)])
        audio = np.sqrt(2.0) * np.real(payload)
        bw = occupied_bandwidth(audio, FS)
        out.append({
            "key": c.key, "payload_m": c.payload_m, "payload_baud": c.payload_baud,
            "symbols": int(need * link.n_symbols),
            "bw26_hz": round(bw["bw26_hz"], 1), "bw99_hz": round(bw["bw99_hz"], 1),
            "bw3_hz": round(bw["bw3_hz"], 1), "papr_db": round(papr_db(audio), 2),
            "top_tone_hz": F0_HZ + TONE_SPACING_HZ * (c.payload_m - 1),
            "under_fcc_2800": bool(bw["bw26_hz"] <= FCC_BW26_LIMIT_HZ),
            "under_coherent_2648": bool(bw["bw26_hz"] <= COHERENT_BW26_HZ),
        })
    return out


def leg_keydown(cands: list[Cand]) -> dict:
    """Airtime against the cap, and delivered bits per key-down against rung 4."""
    r16 = build_rung16()
    base = r16.message_bits / r16.total_airtime_s
    rows = []
    for c in cands:
        link = build(c)
        rows.append({
            "key": c.key, "info_bps": round(link.info_bps, 2),
            "preamble_s": round(link.preamble_samples / FS, 3),
            "payload_s": round(link.payload_samples / FS, 3),
            "airtime_s": round(link.total_airtime_s, 3),
            "under_robust_cap": bool(link.total_airtime_s <= MAX_ROBUST_FRAME_AIRTIME_S),
            "bits_per_keydown": link.message_bits,
            "delivered_bps_per_keydown": round(link.message_bits / link.total_airtime_s, 2),
            "vs_rung16_delivered": round(
                (link.message_bits / link.total_airtime_s) / base, 2),
            "vs_rung16_info_bps": round(link.info_bps / RUNG16_BPS, 2),
        })
    return {"rung16": {"info_bps": round(r16.info_bps, 2),
                       "airtime_s": round(r16.total_airtime_s, 3),
                       "bits_per_keydown": r16.message_bits,
                       "delivered_bps_per_keydown": round(base, 2)},
            "cap_s": MAX_ROBUST_FRAME_AIRTIME_S, "rows": rows}


def leg_paste(cands: list[Cand], floors: dict[str, float] | None = None) -> str:
    """The ready-to-paste ``OperatingPoint`` rows, the way ``run_midladder_rungs.py`` emits.

    NOT applied here: appending to ``DEFAULT_LADDER`` is a separate owner gate (PRD §5), and
    this block is what that gate would be voting on. Two things it cannot do on its own:

    * ``ROBUST_CRAWL_RUNGS`` is keyed by **absolute rung index** and ``rate_idx`` is 5-bit
      append-never-reorder, so a new rung goes at **19**, never inserted before 16 — an
      insertion renumbers the crawl family out from under its own table.
    * :func:`modem.split_baud.rung_config` pins ``conv_code="k9_r13"`` and leaves
      ``payload_m`` at the preamble's ``m``, so integration must teach it to read the code,
      the payload order and the message length from the rung's spec. That is a source change
      in ``modem/``, and it is why this prints rather than edits.
    """
    lines = [
        "    # --- WS-P mid-ladder rung (docs/bench_results/midladder_split_acq_2026-09-22.md).",
        "    # The crawl family's OWN L192 binary preamble (unchanged -- the only component with",
        "    # `real-HF` evidence) in front of an 8-FSK rate-1/3 payload. Appended at 19+: ",
        "    # ROBUST_CRAWL_RUNGS is keyed by absolute index and `rate_idx` is append-only.",
        "    # `fer_key=None`: arq/fer_surface_crawl.py has no row for this waveform, so it is",
        "    # priced on `snr_floor_db` until `run_crawl_fer_surface.py` is re-run WITH it.",
    ]
    for c in cands:
        link = build(c)
        floor = (floors or {}).get(c.key)
        floor_s = f"{floor:.1f}" if floor is not None else "None  # NOT MEASURED"
        lines += [
            f'    OperatingPoint("robust-mid-{link.info_bps:.0f}bps", "robust", '
            f'{link.info_bps:.2f}, {floor_s},',
            '                   frozenset({"slow", "fast"}), '
            f'robust_config=_robust_mid({c.message_len}),',
            f'                   block_bits={c.message_len}, fer_key=None, '
            f'frame_airtime_s={link.total_airtime_s:.3f},',
            f'                   note="split-baud L192 m=2 preamble + {c.conv_code} '
            f'payload_m={c.payload_m} b{c.payload_baud:g} R{c.repeat}; '
            f'{floor_s} dB@4k floor at FER<=0.10 (128 seeds, ccir_moderate, own-acq, '
            f'passband-sim); {link.total_airtime_s:.1f} s key-down; '
            f'{link.message_bits / link.total_airtime_s:.1f} delivered bps/key-down"),',
        ]
    return "\n".join(lines)


def build_rung16() -> SplitBaudLink:
    """The shipped rung-4 link, read from ``ROBUST_CRAWL_RUNGS`` — not restated here."""
    return SplitBaudLink(rung_config(4, message_len=96, fs=FS))


# =========================================================================== #
def parse_cand(spec: str) -> Cand:
    """``k7_r14,80,972,8,1`` -> Cand (code, baud, message_len, payload_m, repeat)."""
    code, baud, k, pm, rep = spec.split(",")
    return Cand(code, float(baud), int(k), int(pm), int(rep))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--leg", default="sweep",
                    choices=("sanity", "sweep", "confirm", "bandwidth", "keydown",
                             "burst", "paste"))
    ap.add_argument("--floor-db", type=float, default=None,
                    help="measured snr_floor_db to stamp into --leg paste")
    ap.add_argument("--burst-frames", type=int, default=4,
                    help="frames behind one preamble for --leg burst")
    ap.add_argument("--ppm", type=float, nargs="+", default=[0.0, 50.0],
                    help="sample-clock offsets priced by --leg burst")
    ap.add_argument("--seeds", type=int, default=32)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--snrs", type=float, nargs="+",
                    default=[-8.0, -10.0, -12.0])
    ap.add_argument("--rate-window", type=float, nargs=2, default=[54.0, 100.0],
                    help="info_bps window the swept family is filtered to")
    ap.add_argument("--cand", action="append", default=None,
                    help="explicit candidate 'code,baud,message_len,payload_m,repeat'")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)

    cands = ([parse_cand(s) for s in args.cand] if args.cand
             else grid(args.rate_window[0], args.rate_window[1]))
    if not cands:
        print("no candidate survives the geometry + rate filter", file=sys.stderr)
        return 2

    if args.leg == "sanity":
        result = leg_sanity(cands, args.seeds, args.jobs)
    elif args.leg == "sweep":
        result = leg_sweep(cands, sorted(args.snrs, reverse=True), args.seeds, args.jobs)
    elif args.leg == "confirm":
        if len(cands) != 1:
            print("--leg confirm takes exactly one --cand", file=sys.stderr)
            return 2
        result = leg_confirm(cands[0], sorted(args.snrs, reverse=True),
                             args.seeds, args.jobs)
    elif args.leg == "paste":
        print(leg_paste(cands, {c.key: args.floor_db for c in cands}
                        if args.floor_db is not None else None))
        return 0
    elif args.leg == "burst":
        result = leg_burst(cands, args.burst_frames, sorted(args.snrs, reverse=True),
                           args.ppm, args.seeds, args.jobs)
    elif args.leg == "bandwidth":
        result = {"rows": leg_bandwidth(cands)}
    else:
        result = leg_keydown(cands)

    text = json.dumps(result, indent=1)
    if args.out:
        args.out.write_text(text)
        print(f"wrote {args.out}")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
