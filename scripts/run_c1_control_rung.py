#!/usr/bin/env python3
"""C1: what rung should an all-control burst fly during a fade? — the gate's own numbers.

`arq.link._ANCHOR_TYPES` sends every all-control burst to the anchor (rung 3, floor +0.0 dB@4k).
That is M7's rule -- *"signalling must survive when payload cannot"* -- and it was earned by a
real field failure: three DISCONNECTs at rung 0 died over a +12.7 dB path while rung-v4-4 DATA
delivered. The rule was right when the anchor WAS the most robust rung the ladder had. Six rungs
have since been added beneath it (16-21), and at -13 dB the anchor's FER is 1.000 while rung
18's is 0.000 -- so "the anchor" and "the most robust rung available" have come apart and the
rule now names the worse of the two.

It also defeats `AdaptiveLink._peer_fade_mirror`, which exists for exactly this case: ACK is in
`_ANCHOR_TYPES`, so an ACK-only burst is pinned before the mirror is consulted, and the peer
goes on answering where FER is 1.000 -- which is what its own docstring says the mirror is there
to prevent.

This harness prices the alternative over the whole protosim matrix: control on
`fade_fallback_rung` when one is armed, optionally bounded so it never descends past a cap
(control is one small frame and does not need the payload's depth -- rung 6's frame is 45.8 s
against rung 7's 25.56 and the anchor's 1.99).

SHIPPED 2026-09-28 (owner gate 13): `AdaptiveLink._control_rung` now does what the `cap 19` arm
here did, and A7 (a)'s short frame carries lean control at that cap. So `_SHIPPED` below is the
gated behaviour, not the pin; `--vs-pin` compares it against the literal anchor pin
(`control_fallback_cap = None` with short control off), under either SNR timing and either
receive-window model. The other arms remain monkeypatches for the duration of their own cell. Evidence class: ``sim``.
`docs/bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`

    python scripts/run_c1_control_rung.py --seeds 16
    python scripts/run_c1_control_rung.py --seeds 8 --scenario fade+6-to--13@10s
    python scripts/run_c1_control_rung.py --seeds 8 --caps 20,21,19,16,17,18
    python scripts/run_c1_control_rung.py --seeds 8 --robust-control
    python scripts/run_c1_control_rung.py --seeds 24 --mirror-cut --caps 19
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
from dataclasses import replace

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from arq import protosim as ps                                          # noqa: E402
from arq.link import DEFAULT_LADDER, AdaptiveLink, _ANCHOR_TYPES        # noqa: E402
from arq.phy import RungLink                                            # noqa: E402

_AIR: dict[int, float] = {}


def _keyed_airtime_s(rec: dict) -> float:
    """Total seconds of carrier this session put on the air, both stations.

    Reported because KEY-DOWN COUNT IS NOT AIRTIME and conflating them overstated this change
    sixfold on first writing: control on rung 7 is a 25.56 s key-down against the anchor's
    1.99, so a 38% drop in key-downs is only an 8% drop in airtime. Read off the live
    `RungLink` (emitter truth), never `frame_airtime_s`, which is a ladder PRICE for the
    coherent family -- CLAUDE.md, "frame_airtime_s is a PRICE, not a measurement".

    CAVEAT since A7 (a): the lookup is BY RUNG, so a 4.16 s short control frame on rung 7 is
    charged as a 25.56 s data frame. Any arm with short control on (the shipped tree) reads
    high here; sum the timeline's own `airtime_s` (`run_short_control_protosim._run`) instead.
    """
    total = 0.0
    for hist in rec["rung_history"].values():
        for _t, rung, n in hist:
            r = int(rung)
            if r not in _AIR:
                _AIR[r] = RungLink(r).keydown_airtime_s(1)
            total += _AIR[r] * max(1, int(n))
    return total

_SHIPPED = AdaptiveLink.transmit_rung
_SHIPPED_WALK = AdaptiveLink._fade_rung_at


def _walk_cut_against_the_mirror(self, first_at):
    """S2's walk, with `deeper` cut against the peer's mirrored rung as well as its report.

    Reverted on the shipped tree and kept here because it is COUPLED to the gate this harness
    prices. `_peer_fade_mirror` can pin a station's transmit rung deeper than its own walk has
    reached; the walk cannot see that through `_peer_snr`, whose report is stale precisely
    because the link is silent. So the responder goes on proposing rungs the peer has already
    passed, `fade_fallback_rung` (the deeper of the two) never CHANGES, and
    `fade_fallback_extra_windows` -- which keys on that change -- never pays out.

    With control pinned to the anchor this is provably inert across all ten matrix arms, which
    is why it is not merged. With control on the fallback rung it is not: paired over 24 seeds,
    `fade+6-to--18@10s` goes 20/24 -> 22/24, discordant 2:0, at 65.3 key-downs against 72.5.
    Two discordant pairs one way is McNemar p = 0.5 -- directionally consistent, not significant.
    """
    if not self._s2_enabled:
        return None
    run = self._consecutive_silent
    if run < first_at:
        return None
    base = self._rung_for(self._peer_snr)
    floor = (DEFAULT_LADDER[base].snr_floor_db
             if 0 <= base < len(DEFAULT_LADDER) else float("inf"))
    mirror = self._peer_fade_mirror()
    if mirror is not None and 0 <= mirror < len(DEFAULT_LADDER):
        floor = min(floor, DEFAULT_LADDER[mirror].snr_floor_db)
    deeper = [r for r in self._robust_ladder() if DEFAULT_LADDER[r].snr_floor_db < floor]
    if not deeper:
        return None
    step = max(1, int(self._ctl.fade_fallback_after_silent_windows))
    return deeper[min((run - first_at) // step, len(deeper) - 1)]


def _control_on_fallback(cap_rung: int | None):
    """`transmit_rung` with the anchor pin lifted for control. ``cap_rung=None`` descends with
    the payload; otherwise control never goes deeper (in declared-floor terms) than ``cap_rung``.
    """
    def transmit_rung(self, frames, built_k=None):
        anchorish = frames and all(f.type in _ANCHOR_TYPES or f.robust for f in frames)
        if anchorish:
            fb = self.fade_fallback_rung
            if fb is not None and fb in self.rungs:
                if (cap_rung is not None and cap_rung in self.rungs
                        and DEFAULT_LADDER[fb].snr_floor_db
                        < DEFAULT_LADDER[cap_rung].snr_floor_db):
                    return cap_rung
                return fb
        return _SHIPPED(self, frames, built_k)
    return transmit_rung


_STX = AdaptiveLink.__dict__["_short_control_tx"]
_SRX = AdaptiveLink.__dict__["_short_control_rx"]


def _PINNED(self, frames, built_k=None):
    """The literal pre-gate-13 anchor pin: no fallback cap, and (see `main`) no short frame."""
    self.control_fallback_cap = None
    return _SHIPPED(self, frames, built_k)


def _s2_on(n: int, extra: int):
    """S2 at the gated settings. A fallback rung only exists while S2 is armed, so an arm with
    S2 off would measure nothing -- the anchor pin is only reachable as a question during a fade.
    """
    base = AdaptiveLink.__init__

    def __init__(self, *a, **kw):
        base(self, *a, **kw)
        self._ctl.fade_fallback_after_silent_windows = n
        self._ctl.fade_fallback_extra_windows = extra
    return base, __init__


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--scenario", action="append", default=None,
                    help="by name; repeatable. Default: every fade arm, shallow and deep.")
    ap.add_argument("--n", type=int, default=3, help="fade_fallback_after_silent_windows")
    ap.add_argument("--extra", type=int, default=4, help="fade_fallback_extra_windows")
    ap.add_argument("--robust-control", dest="robust_control", action="store_true",
                    help="also advertise robust control, which routes CONNECT to rung 6 and "
                         "lean control to rung 5. NOT redundant with the arms below: "
                         "`engage_robust_establishment` is latched on TurnState.CONNECTING, so it "
                         "fixes the CONNECT and cannot fire once a session is up -- measured, it "
                         "rescues 1/8 at -13 dB and 0/8 at -18 on its own. The two compose: both "
                         "together is the best cell in the matrix (8/8 at -18 dB). It is not "
                         "free -- on the shallow fade arm it makes keyed airtime WORSE "
                         "(423 -> 580 s), since a deep control frame is expensive and that arm "
                         "never needed one.")
    ap.add_argument("--mirror-cut", dest="mirror_cut", action="store_true",
                    help="also apply the reverted walk fix (cut `deeper` against the peer's "
                         "mirrored rung). Coupled to the arms below: inert with control at the "
                         "anchor, worth 20/24 -> 22/24 on the deepest fade with control on the "
                         "fallback rung.")
    ap.add_argument("--caps", default=None,
                    help="comma-separated rungs to cap control at, instead of the default "
                         "anchor/uncapped/19/16 arms. `--caps 20,21,19,16,17,18` is the sweep "
                         "that separates block size from depth: the k=972 caps and the k=96 "
                         "caps split cleanly at -18 dB while rungs 4 and 7 declare the SAME "
                         "floor, which is what makes it a block-family rule and not a depth one.")
    ap.add_argument("--vs-pin", dest="vs_pin", action="store_true",
                    help="gate 13's verification: shipped against the literal anchor pin "
                         "(control_fallback_cap=None, short control off)")
    ap.add_argument("--snr-timing", dest="snr_timing", default=None,
                    choices=ps.SNR_TIMINGS, help="override Scenario.snr_timing")
    ap.add_argument("--rx-window-model", dest="rx_window_model", default="ideal",
                    help="arq.rx_window_model: ideal or tracker")
    args = ap.parse_args(argv)

    every = list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
    if args.robust_control:
        every = [replace(sc, robust_control=True) for sc in every]
    if args.scenario:
        want = set(args.scenario)
        scs = [s for s in every if s.name in want]
        missing = want - {s.name for s in scs}
        if missing:
            ap.error(f"unknown scenario(s): {sorted(missing)}")
    else:
        scs = [s for s in every if s.name.startswith("fade")]

    if args.snr_timing:
        scs = [replace(sc, snr_timing=args.snr_timing) for sc in scs]
    if args.vs_pin:
        arms = [("shipped (gate 13)", _SHIPPED), ("anchor pin", _PINNED)]
    elif args.caps:
        try:
            caps = [int(c) for c in args.caps.split(",") if c.strip()]
        except ValueError:
            ap.error(f"--caps wants comma-separated rung indices, got {args.caps!r}")
        arms = [(f"cap {c} (k={DEFAULT_LADDER[c].block_bits}, "
                 f"floor {DEFAULT_LADDER[c].snr_floor_db:+.1f})", _control_on_fallback(c))
                for c in caps]
    else:
        arms = [("anchor (shipped)", _SHIPPED),
                ("fallback, uncapped", _control_on_fallback(None)),
                ("fallback, cap 19", _control_on_fallback(19)),
                ("fallback, cap 16", _control_on_fallback(16))]

    if args.mirror_cut:
        AdaptiveLink._fade_rung_at = _walk_cut_against_the_mirror
    print(f"S2 at N={args.n} / extra={args.extra}; {args.seeds} seeds"
          f"{'; walk cut against the mirror' if args.mirror_cut else ''}"
          f"; evidence class: sim")
    print(f"{'scenario':<22}{'control on':<32}{'complete':>10}{'keyd':>7}{'air s':>8}"
          f"{'virt s':>8}{'invariants':>12}  rungs keyed")
    for sc in scs:
        for label, fn in arms:
            base, patched = _s2_on(args.n, args.extra)
            AdaptiveLink.transmit_rung = fn
            AdaptiveLink.__init__ = patched
            if fn is _PINNED:
                AdaptiveLink._short_control_tx = property(lambda self: False)
                AdaptiveLink._short_control_rx = property(lambda self: False)
            try:
                done = 0
                kd: list[float] = []
                at: list[float] = []
                vs: list[float] = []
                bad: list[str] = []
                rungs: set[int] = set()
                for seed in range(args.seeds):
                    rec = ps.run_one(sc, seed, rx_window_model=args.rx_window_model)
                    done += bool(rec["delivery_complete"])
                    kd.append(rec["keydowns"])
                    at.append(_keyed_airtime_s(rec))
                    vs.append(rec["elapsed_virtual_s"])
                    for name, inv in rec["invariants"].items():
                        if not inv["ok"]:
                            bad.append(f"{name}@{seed}")
                    rungs |= {int(u) for u in (rec.get("rungs_used") or [])}
                verdict = "clean" if not bad else ",".join(bad[:3])
                print(f"{sc.name:<22}{label:<32}{done:>6}/{args.seeds:<3}"
                      f"{statistics.mean(kd):>7.1f}{statistics.mean(at):>8.0f}"
                      f"{statistics.mean(vs):>8.0f}{verdict:>12}  {sorted(rungs)}")
            finally:
                AdaptiveLink.transmit_rung = _SHIPPED
                AdaptiveLink.__init__ = base
                AdaptiveLink._short_control_tx = _STX
                AdaptiveLink._short_control_rx = _SRX
        # `_fade_rung_at` is restored once, after every arm: it is a property of the WALK, not
        # of the control arm being priced, so it must hold across the cells being compared.
        print()
    print("`air s` is KEYED AIRTIME, not key-down count and not session time -- control on a "
          "robust rung is a 12.8x longer key-down, so the three move differently and only "
          "airtime is the channel-occupancy figure.")
    AdaptiveLink._fade_rung_at = _SHIPPED_WALK
    print("A deep arm's completions may land AFTER the fade lifts (t=612 s in both). Read "
          "`t_delivered_s` before calling any of it delivery THROUGH a fade.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
