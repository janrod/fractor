"""Re-decode a saved direction's captures with the shipped receiver or the timing-tracker patch.

The bench records against the SHIPPED receiver, so every capture stays a faithful record of what
the radio pair did. This replays those captures offline through a chosen receiver build, which is
how the `_track_timing` slope gate gets confirmed on data it was never tuned on: the T = 4
threshold was set from 12 twin seeds plus 48 earlier captures, and a threshold validated only on
its own training set is a hypothesis (timing_tracker_defect/README.md section 6).

MODE=ship (default) decodes with the tracked module; MODE=patch injects otalink_patched.py as
modem.otalink BEFORE anything imports it, so the exact proposed diff is what runs -- not a
monkeypatch that might diverge from it.

Env: DIR (a run_direction.py OUTDIR), MODE=ship|patch, CONFIGS_EXTRA=1 to add T/2 n20.
Prints one JSON object per capture plus a tally. Touches no hardware.
"""
import os, sys, glob, json
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODE = os.environ.get("MODE", "ship")
if MODE == "patch":                      # must precede every modem.otalink import
    sys.path.insert(0, os.path.join(HERE, "timing_tracker_defect"))
    import patchedmod                                                      # noqa: F401
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, HERE)

from modem.otalink import OTALinkConfig
from qam_eq_sweep import decode

CONFIGS = [("n6", None, False), ("n12", 12, False), ("T2n6", None, True), ("T2n12", 12, True)]
if os.environ.get("CONFIGS_EXTRA") == "1":
    CONFIGS.append(("T2n20", 20, True))


if __name__ == "__main__":
    d = os.environ["DIR"]
    have = hasattr(OTALinkConfig, "track_slope_t_min")
    if (MODE == "patch") != have:
        sys.exit(f"MODE={MODE} but track_slope_t_min present={have} -- wrong module loaded")
    print(f"# {d}  MODE={MODE}  (track_slope_t_min={'4.0' if have else 'absent'})")

    caps = sorted(glob.glob(os.path.join(d, "conf_r*_t*_rx.npy")))
    if not caps:
        sys.exit(f"no conf_r*_t*_rx.npy captures in {d}")
    rows, tally = [], {}
    print(f"{'rung':>4} {'t':>2}  " + "  ".join(f"{c[0]:>6}" for c in CONFIGS))
    for p in caps:
        base = p[: -len("_rx.npy")]
        tag = os.path.basename(base)
        idx = int(tag.split("_")[1][1:]); t = int(tag.split("_")[2][1:])
        x = np.load(p)
        bits = np.load(base + "_bits.npy").astype(int).tolist()
        row, cells = {"rung": idx, "trial": t, "mode": MODE}, []
        for lab, nt, frac in CONFIGS:
            r, _ = decode(x, idx, bits, nt, frac)
            row[lab] = r; cells.append(f"{r:>6}")
            tally.setdefault((idx, lab), []).append(r == "OK")
        rows.append(row)
        print(f"{idx:>4} {t:>2}  " + "  ".join(cells), flush=True)

    out = os.path.join(d, f"redecode_{MODE}.json")
    json.dump(rows, open(out, "w"), indent=1)
    print(f"\nTally (bit-exact / trials), MODE={MODE}:")
    for idx in sorted({r["rung"] for r in rows}):
        print(f"  rung {idx}: " + "  ".join(
            f"{lab} {sum(tally[(idx, lab)])}/{len(tally[(idx, lab)])}" for lab, _, _ in CONFIGS))
    print(out)
