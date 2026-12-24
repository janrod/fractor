#!/usr/bin/env python3
"""G1 scored under ONE floor criterion: every shipped rung's % of Shannon at its FER <= 0.10
crossing on a named fading profile, in its own -26 dB bandwidth.

Why this exists
---------------
G1 (``CLAUDE.md``) is "every rung >= 30% of Shannon in its own occupied bandwidth at its declared
floor, on a fading channel". The ladder declares floors under two criteria: the robust rungs at
FER <= 0.10, the coherent rungs at a goodput crossover where FER can be 0.38
(``docs/reference/why_we_sit_at_25_percent_of_shannon.md``). A per-rung % of Shannon read at the
declared floor therefore mixes two criteria and flatters the coherent rungs. BACKLOG N4 asks for
the table under one criterion before any lever is priced. ``run_ladder_profile.py`` scores on an SNR
grid, not at a floor, and ``ladder_scorecard.py`` reports the first 2 dB grid point under 0.10
(which a single noisy cell can satisfy); neither is this instrument.

What it reads -- no new measurement
-----------------------------------
* Coherent rungs 0-3: ``arq.fer_surface_chain.FER_SURFACE_CHAIN`` -- the SHIPPED receiver through
  the station chain, own acquisition, 8 Hz dial, 256 blocks/cell, regenerated 2026-10-05
  (``passband-sim``). Its arm B, ``FER_SURFACE_BASEBAND`` (same seeds, the ladder's own config at
  symbol-rate baseband with the transmitter's frame timing, ``sim``), is printed beside it so the
  share of each floor that acquisition, timing and the passband chain cost is visible.
* Robust rungs 4-9: ``arq.fer_surface_crawl.FER_SURFACE`` -- own acquisition, 8 Hz dial,
  400 blocks on every waterfall point (``sim``).
* Bandwidths: ``run_ladder_profile.rung_bandwidth_hz`` (the -26 dB widths G1 is written in).
* Rates: the ladder's ``info_bps`` (the basis G1 has been scored on to date) AND the user-payload
  rate after the 88-bit frame header + CRC inside ``k`` (``payload_bps``), which ``info_bps`` does
  not charge. Neither charges the acquisition preamble; ``--keydown N`` prices that too.

The crossing
------------
The floor is the lowest SNR from which FER stays <= 0.10 at EVERY higher grid point (a sustained
crossing, so one lucky cell on a plateau cannot set it), linearly interpolated in log10(FER)
between the last grid point above 0.10 and the first at or below it. A curve already under 0.10 at
the bottom of its grid is reported censored ("<= x"); a curve never under it reports "never".

Self-test (``--self-test``; the harness rule: decode a known-good input first)
-------------------------------------------------------------------------------
1. The 2026-09-23 decomposition's consistent-criterion column, re-derived from the genie surface:
   rung 0 +17.5 dB / 27.2%, rung v4-2 +12.5 / 24.3%, rung 1 +9.0 / 24.7%, rung v4-4 +5.0 / 24.7%. Its
   crossings were read to 0.5 dB, so the check allows 0.5 dB and 1.5 points.
2. The scorecard's Shannon-minimum column, reproduced for every rung from rate and bandwidth.
3. Rung 7's crawl-surface crossing, which RESULTS.md records as exactly -11.0 dB@4k.

Usage
-----
    python scripts/run_g1_scoring.py --self-test
    python scripts/run_g1_scoring.py --markdown [--channel moderate] [--keydown 8]
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arq import fer_surface as _genie  # noqa: E402
from arq import fer_surface_chain as _chain  # noqa: E402
from arq import fer_surface_crawl as _crawl  # noqa: E402
from arq.frame import Frame  # noqa: E402
from arq.phy import RungLink, selectable_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER, FLOOR_FER, fer_crossing_db  # noqa: E402
from run_ladder_profile import capacity_bps, rung_bandwidth_hz  # noqa: E402

FER_TARGET = FLOOR_FER
G1_FRACTION = 0.30
#: The robust surface calls its non-fading column 'static'; the chain surface calls it 'awgn'.
AWGN_NAME = {"chain": "awgn", "crawl": "static"}


# The one implementation of the FER <= 0.10 crossing lives beside the ladder it scores
# (ladder consistency programme B, 2026-10-11): G1, the scorecard and every rung's declared floor
# read the same function.
crossing_db = fer_crossing_db


def snr_for_fraction(rate_bps: float, bw_hz: float, fraction: float) -> float:
    """SNR@4k at which ``rate_bps`` is exactly ``fraction`` of capacity in ``bw_hz``."""
    s_b = 2.0 ** (rate_bps / (fraction * bw_hz)) - 1.0
    return 10.0 * math.log10(s_b * bw_hz / 4000.0)


def pct(rate_bps: float, snr_db, bw_hz: float):
    return None if snr_db is None else 100.0 * rate_bps / capacity_bps(snr_db, bw_hz)


def _row(table, key, channel):
    return (table.get(key) or {}).get(channel) if key else None


def score(channel: str = "moderate", keydown: int | None = None) -> list[dict]:
    """One dict per shipped rung, fastest first."""
    out = []
    for i in selectable_rungs():
        p = DEFAULT_LADDER[i]
        link = RungLink(i)
        bw = rung_bandwidth_hz(i)
        k = int(p.block_bits or link.k)
        rate = float(p.info_bps)
        payload_rate = rate * 8 * Frame.max_payload_bytes(k) / k
        if keydown:
            # Whole key-down: one acquisition preamble + `keydown` frames (coherent), or one
            # self-acquiring frame (robust), brackets included -- the occupancy a session pays.
            n = 1 if link.is_robust else keydown
            rate_kd = n * k / link.keydown_airtime_s(n) if not link.is_robust else k / link.frame_airtime_s
        else:
            rate_kd = None
        if p.mode == "robust":
            src, grid, table, key = "crawl", _crawl.SNR_GRID_DB, _crawl.FER_SURFACE, p.fer_key
            genie = (None, "n/a")
        else:
            src, grid, table, key = "chain", _chain.SNR_GRID_DB, _chain.FER_SURFACE_CHAIN, p.name
            # Arm B of the chain campaign: the ladder's own turbo_config at symbol-rate baseband
            # with the transmitter's frame timing, same seeds as the chain row -- so chain minus
            # this is what acquisition + timing + the passband chain cost at FER 0.10.
            g = _row(_chain.FER_SURFACE_BASEBAND, p.name, channel)
            genie = crossing_db(_chain.SNR_GRID_DB, g) if g else (None, "n/a")
        fl, cen = crossing_db(grid, _row(table, key, channel))
        aw = _row(table, key, AWGN_NAME[src])
        awgn, awcen = crossing_db(grid, aw) if aw else (None, "n/a")
        snr30 = snr_for_fraction(rate, bw, G1_FRACTION)
        out.append(dict(
            idx=i, name=p.name, family=p.mode, src=src, bw=bw, k=k, rate=rate,
            payload_rate=payload_rate, rate_kd=rate_kd, declared=float(p.snr_floor_db),
            pct_declared=pct(rate, float(p.snr_floor_db), bw),
            floor=fl, censor=cen, pct=pct(rate, fl, bw),
            pct_payload=pct(payload_rate, fl, bw),
            pct_kd=pct(rate_kd, fl, bw) if rate_kd else None,
            genie=genie[0], genie_censor=genie[1], pct_genie=pct(rate, genie[0], bw),
            awgn=awgn, awgn_censor=awcen, pct_awgn=pct(rate, awgn, bw),
            snr30=snr30, drop30=(fl - snr30) if fl is not None else None,
            snr25=snr_for_fraction(rate, bw, 0.25),
            shannon_min=10 * math.log10((2 ** (rate / bw) - 1) * bw / 4000),
        ))
    return sorted(out, key=lambda r: -r["rate"])


def self_test() -> int:
    fails = []
    # 1. The 2026-09-23 decomposition's consistent column, from the genie surface on moderate.
    want = {0: (17.5, 27.2)}   # v4 rungs 2 and 4 are gone from the ladder; rung 1 (9.0 dB / 24.7%) deleted 2026-12-10
    for i, (snr_w, pct_w) in want.items():
        p = DEFAULT_LADDER[i]
        s, c = crossing_db(_genie.SNR_GRID_DB, _genie.FER_SURFACE[p.fer_key]["moderate"])
        pc = pct(float(p.info_bps), s, rung_bandwidth_hz(i))
        ok = s is not None and abs(s - snr_w) <= 0.5 and abs(pc - pct_w) <= 1.5
        print(f"  decomposition rung {i}: {s:+.2f} dB / {pc:.1f}%  (2026-09-23: {snr_w:+.1f} / "
              f"{pct_w:.1f}%)  {'ok' if ok else 'FAIL'}")
        ok or fails.append(f"decomposition rung {i}")
    # 2. Scorecard Shannon minimum, every rung (values printed in ladder_scorecard.md).
    scorecard = {0: 1.9,   # rungs v4-1 (0.2) / 2 (-0.8) retired from selection 2026-10-09/11, not scored
                 2: -3.9, 3: -9.0,  # rung 1 (-2.3) deleted 2026-12-10; rungs v4-4 (-4.5) / 5 (-2.6) / 7 (-5.8) retired 2026-10-10/11/12
                 8: -14.5, 9: -17.5, 7: -20.0, 4: -25.4, 5: -27.5, 6: -32.5}   # 5: -30.5 before its 2026-10-11 re-point; 4: -25.7 before v8's 448-bit block
    rows = {r["idx"]: r for r in score()}
    bad = [i for i, v in scorecard.items() if abs(rows[i]["shannon_min"] - v) > 0.05]
    print(f"  scorecard Shannon minimum: {len(scorecard) - len(bad)}/{len(scorecard)} reproduce "
          f"to 0.05 dB  {'ok' if not bad else 'FAIL ' + str(bad)}")
    bad and fails.append("scorecard")
    # 3. Rung 7's crawl crossing is -11.0 (RESULTS.md, crawl_fer_mid_rungs_2026-09-25.md).
    r19 = rows[7]["floor"]
    ok = abs(r19 - (-11.0)) <= 0.25
    print(f"  rung 7 crawl crossing: {r19:+.2f} dB (RESULTS: -11.0)  {'ok' if ok else 'FAIL'}")
    ok or fails.append("rung 7")
    print("SELF-TEST", "PASS" if not fails else f"FAIL: {fails}")
    return 0 if not fails else 1


def _f(x, fmt="{:+.1f}", censor=""):
    if x is None:
        return "never" if censor == "never" else "—"
    return ("≤ " if censor == "<=" else "") + fmt.format(x)


def render(rows, channel: str, keydown: int | None) -> str:
    cols = ["idx", "rung", "family", "bw Hz", "info bps", "declared floor", "% C at declared",
            f"FER≤0.10 on {channel}", "% C (info)", "% C (payload)"]
    if keydown:
        cols.append(f"% C (key-down, burst {keydown})")
    cols += ["genie-timed floor", "% C genie", "AWGN floor", "% C AWGN", "SNR for 30%",
             "drop for 30% dB", "drop for 25% dB"]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        cells = [str(r["idx"]), r["name"], r["family"], f"{r['bw']:.0f}", f"{r['rate']:.1f}",
                 f"{r['declared']:+.1f}", f"{r['pct_declared']:.1f}%",
                 _f(r["floor"], censor=r["censor"]), _f(r["pct"], "{:.1f}%", r["censor"]),
                 _f(r["pct_payload"], "{:.1f}%", r["censor"])]
        if keydown:
            cells.append(_f(r["pct_kd"], "{:.1f}%", r["censor"]))
        drop25 = r["floor"] - r["snr25"] if r["floor"] is not None else None
        cells += [_f(r["genie"], censor=r["genie_censor"]),
                  _f(r["pct_genie"], "{:.1f}%", r["genie_censor"]),
                  _f(r["awgn"], censor=r["awgn_censor"]),
                  _f(r["pct_awgn"], "{:.1f}%", r["awgn_censor"]),
                  f"{r['snr30']:+.1f}",
                  "met" if r["drop30"] is not None and r["drop30"] <= 0 else _f(r["drop30"], "{:.1f}"),
                  "met" if drop25 is not None and drop25 <= 0 else _f(drop25, "{:.1f}")]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--channel", default="moderate")
    ap.add_argument("--keydown", type=int, default=None,
                    help="also price a whole key-down: N coherent frames behind one preamble")
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    print(render(score(a.channel, a.keydown), a.channel, a.keydown))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
