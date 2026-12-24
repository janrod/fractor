#!/usr/bin/env python3
"""P7 on the crawl workhorse: what the receiver's CERTAIN knowledge buys on rung 4 through the
station chain, and what forcing CRC-covered bits costs in false decodes.

The question
------------
``docs/bench_results/known_bits_2026-09-23.md`` measured a-priori decoding at 0.02 dB on the
972-bit mid-ladder block and **0.83 dB on rung 4** (k = 96) with the WHOLE 72-bit header
known — a genie: the receiver does not know ``seq``, ``ack_seq``, ``type``, the flags or the
peer's SNR report before it decodes. It also never measured the false-decode risk, which is
the reason the lever was parked. This harness answers both on the tier the deployable can
actually claim (``arq/known_frame.py``): ``structural`` (version + the zero top bits of
``length`` and ``burst_len`` + ``rate_idx``, which `AdaptiveLink.transmit` stamps with the
rung keyed — 22 bits, true of every frame keyed on the link) and ``session`` (+ ``session_id``,
30 bits, true once a session exists). The genie header stays as the upper bound, and
``session_norung`` (25 bits) is the placement control: the same claim without `rate_idx`,
whose five bits sit in the middle of the block where the others leave a 40-bit gap.

The chain (``scripts/run_short_frame_chain.py``'s, reused so the numbers are comparable):
``RungLink`` with its own keying bracket -> 4 kHz -> 48 kHz (the sound card's rate) ->
``ccir_moderate`` + an 8 Hz dial offset -> a listen window 3x the key-down with the frame at
a uniform random offset -> noise referenced to the FRAME's power (not the window's) ->
48 kHz -> 4 kHz through the station's own resampler -> ``SplitBaudLink.receive_soft``
(acquire + demodulate ONCE) -> ``decode_soft`` under EVERY arm. The arms are therefore
exactly paired — same frame, same fade, same acquisition, same LLRs, only the claim differs
— and a frame is real: a v4 ``Frame`` with random header fields and payload, so the claim is
made about bits the emitter actually packed.

Three outcomes per (trial, arm): **exact** (decoded bits == sent bits), **false** (CRC-valid
frame that is NOT the sent one — the thing a claim can manufacture), or a miss.

FALSIFIERS, written before the sweep
------------------------------------
F0 (harness): rung 4 with the claim OFF must reproduce its published `moderate` row
    (`arq/fer_surface_crawl.py`: FER 0.0225 / 0.1425 / 0.51 at -11 / -13 / -15 dB@4k, 400
    frames) — Fisher exact p >= 0.01 at each of the three points, or ABORT: a harness that
    cannot decode a known-good input proves nothing.
F1 (the switch): the ``session`` tier is worth >= 0.5 dB at rung 4's FER-0.10 crossing, or
    it is not worth a switch. (The genie header reproduces ~0.8 dB or the chain is not the
    2026-09-23 measurement.)
F2 (noise): with the claim ON, the CRC-valid rate on noise-only windows is not significantly
    above the analytic 2 x 2^-16 per decode (two CRC positions, `length` 0 or 1) — at the
    99.9% Poisson tail — and the claim-OFF rate is consistent with 2^-29. A decoder that
    manufactured valid frames would fail this.
F3 (session id): with the claim ON, decoys carrying a FOREIGN session id produce session
    hits at no more than the noise rate (they are noise to a decoder forced onto our id), and
    with the claim OFF they produce ZERO session hits at the measured scale.
F4 (control): rung 7 (k = 972, 24 claimed bits, 2.5%) moves < 0.2 dB — the placement finding
    of 2026-09-23 must reproduce, or the mechanism is doing something other than claimed.

Evidence class: ``passband-sim`` for ``gain`` and ``risk``; ``sim`` for ``risk_deep``
(code-level Gaussian LLRs, no waveform — the order of trials a 2^-16 event needs).

    python scripts/run_known_bits_rung16.py gain --trials 256 --jobs 3
    python scripts/run_known_bits_rung16.py risk --noise 10000 --frames 1000 --jobs 3
    python scripts/run_known_bits_rung16.py risk_deep --trials 400000 --jobs 3
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import dataclasses  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from functools import partial  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

from arq.frame import Frame, FrameType  # noqa: E402
from arq.known_frame import (certain_known_bits, crc_margin_bits,  # noqa: E402
                             known_header_bits)
from fec.known_bits import KnownBits  # noqa: E402

CARD_FS = 48000.0      # the sound card's one rate; the robust family runs at 4000
CFO_HZ = 8.0           # scripts/run_crawl_fer_surface.py's own dial offset
WINDOW_X = 3.0         # listen window as a multiple of the frame's key-down
GUARD_S = 0.5          # the frame never starts or ends flush against the window edge
PROFILE = "ccir_moderate"
SID = 0x5A             # "our" session id
GATE_FER = 0.10        # the ladder's floor criterion

#: SNR grids per rung: the floor region of each (published `moderate` crossings: 4 at
#: -12, 5 at -17.5, 6 at -20.5, 7 at -11).
GRIDS: dict[int, tuple[float, ...]] = {
    4: (-9.0, -10.0, -11.0, -12.0, -13.0, -14.0, -15.0),
    5: (-15.0, -16.0, -17.0, -18.0, -19.0, -20.0),
    6: (-18.0, -19.0, -20.0, -21.0, -22.0, -23.0),
    7: (-9.0, -10.0, -11.0, -12.0, -13.0),
}
#: F0's published points (rung 4, `moderate`, 400 frames each): SNR -> failed frames.
PUBLISHED_R16 = {-11.0: 9, -13.0: 57, -15.0: 204}
PUBLISHED_N = 400

ARMS = ("off", "structural", "session", "session_norung", "genie_header")
RISK_ARMS = ("off", "structural", "session")


# --------------------------------------------------------------------------- #
# Frames and claims
# --------------------------------------------------------------------------- #
def make_frame(k: int, rung: int, rng: np.random.Generator, session_id: int = SID,
               ftype: FrameType = FrameType.DATA) -> Frame:
    """A realistic frame for a ``k``-bit block: random header fields the receiver does NOT
    know (seq, ack_seq, the peer's reports, the flags), a full payload, our session id,
    the rung stamped as the session's operating point, ``burst_len`` 1 (a robust key-down).

    Since frame v7 a full-layout DATA frame does not fit the 96-bit block (88 + 16 bits): what flies
    there in the full layout is lean control, so a DATA request on that block builds an ACK."""
    if ftype is FrameType.DATA and Frame.max_payload_bytes(k) == 0:
        ftype = FrameType.ACK
    n_pay = Frame.max_payload_bytes(k)
    return Frame(
        type=ftype, seq=int(rng.integers(0, 256)), ack_seq=int(rng.integers(0, 256)),
        rate_idx=int(rung), snr_q=int(rng.integers(-63, 64)) & 0xFF, cmd_rung=int(rng.integers(0, 16)),
        session_id=int(session_id) & 0xFF,
        more_fragments=bool(rng.integers(0, 2)), compressed=bool(rng.integers(0, 2)),
        end_of_turn=bool(rng.integers(0, 2)), more_queued=bool(rng.integers(0, 2)),
        stream_complete=bool(rng.integers(0, 2)), burst_len=1,
        payload=rng.integers(0, 256, n_pay).astype(np.uint8).tobytes())


def claim_for(arm: str, k: int, frame: Frame | None, rung: int = 4) -> KnownBits | None:
    """The claim each arm hands the decoder. Only ``genie_header`` reads the frame (the upper
    bound); the deployable's tiers read nothing but the block size, the rung the link decodes
    on, and the session id."""
    if arm == "off":
        return None
    if arm == "structural":
        return certain_known_bits(k, rate_idx=rung, session_id=None)
    if arm == "session":
        return certain_known_bits(k, rate_idx=rung, session_id=SID)
    if arm == "session_norung":
        # The placement control: the same claim WITHOUT `rate_idx`, whose five bits sit in the
        # 40-bit gap the other fields leave and were first (wrongly) excluded as uncertain.
        return certain_known_bits(k, rate_idx=None, session_id=SID)
    if arm == "genie_header":
        return known_header_bits(frame, k, "header")
    raise ValueError(arm)


def classify(bits: np.ndarray, sent: np.ndarray, session_id: int = SID) -> str:
    """'exact' | 'false' (CRC-valid, not the sent frame) | 'miss'."""
    if np.array_equal(bits, sent):
        return "exact"
    f = Frame.from_bits(bits)
    if isinstance(f, Frame):
        return "false_hit" if f.session_id == session_id else "false_foreign"
    return "miss"


# --------------------------------------------------------------------------- #
# The chain (run_short_frame_chain.py's), demodulated once
# --------------------------------------------------------------------------- #
_LINKS: dict[int, object] = {}


def _link(rung: int):
    from arq.phy import RungLink
    got = _LINKS.get(rung)
    if got is None:
        got = _LINKS[rung] = RungLink(rung)
    return got


def chain_soft(rung: int, tx4: np.ndarray, snr: float, rng: np.random.Generator):
    """Key-down at 4 kHz -> the station chain -> ``SplitBaudSoft`` (LLRs + sync) at 4 kHz."""
    from arq.phy import resample_rational
    from channel_sim.awgn import add_snr4k_noise
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    link = _link(rung)
    tx48 = resample_rational(tx4, float(link.fs), CARD_FS)
    seed = int(rng.integers(0, 2**31 - 1))
    fading = compose(make_profile(PROFILE, CARD_FS, snr4k_db=None, seed=seed, single_shot=True),
                     partial(dial_offset_hz, fs=CARD_FS, offset_hz=CFO_HZ))
    faded = fading(tx48)
    win_n = int(round(WINDOW_X * tx48.size))
    lo = int(GUARD_S * CARD_FS)
    hi = max(lo + 1, win_n - faded.size - lo)
    off = int(rng.integers(lo, hi))
    window = np.zeros(win_n)
    window[off:off + faded.size] = faded
    frame_power = float(np.mean(tx48 ** 2))
    noisy, _ = add_snr4k_noise(window, frame_power, float(snr), CARD_FS, rng=rng)
    cap4 = resample_rational(noisy, CARD_FS, float(link.fs))
    return link.ota.receive_soft(cap4)


def gain_trial(job: tuple[int, float, int]) -> tuple[int, float, int, dict[str, str]]:
    rung, snr, i = job
    link = _link(rung)
    rng = np.random.default_rng(90_000 + 100_003 * rung + 1_009 * i + int(round(snr * 10)))
    frame = make_frame(link.k, rung, rng)
    sent = frame.to_bits(link.k)
    soft = chain_soft(rung, link.transmit_burst([sent]), snr, rng)
    out = {}
    for arm in ARMS:
        bits, _info = link.ota.decode_soft(soft, known=claim_for(arm, link.k, frame, rung))
        out[arm] = classify(np.asarray(bits, dtype=int), sent)
    return rung, snr, i, out


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #
def crossing_db(fer_by_snr: dict[float, float], target: float = GATE_FER) -> float:
    """SNR at which FER crosses ``target``, log-linear between grid points; NaN if unbracketed."""
    pts = sorted(fer_by_snr.items(), reverse=True)  # high SNR first (low FER first)
    for (s_hi, f_hi), (s_lo, f_lo) in zip(pts, pts[1:]):
        if f_hi <= target <= f_lo:
            if f_lo == f_hi:
                return s_hi
            a, b = math.log(max(f_hi, 1e-4)), math.log(max(f_lo, 1e-4))
            t = (math.log(target) - a) / (b - a)
            return s_hi + t * (s_lo - s_hi)
    return float("nan")


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p for discordant counts ``b`` (control only) / ``c`` (arm only)."""
    n = b + c
    if n == 0:
        return 1.0
    from scipy.stats import binom
    k = min(b, c)
    return float(min(1.0, 2.0 * binom.cdf(k, n, 0.5)))


def fisher_p(a_fail: int, a_n: int, b_fail: int, b_n: int) -> float:
    from scipy.stats import fisher_exact
    return float(fisher_exact([[a_fail, a_n - a_fail], [b_fail, b_n - b_fail]])[1])


def poisson_upper_bound(mean: float, tail: float = 1e-3) -> int:
    """Smallest ``n`` with ``P(X >= n+1) <= tail`` for ``X ~ Poisson(mean)`` — the count at
    which an observation would falsify the rate at that tail."""
    from scipy.stats import poisson
    return int(poisson.ppf(1.0 - tail, mean))


def run_pool(jobs, fn, n_jobs: int, chunksize: int = 1):
    ctx = get_context("fork")
    if n_jobs <= 1:
        for j in jobs:
            yield fn(j)
        return
    with ctx.Pool(n_jobs, maxtasksperchild=64) as pool:
        for r in pool.imap_unordered(fn, jobs, chunksize=chunksize):
            yield r


# --------------------------------------------------------------------------- #
# Leg: gain
# --------------------------------------------------------------------------- #
def leg_gain(rungs: list[int], trials: int, n_jobs: int, grids=None) -> dict:
    grids = grids or GRIDS
    jobs = [(r, s, i) for r in rungs for s in grids[r] for i in range(trials)]
    t0 = time.time()
    tally: dict[tuple[int, float], dict[str, dict[str, int]]] = {}
    pairs: dict[tuple[int, float], dict[str, list[int]]] = {}
    done = 0
    for rung, snr, _i, out in run_pool(jobs, gain_trial, n_jobs):
        cell = tally.setdefault((rung, snr), {a: {"exact": 0, "false_hit": 0,
                                                  "false_foreign": 0, "miss": 0} for a in ARMS})
        pr = pairs.setdefault((rung, snr), {a: [0, 0] for a in ARMS})
        for arm in ARMS:
            cell[arm][out[arm]] += 1
            if arm != "off":
                off_ok, arm_ok = out["off"] == "exact", out[arm] == "exact"
                pr[arm][0] += int(off_ok and not arm_ok)
                pr[arm][1] += int(arm_ok and not off_ok)
        done += 1
        if done % 200 == 0:
            print(f"  {done}/{len(jobs)} trials, {time.time() - t0:.0f} s", flush=True)
    result = {"evidence_class": "passband-sim", "profile": PROFILE, "cfo_hz": CFO_HZ,
              "window_x": WINDOW_X, "trials": trials, "arms": list(ARMS),
              "elapsed_s": time.time() - t0, "rungs": {}}
    for rung in rungs:
        rr = {"grid": list(grids[rung]), "cells": {}, "crossing_db": {}, "gain_db": {},
              "pooled_discordant": {}, "pooled_p": {}, "false_hits": {}}
        fer = {a: {} for a in ARMS}
        for snr in grids[rung]:
            cell = tally[(rung, snr)]
            pr = pairs[(rung, snr)]
            rr["cells"][str(snr)] = {a: dict(cell[a], discordant=pr[a],
                                             p=mcnemar_exact(*pr[a])) for a in ARMS}
            for a in ARMS:
                fer[a][snr] = 1.0 - cell[a]["exact"] / trials
        for a in ARMS:
            rr["crossing_db"][a] = crossing_db(fer[a])
            rr["gain_db"][a] = rr["crossing_db"]["off"] - rr["crossing_db"][a]
            b = sum(pairs[(rung, s)][a][0] for s in grids[rung])
            c = sum(pairs[(rung, s)][a][1] for s in grids[rung])
            rr["pooled_discordant"][a] = [b, c]
            rr["pooled_p"][a] = mcnemar_exact(b, c)
            rr["false_hits"][a] = sum(tally[(rung, s)][a]["false_hit"] for s in grids[rung])
        result["rungs"][str(rung)] = rr
    if 4 in rungs:
        f0 = {}
        for snr, pub_fail in PUBLISHED_R16.items():
            if snr in grids[4]:
                fail = trials - tally[(4, snr)]["off"]["exact"]
                f0[str(snr)] = {"chain_fail": fail, "chain_n": trials, "published_fail": pub_fail,
                                "published_n": PUBLISHED_N,
                                "p": fisher_p(fail, trials, pub_fail, PUBLISHED_N)}
        result["F0"] = f0
        result["F0_fired"] = any(v["p"] < 0.01 for v in f0.values())
    return result


def print_gain(res: dict) -> None:
    print(f"\npassband-sim, {res['profile']} + {res['cfo_hz']:g} Hz, window {res['window_x']:g}x, "
          f"{res['trials']} paired trials per cell, arms: {', '.join(res['arms'])}")
    for rung, rr in res["rungs"].items():
        print(f"\nrung {rung}: exact/{res['trials']} per arm (fN = CRC-valid WRONG frames with our id)")
        head = f"{'SNR@4k':>7}" + "".join(f"{a:>22}" for a in res["arms"])
        print(head)
        for snr in rr["grid"]:
            cell = rr["cells"][str(snr)]
            row = f"{snr:>+7.0f}"
            for a in res["arms"]:
                c = cell[a]
                extra = f" f{c['false_hit']}" if c["false_hit"] else ""
                disc = "" if a == "off" else f" ({c['discordant'][0]}:{c['discordant'][1]})"
                row += f"{c['exact']:>10}{extra:<4}{disc:>8}"
            print(row)
        print(f"{'FER0.10':>7}" + "".join(f"{rr['crossing_db'][a]:>+22.2f}" for a in res["arms"]))
        print(f"{'gain':>7}" + "".join(f"{rr['gain_db'][a]:>+22.2f}" for a in res["arms"]))
        print(f"{'pooled':>7}" + "".join(
            f"{rr['pooled_discordant'][a][0]}:{rr['pooled_discordant'][a][1]} p={rr['pooled_p'][a]:.3g}"
            .rjust(22) for a in res["arms"]))
    if "F0" in res:
        print("\nF0 -- rung 4, claim OFF, against the published `moderate` row (Fisher exact):")
        for snr, v in res["F0"].items():
            print(f"  {float(snr):+.0f} dB  chain {v['chain_fail']}/{v['chain_n']} failed   "
                  f"published {v['published_fail']}/{v['published_n']}   p={v['p']:.3f}")
        print("  F0 " + ("FIRED -- harness not validated" if res["F0_fired"] else "holds"))


# --------------------------------------------------------------------------- #
# Leg: risk -- noise windows and decoys through the rung-4 receiver
# --------------------------------------------------------------------------- #
DECOY_SNRS = (-14.0, -11.0, -8.0, -4.0, 0.0, 10.0)


def _decoy_audio(kind: str, rng: np.random.Generator):
    """(4 kHz audio, is_noise) for one window of decoy class ``kind``."""
    link16 = _link(4)
    if kind == "noise":
        n = int((link16.frame_airtime_s + 2.0) * 4000)
        return rng.standard_normal(n), True
    if kind == "r4_own":
        f = make_frame(link16.k, 4, rng, session_id=SID)
        return link16.transmit_burst([f.to_bits(link16.k)]), False
    if kind == "r4_foreign":
        sid = int(rng.integers(0, 256))
        while sid == SID:
            sid = int(rng.integers(0, 256))
        f = make_frame(link16.k, 4, rng, session_id=sid)
        return link16.transmit_burst([f.to_bits(link16.k)]), False
    if kind in ("r5_data", "r6_data", "r7_data"):
        rung = int(kind.split("_")[0][1:])
        link = _link(rung)
        f = make_frame(link.k, rung, rng, session_id=int(rng.integers(0, 256)))
        return link.transmit_burst([f.to_bits(link.k)]), False
    raise ValueError(kind)


def risk_chunk(job: tuple[str, int, int]) -> tuple[str, dict[str, list[int]], int]:
    from channel_sim.awgn import add_snr4k_noise
    kind, seed, n = job
    link16 = _link(4)
    rng = np.random.default_rng(seed)
    counts = {a: [0, 0] for a in RISK_ARMS}   # [crc_valid, session_hit]
    for i in range(n):
        audio, is_noise = _decoy_audio(kind, rng)
        if not is_noise:
            snr = 10.0 if kind == "r4_own" else DECOY_SNRS[i % len(DECOY_SNRS)]
            pad = np.zeros(int(1.0 * 4000))
            x = np.concatenate([pad, audio, pad])
            audio, _ = add_snr4k_noise(x, float(np.mean(audio ** 2)), snr, 4000.0, rng=rng)
        soft = link16.ota.receive_soft(audio)
        for arm in RISK_ARMS:
            bits, _ = link16.ota.decode_soft(soft, known=claim_for(arm, link16.k, None, 4))
            f = Frame.from_bits(np.asarray(bits, dtype=int))
            if isinstance(f, Frame):
                counts[arm][0] += 1
                counts[arm][1] += int(f.session_id == SID)
    return kind, counts, n


def leg_risk(n_noise: int, n_frames: int, n_jobs: int) -> dict:
    classes = [("r4_own", max(24, n_frames // 10)), ("noise", n_noise),
               ("r4_foreign", n_frames), ("r5_data", n_frames), ("r6_data", n_frames),
               ("r7_data", n_frames)]
    jobs = []
    for ci, (kind, n) in enumerate(classes):
        per = max(1, n // (4 * max(1, n_jobs)))
        for j, start in enumerate(range(0, n, per)):
            jobs.append((kind, 7_000_003 * ci + 13 * j + 1, min(per, n - start)))
    t0 = time.time()
    tot: dict[str, dict] = {}
    for kind, counts, n in run_pool(jobs, risk_chunk, n_jobs):
        t = tot.setdefault(kind, {"n": 0, **{a: [0, 0] for a in RISK_ARMS}})
        t["n"] += n
        for a in RISK_ARMS:
            t[a][0] += counts[a][0]
            t[a][1] += counts[a][1]
    margin = {a: crc_margin_bits(96, session_id_claimed=(a == "session"))["on" if a != "off" else "off"]
              for a in RISK_ARMS}
    res = {"evidence_class": "passband-sim", "decoy_snrs_db": list(DECOY_SNRS),
           "classes": tot, "elapsed_s": time.time() - t0, "analytic_per_decode": margin,
           "F2": {}, "F3": {}}
    own = tot["r4_own"]
    res["positive_control_ok"] = own["off"][1] >= 0.9 * own["n"]
    for a in RISK_ARMS:
        n = tot["noise"]["n"]
        # Two CRC positions on a 96-bit block (length 0 or 1) -> 2 x the per-decode rate.
        mean = n * 2.0 * margin[a]["p_crc_valid"]
        bound = poisson_upper_bound(mean)
        res["F2"][a] = {"windows": n, "crc_valid": tot["noise"][a][0],
                        "session_hit": tot["noise"][a][1], "analytic_mean": mean,
                        "bound_99.9": bound, "fired": tot["noise"][a][0] > bound}
        fo = tot["r4_foreign"]
        noise_rate = tot["noise"][a][1] / max(1, n)
        res["F3"][a] = {"windows": fo["n"], "crc_valid": fo[a][0], "session_hit": fo[a][1],
                        "noise_session_rate": noise_rate,
                        "bound_99.9": poisson_upper_bound(max(fo["n"] * 2.0 * margin[a]["p_session_hit"],
                                                              fo["n"] * noise_rate)),
                        "fired": fo[a][1] > poisson_upper_bound(
                            max(fo["n"] * 2.0 * margin[a]["p_session_hit"], fo["n"] * noise_rate))}
    return res


def print_risk(res: dict) -> None:
    print(f"\npassband-sim: rung-4 receiver, decoys at {res['decoy_snrs_db']} dB@4k (AWGN), "
          f"{res['elapsed_s']:.0f} s")
    print(f"{'class':<12}{'windows':>8}" + "".join(f"{a + ' crc/hit':>22}" for a in RISK_ARMS))
    for kind, t in res["classes"].items():
        print(f"{kind:<12}{t['n']:>8}" + "".join(f"{t[a][0]:>15}/{t[a][1]:<6}" for a in RISK_ARMS))
    print("positive control (own frames at +10 dB, claim off): "
          + ("OK" if res["positive_control_ok"] else "FAILED -- harness invalid"))
    print("\nF2 -- noise windows against the analytic rate (2 x 2^-parser_bits per decode):")
    for a, v in res["F2"].items():
        print(f"  {a:<12} crc_valid {v['crc_valid']} (session hits {v['session_hit']}) over "
              f"{v['windows']}   expected {v['analytic_mean']:.3f}   99.9% bound {v['bound_99.9']}"
              f"   {'FIRED' if v['fired'] else 'holds'}")
    print("F3 -- foreign-session decoys:")
    for a, v in res["F3"].items():
        print(f"  {a:<12} crc_valid {v['crc_valid']}, session hits {v['session_hit']} over "
              f"{v['windows']}   bound {v['bound_99.9']}   {'FIRED' if v['fired'] else 'holds'}")


# --------------------------------------------------------------------------- #
# Leg: risk_deep -- code-level, the order of trials a 2^-16 event needs
# --------------------------------------------------------------------------- #
def deep_chunk(job: tuple[int, int]) -> dict[str, list[int]]:
    from fec.convolutional import ConvCode
    seed, n = job
    code = ConvCode.named("k9_r13")
    k = 96
    claims = {a: claim_for(a, k, None, 4) for a in RISK_ARMS}
    rng = np.random.default_rng(seed)
    counts = {a: [0, 0] for a in RISK_ARMS}
    n_llr = code.encoded_len(k)
    for _ in range(n):
        llr = rng.standard_normal(n_llr)
        for a in RISK_ARMS:
            f = Frame.from_bits(code.decode_soft(llr, known=claims[a]))
            if isinstance(f, Frame):
                counts[a][0] += 1
                counts[a][1] += int(f.session_id == SID)
    return counts


def leg_risk_deep(trials: int, n_jobs: int) -> dict:
    per = max(1, trials // (8 * max(1, n_jobs)))
    jobs = [(31_000 + j, min(per, trials - s)) for j, s in enumerate(range(0, trials, per))]
    t0 = time.time()
    tot = {a: [0, 0] for a in RISK_ARMS}
    for counts in run_pool(jobs, deep_chunk, n_jobs):
        for a in RISK_ARMS:
            tot[a][0] += counts[a][0]
            tot[a][1] += counts[a][1]
    res = {"evidence_class": "sim", "trials": trials, "elapsed_s": time.time() - t0, "arms": {}}
    for a in RISK_ARMS:
        m = crc_margin_bits(96, session_id_claimed=(a == "session"))["on" if a != "off" else "off"]
        mean_crc = trials * 2.0 * m["p_crc_valid"]
        mean_hit = trials * 2.0 * m["p_session_hit"]
        res["arms"][a] = {"crc_valid": tot[a][0], "session_hit": tot[a][1],
                          "expected_crc": mean_crc, "expected_hit": mean_hit,
                          "bound_crc_99.9": poisson_upper_bound(mean_crc),
                          "fired": tot[a][0] > poisson_upper_bound(mean_crc)}
    return res


def print_deep(res: dict) -> None:
    print(f"\nsim: {res['trials']} Gaussian-LLR decodes of the 96-bit k9_r13 block per arm, "
          f"{res['elapsed_s']:.0f} s")
    for a, v in res["arms"].items():
        print(f"  {a:<12} crc_valid {v['crc_valid']:>4} (expected {v['expected_crc']:.2f}, 99.9% bound "
              f"{v['bound_crc_99.9']})   session hits {v['session_hit']:>4} (expected "
              f"{v['expected_hit']:.3f})   {'FIRED' if v['fired'] else 'holds'}")


# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("leg", choices=("gain", "risk", "risk_deep"))
    ap.add_argument("--rungs", type=int, nargs="+", default=[4, 5, 6, 7])
    ap.add_argument("--trials", type=int, default=256)
    ap.add_argument("--noise", type=int, default=10000)
    ap.add_argument("--frames", type=int, default=1000)
    ap.add_argument("--jobs", type=int, default=3, help="worker processes (3: the machine is shared)")
    ap.add_argument("--out", default=str(_REPO / "results" / "known_bits_rung16_2026-09-27.json"))
    args = ap.parse_args(argv)
    if args.leg == "gain":
        res = leg_gain(args.rungs, args.trials, args.jobs)
        print_gain(res)
    elif args.leg == "risk":
        res = leg_risk(args.noise, args.frames, args.jobs)
        print_risk(res)
    else:
        res = leg_risk_deep(args.trials, args.jobs)
        print_deep(res)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    have = json.loads(out.read_text()) if out.exists() else {}
    have[args.leg] = res
    out.write_text(json.dumps(have, indent=1, default=float))
    print(f"\nwrote {out}")
    if args.leg == "gain" and res.get("F0_fired"):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
