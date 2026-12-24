"""Wall-clock-faithful two-station simulator — the missing turn-timing instrument.

The 2026-08-29 adversarial review's meta-finding (``docs/reference/adversarial_review_2026-08-29.md``,
"The structural discovery"): the turn-timing layer shipped **untested** because no harness
consumes ``TurnAction.listen_s``. ``arq.two_station_sim`` and ``scripts/run_station_sim`` hand
bursts across atemporally — they never model wall-clock, so the sender's listen window, the
receiver's full blocking record, PTT turnaround and decode latency are all invisible, and the
sim gate is "structurally blind" to review finding T1 (the sender's window cannot contain the
peer's reply; every data turn times out into a retransmit and an RF collision).

This module builds the instrument the review says is missing (todo WS0.1): **two complete
stations — the real** :class:`~arq.turn.TurnSession` **over the real**
:class:`~arq.link.AdaptiveLink` **— exchanging passband audio on one shared virtual
timeline.** It mirrors the live loop in ``scripts/stations/station_v0_03.py`` ``live()`` (the
transmit / record-full-window / decode / ``on_burst`` / ``on_peer_report`` / ``rechunk`` call
shapes — see that function's TX / ``dev.record`` / ``link.receive`` / ``sess.on_burst`` /
``link.on_peer_report`` / ``sess.rechunk`` sequence), **not** the atemporal shortcut in
``arq.two_station_sim``. That fidelity is the whole point: a listen window that expires before
the reply can arrive is exactly what the review found, and only a clock that consumes
``listen_s`` can see it.

Faithfulness demands the RF timeline be **causally consistent**: an emission any station places
inside a window another station is recording must be audible to that recording, whatever order
the scheduler happened to visit the two stations. The first cut broke this — it ran each
station's whole turn atomically, so a peer transmit scheduled *earlier* in virtual time than a
window's close but processed *later* was invisible to that already-captured window (measured:
8/15 captures missed on-air audio, 6 of them a fully-contained decodable burst). The fix is
event-driven resolution: transmit and listen-close are separate scheduled events on one queue,
drained in time order, so a window's ``capture`` at its close sees every emission whose
transmit event fired earlier in virtual time — including the peer's reply that lands inside it.
That the reply *does* now land inside the initiator's window on some turns is not a bug to hide:
it is the limp-along path the 2026-08-28 field contact took (it completed at ~8.4 s cadence on
this same window arithmetic), and the honest T1 signature is the degraded cadence plus timeout
retransmits plus collisions, not a fabricated zero delivery.

Four models, all named in the WS0.1 brief:

* **Virtual clock** — event-driven, no real ``sleep``. Each station alternates *transmit*
  (consumes the burst's true audio duration) and *listen* (consumes the full ``action.listen_s``
  exactly as the live loop's blocking ``dev.record`` does — fixed length, no early exit,
  ``radio/hardware.py`` ``SoundDeviceAudio.record`` = ``sd.rec + sd.wait``).
* **PTT** — ``key_up_s`` / ``key_down_s`` bracket every transmission; the default sum is the
  field ``PTT_ALLOWANCE_S=0.3`` the live loop charges (``station_v0_03.py`` ``PTT_ALLOWANCE_S``),
  the part of the fixed ``turnaround_s=0.5`` slot the end-to-key-up span cannot see.
* **Decode latency** — after a window closes, decoding costs virtual time
  ``= n_decode_attempts x per_slot_s x cpu_factor``. ``cpu_factor`` is a **ratio, never a
  wall-clock reading on this box** (CLAUDE.md, "Timing is a ratio, never a budget"): 1.0 is
  the M4-class ~0.07 s/slot the field log measured, ~8-10 is the Pi-class multiplier CLAUDE.md
  cites. The dev container's own wall clock means nothing here and is not read.
* **RF** — the channel hears the *sum* of whatever both stations emit; overlapping key-downs
  corrupt each other naturally (a listen window that captures two overlapping bursts decodes
  neither). Audio rides ``radio.tnc.make_hf_channel`` (4 kHz-calibrated AWGN — the gotcha in
  ``docs/LESSONS.md``: without the ``(fs/2)/4000`` factor AWGN reads 7.78 dB too easy).

The output is a timeline log — every key-down / key-up / window-open / window-close / decode
with virtual timestamps — plus a session verdict (delivered, bit-exact, cadence stats,
collision count). ``scripts/run_wallclock_sim.py`` prints it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .frame import FrameType
from .link import DEFAULT_LADDER, AdaptiveLink, DeliveryFeed, absorb_window, refit_for_rung
from .phy import RungLink, cap_natural_drive, resample_rational
from .turn import DEFAULT_FADE_HOLD_S, TurnAction, TurnConfig, TurnRole, TurnSession

try:  # radio/ deps are import-guarded so the offline sim never needs hardware (CLAUDE.md)
    from radio.tnc import make_hf_channel
except Exception:  # pragma: no cover - radio import failure is a real environment fault
    make_hf_channel = None  # type: ignore[assignment]

# radio.streaming is dependency-free (numpy + typing only — no sound card / serial), so the
# StreamingCapture contract is safe to import into the offline sim (CLAUDE.md import-guard rule
# is about *hardware* deps; this has none). It is the WS2 receive contract this backend fulfils.
from radio.streaming import StreamingCapture

__all__ = [
    "PttModel",
    "CpuModel",
    "RadioChannel",
    "CausalityViolation",
    "Emission",
    "TimelineEvent",
    "WallClockStation",
    "WallClockStreamingCapture",
    "WallClockSim",
    "WallClockResult",
    "build_stations",
    "make_streaming_receiver",
    "FIELD_TURNAROUND_S",
    "FIELD_PTT_ALLOWANCE_S",
    "M4_PER_SLOT_S",
    "LOCALIZE_PASS_RATIO",
    "ceiling_poll_elapsed_s",
    "carrier_up_energy_s",
    "paced_advance",
]

# Field settings the live station ships (station_v0_03.py): the turnaround slot is a fixed
# 0.5 s constant, 0.3 s of which is the PTT allowance covering CAT/relay latency and the audio
# device starting. Named here so the harness default IS the flown configuration.
FIELD_TURNAROUND_S = 0.5
FIELD_PTT_ALLOWANCE_S = 0.3
# M4-class decode cost per frame slot: the field log's "one real burst decodes in ~70 ms on an
# M4 Max" (docs digest of ota_10m_field_v03.md). This is the cpu_factor=1.0 anchor; it is a
# measured RATIO used to scale virtual time, not a wall-clock reading taken on this container
# (CLAUDE.md: real-time feasibility is a Pi/port question, unanswerable here).
#
# UNRECONCILED, flagged 2026-09-13: this 0.07 s is the denominator of the only quantified port
# requirement in the repo (the ">=4x decode speedup", `prd_rust_port.md` §1.4, restated by
# `test_wallclock_sim.py`). The two-station bench measured **0.334 s** for one anchor-rung
# `receive_burst` on real captures -- 4.8x apart. No measurement here separates them, and they may
# not be the same quantity. Naming the port's real target is Stage 0 work; until then, treat any
# speedup factor derived from this constant as unfounded rather than conservative.
M4_PER_SLOT_S = 0.07
# WS2 streaming resolve margin: how long after a peer emission's end the receive can genuinely
# declare the burst over. It is the pipeline's carrier-drop detection latency — the short trailing
# RMS window (~0.12 s) plus the quiet hold (~0.1 s) plus a poll quantum of slack — so a close
# scheduled at `burst_end + this` gives the receive time to resolve without waiting the ceiling.
# Kept small so an anchor-class reply keys close to `burst_airtime + decode + turnaround` and
# lands inside the sender's window (the A3 teardown case that a full sub-window latency broke).
_STREAM_RESOLVE_MARGIN_S = 0.35
# One onset-LOCALIZATION detect pass (0.5 s sub-window, `StreamingReceiver.localize_onset`) as a
# RATIO of the M4 anchor slot (idle blind gap, 2026-09-14 night). Localization runs at resolution,
# after the capture has stopped, so its passes are latency the next window waits for. Measured on
# the M4-class host, process time, BLAS threads pinned, 9 repeats: 3.76-3.90 ms per pass over a
# 5 s noise-only idle window (46 passes), i.e. 0.054 x the 0.07 s anchor. Cross-check against the
# on-air replay of the IC-7300's idle window (station link: 12 taps, T/2): localize 0.17 s over
# 46 passes = 3.7 ms, against a 78 ms/slot decode = 0.047. The existing `detect_per_slot_s`
# (acq_detect 0.2488) was measured over a full window and would price this pass ~4.6x too high:
# a 0.80 s localize on an idle window whose whole on-air resolution gap measured 0.23-0.73 s.
LOCALIZE_PASS_RATIO = 0.054
# One streaming detect pass (a 0.5 s sub-window, `StreamingReceiver.detect_cfar`) as a ratio of a one-slot decode,
# measured 2026-11-22 (see `CpuModel.detect_per_slot_s`).
DETECT_PASS_RATIO = 0.068


def paced_advance(t_now: float, t_open: float, mark_s: float, dt_s: float, fs: float,
                  block_samples: int | None) -> tuple[float, float]:
    """One poll's clock advance, as the receiving backend paces it. Returns ``(t_now, mark_s)``.

    ``block_samples=None`` is the ideal backend :class:`WallClockStreamingCapture` always was: the
    clock moves exactly ``dt_s`` (``StreamingReceiver._advance`` -> ``cap.advance(poll_s)``).
    An integer mirrors the sound card, ``radio.streaming.SoundCardStreamingCapture.advance``: its
    sample clock (``elapsed_s = captured samples / device_fs``) moves only in whole PortAudio
    blocks, the call waits until that clock reaches ``mark + dt``, and the mark becomes
    ``max(target, elapsed)``. So every poll lands on a block boundary, and with 512-sample blocks
    at 48 kHz the 0.1 s poll becomes 0.10667 s: the grid the on-air replay reproduced (ceiling
    tested at 5.0133 s against a 4.929 s ceiling). The block size is the host's choice
    (``blocksize=0``), so it is a scenario parameter, not a constant.
    """
    dt = max(0.0, float(dt_s))
    if block_samples is None:
        return t_now + dt, mark_s + dt
    elapsed = t_now - t_open
    target = mark_s + dt
    if elapsed < target:
        blocks = int(np.ceil(target * fs / int(block_samples) - 1e-9))
        elapsed = blocks * int(block_samples) / fs
        t_now = t_open + elapsed
    return t_now, max(target, elapsed)


def ceiling_poll_elapsed_s(listen_s: float, *, fs: float, poll_s: float | None = None,
                           block_samples: int | None = None, t_open: float = 0.0) -> float:
    """Capture-elapsed of the first poll at which the receiver's listen ceiling can fire.

    ``StreamingReceiver._frame_driven_poll`` reads, then tests ``elapsed >= listen_s``, then advances by ``poll_s`` (``DEFAULT_POLL_S`` = 0.1 s unless the receiver was
    built otherwise; the station builds it with the default). So the ceiling is only ever decided on
    the poll grid, the first grid point at or past ``listen_s``, not at ``listen_s`` itself. The
    grid is walked with :func:`paced_advance` from ``t_open`` with the same float accumulation the
    capture's cursor uses, so the two cannot disagree at a boundary.
    """
    if poll_s is None:
        from .streaming_rx import DEFAULT_POLL_S
        poll_s = DEFAULT_POLL_S
    t, mark = float(t_open), 0.0
    for _ in range(1_000_000):
        if t - t_open >= listen_s:
            return t - t_open
        t, mark = paced_advance(t, t_open, mark, poll_s, fs, block_samples)
    raise RuntimeError("ceiling poll grid did not reach the ceiling")  # pragma: no cover


def carrier_up_energy_s(snr4k_db: float | None, fs: float) -> float:
    """Seconds of burst energy the carrier tracker needs in its trailing window to declare "on".

    Closed form from ``arq.streaming_rx._CarrierTracker``: carrier-up needs the trailing RMS over
    ``rms_window_s`` (0.12 s) to reach ``on_mult`` (1.35) times the band floor. With ``d`` seconds
    of signal at power ``S`` in that window over broadband noise ``N``, the RMS ratio squared is
    ``1 + (S/N)(d/W)``. The channel sets ``N`` from the 4 kHz SNR (``RadioChannel._floor_sigma2``),
    so ``S/N = snr_lin x 4000/(fs/2)``, and ``d = W (on_mult^2 - 1) / (S/N)``: 11.8 ms at
    +17 dB@4k, 59 ms at +10, 1.9 ms at +25 (48 kHz). No SNR set means no modelled noise: 0.
    """
    if snr4k_db is None:
        return 0.0
    from .streaming_rx import _CarrierTracker
    w, k = float(_CarrierTracker.rms_window_s), float(_CarrierTracker.on_mult)
    s_over_n = 10.0 ** (float(snr4k_db) / 10.0) * 4000.0 / (float(fs) / 2.0)
    return w * (k * k - 1.0) / s_over_n


@dataclass
class PttModel:
    """PTT / turnaround delays around a transmission, in virtual seconds.

    Split from the airtime so the harness charges the same terms the live loop does:
    ``key_up_s`` (relay + CAT settle before audio flows) and ``key_down_s`` (TX/RX switch).
    Their sum defaults to the field ``PTT_ALLOWANCE_S`` (0.3 s), the part of the turnaround
    the station's own end-to-key-up span cannot see (``station_v0_03.py`` comment on the slot).
    """

    key_up_s: float = FIELD_PTT_ALLOWANCE_S / 2.0
    key_down_s: float = FIELD_PTT_ALLOWANCE_S / 2.0

    @property
    def total_s(self) -> float:
        return self.key_up_s + self.key_down_s


@dataclass
class CpuModel:
    """Decode-latency model: virtual seconds to decode one closed listen window.

    ``per_slot_s`` is the M4-class cost of one frame-slot decode attempt (:data:`M4_PER_SLOT_S`).
    ``cpu_factor`` scales it to the target machine as a **ratio** (CLAUDE.md, "timing is a
    ratio, never a budget"): 1.0 = M4 Max, ~8-10 = a Pi-4 (CLAUDE.md's several-fold-slower
    per-core figure, corroborated by the review's "0.160 s on M4 Max scales to ~0.8-1.6 s on a
    Pi" for the gated in-session window). The cost charged for a window is
    ``n_slots x per_slot_s x cpu_factor``, where ``n_slots`` is how many slots the receiver
    actually tried to decode (the live loop sizes this from the window length; see
    :meth:`WallClockStation.decode_slots`).
    """

    per_slot_s: float = M4_PER_SLOT_S
    cpu_factor: float = 1.0
    # Streaming-mode per-poll detect cost (WS2 stage 2.5). The detect pass is a fraction of a
    # decode (`acq_detect` ≈ 0.2488 × the rung-3 slot; PRD §4), so it is charged from a separate
    # per-slot cost. Defaults to the field-measured `acq_detect` ratio × the same anchor
    # `per_slot_s` scales, so a `CpuModel()` with no budget file still charges a plausible detect
    # cost. `cpu_factor` multiplies it identically (the Pi is slower at detect too).
    # Recalibrated 2026-11-22 for the frame-driven receiver, whose every detect is one 0.5 s sub-window pass
    # (prd_frame_driven_receiver_2026-11-22.md): measured on one machine in one session (M2 Max, process time, BLAS
    # pinned, medians of 5), a pass costs 0.820 ms against a 12.1 ms one-slot rung-3 decode, a ratio of 0.068 --
    # consistent with the sub-window ratio LOCALIZE_PASS_RATIO measured on 2026-09-14 (0.054). The 0.2488 it replaces
    # was measured over a full window (the note at LOCALIZE_PASS_RATIO).
    detect_per_slot_s: float = M4_PER_SLOT_S * DETECT_PASS_RATIO
    # One onset-localization pass, run after capture stops (:data:`LOCALIZE_PASS_RATIO`).
    localize_per_pass_s: float = M4_PER_SLOT_S * LOCALIZE_PASS_RATIO
    # Station work between the resolving decode and the next capture opening: `cap.stop()`,
    # `RxTurn.after_decode` (print, `rx` log record, `absorb_window`) and the loop back to
    # `cap.start()` (`station_v0_03.py`, the streaming branch of `live()`). Not separately
    # measured, so 0.0: the on-air gap (0.23-0.73 s) brackets localize + decode (0.48 s replayed)
    # without separating this term. A scenario may set it; `cpu_factor` scales it.
    post_decode_s: float = 0.0

    def decode_s(self, n_slots: int) -> float:
        return max(0, int(n_slots)) * self.per_slot_s * self.cpu_factor

    def detect_keep_up(self, detect_polls: int, span_s: float) -> tuple[float, float]:
        """Can the detect pass keep up with the ring? Returns ``(need_s, margin)``.

        The streaming model grants the detect polls free concurrency with the burst's airtime —
        they run WHILE the ring fills, so they add nothing to the reply latency
        (:meth:`WallClockSim._close_and_decode_streaming`). That grant is only payable if the
        machine can actually run ``detect_polls`` detect passes inside the ``span_s`` seconds the
        ring took to fill, and nothing checked it. Measured at the field configuration
        (``build_stations(b"CQ DE FRACTOR TEST 20B", max_burst=16)``, snr 12, cfo 8, seed 1,
        streaming, 30 key-downs): ``need_s / span_s`` = **0.174 x cpu_factor** over the LIVE polls,
        so the margin is 5.74x on the M4-class anchor (``cpu_factor = 1``), 1.44x at 4 and 0.96x at
        6. It was 0.32 x cpu_factor (3.1x, breakeven ~3.1) while onset-localization passes were
        counted here too; they run after the capture stops, so since 2026-09-14 night the caller
        passes ``detect_polls - localize_passes`` and charges localization as resolution latency
        (:meth:`resolution_s`). Above ``cpu_factor ~= 5.7`` the concurrency premise is unpayable
        and the excess is charged as post-capture latency — a receiver that cannot poll in real
        time falls behind the ring and resolves the burst late, which is exactly that shape.

        ``need_s = detect_polls x detect_per_slot_s x cpu_factor``; ``margin = span_s / need_s``,
        ``inf`` when nothing was polled. ``margin >= 1`` keeps up.
        """
        need_s = max(0, int(detect_polls)) * self.detect_per_slot_s * self.cpu_factor
        if need_s <= 0.0:
            return 0.0, float("inf")
        return need_s, float(span_s) / need_s

    def localize_s(self, localize_passes: int) -> float:
        """Post-capture onset-localization cost: ``passes x localize_per_pass_s x cpu_factor``."""
        return max(0, int(localize_passes)) * self.localize_per_pass_s * self.cpu_factor

    def resolution_s(self, localize_passes: int, decode_frames: int) -> float:
        """The BLIND GAP after a streaming window stops: localize + decode + post-decode.

        On air the capture is inactive from ``cap.stop()`` until the next ``cap.start()``
        (``SoundCardStreamingCapture._ingest`` discards every block while inactive), and the
        station only reaches the next ``start`` after the resolving decode and ``after_decode``
        (``station_v0_03.live()``). So audio keyed in this span is never seen by the next window.
        On a keyed turn the gap is hidden inside the reply latency; on a listen-only follow-up
        (an idle responder's back-to-back windows) it is a hole in the receiver's coverage.
        Measured on air 0.23-0.73 s; replayed noise-only idle resolution 0.17 s localize +
        0.31 s decode (bench log 2026-09-14 night).
        """
        return (self.localize_s(localize_passes) + self.decode_s(decode_frames)
                + max(0.0, self.post_decode_s) * self.cpu_factor)

    def streaming_cost_s(self, detect_polls: int, decode_frames: int) -> float:
        """Virtual seconds a streaming receive charges — the PollAccounting composition (PRD §4).

        ``detect_polls × detect_per_slot + decode_frames × per_slot``, both scaled by
        ``cpu_factor``. This is the same arithmetic
        :meth:`arq.streaming_rx.PollAccounting.cost_s` prices (``detect_polls × detect +
        decode_frames × decode``), placed **after** capture per the 2.4 caveat (the pipeline
        runs one ``receive`` over the assembled span at burst-end, so the decode cost lands at
        the stop, not overlapping the airtime). Model and implementation charge the identical
        composition — the ``test_cost_model_burst_structure_matches_what_the_phy_transmits``
        precedent, asserted by the streaming parity test.
        """
        detect = max(0, int(detect_polls)) * self.detect_per_slot_s * self.cpu_factor
        decode = max(0, int(decode_frames)) * self.per_slot_s * self.cpu_factor
        return detect + decode

    @classmethod
    def from_budget(cls, path: str | Path, *, rung: int = 3,
                    success: bool = True,
                    cell: str | None = None,
                    op: str | None = None,
                    anchor_s: float = M4_PER_SLOT_S,
                    cpu_factor: float = 1.0) -> "CpuModel":
        """Load per-rung decode cost from a ``cpu_budget.json`` produced by
        ``scripts/run_cpu_budget.py`` and return a :class:`CpuModel` whose
        ``per_slot_s`` is the **anchor** scaled by the rung's measured ratio.

        The budget JSON stores costs as **ratios** to the reference operation
        (rung-3 success decode = 1.0) alongside the reference's absolute median
        process time.  The *ratio* is the portable quantity; the reference's
        absolute seconds are **host-specific** (the JSON's own ``platform_note``
        says so) and must NOT set the sim's decode base.  So this loader takes an
        explicit ``anchor_s`` — the field-measured M4-class per-slot cost
        (:data:`M4_PER_SLOT_S` ≈ 0.07 s) by default — and multiplies it by the
        rung/path ratio, so the ratio *shape* comes from the budget while the
        *scale* stays the M4 anchor the field log established (CLAUDE.md:
        "timing is a ratio, never a budget"; ratios-not-absolute-seconds).

        This is the fix for the 2026-08-29 review §6: the earlier loader set
        ``per_slot_s = reference_process_s.median × ratio``, silently replacing
        the M4 anchor (70 ms) with the *measurement host's* absolute seconds
        (~44 ms on the builder's Apple-Silicon box), making every sim run that
        loaded the budget ~1.6× optimistic on decode latency, with the Pi-class
        factor then multiplying the wrong base.  ``reference_process_s`` is now
        used for provenance only, never as the scale.

        The rung-3 success ratio is 1.0 by construction, so
        ``from_budget(rung=8, success=True)`` reproduces the scalar default
        exactly (``per_slot_s == M4_PER_SLOT_S``): the loader stays additive to
        the existing scalar path.

        Default behaviour of :class:`CpuModel` is **unchanged** — the scalar
        ``per_slot_s`` path (``M4_PER_SLOT_S``) remains the dataclass default;
        this constructor is an *additive* loader that is only called explicitly.

        Parameters
        ----------
        path:
            Path to ``results/cpu_budget.json`` (or any compatible file).
        rung:
            Ladder rung whose decode ratio to apply (0–8).  Defaults to 8 (the
            anchor rung the field station flies), whose success ratio is 1.0.
        success:
            If ``True`` (default), use a successful-decode ratio; if ``False``,
            use a failed-decode ratio.  The concrete cell is chosen to match the
            *deployed* path (review §4/§5): success prefers the ``_operating``
            cell (cost at the rung's operating SNR, above the noiseless floor),
            fail prefers the ``_undecodable`` cell (a real-but-faded frame the
            in-session receiver actually decodes), each falling back to the older
            cell names if a budget predates the split.  ``cell`` overrides this.
        cell:
            Explicit cell suffix to select, bypassing the ``success`` resolution:
            one of ``"success_operating"``, ``"success_noiseless"``,
            ``"fail_undecodable"``, ``"fail_noise"`` (or a legacy ``"success"`` /
            ``"fail"``).  ``None`` (default) uses the ``success`` resolution order.
        op:
            A **flat (non-rung) operation cell** to load directly by its top-level
            ``ratios`` key — ``"acq_detect"`` (the streaming detect pass) or
            ``"tone_sub_escalation"`` (the tone-subtraction re-detect the gate runs
            under a steady carrier).  This is the WS2 instrument extension (PRD §6
            stage 2.3 item (i), review R3): the ``rung_{n}_decode_*`` scheme above
            cannot address these keys, so the sim could not charge the per-poll
            detect pass from the budget file at all.  When ``op`` is given it wins
            over ``rung`` / ``success`` / ``cell`` and the loaded ``per_slot_s`` is
            the anchor scaled by that operation's ratio (``acq_detect`` median
            0.2488 → ≈ 0.017 s at the M4 anchor; PRD §4).  ``None`` (default) uses
            the rung-based decode resolution.
        anchor_s:
            The absolute per-slot cost the ratio scales, in seconds.  Defaults to
            the field-measured M4-class :data:`M4_PER_SLOT_S`.  This is the scale;
            the JSON's ``reference_process_s`` is NOT — it is host-specific.
        cpu_factor:
            Pi-class multiplier applied on top of the loaded cost (CLAUDE.md:
            "real-time feasibility is a Pi question and cannot be answered here"
            — the factor is the one knob that may be set from Pi measurements).

        Raises
        ------
        KeyError:
            If none of the candidate cells for the requested rung / path (or the
            named ``op``) is present in the JSON, or the selected cell has no
            numeric ``median`` (e.g. a ``_operating`` cell where no seed converged).
        FileNotFoundError:
            If ``path`` does not exist.
        """
        data = json.loads(Path(path).read_text())
        # reference_process_s is read for provenance/validation only — it is the
        # measurement host's absolute seconds and must not set the sim's scale.
        _ref_s = float(data["reference_process_s"]["median"])  # noqa: F841 (provenance)
        ratios = data["ratios"]
        # the budget was measured under the v4 numbering and keeps its keys (``rung_8_...`` is the anchor)
        from arq.rate_control import V4_RATE_IDX
        v4 = V4_RATE_IDX.get(int(rung), int(rung))
        if op is not None:
            # A flat (non-rung) operation cell — acq_detect / tone_sub_escalation.
            # These have no rung / success dimension, so the rung_{n}_decode_*
            # scheme cannot name them; resolve by the top-level key directly
            # (PRD §6 stage 2.3, review R3). Scaled by the same M4 anchor as the
            # decode cells, so the detect pass and a decode charge one comparable
            # unit of virtual time.
            candidates = [op]
        elif cell is not None:
            candidates = [f"rung_{v4}_decode_{cell}"]
        elif success:
            # Deployed success cost first (operating SNR, above the noiseless
            # floor), then the noiseless floor, then the pre-split legacy key.
            candidates = [f"rung_{v4}_decode_success_operating",
                          f"rung_{v4}_decode_success_noiseless",
                          f"rung_{v4}_decode_success"]
        else:
            # Deployed fail cost first (real faded frame, full iteration budget),
            # then the empty-window cell, then the pre-split legacy key.
            candidates = [f"rung_{v4}_decode_fail_undecodable",
                          f"rung_{v4}_decode_fail_noise",
                          f"rung_{v4}_decode_fail"]
        entry = None
        chosen = None
        for key in candidates:
            e = ratios.get(key)
            if e is not None and e.get("median") is not None:
                entry, chosen = e, key
                break
        if entry is None:
            what = (f"op {op!r}" if op is not None
                    else f"rung {rung} ({'success' if success else 'fail'})")
            raise KeyError(
                f"no usable cpu-budget cell for {what}; tried {candidates}")
        ratio_med = float(entry["median"])
        # Anchor (M4-class, field-measured) × portable ratio = per-slot seconds.
        per_slot_s = float(anchor_s) * ratio_med
        return cls(per_slot_s=per_slot_s, cpu_factor=cpu_factor)


class CausalityViolation(RuntimeError):
    """The sim placed audio, or an event, where a peer's capture had already read the timeline."""


@dataclass
class Emission:
    """One key-down of audio placed on the shared RF timeline.

    ``t_start`` is when the audio begins flowing (after the emitter's key-up), ``audio`` the
    passband samples **at the medium's own rate** and ``fs`` that rate. ``station`` names the
    emitter so the collision accounting can tell which key-downs overlapped.

    Two rates, not one (todo 1.12, ``engineering_review_2026-09-05`` R1/D-2). The ladder spans
    48 kHz coherent and 4 kHz robust-crawl rungs, so the rate a burst was KEYED at is a property
    of the rung, not of the station: ``fs_tx`` is that rate and ``n_tx`` the sample count as
    keyed. The shared medium stays at ONE rate (:attr:`RadioChannel.fs` == the ladder's
    ``capture_fs``) because two stations' emissions have to be summed sample-for-sample, so
    :meth:`RadioChannel.emit` resamples the emission UP to it — the lossless direction, the same
    convention the station's capture (``AdaptiveLink.capture_fs``) and the streaming receiver
    (``arq/streaming_rx.py``) follow. Airtime is charged from ``n_tx / fs_tx``: billing a 4 kHz
    45.804 s crawl frame at the anchor's 48 kHz gave 3.817 s, 0.0833x of its true span.
    """

    station: str
    t_start: float
    audio: np.ndarray
    fs: float
    # The rate this burst was keyed at (the rung's own), and its sample count there. ``None``
    # means "keyed at the medium's rate" — the single-family case, where the two coincide.
    fs_tx: float | None = None
    n_tx: int = 0

    @property
    def t_end(self) -> float:
        """When the carrier drops: the span the EMITTER keyed, at the rate it keyed it."""
        if self.fs_tx:
            return self.t_start + self.n_tx / float(self.fs_tx)
        return self.t_start + self.audio.size / self.fs


@dataclass
class TimelineEvent:
    """One logged moment on the virtual clock — the instrument's raw output."""

    t: float
    station: str
    kind: str            # key-up | tx | key-down | listen-open | listen-close | decode | ...
    detail: dict = field(default_factory=dict)


class RadioChannel:
    """The shared RF medium: it hears the SUM of whatever both stations emit.

    A real half-duplex frequency carries one analog sum; two stations keyed at once transmit
    into each other and neither reply decodes. The review's T1 collision signature is exactly
    this — the initiator times out and re-keys *into* the responder's late reply
    (``adversarial_review_2026-08-29.md`` T1). So the model must be a genuine timeline sum, not
    a "deliver one of the two" shortcut (``two_station_sim.deliver`` documents why that shortcut
    would validate a protocol that deadlocks on air).

    A :meth:`capture` over ``[t0, t0+duration]`` overlays every emission that intersects the
    window at its true offset, then passes the mix through :func:`radio.tnc.make_hf_channel`
    (one CFO + AWGN at ``snr4k_db`` in the 4 kHz reference band). The AWGN is drawn per capture
    from a per-window seed so a run is reproducible and two captures of the same instant see
    independent noise (as two receivers would).

    Band noise is present whether or not a signal is: a silent window is not silence on air, it
    is the band's noise floor, which is the regime the receiver's CFAR acquisition gate runs in.
    ``make_hf_channel`` calibrates its AWGN off the *active* samples, so a window with no emitter
    would come back dead-silent (``sigma2 == 0``) and misrepresent that floor. So :meth:`capture`
    seeds an empty window with a small reference tone at the channel's mean emission power before
    the channel call, giving noise-only windows the real band-noise statistics the gate sees.
    """

    def __init__(self, fs: float, *, snr4k_db: float | None = 18.0, cfo_hz: float = 8.0,
                 seed: int = 1, fade_profile=None, drive: str = "normalised", snr_ref: str = "anchor"):
        self.fs = float(fs)
        # Modelled drive (BACKLOG 2aa, `docs/bench_results/dack_drive_gap_2026-12-03.md`). ``normalised`` (the default)
        # is the convention below: the blocking capture calibrates its noise off each window's own active power, so
        # every emission lands at ``snr4k_db``, and the streaming band floor is referenced to the first burst. With
        # ``keyed`` the noise is referenced to one named family's keyed power (`arq.phy.KEYED_POWER_REFERENCES`) in
        # every capture, so ``snr4k_db`` is the SNR that family arrives at and every emission lands at its keyed
        # power's offset from it: a robust frame 6.6 dB above the anchor's label, a detected ACK with the anchor.
        if drive not in ("normalised", "keyed"):
            raise ValueError(f"drive must be 'normalised' or 'keyed', got {drive!r}")
        from .phy import KEYED_POWER_REFERENCES
        if snr_ref not in KEYED_POWER_REFERENCES:
            raise ValueError(f"snr_ref must be one of {sorted(KEYED_POWER_REFERENCES)}, got {snr_ref!r}")
        self.drive, self.snr_ref = drive, snr_ref
        self.label_power = float(KEYED_POWER_REFERENCES[snr_ref])
        self.snr4k_db = snr4k_db
        self.cfo_hz = float(cfo_hz)
        self.seed = int(seed)
        # WS2 stage-2.5 review must-fix #2(b): a Watterson time-varying multipath fade applied to
        # every emission, so the streaming gate exercises the channel class that matters — flat /
        # frequency-selective fading (``channel_sim`` profiles). None keeps the CFO+AWGN-only
        # channel (the T1 pins and clean-channel A-table use that, unchanged). The profile is a
        # ``channel_sim.watterson.ChannelProfile``; each emission gets an INDEPENDENT fade
        # realisation (deterministic per (seed, station, emission index)), so QSB deep-fades land
        # inside a burst and the non-destructive carrier-drop rework is tested against them.
        self.fade_profile = fade_profile
        self.emissions: list[Emission] = []
        # Transmit-drive steps, `(emitter, t_from, delta_db)` (megatest block C scenario hook,
        # 2026-09-14 night): every emission `emitter` keys at or after `t_from` reaches the air
        # `delta_db` stronger (negative = the bench turning the drive down). Applied to the SIGNAL at
        # capture, never to the band noise: a noise step emulation raised the floor inside a window
        # the carrier tracker had already floored, which read as a carrier that never dropped.
        # `Emission.audio` stays as keyed, so `_ref_power` (the band-floor calibration) is unchanged.
        self.drive_steps: list[tuple[str, float, float]] = []
        self._capture_count = 0
        self._emit_count = 0
        self._ref_power = 0.0            # last emission's active power, for the silent-window floor
        # THE STREAMING BAND FLOOR IS A CHANNEL CONSTANT (2026-09-17). `_band_ref_power` is the
        # TRANSMIT (pre-fade) active power of the first emission on the medium, set once and never
        # updated; `band_ref_fn`, when set (`WallClockSim.run` sets it), supplies that same power
        # for a capture that reads before anything has been keyed. See `_band_floor_sigma2`.
        self._band_ref_power = 0.0
        self.band_ref_fn = None
        # CAUSALITY LEDGER (2026-09-17). `_read_through[listener]` is the latest virtual instant any
        # capture by that listener has read, open or already stopped. With `causal` set (the
        # `WallClockSim` event loop sets it), `emit` raises `CausalityViolation` for an emission
        # keyed before another listener's read-through: that audio would land in a span the
        # listener has already consumed, silently, since only an OPEN capture's retroactive check
        # used to fire. Off by default, so standalone channel fixtures that read, then place a burst
        # anywhere on the timeline, keep working.
        self._read_through: dict[str, float] = {}
        self.causal = False

    def _apply_emit_fade(self, station: str, audio: np.ndarray) -> np.ndarray:
        """Apply the Watterson fade to one emission's passband audio (independent per key-down).

        Named ``_apply_emit_fade`` (not ``_fade``) to avoid colliding with
        :class:`ProfileRadioChannel`'s ``_fade`` instance attribute — a ``_SessionFade`` object
        the par-benchmark subclass sets and applies in its own capture path. A subclass attribute
        shadowing a base method here made ``emit`` call a non-callable (regression caught by the
        full-suite gate; the scoped stage tests could not see the cross-file clash).

        Fades the passband real audio at the audio ``fs`` (the ``WattersonChannel`` is applied to
        the real signal; its slow tap-Doppler processes realise the flat / frequency-selective
        fading on the passband, ``run_streaming_rx_sweep``'s substrate). Power is preserved by the
        profile's own normalisation, so the AWGN calibration (off the active samples) is unchanged.
        Seeded per (channel seed, station, emission index) via ``zlib.crc32`` so a run reproduces
        (CLAUDE.md: an irreproducible result is a hypothesis).
        """
        if self.fade_profile is None:
            return audio
        import zlib
        from channel_sim.watterson import WattersonChannel
        seed = (int(self.seed) * 1_000_003
                + zlib.crc32(station.encode()) + self._emit_count) & 0x7FFFFFFF
        # The Doppler-spectrum under-resolution RuntimeWarning this used to suppress no longer
        # exists: the generator now synthesises the tap process at a low rate sized to the
        # Doppler and splines up, so a single burst is never under-resolved (P1 1.3,
        # `channel_sim/watterson.py`). Suppressing it here also hid every OTHER RuntimeWarning
        # raised inside the fade, so the block is gone rather than narrowed.
        faded = WattersonChannel(self.fade_profile, fs=self.fs, seed=seed).apply(audio)
        return np.asarray(faded.real, dtype=float)

    def emit(self, station: str, t_start: float, audio: np.ndarray,
             fs_tx: float | None = None) -> Emission:
        """Place one key-down on the medium; ``fs_tx`` is the rate the EMITTER keyed it at.

        The medium carries one rate (two stations' emissions are summed sample-for-sample), so a
        burst keyed on a 4 kHz crawl rung is resampled UP to it — the lossless direction, and the
        same convention as ``AdaptiveLink.capture_fs`` and ``arq/streaming_rx.py`` (todo 1.12,
        R1/D-2). The emission remembers ``fs_tx``/``n_tx`` so its airtime stays the span the
        transmitter actually keyed rather than the medium's reading of the sample count; the two
        agree exactly for the ladder's 4 kHz/48 kHz pair (an integer 12x), and the assert below
        is the tripwire for a future rate pair where they would not.
        """
        self.check_causal_emit(station, float(t_start))
        audio = np.asarray(audio, dtype=float)
        n_tx = int(audio.size)
        if fs_tx is not None and int(round(float(fs_tx))) != int(round(self.fs)):
            audio = resample_rational(audio, float(fs_tx), self.fs)
            assert abs(audio.size / self.fs - n_tx / float(fs_tx)) < 2.0 / self.fs, (
                f"resampling {fs_tx} -> {self.fs} changed the emission's duration "
                f"({n_tx / float(fs_tx):.6f} s -> {audio.size / self.fs:.6f} s)")
        if self._band_ref_power <= 0.0:   # the first keyed burst fixes the band floor's reference
            tx_active = audio[np.abs(audio) > 1e-9]
            if tx_active.size:
                self._band_ref_power = float(np.mean(tx_active ** 2))
        audio = self._apply_emit_fade(station, audio)
        self._emit_count += 1
        em = Emission(station=station, t_start=float(t_start),
                      audio=np.asarray(audio, dtype=float), fs=self.fs,
                      fs_tx=(float(fs_tx) if fs_tx is not None else None), n_tx=n_tx)
        self.emissions.append(em)
        a = em.audio
        active = a[np.abs(a) > 1e-9]
        if active.size:  # remember a reference emission power for the silent-window noise floor
            self._ref_power = float(np.mean(active ** 2))
        return em

    def note_read(self, listener: str, t_end: float) -> None:
        """Record that ``listener`` has consumed the medium up to ``t_end`` (the causality ledger)."""
        prev = self._read_through.get(listener)
        if prev is None or t_end > prev:
            self._read_through[listener] = float(t_end)

    def check_causal_emit(self, station: str, t_start: float) -> None:
        """Raise if an emission keyed at ``t_start`` lands in audio another listener already read.

        The invariant the sim's RF timeline rests on: a read at virtual time ``t`` sees every
        emission keyed before ``t``. An emission placed after a peer's capture has consumed its
        start cannot be heard by that capture, whether the capture is still open or stopped, and
        on air the peer would have heard it. Only enforced while ``causal`` is set.
        """
        if not self.causal:
            return
        for listener, t_read in self._read_through.items():
            if listener != station and t_start < t_read - 1e-9:
                raise CausalityViolation(
                    f"causality violation: {station!r} keyed an emission at t={t_start:.4f} s, "
                    f"but {listener!r} has already read the medium through t={t_read:.4f} s; the "
                    f"emission lands in audio that capture consumed and can never hear")

    def step_drive(self, emitter: str, t_from: float, delta_db: float) -> None:
        """Emissions ``emitter`` keys at or after ``t_from`` reach the air ``delta_db`` stronger."""
        self.drive_steps.append((str(emitter), float(t_from), float(delta_db)))

    def drive_db(self, em: Emission) -> float:
        """The summed drive step applied to one emission (0.0 with no steps)."""
        return sum(d for who, t0, d in self.drive_steps
                   if who == em.station and em.t_start >= t0 - 1e-9)

    def _floor_sigma2(self) -> float:
        """Noise variance for a silent window: the band floor a receiver hears with no signal.

        ``make_hf_channel`` calibrates AWGN off the active samples, so a window with no emitter
        would come back with ``sigma2 == 0`` — dead silence, not the band noise the CFAR gate
        actually runs against. Reproduce the *same* 4 kHz-referenced level the channel would set
        for a signal at the last emission's power (``(ref/10**(snr/10)) x (fs/2)/4000``), so a
        noise-only window carries real band-noise statistics rather than nothing.
        """
        ref = self.label_power if self.drive == "keyed" else self._ref_power
        if self.snr4k_db is None or ref <= 0.0:
            return 0.0
        return (ref / 10 ** (self.snr4k_db / 10)) * (self.fs / 2.0) / 4000.0

    def _band_floor_sigma2(self) -> float:
        """Noise variance of the streaming capture's band floor: one level for the whole run.

        Same 4 kHz law as :meth:`_floor_sigma2`, referenced to the transmit (pre-fade) power of
        the first burst keyed on the medium instead of the last emission's faded power. The
        blocking capture reads a whole window at its close event, so the last emission is a stable
        reference there. A streaming capture reads lock-step with the event queue, so "the last
        emission" changes between two of its reads, and the floor stepped when a peer KEYED: at
        key-up, 0.3 s before any energy, by as much as the peer's fade (measured: ccir_moderate,
        +22 dB@4k, seed 3, the carrier tracker froze its floor below the step, the carrier never
        dropped and the capture ran into ``max_span_s``). A real band floor does not move because
        a transmitter keyed. Transmit power, not faded power, is the repo's SNR convention
        (``channel_sim.awgn``, P1 D-1/D-15). A capture that reads before anything has been keyed
        takes the reference from ``band_ref_fn`` (the initiator's first burst, modulated without
        side effects), so an idle window is not dead silence until the first key-up.
        """
        if self.snr4k_db is None:
            return 0.0
        if self.drive == "keyed":
            return (self.label_power / 10 ** (self.snr4k_db / 10)) * (self.fs / 2.0) / 4000.0
        if self._band_ref_power <= 0.0 and self.band_ref_fn is not None:
            self._band_ref_power = float(self.band_ref_fn())
        if self._band_ref_power <= 0.0:
            return 0.0
        return (self._band_ref_power / 10 ** (self.snr4k_db / 10)) * (self.fs / 2.0) / 4000.0

    def overlapping(self, t0: float, t1: float, *, exclude: str | None = None) -> list[Emission]:
        """Emissions whose airtime intersects ``[t0, t1)`` (a strict time overlap)."""
        return [e for e in self.emissions
                if e.t_end > t0 and e.t_start < t1 and e.station != exclude]

    def capture(self, listener: str, t0: float, duration: float) -> tuple[np.ndarray, list[str]]:
        """Record ``duration`` s of the summed medium starting at ``t0``.

        Returns ``(audio, emitters)`` where ``emitters`` names every station other than
        ``listener`` heard in the window. A window that sums two overlapping bursts returns the
        corrupt mix — decoding it is expected to fail, which is how a collision costs a
        retransmit here just as it does on air. A station never records its own transmission
        (half-duplex: it is keyed and deaf to itself).
        """
        self._capture_count += 1
        n = max(1, int(round(duration * self.fs)))
        t1 = t0 + duration
        self.note_read(listener, t1)
        buf = np.zeros(n, dtype=float)
        heard: set[str] = set()
        excl = getattr(self, "capture_exclude", None) or ()
        for e in self.overlapping(t0, t1, exclude=listener):
            if id(e) in excl:                           # the tracker model's localization loss
                continue
            off = int(round((e.t_start - t0) * self.fs))
            src_lo = max(0, -off)                       # first sample of e that lands in [0,n)
            dst_lo = max(0, off)
            span = min(e.audio.size - src_lo, n - dst_lo)
            if span <= 0:
                continue
            buf[dst_lo:dst_lo + span] += e.audio[src_lo:src_lo + span]
            heard.add(e.station)
        if make_hf_channel is not None and self.drive == "keyed":
            # Modelled drive: the signal as keyed (a drive step as its gain, as the streaming path applies it), the
            # channel's CFO only, and the band noise from the named family's keyed power, heard or not.
            if self.drive_steps:
                buf = np.zeros(n, dtype=float)
                for e in self.overlapping(t0, t1, exclude=listener):
                    if id(e) in excl:
                        continue
                    off = int(round((e.t_start - t0) * self.fs))
                    src_lo, dst_lo = max(0, -off), max(0, off)
                    span = min(e.audio.size - src_lo, n - dst_lo)
                    if span > 0:
                        buf[dst_lo:dst_lo + span] += 10.0 ** (self.drive_db(e) / 20.0) * e.audio[src_lo:src_lo + span]
            ch = make_hf_channel(self.fs, cfo_hz=self.cfo_hz, snr4k_db=None, seed=self.seed + self._capture_count)
            buf = ch(buf)
            sigma2 = self._floor_sigma2()
            if sigma2 > 0.0:
                rng = np.random.default_rng(self.seed + self._capture_count + 10_000)
                buf = buf + np.sqrt(sigma2) * rng.standard_normal(buf.size)
        elif make_hf_channel is not None:
            # `make_hf_channel` calibrates its AWGN off the window's own active power, so a drive step
            # cannot ride as a signal scale here; it rides as the SNR of a window whose emitters are
            # stepped (the strongest step heard). Only the streaming path is used by the drive-step
            # scenario; this keeps the blocking path consistent with it.
            snr = self.snr4k_db
            steps = [self.drive_db(e) for e in self.overlapping(t0, t1, exclude=listener)]
            if snr is not None and steps:
                snr = snr + max(steps)
            ch = make_hf_channel(self.fs, cfo_hz=self.cfo_hz, snr4k_db=snr,
                                 seed=self.seed + self._capture_count)
            buf = ch(buf)
            # A window with no active samples came back dead-silent (the channel calibrates its
            # AWGN off active samples). Add the band's noise floor so a noise-only window has the
            # real statistics the CFAR gate runs against — the same 4 kHz-referenced level the
            # channel would set for a signal at the last emission's power.
            if not heard:
                sigma2 = self._floor_sigma2()
                if sigma2 > 0.0:
                    rng = np.random.default_rng(self.seed + self._capture_count + 10_000)
                    buf = buf + np.sqrt(sigma2) * rng.standard_normal(buf.size)
        return buf, sorted(heard)

    def capture_clean(self, listener: str, t0: float,
                      duration: float) -> tuple[np.ndarray, list[str]]:
        """The summed medium over ``[t0, t0+duration)`` **without** the HF channel pass.

        The pure overlay of every overlapping emission (excluding ``listener``'s own), at its
        true offset — no CFO, no AWGN. This is what the streaming backend slices *incrementally*:
        re-running :func:`make_hf_channel` per read would draw a fresh noise realisation over the
        already-returned samples, so the ring would not be stitchable. The clean sum is stable
        under slicing, and the channel is applied **once**, on the full assembled record at
        :meth:`WallClockStreamingCapture.stop`, so the decoded audio matches a full-window
        ``capture`` of the same span. Returns ``(audio, emitters)`` like :meth:`capture`.
        """
        n = max(1, int(round(duration * self.fs)))
        t1 = t0 + duration
        buf = np.zeros(n, dtype=float)
        heard: set[str] = set()
        for e in self.overlapping(t0, t1, exclude=listener):
            off = int(round((e.t_start - t0) * self.fs))
            src_lo = max(0, -off)
            dst_lo = max(0, off)
            span = min(e.audio.size - src_lo, n - dst_lo)
            if span <= 0:
                continue
            gain = 10.0 ** (self.drive_db(e) / 20.0) if self.drive_steps else 1.0
            buf[dst_lo:dst_lo + span] += gain * e.audio[src_lo:src_lo + span]
            heard.add(e.station)
        return buf, sorted(heard)


class WallClockStreamingCapture(StreamingCapture):
    """The virtual-timeline implementation of :class:`radio.streaming.StreamingCapture`.

    The sim backend named first in PRD §3.2 ("Wall-clock-sim backend (first)"): the ring buffer
    is the channel's timeline sliced at the current virtual time. It reads from a
    :class:`RadioChannel` and a ``now()`` callable that returns the sim's current virtual clock,
    so ``read_new`` / ``elapsed_s`` are computed from the virtual clock and the channel's emission
    timeline exactly as the PRD specifies — no real time is ever read.

    **The causality bar (PRD §3.2, the WS0.1 review's rule):** a read at virtual time ``t`` sees
    exactly the emissions whose transmit events fired before ``t``. Enforced two ways: the slice
    ceiling never passes ``now()``, and a **retroactive emission is a loud failure** — an
    emission appended to the channel *after* samples covering its start time have already been
    drained would silently rewrite history under the drained prefix, so :meth:`read_new` /
    :meth:`stop` raise ``RuntimeError`` when a newly appended emission starts inside the
    already-drained span (2.3 stage review nit b: scheduler misuse fails loud, never silently
    loses the prefix).

    **The incremental path is NOISY (2.3 stage review, must-fix 2).** Reads return the clean
    emission sum (``RadioChannel.capture_clean``) **plus band-floor AWGN** at the channel's
    4 kHz-calibrated level (``RadioChannel._band_floor_sigma2`` — the same
    ``(power/10^(snr/10)) × (fs/2)/4000`` law ``make_hf_channel`` applies), generated by a
    position-indexed RNG **seeded once at** :meth:`start`: each absolute sample position is
    drawn exactly once, in order, so successive reads stitch sample-exactly and :meth:`stop`
    returns exactly the concatenation of the noisy increments. Without this, a detector polled
    over ``read_new`` would see effectively infinite SNR and the 2.4 merge bar (streaming
    detection rate ≡ fixed-window ROC at −5/−6/−8 dB) could not be measured on this backend.

    **Known deviations from the blocking path — deliberate and flagged, never silent:**

    * *Noise realisation.* The blocking ``RadioChannel.capture`` seeds its AWGN per capture
      (``seed + _capture_count``); this backend seeds once per stream. Streaming and blocking
      runs therefore see **statistically identical but not sample-identical** noise — 2.4's
      detection baselines must be built on the streaming path itself, never by comparing a
      streamed capture byte-wise against a blocking one (recorded in the PRD §6 stage-2.4
      bullet).
    * *CFO.* ``make_hf_channel`` applies a per-window SSB CFO before its AWGN; this backend
      does **not** yet impair the stream with CFO (the incremental analogue — a per-emission,
      absolute-time-referenced shift — is a 2.4 decision, taken when the decode legs consume
      this substrate). The Schmidl-Cox detection statistic is CFO-immune
      (``modem/otalink.py`` ``_detect_bb``: the metric runs before de-rotation), so the 2.4
      *ROC* comparison is unaffected; the *decode* legs must add the impairment or account for
      it. FLAGGED as a 2.4 open item, not silently resolved.

    Parameters
    ----------
    channel:
        The shared :class:`RadioChannel` whose emission timeline is the medium.
    listener:
        The station doing the capturing; its own emissions are excluded (half-duplex: keyed and
        deaf to itself, mirroring :meth:`RadioChannel.capture`).
    t0:
        The absolute virtual time (seconds) at which capture opens — the instant PTT drops.
    now:
        A zero-arg callable returning the sim's current absolute virtual time (seconds). Slicing
        never goes past it — the causality bar.
    """

    def __init__(self, channel: RadioChannel, listener: str, t0: float,
                 now):
        self.channel = channel
        self.listener = listener
        self.fs = float(channel.fs)
        self._t0 = float(t0)
        self._now = now
        self._started = False
        self._drained = 0                       # samples already returned by read_new
        self._noisy = np.zeros(0, dtype=float)  # accumulated noisy increments (== stop())
        self._rng: np.random.Generator | None = None
        self._n_emissions_seen = 0
        self.lookback_s = 0.0                   # history granted by the last start(lookback_s)

    def _elapsed_samples(self) -> int:
        """Samples available now: the span [t0, now()] clamped to non-negative, in samples.

        The slice ceiling. Never past ``now()`` (the causality bar) — an emission the sim will
        place at a later virtual time cannot be read here.
        """
        elapsed = max(0.0, float(self._now()) - self._t0)
        return int(round(elapsed * self.fs))

    def start(self, lookback_s: float = 0.0) -> None:
        """Open the ring at ``t0`` (PTT just dropped): seed the noise RNG ONCE, reset cursors.

        ``lookback_s`` (continuous receive, 2026-10-06) moves the capture's start that far into the
        past, clamped at the channel's t=0: the channel's timeline already holds that audio, so the
        window opens on it and its clock starts at the lookback. The lookback span's noise is drawn
        afresh, not the same draws a previous window saw for those instants -- statistically the
        same channel, not sample-identical.

        The seed is deterministic per (channel seed, listener, t0) — ``zlib.crc32`` of the
        listener name, not ``hash()``, because ``hash(str)`` is randomised per process and
        would break run-to-run reproducibility (CLAUDE.md: an irreproducible result is a
        hypothesis). Emissions already on the channel at ``start`` are history and legal; only
        emissions appended later must not start inside the drained span (the causality raise).
        """
        import zlib
        if lookback_s > 0.0:
            t_new = max(0.0, self._t0 - float(lookback_s))
            self.lookback_s = self._t0 - t_new
            self._t0 = t_new
        self._started = True
        self._drained = 0
        self._noisy = np.zeros(0, dtype=float)
        self._rng = np.random.default_rng(
            [int(self.channel.seed), zlib.crc32(self.listener.encode()),
             int(round(self._t0 * self.fs))])
        self._n_emissions_seen = len(self.channel.emissions)

    def _check_no_retroactive_emission(self) -> None:
        """Fail loud if a newly appended emission starts inside the already-drained span.

        The cheap causality assert (2.3 stage review, nit b): the drained prefix has been
        handed to the caller, and an emission placed retroactively under it would make
        ``stop()`` disagree with what ``read_new`` already returned — silent history rewriting.
        Own emissions are exempt (the listener is deaf to itself; they never enter the sum).
        """
        drained_end = self._t0 + self._drained / self.fs
        for e in self.channel.emissions[self._n_emissions_seen:]:
            if e.station != self.listener and e.t_start < drained_end - 1e-9:
                raise CausalityViolation(
                    f"causality violation: emission from {e.station!r} at t={e.t_start:.4f} "
                    f"appended after samples through t={drained_end:.4f} were already drained "
                    f"(listener {self.listener!r}, t0={self._t0:.4f})")
        self._n_emissions_seen = len(self.channel.emissions)

    def _next_increment(self, avail: int) -> np.ndarray:
        """Noisy samples for absolute positions ``[drained, avail)``; advances the cursor.

        Clean sum over ``[t0, avail/fs)`` sliced at the new tail (stable under slicing — the
        sum does not depend on where the window ends), plus band-floor AWGN drawn sequentially
        from the once-seeded RNG, so each absolute position is drawn exactly once, in order.
        The noise level is :meth:`RadioChannel._band_floor_sigma2`, one level for the whole run
        (since 2026-09-17; it used to follow the last emission and stepped mid-capture). Zero only
        when nothing has been keyed and no reference is primed (a standalone channel fixture).
        """
        self._check_no_retroactive_emission()
        n_new = avail - self._drained
        if n_new <= 0:
            return np.zeros(0, dtype=float)
        self.channel.note_read(self.listener, self._t0 + avail / self.fs)
        full, _emitters = self.channel.capture_clean(
            self.listener, self._t0, avail / self.fs)
        chunk = full[self._drained:avail].copy()
        sigma2 = self.channel._band_floor_sigma2()
        if sigma2 > 0.0:
            assert self._rng is not None
            chunk += np.sqrt(sigma2) * self._rng.standard_normal(n_new)
        self._drained = avail
        self._noisy = np.concatenate([self._noisy, chunk])
        return chunk

    def read_new(self) -> np.ndarray:
        """Noisy audio between the last drain and the sample ``now()`` has reached.

        Empty when the virtual clock has not advanced past the last read (a normal poll before
        new audio arrives, PRD §3.3). The returned samples are FINAL: :meth:`stop` returns
        exactly the concatenation of these increments, never a re-draw.
        """
        if not self._started:
            raise RuntimeError("read_new() before start()")
        return self._next_increment(self._elapsed_samples())

    def elapsed_s(self) -> float:
        """Virtual seconds since :meth:`start` — ``now() - t0``, clamped at 0."""
        return max(0.0, float(self._now()) - self._t0)

    def stop(self) -> np.ndarray:
        """Stop; return the full ``[t0, now())`` noisy record — exactly the stitched increments.

        Drains the still-unread tail through the same position-indexed path, then returns the
        accumulated buffer, so ``stop() == concat(every read_new) + tail`` sample-for-sample
        (the must-fix contract). At zero elapsed this is an EMPTY array — symmetric with the
        mock backend's degenerate point (2.3 stage review nit a). A streaming receiver calls
        this the instant the burst ends, not after a worst-case window — the whole T1 win.
        """
        if not self._started:
            raise RuntimeError("stop() before start()")
        self._next_increment(self._elapsed_samples())   # drain the tail through the same path
        return self._noisy.copy()


class _ReceiveCancelled(BaseException):
    """Raised inside a parked receive whose run ended (key-down cap, virtual-time cap)."""


class _GatedReceive:
    """One streaming receive run in LOCK-STEP with the sim's event queue (past-event causality).

    A streaming receive polls forward from its window's open and may keep capturing well past the
    event that started it: a carrier held up, a drop hint whose speculative decode found no handoff,
    a ceiling longer than the burst. It used to run to completion inside that one event, so any
    emission the peer keyed LATER in virtual time was not yet on the channel when the capture read
    that span. The receiver heard silence where, on air, a retransmission re-lights the carrier
    (random 3 kB, +17 dB@4k, seed 1: the responder's [11.54, 39.54] s capture missed the initiator's
    resends at 20.73, 29.40 and 37.65 s).

    So the receive runs on its own thread and parks at every clock advance that would pass a
    pending event (``gate``). The scheduler pops the park as a ``resume`` item at the requested
    time, so every event before it (a peer's transmit) fires first, then lets the receive continue.
    Exactly one side runs at a time and the handoff order is the heap order, so a run stays
    deterministic. Nothing here touches the receiver: it is the capture's clock that waits.
    """

    def __init__(self, fn, name: str, needs_yield):
        import threading

        self.name = name
        self.request: float | None = None
        self.done = False
        self.result = None
        self.exc: BaseException | None = None
        self._go = False
        self._cancel = False
        self._needs_yield = needs_yield
        self._cv = threading.Condition()
        self._thread = threading.Thread(target=self._body, args=(fn,),
                                        name=f"wallclock-rx-{name}", daemon=True)
        with self._cv:
            self._thread.start()
            while self.request is None and not self.done:
                self._cv.wait()

    def gate(self, t_new: float) -> None:
        """Called by the capture before its clock moves to ``t_new``: park while events precede it."""
        if not self._needs_yield(t_new):
            return
        with self._cv:
            self.request = float(t_new)
            self._go = False
            self._cv.notify_all()
            while not self._go:
                self._cv.wait()
            if self._cancel:
                raise _ReceiveCancelled()

    def _body(self, fn) -> None:
        try:
            self.result = fn(self.gate)
        except _ReceiveCancelled:
            pass
        except BaseException as exc:  # re-raised on the scheduler thread, never swallowed
            self.exc = exc
        finally:
            with self._cv:
                self.done = True
                self._cv.notify_all()

    def resume(self) -> None:
        """Scheduler side: every earlier event has fired; run the receive to its next park or end."""
        with self._cv:
            self.request = None
            self._go = True
            self._cv.notify_all()
            while self.request is None and not self.done:
                self._cv.wait()

    def cancel(self) -> None:
        if self.done:
            return
        with self._cv:
            self._cancel = True
            self._go = True
            self._cv.notify_all()
        self._thread.join(10.0)


class WallClockStation:
    """One end of the link on the shared clock — the real code, driven as the live loop drives it.

    Wraps a real :class:`~arq.link.AdaptiveLink` and :class:`~arq.turn.TurnSession`. The step
    helpers reproduce ``station_v0_03.live()``'s per-turn sequence exactly:
    ``transmit`` -> record the full ``action.listen_s`` -> ``receive`` -> ``ingest`` ->
    ``on_peer_report`` -> ``rechunk`` -> ``advance`` -> OLLA feed (:func:`arq.link.absorb_window`,
    the station's own call). Nothing is short-circuited; the whole reason this exists
    is that the atemporal harnesses skip the timing between those calls.
    """

    def __init__(self, name: str, role: TurnRole, link: AdaptiveLink, sess: TurnSession,
                 *, doppler: float | None = None, plaintext: bytes = b""):
        self.name = name
        self.role = role
        self.link = link
        self.sess = sess
        self.doppler = doppler
        self.plaintext = plaintext        # the original payload, for a like-for-like compare
        # THE STATION'S RATE IS THE CAPTURE RATE, NOT THE ANCHOR'S (todo 1.12, R1/D-2 of
        # `engineering_review_2026-09-05`). `AdaptiveLink.fs` is the ANCHOR rung's rate; on the
        # default mixed ladder ([8..0, 16, 17, 18]) three rungs run at 4 kHz while the anchor
        # runs at 48 kHz, so caching the anchor's rate charged a 45.804 s crawl frame 3.817 s
        # (0.0833x = 4000/48000) and pushed 4 kHz audio through a 48 kHz-parameterised channel.
        # `capture_fs` is the ladder's maximum — record at the maximum, resample per candidate
        # rung — which is what the live station records at and what `arq/streaming_rx.py` uses.
        self.fs = link.capture_fs
        # The anchor's own rate, for the two places that legitimately want it (the cold-start
        # rung's geometry, and telling a single-family ladder from a mixed one).
        self.anchor_fs = link.fs

        self.t_ready = 0.0
        self.keydowns = 0                 # transmissions this station has keyed (the cadence unit)
        # The OLLA feed's high-water mark, one per SESSION: both receive paths bill against it,
        # and the streaming path builds a fresh receiver per window, so it cannot live there.
        self.feed = DeliveryFeed()
        # Gapless receive, the station's rule (`RxTurn.receive_streaming`, prd_frame_driven_receiver_2026-11-22.md
        # §3.2): a window that follows no key-down of this station opens where the previous window's search stopped
        # (`gapless_lookback_s`). Off reproduces the window-scoped receiver.
        self.continuous_rx = True
        self._idle_empty_prev = False
        self._searched_to_t: float | None = None    # virtual time the last window's search stopped

    # ---- the live-loop call sequence, split across virtual time -------------- #
    def initial_action(self) -> TurnAction:
        """What the station does first: the initiator opens; the responder listens.

        Mirrors ``station_v0_03.live()``: the initiator calls ``sess.start()``; the responder
        opens a recovery listen window (``TurnAction(frames=[], listen_s=_recovery_listen())``).
        """
        if self.role is TurnRole.INITIATOR:
            return self.sess.start()
        return TurnAction(frames=[], listen_s=self.sess._recovery_listen())

    def decode_slots(self, listen_s: float) -> int:
        """How many frame slots the receiver tries to decode in a window of ``listen_s``.

        The live loop (``station_v0_03.py`` ``live()``, its ``n_slots = int(rec.size / fs /
        block_s) + 1`` line) sizes the decode attempt from how much audio the window could hold
        at the rung it expects. That is the number of per-slot decode costs the
        CPU model charges, and it is why a long (over-priced) window costs proportionally more
        decode time — part of the T1 story (a 28 s window at rung v4-2 charges ~21 slot decodes).
        """
        block_s = max(self.link.link(self.link.rx_rung).frame_airtime_s, 1e-6)
        return max(1, int(listen_s / block_s) + 1)

    def transmit_audio(self, action: TurnAction) -> tuple[np.ndarray, int, float]:
        """Build the passband audio for this action's burst (real PHY, no hand-wiring).

        Returns ``(audio, rung, fs_tx)``. ``fs_tx`` is the rate the chosen rung keys at — a
        property of the RUNG, not of the station (todo 1.12): the coherent family runs at
        48 kHz and the robust crawl family at 4 kHz, and ``AdaptiveLink.transmit`` picks the
        rung, so the caller cannot know the rate until the burst is built. Charging the airtime
        without it is the defect this returns the third element to close.
        """
        audio, rung = self.link.transmit(action.frames, built_k=action.built_k)
        return audio, rung, float(self.link.link(rung).fs)

    def receive_and_advance(self, capture: np.ndarray, listen_s: float) -> tuple[TurnAction, int]:
        """Decode a captured window and run the exact post-window live-loop sequence.

        Returns ``(next_action, n_frames_heard)``. This is ``station_v0_03.live()``'s
        post-record sequence with the I/O already done (the ``capture`` stands in for
        ``dev.record``): size the decode, ``receive``, then :func:`arq.link.absorb_window` —
        ``ingest`` -> ``on_peer_report`` -> ``rechunk`` -> ``advance`` + the OLLA feed, the
        station's order (this path used to run ``on_burst`` -> ``on_peer_report`` -> ``rechunk``,
        which builds before the re-cut: model/implementation drift).
        """
        n_slots = self.decode_slots(listen_s)
        # `fs=` declares the rate the window was CAPTURED at, so each candidate rung decodes its
        # own resampling of it (`AdaptiveLink.receive`). Without it a cross-family anchor rescue
        # hands 48 kHz samples to a 4 kHz rung as if they were its own (todo 1.12, R1/D-2); the
        # same declaration Lane H's `arq/streaming_rx.py` makes on the streaming path.
        # Each pass sized on its own rung (`AdaptiveLink.slots_for_span`), as the station's
        # streaming receiver does: sized at `rx_rung` alone, a crossing burst at a faster previous
        # rung never decoded its handoff (2026-10-14, `top_rung_2026-10-14.md`). `n_slots` stays the
        # CPU model's per-window charge (`_close_and_decode_robust`).
        heard, meas, _used = self.link.receive(
            capture, n_slots, idle=self.sess.is_idle,
            expect_control=self.sess.expects_control, fs=self.fs,
            slots_at=self.link.slots_for_span(listen_s))
        n_heard = sum(f is not None for f in heard)
        # ON_BURST SNR CONTRACT (review T4, landed in WS1). The station passes the measured SNR
        # to TurnSession.on_burst UNCHANGED — including a NaN from a silent window — and the
        # guard lives inside TurnSession: on_burst stores the measurement only when a frame
        # decoded AND it is finite, otherwise it keeps the last REAL value, so wire frames never
        # carry a fabricated SNR (the v0.01 hardcoded-10.0 class, reintroduced worse as the
        # NaN->0.0 map that collapsed the peer's rate to the anchor). This instrument passes
        # ``meas`` through unchanged to match the post-WS1 ``station_v0_03.live()`` (its
        # on_burst call hands ``meas`` straight in — no isfinite mask) and to exercise the real
        # receiver-side guard, so the harness measures the station the field actually flies.
        # The rechunk inside carries THREE facts about the TX rung (todo 0.6 / 1.13): block size,
        # burst capacity AND the worst frame airtime at that rung.
        # The station's coherent windows resolve at a burst's ANNOUNCED end when its handoff frame is lost
        # (`--scheduled-end`, default on since 2026-10-06, implies `announced_end_confirms`), and the session then
        # answers instead of waiting for the sender's ceiling (`TurnConfig.reply_at_announced_end`). This window has
        # closed past the burst it decoded, so a coherent decode is that case (2026-11-12: without it protosim's
        # responder stayed silent 130 s at a 0 dB fade). So is a robust TRAIN: the station holds a train that announced
        # more blocks than it decoded to its announced end and resolves it there (`StreamingReceiver`, defect fixed
        # 2026-11-27); a one-block crawl burst resolves "detected" and is not.
        robust = _used is not None and 0 <= int(_used) < len(DEFAULT_LADDER) and DEFAULT_LADDER[int(_used)].mode == "robust"
        train = any(f is not None and f.type is FrameType.DATA and int(f.burst_len) > 1 for f in heard)
        over = (self.station_scheduled_end and _used is not None and 0 <= int(_used) < len(DEFAULT_LADDER)
                and (not robust or train))
        action = absorb_window(self.link, self.sess, heard, meas, self.doppler, self.feed, burst_over=over)
        return action, n_heard

    #: Model the station's `--scheduled-end` (default on) in :meth:`receive_and_advance`; ``False`` is the pre-fix
    #: instrument, kept for the paired measurement.
    station_scheduled_end: bool = True

    def receive_streaming(self, channel: "RadioChannel", t_open: float,
                          action: TurnAction, *, reply_at_s: float | None = None,
                          detect_cost_s: float | None = None, detect_budget_frac=None,
                          budget_default: bool = True, block_samples: int | None = None,
                          clock_gate=None):
        """Streaming-mode receive: poll the causal channel from ``t_open``, stop at burst-end.

        The WS2 reply-at-burst-end path (PRD §3.4): instead of recording the full
        ``action.listen_s`` and only then decoding, drive a
        :class:`~arq.streaming_rx.StreamingReceiver` over a :class:`WallClockStreamingCapture`
        opened at ``t_open``. The capture's virtual clock is advanced *locally* (a private
        cursor over the already-placed emission timeline — every emission that could land inside
        the ceiling is on the channel by the time this runs, because the close event that calls
        it fires at the ceiling), so the receiver polls forward and STOPS the instant the burst
        resolves (``end_of_turn`` decodes) rather than after the worst-case record. The pipeline
        runs the identical post-window state-machine sequence (``on_burst`` → ``on_peer_report``
        → ``rechunk``) the blocking path runs — only *when* it stops differs.

        Returns ``(next_action, n_heard, stop_elapsed_s, poll_acct, reason)``:
        ``stop_elapsed_s`` is the capture seconds elapsed at the stop (the burst-end instant the
        reply keys after + turnaround — the T1 latency win the 2.5 timeline reads);
        ``poll_acct`` is the :class:`~arq.streaming_rx.PollAccounting` ledger the CPU model
        charges post-capture (per the 2.4 placement caveat).
        """
        from .streaming_rx import StreamingReceiver

        # A private cursor advances the capture's clock over the already-placed timeline. The
        # ceiling caps how far the pipeline may poll (its own poll budget also bounds it).
        cursor = {"t": float(t_open)}
        cap = WallClockStreamingCapture(channel, self.name, t0=float(t_open),
                                        now=lambda: cursor["t"])
        pace = {"mark": 0.0}

        def _advance(dt: float) -> None:
            # The backend's pacing law (`paced_advance`): exactly `dt` on the ideal backend, whole
            # PortAudio blocks on a sound card. `block_samples=None` is byte-identical to before.
            if block_samples is None:
                t_new, mark_new = cursor["t"] + max(0.0, float(dt)), pace["mark"]
            else:
                t_new, mark_new = paced_advance(cursor["t"], float(t_open), pace["mark"],
                                                dt, cap.fs, block_samples)
            # Past-event causality (`_GatedReceive`): before the clock passes a pending event, that
            # event fires, so a peer transmit keyed while this capture runs is on the channel first.
            if clock_gate is not None:
                clock_gate(t_new)
            cursor["t"], pace["mark"] = t_new, mark_new

        cap.advance = _advance
        was_idle = bool(self.sess.is_idle)
        lookback = 0.0
        if self.continuous_rx and not getattr(action, "frames", None) and self._searched_to_t is not None:
            from .streaming_rx import gapless_lookback_s
            lookback = gapless_lookback_s(float(t_open) - float(self._searched_to_t))
        if lookback > 0.0:
            cap.start(lookback_s=lookback)
        else:
            cap.start()
        granted = float(cap.lookback_s)
        # The detect CPU budget (owner gate 2026-09-14): the receiver is told what one detect pass
        # costs on the MODELLED machine (the host's own speed is irrelevant here), and the budget
        # fraction is the receiver's default unless the sim was built with an explicit one
        # (`None` = unbudgeted, the keep-up model tests).
        budget = {} if budget_default else {"detect_budget_frac": detect_budget_frac}
        rx = StreamingReceiver(self.link, self.sess, feed=self.feed, detect_cost_s=detect_cost_s,
                               **budget)
        rx.doppler = self.doppler
        out = rx.receive_window(cap, action, reply_at_s=reply_at_s)
        self._idle_empty_prev = was_idle and out.n_heard == 0
        _searched = getattr(rx, "_window_searched_to_s", None)
        self._searched_to_t = float(t_open) - granted + float(_searched if _searched is not None
                                                               else out.elapsed_at_stop_s)
        # The capture's clock started `granted` s before `t_open`; the timeline counts from t_open.
        return (out.next_action, out.n_heard, float(out.elapsed_at_stop_s) - granted,
                rx.acct, out.burst_end_reason)


@dataclass
class WallClockResult:
    """The session verdict plus the raw timeline — the instrument's return value."""

    delivered: bytes
    wanted: bytes
    bit_exact: bool
    both_done: bool
    keydowns: int
    collisions: int                       # windows that captured >=2 overlapping emitters
    initiator_timeouts: int               # initiator windows that decoded nothing mid-session
    initiator_window_s: float             # the initiator's post-burst window (the T1 numerator)
    responder_reply_latency_s: float      # earliest a responder reply can key (the T1 denom.)
    cycle_times_s: list[float]            # INITIATOR consecutive key-down deltas — the FULL cycle
    mixed_gap_times_s: list[float]        # deltas between key-downs of EITHER station (~half cycle)
    # Two payload-share metrics (2.3 stage review, must-fix 1 — the adjudicated split):
    # _run  = ALL DATA-frame airtime (retransmits INCLUDED — waste-inclusive) / whole-run
    #         emission span. A channel-utilisation figure, NOT VARA-comparable.
    # _cycle = DATA-frame airtime inside the initiator re-key windows / summed cycle spans —
    #         the same consecutive-initiator-key-down windows median_cycle_s divides. This is
    #         the structural per-cycle figure VARA's 85% is quoted against; PRD §6 A4's >=70%
    #         at burst >= 8 pins to THIS field.
    payload_airtime_share_run: float
    payload_airtime_share_cycle: float
    virtual_duration_s: float
    timeline: list[TimelineEvent]
    # WS2 stage 2.5: which receive model produced this result, and the R4 observed containment.
    # In legacy full-window mode ``window_can_contain_reply`` uses the closed-form
    # window-vs-reply-latency derivation (the T1 defect signature). In streaming mode that
    # derivation is mechanically pessimistic (R4: it sums the longest window + longest decode
    # and reads listen-open *ceilings* off the timeline, both invalidated once the ceiling is no
    # longer waited out), so containment is re-derived from OBSERVED timeline events —
    # ``observed_reply_contained`` — and ``window_can_contain_reply`` returns that.
    streaming: bool = False
    observed_reply_contained: bool = True   # streaming: every heard reply landed inside its window
    # todo 1.13, made VISIBLE rather than inferred: the third rung fact the session was re-chunked
    # against (the initiator's worst frame airtime at its final TX rung), and the median frames
    # per key-down the burst sizing actually produced. Burst growth shows up as the second rising
    # while the first falls; without both in the artefact the growth can only be reconstructed
    # from a timeline dump.
    tx_frame_airtime_s: float = 0.0
    burst_frames_median: float = 0.0
    # todo 1.10: the streaming detect pass's real-time keep-up. `..._margin_min` is the WORST
    # window in the run (span / need; >= 1 keeps up, `inf` when nothing was polled), and
    # `..._overflow_total_s` the virtual seconds the concurrency premise could not cover and
    # which were therefore charged as post-capture latency. Both are 0 / `inf` on the legacy
    # full-window path, which polls nothing.
    detect_keepup_margin_min: float = float("inf")
    detect_overflow_total_s: float = 0.0
    # todo 1.11(6): the operating point and the evidence class travel WITH the numbers. A ratio
    # without its operating point is a hypothesis (CLAUDE.md), and an artefact without its
    # evidence class lets a simulation result be read later as an on-air one. `point` is built
    # by `WallClockSim.run` from the objects that produced the run, never typed by a caller.
    point: str = "sim"
    evidence: str = "sim"

    @property
    def median_cycle_s(self) -> float:
        """Median FULL cycle: the initiator's re-key period, matching the field's 8.4 s log."""
        return float(np.median(self.cycle_times_s)) if self.cycle_times_s else 0.0

    @property
    def median_mixed_gap_s(self) -> float:
        """Median gap between key-downs of EITHER station (~half a full cycle when alternating)."""
        return float(np.median(self.mixed_gap_times_s)) if self.mixed_gap_times_s else 0.0

    @property
    def window_can_contain_reply(self) -> bool:
        """T1's core arithmetic: can the initiator's window hold the responder's reply?

        Legacy full-window mode: the closed-form ``initiator_window_s >=
        responder_reply_latency_s`` — the T1 defect signature (False on current code). Streaming
        mode: the R4-corrected OBSERVED containment — did every reply the initiator heard land
        inside the window it was listening on (equivalently, no data window timed out with a
        reply on air). The closed-form derivation is *not* used under streaming because it stays
        mechanically pessimistic even when behaviour is fixed (R4).
        """
        if self.streaming:
            return self.observed_reply_contained
        return self.initiator_window_s >= self.responder_reply_latency_s

    def summary(self) -> dict:
        return {
            "point": self.point,
            "evidence": self.evidence,
            "delivered": len(self.delivered),
            "wanted": len(self.wanted),
            "bit_exact": self.bit_exact,
            "both_done": self.both_done,
            "streaming": self.streaming,
            "keydowns": self.keydowns,
            "collisions": self.collisions,
            "initiator_timeouts": self.initiator_timeouts,
            "initiator_window_s": round(self.initiator_window_s, 3),
            "responder_reply_latency_s": round(self.responder_reply_latency_s, 3),
            "window_can_contain_reply": self.window_can_contain_reply,
            "observed_reply_contained": self.observed_reply_contained,
            "median_cycle_s": round(self.median_cycle_s, 3),
            "median_mixed_gap_s": round(self.median_mixed_gap_s, 3),
            "payload_airtime_share_run": round(self.payload_airtime_share_run, 4),
            "payload_airtime_share_cycle": round(self.payload_airtime_share_cycle, 4),
            "virtual_duration_s": round(self.virtual_duration_s, 3),
            "tx_frame_airtime_s": round(self.tx_frame_airtime_s, 4),
            "burst_frames_median": round(self.burst_frames_median, 3),
            "detect_keepup_margin_min": (round(self.detect_keepup_margin_min, 3)
                                         if np.isfinite(self.detect_keepup_margin_min) else None),
            "detect_overflow_s": round(self.detect_overflow_total_s, 3),
        }


class WallClockSim:
    """Drive two :class:`WallClockStation` ends over a :class:`RadioChannel` on one virtual clock.

    The scheduler is event-driven over a single time-ordered queue, and each turn is **two
    events**, not one atomic block — this is what makes the RF timeline causally consistent. A
    turn's ``open`` event fires at the station's ``t_ready``: it transmits (emitting the audio
    onto the shared channel, charged PTT + true airtime) and opens a listen window of the
    action's ``listen_s``, then schedules that window's ``close`` event at ``t_open + listen_s``.
    The ``close`` event captures the medium (recording the *full* window, no early exit), charges
    decode latency, runs ``on_burst``, and schedules the next turn's ``open``. A pure-listen
    action (no frames, e.g. the responder's opening window) skips the transmit and opens the
    window immediately.

    Draining opens and closes in one time order is what closes the causality hole: a peer's
    transmit scheduled at ``t_ready`` earlier than a window's close fires *before* that close, so
    its emission is on the channel when the close event captures — even though the two stations'
    turns interleave. The first cut ran each whole turn atomically and so missed exactly those
    emissions (8/15 captures blind to on-air audio; see the module docstring). The two schedules
    still run on the *same* clock without lock-step: the initiator opens its short post-burst
    window while the responder is still recording its long one, precisely the arithmetic
    incompatibility T1 describes, and overlapping transmits land on the channel as a corrupting
    sum. What changed is only that a reply landing *inside* the initiator's window is now heard —
    the limp-along path the field contact took — instead of being deleted by processing order.
    """

    def __init__(self, initiator: WallClockStation, responder: WallClockStation,
                 channel: RadioChannel, *, ptt: PttModel | None = None,
                 cpu: CpuModel | None = None, max_keydowns: int = 40,
                 max_virtual_s: float = 900.0, streaming: bool = False,
                 robust: bool = False, detect_budget_frac="receiver-default",
                 initiator_start_s: float = 0.0, responder_start_s: float = 0.0,
                 capture_block_samples: int | None = None,
                 drive_step_after_first_data_db: float | None = None,
                 rx_window_model: str = "ideal", rx_window_scope: str = "crawl",
                 rx_window_seed: int = 0):
        self.a = initiator
        self.b = responder
        # START PHASE (idle blind gap, 2026-09-14 night). On air the two stations are launched by
        # hand seconds apart, so the initiator's CONNECT lands at an arbitrary phase of the
        # responder's idle listen cycle. Both used to start at t = 0, which pins that phase to one
        # value and hid the on-air miss. Each station's first `open` fires at its own start time.
        self.initiator_start_s = float(initiator_start_s)
        self.responder_start_s = float(responder_start_s)
        # The streaming capture's pacing block (`paced_advance`). None = the ideal backend (the clock
        # moves exactly one poll); 512 = the IC-7300 grid the on-air replay reproduced.
        self.capture_block_samples = (None if capture_block_samples is None
                                      else int(capture_block_samples))
        # Megatest block C: the bench steps the initiator's transmit drive down after its first
        # DATA burst. When set, every initiator emission keyed after that burst ends reaches the
        # air this many dB stronger (`RadioChannel.step_drive`; negative = the drive turned down).
        # None = no step.
        self.drive_step_after_first_data_db = drive_step_after_first_data_db
        self._drive_step_fired = False
        self.channel = channel
        self.ptt = ptt or PttModel()
        self.cpu = cpu or CpuModel()
        self.max_keydowns = int(max_keydowns)
        self.max_virtual_s = float(max_virtual_s)
        # WS2 THE FLIP (stage 2.5): `streaming=True` drives both stations through
        # `StreamingReceiver` — reply at burst resolution, not after a blind full-window record.
        # `False` (default) keeps the legacy full-window path byte-identical so the T1 defect
        # stays reproducible on demand for the historical record (the T1 pins, the WS0.1
        # numbers). The causal channel is unchanged; only *when* a receive stops differs.
        self.streaming = bool(streaming)
        # The streaming detect CPU budget: "receiver-default" uses StreamingReceiver's own
        # (DEFAULT_DETECT_BUDGET_FRAC); None runs unbudgeted (the keep-up model-law tests); a float
        # sets it. Each station is told the modelled cost of one detect pass.
        self.detect_budget_frac = detect_budget_frac
        # Stage-4.5c: `robust=True` uses the streaming SCHEDULER (resolve a listen window at the
        # peer burst-end, not after the full ceiling — the T1 fix) but decodes with a full-window
        # `capture` + the standard `AdaptiveLink.receive` (which owns robust-control routing),
        # NOT the coherent `StreamingReceiver` (its Schmidl-Cox `_detect` is coherent-family only;
        # the split-baud waveform has its own acquisition). This is the reply-at-burst-end model
        # for the robust waveform, needed because a robust CONNECT is ~95 s and a full-window
        # legacy receive would delay the responder's reply past the initiator's window (T1 at
        # robust scale). It implies `streaming` scheduling; extending the coherent StreamingReceiver
        # to the split-baud waveform is the deferred station-wiring work (see the build report).
        self.robust = bool(robust)
        if self.robust:
            self.streaming = True
        self.timeline: list[TimelineEvent] = []
        # todo 1.10: the streaming detect-keep-up ledger. One margin per streaming window
        # (`span_s / need_s`), and the summed overflow charged as post-capture latency.
        self._keepup_margins: list[float] = []
        self._detect_overflow_s: float = 0.0
        self._keydown_times: list[float] = []                     # both stations, in time order
        self._keydown_times_by: dict[str, list[float]] = {initiator.name: [], responder.name: []}
        # RECEIVE-WINDOW MODEL (2026-09-28, `docs/bench_results/crawl_receive_fidelity_2026-09-28.md`).
        # Robust path only. "ideal" (default) is the scheduler every published number used: a window
        # closes at the end of the peer burst it hears and hears any burst that starts before its
        # ceiling. "tracker" gives the windows `rx_window_scope` selects the deployable
        # StreamingReceiver's behaviour instead (`arq.rx_window_model.TrackerWindowModel`): resolve
        # on a carrier drop only when the energy tracker saw the carrier, else at the ceiling
        # (commanded floor included); cut what is still on the air at the close; and, where the
        # decode plan is coherent but crawl control is tried, lose a crawl burst whose preamble the
        # coherent CFAR onset skipped. Byte-identical to before when "ideal".
        from .rx_window_model import RX_WINDOW_MODELS, TrackerWindowModel
        if rx_window_model not in RX_WINDOW_MODELS:
            raise ValueError(f"rx_window_model must be one of {RX_WINDOW_MODELS}, "
                             f"got {rx_window_model!r}")
        self.rx_window_model = rx_window_model
        # "tracker" = the deployable: the 2026-09-28 receiver fixes and the crawl burst detector on
        # every window (default since 2026-10-10; "tracker-det" is the same); "tracker-nodet" = the
        # detector off; "tracker-pre" = before the fixes;
        # "tracker-o1" / "tracker-o2" = the latency options as priced before the detector was built
        # (`arq.rx_window_model`'s module docstring).
        self._tracker = (TrackerWindowModel.from_name(rx_window_model, rx_window_seed,
                                                      rx_window_scope)
                         if rx_window_model.startswith("tracker") and self.robust else None)
        self._closing_kind: str | None = None
        self._closing_why: str | None = None
        self._tc_reason: str | None = None

    def _log(self, t: float, station: str, kind: str, **detail) -> None:
        self.timeline.append(TimelineEvent(t=round(float(t), 4), station=station,
                                           kind=kind, detail=detail))

    def _run_transmit(self, st: WallClockStation, action: TurnAction, t: float) -> float:
        """Execute a transmission: key-up, emit audio for its true duration, key-down.

        Returns the time the station's listen window opens (immediately after key-down, as in
        the live loop, which records straight after ``run_transaction`` returns).
        """
        # H6: the ladder may have moved since this action was built, leaving a burst the rung
        # cannot key. Re-cut BEFORE transmitting and before anything else reads the action, so
        # the log, the airtime charge and the session's in-flight set all describe what flew.
        action = refit_for_rung(st.link, st.sess, action)
        audio, rung, fs_tx = st.transmit_audio(action)
        self._log(t, st.name, "key-up", rung=rung,
                  frames=[f.type.name for f in action.frames])
        t_audio = t + self.ptt.key_up_s
        st.keydowns += 1
        self._keydown_times.append(t_audio)
        self._keydown_times_by[st.name].append(t_audio)
        # The deployable's drive with no `--tx-peak` (`arq.phy.cap_natural_drive`): without it the
        # sim keyed robust frames 16.6 dB above the coherent frames that set the band floor.
        audio = cap_natural_drive(audio)
        em = self.channel.emit(st.name, t_audio, audio, fs_tx=fs_tx)
        em.rung = int(rung)             # read by the tracker window model (family, calibration)
        # Charged at the rate the RUNG keyed, not the station's capture rate (todo 1.12).
        dur = audio.size / fs_tx
        self._log(t_audio, st.name, "tx", rung=rung, frames=len(action.frames),
                  airtime_s=round(dur, 3), types=[f.type.name for f in action.frames],
                  t_end=round(em.t_end, 3))
        t_keydown = em.t_end + self.ptt.key_down_s
        self._log(t_keydown, st.name, "key-down")
        return t_keydown

    def _open_listen(self, st: WallClockStation, action: TurnAction, t_open: float) -> float:
        """Log the window opening and return its close time; the capture happens AT close.

        Deferring the capture to the ``close`` event (``_close_and_decode``) — rather than
        reading the channel here at open time — is the causality fix: any peer transmit scheduled
        between ``t_open`` and ``t_close`` fires (and emits) before this window's close event, so
        the close-time capture sees it. The window is still recorded for its *full*
        ``action.listen_s`` (no early exit), mirroring ``SoundDeviceAudio.record`` =
        ``sd.rec(n); sd.wait()`` (``radio/hardware.py``).
        """
        listen_s = max(0.0, float(action.listen_s))
        self._log(t_open, st.name, "listen-open", listen_s=round(listen_s, 3))
        return t_open + listen_s

    def _close_and_decode(self, st: WallClockStation, action: TurnAction,
                          t_open: float, t_close: float) -> tuple[TurnAction, float]:
        """Capture the full window at its close, decode, advance; return ``(next_action, t_next)``.

        Runs at the ``close`` event, once every emission overlapping the window is on the channel
        (the peer's transmits at earlier ``t_ready`` have already fired). The capture is the mix
        of everything on air in ``[t_open, t_close)`` — including a reply that landed inside the
        window, which is now heard rather than deleted by processing order.

        In **streaming mode** (WS2 stage 2.5) the receive stops the instant the burst resolves,
        not at ``t_close``: it is dispatched to :meth:`_close_and_decode_streaming`, which returns
        the same ``(next_action, t_next)`` but with ``t_next`` derived from the real burst-end.
        """
        if self.robust:
            return self._close_and_decode_robust(st, action, t_open, t_close)
        if self.streaming:
            return self._close_and_decode_streaming(st, action, t_open, t_close)
        listen_s = max(0.0, float(action.listen_s))
        capture, emitters = self.channel.capture(st.name, t_open, listen_s)
        others = [e for e in emitters if e != st.name]
        if len(others) >= 1:
            # This window summed at least one OTHER station's emission. Whether it decodes
            # depends on SNR and alignment; that it heard the peer is logged so the caller can
            # see reception happen. The *collision* count itself (two stations keyed at once) is
            # a channel-level fact scanned after the run in :meth:`_scan_collisions` — RF
            # collisions happen in the dead time between windows too, so counting only what a
            # listen window caught would undercount them (review T1: the initiator re-keys into
            # the responder's reply, and neither's listen window need span that overlap).
            self._log(t_close, st.name, "heard-emitter", emitters=others)
        self._log(t_close, st.name, "listen-close")
        n_slots = st.decode_slots(listen_s)
        decode_s = self.cpu.decode_s(n_slots)
        t_decoded = t_close + decode_s
        next_action, n_heard = st.receive_and_advance(capture, listen_s)
        self._log(t_decoded, st.name, "decode", n_slots=n_slots,
                  decode_s=round(decode_s, 3), heard=n_heard,
                  next_frames=[f.type.name for f in next_action.frames],
                  next_listen_s=round(float(next_action.listen_s), 3),
                  state=st.sess.state.name,
                  done=bool(next_action.done or st.sess.done))
        # The turn layer's rule-4 probe keys at its own time, measured from the window's resolution.
        return next_action, t_decoded

    def _streaming_close_time(self, st: WallClockStation, t_open: float,
                              ceiling_close: float) -> float:
        """When a streaming listen resolves: the peer burst's end + a resolve margin, or ceiling.

        **Robust path only since 2026-09-17.** The coherent streaming receive no longer runs at a
        predicted close: it starts at its window's open and runs lock-step with the event queue
        (:meth:`run`), because a prediction later than the receiver's real stop placed its reply
        in audio the peer had already read. The robust decode is a full-window capture taken AT
        the close event, so it still needs the prediction, and stays causal because it reads
        exactly up to the instant its event fires.

        The scheduling fix that makes reply-at-burst-end actually early (see :meth:`run`). The
        receive polls forward and stops at the real burst-end, but the *event* that runs it must
        process before the peer's own listen close, or the reply it produces is placed too late
        for the peer to hear. So the close is scheduled at the end of the peer emission this
        window will hear (already on the channel — the peer transmitted at an earlier virtual
        time) plus a resolve margin (the carrier-drop hold the pipeline needs to declare the end,
        plus a poll quantum), capped at the ceiling. A window with **no** peer emission placed in
        ``[t_open, ceiling)`` closes at the ceiling — the true no-reply / recovery case the
        degraded path (§3.7) handles.
        """
        # A peer emission that STARTS inside the window is a burst this receiver will hear — even
        # if it runs past the nominal ceiling. A streaming receiver keeps receiving while the
        # carrier is up (it does not cut a burst short because a timer expired); the ceiling only
        # bites when the carrier is silent (a lost / late reply). So look for a peer emission
        # whose start is inside [t_open, ceiling); if one exists, resolve at its end + margin even
        # past the ceiling (the T1-part-3 fix: a longer-than-expected burst is not truncated
        # mid-burst by an under-sized `_peer_burst_frames` window). If none starts inside, the
        # ceiling is the backstop (the true no-reply / recovery case).
        starting_inside = [e for e in self.channel.emissions
                           if e.station != st.name
                           and self._extends_window(e, t_open, ceiling_close)]
        if not starting_inside:
            return ceiling_close
        burst_end = max(e.t_end for e in starting_inside)
        return max(t_open, burst_end) + _STREAM_RESOLVE_MARGIN_S

    def _extends_window(self, em: Emission, t_open: float, ceiling_close: float) -> bool:
        """Does the receiver keep listening past its ceiling for this peer emission?

        The receiver's rule (``arq/streaming_rx.py``, ``reached_ceiling = elapsed >= listen_s and
        not carrier.on``) is decided ON ITS POLL GRID, and only a carrier that is already up at that
        poll holds the window open. So an emission extends the window iff it starts after the window
        opened and its energy has been in the tracker's trailing window long enough to read "on" by
        the first poll at or past the ceiling:

        ``t_start + LEAD_SILENCE_S + carrier_up_energy_s <= t_open + ceiling_poll_elapsed_s``.

        ``Emission.t_start`` is where the keyed audio begins, and every coherent burst opens with
        ``RungLink.LEAD_SILENCE_S`` (0.3 s) of silence, so the carrier's energy starts that much
        later. The old rule, ``t_start < ceiling``, extended for emissions whose energy arrived up to
        0.3 s + one poll after the receiver had already given up, which is how the sim could not
        reproduce the on-air idle miss (replay: RF start 5.01 s extends, 5.02 s misses, ceiling
        tested at 5.0133 s). The robust path keeps the old rule: it has no poll loop, its capture
        span IS the scheduled close (``_close_and_decode_robust``), and its split-baud waveform
        brackets its own silence.

        **When the burst was keyed does not matter; when its energy arrives does (2026-09-17).**
        This used to reject every emission keyed before the window opened. A burst keyed up to
        ``LEAD_SILENCE_S`` earlier still puts all its energy inside the capture, and the receiver
        resolves on it (measured: a rung-3 CONNECT keyed 0.2 s before an idle window opened, energy
        0.1 s after, stops the receive at 1.707 s instead of the 5.013 s ceiling poll; +10/+17/+25
        dB@4k, 512-sample blocks). The tracker's reach is ``1 + s >= on_mult^2`` at band SNR ``s``:
        no carrier below about +6.9 dB@4k, where the old rule still extended.

        **Energy in the first poll's read (near-open, fixed 2026-09-17).** The tracker seeds its
        floor EMA from the first poll, so a burst whose energy is already in that read never rose
        ``on_mult`` above its own floor: the model carried a term ``1 + s >= on_mult^2 (1 + s f)``
        (``f`` the fraction of the first read carrying energy, boundary 0.054 s after the open at
        +17 dB@4k) and such a burst resolved only at the ceiling poll. ``_CarrierTracker`` now
        declares that carrier by its falling edge, at the same threshold and hold, so the term is
        gone: energy at or after the open resolves the window within the tracker's reach. Energy
        that started BEFORE the open cut the head of the preamble. Whether the burst still decodes
        is the PHY's call, not the tracker's (measured, rung-3 CONNECT, +10/+17/+25 dB@4k, seed 1:
        energy 0.06 s before the open decodes and resolves at 1.493 s, 0.08 s before does not and
        runs to the ceiling), so the model keeps answering "no" for all of it and is exact only
        from the open on.

        Since 2026-09-17 the coherent streaming scheduler does not consult this (the receive runs
        lock-step from its open and decides for itself); it is the closed-form model of the
        receiver's decision, pinned against ``StreamingReceiver`` in ``test_wallclock_sim.py``.
        """
        if self.robust:
            return t_open - 1e-9 <= em.t_start < ceiling_close
        listen_s = max(0.0, ceiling_close - t_open)
        poll_at = ceiling_poll_elapsed_s(listen_s, fs=self.channel.fs,
                                         block_samples=self.capture_block_samples, t_open=t_open)
        energy_start = em.t_start + RungLink.LEAD_SILENCE_S
        snr = self.channel.snr4k_db
        if energy_start < t_open - 1e-9:
            return False
        if snr is not None:
            from .streaming_rx import _CarrierTracker
            s = 10.0 ** (float(snr) / 10.0) * 4000.0 / (self.channel.fs / 2.0)
            if 1.0 + s < _CarrierTracker.on_mult ** 2:
                return False
        energy_at = energy_start + carrier_up_energy_s(snr, self.channel.fs)
        return energy_at <= t_open + poll_at + 1e-9

    # ---- the tracker receive-window model (robust path, rx_window_model="tracker") ------------ #
    def _em_snr_db(self, em: Emission) -> float | None:
        """The SNR@4k a listener sees this emission at: the replay token's own draw, or the
        channel's SNR plus any drive step (real-audio channel)."""
        snr = getattr(getattr(em, "audio", None), "snr_db", None)
        if snr is not None and np.isfinite(snr):
            return float(snr)
        base = getattr(self.channel, "snr4k_db", None)
        if base is None:
            return None
        return float(base) + float(self.channel.drive_db(em))

    def _listener_idx(self, st: WallClockStation) -> int:
        return 0 if st is self.a else 1

    def _loc_lost(self, st: WallClockStation, em_idx: int, em: Emission, t_open: float,
                  ceiling_abs: float, kind: str) -> bool:
        """Does the coherent CFAR onset cut this crawl burst's preamble? (``crawl-loc`` windows)."""
        from .rx_window_model import is_crawl_rung
        if kind != "crawl-loc" or not is_crawl_rung(getattr(em, "rung", None)):
            return False
        # The onset search opens at the prior (turnaround - guard) in session, at 0 when idle
        # (`StreamingReceiver._prior_window`).
        from .streaming_rx import DEFAULT_ONSET_GUARD_S
        lo = t_open if st.sess.is_idle else t_open + max(
            0.0, float(st.sess.turnaround_s) - DEFAULT_ONSET_GUARD_S)
        return self._tracker.loc_lost(self._listener_idx(st), em_idx, em.t_start - lo,
                                      max(0.0, ceiling_abs - em.t_start),
                                      idle=bool(st.sess.is_idle))

    def _decodable(self, st: WallClockStation, em_idx: int, em: Emission, t_open: float,
                   ceiling_abs: float, kind: str) -> bool:
        """Would the receiver's speculative decode find this burst's handoff? A replay token
        knows its drawn outcome (last frame decoded, no collision); real audio is assumed to."""
        if self._loc_lost(st, em_idx, em, t_open, ceiling_abs, kind):
            return False
        ok = getattr(em.audio, "ok", None)
        if ok is not None:
            clean = getattr(self.channel, "_clean", lambda e: True)(em)
            return bool(ok and ok[-1] and clean)
        return True

    def _tracker_close_time(self, st: WallClockStation, t_open: float, ceiling_s: float,
                            kind: str) -> float:
        from .rx_window_model import POST_HOLD_OFFSET_S, is_crawl_rung
        return self._tracker_close_time_impl(st, t_open, ceiling_s, kind, POST_HOLD_OFFSET_S,
                                             is_crawl_rung)

    def _tracker_close_time_impl(self, st: WallClockStation, t_open: float, ceiling_s: float,
                                 kind: str, POST_HOLD_OFFSET_S: float, is_crawl_rung) -> float:
        """When the modelled deployable receiver resolves this window (see ``rx_window_model``).

        A peer burst that starts inside ``[t_open, t_open + ceiling)`` and whose energy latches
        before the ceiling is SEEN with the calibrated probability. A seen burst that decodes
        resolves the window at its end plus the measured drop latency, past the ceiling if it runs
        past it (the carrier holds the ceiling open). A seen burst that does not decode leaves the
        window to the ceiling, or to its end plus one ``gone_s`` if later (the speculative decode
        found no handoff and the tracker waits for the carrier to stay gone). Otherwise: the ceiling.
        """
        tm = self._tracker
        t_ceil = t_open + float(ceiling_s)
        fs = float(self.channel.fs)
        best: float | None = None
        best_how: str | None = None
        late = t_ceil
        idle = bool(st.sess.is_idle)
        # O1's scheduled decode: `reply_at` + one frame of the rung we expect (`rx_rung`).
        try:
            sched_end = (t_open + float(st.sess.turnaround_s)
                         + float(st.link.rung_worst_frame_airtime_s(st.link.rx_rung)))
        except (AttributeError, IndexError, KeyError, ValueError):
            sched_end = None
        for idx, e in enumerate(self.channel.emissions):
            if e.station == st.name or e.t_start < t_open - 1e-9 or e.t_start >= t_ceil:
                continue
            rung = getattr(e, "rung", None)
            snr = self._em_snr_db(e)
            if e.t_start + RungLink.LEAD_SILENCE_S + carrier_up_energy_s(snr, fs) > t_ceil + 1e-9:
                continue                          # its carrier comes up only after the ceiling
            in_prior = (not idle and tm.in_onset_prior(e.t_start, t_open, st.sess.turnaround_s))
            how = tm.seen_by(self._listener_idx(st), idx, rung, snr, fs, in_prior=in_prior,
                             idle=idle, duration_s=e.t_end - e.t_start)
            if how is None:
                # D3's hold on the CEILING path (fixed variants): a blind window whose ceiling
                # falls inside a crawl burst decodes what it holds at the ceiling, and if that
                # partial decode succeeds (within the rung's tail tolerance) the resolution is
                # held to the burst's end -- the reply is keyed after the peer's PTT drops, not
                # into its burst. Measured on the real receiver 2026-09-28: the deep CONNECT_ACK
                # keyed 8.5 s after the CONNECT ended instead of 39 s before it
                # (`crawl_receive_defects_2026-09-28.md` 4).
                if (tm.variant != "pre" and is_crawl_rung(rung) and e.t_end > t_ceil + 1e-9
                        and e.t_end - t_ceil <= tm.tail_tolerance_s(rung, e.t_end - e.t_start)
                        and self._decodable(st, idx, e, t_open, t_ceil, kind)):
                    c = e.t_end + POST_HOLD_OFFSET_S
                    if best is None or c < best:
                        best, best_how = c, "held"
                continue
            at = tm.resolve_at(rung, snr, fs, e.t_start, e.t_end, how=how, sched_end=sched_end)
            off = at - e.t_end
            if self._decodable(st, idx, e, t_open, t_ceil, kind):
                c = max(t_open, at)
                if best is None or c < best:
                    best, best_how = c, how
            elif how == "detector" and tm.variant == "fixed":
                # The built detector (O2): a detected burst whose decode fails RELEASES the window
                # at the computed end -- the receiver decoded there, heard nothing, and the ceiling
                # rule is back -- not one `gone_s` later (the pre-build `o2` guess kept the
                # tracker's patience). Counted so the cost of a false or undecodable detection is
                # visible in the window counts.
                tm.counts["detect_missed"] += 1
                late = max(late, at)
            else:
                try:
                    gone = float(st.link.link(st.link.rx_rung).frame_airtime_s)
                except (AttributeError, IndexError, KeyError):
                    gone = 0.4
                late = max(late, e.t_end + off + max(gone, 0.4))
        if best is not None:
            self._tc_reason = {"carrier": "carrier", "schedule": "scheduled",
                               "detector": "detected", "held": "held"}[best_how]
        else:
            self._tc_reason = "late" if late > t_ceil + 1e-9 else "ceiling"
        return best if best is not None else late

    def _tracker_capture(self, st: WallClockStation, t_open: float, listen_s: float,
                         kind: str):
        """The window's capture with the model's two losses applied: a crawl burst whose preamble
        the coherent onset skipped is excluded, and a replay token may run past the close by its
        rung's measured tail tolerance and still count. Real audio is simply cut at the close --
        the real decoder decides what a truncated tail costs."""
        tm = self._tracker
        t_close = t_open + listen_s
        fs = float(self.channel.fs)
        excl = set()
        tol: dict[int, float] = {}
        idle = bool(st.sess.is_idle)
        for idx, e in enumerate(self.channel.emissions):
            if e.station == st.name or e.t_start < t_open - 1e-9 or e.t_start >= t_close:
                continue
            rung = getattr(e, "rung", None)
            snr = self._em_snr_db(e)
            t_tol = tm.tail_tolerance_s(rung, e.t_end - e.t_start)
            # A carrier-resolved window closes where the real receiver's speculative decode
            # succeeded -- possibly before the burst's end (the `pre` variant); that decode had
            # what it needed.
            in_prior = (not idle and tm.in_onset_prior(e.t_start, t_open, st.sess.turnaround_s))
            if (tm.seen_by(self._listener_idx(st), idx, rung, snr, fs, in_prior=in_prior,
                           idle=idle, duration_s=e.t_end - e.t_start) is not None
                    and self._decodable(st, idx, e, t_open, t_close, kind)):
                t_tol = max(t_tol, e.t_end - t_close + 1e-3)
            tol[id(e.audio)] = t_tol
            if self._loc_lost(st, idx, e, t_open, t_close, kind):
                excl.add(id(e))
                tm.counts["localization_lost"] += 1
            elif e.t_end > t_close + t_tol + 1e-6:
                tm.counts["truncated"] += 1
        tm.counts["windows"] += 1
        why, self._closing_why = self._closing_why, None
        if why in tm.counts:
            tm.counts[why] += 1
        ch = self.channel
        ch.capture_exclude = excl
        ch.capture_tail_tol = lambda tok: tol.get(id(tok), 0.0)
        try:
            return ch.capture(st.name, t_open, listen_s)
        finally:
            ch.capture_exclude = None
            ch.capture_tail_tol = None

    def _close_and_decode_streaming(self, st: WallClockStation, action: TurnAction,
                                    t_open: float, t_close: float,
                                    clock_gate=None) -> tuple[TurnAction, float]:
        """WS2 THE FLIP: reply at burst resolution, not after the full window (PRD §3.4).

        Run by :meth:`run` as a lock-step receive starting at the window's open (``t_close`` is
        that open instant since 2026-09-17; the event queue places every peer emission before the
        capture clock passes it). The streaming receive polls forward from ``t_open`` and STOPS at
        the burst-end signal, ``t_stop = t_open + stop_elapsed_s``, and nothing it schedules can
        precede an instant the event loop has already processed. The reply then keys at ``t_stop + decode + turnaround`` (the PTT is
        charged by the next ``open``'s ``key_up``), which is what lets the sender's window contain
        the reply — the T1 inversion. Decode cost is charged POST-CAPTURE (the 2.4 placement
        caveat): ``streaming_cost_s(detect_polls, decode_frames)`` from the pipeline's ledger.

        A collision (this window summed another station's emission) is logged the same way as the
        full-window path so ``_scan_collisions`` and the ``heard-emitter`` trace stay identical in
        meaning; the collision COUNT is a channel-level scan, unchanged.
        """
        # The in-session onset prior: the reply is expected ~turnaround after our own key-down,
        # which is `t_open` (the window opens at key-down). Before a session (idle) there is no
        # prior, so the search is unconstrained (R5(a)/(b)).
        reply_at = None if st.sess.is_idle else float(st.sess.turnaround_s)
        # `receive_streaming` may raise the pacing-contract RuntimeError, but only when the capture
        # clock cannot advance; the sim's local cursor always advances, so a raise here is a genuine
        # defect and is left to propagate (fail-loud, the repo stance — never a silent fallback).
        next_action, n_heard, stop_elapsed_s, acct, reason = st.receive_streaming(
            self.channel, t_open, action, reply_at_s=reply_at,
            detect_cost_s=self.cpu.detect_per_slot_s * self.cpu.cpu_factor,
            detect_budget_frac=(None if self.detect_budget_frac == "receiver-default"
                                else self.detect_budget_frac),
            budget_default=(self.detect_budget_frac == "receiver-default"),
            block_samples=self.capture_block_samples, clock_gate=clock_gate)
        t_stop = t_open + max(0.0, float(stop_elapsed_s))
        # What the window actually heard (for the collision trace) — the emissions overlapping
        # [t_open, t_stop). Streaming stopped early, so the span is the burst, not the ceiling.
        _cap, emitters = self.channel.capture_clean(st.name, t_open, max(1e-9, t_stop - t_open))
        others = [e for e in emitters if e != st.name]
        if len(others) >= 1:
            self._log(t_stop, st.name, "heard-emitter", emitters=others)
        self._log(t_stop, st.name, "listen-close", streaming=True,
                  reason=reason, elapsed_s=round(stop_elapsed_s, 3))
        # DECODE PLACEMENT (PRD §4 + the 2.4 caveat), now CONDITIONAL ON THE KEEP-UP MARGIN
        # (todo 1.10). Only the post-capture DECODE adds reply latency: the detect polls ran
        # CONCURRENTLY with the ring filling (during the burst's airtime), so they do not delay
        # the reply after burst-end — charging them in full here would re-price the whole
        # leader-search as post-capture latency and push the reply outside the sender's window
        # (the exact T1 the flip removes).
        #
        # But the concurrency is a *premise*, not a fact, and it holds only while the machine can
        # run those polls inside the span they cover. Measured need/span over the LIVE polls at the
        # field config (`build_stations(b"CQ DE FRACTOR TEST 20B", max_burst=16)`, snr 12, cfo 8,
        # seed 1, streaming, 30 key-downs, unbudgeted) is **0.174 x cpu_factor**: margin 5.74x at
        # cpu 1 (`overflow_s` identically 0), 1.44x at cpu 4, 0.96x at cpu 6, 0.64x at the Pi-class
        # 9. (0.32 x cpu_factor while localization passes were wrongly counted as concurrent.) The part real time cannot absorb
        # is charged as post-capture latency — physically a receiver falling behind the ring and
        # resolving the burst late. Not a failed point: failing here would turn a modelling
        # correction into a gate change, and A1-A4 would then fail for a reason their tuples do
        # not name. The margin is REPORTED instead (`detect_keepup_margin_min`), which is what
        # A5/A6 already are.
        decode_s = self.cpu.decode_s(acct.decode_frames)
        # THE BLIND GAP (idle blind gap, 2026-09-14 night): the next capture opens only after the
        # resolution cost, `CpuModel.resolution_s` = localize + decode + post-decode. Localization
        # passes run after the stop, so they are charged HERE and taken OUT of the keep-up need,
        # which prices only the live polls the concurrency premise covers (they used to sit in
        # `detect_polls` and were granted the ring's airtime they never ran during).
        localize_passes = int(getattr(acct, "localize_passes", 0))
        resolution_s = self.cpu.resolution_s(localize_passes, acct.decode_frames)
        span_s = max(1e-9, t_stop - t_open)
        detect_s, keep_up = self.cpu.detect_keep_up(acct.detect_polls - localize_passes, span_s)
        overflow_s = max(0.0, detect_s - span_s)
        self._keepup_margins.append(keep_up)
        self._detect_overflow_s += overflow_s
        t_decoded = t_stop + resolution_s + overflow_s
        self._log(t_decoded, st.name, "decode", n_slots=acct.decode_frames,
                  decode_s=round(decode_s, 3), detect_s=round(detect_s, 3), heard=n_heard,
                  localize_passes=localize_passes,
                  localize_s=round(self.cpu.localize_s(localize_passes), 4),
                  blind_gap_s=round(resolution_s + overflow_s, 4),
                  keep_up_margin=(round(keep_up, 3) if np.isfinite(keep_up) else None),
                  detect_overflow_s=round(overflow_s, 3),
                  detect_polls=acct.detect_polls, decode_frames=acct.decode_frames,
                  streaming=True, reason=reason,
                  next_frames=[f.type.name for f in next_action.frames],
                  next_listen_s=round(float(next_action.listen_s), 3),
                  state=st.sess.state.name,
                  done=bool(next_action.done or st.sess.done))
        # The turn layer's rule-4 probe keys at its own time, measured from the window's resolution.
        return next_action, t_decoded

    def _close_and_decode_robust(self, st: WallClockStation, action: TurnAction,
                                 t_open: float, t_close: float) -> tuple[TurnAction, float]:
        """Stage-4.5c robust decode: capture up to the burst-end, decode via AdaptiveLink.

        Dispatched from :meth:`_close_and_decode` when ``self.robust``. The close event fires at
        ``t_close`` = the streaming scheduler's burst-end resolution (``_streaming_close_time`` /
        ``reschedule_peer_close``), so the responder replies promptly after the peer's ~95 s
        robust burst ends rather than after its own inflated recovery ceiling — the T1 fix, applied
        to the split-baud waveform. The decode itself is a normal full-window ``capture`` over
        ``[t_open, t_close)`` run through :meth:`WallClockStation.receive_and_advance`, so the real
        :class:`AdaptiveLink` robust-control routing (CONNECT on rung-6, lean on rung-5/6) and
        the crawl-DATA rungs decode exactly as they would on the station. Decode cost is charged
        the same ``n_slots × per_slot × cpu_factor`` law as the legacy path, sized from the window
        the receiver actually recorded (burst-end − open), not the full ceiling."""
        listen_s = max(0.0, float(t_close - t_open))
        kind, self._closing_kind = self._closing_kind, None
        if kind is not None and self._tracker is not None:
            capture, emitters = self._tracker_capture(st, t_open, listen_s, kind)
        else:
            capture, emitters = self.channel.capture(st.name, t_open, listen_s)
        others = [e for e in emitters if e != st.name]
        if len(others) >= 1:
            self._log(t_close, st.name, "heard-emitter", emitters=others)
        self._log(t_close, st.name, "listen-close", robust=True,
                  elapsed_s=round(listen_s, 3), **({"window": kind} if kind else {}))
        n_slots = st.decode_slots(listen_s)
        decode_s = self.cpu.decode_s(n_slots)
        t_decoded = t_close + decode_s
        next_action, n_heard = st.receive_and_advance(capture, listen_s)
        # A late resolution, injected (H-overlap falsifier): the window's result arrives `late_s`
        # after the decode, as the bench's receivers resolved 5-22 s late.
        late_fn = getattr(self, "late_resolve_fn", None)
        if late_fn is not None:
            t_decoded += float(late_fn(st) or 0.0)
        # R (`TurnSession.late_reply_rule`): a reply to something heard, keyed after the peer's
        # ceiling for it, is withdrawn. Lateness runs from the end of the peer's last emission this
        # window heard, to this station's key-down, as the station measures it from the burst end.
        if n_heard > 0 and next_action.frames:
            peer = [e for e in self.channel.emissions if e.station != st.name and e.t_start < t_close]
            if peer:
                last = max(peer, key=lambda e: e.t_end)
                next_action = st.sess.late_reply_rule(next_action, t_decoded - last.t_end,
                                                      last.t_end - last.t_start)
        self._log(t_decoded, st.name, "decode", n_slots=n_slots,
                  decode_s=round(decode_s, 3), heard=n_heard, robust=True,
                  next_frames=[f.type.name for f in next_action.frames],
                  next_listen_s=round(float(next_action.listen_s), 3),
                  state=st.sess.state.name,
                  done=bool(next_action.done or st.sess.done))
        # The turn layer's rule-4 probe keys at its own time, measured from the window's resolution.
        return next_action, t_decoded

    def run(self) -> WallClockResult:
        """Run the two stations to completion (or the key-down / virtual-time ceiling).

        A single time-ordered event queue drives both stations. Each turn is two events: an
        ``open`` (transmit + open the listen window, then enqueue its close) and a ``close``
        (capture + decode + advance, then enqueue the next open). Draining opens and closes in
        one time order keeps the RF timeline causally consistent — a peer transmit scheduled
        earlier than a window's close fires, and emits, before that close captures the channel,
        so a reply landing inside the window is heard rather than lost to processing order.
        """
        import heapq

        a, b = self.a, self.b
        a.t_ready, b.t_ready = self.initiator_start_s, self.responder_start_s
        # The time-bounded hold reads the environment's clock; here that is the sim's virtual
        # `_now`. Inert unless a fade fallback arms (and `TurnConfig.fade_hold_s > 0`),
        # so wiring it unconditionally changes nothing for a session in which S2 never arms. Clamped at 0
        # because `_now` starts at -inf before the first event.
        for st in (a, b):
            if getattr(st.sess, "clock", None) is None:
                st.sess.clock = lambda: max(0.0, float(self._now))
        st_of = {a.name: a, b.name: b}
        pending: dict[str, TurnAction] = {a.name: a.initial_action(),
                                          b.name: b.initial_action()}
        done: dict[str, bool] = {a.name: False, b.name: False}

        # Event queue entries: (t, seq, station_name, phase, payload). ``seq`` is a monotonic
        # tiebreaker so ties resolve deterministically (and never compare TurnActions). ``open``
        # carries no payload; ``close`` carries (action, t_open, gen) so the capture reads the
        # same window that opened. Ties at equal ``t`` break in enqueue order, which puts a
        # station's own next open after any close scheduled for the same instant — harmless,
        # since a capture only reads emissions already on the channel.
        events: list[tuple[float, int, str, str, object]] = []
        seq = 0
        # CAUSALITY AS AN INVARIANT (2026-09-17): the queue is drained in time order and nothing may
        # be scheduled before the instant being processed (`self._now`, advanced by `_drain`), and
        # the channel refuses audio keyed into a span any listener has already read.
        self._now = float("-inf")
        self.channel.causal = True
        if self.channel.band_ref_fn is None:
            self.channel.band_ref_fn = lambda: _first_burst_power(a, pending[a.name])

        def push(t: float, name: str, phase: str, payload: object = None) -> None:
            nonlocal seq
            if float(t) < self._now - 1e-9:
                raise CausalityViolation(
                    f"causality violation: {name!r} {phase} scheduled at t={float(t):.4f} s while "
                    f"the event loop is already at t={self._now:.4f} s; its effects would land in "
                    f"a timeline other stations have already consumed")
            heapq.heappush(events, (float(t), seq, name, phase, payload))
            seq += 1

        # WS2 streaming rescheduling (the causal-ordering fix): when a station opens a listen
        # window before the peer's burst is on the channel, its close would be pinned to the
        # ceiling and could then fire *before* the peer's own resolution — so the peer's reply is
        # emitted too late to be heard, a spurious timeout. The fix: track each open window, and
        # whenever a station EMITS, if the peer has an open window that this emission lands
        # inside, RESCHEDULE the peer's close to the burst-end (a fresh close event; the stale one
        # is skipped by a per-window generation counter). This makes the listening station resolve
        # at the real burst-end regardless of whether the burst was placed before or after its
        # window opened — the faithful "receive continuously, reply when the burst ends" model.
        # Since 2026-09-17 this prediction serves the ROBUST path only; the coherent streaming
        # receive starts at its open and needs none (see the `open` branch of `_drain`).
        open_win: dict[str, dict] = {}       # name -> {t_open, ceiling, gen} while a window is open
        win_gen: dict[str, int] = {a.name: 0, b.name: 0}

        def reschedule_peer_close(emitter: str, em: Emission) -> None:
            """Resolve a peer's open window at THIS emission's burst-end.

            Two cases, and they follow the same rule as :meth:`_streaming_close_time` — which is
            the rule the receiver being modelled actually implements
            (``arq/streaming_rx.py``: *"The ceiling fires only when NO carrier is currently up:
            a streaming receiver keeps receiving while the carrier is present and never cuts a
            burst short because a timer expired"*).

            * The burst **starts inside** the peer's window — it is a burst that receiver will
              hear, so the window resolves at its end, **even past the ceiling**. This branch
              may move the close LATER, which is the whole point: the ceiling is a no-carrier
              timeout, not a truncation. It used to be capped at the ceiling, which silently
              cut a burst whose rung was slower than the one the ceiling was priced from —
              ``TurnSession._listen_for`` prices from the peer's LAST rung, so a peer that
              downshifts 17 -> 18 keys a 45.804 s frame into a 28.584 s ceiling. That cap
              never fired while ``build_stations`` inflated ``frame_airtime_s`` to the 94.764 s
              deep CONNECT (every ceiling was then >= 96 s); removing the inflation (todo 1.13)
              exposed it as a 13-of-15-byte truncated delivery at −17 dB.
            * The burst **only ends inside** the window (it was already keying when the window
              opened): the ceiling still caps, as before — that emission is not one this
              window's arithmetic was ever sized for.
            """
            for peer in (a.name, b.name):
                if peer == emitter or peer not in open_win:
                    continue
                w = open_win[peer]
                if w.get("kind") is not None:
                    new_close = self._tracker_close_time(st_of[peer], w["t_open"],
                                                         w["ceiling"] - w["t_open"], w["kind"])
                    w["why"] = self._tc_reason
                    if abs(new_close - w["scheduled"]) > 1e-9:
                        win_gen[peer] += 1
                        w["gen"] = win_gen[peer]
                        w["scheduled"] = new_close
                        push(new_close, peer, "close", (w["action"], w["t_open"], w["gen"]))
                    continue
                starts_inside = self._extends_window(em, w["t_open"], w["ceiling"])
                ends_inside = w["t_open"] <= em.t_end <= w["ceiling"] + 1e-9
                if not (starts_inside or ends_inside):
                    continue
                new_close = max(w["t_open"], em.t_end) + _STREAM_RESOLVE_MARGIN_S
                if not starts_inside:
                    new_close = min(w["ceiling"], new_close)
                earlier = new_close < w["scheduled"] - 1e-9
                later = starts_inside and new_close > w["scheduled"] + 1e-9
                if earlier or later:
                    win_gen[peer] += 1
                    w["gen"] = win_gen[peer]
                    w["scheduled"] = new_close
                    push(new_close, peer, "close",
                         (w["action"], w["t_open"], w["gen"]))

        push(a.t_ready, a.name, "open")
        push(b.t_ready, b.name, "open")

        # Streaming receives in flight (`_GatedReceive`), parked on the queue as `resume` items.
        live: dict[str, _GatedReceive] = {}

        def after_close(st: WallClockStation, next_action: TurnAction, t_next: float) -> None:
            pending[st.name] = next_action
            st.t_ready = t_next
            if next_action.done or st.sess.done:
                done[st.name] = True
                self._log(t_next, st.name, "session-done", state=st.sess.state.name)
                return
            push(t_next, st.name, "open")

        def settle(task: _GatedReceive) -> None:
            """A receive parked again (re-queue it) or finished (apply its result)."""
            if not task.done:
                push(task.request, task.name, "resume", task)
                return
            live.pop(task.name, None)
            if task.exc is not None:
                raise task.exc
            if task.result is None:          # cancelled: the run ended around it
                return
            next_action, t_next = task.result
            after_close(st_of[task.name], next_action, t_next)

        guard = 0
        try:
            self._drain(events, push, st_of, pending, done, open_win, win_gen,
                        reschedule_peer_close, live, after_close, settle)
        finally:
            for task in list(live.values()):
                task.cancel()
        return self._result()

    def _drain(self, events, push, st_of, pending, done, open_win, win_gen,
               reschedule_peer_close, live, after_close, settle) -> None:
        """The event loop proper (split out of :meth:`run` so live receives are always cancelled)."""
        import heapq

        a, b = self.a, self.b
        guard = 0
        while events and guard < 16000:
            guard += 1
            if (a.keydowns >= self.max_keydowns) or (b.keydowns >= self.max_keydowns):
                break
            if a.sess.done and b.sess.done:
                break
            t, _s, name, phase, payload = heapq.heappop(events)
            if t < self._now - 1e-9:  # unreachable while `push` guards; kept as the tripwire
                raise CausalityViolation(f"event loop went back in time: {t:.4f} < {self._now:.4f}")
            self._now = max(self._now, t)
            if done[name] or t > self.max_virtual_s:
                continue
            st = st_of[name]

            if phase == "resume":
                guard -= 1                      # a poll handoff inside one receive, not a turn
                payload.resume()
                settle(payload)
                continue

            if phase == "open":
                action = pending[name]
                if action.done or st.sess.done:
                    done[name] = True
                    st.t_ready = t
                    self._log(t, name, "session-done", state=st.sess.state.name)
                    continue
                t_open = self._run_transmit(st, action, t) if action.frames else t
                action = st.sess.reprice_connect(action)   # priced for the CONNECT just keyed
                if (self.drive_step_after_first_data_db is not None and not self._drive_step_fired
                        and st is a and any(f.type.name == "DATA" for f in action.frames)):
                    em0 = self.channel.emissions[-1]
                    self.channel.step_drive(a.name, em0.t_end,
                                            float(self.drive_step_after_first_data_db))
                    self._drive_step_fired = True
                    self._log(em0.t_end, a.name, "drive-step",
                              delta_db=float(self.drive_step_after_first_data_db))
                if self.robust and action.frames:
                    # We just emitted: any peer window this burst lands inside resolves at our
                    # burst-end (the reply-at-burst-end trigger), not its ceiling.
                    reschedule_peer_close(st.name, self.channel.emissions[-1])
                t_close = self._open_listen(st, action, t_open)
                kind = None
                if self.streaming and not self.robust:
                    # THE COHERENT STREAMING RECEIVE STARTS AT ITS WINDOW'S OPEN (2026-09-17). It
                    # used to start at a PREDICTED close (the peer burst's end + a resolve margin, or
                    # the ceiling), but the receiver decides its own stop and may stop long before
                    # that prediction; its reply was then scheduled in the past, into audio the peer
                    # had already read. The prediction ignored any burst keyed before the window
                    # opened, which is how a CONNECT keyed 0.2 s before an idle window opened got its
                    # CONNECT_ACK placed after the initiator's window had been consumed (M4, +17
                    # dB@4k, RF phase 0.1 s). Run lock-step from the open, the receive only ever
                    # reads audio whose emitters have all fired, and it stops, decodes and replies
                    # at virtual times the event loop has not yet passed. No prediction is left to
                    # be wrong: the receiver itself extends past its ceiling on whatever carrier is
                    # up, whenever that burst was keyed.
                    t_close = t_open
                elif self.streaming:
                    # Robust: its decode is a full-window capture AT the close event, so the close
                    # must be predicted (burst-end + margin, or the ceiling) and pulled by a peer
                    # emitting later (reschedule_peer_close above). Causal by construction: the
                    # capture reads exactly up to the instant its event fires.
                    kind = (self._tracker.window_kind(st.link, st.sess)
                            if self._tracker is not None else None)
                    if kind is not None:
                        ceiling_s = self._tracker.ceiling_s(st.link, st.sess, action)
                        t_close = self._tracker_close_time(st, t_open, ceiling_s, kind)
                    else:
                        t_close = self._streaming_close_time(st, t_open, t_close)
                if self.streaming:
                    win_gen[name] += 1
                    tracked = self.robust and self._tracker is not None and kind is not None
                    open_win[name] = {"t_open": t_open, "ceiling": t_open + (
                        ceiling_s if tracked else max(0.0, float(action.listen_s))),
                        "gen": win_gen[name], "scheduled": t_close, "action": action,
                        "kind": kind if tracked else None,
                        "why": self._tc_reason if tracked else None}
                    push(t_close, name, "close", (action, t_open, win_gen[name]))
                else:
                    push(t_close, name, "close", (action, t_open))

            else:  # close: capture the full window (all overlapping emissions now placed), decode
                if self.streaming:
                    action, t_open, gen = payload  # type: ignore[misc]
                    # Skip a stale close superseded by a reschedule (a later emission pulled the
                    # resolution in). The current generation is the only live one.
                    if open_win.get(name, {}).get("gen") != gen:
                        continue
                    w_closed = open_win.pop(name, {})
                    self._closing_kind = w_closed.get("kind")
                    self._closing_why = w_closed.get("why")
                else:
                    action, t_open = payload  # type: ignore[misc]
                if self.streaming and not self.robust:
                    # Run the receive in lock-step with the queue: it parks whenever its capture
                    # clock would pass a pending event, so later peer transmits land first.
                    def needs_yield(t_new: float) -> bool:
                        return bool(events) and events[0][0] <= t_new

                    task = _GatedReceive(
                        lambda gate, st=st, action=action, t_open=t_open, t=t:
                            self._close_and_decode_streaming(st, action, t_open, t,
                                                             clock_gate=gate),
                        name, needs_yield)
                    live[name] = task
                    settle(task)
                    continue
                next_action, t_next = self._close_and_decode(st, action, t_open, t)
                after_close(st, next_action, t_next)

    def _result(self) -> WallClockResult:
        """The session verdict, read off the finished timeline and channel."""
        a, b = self.a, self.b
        responder = b if b.role is TurnRole.RESPONDER else a
        initiator = a if a.role is TurnRole.INITIATOR else b
        # Cadence = the INITIATOR's consecutive key-down deltas — the same station's re-keys,
        # which is the full-cycle period the 2026-08-28 field log measured (8.4 s). The mixed gap
        # (deltas between key-downs of EITHER station) is ~half a full cycle when the two
        # alternate, so comparing it to the field's 8.4 s would flatter the metric ~2x; it is
        # kept only as an explicitly-named diagnostic (``mixed_gap_times_s``).
        init_keys = self._keydown_times_by[initiator.name]
        cycle_times = [init_keys[i] - init_keys[i - 1] for i in range(1, len(init_keys))]
        mixed_gap = [self._keydown_times[i] - self._keydown_times[i - 1]
                     for i in range(1, len(self._keydown_times))]
        delivered = _delivered_bytes(responder)
        wanted = initiator.plaintext
        virtual_end = max([*self._keydown_times, a.t_ready, b.t_ready], default=0.0)
        return WallClockResult(
            delivered=delivered, wanted=wanted,
            bit_exact=(delivered == wanted and len(wanted) > 0),
            both_done=bool(a.sess.done and b.sess.done),
            keydowns=a.keydowns + b.keydowns,
            collisions=self._scan_collisions(),
            initiator_timeouts=self._count_initiator_timeouts(),
            initiator_window_s=self._initiator_window_s(),
            responder_reply_latency_s=self._responder_reply_latency_s(),
            cycle_times_s=cycle_times,
            mixed_gap_times_s=mixed_gap,
            payload_airtime_share_run=self._payload_airtime_share_run(),
            payload_airtime_share_cycle=self._payload_airtime_share_cycle(init_keys),
            virtual_duration_s=virtual_end,
            timeline=self.timeline,
            streaming=self.streaming,
            observed_reply_contained=self._observed_reply_contained(),
            tx_frame_airtime_s=float(initiator.link.tx_frame_airtime_s),
            burst_frames_median=self._burst_frames_median(),
            detect_keepup_margin_min=(min(self._keepup_margins) if self._keepup_margins
                                      else float("inf")),
            detect_overflow_total_s=float(self._detect_overflow_s),
            point=self._operating_point(initiator))

    # ---- verdict derivations, read off the timeline / channel for honesty ------ #
    def _operating_point(self, initiator: WallClockStation) -> str:
        """The run's operating point as one string, read off the objects that produced it.

        Every number this instrument emits is conditional on the whole tuple — ladder, burst
        cap, SNR, CFO, fade profile, seed, CPU ratio and receive model — and the project's three
        worst errors were all one number measured at one point and stated as general (CLAUDE.md,
        "no ratio without its operating point"). Derived, never typed by a caller, so it cannot
        describe a run other than this one. "sim, " prefixed per the evidence-class convention.
        """
        model = "robust" if self.robust else ("streaming" if self.streaming else "full-window")
        fade = getattr(self.channel.fade_profile, "name", None) or "none"
        snr = self.channel.snr4k_db
        return (f"sim, rungs={list(initiator.link.rungs)}, "
                f"burst {initiator.sess.cfg.max_burst_frames}, "
                f"snr4k {'none' if snr is None else f'{snr:g}'} dB, "
                f"cfo {self.channel.cfo_hz:g} Hz, fade {fade}, seed {self.channel.seed}, "
                f"cpu {self.cpu.cpu_factor:g}, {model}, fs {initiator.fs:g}")

    def _burst_frames_median(self) -> float:
        """Median frames per key-down over the whole run, both stations (todo 1.13).

        Read off the ``tx`` events' frame counts. Control-only key-downs (one frame) are
        included deliberately: they are key-downs, and a burst-sizing change that only helps
        DATA turns should not be able to hide the control turns it did not help. 0.0 when
        nothing was keyed, mirroring ``median_cycle_s``'s empty default.
        """
        counts = [int(ev.detail.get("frames", 0) or 0)
                  for ev in self.timeline if ev.kind == "tx"]
        return float(np.median(counts)) if counts else 0.0

    def _scan_collisions(self) -> int:
        """Distinct time-overlapping emission pairs between the two stations (RF collisions).

        A channel-level fact, not a listen-window one: an RF collision is two stations keyed at
        once, and that happens in the dead time between windows too (review T1: the initiator
        times out and re-keys *into* the responder's late reply, an overlap neither's listen
        window need contain). Counted here by scanning all emissions for cross-station time
        overlaps — the direct, honest measure. Two emissions collide if their airtimes intersect
        and they came from different stations.
        """
        ems = sorted(self.channel.emissions, key=lambda e: e.t_start)
        n = 0
        for i in range(len(ems)):
            for j in range(i + 1, len(ems)):
                if ems[j].t_start >= ems[i].t_end:
                    break  # sorted by start; no later emission can overlap this one
                if ems[i].station != ems[j].station:
                    n += 1
        return n

    def _observed_reply_contained(self) -> bool:
        """R4 observed containment: did every reply the initiator heard land inside its window?

        The T1 containment check re-derived from OBSERVED timeline events (review R4), not the
        mechanically-pessimistic closed-form ``initiator_window_s >= responder_reply_latency_s``
        (which sums the longest window + longest decode and reads listen-open *ceilings*, both
        invalidated once the ceiling is no longer waited out). The behavioural fact: reconstruct
        each initiator listen window from its ``listen-open``/``decode`` pair, and if a window
        that decoded nothing (a timeout — heard 0, not done) overlapped a peer emission on air,
        that reply was present but not contained — the observed T1 signature. Containment holds
        iff no such uncontained-timeout window exists. In legacy mode this is not consulted (the
        closed-form derivation is the T1 defect signature the historical pins assert).
        """
        opens: list[float] = []
        for ev in self.timeline:
            if ev.station != self.a.name:
                continue
            if ev.kind == "listen-open":
                opens.append(ev.t)
            elif ev.kind == "decode" and ev.detail.get("heard", 0) == 0 \
                    and not ev.detail.get("done"):
                t_open = opens[-1] if opens else 0.0
                for e in self.channel.emissions:
                    if e.station != self.a.name and e.t_end > t_open and e.t_start < ev.t:
                        return False        # a reply was on air inside a window that heard nothing
        return True

    def _count_initiator_timeouts(self) -> int:
        """Initiator windows that decoded nothing before the session established/finished.

        Read straight off the timeline: an initiator ``decode`` event with ``heard == 0`` that
        was not the final (``done``) one. Each such window is one whose reply did not arrive in
        time and which therefore re-transmits — exactly the failure T1 predicts for every data
        turn, and (as the trace shows) for the CONNECT handshake itself when the responder's
        CONNECT_ACK lands after the initiator's short window has already closed.
        """
        count = 0
        for ev in self.timeline:
            if ev.station != self.a.name or ev.kind != "decode":
                continue
            nxt = ev.detail.get("next_frames") or []
            if ev.detail.get("heard", 0) == 0 and nxt and not ev.detail.get("done"):
                count += 1
        return count

    def _initiator_window_s(self) -> float:
        """The initiator's typical post-data-burst listen window (T1's numerator).

        The first ``listen-open`` the initiator opens after it has transmitted DATA. Falls back
        to its first listen window if no DATA turn occurred (e.g. establishment never completed).
        """
        after_data = False
        first = None
        for ev in self.timeline:
            if ev.station != self.a.name:
                continue
            if ev.kind == "tx" and "DATA" in (ev.detail.get("types") or []):
                after_data = True
            if ev.kind == "listen-open":
                if first is None:
                    first = ev.detail.get("listen_s", 0.0)
                if after_data:
                    return float(ev.detail.get("listen_s", 0.0))
        return float(first or 0.0)

    def _responder_reply_latency_s(self) -> float:
        """Earliest a responder reply can key, measured from its record start (T1's denominator).

        The responder records its FULL window, then decodes, then keys — so the earliest its
        reply reaches the air is ``window + decode + key_up``. Uses the responder's LONGEST
        window and LONGEST decode observed, which is the honest worst case: T1 has two halves,
        and this captures both — the burst-1 window that already exceeds the initiator's
        (>= 4.929 s vs 2.817 s) and the over-priced windows part 2 of T1 describes (a rung-v4-2
        responder listening ~28 s for a 3.4 s burst). Even the minimum responder window is
        larger than the initiator's, so the defect does not depend on which window is picked.
        """
        window = 0.0
        decode = 0.0
        for ev in self.timeline:
            if ev.station != self.b.name:
                continue
            if ev.kind == "listen-open" and ev.detail.get("listen_s", 0.0) > window:
                window = float(ev.detail.get("listen_s", 0.0))
            if ev.kind == "decode" and ev.detail.get("decode_s", 0.0) > decode:
                decode = float(ev.detail.get("decode_s", 0.0))
        return window + decode + self.ptt.key_up_s

    def _data_intervals(self) -> list[tuple[float, float]]:
        """``(t_start, t_end)`` of every DATA frame's airtime on the timeline.

        A ``tx`` event logs the burst's start ``t``, its ``airtime_s`` and its frame ``types``;
        every frame in a burst shares the rung's per-frame airtime, so frame ``i`` occupies
        ``[t + i*per, t + (i+1)*per)``. Only DATA frames' intervals are returned — control
        frames (CONNECT / KEEPALIVE / ACK / DISCONNECT) are overhead, never payload. In
        practice a DATA burst is all DATA (``AdaptiveLink.transmit`` raises on a mixed
        control+data burst), but the per-frame walk keeps the metric honest if that ever
        changes.
        """
        out: list[tuple[float, float]] = []
        for ev in self.timeline:
            if ev.kind != "tx":
                continue
            types = ev.detail.get("types") or []
            n_frames = int(ev.detail.get("frames", 0) or 0)
            if n_frames <= 0 or "DATA" not in types:
                continue
            per = float(ev.detail.get("airtime_s", 0.0)) / n_frames
            for i, t in enumerate(types):
                if t == "DATA":
                    out.append((ev.t + i * per, ev.t + (i + 1) * per))
        return out

    def _payload_airtime_share_run(self) -> float:
        """ALL DATA-frame airtime / whole-run emission span — the waste-inclusive companion.

        **Channel-utilisation, not VARA's structural figure** (2.3 stage review, must-fix 1 —
        the numerator note, stated honestly): the numerator counts *every* DATA transmission
        **including retransmits**, so wasted repeats inflate it; it answers "what fraction of
        the on-air span was spent keying DATA frames", waste included. The denominator is the
        whole-run emission span (first emission start to last emission end), which includes the
        CONNECT handshake and the DISCONNECT/LINGER teardown. Neither property matches VARA's
        per-cycle 85% — comparisons against that figure, and PRD §6 A4's >= 70% at burst >= 8,
        pin to :attr:`WallClockResult.payload_airtime_share_cycle` instead.
        """
        data_airtime = sum(t1 - t0 for t0, t1 in self._data_intervals())
        ems = self.channel.emissions
        if not ems:
            return 0.0
        span = max(e.t_end for e in ems) - min(e.t_start for e in ems)
        return float(data_airtime / span) if span > 0 else 0.0

    def _payload_airtime_share_cycle(self, init_keys: list[float]) -> float:
        """DATA-frame airtime inside the initiator re-key windows / summed cycle spans.

        The structural per-cycle figure VARA's 85% is quoted against (6.2 s cycle carrying
        5.2 s of payload), and the field PRD §6 A4 pins its >= 70% (burst >= 8) target to
        (2.3 stage review, must-fix 1 — the adjudicated split). The windows are the SAME
        consecutive-initiator-key-down intervals ``median_cycle_s`` divides — ``init_keys``
        are the initiator's key-down (audio-start) times, so the windows
        ``[k_i, k_{i+1})`` tile ``[k_0, k_last)`` and the summed span equals
        ``sum(cycle_times_s)``. DATA airtime is clipped to that tiled span, so payload keyed
        outside any complete cycle (nothing on the current protocol, where DATA starts at a
        key-down) cannot inflate the figure.

        Retransmitted DATA inside a cycle still counts (the cycle carried it on air); what
        distinguishes this from ``_run`` is the denominator — complete re-key cycles only, no
        pre-first-key or post-last-key tails. With fewer than two initiator key-downs there is
        no complete cycle and the honest value is 0.0 (mirrors ``median_cycle_s``'s empty
        default).
        """
        if len(init_keys) < 2:
            return 0.0
        k0, k_last = init_keys[0], init_keys[-1]
        span = k_last - k0
        if span <= 0:
            return 0.0
        data_in_cycles = sum(max(0.0, min(t1, k_last) - max(t0, k0))
                             for t0, t1 in self._data_intervals())
        return float(data_in_cycles / span)


def _first_burst_power(st: WallClockStation, action: TurnAction) -> float:
    """Active transmit power of ``action``'s burst at the anchor, built without touching ``st``.

    The streaming band floor's reference before anything is keyed (``RadioChannel.band_ref_fn``).
    ``AdaptiveLink.transmit`` is stateful (report latch, Chase eviction), so this repeats only its
    pure tail for a control burst: stamp copies with the anchor rung and the command (frame v9) and modulate on that
    :class:`RungLink`. For the initiator's CONNECT that is the audio ``transmit`` keys, sample for
    sample (pinned in ``test_wallclock_sim.py``).
    """
    from dataclasses import replace
    if not action.frames:
        return 0.0
    rung = st.link.anchor
    link = st.link.link(rung)

    def stamped(f):
        r, c, t = st.link.command_for(f.snr_q, f.report_doppler_q)
        return replace(f, rate_idx=rung, cmd_rung=r, cmd_count=c, cmd_tier=0 if t is None else t)
    audio = np.asarray(link.transmit_burst([stamped(f).to_bits(link.k) for f in action.frames]), dtype=float)
    active = audio[np.abs(audio) > 1e-9]
    return float(np.mean(active ** 2)) if active.size else 0.0


def _delivered_bytes(st: WallClockStation) -> bytes:
    """What the responder actually reassembled, decompressed for a like-for-like compare.

    ``TurnSession.received_data`` already decompresses when the sender marked the stream so; we
    call it directly (it returns ``b""`` on a truncated compressed blob rather than raising).
    """
    return st.sess.received_data()


def make_streaming_receiver(station: WallClockStation, channel: RadioChannel, t0: float,
                            now, *, advance=None, **kwargs):
    """Additive WS2 stage-2.4 wiring: a started streaming capture + a receiver for ``station``.

    Returns ``(capture, receiver)`` — a :class:`WallClockStreamingCapture` opened at ``t0`` over
    ``channel`` for the station's own listener (so its own emissions are excluded, half-duplex),
    already ``start()``-ed, plus a :class:`arq.streaming_rx.StreamingReceiver` bound to the
    station's real ``AdaptiveLink`` and ``TurnSession``.

    ``now`` — a zero-arg callable returning the current virtual clock (seconds); the capture reads
    it, never advancing it. ``advance`` — an optional ``advance(dt)`` the pipeline calls once per
    poll to step the virtual clock in a self-contained sweep leg (the sim/mock backends own a
    mutable clock the caller exposes this way). When ``advance`` is ``None`` the caller owns the
    clock and threads it externally; the pipeline's own poll-count ceiling guarantees termination
    regardless (it never spins on a clock that does not advance).

    **This is deliberately additive — it does NOT change** :meth:`WallClockSim.run`. Stage 2.4
    ships the pipeline and its merge-gate sweeps; flipping the sim's turn loop to reply-at-burst-
    end is stage 2.5 (PRD §6). The full-window ``run()`` path and the T1 pins stay byte-identical
    (``test_wallclock_sim.py``): this helper is called only by the 2.4 sweep harness and the
    pipeline's own tests, never by ``run()``.

    ``kwargs`` pass through to :class:`~arq.streaming_rx.StreamingReceiver` (``subwindow_s``,
    ``poll_s``, ``onset_guard_s``, ``onset_k``) so the OQ1 sweep can walk the sub-window length.
    """
    from .streaming_rx import StreamingReceiver

    cap = WallClockStreamingCapture(channel, station.name, t0=t0, now=now)
    if advance is not None:
        cap.advance = advance
    cap.start()
    rx = StreamingReceiver(station.link, station.sess, **kwargs)
    rx.doppler = station.doppler
    return cap, rx


def harness_settings(*, frac_spaced: bool = False, robust_control: bool = False, max_burst: int = 16,
                     fade_hold_s: float = DEFAULT_FADE_HOLD_S, detected_ack: bool = True):
    """This harness's :class:`arq.stack.StackSettings`: the station's, except where `arq.stack.HARNESS_DIFFERENCES`
    declares a reason (`scripts/tests/test_one_wiring.py` holds the two to each other)."""
    from .stack import StackSettings
    return StackSettings(t2=bool(frac_spaced), robust_establish=bool(robust_control), known_bits="off",
                         allow_cross_fs=True, max_burst=int(max_burst), fade_hold_s=float(fade_hold_s),
                         detected_ack=bool(detected_ack))


def build_stations(payload: bytes, *, doppler: float | None = None,
                   session_id: int = 42, max_burst: int = 16,
                   frac_spaced: bool = False, chase: bool = True,
                   adaptive: bool = True,
                   rungs: list[int] | None = None,
                   robust_control: bool = False,
                   callsign: str = "",
                   pricing: str = "block",
                   fade_hold_s: float = DEFAULT_FADE_HOLD_S,
                   detected_ack: bool = True,
                   turn_overrides: dict | None = None,
                   responder_callsign: str | None = None,
                   target: str = "",
                   stream: bool = False,
                   link_cls=None,
                   settings_overrides: dict | None = None,
                   ) -> tuple[WallClockStation, WallClockStation]:
    """Two field-configured stations, built exactly as ``station_v0_03.build()`` builds one.

    Same call shapes as the live station: an :class:`AdaptiveLink` per end, a
    :class:`TurnConfig` whose ``frame_airtime_s`` comes from the anchor rung's real airtime and
    whose ``k_of_rate`` closes over the link's ladder, and a :class:`TurnSession` per role. The
    initiator carries the payload; the responder starts empty. This is the "field configuration"
    the WS0.1 acceptance test drives.

    ``rungs`` restricts the session ladder to a subset (passed straight to
    :class:`AdaptiveLink`). Pinning it to a single rung (e.g. ``[8]`` or ``[1]``) is how the WS2
    A-table acceptance forces a specific operating rung — the anchor becomes ``rungs[0]``, so the
    whole session (including the CONNECT/DISCONNECT control that always flies the anchor) runs at
    that one rung, giving a clean per-rung ``median_cycle_s``. ``None`` uses the full ladder (the
    field default). The live station pins the rung the same way (``CLAUDE.md``).

    ``robust_control`` (Stage-4.5c, prd_robust_mode.md §3/§8.4): enable the robust-control
    capability on both ends. Combined with ``rungs=[4,5,6]`` (a robust-only ladder, anchor =
    the shallow crawl rung 4, cold-start invariant preserved) this drives
    establishment-at-depth: CONNECT/CONNECT_ACK on the rung-6 (b25 R3) waveform, DATA on the
    crawl rungs, all on the fs=4000 robust waveform. The deep path is reached the way it is
    reached on air — the initiator's call is robust from its first CONNECT (4b,
    ``AdaptiveLink._robust_call``) and the responder latches on DECODING a robust CONNECT
    (todo 0.7's receive-side evidence path). There is no pre-latch knob: one
    existed (``engage_robust``) and it made every deep test assert a state only a human could
    produce (todo 1.13).

    The channel in the caller is built at ``a.fs``, which is now the ladder's **capture rate**
    (``AdaptiveLink.capture_fs``: 4000 for a robust-only ladder, 48000 for the default mixed one)
    — one medium at one rate, with each emission resampled up to it and charged at the rate its
    own rung keyed (todo 1.12; see :class:`Emission`). Before that the medium ran at the ANCHOR's
    rate, so a mixed ladder impaired 4 kHz crawl audio with a 48 kHz-parameterised channel.
    """
    # THE STATION'S OWN WIRING, not a copy of it (owner GO 2026-11-25, `prd_harnesses_2026-11-25.md` §6): both ends are
    # built by `arq.stack.build_stack`, the function `station_v0_03.build` calls. Where this harness deliberately
    # differs from the station it says so in its settings, and `arq.stack.HARNESS_DIFFERENCES` gives each reason
    # (`scripts/tests/test_one_wiring.py`). ``pricing`` / ``chase`` / ``adaptive`` are link arms no station exposes.
    from .stack import build_stack
    settings = harness_settings(frac_spaced=frac_spaced, robust_control=robust_control, max_burst=max_burst,
                                fade_hold_s=fade_hold_s, detected_ack=detected_ack)
    # ``settings_overrides``: a test's change to a station setting (``{"anchor_slot_cap": None}`` lifts the idle anchor
    # cap), made through the settings the stack reads. Patching the link class no longer reaches a built link: the stack
    # writes every setting onto the instance. ``link_cls``: a stand-in link (protosim's), passed to the stack.
    if settings_overrides:
        import dataclasses as _dc
        settings = _dc.replace(settings, **settings_overrides)
    arms = {"chase": chase, "adaptive": adaptive, "pricing": pricing}
    # The detected ACK's 48 kHz capture rule (a robust-only ladder falls back to the coded ACK) is the stack's own
    # (`arq.stack.build_stack`), not this harness's.
    # `stream` (O5-2): both ends are stream sessions, as `station_v0_03.build` makes them behind the TNC;
    # the hosts' bytes are appended between turns by the caller (`arq.protosim.run_stream_one`).
    # `responder_callsign` / `target` (W-v5 item 4): distinct identities for the addressed CONNECT.
    a_link, A = build_stack(settings, role=TurnRole.INITIATOR, session_id=session_id, data=payload,
                            callsign=callsign, target=target, stream=stream, rungs=rungs, link_kwargs=arms,
                            turn_overrides=turn_overrides, link_cls=link_cls)
    b_link, B = build_stack(settings, role=TurnRole.RESPONDER, session_id=session_id,
                            callsign=callsign if responder_callsign is None else responder_callsign,
                            stream=stream, rungs=rungs, link_kwargs=arms, turn_overrides=turn_overrides,
                            link_cls=link_cls)
    # CAP_CALIBRATED_DRIVE as the station sets it: from each link's own drive (rung 15's gate).
    for link, sess in ((a_link, A), (b_link, B)):
        sess.advertise_calibrated_drive(bool(link.drive_calibrated))
    a = WallClockStation("initiator", TurnRole.INITIATOR, a_link, A,
                         doppler=doppler, plaintext=payload)
    b = WallClockStation("responder", TurnRole.RESPONDER, b_link, B,
                         doppler=doppler, plaintext=payload)
    return a, b
