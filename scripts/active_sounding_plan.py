#!/usr/bin/env python3
"""The active leg's transmission plan — what gets keyed, when, and for how long.

`docs/reference/prd_channel_sounding.md` §3 and §6, as computation rather than
prose. **This module transmits nothing.** It builds and costs the plan so the
airtime, the power ladder and the legal budget can be checked before the owner's
go/no-go (PRD §9.5), and so the session driver has one place to get its schedule
from rather than inventing it at the radio.

The waveform is the ladder's own (`arq.phy.RungLink`), per CLAUDE.md's
consolidation rule: a rung index goes in and a link comes out. Payloads are
chosen by us and therefore known end to end, so each transmitted frame is both a
decode trial at a known rung and a channel probe of frame length (PRD §3).

    python3 scripts/active_sounding_plan.py                 # the default session
    python3 scripts/active_sounding_plan.py --rungs 0,v4-1,v4-2,3 --repeats 4
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arq.phy import RungLink, selectable_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER  # noqa: E402


def link_for(spec):
    """A ladder rung index, or a swept split-baud arm key, -> a link.

    The mid-ladder hole has nothing between rung 3 (669.4 bps, +0.0 dB@4k) and
    rung 7 (56.5, -11.0), and P6b measured two geometries that fill it. They are
    not rungs and must not silently become rungs -- `rate_idx` travels on the wire
    and the ladder order is pinned by a test -- so they are addressed by key and
    `DEFAULT_LADDER` is untouched. `scripts/arm_link.py` carries that boundary.
    """
    # "<rung>-L<n>": a shipped robust rung flown with an n-symbol acquisition preamble (P11's
    # on-air A/B, owner gate 2026-09-25: rung 4 at L48 vs L192). Same payload, code and k as
    # the rung; only the preamble moves, via `RungLink(preamble_len=)`. Not a rung either.
    # "<rung>-L<n>-k<bits>": also a shorter BLOCK -- A7 (a)'s short control frame is
    # "7-L48-k96" (rung 7 geometry, the 96-bit v4 lean block, L48, 4.16 s), built exactly as
    # `arq.link.AdaptiveLink._robust_ctl_link` builds it for the station.
    if isinstance(spec, str) and "-L" in spec:
        rung, _, rest = spec.partition("-L")
        pre, _, k = rest.partition("-k")
        if rung.isdigit() and pre.isdigit() and (k == "" or k.isdigit()):
            link = RungLink(int(rung), preamble_len=int(pre),
                            message_len=int(k) if k else None)
            if not link.is_robust:
                raise ValueError(f"{spec!r}: a preamble variant needs a robust (split-baud) rung")
            return link
    if isinstance(spec, str) and not spec.lstrip('-').isdigit():
        from arm_link import ArmLink
        return ArmLink(spec)
    return RungLink(int(spec))


#: Every robust rung keyed an L192 preamble until owner gate 9 (2026-09-28) sized it per rung
#: (`docs/bench_results/per_rung_preamble_2026-09-28.md`). A manifest block that does not record
#: ``preamble_len`` predates that change, so it keyed L192 -- whatever the rung ships today.
#: Without this, re-decoding the corpus after rung 4 moved to L48 would search every historical
#: rung-4 capture (all L192) for a 48-symbol preamble the radio never sent, and score each block a
#: failure of the path. Named `4-L192` blocks were always explicit and need none of this.
LEGACY_ROBUST_PREAMBLE_LEN = 192


def payload_of(link) -> dict | None:
    """The split-baud payload a link keys -- order, repetition, baud -- or None for anything else.
    Recorded per block since rung 6's 2026-10-02 payload re-point, for the reason
    `preamble_len_of` is: a rung's waveform can change after it flew."""
    cfg = getattr(getattr(link, "ota", None), "cfg", None) if getattr(link, "is_robust", False) \
        else getattr(getattr(link, "_link", None), "cfg", None)
    if cfg is None or not hasattr(cfg, "payload_baud"):
        return None
    return {"m": int(cfg.payload_m or cfg.m), "repeat": int(cfg.repeat),
            "baud": round(float(cfg.payload_baud), 6)}


def preamble_len_of(link) -> int | None:
    """The acquisition preamble a split-baud link keys, or None for anything else.

    Robust rungs (`RungLink.ota`) and swept arms (`ArmLink._link`) both wrap a `SplitBaudLink`;
    a coherent rung also has a ``cfg.preamble_len`` (its Schmidl-Cox preamble) which is a
    different thing, so only a robust/arm link answers.
    """
    if getattr(link, "is_robust", False):
        return int(link.ota.cfg.preamble_len)
    inner = getattr(link, "_link", None)
    cfg = getattr(inner, "cfg", None)
    return int(cfg.preamble_len) if cfg is not None and hasattr(cfg, "preamble_len") else None


#: The ``rate_idx`` numbering a manifest's rungs use (W-v5 B2, 2026-10-21). A manifest written before that
#: carries no ``index_version`` and numbers its rungs the v4 way; :func:`load_manifest` translates it on load.
INDEX_VERSION = 5
#: Arms named after a waveform the corpus keyed, not after a rung index: they keep their names.
_LEGACY_NAMED = re.compile(r"^(18-m2|17-b50|p9-)")


def v4_spec_to_v5(spec):
    """A v4 rung spec (an int, ``"16"``, ``"16-L48"``) in v5 numbering; named legacy arms pass through.

    A retired v4 rung (1, 2, 4, 5, 7) has no v5 index and comes back as ``"v4-<spec>"``: its waveform was deleted
    with the v5 renumbering, so a block keyed on it can be listed but no longer decoded."""
    from arq.rate_control import V4_RATE_IDX
    inv = {v4: v5 for v5, v4 in V4_RATE_IDX.items()}
    if isinstance(spec, int) or (isinstance(spec, str) and spec.lstrip("-").isdigit()):
        v = int(spec)
        return inv[v] if v in inv else f"v4-{v}"
    if isinstance(spec, str) and not _LEGACY_NAMED.match(spec):
        m = re.match(r"^(\d+)(-.*)$", spec)
        if m:
            n = int(m.group(1))
            return f"{inv[n]}{m.group(2)}" if n in inv else f"v4-{spec}"
    return spec


def load_manifest(path) -> dict:
    """A sounding session's ``manifest.json`` with every rung in v5 numbering (the v4 value kept as ``v4_rung``)."""
    import json
    man = json.loads(Path(path).read_text())
    if man.get("index_version") != INDEX_VERSION:
        for b in man.get("blocks", []):
            if "rung" in b:
                b["v4_rung"] = b["rung"]
                b["rung"] = v4_spec_to_v5(b["rung"])
        if isinstance(man.get("rungs"), list):
            man["rungs"] = [v4_spec_to_v5(r) for r in man["rungs"]]
        if isinstance(man.get("tx_spectrum"), dict):
            man["tx_spectrum"] = {str(v4_spec_to_v5(k)): v for k, v in man["tx_spectrum"].items()}
        man["index_version"] = INDEX_VERSION
    return man


def credited_key(k, block=None) -> str:
    """The scorecard row a decoded block is credited to: the v5 rung, or the flown variant it really keyed."""
    k=str(k)
    # Rung 6 was re-pointed at P9's m=8 R2 payload on 2026-10-02. A rung-18 block that does not
    # record its payload predates that and flew the binary 25-baud geometry, so it is credited to
    # "18-m2" (`active_sounding_plan.keyed_spec`), never to the rung that ships today.
    if k=="6" and block is not None and "payload" not in block: return "18-m2"
    # Rung 5 was re-pointed onto the 1/T comb on 2026-10-11; a block without a payload record or
    # with the old binary payload flew the 50-baud BFSK geometry, credited to "17-b50".
    if k=="5" and block is not None and block.get("payload", {"m": 2}).get("m") == 2: return "17-b50"
    # ...and the P9 arm it was re-pointed at IS that geometry, byte for byte
    # (`test_rung_18_keys_exactly_the_p9_arm_it_was_repointed_at`), so its frames are rung 6's.
    if k=="p9-L384": return "6"
    return {"4-L192":"4","4-L048":"4-L48"}.get(k,k)


def keyed_spec(block: dict):
    """The `link_for` spec that reproduces what a manifest block actually keyed.

    A string rung is already explicit ("4-L48", "p9-L384"). An integer robust rung is
    re-pointed at its RECORDED preamble (`LEGACY_ROBUST_PREAMBLE_LEN` when the block predates
    recording it) whenever that differs from what the rung ships now. Coherent rungs pass
    through. The payload is unaffected: `run_active_sounding.frame_bits` keys on the manifest
    rung, not on this spec.
    """
    rung = block["rung"]
    if isinstance(rung, str) and not rung.lstrip("-").isdigit():
        # A rung-6 VARIANT keyed before the 2026-10-02 re-point ("18-L192", no payload record)
        # sent the m=2 R3 payload, like the integer case below; today's "18-L192" would rebuild
        # it on the re-pointed payload and decode none of it (the 2026-10-10 corpus re-score
        # lost all 11 such frames until this mapped them).
        if rung.startswith("6-L") and "payload" not in block:       # v4 "18-L<n>", translated on load
            return "18-m2-" + rung[len("6-"):]
        return rung
    rung = int(rung)
    link = link_for(rung)
    if not getattr(link, "is_robust", False):
        return rung
    pre = int(block.get("preamble_len", LEGACY_ROBUST_PREAMBLE_LEN))
    # Rung 6's PAYLOAD changed on its 2026-10-02 re-point (P9's m=8 R2 at 7.09 baud). Blocks keyed
    # since then record the payload they sent; a rung-6 block without that record predates the
    # re-point and keyed the m=2 R3 25-baud payload, so it decodes as that ("18-m2-L<pre>").
    if rung == 6 and "payload" not in block:
        return f"18-m2-L{pre}"
    # Rung 5 was re-pointed onto the 1/T comb on 2026-10-11 (16-FSK, R1). A rung-5 block that
    # records no payload (all before 2026-10-02) or records the old binary R3 payload flew the
    # 50-baud BFSK geometry, so it decodes as that ("17-b50-L<pre>").
    if rung == 5 and block.get("payload", {"m": 2}).get("m") == 2:
        return f"17-b50-L{pre}"
    # Rung 4's DATA block became 448 bits at the v8 flip (2026-11-11); a block that records no k keyed the 96-bit frame.
    if rung == 4 and int(block.get("k", 96)) != int(link.k):
        return f"4-L{pre}-k{int(block.get('k', 96))}"
    return rung if pre == preamble_len_of(link) else f"{rung}-L{pre}"

# Longest frame a sounding block may key by default. The binding constraint is
# the BLOCK, not the frame: a block is `repeats` frames, so at the default 3 this
# caps a key-down near 15 s and the whole session under the 50% duty cap.
#
# The crawl rungs (4-6) are on `selectable_rungs` — admitted under its 64 s
# robust cap, which exists so a marginal link can fall back to them — but their
# frames are 14.6, 27.1 and 45.8 s, so three repeats is a 44.8-138.4 s key-down.
# Defaulting to the whole selectable ladder produces a plan that this module's
# own `check_plan` rejects, on the watchdog bound and the duty cap both. Measured
# on the shipped ladder: rungs 0-3 cost 81 frames / 1.2 min keyed / 3.4 min wall
# at 36% duty; adding rung 4 alone takes it to 59% duty. Sound a crawl rung
# deliberately with --rungs (and fewer --repeats) if a path warrants it.
SOUNDING_MAX_FRAME_S = 5.0

# Drive steps, as fractions of full output. Three purposes at once (PRD §9.4):
# keeping near receivers out of overload, finding each path's usable level, and
# staying legal — the megatest measured the FTX-1F emitting +10..+16 dB of
# out-of-band energy at full drive, falling to +0.9 dB at the -9 dB step
# (docs/bench_results/megatest_2026-09-15.md), so the ladder is not optional.
DEFAULT_DRIVE_STEPS = (1.0, 0.35, 0.1)      # 0, -9, -20 dB


# Gap between frames, and between drive steps. The inter-step gap is long enough
# for a receiver's AGC to settle even though ours is off — some of the fan-out
# receivers will be running theirs.
FRAME_GAP_S = 0.5
STEP_GAP_S = 5.0


@dataclass(frozen=True)
class Transmission:
    """One keyed block: a rung, a drive level, and a repeat count."""

    rung: int | str
    drive: float
    repeats: int
    frame_airtime_s: float

    @property
    def keyed_s(self) -> float:
        """Key-down time for this block, gaps between its frames included."""
        return self.repeats * self.frame_airtime_s + (self.repeats - 1) * FRAME_GAP_S


def gap_after(t: "Transmission") -> float:
    """Idle time owed after a block — never shorter than the block's own key-down.

    A flat 5 s gap is right behind a 1.7 s coherent frame and wrong behind a
    27 s crawl frame: it puts the session at 84% duty, which the plan check then
    refuses. Both reasons the duty rule exists scale with the key-down — band
    time other people can use, and time for the finals to cool — so the gap
    scales with it too, and a deep-rung session is flyable by construction
    rather than by overriding the guard.
    """
    return max(STEP_GAP_S, t.keyed_s)


@dataclass(frozen=True)
class SessionPlan:
    """A whole session: every transmission, in order, with its costs."""

    transmissions: tuple[Transmission, ...]
    drive_steps: tuple[float, ...]

    @property
    def keyed_s(self) -> float:
        return sum(t.keyed_s for t in self.transmissions)

    @property
    def wall_s(self) -> float:
        """Wall-clock length including the gaps between blocks, **and after the last**.

        The trailing gap is counted because it is real: the finals need to cool
        after the final key-down exactly as after any other, and a session that
        claims to end the instant PTT drops is overstating its own duty cycle.
        With `gap_after` never shorter than the key it follows, counting every
        gap puts any plan at or under 50% duty by construction.
        """
        return self.keyed_s + sum(gap_after(t) for t in self.transmissions)

    @property
    def longest_key_down_s(self) -> float:
        """The longest single key-down, which is what the PTT watchdog bounds."""
        return max((t.keyed_s for t in self.transmissions), default=0.0)

    @property
    def duty_cycle(self) -> float:
        return self.keyed_s / self.wall_s if self.wall_s else 0.0

    def frames(self) -> int:
        return sum(t.repeats for t in self.transmissions)


def default_sounding_rungs() -> list[int]:
    """The selectable ladder, minus anything whose frame is too long to sound with.

    See `SOUNDING_MAX_FRAME_S`. Returns the coherent set (0-3) on the shipped
    ladder: 81 frames, 1.2 min keyed, 3.4 min wall, 36% duty, longest key-down
    5.0 s.

    Rungs the selector opens only at a calibrated drive (rung 15, owner gate 2026-10-18) are left
    out: a sounding keys its own drive steps, loudest first, and calibrates nothing, and 64-QAM at
    an uncalibrated drive splattered past the US limit (`p_emit_ftx1f_2026-10-18.md`). Name one
    explicitly to sound it.
    """
    return sorted(r for r in selectable_rungs()
                  if RungLink(r).frame_airtime_s <= SOUNDING_MAX_FRAME_S
                  and not DEFAULT_LADDER[r].needs_calibrated_drive)


def build_plan(rungs: list, repeats: int = 3,
               drive_steps: tuple[float, ...] = DEFAULT_DRIVE_STEPS,
               keep_order: bool = False) -> SessionPlan:
    """Every rung at every drive step, highest drive first.

    Order matters: the loud steps go first, while the operator is certainly
    watching, and the quiet ones after. Rungs ascend within a step so a session
    truncated part-way still holds the robust rungs, which are the ones a marginal
    path will actually have carried.

    ``keep_order=True`` keys the rungs exactly as given, duplicates included, so an A/B
    pair can be INTERLEAVED (``4,4-L192,4,4-L192``). Added 2026-09-28: sorting grouped
    each arm's blocks minutes apart, and a 20 m path moved 15-18 dB in four minutes between
    the L48 and L192 arms, so the arm keyed later saw a different channel.
    """
    if not rungs:
        raise ValueError("no rungs to transmit")
    if repeats < 1:
        raise ValueError("repeats must be >= 1")
    if not drive_steps or not all(0 < d <= 1.0 for d in drive_steps):
        raise ValueError("drive steps must lie in (0, 1]")

    out: list[Transmission] = []
    for drive in sorted(drive_steps, reverse=True):
        order = list(rungs) if keep_order else sorted(rungs, key=lambda r: (isinstance(r, str), r))
        for rung in order:
            link = link_for(rung)
            out.append(Transmission(rung=rung, drive=drive, repeats=repeats,
                                    frame_airtime_s=link.frame_airtime_s))
    return SessionPlan(tuple(out), tuple(sorted(drive_steps, reverse=True)))


def check_plan(plan: SessionPlan, watchdog_max_key_s: float,
               session_budget_s: float) -> list[str]:
    """Reasons this plan must not be run. Empty list means it passes.

    Fails closed on purpose: a plan that keys longer than the PTT watchdog's
    bound will be cut off mid-transmission by the watchdog, which is the correct
    behaviour of the watchdog and a broken session.
    """
    problems = []
    if plan.longest_key_down_s >= watchdog_max_key_s:
        problems.append(
            f"longest key-down {plan.longest_key_down_s:.1f} s reaches the PTT "
            f"watchdog bound {watchdog_max_key_s:.1f} s — the watchdog would cut "
            f"the transmission; shorten --repeats or drop the slowest rung")
    if plan.wall_s > session_budget_s:
        problems.append(
            f"session runs {plan.wall_s / 60:.1f} min, past the "
            f"{session_budget_s / 60:.1f} min budget")
    if plan.duty_cycle > 0.5:
        problems.append(
            f"duty cycle {plan.duty_cycle:.0%} is above 50%; leave the band time "
            f"to be used by others and the finals time to cool")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rungs", default=None,
                    help="comma-separated rung indices (default: the soundable ladder — "
                         "see SOUNDING_MAX_FRAME_S for why that is not all of it)")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--drive", default=",".join(str(d) for d in DEFAULT_DRIVE_STEPS))
    ap.add_argument("--watchdog-max-key-s", type=float, default=90.0)
    ap.add_argument("--session-budget-min", type=float, default=20.0)
    args = ap.parse_args(argv)

    rungs = ([int(r) for r in args.rungs.split(",")] if args.rungs
             else default_sounding_rungs())
    drive = tuple(float(d) for d in args.drive.split(","))
    plan = build_plan(rungs, args.repeats, drive)

    print(f"rungs {rungs}, {args.repeats} frames each, drive steps "
          f"{[f'{d:.2f}' for d in plan.drive_steps]}")
    print(f"{'rung':>5} {'drive':>6} {'frames':>7} {'frame s':>9} {'keyed s':>9}")
    for t in plan.transmissions:
        print(f"{t.rung:>5} {t.drive:>6.2f} {t.repeats:>7} "
              f"{t.frame_airtime_s:>9.2f} {t.keyed_s:>9.1f}")
    print(f"\ntotal {plan.frames()} frames, keyed {plan.keyed_s / 60:.1f} min, "
          f"wall {plan.wall_s / 60:.1f} min, duty {plan.duty_cycle:.0%}, "
          f"longest key-down {plan.longest_key_down_s:.1f} s")

    problems = check_plan(plan, args.watchdog_max_key_s, args.session_budget_min * 60)
    if problems:
        print("\nPLAN REJECTED:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\nPlan is within the watchdog bound, the session budget and the duty cap.")
    print("It is NOT approved to transmit: PRD §9.5 owner gate is still open.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
