#!/usr/bin/env python3
"""Read a sounding campaign's captures and say what they mean.

Consumes the JSONL written by `scripts/run_sounding_campaign.py` and answers the
two questions the campaign exists to ask (`docs/reference/prd_channel_sounding.md`):

1. **Does Doppler spread vary with path geometry the way the fixed CCIR profiles
   imply it does not?** Grouped by path, against the shipped profile bands.
2. **Does a path hold still?** The same path across rounds — the nonstationarity
   row, which no single capture can touch.

    python3 scripts/analyze_sounding_campaign.py results/sounding_campaign/captures.jsonl

Reporting discipline (CLAUDE.md): a single capture is a hypothesis. Every figure
here carries its sample count, and a path with one usable capture is printed as
one capture, never as a measurement of that path.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modem.carrier_channel import (  # noqa: E402
    shift_standard_error_hz,
    spread_precision,
)

# Floor on how well a Doppler SHIFT can be known, beyond the estimator's own
# scatter. Receiver tuning granularity, residual clock error and the analysis's
# own nominal-frequency assumption all land here, and none of them shrink with
# more fades. The bound comes from the data: on a quiet mid-latitude path with a
# GPS-disciplined receiver and an atomic transmitter, the carrier peak sat
# +0.023 Hz from nominal over 180 s. Taking 0.03 Hz as the floor keeps the
# statistical error from claiming precision the setup cannot deliver — without
# it, a 400 s capture with 2000 fades reports a 0.004 Hz error and "264 sigma",
# which is arithmetic rather than measurement.
SHIFT_SYSTEMATIC_HZ = 0.03

# The shipped profiles, for comparison only. These are ITU-R/CCIR *test
# conditions*, not measured statistics — the point of the campaign is to find
# out how a real path sits against them, not to assume one of them is right.
PROFILE_BANDS = [
    ("good", 0.1),
    ("moderate", 0.5),
    ("poor", 1.0),
    ("flutter", 10.0),
    ("disturbed", 30.0),
]


def nearest_profile(spread_hz: float) -> str:
    """The shipped profile whose Doppler figure is closest, in log terms.

    Log distance because these span 0.1-30 Hz: on a linear scale every
    measurement below 1 Hz would collapse onto `good`.
    """
    import math
    best, best_d = None, None
    for name, fd in PROFILE_BANDS:
        d = abs(math.log10(max(spread_hz, 1e-4)) - math.log10(fd))
        if best_d is None or d < best_d:
            best, best_d = name, d
    return best


# Colors from the data-viz reference palette (slot 1 blue, plus ink tokens).
# Deliberately NOT eight categorical hues: the all-pairs colorblind test caps a
# scatter at three slots, and identity here is carried by the axis label and the
# panel title anyway. A hue per receiver would be decoration that fails a check.
SERIES = "#2a78d6"
INK = "#0b0b0b"
INK_MUTED = "#52514e"
GRID = "#d8d7d2"


def plot(rows: list[dict], out_dir: Path) -> list[Path]:
    """Two figures: spread against path length, and spread against time.

    Saved, never shown (CLAUDE.md). Log y on both — the shipped profiles span
    0.1 to 30 Hz, and on a linear axis every quiet path collapses onto zero.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ok = [r for r in rows if r["status"] == "ok" and r["doppler_spread_hz"] is not None]
    if not ok:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []

    # --- spread vs path length ---------------------------------------------
    fig, ax = plt.subplots(figsize=(10, 5.5))
    by_path: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in ok:
        by_path[(r["station_key"], r["label"])].append(r)

    allv = [r["doppler_spread_hz"] for r in ok if r["doppler_spread_hz"] > 0]
    if not allv:
        return written
    lo, hi = min(allv) / 1.6, max(allv) * 1.6
    # Widen the axis to take in any profile line close to the data, then draw only
    # the lines that fall inside it. Two rules learned by drawing it wrong: showing
    # all five stretches the axis over two empty decades when everything measured
    # sits below 1 Hz, and a reference line placed OUTSIDE the limits still renders
    # its label outside the axes, which tight_layout then expands the figure around.
    near = [fd for _n, fd in PROFILE_BANDS if lo / 3 <= fd <= hi * 3]
    if near:
        lo, hi = min(lo, min(near) / 1.3), max(hi, max(near) * 1.3)
    shown = [(n, fd) for n, fd in PROFILE_BANDS if lo <= fd <= hi]
    for name, fd in shown:
        ax.axhline(fd, color=GRID, lw=1, zorder=0)
        ax.text(1.005, fd, f"{name} {fd:g} Hz", color=INK_MUTED, fontsize=8,
                va="center", ha="left", transform=ax.get_yaxis_transform())

    ordered = sorted(by_path.items(), key=lambda kv: path_km(kv[1][0]))
    # x is ORDINAL, one slot per path in distance order, not a linear km axis.
    # The roster puts four paths inside 1400 km of a 10000 km span, and on a linear
    # axis their labels overlap whatever offset they are given — tried fixed,
    # alternating, and four-phase. These are eight discrete paths rather than a
    # continuum, so the ordering plus the distance printed on the tick carries
    # everything the linear axis did, and the labels stop fighting.
    for i, ((station, label), rs) in enumerate(ordered):
        vals = [r["doppler_spread_hz"] for r in rs]
        ax.plot([i] * len(vals), vals, "o", ms=5, color=SERIES, alpha=0.3,
                markeredgewidth=0, zorder=2)
        ax.plot([i], [statistics.median(vals)], "o", ms=9, color=SERIES,
                markeredgecolor="white", markeredgewidth=2, zorder=3)
    ax.set_xticks(range(len(ordered)))
    ax.set_xticklabels(
        [f"{lbl}\n{'?' if path_km(rs[0]) == float('inf') else format(path_km(rs[0]), '.0f')} km"
         f"\n{st}  n={len(rs)}" for (st, lbl), rs in ordered], fontsize=8)
    ax.set_xlim(-0.6, len(ordered) - 0.4)

    ax.set_yscale("log")
    ax.set_ylim(lo, hi)
    ax.set_xlabel("paths, ordered by great-circle length from the transmitter",
                  color=INK_MUTED)
    ax.set_ylabel("Doppler spread, 2σ (Hz)", color=INK_MUTED)
    ax.set_title("Measured Doppler spread against path length", color=INK, loc="left")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=INK_MUTED)
    fig.tight_layout(rect=(0, 0, 0.88, 1))    # room for the profile labels
    f1 = out_dir / "spread_vs_distance.png"
    fig.savefig(f1, dpi=150)
    plt.close(fig)
    written.append(f1)

    # --- spread vs round, small multiples -----------------------------------
    # A single capture is not a time series; a one-point panel just shows a dot on a
    # meaningless axis. Those paths still appear in the distance figure and tables.
    paths = [pr for pr in ordered if len(pr[1]) >= 2]
    if not paths:
        return written
    n = len(paths)
    cols = min(4, n)
    rows_n = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows_n, cols, figsize=(3.2 * cols, 2.5 * rows_n),
                             squeeze=False, sharey=True)
    for idx, ((station, label), rs) in enumerate(paths):
        ax = axes[idx // cols][idx % cols]
        rs2 = sorted(rs, key=time_key)
        ax.plot(range(len(rs2)), [r["doppler_spread_hz"] for r in rs2],
                "-o", color=SERIES, lw=2, ms=5, markeredgewidth=0)
        ax.set_xticks(range(len(rs2)))
        ax.set_yscale("log")
        km_t = "?" if path_km(rs[0]) == float("inf") else f"{path_km(rs[0]):.0f}"
        ax.set_title(f"{label} · {km_t} km · {station}",
                     fontsize=9, color=INK, loc="left")
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color(GRID)
        ax.tick_params(colors=INK_MUTED, labelsize=8)
        ax.grid(axis="y", color=GRID, lw=0.8)
        ax.set_axisbelow(True)
    for idx in range(n, rows_n * cols):
        axes[idx // cols][idx % cols].axis("off")
    fig.suptitle("Doppler spread per round — does a path hold still?",
                 color=INK, x=0.01, ha="left")
    fig.supxlabel("capture, in time order", color=INK_MUTED, fontsize=9)
    fig.tight_layout()
    f2 = out_dir / "spread_vs_round.png"
    fig.savefig(f2, dpi=150)
    plt.close(fig)
    written.append(f2)
    return written


def independent_fades(row: dict) -> float | None:
    """Roughly how many independent fades a capture saw: duration / coherence time.

    This is the precision bound on that capture's spread estimate, and it is not
    optional context. A congested link delivers 14 s of a 150 s request; on a
    path whose coherence time is 2.4 s that is about six independent fades, and
    a spread quoted to three decimals from six fades is three decimals of
    invention. Below ~20 the estimate is indicative; below ~8 it is barely more
    than a hypothesis.
    """
    dur, coh = row.get("duration_s"), row.get("coherence_time_s")
    if not dur or not coh or coh <= 0:
        return None
    return dur / coh


def path_km(row: dict) -> float:
    """Path length, or +inf when unknown so unknowns sort last rather than crash.

    A recomputed file may lack it: the length comes from the receiver position,
    which lives in the campaign log rather than in the .wav. Missing metadata
    must not be able to stop the analysis of a measurement that is present.
    """
    v = row.get("path_km")
    return float("inf") if v is None else float(v)


def load(path: Path) -> list[dict]:
    """Rows from one capture log, stamped with which log they came from.

    Round indices restart at 0 in every session, so merging two logs without a
    session tag puts one session's round 0 in the same time bucket as the
    other's — which silently scrambles the stationarity series, the one thing
    the repeats exist to measure.
    """
    rows = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        # The session tag must distinguish the FILES, and a stem does not: three
        # sessions recomputed into their own directories all produced
        # "captures_recomputed.jsonl", which collapsed them into one time series —
        # the same collision this tag exists to prevent, arriving by another door.
        r.setdefault("session", f"{path.parent.name}/{path.stem}")
        rows.append(r)
    return rows


def time_key(row: dict) -> tuple:
    """Ordering across sessions: prefer the capture's own UTC stamp."""
    return (row.get("utc") or "", row.get("session", ""), row.get("round_index", 0))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", nargs="+",
                    help="one or more captures.jsonl from run_sounding_campaign.py")
    ap.add_argument("--plot", metavar="DIR", default=None,
                    help="also write figures to DIR (saved, never shown)")
    args = ap.parse_args(argv)

    rows = [r for f in args.captures for r in load(Path(f))]
    if not rows:
        print("no captures")
        return 1

    ok = [r for r in rows if r["status"] == "ok"
          and (r.get("doppler_spread_hz") is None or r["doppler_spread_hz"] > 0)]
    rounds = sorted({(r.get("session", ""), r["round_index"]) for r in rows})
    print(f"{len(rows)} captures over {len(rounds)} rounds, {len(ok)} usable "
          f"({100 * len(ok) / len(rows):.0f}%)")
    # Every outcome is a row, so the status tally is the honest denominator: a
    # campaign that reported only its successes would look far better than it is.
    by_status: dict[str, int] = defaultdict(int)
    for r in rows:
        by_status[r["status"]] += 1
    print("  " + "  ".join(f"{k}={v}" for k, v in sorted(by_status.items())))
    if not ok:
        print("\nNothing usable. Check propagation and the presence gate before "
              "concluding anything about the model.")
        return 1

    # --- 1. spread against path geometry -------------------------------------
    print("\n== Doppler spread by path (transmitter -> receiver)")
    print(f"{'path':<28} {'km':>6} {'n':>3} {'spread Hz':>18} {'shift Hz':>16} "
          f"{'cv':>5}  nearest profile")
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in ok:
        groups[(r["station_key"], r["label"])].append(r)
    for (station, label), rs in sorted(groups.items(), key=lambda kv: path_km(kv[1][0])):
        spreads = [r["doppler_spread_hz"] for r in rs if r["doppler_spread_hz"] is not None]
        shifts = [r["doppler_shift_hz"] for r in rs if r["doppler_shift_hz"] is not None]
        cvs = [r["envelope_cv"] for r in rs if r["envelope_cv"] is not None]
        if not spreads:
            continue
        med = statistics.median(spreads)
        # Quote the estimator's own precision band, not just the observed scatter:
        # with few captures the two are different things, and the band is what says
        # whether a difference between paths is real.
        fades = [f for f in (independent_fades(r) for r in rs) if f is not None]
        band = spread_precision(statistics.median(fades)) if fades else None
        if band is None:
            srange = f"{med:.3f} +-too few fades"
        else:
            srange = f"{med:.3f} [{med * band[0]:.3f}-{med * band[1]:.3f}]"
        shift = (f"{statistics.median(shifts):+.3f}" if shifts else "-")
        shift_rng = (f" ({min(shifts):+.2f}..{max(shifts):+.2f})"
                     if len(shifts) > 1 else "")
        km = path_km(rs[0])
        km_s = "     ?" if km == float("inf") else f"{km:>6.0f}"
        print(f"{station + '->' + label:<28} {km_s} {len(spreads):>3} "
              f"{srange:>18} {shift + shift_rng:>16} "
              f"{statistics.median(cvs) if cvs else float('nan'):>5.2f}  {nearest_profile(med)}")

    # --- 2. does a path hold still? ------------------------------------------
    print("\n== Stationarity: the same path across rounds")
    print("A path whose spread moves by more than about 2x across the run is not "
          "well described\nby any single fixed profile, which is what the shipped "
          "ones assume (PRD §1).")
    moved = []
    for (station, label), rs in sorted(groups.items()):
        # A zero is "no fading seen", not a measurement, and dividing by it
        # manufactured a 37606x "non-stationarity" on a quiet path.
        spreads = [r["doppler_spread_hz"] for r in rs
                   if r["doppler_spread_hz"] is not None and r["doppler_spread_hz"] > 0]
        if len(spreads) < 3:
            continue
        ratio = max(spreads) / min(spreads)
        moved.append((ratio, station, label, len(spreads), min(spreads), max(spreads)))
    if not moved:
        print("  not enough repeats per path yet (need 3+ usable captures on one path)")
    for ratio, station, label, n, lo, hi in sorted(moved, reverse=True):
        flag = "  <-- moves" if ratio > 2.0 else ""
        print(f"  {station + '->' + label:<28} n={n:<3} {lo:.3f} .. {hi:.3f} Hz "
              f"({ratio:.1f}x){flag}")

    # --- 2b. the time series, which is what "nonstationary" actually looks like -
    print("\n== Spread per round (Hz), one row per path")
    slots = sorted({(r.get("session", ""), r["round_index"]) for r in ok})
    # Sessions get short letters rather than their filenames: two logs may share a
    # prefix, and a column header of "r00 r01 r00" hides which session is which.
    letters = {name: chr(ord("A") + i)
               for i, name in enumerate(sorted({s for s, _ in slots}))}
    assert len(letters) >= 1
    if len(slots) > 1:
        head = "  ".join(f"{letters[s]}{r:02d}" for s, r in slots)
        print(f"{'path':<26} {head}")
        for (station, label), rs in sorted(groups.items(),
                                           key=lambda kv: path_km(kv[1][0])):
            byr = {(r.get("session", ""), r["round_index"]): r["doppler_spread_hz"]
                   for r in rs}
            cells = "  ".join(
                ("  -  " if byr.get(k) is None else f"{byr[k]:5.2f}") for k in slots)
            print(f"{station + '->' + label:<26} {cells}")
        print("  sessions: " + ", ".join(f"{v}={k}" for k, v in sorted(letters.items(),
                                                                      key=lambda kv: kv[1])))
    else:
        print("  only one round so far")

    # --- 2c. how much precision the captures could actually support ----------
    fades = [f for f in (independent_fades(r) for r in ok) if f is not None]
    if fades:
        fades.sort()
        thin = sum(1 for f in fades if f < 20)
        print(f"\n== Precision bound: independent fades per capture")
        print(f"  n={len(fades)}  median {statistics.median(fades):.0f}  "
              f"min {fades[0]:.0f}  max {fades[-1]:.0f}")
        if thin:
            print(f"  {thin} of {len(fades)} captures saw fewer than 20 independent "
                  f"fades — indicative, not precise.")
        print("  Calibration (modem.carrier_channel.spread_precision): at 20 fades the "
              "p10-p90 band\n  is 0.80-1.09x the estimate; at 10 it is 0.69-1.13x; "
              "below 5 an estimate can read 0.0\n  on a genuinely fading path.")

    # --- 3. the shift row ----------------------------------------------------
    shifts = [abs(r["doppler_shift_hz"]) for r in ok if r["doppler_shift_hz"] is not None]
    if shifts:
        print("\n== Doppler shift (every profile in channel_sim sets this to exactly 0)")
        srt = sorted(shifts)
        print(f"  |shift|: n={len(srt)}  median {statistics.median(srt):.3f} Hz  "
              f"p90 {srt[int(0.9 * (len(srt) - 1))]:.3f} Hz  max {max(srt):.3f} Hz")
        # A magnitude means nothing without the error on it: the estimator's own
        # scatter grows with spread and falls as sqrt(fades), so a large shift on
        # a wide, briefly-observed path may be no more than noise.
        sig = []
        for r in ok:
            sh, sp = r.get("doppler_shift_hz"), r.get("doppler_spread_hz")
            fa = independent_fades(r)
            se_stat = shift_standard_error_hz(sp, fa) if (sp and fa) else None
            if sh is None or se_stat is None or se_stat <= 0:
                continue
            se = float((se_stat ** 2 + SHIFT_SYSTEMATIC_HZ ** 2) ** 0.5)
            sig.append((abs(sh) / se, r["label"], r["station_key"], sh, se))
        if sig:
            print(f"  statistical error combined with a {SHIFT_SYSTEMATIC_HZ:.2f} Hz "
                  f"systematic floor (tuning, clock, nominal-frequency assumption)")
            print(f"  {'path':<20} {'shift Hz':>10} {'SE':>8} {'sigma':>7}")
            for ratio, label, station, sh, se in sorted(sig, reverse=True):
                mark = "" if ratio >= 3 else "   (not distinguishable from 0)"
                print(f"  {station + '->' + label:<20} {sh:>+10.3f} {se:>8.3f} "
                      f"{ratio:>7.1f}{mark}")
            strong = sum(1 for s in sig if s[0] >= 3)
            print(f"  {strong} of {len(sig)} paths show a shift at 3 sigma or better.")

    # --- 3b. does the measurement scale with carrier frequency? ---------------
    #
    # A WEAK check, and worth stating why. Doppler is proportional to carrier
    # frequency for a GIVEN reflector, so it is tempting to predict a clean 2x
    # between 5 and 10 MHz. But the two frequencies do not turn at the same place:
    # the lower one reflects lower in the ionosphere, often off a different layer
    # moving at a different speed, so the two measurements sample physically
    # different paths. A ratio away from 2 therefore does NOT indict the
    # instrument. What it can still catch is a gross instrumental fault: a ratio
    # pinned near 1 across many well-supported pairs would say the number is not
    # tracking the carrier at all.
    pairs = []
    for label in {r["label"] for r in ok}:
        for rnd in {(r.get("session", ""), r["round_index"]) for r in ok}:
            here = {r["station_key"]: r for r in ok
                    if r["label"] == label
                    and (r.get("session", ""), r["round_index"]) == rnd}
            for lo_key, hi_key in (("bpm5", "bpm10"), ("bpm10", "bpm15"),
                                   ("rwm4996", "rwm9996")):
                a, b = here.get(lo_key), here.get(hi_key)
                if not a or not b:
                    continue
                if not a.get("doppler_spread_hz") or not b.get("doppler_spread_hz"):
                    continue
                if not a.get("freq_hz") or not b.get("freq_hz"):
                    continue
                fa, fb = independent_fades(a), independent_fades(b)
                if not fa or not fb or min(fa, fb) < 20:
                    continue           # too few fades for the ratio to mean anything
                pairs.append((label, rnd, lo_key, hi_key,
                              a["doppler_spread_hz"], b["doppler_spread_hz"],
                              b["freq_hz"] / a["freq_hz"]))
    if pairs:
        print("\n== Frequency scaling (same receiver, same round, two carriers)")
        print("CONFOUNDED, and worth reading only as a coarse fault check. Two reasons:"
              "\n  1. The carriers are captured in SEQUENCE, about 20 min apart, and these"
              "\n     paths move by more than 10x on that timescale — so the ratio mixes"
              "\n     frequency scaling with temporal change, and cannot separate them."
              "\n     Doing this properly needs the two frequencies captured at once."
              "\n  2. Doppler scales with carrier frequency for a GIVEN reflector, but 5"
              "\n     and 10 MHz turn at different heights off possibly different layers,"
              "\n     so no clean 2x is predicted even when captured simultaneously."
              "\nWhat it can still catch: a ratio pinned near 1 with no scatter would say"
              "\nthe measurement is not tracking the carrier at all.")
        print(f"{'path':<14} {'rnd':>3} {'pair':<16} {'spread lo':>10} {'spread hi':>10} "
              f"{'ratio':>7} {'f ratio':>8}")
        ratios = []
        for label, rnd, lo_k, hi_k, sa, sb, fr in sorted(pairs):
            ratios.append(sb / sa)
            print(f"{label:<14} {str(rnd[1]):>3} {lo_k + '/' + hi_k:<16} {sa:>10.3f} {sb:>10.3f} "
                  f"{sb / sa:>7.2f} {fr:>8.2f}")
        print(f"  median spread ratio {statistics.median(ratios):.2f} over {len(ratios)} pairs")
    else:
        print("\n== Frequency scaling: no same-path pairs with enough fades yet")

    # --- 4. the AGC / envelope sanity check ----------------------------------
    cvs = [r["envelope_cv"] for r in ok if r["envelope_cv"] is not None]
    if cvs:
        import math
        rayleigh = math.sqrt(4.0 / math.pi - 1.0)
        print(f"\n== Envelope cv: median {statistics.median(cvs):.3f} "
              f"(Rayleigh {rayleigh:.3f}, n={len(cvs)})")
        flat = [r for r in ok if (r["envelope_cv"] or 1) < 0.25 * rayleigh]
        if flat:
            print(f"  WARNING: {len(flat)} captures far flatter than Rayleigh — "
                  "suspect AGC left on (PRD §8.1)")

    if args.plot:
        for f in plot(rows, Path(args.plot)):
            print(f"\nwrote {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
