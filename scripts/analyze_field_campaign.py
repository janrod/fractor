"""Tabulate a field campaign from station JSONL logs, and overlay it on the sim curve.

Station v0.03 writes one JSONL record per key-down plus a session summary (`--log`). This
reads any number of those files and produces the campaign table: for each run, the power, the
measured SNR, the rung the ladder actually chose, delivered goodput, and whether the session
closed.

The point of the sweep is that **transmit power is an SNR axis**. Dropping 4 W → 1 W is 6 dB,
so a power sweep walks the link down its own breakpoint curve on a real path — the same curve
`docs/RESULTS.md` reports from simulation. Putting the two side by side is the whole reason
the campaign exists; a run that only says "it worked at 4 W" cannot be compared to anything.

    python scripts/analyze_field_campaign.py logs/*.jsonl
    python scripts/analyze_field_campaign.py logs/*.jsonl --by tag
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arq.rate_control import DEFAULT_LADDER  # noqa: E402


def load(paths):
    """Read JSONL records, tolerating partial lines from a session killed mid-write."""
    recs = []
    for p in paths:
        for line in Path(p).read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return recs


def sessions(recs):
    """Group records into runs keyed by (tag, role). One summary record closes each run."""
    runs = defaultdict(lambda: {"tx": [], "rx": [], "summary": None, "start": None})
    for r in recs:
        key = (r.get("tag", ""), r.get("role", ""), r.get("watts"), r.get("distance_m"))
        ev = r.get("event")
        if ev in ("tx", "rx"):
            runs[key][ev].append(r)
        elif ev == "session":
            runs[key]["summary"] = r
        elif ev == "start":
            runs[key]["start"] = r
    return runs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+", help="station --log JSONL files")
    ap.add_argument("--by", default="watts", choices=["watts", "tag", "distance_m"],
                    help="sort key for the table")
    args = ap.parse_args(argv)

    recs = load(args.logs)
    if not recs:
        print("no records found", file=sys.stderr)
        return 1
    runs = sessions(recs)

    rows = []
    for (tag, role, watts, dist), r in runs.items():
        # Only windows that DECODED something: on a silent window the estimator measures
        # noise-vs-noise garbage (a +20 dB session once tabulated as −3.2 dB because eight
        # empty windows outvoted two real decodes — 2026-08-28 field data).
        rx = [x for x in r["rx"]
              if x.get("snr4k_db") is not None and x.get("heard", 0) > 0]
        snrs = [x["snr4k_db"] for x in rx]
        rungs = sorted({x["rung"] for x in r["tx"]})
        s = r["summary"] or {}
        heard = sum(x.get("heard", 0) for x in r["rx"])
        slots = sum(x.get("slots", 0) for x in r["rx"])
        rows.append({
            "tag": tag, "role": role, "watts": watts, "distance_m": dist,
            "snr_mean": (sum(snrs) / len(snrs)) if snrs else None,
            "snr_min": min(snrs) if snrs else None,
            "rungs": rungs,
            "top_bps": max((DEFAULT_LADDER[i].info_bps for i in rungs), default=0.0),
            "keydowns": s.get("keydowns"), "goodput_bps": s.get("goodput_bps"),
            "delivered": s.get("delivered_bytes"), "done": s.get("done"),
            "retransmits": s.get("retransmits"), "combines": s.get("combines"),
            "rescues": s.get("anchor_rescues"),
            "frame_hit": (heard / slots) if slots else None,
            "pinned": s.get("pinned"), "t2": s.get("t2"),
        })

    rows.sort(key=lambda x: (x.get(args.by) is None, x.get(args.by)), reverse=args.by == "watts")

    print(f"{'tag':<18} {'W':>4} {'dist':>6} {'SNR@4k':>8} {'min':>6} {'rungs':>12} "
          f"{'top bps':>8} {'goodput':>8} {'kd':>3} {'rtx':>4} {'close':>5}")
    for x in rows:
        snr = f"{x['snr_mean']:+.1f}" if x["snr_mean"] is not None else "  --"
        mn = f"{x['snr_min']:+.1f}" if x["snr_min"] is not None else "  --"
        print(f"{x['tag'][:18]:<18} {x['watts'] or 0:>4.0f} {x['distance_m'] or 0:>6.0f} "
              f"{snr:>8} {mn:>6} {str(x['rungs']):>12} {x['top_bps']:>8.0f} "
              f"{(x['goodput_bps'] or 0):>8.1f} {x['keydowns'] or 0:>3} "
              f"{x['retransmits'] or 0:>4} {str(x['done']):>5}")

    closed = [x for x in rows if x["done"]]
    if closed:
        worst = min(closed, key=lambda x: x["snr_mean"] if x["snr_mean"] is not None else 1e9)
        print(f"\nlowest SNR that still closed cleanly: {worst['snr_mean']:+.1f} dB@4k "
              f"at {worst['watts']:.0f} W / {worst['distance_m']:.0f} m ({worst['tag']})")
    failed = [x for x in rows if x["done"] is False]
    if failed:
        best = max(failed, key=lambda x: x["snr_mean"] if x["snr_mean"] is not None else -1e9)
        print(f"highest SNR that FAILED to close:     {best['snr_mean']:+.1f} dB@4k "
              f"at {best['watts']:.0f} W ({best['tag']})")
        print("  -> the breakpoint is bracketed between those two rows.")
    else:
        print("no run failed to close: the breakpoint is BELOW the lowest power tested, so "
              "the sweep did not reach it. Add attenuation or distance rather than reporting "
              "a floor the campaign never found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
