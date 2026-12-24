"""How often is a WRONG Fractor frame accepted as right? Per rung, frame layer and PHY null.

`docs/bench_results/false_accept_2026-09-27.md` (falsifiers F1-F4 there were written before this
ran). Instrument, not design.

The only false-accept guard between a decoder output and ``TurnSession`` is ``Frame.from_bits``:
the version nibble (4 bits), the ``length`` field fitting the block, and CRC-16/CCITT-FALSE. The
robust split-baud receiver returns bits on every window, and the coherent receiver returns its
hard decisions whether or not the LDPC syndrome checked (``RungRx.converged`` is computed and read
by nothing). So every decode attempt that returns bits is one trial of that parser.

A 2^-16 event cannot be counted in the trials a laptop affords, so this measures the FACTORS the
analytic rate is built from, on the receiver's real outputs:

* ``ver4``   -- P(version nibble == 4)                     (uniform: 1/16)
* ``fits``   -- P(length field fits the block)              (uniform: n_L/1024)
* ``syn0_top8`` -- P(top byte of the 9-byte-header CRC syndrome is zero)  (uniform: 1/256)
* ``maxmult``   -- the most any one 16-bit syndrome value recurs (uniform: Poisson)
* ``crc``    -- outputs ``Frame.from_bits`` accepts;  ``wrong_crc`` -- ...that are not what was sent

Legs:
  noise  -- noise-only windows at each geometry's own rate (the idle null), rung 3 on the
            station's exact idle window (5.25 s ceiling, 3 slots, T/2).
  signal -- a real v4 frame at and below the rung's floor, AWGN and ccir_moderate + 8 Hz CFO
            through the 48 kHz card rate, plus a +10 dB AWGN positive control that must decode.

Robust geometries are decoded under all three ``known_bits`` tiers from ONE demodulation
(``receive_soft`` then ``decode_soft`` thrice), so the tiers are paired.
Evidence class: ``sim`` (noise leg, AWGN) and ``passband-sim`` (ccir_moderate through 48 kHz).
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_v] = "1"

import argparse  # noqa: E402
import json  # noqa: E402
import sys  # noqa: E402
from collections import Counter  # noqa: E402
from functools import partial  # noqa: E402
from multiprocessing import get_context  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from arq.frame import Frame, FrameType, _crc16  # noqa: E402

SID = 0x5A
CARD_FS = 48000.0
CFO_HZ = 8.0
TIERS = ("off", "structural", "session")

#: name -> (rung, message_len or None for the DATA block, floor dB@4k, signal frame type)
GEOMS: dict[str, tuple[int, int | None, float, str]] = {
    "r8": (8, None, 0.0, "data"),
    "r16": (16, None, -11.0, "data"),
    "r17": (17, None, -17.0, "data"),
    "r18": (18, None, -20.0, "data"),
    "r19": (19, None, -11.0, "data"),
    "r20": (20, None, -2.0, "data"),
    "r21": (21, None, -7.0, "data"),
    "short19_96": (19, 96, -11.0, "ack"),       # A7 (a) short control, L48
    "ctl18_232": (18, 232, -20.0, "connect"),   # robust CONNECT candidate
}

_LINKS: dict[str, object] = {}


def link_for(name: str):
    got = _LINKS.get(name)
    if got is None:
        from arq.link import AdaptiveLink
        from arq.phy import RungLink
        rung, mlen, _f, _t = GEOMS[name]
        if mlen is None:
            got = RungLink(rung, frac_spaced=(rung == 3))
        else:
            got = AdaptiveLink()._robust_ctl_link(rung, mlen)
        _LINKS[name] = got
    return got


def claim(name: str, tier: str):
    if tier == "off":
        return None
    from arq.known_frame import certain_known_bits
    link = link_for(name)
    return certain_known_bits(link.k, rate_idx=GEOMS[name][0],
                              session_id=SID if tier == "session" else None)


def make_frame(name: str, rng) -> Frame:
    link = link_for(name)
    rung, _m, _f, kind = GEOMS[name]
    if kind == "data":
        n = Frame.max_payload_bytes(link.k)
        return Frame(type=FrameType.DATA, seq=int(rng.integers(0, 256)),
                     ack_seq=int(rng.integers(0, 256)), rate_idx=rung, snr_q=int(rng.integers(0, 256)),
                     session_id=SID, end_of_turn=True, burst_len=1,
                     payload=rng.integers(0, 256, n).astype(np.uint8).tobytes())
    if kind == "ack":
        return Frame(type=FrameType.ACK, ack_seq=int(rng.integers(0, 256)), rate_idx=rung,
                     session_id=SID, end_of_turn=True)
    return Frame(type=FrameType.CONNECT, rate_idx=rung, session_id=SID, end_of_turn=True,
                 payload=rng.integers(0, 256, 18).astype(np.uint8).tobytes())


# --------------------------------------------------------------------------- #
# Classification of one decoder output
# --------------------------------------------------------------------------- #
def new_acc(k: int) -> dict:
    return {"n": 0, "out": 0, "ver4": 0, "fits": 0, "struct": 0, "syn0_top8": 0,
            "synL_top8": 0, "crc": 0, "session": 0, "connect": 0, "wrong": 0, "wrong_crc": 0,
            "converged": 0, "wrong_converged": 0, "correct": 0, "correct_converged": 0,
            "syn0": Counter(), "wrong_synL": Counter(), "errw": [],
            "bitsum": np.zeros(k, dtype=np.int64)}


def classify(acc: dict, bits, sent_bits=None, frame_bits: int | None = None,
             converged: bool | None = None) -> None:
    acc["n"] += 1
    if bits is None:
        return
    b = np.asarray(bits, dtype=np.uint8)
    k = b.size
    acc["out"] += 1
    if converged:
        acc["converged"] += 1
    if sent_bits is None:
        acc["bitsum"] += b
    raw = np.packbits(b[: (k // 8) * 8]).tobytes()
    ver = raw[0] >> 4
    hdr = int.from_bytes(raw[:9], "big")
    length = hdr & 0x3FF
    fits = 9 + length + 2 <= len(raw)
    syn0 = _crc16(raw[:9]) ^ int.from_bytes(raw[9:11], "big")
    acc["syn0"][syn0] += 1
    acc["ver4"] += int(ver == 4)
    acc["fits"] += int(fits)
    acc["struct"] += int(ver == 4 and fits)
    acc["syn0_top8"] += int((syn0 >> 8) == 0)
    synL = None
    if fits:
        synL = _crc16(raw[:9 + length]) ^ int.from_bytes(raw[9 + length:11 + length], "big")
        acc["synL_top8"] += int((synL >> 8) == 0)
    f = Frame.from_bits(b)
    ok = isinstance(f, Frame)
    acc["crc"] += int(ok)
    if ok:
        acc["session"] += int(f.session_id == SID)
        acc["connect"] += int(f.type is FrameType.CONNECT)
    if sent_bits is not None:
        n = int(frame_bits)
        e = b[:n] ^ np.asarray(sent_bits[:n], dtype=np.uint8)
        w = int(e.sum())
        if w == 0:
            acc["correct"] += 1
            acc["correct_converged"] += int(bool(converged))
        else:
            acc["wrong"] += 1
            acc["errw"].append(w)
            acc["wrong_crc"] += int(ok)
            if converged:
                acc["wrong_converged"] += 1
            if synL is not None:
                acc["wrong_synL"][synL] += 1


def merge(a: dict, b: dict) -> dict:
    for key, v in b.items():
        if isinstance(v, Counter):
            a[key].update(v)
        elif key == "errw":
            a[key].extend(v)
        elif key == "bitsum":
            a[key] = a[key] + v
        else:
            a[key] += v
    return a


# --------------------------------------------------------------------------- #
# Workers
# --------------------------------------------------------------------------- #
def _decode(name: str, audio, tiers):
    """-> {tier: (bits or None, converged or None)} for one window at this geometry."""
    link = link_for(name)
    rung = GEOMS[name][0]
    if rung == 3:
        results, _info = link.receive_burst(audio, 1)
        r = results[0]
        return {"off": (r.bits, r.converged)}
    try:
        soft = link.ota.receive_soft(audio)
    except Exception:
        return {t: (None, None) for t in tiers}
    out = {}
    for t in tiers:
        bits, _info = link.ota.decode_soft(soft, known=claim(name, t))
        out[t] = (np.asarray(bits, dtype=int), None)
    return out


def noise_chunk(job) -> tuple[str, dict]:
    name, seed, n = job
    link = link_for(name)
    rng = np.random.default_rng(seed)
    rung = GEOMS[name][0]
    tiers = ("off",) if rung == 3 else TIERS
    accs = {t: new_acc(link.k) for t in tiers}
    if rung == 3:
        # The station's exact idle window: the responder's 5.25 s IDLE ceiling, 3 slots, T/2.
        win = int(5.25 * link.fs)
        for _ in range(n):
            results, _info = link.receive_burst(rng.standard_normal(win), 3)
            for r in results:
                classify(accs["off"], r.bits, converged=r.converged)
        return name, {"noise": accs}
    win = int(round(1.5 * link.ota.total_airtime_s * link.fs))
    for _ in range(n):
        got = _decode(name, rng.standard_normal(win), tiers)
        for t in tiers:
            classify(accs[t], got[t][0])
    return name, {"noise": accs}


def _through_chain(name: str, tx, snr: float, channel: str, rng):
    """Key-down at the link rate -> 48 kHz card -> channel -> window -> noise -> link rate."""
    from arq.phy import resample_rational
    from channel_sim.awgn import add_snr4k_noise
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    link = link_for(name)
    fs = float(link.fs)
    tx48 = tx if fs == CARD_FS else resample_rational(tx, fs, CARD_FS)
    if channel == "ccir_moderate":
        seed = int(rng.integers(0, 2**31 - 1))
        fading = compose(make_profile("ccir_moderate", CARD_FS, snr4k_db=None, seed=seed,
                                      single_shot=True),
                         partial(dial_offset_hz, fs=CARD_FS, offset_hz=CFO_HZ))
        rx = fading(tx48)
    else:
        rx = tx48
    win_n = int(round(1.5 * tx48.size)) + int(1.0 * CARD_FS)
    lo = int(0.5 * CARD_FS)
    off = int(rng.integers(lo, max(lo + 1, win_n - rx.size - lo)))
    window = np.zeros(win_n)
    window[off:off + rx.size] = rx[: win_n - off]
    noisy, _ = add_snr4k_noise(window, float(np.mean(tx48 ** 2)), float(snr), CARD_FS, rng=rng)
    return noisy if fs == CARD_FS else resample_rational(noisy, CARD_FS, fs)


def signal_chunk(job) -> tuple[str, dict]:
    name, channel, snr, seed, n = job
    link = link_for(name)
    rng = np.random.default_rng(seed)
    rung = GEOMS[name][0]
    tiers = ("off",) if rung == 3 else TIERS
    accs = {t: new_acc(link.k) for t in tiers}
    for _ in range(n):
        f = make_frame(name, rng)
        sent = f.to_bits(link.k)
        audio = _through_chain(name, link.transmit_burst([sent]), snr, channel, rng)
        got = _decode(name, audio, tiers)
        for t in tiers:
            classify(accs[t], got[t][0], sent, f.frame_bits, converged=got[t][1])
    return name, {f"{channel}@{snr:+.1f}": accs}


# --------------------------------------------------------------------------- #
def summarise(acc: dict, k: int) -> dict:
    out = acc["out"]
    n_l = k // 8 - 10
    s = {kk: acc[kk] for kk in ("n", "out", "ver4", "fits", "struct", "syn0_top8", "synL_top8",
                                 "crc", "session", "connect", "wrong", "wrong_crc", "converged",
                                 "wrong_converged", "correct", "correct_converged")}
    s["exp_ver4"] = out / 16
    s["exp_fits"] = out * n_l / 1024
    s["exp_struct"] = out * n_l / 1024 / 16
    s["exp_syn0_top8"] = out / 256
    s["syn0_maxmult"] = max(acc["syn0"].values()) if acc["syn0"] else 0
    # Poisson 99.9% bound on the max over 65536 cells: per-cell bound at 1 - 0.001/65536.
    if out:
        from scipy.stats import poisson
        s["syn0_maxmult_bound"] = int(poisson.ppf(1 - 0.001 / 65536, out / 65536))
    wl = sum(acc["wrong_synL"].values())
    s["wrong_synL_n"] = wl
    s["wrong_synL_top8"] = sum(v for syn, v in acc["wrong_synL"].items() if (syn >> 8) == 0)
    s["wrong_synL_maxmult"] = max(acc["wrong_synL"].values()) if wl else 0
    if wl:
        from scipy.stats import poisson
        s["wrong_synL_maxmult_bound"] = int(poisson.ppf(1 - 0.001 / 65536, wl / 65536))
    s["errw_median"] = float(np.median(acc["errw"])) if acc["errw"] else None
    s["errw_le3"] = int(sum(1 for w in acc["errw"] if w <= 3))
    if acc["n"] and out and acc["wrong"] == 0 and acc["correct"] == 0:
        m = np.array(acc["bitsum"], dtype=float) / out
        s["bit_bias_max"] = float(np.max(np.abs(m - 0.5)))
        s["bit_all_zero_frac_proxy"] = float(np.mean(m < 0.05))
    return s


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--noise", type=int, default=5000, help="noise windows per geometry")
    ap.add_argument("--signal", type=int, default=150, help="frames per (geometry, channel, SNR)")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--geoms", default=",".join(GEOMS))
    ap.add_argument("--legs", default="control,noise,signal")
    ap.add_argument("--out", default="results/false_accept_2026-09-27.json")
    args = ap.parse_args(argv)
    geoms = [g for g in args.geoms.split(",") if g]
    legs = set(args.legs.split(","))

    jobs = []
    if "control" in legs:
        for gi, g in enumerate(geoms):
            jobs.append(("sig", (g, "awgn", 10.0, 7_000_000 + gi, 24)))
    if "noise" in legs:
        for gi, g in enumerate(geoms):
            per = 250 if GEOMS[g][0] != 8 else 100
            for j, st in enumerate(range(0, args.noise, per)):
                jobs.append(("noise", (g, 1_000_003 * gi + j, min(per, args.noise - st))))
    if "signal" in legs:
        for gi, g in enumerate(geoms):
            floor = GEOMS[g][2]
            for ci, ch in enumerate(("awgn", "ccir_moderate")):
                for si, off in enumerate((0.0, -6.0)):
                    per = 25
                    for j, st in enumerate(range(0, args.signal, per)):
                        jobs.append(("sig", (g, ch, floor + off,
                                             50_000_000 + 100_000 * gi + 10_000 * ci + 1000 * si + j,
                                             min(per, args.signal - st))))
    total: dict[str, dict[str, dict[str, dict]]] = {}
    ctx = get_context("spawn")
    done = 0
    with ctx.Pool(args.jobs, maxtasksperchild=20) as pool:
        it_n = pool.imap_unordered(noise_chunk, [a for kind, a in jobs if kind == "noise"])
        it_s = pool.imap_unordered(signal_chunk, [a for kind, a in jobs if kind == "sig"])
        for it in (it_s, it_n):
            for name, legd in it:
                for legkey, accs in legd.items():
                    slot = total.setdefault(name, {}).setdefault(legkey, {})
                    for t, acc in accs.items():
                        if t in slot:
                            merge(slot[t], acc)
                        else:
                            slot[t] = acc
                done += 1
                if done % 20 == 0:
                    print(f"  {done}/{len(jobs)} chunks", flush=True)

    summary = {}
    ok = True
    for name, legs_d in total.items():
        k = link_for(name).k
        summary[name] = {}
        for legkey, accs in legs_d.items():
            summary[name][legkey] = {t: summarise(acc, k) for t, acc in accs.items()}
        ctl = legs_d.get("awgn@+10.0", {}).get("off")
        if ctl is not None and ctl["correct"] < 0.9 * ctl["n"]:
            print(f"HARNESS FAILED ITS KNOWN-GOOD CHECK on {name}: {ctl['correct']}/{ctl['n']}")
            ok = False
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(summary, indent=1, sort_keys=True))
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
