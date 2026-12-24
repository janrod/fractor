#!/usr/bin/env python3
"""Short control frames priced in DELIVERED terms — gate step 2 (prd_short_payload_frame.md).

Step 1 (`scripts/run_short_frame_chain.py`) showed a short split-baud frame survives the station
chain: the 96-bit v4 lean control block on rung 7's geometry with an L48 preamble keys in 4.16 s
against a full rung-19 frame's 25.56 s, holds the rung's -11.0 dB floor, and beats the full frame
below it. That is a waveform result. This asks what it is worth to a SESSION.

It is also the missing half of the C1 anchor-pin gate. Letting control ride the fallback rung
rescued two dead fade arms (0/16 -> 13/16 and 14/16) but priced every control key-down as a full
rung-19 frame -- 12.8x the anchor's -- and airtime came out a wash (10 of 24 paired seeds cheaper,
median 24% WORSE). A short control frame on that rung is 2.1x the anchor, not 12.8x. The question
is whether that turns the wash into a win without giving back the rescue.

Arms, all with S2 at the gated N=3 / extra=4:
  A  shipped                -- control pinned to the anchor, rung 3, 1.99 s
  B  full-frame fallback    -- control on the fallback rung capped at 19, a 25.56 s key-down
                               (scripts/run_c1_control_rung.py's `cap 19` arm)
  C  short-frame fallback   -- control on a 96-bit block on rung 7's geometry at L48, 4.16 s,
                               through the EXISTING robust-control path (`_transmit_control_robust`
                               -> `_robust_control_target` -> `RungLink(rung, message_len=)`),
                               fired when S2 has armed a fallback rung; the receiver tries the same
                               (rung, block) pair as a candidate. 96 bits, not 61: 96 is the lean
                               block a v4 control frame already fits in, so this needs no wire
                               format change.

NOTHING HERE IS MERGED. Every non-shipped arm is a monkeypatch for the duration of its own cell.

Three honesty notes about the model, because each could flatter C:
  * C's frame errors are drawn from rung 7's surface, measured on the 972-bit full frame. The
    short frame measured BETTER than that below the floor, so this is conservative against C.
  * protosim's receiver never returns wrong bits (a failed decode is `None`). The real robust
    receiver returns wrong bits on nearly every miss (step 1: 21 of 24 at -14 dB), guarded only
    by CRC-16. This harness therefore cannot price false accepts, for any arm.
  * KEYED AIRTIME IS SUMMED FROM THE TIMELINE (each transmission's own `airtime_s`), not looked up
    by rung number. Looking it up by rung would price C's 4.16 s control key-down as 25.56 s --
    precisely the saving under test -- which is the trap `run_c1_control_rung._keyed_airtime_s`
    would have walked into here.

FALSIFIER, written before the run. C is worth building only if, against B, it keeps the deep-fade
rescue (no fewer completions on fade+6-to--13 and --18 beyond seed noise) AND cuts keyed airtime on
the fade arms, AND shows no invariant violation and no completion loss on any of the ten matrix
arms. If short control frames cost completions B had, the airtime saving is buying a regression and
the route needs rethinking before a gate.

RESULT, 2026-09-26, 16 seeds (docs/reference/prd_short_payload_frame.md "Gate steps 1 and 2").
The falsifier FIRED for C: it loses `static-15-robust` (16/16 -> 0/16) and `fade+6-to--18@10s`
(B's 14/16 -> 0/16), because pinning control to rung 7 whenever S2 is armed overrides deep robust
control that works below rung 7's floor. D1 (short only while the fallback is in the k=972
family) confirms that mechanism by restoring `static-15-robust` to 16/16. In-band the win is
consistent across every variant: -6 dB at half B's airtime, -13 dB delivered DURING the fade in
14/16 against B's 7. Below the band none wins; B's -18 dB "survival" landed every completion
after the fade lifted. D2's `static-15-robust` 0/16 is a harness defect (its target is not
family-aware), not a finding.

Evidence class: `sim`.
    python scripts/run_short_control_protosim.py --seeds 16
    python scripts/run_short_control_protosim.py --seeds 16 --arms D1,D2 --scenario static-15-robust
"""
from __future__ import annotations

import argparse
import dataclasses
import os
import statistics
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from arq import protosim as ps  # noqa: E402
from arq import wallclock_sim as wcs  # noqa: E402
from arq.link import AdaptiveLink, _ROBUST_CONNECT_TYPES  # noqa: E402
from arq.phy import RungLink  # noqa: E402
from arq.rx_window_model import RX_WINDOW_MODELS as _RX_WINDOW_MODELS  # noqa: E402
from modem.split_baud import SplitBaudLink  # noqa: E402
from run_c1_control_rung import _SHIPPED, _control_on_fallback, _s2_on  # noqa: E402

SHORT_RUNG, SHORT_BITS, SHORT_PREAMBLE = 19, 96, 48
FADE_LIFT_S = 612.0

_ORIG_ROUTE = AdaptiveLink._route_control_robust
_ORIG_TARGET = AdaptiveLink._robust_control_target
_ORIG_CANDS = AdaptiveLink._robust_control_rx_candidates
_ORIG_REAL = ps._real_link
_ORIG_RECEIVE = AdaptiveLink.receive


def _real_link_short(rung, message_len=None):
    """`protosim._real_link`, with the short control geometry re-cut to L48 in-process."""
    if int(rung) == SHORT_RUNG and message_len is not None and int(message_len) == SHORT_BITS:
        key = (SHORT_RUNG, SHORT_BITS)
        got = ps._REAL.get(key)
        if got is None or got.ota.cfg.preamble_len != SHORT_PREAMBLE:
            got = RungLink(SHORT_RUNG, message_len=SHORT_BITS)
            got.ota = SplitBaudLink(dataclasses.replace(got.ota.cfg, preamble_len=SHORT_PREAMBLE))
            ps._REAL[key] = got
        return got
    return _ORIG_REAL(rung, message_len)


def _route_short(self):
    # The design: control rides the robust path whenever S2 has armed a fallback rung.
    return self.fade_fallback_rung is not None or _ORIG_ROUTE(self)


def _target_short(self, ftype):
    if self.fade_fallback_rung is not None and ftype not in _ROBUST_CONNECT_TYPES \
            and SHORT_RUNG in self.rungs:
        return SHORT_RUNG, SHORT_BITS
    return _ORIG_TARGET(self, ftype)


def _receive_short(self, audio, n_frames, idle=False, expect_control=False, **kw):
    """While S2 is armed, listen for the short control frame BEFORE the ordinary receive.

    THE DESIGN GAP THIS HARNESS FOUND, and the reason the first version of arm C was silent. The
    shipped receive gate tries robust-control candidates only when `expect_control and
    _route_control_robust()` -- and during a fade NEITHER station expects control: both are in
    recovery, retransmitting. Instrumented on `fade+6-to--13@10s`, seed 0: 44 of 44 armed
    receives had `expect_control=False`, so 33 short control frames were keyed and not one was
    listened for; both stations read 25 of 25 windows silent. Sending short control is half the
    design; the other half is that an armed receiver ALWAYS includes the short-control candidate,
    the same way `fade_listen_rungs` arms the whole robust family without predicting what the
    peer sends.

    Tried first and falling through unchanged, rather than forcing `expect_control=True`, because
    `expect_control` also selects `rx_pass_plan` and forcing it would change which DATA rungs the
    receiver tries -- a confound. Order is safe: a half-duplex window carries one burst, and a
    control burst is already forced to fly alone (`transmit` raises on mixed control+data).
    """
    if self.fade_fallback_rung is not None and not expect_control:
        got = self._receive_control_robust(audio, at=None)
        if got is not None:
            self.last_decode_rung = got[2]
            return got
    return _ORIG_RECEIVE(self, audio, n_frames, idle=idle, expect_control=expect_control, **kw)


K972_FAMILY = (7, 8, 9)   # block_bits 972 -- where rung 7's short geometry can be heard


def _target_family_deep(self, ftype):
    """D1: short control ONLY while the fallback is in rung 7's own block family; deeper than
    that, the ORIGINAL robust target (lean control on rung 5/6 at L192), which can be heard at
    -15 and -18 where rung 7 cannot."""
    fb = self.fade_fallback_rung
    if fb is not None and fb in K972_FAMILY and ftype not in _ROBUST_CONNECT_TYPES \
            and SHORT_RUNG in self.rungs:
        return SHORT_RUNG, SHORT_BITS
    return _ORIG_TARGET(self, ftype)


def _route_family_only(self):
    """D2: route control robustly (short) ONLY while the fallback is in the k=972 family;
    otherwise leave it to arm B's full-frame fallback path via `transmit_rung`."""
    fb = self.fade_fallback_rung
    if fb is not None and fb in K972_FAMILY:
        return True
    return _ORIG_ROUTE(self)


def _cands_short(self):
    base = _ORIG_CANDS(self)
    if SHORT_RUNG in self.rungs:
        return [(SHORT_RUNG, SHORT_BITS)] + [c for c in base if c != (SHORT_RUNG, SHORT_BITS)]
    return base


#: The receive-window model every cell runs under (``--rx-window-model``; ``arq.rx_window_model``).
RX_WINDOW_MODEL = "ideal"


def _run(sc, seed):
    """`protosim.run_one`, keeping the sim so keyed airtime comes from its timeline."""
    box = {}
    orig = wcs.WallClockSim.run

    def run(self, *a, **k):
        box["sim"] = self
        return orig(self, *a, **k)
    wcs.WallClockSim.run = run
    try:
        rec = ps.run_one(sc, seed, rx_window_model=RX_WINDOW_MODEL)
    finally:
        wcs.WallClockSim.run = orig
    air = sum(float(ev.detail.get("airtime_s", 0.0))
              for ev in box["sim"].timeline if ev.kind == "tx")
    return rec, air


def _arm(label):
    """Install one arm's patches; return a restore function."""
    base, patched = _s2_on(3, 4)
    AdaptiveLink.__init__ = patched
    if label == "B full-frame fallback":
        AdaptiveLink.transmit_rung = _control_on_fallback(SHORT_RUNG)
    elif label == "C short-frame fallback":
        ps._real_link = _real_link_short
        AdaptiveLink._route_control_robust = _route_short
        AdaptiveLink._robust_control_target = _target_short
        AdaptiveLink._robust_control_rx_candidates = _cands_short
        AdaptiveLink.receive = _receive_short
    elif label == "D1 short, deep robust":
        ps._real_link = _real_link_short
        AdaptiveLink._route_control_robust = _route_short
        AdaptiveLink._robust_control_target = _target_family_deep
        AdaptiveLink._robust_control_rx_candidates = _cands_short
        AdaptiveLink.receive = _receive_short
    elif label == "D2 short, full below":
        ps._real_link = _real_link_short
        AdaptiveLink.transmit_rung = _control_on_fallback(SHORT_RUNG)
        AdaptiveLink._route_control_robust = _route_family_only
        AdaptiveLink._robust_control_target = _target_short
        AdaptiveLink._robust_control_rx_candidates = _cands_short
        AdaptiveLink.receive = _receive_short

    def restore():
        AdaptiveLink.__init__ = base
        AdaptiveLink.transmit_rung = _SHIPPED
        AdaptiveLink._route_control_robust = _ORIG_ROUTE
        AdaptiveLink._robust_control_target = _ORIG_TARGET
        AdaptiveLink._robust_control_rx_candidates = _ORIG_CANDS
        AdaptiveLink.receive = _ORIG_RECEIVE
        ps._real_link = _ORIG_REAL
    return restore


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--scenario", action="append", default=None)
    ap.add_argument("--arms", default="A,B,C",
                    help="comma-separated arm letters: A shipped, B full-frame fallback, "
                         "C short-frame fallback, D1 short + deep robust below, D2 short + "
                         "full-frame below")
    ap.add_argument("--rx-window-model", choices=_RX_WINDOW_MODELS, default="ideal",
                    help="how a listen window resolves: 'ideal' (every result above) or "
                         "'tracker', the deployable streaming receiver's measured behaviour "
                         "(docs/bench_results/crawl_receive_fidelity_2026-09-28.md)")
    args = ap.parse_args(argv)
    global RX_WINDOW_MODEL
    RX_WINDOW_MODEL = args.rx_window_model
    every = list(ps.default_scenarios()) + list(ps.deep_fade_scenarios())
    scs = [s for s in every if not args.scenario or s.name in args.scenario]
    names = {"A": "A shipped", "B": "B full-frame fallback", "C": "C short-frame fallback",
             "D1": "D1 short, deep robust", "D2": "D2 short, full below"}
    arms = tuple(names[a.strip()] for a in args.arms.split(","))

    print(f"S2 at N=3/extra=4; {args.seeds} seeds; rx window model {RX_WINDOW_MODEL}; "
          f"evidence class: sim. 'air' = keyed airtime "
          f"from the timeline; 'during' = deliveries before the {FADE_LIFT_S:.0f} s fade lift")
    print(f"{'scenario':<22}{'arm':<24}{'complete':>9}{'during':>8}{'keyd':>7}{'air s':>8}"
          f"{'virt s':>8}  invariants")
    for sc in scs:
        for label in arms:
            restore = _arm(label)
            try:
                done = during = 0
                kd, air, vs, bad = [], [], [], []
                for seed in range(args.seeds):
                    rec, a = _run(sc, seed)
                    ok = bool(rec["delivery_complete"])
                    done += ok
                    td = rec.get("t_delivered_s")
                    during += ok and td is not None and td < FADE_LIFT_S
                    kd.append(rec["keydowns"]); air.append(a); vs.append(rec["elapsed_virtual_s"])
                    bad += [f"{k}@{seed}" for k, v in rec["invariants"].items() if not v["ok"]]
            finally:
                restore()
            print(f"{sc.name:<22}{label:<24}{done:>5}/{args.seeds:<3}{during:>8}"
                  f"{statistics.mean(kd):>7.1f}{statistics.mean(air):>8.0f}"
                  f"{statistics.mean(vs):>8.0f}  {'clean' if not bad else ','.join(bad[:4])}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
