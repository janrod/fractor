#!/usr/bin/env python3
"""One stack-sim run as a timeline: the scheduled SNR, every key-down, the rung each turn used, collisions, slow decodes.

`docs/reference/prd_stack_sim_2026-11-08.md`. Reads only the run's logs (the medium's ground truth and both stations'
forensic logs), so it costs no station CPU. Station times are aligned to the medium's clock by their first key-down.

    python scripts/stacksim/plot_run.py results/stacksim/campaign4_2026-11-08/ramp     # -> plots/stacksim/<run>.png
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

_REPO = Path(__file__).resolve().parents[2]
SLOW_DECODE_S = 2.0


def _last(lines: list[dict], marker: str) -> list[dict]:
    idx = [i for i, e in enumerate(lines) if e.get("event") == marker]
    return lines[idx[-1]:] if idx else lines


def _jsonl(p: Path, marker: str) -> list[dict]:
    return _last([json.loads(line) for line in open(p)], marker) if p.exists() else []


def load(run: Path) -> dict:
    med = _jsonl(run / "medium.jsonl", "serve")
    kd = [e for e in med if e["event"] == "keydown"]
    out = {"kd": kd, "snr": [e for e in med if e["event"] == "snr" and e.get("pairs")],
           "underrun": [e for e in med if e["event"] == "tx_underrun"], "st": {}}
    for name in ("A", "B"):
        ev = _jsonl(run / f"{name}.jsonl", "start")
        tx = [e for e in ev if e.get("event") == "tx"]
        mine = [k for k in kd if k["station"] == name]
        off = (mine[0]["t_start"] - tx[0]["t"]) if mine and tx else 0.0
        out["st"][name] = {
            "tx": [(e["t"] + off, int(e["rung"]), (e.get("frames") or ["?"])[0]) for e in tx],
            "slow": [(e["t"] + off, float(e["decode_s"])) for e in ev
                     if e.get("event") == "turn_timing" and (e.get("decode_s") or 0) >= SLOW_DECODE_S],
        }
    return out


def plot(run: Path, out_png: Path) -> Path:
    d = load(run)
    fig, (ax_snr, ax_kd, ax_rung) = plt.subplots(3, 1, figsize=(13, 7.5), sharex=True,
                                                 gridspec_kw={"height_ratios": [1.2, 0.8, 1.2]})
    colors = {"A": "#2b6cb0", "B": "#c05621"}
    for key in sorted({k for e in d["snr"] for k in e["pairs"]}):
        ax_snr.plot([e["t"] for e in d["snr"]], [e["pairs"].get(key) for e in d["snr"]], lw=1.4,
                    color=colors.get(key[0], "k"), label=f"scheduled SNR {key}")
    ax_snr.set_ylabel("SNR@4k (dB)")
    ax_snr.grid(alpha=0.3)
    ax_snr.legend(loc="upper right", fontsize=8)
    for row, name in enumerate(("A", "B")):
        for k in (k for k in d["kd"] if k["station"] == name):
            ax_kd.broken_barh([(k["t_start"], k["t_end"] - k["t_start"])], (row - 0.35, 0.7), color=colors[name])
    for i, a in enumerate(d["kd"]):
        for b in d["kd"][i + 1:]:
            if a["station"] != b["station"]:
                lo, hi = max(a["t_start"], b["t_start"]), min(a["t_end"], b["t_end"])
                if hi > lo:
                    for ax in (ax_snr, ax_kd, ax_rung):
                        ax.axvspan(lo, hi, color="red", alpha=0.25, lw=0)
    for u in d["underrun"]:
        ax_kd.axvline(u["t"], color="purple", lw=1, ls=":")
    ax_kd.set_yticks([0, 1], ["A key-down", "B key-down"])
    ax_kd.set_ylim(-0.6, 1.6)
    for name, st in d["st"].items():
        ax_rung.scatter([t for t, _r, f in st["tx"]], [r for _t, r, f in st["tx"]], s=18, color=colors[name],
                        marker="o", label=f"{name} transmit rung")
        for t, s in st["slow"]:
            ax_rung.annotate(f"{s:.0f} s decode", (t, 15.3), fontsize=7, color=colors[name], rotation=90,
                             va="top", ha="center")
    ax_rung.set_ylabel("rung (idx)")
    ax_rung.set_ylim(-0.5, 16)
    ax_rung.grid(alpha=0.3)
    ax_rung.legend(loc="upper right", fontsize=8)
    ax_rung.set_xlabel("medium time (s)   ·   red: both stations keyed (collision)   ·   dotted: medium underrun")
    summary = run / "summary.json"
    title = run.name
    if summary.exists():
        s = json.loads(summary.read_text())
        title += (f" — {s.get('snr_ab') or s.get('snr')} / {s.get('snr_ba') or s.get('snr')} dB@4k, "
                  f"{s.get('payload_bytes')} B, bit-exact {s.get('delivered_bit_exact')}")
    fig.suptitle(f"stack-sim {title}", fontsize=10)
    fig.tight_layout()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=120)
    plt.close(fig)
    return out_png


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+")
    a = ap.parse_args(argv)
    for r in a.runs:
        run = Path(r)
        print(plot(run, _REPO / "plots" / "stacksim" / f"{run.parent.name}_{run.name}.png"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
