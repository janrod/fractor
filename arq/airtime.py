"""Airtime model — what a burst, a turnaround and an ACK actually cost in seconds.

Its own module because both sides of the link need it and they cannot both import each other:
`arq.rate_control` prices candidate rungs with it to choose one, and `arq.two_station_sim`
charges it to simulate a session. Keeping one implementation is deliberate — the last time
this project described the same burst structure in two places they drifted, and every
published goodput figure came out optimistic (CLAUDE.md, "Measurement discipline").
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from modem.otalink import OTALinkConfig
from modem.passband import PassbandModem

#: The keying bracket the PHY emits around every coherent burst.
#:
#: Deliberately duplicated from :class:`arq.phy.RungLink`, which owns them: ``arq.phy``
#: imports this module, so importing it back would be circular. This is the same pattern
#: ``arq.phy._resample`` uses against ``radio.hardware.SoundDeviceAudio._resample``, and it
#: carries the same obligation — ``arq/tests/test_airtime_budgets_agree.py`` asserts these
#: equal ``RungLink``'s, so the two cannot drift.
LEAD_SILENCE_S = 0.3
TAIL_SILENCE_S = 0.1

__all__ = ["CostModel", "KEYDOWN_LOSS_COST", "ACQ_PREAMBLE_S", "KEYDOWN_BRACKET_S",
           "PRICINGS", "payload_bits", "priced_bits"]

#: What a goodput figure counts in its numerator. ``"block"`` is the shipped pricing: the
#: PHY block's information bits ``k`` (972 / 1458 / 96), which is what every published
#: goodput number, the FER surfaces' ``info_bps`` and the ladder's selection have always
#: used. ``"payload"`` counts only the bytes a session DELIVERS from that block: what one DATA
#: frame carries (:func:`arq.frame.max_data_payload_bytes`, the compact frame's 5 bytes on the
#: k=96 crawl rungs, ``k`` less the 88-bit header and the CRC elsewhere). The two differ by
#: 1.08-1.13x on the 972/1458 blocks and by 2.4x on the crawl rungs (backlog P2, review #6;
#: `docs/bench_results/payload_bit_pricing_2026-09-27.md` measured v4's 1-byte crawl frame).
#: DEFAULT-OFF everywhere: changing what the selector ranks on is a design change.
PRICINGS: tuple[str, ...] = ("block", "payload")


def payload_bits(k: int) -> int:
    """Payload bits a session delivers per ``k``-bit block: ``8 * max_data_payload_bytes(k, compact=True)``.

    The session chunks a message at exactly that per DATA frame (:class:`arq.turn.TurnSession`),
    so this is the emitter-truth numerator, not an estimate.
    Imported lazily: :mod:`arq.frame` is dependency-free, but this module is imported by
    :mod:`arq.rate_control` at package import and keeping the graph flat is cheap.
    """
    from .frame import max_data_payload_bytes     # local: keeps arq.airtime's import graph flat
    return 8 * int(max_data_payload_bytes(int(k), compact=True))


def priced_bits(k: int, pricing: str = "block") -> int:
    """The goodput numerator for a ``k``-bit block under ``pricing`` (see :data:`PRICINGS`)."""
    if pricing == "block":
        return int(k)
    if pricing == "payload":
        return payload_bits(k)
    raise ValueError(f"pricing must be one of {PRICINGS}, got {pricing!r}")

_ACQ = OTALinkConfig()
_PM = PassbandModem()

KEYDOWN_BRACKET_S: float = (
    LEAD_SILENCE_S + TAIL_SILENCE_S + 2.0 * _PM.span * _PM.sps / _PM.audio_fs
)
"""Seconds of channel every coherent key-down occupies beyond its modulated block.

Module level so it can be both the field default below and the class constant
:attr:`CostModel.UNCHARGED_KEYDOWN_S` — one arithmetic, not two. See that constant for why
it is DERIVED (the RRC runout is ``2*span*sps/fs``, a function of the symbol rate) and for
the drift a literal caused here.
"""

ACQ_PREAMBLE_S: float = _ACQ.ls * _ACQ.m / _PM.symbol_rate
"""The OTALink acquisition preamble in seconds, DERIVED from the geometry that emits it.

``ls * m`` preamble symbols at ``PassbandModem.sps`` samples on a 48 kHz passband --
identically ``ls * m / symbol_rate``. It was the literal ``256 * 20 / 48000`` until
2026-09-21, and the ``20`` was samples-per-symbol at 2400 baud: narrowing to 2000 baud made
sps 24 and the charge 0.1067 -> 0.1280 s, which a hardcoded constant would have missed
silently in every goodput figure. Exactly the model-vs-implementation drift
``test_cost_model_burst_structure_matches_what_the_phy_transmits`` exists to catch
(CLAUDE.md, "Measurement discipline"); `arq.phy.RungLink.burst_preamble_s` computes the
same quantity from the live link and `arq/tests/test_streaming_rx.py` asserts the two are
bit-identical.
"""

KEYDOWN_LOSS_COST = 1.59
"""Turns a LOST key-down costs, relative to :meth:`CostModel.keydown_cycle_s` (owner gate 2026-09-18).

A key-down that does not decode does not merely repeat: the peer answers the silence with its own
turn, both ends step their reports, and the sender retries. Measured by ordinary least squares over
215 delivered robust wall-clock sessions (`sim`, static and ccir_moderate, -16...-14 dB@4k, seeds
1-16, `~/fractor-bench-data/2026-09-17_crawl_surface/control_rung/seeds16/lost_frame_cost.txt`): a
lost rung-4 key-down adds **48.0 s (se 2.6) of session time where this model charged 30.2 s**, hence
1.59. Pricing a loss at one turn put the rung-4/5 crossover on `ccir_moderate` near -14.75 dB@4k
where the measured break-even sits near -13.9; at 1.59 the priced crossover moves to about -14.2 dB.

Caveats, both real. The measurement is a 15-frame payload at one burst size, and a shorter or longer
transfer amortises the fixed session cost differently; the regression's delivered-frame coefficients
are collinear (every session carries the same 15 frames), so only the LOST coefficient is well
determined. And it was measured on the crawl rungs alone. The coherent rungs keep
:meth:`CostModel.goodput_bps` untouched: they retransmit inside a burst rather than keying a new
turn, and no equivalent measurement exists for them.
"""


@dataclass(frozen=True)
class CostModel:
    """What a transmission and a turnaround actually cost in airtime.

    Parameters
    ----------
    k:
        PHY information-block size in bits. Every frame occupies a whole block —
        the ARQ layer zero-pads to fill it (see :meth:`arq.frame.Frame.to_bits`) — so
        payload length does not change a frame's airtime. This is why an ACK is as
        expensive as a full DATA frame.
    preamble_s:
        The OTALink acquisition preamble prepended to every transmission, on top of the
        block. **Measured exactly**, and closed-form: the preamble is ``ls * m`` = 256
        symbols at the passband's samples/symbol, so 256 / 2000 = 0.1280 s at the shipped
        2000 baud (it was 0.10667 s at 2400). It is a fixed structure, so it costs the same
        seconds on every rung — but it is *not* a fixed number of seconds across symbol
        rates, which is why the default is :data:`ACQ_PREAMBLE_S` rather than a literal.

        Note this is the *acquisition* preamble only. Each rung's own framing overhead
        (turbo preamble, pilots) is already inside its ``info_bps``.
    turnaround_s:
        Charged once per direction change: PTT, the TX/RX switch, the receiver's
        decode, and the reply's modulation. The measured software terms on a laptop
        are ~0.34 s to decode a block and ~0.03 s to modulate one; the default rounds
        up to 0.5 s to cover the unmeasured hardware terms (CAT PTT latency, relay
        settling, audio-device start). The field configuration bounds the true value
        loosely from above: a 5 s listen window usually caught a 1.5 s reply.

        This term is the one worth sweeping rather than trusting — it is the whole
        subject of the stop-and-wait versus turn-protocol comparison, so
        ``scripts/run_turn_sim.py`` (deleted 2026-12-07) varied it instead of leaning on this default.
    keydown_silence_s:
        The keying silence the PHY brackets every key-down with, **charged as airtime**.
        ``RungLink.transmit_burst`` really does emit ``LEAD_SILENCE_S + TAIL_SILENCE_S``
        = 0.4 s of keyed silence per key-down plus the pulse-shaping runout, and this model
        charged **none** of it until 2026-09-22, so it priced a burst shorter than the one
        that flies. The default is now :data:`KEYDOWN_BRACKET_S`.

        **This is an accounting correction, not a speedup.** Nothing got faster; the model
        stopped under-charging. Every figure derived from this class moved by up to 18 %
        (`docs/RESULTS.md` owns the restamped ones).

        Owner gate, `docs/reference/prd_pedestal_2026-09-21.md` §D1 (2026-09-22, "measure
        first, then default on"). The measurement it was conditional on:
        ``scripts/run_d1_bracket_repricing.py`` — three arms paired on 32 seeds/point over
        156 (burst, channel, SNR) points, scoring each arm's SELECTED RUNG against a truth
        arm that prices a real ``TurnSession`` pair from emitted audio. The bracketed model
        never selected worse; at the 5 points where the two arms differ it selected
        **1.11–1.45x better delivered bps** (burst 4/8/32 near a crossover, 539 B and
        3600 B), and at the shipped ``RateController.burst_frames`` = 16 the two arms are
        **identical at every point in +2…+26 dB@4k on both channels**.
        `docs/bench_results/d1_bracket_repricing_2026-09-22.md`.

        Set it to ``0.0`` to reproduce a pre-2026-09-22 figure. Note what that does NOT
        restore: ``arq.phy.RungLink.frame_airtime_s`` reads this model, so the default also
        moved the coherent rungs' declared frame airtime (rung 3 1.580 → 1.990 s) and with
        it the turn protocol's listen windows — which is the F2 convention split closing,
        since a robust rung has always declared its bracket inside its airtime.
    """

    k: int = 972
    preamble_s: float = ACQ_PREAMBLE_S   # OTALink ls*m symbols at the passband's sps
    turnaround_s: float = 0.5
    keydown_silence_s: float = KEYDOWN_BRACKET_S

    #: What the PHY emits per key-down beyond the modulated block — and, since 2026-09-22,
    #: what this model charges for it at the default (:data:`KEYDOWN_BRACKET_S`, same value).
    #: Kept as the name for the QUANTITY so ``uncharged_keydown_s`` can still state a
    #: shortfall when a caller deliberately prices at ``keydown_silence_s=0.0``.
    #: Emitter truth: ``RungLink.transmit_burst`` brackets ``LEAD_SILENCE_S`` of lead silence
    #: (which is also the receiver's noise-floor window, ``modem/snr.py``) and
    #: ``TAIL_SILENCE_S`` of tail, and the pulse shaping runs out ``2*span*sps`` samples past
    #: the last symbol. Identical on every coherent rung because it is a fixed structure in
    #: seconds.
    #:
    #: **DERIVED, not written down — it was 0.40833333333333333 until 2026-09-22 and that was
    #: the 2400-baud value.** The runout is ``2*span*sps/fs``: 0.00833 s at sps 20 (2400 Bd)
    #: and 0.01000 s at sps 24 (the shipped 2000 Bd), so the constant silently described a
    #: waveform the project had stopped transmitting and the total is 0.41000 s, not 0.40833.
    #: Its own comment claimed it "cannot drift from the waveform the way ``burst_s`` once
    #: did" because the tests assert the two agree — and that guard DID fire; it had simply
    #: been red since the narrowing landed, with no full-suite run between. The lesson is the
    #: one already in CLAUDE.md: a derived quantity written as a literal is a drift waiting
    #: for a geometry change.
    UNCHARGED_KEYDOWN_S: ClassVar[float] = KEYDOWN_BRACKET_S

    @property
    def uncharged_keydown_s(self) -> float:
        """Seconds per key-down the PHY emits that this model is not charging, at this config.

        Zero once ``keydown_silence_s`` is set to the bracket. Positive means every goodput
        figure derived from this model is optimistic by that much per key-down — which is
        the exact shape of the drift ``CLAUDE.md``'s measurement discipline was written after.
        """
        return max(0.0, self.UNCHARGED_KEYDOWN_S - float(self.keydown_silence_s))

    def transmission_s(self, rate_idx: int) -> float:
        """Airtime of one transmission at an operating point (a full padded block)."""
        return self.burst_s(rate_idx, 1)

    def burst_s(self, rate_idx: int, n_frames: int) -> float:
        """Airtime of ``n_frames`` sent back-to-back inside **one key-down**.

        The acquisition preamble is paid once for the burst, not once per frame: the
        receiver acquires at the start and stays locked for the rest of the transmission.
        That is the whole mechanism behind burst mode — and note the gain survives even if
        the assumption does not, since paying a preamble per frame costs only ~15% of the
        burst-mode advantage at eight frames.
        """
        from .rate_control import DEFAULT_LADDER   # local: rate_control imports this module
        return self.burst_bps_s(DEFAULT_LADDER[rate_idx].info_bps, n_frames)

    # --- rung-agnostic forms -------------------------------------------------------
    # The same airtime model addressed by throughput rather than by ladder index, so a
    # *candidate* operating point that is not in the ladder can be costed with the same
    # code the shipped ladder uses. Rate-selection studies need exactly this: they must
    # price rungs the controller cannot currently select in order to ask whether it
    # should. Keeping one implementation is deliberate — the last time this project let
    # a model and an implementation describe the same burst structure separately, they
    # drifted and every published goodput figure was optimistic (CLAUDE.md,
    # "Measurement discipline").

    def block_s(self, info_bps: float, k: int | None = None) -> float:
        """Airtime of one padded information block at ``info_bps``.

        ``k`` overrides the model's block size for rungs that carry a different one (the
        rate-3/4 codes carry k = 1458 rather than 972), so a candidate rung is priced with
        the block it actually sends.
        """
        bps = float(info_bps)
        return (self.k if k is None else k) / bps if bps > 0 else 0.0

    def burst_bps_s(self, info_bps: float, n_frames: int, k: int | None = None) -> float:
        """:meth:`burst_s` for an arbitrary rung: one preamble plus ``n_frames`` blocks.

        Plus ``keydown_silence_s``, which is 0.0 at the shipped default — see that field.
        """
        return (self.keydown_silence_s + self.preamble_s
                + max(0, n_frames) * self.block_s(info_bps, k))

    def cycle_s(self, info_bps: float, n_frames: int, k: int | None = None) -> float:
        """Airtime of one full turn: a burst, a turnaround, the ACK, a turnaround back.

        The ACK is charged as a full padded block plus its own acquisition preamble,
        because that is the conservative price of a coded acknowledgement. The cheaper
        acknowledgements the station actually flies -- the detected ACK and the short control
        frame -- are priced by their own emitters, not here. (The coherent compact control
        frame this once pointed at was retired 2026-09-30: dominated by both, and needing
        ~10 dB more SNR than a data block; docs/LESSONS.md "Dead ends".)
        """
        return (self.burst_bps_s(info_bps, n_frames, k)
                + self.burst_bps_s(info_bps, 1, k)
                + 2 * self.turnaround_s)

    def goodput_bps(self, info_bps: float, n_frames: int, fer: float,
                    k: int | None = None) -> float:
        """Expected *delivered* information bps at a measured frame-error rate.

        Steady state with selective repeat: every frame slot in every burst delivers a
        frame with probability ``1 - fer``, since a frame that fails simply occupies a
        slot in a later burst rather than stalling the ones behind it.

        Retransmissions are charged their full airtime and Chase combining is ignored, so
        this is a **lower bound** on what the link delivers: a repeat of a failed frame
        decodes with the first copy's soft information behind it
        (:class:`fec.harq.ChaseCombiner`, measured 0% → 100% delivery at equal airtime),
        and the rungs that fail most are the ones that gain most from it.
        """
        return max(0, n_frames) * (1.0 - fer) * (self.k if k is None else k) \
            / self.cycle_s(info_bps, n_frames, k)

    def turn_goodput_bps(self, info_bps: float, n_frames: int, fer: float,
                         k: int | None = None) -> float:
        """:meth:`goodput_bps` with the turn's two single points of failure charged.

        **What the selector prices a burst-structured (coherent) rung on** since owner gate 5
        of 2026-09-28 (``docs/devlog.md`` "Owner gates taken 2026-09-28"; mechanism M5 of
        ``docs/bench_results/known_doppler_fade_2026-09-28.md``).

        :meth:`goodput_bps` models a burst as selective repeat: a lost frame costs one slot in a
        later burst. The turn protocol does not work that way in two cases, and in both the
        sender resends the WHOLE burst, frames already delivered included:

        * **the end-of-turn frame is lost.** The receiver cannot reply to a burst whose handoff
          it never heard (``TurnSession.on_burst``, "R1 degraded path": "we CANNOT reply
          here"), stays listening, and the sender times out;
        * **the acknowledgement is lost.** The sender hears nothing and does the same.

        At frame-error rate ``p`` each event has probability ``p`` (the ACK is assumed to fly at
        the same FER, which over-charges a lightly asymmetric path), so a turn delivers only when
        both survive, on top of each slot's own ``(1 - p)``: ``goodput_bps x (1 - p)**2``, i.e.
        ``(1 - p)**3`` against a loss-free link. Without this, near-ties between a low-FER
        and a high-FER rung resolve toward the high-FER one -- measured 0.80x at +12 dB, 0.5 Hz,
        no fade (rung 0 at FER 0.38 chosen over rung v4-2 at 0.11), and x1.42 recovered by this
        charge (``sim``, 48 paired seeds). With it :meth:`goodput_bps` is no longer the
        "lower bound" its docstring claims for this protocol; this is the closer model, still
        with no Chase gain and still charging a lost burst only one extra turn.

        At ``fer`` 0 or 1 this equals :meth:`goodput_bps`, so a rung priced by its error-free
        floor rather than a curve is unaffected.

        **Not applied to the one-frame-per-key-down (crawl) rungs**, which are priced by
        :meth:`keydown_goodput_bps`. Half the argument holds there and is already charged: the
        only frame IS the end-of-turn frame, so its ``(1 - p)`` numerator is the handoff's loss,
        and the peer's silent turn and the retry are the measured :data:`KEYDOWN_LOSS_COST`
        (1.59 turns, fitted on whole sessions). The ACK half does not transfer as stated: a crawl
        key-down's acknowledgement rides the robust control route (rungs 5/6, or the short
        rung-19 frame while S2 is armed), not the data rung, so "the ACK flies at the same FER"
        is false there. Robust pricing is unchanged; charging its ACK would need that route's
        own FER and a measurement, which this gate did not make.
        """
        p = min(max(float(fer), 0.0), 1.0)
        return self.goodput_bps(info_bps, n_frames, p, k) * (1.0 - p) ** 2

    # --- single-frame key-downs (the crawl rungs 4/5/6) -------------------------
    # A crawl rung does not fit the burst structure above. Its acquisition preamble is its own
    # split-baud FSK preamble, seconds long and INSIDE each frame, not the 0.107 s OTALink one,
    # and the FSK acquirer locates exactly one frame per key-down. Priced through `cycle_s` at
    # its payload `info_bps` and 16 frames, rung 4 read 2.97x rung 5 where the emitted frames
    # give 1.85x (15.38 vs 5.13 bps payload; 14.604 vs 27.084 s per frame), which moves the
    # goodput crossover between them from FER 0.46 to 0.66. So the crawl rungs are priced from
    # the emitter-truth frame airtime (`OperatingPoint.frame_airtime_s`, asserted against
    # `RungLink.frame_airtime_s` in `arq/tests/test_rate_control.py`), with the same turn
    # convention `cycle_s` charges: the frame, a one-frame acknowledgement, two turnarounds.

    def keydown_cycle_s(self, frame_airtime_s: float, ack_airtime_s: float | None = None) -> float:
        """One turn on a one-frame-per-key-down waveform: frame + acknowledgement + 2 turnarounds.

        ``ack_airtime_s`` defaults to the frame itself, the convention :meth:`cycle_s` uses (the
        ACK is a full frame at the same rung). Frame airtimes here already include acquisition.
        """
        ack = float(frame_airtime_s) if ack_airtime_s is None else float(ack_airtime_s)
        return float(frame_airtime_s) + ack + 2 * self.turnaround_s

    def train_goodput_bps(self, turn_keydown_s: float, n_blocks: int, fer: float, k: int,
                          ack_airtime_s: float) -> float:
        """Expected delivered bps of a robust rung that keys a TRAIN of ``n_blocks`` blocks behind one preamble (the
        turn layer, `prd_turn_layer_2026-11-09.md` §3.9: "expected delivered payload per turn-second at the slot and N
        the session's own queue would take"; Mercury prices the round it asks for, `prior_art_rate_control_2026-11-25.md`
        A.4). Rate control revision 3 step 3 (`docs/bench_results/v9_r3_step3_2026-11-26.md`).

        One turn is the train's key-down plus the acknowledgement plus two turnarounds (:meth:`keydown_cycle_s`). Each
        block is delivered with ``1 - fer`` (selective repeat); a lost acknowledgement resends the whole train, charged
        as for a coherent turn. A LOST turn costs :data:`KEYDOWN_LOSS_COST` turns, as a one-frame key-down does, with the
        chance a turn delivers nothing taken as the block FER: at its floor a train loses its blocks together (the first
        build, without this charge, flew rung 8's 57 s trains 1.7 dB below its floor, 0.969x at static -5 dB,
        `train_price_2026-11-13.md`). At ``n_blocks`` 1 a rung keeps :meth:`keydown_goodput_bps`."""
        cycle = self.keydown_cycle_s(turn_keydown_s, ack_airtime_s)
        p = min(max(float(fer), 0.0), 1.0)
        return int(n_blocks) * int(k) * (1.0 - p) * (1.0 - p) / (cycle * (1.0 + (KEYDOWN_LOSS_COST - 1.0) * p))

    def keydown_goodput_bps(self, frame_airtime_s: float, fer: float, k: int,
                            ack_airtime_s: float | None = None) -> float:
        """Expected delivered bps on a one-frame-per-key-down waveform at a measured FER.

        The :meth:`goodput_bps` accounting (no Chase gain) with :meth:`keydown_cycle_s` as the
        turn, except that a LOST key-down is charged :data:`KEYDOWN_LOSS_COST` turns rather than
        one — see that constant. At ``fer`` 0 or 1 the two are identical, so a rung priced by its
        error-free floor rather than a curve (the FSK floor rungs) is unaffected.
        """
        cycle = self.keydown_cycle_s(frame_airtime_s, ack_airtime_s)
        p = min(max(float(fer), 0.0), 1.0)
        return (1.0 - p) * int(k) / (cycle * (1.0 + (KEYDOWN_LOSS_COST - 1.0) * p))
