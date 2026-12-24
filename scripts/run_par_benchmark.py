#!/usr/bin/env python3
"""Run the par benchmark — full-stack delivered-goodput sweeps vs the incumbents (WS0.4).

One command, one JSON (``results/par_benchmark.json``), and overlay plots against the PACTOR-4
/ VARA reference curves (``plots/par/``). The sweeps run on the wall-clock two-station sim
(:mod:`arq.wallclock_sim`) so every number is wall-clock-honest — delivered bytes over the
*virtual* session seconds the whole exchange took, not a per-burst wire rate.

**This baselines the DEFECTIVE T1 timing layer (pre-WS2).** The delivered goodput here is far
below the raw rung rate and the incumbent peaks BY DESIGN — that gap is the timing tax the WS2
streaming receive removes, and this run is the baseline the uplift is measured against. Read
the overlay as "here is the tax", not "here is where we stand versus VARA" (module docstring of
:mod:`arq.par_bench`).

Usage::

    # smoke: tiny grid, <10 min on this box, what the test exercises
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        .venv/bin/python scripts/run_par_benchmark.py --smoke

    # full overnight grid (the orchestrator runs this; prints a runtime estimate first)
    OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \\
        .venv/bin/python scripts/run_par_benchmark.py --full --plot

    # a single family, or an estimate-only dry run
    ... scripts/run_par_benchmark.py --smoke --family goodput_vs_snr
    ... scripts/run_par_benchmark.py --estimate-only

The four families (see :mod:`arq.par_bench`): goodput_vs_snr, establishment_vs_snr,
dip_survival, cycle_vs_burst.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Pin BLAS threads before importing numpy (CLAUDE.md: 2.4x on an identical workload; the sim's
# per-burst turbo decode is BLAS-heavy and the smoke leg alone is ~20 sessions).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import warnings  # noqa: E402

# The persistent session fade (fixup #5) realises the whole session at a modest fade rate, which
# resolves the Doppler well — so the "Doppler spectrum under-resolved" warning should no longer
# fire on the par-benchmark path. Kept as a defensive filter (a very short session span could
# still trip it) so the sweep output stays readable; the fade-realisation note is in the JSON.
warnings.filterwarnings("ignore", message="Doppler spectrum under-resolved")

from arq.par_bench import (  # noqa: E402
    FULL,
    SMOKE,
    cycle_vs_burst,
    dip_survival,
    establishment_vs_snr,
    estimate_full_runtime_ratio,
    goodput_vs_snr,
    paired_cycle_vs_burst,
    paired_goodput_vs_snr,
    run_all,
    run_paired,
)

_FAMILIES = {
    "goodput_vs_snr": goodput_vs_snr,
    "establishment_vs_snr": establishment_vs_snr,
    "dip_survival": dip_survival,
    "cycle_vs_burst": cycle_vs_burst,
}

# The WS2 paired families (stage 2.6): each point through BOTH receive models for a direct
# legacy-vs-streaming uplift ratio (--paired).
_PAIRED_FAMILIES = {
    "paired_goodput_vs_snr": paired_goodput_vs_snr,
    "paired_cycle_vs_burst": paired_cycle_vs_burst,
}


def _print_paired_summary(name: str, fam: dict) -> None:
    """A terse digest of a paired family — the WS2 uplift headline (legacy vs streaming)."""
    print(f"\n-- {name} (WS2 uplift: streaming vs OUR OWN legacy T1 defect) --")
    if name == "paired_goodput_vs_snr":
        print(f"  {'profile':14s} {'SNR':>5} {'cpu':>4} {'n':>2} "
              f"{'leg_gp':>8} {'str_gp':>8} {'gp×':>6}  "
              f"{'leg_cyc':>7} {'str_cyc':>7} {'cyc×':>6}  {'leg_to':>6} {'str_to':>6}")
        for p in fam["points"]:
            lg, sg = p["legacy_goodput_bps"]["median"], p["streaming_goodput_bps"]["median"]
            lc, sc = p["legacy_cycle_s"]["median"], p["streaming_cycle_s"]["median"]
            gr = p["goodput_ratio"].get("median", 0.0)
            cr = p["cycle_ratio"].get("median", 0.0)
            print(f"  {p['profile']:14s} {p['snr4k_db']:>5.0f} {p['cpu_factor']:>4.0f} "
                  f"{p['trials']:>2} {lg:>8.1f} {sg:>8.1f} {gr:>6.2f}  "
                  f"{lc:>7.2f} {sc:>7.2f} {cr:>6.2f}  "
                  f"{p['legacy_timeouts_total']:>6} {p['streaming_timeouts_total']:>6}")
    elif name == "paired_cycle_vs_burst":
        print(f"  {'burst':>5} {'cpu':>4} {'leg_cyc':>8} {'str_cyc':>8} {'cyc×':>6}  "
              f"{'leg_shr':>8} {'str_shr':>8}  {'leg_to':>6} {'str_to':>6} {'regr?':>6}")
        for p in fam["points"]:
            lc, sc = p["legacy_cycle_s"]["median"], p["streaming_cycle_s"]["median"]
            cr = p["cycle_ratio"].get("median", 0.0)
            ls = p["legacy_payload_share_cycle"]["median"]
            ss = p["streaming_payload_share_cycle"]["median"]
            print(f"  {p['burst']:>5} {p['cpu_factor']:>4.0f} {lc:>8.2f} {sc:>8.2f} {cr:>6.2f}  "
                  f"{ls:>8.3f} {ss:>8.3f}  {p['legacy_timeouts_total']:>6} "
                  f"{p['streaming_timeouts_total']:>6} "
                  f"{str(p['delivery_regressed_any']):>6}")


def _load_incumbents() -> dict | None:
    """The incumbent reference record for the overlay plots (0.3), or ``None`` if unavailable."""
    try:
        from scripts.incumbent_reference import build_record
        return build_record()
    except Exception as exc:  # pragma: no cover - overlay is optional
        print(f"  (incumbent reference unavailable, skipping overlay: {exc})", file=sys.stderr)
        return None


def _print_family_summary(name: str, fam: dict) -> None:
    """A terse human-readable digest of a family's points (the JSON carries the full detail)."""
    print(f"\n-- {name} --")
    if name == "goodput_vs_snr":
        # Median over the seed sweep (fixup #6); wire goodput vs uncompressed incumbents (#2).
        print(f"  {'profile':16s} {'SNR':>5} {'cpu':>4} {'n':>2} {'gp(med)':>8} {'wire':>7} "
              f"{'comp':>5} {'cycle':>6} {'rungs':>10} exact%")
        for p in fam["points"]:
            gp, wgp = p["goodput_bps"], p["wire_goodput_bps"]
            print(f"  {p['profile']:16s} {p['snr4k_db']:>5.0f} {p['cpu_factor']:>4.0f} "
                  f"{p['trials']:>2} {gp['median']:>8.1f} {wgp['median']:>7.1f} "
                  f"{p['compression_ratio']:>5.2f} {p['median_cycle_s']:>6.2f} "
                  f"{str(p['rungs_used']):>10} {p['bit_exact_rate']:.2f}")
    elif name == "establishment_vs_snr":
        print(f"  {'SNR':>6} {'trials':>7} {'p_established':>13}  (both ends: CONNECT+CONNECT_ACK)")
        for p in fam["points"]:
            print(f"  {p['snr4k_db']:>6.1f} {p['trials']:>7} {p['p_established']:>13.3f}")
    elif name == "dip_survival":
        print(f"  trajectory: {fam['operating_point']['trajectory']}")
        print(f"  held = alive past 2/3 traj AND post-dip delivery > 0 (fixup #4)")
        for p in fam["points"]:
            pdd = p["post_dip_delivered_bytes"]
            print(f"  cpu={p['cpu_factor']:>3.0f}  held_rate={p['held_rate']:.2f}  "
                  f"post_dip_bytes(med)={pdd['median']:>4.0f}  "
                  f"frac(med)={p['delivered_fraction']['median']:.2f}  "
                  f"both_done_rate={p['both_done_rate']:.2f}")
    elif name == "cycle_vs_burst":
        # Both share denominators (fixup #7): keyed-airtime and full-session-time.
        print(f"  {'burst':>5} {'cpu':>4} {'cycle_s':>8} {'share_keyed':>12} "
              f"{'share_sess':>11}  (compare share_sess to VARA 85%)")
        for p in fam["points"]:
            cyc = p["median_cycle_s"]["median"]
            sk = p["payload_share_keyed"]["median"]
            ss = p["payload_share_session"]["median"]
            print(f"  {p['burst']:>5} {p['cpu_factor']:>4.0f} {cyc:>8.2f} "
                  f"{sk:>12.3f} {ss:>11.3f}")


def _plot_goodput_overlay(record: dict, incumbents: dict | None, out_dir: Path) -> None:
    """Overlay Fractor's measured goodput-vs-SNR on the incumbent curves.

    The incumbents' evidence-class caveats (their-spec / third-party / SNR-estimated) are
    printed on the plot, per 0.3's flags; Fractor's curve is stamped as the DEFECTIVE-T1
    baseline so no reader mistakes it for a par claim.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fam = record["families"].get("goodput_vs_snr")
    if fam is None:
        return
    fig, ax = plt.subplots(figsize=(9.5, 6.2))

    # Fractor curves, one line per profile at cpu_factor=1.0 (M4-class; the Pi leg is in JSON).
    # Greens/teals, kept distinct from the incumbents' blue (P4) and orange (VARA) so the two
    # families never visually merge in the legend. We plot the WIRE (on-air, compressed) goodput
    # median (fixup #2) — the like-for-like line against the UNCOMPRESSED incumbent curves — with
    # the seed-sweep min/max as a shaded band (fixup #6) so the reader sees it is not a singleton.
    frac_colors = ["tab:green", "tab:cyan", "tab:olive", "seagreen", "teal", "darkgreen"]
    pts = [p for p in fam["points"] if p["cpu_factor"] == 1.0]
    profiles = sorted({p["profile"] for p in pts})
    for i, prof in enumerate(profiles):
        rows = sorted((p for p in pts if p["profile"] == prof), key=lambda r: r["snr4k_db"])
        xs = [r["snr4k_db"] for r in rows]
        ys = [r["wire_goodput_bps"]["median"] / 1000.0 for r in rows]
        lo = [r["wire_goodput_bps"]["min"] / 1000.0 for r in rows]
        hi = [r["wire_goodput_bps"]["max"] / 1000.0 for r in rows]
        color = frac_colors[i % len(frac_colors)]
        ax.plot(xs, ys, marker="o", markersize=5, linewidth=1.8, color=color,
                label=f"Fractor {prof} WIRE goodput (sim; DEFECTIVE-T1; median of seeds)")
        ax.fill_between(xs, lo, hi, color=color, alpha=0.15)

    # Incumbent overlay.
    if incumbents is not None:
        vara = incumbents["vara_hf"]
        vsnr = [r["snr_db"] for r in vara["snr_vs_rate_curve"]]
        vbps = [r["net_bps"] / 1000.0 for r in vara["snr_vs_rate_curve"]]
        ax.plot(vsnr, vbps, color="tab:orange", linewidth=2.0, marker="s", markersize=4,
                label="VARA HF net rate/level (their-spec; SNR ESTIMATED from gauge conversion)")
        p4 = incumbents["pactor4"]["snr_vs_rate_curve"][0]
        ax.scatter([p4["snr_db"]], [p4["net_bps"] / 1000.0], color="tab:blue", s=110, zorder=5,
                   label=f"PACTOR-4 {p4['net_bps']} bps @ +{p4['snr_db']:.0f} dB "
                         f"(their-spec, uncompressed)")

    ax.set_xlabel("SNR @ 4 kHz reference bandwidth (dB)", fontsize=11)
    ax.set_ylabel("Delivered goodput (kbps)", fontsize=11)
    ax.set_title(
        "Par benchmark — delivered goodput vs SNR (Fractor sim vs incumbents)\n"
        "Fractor = DEFECTIVE-T1 baseline (pre-WS2); the gap to the incumbents is the "
        "timing tax WS2 removes",
        fontsize=10)
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=7.2, loc="upper left")
    ax.set_xlim(-22, 26)
    fig.text(0.01, 0.01,
             "Evidence: Fractor=sim/wall-clock (their side carries a decade of on-air "
             "hardening ours does not). VARA SNR axis ESTIMATED (gauge->SNR@4k, +/-1-2 dB, "
             "not spec). Incumbent rates UNCOMPRESSED — so the Fractor line here is WIRE (on-air, "
             "compressed) goodput = wire bytes*8 / virtual session seconds, the like-for-like "
             "figure; the delivered (post-decompress) rate is higher by the realised compression "
             "ratio (~2.1x at 600 B) and is in the JSON. Band = seed-sweep min/max.",
             fontsize=6.4, color="gray", wrap=True)
    plt.tight_layout(rect=[0, 0.05, 1, 1])
    out = out_dir / "par_goodput_vs_snr.png"
    plt.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  plot -> {out}", file=sys.stderr)


def _plot_cycle_overlay(record: dict, incumbents: dict | None, out_dir: Path) -> None:
    """Cycle time + payload-airtime share vs burst, with the incumbent cycle references."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fam = record["families"].get("cycle_vs_burst")
    if fam is None:
        return
    pts = [p for p in fam["points"] if p["cpu_factor"] == 1.0]
    if not pts:
        return
    pts = sorted(pts, key=lambda r: r["burst"])
    bursts = [p["burst"] for p in pts]
    cycles = [p["median_cycle_s"]["median"] for p in pts]
    # Both share denominators (fixup #7): keyed-airtime (excludes dead time) and full-session
    # time (the like-for-like vs VARA's 85% = data/full-cycle).
    shares_keyed = [p["payload_share_keyed"]["median"] * 100.0 for p in pts]
    shares_sess = [p["payload_share_session"]["median"] * 100.0 for p in pts]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.6))
    ax1.plot(bursts, cycles, marker="o", color="tab:green", linewidth=1.8,
             label="Fractor cycle (sim, M4-class; DEFECTIVE-T1; median of seeds)")
    if incumbents is not None:
        ax1.axhline(incumbents["vara_hf"]["arq"]["cycle_s"], color="tab:orange",
                    linestyle="--", label="VARA cycle 6.07 s (their-spec)")
        ax1.axhline(incumbents["pactor4"]["arq"]["cycle_s"], color="tab:blue",
                    linestyle="--", label="PACTOR-4 cycle 1.25 s (synchronous, not chased)")
    ax1.axhline(3.0, color="gray", linestyle=":", label="WS7 target <=3 s @ burst 1")
    ax1.set_xlabel("burst size (frames/key-down)")
    ax1.set_ylabel("median cycle (s)")
    ax1.set_xscale("log", base=2)
    ax1.set_title("Cycle vs burst")
    ax1.grid(True, alpha=0.3)
    ax1.legend(fontsize=7)

    ax2.plot(bursts, shares_sess, marker="s", color="tab:purple", linewidth=1.8,
             label="payload share / FULL SESSION (like-for-like vs VARA 85%)")
    ax2.plot(bursts, shares_keyed, marker="^", color="tab:pink", linewidth=1.4, linestyle="--",
             label="payload share / KEYED airtime (~2.4x more generous)")
    if incumbents is not None:
        # VARA's 85% is data/full-cycle — the denominator that matches shares_sess (fixup #7).
        vara = incumbents["vara_hf"]["arq"]
        vara_share = 100.0 * vara["data_frame_ms"] / vara["cycle_ms"]
        ax2.axhline(vara_share, color="tab:orange", linestyle="--",
                    label=f"VARA {vara_share:.0f}% = data/FULL-CYCLE (their-spec)")
    ax2.axhline(70.0, color="gray", linestyle=":",
                label="WS7 target >=70% @ burst >=8 (vs SESSION denominator)")
    ax2.set_xlabel("burst size (frames/key-down)")
    ax2.set_ylabel("payload airtime share (%)")
    ax2.set_xscale("log", base=2)
    ax2.set_ylim(0, 100)
    ax2.set_title("Payload-airtime share vs burst (two denominators; fixup #7)")
    ax2.grid(True, alpha=0.3)
    ax2.legend(fontsize=6.5)

    fig.suptitle("Par benchmark — cadence (DEFECTIVE-T1 baseline; WS2 streaming receive is the "
                 "fix)", fontsize=10)
    plt.tight_layout(rect=[0, 0, 1, 0.96])
    out = out_dir / "par_cycle_vs_burst.png"
    plt.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"  plot -> {out}", file=sys.stderr)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    grp = ap.add_mutually_exclusive_group()
    grp.add_argument("--smoke", action="store_true",
                     help="tiny grid, <10 min on this box (the test's config)")
    grp.add_argument("--full", action="store_true",
                     help="the overnight grid (the orchestrator runs this)")
    ap.add_argument("--family", choices=sorted(_FAMILIES), default=None,
                    help="run only one family (default: all four)")
    # WS2 stage 2.6 receive-model selection.
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--paired", action="store_true",
                      help="WS2 uplift: run each point through BOTH receive models (legacy AND "
                           "streaming) for a direct legacy-vs-streaming ratio (paired families)")
    mode.add_argument("--streaming", action="store_true",
                      help="run the standard families on the STREAMING receive path (post-WS2)")
    mode.add_argument("--legacy", action="store_true",
                      help="run the standard families on the LEGACY full-window path (the "
                           "pre-WS2 T1-defective baseline; this is the default)")
    ap.add_argument("--plot", action="store_true", help="write overlay plots to plots/par/")
    ap.add_argument("--estimate-only", action="store_true",
                    help="run the SMOKE leg, print the FULL-runtime estimate, and exit")
    ap.add_argument("--out", default=None,
                    help="output JSON path (default: results/par_benchmark[_paired].json)")
    args = ap.parse_args(argv)

    import time

    cfg = FULL if args.full else SMOKE
    mode = "FULL" if args.full else "SMOKE"
    streaming = bool(args.streaming)
    receive_label = ("PAIRED (legacy + streaming)" if args.paired
                     else "STREAMING (post-WS2)" if streaming
                     else "LEGACY (pre-WS2, T1-defective baseline)")
    out_default = ("results/par_benchmark_paired.json" if args.paired
                   else "results/par_benchmark.json")
    out_path = Path(args.out) if args.out else Path(out_default)

    print(f"=== par benchmark [{mode}] — wall-clock sim vs incumbents ===")
    print(f"    receive model: {receive_label}")
    if args.paired:
        print("    WS2 UPLIFT: each point runs BOTH receive models — the direct legacy-vs-"
              "streaming\n    ratio the whole workstream exists to produce. Streaming vs OUR OWN "
              "legacy T1\n    defect, NOT vs the incumbents; pre-WS4 (anchor cycle still airtime-"
              "bound > 3 s).")
    else:
        print("    NOTE: legacy baselines the DEFECTIVE T1 timing layer (pre-WS2); the gap to the "
              "\n    incumbent peaks is the timing tax WS2 removes. --paired measures the removal.")

    if args.estimate_only:
        print("\n-- estimate-only: running the SMOKE leg to extrapolate the FULL cost --")
        smoke_rec = run_all(SMOKE)
        est = estimate_full_runtime_ratio(smoke_rec, FULL, SMOKE)
        print(json.dumps(est, indent=2))
        return 0

    # ---- the WS2 paired path: both receive models per point, a direct uplift ratio -------- #
    if args.paired:
        if args.family:
            paired_name = ("paired_goodput_vs_snr" if args.family == "goodput_vs_snr"
                           else "paired_cycle_vs_burst" if args.family == "cycle_vs_burst"
                           else None)
            if paired_name is None:
                print(f"  --paired only covers goodput_vs_snr / cycle_vs_burst; "
                      f"{args.family!r} has no paired form.", file=sys.stderr)
                return 2
            record = {
                "schema_version": "1.0.0", "generated_by": "scripts/run_par_benchmark.py",
                "label": cfg.label, "kind": "paired_ws2_uplift",
                "config": {k: (list(v) if isinstance(v, tuple) else v)
                           for k, v in cfg.__dict__.items()},
                "families": {}, "wall_seconds_by_family": {},
            }
            t0 = time.time()
            record["families"][paired_name] = _PAIRED_FAMILIES[paired_name](cfg)
            record["wall_seconds_by_family"][paired_name] = round(time.time() - t0, 2)
        else:
            record = run_paired(cfg)
        for name, fam in record["families"].items():
            _print_paired_summary(name, fam)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(record, indent=2))
        print(f"\n  JSON -> {out_path}")
        total_wall = sum(record.get("wall_seconds_by_family", {}).values())
        print(f"\n  wall time this run: {total_wall:.1f} s ({total_wall/60:.1f} min)  "
              f"[a RATIO reference for the orchestrator; not read into any uplift number]")
        return 0

    # ---- the single-mode path (legacy or streaming) --------------------------------------- #
    # goodput_vs_snr / cycle_vs_burst take a streaming flag; the other two are model-agnostic
    # (establishment / dip are handshake / hold scenarios that WS2's timing change does not alter
    # in a way the family measures), so they always run their standard form.
    def _run_family(name: str) -> dict:
        fn = _FAMILIES[name]
        if name in ("goodput_vs_snr", "cycle_vs_burst"):
            return fn(cfg, streaming=streaming)
        return fn(cfg)

    if args.family:
        record = {
            "schema_version": "1.0.0", "generated_by": "scripts/run_par_benchmark.py",
            "label": cfg.label, "receive_mode": "streaming" if streaming else "legacy",
            "config": {k: (list(v) if isinstance(v, tuple) else v)
                       for k, v in cfg.__dict__.items()},
            "families": {}, "wall_seconds_by_family": {},
        }
        t0 = time.time()
        record["families"][args.family] = _run_family(args.family)
        record["wall_seconds_by_family"][args.family] = round(time.time() - t0, 2)
    else:
        record = {
            "schema_version": "1.0.0", "generated_by": "scripts/run_par_benchmark.py",
            "label": cfg.label, "receive_mode": "streaming" if streaming else "legacy",
            "config": {k: (list(v) if isinstance(v, tuple) else v)
                       for k, v in cfg.__dict__.items()},
            "families": {}, "wall_seconds_by_family": {},
        }
        for name in _FAMILIES:
            t0 = time.time()
            record["families"][name] = _run_family(name)
            record["wall_seconds_by_family"][name] = round(time.time() - t0, 2)

    # Runtime estimate for the full sweep, extrapolated from THIS run (a ratio, per CLAUDE.md).
    if not args.full:
        record["full_runtime_estimate"] = estimate_full_runtime_ratio(record, FULL, cfg)
    record["watterson_fidelity_note"] = (
        "Fade realisation (fixup #5): the faded profiles are now realised ONCE per session on the "
        "timeline clock (par_bench._SessionFade) and indexed by window t0, so the fade is "
        "continuous across turns and realises its LABELLED Doppler process — NOT the prior "
        "block-iid Rayleigh re-seeded per capture (which gave retransmissions free time diversity "
        "and under-resolved the Doppler on short windows). The 0.2 make_profile fixture itself is "
        "unchanged and correct on long records; the persistent-fade bridge lives in par_bench."
    )

    for name, fam in record["families"].items():
        _print_family_summary(name, fam)

    # Emit JSON.
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(record, indent=2))
    print(f"\n  JSON -> {out_path}")

    # Overlay plots.
    if args.plot:
        incumbents = _load_incumbents()
        plot_dir = Path("plots/par")
        plot_dir.mkdir(parents=True, exist_ok=True)
        _plot_goodput_overlay(record, incumbents, plot_dir)
        _plot_cycle_overlay(record, incumbents, plot_dir)

    # Honest runtime note.
    total_wall = sum(record.get("wall_seconds_by_family", {}).values())
    print(f"\n  wall time this run: {total_wall:.1f} s ({total_wall/60:.1f} min)  "
          f"[a RATIO reference for the orchestrator; not read into any goodput number]")
    if "full_runtime_estimate" in record:
        est = record["full_runtime_estimate"]
        print(f"  FULL-sweep estimate (lower bound): "
              f"{est['total_est_full_wall_s_lower_bound']:.0f} s "
              f"({est['total_est_full_wall_s_lower_bound']/60:.1f} min), "
              f"~{est['overall_ratio_lower_bound']}x this smoke leg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
