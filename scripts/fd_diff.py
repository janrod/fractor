"""Differential harness for the frame-driven receiver (instrument, 2026-11-23).

For every receive window a station dumped under ``FRACTOR_DUMP_ALL_RX`` (its audio, the link as the window opened, the
session's receive arguments), decode the WHOLE window offline with the ungated receiver (``AdaptiveLink.receive`` over
the full buffer, slots sized per rung for its length: the receiver is the gate) from that same link state, and diff it
against what the live receiver logged for the window (the station's ``rx`` record, matched by ``win_dump``).

Classes, per window:
  ``same``          the same frame types and an SNR reported by both (or by neither);
  ``ref_more``      the reference decoded frames the live receiver did not (a miss the live schedule caused);
  ``live_more``     the live receiver decoded frames the reference did not (its spans helped, or the chase state);
  ``snr_missing``   the same frames, the live SNR missing where the reference measured one;
  ``snr_diff``      the same frames, both SNRs, more than ``--snr-tol`` dB apart;
  ``ref_after``     the same frames up to the window's resolution and more in audio the dump captured after it (a
                    frame that arrived once the window had closed: a timing question, not a decode miss).

The reference decodes the window's audio up to its resolution (``elapsed_at_stop_s``), what the live receiver saw.

The reference is not main's receiver: it is the ungated whole-window decode main's receiver approximates, on step 9's
own link state, so a difference is the frame-driven schedule's and nothing else. It shares the live decode's chase
combiners as they stood at the window's opening; the live decode's later combines are not in it.

Usage: ``python scripts/fd_diff.py <run dir>... [--json out.jsonl]``; a run dir holds ``A.jsonl``/``B.jsonl`` and the
``A_win_<k>.npy|.pkl|.json`` dumps. Run on an idle machine (one decode per window).
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import sys
import time
from collections import Counter
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import numpy as np  # noqa: E402

SNR_TOL_DB = 1.0
_CONSTS: dict = {}       # large arrays the station pickled by reference, loaded once a process
LATE_S = 0.5             # a window that resolved this long after its burst's end is listed


def restore_link(stem: str):
    """The window's opening link and its metadata, with the two closures ``build`` attaches rebuilt from the dump."""
    from radio.station_id import excise_cw_tone  # noqa: PLC0415
    from scripts.stations.station_v0_03 import STATION_ID_TONE_HZ  # noqa: PLC0415
    meta = json.loads(Path(stem + ".json").read_text())
    const_stem = stem.rsplit("_win_", 1)[0]          # the station's dump stem: its large arrays sit beside it

    class _Unpickler(pickle.Unpickler):
        def persistent_load(self, pid):             # noqa: D401 -- the pickle hook
            kind, key = pid
            if kind != "const":
                raise pickle.UnpicklingError(f"unknown persistent id {pid!r}")
            ck = (const_stem, key)
            if ck not in _CONSTS:
                _CONSTS[ck] = np.load(f"{const_stem}_const_{key}.npy")
            return _CONSTS[ck]

    with open(stem + ".pkl", "rb") as fh:
        link = _Unpickler(fh).load()
    armed = meta.get("detected_ack_armed")
    link.detected_ack_armed_fn = (lambda v=bool(armed): v) if armed is not None else None
    peer = meta.get("peer_id")
    link.pre_receive = lambda audio, fs, p=peer: excise_cw_tone(audio, fs, p, STATION_ID_TONE_HZ,
                                                                trim_leading_id=True)
    return link, meta


def reference_decode(stem: str, cut_s: float | None = None) -> dict:
    """The ungated whole-window decode of one dumped window: frame types, SNR (dB@4k or None), CPU seconds.

    ``cut_s`` decodes only the audio up to that instant on the window's clock: the dump holds the capture to its
    ``stop()``, which can run seconds past the window's resolution (2026-11-23, mpg5 s5: a window resolved at 19.3 s,
    its dump ran 26.5 s, and a reply that arrived at 23.5 s read as a miss the live receiver never had a chance at)."""
    link, meta = restore_link(stem)
    audio = np.load(stem + ".npy").astype(float)
    fs = float(meta["fs"])
    if cut_s is not None:
        audio = audio[:max(1, int(round(float(cut_s) * fs)))]
    dur = audio.size / fs
    slots_at = link.slots_for_span(dur)
    n_slots = max(1, int(link.link(link.rx_rung).slots_in_span(dur)))
    t0 = time.process_time()
    heard, meas, used = link.receive(audio, n_slots, idle=bool(meta["idle"]),
                                     expect_control=bool(meta["expect_control"]), fs=fs, slots_at=slots_at)
    cpu = time.process_time() - t0
    frames = [type(f).__name__ if not hasattr(f, "type") else f.type.name for f in heard if f is not None]
    return dict(frames=frames, snr=(round(float(meas), 2) if np.isfinite(meas) else None), used=used,
                cpu_s=round(cpu, 3), dur_s=round(dur, 3))


def classify(live: dict, ref: dict, snr_tol: float = SNR_TOL_DB) -> str:
    """One window's class from the live ``rx`` record and the reference decode (see the module docstring)."""
    lf, rf = Counter(live.get("frames") or []), Counter(ref["frames"])
    if rf - lf:
        return "ref_more"
    if lf - rf:
        return "live_more"
    ls, rs = live.get("snr4k_db"), ref["snr"]
    if ls is None and rs is not None and rf:
        return "snr_missing"
    if ls is not None and rs is not None and abs(float(ls) - float(rs)) > snr_tol:
        return "snr_diff"
    return "same"


def live_late_s(rec: dict) -> float | None:
    """How long after the decoded burst's off-air end the live window resolved, s (the ``rx`` record's own stamps:
    ``elapsed_at_stop_s`` less ``burst_end_mono - window_open_mono``), or None without a burst end. The decode
    schedule's cost in time, which the frame classes do not see (mpg10 s2, 2026-11-23: a reply resolved 3.2 s late)."""
    try:
        return round(float(rec["elapsed_at_stop_s"]) - (float(rec["burst_end_mono"]) - float(rec["window_open_mono"])), 3)
    except (KeyError, TypeError, ValueError):
        return None


def diff_run(run: Path, snr_tol: float = SNR_TOL_DB) -> list[dict]:
    """Every dumped window of a run dir, both stations: the live record, the reference, the class."""
    rows = []
    for side in ("A", "B"):
        log = run / f"{side}.jsonl"
        if not log.exists():
            continue
        for line in log.read_text().splitlines():
            rec = json.loads(line)
            stem = rec.get("win_dump") if rec.get("event") == "rx" else None
            if not stem:
                continue
            stem = str(run / Path(stem).name) if not Path(stem + ".npy").exists() else stem
            if not Path(stem + ".pkl").exists():
                rows.append(dict(run=run.name, side=side, stem=Path(stem).name, cls="no_snapshot"))
                continue
            try:
                cut = rec.get("elapsed_at_stop_s")
                ref = reference_decode(stem, cut_s=cut)
                after = None
                if cut is not None and classify(rec, ref, snr_tol) == "same":
                    full = reference_decode(stem)
                    if full["dur_s"] > float(cut) + 0.5 and Counter(full["frames"]) - Counter(ref["frames"]):
                        after = full["frames"]
            except Exception as e:  # noqa: BLE001 -- report, do not stop the sweep
                rows.append(dict(run=run.name, side=side, stem=Path(stem).name, cls="error",
                                 error=f"{type(e).__name__}: {e}"[:200]))
                continue
            cls = classify(rec, ref, snr_tol)
            if after is not None:
                cls = "ref_after"
            rows.append(dict(run=run.name, side=side, stem=Path(stem).name, cls=cls, ref_after_frames=after,
                             live_frames=rec.get("frames"), live_snr=rec.get("snr4k_db"),
                             live_elapsed_s=rec.get("elapsed_at_stop_s"), live_end=rec.get("burst_end_reason"),
                             live_late_s=live_late_s(rec),
                             ref_frames=ref["frames"], ref_snr=ref["snr"], ref_used=ref["used"],
                             ref_cpu_s=ref["cpu_s"], dur_s=ref["dur_s"]))
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--json", type=Path, default=None, help="write every window's row here (JSON lines)")
    ap.add_argument("--snr-tol", type=float, default=SNR_TOL_DB)
    a = ap.parse_args(argv)
    rows = [r for run in a.runs for r in diff_run(run, a.snr_tol)]
    if a.json:
        a.json.write_text("".join(json.dumps(r) + "\n" for r in rows))
    tally = Counter(r["cls"] for r in rows)
    print(f"{len(rows)} windows: " + ", ".join(f"{k} {v}" for k, v in sorted(tally.items())))
    late = sorted((r["live_late_s"], r["run"], r["stem"]) for r in rows if (r.get("live_late_s") or 0.0) >= LATE_S)
    print(f"{len(late)} windows resolved >= {LATE_S} s after their burst's end"
          + "".join(f"\n  late {s:6.2f} s {run}/{stem}" for s, run, stem in late))
    for r in rows:
        if r["cls"] != "same":
            print(f"  {r['cls']:12} {r['run']}/{r['stem']}: live {r.get('live_frames')} snr {r.get('live_snr')} | "
                  f"ref {r.get('ref_frames')} snr {r.get('ref_snr')} {r.get('error', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
