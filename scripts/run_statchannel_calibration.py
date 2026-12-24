"""Is ``StatChannel`` a model of this PHY? — the instrument, not a gate (todo 1.9, P1 G-7a).

``arq.two_station_sim.StatChannel`` decides whether a frame decodes from a **logistic curve
over the ladder's own floor constant**::

    margin   = snr4k_db - (DEFAULT_LADDER[rung].snr_floor_db + ota_penalty_db)
    p_decode = 1 / (1 + exp(-margin / width_db))

Nothing in that expression was ever measured on the PHY: ``snr_floor_db`` is a design constant,
``ota_penalty_db = 2.5`` is an assumed implementation loss and ``width_db = 1.0`` is an assumed
waterfall steepness. ``arq.fer_surface.FER_SURFACE``, by contrast, **is** measured — 512 blocks
per point on the turbo QAM links — and it covers 8 of the ladder's rungs on two channels.

Where both exist, ``p_decode`` and ``1 - FER`` are the same quantity, so they can be compared.
This script does exactly that and nothing else: it prints, per rung x channel x SNR, the model's
``p_decode`` beside the surface's ``1 - FER``, their difference, and where each crosses 50%. It
**gates nothing** and changes no behaviour — CLAUDE.md's instrument exemption. It is the Research
step whose output the owner's go/no-go on todo 1.9c (replacing the sigmoid with an interpolation
over the surface) should rest on.

Two things it will show, and both are findings rather than defects to fix here:

* the two disagree by up to ~0.5-1.0 in probability at some points, and the model's 50% point
  sits several dB to the right of the measured one — so no tolerance both passes today and is
  worth asserting (which is why todo 1.9's "cross-assert within a stated tolerance" is a NO-GO
  as written);
* **most of the ladder is not on the surface at all**: every rung with ``fer_key is None`` —
  the coherent anchor, the whole floor family and the whole crawl family — has no measured
  column, so "refuse to model a rung without a ``fer_key``" would disable every operating point
  the deep modes exist for.

Every number ``StatChannel`` produces is therefore **`model-sim`** evidence (``docs/RESULTS.md``'s
class list): a statistical surrogate whose decode probability is derived from the ladder's own
floor constants, not measured on the PHY.

Run::

    python scripts/run_statchannel_calibration.py
    python scripts/run_statchannel_calibration.py --out results/statchannel_calibration.json
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np  # noqa: E402

from arq.fer_surface import CHANNELS, FER_SURFACE, SNR_GRID_DB  # noqa: E402
from arq.phy import session_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from arq.two_station_sim import StatChannel  # noqa: E402
from scripts._sweep import write_result  # noqa: E402


def model_p_decode(rung: int, snr4k_db: float, *, ota_penalty_db: float, width_db: float) -> float:
    """``StatChannel``'s decode probability, reproduced from its own two constants.

    Copied from :meth:`arq.two_station_sim.StatChannel.deliver` (its ``margin`` / ``p_decode``
    lines) rather than called through it, because ``deliver`` also draws a random outcome, a
    fade and an SNR estimate — this instrument wants the probability, not a realisation. The
    defaults are read live off the dataclass so a change there breaks the comparison rather
    than silently invalidating it.
    """
    p = DEFAULT_LADDER[rung]
    margin = snr4k_db - (p.snr_floor_db + ota_penalty_db)
    return float(1.0 / (1.0 + np.exp(-margin / width_db)))


def _fifty_percent_point(xs, ys) -> float | None:
    """Linear interpolation of where ``ys`` crosses 0.5, or ``None`` if it never does on grid."""
    for (x0, y0), (x1, y1) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
        if (y0 - 0.5) * (y1 - 0.5) <= 0 and y1 != y0:
            return float(x0 + (0.5 - y0) * (x1 - x0) / (y1 - y0))
    return None


def calibrate(*, ota_penalty_db: float, width_db: float) -> dict:
    """One row per (rung, channel): the model, the surface, and where they part company."""
    rows: list[dict] = []
    unsurfaced: list[dict] = []
    session = set(session_rungs())
    # The WHOLE ladder, not just the session rungs: todo 1.9's "refuse to model a rung with
    # fer_key=None" would apply to every rung any caller can name, and the floor family (9-15)
    # is exactly where that bites hardest.
    for rung in range(len(DEFAULT_LADDER)):
        point = DEFAULT_LADDER[rung]
        if point.mode == "reserved":         # a deleted rung's index names no rung (RESERVED_RATE_IDX)
            continue
        if point.fer_key is None or point.fer_key not in FER_SURFACE:
            unsurfaced.append({"rung": rung, "name": point.name, "session_rung": rung in session,
                               "snr_floor_db": point.snr_floor_db, "fer_key": point.fer_key})
            continue
        for channel in CHANNELS:
            fer = FER_SURFACE[point.fer_key][channel]
            measured = [1.0 - f for f in fer]
            modelled = [model_p_decode(rung, s, ota_penalty_db=ota_penalty_db,
                                       width_db=width_db) for s in SNR_GRID_DB]
            diffs = [m - x for m, x in zip(modelled, measured)]
            i_worst = int(np.argmax(np.abs(diffs)))
            fifty_model = _fifty_percent_point(SNR_GRID_DB, modelled)
            fifty_meas = _fifty_percent_point(SNR_GRID_DB, measured)
            rows.append({
                "rung": rung, "name": point.name, "fer_key": point.fer_key,
                "channel": channel, "snr_floor_db": point.snr_floor_db,
                "snr_grid_db": list(SNR_GRID_DB),
                "p_decode_model": [round(v, 4) for v in modelled],
                "p_decode_measured": [round(v, 4) for v in measured],
                "diff": [round(v, 4) for v in diffs],
                "max_abs_diff": round(float(np.max(np.abs(diffs))), 4),
                "max_abs_diff_snr_db": SNR_GRID_DB[i_worst],
                "fifty_pct_model_db": fifty_model,
                "fifty_pct_measured_db": fifty_meas,
                "fifty_pct_offset_db": (None if (fifty_model is None or fifty_meas is None)
                                        else round(fifty_model - fifty_meas, 2)),
                "evidence": "model-sim",
            })
    return {"rows": rows, "unsurfaced": unsurfaced}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    defaults = StatChannel(snr_ab=0.0, snr_ba=0.0)
    ap.add_argument("--ota-penalty-db", type=float, default=defaults.ota_penalty_db)
    ap.add_argument("--width-db", type=float, default=defaults.width_db)
    ap.add_argument("--out", default="results/statchannel_calibration.json")
    args = ap.parse_args(argv)

    rec = calibrate(ota_penalty_db=args.ota_penalty_db, width_db=args.width_db)
    rows, unsurfaced = rec["rows"], rec["unsurfaced"]

    print("StatChannel vs the measured FER surface — an INSTRUMENT, gates nothing")
    print(f"  model: p_decode = sigmoid((snr - (snr_floor_db + {args.ota_penalty_db})) / "
          f"{args.width_db})   [model-sim]")
    print(f"  reference: 1 - FER_SURFACE, 512 blocks/point on the turbo QAM links   [sim]")
    print(f"\n{'rung':>4} {'name':<30} {'chan':<9} {'max|diff|':>10} {'@SNR':>6} "
          f"{'50% model':>10} {'50% meas':>9} {'offset':>7}")
    for r in rows:
        fm = "  n/a" if r["fifty_pct_model_db"] is None else f"{r['fifty_pct_model_db']:5.1f}"
        fx = "  n/a" if r["fifty_pct_measured_db"] is None else f"{r['fifty_pct_measured_db']:5.1f}"
        off = "  n/a" if r["fifty_pct_offset_db"] is None else f"{r['fifty_pct_offset_db']:+6.1f}"
        print(f"{r['rung']:>4} {r['name']:<30} {r['channel']:<9} {r['max_abs_diff']:>10.3f} "
              f"{r['max_abs_diff_snr_db']:>6.0f} {fm:>10} {fx:>9} {off:>7}")

    if rows:
        worst = max(rows, key=lambda r: r["max_abs_diff"])
        offs = [r["fifty_pct_offset_db"] for r in rows if r["fifty_pct_offset_db"] is not None]
        print(f"\n  worst disagreement: {worst['max_abs_diff']:.3f} in probability "
              f"(rung {worst['rung']} {worst['name']}, {worst['channel']}, "
              f"{worst['max_abs_diff_snr_db']:+.0f} dB@4k)")
        if offs:
            print(f"  50%-point offset (model - measured): {min(offs):+.1f} .. {max(offs):+.1f} dB "
                  f"over {len(offs)} of {len(rows)} rows where both cross on grid")
    print(f"\n  UNSURFACED: {len(unsurfaced)} of {len(DEFAULT_LADDER)} ladder rungs have "
          f"fer_key = None and cannot be compared at all "
          f"({sum(u['session_rung'] for u in unsurfaced)} of them selectable in a session):")
    for u in unsurfaced:
        print(f"    rung {u['rung']:>2} {u['name']:<32} floor {u['snr_floor_db']:+.0f} dB@4k"
              f"{'  [session rung]' if u['session_rung'] else ''}")
    print("  Those include the coherent anchor and the whole crawl family, which is why "
          "'refuse to\n  model a rung with fer_key=None' (todo 1.9) cannot land as written.")

    write_result(args.out, {
        "task": "StatChannel calibration against the measured FER surface (todo 1.9 / P1 G-7a)",
        "operating_point": {
            "ota_penalty_db": args.ota_penalty_db, "width_db": args.width_db,
            "snr_grid_db": list(SNR_GRID_DB), "channels": list(CHANNELS),
            "model": "p_decode = sigmoid((snr4k_db - (snr_floor_db + ota_penalty_db)) / width_db)",
            "reference": "1 - arq.fer_surface.FER_SURFACE (512 blocks/point)",
        },
        "rows": rows,
        "unsurfaced_rungs": unsurfaced,
        "gates": "none — this is an instrument (CLAUDE.md's instrument exemption)",
    }, evidence="model-sim")
    print(f"\n  -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
