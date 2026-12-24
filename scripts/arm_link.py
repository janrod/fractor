#!/usr/bin/env python3
"""Fly a bench-swept split-baud geometry through the sounding harness.

The mid-ladder hole is the ladder's largest structural defect: **nothing at all**
sits between rung 3 (669.4 bps, floor +0.0 dB@4k) and rung 7 (56.5 bps, floor
−11.0), an **11.8x rate cliff across 11 dB**. P6b measured two geometries that
fill it — `mid-200-m8` at **198.37 bps, floor −2.0** and `mid-100-m8` at
**99.18 bps, floor −7.0** — and they have never been transmitted, because
`run_active_sounding --rungs N` indexes `DEFAULT_LADDER` and a bench arm is not a
rung.

This is the adapter, and it is deliberately the *smallest* thing that closes that
gap: `scripts/run_mary_order_sweep.build()` already returns a real
`SplitBaudLink` — the same class rungs 4–7 fly on — so nothing new is
synthesised here. :class:`ArmLink` only re-shapes that link to the six-attribute
surface `run_active_sounding` uses (`k`, `fs`, `max_burst_frames`,
`frame_airtime_s`, `transmit_burst`, `receive_burst`).

**This adds no rung and changes no default.** `DEFAULT_LADDER` is untouched, no
`rate_idx` moves, and nothing in the station selects these. Putting one of these
geometries *in* the ladder is a design change behind an owner gate (the rung list
is pinned by `test_ladder_order_is_pinned_because_rate_idx_travels_on_the_wire`
because `rate_idx` travels on the wire); keying one one-way to see whether it
decodes over a real path is an instrument, which is not gated. Keep that line
where it is.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arq.phy import RungRx  # noqa: E402
from run_deep_mary_rungs import MID_ARMS  # noqa: E402
from run_mary_order_sweep import Arm, build  # noqa: E402

#: Every arm this adapter will fly, by key. The mid-ladder set is what motivates it;
#: the sweep's other families are reachable the same way if a question needs them.
ARMS_BY_KEY: dict[str, Arm] = {a.key: a for a in MID_ARMS}

#: P9's constant-airtime arms (owner gate 7, 2026-09-28: "P9's L384 candidate proceeds toward a
#: rung, on-air check first: build it as a flyable arm for an A/B against rung 6"). The alias is
#: the name a flight uses; the right-hand side is the arm's key in
#: `scripts/run_p9_constant_airtime.py`, where its geometry and its bench evidence live
#: (`p9_constant_airtime_2026-09-28.md`): rung 6's own 96-bit block and 45.8 s key-down, m=8 R2
#: at 141 ms symbols behind an L384 preamble, floor -22.5 dB@4k against rung 6's -20.0.
#: Like the mid-ladder arms it is NOT a rung: `DEFAULT_LADDER` is untouched and no `rate_idx`
#: moves. Any other P9 arm key is also accepted verbatim, for the same reason the sweep's other
#: families are: reachable if a question needs them, never selected by the station.
P9_ALIASES: dict[str, str] = {"p9-L384": "pre-r18air-L384-m8-R2"}


#: Rung 6's geometry BEFORE its 2026-10-02 re-point at P9's m=8 payload: m=2 R3 at 25 baud behind
#: the L192 (to 2026-09-28) or L384 (2026-09-28..10-02) preamble. "18-m2" keys it at L384,
#: "18-m2-L<n>" at another preamble. It is what every rung-18 block in the corpus up to the
#: re-point actually keyed (`active_sounding_plan.keyed_spec` re-points those blocks here), and
#: the control arm for the on-air A/B against the re-pointed rung.
LEGACY_RUNG18 = re.compile(r"^18-m2(?:-L(\d+))?$")

#: Rung 5's geometry BEFORE its 2026-10-11 re-point onto the 1/T comb (ladder consistency step 5):
#: BFSK at 50 baud on the 120 Hz spacing, R3, behind L192. "17-b50" keys it at L192, "17-b50-L<n>"
#: at another preamble; every rung-17 block in the corpus up to the re-point keyed it.
LEGACY_RUNG17 = re.compile(r"^17-b50(?:-L(\d+))?$")
LEGACY_R17_PAYLOAD = dict(payload_baud=50.0, repeat=3, payload_m=None, payload_tone_spacing=None,
                          payload_f0=None)


def legacy_rung17_link(preamble_len: int = 192):
    from dataclasses import replace
    from modem.split_baud import SplitBaudLink, rung_config
    cfg = replace(rung_config(5, message_len=96, fs=4000.0), **LEGACY_R17_PAYLOAD,
                  preamble_len=int(preamble_len))
    return SplitBaudLink(cfg)


def legacy_rung18_link(preamble_len: int = 384):
    from dataclasses import replace
    from modem.split_baud import SplitBaudLink, rung_config
    from run_p9_constant_airtime import LEGACY_R18_PAYLOAD
    cfg = replace(rung_config(6, message_len=96, fs=4000.0), **LEGACY_R18_PAYLOAD,
                  preamble_len=int(preamble_len))
    return SplitBaudLink(cfg)


def _resolve(key: str):
    """``key -> (arm, link, fs)`` over the mid-ladder arms, then P9's (alias or raw key), then
    rung 6's pre-re-point geometry (``18-m2[-L<n>]``)."""
    m = LEGACY_RUNG18.match(key)
    if m:
        return None, legacy_rung18_link(int(m[1] or 384)), 4000.0
    m = LEGACY_RUNG17.match(key)
    if m:
        return None, legacy_rung17_link(int(m[1] or 192)), 4000.0
    if key in ARMS_BY_KEY:
        arm = ARMS_BY_KEY[key]
        return arm, build(arm), float(arm.fs)
    import run_p9_constant_airtime as p9
    p9_key = P9_ALIASES.get(key, key)
    if p9_key in p9.ARMS_BY_KEY:
        arm = p9.ARMS_BY_KEY[p9_key]
        return arm, p9.build(arm), float(p9.FS)
    raise KeyError(f"unknown arm {key!r}; have {', '.join(sorted(ARMS_BY_KEY))}, "
                   f"{', '.join(sorted(P9_ALIASES))} or any key in "
                   f"run_p9_constant_airtime.ARMS_BY_KEY")


class ArmLink:
    """A swept `Arm` wearing :class:`arq.phy.RungLink`'s interface.

    Split-baud geometries are **one frame per key-down** — own acquisition preamble,
    `max_burst_frames == 1` — exactly like the shipped robust rungs, so repeats are
    consecutive self-contained bursts and `run_active_sounding.render_repeats`
    concatenates them without change.
    """

    def __init__(self, key: str) -> None:
        self.key = key
        self.arm, self._link, self._fs = _resolve(key)

    # --- the surface run_active_sounding uses -------------------------------
    @property
    def k(self) -> int:
        return int(self._link.message_bits)

    @property
    def fs(self) -> float:
        return self._fs

    @property
    def max_burst_frames(self) -> int:
        return 1

    @property
    def frame_airtime_s(self) -> float:
        return float(self._link.total_airtime_s)

    @property
    def info_bps(self) -> float:
        return float(self._link.info_bps)

    def transmit_burst(self, msgs) -> np.ndarray:
        """One message per key-down; more than one is the caller's error, loudly."""
        if len(msgs) != 1:
            raise ValueError(
                f"{self.key} is split-baud and carries one frame per key-down "
                f"(max_burst_frames=1); got {len(msgs)}. Concatenate separate "
                f"transmits, which is what render_repeats does.")
        return self._link.transmit(np.asarray(msgs[0]))

    def receive_burst(self, audio, n_frames: int = 1, gate_k=None, fs=None, burst_len_of=None):
        """``(list[RungRx], info)`` — the shape :meth:`RungLink.receive_burst` returns.

        The rate tripwire is kept: handing a 48 kHz recording to a 4 kHz waveform
        decodes as silence at a 12x time-scale error rather than as an error, which
        is the defect `RungLink` raises on for exactly this reason.
        """
        if fs is not None and int(round(fs)) != int(round(self.fs)):
            raise ValueError(
                f"audio declared at {float(fs):.0f} Hz but arm {self.key} runs at "
                f"{self.fs:.0f} Hz -- resample before decoding")
        try:
            decoded, info = self._link.receive(np.asarray(audio))
        except Exception:                                   # noqa: BLE001
            # A bad reception is ordinary on a half-duplex link; never raise.
            return [RungRx(bits=None)], None
        bits = np.asarray(decoded).astype(int) if decoded is not None else None
        return [RungRx(bits=bits, converged=bits is not None)], info

    def __repr__(self) -> str:
        return (f"ArmLink({self.key!r}: {self.info_bps:.2f} bps, "
                f"{self.frame_airtime_s:.2f} s key-down, fs={self.fs:.0f})")
