"""Offline reading of prd_coherent_inburst_snr_2026-11-23.md falsifier 3 on real session windows (research, 2026-11-23).

For each window a station dumped under ``FRACTOR_DUMP_ALL_RX`` that decoded a frame, re-run the ungated whole-window
decode from the window's opening link (``scripts/fd_diff.restore_link``) with the coherent demodulators wrapped so the
converged frames' inputs and message bits are captured; compute the prototype's in-burst SNR on the first converged
frame (``scripts/inburst_snr_proto``: symbol-spaced or T/2, as the link decoded it) and set it beside the gap report the
same decode returned. The question falsifier 3 asks: of the windows with a decoded coherent frame and no gap report,
how many would the in-burst estimate report? Usage: ``python scripts/fd_inburst_replay.py <run dir>... --json out``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
REPO = Path(os.environ.get("FRACTOR_REPO") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402


def replay_window(stem: str) -> dict:
    import modem.turbo_qam as tq
    import modem.turbo_qam_fs as tqfs
    import fd_diff
    import inburst_snr_proto as proto

    caps: list[dict] = []
    orig, orig_fs = tq.QAMTurboLink.demodulate, tqfs.demodulate_fs

    def spy(self, y, meta, *a, **kw):
        out = orig(self, y, meta, *a, **kw)
        if bool(getattr(out, "converged", False)):
            caps.append(dict(kind="t1", y=np.asarray(y, dtype=complex).copy(), meta=meta, turbo=self,
                             bits=np.asarray(out.message_bits, dtype=int).copy()))
        return out

    def spy_fs(link, y0, y1, meta, *a, **kw):
        out = orig_fs(link, y0, y1, meta, *a, **kw)
        if bool(getattr(out, "converged", False)):
            caps.append(dict(kind="t2", y0=np.asarray(y0, dtype=complex).copy(), y1=np.asarray(y1, dtype=complex).copy(),
                             meta=meta, turbo=link, bits=np.asarray(out.message_bits, dtype=int).copy()))
        return out

    tq.QAMTurboLink.demodulate, tqfs.demodulate_fs = spy, spy_fs
    try:
        ref = fd_diff.reference_decode(stem)
    finally:
        tq.QAMTurboLink.demodulate, tqfs.demodulate_fs = orig, orig_fs
    ib = None
    if caps:
        c = caps[0]
        turbo = c["turbo"]
        rs = None
        link, _meta = fd_diff.restore_link(stem)
        for r in (ref.get("used"),):
            try:
                rs = float(link.link(int(r)).ota.pm.symbol_rate)
            except Exception:  # noqa: BLE001
                rs = None
        if rs is not None:
            v = (proto.inburst_snr4k_t2(turbo, c["y0"], c["y1"], c["meta"], c["bits"], rs) if c["kind"] == "t2"
                 else proto.inburst_snr4k(turbo, c["y"], c["meta"], c["bits"], rs))
            ib = round(float(v), 3) if np.isfinite(v) else None
    return dict(ref_frames=ref["frames"], gap=ref["snr"], inburst=ib, used=ref["used"], n_converged=len(caps))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--json", type=Path, required=True)
    a = ap.parse_args()
    rows = []
    for run in a.runs:
        for side in ("A", "B"):
            log = run / f"{side}.jsonl"
            if not log.exists():
                continue
            for line in log.read_text().splitlines():
                rec = json.loads(line)
                stem = rec.get("win_dump") if rec.get("event") == "rx" else None
                if not stem or not rec.get("frames"):
                    continue
                stem = str(run / Path(stem).name)
                try:
                    out = replay_window(stem)
                except Exception as e:  # noqa: BLE001
                    out = dict(error=f"{type(e).__name__}: {e}"[:200])
                rows.append(dict(run=run.name, side=side, stem=Path(stem).name, live_frames=rec.get("frames"),
                                 live_snr=rec.get("snr4k_db"), **out))
    a.json.write_text("".join(json.dumps(r) + "\n" for r in rows))
    coh = [r for r in rows if r.get("n_converged")]
    miss = [r for r in coh if r.get("gap") is None]
    back = [r for r in miss if r.get("inburst") is not None]
    both = [r for r in coh if r.get("gap") is not None and r.get("inburst") is not None]
    d = [r["inburst"] - r["gap"] for r in both]
    print(f"{len(rows)} windows with frames; {len(coh)} with a converged coherent frame; {len(miss)} of those without a "
          f"gap report; the in-burst estimate reports on {len(back)} of them")
    if d:
        print(f"where both report ({len(d)}): median inburst - gap {np.median(d):+.2f} dB, p90 |diff| "
              f"{np.percentile(np.abs(d), 90):.2f} dB")
    for r in miss:
        print(f"  {r['run']}/{r['stem']}: live {r['live_frames'][:2]} snr {r['live_snr']} | gap {r.get('gap')} "
              f"inburst {r.get('inburst')}")
    errs = [r for r in rows if r.get("error")]
    if errs:
        print(f"{len(errs)} errors, first: {errs[0]['error']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
