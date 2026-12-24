"""The adaptive link: ladder rungs, rate agreement, and Chase combining in one place.

Sits between the PHY entry point (:mod:`arq.phy`) and the turn protocol
(:mod:`arq.turn`), and owns the three things a live station used to improvise:

1. **Which rung to transmit at.** Taken from the SNR the *peer* reported, not from our own
   measurement -- the peer measures the path our signal has to cross.
2. **Which rung to expect.** Symmetric: the peer picks its rate from the SNR *we* reported,
   so running the same deterministic rule on the value we sent predicts what is coming.
   **The receiver commands** (WS2.y; PACTOR CS4/CS5, VARA ACK2/ACK3): the report is the
   *effective* SNR, measured plus the receiver's own OLLA offset; the sender maps it with no
   offset of its own. One map, one wire number, so ``rx_rung == peer.tx_rung`` by construction.
   The receiver decodes at the last two rungs its reports commanded (the crossing burst).
3. **What to do with a failed reception.** Keep its channel LLRs and combine them with the
   retransmission (``fec.harq.ChaseCombiner``) instead of discarding them.

The rate agreement needs no new wire field because the frame format already specifies it:
``snr_q`` is documented as "the sender's measured SNR@4k for the *reverse* path ... **so
the peer adapts its TX rate**" (``arq/frame.py``). This class is that sentence, implemented.

**Determinism over hysteresis, deliberately.** Both ends run
:meth:`~arq.rate_control.RateController.select_stateless` rather than the stateful
controller. A stateful selector has hysteresis and so depends on each end's private
history; if the two histories diverge -- one lost burst is enough -- the receiver decodes at
the wrong rung and loses a whole key-down. A mispredicted rung is far more expensive than a
little flap, and the reported SNR is already smoothed by half-dB quantization and by being
measured across a whole burst. If flap shows up in the sim sweep, fix it with a smoothed
*report* (which both ends see) rather than with private state.
"""

from __future__ import annotations

from dataclasses import dataclass, replace


import numpy as np

from fec.bp_decoder import BPDecoder
from fec.harq import ChaseCombiner
from modem.doppler import DopplerTracker
from modem.split_baud import ROBUST_CRAWL_RUNGS

from .frame import (COMPACT_K, COMPACT_MAX_PAYLOAD, ConnectAddress, Frame, FrameType, VersionMismatch, compact_count_code, compact_count_full_code,
                    count_code,
                    dequantize_doppler, dequantize_snr, quantize_doppler)
from .dead_rungs import DeadRungs
from .known_frame import certain_known_bits, compact_known_bits
from .phy import RungLink, decoder_converged, resample_rational, session_rungs
from .rate_control import DEFAULT_LADDER, RateController
from .turn import DetectedAckRx
from modem.detected_ack import DESIGN_POINTS as _DACK_POINTS, DetectedAck, chips_for_floor

__all__ = ["AdaptiveLink", "ACQ_GATE_K_RECOMMENDED", "DeliveryFeed", "absorb_window",
           "feed_outer_loop"]


def _dq_doppler_or(doppler_q: int, fallback: float | None) -> float | None:
    """The Doppler operand a command is mapped with: the quantized measurement (`Frame.report_doppler_q`, v8's
    ``doppler_q``), or — when it says unknown — the operand both ends share, the negotiated one (`absorb_window`)."""
    got = dequantize_doppler(doppler_q)
    return got if got is not None else fallback

# The ROC-derived CFAR multiplier for the acquisition gate (prd_acquisition_gate.md §6).
# One name so the tests and the CI margin test cannot drift apart. Note: --acq-gate
# defaults to OFF (station_v0_03), so this constant is NOT the flown station default; it is
# the value the gate/feed tests use when a gate is asked for and no operator k is set.
#
# RECONCILED 2026-08-29 against the post-CFAR-fix ROC (results/acq_gate_roc.json, 400
# noise + 120 signal trials/leg): the −8 dB design-point window is [noise-max, signal-min]
# = [27.7, 33.1], binding at the 4 s leg — the deployed ~5 s idle window's own length; the
# 2/8/14 s legs are wider ([18.1..19.7, 33.1]). k = 30.0 is the binding leg's geometric
# mean: 1.08× above its AWGN noise max and 1.10× below the −8 dB signal minimum. Both
# margins are THIN and window-length-dependent — a window-length-aware k (or two-threshold
# gate) is the recorded design question (prd_acquisition_gate.md §10), not solved here.
# The superseded −6 dB rule recommended 38.3, which would gate genuine −8 dB bursts
# (signal min 33.1); the previous 25.0 sat below the re-measured 4 s noise max (27.7).
# Post-CFAR-fix impulsive noise reads median 1–8 / q99 ≈ 240, so ~1 % of static crashes
# still exceed any k in the window — bounded, no longer the ~100 % fail-open of the
# pre-fix statistic.
ACQ_GATE_K_RECOMMENDED = 30.0

# M7 (prd_turn_protocol.md): the close-critical control family rides the anchor. KEEPALIVE
# is deliberately absent — it is the steady-state ACK carrier, every other key-down of a
# transfer, and anchoring it costs ~13–18 % goodput at +12 dB / burst 16–8 / 3703 bps
# (M7 review B, sim-derived at that operating point); it joins the family only
# when the session marks a specific frame as recovery traffic (Frame.robust).
# NAK is not in the set: nothing sends one (selective repeat rides the SACK bitmap in `seq`), and its defensive
# anchor pin went with its only sender, the stop-and-wait `ArqSession`, on 2026-12-07 (BACKLOG T2).
_ANCHOR_TYPES = frozenset({FrameType.CONNECT, FrameType.CONNECT_ACK, FrameType.ACK,
                           FrameType.DISCONNECT})

# ---- Stage-4.5c: robust control routing (prd_robust_mode.md §3 Duty A, §7.3, §9-C option 1) - #
#
# When a session operates BELOW the coherent anchor's usable floor, control frames ride the
# ROBUST split-baud waveform instead of the coherent anchor — the un-inversion (control becomes
# the MOST robust thing on the wire; §1.1). This is the DEEP-PATH FALLBACK, not the default: a
# healthy session opens coherent and only routes control robustly when the coherent CONNECT has
# failed OR the reported/negotiated SNR is already below the coherent floor (§8.4 note 1).
#
# The establishment CONNECT/CONNECT_ACK carry the callsign/caps payload; the pin
# (results/control_frame_depth.json §7.3) showed the k144 CONNECT clears −17/−20 only on the
# rung-6 (b25 R3) waveform — its SIZE, not its shortness, is the limiter (M3b does not recur).
# Lean control (ACK/NAK/DISCONNECT/recovery KEEPALIVE) clears −17 on the faster rung-5 waveform,
# so it stays there down to −17 and only drops to rung-6 below that. The pin measured both rungs'
# pre-re-point geometries (rung 5 b50 R3, rung 6 b25 R3). Since rung 5's 2026-10-11 re-point
# (16-FSK R1 on the 1/T comb) its 96-bit block reads FER 0.04 at −17.0 and 0.095 at −18.0 dB@4k
# (crawl surface, ccir_moderate, own acquisition, 400 blocks), so the −17 threshold holds with
# ~1 dB of margin; rung 6 is P9's m8 R2 since 2026-10-02.
_ROBUST_CONNECT_RUNG = 6   # CONNECT/CONNECT_ACK — the only routing the pin found clearing −17/−20
_ROBUST_LEAN_RUNG = 5      # ACK/NAK/DISCONNECT/recovery KEEPALIVE — clears −17 (FER 0.04)
_ROBUST_LEAN_DEEP_RUNG = 6  # lean control below −17

# Fixed on-wire block sizes for robust CONTROL frames. Fixed (not per-frame) so BOTH ends build
# the identical SplitBaudLink and the RECEIVER can decode a control burst without first knowing
# the peer's callsign length: the frame's own length field + CRC bound the real content inside a
# zero-padded block (arq/frame.py to_bits/from_bits). Sized to the LARGEST v4 frame of each class:
#   * CONNECT/CONNECT_ACK: 72-bit header + up to 18 B payload (3 timing + 1 cap + 1 operand +
#     1 len + 12 callsign, TurnSession._connect_payload) + 16-bit CRC = 232 bits. Measured 8/8
#     bit-exact at −17 AND −20 dB@4k on rung-6 (b25 R3) through the real HF channel.
#   * lean control: 72-bit header + 0 B payload + 16-bit CRC = 88 bits, rounded up to the crawl
#     DATA block 96 (the pin's k96 control column clears −17 on rung-5, −20 on rung-6). 8/8
#     bit-exact at −17 on rung-5 and at −20 on rung-6.
# FLAG (reviewer): the v4 232-bit CONNECT is LARGER than the pin's k144, so its deep-CONNECT
# airtime is ~95 s (rung-6 b25), above MAX_ROBUST_FRAME_AIRTIME_S = 64 (which was sized to the
# pin's ~63 s k144). The cap is a rung-SELECTION cap for climbable DATA rungs, not a hard bound
# on the one-time deep CONNECT, so establishment is not blocked; but the 64→~95 s tension is real
# and revisitable (§4.2/§11 Q6). See the build report.
_ROBUST_CONNECT_BITS = 232
_ROBUST_LEAN_BITS = 96
_ROBUST_CONNECT_TYPES = frozenset({FrameType.CONNECT, FrameType.CONNECT_ACK})


def _robust_ctl_class_matches(ftype: FrameType, block: int, short_form: bool = False) -> bool:
    """Could a conforming sender have keyed a ``ftype`` frame on a ``block``-bit robust control
    link? CONNECT/CONNECT_ACK ride the 232-bit block, or the 96-bit one in the short robust form (4b, which only its
    own parser returns, ``short_form``); everything else only a 96-bit one
    (:meth:`AdaptiveLink._robust_control_target`), so any other pairing is a CRC collision."""
    if short_form:
        return ftype in _ROBUST_CONNECT_TYPES and int(block) == _SHORT_CONTROL_BITS
    return (ftype in _ROBUST_CONNECT_TYPES) == (int(block) == _ROBUST_CONNECT_BITS)

# ---- A7 (a): short control during a fade, in the data's own block family ------------------- #
#
# While C1 S2 has armed a fade fallback (and no robust-session route already carries control),
# lean control rides rung 7's geometry at the 96-bit lean block with an L48 preamble: a 4.16 s
# key-down against the anchor's 1.99 s and a full rung-19 frame's 25.56 s. Measured through the
# station chain it holds rung 7's -11.0 dB floor and beats the full frame below it (13/24
# against 3/24 at -14 dB, p = 0.005); in protosim it carries -13 dB fades DURING the fade (14/16
# against 0/16 shipped). Owner gate 2026-09-26, `docs/reference/prd_short_payload_frame.md`
# step 3 (a). Below about -14 dB nothing is heard on any short frame; what belongs there is
# part (b), still open. See `_short_control_tx` for why the trigger is "armed", not "in family".
#
# No wire change: the frame is the v4 lean frame in the same 96-bit block the robust path already
# uses, and `rate_idx` is stamped 19. The geometry is a fixed constant so both ends build the
# identical link, exactly like `_ROBUST_LEAN_BITS`.
_SHORT_CONTROL_RUNG = 7

# ---- H-ctl: tiered robust control (owner GO 2026-10-17; prd_hctl_tiered_control_2026-10-17.md) - #
#
# The incumbents start robust, not deepest (Mercury opens on DATAC15, PACTOR at SL1) and repeat a
# short connect request rather than lengthening it (ARDOP). A robust CONNECT (the v5 protocol since
# W-v5 B4) is a ladder of attempts, shortest first: the 232-bit block on rung 7's geometry with the short
# control preamble (6.5 s), then on rung 5 (30.0 s), then rung 6's (84.1 s), the only one that
# clears -20 dB. The responder answers on the geometry it heard, and each attempt waits for its own
# reply (`cold_start_airtime_s`). Lean control rides the short frame when the peer reports a path at
# or above `_SHORT_LEAN_ABOVE_DB`, rung 5's waveform to -17 and rung 6's below, as before.
_CONNECT_TIERS = ((7, 232), (5, 232), (6, 232))
#: Each rung's sample rate once a link in this process has built it (`AdaptiveLink.rung_fs`).
_RUNG_FS: dict[int, float] = {}
_SHORT_LEAN_ABOVE_DB = -11.0

#: Decode speed (2026-09-29): stop decoding slots past the burst's announced ``burst_len``, decision-identical. False
#: decodes every slot, the reference `arq/tests/test_burst_len_stop.py` compares decisions against.
_BURST_LEN_STOP = True

_SHORT_CONTROL_BITS = 96
_SHORT_CONTROL_PREAMBLE = 48

# C1, the anchor pin (owner gate 13 of 2026-09-28): while S2 has armed a fade fallback -- by this
# end's own silence or by mirroring the peer's robust rung -- an all-control burst that reaches
# the ladder path (`transmit_rung`) rides the FALLBACK rung instead of the anchor, never deeper
# than this rung's declared floor. M7's rule ("signalling must survive when payload cannot") was
# earned when the anchor was the most robust rung; six robust rungs now sit beneath it, and at
# -13 dB the anchor's FER is 1.000. The cap is a BLOCK-FAMILY rule, swept rather than picked:
# k=972 caps (19/20/21) carry the deep fades and k=96 caps (16/17/18) stop the link recovering,
# while rungs 4 and 7 declare the same floor (`c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`).
# Lean control is already the short rung-19 frame while a fallback is armed (A7 (a)), which sits
# at this cap by construction, so in the shipped tree this is bit-identical in every protosim
# cell measured; see `_control_rung` for what it does add. ``None`` restores the anchor pin.
_CONTROL_FALLBACK_CAP_RUNG = 7

#: `AdaptiveLink(known_bits=)` tiers (see the constructor). "off" is the link's own default;
#: the deployable (`station_v0_03.py --known-bits`) defaults to "crawl" since owner gate 15.
_KNOWN_BITS_TIERS = ("off", "crawl", "structural", "session")

#: Owner gate 15 of 2026-09-28: the "crawl" tier claims the `structural` bits on these rungs'
#: 96-bit blocks only -- the crawl data block and the lean control block, which share the block
#: and the code the evidence was measured on (real-HF: rung 4 won 9 frames / lost 0, 0 false
#: accepts, `known_bits_real_captures_2026-09-28.md`; passband-sim: 0 lost on 16/17/18). Not the
#: 972-bit mid rungs (the placement finding, `known_bits_2026-09-23.md`), not the short rung-7
#: control frame, and not the 232-bit robust CONNECT block (robust establishment).
_CRAWL_KNOWN_BITS_RUNGS = (4, 5, 6)
_CRAWL_KNOWN_BITS_K = 96


def robust_ctl_preamble(rung: int, message_len: int) -> int | None:
    """The preamble override a robust CONTROL link at ``(rung, message_len)`` is built with.

    One function, read by both the real link and `arq.protosim`'s model of it, so the airtime the
    simulator charges for a short control frame cannot drift from what the radio keys -- the
    `CostModel` failure mode, where two codebases described one system with no test between them.
    ``None`` = the rung's own preamble (every routing that predates A7 (a))."""
    if (int(rung), int(message_len)) == (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS):
        return _SHORT_CONTROL_PREAMBLE
    if (int(rung), int(message_len)) == (_SHORT_CONTROL_RUNG, _ROBUST_CONNECT_BITS):
        return _SHORT_CONTROL_PREAMBLE      # H-ctl's first CONNECT attempt: the short geometry
    return None

# The SNR@4k below which the coherent anchor (rung 3, BPSK r1/2) can no longer be relied on to
# carry control — the trigger boundary for robust establishment (prd_robust_mode.md §1.2: the
# deepest live coherent rung is ≈−5 dB@4k single-look). At or above this a session's control
# stays coherent (M7 unchanged, the +12 dB path is not regressed); below it, and with
# robust_control negotiated, control routes onto the robust waveform.
COHERENT_CONTROL_FLOOR_DB = -5.0
#: Below this, lean control drops from rung 5 to rung 6 (`AdaptiveLink._below_coherent_floor_deep`).
_DEEP_LEAN_BELOW_DB = -17.0

#: H-ctl's control tiers (`docs/reference/prd_hctl_2026-10-19.md`), as the receiver commands them (frame v9, one decider
#: per direction, owner 2026-11-27): the coherent anchor, the short frame, rung 5's lean frame, rung 6's.
TIER_COHERENT, TIER_SHORT, TIER_LEAN, TIER_DEEP = 0, 1, 2, 3

#: H-ctl's coherent line: control stays on the coherent anchor only at or above the anchor's own floor on a fading path,
#: rung 3's ``snr_floor_db`` (+1.0 dB@4k, FER 0.11 on `moderate`'s measured row; the row reads 0.34 from -2 dB down and
#: protosim's anchor is a cliff there). Mercury puts its control line at the control waveform's own threshold and
#: returns 1.5 dB above it (`prior_art_rate_control_2026-11-25.md` A.4: down below -7.5, back at -6.0). The line was
#: :data:`COHERENT_CONTROL_FLOOR_DB` (-5, the anchor's AWGN single-look floor) until 2026-11-28: with the report's stale
#: corrections reset at a family crossing, a static -4 dB session's receiver commanded the coherent tier on a true
#: -4.4 dB reading, its KEEPALIVEs flew the anchor and none was heard (`docs/bench_results/rc_alpha_2026-11-28.md`).
CONTROL_COHERENT_LINE_DB = 1.0
#: Mercury's return margin: a direction whose control was commanded robust returns to the coherent tier only this far
#: above :data:`CONTROL_COHERENT_LINE_DB`. The commander alone holds the state, so nothing needs predicting.
CONTROL_TIER_HYSTERESIS_DB = 1.5
#: 4b's strong-path improvement (owner 2026-11-28, "win back the strong path"): a callee that measured a robust call at
#: or above this answers on the coherent anchor (2.0 s) instead of the call's own geometry (rung 7's 6.5 s). The coherent
#: control line plus Mercury's 5 dB start margin, which also covers C-ref's measured robust over-read of coherent (4.2 dB,
#: s176). An improvement over the copy (Mercury answers on the call's waveform), kept only if it beats it
#: (`connect_4b_2026-11-28.md`).
ANSWER_COHERENT_ABOVE_DB = CONTROL_COHERENT_LINE_DB + 5.0
#: C-ref, connection setup's baseline item 4 (`prd_connection_setup_2026-11-25.md` §2): a session's first command, when it
#: comes from a robust-family decode (the robust call) and would command a coherent rung, prices the rung at the
#: measurement minus this margin and commands one frame (Mercury's start: SNR - 5 dB, a one-frame probe). The robust read
#: over-rates the coherent path (4.2 dB at s176, where a burst was lost; +12.6 against +6.3...+8.7 at s203). A robust
#: rung priced on a robust read is the same family and takes no margin, so a weak call keeps its rung.
START_MARGIN_DB = 5.0
#: The first cross-family command's burst, bounded by airtime (research arms 2026-11-28 night,
#: `connect_4b_2026-11-28.md`): ``None`` is Mercury's one frame; a number caps the burst at that many seconds of frames
#: (at least one); 0 is no probe (the full turn). Mercury's frames are 1-5 s; ours run 0.9-30 s, so one frame is a
#: different price on every rung.
START_PROBE_S: float | None = None


def control_tier(snr_db: float | None, robust_before: bool = False) -> int | None:
    """H-ctl's rule on a measurement of the path the peer's control crosses: the tier its control flies.

    The sender read it off the receiver's report until frame v9's step back (`docs/bench_results/v9_r3_step1_2026-11-26.md`,
    2026-11-27); the receiver now applies it to the value it reports and commands the result, so one end decides a
    direction's data rung and its control tier from one measurement. Below :data:`CONTROL_COHERENT_LINE_DB` control
    routes robustly (``robust_before``: the last commanded tier was robust, so the line is
    :data:`CONTROL_TIER_HYSTERESIS_DB` higher), at or above ``_SHORT_LEAN_ABOVE_DB`` it is the short frame, below
    ``_DEEP_LEAN_BELOW_DB`` rung 6. ``None`` (no measurement) is no tier: the sender then acts as on an unknown
    report."""
    if snr_db is None or not np.isfinite(snr_db):
        return None
    snr = float(snr_db)
    if snr >= CONTROL_COHERENT_LINE_DB + (CONTROL_TIER_HYSTERESIS_DB if robust_before else 0.0):
        return TIER_COHERENT
    if snr >= _SHORT_LEAN_ABOVE_DB:
        return TIER_SHORT
    if snr >= _DEEP_LEAN_BELOW_DB:
        return TIER_LEAN
    return TIER_DEEP

# EMA weight on the SNR a CRAWL window reports (owner gate 2026-09-18, step 4). The value SELECTION
# reads is smoothed while the drop-to-safety path stays raw — here the silence steps and the OLLA offset are added to the smoothed value
# afterwards, so a dead rung still backs off one `olla_step_db` per silent window at full speed.
# Why it is needed on the crawl rungs and not the coherent ones: a crawl report is one measurement
# per turn (14.6-45.8 s of airtime), the in-burst estimator's per-window spread on a fading path is
# 1.0-1.2 dB (sim, ccir_moderate), and the 16/17 goodput crossover is a step in rung airtime of
# 1.85x. Unsmoothed, 40-75 % of the reports at a true -14.5 dB@4k landed above the crossover and
# commanded rung 4, whose measured FER there is 0.39 against a measured break-even of 0.30.
CRAWL_REPORT_SMOOTHING = 0.5


#: BACKLOG 2aa option A (owner gate 2026-12-04, `docs/reference/prd_dack_sizing_2026-12-03.md`): at the natural drive the
#: robust family keys 6.63 dB above the coherent anchor and the detected ACK (mean keyed power 0.1017 against 0.0221 at the
#: card's 48 kHz, `test_keyed_reference_powers_match_the_modulator`), so a detected ACK answering on a robust route arrives
#: 6.63 dB below the robust frame it replaces. Sized from the route's floor alone it ran outside its design point on every
#: robust route (RF-bench s366: 0 of 7 heard at -17 to -19 dB, `dack_drive_gap_2026-12-03.md`).
DACK_ROBUST_GAP_DB = 6.63
#: BACKLOG 2ag A1 (owner 2026-12-13, `prd_family_gap_teardown_2026-12-12.md` §3): a command priced on a robust-family
#: reading that names a coherent rung or the coherent control tier crosses families, and the station keys them at
#: different powers. Where the peer's CONNECT bit 3 says its coherent family is calibrated, the crossing is priced at the
#: reading minus the keyed gap at the natural drive; a real rig's ALC narrows it (the bench's +4.2 / -1.3 dB, `RF-bench`
#: December logs), never widens it. Where the bit is clear (limp mode) the gap is unknown (+1 to +11 dB on the bench,
#: 20.2 dB at the card, FG5 2026-12-13), so control stays robust and a coherent data rung is a one-frame probe.
#: Variant K (FG2 fired at 6.63, 2026-12-13, every loss traced to the first command's margin moving off C-ref's 5 dB):
#: the calibrated crossing is priced at C-ref's margin, which FG5's calibrated gap (+4.6 to +5.6 dB, `RF-bench`) fits.
#: Variant L (FG3 fired on K, 2026-12-13: WGN -2 dB on the IC-7300 class 0.797x, a calibrated crossing priced 5 dB down
#: picked rung 10 where `main`'s raw read picked rung 3, which delivered 9 of 9): a calibrated peer's crossing is priced
#: as `main` prices it (C-ref's first command only); every crossing is priced at the offset for a limp peer alone.
FAMILY_CROSSING_OFFSET_DB = START_MARGIN_DB


def dack_chips_for_route(rung: int) -> int | None:
    """The detected ACK length for a reply routed on ``rung``, or None where no design length covers it (option A).

    A coherent route keeps today's rule (`chips_for_floor` of its floor: the ACK keys at the anchor's power). A robust
    route sizes for the arrival the ACK actually has, the floor less `DACK_ROBUST_GAP_DB`; where that is below the
    longest design point (-20 dB@4k, 24576 chips) no length reaches, and the reply flies as the coded robust control frame
    (Mercury's rule: answer with the frame where the short form cannot be heard). Both ends compute this, so the
    listener's expected shapes and the sender's keying agree: rungs 5, 6 and 14 answer with the frame; 4 and 7 key
    24576 chips, 9 8192, 8 4096 (were 8192, 24576/24576/8192, 8192, 4096, 1024)."""
    op = DEFAULT_LADDER[int(rung)]
    if op.mode != "robust":
        return chips_for_floor(op.snr_floor_db)
    need = float(op.snr_floor_db) - DACK_ROBUST_GAP_DB
    if need < _DACK_POINTS[-1][0] - 1e-9:
        return None
    return chips_for_floor(need)


class DackPhy:
    """The detected ACK's air interface on real audio (``modem.detected_ack``; PRD 2026-09-29).

    Keys the code as coherent-family audio at the anchor (48 kHz, 1500 Hz carrier -- the robust
    rungs' 4 kHz cannot carry a 2000 chip/s passband), with the anchor's keying bracket, at a
    LENGTH sized for the floor of the rung the control would otherwise have flown. The listener
    does not predict that length: it tries every design length, shortest first, each at a share
    of the false-alarm budget, over the first :attr:`search_s` of the window. 3.0 s, not the
    1.5 s first set from the bench's reply-ENERGY onset (99% within 1.35 s,
    ``reply_arrival_2026-09-29.md``): a detected ACK adds the 0.3 s lead silence and the FTX-1F at
    12 taps replies late, and on the bench 2 of 14 ACKs started at 1.53 s and were missed (each
    costing an 8-frame resend) while a 3 s search finds them at statistic 212 vs threshold 26.5.
    Widening costs +0.1 dB of threshold. A reply later than that is missed and costs a resend. :mod:`arq.protosim` swaps this
    object for a token stand-in; the link's decisions around it stay inherited.
    """

    KEY_FS = 48000.0
    LEAD_S, TAIL_S = RungLink.LEAD_SILENCE_S, RungLink.TAIL_SILENCE_S
    #: H-dack20 (owner GO 2026-10-19, behind a flag, default off; the station's
    #: ``--reply-sized-search``): size the search from the measured reply time instead of the fixed
    #: :attr:`search_s`. At depth the peer's reply starts 3.2 s into the window once H-ceil decodes
    #: at the commanded rung's end (`crawl_expected_end_2026-10-18.md`), past the 3 s search; a
    #: whole-span search hears it but costs 12x the detector CPU (`dack_trace_2026-10-18.md`). The
    #: baseline copied is the incumbents' measured round trip (ARDOP and VARA time their ACK
    #: windows from it; RFC 6298's SRTT + 4 RTTVAR with a doubling backoff, as `TurnSession` sizes
    #: its listen ceiling): the window is ``max(search_s, srtt + 4 rttvar)``, doubled per window
    #: that heard nothing while armed, capped at :attr:`REPLY_SIZED_CAP_S`.
    #: Default on since the owner's GO of 2026-10-21; the station's ``--no-reply-sized-search`` turns it off.
    reply_sized_search = True
    REPLY_SIZED_CAP_S = 12.0

    def __init__(self, search_s: float = 3.0, pfa: float = 1e-3):
        self.search_s = float(search_s)
        self.pfa = float(pfa)
        self._acks: dict[int, DetectedAck] = {}
        self._srtt: float | None = None
        self._rttvar = 0.0
        self._backoff = 1.0
        self.last_lag_s: float | None = None
        self._detect_cache: tuple | None = None
        self._detect_resume: dict | None = None

    @property
    def window_s(self) -> float:
        """The search width this window: the fixed one unless :attr:`reply_sized_search`."""
        if not self.reply_sized_search:
            return self.search_s
        base = self.search_s if self._srtt is None \
            else max(self.search_s, self._srtt + 4.0 * self._rttvar)
        return min(float(self.REPLY_SIZED_CAP_S), base * self._backoff)

    def observe_reply(self, start_s: float | None) -> None:
        """One reply's start, seconds into the span the listener searched (a coded reply's
        ``AdaptiveLink.last_reply_at_s`` or a detection's lag): RFC 6298's update, backoff cleared."""
        if start_s is None or not np.isfinite(start_s) or start_s < 0.0:
            return
        x = float(start_s)
        if self._srtt is None:
            self._srtt, self._rttvar = x, x / 2.0
        else:
            self._rttvar = 0.75 * self._rttvar + 0.25 * abs(self._srtt - x)
            self._srtt = 0.875 * self._srtt + 0.125 * x
        self._backoff = 1.0

    def observe_miss(self) -> None:
        """An armed window heard nothing: double the window, up to the cap (RFC 6298 5.5)."""
        if self.search_s > 0.0:
            self._backoff = min(self._backoff * 2.0, float(self.REPLY_SIZED_CAP_S) / self.search_s)

    def _resume_state(self, x: np.ndarray, w: float) -> dict:
        """The incremental search's state for this audio: kept while ``x`` extends the audio the last call searched
        (the same width and the same leading samples, checked on a sparse fingerprint and the last 64 samples of the
        earlier length), reset otherwise (a new window, a span that starts elsewhere, a shorter span)."""
        st = getattr(self, "_detect_resume", None)   # a link pickled before 2026-11-25 has none
        n = int(x.size)
        if st is not None and st["w"] == round(float(w), 6) and n >= st["n"] > 0:
            m = st["n"]
            if (hash(np.ascontiguousarray(x[:m:509]).tobytes()) == st["fp"]
                    and np.array_equal(x[max(0, m - 64):m], st["tail"])):
                st.update(n=n, fp=hash(np.ascontiguousarray(x[:n:509]).tobytes()), tail=x[max(0, n - 64):n].copy())
                return st["per"]
        self._detect_resume = dict(w=round(float(w), 6), n=n, fp=hash(np.ascontiguousarray(x[:n:509]).tobytes()),
                                   tail=x[max(0, n - 64):n].copy(), per={})
        return self._detect_resume["per"]

    def ack(self, chips: int) -> DetectedAck:
        got = self._acks.get(int(chips))
        if got is None:
            got = self._acks[int(chips)] = DetectedAck(int(chips))
        return got

    def transmit(self, link: "AdaptiveLink", code: int, chips: int, route_rung: int):
        a = self.ack(chips).audio(int(code))
        fs = self.KEY_FS
        audio = np.concatenate([np.zeros(int(round(self.LEAD_S * fs))), a,
                                np.zeros(int(round(self.TAIL_S * fs)))])
        return audio, link.anchor

    def detect(self, link: "AdaptiveLink", audio, fs: float) -> int | None:
        x = np.asarray(audio, dtype=float)
        if x.size == 0:
            # No audio holds no code. A span `pre_receive` trimmed to nothing (all of it the peer's CW ID) reached the
            # carrier de-rotation below, and `hilbert` on zero samples raised and killed the station (defect fixed
            # 2026-11-27, stack-sim: the -13 dB fade on `moderate`, seed 2, the initiator dead at ~826 s).
            return None
        # The incremental search (defect fixed 2026-11-25, `modem.detected_ack.DetectedAck.detect`'s ``resume``) holds
        # only where a longer audio's leading samples are exactly the shorter one's: no resampling and no carrier-offset
        # rotation (both read the whole buffer). Elsewhere every call searches afresh, as before.
        prefix_exact = abs(float(fs) - self.KEY_FS) <= 1e-6
        if abs(float(fs) - self.KEY_FS) > 1e-6:
            x = resample_rational(x, float(fs), self.KEY_FS)
        # The peer's carrier offset out first (defect fixed 2026-11-21). The detector correlates 32 ms segments, so past
        # ~20 Hz it hears nothing (`sim`: 256 chips 20/20 at 18 Hz, 0/20 at 24 Hz); on 6 m the bench rigs sit 23-24 Hz
        # apart and 0 of 8 codes were heard, each miss a re-sent burst and ~33 s (`RF-bench`, BACKLOG 2q). The code rides
        # the coherent family's 1500 Hz carrier, so the offset the last coherent decode measured is this one too; no
        # measurement yet leaves the window as it arrived, and no extra candidates are searched (the false-alarm bound
        # is unchanged).
        cfo = getattr(link, "last_cfo_hz", None)
        if cfo is not None and np.isfinite(cfo) and cfo != 0.0:
            from scipy.signal import hilbert
            x = np.real(hilbert(x) * np.exp(-2j * np.pi * float(cfo) * np.arange(x.size) / self.KEY_FS))
            prefix_exact = False
        lengths = [c for _, c in _DACK_POINTS]
        w = self.window_s
        resume = self._resume_state(x, w) if prefix_exact else None
        # Once per window's audio, not once per call (S-span, defect fixed 2026-10-20): the streaming
        # loop calls `receive` several times per deep window and each miss re-ran this search over the
        # same leading samples, 1.0 s a miss at the 3 s width and 4.2 s at 12 s (M2 Max); on the bench
        # that stalled the loop 27 s and overflowed its arena (`s_span_capture_2026-10-20.md`). The
        # search reads only x[:need], so the width, the samples read and a fingerprint of them fix the
        # result exactly; a longer later span reads more samples and is searched afresh.
        need = min(x.size, max(int(round((w + self.ack(c).n_chips / self.ack(c).pb.symbol_rate + 0.3)
                                         * self.KEY_FS)) for c in lengths))
        key = (round(float(w), 6), int(need), hash(np.ascontiguousarray(x[:need:509]).tobytes()))
        if self._detect_cache is not None and self._detect_cache[0] == key:
            self.last_lag_s = self._detect_cache[2]
            self.last_code_s = self._detect_cache[3]
            return self._detect_cache[1]
        self.last_lag_s = None
        self.last_code_s = None
        best = None
        # Every length that clears, not the first (defect fixed 2026-10-19): on a strong longer
        # ACK a shorter length's statistic rides just over its own threshold on the WRONG code
        # (an 8192-chip code 0 near +40 dB@4k: 1024 chips 54.9 vs 51.6 -> code 3, 4096 chips
        # 132.7 vs 122.7 -> code 5, the true length 8192 vs 206; `sim`), and shortest-first
        # returned it. The true length clears by tens of times, so the largest stat/threshold
        # ratio picks it. A miss already tried every length; a hit now costs the same as a miss.
        best_ack = None
        for chips in lengths:
            ack = self.ack(chips)
            span = int(round((w + ack.n_chips / ack.pb.symbol_rate + 0.3) * self.KEY_FS))
            d = ack.detect(x[:span], w, pfa=self.pfa / len(lengths),
                           resume=None if resume is None else resume.setdefault(int(chips), {}))
            if d.code is not None and (best is None
                                       or d.stat / d.threshold > best.stat / best.threshold):
                best, best_ack = d, ack
        if best is None:
            self._detect_cache = (key, None, None, None)
            return None
        self.last_lag_s = float(best.lag_s)
        # How long the detected code lasts from its start (its chips, then the key-down's tail): where the band must
        # fall back for the detection to stand (`StreamingReceiver._dack_inside_a_keydown`, defect 2026-11-26).
        self.last_code_s = float(best_ack.airtime_s) + float(self.TAIL_S)
        self._detect_cache = (key, int(best.code), self.last_lag_s, self.last_code_s)
        return int(best.code)


class AdaptiveLink:
    @property
    def last_reply_at_s(self) -> float | None:
        """Seconds into the audio handed to :meth:`receive` at which the decoded reply's preamble starts, or ``None``.

        In the CALLER's coordinates: when :attr:`pre_receive` trimmed a leading peer CW ID from the window, the decode
        ran on the trimmed audio, and its positions are shifted back by the trim here. Without that, a robust frame's
        end (`StreamingReceiver._decoded_burst_end_elapsed`) fell one ID early and the station replied into the
        frame's tail (stack-sim 2026-11-14, a 6.25 s collision behind a 5.8 s ID)."""
        raw = self.__dict__.get("_last_reply_at_raw")
        return None if raw is None else raw + float(self.__dict__.get("_pre_receive_trim_s", 0.0))

    @last_reply_at_s.setter
    def last_reply_at_s(self, value: float | None) -> None:
        self._last_reply_at_raw = value

    """Rate-adaptive transmit/receive over the ladder, with Chase combining.

    Parameters
    ----------
    frac_spaced:
        Fractionally-spaced (T/2) receive. Receiver-only, so one end may enable it alone.
    chase:
        Keep failed receptions and combine them with the retransmission.
    adaptive:
        When ``False`` the link stays on the anchor rung for the whole session -- the
        pinned-rate behaviour the v0.01/v0.02 stations had, kept as a field fallback.
    rungs:
        Override the session ladder (most robust first). Defaults to
        :func:`arq.phy.session_rungs`.
    pricing:
        What the rate controller's goodput numerator counts — ``"block"`` (the shipped
        default: PHY block bits) or ``"payload"`` (delivered payload bits after the frame
        header and CRC). Threaded to :attr:`RateController.pricing`; see the note there.
        DEFAULT-OFF: no station passes it, so every session, sim and published figure is
        untouched. Both ends select independently, so one end may price differently.
    """

    #: R-anchor: cap the anchor pass at this many slots in control and idle windows (:meth:`receive`); ``None``
    #: decodes every slot. Default 2 (one control burst) since its protosim leg held, 2026-10-21 (owner C1:
    #: `r_anchor_c1_default_2026-10-21.md`); the station's ``--anchor-slot-cap 0`` turns it off.
    anchor_slot_cap: int | None = 2

    def __init__(self, *, frac_spaced: bool = False, chase: bool = True,
                 adaptive: bool = True, rungs: list[int] | None = None,
                 acq_gate_k: float | None = None, acq_gate_audit_n: int = 0,
                 robust_control: bool = False,
                 whiten: bool = False, n_taps: int | None = None,
                 chase_evict: str = "all",
                 tap_lead_max: int | None = None, tap_lead_fallback: bool = False,
                 pricing: str = "block", known_bits: str = "off",
                 require_converged: bool = True, whiten_fallback: bool = False,
                 whiten_fallback_trigger: str = "none", ceiling_upshift_db: float = 5.0,
                 robust_dd_retry: bool = True):
        # How much Chase memory an outgoing acknowledgement destroys
        # (`prd_chase_ack_clear_2026-09-22.md`, option B). RECEIVER-ONLY, no wire change, and
        # **"all" is the shipped behaviour** so this changes nothing unless asked.
        #
        #   "all"      clear EVERY accumulator when the outgoing `(ack_seq, seq)` moves. Sound
        #              cross-sum prevention, and measured to discard 26-90% of repeats that
        #              were ALREADY bit-identical.
        #   "covered"  when `ack_seq` ADVANCES by d, drop only the accumulators the advance
        #              covers (slot < d) and re-index the survivors down by d -- the peer
        #              re-cuts its burst from our frontier, so the codeword that sat at slot s
        #              reappears at slot s-d. A bitmap-only move still clears everything,
        #              because a SACK change can reorder the burst without moving the frontier.
        #   "none"     never clear on the acknowledgement signature; rely on the guards that
        #              remain (`_drop_foreign_combiners`, `_drop_unoffered_slots`) and on the
        #              CRC, which is what already makes a bad combine a retransmit rather than
        #              a corruption.
        #
        # **The hazard "covered" carries, which the PRD does not name.** Re-indexing assumes
        # the peer HEARD our acknowledgement. If it did not, it repeats the burst from the OLD
        # frontier and slot s still holds the old codeword, so a re-indexed accumulator
        # cross-sums. That is CRC-guarded (a bad combine fails and retransmits) but it is a
        # throughput cost, not free -- which is exactly why all three modes are measured
        # against each other rather than one being assumed correct.
        if chase_evict not in ("all", "covered", "none"):
            raise ValueError(f"chase_evict must be all|covered|none, got {chase_evict!r}")
        self.chase_evict = chase_evict
        self.rungs = list(rungs) if rungs else session_rungs()
        if not self.rungs:
            raise ValueError("no rung is usable for a live session")
        self.anchor = self.rungs[0]          # most robust; where a session opens
        # A pre-decode filter, ``(audio, fs) -> audio``, applied to every window ``receive``
        # decodes; ``None`` (the default) leaves every caller byte-identical. The deployable
        # sets it to `radio.station_id.excise_cw_tone` (A8): its peer keys a CW station ID in
        # front of a burst, and a keyed tone in the decode span defeats coherent acquisition.
        self.pre_receive = None
        # The short-control arming fix (`prd_short_control_arming_2026-09-29.md`), ON by default
        # since the owner gate of 2026-09-30: try the short control frame LAST when nothing decoded,
        # keep a rescued short frame out of the S2 mirror, and release the mirror on our own fresh
        # rx SNR. Always the three together -- (1) alone ratchets both ends onto rung 7. Evidence:
        # `sim` 64W/1L, 0 violations; `RF-bench` robust set 2/2 directions against 1/2 (one run each,
        # `weak_path_controlled_2026-09-30.md`). False on all three restores the previous behaviour.
        self.short_control_last = True
        self.short_control_last_rescues = 0
        self.short_control_last_no_mirror = True
        self.mirror_release_on_rx_snr = True
        # The release, inside the robust family too (defect fix 2026-10-12, `mirror_lock_2026-10-12.md`):
        # the mirror also drops when our fresh rx SNR selects a robust rung SHALLOWER than the one
        # mirrored. Without it a fade walk that went one rung too deep locks both ends there: at a
        # static -8 dB both sat on rung 5 (one payload byte per frame) for 6600 s measuring -8.5 dB,
        # which selects rung 7. False restores the coherent-only release. Its margin is on the
        # measurement, not the floor (refined 2026-10-13, `mirror_release_refined_2026-10-13.md`).
        self.mirror_release_within_robust = True
        # Where that release lands (defect fix 2026-10-16, `s2r8_strand_2026-10-16.md`): on the
        # shallower robust rung our own measurement selected, not on nothing. Released to nothing,
        # `tx_rung` fell back to the PEER's report, which in a fade that began coherent is stale (the
        # deaf peer decays it 0.5 dB a window): both ends returned to coherent rungs at -6 dB and the
        # session stranded. Default on 2026-10-16 after its falsifier passed (the -6 dB fade 32/32 against
        # 31/32, every other scenario 1.000x, 0 violations). False restores the 2026-10-13 behaviour.
        self.mirror_release_to_measured = True
        # Robust-CONNECT scan while the session's CONNECT_ACK is unconfirmed. Off 2026-09-29 (it failed its
        # kill when a re-CONNECT was a ~111 s rung-18 frame, s0-ba2r 0.92x). ON 2026-10-25, a defect fix:
        # deep re-fly 5 (`RF-bench`) stranded a session whose CONNECT_ACK died on the weak leg; under H-ctl's
        # tiers it passes (`scripts/run_unconfirmed_connect.py`, 32 seeds: asymmetric arms 90 -> 160 of
        # 160 complete, every median 0.53-1.00x, matrix identical, 0 violations).
        self.robust_connect_while_unconfirmed = True
        self.unconfirmed_connect_rescues = 0
        self._connect_unconfirmed = False
        self._rescued_short = False
        # Detected ACK (PRD 2026-09-29, behind CAP_DETECTED_ACK). `detected_ack_armed_fn` is set
        # by whoever pairs this link with a session (the station, `build_stations`): it answers
        # "is the capability agreed and a burst of ours in flight?", so every receive loop arms
        # the detector without each one having to remember to.
        self.dack_phy = DackPhy()
        self.detected_ack_armed_fn = None
        #: Who this station is and whom it called (`arq.frame.ConnectAddress`), read at parse time: the short robust
        #: CONNECT's CRC is seeded by the addresses (4b). Wired by `arq.stack.build_stack`; ``None`` parses none.
        self.connect_address_fn = None
        self.detected_ack_txs = 0
        self.detected_ack_rxs = 0
        self.frac_spaced = bool(frac_spaced)
        # Equalizer span override for the coherent rungs, receiver-only and `None` by default
        # (= each rung's shipped `turbo_config.n_taps`, so this changes no behaviour unless
        # asked). Threaded to `RungLink(n_taps=)`; see the note there for the measurement,
        # including why wider is not monotonically better.
        self.n_taps = int(n_taps) if n_taps is not None else None
        # ADAPTIVE tap lead for the coherent rungs — the lead chosen per frame from the
        # frame's own training symbols, `0…tap_lead_max` (`QAMTurboConfig.tap_lead_max`),
        # receiver-only and `None` by default (= each rung's shipped `turbo_config` value,
        # which is 4 with the fallback since the 2026-09-27 owner gate — so `None` changes no
        # behaviour and an explicit 0 rebuilds the pre-gate receiver). Threaded to
        # `RungLink(tap_lead_max=, tap_lead_fallback=)`; the note there carries why the FIXED
        # lead could not be defaulted and what this replaces it with. Measured in
        # `docs/bench_results/adaptive_alignment_2026-09-27.md`.
        self.tap_lead_max = int(tap_lead_max) if tap_lead_max is not None else None
        self.tap_lead_fallback = bool(tap_lead_fallback)
        self.adaptive = bool(adaptive)
        self.chase_enabled = bool(chase)
        # Prewhitening front end for co-channel-carrier robustness (`OTALinkConfig.whiten_qrm`).
        # RECEIVER-ONLY and default OFF, the same shape as `--t2`. The carrier
        # bottleneck is acquisition, not the equalizer: a steady carrier raises a Schmidl-Cox
        # plateau the timing detector locks onto. Whitening flattens the interferer's spectral
        # spike before acquisition + decode and, unlike bin-null excision, handles a real
        # spectrally-spread drifting carrier — real-carrier cliff −3 dB → ≤ −15 dB SIR
        # (docs/bench_results/qrm_bench_ftx1f.md). Flipping the default commits both ends and
        # also flattens channel selectivity the equalizer estimates (untested on a fading HF
        # path); the station exposes it as `--whiten` and the register carries it `opt_in`, so
        # it is measured on air before any default moves.
        self.whiten = bool(whiten)
        # CRC-gated whitening FALLBACK (`RungLink.whiten_fallback`,
        # `prd_conditional_whitening_2026-10-03.md`, owner gate 2026-10-04: GO, opt-in).
        # RECEIVER-ONLY and default OFF. Armed per window by :meth:`arm_whiten_fallback`
        # (the streaming receiver's reply-gap line verdict); unarmed it is the shipped decode.
        self.whiten_fallback = bool(whiten_fallback)
        self.whiten_fallback_trigger = str(whiten_fallback_trigger)
        # The robust rungs' CRC-gated decision-directed coherent retry (`RungLink.robust_dd_retry`,
        # owner gate 2026-10-12, `prd_fst4_robust_rung_2026-10-12.md` §5a). RECEIVER-ONLY; set on
        # every data and control link this link builds.
        self._robust_dd_retry = bool(robust_dd_retry)
        self._whiten_armed = False
        # Gate 11 second sweeps (`receive`) run, and those that decoded something.
        self.lead_list_sweeps = 0
        self.lead_list_rescues = 0
        self.robust_only_decodes = 0   # decodes at a detected robust burst's end that skipped the coherent passes
        # A-priori (known-bit) decoding on the ROBUST rungs (`arq/known_frame.py`,
        # `fec/known_bits.py`, prior_art_phy.md §4). RECEIVER-ONLY and DEFAULT OFF, the same
        # shape as `whiten`: the transmitted burst is bit-identical either way, so one
        # end of a live link may enable it alone. Tiers:
        #   "off"         the pre-gate decode, bit-identical (every `known=` stays None).
        #   "crawl"       `structural`, on the 96-bit blocks of rungs 4/5/6 only
        #                 (`_CRAWL_KNOWN_BITS_RUNGS`). The deployable's default since owner
        #                 gate 15 of 2026-09-28; in-session only, like every tier (IDLE below).
        #   "structural"  claim what EVERY frame keyed on this link carries: version, the zero
        #                 top bits of `length` and of `burst_len`, and `rate_idx` -- which
        #                 `transmit` stamps with the rung keyed (22 bits of the 96-bit crawl
        #                 block). Costs 13 bits of the parser's own noise rejection.
        #   "session"     structural plus `session_id` once a session exists (30 bits). Costs
        #                 the session-id filter too: a noise decode that passes CRC-16 then
        #                 reaches session state (measured 2^-16 per decode against 2^-37 off,
        #                 `docs/bench_results/known_bits_rung16_2026-09-27.md`).
        # The station exposes it as `--known-bits`, default "crawl" (owner gate 15); the register
        # carries it `required` (`known_bit_apriori_decode`). This constructor stays "off" so
        # the simulators (protosim's `StatRung` refuses a claim) and tests are unchanged.
        if known_bits not in _KNOWN_BITS_TIERS:
            raise ValueError(f"known_bits must be one of {_KNOWN_BITS_TIERS}, got {known_bits!r}")
        self.known_bits = str(known_bits)
        # W-v5 (unconditional since B4, 2026-10-22; switches deleted after B7): DATA on the robust crawl
        # rungs' 96-bit block is the compact deep DATA frame (`arq.frame`), and robust establishment is
        # H-ctl's ladder of CONNECT attempts with lean control sized by the peer's report (`_CONNECT_TIERS`).
        self._connect_attempts = 0          # robust CONNECTs this end has keyed this session
        self._connect_rx_geom: tuple[int, int] | None = None   # the CONNECT geometry last heard
        #: Did that CONNECT name this station? A short CONNECT_ACK needs it: the caller rebuilds the callee's callsign
        #: from the name it called, so an answer to a call to anyone rides the 232-bit block (4b).
        self._connect_rx_named = False
        self._last_connect_geom: object = None   # "coherent", a (rung, block), or None
        # 4b's strong-path improvement (owner 2026-11-28): a caller whose last session with this peer read the path at
        # or above ANSWER_COHERENT_ABOVE_DB on the coherent family calls coherent first, once; set by the station from
        # its peer memory before the opening (`station_v0_03._peer_path_says_coherent`).
        self.call_coherent_first = False
        self._coherent_call_keyed = False
        # The peer's turnaround as this end's receiver measured it on the peer's replies (frame v9), set by the
        # streaming receiver (`StreamingReceiver._record_reply_start`) once two exist; None until then.
        self.measured_turnaround_s: float | None = None
        # The session identity the claim rests on, or None before one exists. Set by
        # `absorb_window` after every window from the session's own state, so the receive
        # path never guesses it; the "session" tier claims nothing extra while it is None.
        self.expected_session_id: int | None = None
        # The receiver's byte frontier mod 2^16, set beside it: the compact frame's acceptability window
        # (`arq.frame.COMPACT_WINDOW`) is tested against it, before any field of the frame is acted on.
        self.expected_frontier: int | None = None
        # Instrument: robust decodes that ran with a non-empty claim, for the telemetry.
        self.known_bits_decodes = 0
        # Owner gate 2026-09-28, item 3(c): no claim while the SESSION is IDLE. Set from
        # `receive(idle=...)` for the duration of each window -- the caller owns session state
        # (the station and the streaming receiver both pass `idle=sess.is_idle`).
        self._rx_idle = False
        # Robust decodes that would have carried a claim and ran without one because the
        # window was IDLE -- the telemetry that says the restriction fired.
        self.known_bits_idle_skips = 0
        # Owner gate 2026-09-28, item 3(b): a coherent frame whose LDPC decoder did not converge
        # is not handed up, whatever its CRC says; a Chase-combined one is held to the same rule.
        # `False` restores the pre-gate receiver for the paired A/B
        # (`scripts/run_converged_gate.py`); nothing in the deployable passes it.
        self.require_converged = bool(require_converged)
        # Receptions that returned bits the decoder had not converged on, and which the gate
        # therefore dropped (direct decodes + Chase combines). Counted whether or not the bits
        # would have passed CRC-16, which is the point: the parser never sees them.
        self.unconverged_drops = 0
        #: The version of a CRC-valid foreign frame last heard (W-v5 B3: an un-upgraded v4 peer), or None. Its rung
        #: numbers mean something else, so its frames are never parsed as ours; the station logs it once a session.
        self.peer_version_mismatch: int | None = None

        # Selection is restricted to the session ladder, so the controller can never hand
        # back a rung the link cannot carry mid-session (a different k) or key for an hour.
        self._ctl = RateController(
            ladder=tuple(DEFAULT_LADDER[i] for i in sorted(self.rungs)),
            criterion="goodput", pricing=pricing)
        # C3 remedy U1c (owner gate 2026-10-04: GO at D = 5; `c3_session_cost_2026-10-04.md`): a clean
        # decode on a robust rung reporting within D dB of its estimator ceiling steps the OLLA offset
        # up. The station has defaulted to 5 since 2026-10-06 (audit A4); the link has too since the
        # owner gate of 2026-10-13, so the simulators model the controller the station ships
        # (`c3_upshift_2026-10-13.md`). 0 disables it.
        self._ctl.ceiling_upshift_db = float(ceiling_upshift_db or 0.0)
        # Rung 15's drive gate, per direction (owner gate 2026-10-18; `CAP_CALIBRATED_DRIVE`): the
        # peer's bit, bridged from its CONNECT by `absorb_window`. Our own lives on the controller
        # (:attr:`drive_calibrated`). Both False until set: rung 15 then never flies either way.
        self.peer_drive_calibrated = False
        # Rung 0's (and rung 15's) family gate for the direction the PEER keys (A13 Step 2, CONNECT bit 3): True until
        # a session bridges the peer's bit, as every simulator's peer is calibrated; ours is `_ctl.family_calibrated`.
        self.peer_family_calibrated = True
        self.pricing = self._ctl.pricing
        self._ladder_index = {DEFAULT_LADDER[i].name: i for i in self.rungs}

        self._links: dict[int, RungLink] = {}
        #: Bursts decoded ONLY by the pass that carries the peer's robust-control rung
        #: (:attr:`peer_lean_control_rung`, owner gate 2026-09-18) — each one a control burst that
        #: was unheard before the gate. Station telemetry reports it beside `anchor_rescues`.
        self.control_rung_rescues = 0
        self._crawl_report_db: float | None = None
        self._control_pass_rung: int | None = None
        self._peer_snr: float | None = None       # what the peer told us about OUR path
        # Frame v9: the receiver decides, so the sender keys the peer's newest command, (rung, count code), not a map
        # of its report; None before one (`on_peer_report`). The command is (rung, count code, control tier): one
        # decider per direction (2026-11-27). The Doppler this end maps its own commands and mirror look-ups with is its
        # own measurement of the path, quantized as v8 reported it (`absorb_window`).
        self._peer_cmd: tuple[int, int, int | None] | None = None
        self._path_doppler: float | None = None
        #: The Doppler operand BOTH ends fall back to when a wire report says "unknown": the
        #: CONNECT-negotiated one (`TurnSession.negotiated_doppler_hz`), set by `absorb_window`. Never a
        #: private measurement: with the T/2 Doppler feed one end can measure while the other cannot,
        #: and a private fallback split the one map (stack-sim 2026-11-14: replies keyed on rung 0
        #: that the initiator never tried, a 450 s stall).
        self.shared_doppler_hz: float | None = None

        # Receiver-commanded rate (WS2.y; PACTOR CS4/CS5, VARA ACK2/ACK3 — the RECEIVER commands
        # the speed level). `_report_rungs` is the rung each report WE PUT ON THE WIRE commands,
        # distinct values, most recent last, recorded in `transmit` from the outgoing frame's own
        # `snr_q`/`doppler_q` bytes — so it names exactly what the peer can have decoded, never a
        # value we merely intended to send. It opens at the anchor, which is what "no report
        # yet" commands. The receive rule decodes at the last TWO (`rx_rungs`): the crossing
        # burst, where our newest report was lost and the peer still flies the previous one.
        self._report_rungs: list[int] = [self.anchor]
        self._last_report_snr: float | None = None
        # The control tier our newest command put on the wire (`_note_report`): the tier the peer's control flies.
        self._last_cmd_tier: int | None = None
        self._last_cmd_sent: tuple[int, int, int] | None = None   # the newest command this end keyed (transmit)
        # The sender-side mirror: distinct rungs the peer's reports have commanded, most recent
        # last. Nothing on the deployable path reads it since the stale-k retarget went with the chunk index
        # (2026-11-09); research harnesses read it as the receiver's decode pair (`run_option_c_protosim.py`).
        self._cmd_rungs: list[int] = [self.anchor]

        # Receive-side OLLA context: the rung, raw measured SNR and Doppler of the last window
        # that decoded something. `observe_delivery` corrects that point; the offset it moves is
        # folded into the SNR we REPORT (`TurnSession.snr_report_offset_db`), never into our own
        # transmit selection.
        self._last_rx_rung: int | None = None
        self._last_rx_snr: float | None = None
        self.silence_steps = 0     # instrument: in-session silent windows that stepped the report
        # C1 S2: CONSECUTIVE silent in-session windows. Distinct from `silence_steps`, which is
        # a cumulative instrument for the session -- the fallback trigger has to be a run, since
        # the clean-link baseline that sets its threshold was measured as runs of consecutive
        # silent windows and a cumulative count would fire on any long healthy session.
        self._consecutive_silent = 0
        # Our DATA bursts the peer answered with nothing while we heard it (`observe_unanswered`).
        self._unanswered = 0
        # C1 S2: the rung the PEER was last heard transmitting on, bridged from the session's
        # `_peer_rate_idx` by `absorb_window`. It is the only evidence a station that is still
        # HEARING has that the path has collapsed -- its own silence counter keeps resetting.
        self._peer_tx_rung = None
        # The rung WE last keyed DATA on. A peer with the fade mirror on answers on it
        # (`_peer_fade_mirror` follows our DATA `rate_idx`), so the receive plan must listen there too
        # (`_mirror_listen_rung`; 2026-09-29 bench: rung-7 KEEPALIVEs missed while we listened
        # on the commanded rung 8).
        self._last_keyed_rung = None
        # The waveform family (`OperatingPoint.mode`) of the last own-session decode. A decode on the other family
        # resets every correction learned on this one (`_note_decode_family`).
        self._decode_family: str | None = None
        # Rate control revision 3 step 2, the narrower form (owner 2026-11-27): this end's ledger of the PEER's rungs,
        # which it commands, replaces the silence term (the report's 0.5 dB step per silent window); the session clock
        # it reads (`absorb_window` wires it). `docs/bench_results/v9_r3_step2_2026-11-26.md` (2026-11-27 14:24).
        self._ledger = DeadRungs()
        self.clock = None
        # The rung the last `receive` call decoded something at (None if nothing decoded). Unlike
        # `_last_rx_rung` it is per-window and set even when the SNR estimate is not finite.
        self.last_decode_rung: int | None = None
        # The RungLink OBJECT that decoded (None if nothing did): a robust control decode runs on
        # a control-sized link (`_robust_ctl_link`), whose frame is not `link(rung)`'s, so a
        # caller pricing the decoded burst's airtime -- the streaming receiver holding its reply
        # until that burst has actually ended (2026-09-28) -- must read the geometry from the
        # link that decoded, not from the rung. Per-window, like `last_decode_rung`.
        self.last_decode_link: "RungLink | None" = None
        # Coherent decode passes the last `receive` call ran (`rx_pass_plan`): 0 when the window
        # was gated or a robust control decode answered first, else 1-3. Per-window, like
        # `last_decode_rung`; the streaming CPU ledger charges exactly this many passes.
        self.last_decode_passes = 0
        # Slots each of those passes decoded (one entry per pass, in plan order): per-rung when the
        # caller passes `receive(slots_at=...)`, else `n_frames` repeated. The ledger sums it.
        self.last_decode_slots: tuple[int, ...] = ()

        # Chase state. Keyed by (rung, slot): slot because with *cumulative* acknowledgement
        # a retransmitted burst restarts at the receiver's next-expected sequence, so slot
        # names "the same codeword again" — and rung because a rate change mid-retry would
        # otherwise sum LLRs of two different codes' codewords into one accumulator (and
        # raise an uncaught ValueError on a codeword-length mismatch, a live-station crash;
        # prd_acquisition_gate.md §4.5, review F3).
        #
        # HONEST DOMAIN (task 1.8; updated review 2026-08-29): the slot invariant — "slot j
        # names the same codeword on the repeat" — holds only for a single-frame / total-loss
        # repeat (M8 boundary G-prime). It breaks whenever an out-of-order SACK reshuffles the
        # peer's next burst. Post-WS1 the sender no longer RETIRES the SACK-named frames (TCP
        # no-renege: :meth:`arq.turn.TurnSession._consume_ack` records them in `_sack_held` and
        # keeps them queued); instead :meth:`_build_burst` SUPPRESSES them — it composes the
        # next burst from the queue MINUS the held chunks. Either way slot j's occupant changes:
        # the held frames vacate the low slots and the still-owed ones slide down to fill them,
        # so the peer's next slot 0 is a DIFFERENT codeword than the previous slot 0, and
        # summing the two channel-LLR looks cross-corrupts the combine (the review's s1+s3
        # scenario). AdaptiveLink cannot read the peer's queue, but it can see the acks it SENDS:
        # whenever an outgoing frame carries out-of-order SACK bits (Frame.seq != 0 on a
        # non-DATA frame; :meth:`arq.turn.TurnSession._frame` routes the SACK bitmap into
        # `seq` there), the peer will reshuffle and every slot key is suspect — so we drop
        # the slot-keyed accumulators (see `transmit`). Correctness over combining gain. Measured
        # cost: while a hole persists every outgoing non-DATA frame carries SACK bits, so the
        # combiners clear every turn and Chase is structurally defeated for the hole frame until
        # the hole fills; the bench-proven total-loss / single-frame -5/-6 dB regime is preserved
        # because there no SACK bits are set (seq == 0 → no clear).
        self._combiners: dict[tuple[int, int], ChaseCombiner] = {}
        # One Chase decoder per rung, shared by every combiner at that rung. `BPDecoder.decode` keeps
        # no state between calls, so sharing changes no output; building one per combiner indexed the
        # dense parity-check matrix each time (~69 ms on the 4x codes), and the combiners clear on
        # every acknowledgement, so a failed slot paid it again every turn (WS-R, algorithms first).
        self._chase_decoders: dict[tuple, BPDecoder] = {}
        self.combines = 0
        # Accumulators dropped by an eviction rule (`_drop_foreign_combiners`, the
        # shrunk-burst rule and the ack-state-change clear). An instrument: each drop is a
        # combine deliberately forfeited to avoid a cross-sum, so the count is the price
        # being paid for purity and belongs beside `combines` (todo 2.5).
        self.chase_evictions = 0
        # The acknowledgement state our last outgoing control frame carried,
        # ``(ack_seq, seq)`` -- the cumulative frontier and the SACK bitmap. When it CHANGES,
        # the peer's next burst is reshuffled against ours, so every slot key is suspect. See
        # `transmit`. Seeded at the value a fresh session's first frame would carry
        # (frontier 0, no SACK bits), NOT at None: the very first ack we send can already be
        # a reshuffle instruction, and a None baseline would let that one through unclear.
        self._last_ack_sig: tuple[int, int] = (0, 0)
        self.rung_changes = 0
        self.anchor_rescues = 0

        # Acquisition gate (docs/reference/prd_acquisition_gate.md). None = off.
        # `acq_gate_audit_n` > 0 runs every Nth gate-eligible window ungated and records
        # whether the gate would have wrongly dropped a decodable burst — field misses are
        # observable, never silent (review F8).
        self.acq_gate_k = acq_gate_k
        self.acq_gate_audit_n = int(acq_gate_audit_n)
        self.gate_skips = 0
        self.gate_audits = 0
        self.gate_audit_wrong = 0
        self._gate_window_count = 0
        self.last_acq: tuple[float, float, bool] | None = None  # (peak, median, gated)
        # Where (seconds into the listen window) the last decoded burst started — the
        # passive residual instrument prd_scheduled_listen.md ships instead of tiers 1-3.
        self.last_reply_at_s: float | None = None
        # The acquisition's measured CFO (Hz) on the last window that decoded — the station's
        # CFO-wrap instrument (WS6.8). The Schmidl-Cox pull-in is bounded (~±75 Hz at the
        # deployed baud); as |cfo| approaches that, decode margin collapses. A dial/rig drift
        # near the edge is an operator fault the log must name, not a silent decode loss.
        self.last_cfo_hz: float | None = None
        # The coherent receiver's sample-clock offset estimate (ppm) on the last window that decoded,
        # `OTALink`'s `info.clock_ppm` (0.0 where timing re-tracking adopted no slope); None after a robust
        # decode, which estimates none. An instrument (2026-11-14): BACKLOG 2f's rung-8 clock fragility was
        # unattributable on a bench of two sound cards because the station logged no clock estimate.
        self.last_clock_ppm: float | None = None
        # Live Doppler measurement: a rolling tracker fed the per-frame channel snapshots from
        # every successful coherent decode, so on-air rung selection can measure the fading rate
        # instead of trusting an operator-declared value. Conservative by construction — the
        # tracker returns None until ~300 clean snapshots (~15 frames) accumulate, and a caller
        # falls back to the declared/moderate Doppler until then, so a measured value only ever
        # UNLOCKS the good-channel rungs once the path is actually measured, never on a guess.
        self._doppler_tracker = DopplerTracker()
        self.last_doppler_hz: float | None = None
        # G1 D2 (owner 2026-12-08, `prd_g1_receiver_doppler_2026-12-08.md`): this end's own Doppler reading becomes the
        # command's operand where the peer's report carries none, once two consecutive receive windows each decoded two
        # or more coherent frames and agree within 0.05 Hz (`_own_doppler_operand`). The open window's (frames, reading)
        # and the last two closed windows' entries (`own_doppler_close_window`).
        self._own_dop_win: tuple[int, float | None] | None = None
        self._own_dop_hist: list[tuple[int, float | None]] = []

        # ---- Stage-4.5c robust control routing state (prd_robust_mode.md §3/§8.4) --------- #
        # `robust_control` = the negotiated capability (frame v4 bit3, both ends advertised it):
        # ABILITY to route control onto the robust waveform. Off => M7 behaviour is untouched
        # (control always rides the coherent anchor), so a v4-without-robust peer degrades
        # gracefully. `_robust_engaged` = this end's opening is robust: it keyed a robust CONNECT (the call, 4b) or
        # decoded one (the callee). It routes control robustly only until the peer's first command, which owns the
        # tier from then on (`_route_control_robust`); a healthy path pays the robust call's airtime, not robust
        # control for the session.
        self.robust_control = bool(robust_control)
        self._robust_engaged = False
        # Cache of control-sized robust RungLinks, keyed by (rung, message_len). A robust crawl
        # DATA rung is k=96, but a CONNECT (232-bit block) / lean control (96-bit) rides the same
        # split-baud waveform at its own block size (§7.3); RungLink(message_len=...) builds it.
        self._robust_ctl_links: dict[tuple[int, int], RungLink] = {}
        self.robust_control_txs = 0     # instrument: control key-downs routed robustly
        # A7 (a) instruments: short control frames keyed, and decoded by the armed first pass.
        # Read by the station's per-window and summary telemetry, so a real-path session says
        # whether the fade path ever used the short frame.
        self.short_control_txs = 0
        self.short_control_rxs = 0

    # ---- a-priori known bits (receiver-only, default off) ---------------- #
    def known_for(self, link: RungLink, compact: bool = False):
        """The :class:`~fec.known_bits.KnownBits` a robust decode at ``link`` may use, or
        ``None`` — which is every decode while :attr:`known_bits` is ``"off"``, every decode
        on a non-robust rung, and what keeps the shipped path bit-identical.

        The claim is built from the block size the link actually carries (a control-sized
        robust link claims the structural bits of ITS block) and, on the ``"session"`` tier,
        from :attr:`expected_session_id` when the session has one. Nothing else: see
        `arq/known_frame.py` for what is deliberately not claimed and why.
        """
        if self.known_bits == "off" or not getattr(link, "is_robust", False):
            return None
        if self.known_bits == "crawl" and not (
                getattr(link, "rate_idx", None) in _CRAWL_KNOWN_BITS_RUNGS
                and int(link.k) == _CRAWL_KNOWN_BITS_K):
            return None
        if self._rx_idle:
            # IDLE: no session exists, so there is nothing session-shaped to know, and the
            # claim's cost is paid in full -- it forces the version nibble and the top bits of
            # `length`, the parser's own rejection of the idle null (9.7-13 bits, measured
            # `false_accept_2026-09-27.md`), in exactly the window that runs all day waiting for
            # a CONNECT. Owner gate 2026-09-28, item 3(c): the prior is off until a session is up.
            self.known_bits_idle_skips += 1
            return None
        if compact:
            # A compact deep DATA frame's own claim: its version and type. The v4 claim fixes
            # rate_idx, length and burst_len bits that a compact frame uses for payload and CRC.
            return compact_known_bits(link.k)
        sid = self.expected_session_id if self.known_bits == "session" else None
        # `rate_idx` is the rung this link decodes: `transmit` stamps every frame it keys with
        # the rung keyed (both paths), so a frame that decodes here carries it by construction.
        return certain_known_bits(link.k, rate_idx=link.rate_idx, session_id=sid)

    def _note_cfo(self, info) -> None:
        """Record the carrier offset a DECODED window measured; keep the last one when this decode measured none.

        The offset is the two rigs' dial difference, so every family's decode measures the same one, and the
        detected ACK's de-rotation (`DackPhy.detect`, defect fixed 2026-11-21) reads it whatever decoded last. Only
        DATA decodes recorded it until 2026-12-03 (BACKLOG 2ac): an end hearing only robust control (every initiator
        at depth) never had one, so on a robust route the code was searched at the raw rig offset (`RF-bench` s366:
        26 windows, none measured, the path 12.5 Hz apart; ~3 dB on the 24576-chip code, `sim`). A decode whose
        receiver gives no estimate leaves the last measurement in place rather than wiping it."""
        cfo = getattr(info, "cfo_hz", None)
        if cfo is not None and np.isfinite(cfo):
            self.last_cfo_hz = float(cfo)

    def _receive_robust(self, link: RungLink, audio, n_frames: int = 1, data: bool = False):
        """``link.receive_burst`` with this link's claim attached — the ONE call site the
        three robust receive paths share, so the switch cannot be honoured on one and
        forgotten on another.

        ``data``: the call is a decode pass at a DATA rung (`_decode_at`), not a control
        candidate. A data pass on the 96-bit block expects the compact layout and claims ITS bits
        first; a v4 control frame (a DISCONNECT, a recovery KEEPALIVE)
        can still arrive there and shares the waveform, so when that decode does not parse the
        pass is repeated under the v4 claim. The second decode costs CPU only on a miss."""
        compact = bool(data and int(link.k) == COMPACT_K)
        known = self.known_for(link, compact=compact)
        if known is None:
            # The shipped call, argument for argument: a stand-in link (protosim's `StatRung`,
            # the test fakes) that predates the kwarg must see exactly what it always saw.
            return link.receive_burst(audio, n_frames)
        self.known_bits_decodes += 1
        results, info = link.receive_burst(audio, n_frames, known=known)
        if compact and not self._parses(results):
            v4 = self.known_for(link)
            if v4 is not None:
                self.known_bits_decodes += 1
                results, info = link.receive_burst(audio, n_frames, known=v4)
        return results, info

    def _parses(self, results) -> bool:
        """Did a decode produce a frame this session would accept (CRC, layout, session seed)?"""
        bits = results[0].bits if results else None
        return bits is not None and isinstance(
            Frame.from_bits(np.asarray(bits, dtype=int), session_id=self.expected_session_id,
                            frontier=self.expected_frontier, address=self._connect_address()), Frame)

    def _frame_bits(self, f: Frame, k: int):
        """The bits ``f`` is keyed as in a ``k``-bit block: the compact deep DATA layout for DATA
        on the 96-bit block, else the version-5 header layout."""
        if (f.type is FrameType.DATA and int(k) == COMPACT_K
                and len(f.payload) <= COMPACT_MAX_PAYLOAD):
            return f.to_compact_bits(k)
        if f.type in _ROBUST_CONNECT_TYPES and int(k) == _SHORT_CONTROL_BITS:
            return f.to_short_connect_bits(k)     # 4b: chosen only where it fits (`_short_form_geom`)
        return f.to_bits(k)

    def _connect_address(self) -> ConnectAddress | None:
        fn = self.connect_address_fn
        return fn() if fn is not None else None

    def _phy_frame_ok(self, bits) -> bool:
        """The PHY's retry arbiter on a robust control link: the frame parses for this station, so a short CONNECT's
        timing and decision-directed retries are judged under its address (every other frame as before)."""
        return isinstance(Frame.from_bits(np.asarray(bits, dtype=int), address=self._connect_address()), Frame)

    # ---- rungs ---------------------------------------------------------- #
    def link(self, rate_idx: int) -> RungLink:
        """The (cached) :class:`~arq.phy.RungLink` for a rung.

        Cached because building one constructs an LDPC code, an interleaver and a decoder;
        a session that re-built its link every burst would spend more time on setup than on
        the air.
        """
        got = self._links.get(rate_idx)
        if got is None:
            got = self._links[rate_idx] = RungLink(
                rate_idx, frac_spaced=self.frac_spaced,
                whiten=self.whiten, n_taps=self.n_taps,
                tap_lead_max=self.tap_lead_max, tap_lead_fallback=self.tap_lead_fallback,
                whiten_fallback=self.whiten_fallback,
                whiten_fallback_trigger=self.whiten_fallback_trigger)
            got.whiten_armed = self._whiten_armed
            got.robust_dd_retry = self.robust_dd_retry
            # Gate 11 in the multi-rung receiver: defer the alternate leads to a proven rung or to
            # `receive`'s second sweep (`modem.otalink._LeadProof`). Direct `RungLink` users keep
            # the full list.
            if getattr(got, "ota", None) is not None:
                got.ota.lead_policy = "proven"
            q = getattr(got, "_qam_link", None)
            if q is not None:
                q._lead_memory = getattr(self, "_shared_lead_memory", None)
        return got

    def _share_lead_memory(self, rung: int) -> None:
        """SP-1 (2026-10-19): one rig path, one channel-estimate lead, on every coherent rung.

        The rig's filtering shifts the channel's main tap by the same number of symbols on every coherent
        rung (one symbol rate), so the lead a decode learned on one rung (the CONNECT's anchor) seeds the
        others, and a session's first data burst on a new rung is not decoded from a cold start
        (`lead_memory_2026-10-19.md`: the first burst of session 170 paid 3.6 s, later ones 0.9-2.0 s)."""
        q = getattr(self._links.get(rung), "_qam_link", None)
        if q is None:
            return
        mem = getattr(q, "_lead_memory", None)
        self._shared_lead_memory = mem
        for r, lk in self._links.items():
            other = getattr(lk, "_qam_link", None)
            if other is not None and other is not q:
                other._lead_memory = mem

    # ---- conditional whitening (receiver-only) ------------------------- #
    def arm_whiten_fallback(self, armed: bool) -> None:
        """Arm or disarm the whitening fallback on every coherent rung for the decodes that
        follow. A no-op unless the link was built with ``whiten_fallback=True``."""
        self._whiten_armed = bool(armed) and self.whiten_fallback
        for rl in self._links.values():
            rl.whiten_armed = self._whiten_armed

    @property
    def whiten_fallback_runs(self) -> int:
        """Second (whitened) decodes run so far, over every rung."""
        return sum(getattr(rl, "whiten_fallback_runs", 0) for rl in self._links.values())

    @property
    def robust_dd_retry(self) -> bool:
        """The robust rungs' CRC-gated decision-directed retry (`RungLink.robust_dd_retry`)."""
        return self._robust_dd_retry

    @robust_dd_retry.setter
    def robust_dd_retry(self, on: bool) -> None:
        # Propagate to every link already built and cached, data and control: a link built before
        # the flag is thrown would otherwise keep the old value (a harness toggling it after
        # `build_stations` measured nothing, 2026-10-13), as `arm_whiten_fallback` does.
        self._robust_dd_retry = bool(on)
        for rl in list(self._links.values()) + list(self._robust_ctl_links.values()):
            rl.robust_dd_retry = self._robust_dd_retry

    @property
    def dd_retries_won(self) -> int:
        """Robust frames recovered by the decision-directed retry, over every data and control link."""
        return sum(getattr(rl, "dd_retries_won", 0)
                   for rl in list(self._links.values()) + list(self._robust_ctl_links.values()))

    @property
    def whiten_fallback_won(self) -> int:
        """Second decodes whose whitened attempt was kept (more CRC-valid frames)."""
        return sum(getattr(rl, "whiten_fallback_won", 0) for rl in self._links.values())

    # ---- Stage-4.5c: robust control routing ---------------------------- #
    def _robust_ctl_link(self, rung: int, message_len: int) -> RungLink:
        """A cached control-sized robust :class:`RungLink` — the split-baud waveform at ``rung``
        (baud/R/preamble) with a control-frame block size (``message_len``), not the DATA k=96.

        Built once per (rung, block); constructs the ConvFloorLink payload + FSK acquirer, so it
        is cached exactly like :meth:`link`. Both ends build the identical link from the same
        constants, which is what keeps the deep control path symmetric (§7.3)."""
        key = (int(rung), int(message_len))
        got = self._robust_ctl_links.get(key)
        if got is None:
            # The short-control geometry (A7 (a)) is the one (rung, block) pair that also carries
            # a short preamble. Keyed on the pair, not on a flag, so the sender's link and every
            # receiver candidate are the same object by construction.
            pre = robust_ctl_preamble(rung, message_len)
            got = self._robust_ctl_links[key] = RungLink(
                rung, frac_spaced=self.frac_spaced, message_len=message_len,
                whiten=self.whiten, preamble_len=pre)
            got.robust_dd_retry = self.robust_dd_retry
            got.frame_ok = self._phy_frame_ok
        return got

    @property
    def _robust_control_available(self) -> bool:
        """`robust_control` advertised AND the deep-CONNECT rung (18) is on this session ladder.

        Rung 6 is the required one — it carries the establishment CONNECT (the only routing that
        clears −17/−20, §7.3) and is the deep fallback for lean control too when rung 5 is not on
        the ladder (a rung-18-pinned deep session). A session pinned to a coherent-only rung subset
        (the WS2 A-table / a v0.03 pinned station) has no rung 6, so control stays coherent even
        if the capability is set — the graceful degradation the append-only ladder guarantees."""
        return self.robust_control and _ROBUST_CONNECT_RUNG in self.rungs

    def _below_coherent_floor(self, snr_db: float | None) -> bool:
        """Is a known SNR below where the coherent anchor can carry control (§1.2, −5 dB@4k)?"""
        return snr_db is not None and np.isfinite(snr_db) \
            and float(snr_db) < COHERENT_CONTROL_FLOOR_DB

    def _route_control_robust(self) -> bool:
        """Should control ride the ROBUST waveform this turn? (the deep-path fallback trigger)

        True iff the capability is available AND (the opening is robust and the peer has commanded nothing yet, OR
        the peer's command puts our control below the coherent line). The peer measures the path a control frame we
        send has to cross and commands its tier (frame v9, one decider per direction: `_peer_tier`, H-ctl's rule at the
        receiver, `control_tier`). Connection setup's one owner per quantity (4b, `prd_connection_setup_2026-11-25.md`
        §2 item 5): the call is robust (it keys the robust CONNECT, the callee latches on decoding one), and that
        latch routes control only until the first command, which owns the tier from then on. It used to latch for the
        session, so a session that opened robust kept robust control at any SNR."""
        if not self._robust_control_available:
            return False
        tier = self._peer_tier
        return (self._robust_engaged and self._peer_cmd is None) or (tier is not None and tier >= TIER_SHORT)

    @property
    def _peer_tier(self) -> int | None:
        """The control tier our control keys: the peer's newest command (`control_tier`), ``None`` before one, one tier
        deeper per peer DATA burst in a row that resent only what we had acknowledged (`observe_acks_unheard`).

        The escalation copies ARDOP's IRS (a repeated frame says its acknowledgement went unheard) and H-ctl's own
        CONNECT ladder (one tier deeper per unanswered attempt). Without it a fade of our path alone left our
        acknowledgements on the anchor: the peer, deaf to us, commands from its last reading, and we hear it at full
        strength, so neither end's measurement moves the tier (protosim `ackfade+6-to--13@10s`, 0 of 16 on `main`;
        `deep_fade_design_d_2026-11-12.md`, `rc_alpha_2026-11-28.md`)."""
        tier = None if self._peer_cmd is None else self._peer_cmd[2]
        n = int(self.__dict__.get("_acks_unheard", 0))
        if n > 0:
            tier = min(TIER_DEEP, (TIER_COHERENT if tier is None else int(tier)) + n)
        return tier

    def observe_acks_unheard(self, n: int) -> None:
        """The session's run of peer DATA bursts that resent only bytes we had acknowledged (`TurnSession.acks_unheard`):
        each deepens our control tier by one (:attr:`_peer_tier`)."""
        self._acks_unheard = max(0, int(n))

    def _short_control_for(self, frames: list[Frame]) -> bool:
        """Route this all-control burst as the short frame? Lean control only: CONNECT and
        CONNECT_ACK keep their existing routes even when S2 has armed during CONNECT retries, so a
        session that never negotiated robust control is never pushed onto the 95 s rung-6 CONNECT."""
        return self._short_control_tx and all(f.type not in _ROBUST_CONNECT_TYPES for f in frames)

    @property
    def _short_control_tx(self) -> bool:
        """Send lean control as the short frame: S2 has armed a fallback (own or mirrored), and no
        robust-session route is carrying control already.

        **A deviation from the gated wording, forced by its own falsifier (F-a1).** The PRD rule
        was "while the fallback is in rung 7's block family (19/20/21)". Implemented that way,
        `fade+6-to--13@10s` went 12/16 with two liveness violations where the measured design was
        14/16 and clean: the station walking its OWN fallback is usually the one that cannot hear
        (the responder, here), and its walk deepens past the family to 16/17/18 while the DATA it
        answers is still on rung 7 -- so its control fell back to the anchor, inaudible at
        -13 dB, the initiator gave up, and the responder then outlived the 900 s liveness bound on
        644 s windows. The family is a property of the data in flight, which the silent end's own
        walk does not describe. Keeping short control while ANY fallback is armed: 14/16 during
        the fade, clean, and identical to the family rule on every other arm (`sim`, 16 seeds).

        The robust-session precedence is what arm C lacked: in a robust-established session
        control already rides rungs 5/6, which are audible where rung 7 is not, and letting the
        short frame override that lost `static-15-robust` 16/16 -> 0/16.
        """
        if not self._s2_enabled or _SHORT_CONTROL_RUNG not in self.rungs:
            return False
        return self.fade_fallback_rung is not None and not self._route_control_robust()

    @property
    def _short_control_rx(self) -> bool:
        """Listen for the short frame first: this end is armed for a fallback, by its own silence
        (``fade_listen_rungs``, one window before the peer jumps) or by a fallback/mirror rung.
        Arming on the whole robust family, not on a predicted rung, for the reason
        ``fade_listen_rungs`` gives: the two ends' silence counters diverge."""
        if not self._s2_enabled or _SHORT_CONTROL_RUNG not in self.rungs:
            return False
        return bool(self.fade_listen_rungs) or self.fade_fallback_rung is not None

    def robust_rx_scan(self, idle: bool, expect_control: bool) -> bool:
        """Will :meth:`receive` try the robust control candidates on this window?

        ONE definition of the gate `receive` applies, so a receiver deciding how to treat a
        window (`StreamingReceiver._onset_is_blind`: the coherent onset is not evidence about a
        crawl burst) and the simulators' window model (`TrackerWindowModel.tries_robust_control`)
        read the same predicate `receive` runs, and cannot drift from it. The three terms are
        `receive`'s own, verbatim: the short control frame while a fade fallback is armed (A7 (a)),
        the robust control scan when control is expected and routed robustly, and the IDLE
        responder's availability scan (todo 0.7).
        """
        # `_short_control_last_scan` is deliberately NOT a term (2026-09-30): it is a last-resort
        # pass on whatever span the receiver hands over, and making it a scan term turned every
        # window on a rung-7 ladder into a whole-buffer, onset-blind window -- 18 measured
        # idle-window and timing guards moved. When nothing coherent decodes the span is usually
        # the whole buffer anyway (a split-baud frame raises no confident coherent onset).
        return bool(self._short_control_rx
                    or (expect_control and self._route_control_robust())
                    or (idle and self._robust_control_available)
                    or self._unconfirmed_connect_scan())

    def _peer_keys_short_lean(self) -> bool:
        """Under H-ctl the peer keys its lean control (ACK, KEEPALIVE) on the short frame whenever OUR
        report of the path is at or above `_SHORT_LEAN_ABOVE_DB` (`_robust_control_target`, its side).
        The detector must then watch for the short frame's 48-symbol preamble too. Without it, the
        frame was caught only by the 192-symbol correlator and decoded at a rung-8 frame's end, about
        8 s late, while the peer's own window ran out and it keyed again into our reply (bench
        2026-10-23, a stream session: both rigs transmitting at once). Detector arming only:
        `receive` still finds the frame through `short_control_last`."""
        tier = self._last_cmd_tier          # the tier we commanded: the peer's rule at the receiver (frame v9)
        return bool(self._robust_control_available and _SHORT_CONTROL_RUNG in self.rungs
                    and tier is not None and tier <= TIER_SHORT)

    def _short_control_last_scan(self) -> bool:
        """The short-control LAST pass (`short_control_last`) will run if nothing decodes."""
        return bool(self.short_control_last and not self._short_control_rx and self._s2_enabled
                    and _SHORT_CONTROL_RUNG in self.rungs)

    def _unconfirmed_connect_scan(self) -> bool:
        """The robust-CONNECT pass for a responder whose CONNECT_ACK is unconfirmed."""
        return bool(self.robust_connect_while_unconfirmed and self._connect_unconfirmed
                    and self._robust_control_available)

    def robust_rx_candidate_links(self, idle: bool, expect_control: bool) -> list:
        """Every robust ``RungLink`` :meth:`receive` may decode a crawl burst on this window with.

        Read-only, and built from ``receive``'s own branches in ``receive``'s own order: the short
        control candidate when an end is armed for it, the robust control candidates when the scan
        gate holds, then the robust rungs of the decode plan. It exists so the streaming receiver's
        crawl burst detector (O2, owner gate 12, 2026-09-28; ``modem/crawl_burst_detector.py``)
        arms exactly the preamble lengths and frame geometries the decode will try -- a detector
        watching for a burst the decode would not attempt is a latch with no payoff, and one that
        misses a candidate the decode tries is blind where the decode is not. Pinned to ``receive``
        by ``test_robust_rx_candidate_links_are_receives_own_candidates``. Empty on a window with no
        robust candidate (a coherent-only ladder, or an unarmed coherent session), which is what
        keeps such windows byte-identical.
        """
        links: list = []
        if self._short_control_rx or self._peer_keys_short_lean():
            links.append(self._robust_ctl_link(_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS))
        if (expect_control and self._route_control_robust()) \
                or (idle and self._robust_control_available):
            for rung, block in self._robust_control_rx_candidates():
                links.append(self._robust_ctl_link(rung, block))
        for rung in self.rx_pass_plan(expect_control):
            rl = self.link(rung)
            if getattr(rl, "is_robust", False):
                links.append(rl)
        if self._unconfirmed_connect_scan():
            # ``receive``'s pass after the plan: a responder whose CONNECT_ACK is unconfirmed decodes the initiator's
            # robust re-CONNECT. Without these candidates the detector never saw that CONNECT, nothing held the window
            # to its end, and the window closed 38 s into an 84 s rung-6 CONNECT and keyed a recovery into it, twice
            # (stack-sim 2026-11-10, -6 dB@4k, seed 2: an ACK deferred as late, the session 600 s to open).
            for rung, block in self._robust_control_rx_candidates():
                links.append(self._robust_ctl_link(rung, block))
        seen: set[int] = set()
        out: list = []
        for rl in links:
            if id(rl) not in seen:
                seen.add(id(rl))
                out.append(rl)
        return out

    def reply_shapes_s(self, expect_control: bool = False, robust: bool = False) -> tuple[float, ...]:
        """Key-down lengths, shortest first, of every reply the peer may key into this window that
        no burst-end detector times (W-slot candidate B, `prd_turn_slots_2026-11-08.md`).

        A detected ACK is a spread code with no preamble: the energy tracker cannot see one end at
        depth and the CFAR onset never fires on it. Its length is not a guess, though: the peer
        sizes it for the floor of the rung its control would have flown (:meth:`transmit`), and that
        rung is one of the rungs this window decodes. On a robust window the robust candidates'
        own frames are listed too (short and lean control, the data rung): each (rung, block) keys
        a constant both ends compute, so the reply's end is start + one of these, never unknown.
        Empty when no detected ACK is armed and the window is coherent."""
        return tuple(sorted({d for d, _kind, _rung in self.reply_shape_entries(expect_control, robust)}))

    def reply_shape_entries(self, expect_control: bool = False,
                            robust: bool = False) -> tuple[tuple[float, str, int | None], ...]:
        """:meth:`reply_shapes_s` with each shape's owner: ``(key-down length, kind, rung)``, sorted, where ``kind`` is
        ``"dack"`` (the detected ACK sized for ``rung``'s floor: its decode is the despreader alone), ``"frame"`` (one
        frame of plan rung ``rung``: its decode is that rung's pass) or ``"ctl"`` (a robust control frame, decoded by
        :meth:`receive`'s robust control branch). The frame-driven receiver's own-shape decodes read it (owner GO
        2026-11-24, `prd_speculative_decode_bound_2026-11-23.md` option B); the durations are :meth:`reply_shapes_s`'s.
        """
        out: set[tuple[float, str, int | None]] = {(d, "dack", r) for d, r in self._detected_ack_shape_entries(expect_control)}
        if robust:
            plan = set(int(r) for r in self.rx_pass_plan(expect_control))
            for rl in self.robust_rx_candidate_links(idle=False, expect_control=expect_control):
                r = getattr(rl, "rate_idx", None)
                kind = "frame" if (r is not None and int(r) in plan and rl is self.link(int(r))) else "ctl"
                out.add((round(float(rl.keydown_airtime_s(1)), 3), kind, None if r is None else int(r)))
            # The plan's coherent rungs too: a close-critical control frame flies the anchor (M7) whatever the
            # command, and on a robust receive rung nothing else times its end. Stack-sim 2026-11-11 (-2 dB@4k, rung 8
            # commanded): the peer's 2.3 s anchor DISCONNECT keyed 0.36 s into the window, each copy decodes alone
            # from a 4 s span, and the window ran 190 s to its ceiling while three more copies went unheard.
            for r in self.rx_pass_plan(expect_control):
                rl = self.link(r)
                if not rl.is_robust and hasattr(rl, "keydown_airtime_s"):
                    out.add((round(float(rl.keydown_airtime_s(1)), 3), "frame", int(r)))
        return tuple(sorted(out, key=lambda e: (e[0], e[1], -1 if e[2] is None else e[2])))

    def detected_ack_shapes_s(self, expect_control: bool = False) -> tuple[float, ...]:
        """Key-down lengths, shortest first, of the detected ACKs the peer may key into this window (the first part of
        :meth:`reply_shapes_s`): one per rung this window decodes or routes control to, each sized for that rung's
        floor. Empty when no detected ACK is armed. A detected ACK has no preamble, so these are the replies no
        detector times (the frame-driven receiver's measured reply start, step 9)."""
        return tuple(sorted({d for d, _r in self._detected_ack_shape_entries(expect_control)}))

    def _detected_ack_shape_entries(self, expect_control: bool = False) -> list[tuple[float, int]]:
        """:meth:`detected_ack_shapes_s` as ``(length, rung)`` pairs: each detected ACK with the rung whose floor sized it."""
        rungs: set[int] = set(self.rx_pass_plan(expect_control))
        if self._robust_control_available:
            rungs.update(r for r, _ in self._robust_control_rx_candidates())
            if self._peer_keys_short_lean() or self._short_control_rx:
                rungs.add(_SHORT_CONTROL_RUNG)
        out: list[tuple[float, int]] = []
        armed = self.detected_ack_armed_fn
        if armed is not None and armed():
            ph = self.dack_phy
            for r in sorted(rungs):
                chips = dack_chips_for_route(r) if 0 <= r < len(DEFAULT_LADDER) else None
                if chips is not None:      # option A: a route no length covers answers with the frame
                    a = ph.ack(chips)
                    out.append((round(ph.LEAD_S + a.airtime_s + ph.TAIL_S, 3), int(r)))
        return out

    def _dack_route(self, frames: list[Frame], built_k: int = 0) -> int:
        """The rung a detected ACK replacing ``frames`` (one acknowledgement-only KEEPALIVE) is sized for: the robust
        control route where control rides the robust waveform, else the transmit rung (the rule `transmit` keys by)."""
        anchorish = [f.type in _ANCHOR_TYPES or f.robust for f in frames]
        if all(anchorish) and (self._route_control_robust() or self._short_control_for(frames)):
            return self._robust_control_target(frames[0].type)[0]
        return self.transmit_rung(frames, built_k)

    def detected_ack_covers(self) -> bool:
        """Whether a detected ACK keyed now would be inside its design (option A): False on a robust route no design
        length covers at the ACK's arrival (`dack_chips_for_route`), where the session sends the frame instead."""
        probe = Frame(type=FrameType.KEEPALIVE)
        try:
            return dack_chips_for_route(self._dack_route([probe])) is not None
        except (IndexError, KeyError, ValueError):
            return True

    def control_reply_shapes_s(self) -> tuple[float, ...]:
        """Key-down lengths, shortest first, of every reply a connected peer with no data may key into
        a control window (turn-layer rule 3, `prd_turn_layer_2026-11-09.md`).

        The detected ACKs of :meth:`reply_shapes_s`, the lean robust frame our report routes the
        peer's control to (:meth:`_robust_control_target`, its side), and one frame of each rung the
        control window decodes (a mirrored KEEPALIVE flies the data rung's own frame). CONNECT and
        CONNECT_ACK geometries are left out: the rule arms only after a post-CONNECT frame, and the
        232-bit tiers (6.5-84 s) held a -6 dB initiator 86 s on a lost 2.5 s reply (stack-sim
        2026-11-10, `docs/bench_results/turn_layer_4b_2026-11-10.md`)."""
        out: set[float] = set(self.reply_shapes_s(expect_control=True, robust=False))
        for rl in self._peer_session_links():
            out.add(round(float(rl.keydown_airtime_s(1)), 3))
        return tuple(sorted(out))

    def _peer_session_links(self) -> list:
        """The links a connected peer may key on next: the lean robust frame our report routes its control to
        (:meth:`_robust_control_target`, its side) and every rung of the data and control decode plans. CONNECT
        geometries are not among them (turn-layer rules 3 and 5), except while our CONNECT_ACK is unconfirmed, when the
        initiator's next key-down may be a repeated CONNECT."""
        geoms: list[tuple[int, int]] = []
        if self._robust_control_available:
            short = self._peer_keys_short_lean()
            if short or self._short_control_rx:
                geoms.append((_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS))
            lean = self.peer_lean_control_rung
            if lean is not None and not short:
                geoms.append((lean, _ROBUST_LEAN_BITS))
        if self._unconfirmed_connect_scan():
            geoms += [g for g in self._robust_control_rx_candidates() if g not in geoms]   # it may repeat CONNECT
        links = [self._robust_ctl_link(r, b) for r, b in geoms if r in self.rungs]
        for r in dict.fromkeys(self.rx_pass_plan(True) + self.rx_pass_plan(False)):
            links.append(self.link(r))
        return links

    def longest_connect_keydown_s(self) -> float:
        """The longest robust CONNECT key-down a peer may make (H-ctl's deepest tier on this ladder), 0 without robust
        control: the capture bound of a window that may hear a repeated CONNECT."""
        if not self._robust_control_available:
            return 0.0
        return max([float(self._robust_ctl_link(r, b).keydown_airtime_s(1)) for r, b in self._connect_tiers()] or [0.0])

    def peer_keydown_preamble_max_s(self) -> float:
        """The longest robust preamble a connected peer's next key-down can open with (turn-layer rule 5's look);
        0 when it can key no robust frame."""
        pre = [int(rl.ota.preamble_samples) / float(rl.fs) for rl in self._peer_session_links()
               if getattr(rl, "is_robust", False) and getattr(getattr(rl, "ota", None), "preamble_samples", None)]
        return max(pre or [0.0])

    def engage_robust_establishment(self) -> None:
        """Mark this end's opening robust, as keying a robust CONNECT (the call) or decoding one (the callee) does.

        Nothing in the deployable calls it: the call is robust from its first CONNECT (`_robust_call`). Harnesses and
        tests use it to stand a link in a robust opening without keying one. The latch routes control robustly only
        until the peer's first command (`_route_control_robust`)."""
        self._robust_engaged = True

    @property
    def robust_engaged(self) -> bool:
        """Whether this end's opening is robust (public read)."""
        return self._robust_engaged

    def _answer_coherent(self, frames: list[Frame]) -> bool:
        """Does this CONNECT_ACK answer a robust call on the coherent anchor? Only when the call came robust and this
        end measured it at or above :data:`ANSWER_COHERENT_ABOVE_DB` (`_last_rx_snr`, the call's decode). The caller
        listens for both families while its opening is robust, so either answer is heard."""
        if not (frames and all(f.type is FrameType.CONNECT_ACK for f in frames)) or self._connect_rx_geom is None:
            return False
        if not self.family_calibrated:
            # BACKLOG 2ag A1 (owner 2026-12-13): the answer crosses from the call's family to ours on OUR drive, which
            # this end knows. In limp mode our coherent family keys at DRIVE_SAFE_PEAK under a natural-drive FSK
            # (20.2 dB apart at the card, `prd_family_gap_teardown_2026-12-12.md` §1), so a robust call read at +7
            # says nothing about whether our coherent answer is heard: answer on the call's geometry (Mercury's rule,
            # the baseline 4b improved on). L2's six unopened calls were this answer unheard four times.
            return False
        snr = self._last_rx_snr
        return snr is not None and bool(np.isfinite(snr)) and float(snr) >= ANSWER_COHERENT_ABOVE_DB

    def _robust_call(self, frames: list[Frame]) -> bool:
        """Does this burst open the call on the robust family? Every CONNECT does where robust control is negotiated
        (4b, `prd_connection_setup_2026-11-25.md` §2 item 1: PACTOR calls on PACTOR-I FSK, ARDOP on its robust ConReq,
        Mercury on DATAC16), one H-ctl tier deeper per unanswered call (`_connect_tier`). Coherent-first, robust after
        one silent window (`ROBUST_ESTABLISH_AFTER_RETRIES`), is retired: below the anchor's +0.0 dB@4k floor the first
        call never opened (the weak bench path, 0 of 10 on every build)."""
        if not (self._robust_control_available and any(f.type is FrameType.CONNECT for f in frames)):
            return False
        # One coherent attempt first where this end knows the path is strong (the peer memory, owner 2026-11-28); an
        # unanswered one falls to the robust ladder's first tier. Not in limp mode (2ag A1, as `_answer_coherent`):
        # the memory read the peer's coherent frames, and ours key at the safe peak, so reciprocity does not hold.
        return not (self.call_coherent_first and not self._coherent_call_keyed and self.family_calibrated)

    @property
    def robust_control_available(self) -> bool:
        """Public read: robust control is advertised and the deep-CONNECT rung is on the ladder."""
        return self._robust_control_available

    def _robust_control_target(self, ftype: FrameType, frame: Frame | None = None) -> tuple[int, int]:
        """(rung, block_bits) for a control frame routed onto the robust waveform (§7.3 option 1).

        CONNECT/CONNECT_ACK → rung-6 (b25 R3), 232-bit block (the only routing clearing −17/−20).
        Lean control → rung-5 96-bit block down to −17; below −17 it drops to rung-6. (Pinned on
        the pre-re-point geometries, 3/8 at −20 on rung-5 b50 vs 8/8 on rung-6; the re-pointed
        rung 5 reads FER 0.04 at −17.0, see the constants above.)"""
        if ftype in _ROBUST_CONNECT_TYPES:
            if ftype is FrameType.CONNECT_ACK and self._connect_rx_geom is not None:
                geom = self._connect_rx_geom            # answer on the geometry the CONNECT came on
            elif ftype is FrameType.CONNECT:
                geom = self._connect_tier()
            else:
                geom = (_ROBUST_CONNECT_RUNG, _ROBUST_CONNECT_BITS)
            named = ftype is not FrameType.CONNECT_ACK or self._connect_rx_named
            return self._short_form_geom(geom, frame if named else None)
        if self._short_control_tx:
            return _SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS
        tier = self._peer_tier
        if _SHORT_CONTROL_RUNG in self.rungs and tier is not None and tier <= TIER_SHORT:
            # H-ctl: lean control sized by the peer's command -- the 4.16 s short frame where the
            # path carries it, not rung 5's 17.7 s frame built for -17 dB.
            return _SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS
        # Lean control on rung-5 down to −17; drop to rung-6 below −17, or whenever
        # rung 5 is not on this session ladder (a rung-18-pinned deep session).
        deep = tier == TIER_DEEP or _ROBUST_LEAN_RUNG not in self.rungs
        rung = _ROBUST_LEAN_DEEP_RUNG if deep else _ROBUST_LEAN_RUNG
        return rung, _ROBUST_LEAN_BITS

    @staticmethod
    def _short_form_geom(geom: tuple[int, int], frame: Frame | None) -> tuple[int, int]:
        """Rung 7's CONNECT geometry for this frame (4b, `prd_compact_connect_2026-11-29.md` §3.2): the short robust form
        in the 96-bit block where the frame re-encodes losslessly, else the 232-bit block (``frame`` None: a CONNECT_ACK
        answering a call to anyone, whose caller could not check it). Other rungs unchanged."""
        if int(geom[0]) != _SHORT_CONTROL_RUNG:
            return geom
        if frame is not None and frame.short_connect_fits():
            return _SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS
        return _SHORT_CONTROL_RUNG, _ROBUST_CONNECT_BITS

    def _connect_tiers(self) -> list[tuple[int, int]]:
        """H-ctl's CONNECT ladder on THIS session's rungs, shortest first; rung 6's always last."""
        tiers = [g for g in _CONNECT_TIERS if g[0] in self.rungs]
        return tiers or [(_ROBUST_CONNECT_RUNG, _ROBUST_CONNECT_BITS)]

    def _connect_tier(self) -> tuple[int, int]:
        """The geometry of this end's next robust CONNECT: one tier deeper per attempt keyed."""
        tiers = self._connect_tiers()
        return tiers[min(self._connect_attempts, len(tiers) - 1)]

    def cold_start_airtime_s(self) -> float | None:
        """The first-window price, before the peer has been heard (`TurnConfig.cold_start_...`).

        The reply to the CONNECT this end keyed last, since the responder answers on the
        geometry it heard -- the coherent anchor's frame after a coherent CONNECT, the tier's own
        geometry after a robust one -- as ARDOP sizes each connect repeat to its reply. Before any
        CONNECT (a responder), the longest frame, as before."""
        if not self._robust_control_available:
            return None
        worst = max(self.rung_worst_frame_airtime_s(r) for r in self.rungs)
        if self._last_connect_geom is None:
            return worst
        if self._last_connect_geom == "coherent":
            return float(self.link(self.anchor).frame_airtime_s)
        geom = self._last_connect_geom
        if tuple(geom) == (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS):
            # A short call may be answered in the 232-bit block (an answer that does not fit the short form).
            geom = (_SHORT_CONTROL_RUNG, _ROBUST_CONNECT_BITS)
        return float(self._robust_ctl_link(*geom).frame_airtime_s)

    @staticmethod
    def _below_coherent_floor_deep(snr_db: float | None) -> bool:
        """Below the rung-5 lean-control threshold of −17 dB@4k — drop lean control to
        rung-6. Unknown SNR keeps the faster rung-5 (conservative airtime; a genuinely −20 path
        still delivers CONNECT/DATA on rung-6 and the OLLA/retry loop corrects)."""
        return snr_db is not None and np.isfinite(snr_db) and float(snr_db) < _DEEP_LEAN_BELOW_DB

    _UNSET = object()

    def _rung_for(self, snr_db: float | None, doppler_hz=_UNSET, keyer: str = "self",
                  exclude: frozenset = frozenset()) -> int:
        """The rung a wire report of ``snr_db`` commands — ONE deterministic map, both ends.

        ``keyer`` names whose transmission the rung is for: ``"self"`` (the rung we key, our own
        :attr:`drive_calibrated`) or ``"peer"`` (the rung we predict the peer keys, its advertised
        ``CAP_CALIBRATED_DRIVE``). Rung 15 needs the transmitter's calibrated drive, so the bit
        must be the transmitter's at BOTH ends for the map to stay one map.

        No outer-loop offset is added here, deliberately (WS2.y). The receiver has already
        folded its own OLLA offset into the number it reported, so the sender maps the wire
        value as-is and the receiver predicts with the same map on the same value. Adding each
        station's private offset here made two maps and lost a clean burst on air
        (`docs/bench_results/timed_turn_protocol_2026-09-13.md`). ``doppler_hz`` defaults to
        :attr:`_path_doppler`, this end's own measurement of the path as its commands carry it."""
        if doppler_hz is AdaptiveLink._UNSET:
            doppler_hz = self._path_doppler
        if not self.adaptive or snr_db is None or not np.isfinite(snr_db):
            return self.anchor
        # regime="slow", and that is not a convenience default -- it is the only regime the
        # coherent ladder has. EVERY coherent rung declares regimes={"slow"}; only the floor
        # rungs carry "fast". So there is no operating point that is both fast-fading-capable
        # and keyable in a live session (the floor rungs run 162-5184 s per frame). A
        # coherent session is therefore a slow-path session by construction, and on a
        # genuinely fast-fading path this link has nothing to offer -- which is a real gap in
        # the ladder, surfaced by consolidating rather than created by it. It stayed hidden
        # while the live stations pinned their rung and never asked the controller.
        # `doppler_hz` still gates the good-channel rungs inside the slow regime; unknown
        # Doppler keeps them locked, which is the conservative direction.
        try:
            # `_select_corrected`: select at an SNR that is ALREADY corrected — the receiver's
            # report — without touching `_ctl.snr_offset_db`, which is now this station's
            # receive-side OLLA state and reaches the peer only through what we report.
            calibrated = self.drive_calibrated if keyer == "self" else self.peer_drive_calibrated
            family = self.family_calibrated if keyer == "self" else self.peer_family_calibrated
            names = frozenset(DEFAULT_LADDER[r].name for r in exclude if 0 <= r < len(DEFAULT_LADDER))
            point = self._ctl._select_corrected(float(snr_db), False, doppler_hz,
                                                drive_calibrated=calibrated, exclude=names,
                                                family_calibrated=family)
        except ValueError:
            return self.anchor
        return self._ladder_index.get(point.name, self.anchor)

    @property
    def fade_fallback_rung(self) -> int | None:
        """The pre-agreed robust rung to JUMP to when a run of silence says the rung is dead.

        C1 S2, owner gate 2026-09-25. A fade's only signature is silence -- no rung, no
        ``burst_len``, nothing the receiver can count -- so ``observe_silence`` steps the reported
        SNR down one ``olla_step_db`` per silent window. Measured, that walk cannot arrive: 0.5 dB
        against a 7-window give-up budget is 3.5 dB of authority, and the anchor's floor is
        11.0 dB above rung 4/7's. The controller reaches a robust rung in none of four `sim`
        arms, including a static -15 dB channel with two rungs at FER 0.000 sitting unused
        (`docs/bench_results/c1_the_descent_budget_2026-09-25.md`). So after
        ``fade_fallback_after_silent_windows`` consecutive silent windows the sender stops
        stepping and keys the shallowest robust rung it has.

        ``None`` when the run is too short, or when the ladder carries no robust rung at all --
        which is the configuration every hardware session has run in, and the reason an earlier
        claim that "the selector never reaches for a robust rung" was retracted as vacuous.
        Shallowest is first: ``session_rungs()`` orders the robust family by floor depth
        (20 -> 21 -> 19 -> 16 -> 17 -> 18), so the jump is the smallest one that leaves the
        coherent family rather than a dive to the deepest crawl rung.
        """
        if not self._s2_enabled:
            return None
        own = self._fade_rung_at(int(self._ctl.fade_fallback_after_silent_windows))
        mirror = self._peer_fade_mirror()
        if own is None:
            return mirror
        if mirror is None:
            return own
        # The deeper of the two, by floor (the walk order below skips rungs, so it cannot rank them).
        return min((own, mirror), key=lambda r: DEFAULT_LADDER[r].snr_floor_db)

    def _peer_fade_mirror(self) -> int | None:
        """The peer's own fallback rung, matched — because a half-dead link looks fine from one end.

        **The second deviation from the PRD's S2, and the one without which none of it delivers.**
        Measured on the C1 arm: once the sender falls back to rung 7 its DATA arrives at FER
        0.000, and the session still completes nothing, because the RECEIVER goes on answering on
        rung 3 where FER is 1.000 — its acknowledgements die and the sender learns nothing. The
        receiver never triggers its own fallback for the very reason it is the receiver: it is
        hearing fine, so ``note_decode`` resets its silence run every window (measured runs of
        [5, 2, 3] against the sender's single run of 25). Its transmit rung meanwhile is pinned by
        a peer report that cannot be refreshed, since the sender hears nothing to report with.

        Silence is therefore the wrong trigger for the end that still hears. The right evidence is
        already on the wire and needs no new field: every frame carries ``rate_idx``, so a station
        that decodes a frame sent from a robust rung knows its peer has descended, and a path bad
        enough to force that one way is not usually healthy the other. So match it.

        Only ever mirrors a rung this ladder actually has, and only a robust one — a peer on a
        coherent rung says nothing about a fade.
        """
        if not self._s2_enabled:
            return None
        r = self._peer_tx_rung
        if r is None or r not in self.rungs:
            return None
        if not (0 <= r < len(DEFAULT_LADDER)) or DEFAULT_LADDER[r].mode != "robust":
            return None
        if self.__dict__.get("_peer_obeyed", False):
            # A frame on a rung our own report commanded says the peer obeyed, not that it fell back (owner 2026-11-11,
            # 2d): at the rung 10/8 boundary of a -2 dB path the peer keyed the rung 8 we commanded, the mirror read a
            # fade, and the 900 s hold kept this end on rung 8 for the session (stack-sim 1183 s; protosim static -2 dB
            # 555 bps against 636 with no mirror). Both ends compute the commanded rung from the same report. Only a
            # report of a path we were hearing counts: matched against every commanded rung, a report decayed by
            # silence met the peer's real fallback and the mirror missed the fade (fade -6 dB 14/16, 1200 s 0/16).
            return None
        if self.mirror_release_on_rx_snr and self.mirror_release_within_robust \
                and self.mirror_release_to_measured and not self._rx_says_coherent():
            # A release inside the robust family is a move UP to the rung our measurement selected
            # (`_rx_shallower_rung`), still robust: mirror THAT rung rather than releasing to the
            # peer's report, which a deaf peer cannot have refreshed.
            # Only where the peer's report would hand the rung to the COHERENT family: there the
            # report is the stale one (a deaf peer decays it slowly) and our fresh measurement says the
            # path is still robust-deep. A peer commanding a robust rung is fresh; release to it as
            # shipped (the first form, which mirrored the measurement here too, cost the robust-only
            # static sessions up to 0.76x, `s2r8_strand_2026-10-16.md`).
            q = self._rx_shallower_rung(r)
            p = self._commanded_rung
            if q is not None and 0 <= p < len(DEFAULT_LADDER) and DEFAULT_LADDER[p].mode != "robust":
                return q
        if self.mirror_release_on_rx_snr and (
                self._rx_says_coherent()
                or (self.mirror_release_within_robust and self._rx_says_shallower_than(r))):
            # The release (off by default). Both ends mirroring each other is self-sustaining:
            # the mirror's only exit is the peer leaving the robust family, which the peer's own
            # mirror prevents, so after a fade lifts both sat on rungs 6/7 for 400-650 s at
            # +6 dB. The mirror's premise is reciprocity -- a path bad one way is bad the other --
            # and the same premise releases it: our FRESH measurement of the peer's frame (the
            # peer's report of us may be stale; that is why the mirror exists) says coherent.
            return None
        return r

    def _rx_says_shallower_than(self, rung: int) -> bool:
        """Would our own measurement of the last decoded peer frame, taken ``up_hysteresis_db`` worse,
        still select a rung whose floor is above ``rung``'s, i.e. say the path carries more than the
        rung being mirrored?

        A release is an upward move, so it takes the controller's own margin for one, applied to
        the measurement rather than to a floor. Selecting at ``snr - up_hysteresis_db`` keeps one
        noisy report at -20 dB from releasing rung 6's mirror into rung 5 (which cost 8% there)
        and still releases where the selected rung sits within 1 dB of its own floor (a floor
        clearance test did not: with the robust floors re-declared it held a crawl rung at -5 dB;
        `mirror_release_refined_2026-10-13.md`, which supersedes `mirror_lock_2026-10-12.md`'s form)."""
        snr = self._last_rx_snr
        if snr is None or not np.isfinite(snr):
            return False
        q = self._rung_for(float(snr) - float(self._ctl.up_hysteresis_db), keyer="peer")
        if not (0 <= q < len(DEFAULT_LADDER)):
            return False
        return float(DEFAULT_LADDER[q].snr_floor_db) > float(DEFAULT_LADDER[rung].snr_floor_db)

    def _rx_shallower_rung(self, rung: int) -> int | None:
        """The robust rung :meth:`_rx_says_shallower_than` found, or ``None``: what our measurement of
        the last decoded peer frame, taken ``up_hysteresis_db`` worse, selects when that rung is
        robust and shallower than ``rung``. A coherent selection is the other release's business
        (:meth:`_rx_says_coherent`) and returns ``None`` here."""
        snr = self._last_rx_snr
        if snr is None or not np.isfinite(snr):
            return None
        q = self._rung_for(float(snr) - float(self._ctl.up_hysteresis_db), keyer="peer")
        if not (0 <= q < len(DEFAULT_LADDER)) or q not in self.rungs:
            return None
        if DEFAULT_LADDER[q].mode != "robust":
            return None
        if float(DEFAULT_LADDER[q].snr_floor_db) > float(DEFAULT_LADDER[rung].snr_floor_db):
            return q
        return None

    def _rx_says_coherent(self) -> bool:
        """Does our own measurement of the last decoded peer frame select a coherent rung?"""
        snr = self._last_rx_snr
        if snr is None or not np.isfinite(snr):
            return False
        r = self._rung_for(float(snr), keyer="peer")
        return 0 <= r < len(DEFAULT_LADDER) and DEFAULT_LADDER[r].mode != "robust"

    @property
    def _s2_enabled(self) -> bool:
        """C1 S2 is on at N=3 (owner gate 2026-09-26); ``fade_fallback_after_silent_windows = 0``
        disables it entirely.

        Every S2 entry point goes through this, the mirror included, so "off" means the shipped
        behaviour is byte-identical to the tree before S2 existed rather than merely unlikely to
        fire.
        """
        return int(self._ctl.fade_fallback_after_silent_windows) > 0

    @property
    def has_fade_fallback(self) -> bool:
        """Can this end's silence take it to a robust rung (C1 S2 on, a robust rung on the ladder)?

        H-overlap rule Y (deleted at the v8 flip) leaned on it: a confirmed responder
        stays silent on its own silence only where the initiator's fade fallback can move a dead
        rung. Without one the responder's recovery report is the only way down, and under Y the
        initiator re-flew a dead commanded rung until it gave up (`sim`, 2026-10-25,
        `test_g4_a_failing_rung_once_left_is_never_re_commanded` on a coherent-only ladder)."""
        return self._s2_enabled and bool(self._robust_ladder())

    def _robust_ladder(self) -> list[int]:
        """This session's robust rungs, shallowest first. Empty when the ladder carries none."""
        return [r for r in self.rungs
                if 0 <= r < len(DEFAULT_LADDER) and DEFAULT_LADDER[r].mode == "robust"]

    def _fade_walk(self) -> list[int]:
        """The order S2's descent steps through: ONE crossing between block sizes.

        A sender cannot change block size inside a fade without an acknowledgement the fade withholds
        (the re-cut needs one; `c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`). So the walk
        takes the 972-bit robust rungs shallowest-first, then crosses ONCE into the 96-bit family, and
        only into its rungs DEEPER than the deepest 972-bit rung. Rung 14 (2026-10-14, k = 972 at
        -14.4) sits below rung 4 (k = 96, -11.9) by floor, so a plain floor order crossed twice
        (19 -> 16 -> 26): traced as a lost session on a fade to -6 dB. Rung 4 leaves the walk (it is
        shallower than rung 14 and adds no depth) but stays in every listen set
        (:attr:`fade_listen_rungs` reads :meth:`_robust_ladder`)."""
        robust = self._robust_ladder()
        big = sorted((r for r in robust if (DEFAULT_LADDER[r].block_bits or 0) >= 972),
                     key=lambda r: -DEFAULT_LADDER[r].snr_floor_db)
        deepest_big = min((DEFAULT_LADDER[r].snr_floor_db for r in big), default=float("inf"))
        small = sorted((r for r in robust if (DEFAULT_LADDER[r].block_bits or 0) < 972
                        and DEFAULT_LADDER[r].snr_floor_db < deepest_big),
                       key=lambda r: -DEFAULT_LADDER[r].snr_floor_db)
        return big + small

    def _fade_rung_at(self, first_at: int) -> int | None:
        """The fallback rung for the current run of silence, deepening as the run continues.

        **A deviation from the PRD's S2, forced by measurement.** S2 as written jumps to "the
        shallowest robust rung" and stops. Measured on the model-free C1 arm
        (`fade+6-to--6@10s`, `p_loss = 0`), that reaches rung 8 in 16 of 16 seeds -- the descent
        itself works, against 0 of 16 before -- and still delivers nothing, because the scenario
        settles at **-6 dB** while rung 8's floor is **-2.0**. The shallowest robust rung is no
        refuge from a fade deeper than its own floor, and silence carries no depth information,
        so a single jump cannot know whether it landed far enough.

        Deepening answers that without needing an estimate: each further run of
        ``fade_fallback_after_silent_windows`` silent windows steps one deeper through the robust
        family in `session_rungs()` order (20 -> 21 -> 19 -> 16 -> 17 -> 18, by floor). A fade the
        first step clears costs one step; a deeper one costs more airtime and still arrives. It
        terminates at the deepest rung rather than cycling, and the give-up budget bounds how many
        steps are reachable -- so the worst case is the deepest rung, or the session ending, which
        is what happened before any of this existed.
        """
        if not self._s2_enabled:
            return None
        run = self._consecutive_silent
        u_at = int(getattr(self._ctl, "fade_fallback_after_unanswered_bursts", 0))
        if u_at > 0 and self._unanswered >= u_at:
            # An unanswered run arms the walk's first step at its own threshold, then deepens at the same step.
            run = max(run, first_at + self._unanswered - u_at)
        if run < first_at:
            return None
        # DOWNGRADE ONLY (Mercury's element 2, and the PRD says so). The robust ladder is ordered
        # shallowest-first, so walking it from index 0 moves a station that is ALREADY on a deep
        # robust rung to a shallower one -- a fallback upward, into a rung the path has just been
        # shown not to carry. Caught by the suite: a robust-only session at -17 dB flying rung 5
        # fell back to rung 4, whose floor is -11.0, and took 34 key-downs to 44. So the walk
        # starts below whatever the controller would otherwise fly, never above it.
        base = self._commanded_rung                            # no recursion: the un-faded choice
        base_floor = (DEFAULT_LADDER[base].snr_floor_db
                      if 0 <= base < len(DEFAULT_LADDER) else float("inf"))
        deeper = [r for r in self._fade_walk()
                  if DEFAULT_LADDER[r].snr_floor_db < base_floor]
        if not deeper:
            return None
        step = max(1, int(self._ctl.fade_fallback_after_silent_windows))
        return deeper[min((run - first_at) // step, len(deeper) - 1)]

    @property
    def fade_listen_rung(self) -> int | None:
        """The robust rung the receiver should be READY for, one window before the sender jumps.

        C1 S2's receiving half. Both ends see the same silence -- the sender is not hearing acks
        and the receiver is not hearing data -- so both counters rise together and the two could
        in principle switch on the same window. In principle is not good enough: if the receiver
        is even one window behind, the first fallback burst arrives at a station still listening
        for the anchor, on a plan that does not contain the rung and with a ceiling priced at
        ~7 s against a 13.26 s frame. That window is lost and the run continues.

        So the receiver arms at ``M - 1`` and the sender jumps at ``M``: listen early, key late.
        Arming costs a pass on a window that already decoded (the plan stops at the first rung
        that hears) and a wider listen CEILING, which is a bound rather than a fixed record
        length -- a streaming receiver replies the moment the burst resolves.
        """
        rungs = self.fade_listen_rungs
        return rungs[0] if rungs else None

    @property
    def fade_listen_rungs(self) -> tuple[int, ...]:
        """Every robust rung, once a run of silence has begun. The receiver cannot narrow it.

        Two narrower versions of this were wrong, and the second failure is the interesting one.
        Arming only the NEXT rung missed the burst for one window in three. Arming the current
        and next pair looked right in isolation and still failed end to end, because **the two
        ends' silence counters diverge**: measured on the C1 arm, the sender counted a run of 25
        consecutive silent windows while the receiver's longest run was 5, so the sender had
        walked to rung 7 while the receiver was armed for 20/21. Any scheme that derives the
        rung from each end's OWN count inherits that divergence, and the counts cannot agree --
        a sender hearing no acks and a receiver hearing no data are counting different events.

        So the receiver does not guess how far the peer has walked; it listens for all six. The
        passes are appended after the ordinary ones and a plan stops at the first rung that
        hears, so this costs nothing on a window that decodes normally. On a window that decodes
        nothing -- the only kind that arms it -- there is no successful decode being delayed, and
        the cost is bounded by the robust family being six rungs.
        """
        if not self._s2_enabled:
            return ()
        if getattr(self, "y_listen_all", False):
            # Silent-turn research (Yr, `prd_silent_turn_2026-12-02.md`): the answering end never keys its own fallback,
            # and the caller's polls keep resetting this end's silence run, so a run-armed listen missed the caller's
            # blind walk (stream fuzzer, -18 dB fade, seed 1: polls heard, every rung-8 DATA missed). Under Y the
            # answering end listens on every robust rung while the path is robust.
            return tuple(self._robust_ladder())
        step = max(1, int(self._ctl.fade_fallback_after_silent_windows))
        if self._consecutive_silent < max(1, step - 1):
            return ()
        return tuple(self._robust_ladder())

    @property
    def drive_calibrated(self) -> bool:
        """We key at a calibrated drive, so the rungs WE transmit may include rung 15."""
        return bool(self._ctl.drive_calibrated)

    @drive_calibrated.setter
    def drive_calibrated(self, on: bool) -> None:
        self._ctl.drive_calibrated = bool(on)

    @property
    def family_calibrated(self) -> bool:
        """We key our coherent family at a calibrated drive (CONNECT bit 3), so the rungs WE transmit may include rung 0."""
        return bool(self._ctl.family_calibrated)

    @family_calibrated.setter
    def family_calibrated(self, on: bool) -> None:
        self._ctl.family_calibrated = bool(on)

    @property
    def reply_sized_search(self) -> bool:
        """H-dack20: the detected-ACK search is sized from the measured reply time (:class:`DackPhy`)."""
        return bool(getattr(self.dack_phy, "reply_sized_search", False))

    @reply_sized_search.setter
    def reply_sized_search(self, on: bool) -> None:
        self.dack_phy.reply_sized_search = bool(on)

    @property
    def _peer_tx_rung(self) -> int | None:
        """The rung the peer was last heard keying on (C1 S2; set by `absorb_window`)."""
        return self.__dict__.get("_peer_tx_rung_v")

    @_peer_tx_rung.setter
    def _peer_tx_rung(self, rung: int | None) -> None:
        # Whether the peer obeyed is decided when its frame is heard, against the reports sent before it: the report a
        # burst of ours carries moves `_fresh_report_rungs` inside `transmit`, after `refit_for_rung` cut the burst, and
        # re-read there it turned an obeyed frame into mirror evidence and the transmit rung under a cut burst (protosim
        # static -15 dB, seed 8: a burst cut for rung 4's 448-bit block reached rung 5, k = 96, and raised).
        self.__dict__["_peer_tx_rung_v"] = rung
        self.__dict__["_peer_obeyed"] = rung is not None and rung in self.__dict__.get("_fresh_report_rungs", ())

    @property
    def tx_rung(self) -> int:
        """Rung we transmit at: chosen from what the peer measured on our path.

        Overridden by :attr:`fade_fallback_rung` during a run of silence (C1 S2). Routed through
        this one property deliberately: ``tx_k``, ``tx_max_burst_frames`` and ``tx_on_anchor_fs``
        all read it, so the session re-cuts to the fallback rung's block and burst capacity and
        ``transmit`` keys it, from a single decision rather than four agreeing ones.
        """
        fb = self.fade_fallback_rung
        if fb is not None:
            return fb
        return self._commanded_rung

    @property
    def _commanded_rung(self) -> int:
        """The rung the peer's newest command names (frame v9: its receiver maps its own report with `_rung_for`, the
        rung v8's sender mapped the same report to), the anchor before any command."""
        if not self.adaptive or self._peer_cmd is None or int(self._peer_cmd[0]) not in self.rungs:
            return self.anchor
        return int(self._peer_cmd[0])

    def command_for(self, snr_q: int, report_doppler_q: int) -> tuple[int, int, int | None]:
        """The command a frame reporting ``snr_q`` carries: (rung, count code, control tier). The rung is the one map's
        for the report and its Doppler (`_rung_for`, the peer's drive), v8's sender's choice from the same bytes; the
        count the rung's full turn (`_full_turn_frames`), rounded up to the wire code so the sender's own turn binds;
        the tier H-ctl's rule on the same report (`control_tier`), the tier v8's sender read off it
        (`docs/bench_results/v9_r3_step1_2026-11-26.md`)."""
        return self._command(snr_q, report_doppler_q)[:3]

    def _command(self, snr_q: int, report_doppler_q: int) -> tuple[int, int, int | None, bool]:
        """:meth:`command_for` and whether the dead-rung ledger moved its rung off the report's map."""
        snr = dequantize_snr(snr_q)
        dop = _dq_doppler_or(report_doppler_q, self.shared_doppler_hz)
        if dop is None:
            dop = self._own_doppler_operand()
        # Rate control revision 3 step 2, the narrower form (owner 2026-11-27; ported 2026-11-29 for BACKLOG 2s): the map's
        # rung over the rungs this end's dead-rung ledger has not killed (`_commanded_for`).
        rung, moved = self._commanded_for(snr, dop)
        probe = False
        # 2ag A1: the newest reading came off the peer's robust family, so any coherent rung or tier it names crosses.
        crossing = (snr is not None and bool(np.isfinite(snr)) and self._last_rx_rung is not None
                    and DEFAULT_LADDER[self._last_rx_rung].mode == "robust")
        limp_peer = not self.peer_family_calibrated
        if (not moved and crossing and DEFAULT_LADDER[rung].mode != "robust"
                and (self._last_cmd_sent is None or limp_peer)):
            # The margin, but never across the family line: a coherent rung priced on a robust read stays coherent, at
            # the largest margin up to the offset that keeps it so. Unclamped, a -1.2 dB call priced -6.2 dB and
            # commanded one rung-7 frame (25.6 s) where the map's rung 10 was right (`wgn0`, `connect_4b_2026-11-28.md`).
            # C-ref priced only a session's first command so (START_MARGIN_DB); A1 prices every crossing, at the
            # keyed gap, and keeps C-ref's one-frame probe for the first command and for a limp peer's every one.
            m = float(FAMILY_CROSSING_OFFSET_DB)
            while m > 0.0:
                r = self._rung_for(float(snr) - m, dop, keyer="peer")
                if DEFAULT_LADDER[r].mode != "robust":
                    rung = r
                    break
                m -= 0.5
            probe = True
        # A dark receiver asks for the slower rung (PACTOR's CS5, VARA's ACK3, Mercury's dead rung: the receiver steps
        # the sender down): where this end's own S2 walk, armed by its silence or its unanswered bursts, names a rung
        # deeper by floor than the map's, the command names the walk's rung. Without it a receiver hearing nothing
        # commanded from its last reading, held from before the fade (+6 dB: rung 3, then 10), and a sender that heard
        # one of its replies keyed that stale coherent rung at -13 dB (protosim fade-13-vanish@300s, seed 4,
        # `docs/bench_results/rc_alpha_2026-11-28.md`). The receive plan follows, since it listens on the rung commanded.
        own = self._fade_rung_at(int(self._ctl.fade_fallback_after_silent_windows)) if self._s2_enabled else None
        if own is not None and DEFAULT_LADDER[own].snr_floor_db < DEFAULT_LADDER[rung].snr_floor_db:
            rung = own
        robust_before = self._last_cmd_tier is not None and self._last_cmd_tier >= TIER_SHORT
        if moved and snr is not None:
            # The ledger moved the rung off the report's map: the report is stale for this direction, so its tier
            # reads the commanded rung's floor where that is lower (`docs/bench_results/v9_r3_step2_2026-11-26.md` 22:42).
            snr = min(float(snr), float(DEFAULT_LADDER[rung].snr_floor_db))
        full = self._full_turn_frames(rung)
        if probe and START_PROBE_S is None:
            full = 1
        elif probe and START_PROBE_S:
            fa = float(self.link(rung).frame_airtime_s or 0.0)
            full = min(full, max(1, int(float(START_PROBE_S) // fa) if fa > 0 else 1))
        tier = control_tier(snr, robust_before)
        if crossing and tier == TIER_COHERENT:
            # 2ag A1, the control tier (variant L: a calibrated peer's tier is `main`'s). A limp peer's control stays
            # robust until its coherent frames decode (the data rung's probe re-arms it). WGN 0 s1 of L2: B read A's robust frames at +5.35 dB, commanded the
            # coherent tier, and A's three rung-3 DISCONNECTs arrived near -15 dB, unheard.
            if limp_peer:
                tier = TIER_SHORT
        return rung, count_code(full), tier, moved

    def _now(self) -> float | None:
        return float(self.clock()) if self.clock is not None else None

    def _own_doppler_operand(self) -> float | None:
        """G1 D2 (owner 2026-12-08, `prd_g1_receiver_doppler_2026-12-08.md`): this end's own Doppler reading as the
        command's operand where the peer's report carries none. It stands only once the last two receive windows each
        decoded two or more coherent frames, read a Doppler, and agree within 0.05 Hz: PACTOR's consecutive-good count
        before a step up, put on the Doppler gate's input. The larger reading is returned, so the gate compares the worse
        of the two with each rung's cap. Measured: OD1-OD4 hold, 1.086x at WGN 20-30, no cell below 1.000x (`stack-sim`
        lockstep, `docs/bench_results/g1_d2_2026-12-08.md`)."""
        h = self._own_dop_hist
        if len(h) < 2:
            return None
        (na, a), (nb, b) = h[-2], h[-1]
        if na < 2 or nb < 2 or a is None or b is None or not (np.isfinite(a) and np.isfinite(b)):
            return None
        if abs(float(a) - float(b)) > 0.05:
            return None
        return float(max(a, b))

    def _commanded_for(self, snr_db: float | None, doppler_hz: float | None) -> tuple[int, bool]:
        """The rung this end commands its peer, and whether the ledger moved it: `main`'s one map over the rungs the
        ledger has not killed; where the map's rung is dead, the best rung the map ranks slower than it (Mercury: "a
        dead commanded rung falls to the best slower rung", `prior_art_rate_control_2026-11-25.md` A.4)."""
        rung = self._rung_for(snr_db, doppler_hz, keyer="peer")
        dead = self._ledger.dead_set(self._now()) if self._s2_enabled else frozenset()
        if rung not in dead:
            return rung, False
        bps = DEFAULT_LADDER[rung].info_bps
        out = dead | {r for r in self.rungs if DEFAULT_LADDER[r].info_bps >= bps}
        live = [r for r in self.rungs if r not in out]
        if not live:
            return rung, False
        got = self._rung_for(snr_db, doppler_hz, keyer="peer", exclude=frozenset(out))
        return (got if got in live else min(live, key=lambda r: DEFAULT_LADDER[r].snr_floor_db)), True

    def _full_turn_frames(self, rung: int) -> int:
        """Frames one turn on ``rung`` carries behind one acquisition (:attr:`tx_max_burst_frames` for any rung)."""
        from .turn_layer import n_max
        n = n_max(rung, link=self.link(rung))
        if n:
            return min(n, self.link(rung).max_burst_frames)
        return self.link(rung).max_burst_frames

    @property
    def tx_on_anchor_fs(self) -> bool:
        """True when the rung we would transmit at shares the anchor's sample rate.

        The cold-start re-cut (loop order ingest -> rechunk -> advance, so the first DATA burst
        is cut at the reported rung's block rather than the anchor's) is applied EARLY only when
        this holds -- i.e. across the coherent block boundary (rung 0 k=1458 vs the anchor's 972,
        both 48 kHz), the case it was built for. A cross-fs downshift into the 4 kHz crawl family
        keeps the old post-build ordering: at a rung floor the coherent<->crawl choice flaps on
        measurement noise, and re-cutting early would fly a 4 kHz burst a receiver expecting the
        coherent rung cannot score, where the un-recut anchor block harmlessly keeps it coherent.
        Same-fs is the safe subset; the cross-fs measurement path is a separate, unfinished
        question (`docs/archive/STATUS_2026-10-06.md`).
        """
        return self.link(self.tx_rung).fs == self.link(self.anchor).fs

    @property
    def rx_rung(self) -> int:
        """Rung we expect to receive at: what our newest wire report commands the peer to fly."""
        return self._report_rungs[-1]

    def slots_for_span(self, span_s: float):
        """``rung -> decode slots`` for a capture ``span_s`` long, for ``receive(slots_at=...)``.

        Each pass is sized on ITS rung's burst geometry (:meth:`arq.phy.RungLink.slots_in_span`),
        not the newest command's. The crossing burst flies the PREVIOUS command, and a faster
        previous rung packs more frames into the span than :attr:`rx_rung` has slots, so a count
        sized at :attr:`rx_rung` never decodes the burst's handoff frame and the window runs to its
        ceiling. Fixed in the streaming receiver 2026-09-15 (on air,
        ``docs/bench_results/ws2_on_air_2026-09-14.md``); the full-window receive (``--legacy-rx``,
        and the wall-clock simulator every protosim window runs through) kept the rx_rung count
        until 2026-10-14, when a 64-QAM top rung exposed it as a 50 s stall
        (``docs/bench_results/top_rung_2026-10-14.md``). One rule, here, for all three callers."""
        span_s = float(span_s)
        return lambda rung: self.link(rung).slots_in_span(span_s)

    @property
    def rx_rungs(self) -> tuple[int, int]:
        """(newest, previous) distinct rungs our wire reports commanded — the two decode passes.

        The second is the crossing burst: our newest report was lost (or has not reached the peer
        before it built its burst), so it still flies the previous command. Before a second
        distinct report exists the previous command is the anchor — what "no report" commands —
        which is today's anchor rescue exactly. Equal elements mean one pass."""
        newest = self._report_rungs[-1]
        prev = self._report_rungs[-2] if len(self._report_rungs) >= 2 else self.anchor
        return newest, prev

    def rx_pass_plan(self, expect_control: bool = False) -> tuple[int, ...]:
        """The distinct rungs :meth:`receive` decodes at, in order, stopping at the first that hears.

        Control keeps the anchor pass first (M7), then the newest commanded rung. Data tries the
        last two commanded rungs (:attr:`rx_rungs`). Whenever neither of those is the anchor, the
        anchor is appended as a third pass (owner gate 2026-09-14, option A). An ACTIVE station
        cannot anticipate the peer's DISCONNECT, which flies the anchor, so without that pass two
        distinct non-anchor commands made every DISCONNECT undecodable. Measured on air in
        sessions 110/111 (``docs/bench_results/ws2_on_air_2026-09-14.md``).

        The plan always contains the anchor, so the third pass costs nothing on a window that
        decodes on pass 1 or 2, and one decode on a window that fails both.

        A robust session appends one more: the rung the peer's lean control will fly
        (:attr:`peer_lean_control_rung`, owner gate 2026-09-18), which the rate command does not
        track. It is last, so it too costs nothing on a window that already decoded; measured over
        64 robust sessions it runs on 12-15 % of windows and takes the worst window from 5 passes
        to 6 (`sim`).
        """
        first, second = (self.anchor, self.rx_rung) if expect_control else self.rx_rungs
        plan = [first] if first == second else [first, second]
        # The peer's MIRROR of us (C1 S2): a peer that hears us on a robust rung answers on that
        # same rung, which our own reports never named. Found on the 0 dB bench (2026-09-29): the
        # FTX-1F mirrored the IC-7300's rung-7 DATA and keyed rung-7 KEEPALIVEs while the
        # IC-7300 listened on its commanded rung 8 -- 4 of 6 replies missed, each costing a
        # 51 s resend cycle. Placed before the anchor pass: the late-reply finding of the same
        # evening makes an early correct pass worth more than the anchor's.
        mir = self._mirror_listen_rung()
        if mir is not None and mir not in plan:
            plan.append(mir)
        if self.anchor not in plan:
            plan.append(self.anchor)
        ctl = self.peer_lean_control_rung
        self._control_pass_rung = None
        if ctl is not None and ctl not in plan:
            plan.append(ctl)
            self._control_pass_rung = ctl
        # C1 S2, receiving half: after a run of silence the peer may have STOPPED stepping and
        # jumped to the shallowest robust rung. That rung is not in `rx_rungs` -- the rate command
        # never named it -- so without this pass the jump is structurally undecodable and the
        # fallback could never work however well the sender chose it. Appended last, so like the
        # anchor and lean-control passes it costs nothing on a window that decodes earlier.
        for fb in self.fade_listen_rungs:
            if fb not in plan:
                plan.append(fb)
        return tuple(plan)

    def _mirror_listen_rung(self) -> int | None:
        """The rung a mirroring peer will answer on: the robust rung we last keyed, else ``None``.

        The exact counterpart of :meth:`_peer_fade_mirror` at the other end -- same S2 switch, same
        "a robust rung this ladder has" test -- so both ends reach the same rung from the same
        wire fact (the ``rate_idx`` we stamped)."""
        if not self._s2_enabled:
            return None
        r = self._last_keyed_rung
        if r is None or r not in self.rungs:
            return None
        if not (0 <= r < len(DEFAULT_LADDER)) or DEFAULT_LADDER[r].mode != "robust":
            return None
        return r

    @property
    def peer_lean_control_rung(self) -> int | None:
        """The rung the peer's robustly-routed LEAN control will fly, or ``None`` if it would not
        route control robustly. Deterministic from our own last wire report, so both ends agree.

        Robust lean control is pinned to a rung by :meth:`_robust_control_target` — 17 above
        -17 dB@4k, 18 below it — and that rung is chosen from the PEER's ``_peer_snr``, which is the
        report WE put on the wire. The rate command is a different map (the ladder's, now a measured
        curve for the crawl rungs), so the two part company over whole bands of report: measured on
        d6e9a52's own rule, a report in -17.0...-16.5 commands rung 6 while control flies 17, and
        any report at or above -10.0 commands rung 4 while control flies 17. A control burst on a
        rung the receiver never tries cannot be heard at any SNR: 62 such bursts in 10 of 64
        robust sessions, one lost session outright, and with the crawl rungs priced on the measured
        surface the bands widen (owner gate 2026-09-18,
        ``docs/bench_results/ws2_on_air_2026-09-14.md``). So the plan carries that rung too. No wire
        change, and no coherent change: the pass is added only where the peer would route control
        robustly at all (`robust_control` negotiated, rung 6 on the ladder, and either robust
        establishment engaged or our report below the coherent control floor).

        Residual, deliberately not covered: a peer that has not yet decoded any frame of ours has no
        report, and :meth:`_below_coherent_floor_deep` then keeps rung 5 whatever we reported. That
        case is measured (8 of head's 11 lost sessions) and is NOT a control-routing failure — those
        sessions die on the DATA rung, and trying rung 5 as well changed no delivery (`sim`, 64
        sessions, ``~/fractor-bench-data/2026-09-17_crawl_surface/control_rung/``).
        """
        if not self._robust_control_available:
            return None
        # Frame v9 (one decider per direction): the tier is no longer predicted from our report; it is the tier we
        # commanded, which the peer keys (`_robust_control_target`, its side).
        tier = self._last_cmd_tier
        if not ((self._robust_engaged and tier is None) or (tier is not None and tier >= TIER_SHORT)):
            return None
        deep = tier == TIER_DEEP or _ROBUST_LEAN_RUNG not in self.rungs
        return _ROBUST_LEAN_DEEP_RUNG if deep else _ROBUST_LEAN_RUNG

    @property
    def _reported_snr(self) -> float | None:
        """The SNR of the newest report we put on the wire (dequantized), ``None`` before any."""
        return self._last_report_snr

    @_reported_snr.setter
    def _reported_snr(self, snr_db: float | None) -> None:
        """Record a report as if keyed (tools/tests steer the expectation through this)."""
        self._note_report(snr_db, self._rung_for(snr_db, self._path_doppler, keyer="peer"))

    def _note_report(self, snr_db: float | None, rung: int, snr_on_wire: bool = True, tier=_UNSET) -> None:
        """A command went on the wire: remember its rung (distinct, newest last), its control tier and the report
        beside it. ``snr_on_wire`` False (a compact frame, frame v9) leaves the report the peer last read standing.
        ``tier`` is the tier the command carried, by default H-ctl's rule on ``snr_db`` (`control_tier`); a frame
        commanding nothing (``None``: no measurement) leaves the last standing, as the peer keeps its last command."""
        if snr_on_wire:
            self._last_report_snr = snr_db
        tier = control_tier(snr_db) if tier is self._UNSET else tier
        if tier is not None:
            self._last_cmd_tier = int(tier)
        if rung != self._report_rungs[-1]:
            self._report_rungs = (self._report_rungs + [rung])[-4:]
        # Every command we put on the wire, the ledger's moves included: the mirror's "the peer obeyed" test reads these
        # (BACKLOG 2v). The skip this replaced was the silence term's (a report decayed by silence could meet the peer's
        # real fade fallback), carried over to the ledger's moves; but a moved command is one we sent, and a peer keying
        # it obeyed. Skipped, the mirror read a peer obeying our ledger-moved rung 4 as its fade fallback and moved our
        # DATA onto rung 4 below its floor (`docs/bench_results/rung4_lock_2v_2026-11-30.md`).
        fresh = getattr(self, "_fresh_report_rungs", ())
        if not fresh or fresh[-1] != rung:
            self._fresh_report_rungs = (tuple(fresh) + (rung,))[-2:]

    @property
    def anchor_bits(self) -> int:
        """Information bits per frame at the anchor rung -- where a session opens.

        Nit-2 fix (Stage-4.5c, prd_robust_mode.md review): this reads the anchor's *actual*
        block size from the built link, so a robust-anchored session (anchor k=96) or any future
        anchor block computes correctly rather than assuming the coherent k=972. Today the
        cold-start invariant keeps the anchor coherent (`session_rungs` puts coherent first,
        `arq/phy.py`), so this returns 972 for a normal session; it is correct *by construction*
        rather than by a hard-coded constant, which is what the review flagged as latent.
        """
        return self.link(self.anchor).k

    # `k` kept as the name TurnSession's constructor and the station read; it is anchor_bits.
    k = anchor_bits

    @property
    def tx_k(self) -> int:
        """Block size of the rung we will transmit at next.

        The session must re-cut its payload to this before building a burst
        (:meth:`arq.turn.TurnSession.rechunk`); the ladder spans two block sizes.
        """
        return self.link(self.tx_rung).k

    @property
    def tx_max_burst_frames(self) -> int:
        """Frames the rung we will transmit at next can carry behind ONE acquisition.

        The travelling companion of :attr:`tx_k`, and for the same reason: the ladder spans
        two burst capacities as well as two block sizes. The coherent rungs re-track timing
        per frame from a single preamble (64); the floor family's acquisition locates exactly
        one frame (1), so a floor "burst" is one frame. A session that re-cuts to ``tx_k``
        without also bounding its burst to this builds a burst the rung cannot key --
        :meth:`arq.phy.RungLink.transmit_burst` rejects it rather than lie about what went
        out. Pass both to :meth:`arq.turn.TurnSession.rechunk`.

        Under the turn layer it is the geometry table's full turn on that rung (:func:`arq.turn_layer.n_max`): the
        blocks one slot holds, robust rungs included.
        """
        return self._full_turn_frames(self.tx_rung)

    @property
    def fs(self) -> float:
        return self.link(self.anchor).fs

    @property
    def capture_fs(self) -> float:
        """The sample rate a station must RECORD at to keep every rung on this ladder decodable.

        The ladder spans two rates -- 48 kHz coherent, 4 kHz robust crawl -- and a half-duplex
        receiver does not know which family the peer keyed until it decodes. Capture is
        therefore asymmetric, and the asymmetry decides the answer (R1 / D-2,
        docs/reference/engineering_review_2026-09-05): :class:`~modem.passband.PassbandModem`
        occupies −120..3120 Hz, so a 4 kHz capture (2 kHz Nyquist) destroys the top half of
        every coherent burst *irreversibly* -- no anchor rescue, no rung re-prediction, no
        offline re-analysis of the dumped window. The robust waveform is two tones at 300/420 Hz
        and survives a 48 kHz capture with zero loss. So: record at the maximum, resample down
        per candidate rung (:meth:`receive`). ``max`` rather than the anchor's rate because the
        anchor is a *cold-start* choice, not a bandwidth bound.
        """
        return max(self.rung_fs(r) for r in self.rungs)

    def rung_fs(self, rate_idx: int) -> float:
        """A rung's sample rate, memoised per process in :data:`_RUNG_FS`: it is the rung's family rate (48 kHz
        coherent, 4 kHz robust) and no link option changes it (`arq/tests/test_rung_fs_memo.py`). Read through a built
        RungLink, :attr:`capture_fs` built all 16 rungs, 0.48 s every session of a long-lived station (2026-11-25)."""
        fs = _RUNG_FS.get(int(rate_idx))
        if fs is None:
            fs = _RUNG_FS[int(rate_idx)] = float(self.link(rate_idx).fs)
        return fs

    def rung_worst_frame_airtime_s(self, rung: int) -> float:
        """The longest single frame the peer can key AT this rung -- DATA or robust control.

        ``rate_idx`` on the wire names the rung, not the message length, and a robustly-routed
        control frame is a DIFFERENT link on the SAME rung: rung 6 carries a 45.804 s crawl
        DATA frame and a 94.764 s 232-bit deep CONNECT. A listen ceiling keyed on the DATA
        figure alone under-sizes the deep CONNECT by 2.07x, so a lost CONNECT_ACK followed by a
        retried CONNECT gets a 45.8 s window for a 94.8 s frame and can never close (todo 0.6 /
        D-12, docs/reference/engineering_review_2026-09-05). This is PACTOR's worst-case-per-mode
        rule: size the window from the slowest thing the mode can emit.

        Coherent rungs are unaffected (no robust control routes to them), so the default ladder's
        numbers are unchanged.

        Raises ``ValueError`` for a rung that is not on THIS link's ladder. The caller is
        `TurnSession._listen_for` pricing a `rate_idx` read off the wire -- a 5-bit field
        against a 19-rung ladder -- and a CRC-valid frame from a longer-ladder peer, or one
        naming a floor rung the live station filtered out (rung v4-15: 5184 s/frame), must fall
        back to the configured constant rather than crash the session or open an 86-minute
        window (R17; final review should-fix).
        """
        if rung not in self.rungs:
            raise ValueError(f"rate_idx {rung} is not on this link's ladder {self.rungs}")
        base = self.link(rung).frame_airtime_s
        if not self._robust_control_available:
            return base
        return max([base] + [self._robust_ctl_link(r, b).frame_airtime_s
                             for (r, b) in self._robust_control_rx_candidates() if r == rung])

    @property
    def tx_frame_airtime_s(self) -> float:
        """Worst-case airtime of one frame at the rung we will transmit at next.

        The third fact about the same rung, travelling with :attr:`tx_k` and
        :attr:`tx_max_burst_frames` into :meth:`arq.turn.TurnSession.rechunk`: block size,
        burst capacity and frame airtime all change together when the ladder moves, and a
        session that updates only the first two sizes its bursts against the anchor's 1.317 s
        while keying a 14.6 s crawl frame (todo 0.6)."""
        return self.rung_worst_frame_airtime_s(self.tx_rung)

    # ---- telemetry ------------------------------------------------------ #
    def on_peer_report(self, snr_db: float | None, command: tuple | None) -> None:
        """Absorb the peer's report of the path our transmission has to cross, and its command (frame v9: the rung,
        count and control tier its receiver decided for us; ``None`` keeps the last). The report is information."""
        before = self.tx_rung
        if snr_db is not None and np.isfinite(snr_db):
            self._peer_snr = float(snr_db)
        if command is not None:
            tier = command[2] if len(command) > 2 else None
            self._peer_cmd = (int(command[0]), int(command[1]), None if tier is None else int(tier))
        now = self.tx_rung
        if now != before:
            self.rung_changes += 1
        if now != self._cmd_rungs[-1]:
            self._cmd_rungs = (self._cmd_rungs + [now])[-4:]

    def observe_delivery(self, delivered: int, lost: int) -> float:
        """Drive the OLLA outer loop from a RECEIVED burst's outcome. Returns the working offset.

        The rate controller (`_ctl`) seeds each rung's FER from the measured surface, which is a
        prediction, not the path. This closes the loop the incumbents all close (PACTOR speed
        levels, VARA ACK2/ACK3, Mercury OLLA — `docs/reference/prior_art_arq.md`). Since WS2.y it
        closes it on the RECEIVE side, the way PACTOR and VARA do: ``delivered`` is the frames of
        the peer's burst we decoded, ``lost`` the rest of its announced ``burst_len`` (frame v4).
        The offset this moves is folded into the SNR we REPORT, so it steers the peer's transmit
        rung through the one shared map and never splits our expectation from its choice.

        That is also a cleaner signal than the sender-side feed it replaces, which billed a
        timeout as ``len(_sent)`` losses and so conflated a lost ACK with a lost DATA burst.

        Corrects the rung the burst was decoded at, with the raw SNR measured on it. A no-op until
        a window has decoded something. A window that decoded NOTHING carries no rung and no
        measurement; that case is :meth:`observe_silence`.
        """
        if self._last_rx_rung is None or self._last_rx_snr is None:
            return self._ctl.snr_offset_db
        point = DEFAULT_LADDER[self._last_rx_rung]
        return self._ctl.observe_window(delivered, lost, point=point, snr=self._last_rx_snr,
                                        doppler=self._path_doppler)

    def observe_silence(self) -> float:
        """An expected in-session window decoded nothing: count it for S2's walk. The report does not move.

        Until rate control revision 3 step 2 this also stepped the reported SNR down 0.5 dB a window (the silence term),
        so a receiver that commanded a rung the path cannot carry stopped commanding it. That job is the dead-rung
        ledger's now (`arq.dead_rungs`, fed per window by :func:`_feed_ledger`): the window bills the commanded rung one
        lost frame (owner 2026-11-27, `docs/bench_results/v9_r3_step2_2026-11-26.md`). The silence run stays as S2's
        trigger. The caller must only invoke it inside an established session (:func:`absorb_window`)."""
        self.silence_steps += 1
        self._consecutive_silent += 1
        return self.olla_offset_db

    def observe_unanswered(self, n: int) -> None:
        """The session's run of DATA bursts the peer heard us send and answered with nothing (`TurnSession.
        unanswered_bursts`): the fade fallback's evidence for the end that still hears.

        Silence never comes to that end, so its fallback never armed: a fade that left the peer deaf to us pinned us to
        the rung its last report commanded, and the mirror released back to that report because our own measurement of
        the peer said coherent (`prd_data_unit_2026-10-11.md` §6.9, fade to 0 dB: seven unanswered bursts on rung 13,
        then a give-up). ARDOP and PACTOR lower the sender's rate after repeated failures whatever it hears; this arms
        the same walk after `fade_fallback_after_unanswered_bursts` of them (§6.10)."""
        self._unanswered = max(0, int(n))

    def note_decode(self, rung: int | None, n_frames: int = 1) -> float:
        """An own-session window decoded at ``rung``: the silence run ends (S2's trigger restarts). The ledger reads the
        decode itself (:func:`_feed_ledger`)."""
        self._note_decode_family(rung)
        self._consecutive_silent = 0
        return self.olla_offset_db

    def _note_decode_family(self, rung: int | None) -> None:
        """A decode on the other waveform family (coherent <-> robust) resets the report's corrections (2k, 2a).

        ARDOP resets its quality average on every mode shift, so the first report after a shift becomes the average
        (`prior_art_rate_control_2026-11-25.md` A.3). Here the OLLA offset is learned on one family's FER rows and the
        silence term on one family's rung speeds; carried across, they bias the other family's report for the session,
        since both leak only per decoded frame and a robust frame is ~20 s. Measured: at a static -4 dB@4k opened at
        +6 dB the receiver read -3.8 dB and reported -5.8 (OLLA -1.0 learned from rung 13's loss at the drop, the
        silence term -1.0 that only a decode as fast as rung 13 clears), so the map commanded one-block rung-9 turns
        (`docs/bench_results/rc_alpha_2026-11-28.md`, `sim`)."""
        if rung is None or not (0 <= rung < len(DEFAULT_LADDER)):
            return
        family = DEFAULT_LADDER[rung].mode
        if self._decode_family is not None and family != self._decode_family:
            self._ctl.clear_offset()
        self._decode_family = family

    @property
    def olla_offset_db(self) -> float:
        """The reported-SNR correction: FER-driven OLLA, bounded (the silence term went with rate control revision 3
        step 2)."""
        c = self._ctl
        return float(np.clip(c.snr_offset_db, -c.olla_max_offset_db, c.olla_max_offset_db))

    # ---- the air -------------------------------------------------------- #
    #: Gate 13's cap (:data:`_CONTROL_FALLBACK_CAP_RUNG`). A class attribute so a measurement arm
    #: can restore the anchor pin (``None``) without touching the transmit path.
    control_fallback_cap: int | None = _CONTROL_FALLBACK_CAP_RUNG

    def _control_rung(self, frames: list[Frame]) -> int:
        """The rung an all-control burst keys at (owner gate 13, 2026-09-28). In order:

        1. a burst :meth:`transmit` routes robustly -- the robust-session route, or A7 (a)'s short
           frame while a fallback is armed -- keys that route's rung. Reported here so
           ``transmit_rung`` names the rung the radio actually keys (the H6 refit reads it);
        2. CONNECT / CONNECT_ACK keep the anchor. Silence is only counted inside a session
           (:meth:`observe_silence`), so a fallback armed during establishment is either
           impossible or STALE from a session that ended in a fade -- and a stale one would put a
           CONNECT_ACK on a rung the fresh initiator is not listening on;
        3. while S2 has armed a fade fallback, the fallback rung bounded at
           :attr:`control_fallback_cap`. ``fade_fallback_rung`` already folds in
           ``_peer_fade_mirror``, so the end that still hears -- whose ACKs the pin keyed on rung 3
           at FER 1.000 while its own ``tx_rung`` read 19, then 17, then 18 -- follows its peer
           down. In the shipped tree lean control takes the short route at step 1 first, so this
           is reached only with short control switched off (a measurement arm);
        4. otherwise the anchor (M7).

        A ladder without the cap rung keeps the anchor: every measurement behind the gate had
        rung 7 on the ladder, and an uncapped k=96 control rung is the configuration that stopped
        the link recovering (`c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`).
        """
        if self._answer_coherent(frames):
            return self.anchor
        if self._route_control_robust() or self._short_control_for(frames) or self._robust_call(frames):
            return self._robust_control_target(frames[0].type)[0]
        if any(f.type in _ROBUST_CONNECT_TYPES for f in frames):
            return self.anchor
        cap = self.control_fallback_cap
        if cap is None or cap not in self.rungs:
            return self.anchor
        fb = self.fade_fallback_rung
        if fb is None or fb not in self.rungs:
            return self.anchor
        # "Never deeper than the cap" in the walk's own order (`_robust_ladder`, shallowest
        # first), not by comparing floors: rung 4 declares the SAME -11.0 floor as rung 7 but
        # flies the k=96 block, which is the family the cap exists to keep control out of.
        def depth(r: int) -> tuple[float, int]:
            return (-DEFAULT_LADDER[r].snr_floor_db, -DEFAULT_LADDER[r].block_bits)
        if DEFAULT_LADDER[fb].mode == "robust" and depth(fb) > depth(cap):
            return cap
        return fb

    def transmit_rung(self, frames: list[Frame], built_k: int | None = None) -> int:
        """Which rung :meth:`transmit` will key this burst at. Pure — it moves no state.

        Factored out of ``transmit`` for H6: the key-boundary refit
        (:func:`refit_for_rung`) must test the built burst against the capacity of the rung
        that will ACTUALLY carry it, and that is not always ``tx_rung`` — an all-control burst
        is pinned to the anchor (M7) -- or, while S2 has armed a fade fallback, rides that rung
        capped at rung 7 (:meth:`_control_rung`, owner gate 13). Checking against ``tx_rung``
        instead would refit against the wrong cap and leave the raise reachable.

        A DATA burst keys ``tx_rung``, and its ``built_k`` must be that rung's block: a burst cut
        at another k is cut again for it before the key (:func:`refit_for_rung`). A mismatch here
        is a caller that skipped that, and raises (v5 retargeted the burst to a rung carrying its
        old k; deleted with the chunk index, 2026-11-09, `prd_data_unit_2026-10-11.md` §6.7).
        """
        anchorish = [f.type in _ANCHOR_TYPES or f.robust for f in frames]
        rung = self._control_rung(frames) if (frames and all(anchorish)) else self.tx_rung
        if built_k and self.link(rung).k != built_k:
            raise ValueError(f"a burst cut at k={built_k} reached rung {rung} (k={self.link(rung).k}); "
                             "re-cut it first (refit_for_rung)")
        return rung

    def transmit(self, frames: list[Frame],
                 built_k: int | None = None) -> tuple[np.ndarray, int]:
        """Frames -> one key-down of audio, plus the rung it went out on.

        A burst consisting **entirely of control frames** goes out at the anchor — Mercury's
        principle, restored from the pre-consolidation session (the deleted `arq/session.py`
        `control_idx`): signalling must survive when payload cannot. The field failure this
        fixes: three DISCONNECTs at rung 0 (breakpoint ≈ +14 dB) died over a +12.7 dB path
        while rung-v4-4 DATA delivered (`prd_turn_protocol.md` M7). KEEPALIVE is *not*
        anchor-class — it is every other key-down of a transfer and anchoring it costs a
        measured ~13–18 % of goodput (M7 review B); a KEEPALIVE rides the anchor only when
        the session marks it as recovery traffic (`Frame.robust`).

        ``built_k`` — the block size the DATA in ``frames`` was actually cut at
        (``TurnAction.built_k``); it must be the keyed rung's block (:meth:`transmit_rung`). 0 for
        a control-only / IDLE burst (no ladder-cut payload).

        Every frame is stamped with the rung actually keyed (`rate_idx` — a wire field the
        deployed stack previously left at 0, deadening the receiver's re-chunk guard;
        M7 review F).
        """
        anchorish = [f.type in _ANCHOR_TYPES or f.robust for f in frames]
        if any(anchorish) and not all(anchorish):
            # A burst mixing close-critical control with data would silently ride tx_rung
            # and resurrect the field failure. No current emitter builds one (M7 review D);
            # keep it that way loudly.
            raise ValueError("mixed control+data burst: control frames must fly alone")
        # Task 1.8 (mechanism updated, review 2026-08-29; trigger widened, todo 2.5(c)): an
        # outgoing acknowledgement tells the peer where our cumulative frontier is and which
        # frames we are holding past the hole. Post-WS1 the peer no longer RETIRES the held
        # ones (no-renege); it SUPPRESSES them from its next burst (`_build_burst` sends the
        # queue minus `_sack_held`) and the still-owed chunks slide down to fill the low slots.
        # Either the old retire-and-renumber or the new suppress-and-reshuffle changes which
        # codeword lands in slot j, so our slot-keyed accumulators would sum different
        # codewords (the s1+s3 cross-sum).
        #
        # The trigger is "OUR ACKNOWLEDGEMENT STATE CHANGED", not "SACK bits are set". The
        # narrower `seq != 0` test misses the case where the frontier moves while the bitmap
        # stays empty -- a contiguous run of losses longer than SACK_WIDTH, where the peer's
        # burst reshuffles just as much -- and it fires every turn while a hole persists even
        # when nothing has moved. Measured on the shadow belt (burst 4/8/12 x p_loss
        # 0.15/0.3/0.5, 40 seeds each, `scratchpad/p2/v25i.py`): cross-sum purity 83.5% ->
        # 88.0% at a 0.4% cost in surviving good combines. `(ack_seq, seq)` of the outgoing
        # non-DATA frame is the whole of that state -- the cumulative pointer plus the bitmap
        # (:meth:`arq.turn.TurnSession._frame` routes the SACK bitmap into `seq`). The
        # single-frame / total-loss -5/-6 dB regime keys one unchanging signature, so it is
        # untouched.
        # Receiver-commanded rate (frame v9): every frame carries the command its report maps to, and the peer keys the
        # LAST frame's of a burst it decodes (`TurnSession.ingest`); the final frame of a multi-frame burst is always
        # built fresh (`_build_burst`). A detected ACK's stepped report maps to its last full frame's command (the
        # session keys a full frame otherwise, `_maybe_detect_ack`), which is what the peer rebuilds.
        # Copies (todo 2.5(d)): the session's cached frames are its record of what it built, never ours to stamp.
        # One decider per direction (2026-11-27): the command carries the control tier too. A compact frame carries no
        # report, so it always commands: its count rounded up to the compact codes, and where this end has no
        # measurement, the last command it put on the wire again (the peer keeps that one, as it would on a full frame
        # commanding nothing).
        compact = self.link(self.tx_rung).k == COMPACT_K
        stamped = []
        for f in frames:
            r, c, t, _moved = self._command(f.snr_q, f.report_doppler_q)
            if compact and f.type is FrameType.DATA:
                if t is None and self._last_cmd_sent is not None:
                    r, c, t = self._last_cmd_sent
                c = compact_count_full_code(compact_count_code(c))
            stamped.append(replace(f, cmd_rung=r, cmd_count=c, cmd_tier=TIER_COHERENT if t is None else t))
            if t is not None:
                self._last_cmd_sent = (r, c, t)
        frames = stamped
        if frames:
            last = frames[-1]
            if compact and last.type is FrameType.DATA:
                self._note_report(None, int(last.cmd_rung), snr_on_wire=False, tier=int(last.cmd_tier))
            else:
                snr = dequantize_snr(last.snr_q)
                # The tier the frame commanded (`command_for`, H-ctl's line with its hysteresis); none on no measurement.
                known = snr is not None and bool(np.isfinite(snr))
                self._note_report(snr, int(last.cmd_rung), tier=int(last.cmd_tier) if known else None)
        ack_sig = next(((f.ack_seq, f.seq) for f in frames
                        if f.type is not FrameType.DATA), None)
        if ack_sig is not None:
            if ack_sig != self._last_ack_sig:
                self._evict_on_ack(ack_sig)
            self._last_ack_sig = ack_sig
        # Stage-4.5c: a control-only burst on a sub-coherent-floor path rides the ROBUST waveform
        # (prd_robust_mode.md §3 Duty A, §7.3 option 1) instead of the coherent anchor — control
        # becomes the most robust thing on the wire. Only when the capability is negotiated AND the
        # trigger has fired (coherent CONNECT failed, or the path is already below −5 dB), so the
        # healthy +12 dB path is untouched (M7 preserved). A control burst is single-frame here.
        if len(frames) == 1 and frames[0].detected_ack is not None:
            # A detected ACK (the session marked this acknowledgement-only KEEPALIVE). Size it for
            # the route this control would otherwise have flown -- the robust route when that
            # applies, else the transmit rung -- and key the code instead of the frame
            # (`dack_chips_for_route`, option A). The session asks `detected_ack_covers` before
            # marking, so an uncovered route reaches here only if the route moved between the two;
            # it then flies as the frame, which every listener also expects.
            route = self._dack_route(frames, built_k)
            chips = dack_chips_for_route(route)
            if chips is not None:
                self.detected_ack_txs += 1
                return self.dack_phy.transmit(self, frames[0].detected_ack, chips, route)
            frames = [replace(frames[0], detected_ack=None)]
        if frames and all(anchorish) and not self._answer_coherent(frames) and (
                self._route_control_robust() or self._short_control_for(frames) or self._robust_call(frames)):
            return self._transmit_control_robust(frames)
        rung = self.transmit_rung(frames, built_k)
        link = self.link(rung)
        # Burst-length safety (P2 D-5). `TurnSession._max_frames` bounds the burst by the
        # session's own knobs and by the rung cap it was told about; this is the bound that is
        # a PHYSICAL property of the rung -- a floor-family acquisition locates exactly one
        # frame per key-down -- so a burst that crosses it cannot be keyed at all, whatever the
        # caller believed. Loud, not silently truncated.
        if len(frames) > link.max_burst_frames:
            raise ValueError(
                f"burst of {len(frames)} frames exceeds rung {rung}'s "
                f"max_burst_frames={link.max_burst_frames}")
        # Stamp COPIES (todo 2.5(d)). `f.rate_idx = rung` wrote through to the very Frame
        # objects the session holds in `_data_cache`/`_ctl_cache`, so the session's record of
        # what it built was silently rewritten by the transmitter. This is an ALIASING fix, not
        # a Chase one -- the combiner key already carries the rung and `_drop_foreign_combiners`
        # already covered the cross-rung repeat. `dataclasses.replace` carries every field
        # including the Python-side-only `robust`, so nothing on the wire moves.
        stamped = [replace(f, rate_idx=rung) for f in frames]
        if any(f.type is FrameType.DATA for f in frames):
            self._last_keyed_rung = rung       # what a mirroring peer follows: our DATA rung
        if any(f.type is FrameType.CONNECT for f in frames):
            self._last_connect_geom = "coherent"    # H-ctl: the reply to wait for is coherent
            self._coherent_call_keyed = True
        return link.transmit_burst([self._frame_bits(f, link.k) for f in stamped]), rung

    def _transmit_control_robust(self, frames: list[Frame]) -> tuple[np.ndarray, int]:
        """A control-only burst on the robust split-baud waveform (§3 Duty A, §7.3 option 1).

        The robust waveform is floor-family — one frame per key-down (own acquisition locates
        exactly one frame) — so a robust control burst is a SINGLE frame. Every control
        key-down this protocol builds is single-frame (CONNECT / CONNECT_ACK / ACK / DISCONNECT /
        recovery KEEPALIVE), so this holds by construction; a multi-frame control burst would be
        a caller defect and is rejected loudly rather than silently truncated.

        The frame's type picks the routing (`_robust_control_target`): CONNECT/CONNECT_ACK on
        rung-6 at the 232-bit block, lean control on rung-5 (or rung-6 below −17) at the 96-bit
        block. `rate_idx` is stamped with the keyed rung so the receiver's re-chunk guard and the
        wire record are honest (M7 review F)."""
        if len(frames) != 1:
            raise ValueError(
                f"robust control burst is single-frame (floor-family waveform), "
                f"got {len(frames)} frames")
        f = replace(frames[0], rate_idx=0)      # a copy; the caller's frame is not ours
        rung, block = self._robust_control_target(f.type, f)
        link = self._robust_ctl_link(rung, block)
        f.rate_idx = rung
        self.robust_control_txs += 1
        if f.type is FrameType.CONNECT:
            self._last_connect_geom = (rung, block)
            self._connect_attempts += 1
            self._robust_engaged = True     # the caller listens for the robust CONNECT_ACK until a command arrives
        if (rung, block) == (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS):
            self.short_control_txs += 1
        return link.transmit_burst([self._frame_bits(f, link.k)]), rung

    def _robust_control_rx_candidates(self) -> list[tuple[int, int]]:
        """(rung, block) pairs to try when decoding a robustly-routed control burst.

        The peer keyed a single control frame onto ONE of the option-1 routings; the receiver
        does not know which class ahead of time, so it tries them, deepest/likeliest first.
        Ordered CONNECT-232-on-rung-6 (establishment — the burst that opens a deep session),
        then lean-96 on rung-6 (deep ACK/DISCONNECT) and rung-5 (the −17 lean home). Each is a
        separate own-acquisition decode (~0.1 s), and a wrong-block decode fails the CRC, so a
        mismatched candidate is simply a miss, not a mis-decode. A candidate whose rung is not on
        this session ladder is skipped (a rung-18-pinned deep session has no rung 5)."""
        cands = [
            (_ROBUST_CONNECT_RUNG, _ROBUST_CONNECT_BITS),
            (_ROBUST_LEAN_DEEP_RUNG, _ROBUST_LEAN_BITS),
            (_ROBUST_LEAN_RUNG, _ROBUST_LEAN_BITS),
        ]
        # H-ctl: the shorter CONNECT geometries, and the short lean frame on every window -- a peer
        # that reports a path above -11 dB keys lean control there.
        cands = [g for g in _CONNECT_TIERS if g != (_ROBUST_CONNECT_RUNG, _ROBUST_CONNECT_BITS)] + cands
        cands.insert(0, (_SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS))
        return [(r, b) for (r, b) in cands if r in self.rungs]

    def _receive_short_control(self, audio, at=None):
        """Try the short control candidate alone (A7 (a)); ``None`` if it does not decode.

        The receiving half of the short control frame, and the half its first measurement lacked:
        33 short frames were keyed on `fade+6-to--13@10s` and none decoded, because the ordinary
        robust-control scan runs only when ``expect_control`` -- and during a fade neither station
        expects control, both are in recovery (44 of 44 armed receives had it False). So an armed
        receiver tries this candidate on every window, first, and falls through untouched.

        One candidate, not the whole robust-control list: each is one more CRC-16 trial on a
        window that below the floor returns wrong bits rather than nothing. Lean-only, so a false
        decode here cannot fire the CONNECT latch below.
        """
        rung, block = _SHORT_CONTROL_RUNG, _SHORT_CONTROL_BITS
        link = self._robust_ctl_link(rung, block)
        results, info = self._receive_robust(link, at(rung) if at is not None else audio, 1)
        frame = self._to_frame(results[0], 0, rung, feed_chase=False) if results else None
        if frame is None or frame.type in _ROBUST_CONNECT_TYPES:
            return None
        snr = self._window_snr(results[:1], [frame])
        if np.isfinite(snr):
            self._last_rx_rung, self._last_rx_snr = rung, float(snr)
        start = getattr(info, "timing", -1)
        self.last_reply_at_s = (float(start) / link.fs) if start and start >= 0 else None
        self.last_decode_link = link
        self._note_cfo(info)
        self._drop_foreign_combiners(rung)
        self.short_control_rxs += 1
        return [frame], snr, rung

    def _receive_control_robust(self, audio, at=None):
        """Decode a robustly-routed control burst, or ``None`` if none of the candidates hit.

        A robust burst is single-frame (floor-family), so ``n_frames=1``. Returns the same
        ``(heard, snr, used)`` tuple :meth:`receive` returns, with ``used`` the rung actually
        decoded — so the wire/telemetry record is honest. The robust waveform carries no channel
        LLR (Chase-on-crawl gated, §6.2), so no combiner is fed here; a control decode still
        drops foreign-rung combiners to keep the belt clean (M7 review A′).

        ``at(rung) -> audio`` resamples the caller's capture to that rung's own rate; ``None``
        means the caller already handed audio at the rungs' rate (every pre-R1 caller).

        **A decode here LATCHES robust establishment** when the frame is a CONNECT /
        CONNECT_ACK (todo 0.7 / D-11): hearing the peer key one is direct evidence the path is
        deep, and it is the only evidence available to a responder that was never told. The
        alternative the todo proposed — latching on a bounded count of silent IDLE windows —
        needs a constant to tune and cannot tell a deep peer from an empty frequency, and a
        false latch costs a 27–95 s robust CONNECT_ACK answering a healthy coherent CONNECT.
        Evidence has no such path: a coherent CONNECT cannot decode as a SplitBaud frame except
        through a CRC-16 collision, and every assignment in this loop is already inside
        ``if frame is not None``, so a miss touches no state.

        Two residuals, recorded rather than hidden:

        * **Cost of a false frame.** This scan runs BEFORE the coherent path in :meth:`receive`,
          so a false robust frame does not merely waste time — it consumes the window, and a
          coherent CONNECT arriving in that window is never attempted. The ~4.6e-5/window
          bound (3 candidates x CRC-16, and the acquisition must fire too) is what
          ``test_robust_scan_does_not_false_trigger_on_noise`` bounds.
        * **Foreign sessions.** :class:`AdaptiveLink` has no session id — session-id filtering
          lives downstream in :meth:`arq.turn.TurnSession.on_burst` — so a *foreign* pair's
          robust CONNECT latches this flag too. Cost: our next control burst rides rung 6
          unnecessarily. Probability today: zero (no second Fractor pair exists). P2.
        """
        for rung, block in self._robust_control_rx_candidates():
            link = self._robust_ctl_link(rung, block)
            results, info = self._receive_robust(link, at(rung) if at is not None else audio, 1)
            frame = self._to_frame(results[0], 0, rung, feed_chase=False) if results else None
            if frame is not None and not _robust_ctl_class_matches(frame.type, block, frame.short_form):
                # A frame whose class could not have been keyed on this block is a CRC
                # collision, not a reception: `_transmit_control_robust` puts CONNECT/
                # CONNECT_ACK on the 232-bit block and every other type on a 96-bit one,
                # always. The candidate list's own premise is "a wrong-block decode is
                # simply a miss", and `_receive_short_control` already applies this rule;
                # without it a noise decode on a LEAN candidate that happens to read CONNECT
                # latches robust establishment and answers with a ~95 s rung-6 CONNECT_ACK
                # (docs/bench_results/false_accept_2026-09-27.md). Treated as a miss, so the
                # remaining candidates are still tried.
                frame = None
            if frame is not None:
                snr = self._window_snr(results[:1], [frame])
                if np.isfinite(snr):
                    self._last_rx_rung, self._last_rx_snr = rung, float(snr)
                    start = getattr(info, "timing", -1)
                    self.last_reply_at_s = (float(start) / link.fs) if start and start >= 0 \
                        else None
                self.last_decode_link = link
                self._note_cfo(info)
                if frame.type in _ROBUST_CONNECT_TYPES:
                    self._robust_engaged = True
                    if frame.type is FrameType.CONNECT:
                        self._connect_rx_geom = (int(rung), int(block))   # H-ctl: answer here
                        self._connect_rx_named = int.from_bytes(bytes(frame.payload)[3:5], "big") != 0
                self._drop_foreign_combiners(rung)
                return [frame], snr, rung
        return None

    def receive(self, audio, n_frames: int, idle: bool = False,
                expect_control: bool = False, fs: float | None = None,
                slots_at=None, robust_only: bool = False, only_rungs=None, also_rungs=None, detect_ack: bool = True,
                dack_only: bool = False):
        """One key-down of audio -> (frames heard, measured SNR, rung actually used).

        Decodes at the rung our newest report commanded; if nothing decodes there, retries once
        at the rung our PREVIOUS distinct report commanded (:attr:`rx_rungs`; the anchor until a
        second report exists). That covers the one case the symmetric rule cannot: the burst in
        which a rate change crosses, where the peer is still acting on the report before the one
        we last sent (WS2.y; this replaced the fixed anchor retry). When neither of those two is
        the anchor, a window that fails both gets a third pass at the anchor, where control frames
        fly (:meth:`rx_pass_plan`; owner gate 2026-09-14). ``anchor_rescues`` keeps its name and
        counts every later-pass success, pass 2 or 3; :attr:`last_decode_passes` says how many
        passes the window ran.

        ``idle`` — the caller (the station, which owns the session state) says no session
        exists yet. Only then may the window-level CFAR gate fire: one detection decision
        covers the whole coherent family (shared preamble), and an IDLE miss costs one
        retried CONNECT, bounded. In-session windows are never window-gated — fading
        decorrelates the Schmidl-Cox repeats and shrinks the metric far below its AWGN
        value (measured: decodable +6 dB bursts at ratio 23 vs an AWGN −6 dB minimum of
        70), so an in-session miss is both likelier and costlier; the in-session saving
        comes from the per-slot extent bound inside ``receive_burst`` instead
        (docs/reference/prd_acquisition_gate.md §4.1).

        ``expect_control`` — the session state says the next burst is control (CONNECTING /
        DISCONNECTING / LINGER), which M7 pins to the anchor: try the anchor first and the
        symmetric-rule rung second. Same one-retry structure, reversed order (M7 review C).

        Stage-4.5c: when robust establishment is engaged (or the path is below the coherent
        floor) AND a control burst is expected, the peer keyed control onto the ROBUST waveform,
        so decode there instead — :meth:`_receive_control_robust` tries the option-1 candidates
        (CONNECT-232 on rung-6, lean-96 on rung-5/6) and falls back to the coherent anchor for
        a v4-without-robust / above-floor peer (graceful degradation).

        ``fs`` — the rate ``audio`` was CAPTURED at (:attr:`capture_fs`), which on a two-rate
        ladder is not the rate of every rung it might have to be decoded at. When given, each
        candidate rung's decode gets the capture resampled to that rung's own rate
        (:func:`arq.phy.resample_rational`, cached per target rate for the call), so the
        cross-family anchor rescue below survives a rung misprediction across the 48 kHz/4 kHz
        boundary — which is exactly where prediction is least reliable, since ``rx_rung`` flips at
        the family crossover (R1 / D-2, docs/reference/engineering_review_2026-09-05). ``None``
        declares nothing and leaves every existing caller byte-identical.

        ``slots_at`` — optional ``rung -> slot count``: each pass decodes the slots ITS rung's
        burst geometry puts in the span, instead of ``n_frames`` at every pass. A count sized at
        the newest command is wrong for the crossing burst, which flies the PREVIOUS command: a
        faster previous rung packs more frames into the span (an 11-frame rung-v4-5 burst spans
        only 6 rung-v4-7 slots), the handoff frame is never decoded and the window runs to its
        ceiling (defect fixed 2026-09-15, ``docs/bench_results/ws2_on_air_2026-09-14.md``).
        :attr:`last_decode_slots` records the count each pass actually ran, so a CPU ledger
        charges exactly what ran. ``None`` keeps ``n_frames`` at every pass (byte-identical).

        ``also_rungs`` — optional collection: rungs of this ladder appended to the plan when it lacks them (the streaming
        receiver's D3 fallback decode of a missed frame's preamble on the sender's fade-fallback rungs, BACKLOG 2u).
        ``None`` adds nothing (byte-identical).

        ``only_rungs`` — optional collection: decode only the plan's passes at these rungs (the plan's order kept). The
        frame-driven receiver's candidate decode of a detected coherent frame, timed to one candidate frame length,
        passes the rungs whose frame has that length: the plan's other rungs cannot decode a frame the span cuts, and
        each failed pass costs a full coherent decode (stack-sim 2026-11-23: a rung-13 reply resolved 1.8 s late behind
        failing passes at shorter candidates). ``None`` keeps every pass (byte-identical).

        ``detect_ack`` / ``dack_only`` — the frame-driven receiver's own-shape decodes (owner GO 2026-11-24,
        `prd_speculative_decode_bound_2026-11-23.md`): ``detect_ack=False`` skips the detected-ACK despreader (a frame's
        shape is not an ACK's), ``dack_only=True`` runs the despreader alone (an ACK's shape needs no coded pass). The
        defaults keep every path (byte-identical).
        """
        cap = self.anchor_slot_cap
        if cap and slots_at is not None and (idle or expect_control):
            # R-anchor (owner GO 2026-10-21, behind a flag): in control and idle windows the anchor pass
            # decodes at most `cap` slots -- one control burst -- instead of every rung-3 slot the window
            # spans; every other pass is untouched (`r_anchor_rerun_2026-10-21.md`: 41-53% less deep-session
            # receive CPU, outcomes unchanged; the Step 0 harness's `CAP_MODE=control`, copied).
            inner, anchor = slots_at, self.anchor

            def slots_at(rung, inner=inner, anchor=anchor, cap=int(cap)):
                n = inner(rung)
                return min(n, cap) if rung == anchor else n
        self.last_reply_at_s = None      # per-window instrument; stale values poison it
        self._rx_idle = bool(idle)       # `known_for`: no a-priori claim on an IDLE window
        self.last_decode_rung = None     # per-window: set below only where something decoded
        self.last_decode_link = None     # per-window: the RungLink that decoded, or None
        self.last_decode_passes = 0      # per-window: coherent passes actually run
        self.last_decode_slots: tuple[int, ...] = ()   # per-window: slots each coherent pass ran
        # Per-window instrument (stack-sim, 2026-11-08): each stage's rung, slots and decode-thread CPU, so a
        # multi-second window says which pass spent it. Read by `StreamingReceiver` into the station's
        # `turn_timing` record; nothing decides on it.
        self.last_pass_costs: list[dict] = []
        self._pre_receive_trim_s = 0.0
        if self.pre_receive is not None:
            _fs_in = float(fs) if fs is not None else float(self.fs)
            _n_in = int(np.asarray(audio).size)
            audio = self.pre_receive(audio, _fs_in)
            # The hook trims a leading peer CW ID (`excise_cw_tone(trim_leading_id=True)`): every position decoded from
            # here on is in the trimmed audio, and `last_reply_at_s` adds the trim back (see the property).
            self._pre_receive_trim_s = max(0, _n_in - int(np.asarray(audio).size)) / _fs_in

        if dack_only:
            if self.detected_ack_armed_fn is not None and self.detected_ack_armed_fn():
                code = self.dack_phy.detect(self, audio, float(fs) if fs is not None else float(self.fs))
                if code is not None:
                    self.detected_ack_rxs += 1
                    self.last_decode_rung = self.anchor
                    return [DetectedAckRx(code)], float("nan"), self.anchor
            return [], float("nan"), self.anchor

        def n_at(rung: int) -> int:
            return int(n_frames) if slots_at is None else max(1, int(slots_at(rung)))
        # Per-call resample cache: one array per TARGET rate, not per rung (rungs 4/5/6 all
        # run at 4000, and resample_poly over a ~95 s window is not free). `at` is the identity
        # when the caller declared nothing, or when the rung already runs at the capture rate.
        cache: dict[int, np.ndarray] = {}

        def at(rung: int) -> np.ndarray:
            if fs is None:
                return audio
            target = int(round(self.link(rung).fs))
            got = cache.get(target)
            if got is None:
                got = cache[target] = resample_rational(audio, fs, float(target))
            return got

        # Stage-4.5c: try the ROBUST control waveform when control is expected AND robust routing
        # is active. `expect_control` covers CONNECTING/DISCONNECTING/LINGER; `idle` covers the
        # RESPONDER waiting for the deep CONNECT that opens the session.
        #
        # todo 0.7 (R1, docs/reference/engineering_review_2026-09-05): an IDLE responder scans
        # robustly on AVAILABILITY, not on the engaged flag. Both halves of the old gate were
        # unreachable for a cold responder — `_route_control_robust()` needs either the latch
        # (which only the initiator's own failed-CONNECT counter sets) or a `_peer_snr` report
        # (which requires having already decoded the peer), so a responder that had never heard
        # anything could never hear the deep CONNECT that was being keyed at it. Availability is
        # the honest condition: the operator asked for robust control and the ladder carries
        # rung 6. `expect_control` keeps the stricter, cheaper gate — an in-session station
        # already knows the path.
        # A7 (a): an end armed for a fade fallback tries the short control frame first, whatever
        # the session expects -- see `_receive_short_control` for why `expect_control` cannot be
        # the trigger. Not by forcing `expect_control`, which also selects `rx_pass_plan`.
        import time as _t

        def cost(stage: str, rung, slots, t0: tuple[float, float]) -> None:
            # Thread CPU and wall time: their gap is time the decode thread spent waiting (other threads holding
            # the interpreter lock, or a busy machine), not decoding.
            self.last_pass_costs.append({"stage": stage, "rung": rung, "slots": slots,
                                         "cpu_s": round(_t.thread_time() - t0[0], 4),
                                         "wall_s": round(_t.perf_counter() - t0[1], 4)})

        if self._short_control_rx:
            t0 = (_t.thread_time(), _t.perf_counter())
            got = self._receive_short_control(audio, at=at if fs is not None else None)
            cost("short_control", None, None, t0)
            if got is not None:
                self.last_decode_rung = got[2]
                return got
        # This gate plus the short-control branch above IS `robust_rx_scan`, which the streaming
        # receiver and the window model read; `test_robust_rx_scan_is_receives_own_gate` pins
        # the two together so the receiver's onset rule cannot drift from what runs here.
        if (expect_control and self._route_control_robust()) \
                or (idle and self._robust_control_available):
            t0 = (_t.thread_time(), _t.perf_counter())
            got = self._receive_control_robust(audio, at=at if fs is not None else None)
            cost("robust_control", None, None, t0)
            if got is not None:
                self.last_decode_rung = got[2]
                return got
            # No robust control decoded — fall through to the coherent path so a peer that stayed
            # coherent (above-floor, or robust not negotiated on its end) is still heard.
        gate_k = self.acq_gate_k if idle else None
        if gate_k is not None and self.acq_gate_audit_n > 0:
            self._gate_window_count += 1
            if self._gate_window_count % self.acq_gate_audit_n == 0:
                return self._receive_audited(audio, n_frames, idle, fs=fs, n_at=n_at)

        # WS2.y: data decodes at the last two rungs our reports commanded (`rx_rungs`); control
        # keeps the anchor pass first. Option A (owner gate 2026-09-14): when neither is the
        # anchor, a failed window gets a third pass there (`rx_pass_plan`). Only the first pass may
        # be gated. Each failed pass feeds Chase at its own (rung, slot) key, as the second pass
        # always has; a later success at another rung evicts those accumulators.
        plan = self.rx_pass_plan(expect_control)
        if also_rungs is not None:
            plan = plan + tuple(int(r) for r in also_rungs if int(r) in self.rungs and int(r) not in plan)
        if robust_only:
            # The decode at a detected robust burst's end (owner 2026-11-11): only the robust rungs of the plan. The
            # coherent passes were 3.7 of a replayed window's 4.2 s of CPU, every one of them on audio holding a robust
            # burst; a coherent frame this skips decodes at the window's own ceiling, never lost.
            plan = tuple(r for r in plan if getattr(self.link(r), "is_robust", False))
            self.robust_only_decodes += 1
        if only_rungs is not None:
            keep = {int(r) for r in only_rungs}
            plan = tuple(r for r in plan if int(r) in keep)
        if not plan:
            first, heard, snr, used, info = None, [], float("nan"), self.anchor, None
            self.last_decode_passes = 0
        else:
            first = plan[0]
            t0 = (_t.thread_time(), _t.perf_counter())
            heard, snr, used, info = self._decode_at(first, at(first), n_at(first), gate_k=gate_k)
            cost("pass", first, n_at(first), t0)
            if info is not None and getattr(info, "gated", False):
                self.gate_skips += 1
                return heard, snr, used
            self.last_decode_passes = 1
            self.last_decode_slots = (n_at(first),)
        # Gate 11's deferred lead list (`modem.otalink._LeadProof`): rungs whose burst proved
        # nothing at the shipped lead. Swept again with the full list only if NO pass decodes.
        deferred = [first] if first is not None and self._sweep_worthy(info) else []
        for rung in plan[1:]:
            if any(f is not None for f in heard):
                break
            self.last_decode_passes += 1
            self.last_decode_slots += (n_at(rung),)
            t0 = (_t.thread_time(), _t.perf_counter())
            alt, alt_snr, alt_used, alt_info = self._decode_at(rung, at(rung), n_at(rung),
                                                              gate_k=None)
            cost("pass", rung, n_at(rung), t0)
            if self._sweep_worthy(alt_info):
                deferred.append(rung)
            if any(f is not None for f in alt):
                # Every later-pass success counts, whether pass 2, the pass-3 anchor or the
                # control pass; `last_decode_passes` says which.
                self.anchor_rescues += 1
                if rung == self._control_pass_rung:
                    self.control_rung_rescues += 1
                self._drop_foreign_combiners(alt_used)
                self._feed_doppler(alt_info)
                self.last_decode_rung = alt_used
                return alt, alt_snr, alt_used
        if any(f is not None for f in heard):
            self._drop_foreign_combiners(used)
            self._feed_doppler(info)
            self.last_decode_rung = used
            return heard, snr, used
        # The turn layer (`prd_turn_layer_2026-11-09.md` §3.5 rule 1, review M7): on a rung whose DATA block is no longer
        # its 96-bit lean control block (rungs 4 / 5), the data decode cannot hear the peer's lean control, which the
        # 96-bit data decode used to; so a failed window also tries that rung's lean block, the second of the two
        # in-session candidates. Without it a DISCONNECT keyed where data was expected was never decoded.
        from .turn_layer import SINGLE_BLOCK_K
        for rung in plan:
            if rung in SINGLE_BLOCK_K and rung in self.rungs:
                t0 = (_t.thread_time(), _t.perf_counter())
                lean = self._robust_ctl_link(rung, _ROBUST_LEAN_BITS)
                results, _info = self._receive_robust(lean, at(rung), 1)
                cost("lean_control", rung, 1, t0)
                frame = self._to_frame(results[0], 0, rung) if results else None
                if frame is not None:
                    self.last_decode_rung = rung
                    return [frame], self._window_snr(results[:1], [frame]), rung
        # Detected ACK BEFORE the lead-list sweep (defect fix, stack-sim 2026-11-08). The sweep re-decodes every
        # deferred slot with gate 11's alternate leads: 2.1-2.8 s of CPU on an 18-19-slot anchor pass in a reply
        # window that held only the peer's detected ACK, so the reply after it keyed late and the peer's recovery
        # keyed into it. A strong coded frame (the detector's false-fire case, below) decodes at the shipped lead
        # and never reaches here, so the order "decode first" still holds for every frame that could decode.
        dack_tried = False
        if (deferred and detect_ack and self.detected_ack_armed_fn is not None
                and self.detected_ack_armed_fn()):
            dack_tried = True
            t0 = (_t.thread_time(), _t.perf_counter())
            code = self.dack_phy.detect(self, audio, float(fs) if fs is not None else float(self.fs))
            cost("detected_ack", None, None, t0)
            if code is not None:
                self.detected_ack_rxs += 1
                self.last_decode_rung = self.anchor
                return [DetectedAckRx(code)], float("nan"), self.anchor
        # Gate 11, second sweep: nothing decoded at the shipped lead on any rung, so try the
        # alternate leads on the rungs that deferred them, in plan order. Chase is NOT fed --
        # the first sweep already fed this audio's looks, and feeding them twice would
        # double-count one observation in the combiner.
        for rung in deferred:
            rl = self.link(rung)
            ctx = rl.full_lead_list() if hasattr(rl, "full_lead_list") else None
            if ctx is None:
                continue
            self.lead_list_sweeps += 1
            t0 = (_t.thread_time(), _t.perf_counter())
            with ctx:
                alt, alt_snr, alt_used, alt_info = self._decode_at(
                    rung, at(rung), n_at(rung), gate_k=None, feed_chase=False)
            cost("lead_list_sweep", rung, n_at(rung), t0)
            if any(f is not None for f in alt):
                self.lead_list_rescues += 1
                self._drop_foreign_combiners(alt_used)
                self._feed_doppler(alt_info)
                self.last_decode_rung = alt_used
                return alt, alt_snr, alt_used
        # Short control, LAST (candidate (i), `prd_short_control_arming_2026-09-29.md`, OFF by
        # default): a peer in recovery sends its lean control as the short frame as soon as ITS
        # fallback arms, while this end tries that frame only once ITS OWN silence run arms
        # (`_short_control_rx`) -- deaf for N windows (0 dB robust bench, 2026-09-29; protosim
        # static 0 / B->A -3 dB with robust control: 32 short frames sent, 0 heard, 0/8
        # complete). Tried only after
        # every coded pass failed, so a window that decoded pays nothing -- the ordering that sank
        # the "arm earlier, try first" attempt (fade->0 -20%).
        if self._short_control_last_scan():
            got = self._receive_short_control(audio, at=at if fs is not None else None)
            if got is not None:
                self.last_decode_rung = got[2]
                self.short_control_last_rescues += 1
                self._rescued_short = self.short_control_last_no_mirror
                return got
        # Robust CONNECT while our CONNECT_ACK is unconfirmed (on since 2026-10-25): a responder that
        # accepted a coherent CONNECT whose ACK never crossed an asymmetric path is IN SESSION, so
        # neither the idle scan nor the control scan runs, and the initiator's robust re-CONNECT
        # (rung 6) is never decoded -- the robust-establishment latch it exists to fire cannot.
        # Protosim, B->A -3 dB: ~330 s deaf until the responder's own silence fallback.
        if self._unconfirmed_connect_scan():
            got = self._receive_control_robust(audio, at=at if fs is not None else None)
            if got is not None:
                self.last_decode_rung = got[2]
                self.unconfirmed_connect_rescues += 1
                return got
        # Detected ACK, AFTER the decode (PRD 2026-09-29): a full frame that decodes is always the
        # better acknowledgement, and a strong coded frame -- rung 3 is +-1 chips at our own chip
        # rate -- can clear the detector (5-7/60 at +20 dB even with balanced codes). So the
        # detector only speaks when nothing coded was heard, where the ACK is what it exists for.
        if not dack_tried and detect_ack and self.detected_ack_armed_fn is not None and self.detected_ack_armed_fn():
            code = self.dack_phy.detect(self, audio, float(fs) if fs is not None else float(self.fs))
            if code is not None:
                self.detected_ack_rxs += 1
                self.last_decode_rung = self.anchor
                return [DetectedAckRx(code)], float("nan"), self.anchor
        # Nothing of ours decoded at any rung. The SNR here was measured on the FIRST
        # rung's band, and if the peer keyed a different rung -- especially across the fs
        # boundary, a 4 kHz crawl burst scored as a 48 kHz coherent frame -- it is off by
        # ~10.8 dB (10*log10(48000/4000)) and points the rate loop the wrong way. The
        # ON_BURST SNR CONTRACT (`arq/turn.py`) already says a window that decoded nothing
        # carries no measurement; return NaN so the local measurement, `on_peer_report`, and
        # the sim's out-of-band genie all ignore it rather than feed a fabricated SNR into
        # rate control. Surfaced by the cold-start re-cut fix, which lets a marginal
        # cross-fs session actually fly the crawl rung the rate loop selected.
        return heard, float("nan"), used

    def crawl_report_snr(self, meas: float) -> float:
        """The SNR to REPORT for the window just decoded: smoothed on a crawl rung, raw elsewhere.

        The report is the whole of the rate command (both ends map the same wire value), so a crawl
        session picks its rung from one noisy measurement per turn. This is the EMA
        :data:`CRAWL_REPORT_SMOOTHING` describes. It applies only when the window decoded on a crawl
        rung, so a coherent or floor session reports exactly what it measured, and the state is
        dropped the moment a non-crawl window decodes, so re-entering the crawl family starts fresh
        rather than from a stale coherent-era value.
        """
        rung = self.last_decode_rung
        crawl = rung is not None and rung in ROBUST_CRAWL_RUNGS
        if not crawl:
            self._crawl_report_db = None
            return meas
        if meas is None or not np.isfinite(meas):
            return meas
        if self._crawl_report_db is None:
            self._crawl_report_db = float(meas)
        else:
            self._crawl_report_db += CRAWL_REPORT_SMOOTHING * (float(meas) - self._crawl_report_db)
        return self._crawl_report_db

    def _feed_doppler(self, info) -> None:
        """Feed a WINNING coherent decode's per-frame channel snapshots to the Doppler tracker
        and refresh :attr:`last_doppler_hz`. Only ever called on a decode that produced frames —
        a failed anchor-rescue attempt's wrong-rung snapshots must never enter the buffer. The
        tracker stays None (→ the station's declared fallback) until it has enough clean history,
        so this only unlocks the good rungs once the fading rate is measured (see __init__)."""
        snaps = getattr(info, "channel_snaps", None)
        if not snaps:
            return
        self._doppler_tracker.new_burst()      # one decode is one key-down (2p's power estimator never joins two)
        for s, dt_s in snaps:
            self._doppler_tracker.update(s, dt_s)
        self.last_doppler_hz = self._doppler_tracker.estimate()
        # G1 D2: the frame-driven receiver decodes a window's first frame alone, then the span (two calls, one window),
        # so frames accumulate until `own_doppler_close_window` closes the window.
        n_open = self._own_dop_win[0] if self._own_dop_win is not None else 0
        self._own_dop_win = (n_open + len(snaps), self.last_doppler_hz)

    def own_doppler_close_window(self) -> None:
        """G1 D2: close one receive window for :meth:`_own_doppler_operand`. A window with no coherent decode enters as
        an empty entry, so "two consecutive multi-frame windows" means two in a row."""
        entry = self._own_dop_win if self._own_dop_win is not None else (0, None)
        self._own_dop_win = None
        self._own_dop_hist = (self._own_dop_hist + [entry])[-2:]

    # ---- combiner eviction: three rules, read them together -------------- #
    #
    # A Chase accumulator is keyed ``(rung, slot)`` because the receiver cannot name the
    # codeword a failed frame carries (``fec/harq.py``: the sequence is INSIDE the codeword).
    # The key is therefore a hypothesis, and every rule here retires a hypothesis that has
    # stopped being safe. A wrong retire costs one combine; a wrong keep sums two different
    # codewords. All three drops are counted in :attr:`chase_evictions`.
    #
    #   1. :meth:`_drop_foreign_combiners` — a decode at ``rung`` proves the waveform, so
    #      accumulators at every other rung hold wrong-waveform LLRs.
    #   2. :meth:`_drop_unoffered_slots` — this burst offered N slots, so an accumulator at
    #      slot >= N belongs to an EARLIER, LONGER burst; a later burst that re-grows would
    #      walk into it with a different codeword (todo 2.5(a)).
    #   3. The ack-state-change clear in :meth:`transmit` — our acknowledgement moved, so the
    #      peer's next burst is reshuffled against ours and every slot key is suspect.

    def chase_snapshot(self):
        """Checkpoint every Chase accumulator, so a SPECULATIVE decode can be undone.

        The streaming receiver (``arq.streaming_rx``) decodes a partial burst on a carrier-drop
        hint; when that hint turns out to be a mid-burst fade it keeps capturing and decodes the
        completed burst — whose audio CONTAINS the audio the speculative decode already fed.
        Without a rollback the same look lands in a ``(rung, slot)`` accumulator twice: two
        perfectly correlated "looks" summed as if independent, a fabricated combine that also
        doubles the LLR scale. A speculative decode also runs ``_drop_unoffered_slots`` with
        the SHORTER partial-burst slot count, evicting a previous look's accumulators at the
        high slots. Restoring this snapshot undoes both.

        Cheap by construction: ``ChaseCombiner.add`` never mutates an accumulated array in
        place (it rebinds ``prev + llr``), so a shallow copy of each tag map is a true snapshot.
        """
        return (dict(self._combiners),
                {key: (dict(c._acc), c.combines) for key, c in self._combiners.items()},
                self.combines, self.chase_evictions)

    def chase_restore(self, snap) -> None:
        """Roll the Chase state back to :meth:`chase_snapshot` (the speculative decode never fed)."""
        combiners, state, combines, evictions = snap
        self._combiners = dict(combiners)
        for key, (acc, n) in state.items():
            comb = self._combiners[key]
            comb._acc = dict(acc)
            comb.combines = n
        self.combines = combines
        self.chase_evictions = evictions

    def _drop_foreign_combiners(self, rung: int) -> None:
        """A successful decode at ``rung`` proves the burst's waveform — accumulators keyed
        to other rungs hold wrong-waveform LLRs (garbage that would poison a later genuine
        combine) and, left around, they pin the IDLE gate's combiner belt open forever
        (M7 review A′). Drop them."""
        stale = [k for k in self._combiners if k[0] != rung]
        for k in stale:
            del self._combiners[k]
        self.chase_evictions += len(stale)

    def _evict_on_ack(self, ack_sig: tuple[int, int]) -> None:
        """Apply :attr:`chase_evict` when our outgoing acknowledgement signature moves.

        See the constructor for the three modes and for the re-indexing hazard ``"covered"``
        carries. ``chase_evictions`` counts accumulators actually destroyed, in every mode, so
        the arms stay comparable on the instrument the D4 work already reads.
        """
        if self.chase_evict == "none":
            return
        # No `self._last_ack_sig is None` branch: main initialises it to `(0, 0)` rather than
        # None precisely so the FIRST acknowledgement is measured against a real baseline
        # ("the very first ack we send can already be a reshuffle instruction, and a None
        # baseline would let that one through unclear"). That makes a None check dead code,
        # and it makes `covered`'s `delta` correct on the first ack too: a first ack at
        # frontier f gives delta = f, which covers exactly the slots f delivered.
        if self.chase_evict == "all":
            self.chase_evictions += len(self._combiners)
            self._combiners.clear()
            return
        # "covered": only an ADVANCE of the cumulative pointer is safely narrow-able. A
        # bitmap-only move can reorder what the peer sends without moving the frontier, so it
        # falls back to the shipped clear rather than guessing.
        delta = int(ack_sig[0]) - int(self._last_ack_sig[0])
        if delta <= 0:
            self.chase_evictions += len(self._combiners)
            self._combiners.clear()
            return
        moved: dict[tuple[int, int], ChaseCombiner] = {}
        dropped = 0
        for (rung, slot), comb in sorted(self._combiners.items()):
            if slot < delta:
                dropped += 1          # the advance covers it: that frame is delivered
                continue
            # The slot lives in TWO places -- this key and the combiner's own tag -- so both
            # have to move. Re-keying alone leaves the evidence orphaned under the old tag and
            # the next `add` starts from zero, which looks like "the narrowing does not help"
            # rather than like a bug. Measured: it cost the entire effect.
            comb.retag(slot, slot - delta)
            moved[(rung, slot - delta)] = comb
        self._combiners = moved
        self.chase_evictions += dropped

    def _drop_unoffered_slots(self, rung: int, n_offered: int) -> None:
        """Drop accumulators at slots this burst did not re-offer (todo 2.5(a)).

        The dominant cross-sum path measured on the shadow belt is a burst that SHRINKS: the
        high slots keep their accumulators, and a later, longer burst then stacks a different
        codeword onto one of them. Nothing else evicts them — ``_drop_foreign_combiners``
        drops only foreign *rungs*. Cost: a combine is lost when the peer's burst genuinely
        shrinks and re-grows carrying the *same* codeword at the same high slot, which needs a
        retire followed by a re-cut. Rare, and it is the safe direction — a lost combine, not
        a poisoned one.
        """
        stale = [k for k in self._combiners if k[0] == rung and k[1] >= n_offered]
        for k in stale:
            del self._combiners[k]
        self.chase_evictions += len(stale)

    def _receive_audited(self, audio, n_frames: int, idle: bool = False,
                         fs: float | None = None, n_at=None):
        """Audit pass: run ungated, then judge what the gate would have done.

        ``fs`` is the capture rate, threaded through for the same reason :meth:`receive`
        takes it: each rung is judged on audio at its OWN rate, and the gate itself is a
        coherent-family statistic so it is judged on the anchor's rate (R1)."""
        self.gate_audits += 1

        def at(rung: int):
            return audio if fs is None else resample_rational(audio, fs, self.link(rung).fs)

        if n_at is None:
            def n_at(_rung: int) -> int:
                return int(n_frames)
        plan = self.rx_pass_plan(False)       # the same passes, third anchor pass included
        first = plan[0]
        heard, snr, used, info = self._decode_at(first, at(first), n_at(first),
                                                 gate_k=None, feed_chase=False)
        self.last_decode_passes = 1
        self.last_decode_slots = (n_at(first),)
        decoded = any(f is not None for f in heard)
        for rung in plan[1:]:
            if decoded:
                break
            self.last_decode_passes += 1
            self.last_decode_slots += (n_at(rung),)
            alt, alt_snr, alt_used, _ = self._decode_at(rung, at(rung), n_at(rung),
                                                        gate_k=None, feed_chase=False)
            if any(f is not None for f in alt):
                self.anchor_rescues += 1
                heard, snr, used, decoded = alt, alt_snr, alt_used, True
        if decoded and self.acq_gate_k is not None:
            if self.link(self.anchor).ota.would_gate(at(self.anchor), self.acq_gate_k):
                self.gate_audit_wrong += 1
        return heard, snr, used

    def _sweep_worthy(self, info) -> bool:
        """Does this pass earn gate 11's second sweep? Its burst deferred the alternate leads.
        (A CFAR re-gate at the Chase threshold was tried and REMOVED: a real rung-0 frame at
        +14 dB@4k on `moderate` read 4.5 against the 30 the Chase feed uses, so the sweep never
        fired and 284 rung-0 frames were lost in the 2026-10-05 A/B. A window that reaches this
        point has already passed the acquisition gate, which is the presence test.)"""
        return info is not None and bool(getattr(info, "lead_alts_deferred", False))

    def _decode_at(self, rung: int, audio, n_frames: int, gate_k: float | None = None,
                   feed_chase: bool = True):
        link = self.link(rung)
        # `getattr`: tests stand in a stub link without the family flags, and a stub is by
        # definition not a robust rung, so it keeps the shipped call exactly.
        if getattr(link, "is_robust", False):
            results, info = self._receive_robust(link, audio, n_frames, data=True)
        else:
            stop = self._burst_len_of if (_BURST_LEN_STOP and int(n_frames) > 1) else None
            if stop is None:
                results, info = link.receive_burst(audio, n_frames, gate_k=gate_k)
            else:
                results, info = link.receive_burst(audio, n_frames, gate_k=gate_k,
                                                   burst_len_of=stop)
        if not getattr(link, "is_robust", False):
            self._share_lead_memory(rung)
        if info is not None:
            self.last_acq = (getattr(info, "metric", float("nan")),
                             getattr(info, "metric_median", float("nan")),
                             bool(getattr(info, "gated", False)))
        if info is not None and getattr(info, "gated", False):
            return [None] * int(n_frames), float("nan"), rung, info
        if feed_chase and info is not None:
            # Chase feeding is detection-gated: accumulate failed looks only from windows
            # whose CFAR statistic says a signal was present. Noise windows fed the
            # combiners for the responder's entire idle wait pre-gate (~430 windows,
            # 'combines 2633' in the field log) and buried every real look in garbage;
            # detection keeps every Chase-proven regime (ratio >= ~30 at -8 dB@4k, AWGN, the
            # deepest measured combine point is -6) while making accumulation unreachable
            # from silence. Audit windows never feed (diagnostics).
            #
            # Task 1.7 (review link.py:313): the feed threshold must track the operator's
            # --acq-gate the same way the window gate does, so a station that loosens or
            # tightens the gate moves BOTH decisions together. Fall back to the module
            # recommendation only when no operator k is set.
            feed_k = self.acq_gate_k if self.acq_gate_k is not None \
                else ACQ_GATE_K_RECOMMENDED
            feed_chase = getattr(info, "cfar_ratio", 0.0) >= feed_k
        frames: list[Frame | None] = []
        for i, res in enumerate(results):
            frames.append(self._to_frame(res, i, rung, feed_chase))
        snr = self._window_snr(results, frames)
        # This reception offered exactly ``len(results)`` slots; anything above that is an
        # accumulator from an earlier, longer burst (eviction rule 2).
        self._drop_unoffered_slots(rung, len(results))
        if any(f is not None for f in frames) and info is not None:
            fs = self.link(rung).fs
            start = getattr(info, "frame_start", -1)
            if start < 0 and getattr(link, "is_robust", False):
                # The split-baud family reports its preamble start as `timing`
                # (`SplitBaudRxInfo`), not `frame_start`, so a robust DATA decode left this
                # instrument None while the robust CONTROL decodes below set it from `timing`.
                # Same convention as those two sites; the coherent family is untouched.
                start = getattr(info, "timing", -1)
            self.last_reply_at_s = (float(start) / fs) if start >= 0 else None
            self.last_decode_link = link
            # CFO only from a window that decoded — a noise window's estimate is garbage. The
            # station reads this to warn on dial/rig drift approaching the pull-in edge (WS6.8).
            self._note_cfo(info)
            ppm = None if getattr(link, "is_robust", False) else getattr(info, "clock_ppm", None)
            self.last_clock_ppm = float(ppm) if ppm is not None and np.isfinite(ppm) else None
        if np.isfinite(snr) and any(f is not None for f in frames):
            # Receive-side OLLA context: the rung and raw SNR of a window that DECODED (on
            # silence the estimator measures noise-vs-noise garbage; review F11). The rung
            # EXPECTATION is no longer stored here: since WS2.y it is recorded in `transmit` from
            # the report bytes actually keyed, so it is the wire value by construction (the
            # half-dB quantization of task 1.12 included) rather than a prediction of it.
            self._last_rx_rung, self._last_rx_snr = rung, float(snr)
        return frames, snr, rung, info

    @staticmethod
    def _burst_len_of(i: int, res) -> int | None:
        """The burst length a raw coherent decode announces, or ``None`` (decode-speed stop).

        Pure: parses only a CONVERGED decode (the owner-gated second check) whose CRC holds,
        feeds nothing and touches no state, so the stop cannot see a frame `_to_frame` would
        refuse. 0 (unannounced) makes no claim."""
        if not bool(getattr(res, "converged", False)):
            return None
        f = Frame.from_bits(np.asarray(res.message_bits, dtype=int))
        if isinstance(f, Frame) and f.burst_len > 0:
            return int(f.burst_len)
        return None

    @staticmethod
    def _window_snr(results, frames) -> float:
        """The SNR a window reports: measured inside a CRC-valid frame where the family can, else
        the gap estimate of the first slot that has one.

        The floor and crawl rungs measure N0 from the tone dimensions a symbol does not occupy
        (:func:`modem.snr.fsk_inburst_snr4k`), which needs no silence gap, so a previous burst's
        tail too weak to detect cannot bias it the way it biases the gap estimate at deep SNR
        (``docs/bench_results/ws2_on_air_2026-09-14.md``, owner gate 2026-09-15). It is computed
        on the tones the decoded bits re-encode to, so it is used only when the CRC says those
        bits are the transmitted frame. A window with no such frame keeps the gap estimate and its
        NaN rule, with one fallback: a coherent window whose gap the rule withheld reports its first
        CRC-valid frame's in-burst value (owner 2026-11-23, ``prd_coherent_inburst_snr_2026-11-23.md``
        section 4.2): the stream the codeword re-maps to, refitted by the receiver's own channel estimator,
        so a reply that began before the window opened still reports (13 of 13 such windows on the
        frame-driven harness's replay), while every window with a gap reports exactly as before.
        """
        valid = [res for res, frame in zip(results, frames) if frame is not None and res.bits is not None]
        # 1. A robust frame's in-burst value (eager, its family's primary).
        for res in valid:
            if getattr(res, "inburst_fn", None) is None and np.isfinite(getattr(res, "snr4k_inburst_db", float("nan"))):
                return float(res.snr4k_inburst_db)
        # 2. The gap estimate, wherever its gap exists: within -0.03..+0.08 dB of each frame's true SNR on every coherent
        #    rung and channel (sim, seeds 9-16, the noiseless rerun), the in-burst value -0.17..+0.41.
        gap = next((r.snr4k_db for r in results if np.isfinite(r.snr4k_db)), float("nan"))
        if np.isfinite(gap):
            return float(gap)
        # 3. No gap estimate (the gap rule withheld it): the first CRC-valid coherent frame's in-burst value, the
        #    fallback (owner 2026-11-23, prd_coherent_inburst_snr_2026-11-23.md section 4.2), evaluated only here.
        for res in valid:
            if getattr(res, "inburst_fn", None) is not None and hasattr(res, "inburst_snr4k"):
                v = res.inburst_snr4k()
                if np.isfinite(v):
                    return float(v)
        return float("nan")

    def _to_frame(self, res, slot: int, rung: int, feed_chase: bool = True) -> Frame | None:
        """A reception -> a Frame, combining with earlier failed looks at the same slot.

        ``feed_chase=False`` (IDLE windows): before a session there is nothing a combine
        could complete, and an audit-mode noise window that fed an accumulator would pin
        the gate's combiner belt open for good (M7 review A′).
        """
        converged = decoder_converged(res)
        if res.bits is not None and not converged and self.require_converged:
            # Owner gate 2026-09-28, item 3(b): the decoder's own parity checks failed, so these
            # bits are not a codeword and are not parsed -- CRC-16 is no longer the only guard.
            # The reception still feeds Chase below as a failed look, which it is.
            self.unconverged_drops += 1
        elif res.bits is not None:
            # from_bits can return a VersionMismatch (a foreign-version frame, frame v4 §3.2).
            # It is still "no frame for us", but a CRC-valid one is a real peer on another
            # version: recorded here, logged once by the station (W-v5 B3).
            frame = Frame.from_bits(res.bits, session_id=self.expected_session_id,
                                    frontier=self.expected_frontier, address=self._connect_address())
            if isinstance(frame, VersionMismatch) and frame.crc_ok:
                self.peer_version_mismatch = int(frame.seen)
            if isinstance(frame, Frame):
                self._combiners.pop((rung, slot), None)  # delivered: forget the accumulator
                if frame.compact or frame.short_form:
                    frame.rate_idx = int(rung)   # absent on the wire: the rung decoded on
                return frame
        if not self.chase_enabled or not feed_chase or res.channel_llr is None:
            return None
        link = self.link(rung)
        comb = self._combiners.get((rung, slot))
        if comb is None:
            # The rung's OWN decoder settings, captured in `RungLink._build_coherent`, not a
            # second pair of literals here: this said 30/0.8 against `turbo_qam.build_qam_link`'s
            # 25/0.8, which is two numbers for one decoder with nothing asserting between them
            # (todo 2.5(d)). More iterations is not weaker, so nothing measured moves; the
            # defect is the drift surface.
            key = (rung, id(link.code), link.decoder_iters, link.decoder_alpha)
            dec = self._chase_decoders.get(key)
            if dec is None:
                dec = self._chase_decoders[key] = BPDecoder(link.code.H, max_iter=link.decoder_iters,
                                                            alpha=link.decoder_alpha)
            comb = self._combiners[(rung, slot)] = ChaseCombiner(dec, link.code.n)
        before = comb.combines
        out = comb.add(slot, res.channel_llr)
        self.combines += comb.combines - before
        if self.require_converged and not bool(out.success):
            # The same rule for the combined look (3(b)): a sum that did not reach a codeword is
            # not parsed. The accumulator is kept -- the next look may complete it.
            self.unconverged_drops += 1
            return None
        combined = Frame.from_bits(np.asarray(link.code.message_bits(out.bits)).astype(int))
        return combined if isinstance(combined, Frame) else None

    def __repr__(self) -> str:
        return (f"AdaptiveLink(anchor={self.anchor}, tx={self.tx_rung}, rx={self.rx_rung}, "
                f"{'adaptive' if self.adaptive else 'pinned'}"
                f"{', T/2' if self.frac_spaced else ''}"
                f"{'' if self.chase_enabled else ', no-chase'})")


@dataclass
class DeliveryFeed:
    """The receive-side OLLA feed's running bill: ``(frames decoded, frames lost)`` so far.

    Since WS2.y the outer loop is fed per RECEIVED burst (decoded vs its announced ``burst_len``),
    so this is a cumulative tally rather than a high-water mark over the session's sender
    counters. Its presence switches the loop on (``feed=None`` leaves the offset where it is).
    ``silent`` counts the in-session silent windows billed through the silence rule.
    """

    prev: tuple[int, int] = (0, 0)
    silent: int = 0


def feed_outer_loop(link: AdaptiveLink, sess, in_session: bool, feed: DeliveryFeed) -> float:
    """Bill one window to the receive-side OLLA (WS2.y). Returns the working offset.

    A window that decoded own-session DATA bills its frames against the burst's announced
    ``burst_len`` (frame v4 §2.4; 0 = unannounced, then the decoded count stands). A window that
    decoded nothing inside an established session (``in_session``, read BEFORE ``ingest``) steps
    the report down (:meth:`AdaptiveLink.observe_silence`). Control-only windows carry no rate
    decision and bill nothing.
    """
    ours = list(getattr(sess, "ingested_frames", []))
    if ours:
        # A decode disproves the silence steps only at a rung at least as fast as the one they
        # were accrued on (G4); a slower decode leaks them instead (`note_decode`).
        link.note_decode(getattr(link, "last_decode_rung", None), len(ours))
        if any(f.type is FrameType.DATA for f in ours):
            announced = max((f.burst_len for f in ours), default=0)
            ok = len(ours)
            lost = max(0, announced - ok)
            link.observe_delivery(ok, lost)
            feed.prev = (feed.prev[0] + ok, feed.prev[1] + lost)
    elif in_session:
        link.observe_silence()
        feed.silent += 1
    return link.olla_offset_db


def _feed_ledger(link: AdaptiveLink, sess, in_session: bool) -> None:
    """Bill one window to this end's dead-rung ledger of the peer's rungs (rate control revision 3 step 2, the narrower
    form: `arq.dead_rungs`, `docs/bench_results/v9_r3_step2_2026-11-26.md` 2026-11-27 14:24). A decoded DATA burst is a
    round on the rung it decoded on (asked its announced ``burst_len``, heard the frames decoded); any other decode
    restarts the dark run; an in-session window that decoded nothing of the peer's bills the rung we command one lost
    frame, where the silence term stepped the report. ``in_session`` is read before ``ingest``. Needs the session clock;
    without one (a clock-free harness) it bills nothing."""
    link.clock = getattr(sess, "clock", None)
    now = link._now()
    if now is None:
        return
    ours = list(getattr(sess, "ingested_frames", []))

    def floor(r):
        return float(DEFAULT_LADDER[r].snr_floor_db) if r is not None and 0 <= r < len(DEFAULT_LADDER) else 0.0
    if ours:
        data = [f for f in ours if f.type is FrameType.DATA]
        rung = getattr(link, "last_decode_rung", None)
        if data and rung is not None:
            announced = max((f.burst_len for f in data), default=0)
            link._ledger.observe_round(int(rung), max(int(announced), len(data)), len(data), now,
                                       snr_db=link._last_rx_snr, floor_db=floor(rung))
        else:
            link._ledger.observe_decode(now)
    elif in_session:
        # A window where the peer may have owed only a detected ACK (`TurnSession.peer_due_on_command` False: nothing
        # queued, a full report not yet due) is ambiguous evidence, billed at Mercury's base run, never the near-floor
        # shortcut (BACKLOG 2v): two missed 4.5 s detected ACKs at -13 dB killed the rung 14 the data sender commanded
        # and began the rung-4 lock (`docs/bench_results/rung4_lock_2v_2026-11-30.md`).
        due = bool(getattr(sess, "peer_due_on_command", True))
        cmd = link._report_rungs[-1] if link._report_rungs else None
        link._ledger.observe_dark(cmd, now, snr_db=link._last_rx_snr, floor_db=floor(cmd), ambiguous=not due)


def refit_for_rung(link: AdaptiveLink, sess, action):
    """Re-cut an action's burst if the rung that will key it cannot carry that many frames (H6).

    The build-to-key gap is the whole defect: :func:`absorb_window` runs ``on_peer_report`` at
    the top of the NEXT turn, so the ladder can move between the turn that built a burst and the
    turn that keys it. A three-frame burst cut under rung 3's cap of 64 reaching
    :meth:`AdaptiveLink.transmit` at rung 7's cap of 1 used to raise, and the exception escaped
    into the session loop and killed the session.

    Checked against :meth:`AdaptiveLink.transmit_rung`, not ``tx_rung``, because the two differ
    for exactly the bursts that matter: an all-control burst keys the anchor (M7) or, during a
    fade, its fallback route (`AdaptiveLink._control_rung`, owner gate 13).

    A no-op on every action that already fits, which is nearly all of them. Call it immediately
    before ``transmit`` at each key site; the re-cut itself, and the rollback of the abandoned
    build, live in :meth:`arq.turn.TurnSession.refit_burst`.
    """
    frames = getattr(action, "frames", None)
    if not frames:
        return action
    # The ladder moved between the build and the key (`prd_data_unit_2026-10-11.md` §6.3): a burst cut at a k the
    # keying rung does not carry is cut again at that rung. Positions on the wire make that safe in flight.
    built = int(getattr(action, "built_k", 0) or 0)
    # The session's own cut too: a burst built at the keying rung's k, after which the session was re-cut for another
    # rung, was cut again below at the session's stale k and raised in `transmit` (2026-11-12, protosim fade to -13 dB
    # with honest reports: built for rung 14, the session re-cut for rung 5, the report back on rung 14).
    if built and hasattr(sess, "rebuild_burst") and (
            link.link(link.tx_rung).k != built or getattr(sess, "k", link.tx_k) != link.tx_k):
        _stamp_tx(link, sess)
        sess.rechunk(link.tx_k, link.tx_max_burst_frames, link.tx_frame_airtime_s)
        action = sess.rebuild_burst(action)
        frames = action.frames
    rung = link.transmit_rung(frames, getattr(action, "built_k", 0))
    cap = link.link(rung).max_burst_frames
    from .turn_layer import n_max
    # The table's turn on the keying rung, not the rung link's capacity (31 on any robust rung with trains): a
    # 10-block train cut for rung 8 reached rung 7 (one block a turn) and keyed 186 s until the PTT watchdog dropped
    # it (stack-sim 2026-11-09).
    n = n_max(rung, link=link.link(rung))
    if n:
        cap = min(cap, n)
    if len(frames) <= cap:
        return action
    return sess.refit_burst(action, cap)


def _dack_feed(link: AdaptiveLink, heard: list) -> None:
    """H-dack20: feed the reply-sized detected-ACK search one window (inert unless its flag is on).

    Only a window the detector was armed for counts, read BEFORE ``ingest`` clears what was in
    flight: a reply's start (a detection's lag, else a coded frame's ``last_reply_at_s``) is a
    sample, a window that heard nothing is a miss."""
    phy = getattr(link, "dack_phy", None)
    armed = getattr(link, "detected_ack_armed_fn", None)
    if phy is None or not getattr(phy, "reply_sized_search", False) or armed is None or not armed():
        return
    if not any(h is not None for h in heard):
        phy.observe_miss()
        return
    if any(isinstance(h, DetectedAckRx) for h in heard):
        phy.observe_reply(getattr(phy, "last_lag_s", None))
    else:
        phy.observe_reply(getattr(link, "last_reply_at_s", None))


def _stamp_tx(link: AdaptiveLink, sess) -> None:
    """Tell the session the rung its next burst keys and whether that is the fade fallback's (the turn layer's slow
    start: a rung the session fell to in silence carries one block until a turn on it is answered). The session's own
    ``rate_idx`` is fixed at construction; the link stamps the keying rung on copies of the frames."""
    sess.tx_rung_idx = int(link.tx_rung)
    sess.tx_on_fallback = link.fade_fallback_rung is not None


def absorb_window(link: AdaptiveLink, sess, heard: list, meas: float,
                  doppler_hz: float | None, feed: DeliveryFeed | None, burst_over: bool = False):
    """Everything a receive loop does to the session after a window decodes. Returns the next action.

    ONE implementation of the post-window order, so the station, the wall-clock sim's blocking
    path and the streaming receiver cannot drift apart again (they did: the sim and
    :class:`~arq.streaming_rx.StreamingReceiver` kept ``on_burst -> on_peer_report -> rechunk``
    after the station moved on). The station's order is the reference:

    ``ingest -> on_peer_report -> OLLA feed -> rechunk -> advance`` (the feed before the build since 2026-11-28, so the
    reply carries this window's report). The peer's report of
    our path (``snr_q``) is decoded by ``ingest``; feeding it to the link and re-cutting the send
    queue BEFORE ``advance`` builds the burst is what lets the first DATA burst fly at the
    reported rung rather than the anchor (the cold-start anchor-burst fix, ``arq/turn.py`` issue 1).
    A cross-fs downshift keeps the old post-build re-cut (:attr:`AdaptiveLink.tx_on_anchor_fs`).

    ``meas`` passes through UNCHANGED, NaN included (the ON_BURST SNR CONTRACT — ``TurnSession``
    guards it). ``doppler_hz`` is the caller's effective Doppler: the station's measured-else-
    negotiated value, or a sim's fixed operand. ``feed=None`` skips the OLLA feed.
    ``burst_over`` is True when the receiver ended the window at the burst's announced end.

    WS2.y (receiver-commanded rate): the feed bills the window we just RECEIVED
    (:func:`feed_outer_loop`), and the resulting offset is pushed into the session's report
    (``sess.snr_report_offset_db``) — which is how it reaches the peer's transmit rung. It lands
    on the NEXT burst built; the report the peer decodes is recorded from the keyed bytes in
    :meth:`AdaptiveLink.transmit`, so the one-turn lag cannot split the two ends' maps.
    """
    in_session = bool(getattr(sess, "in_session", False))   # before ingest mutates the state
    link.own_doppler_close_window()   # G1 D2: one entry per receive window, closed before the reply's command
    # Y1/Y2 research: a window that resolved on a located, undecoded frame (D4 (a)) is something heard, not silence.
    sess.window_missed_frame = bool(getattr(link, "last_window_missed_frame", False))
    link.last_window_missed_frame = False      # read once: a later window that never resolves must not inherit it
    try:   # Yr research: the peer may be keying robust frames -- the rung we command, the rung we last heard, or our
        # fade-fallback listen armed by silence (its walk can run ahead of our command). Broad on purpose: a silent
        # responder costs only cadence, and the initiator always seizes.
        # The rung the peer last keyed DATA on, not any frame: control rides robust tiers whatever the path (the CONNECT
        # on rung 7 read a coherent session as robust, and v7's responder answered on the anchor: P4 mpg10 s1 0.504x).
        data = [f for f in (getattr(sess, "ingested_frames", None) or []) if f.type is FrameType.DATA]
        if data:
            sess._peer_data_rung = int(data[-1].rate_idx)
        last = getattr(sess, "_peer_data_rung", None)
        step = max(1, int(link._ctl.fade_fallback_after_silent_windows))
        armed_by_silence = bool(link._s2_enabled and link._consecutive_silent >= max(1, step - 1))
        sess.peer_path_robust = bool(link.link(link.rx_rung).is_robust or armed_by_silence
                                     or (last is not None and link.link(int(last)).is_robust))
    except Exception:
        sess.peer_path_robust = False
    try:
        link.y_listen_all = bool(sess._y_on() and not sess._owns_silence())
    except Exception:
        link.y_listen_all = False
    _dack_feed(link, heard)
    if burst_over:
        # The window ended at the peer burst's announced end (`TurnConfig.reply_at_announced_end`).
        # Passed only when true, so a session object without the keyword is untouched.
        sess.ingest(heard, link.crawl_report_snr(meas), doppler_hz, burst_over=True)
    else:
        sess.ingest(heard, link.crawl_report_snr(meas), doppler_hz)
    # The peer's turnaround as measured on its replies (frame v9: no declaration on the wire); until two replies have
    # been measured the session keeps its cold value (the station's 2.55 s, `TURNAROUND_COLD_S`).
    measured = link.measured_turnaround_s
    if measured is not None and hasattr(sess, "turnaround_s"):
        sess.turnaround_s = float(measured)
    # Reply-latency sample for the adaptive reply window (inert unless `cfg.adaptive_reply`).
    if any(h is not None for h in heard) and hasattr(sess, "observe_reply_latency"):
        sess.observe_reply_latency(getattr(link, "last_reply_at_s", None))
    # The a-priori claim's session identity (`AdaptiveLink.known_for`): the session's own id
    # once a session exists, None in IDLE — where a responder has not yet adopted a caller's
    # id and must not force one. Set here, after ingest, so the id a CONNECT just carried is
    # in place for the next window; read only while `known_bits == "session"`.
    from .turn_layer import full_turn_s, n_max as _n, warm
    # The turn layer's window covers the peer's full turn (prd_turn_layer §3.5 rule 3, its 4a form): the longest
    # full turn of the rungs the peer may key next, so a train never outlasts the ceiling sized from the peer's
    # last, shorter burst (stack-sim 2026-11-09: a responder keyed recovery twice into a 57 s train).
    # Only for a rung that flies trains (robust, more than one block a turn): coherent turns keep today's ceilings,
    # and a deep session's fallback-listen rung is not a train it is being sent (widening every candidate cost
    # protosim 0.83-0.89x on four cells, the listener waiting a full slot after any lost reply).
    warm(link)
    cands = {link.rx_rung, getattr(link, "_peer_tx_rung", None)}
    turns = [full_turn_s(r) for r in cands
             if r is not None and r in link.rungs and link.link(r).is_robust and _n(r, link=link.link(r)) > 1]
    sess.turn_layer_peer_turn_s = max([t for t in turns if t] or [0.0])
    # Rule 3's control shape: the longest reply the peer may key when it has no data, CONNECT geometries excluded.
    sess.turn_layer_reply_max_s = max(link.control_reply_shapes_s() or (0.0,))
    link.expected_session_id = None if getattr(sess, "is_idle", True) \
        else int(getattr(sess, "session_id", 0)) & 0xFF
    frontier = getattr(sess, "rx_frontier", None)
    link.expected_frontier = None if link.expected_session_id is None or frontier is None else int(frontier) % (1 << 16)
    # Rate adaptation consumes the PEER's wire report of OUR path, not our measurement of theirs.
    # An unknown wire Doppler falls back to the operand both ends share, the negotiated one, never to
    # this end's own measurement (`doppler_hz`): the peer cannot know that value, so it would predict
    # a different rung (`AdaptiveLink.shared_doppler_hz`). Our measurement still goes on the wire, in
    # the report `ingest` stamps, which is where the receiver-commanded design puts it.
    link.shared_doppler_hz = getattr(sess, "negotiated_doppler_hz", None)
    # Frame v9: the Doppler this end maps its commands with is its own measurement, quantized as the frames carry it;
    # the session predicts the command a detected ACK would carry with the same map.
    link._path_doppler = _dq_doppler_or(quantize_doppler(getattr(sess, "path_doppler_hz", None)),
                                        link.shared_doppler_hz)
    sess.command_of = link.command_for
    sess.dack_covers = link.detected_ack_covers
    link.on_peer_report(sess.peer_snr_db, getattr(sess, "peer_command", None))
    link.observe_acks_unheard(getattr(sess, "acks_unheard", 0))
    # OLLA, receive side: bill what we decoded of the peer's burst (or the silence), then fold the offset into what we
    # report, BEFORE the reply is built: the reply this window keys carries this window's report. Billed after
    # `advance` (until 2026-11-28), the first reply after a decode carried the previous window's offset: a receiver
    # that decoded the first frame of a fade at -12.7 dB reported -21.0 with the silence it had just cleared, and
    # commanded rung 6 (`docs/bench_results/rc_alpha_2026-11-28.md`, `sim`). Sender timeouts touch retransmission
    # only, never rate.
    if feed is not None:
        feed_outer_loop(link, sess, in_session, feed)
        _feed_ledger(link, sess, in_session)
    sess.snr_report_offset_db = link.olla_offset_db
    if link.tx_on_anchor_fs:
        _stamp_tx(link, sess)
        sess.rechunk(link.tx_k, link.tx_max_burst_frames, link.tx_frame_airtime_s)
        action = sess.advance()
    else:
        action = sess.advance()
        _stamp_tx(link, sess)
        sess.rechunk(link.tx_k, link.tx_max_burst_frames, link.tx_frame_airtime_s)
    link.observe_unanswered(getattr(sess, "unanswered_bursts", 0))
    # C1 S2: tell the session how long a fallback frame would be, so its listen CEILING is wide
    # enough for one if the peer has jumped. Bridged here rather than through `TurnConfig`
    # because it moves every turn, exactly like the report offset above; `None` restores the
    # ordinary pricing the moment a window decodes.
    # C1 S2: a fallback STEP is a new hypothesis, not a repeat of a dead rung, but the give-up
    # budget counts it the same and kills the session mid-walk (measured: it reaches the second
    # robust rung of six by its seventh silent window). Credit the session when the rung actually
    # changes. Enabled at `fade_fallback_extra_windows = 4` (owner gate 2026-09-26).
    # A short control frame rescued by an UNARMED listener (`short_control_last`) carries the
    # short geometry's rung, not the peer's fallback rung; mirroring it ratchets both ends onto
    # rung 7 (fade+6-to-0: 21 -> 19, 16 seeds 0.74x). Pricing still sees it via the session.
    # Nor does an establishment frame: a CONNECT_ACK keyed on a robust CONNECT tier's geometry names that tier, not a
    # fallback the peer descended to. Mirroring it put the initiator on rung 8 while the responder commanded rung 10
    # from the same report (stack-sim 2026-11-10, -2 dB@4k: both 10-block trains missed, 10 kB in 1142 s; BACKLOG 2h).
    establishment = bool(heard) and all(isinstance(f, Frame) and f.type in _ROBUST_CONNECT_TYPES
                                        for f in heard if f is not None)
    # Only a window that heard a frame moves it: an empty one re-copied the session's `_peer_rate_idx`, which still named
    # the CONNECT_ACK's tier, so the guard above held for one window and leaked on the next (RF-bench s359, 2026-12-01:
    # rung 7 keyed at -13.3 dB against a commanded rung 14, then six minutes of ceiling collisions).
    any_heard = any(f is not None for f in heard)
    if not getattr(link, "_rescued_short", False) and not establishment and any_heard:
        link._peer_tx_rung = getattr(sess, "_peer_rate_idx", None)
    link._rescued_short = False
    # Rung 15's drive gate for the direction the PEER keys: its CONNECT's CAP_CALIBRATED_DRIVE.
    link.peer_drive_calibrated = bool(getattr(sess, "peer_calibrated_drive", False))
    # Rung 0's family gate for the same direction (A13 Step 2): its CONNECT's CAP_CALIBRATED_FAMILY, once heard. Before the
    # CONNECT is heard the peer keys no data, and a session stand-in without the property keeps the default (calibrated).
    if getattr(sess, "_peer_caps_known", False):
        link.peer_family_calibrated = bool(getattr(sess, "peer_calibrated_family", True))
    link._connect_unconfirmed = bool(getattr(sess, "connect_unconfirmed", False))
    _tx_fb = link.fade_fallback_rung
    if _tx_fb is not None and _tx_fb != getattr(link, "_last_fade_rung", None):
        extra = int(getattr(link._ctl, "fade_fallback_extra_windows", 0))
        if extra > 0:
            sess.retries = max(0, int(sess.retries) - extra)
    link._last_fade_rung = _tx_fb
    _y_all = getattr(link, "y_listen_all", False)
    link.y_listen_all = False      # Y's full robust listen widens what this end decodes, not how long it waits
    _fbs = link.fade_listen_rungs
    link.y_listen_all = _y_all
    sess.fade_fallback_airtime_s = (
        max(float(link.rung_worst_frame_airtime_s(r)) for r in _fbs) if _fbs else None)
    sess.fade_fallback_burst_cap = (
        max(int(link.link(r).max_burst_frames) for r in _fbs) if _fbs else None)
    # And be ready for the rung we COMMANDED, whether or not a fallback is armed. `rx_rung` is
    # what our newest report tells the peer to fly; the session's own `_peer_rate_idx` is what we
    # last heard, and the first burst after any rate change falls in the gap between them.
    try:
        sess.commanded_frame_airtime_s = float(link.rung_worst_frame_airtime_s(link.rx_rung))
        sess.commanded_burst_cap = int(link.link(link.rx_rung).max_burst_frames)
    except (IndexError, KeyError, ValueError):
        sess.commanded_frame_airtime_s = None
        sess.commanded_burst_cap = None
    return action
