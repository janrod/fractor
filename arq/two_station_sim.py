"""Two-station virtual testbed — a full ARQ handshake over a simulated link.

Runs two :class:`~arq.turn.TurnSession` stacks against each other over a bidirectional channel with a
real noise floor (:func:`run_turn_session`): the software analogue of the two-radio test, and the place
protocol bugs surface cheaply and reproducibly before any RF. It exercises what a one-way BER sweep cannot
— the connect handshake, bursts and cumulative acknowledgement, the closed-loop rate feedback, half-duplex
turnaround, and asymmetric/time-varying links — and measures **goodput** (delivered bits per second of
airtime), the number that actually matters. (The stop-and-wait ``run_session`` and its ``ArqSession`` were
deleted 2026-12-07, BACKLOG T2.)

Two channel models, same harness:

- :class:`StatChannel` — fast and deterministic-per-seed. A frame sent at operating
  point *P* over an instantaneous SNR *s* decodes with a soft probability around
  ``P.floor + ota_penalty`` (``ota_penalty`` ≈ the 2–3 dB acquisition cost the real
  floor OTA chain pays), and never if *P*'s regime does not match the path (turbo on
  fast fading). The receiver always gets an SNR *estimate* (the gap method needs no
  decode), which is what drives rate adaptation. Fast enough for tests and sweeps.
- ``AudioChannel`` (formerly ``scripts/run_two_station_sim.py``, deleted 2026-12-07) — the faithful version:
  real audio through :func:`~radio.tnc.make_hf_channel`. Slower; for a demo that
  literally generates the noise floor and the audio a pair of radios would exchange.

The harness is channel-agnostic: it just hands bursts across.

Airtime accounting (:class:`CostModel`) is deliberately pessimistic, because an
optimistic one hid the cost this layer is actually paying. Three charges, all of which an
earlier version of this module got wrong:

- **A frame costs a whole PHY block, not its own bits.** The PHY always sends ``k``
  information bits and zero-pads, so a bare ACK occupies exactly as much air as a full
  DATA frame — 1.508 s each, measured for the field waveform (E2 coherent BPSK r1/2),
  against the 0.090 s the old ``frame_bits / info_bps`` charge billed an ACK. Undercharging
  ACKs by an order of magnitude made stop-and-wait look nearly free.
- **Every transmission pays an acquisition preamble** on top of the block
  (:attr:`CostModel.preamble_s`).
- **Every turnaround costs real seconds** (:attr:`CostModel.turnaround_s`) — PTT, the
  TX/RX switch, and the receiver's processing. The old model charged zero, which is the
  assumption that makes stop-and-wait and a windowed turn protocol look equivalent.

See ``docs/reference/prd_turn_protocol.md`` (M1) for why this had to be corrected before either
protocol could be measured, and ``scripts/run_burst_sizing.py`` for the numbers it produces.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .airtime import CostModel
from .frame import Frame
from .rate_control import DEFAULT_LADDER

__all__ = ["CostModel", "StatChannel", "TurnResult", "run_turn_session"]

SnrSpec = "float | Callable[[int], float]"


def _snr_at(spec, step: int) -> float:
    return float(spec(step)) if callable(spec) else float(spec)


@dataclass
class StatChannel:
    """A fast statistical bidirectional link for the ARQ harness.

    Parameters
    ----------
    snr_ab, snr_ba:
        SNR @ 4 kHz seen at B for A→B (and at A for B→A). A float, or a callable
        ``step -> snr`` for a time-varying / asymmetric channel.
    fast_fading:
        Whether the path is fast-fading (turbo operating points then never decode).
    ota_penalty_db:
        Implementation loss above each operating point's genie floor (acquisition +
        CFO residual); the measured floor OTA chain pays ≈ 2–3 dB.
    width_db:
        Soft-threshold width of the decode-probability curve around the floor.
    snr_est_std_db:
        Std-dev of the receiver's SNR estimate error (drives realistic rate churn).
    """

    snr_ab: SnrSpec
    snr_ba: SnrSpec
    fast_fading: bool = True
    ota_penalty_db: float = 2.5
    width_db: float = 1.0
    snr_est_std_db: float = 0.7
    # Actual Doppler 2σ spread (Hz) of each direction's path, or None = unknown/moderate.
    # The receiver reports a (noisy) estimate back so the sender can unlock good rates;
    # and a good-channel rung mis-selected onto a too-fast path fails to decode here.
    doppler_ab: "float | Callable[[int], float] | None" = None
    doppler_ba: "float | Callable[[int], float] | None" = None
    doppler_est_std_hz: float = 0.02
    # Time-correlated fading. Without this every frame's outcome is drawn independently,
    # which quietly assumes an infinitely fast channel: a burst of eight frames would then
    # never fade as a unit, and any question about *burst length* would be unanswerable by
    # construction. Real HF does the opposite — the coherence time is seconds, so the whole
    # burst usually rides one fade. ``fade_depth_db`` is the std-dev of a slow log-normal
    # fade added to the mean SNR; its autocorrelation between frames is exp(-dt/Tc) with
    # Tc = 1/doppler (the usual order-of-magnitude convention for a 2-sigma spread).
    # Set ``fade_depth_db=0`` for the old memoryless behaviour.
    fade_depth_db: float = 0.0
    frame_time_s: float = 0.35     # spacing between frames within a burst, for dt/Tc
    seed: int = 0
    _rng: np.random.Generator = field(default=None, repr=False)
    _step: int = field(default=0, repr=False)

    _fade_ab: float = field(default=0.0, repr=False)
    _fade_ba: float = field(default=0.0, repr=False)

    def __post_init__(self):
        self._rng = np.random.default_rng(self.seed)

    def _advance_fade(self, a_to_b: bool, doppler_hz, dt_s: float) -> float:
        """Step one direction's slow fade forward by ``dt_s`` and return it in dB.

        A Gauss-Markov (AR-1) process whose correlation over ``dt`` is exp(-dt/Tc). Frames
        close together in one burst therefore share almost the same fade, and successive
        bursts separated by a turnaround are much less correlated — which is the whole
        reason burst length interacts with the channel.
        """
        if self.fade_depth_db <= 0.0:
            return 0.0
        fd = doppler_hz if doppler_hz else 0.1
        tc = 1.0 / max(fd, 1e-3)
        rho = float(np.exp(-max(dt_s, 0.0) / tc))
        prev = self._fade_ab if a_to_b else self._fade_ba
        nxt = rho * prev + np.sqrt(max(0.0, 1.0 - rho ** 2)) * self._rng.standard_normal()
        if a_to_b:
            self._fade_ab = nxt
        else:
            self._fade_ba = nxt
        return float(nxt * self.fade_depth_db)

    def deliver(self, frame: Frame, rate_idx: int, a_to_b: bool,
                collided: bool = False,
                dt_s: float | None = None) -> tuple[Frame | None, float, float | None]:
        """Carry ``frame`` (sent at ``rate_idx``) one hop.

        Returns ``(rx_frame|None, meas_snr, meas_doppler|None)`` — the receiver's SNR and
        Doppler estimates of this hop (the Doppler an accumulated tracker would report).

        ``collided`` marks a transmission the far end could not have heard because it was
        transmitting at the same moment. On a half-duplex radio this is total: the frame is
        lost regardless of SNR, and — the part that matters for protocol design — **neither
        station can tell it happened.** There is no carrier sense while keyed, so nothing
        detects the collision and nothing recovers from it except a timer. A turn protocol
        that lets both ends seize the channel at once must therefore be shown correct by its
        timers, and a harness that quietly delivered one of two colliding frames would
        validate a protocol that deadlocks on air.
        """
        dt_s = self.frame_time_s if dt_s is None else dt_s
        snr = _snr_at(self.snr_ab if a_to_b else self.snr_ba, self._step)
        dop_spec = self.doppler_ab if a_to_b else self.doppler_ba
        dop = None if dop_spec is None else _snr_at(dop_spec, self._step)
        self._step += 1
        p = DEFAULT_LADDER[rate_idx]
        regime = "fast" if self.fast_fading else "slow"
        # A good-channel rung requires the actual path Doppler to be within its cap; a
        # mis-selection onto a faster path does not decode (the real fading-outage tail).
        cap_ok = (p.max_doppler_hz is None
                  or (dop is not None and dop <= p.max_doppler_hz))
        fade_db = self._advance_fade(a_to_b, dop, dt_s)
        snr = snr + fade_db
        if collided or regime not in p.regimes or not cap_ok:
            p_decode = 0.0
        else:
            margin = snr - (p.snr_floor_db + self.ota_penalty_db)
            p_decode = 1.0 / (1.0 + np.exp(-margin / self.width_db))
        decoded = frame if self._rng.random() < p_decode else None
        meas = snr + self.snr_est_std_db * self._rng.standard_normal()
        meas_dop = (None if dop is None
                    else max(0.0, dop + self.doppler_est_std_hz * self._rng.standard_normal()))
        return decoded, float(meas), meas_dop


@dataclass
class TurnResult:
    """Outcome of a two-station burst-mode session."""

    delivered: bytes
    complete: bool           # data delivered AND both ends closed cleanly
    closed_cleanly: bool     # both reached DONE rather than being cut off
    frames: int              # total frames put on air (both directions)
    keydowns: int            # transmissions — the thing turnaround is charged per
    retransmits: int
    airtime_s: float
    turnaround_s: float = 0.0

    @property
    def goodput_bps(self) -> float:
        return (len(self.delivered) * 8 / self.airtime_s) if self.airtime_s > 0 else 0.0

    @property
    def turnaround_fraction(self) -> float:
        return (self.turnaround_s / self.airtime_s) if self.airtime_s > 0 else 0.0


def run_turn_session(
    initiator,
    responder,
    channel: StatChannel,
    max_steps: int = 400,
    cost: CostModel | None = None,
    rate_idx: int = 0,
) -> TurnResult:
    """Ping-pong two :class:`~arq.turn.TurnSession` stacks over ``channel``.

    The airtime model is the M1 one, with the burst correction: a key-down costs one
    acquisition preamble plus one block per frame, and a turnaround is charged between
    consecutive transmissions. That is the whole difference from :func:`run_session`, and
    it is where burst mode's advantage lives — so it is charged explicitly rather than
    assumed.

    A station that transmits nothing hands the peer an empty reception list, which is
    exactly what a listen window that expired with nothing looks like. Timeouts are
    therefore modelled rather than special-cased, and the recovery paths get exercised.
    """
    cost = cost or CostModel()
    action = initiator.start()
    tx, rx = initiator, responder
    a_to_b = True
    airtime = turnaround = 0.0
    frames = keydowns = 0
    steps = 0

    while steps < max_steps:
        steps += 1
        if initiator.done and responder.done:
            break
        if action.frames:
            if keydowns > 0:
                turnaround += cost.turnaround_s
            airtime += cost.burst_s(rate_idx, len(action.frames))
            keydowns += 1
            frames += len(action.frames)
        heard = []
        block = cost.k / DEFAULT_LADDER[rate_idx].info_bps
        for i, f in enumerate(action.frames):
            # Frames inside one key-down are a block apart; the first frame of a burst
            # follows the peer's whole turn plus two turnarounds. Feeding the real spacing
            # to the fading model is what makes burst length interact with coherence time
            # at all — a fixed dt would make every frame equally correlated and hide it.
            dt = block if i > 0 else block + 2 * cost.turnaround_s
            got, meas, dop = channel.deliver(f, rate_idx, a_to_b, dt_s=dt)
            heard.append(got)
        meas = meas if action.frames else 0.0
        dop = dop if action.frames else None
        action = rx.on_burst(heard, meas, dop)
        tx, rx = rx, tx
        a_to_b = not a_to_b

    delivered = responder.received_data()
    clean = initiator.done and responder.done
    return TurnResult(
        delivered=delivered,
        complete=clean and bool(delivered),
        closed_cleanly=clean,
        frames=frames,
        keydowns=keydowns,
        retransmits=initiator.retransmits,
        airtime_s=airtime + turnaround,
        turnaround_s=turnaround,
    )
