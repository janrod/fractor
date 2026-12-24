#!/usr/bin/env python3
"""Re-decode every coherent-rung key-down in the sounding corpus, every frame of every
burst, with the adaptive channel-estimate alignment OFF and ON — `real-HF` evidence.

Why
---
`docs/bench_results/adaptive_alignment_2026-09-27.md` measured the per-frame tap lead
(`QAMTurboConfig.tap_lead_max` / `tap_lead_fallback`) on the two-equal-tap Watterson model
whose structure created the defect it fixes. Whether a real ionospheric path puts energy
before the acquisition anchor at all is the one thing that model cannot say. The corpus
under `results/active_sounding/` holds 84 coherent-rung blocks (rungs 0–3) keyed across 23
sessions and five recorded bit-exact coherent decodes (rungs v4-7/3 at the Philippines and
Taiwan, 2026-09-23); `decode_sounding_session.py` scored only the FIRST frame of each block
(``receive_burst(audio, 1)``), and the multi-frame counts in CLAUDE.md (4/4, 8/8, 12/16)
came from re-decoding those same recordings for every frame. This script does that for
every block, every capture, every arm.

The gate
--------
The ``shipped`` arm is ``link_for(rung)`` — symbol-spaced, the rung's own 6 taps, the exact
receiver ``decodes.json`` was written by — on the exact samples ``decode_block`` sliced
(``block_audio``, shared). Its frame-0 outcome must equal ``decodes.json``'s ``bit_exact``
on every attempted (session, receiver, block), or nothing else here is read. A capture the
recorded run scored as ``window_outside_recording`` or ``no_capture`` is skipped the same
way.

Arms (receiver-only, identical audio):
==============  ================================================================
``shipped``     ``RungLink(rung)``: symbol-spaced, 6 taps, lead 0 — the decodes.json path
``select``      ``tap_lead_max=4``
``fallback``    ``tap_lead_max=4, tap_lead_fallback=True``
``t2``          ``frac_spaced=True`` at the shipped 6 taps (the station's ``--t2``)
``t2_select`` / ``t2_fallback``
``t2_12``       ``frac_spaced=True, n_taps=12`` — the station's default 2026-09-13…27 only;
                the station now runs ``t2_current`` (T/2 at the rung's shipped taps, owner gate 2026-09-27)
``t2_12_select`` / ``t2_12_fallback``
==============  ================================================================

Per frame it records bit-exactness against THAT slot's own payload, the lead the frame
was decoded with and whether the fallback pass fired (read off the turbo link after each
per-frame demodulate). A frame that decodes in one arm and not another is listed by
session, receiver, rung, slot and lead.

Usage::

    python scripts/redecode_coherent_captures.py --root results/active_sounding
    python scripts/redecode_coherent_captures.py --sessions 20260923T074315Z,20260923T080847Z
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from decode_sounding_session import (  # noqa: E402
    STATUS_DECODED,
    STATUS_NO_DECODE,
    block_audio,
    capture_for,
    keyings,
    recording_start,
    rung_key,
)
from extract_sounding_channel import WORK_FS, resample_to_work_rate  # noqa: E402
from radio.sdr_rx import read_iq_wav  # noqa: E402

#: Receiver arms as `RungLink` keyword arguments. `shipped` is the receiver that wrote every
#: decodes.json in the corpus up to 2026-09-27 -- the causal fit on the legacy energy gate --
#: and every other arm differs from it in receiver-only ways. Two owner gates moved the bare
#: `RungLink(rung)` since: the fallback alignment (2026-09-27) and the peak-relative energy
#: gate at `ENERGY_GATE_FLOOR_FRAC` 0.05 (2026-09-28, `acq_gate_validation_2026-09-28.md`, V6),
#: so every arm that was measured on the legacy gate names it EXPLICITLY and `current` -- the
#: bare rung -- is the same receiver as `peak` (asserted by the grader pairing them: 0/0).
#: `gate` / `peak` carry the peak-relative gate alone / with the alignment; `t2_*` are the
#: same at the station's T/2 spacing.
_PEAK = {"acq_gate": "peak"}
_LEG = {"acq_gate": "legacy"}
#: `*_cs` arms: the Cauchy–Schwarz-bounded metric (`modem.acquisition.estimate_cfo_timing`,
#: ``gate="cs"``), the second candidate of the 2026-09-28 re-run; `--eps` re-points the peak
#: arms' fraction (`ENERGY_GATE_FLOOR_FRAC`) in every worker.
_CS = {"acq_gate": "cs"}
#: The receiver before owner gate 11 (2026-09-28, `opt3`): the peak gate with the 2026-09-27
#: fallback at the selector's lead and PN-preamble timing (`arq.phy.RX_BEFORE_OPT3`). Every
#: arm measured before that gate carries `_PRE11` so it still names the receiver it was
#: measured with; `current` -- the bare rung -- is opt3 since the gate.
_PRE11 = {"tap_lead_fallback_all": False, "fine_timing_ref": "preamble"}
ARMS: dict[str, dict] = {
    "shipped": {"tap_lead_max": 0, **_LEG, **_PRE11},
    "select": {"tap_lead_max": 4, **_LEG, **_PRE11},
    "fallback": {"tap_lead_max": 4, "tap_lead_fallback": True, **_LEG, **_PRE11},
    "gate": {"tap_lead_max": 0, **_PEAK, **_PRE11},
    "current": {},
    "pre_opt3": dict(_PRE11),
    "peak": {**_PEAK, **_PRE11},
    "gate_cs": {"tap_lead_max": 0, **_CS, **_PRE11},
    "peak_cs": {**_CS, **_PRE11},
    "t2": {"frac_spaced": True, "tap_lead_max": 0, **_LEG, **_PRE11},
    "t2_select": {"frac_spaced": True, "tap_lead_max": 4, **_LEG, **_PRE11},
    "t2_fallback": {"frac_spaced": True, "tap_lead_max": 4, "tap_lead_fallback": True, **_LEG,
                    **_PRE11},
    "t2_gate": {"frac_spaced": True, "tap_lead_max": 0, **_PEAK, **_PRE11},
    "t2_current": {"frac_spaced": True},
    "t2_pre_opt3": {"frac_spaced": True, **_PRE11},
    "t2_peak": {"frac_spaced": True, **_PEAK, **_PRE11},
    "t2_gate_cs": {"frac_spaced": True, "tap_lead_max": 0, **_CS, **_PRE11},
    "t2_peak_cs": {"frac_spaced": True, **_CS, **_PRE11},
    "t2_12": {"frac_spaced": True, "n_taps": 12, "tap_lead_max": 0, **_LEG, **_PRE11},
    "t2_12_select": {"frac_spaced": True, "n_taps": 12, "tap_lead_max": 4, **_LEG, **_PRE11},
    "t2_12_fallback": {"frac_spaced": True, "n_taps": 12, "tap_lead_max": 4,
                       "tap_lead_fallback": True, **_LEG, **_PRE11},
    "t2_12_current": {"frac_spaced": True, "n_taps": 12},
}
ARM_ORDER = tuple(ARMS)
GATE_ARM = "shipped"
#: A decodes.json written after the 2026-09-27 gates carries `receiver_arm`
#: (`decode_sounding_session.RECEIVER_ARM`); the arm it names is the one its frame-0 outcome
#: must be reproduced by. Absent = written by the legacy receiver = `shipped`; the 2026-09-27
#: stamp is the fallback alignment on the legacy gate (`fallback`); the 2026-09-28 stamp is
#: the peak gate with that fallback (`pre_opt3`, the bare rung between the energy-gate landing
#: and gate 11); the `-opt3` stamp is the bare rung of today (`current`).
STAMP_TO_ARM = {None: "shipped", "shipped@2026-09-27": "fallback", "shipped@2026-09-28": "pre_opt3",
                "shipped@2026-09-28-opt3": "current"}

_LINKS: dict = {}


def is_coherent_block(block: dict) -> bool:
    """A ladder rung whose link is the coherent (burst-capable) family.

    A reserved index (a deleted rung, :data:`arq.rate_control.RESERVED_RATE_IDX`) is not: no receiver ships for it, so
    its blocks are not re-decoded (rung 1, deleted 2026-12-11, made `RungLink` raise on every corpus run)."""
    from arq.rate_control import RESERVED_RATE_IDX
    raw = block.get("rung")
    if isinstance(raw, str) and not raw.lstrip("-").isdigit():
        return False
    if int(raw) in RESERVED_RATE_IDX:
        return False
    return not _link(int(raw), "shipped").is_robust


def _set_eps(eps: float | None) -> None:
    """Pool initializer: the peak-gate fraction for this process (`--eps`); None keeps the
    module's value. Under `spawn` a global set in the parent never reaches a worker."""
    if eps is not None:
        import modem.acquisition as acq
        acq.ENERGY_GATE_FLOOR_FRAC = float(eps)


def _link(rung: int, arm: str):
    from arq.phy import RungLink
    key = (rung, arm)
    if key not in _LINKS:
        _LINKS[key] = RungLink(rung, **ARMS[arm])
    return _LINKS[key]


def decode_burst(link, audio: np.ndarray, msgs: list) -> dict:
    """Every frame of one keyed block through one arm, with the per-frame lead recorded.

    The lead is read off the turbo link after each per-frame demodulate — the burst
    receiver calls it once per slot it does not skip, in slot order, and a skipped slot
    comes back as ``bits is None`` (``QAMTurboResult.message_bits`` is set on every
    iteration, so a demodulated frame always has bits, converged or not).
    """
    turbo = link.ota.turbo
    leads: list[tuple[int, bool]] = []
    if link.frac_spaced:
        orig = link.ota._demodulate_fs

        def wrapped(*a, **k):
            r = orig(*a, **k)
            leads.append((int(getattr(turbo, "_tap_lead_chosen", 0)),
                          bool(getattr(turbo, "_tap_lead_fallback_used", False))))
            return r
        link.ota._demodulate_fs = wrapped
    else:
        orig = turbo.demodulate

        def wrapped(*a, **k):
            r = orig(*a, **k)
            leads.append((int(getattr(turbo, "_tap_lead_chosen", 0)),
                          bool(getattr(turbo, "_tap_lead_fallback_used", False))))
            return r
        turbo.demodulate = wrapped
    try:
        got, info = link.receive_burst(audio, len(msgs))
    finally:
        if link.frac_spaced:
            del link.ota._demodulate_fs
        else:
            del turbo.demodulate

    frames = []
    it = iter(leads)
    for j, (r, m) in enumerate(zip(got, msgs)):
        bits = np.asarray(r.bits)[: link.k] if (r is not None and r.bits is not None) else None
        if bits is None:
            frames.append({"i": j, "ok": False, "conv": False, "skipped": True,
                           "lead": None, "fb": None, "any": None})
            continue
        lead, fb = next(it, (None, None))
        any_ = next((q for q, mm in enumerate(msgs) if np.array_equal(bits, mm)), None)
        ok = bool(np.array_equal(bits, m))
        # The frame's own data-aided SNR (prd_coherent_inburst_snr_2026-11-23.md), on a tree whose receiver measures it;
        # read after the decode, lazily, so it changes no decision. None on a tree without it or a frame not bit-exact.
        ib = _finite(r.inburst_snr4k()) if ok and hasattr(r, "inburst_snr4k") else None
        frames.append({"i": j, "ok": ok, "conv": bool(r.converged),
                       "skipped": False, "lead": lead, "fb": fb, "any": any_, "ib": ib})
    assert next(it, None) is None, "more demodulate calls than decoded slots"
    return {
        "exc": info is None,
        "decoded": int(sum(f["ok"] for f in frames)),
        "n": len(msgs),
        "snr4k_db": _finite(getattr(info, "snr4k_db", None)),
        "acq_metric": _finite(getattr(info, "metric", None)),
        "cfo_hz": _finite(getattr(info, "cfo_hz", None)),
        "frames": frames,
    }


def _finite(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def decode_windows(link, windows: list, msgs: list) -> dict:
    """`decode_burst` over each window in turn, a frame counting if ANY window decodes it -- the union
    `decode_sounding_session.decode_block` scores (a bit-exact payload match cannot happen by chance). A later
    window runs only while a frame is still missing, as there. The acquisition fields come from the first window."""
    first, ok = None, None
    for audio in windows:
        r = decode_burst(link, audio, msgs)
        if first is None:
            first, ok = r, [f["ok"] for f in r["frames"]]
            continue
        for f in r["frames"]:
            if f["ok"] and not ok[f["i"]]:
                ok[f["i"]] = True
                first["frames"][f["i"]] = f
        if all(ok):
            break
    first["decoded"] = int(sum(ok))
    return first


def _unit(t: tuple) -> dict:
    """One (session, receiver): read the capture once, every coherent block, every arm.

    A block whose decodes.json row names its ``window`` was scored by `decode_block`'s window union (blanked
    neighbours, the rig's passband; 2026-10-09/11): every arm decodes the same windows, so the gate compares
    receivers, not slicings (2026-11-08: the single unblanked slice failed the gate on 5 marginal rung-2 blocks
    of the 2026-11-07 20 m flight). A row without ``window`` predates them and keeps the one unblanked slice."""
    session, receiver, blocks, recorded, arms, gate_arm, others = t
    session = Path(session)
    path = capture_for(session, receiver)
    out = {"session": session.name, "receiver": receiver, "capture": None, "blocks": [],
           "gate_arm": gate_arm}
    if path is None:
        return out
    out["capture"] = os.path.basename(path)
    iq, fs = read_iq_wav(path)
    iq = resample_to_work_rate(np.asarray(iq), fs)
    t0 = recording_start(path)
    for bi, block in blocks:
        rung = int(rung_key(block["rung"]))
        rec = recorded.get(bi)
        row = {"block_index": bi, "rung": rung, "repeats": int(block["repeats"]),
               "drive": block.get("drive"), "watts_mean": block.get("watts_mean"),
               "utc_key_on": block.get("utc_key_on"),
               "recorded_status": rec.get("status") if rec else None,
               "recorded_bit_exact": bool(rec.get("bit_exact")) if rec else None,
               # Present when decodes.json was written by the per-frame scorer (2026-09-27
               # on): the slots it decoded, which is then what the gate reproduces.
               "recorded_frames_decoded": (list(rec["frames_decoded"])
                                           if rec and rec.get("frames_decoded") is not None else None),
               "arms": {}}
        if rec is None or rec.get("status") not in (STATUS_DECODED, STATUS_NO_DECODE):
            row["status"] = "skipped_not_attempted_in_decodes_json"
            out["blocks"].append(row)
            continue
        link0 = _link(rung, "shipped")
        audio, msgs = block_audio(iq, t0, block, link0)
        windows = [audio]
        if rec.get("window"):
            # decode_block's order: blanked, unblanked, then both without the passband filter.
            spec = [(others, True), (None, True), (others, False), (None, False)]
            windows = [np.asarray(a, dtype=np.float32) for a in
                       (block_audio(iq, t0, block, link0, o, pb)[0] for o, pb in spec) if a is not None]
        if audio is None:
            row["status"] = "window_outside_recording"
            out["blocks"].append(row)
            continue
        audio = np.asarray(audio, dtype=np.float32)
        for arm in arms:
            row["arms"][arm] = (decode_windows(_link(rung, arm), windows, msgs) if rec.get("window")
                                else decode_burst(_link(rung, arm), audio, msgs))
        row["status"] = "attempted"
        out["blocks"].append(row)
    return out


def collect_units(root: Path, sessions: set[str] | None, arms) -> list[tuple]:
    units = []
    for mpath in sorted(root.glob("*/manifest.json")):
        session = mpath.parent
        if sessions and session.name not in sessions:
            continue
        manifest = _load_manifest(mpath)
        blocks = [(i, b) for i, b in enumerate(manifest.get("blocks", [])) if is_coherent_block(b)]
        if not blocks:
            continue
        dpath = session / "decodes.json"
        if not dpath.exists():
            print(f"  {session.name}: coherent blocks but no decodes.json — run "
                  f"decode_sounding_session.py first; skipped", file=sys.stderr)
            continue
        decodes = json.loads(dpath.read_text())
        stamp = decodes.get("receiver_arm")
        if stamp not in STAMP_TO_ARM:
            raise SystemExit(f"{session.name}: decodes.json names receiver {stamp!r}, which no arm "
                             f"here reproduces (known: {sorted(str(k) for k in STAMP_TO_ARM)})")
        gate_arm = STAMP_TO_ARM[stamp]
        if gate_arm not in arms:
            raise SystemExit(f"{session.name}: its decodes.json was written by the {gate_arm!r} "
                             f"receiver, which is not among --arms; add it or the gate cannot run")
        for rx in decodes["receivers"]:
            if not rx.get("capture"):
                continue
            # decodes.json blocks are in manifest order, one per manifest block.
            recorded = {i: rx["blocks"][i] for i, _ in blocks if i < len(rx["blocks"])}
            units.append((str(session), rx["receiver"], blocks, recorded, tuple(arms), gate_arm,
                          keyings(manifest)))
    return units


def gate(rows: list[dict]) -> dict:
    """The arm that wrote each session's decodes.json (`gate_arm`: `shipped` for the corpus up
    to 2026-09-27, `current` for a decodes.json stamped after the gates) must reproduce what it
    recorded, block for block: the decoded SLOT SET where decodes.json carries
    `frames_decoded` (the per-frame scorer, 2026-09-27 on -- its `bit_exact` means any frame,
    so frame 0 alone would mis-gate a burst whose first frame failed), else the frame-0
    outcome (the older scorer decoded frame 0 only)."""
    n = agree = 0
    mism = []
    for u in rows:
        ga = u.get("gate_arm", GATE_ARM)
        for b in u["blocks"]:
            if b.get("status") != "attempted":
                continue
            n += 1
            frames = b["arms"][ga]["frames"]
            rec_slots = b.get("recorded_frames_decoded")
            if rec_slots is not None:
                got, want = sorted(f["i"] for f in frames if f["ok"]), sorted(rec_slots)
            else:
                got, want = frames[0]["ok"], b["recorded_bit_exact"]
            if got == want:
                agree += 1
            else:
                mism.append((u["session"], u["receiver"], b["rung"], want, got, ga))
    return {"attempted": n, "agree": agree, "mismatches": mism}


def summarise(rows: list[dict], arms) -> dict:
    """Per-arm frame totals, paired against the shipped arm, and every one-way frame."""
    tot = {a: {"decoded": 0, "frames": 0, "win": 0, "lose": 0, "lead_hist": [0] * 5,
               "fallback_used": 0, "blocks_any": 0} for a in arms}
    one_way = []
    blocks_with_decode = 0
    for u in rows:
        for b in u["blocks"]:
            if b.get("status") != "attempted":
                continue
            base = b["arms"][GATE_ARM]["frames"]
            if any(a_["decoded"] for a_ in b["arms"].values()):
                blocks_with_decode += 1
            for a in arms:
                fr = b["arms"][a]["frames"]
                tot[a]["frames"] += len(fr)
                tot[a]["decoded"] += sum(f["ok"] for f in fr)
                tot[a]["blocks_any"] += int(any(f["ok"] for f in fr))
                for f, f0 in zip(fr, base):
                    if f["lead"] is not None and 0 <= f["lead"] < 5:
                        tot[a]["lead_hist"][f["lead"]] += 1
                    tot[a]["fallback_used"] += int(bool(f["fb"]))
                    if f["ok"] and not f0["ok"]:
                        tot[a]["win"] += 1
                    if f0["ok"] and not f["ok"]:
                        tot[a]["lose"] += 1
                    if a != GATE_ARM and f["ok"] != f0["ok"]:
                        one_way.append({"session": u["session"], "receiver": u["receiver"],
                                        "rung": b["rung"], "slot": f["i"], "arm": a,
                                        "shipped_ok": f0["ok"], "arm_ok": f["ok"],
                                        "lead": f["lead"], "fb": f["fb"],
                                        "snr4k_db": b["arms"][a]["snr4k_db"]})
    return {"totals": tot, "one_way": one_way, "blocks_with_any_decode": blocks_with_decode}


def print_report(rows, arms, g, s) -> None:
    print(f"\n== gate: shipped frame 0 vs decodes.json — {g['agree']}/{g['attempted']} agree")
    for m in g["mismatches"]:
        print(f"   MISMATCH {m}")
    print(f"\n== per-arm frame totals over every attempted block ({s['blocks_with_any_decode']} "
          f"blocks have a decode in some arm)")
    print(f"{'arm':>16} {'decoded/frames':>16} {'blocks':>7} {'win/lose vs shipped':>20} "
          f"{'leads P=0..4':>22} {'fb':>4}")
    for a in arms:
        t = s["totals"][a]
        print(f"{a:>16} {t['decoded']:>7}/{t['frames']:<8} {t['blocks_any']:>7} "
              f"{t['win']:>9}/{t['lose']:<10} {str(t['lead_hist']):>22} {t['fallback_used']:>4}")
    print("\n== blocks with a decode in any arm (decoded frames per arm; slots listed for shipped)")
    for u in rows:
        for b in u["blocks"]:
            if b.get("status") != "attempted" or not any(x["decoded"] for x in b["arms"].values()):
                continue
            parts = "  ".join(f"{a}:{b['arms'][a]['decoded']}/{b['arms'][a]['n']}" for a in arms)
            slots = [f["i"] for f in b["arms"][GATE_ARM]["frames"] if f["ok"]]
            snr = b["arms"][GATE_ARM]["snr4k_db"]
            print(f"   {u['session']} {u['receiver']:<18} rung {b['rung']} x{b['repeats']:<2} "
                  f"snr4k {snr if snr is None else round(snr, 1)}  {parts}  shipped slots {slots}")
    print(f"\n== one-way frames ({len(s['one_way'])}): decodes in exactly one of (shipped, arm)")
    for w in s["one_way"]:
        print(f"   {w['session']} {w['receiver']:<18} rung {w['rung']} slot {w['slot']:>2} "
              f"{w['arm']:<15} shipped={int(w['shipped_ok'])} arm={int(w['arm_ok'])} "
              f"lead={w['lead']} fb={w['fb']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default="results/active_sounding")
    ap.add_argument("--sessions", default="", help="comma-separated subset of session stamps")
    ap.add_argument("--arms", default=",".join(ARM_ORDER))
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--out", default="results/redecode_coherent_captures.json")
    ap.add_argument("--eps", type=float, default=None,
                    help="ENERGY_GATE_FLOOR_FRAC for the peak-gate arms (default: the module's)")
    args = ap.parse_args(argv)
    arms = tuple(a for a in args.arms.split(",") if a)
    if arms[0] != GATE_ARM:
        raise SystemExit(f"the first arm must be {GATE_ARM!r}: it is the gate for every "
                         f"decodes.json written before 2026-09-27 and the pairing base")
    sessions = {s for s in args.sessions.split(",") if s} or None
    units = collect_units(Path(args.root), sessions, arms)
    print(f"{len(units)} (session, receiver) captures with coherent blocks; arms {arms}; eps {args.eps}")
    t0 = time.time()
    _set_eps(args.eps)
    if args.jobs > 1:
        with Pool(args.jobs, maxtasksperchild=1, initializer=_set_eps, initargs=(args.eps,)) as pool:
            rows = pool.map(_unit, units, chunksize=1)
    else:
        rows = []
        for u in units:
            rows.append(_unit(u))
            print(f"  {u[0].split('/')[-1]} {u[1]}: done ({time.time() - t0:.0f} s)", flush=True)
    print(f"({time.time() - t0:.0f} s wall on {args.jobs} workers)")
    g = gate(rows)
    s = summarise(rows, arms)
    print_report(rows, arms, g, s)
    out = {"evidence_class": "real-HF", "root": args.root, "arms": {a: ARMS[a] for a in arms},
           "eps": args.eps, "gate": g, "summary": s, "rows": rows}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(f"\nwrote {args.out}")
    if g["mismatches"]:
        print("GATE FAILED: the shipped arm does not reproduce decodes.json; do not read the "
              "on/off comparison", file=sys.stderr)
        return 1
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
