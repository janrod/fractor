#!/usr/bin/env python3
"""P7 on real audio: does the known-bits prior recover crawl frames the shipped receiver misses?

Question (P7, ``docs/bench_results/known_bits_rung16_2026-09-27.md`` §Gate recommendation: "an
on-air A/B -- decode the same captures with ``--known-bits structural`` -- receiver-only, so the
existing recordings serve"). Every rung 4/5/18 block in the keyed-sounding corpus is re-decoded
with the claim off and on, paired per frame slot, from ONE demodulation per window
(``SplitBaudLink.receive_soft`` then ``decode_soft`` per arm), exactly as the 2026-09-27 harness
pairs its arms in ``passband-sim``.

**Why the claim is EMULATED, and why that is information-equivalent.** The sounding harness keys
a seeded uniformly random ``k``-bit payload (``run_active_sounding.frame_bits``), not a v4
``Frame``: there is no version nibble, no ``length``, no ``rate_idx`` in it. Handing the decoder
the deployable's constants (version 4, zero length/burst_len top bits, the rung) would force 22
bits that are WRONG for this payload, and a correct decode would become impossible. So the
``structural`` arm here claims the transmitted bits at the SAME 22 positions the deployable's
``certain_known_bits(96, rate_idx=r)`` claims, and ``session`` at the same 30. What a hard claim
is worth depends on how many bits are known and WHERE they sit in the trellis
(``known_bits_2026-09-23.md``: placement dominates count), not on their values -- the code is
linear, so every codeword sees the same distance structure. The one way real audio could break
that (a tone the band's QRM happens to sit on) is a codeword-dependent effect this emulation
inherits in the same proportion as the deployed claim would.

**Arms, per frame slot** (a slot is one transmitted frame; it counts as received if ANY of the
shipped decoder's windows -- per-repeat margins 0.5/1.0/2.0 s, plus the whole-block single
acquisition -- returns bits EQUAL to what was keyed; ``scripts/decode_sounding_session.py``):

* ``off``        -- the shipped decode, bit-for-bit (``decode_soft(known=None)``).
* ``structural`` -- the 22 structural positions, transmitted values, hard.
* ``session``    -- the 30 session-tier positions. In a one-way sounding there is no session and
                    so no session id to know; this arm answers "what would 8 more bits placed
                    there buy", and is labelled as an emulation, never as the deployable.

**False-accept legs** (a scored "win" is bit-exact by construction, so the risk has to be probed
where it can actually occur):

* ``wrong``   -- every signal window decoded under the structural claim built from a payload that
                 was NEVER keyed (``frame_bits(rung, k, 1000 + j)``). A decode equal to that
                 payload is the scorer being talked into a frame by the claim: a false accept.
* ``deployed``-- every signal window decoded under the deployable's own CONSTANT claims
                 (``certain_known_bits``). The sounding payload is not a v4 frame, so any
                 CRC-valid output is a false accept of a real-audio non-frame burst.
* ``noise``   -- windows cut from UNKEYED stretches of the same captures (every keyed interval
                 of every manifest in the corpus excluded with a guard), decoded under off and
                 the deployed constant claims: structure-gate rate, CRC-valid count, and an
                 exact-match search against every payload the corpus ever keyed on that rung.

Evidence class: ``real-HF`` (KiwiSDR captures of real ionospheric paths, and band noise from the
same captures). Output: ``results/known_bits_real_captures_2026-09-28.json`` (gitignored).

Usage::

    python scripts/run_known_bits_real_captures.py --jobs 3
    python scripts/run_known_bits_real_captures.py --sessions 20260923T114847Z --jobs 1
"""
from __future__ import annotations

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    __import__("os").environ[_v] = "1"

import argparse
import datetime as dt
import json
import math
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from active_sounding_plan import link_for  # noqa: E402
from decode_sounding_session import (  # noqa: E402
    GUARD_S, block_audio, capture_for, recording_start, rung_key,
)
from extract_sounding_channel import (  # noqa: E402
    WORK_FS, recording_to_audio, resample_to_work_rate, waveform_carrier_hz,
)
from fec.known_bits import KnownBits  # noqa: E402
from radio.sdr_rx import read_iq_wav  # noqa: E402
import run_active_sounding as ras  # noqa: E402

from arq.frame import Frame  # noqa: E402
from arq.known_frame import FIELD_BITS, certain_known_bits  # noqa: E402

DEFAULT_CORPUS = Path("/Users/user/Dev/fractor/results/active_sounding")
OUT = _REPO / "results" / "known_bits_real_captures_2026-09-28.json"

#: The robust crawl rungs and their flown preamble variants (same k=96 block and code).
CRAWL = {4, 5, 6}
#: The deployable's session-tier claim needs SOME id for the deployed-constant legs; any value
#: serves (the position set is what matters, and no sounding payload is a v4 frame).
DEPLOYED_SID = 0xA5
#: Seconds kept clear of every keyed interval when cutting noise-only windows. Covers the PTT
#: ramp, the CW-ID tail and the second-quantised recording start (`GUARD_S` is 6 s for the
#: same reason).
NOISE_GUARD_S = 10.0
#: Noise windows per (receiver, rung), cut at half-window stride from the unkeyed stretches.
NOISE_MAX_WINDOWS = 40
#: Seed-index offset for the never-keyed payloads of the ``wrong`` leg. The corpus keys at most
#: a few dozen repeats per block, so 1000+ is never transmitted.
WRONG_OFFSET = 1000


def base_rung(key) -> int | None:
    """16, 17, 18 for a crawl rung or its ``<rung>-L<n>`` preamble variant; else None."""
    if isinstance(key, int):
        return key if key in CRAWL else None
    if isinstance(key, str) and "-L" in key:
        r, _, rest = key.partition("-L")
        if r.isdigit() and int(r) in CRAWL and "-k" not in rest:
            return int(r)
    return None


def _utc(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s)


def keyed_intervals(corpus: Path) -> list[tuple[dt.datetime, dt.datetime]]:
    """Every interval any manifest in the corpus keyed the transmitter: data blocks and IDs."""
    out = []
    for m in sorted(corpus.glob("*/manifest.json")):
        man = json.loads(m.read_text())
        for b in man.get("blocks", []):
            if not b.get("utc_key_on"):
                continue
            a = _utc(b["utc_key_on"])
            e = _utc(b["utc_key_off"]) if b.get("utc_key_off") else \
                a + dt.timedelta(seconds=float(b.get("airtime_s") or 0.0))
            out.append((a, e))
        for k in (man.get("station_id") or {}).get("keyed", []):
            if k.get("utc_key_on"):
                a = _utc(k["utc_key_on"])
                e = _utc(k["utc_key_off"]) if k.get("utc_key_off") else a + dt.timedelta(seconds=30)
                out.append((a, e))
    return out


# --------------------------------------------------------------------------- #
# Claims
# --------------------------------------------------------------------------- #
_POS: dict[tuple[int, str], np.ndarray] = {}


def claim_positions(k: int, tier: str, rung: int) -> np.ndarray:
    """The positions the deployable's tier claims on a ``k``-bit block (values discarded)."""
    key = (k, tier)
    if key not in _POS:
        sid = DEPLOYED_SID if tier == "session" else None
        kb = certain_known_bits(k, rate_idx=rung, session_id=sid)
        _POS[key] = np.flatnonzero(np.asarray(kb.mask, dtype=bool))
    return _POS[key]


def emulated(k: int, tier: str, rung: int, msg: np.ndarray) -> KnownBits:
    """The tier's positions carrying the TRANSMITTED bits (see the module docstring)."""
    pos = claim_positions(k, tier, rung)
    return KnownBits.from_positions(k, pos, np.asarray(msg, dtype=np.int64)[pos])


def deployed(k: int, tier: str, rung: int) -> KnownBits:
    sid = DEPLOYED_SID if tier == "session" else None
    return certain_known_bits(k, rate_idx=rung, session_id=sid)


def parse_class(bits: np.ndarray) -> tuple[bool, bool]:
    """(structure gate passed, CRC-valid v4 frame) for one decoder output."""
    bits = np.asarray(bits, dtype=int)
    k = bits.size
    voff, vw = FIELD_BITS["version"]
    loff, lw = FIELD_BITS["length"]
    ver = int("".join(map(str, bits[voff:voff + vw])), 2)
    ln = int("".join(map(str, bits[loff:loff + lw])), 2)
    struct = ver == 4 and ln <= Frame.max_payload_bytes(k)
    try:
        f = Frame.from_bits(bits)
    except Exception:  # noqa: BLE001 -- a parser exception is a rejection, counted as one
        f = None
    return struct, isinstance(f, Frame)


# --------------------------------------------------------------------------- #
# One receiver
# --------------------------------------------------------------------------- #
ARMS = ("off", "structural", "session")
DEPLOYED_ARMS = ("off", "structural", "session")


def _decode_arms(link, soft, msg, rung):
    """Decode one demodulated window under each arm; returns {arm: (bits, snr)}."""
    out = {}
    for arm in ARMS:
        kb = None if arm == "off" else emulated(link.k, arm, rung, msg)
        bits, info = link.ota.decode_soft(soft, known=kb)
        snr = float(getattr(info, "snr4k_inburst_db", float("nan")))
        out[arm] = (np.asarray(bits, dtype=int)[: link.k], snr)
    return out


def _new_fa():
    return {"windows": 0, **{a: {"struct": 0, "crc_valid": 0} for a in DEPLOYED_ARMS}}


def _deployed_leg(link, soft, rung, acc):
    acc["windows"] += 1
    for arm in DEPLOYED_ARMS:
        kb = None if arm == "off" else deployed(link.k, arm, rung)
        bits, _ = link.ota.decode_soft(soft, known=kb)
        s, c = parse_class(np.asarray(bits, dtype=int)[: link.k])
        acc[arm]["struct"] += int(s)
        acc[arm]["crc_valid"] += int(c)


def receiver_job(job: tuple[str, str, str]) -> dict:
    corpus_s, session_name, receiver = job
    corpus = Path(corpus_s)
    session = corpus / session_name
    t_start = time.process_time()
    man = _load_manifest(session / "manifest.json")
    stored = {}
    dj = session / "decodes.json"
    stored_any = False
    if dj.exists():
        rec = json.loads(dj.read_text())
        for r in rec["receivers"]:
            if r["receiver"] == receiver:
                stored_any = any(b.get("bit_exact") for b in r["blocks"])
                for bi, b in enumerate(r["blocks"]):
                    stored[bi] = b
    row = {"session": session_name, "receiver": receiver, "stored_any_decode": stored_any,
           "cw_verdict": None, "slots": [], "wrong": {"windows": 0, "exact_wrong": 0,
                                                      "exact_true": 0},
           "deployed_on_signal": _new_fa(), "noise": {}}
    path = capture_for(session, receiver)
    if path is None:
        row["capture"] = None
        return row
    row["capture"] = os.path.basename(path)
    iq, fs = read_iq_wav(path)
    iq = resample_to_work_rate(np.asarray(iq), fs)
    t0 = recording_start(path)
    dur_s = iq.size / WORK_FS

    blocks = man.get("blocks", [])
    for bi, block in enumerate(blocks):
        key = rung_key(block["rung"])
        rung = base_rung(key)
        if rung is None:
            continue
        link = link_for(key)
        audio, msgs = block_audio(iq, t0, block, link)
        if audio is None:
            continue
        repeats = len(msgs)
        g = int(GUARD_S * float(link.fs))
        span = int(round(float(link.frame_airtime_s) * float(link.fs)))
        won = [{a: None for a in ARMS} for _ in range(repeats)]  # arm -> snr of the win
        for j in range(repeats):
            wrong_msg = ras.frame_bits(key, link.k, WRONG_OFFSET + j)
            for margin_s in (0.5, 1.0, 2.0):
                mg = int(margin_s * float(link.fs))
                seg = audio[max(0, g + j * span - mg): g + (j + 1) * span + mg]
                try:
                    soft = link.ota.receive_soft(seg)
                except Exception:  # noqa: BLE001 -- the shipped path treats this as a miss
                    continue
                for arm, (bits, snr) in _decode_arms(link, soft, msgs[j], rung).items():
                    if won[j][arm] is None and np.array_equal(bits, msgs[j]):
                        won[j][arm] = snr
                # wrong-payload leg: claim built from a never-keyed payload
                wb, _ = link.ota.decode_soft(soft, known=emulated(link.k, "structural", rung,
                                                                  wrong_msg))
                wb = np.asarray(wb, dtype=int)[: link.k]
                row["wrong"]["windows"] += 1
                row["wrong"]["exact_wrong"] += int(np.array_equal(wb, wrong_msg))
                row["wrong"]["exact_true"] += int(np.array_equal(wb, msgs[j]))
                _deployed_leg(link, soft, rung, row["deployed_on_signal"])
        # the whole-block single acquisition, which may lock onto any repeat
        try:
            soft = link.ota.receive_soft(audio)
        except Exception:  # noqa: BLE001
            soft = None
        if soft is not None:
            ob, oinfo = link.ota.decode_soft(soft, known=None)
            ob = np.asarray(ob, dtype=int)[: link.k]
            osnr = float(getattr(oinfo, "snr4k_inburst_db", float("nan")))
            for j, m in enumerate(msgs):
                if won[j]["off"] is None and np.array_equal(ob, m):
                    won[j]["off"] = osnr
                for arm in ("structural", "session"):
                    if won[j][arm] is not None:
                        continue
                    b, inf = link.ota.decode_soft(soft, known=emulated(link.k, arm, rung, m))
                    if np.array_equal(np.asarray(b, dtype=int)[: link.k], m):
                        won[j][arm] = float(getattr(inf, "snr4k_inburst_db", float("nan")))
        st = stored.get(bi, {})
        st_frames = set(st.get("frames_decoded", []) or [])
        for j in range(repeats):
            row["slots"].append({
                "block": bi, "rung": rung, "key": str(key), "slot": j,
                "drive": block.get("drive"),
                "won": {a: won[j][a] is not None for a in ARMS},
                "snr": {a: (None if won[j][a] is None or not math.isfinite(won[j][a])
                            else round(won[j][a], 2)) for a in ARMS},
                "stored": (j in st_frames) if st else None,
            })

    # ---- CW-ID control where the manifest carries one --------------------------------------
    if man.get("station_id"):
        try:
            from decode_cw_id import detect
            keyed = [(b["utc_key_on"], b["utc_key_off"]) for b in blocks
                     if b.get("utc_key_on") and b.get("utc_key_off")]
            keyed += [(k["utc_key_on"], k["utc_key_off"])
                      for k in man["station_id"].get("keyed", []) if k.get("utc_key_off")]
            res = detect(Path(path), man["station_id"], keyed=keyed)
            row["cw_verdict"] = (res.get("receiver") or {}).get("verdict")
        except Exception as e:  # noqa: BLE001 -- recorded, not fatal: inclusion falls back
            row["cw_verdict"] = f"error: {type(e).__name__}"

    # ---- noise-only windows from unkeyed stretches -----------------------------------------
    keyed_all = KEYED
    busy = []
    for a, e in keyed_all:
        lo = (a - t0).total_seconds() - NOISE_GUARD_S
        hi = (e - t0).total_seconds() + NOISE_GUARD_S
        if hi > 0 and lo < dur_s:
            busy.append((max(0.0, lo), min(dur_s, hi)))
    busy.sort()
    free, cur = [], 1.0  # skip the first second (recorder start-up)
    for lo, hi in busy:
        if lo > cur:
            free.append((cur, lo))
        cur = max(cur, hi)
    if dur_s - 1.0 > cur:
        free.append((cur, dur_s - 1.0))
    for rung in sorted({base_rung(rung_key(b["rung"])) for b in blocks} - {None}):
        link = link_for(rung)
        win_s = float(link.frame_airtime_s) + 1.0
        tx = ras.render_repeats(link, [ras.frame_bits(rung, link.k, 0)])
        carrier = waveform_carrier_hz(tx, float(link.fs))
        acc = _new_fa()
        acc["exact_any_payload"] = 0
        payloads = [ras.frame_bits(rung, link.k, i) for i in range(64)]
        n = 0
        for lo, hi in free:
            t = lo
            while t + win_s <= hi and n < NOISE_MAX_WINDOWS:
                a = int(t * WORK_FS)
                seg = iq[a: a + int(win_s * WORK_FS)]
                aud = recording_to_audio(seg, 0, 0.0, seg.size, fs=float(link.fs),
                                         carrier_hz=carrier)
                try:
                    soft = link.ota.receive_soft(aud)
                except Exception:  # noqa: BLE001
                    t += win_s / 2
                    continue
                _deployed_leg(link, soft, rung, acc)
                ob, _ = link.ota.decode_soft(soft, known=None)
                ob = np.asarray(ob, dtype=int)[: link.k]
                hit = any(np.array_equal(ob, p) for p in payloads)
                # and under each payload's own emulated structural claim
                if not hit:
                    for p in payloads:
                        b, _ = link.ota.decode_soft(soft, known=emulated(link.k, "structural",
                                                                         rung, p))
                        if np.array_equal(np.asarray(b, dtype=int)[: link.k], p):
                            hit = True
                            break
                acc["exact_any_payload"] += int(hit)
                n += 1
                t += win_s / 2
        row["noise"][str(rung)] = acc
    row["cpu_s"] = round(time.process_time() - t_start, 1)
    return row


KEYED: list = []


def _init(corpus_s: str) -> None:
    global KEYED
    KEYED = keyed_intervals(Path(corpus_s))


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #
def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar on discordant counts b (A only) and c (B only)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def summarise(rows: list[dict], floors: dict[int, float]) -> dict:
    def included(r):
        return (r.get("stored_any_decode") or r.get("cw_verdict") == "heard"
                or any(s["won"]["off"] for s in r["slots"]))

    out = {}
    for label, sel in (("included", included), ("all_captures", lambda r: r.get("capture"))):
        rs = [r for r in rows if sel(r)]
        per = {}
        for key in sorted({s["key"] for r in rs for s in r["slots"]}):
            slots = [(r, s) for r in rs for s in r["slots"] if s["key"] == key]
            rung = slots[0][1]["rung"] if slots else None
            d = {"frames": len(slots), "receivers": len({(r["session"], r["receiver"])
                                                        for r, _ in slots})}
            for arm in ARMS:
                d[f"{arm}_decoded"] = sum(s["won"][arm] for _, s in slots)
            for arm in ("structural", "session"):
                w = [(r, s) for r, s in slots if s["won"][arm] and not s["won"]["off"]]
                lo = [(r, s) for r, s in slots if s["won"]["off"] and not s["won"][arm]]
                d[f"{arm}_won"] = len(w)
                d[f"{arm}_lost"] = len(lo)
                d[f"{arm}_p"] = mcnemar_exact(len(w), len(lo))
                d[f"{arm}_won_detail"] = [
                    {"session": r["session"], "receiver": r["receiver"], "block": s["block"],
                     "slot": s["slot"], "snr": s["snr"][arm],
                     "below_floor_db": (None if s["snr"][arm] is None
                                        else round(s["snr"][arm] - floors[rung], 2))}
                    for r, s in w]
            d["stored_agree"] = sum(1 for _, s in slots if s["stored"] is not None
                                    and s["stored"] == s["won"]["off"])
            d["stored_disagree"] = [
                {"session": r["session"], "receiver": r["receiver"], "block": s["block"],
                 "slot": s["slot"], "stored": s["stored"], "off": s["won"]["off"]}
                for r, s in slots if s["stored"] is not None and s["stored"] != s["won"]["off"]]
            per[key] = d
        wrong = {k: sum(r["wrong"][k] for r in rs) for k in ("windows", "exact_wrong",
                                                            "exact_true")}
        dep = _new_fa()
        noise = _new_fa()
        noise["exact_any_payload"] = 0
        for r in rs:
            src = r["deployed_on_signal"]
            dep["windows"] += src["windows"]
            for a in DEPLOYED_ARMS:
                for f in ("struct", "crc_valid"):
                    dep[a][f] += src[a][f]
            for nz in r["noise"].values():
                noise["windows"] += nz["windows"]
                noise["exact_any_payload"] += nz["exact_any_payload"]
                for a in DEPLOYED_ARMS:
                    for f in ("struct", "crc_valid"):
                        noise[a][f] += nz[a][f]
        out[label] = {"per_rung": per, "wrong": wrong, "deployed_on_signal": dep,
                      "noise": noise,
                      "receivers": len({(r["session"], r["receiver"]) for r in rs})}
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    p.add_argument("--sessions", default="", help="comma-separated subset of session dirs")
    p.add_argument("--receivers", default="", help="comma-separated subset of receivers")
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("-o", "--out", default=str(OUT))
    args = p.parse_args(argv)
    if args.jobs > 3:
        p.error("at most 3 workers (the machine is shared with other agents)")
    corpus = Path(args.corpus)
    only_s = {s for s in args.sessions.split(",") if s}
    only_r = {s for s in args.receivers.split(",") if s}

    jobs = []
    for m in sorted(corpus.glob("*/manifest.json")):
        sess = m.parent
        if only_s and sess.name not in only_s:
            continue
        man = json.loads(m.read_text())
        if not any(base_rung(rung_key(b["rung"])) is not None for b in man.get("blocks", [])):
            continue
        for rdir in sorted(d for d in sess.iterdir() if d.is_dir() and not d.name.startswith("_")):
            if only_r and rdir.name not in only_r:
                continue
            path = capture_for(sess, rdir.name)
            size = os.path.getsize(path) if path else 0
            jobs.append((size, (str(corpus), sess.name, rdir.name)))
    jobs.sort(key=lambda x: -x[0])
    print(f"{len(jobs)} receiver-sessions across "
          f"{len({j[1][1] for j in jobs})} sessions, {args.jobs} workers", flush=True)

    rows = []
    t = time.time()
    with Pool(args.jobs, initializer=_init, initargs=(str(corpus),),
              maxtasksperchild=4) as pool:
        for i, row in enumerate(pool.imap_unordered(receiver_job, [j for _, j in jobs])):
            rows.append(row)
            w = sum(1 for s in row["slots"] if s["won"]["structural"] and not s["won"]["off"])
            l = sum(1 for s in row["slots"] if s["won"]["off"] and not s["won"]["structural"])
            print(f"[{i + 1}/{len(jobs)} {time.time() - t:6.0f}s] {row['session']} "
                  f"{row['receiver']:<22} slots {len(row['slots']):3d} "
                  f"off {sum(s['won']['off'] for s in row['slots']):2d} "
                  f"struct +{w}/-{l}  cw {row['cw_verdict']}", flush=True)

    from arq.rate_control import DEFAULT_LADDER
    floors = {r: float(DEFAULT_LADDER[r].snr_floor_db) for r in CRAWL}
    summary = summarise(rows, floors)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"floors": floors, "summary": summary, "rows": rows},
                                         indent=1, default=str) + "\n")
    for label, s in summary.items():
        print(f"\n== {label}: {s['receivers']} receiver-sessions")
        for key, d in s["per_rung"].items():
            print(f"  {key:<8} frames {d['frames']:4d}  off {d['off_decoded']:3d}  "
                  f"struct {d['structural_decoded']:3d} (+{d['structural_won']}/"
                  f"-{d['structural_lost']}, p={d['structural_p']:.3g})  "
                  f"session {d['session_decoded']:3d} (+{d['session_won']}/"
                  f"-{d['session_lost']}, p={d['session_p']:.3g})  "
                  f"stored agree {d['stored_agree']} disagree {len(d['stored_disagree'])}")
        print(f"  wrong-payload claim: {s['wrong']}")
        print(f"  deployed claims on signal windows: {s['deployed_on_signal']}")
        print(f"  noise windows: {s['noise']}")
    print(f"\nwrote {args.out}")
    return 0


def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


if __name__ == "__main__":
    raise SystemExit(main())
