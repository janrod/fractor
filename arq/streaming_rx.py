"""WS2 stage 2.4 — the incremental acquisition / decode pipeline.

On the deployable since 2026-09-13 (WS2 step 3): ``station_v0_03.live()`` receives every turn
through :meth:`StreamingReceiver.capture_burst` over a
:class:`radio.streaming.SoundCardStreamingCapture` (``--legacy-rx`` restores the blocking
record). The real backend paces its own polls (``SoundCardStreamingCapture.advance``, see the
pacing contract in ``receive_window``). Registered `required` as
scripts/tests/test_reachability.py::streaming_receive.

The 2026-08-29 review's finding T1 (``docs/reference/prd_streaming_receive.md`` §1): the live
loop records its *full* derived window before it decodes or replies, so the sender's short
listen window structurally cannot contain the peer's reply. Stage 2.3 landed the streaming
*substrate* (:class:`radio.streaming.StreamingCapture` + the sim/mock backends). This module is
stage 2.4: the **poll-loop pipeline** that consumes that substrate — slide the calibrated
Schmidl-Cox detector (:meth:`modem.otalink.OTALink._detect`) over the ring buffer as a leader
detector, localize the burst onset, and decode frames as their audio completes, replying when
the burst ends rather than after a worst-case record (PRD §3.3–§3.4).

**Scope discipline (PRD §2 "changes WHEN, never WHAT").** This is receiver-side plumbing over
:class:`arq.link.AdaptiveLink` and :class:`radio.streaming.StreamingCapture`. It does **not**
touch the state machine, the wire, or the decode path: the audio it hands to
:meth:`AdaptiveLink.receive` and the ``n_slots`` it passes are the same the blocking loop would
compute for the same span, so the ``run_station_sim`` decode gate stays bit-exact (PRD §6 stage
2.4). What changes is *when* the detector runs (every poll over a sliding sub-window, vs once
over a fixed record) and *when* capture stops (at the burst-end signal / listen ceiling, not
after a blind fixed window — the reply-at-burst-end timing win 2.5 wires into the state
machine).

**The R5 in-session onset design (PRD §3.3, the blocking design constraint).** In-session the
sliding detect is a *timing tool only* — it localizes where the burst starts so the decode can
be handed the right span, and it **never gates in-session admission** to
:meth:`AdaptiveLink.receive` or the Chase feed. Two constraints make this safe:

* **(a) prior-constrained search** — in-session the reply is expected at ``turnaround ± guard``
  after our own key-down, so the onset search runs over that prior window first; a confident
  detect merely refines the offset;
* **(b) decode-anyway fallback** — when no confident onset is found, the receiver decodes anyway
  from the fixed slot offsets (today's implicit behaviour), so a localization miss degrades to
  today's cost, never to a lost burst or a lost Chase look.

The seam is real and measured (``arq/link.py:333`` — a decodable faded burst reads CFAR ≈ 23
while the AWGN noise max is 27.7, the distributions overlap) and the Chase feed threshold
``feed_k ≈ 30 > 23`` (``link.py:416``): if the sliding detect decided which audio reaches
``receive_burst`` in-session, the −5/−6 dB two-look combining result (0/24 solo, 5/6 with two
looks) would be silently forfeited. So the pipeline hands the **whole detected/fallback span**
to ``receive``; the presence decision inside it stays the window-gate-vs-anchor-rescue path
``AdaptiveLink`` already owns (window-gated only when ``idle`` — before a session — exactly as
today).

**The decode-placement model (PRD §4), which the parity test hardens against.** A single-threaded
poll loop; the ring buffer fills concurrently (the backend's virtual/real clock). Each poll runs
one detect pass over the ring's new audio; detect and decode **serialize** on the poll thread.
:class:`PollAccounting` records the exact call pattern (detect polls, per-frame decodes including
the anchor-rescue second pass) so ``CpuModel`` charges what the pipeline invokes and the two
cannot drift (the ``test_cost_model_burst_structure_matches_what_the_phy_transmits`` precedent,
``CLAUDE.md`` measurement discipline). **Placement caveat (2.4 as-built, stage review):** this
pipeline performs ONE :meth:`AdaptiveLink.receive` over the assembled span *after capture ends*.
The per-frame cost *arithmetic* equals PRD §4's incremental model, but the decode *placement*
diverges from it (no per-frame decode overlapping the next frame's airtime). Until true
incremental decode lands, a 2.5 cycle/latency measurement must place the decode cost **after**
capture — or §4's top-rung keep-up arithmetic will silently disagree with what the pipeline
actually does.

**The sub-window length is load-bearing and measured** (re-measured 2026-08-29 after the stage
review — the first numbers recorded here, "0.4 s → 746 / 0.5 s → 818 at −5…−8 dB", failed
replication: they were measured on a different geometry and stamped with the wrong operating
point, the project's named worst error class). Schmidl-Cox needs the *whole* ``m·ls`` preamble
repeat (0.107 s at the anchor) present in the window; below ~0.4 s the statistic collapses at
**both** operating points. Sliding max CFAR over a 1-frame anchor burst, 0.1 s step:

* clean audio (no noise): 0.3 s → 1.0 (total collapse), 0.4 s → 43, 0.5 s → 88, 0.6 s → 108;
* leg-a streaming geometry (band-floor noise, −5…−8 dB@4k, 6 seeds): 0.3 s → median 9–13
  (collapse), 0.4 s → median 31–47, 0.5 s → median 21–28, 0.6 s → median 19–28. Detection at
  k = 30 is *partial* at these depths (~2–4 of 6 seeds), and the sliding-max statistic is
  multiple-comparison inflated (~26 looks per stream; noise-only sliding max reaches ~31), so
  detection comparisons must be made at **matched false-alarm rate** — the sweep's FA leg
  (``scripts/run_streaming_rx_sweep.py`` leg (a)).

The 0.5 s default is kept: 0.3 s collapses, 0.6 s loses onset localizations at −6 dB (leg (b):
1/4 vs 3/4), and 0.4 s reads a *higher* median on this geometry (k is window-length-dependent —
the recorded gate-PRD §10 question, not resolved here); 0.5 s gives margin over the preamble
span at a mid-curve detect cost (leg (c)).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import functools
import os

import numpy as np
from scipy.signal import butter, sosfilt

from modem.passband import PassbandModem
import modem.decode_budget as decode_budget

from .decode_queue import DecodeQueue, SpanDecodeJob
from .link import AdaptiveLink, DeliveryFeed, absorb_window
from .turn import MAX_KEYDOWN_AIRTIME_S, DetectedAckRx, TurnAction, TurnSession, TurnState

__all__ = [
    "gapless_lookback_s",
    "GAPLESS_LOOKBACK_MAX_S",
    "KEYUP_GUARD_S",
    "DEFAULT_SUBWINDOW_S",
    "DEFAULT_POLL_S",
    "DEFAULT_ONSET_GUARD_S",
    "PollAccounting",
    "OnsetEstimate",
    "BurstOutcome",
    "CapturedBurst",
    "StreamingReceiver",
    "commanded_listen_floor_s",
]

# Sub-window length for the sliding detector, in seconds. Sized to at least one preamble span
# (0.107 s at the anchor) plus alignment guard so the whole Schmidl-Cox repeat is present in the
# window — below ~0.4 s the statistic collapses at every measured operating point (clean audio:
# 0.3 s → CFAR 1.0; leg-a noise at −5…−8 dB@4k: 0.3 s → median 9–13). 0.5 s is kept over 0.4
# (higher median on this geometry) because 0.5 gives margin over the preamble span and 0.6 s
# already loses onset localizations at −6 dB — see the module docstring for the full table.
DEFAULT_SUBWINDOW_S = 0.5
# Poll cadence: how much new audio to accumulate between detect passes. A smaller cadence finds
# the onset sooner (lower localization latency) but charges more detect passes per second of
# audio; the trade-off is the OQ1 cost-vs-cadence curve. 0.1 s is ~13 polls over a 1.3 s anchor
# frame — dense enough to localize within a poll, cheap at ~0.017 s/pass on M4 (PRD §4).
DEFAULT_POLL_S = 0.1
# In-session onset prior half-width: the reply is expected at ``turnaround`` after our key-down,
# so search ``[reply_at - guard, reply_at + guard + one burst]`` first (R5(a)). Generous because
# the prior itself is coarse (PTT jitter ~0.3 s); a miss just falls back to decode-anyway.
DEFAULT_ONSET_GUARD_S = 1.0
# Explicit tail guard on the announced-count stop (stage review nit): the last frame's audio
# extends past its nominal airtime by the transmit bracket's tail silence (0.1 s) plus the RRC
# span; stopping at exactly onset + n×airtime would clip it were the onset estimate early. One
# poll quantum of margin on top. The refined onset (accurate to ~10 ms) no longer over-covers
# this by accident, so the guard is explicit rather than luck.
ANNOUNCED_TAIL_GUARD_S = 0.25
#: A robust frame located and missed answers at its end (BACKLOG 2u D4, owner GO 2026-11-29: ARDOP's IRS answers a frame
#: it failed to decode at that frame's end). Only a detection that starts within this long of the window's expected
#: reply start is the peer's burst: a half-duplex peer keys right after our turn, and a false detection later in the
#: window must not end it early. 5 s covers the bench's turnarounds (0.3-2.1 s) with the robust preamble's 8 s
#: refinement slack left out.
MISSED_FRAME_START_TOL_S = 5.0
#: ... and only a frame whose payload is on the air: :meth:`modem.split_baud.SplitBaudLink.payload_presence`'s z-score
#: over the missed span. Measured on the bench's dumped windows (`RF-bench` audio, 2026-11-29): rung-14 frames 65-207
#: (slipped ones 65-81), noise-only spans -1.2 to 1.1; a false detection on noise keeps the ceiling, as before.
MISSED_FRAME_PRESENCE_Z = 10.0
# ---- the frame-driven receiver (prd_frame_driven_receiver_2026-11-22.md) ------------------------------------- #
# The coherent trigger: Schmidl-Cox CFAR on half-second sub-windows hopped by a quarter window. Low on purpose: it
# only buys a PN confirmation (~9 ms CPU), never a decode. On the bench recordings of 2026-11-22 a +15 dB@4k CONNECT
# read CFAR 20.5 on one sub-window alignment and 32.8 on another, against the localization threshold of 30
# (`rx_frame_driven_audit_2026-11-22.md` §10).
COHERENT_TRIGGER_K = 10.0
DETECT_HOP_FRACTION = 4
# The confirmation: the normalized correlation of the acquired frame start against the known PN preamble. A tone
# repeats as a Schmidl-Cox preamble does and fires the trigger (the peer's drive-calibration ramp and CW ID, up to
# CFAR 1060); it does not match the PN. Bench recordings: real preambles 0.86-0.97, noise at most 0.33 (93 crossings).
PN_CONFIRM_RHO = 0.45
#: Half-width of the confirmation's PN search around the acquired start (s): covers a bare acquisition's coarse error
#: near a rung's floor (26 ms measured, stack-sim F_wgn0_s1), where the span decode's known-symbol timing recovers.
PN_CONFIRM_SEARCH_S = 0.1
#: The bar for the PN preamble's first half (the 60-symbol preamble of rungs 0, 1, 11 and 15). Calibrated
#: 2026-11-22 (`passband-sim`, Mac mini): on 1 h of AWGN (9295 triggers) the half template's rho peaked at 0.518 where
#: the full template's peaked at 0.362 (its bar 0.45 sits 0.09 above); 0.60 sits 0.08 above. Rung-11 frames under
#: `moderate` at +4 dB@4k: 113 of 118 decodable confirmed (30 by the full template alone); AWGN +2 dB: 128 of 128 (59).
PN_SHORT_RHO = 0.60
#: The confirmation's grey zone (falsifier 7, 2026-11-22): a trigger whose PN rho is at least this but under
#: PN_CONFIRM_RHO is confirmed on the whole frame's known symbols (`StreamingReceiver._known_score`) instead.
KNOWN_GRAY_RHO = 0.25
#: The known-symbol score that confirms a grey-zone trigger. Calibrated 2026-11-22 (`passband-sim`, Mac mini): on 4 h
#: of AWGN (11453 grey-zone checks) the score peaked at 0.282 (p99.9 0.275); every decodable grey-zone frame under
#: `moderate` at -2 and +2 dB@4k scored >= 0.52 (37 frames).
KNOWN_CONFIRM = 0.40
# A confirmed coherent start this close to one already scheduled is the same frame (the trigger fires on several
# sub-windows of one preamble).
COHERENT_SAME_FRAME_S = 0.3
# Schedule kinds that decode a frame the detector confirmed (or check one it nearly did); the rest are speculative,
# decoded where the session expects a frame. Among due entries the confirmed run first.
DETECTED_KINDS = frozenset({"first", "burst", "grow", "kcheck"})
SPECULATIVE_KINDS = frozenset({"expected", "efirst", "shape", "dack", "eburst"})
# The noise reference for the coherent trigger's second statistic: the median of this many recent sub-windows' metric
# medians that did not trigger. The window's own trimmed median is a poor reference when the frame fills it: a short
# frame padded to a large block repeats, so its own payload raises the median (a rung-0 CONNECT read CFAR 7 where a
# rung-0 DATA frame with the identical preamble read 53, `sim`, 2026-11-22). Cell-averaging CFAR with leading
# reference cells is the standard form; the streaming receiver has the history for free.
NOISE_REF_WINDOWS = 16
NOISE_REF_MIN = 4
# A hop judged before the reference was clean is judged again when it falls. A station's first window has no history: the
# quietest median so far stands in, then the median of the first NOISE_REF_MIN, and when the frame is already on the air
# those are the frame's own sub-windows. A rung-0 CONNECT keyed 0.15 s into the responder's first window read a stand-in
# of 0.67-0.83 against its peak of 0.999, so it never triggered and the session's first CONNECT was lost on every seed;
# 1.0 s in, the first quiet sub-window read 0.004, which puts that hop at 232 against a threshold of 10 (wall-clock sim,
# acceptance F A2, 2026-11-25). The median reference stays polluted for ~2.5 s more (judged again on it, the CONNECT was
# heard at 2.7-3.3 s and its reply collided with the caller's retry on one seed of three), so the second look is against
# the quietest sub-window itself. This many of the window's recent untriggered hops are kept for it.
REJUDGE_HOPS = 32
#: A kept hop is judged again only when the quietest sub-window since is at most this fraction of its reference.
REJUDGE_DROP = 0.5
#: The second look's threshold on peak / quietest median. The quietest of a window's medians is a biased-low reference,
#: so the bar is ten times the trigger's: calibrated 2026-11-25 (`sim`, wall-clock channel, rung 0 at +26 dB@4k, 12
#: seeds each) on a first window's CONNECT, whose hops read >= 117, against noise-only first windows, whose every hop
#: read <= 84 against the whole window's quietest median (its worst case). The margin is thin; a miss costs one PN look.
REJUDGE_K = 100.0
# How much audio before a detected or expected frame start a span decode includes: the acquisition's own search
# margin plus the timing uncertainty of the detection (one hop) or of the peer's turnaround.
SPAN_LEAD_S = 0.5
EXPECTED_LEAD_S = 1.0
# A detected coherent start counts as covered by an expected decode only if that decode runs no later than the
# detection's own would, plus this slack (step 8, 2026-11-23). The expected decode is timed from the session's declared
# turnaround, a bound; at the bench's 2.54 s a reply that began 0.2-0.45 s in was covered by an expected decode due
# 2.2-2.4 s after the frame ended, its detection never got a decode of its own, and it was heard that late (stack-sim,
# step 7's trace, `frame_driven_validity_2026-11-23.md`). PRD §2: a frame is decoded once over its own span at its end.
COVER_LATE_S = 0.25
# The measured reply start, for detected ACKs only (step 9, 2026-11-23). A detected ACK has no preamble, so no detector
# times it, and its decode is timed from the declared turnaround, a bound: at the bench's 2.54 s step 8 heard one at
# 3.41 s that main heard at 0.93 s (stack-sim, wgn10 s2, 0.880x main). The receiver keeps the starts of the replies it
# decoded in session (coherent: the acquired start; a detected ACK: its detector's lag), on the window's own clock, and
# adds a detected-ACK decode at their high quantile plus a guard. The decode at the bound stays. Step 7 applied the
# estimate to every expected decode after 3 samples and shared one group between them: it fired all three of its
# falsifiers (mpg10 0.37x step 6, the group's doing; the estimate armed in a session's 4th window). ARDOP and VARA
# measure the turnaround rather than fix it (`prior_art_arq.md`); here the receiver measures it on its own clock.
REPLY_START_HISTORY = 16
REPLY_START_MIN = 2
REPLY_START_QUANTILE = 0.9
REPLY_START_GUARD_S = 0.1
# The guard after a coherent frame's modulated end before its span is decoded: the acquisition times the preamble to
# the sample, so this covers the pulse runout and the poll, not a timing doubt.
DETECT_DECODE_GUARD_S = 0.05
# A detected coherent frame's first-frame decode at a shorter candidate's end (2ad, `cm5_stacksim_2026-12-07.md`): when
# the commanded rung's frame is longer than the candidate and not among its rungs, and the band in the frame's own
# passband still holds OUTRUN_HOLD_FRAC of the frame's in-band power above the floor just past the candidate's end, the
# frame is still keying and that decode cannot pass. It is skipped; the longer candidates keep the shorter rungs' second
# chance (`_coherent_fitting_rungs`), so a wrong skip costs the shorter frame's latency, never the frame. Judged only
# where the frame stands OUTRUN_MIN_SNR above the floor in band (power ratio), so the floor's spread over the short look
# cannot pass for a keying frame (0.5: no single frame called long in 1400 trials, 0 to -8 dB@4k, deciding to about
# -4 dB@4k; 0.3 called 5 of 400 long at -6/-8 dB, `sim` 2026-12-07); below it the decode runs as before.
OUTRUN_HOLD_FRAC = 0.5
OUTRUN_MIN_SNR = 0.5
#: The look past the candidate's end: from this offset, up to this long, at least the minimum (s).
OUTRUN_LOOK_OFFSET_S = 0.01
OUTRUN_LOOK_MAX_S = 0.25
OUTRUN_LOOK_MIN_S = 0.03
#: The floor is read in the peer's lead silence before the preamble (0.3 s keyed, no audio): this span of it (s before
#: the detected start). The frame's own power is read over its last OUTRUN_FRAME_TAIL_S before the candidate's end (but
#: not before the first offset past the start), up to the second offset before the end: next to the look, so a slow fade
#: lowers both. Against the whole frame, a fade at the end read as the frame ending: stack-sim mpm15 on the CM5 (the doomed
#: decode ran, the reply deferred); over 200 Watterson draws a rung-10 frame read as keying at rung 3's end 142 -> 175 on
#: `moderate` +15 dB@4k, 125 -> 142 on `poor`, single frames 0 of 3000 (`sim`, 2026-12-07).
OUTRUN_FLOOR_S = (0.27, 0.04)
OUTRUN_FRAME_S = (0.1, 0.05)
OUTRUN_FRAME_TAIL_S = 0.3
# The guard after a coherent burst's key-down end (its 0.1 s tail silence included) before the window resolves and the
# reply may key: the peer has unkeyed, and our own reply opens with its lead silence. Robust frames keep
# ``ANNOUNCED_TAIL_GUARD_S`` (their end is the frame's own length, unmeasured against the bench).
RESOLVE_GUARD_S = 0.05
#: H-idle part 2: detections of different preamble lengths whose starts lie this close are one preamble.
SAME_START_S = 2.0
#: How far a detection must outscore the one already scheduled, on an idle window, to be its own burst rather than a
#: re-crossing of it: payload re-crossings measured 0.62-0.65 against L192's 0.6219 threshold (2026-10-06), true
#: CONNECT preambles 0.77-0.96 inside a 0.595 near-threshold crossing (stack-sim replay, 2026-11-11).
OUTSCORE_MARGIN = 0.1
#: B5 (owner GO 2026-11-25): two detections of different preamble lengths whose starts lie this close are the nested
#: correlators (48, 192, 384 symbols) firing on one preamble, not a re-crossing: 0.04 s apart on the weak re-fly's s300
#: (L48 13.733, L192 and L384 13.691), where a payload re-crossing lands seconds into the frame.
NESTED_START_S = 0.5


#: Part c2 (2026-10-03): a never-latched window probes only when a co-channel carrier shows as an
#: in-band line at least this far above the median bin (:meth:`StreamingReceiver._narrowband_line`),
#: and never with less than PROBE_HEADROOM_S of capture arena left.
LINE_DB = 20.0
PROBE_HEADROOM_S = 5.0
#: Part (c2) v5: the line test runs on the window's REPLY GAP -- the stretch before the peer can
#: have keyed (the expected reply start less this guard, clamped to [GAP_MIN_S, GAP_MAX_S]).
#: Fractor's own tones are lines too (every robust rung trips a 1 s line test, and strong
#: coherent bursts 4-54 % of the time), but none of them can be in the gap; a co-channel carrier
#: is. Bench, first 0.3 s of 143 recorded windows: clean <= 14.9 dB, CW at the IC-7300 32-38 dB.
GAP_GUARD_S = 0.25
GAP_MIN_S = 0.25
GAP_MAX_S = 1.0
# O2 (owner gate 12, 2026-09-28): the most scheduled decodes one window may run on crawl-detector
# detections. A detection costs one whole-buffer decode at the detected burst's computed end; a
# foreign or false signal that kept crossing the threshold would otherwise spend a decode per
# candidate frame length for as long as the window lasts. Six covers a real burst's whole candidate
# group (three lengths at most, each with at most two frame lengths) with one spare.
CRAWL_DETECT_MAX_DECODES = 6

def commanded_listen_floor_s(link: AdaptiveLink, sess: TurnSession) -> float:
    """The shortest in-session listen ceiling that holds one frame of the rung we COMMANDED.

    ``TurnSession._listen_for`` already widens to the commanded rung (``commanded_frame_airtime_s``,
    bridged by :func:`arq.link.absorb_window`, commit d6fddb9) -- but it is read when ``advance``
    builds the :class:`TurnAction`, and the command itself is only recorded when the report is
    KEYED (:meth:`AdaptiveLink.transmit` -> ``_note_report``), which is after. So the window that
    follows every rate command was priced for the PREVIOUS command: measured 2026-09-27
    (``docs/bench_results/crawl_window_ceiling_2026-09-27.md``, ``passband-sim``) a responder that
    had just commanded rung 7 listened 5.39 s for a 25.56 s frame. With the carrier tracker blind
    to a crawl carrier the ceiling cut the burst; with it latched, the capture overran its arena and
    ``StreamingReceiver`` raised. By the time the receive window opens the command IS known, so the
    receiver takes the floor itself: one frame of ``rx_rung`` plus the turnaround and listen guard,
    the same terms ``_listen_for`` prices. One frame, not a burst: a robust rung carries one frame
    per burst, and a coherent burst is visible to the tracker, which holds the ceiling open while
    the carrier is up. IDLE windows are untouched (no command has been keyed). Widening only.
    """
    if getattr(sess, "is_idle", True):
        return 0.0
    try:
        frame_s = float(link.rung_worst_frame_airtime_s(link.rx_rung))
    except (IndexError, KeyError, ValueError):
        return 0.0
    # A peer that hears us on a robust rung answers on that rung (C1 S2's mirror), so its frame is a reply this window
    # must hold too (defect fix 2026-11-09). stack-sim 2026-11-09 (ramp, -6 dB@4k): after a rung-9 DATA frame the
    # window was priced for the commanded coherent rung (5.1 s), the peer's 18.2 s rung-9 KEEPALIVE outlasted it before
    # its 8 s preamble could be detected, and the next DATA keyed into it (12.3 s collision).
    mirror = getattr(link, "_mirror_listen_rung", lambda: None)()
    if mirror is not None:
        try:
            frame_s = max(frame_s, float(link.rung_worst_frame_airtime_s(mirror)))
        except (IndexError, KeyError, ValueError):
            pass
    return frame_s + float(sess.turnaround_s) + float(sess.cfg.listen_guard_s)


#: Reply-shape decodes (owner GO 2026-11-24, `prd_speculative_decode_bound_2026-11-23.md`; the owner's B3 choice the
#: same day, `shape_decode_grid_2026-11-24.md`): only the detected-ACK shapes are decoded speculatively, each despread
#: alone (option A, the incumbents' rule: decode after sync, and a detected ACK has no preamble). The A/B arms ("own",
#: options B with C, and the base candidate's every-shape decodes) were deleted at the merge (owner).

#: How often the poll loop looks for a decode's result while the decode worker runs it (BACKLOG 4c, step b): two of
#: stack-sim's 10 ms stand-in blocks, so a finished decode is seen within that, not at the end of a 0.1 s poll.
AWAIT_POLL_S = 0.02
#: The final-decode budget (owner GO 2026-11-24, `prd_final_decode_budget_2026-11-24.md`; SP-3's §6 and §7.1 ported from
#: `sp3/turbo-budget`, `prd_window_turbo_budget_2026-10-19.md`): a decode whose result resolves the window may spend
#: `BUDGET_REPLY_MARGIN` of the reply slot (turnaround + listen guard) in symbol-iterations at the station's measured
#: ``t_symiter``, never less than one full frame. Off unless ``final_decode_budget`` (``FRACTOR_FINAL_DECODE_BUDGET=1``).
BUDGET_REPLY_MARGIN = 0.8
#: ``t_symiter``, seconds of thread CPU per symbol-iteration, measured once per process (`calibrate_t_symiter`).
_T_SYMITER_MEASURED: dict = {}
#: The fixed calibration decode: this many seeded anchor frames at `T_SYMITER_CAL_SNR_DB` (far below the floor, so every
#: turbo loop runs to its limit), decoded unbounded, twice; the faster run is kept (the first carries one-off warm-up).
T_SYMITER_CAL_FRAMES = 4
T_SYMITER_CAL_SNR_DB = -9.0


def calibrate_t_symiter(link) -> float | None:
    """Measure ``t_symiter`` on a fixed decode: `T_SYMITER_CAL_FRAMES` seeded anchor frames at `T_SYMITER_CAL_SNR_DB`,
    unbounded, thread CPU over the symbol-iterations charged; the faster of two runs. Cached per process.

    SP-3 (2026-11-13, `sp3_turbo_budget_2026-11-13.md`): measured on whichever decode ran first, one station read 1.6e-5 s
    in one run and ~5.8e-6 s in the next; the fixed burst reads 1.40-1.59e-5 s across three seeds (M2 Max). The station
    calls this before its first key-down (§7.1: inside the first window it cost the CONNECT_ACK's preamble). ``None``
    when the anchor is not a coherent PHY (no turbo loop to time); the final decode is then unbounded."""
    if _T_SYMITER_MEASURED.get("s"):
        return _T_SYMITER_MEASURED["s"]
    import time as _time  # noqa: PLC0415
    try:
        rl = link.link(link.anchor)
    except (AttributeError, KeyError, IndexError):
        return None
    if getattr(rl, "is_robust", False) or not hasattr(rl, "receive_burst") or not hasattr(rl, "transmit_burst"):
        return None
    n, fs = T_SYMITER_CAL_FRAMES, float(rl.fs)
    rng = np.random.default_rng(0)
    tx = np.asarray(rl.transmit_burst([rng.integers(0, 2, rl.k) for _ in range(n)]), dtype=np.float64)
    pad = np.zeros(int(0.5 * fs))
    x = np.concatenate([pad, tx, pad])
    p = float(np.mean(tx[np.abs(tx) > 1e-9] ** 2))
    # SNR@4k on real audio (`channel_sim.awgn.snr4k_noise_var`, band "real"), inlined: the receiver imports no simulator.
    x += np.sqrt(p / 10.0 ** (T_SYMITER_CAL_SNR_DB / 10.0) * (fs / 2.0) / 4000.0) * rng.standard_normal(x.size)
    x = x.astype(np.float32)
    best = None
    for _ in range(2):
        c0 = _time.thread_time()
        with decode_budget.window(float("inf")) as b:
            rl.receive_burst(x, n)
        if b.spent > 0:
            t = (_time.thread_time() - c0) / b.spent
            best = t if best is None else min(best, t)
    if best:
        _T_SYMITER_MEASURED.update(s=best, how="fixed")
    return best


#: The longest a gapless window may reach back, s: inside the capture's 120 s history ring
#: (``radio.streaming.HISTORY_S``) with room for the ring's own write position.
GAPLESS_LOOKBACK_MAX_S = 110.0
#: Seconds after our own last key-up before audio is searched: the PTT release and the rig's receive recovery.
KEYUP_GUARD_S = 0.3


def gapless_lookback_s(gap_s: float | None) -> float:
    """How far back the next window opens: the audio since the last search stopped, within the history ring.

    The frame-driven receiver (prd_frame_driven_receiver_2026-11-22.md §3.2) copies ARDOP, whose demodulator is fed
    every capture block except while it keys: a window that follows no key-down of ours starts where the previous
    window's search stopped, so a frame that began while that window decoded or acted is heard (2q). ``gap_s`` is now
    minus that instant (the caller has already moved it past our last key-up); ``None``, NaN or a negative gap is 0."""
    try:
        g = float(gap_s)
    except (TypeError, ValueError):
        return 0.0
    if not np.isfinite(g) or g <= 0.0:
        return 0.0
    return min(g, GAPLESS_LOOKBACK_MAX_S)


@dataclass
class PollAccounting:
    """The exact call pattern the poll loop executed — the model/implementation parity ledger.

    The PRD §4 placement model charges one ``acq_detect`` pass per poll and one per-frame decode
    per frame, serialized on a single thread. This records what actually happened so the
    ``CpuModel`` cost and the pipeline's real invocations cannot drift (the
    ``test_cost_model_burst_structure_matches_what_the_phy_transmits`` precedent). The hardened
    parity test in ``test_streaming_rx.py`` reads these counters against the model's
    ``_pipeline_poll_cost`` composition.

    ``detect_polls`` — sliding-detector passes run (one per poll that had new audio).
    ``decode_frames`` — per-frame decode attempts the decode leg made. Each ``receive`` call
    charges the slots of *each decode pass it internally runs*, each pass sized at its own rung
    (``AdaptiveLink.last_decode_slots``, summed; crossing-burst fix 2026-09-15): one pass normally,
    up to **three** when ``AdaptiveLink.receive`` walks its later passes (``rx_pass_plan``: previous
    command, then the anchor if neither earlier pass was it; the pass count is read from
    ``last_decode_passes``; exactly the failed-burst/deep-SNR regime where 2.5's
    cycle timing matters, and the pass the first ledger cut undercounted — stage review
    must-fix 5). Summed so the model prices the burst as ``detect_polls × detect +
    decode_frames × decode``. Known opposite-sign conservatism, deliberate: ``_slot_extent_skip``
    makes decisively-empty tail slots far cheaper than a full turbo decode, but they are charged
    at the full per-frame rate here — the ledger over-prices skipped slots while (pre-fix) it
    under-priced rescues; both biases are now named, only the cheap one remains.
    ``decode_calls`` — how many times :meth:`AdaptiveLink.receive` was invoked (one per resolved
    burst; a diagnostic, not a cost primitive).
    ``rescue_passes`` — decode passes charged beyond the first, pass 2 and pass 3 alike
    (diagnostic; their ``n_slots`` are already inside ``decode_frames``).
    ``empty_polls`` — polls that ran a detect but decoded nothing (the leader-search / empty-air
    regime — the streaming saving: empty air costs one detect, not a decode).
    """

    detect_polls: int = 0
    decode_frames: int = 0
    decode_calls: int = 0
    rescue_passes: int = 0
    empty_polls: int = 0
    # Polls whose detect the CPU budget skipped (owner gate 2026-09-14, PRD §8): the detect could
    # not fit `detect_budget_frac` of real time. Diagnostic; a skipped poll costs no detect.
    skipped_polls: int = 0
    # Detect passes run by onset LOCALIZATION (:meth:`StreamingReceiver.localize_onset`), a subset
    # of ``detect_polls``. They run at resolution, after capture has stopped, so they are latency
    # the next capture waits for, not concurrent leader-search work (idle blind gap, 2026-09-14
    # night; ``arq.wallclock_sim.CpuModel.resolution_s``). Diagnostic count; nothing here gates on it.
    localize_passes: int = 0
    # Decodes whose span was anchored at the carrier-up edge because the session was IDLE and no
    # CFAR onset was confident (b-wide, :data:`IDLE_EDGE_LEAD_S`). Counts every such decode,
    # speculative and final. Diagnostic; the slots those decodes ran are in ``decode_frames``.
    carrier_edge_spans: int = 0
    # Resolutions HELD past their decode because the decoded crawl frame was still on the air
    # (:meth:`StreamingReceiver._decoded_burst_end_elapsed`, 2026-09-28), and the capture seconds
    # spent holding. Diagnostic: the hold runs no detect and no decode.
    held_resolutions: int = 0
    partial_extensions: int = 0       # windows extended to a partial burst's announced end
    announced_end_resolutions: int = 0   # windows ended at a lost-handoff burst's announced end
    missed_frame_resolutions: int = 0    # D4: windows answered at a located robust frame's end after it missed
    fallback_decodes: int = 0            # D3: fade-fallback rungs scheduled on a missed commanded frame's preamble
    scheduled_probes: int = 0            # probe decodes run by the scheduled burst end (part c2)
    stuck_carrier_resolutions: int = 0   # windows resolved because a carrier outlived any burst
    keydown_defers: int = 0              # turn layer rule 5: silent ceilings held one preamble past their decode
    keydown_defers_heard: int = 0        # ... of which a peer burst was then detected or a carrier came up
    coherent_look_probes: int = 0        # ... a coherent preamble's CFAR crossing in the look, probed at its first frame
    overflow_resolutions: int = 0        # windows past their ceiling resolved on an arena overflow (S-span)
    held_s: float = 0.0
    # O2, the crawl burst detector (2026-09-28): detections this window armed (one per detected
    # preamble, provisional and refined counted once), the whole-buffer decodes they scheduled at a
    # computed burst end, how many of those heard a frame, detections refused by
    # :data:`CRAWL_DETECT_MAX_DECODES`, and the wall seconds the detector's ``feed`` took (an
    # instrument beside ``detect_polls``; the CPU model does not price it yet).
    crawl_detections: int = 0
    crawl_detect_decodes: int = 0
    crawl_detect_hits: int = 0
    #: Detected-burst decodes that found only a frame from before the detected burst (not resolved on).
    crawl_detect_stale: int = 0
    crawl_detect_refused: int = 0
    #: Held robust trains decoded again at their announced end (the turn layer, `_train_incomplete`).
    train_redecodes: int = 0
    crawl_detect_suppressed: int = 0
    #: Turn layer: refinements of a missed detection decoded at their own end (`_crawl_schedule`).
    crawl_detect_rescheduled: int = 0
    #: A stronger crossing of the same burst replacing the scheduled one, and (idle) one of another length kept alongside.
    crawl_detect_replaced: int = 0
    crawl_detect_outscored: int = 0
    crawl_detector_s: float = 0.0
    # The frame-driven receiver's own counters (prd_frame_driven_receiver_2026-11-22.md): coherent trigger crossings,
    # those the PN correlation confirmed, every span decode, those run where a frame was expected rather than
    # detected, and span decodes that heard nothing (§3.7 item 5: logged, not an event).
    coherent_triggers: int = 0
    coherent_detections: int = 0
    coherent_detect_s: float = 0.0
    span_decode_s: float = 0.0         # thread CPU in span decodes (instrument 2026-11-23: falsifier 5's attribution)
    span_decodes: int = 0
    expected_decodes: int = 0
    failed_span_decodes: int = 0
    #: Detected ACKs dropped because the band stayed keyed past the code (`StreamingReceiver._dack_inside_a_keydown`).
    false_dack_drops: int = 0
    pumped_polls: int = 0              # polls the loop ran while a decode was pending on the worker (§9)
    #: Expected-span decodes skipped because the frame was detected late and its own decode reads it whole.
    expected_skips: int = 0
    #: Detected first-frame decodes skipped at a shorter candidate's end because the frame still keyed past it (2ad).
    outrun_skips: int = 0
    #: Coherent detections not scheduled because a pending first-frame decode already covers them in time.
    coverage_skips: int = 0
    #: Coherent detections scheduled although an expected decode held them, because it ran too late (COVER_LATE_S).
    coverage_late: int = 0
    #: In-session windows given a detected-ACK decode timed from the measured reply start (REPLY_START_*).
    reply_start_early: int = 0
    #: Measured reply starts kept.
    reply_start_samples: int = 0
    #: Grey-zone triggers confirmed on the whole frame's known symbols.
    known_confirmations: int = 0
    #: Grey-zone known-symbol checks run (each one acquisition over the anchor frame's span).
    known_checks: int = 0
    #: Coherent triggers found by judging an earlier hop again once the noise reference fell (REJUDGE_HOPS).
    rejudged_triggers: int = 0

    def cost_s(self, detect_s: float, decode_s: float) -> float:
        """Virtual seconds the placement model charges: detect polls + per-frame decodes.

        ``detect_s`` = one ``acq_detect`` pass (``CpuModel.from_budget(op='acq_detect')`` per
        slot); ``decode_s`` = one per-frame decode (``CpuModel.from_budget(rung=..).decode_s(1)``).
        Exactly the composition ``test_streaming_capture._pipeline_poll_cost`` prices, so the
        model side and this ledger are the same arithmetic (PRD §4 parity).
        """
        return self.detect_polls * float(detect_s) + self.decode_frames * float(decode_s)


@dataclass
class OnsetEstimate:
    """Where the sliding detector localized the burst onset in the working buffer.

    ``sample`` — index into the working buffer where the burst is estimated to start: the firing
    sub-window's offset **refined by the detector's own coarse timing** (``acq.timing − 2·fd``,
    the ``OTALink._estimate_snr`` raw-audio-onset convention — measured accurate to <10 ms vs the
    ~0.4 s window quantization the unrefined offset carried, stage review nit). ``None`` when no
    confident onset was found (the decode-anyway fallback path took over).
    ``cfar`` — the CFAR statistic (peak / trimmed median) at the firing sub-window; the detection
    quality.
    ``confident`` — the onset localization was confident (CFAR ≥ the onset threshold). When
    ``False`` the pipeline decodes from the fixed slot offsets anyway (R5(b)).
    ``from_prior`` — the onset was found inside the prior-constrained search window (R5(a)) rather
    than a full-buffer scan. A diagnostic that the prior helped, not a behaviour switch.
    """

    sample: int | None
    cfar: float
    confident: bool
    from_prior: bool = False
    # Where :meth:`StreamingReceiver._detected_span` anchored the decoded span: ``"cfar"`` (this
    # onset), ``"energy"`` (the carrier tracker's leading edge, which was earlier),
    # ``"carrier_edge"`` (no confident onset, an IDLE session and a latched carrier: the edge backed
    # off by :data:`IDLE_EDGE_LEAD_S`) or ``"whole"`` (no confident onset otherwise: the
    # decode-anyway fallback). ``span_start`` is the buffer index.
    span_anchor: str | None = None
    span_start: int | None = None
    # The anchor itself (the CFAR onset, or the backed-off energy edge) before the SNR guard is
    # subtracted: the earliest point the preamble can start. The slot count is sized from here.
    anchor_sample: int | None = None


@dataclass
class BurstOutcome:
    """One resolved burst: what decoded, the next action, and the timing the sim reads off.

    ``next_action`` — the ``TurnAction`` the state machine returned from ``on_burst`` (unchanged
    semantics; the pipeline only fed it the detected span).
    ``n_heard`` — frames that decoded from this burst.
    ``onset`` — the onset localization for this burst (diagnostics / the onset-error metric).
    ``burst_end_reason`` — which of the three burst-end signals (PRD §3.4) resolved this burst:
    ``"end_of_turn"`` (a decoded frame carried ``end_of_turn``) or ``"ceiling"`` (the listen ceiling fired — a
    timeout).
    ``elapsed_at_stop_s`` — capture seconds elapsed when the pipeline stopped capturing (the
    burst-end instant the reply keys after + turnaround; the T1 latency the 2.5 timeline reads).
    ``detected_span`` — the audio handed to ``receive`` (for the tests / onset-error checks).
    """

    next_action: TurnAction
    n_heard: int
    onset: OnsetEstimate
    burst_end_reason: str
    elapsed_at_stop_s: float
    detected_span: np.ndarray = field(default_factory=lambda: np.zeros(0))


@dataclass
class CapturedBurst:
    """One captured-and-decoded burst, BEFORE the session is touched — :meth:`StreamingReceiver.capture_burst`.

    The I/O half of a receive window, split from the state-machine half so a caller that owns
    its own post-decode path (the station's ``RxTurn.after_decode``) can take the decode without
    the receiver also driving the session. :meth:`StreamingReceiver.receive_window` is exactly
    ``capture_burst`` followed by the station-order dispatch.

    ``heard`` / ``meas`` / ``used`` — what :meth:`AdaptiveLink.receive` returned over ``span``
    (the same triple the blocking loop gets from ``receive(rec, ...)``).
    ``span`` — the audio that was decoded (a copy; it outlives the capture arena).
    ``onset`` — the onset localization (diagnostics).
    ``burst_end_reason`` — ``"end_of_turn"`` / ``"ceiling"`` (PRD §3.4).
    ``elapsed_at_stop_s`` — capture seconds elapsed when capture stopped.
    ``carrier_drop_elapsed_s`` — capture seconds elapsed when the trailing RMS last fell to the
    floor ahead of a CONFIRMED drop hint (the start of the sustained quiet — the closest the
    energy tracker gets to the true burst end); ``None`` when no drop was ever confirmed (a
    ceiling on silence, or a burst still carrying at resolution).
    """

    heard: list
    meas: float
    used: int | None
    span: np.ndarray
    onset: OnsetEstimate
    burst_end_reason: str
    elapsed_at_stop_s: float
    carrier_drop_elapsed_s: float | None = None
    # Capture seconds elapsed when the decoded burst went off the air, from its frames: the announced
    # count's airtime from the acquired frame start (coherent) or the frame's own length (robust).
    # ``None`` with nothing decoded or no timing. What R's lateness falls back to at depth, where the
    # carrier tracker confirms no drop (deep re-fly 4, `RF-bench` 2026-10-25).
    decoded_end_elapsed_s: float | None = None
    # Where the same burst's first frame started (its preamble), so the caller knows the burst's airtime.
    decoded_start_elapsed_s: float | None = None
    # Where this window's search for new frames stopped (the frame-driven receiver): the decoded burst's end when one
    # resolved it, else the stop less one detector sub-window. The next window, when nothing was keyed in between,
    # opens here (PRD §3.2, no audio between our key-downs goes unsearched).
    searched_to_elapsed_s: float | None = None
    # The resolving work's wall-clock cost (`StreamingReceiver._resolution_timing`) plus `stop_s`,
    # the time `cap.stop()` took. Instrument only.
    timing: dict | None = None


def _tracker_band_hz() -> tuple[float, float]:
    """The waveform's occupied band plus 50 Hz each side (coherent 150-2850 Hz at the shipped
    geometry; the crawl rungs' tones start at 300 Hz and stay inside it)."""
    lo, hi = PassbandModem().occupied_band_hz()
    return max(50.0, lo - 50.0), hi + 50.0


@functools.lru_cache(maxsize=8)
def _tracker_sos(fs: float):
    lo, hi = _tracker_band_hz()
    return butter(4, [lo, min(hi, 0.45 * fs)], btype="band", fs=fs, output="sos")


#: Filter settling prepended to the trailing window before its RMS is read (s).
_TRACKER_PAD_S = 0.03
#: A run of this many exact-zero samples in the trailing window is dead input (a ring that has not filled, a muted
#: codec), not a band floor: 1 ms at 48 kHz, which noise of even 2 LSB on a 16-bit codec does not produce.
_DEAD_RUN_SAMPLES = 48


def _has_dead_run(x: np.ndarray, run: int = _DEAD_RUN_SAMPLES) -> bool:
    """Whether ``x`` holds ``run`` consecutive exact zeros."""
    z = np.asarray(x) == 0.0
    if z.sum() < run:
        return False
    c = np.cumsum(z, dtype=np.int64)
    c[run:] = c[run:] - c[:-run]
    return bool(np.any(c >= run))


@dataclass
class _CarrierTracker:
    """Is a carrier on the air right now? — the energy-domain burst-end detector.

    Extracted from :meth:`StreamingReceiver.receive_window` (P2 2.8(c)): the loop carried
    thirteen mutated locals at nesting depth 6, and six of the tuning constants below were
    buried among them. The state that decides when a burst has ended now lives in one object
    with one invariant, and can be unit-tested without building a capture window.

    **The signal.** Schmidl-Cox cannot say "still transmitting" — its metric peaks at the burst's
    single leading preamble and falls mid-burst — so presence is measured as TRAILING-WINDOW
    ENERGY, exactly as ARDOP's busy detector goes idle when the carrier drops. While the carrier
    is on, the newest short window's RMS sits well above the band floor measured before it came
    up; when the burst ends it collapses back.

    **The invariant (2.8(b)).** Once a carrier has been SEEN, the band-floor EMA is frozen for
    the rest of the window. Nothing re-estimates a noise floor under a carrier — neither ARDOP's
    busy detector nor PACTOR's squelch does. The pre-fix code re-armed ``on = False`` after an
    unconfirmed drop, which handed the EMA signal-bearing audio: traced poll by poll on an
    8-frame anchor burst with a 6 dB / 1.2 s dip, the "noise floor" climbed 0.1016 → 0.1757 and
    had converged ON the burst by 8.0 s, after which no carrier could be re-detected and the
    ceiling's ``not carrier_on`` guard was permanently satisfied — **3 of 8 frames** decoded at
    the responder's 4.929 s cold-start ceiling. Loss, not latency.

    **The two flags are different questions.** ``seen`` is latched and answers "has this window
    ever held a carrier" (it freezes the floor). ``on`` answers "is one up right now" and is what
    the listen ceiling defers to. Between them sits ``awaiting_recovery``: a drop hint whose
    speculative decode found no handoff leaves the carrier provisionally up, and the discriminator
    is whether it COMES BACK within :attr:`gone_s` — a fade does, an ended burst does not.
    """

    fs: float
    poll_s: float
    frame_airtime_s: float
    # ---- tuning, all six of them, in one place ---- #
    # The carrier RMS is read over a SHORT trailing window, not the 0.5 s detect sub-window:
    # presence needs only a few symbol periods of energy, and the detect window would add ~0.5 s
    # of latency after the true burst end (it has to slide fully past the tail before its RMS
    # reads the floor) — latency the reply inherits, which can push an anchor-class reply past
    # the sender's window (the A3 teardown case). 0.12 s resolves within ~one poll of the end.
    rms_window_s: float = 0.12
    # Carrier-up multiple: at the anchor's operating SNR the trailing RMS is only ~1.5-1.9x the
    # band floor (the passband signal is a modest fraction of full-band noise power), so 1.35x
    # separates a burst from a floor fluctuation without missing a low-SNR burst.
    on_mult: float = 1.35
    # Drop fraction: the carrier is gone when the trailing RMS falls below
    # `floor + drop_frac x (peak - floor)`, most of the way back from the burst's peak to the
    # floor. 0.35 keeps a margin over an in-burst fade / inter-frame null (which dip but do not
    # return to the floor) while catching the true end (which does). NOTE the sensitivity this
    # implies, measured and previously mis-stated in these comments as "6+ dB QSB": at the
    # anchor's operating point (8-frame burst, SNR@4k 14 dB, rung 3) the threshold is 0.1283
    # against a peak of 0.1779, i.e. **-2.8 dB on the COMPOSITE trailing RMS — a ~3.5 dB signal
    # dip**, which is ordinary QSB.
    drop_frac: float = 0.35
    # ---- state ---- #
    floor: float = 0.0            # band floor, frozen at carrier-up (the drop baseline)
    peak: float = 0.0             # max trailing RMS since the carrier came up
    on: bool = False              # a carrier is on the air RIGHT NOW
    seen: bool = False            # a carrier has been seen in this window — LATCHED
    quiet_since: float | None = None      # elapsed when the trailing RMS last fell to the floor
    dropped: bool = False         # a sustained quiet has been confirmed (the drop HINT)
    up_elapsed: float | None = None       # elapsed when the carrier first came up
    last_up_elapsed: float | None = None  # this burst's own up-edge (rearm keeps `up_elapsed` at the first)
    awaiting_recovery: bool = False       # a drop hint decoded no handoff: fade, or the end?
    quiet_run_since: float | None = None  # elapsed when that unconfirmed quiet began
    drop_elapsed: float | None = None     # quiet onset of the most recent CONFIRMED drop hint
    last_rms: float = 0.0        # newest trailing RMS (so `rearm` needs no arguments)
    last_elapsed: float = 0.0
    opened_on_carrier: bool = False       # the carrier was declared by its FALLING edge (see update)
    _ema: float = 0.0             # the pre-carrier band-floor EMA
    _ema_hist: list = field(default_factory=list)   # recent EMA values, for the lagged reference
    _first_elapsed: float | None = None   # elapsed of the first poll this window read
    # A pending opened-on-carrier fall: (elapsed of the first fallen poll, the carrier reference it
    # fell from, that poll's trailing RMS). Confirmed after `hold_s`, cancelled if the level returns.
    _open_fall: tuple | None = None

    # ---- derived geometry ---- #
    @property
    def hold_s(self) -> float:
        """Sustained quiet before a drop is declared — one poll, so an RRC null is not an end."""
        return max(1.0 * self.poll_s, 0.1)

    @property
    def min_burst_s(self) -> float:
        """Lead the floor EMA needs before any carrier may be declared (one RMS window + a poll)."""
        return max(0.12, 2.0 * self.poll_s)

    @property
    def gone_s(self) -> float:
        """Quiet, after an unconfirmed drop, that means the carrier is genuinely GONE.

        Energy alone cannot separate a deep mid-burst fade from a burst that ended with its
        handoff lost — the speculative decode is the discriminator and it has already said "no
        handoff" — so the remaining evidence is whether the carrier comes back. One frame's
        airtime at the receive rung is the quantum: a fade that holds the band at the floor for
        longer than that has already destroyed a whole frame, and holding the window open past it
        costs the sender a full recovery timeout for nothing. Floored at four holds so a
        degenerate airtime cannot make it shorter than the drop detector's own hysteresis.
        """
        return max(self.frame_airtime_s, 4.0 * self.hold_s)

    @property
    def rms_samples(self) -> int:
        return max(1, int(round(self.rms_window_s * self.fs)))

    def trailing_rms(self, buf: np.ndarray) -> float:
        """RMS of the newest :attr:`rms_samples` of ``buf``, IN THE WAVEFORM'S BAND.

        Full-band until 2026-09-30, and that made carrier presence depend on noise outside the
        signal. Measured (`RF-bench`, FTX-1F at ATT 12 / RF gain 0.26, codec-limited): only 20% of
        the floor's energy lay in 300-3300 Hz, so a decodable rung-3 burst read 1.25x the floor
        full-band -- under ``on_mult`` = 1.35, the tracker never latched, every window ran to its
        ceiling and the pair desynchronised (0 B, 10/10 runs) -- against 1.96x in-band. An IF-
        filtered rig (the IC-7300, 96% in-band) never showed it. Any receiver whose noise is not
        confined to the passband (an SDR, a wide filter, a starved codec) did.
        """
        n = self.rms_samples
        if buf.size and _has_dead_run(buf[-n:]):
            # Dead input reads 0.0, which :meth:`update` takes as no evidence. Stack-sim 2026-11-11 (-6 dB@4k): a
            # capture that began with 80-150 ms of exact zeros seeded the floor at half the band's noise, the next poll's
            # noise read as a carrier that never dropped, and a 3.1 s CONNECTING ceiling ran to its 18 s stuck bound.
            return 0.0
        if buf.size == 0:
            return 0.0
        pad = int(round(_TRACKER_PAD_S * self.fs))
        seg = buf[-(n + pad):] if buf.size >= n + pad else buf
        y = sosfilt(_tracker_sos(self.fs), seg)
        tail = y[-n:] if y.size >= n else y
        return float(np.sqrt(np.mean(tail ** 2))) if tail.size else 0.0

    # ---- the state machine ---- #
    @property
    def ref_lag_polls(self) -> int:
        """How many polls back the carrier-up reference floor is taken from.

        The trailing RMS windows of adjacent polls overlap whenever ``rms_window_s > poll_s``
        (0.12 s vs 0.1 s), so a burst onset lands partially in the poll BEFORE the one that
        first sees it whole. The reference must exclude every window that can overlap the poll
        under test, or carrier energy sits in the floor it is compared against.
        """
        return max(1, int(np.ceil(self.rms_window_s / max(self.poll_s, 1e-9))))

    def update(self, trail_rms: float, elapsed: float) -> None:
        """Fold one poll's trailing RMS into the presence state.

        Carrier-up is tested against the pre-carrier floor EMA as it stood :attr:`ref_lag_polls`
        polls ago, and the poll is folded into the EMA only AFTER the test (and never once a
        carrier has been seen). The pre-fix order folded first and compared second, and the
        overlapping ramp poll was folded too, so a step from floor f to level s fired only for
        s/f >= 1.70-1.84 (onset-phase dependent) instead of the documented ``on_mult`` = 1.35.
        Measured on the wall-clock sim, a rung-3 burst reads 1.577x at SNR@4k +10 dB and 1.70x at
        +11: no carrier was declared, no drop ever confirmed, and every streaming window ran to
        its ceiling — the T1 timeout/collision signature (6/3 at +10 dB, 3 kB, seeds 1-5).
        ``~/fractor-bench-data/2026-09-14_snr10_residual``.

        **A window that opens on a carrier (near-open defect, 2026-09-17).** The floor EMA is seeded
        from the first poll's audio, so a burst whose energy is already in that read (a CONNECT
        starting within ~0.05 s of an idle window's open at +17 dB@4k, 512-sample blocks) is its own
        floor: nothing ever rises ``on_mult`` above it, no carrier is declared, no drop is confirmed,
        and a decodable burst is decoded only at the listen ceiling poll, ~3.3 s after it ended.
        Seen on air three times in the 2026-09-15 megatest, each an idle responder's first CONNECT.
        The carrier's FALLING edge is the same evidence read the other way: while no carrier has been
        seen, a trailing RMS that falls to ``1/on_mult`` of the lagged reference, and stays there
        for :attr:`hold_s`, means the window opened on a carrier that has now ended. The tracker
        then latches the carrier as seen with the floor measured AFTER it left (the quieter of the
        two fallen polls, so the band floor holds no signal), the level it fell from as the peak,
        ``up_elapsed`` at the first poll, and a confirmed drop at the first fallen poll, which hands
        the loop the speculative decode that finds the handoff. Same threshold, same hold, and so
        the same reach as carrier-up (``1 + S/N >= on_mult^2``). A fall that does not hold (a
        one-poll dip) is cancelled and changes nothing.
        """
        self.last_rms, self.last_elapsed = trail_rms, elapsed
        if self._first_elapsed is None:
            self._first_elapsed = elapsed
        if trail_rms <= 0.0 and not self.seen:
            return                          # dead input (:meth:`trailing_rms`): neither a floor nor a carrier
        if not self.on:
            if self.seen:
                floor_ref = self.floor
            else:
                lag = self.ref_lag_polls
                floor_ref = self._ema_hist[-lag] if len(self._ema_hist) >= lag else 0.0
            if (elapsed >= self.min_burst_s and floor_ref > 0.0
                    and trail_rms >= self.on_mult * floor_ref):
                self.on = True
                self.seen = True            # latched: the floor EMA stops here
                self.floor = floor_ref      # freeze the floor at carrier-up
                self.peak = trail_rms
                self._open_fall = None
                if self.up_elapsed is None:
                    self.up_elapsed = elapsed
                self.last_up_elapsed = elapsed
            elif not self.seen:
                self._track_open_fall(trail_rms, elapsed, floor_ref)
        if not self.seen:
            # Fold AFTER the test: the poll under test is never part of its own reference.
            self._ema = trail_rms if self._ema == 0.0 else 0.7 * self._ema + 0.3 * trail_rms
            self._ema_hist.append(self._ema)
            if len(self._ema_hist) > 8:
                del self._ema_hist[0]
        elif self.awaiting_recovery:
            if trail_rms >= self.on_mult * self.floor:
                # The carrier came back: it was a fade. Resume from the recovered level.
                self.last_up_elapsed = elapsed
                self.awaiting_recovery = False
                self.quiet_run_since = None
                self.quiet_since = None
                self.peak = trail_rms
            elif (self.quiet_run_since is not None
                    and elapsed - self.quiet_run_since >= self.gone_s):
                # It stayed at the floor: the burst really ended. Release the carrier so the
                # listen ceiling can do its job.
                self.on = False
                self.awaiting_recovery = False
                self.quiet_run_since = None
                self.peak = 0.0
        else:
            self.peak = max(self.peak, trail_rms)
        # The drop HINT: a sustained fall back toward the frozen floor *may* mean the burst ended.
        if self.on and not self.awaiting_recovery:
            end_level = self.floor + self.drop_frac * max(0.0, self.peak - self.floor)
            if trail_rms <= end_level:
                if self.quiet_since is None:
                    self.quiet_since = elapsed
                elif elapsed - self.quiet_since >= self.hold_s:
                    if not self.dropped:
                        self.drop_elapsed = self.quiet_since
                    self.dropped = True
            else:
                self.quiet_since = None     # carrier back up: not the end yet

    def _track_open_fall(self, trail_rms: float, elapsed: float, floor_ref: float) -> None:
        """The falling-edge half of carrier detection, for a window that opened on a carrier.

        Called only while no carrier has been seen and the carrier-up test did not fire. See
        :meth:`update` for the mechanism; this holds the pending fall and confirms or cancels it.
        """
        if self._open_fall is None:
            # `trail_rms > 0`: the floor must be a real band floor, as carrier-up requires
            # `floor_ref > 0`. A fall to digital silence (a noiseless fixture, a muted codec) would
            # freeze a zero floor that every later poll "recovers" above, holding the carrier up
            # forever and the listen ceiling off with it.
            if (elapsed >= self.min_burst_s and floor_ref > 0.0 and trail_rms > 0.0
                    and self.on_mult * trail_rms <= floor_ref):
                self._open_fall = (elapsed, floor_ref, trail_rms)
            return
        fell_at, carrier_ref, fell_rms = self._open_fall
        if self.on_mult * trail_rms > carrier_ref or trail_rms <= 0.0:
            self._open_fall = None          # the level came back (a dip), or fell to digital silence
            return
        if elapsed - fell_at < self.hold_s:
            return
        self._open_fall = None
        self.on = True
        self.seen = True                    # latched: the floor EMA stops here, as at carrier-up
        self.opened_on_carrier = True
        self.floor = min(fell_rms, trail_rms)
        self.peak = carrier_ref
        if self.up_elapsed is None:
            self.up_elapsed = self._first_elapsed
        self.quiet_since = fell_at
        self.drop_elapsed = fell_at
        self.dropped = True

    def rearm(self) -> None:
        """A drop hint decoded no handoff — hold the carrier provisionally and watch for recovery.

        ``on`` and ``floor`` are KEPT. The decode has just said the burst is not over, so by
        construction a carrier is still up; clearing ``on`` here is what handed the listen ceiling
        its ``not carrier_on`` and truncated the burst at a cold-start ceiling. ``peak`` is
        re-seeded from the FADED level, which lowers the next drop threshold — conservative (fewer
        false drops) — and it re-climbs within one poll of recovery.
        """
        self.dropped = False
        self.quiet_since = None
        self.awaiting_recovery = True
        self.quiet_run_since = self.last_elapsed
        self.peak = self.last_rms


@dataclass
class _PollOutcome:
    """What the poll loop resolved, before the state machine is touched.

    The seam between "listen until the burst ends" and "act on what was heard"
    (:meth:`StreamingReceiver._poll_for_burst_end` → :meth:`~StreamingReceiver._dispatch_burst`).
    Keeping the two apart is what lets the loop be read — and tested — without the session
    mutation on the other side of it.

    ``resolved`` is always ``True`` on a returned outcome: the loop raises rather than return an
    unresolved window (see the pacing contract), and the field exists so that invariant is
    visible rather than implied.
    """

    heard: list
    meas: float
    span: np.ndarray
    onset: OnsetEstimate
    peer_done: bool
    reason: str
    elapsed: float
    resolved: bool = True
    used: int | None = None
    carrier_drop_elapsed: float | None = None
    # Where the decoded burst went off the air, from its frames (`_decoded_off_air_elapsed`): the
    # burst-end instant H-overlap R measures lateness from when the carrier tracker saw no drop.
    decoded_end_elapsed: float | None = None
    decoded_start_elapsed: float | None = None
    searched_to_elapsed: float | None = None
    # Wall-clock cost of the work that resolved this burst (`_resolution_timing`): an instrument for
    # the turnaround budget, never an input to any decision.
    timing: dict | None = None


class StreamingReceiver:
    """Poll-loop streaming receiver over a :class:`~radio.streaming.StreamingCapture`.

    Drives one receive window as the streaming pipeline (PRD §3.3–§3.4): poll ``read_new``,
    accumulate into a working buffer, slide the detector, and once the burst's audio has
    completed (by the elapsed-time budget or the listen ceiling) hand the detected span to
    :meth:`AdaptiveLink.receive`, then run the exact post-window state-machine sequence the live
    loop runs (``ingest`` → ``on_peer_report`` → ``rechunk`` → ``advance`` + the OLLA feed, via
    :func:`arq.link.absorb_window`). :meth:`capture_burst` is the I/O half alone.

    One instance is bound to a link + session (the station's own), and :meth:`receive_window`
    drives a single listen window against a freshly-started capture. This mirrors
    ``station_v0_03.live()``'s per-turn structure with the blocking ``dev.record`` replaced by the
    streaming poll loop; the caller (the sim in 2.5, the station later) owns the outer turn loop
    and the clock.

    Parameters
    ----------
    link:
        The station's :class:`AdaptiveLink` (the detector library + the decode path). Consumed,
        never modified — its ``_detect`` / ``receive`` APIs are the pipeline's primitives.
    sess:
        The station's :class:`TurnSession`. The pipeline calls ``on_burst`` / ``rechunk`` on it
        exactly as the live loop does; it does not touch its internals.
    subwindow_s, poll_s, onset_guard_s:
        The sliding-detector geometry (see the module constants). Overridable so the OQ1 sweep can
        walk the sub-window length.
    feed:
        The OLLA :class:`~arq.link.DeliveryFeed` the dispatch bills per-turn deltas against. It
        must live as long as the SESSION, so a caller that builds one receiver per window (the
        wall-clock sim) passes its own; ``None`` gives this receiver a private one, correct when
        the receiver itself is reused across the session's windows.
    detect_budget_frac, detect_cost_s:
        The streaming detect's CPU budget (owner gate 2026-09-14, PRD §8). Per window, a detect
        pass runs only while the window's detect time plus one more pass fits
        ``detect_budget_frac`` of the capture elapsed so far. ``None`` means unbudgeted, today's
        every-poll behaviour, which the keep-up model tests use. ``detect_cost_s`` is the cost of
        one pass: a simulation passes its CPU model's figure, and ``None`` uses a running average
        of measured wall time. Burst end stays the energy tracker's job, so the budget changes
        only how often CFAR runs, never when a burst is decided over.
    """

    #: H-ceil (owner GO 2026-10-19, behind a flag): schedule a DATA window's crawl decode at the commanded
    #: rung's frame end only (:meth:`_expected_end_candidates`). Off by default; the station's
    #: Default on since the owner's GO of 2026-10-21 (AWGN, fading and two-way legs run, `hceil_hdack20_fading_2026-10-20.md`);
    #: the station's ``--no-expected-end-decode`` turns it off.
    expected_end_decode: bool = True

    # Share of real time the streaming detect may use, per window (owner gate 2026-09-14, PRD §8).
    # At M4 the heaviest measured window uses ~31% (38 passes at 0.017 s over 2.1 s), so 0.8 never
    # binds and every cpu_factor 1 result is unchanged. At Pi class (0.17 s per pass against a 0.1 s
    # poll) it caps detect work at 80% of the audio span, which is keep-up margin >= 1.25.
    DEFAULT_DETECT_BUDGET_FRAC = 0.8

    def __init__(self, link: AdaptiveLink, sess: TurnSession, *,
                 subwindow_s: float = DEFAULT_SUBWINDOW_S,
                 poll_s: float = DEFAULT_POLL_S,
                 feed: DeliveryFeed | None = None,
                 detect_budget_frac: float | None = DEFAULT_DETECT_BUDGET_FRAC,
                 detect_cost_s: float | None = None,
                 commanded_ceiling: bool = True,
                 hold_to_burst_end: bool = True,
                 scheduled_end: bool | None = None,
                 crawl_detector: bool | str = True,
                 final_decode_budget: bool | None = None,
                 decode_worker: bool = False):
        self.link = link
        # The final-decode budget (owner GO 2026-11-24), off: `FRACTOR_FINAL_DECODE_BUDGET=1` or the argument turns it on.
        if final_decode_budget is None:
            final_decode_budget = os.environ.get("FRACTOR_FINAL_DECODE_BUDGET", "") == "1"
        self.final_decode_budget = bool(final_decode_budget)
        # Defect fixes 2026-09-27 (`crawl_window_ceiling_2026-09-27.md`: the first two) and
        # 2026-09-28 (`crawl_receive_defects_2026-09-28.md`: the last two); `False` restores the
        # receiver before that fix for the paired A/B only. See `_onset_is_blind`,
        # `commanded_listen_floor_s` and `_decoded_burst_end_elapsed`.
        self.commanded_ceiling = bool(commanded_ceiling)
        self.hold_to_burst_end = bool(hold_to_burst_end)
        # Decode-scheduled burst end (part c2, owner gate 2026-10-02): probe-decode until one frame
        # of a COHERENT burst decodes, then end the window at that burst's announced end -- start +
        # announced length, the incumbents' rule -- with no reliance on the energy tracker, which a
        # co-channel carrier blinds (`prd_late_reply_2026-10-02.md` part c). Implies part (a), and
        # with it the turn layer's reply at the announced end (`TurnConfig.reply_at_announced_end`).
        # DEFAULT ON since the owner gate of 2026-10-06 (link-layer divergence audit, item A3: every
        # incumbent ends a reception at start + known length). v4's default-on had turned the suite
        # red and slow; v5 gates its probes (reply-gap line, backoff, stuck threshold) and measured
        # R1 at +6.5% suite time with both arms green, and bench R3 passed (clean, CW, noise).
        # `--no-scheduled-end` (``scheduled_end=False``) turns it off.
        self.scheduled_end = True if scheduled_end is None else bool(scheduled_end)
        # Reply probes (stack-sim 2026-11-08; the rule since the v8 flip, rule 3 of `prd_turn_layer_2026-11-09.md`):
        # probes were scheduled only for a coherent receive rung, so in a robust session a reply window -- a 2.5 s
        # detected ACK or a 4.2 s short control frame the energy tracker cannot see end at -2..-6 dB@4k -- ran to its
        # ~30 s ceiling every turn, and the two ends' ceilings raced into collisions. The window is probed at the end of
        # each reply shape the peer may key that nothing else times (`AdaptiveLink.reply_shapes_s`): reply time + that
        # shape's key-down + the tail guard, once each, and once more at the latest start the detected-ACK search
        # accepts; the incumbents' rule (a reception ends at its start + its known length). These probes run only
        # while no carrier has latched and no robust burst is scheduled (a first build probing coherent windows the
        # tracker already ends cost ~10% at +12 dB@4k, `stacksim_reply_probe_sweep_2026-11-09.md`).
        # Conditional whitening (`prd_conditional_whitening_2026-10-03.md`, opt-in via the
        # link's `whiten_fallback`): the reply-gap line verdict of the window in progress and of
        # the last one. A co-channel carrier persists across turns, so a line arms the link's
        # whitening fallback for the rest of its window AND the next one.
        self.last_gap_line: bool | None = None
        self._gap_armed_prev = False
        self._window_gap_line: bool | None = None
        # O2, the crawl-family burst detector (owner gate 12, 2026-09-28; `_build_crawl_detector`,
        # `_poll_for_burst_end`). `False` is the paired A/B arm and the station's kill switch
        # (`--no-crawl-detector`); on a window with no robust candidate the detector is never built,
        # so a coherent-only window is byte-identical either way. ``"idle"`` builds it only for a
        # window opened while the session is idle (continuous receive, 2026-10-06): there nothing
        # announces a length and a late or lost CONNECT breaks the handshake, while in session A3's
        # scheduled end already ends the window from the first decoded frame
        # (`prd_continuous_receive_2026-10-06.md`).
        if crawl_detector not in (False, True, "idle"):
            raise ValueError(f"crawl_detector must be False, True or 'idle', not {crawl_detector!r}")
        self.crawl_detector = crawl_detector
        self._crawl_det = None          # the current window's detector (an instrument handle)
        self.sess = sess
        self.feed = feed if feed is not None else DeliveryFeed()
        # The CAPTURE rate, not the anchor rung's rate (R1 / D-2,
        # docs/reference/engineering_review_2026-09-05). Every use of `self.fs` here is
        # capture-buffer geometry — sub-window and poll lengths, the detected span, the
        # slot count — and the buffer is whatever the sound card recorded. On a
        # two-rate ladder those differ (48 kHz capture, 4 kHz crawl anchor) and caching
        # the anchor's rate made every window 12x the intended length.
        self.fs = float(link.capture_fs)
        # The sliding detector is the ANCHOR rung's Schmidl-Cox (`_ota()`) run directly
        # on the capture buffer, so this pipeline requires the anchor to be AT the
        # capture rate. `session_rungs()` orders coherent-first, which makes the anchor
        # the widest rung, so this cannot fire on any ladder the station builds; it
        # makes enforceable the restriction `arq/wallclock_sim.py` states only in prose.
        anchor_fs = float(link.link(link.anchor).fs)
        if anchor_fs != float(link.capture_fs):
            raise ValueError(
                f"StreamingReceiver's sliding detector is the anchor rung's Schmidl-Cox "
                f"and runs at the capture rate; this ladder captures at "
                f"{link.capture_fs:g} Hz with a {anchor_fs:g} Hz anchor (rung "
                f"{link.anchor}). The split-baud robust waveform has its own "
                f"acquisition — see arq/wallclock_sim.py's robust path.")
        # A ROBUST-ONLY ladder ([16, 17, 18] at 4 kHz, the robust-only wallclock scenario) passes
        # the rate check above -- anchor and capture both run at 4 kHz -- and its anchor's `ota` is
        # a `SplitBaudLink`, which has no coherent `_detect`: the first poll raised
        # `AttributeError` out of `_ota()._detect` (measured 2026-09-28, 4/4 seeds through the real
        # receiver, `crawl_receive_defects_2026-09-28.md`). The station cannot build that ladder
        # (`session_rungs()` is coherent-first and `build()` has no rung selector), so it is an
        # instrument path, but the receiver's own contract is that the split-baud family carries
        # its own acquisition: with no coherent detector the onset is simply blind (whole-buffer
        # decode) and burst end is the energy tracker's and the ceiling's alone, which is exactly
        # what a crawl window does on the mixed ladder too (`_onset_is_blind`).
        self._has_coherent_detector = hasattr(self._ota(), "_detect")
        self.subwindow_s = float(subwindow_s)
        self.poll_s = float(poll_s)
        self.acct = PollAccounting()
        # Span decodes run through one queue as transactions on the link (BACKLOG 4c, prd_realtime_budget §8-§9):
        # inline by default (the library's and every unit test's, whose mock capture advances one poll per call), on the
        # process's decode worker for the deployable (``decode_worker=True``), which keeps polling while a decode runs.
        self._decodes = DecodeQueue(worker=decode_worker)
        self.detect_budget_frac = None if detect_budget_frac is None else float(detect_budget_frac)
        self.detect_cost_s = None if detect_cost_s is None else float(detect_cost_s)
        self._detect_cost_ema: float | None = None
        self._window_detect_spent_s = 0.0
        # A8: ``(buf, fs) -> extra seconds`` consulted ONCE per window, at the instant the listen
        # ceiling would fire, or ``None`` (the default: byte-identical). The deployable sets it to
        # "one peer CW ID, if this window opened on one" -- a peer that identifies keys its ID in
        # front of its burst, pushing the burst past a ceiling priced for the burst alone. Asked
        # only when the ceiling is about to fire, so a window with no ID pays nothing.
        self.ceiling_extension = None
        # A host's dial ends an idle window (BACKLOG 4d D1c, defect fix 2026-12-06): a callable, or ``None`` (the
        # default: byte-identical). Asked each poll of a window in an idle session (no CONNECT yet) with nothing heard,
        # nothing on the air and no decode pending; True resolves the window empty, as its ceiling would. The TNC sets it
        # on a listening responder so a CONNECT from its host is not held behind a listen that ends only when a call is
        # heard (`RF-bench` 2026-12-06: 287 s); VARA calls at once.
        self.idle_abort = None

    # ---- the detector primitive ---------------------------------------- #
    def _ota(self):
        """The anchor rung's OTALink — the shared detector (one preamble across the family)."""
        return self.link.link(self.link.anchor).ota

    def _subwindow_samples(self) -> int:
        return max(1, int(round(self.subwindow_s * self.fs)))

    def _poll_samples(self) -> int:
        return max(1, int(round(self.poll_s * self.fs)))

    def detect_cfar(self, window: np.ndarray) -> tuple[float, int]:
        """Run one sliding-detector pass over ``window``; return ``(cfar_ratio, timing)``.

        The calibrated Schmidl-Cox detector (``OTALink._detect``) as a leader detector: it is
        CFO-immune (the metric runs before de-rotation) and returns the CFAR statistic (peak /
        trimmed median) the acquisition gate is calibrated against. A window too short for the
        preamble raises ``ValueError`` inside ``estimate_cfo_timing`` (``rx too short``); the
        pipeline treats exactly that as "no detection yet" (CFAR 0) — a normal early-poll result.
        Only ``ValueError`` is caught (stage review nit: a blanket except would read a genuine
        detector defect as permanent no-detection). This is one ``acq_detect`` pass — the parity
        ledger counts it.
        """
        import time as _time  # noqa: PLC0415

        w = np.asarray(window, dtype=float)
        if not self._has_coherent_detector:
            return 0.0, -1          # a split-baud anchor: no coherent preamble to detect
        t0 = _time.perf_counter()
        try:
            _bb, acq = self._ota()._detect(w)
        except ValueError:
            return 0.0, -1
        finally:
            dt = _time.perf_counter() - t0
            self._detect_cost_ema = (dt if self._detect_cost_ema is None
                                     else 0.8 * self._detect_cost_ema + 0.2 * dt)
        self._last_detect_metric = (float(acq.metric), float(acq.metric_median))
        return float(acq.cfar_ratio), int(acq.timing)

    # ---- O2: the crawl-family burst detector (owner gate 12, 2026-09-28) --------------- #
    def _build_crawl_detector(self):
        """The window's crawl burst detector, or ``None`` when this window has nothing to detect.

        Armed only on a window that will try a crawl candidate -- the robust rungs of the decode
        plan, or the robust control candidates when :meth:`AdaptiveLink.robust_rx_scan` holds --
        read from :meth:`AdaptiveLink.robust_rx_candidate_links`, ``receive``'s own list, so the
        detector watches exactly the preamble lengths and frame geometries the decode will try. A
        window with no such candidate (a coherent-only ladder, an unarmed coherent session) gets no
        detector and is byte-identical to the receiver before O2. ``None`` too when the capture rate
        is not an integer multiple of the crawl family's 4 kHz, or when no candidate length has a
        calibrated threshold (:data:`modem.crawl_burst_detector.NOISE_THRESHOLDS`): a detector with
        a guessed threshold is either silent or chattering, both worse than none.
        """
        if not self.crawl_detector:
            return None
        if self.crawl_detector == "idle" and not bool(getattr(self.sess, "is_idle", False)):
            return None
        cands_of = getattr(self.link, "robust_rx_candidate_links", None)
        if cands_of is None:
            return None
        try:
            links = cands_of(bool(self.sess.is_idle), bool(self.sess.expects_control))
        except (AttributeError, IndexError, KeyError):
            return None
        if not links:
            return None
        from modem.crawl_burst_detector import CrawlBurstDetector, candidate_from_link
        try:
            det = CrawlBurstDetector([candidate_from_link(rl) for rl in links], self.fs,
                                     links[0].ota.acq)
        except (ValueError, AttributeError):
            return None
        if not det.armed_lengths():
            return None
        # Rule 5's look: the longest preamble the peer's next in-session key-down can open with, a re-drive on a data rung
        # or the lean control our report routes it to; never a CONNECT tier (16.1 s on rung 6). Idle windows key nothing.
        peer_pre = getattr(self.link, "peer_keydown_preamble_max_s", None)
        if peer_pre is not None and not getattr(self.sess, "is_idle", False):
            try:
                self._window_preamble_max_s = float(peer_pre())
            except (AttributeError, IndexError, KeyError, ValueError):
                self._window_preamble_max_s = 0.0
        return det

    def _expected_end_candidates(self, d):
        """The detection with only the commanded rung's candidate, where H-ceil applies; else unchanged."""
        if not self.expected_end_decode:
            return d
        s = self.sess
        if getattr(s, "is_idle", False):
            # H-idle (owner option A, 2026-10-24): an idle window can only be hearing a CONNECT, so only
            # the 232-bit CONNECT geometry is scheduled. Each preamble length also carries a 96-bit
            # geometry that ends first; its decode ran while the CONNECT was still on the air, missed,
            # and dropped the detection, so the window resolved at its ceiling (v5_b4 record).
            # 4b (owner 2026-11-29): rung 7's 96-bit geometry too, the short robust CONNECT's. Since B5 a miss removes only
            # its own candidate, so the 232-bit end of a full rung-7 CONNECT at the same start stays scheduled.
            from .link import _ROBUST_CONNECT_BITS, _SHORT_CONTROL_BITS, _SHORT_CONTROL_RUNG  # noqa: PLC0415
            keep = [c for c in d.candidates if getattr(c.link, "k", None) == _ROBUST_CONNECT_BITS
                    or (getattr(c.link, "k", None) == _SHORT_CONTROL_BITS
                        and getattr(c.link, "rate_idx", None) == _SHORT_CONTROL_RUNG)]
            if keep and len(keep) < len(d.candidates):
                import dataclasses as _dc  # noqa: PLC0415
                self.acct.expected_end_narrowed = getattr(self.acct, "expected_end_narrowed", 0) + 1
                return _dc.replace(d, candidates=keep)
            return d
        if getattr(s, "expects_control", False):
            return d
        try:
            want = self.link.link(self.link.rx_rung)
        except (AttributeError, IndexError, KeyError):
            return d
        # B5 (owner GO 2026-11-25, `prd_detection_schedule_2026-11-25.md`): a peer told to send DATA on the commanded rung
        # may key a control frame instead (a KEEPALIVE, an ACK, a DISCONNECT on the lean or short-control geometry), and
        # one robust preamble opens either; keeping only the commanded geometry decoded such a frame at the data frame's
        # end, 7.8-25 s late on the weak re-fly (s301, s304). The other data rungs' geometries are still dropped.
        ctl = self._control_geometries()
        keep = [c for c in d.candidates
                if c.link is want or (getattr(c.link, "rate_idx", None), getattr(c.link, "k", None)) in ctl]
        if keep and len(keep) < len(d.candidates):
            import dataclasses as _dc  # noqa: PLC0415
            self.acct.expected_end_narrowed = getattr(self.acct, "expected_end_narrowed", 0) + 1
            return _dc.replace(d, candidates=keep)
        return d

    def _control_geometries(self) -> frozenset:
        """``(rung, bits)`` of every robust control frame the peer can key into an in-session window: the lean and the
        short-control geometries of :meth:`AdaptiveLink._robust_control_rx_candidates` (not the CONNECT tiers)."""
        from .link import _ROBUST_LEAN_BITS, _SHORT_CONTROL_BITS  # noqa: PLC0415
        try:
            cands = self.link._robust_control_rx_candidates()
        except (AttributeError, IndexError, KeyError):
            return frozenset()
        return frozenset((int(r), int(b)) for r, b in cands if int(b) in (_ROBUST_LEAN_BITS, _SHORT_CONTROL_BITS))

    def _crawl_schedule(self, sched: dict, d, listen_s: float, max_span_s: float) -> None:
        """Fold one detection into the window's schedule of decodes-at-computed-ends.

        A detection names a preamble start and its candidate links; each candidate's on-air length
        (preamble + payload + tail, the emitter's own counts) plus the tail guard is when that
        candidate's frame is off the air and a decode can have all of it. Three bounds keep a false
        or foreign signal from holding the window indefinitely: a start at or past the ceiling is
        not this window's burst (the ceiling fires as before); the schedule holds at most
        :data:`CRAWL_DETECT_MAX_DECODES` decodes; and every end is clamped inside the capture arena.
        A refined detection re-issues its provisional ``ident`` with a start no earlier, so its
        entries REPLACE the provisional ones (the ends only move later). A NEW detection of the same
        pattern length whose start lies inside a burst already scheduled is not a second burst -- a
        half-duplex peer keys one -- but the M-ary payload of rungs 7-9 re-crossing the threshold
        (its comb overlaps the preamble tones: measured 0.62-0.65 against L192's 0.6219 inside a
        rung-19 frame); it is suppressed, so a failed first decode is not followed by one per
        in-burst crossing. The scheduled burst's own decode still covers the whole buffer.

        H-ceil (owner GO 2026-10-19, behind :attr:`expected_end_decode`): in an in-session window that
        expects DATA, only the commanded rung's geometry is scheduled when it is among the candidates, so
        gate 12's two-decode budget is not spent on shorter geometries that end while that rung's frame is
        still on the air (`crawl_expected_end_2026-10-18.md`: -20 dB coded sessions 0.36x). Every incumbent
        finds a burst's end from the known length of the mode the peer was told to use.
        """
        d = self._expected_end_candidates(d)
        if d.ident not in sched:
            if d.start_s >= listen_s - 1e-9:
                return
            # Any pattern length (2026-10-06): a re-crossing inside a burst already scheduled is that
            # burst, whichever correlator fired. Same-length-only suppression let another length's
            # correlator re-detect the payload of a long frame and buy a second decode -- measured,
            # the bulk of gate 12's "mis-timed" detections were exactly this (by their REFINED
            # starts 37 of 40 detections lay inside a real transmission, most past its start). A
            # provisional start that is early is corrected by its own refinement (same ``ident``,
            # replaced below), so a later detection never SUPERSEDES a scheduled one: tried and
            # measured, each re-crossing within one preamble of the last walked the decode forward
            # through an 84 s frame, 20-37 s late (`run_idle_straddle.py`, v3 run).
            for ident, entries in list(sched.items()):
                for _at, c, start, plen in entries:
                    if (not getattr(self.sess, "is_idle", False) and d.pattern_len != plen
                            and abs(d.start_s - start) <= NESTED_START_S):
                        # B5: the nested correlators (48, 192, 384 symbols) fire on one preamble, and in session the
                        # metric cannot tell which length is the frame's (s300: L48 0.85, L192 0.84 on a 192-symbol
                        # preamble), so the other length is scheduled as its own detection, from its OWN start, and its
                        # refinements replace its own entries. Merged into the first detection at that one's start it
                        # decoded 0.45 s early whenever the first was an early provisional (stack-sim wgnm2 s1: 0.009 s
                        # against the true 0.46 s; the rung-8 decode missed, the window held to 138 s, 10 resends).
                        self.acct.crawl_detect_nested = getattr(self.acct, "crawl_detect_nested", 0) + 1
                        break
                    if start - 1e-9 <= d.start_s < start + float(c.on_air_s):
                        # H-idle part 2: on an idle window the nested correlators (48, 192, 384 symbols)
                        # all fire on one CONNECT preamble; the best-scoring length is the true one, so a
                        # higher-metric detection of another length at the same start REPLACES the one
                        # scheduled ("the longest wins" would be wrong: L384 fires on a L192 preamble).
                        if (getattr(self.sess, "is_idle", False) and self.expected_end_decode
                                and d.pattern_len != plen
                                and abs(d.start_s - start) <= SAME_START_S
                                and d.metric > getattr(self, "_crawl_metric", {}).get(ident, float("inf"))):
                            del sched[ident]
                            getattr(self, "_crawl_metric", {}).pop(ident, None)
                            self.acct.crawl_detect_replaced += 1
                            break
                        # B5 rule 4 (owner 2026-11-25): in session as in idle. A false alarm at 0.598 (L384) held a
                        # 45.8 s span from 1.4 s and suppressed the true L192 preamble at 13.7 s (0.839) inside it; the
                        # KEEPALIVE waited for the window's last decode, 20 s late (the weak re-fly, s300).
                        # Of any length (R-check of 2l, 2026-11-26): a noise crossing at 0.62 (L192) held a rung-7 span
                        # and the peer's real L192 preamble at 0.95 inside it was suppressed as its re-crossing, so the
                        # burst was never decoded (`sim`). A real burst's own payload re-crossing sits well under its
                        # preamble (0.62-0.65 against L192's 0.6219 threshold) and never clears the margin.
                        if (self.expected_end_decode
                                and d.metric >= getattr(self, "_crawl_metric", {}).get(ident, float("inf"))
                                + OUTSCORE_MARGIN):
                            # A clearly stronger detection of another length is its own burst, not a re-crossing: an
                            # L384 crossing at 0.595 scheduled an 84 s rung-6 CONNECT span, the real rung-7 CONNECT's
                            # preamble 15 s later (0.77, then 0.955) was suppressed inside it, and the window resolved at
                            # the 84 s span's end, 78 s late (stack-sim 2026-11-11, replayed offline). Both are kept.
                            self.acct.crawl_detect_outscored += 1
                            break
                        self.acct.crawl_detect_suppressed += 1
                        return
                else:
                    continue
                break
            # ... and inside a burst whose scheduled decode already MISSED: the frame is still the
            # same frame, and a miss means it is not decodable from this buffer -- another decode
            # of the same audio cannot change that.
            # Except the refinement of a detection that missed because it was decoded too early: under the turn layer a
            # provisional start that a noise crossing put early (stack-sim 2026-11-09, -2 dB@4k: metric 0.666 at 13.8 s
            # against the true preamble's 0.989 at 21.4 s) is decoded before the preamble is even in, misses, and its
            # span then suppressed the refinement of the same ``ident`` -- the burst it was the provisional of. The
            # refinement gets the one decode the design gives it ("its entries REPLACE the provisional ones").
            missed = getattr(self, "_crawl_missed_start", {}).pop(d.ident, None)
            if missed is None or d.start_s <= missed + SAME_START_S:
                for seen in getattr(self, "_crawl_seen", ()):
                    s0, s1 = seen[0], seen[1]
                    if s0 - 1e-9 <= d.start_s < s1:
                        # B5: a span missed on another preamble length's geometries, at this detection's start, does
                        # not decide this one: its geometries were never tried (s300).
                        if (len(seen) > 2 and not getattr(self.sess, "is_idle", False) and seen[2] != d.pattern_len
                                and abs(d.start_s - seen[3]) <= NESTED_START_S):
                            continue
                        # A clearly stronger detection inside a span that missed is its own burst, as inside a pending
                        # one (B5 rule 4's margin): the span was a noise crossing, not this frame (R-check of 2l).
                        if (self.expected_end_decode and len(seen) > 4 and seen[4] is not None
                                and d.metric >= seen[4] + OUTSCORE_MARGIN):
                            continue
                        self.acct.crawl_detect_suppressed += 1
                        return
            else:
                self.acct.crawl_detect_rescheduled += 1
            if sum(len(v) for v in sched.values()) >= CRAWL_DETECT_MAX_DECODES:
                self.acct.crawl_detect_refused += 1
                return
            self.acct.crawl_detections += 1
        if not hasattr(self, "_crawl_metric"):
            self._crawl_metric = {}
        self._crawl_metric[d.ident] = float(d.metric)
        sched[d.ident] = [(min(d.start_s + float(c.on_air_s) + ANNOUNCED_TAIL_GUARD_S,
                               max_span_s - 2.0 * self.poll_s), c, float(d.start_s), d.pattern_len)
                          for c in d.candidates][:CRAWL_DETECT_MAX_DECODES]

    @staticmethod
    def _crawl_next(sched: dict):
        """The earliest scheduled ``(at, ident, candidate)``, or ``None``."""
        best = None
        for ident, entries in sched.items():
            for at, c, _start, _plen in entries:
                if best is None or at < best[0]:
                    best = (at, ident, c)
        return best

    # ---- the detect CPU budget (owner gate 2026-09-14) ------------------ #
    def _detect_pass_cost_s(self) -> float:
        """One detect pass's cost: the injected model figure, else the measured running average."""
        if self.detect_cost_s is not None:
            return self.detect_cost_s
        return self._detect_cost_ema if self._detect_cost_ema is not None else 0.0

    def _can_afford_detect(self, elapsed_s: float | None) -> bool:
        """Whether one more detect pass keeps this window inside its real-time budget."""
        if self.detect_budget_frac is None or elapsed_s is None:
            return True
        return (self._window_detect_spent_s + self._detect_pass_cost_s()
                <= self.detect_budget_frac * max(0.0, float(elapsed_s)))

    def _charge_detect(self) -> None:
        self._window_detect_spent_s += self._detect_pass_cost_s()

    # ---- onset localization (R5) --------------------------------------- #

    # ---- the poll loop -------------------------------------------------- #
    def receive_window(self, cap, action: TurnAction, *,
                       reply_at_s: float | None = None) -> BurstOutcome:
        """Drive one listen window as the streaming poll loop; return the resolved burst.

        ``cap`` — a *started* :class:`~radio.streaming.StreamingCapture` (the caller started it
        the instant PTT dropped; the pipeline drives its clock via the caller's outer loop, so
        this method polls until the burst resolves and then stops the capture).
        ``action`` — the ``TurnAction`` whose ``listen_s`` is the **ceiling** (PRD §3.4(3)): the
        pipeline replies at burst-end, and the ceiling only fires when the burst-end signal was
        lost. ``action.frames`` is unused here (the caller already transmitted them).
        ``reply_at_s`` — the prior for the in-session onset search (R5(a)): the turnaround the
        reply is expected after our key-down. ``None`` disables the prior (whole-buffer search).

        The loop:

        1. Poll ``read_new``, append to the working buffer, run one detect pass over the trailing
           sub-window (the per-poll detect the parity ledger prices). Before an onset fires this
           is the leader-search regime; each empty poll costs one detect, not a decode.
        2. On a confident onset, keep filling until the burst's frames have completed.
        3. Stop at the burst-end signal (``end_of_turn`` / ceiling), hand the
           detected span to :meth:`AdaptiveLink.receive` **once, after capture ends**, and run
           the post-window state-machine sequence. The per-frame cost arithmetic the ledger
           charges equals PRD §4's incremental model, but the decode *placement* is post-capture
           (see the module docstring's placement caveat — it changes how 2.5 must place decode
           cost on the timeline).

        The audio handed to ``receive`` and the ``n_slots`` are the same the blocking loop would
        compute for the same span, so decode stays bit-exact (PRD §6 stage 2.4). The onset only
        chooses *which span* — and a localization miss falls back to the whole buffer (R5(b)).

        **Pacing contract (stage review must-fix 4 — the loop fails loud, never truncates).**
        The capture's clock must advance across polls: a sim/mock backend must expose an
        ``advance(dt)`` driver (or the caller steps the clock between polls); a real self-clocked
        backend must pace its polls (sleep ≈ ``poll_s`` per iteration) so wall time fills the
        ring — this loop contains no sleep and would otherwise busy-poll, burning one real detect
        pass per iteration. If the poll budget (4× the polls the ceiling needs) exhausts before
        the ceiling resolves, the window is **unresolved** and this raises
        ``RuntimeError`` rather than decoding a truncated span and mutating session state with a
        mislabelled ``"ceiling"`` verdict (the defect the stage review reproduced on a
        frozen-clock backend).

        A thin wrapper: :meth:`capture_burst` (I/O + decode, session untouched) then
        :meth:`_dispatch_burst` (the station-order post-window sequence).
        """
        return self._dispatch_burst(self.capture_burst(
            cap, action, reply_at_s))

    def capture_burst(self, cap, action: TurnAction, reply_at_s: float | None = None) -> CapturedBurst:
        """Listen until the burst ends, decode it, stop the capture. The session is NOT advanced.

        The I/O half of :meth:`receive_window` (same arguments, same pacing contract, same
        ``RuntimeError`` on an unresolved window). Returns the decoded ``(heard, meas, used)`` and
        the timing a caller needs to key its reply at burst-end, so a caller that owns its own
        post-decode path (the station's ``RxTurn.after_decode``) can take the decode without this
        receiver also driving ``ingest``/``advance``. It reads the session (``is_idle``,
        ``expects_control``, ``cfg.max_burst_s``) exactly as the decode always did; it mutates
        only the link's receive-side state (the decode itself) and :attr:`acct`.
        """
        listen_s = max(0.0, float(action.listen_s))
        if self.commanded_ceiling:
            listen_s = max(listen_s, commanded_listen_floor_s(self.link, self.sess))
        # Gapless receive: a capture opened with a lookback (`gapless_lookback_s`) starts its clock
        # that far in the past, so the ceiling moves out by the same amount -- the window still
        # listens `listen_s` FORWARD from when it opened.
        listen_s += float(getattr(cap, "lookback_s", 0.0) or 0.0)
        self._window_gap_line = None
        if getattr(self.link, "whiten_fallback", False):
            prev = self._gap_armed_prev
            self._decodes.order(lambda: self.link.arm_whiten_fallback(prev))     # in order with any queued decode
        out = self._frame_driven_poll(
            cap, listen_s=listen_s, reply_at_s=reply_at_s)
        if reply_at_s is not None:
            start = out.decoded_start_elapsed
            if start is None and any(isinstance(f, DetectedAckRx) for f in (out.heard or [])):
                # A detected ACK sets no acquired start; its detector's lag is the code's start in the decoded span.
                lag = getattr(getattr(self.link, "dack_phy", None), "last_lag_s", None)
                span0 = getattr(out.onset, "span_start", None)
                if lag is not None and span0 is not None:
                    start = int(span0) / self.fs + float(lag)
            self._record_reply_start(start, float(reply_at_s), getattr(cap, "lookback_s", 0.0))
        #: Per-window instrument (2026-11-23): each scheduled decode that heard ([kind, scheduled at, elapsed]) or
        #: missed, the window's coverage counts, the reply's acquired start.
        self.last_reply_trace = dict(getattr(self, "_window_trace", {}) or {}, start=(
            None if out.decoded_start_elapsed is None else round(float(out.decoded_start_elapsed), 3)),
            cover=[self.acct.coverage_skips, self.acct.coverage_late])
        self.last_gap_line = self._window_gap_line
        self._gap_armed_prev = bool(self._window_gap_line)
        # ``stop()`` drains the tail for the backend's own bookkeeping; the decoded span stays
        # authoritative (a post-stop re-decode would double-charge and could see a longer tail
        # than the resolution point).
        import time as _time  # noqa: PLC0415

        t_stop0 = _time.perf_counter()
        cap.stop()
        timing = dict(out.timing or {}, stop_s=round(_time.perf_counter() - t_stop0, 4))
        return CapturedBurst(
            timing=timing,
            heard=out.heard, meas=out.meas, used=out.used,
            # COPY, the one the arena adds: the span is a view into a buffer up to 32 MB, and a
            # result that outlives the window would pin the whole arena. One span, not one per poll.
            span=np.asarray(out.span).copy(),
            onset=out.onset, burst_end_reason=out.reason,
            elapsed_at_stop_s=out.elapsed,
            carrier_drop_elapsed_s=out.carrier_drop_elapsed,
            decoded_end_elapsed_s=out.decoded_end_elapsed,
            decoded_start_elapsed_s=out.decoded_start_elapsed,
            searched_to_elapsed_s=out.searched_to_elapsed)


    # ================= the frame-driven receive loop (prd_frame_driven_receiver_2026-11-22.md §3) ================= #
    def _frame_driven_poll(self, cap, *, listen_s: float, reply_at_s: float | None) -> _PollOutcome:
        """Listen until a burst resolves or the window's timer expires; decode frames, never windows.

        The incumbents' shape (PRD §2): detection runs on every block, a frame is decoded once over its own span at
        its end, and the window is only an ARQ timer. Three sources schedule a span decode:

        * **an expected frame** (in session): the peer's reply starts about ``reply_at_s`` into the window on the
          commanded rung, so its first frame (coherent) or its one frame (robust) is decoded at its end whether or not
          a detector fired, and each reply shape the turn layer names (the detected ACK, short control) likewise
          (§3.1 item 2: the receiver is the gate, not the correlator);
        * **a coherent detection**: Schmidl-Cox at a low threshold on quarter-hopped sub-windows, confirmed by the
          normalized PN-preamble correlation (:meth:`_pn_confirm`), which a tone does not pass;
        * **a robust detection**: the crawl burst detector, unchanged, its per-window budget retired (audit 2.4).

        A coherent first frame that decodes without the handoff announces its burst's length; the whole burst span is
        then decoded once at the announced end. A decode never precedes its frame's end, a resolution never precedes
        the decoded burst's on-air end (audit 4.5), and the timer fires only when no scheduled frame is on the air.
        Nothing is decoded at the ceiling: a frame no detector saw and no session expected is not heard (PRD §4).
        """
        import time as _time  # noqa: PLC0415

        poll_s, fs = self.poll_s, self.fs
        self._window_trace = {}
        self._window_detect_spent_s = 0.0
        self._window_preamble_max_s = 0.0
        self._window_searched_to_s = None
        max_span_s = max(listen_s, self._peer_burst_bound_s()) + listen_s + 4.0
        max_polls = max(128, int(4.0 * (max_span_s / max(poll_s, 1e-3)) + 8))
        arena_n = int(np.ceil(max_span_s * fs)) + self._poll_samples()
        arena = np.empty(arena_n, dtype=float)
        cursor = 0
        buf = arena[:0]
        guard = ANNOUNCED_TAIL_GUARD_S
        # The schedule: one dict per span decode. ``kind``: "expected" (a robust reply where expected), "efirst" (an
        # expected coherent first frame), "shape" (a reply shape's end), "first" (a detected coherent first frame, one
        # entry per candidate frame length of the plan, shortest first, in one ``group``), "burst" (a coherent burst
        # at its announced end), "grow" (an unannounced burst, extended a frame at a time while decodes grow).
        # ``held``: whether a frame is known to be on the air there (detections and bursts hold the timer;
        # expectations do not: the turn sized the timer for them).
        sched: list[dict] = []

        def add(at: float, lo: float, hi: float, kind: str, *, robust_only: bool = False, first: bool = False,
                holds: bool = True, group=None, n_prev: int = 0, t0: float | None = None, rungs=None,
                dack_mode: str | None = None) -> None:
            sched.append(dict(at=float(at), lo=max(0.0, float(lo)), hi=float(hi), kind=kind, robust_only=bool(robust_only),
                              first=bool(first), holds=bool(holds), group=group, n_prev=int(n_prev), t0=t0,
                              rungs=rungs, dack_mode=dack_mode))

        crawl = self._build_crawl_detector()
        self._crawl_det = crawl
        crawl_sched: dict = {}
        self._crawl_seen, self._crawl_missed_start, self._crawl_metric = [], {}, {}
        self._missed_presence, self._fallback_scheduled = {}, set()     # D4's commanded-miss presence, D3's detections
        has_coh = bool(self._has_coherent_detector)
        W = self._subwindow_samples()
        hop = max(1, W // DETECT_HOP_FRACTION)
        det_pos = 0
        coh_k1s = self._coherent_k1s() if has_coh else []
        coh_k1 = max(coh_k1s or [0.0])
        coh_fit = self._coherent_fitting_rungs(coh_k1s) if has_coh else {}
        coh_starts: list[float] = []
        grey_starts: list[float] = []          # grey-zone triggers awaiting their known-symbol check
        anchor_rl = self.link.link(self.link.anchor)
        # Metric medians of recent sub-windows that did not trigger, carried on the link across windows (a station's
        # stream is continuous); until NOISE_REF_MIN exist, the quietest median seen so far stands in.
        noise_ref: list[float] = list(getattr(self.link, "_fd_noise_ref", None) or [])
        quietest = [float("inf")]
        if reply_at_s is not None:
            ra = float(reply_at_s)
            # The span opens at the window's opening (our own key-up), not at ``ra - EXPECTED_LEAD_S``: ``reply_at_s`` is
            # the session's turnaround, the slower of the two ends' declared p90 reply latencies (A5), a bound on when
            # the reply starts, not when it does. On the bench (2026-11-22 night, 28.580 MHz, s269/s271) the pair
            # declared 2.55 s and the replies began 0.5-1.2 s in, so every expected and shape span opened at 1.55 s,
            # cut the robust replies' and the detected ACKs' openings, and the initiator heard 2 of 21 replies: 0 B in
            # two sessions where main, decoding its window from the start, delivered both. ``ra`` still times the ends.
            lo = 0.0
            try:
                rl0 = self.link.link(self.link.rx_rung)
            except (AttributeError, IndexError, KeyError):
                rl0 = None
            if rl0 is not None and getattr(rl0, "is_robust", False):
                end = ra + self._commanded_keydown_s(rl0) + guard
                add(end, lo, end, "expected", robust_only=True, holds=False, t0=ra)
            elif rl0 is not None and hasattr(rl0, "keydown_airtime_s"):
                # Timed from the later of the declared turnaround and the replies this session has measured
                # (`_reply_start_estimate`, which the detected-ACK spans below already use). From the declaration alone
                # the decode ran before a later reply's first frame was in; with its preamble read under a fade (rho
                # 0.432, bar 0.45) and no grey-zone check for a non-anchor rung, a clean 6-frame rung-11 burst at
                # +6.5 dB was lost whole (stack-sim mpm6 s1, `v9_r3_step1_2026-11-26.md` 23:05).
                est0 = self._reply_start_estimate(getattr(cap, "lookback_s", 0.0))
                t_first = ra if est0 is None else max(ra, float(est0))
                end = t_first + float(rl0.keydown_airtime_s(1)) - self._coh_tail_s(rl0) + DETECT_DECODE_GUARD_S
                add(end, lo, end, "efirst", first=True, holds=False, t0=ra)
                # 4c (owner 2026-12-05, `decode_worker_step_b_2026-11-26.md` 22:47): a control frame comes on the anchor
                # and ends one anchor frame after the reply's start; timed for a longer commanded rung, the expected
                # decode read a DISCONNECT the detector missed 1.5 s after it ended (stack-sim `poor` +8.75 dB, three
                # sessions). One anchor-only pass at the anchor's one-frame end (0.04-0.06 s), skipped once anything is
                # heard or detected.
                anchor = getattr(self.link, "anchor", None)
                if anchor is not None and anchor != getattr(self.link, "rx_rung", anchor):
                    a_end = t_first + float(anchor_rl.keydown_airtime_s(1)) - self._coh_tail_s(anchor_rl) \
                        + DETECT_DECODE_GUARD_S
                    if a_end < end - 0.1:
                        add(a_end, lo, a_end, "efirst", first=True, holds=False, t0=ra, rungs=[int(anchor)])
                # 4k (defect fix, `grey_zone_audit_2026-11-29.md`): one decode of the whole span at the commanded rung's
                # longest burst end plus a frame, for a window that has heard nothing by then. With its preamble under
                # a fade and every first-frame decode missed, a coherent burst was never followed and the window sat to
                # its ceiling: five on `moderate` 0 dB, four of them rung 11, that a whole-window decode hears.
                # Only where a DATA burst may come: not a control window (connecting, disconnecting, lingering) and not a
                # peer that sends control only (`TurnSession._peer_sends_control_only`); there the decode found nothing
                # and its CPU moved the closing ID 0.34 s (phase C `wgn20`, the first build of this fix).
                ctl_only = getattr(self.sess, "_peer_sends_control_only", None)
                if not getattr(self.sess, "expects_control", False) and not (callable(ctl_only) and ctl_only()):
                    b_end = t_first + self._commanded_keydown_s(rl0) + float(rl0.keydown_airtime_s(1)) + guard
                    add(b_end, lo, b_end, "eburst", holds=False, t0=ra)
            if self.scheduled_end:
                for e, rungs, dmode in self._reply_shape_plan(ra, True):
                    add(e, lo, e, "shape", first=True, holds=False, t0=ra, rungs=rungs, dack_mode=dmode)
                est = self._reply_start_estimate(getattr(cap, "lookback_s", 0.0))
                self._window_trace["est"] = None if est is None else round(est, 3)
                if est is not None and est < ra - REPLY_START_GUARD_S:
                    try:
                        dacks = self.link.detected_ack_shapes_s(expect_control=self.sess.expects_control)
                    except (AttributeError, IndexError, KeyError):
                        dacks = ()
                    for d in dacks:
                        e = round(est + d + ANNOUNCED_TAIL_GUARD_S, 3)
                        add(e, lo, e, "dack", first=True, holds=False, t0=est,
                            dack_mode="only")
                    if dacks:
                        self.acct.reply_start_early += 1
        def _inside(t_trig: float) -> bool:
            """A trigger inside a frame already detected, or inside a burst already being followed (its decode scheduled
            over the burst's span), is that frame's own energy: a coherent burst carries one preamble, so every later hop
            of it crossed the threshold and paid a PN confirmation that could only fail (stack-sim 2026-11-23, wgn0:
            465-619 triggers a session for 12-14 detections, 11-13 s of the responder's receive CPU; falsifier 5). A burst
            already decoded and held to its end is followed too."""
            return (any(s - 0.2 <= t_trig <= s + coh_k1 for s in coh_starts)
                    or any(x["kind"] in ("burst", "grow") and x["lo"] <= t_trig <= x["hi"] for x in sched)
                    or (held is not None and held["lo"] <= t_trig <= held["end"]))

        def _coherent_trigger(t_trig: float) -> None:
            """Confirm a trigger on the PN preamble and schedule its frame's decode (or its grey-zone check)."""
            self.acct.coherent_triggers += 1
            rho, t0 = self._pn_confirm(buf, t_trig)
            # The acquisition that confirmed the preamble also located it: the frame is timed from that start, not from
            # the trigger (a noise crossing just before a frame confirms on the frame's own preamble, 1.4 s of span
            # around it).
            if (rho >= PN_CONFIRM_RHO and t0 is not None
                    and not any(abs(t0 - s) < COHERENT_SAME_FRAME_S for s in coh_starts)
                    and not self._fd_covered(sched, t0, coh_k1)):
                coh_starts.append(t0)
                self.acct.coherent_detections += 1
                for k1 in coh_k1s:
                    end = t0 + k1 + DETECT_DECODE_GUARD_S
                    add(end, t0 - SPAN_LEAD_S, end, "first", first=True, group=round(t0, 4), rungs=coh_fit.get(k1))
            elif (KNOWN_GRAY_RHO <= rho < PN_CONFIRM_RHO and t0 is not None
                    and not any(abs(t0 - s) < COHERENT_SAME_FRAME_S for s in coh_starts + grey_starts)
                    and not self._fd_covered(sched, t0, coh_k1)):
                # The grey zone (falsifier 7, 2026-11-22): under `moderate` fading near rung 3's floor every decodable
                # frame the confirmation missed had fired the trigger and read rho 0.27-0.45 on its preamble alone. Its
                # whole frame's known symbols (~48 looks at the channel instead of one, prd §3.6 item 1) decide it at the
                # anchor frame's end; the check holds nothing and buys no decode unless it passes.
                grey_starts.append(t0)
                at_k = t0 + self._coh_from_start_s(anchor_rl, 1) + DETECT_DECODE_GUARD_S
                add(at_k, t0, at_k, "kcheck", holds=False, group=round(t0, 4), t0=t0)

        rejudge: list[tuple[float, float, float, float]] = []   # untriggered hops: (trigger time, peak, CFAR, reference)
        wf_gap_n = 0
        if getattr(self.link, "whiten_fallback", False) and reply_at_s is not None:
            wf_gap_n = int(round(min(GAP_MAX_S, max(GAP_MIN_S, float(reply_at_s) - GAP_GUARD_S)) * fs))
        held = None                       # dict(decoded, reason, until, end, timing, lo)
        ceiling_extended = False
        look_counted = False
        last_hit = None
        # Set by the read that fills the arena past the ceiling (owner GO 2026-10-21: keep what fits, decode it, resolve
        # ``overflow``). From then on nothing more is read: what fits is detected and every decode due within it runs,
        # then the window resolves with what they heard. Without it the window resolved at once on the frames decoded so
        # far, and a backlog read after a long decode (a single-threaded loop reads nothing while it decodes) lost every
        # frame in it (audit 1.2, 2026-11-23).
        overflowed = False
        elapsed = cap.elapsed_s()
        def _pump() -> None:
            """Read the capture's new audio into the arena and run the detectors on it: every poll, and while a decode
            is pending on the worker (the real-time budget's detection loop, `prd_realtime_budget_2026-11-25.md` §9)."""
            nonlocal cursor, buf, det_pos, overflowed, elapsed
            new = np.asarray(cap.read_new(), dtype=float) if not overflowed else np.zeros(0)
            if new.size:
                if cursor + new.size > arena_n:
                    # "Before the ceiling" by the capture's clock after this read, not the loop's last look at it: a read
                    # that follows a long decode can cross the ceiling and the arena at once, which is the loop's own
                    # lateness, not a backend handing back more audio than time passed (that alone still raises).
                    if max(elapsed, cap.elapsed_s()) < listen_s:
                        raise RuntimeError(
                            f"streaming capture span exceeded max_span_s = {max_span_s:.1f}s before the ceiling "
                            f"({listen_s:.1f}s): the backend is handing back more audio than the poll cadence implies")
                    new = new[:max(0, arena_n - cursor)]
                    overflowed = True
                    self.acct.overflow_resolutions += 1
                arena[cursor:cursor + new.size] = new
                cursor += new.size
                buf = arena[:cursor]
                if crawl is not None and new.size:
                    t_det = _time.perf_counter()
                    for d in crawl.feed(new):
                        self._crawl_schedule(crawl_sched, d, listen_s, max_span_s)
                    self.acct.crawl_detector_s += _time.perf_counter() - t_det
                if has_coh:
                    t_det = _time.perf_counter()
                    while det_pos + W <= cursor:
                        if not self._can_afford_detect(elapsed):
                            # The detect CPU budget (owner gate 2026-09-14, audit 2.1): a machine that cannot keep up
                            # thins its coverage rather than fall behind real time.
                            self.acct.skipped_polls += 1
                            det_pos += hop
                            continue
                        self._last_detect_metric = None
                        cfar, timing = self.detect_cfar(buf[det_pos:det_pos + W])
                        self._charge_detect()
                        self.acct.detect_polls += 1
                        stat = cfar
                        m = self._last_detect_metric
                        ref = None
                        if m is not None:
                            quietest[0] = min(quietest[0], m[1])
                            ref = (float(np.median(noise_ref)) if len(noise_ref) >= NOISE_REF_MIN
                                   else float(quietest[0]))
                            if 0.0 < ref < float("inf"):
                                stat = max(stat, m[0] / ref)
                            else:
                                ref = None
                        t_trig = (det_pos + int(timing)) / fs if timing >= 0 else None
                        if stat < COHERENT_TRIGGER_K or t_trig is None:
                            if m is not None:
                                noise_ref.append(m[1])
                                del noise_ref[:-NOISE_REF_WINDOWS]
                                try:
                                    self.link._fd_noise_ref = list(noise_ref)
                                except AttributeError:
                                    pass
                                if t_trig is not None and ref is not None:
                                    rejudge.append((t_trig, float(m[0]), float(cfar), ref))
                                    del rejudge[:-REJUDGE_HOPS]
                        elif not _inside(t_trig):
                            _coherent_trigger(t_trig)
                        # A kept hop judged against a reference at least 1/REJUDGE_DROP times the quietest sub-window
                        # since seen is judged again on that quiet one; the reference itself is unchanged, so a steady
                        # noise floor (its quietest median near its median) re-judges nothing.
                        q = float(quietest[0])
                        if rejudge and 0.0 < q <= REJUDGE_DROP * max(r[3] for r in rejudge):
                            keep, fired = [], []
                            for tt, m0, cf, r0 in rejudge:
                                if q <= REJUDGE_DROP * r0 and m0 / q >= REJUDGE_K:
                                    # Overlapping hops (a hop is a quarter sub-window) find the same peak: one look each.
                                    if not _inside(tt) and not any(abs(tt - f) < COHERENT_SAME_FRAME_S for f in fired):
                                        fired.append(tt)
                                        self.acct.rejudged_triggers += 1
                                        _coherent_trigger(tt)
                                else:
                                    keep.append((tt, m0, cf, r0))
                            rejudge[:] = keep
                        det_pos += hop
                    self.acct.coherent_detect_s += _time.perf_counter() - t_det
                if wf_gap_n and self._window_gap_line is None and buf.size >= wf_gap_n:
                    self._window_gap_line = bool(self._narrowband_line(buf[:wf_gap_n]))
                    if self._window_gap_line:
                        # In order with the decodes: it arms "the decodes that follow", never one in flight (§9).
                        self._decodes.order(lambda: self.link.arm_whiten_fallback(True))
            elapsed = cap.elapsed_s() if not overflowed else min(cap.elapsed_s(), cursor / fs)

        # A capture whose clock this loop drives (a mock or sim backend, whose ``advance`` moves a virtual clock) cannot
        # run beside a decode: polling it while the worker decodes would move its clock a poll per look, as fast as the
        # CPU allows. The worker needs a capture on its own clock (``self_clocked``: a sound card, stack-sim's stand-in
        # behind it); with a loop-driven one the decodes run inline.
        loop_clock = not bool(getattr(cap, "self_clocked", False))

        def _await(job):
            """A decode's result. Inline it has run already; on the worker the loop keeps polling, one poll at a time,
            reading the capture and running the detectors until the decode is done (never blocking: in lockstep a
            blocked main thread would hold the medium, and the worker's modelled time could never pass)."""
            # One decode in flight, always: the post-decode logic and its helpers read the link's last-decode fields
            # (``last_decode_link``) between a result and the next submission, which is only sound while no other
            # decode can run in between (§9; a deadline order that queues several must carry those fields in results).
            assert self._decodes.pending_decodes() == 0, "a decode submitted while another is pending"
            ticket = self._decodes.submit(job, inline=loop_clock)
            while not ticket.done():
                # A short pace while waiting: a full poll here held a finished decode's result until the poll ended,
                # and the reply keyed up to a poll late (lockstep, wgn20 s1: +0.09-0.10 s on two of four replies).
                self._advance(cap, AWAIT_POLL_S)
                _pump()
                self.acct.pumped_polls += 1
            return ticket.result()

        for _poll in range(max_polls):
            _pump()

            if held is not None:
                if elapsed >= held["until"] - 1e-9 or overflowed:
                    dec = held["decoded"]
                    reason = held["reason"]
                    if self._train_incomplete(dec):
                        # A robust train held to its announced end: its later blocks are in now (audit 4.6).
                        again = _await(SpanDecodeJob(
                            decode=lambda b=buf, lo=held["lo"], hi=held["until"]: self._span_decode(
                                b, lo, hi, robust_only=True))).res
                        if sum(f is not None for f in again[0]) > sum(f is not None for f in dec[0]):
                            dec = again
                            self.acct.train_redecodes += 1
                        # The train was held to the end its blocks announce, so the burst is over whether or not its
                        # handoff block decoded: an announced end, which the turn answers with its pointer and SACK
                        # (`TurnConfig.reply_at_announced_end`, owner gate 2026-10-06). Resolved "detected", as the
                        # robust branch named it at the hold, a train whose last block was lost went unanswered until
                        # the sender's ceiling and was resent whole (defect 2026-11-27, protosim and stack-sim, the
                        # -13 dB fade: `docs/bench_results/v9_r3_step2_2026-11-26.md`).
                        if reason == "detected":       # the robust branch's label; a coherent hold already says so
                            reason = "end_of_turn" if dec[4] else "announced_end"
                            if reason == "announced_end":
                                self.acct.announced_end_resolutions += 1
                    self.acct.held_resolutions += 1
                    return self._fd_resolve(dec, reason, elapsed, timing=held["timing"])
                self._advance(cap, poll_s)
                continue

            # ---- a robust detection is off the air: decode its span -------------------------------- #
            nxt = self._crawl_next(crawl_sched) if crawl_sched else None
            if nxt is not None and elapsed >= nxt[0] - 1e-9:
                at, ident, cand = nxt
                det_start = next((e[2] for e in crawl_sched[ident] if e[1] is cand), None)
                det_plen = next((e[3] for e in crawl_sched[ident] if e[1] is cand), None)
                crawl_sched[ident] = [e for e in crawl_sched[ident] if e[1] is not cand]
                if not crawl_sched[ident]:
                    del crawl_sched[ident]
                lo_s = (det_start if det_start is not None else at - float(cand.on_air_s)) - SPAN_LEAD_S
                fb_rung = self._fallback_rung(cand)
                job = _await(SpanDecodeJob(
                    # dack_mode="skip": this span is a robust frame's; a detected ACK is searched for near the reply
                    # start by the scheduled decodes, which carry the band and lateness checks. Read here, a code inside
                    # the peer's 42.8 s KEEPALIVE passed as an acknowledgement and DATA was keyed into it (stack-sim
                    # lockstep, `mpmm11` s3 on `main` f558beb5: a code 18.7 s into the window, 24.1 s overlap).
                    decode=lambda b=buf, lo=lo_s, hi=at, rr=fb_rung: self._span_decode(
                        b, lo, hi, robust_only=True, dack_mode="skip",
                        **({"only_rungs": (rr,), "also_rungs": (rr,)} if rr is not None else {})),
                    snapshot=self.link.chase_snapshot, restore=self.link.chase_restore,
                    restore_if=lambda r: not any(f is not None for f in r[0]),
                    timing=lambda: getattr(self, "_last_decode_timing", None)))
                res = job.res
                self.acct.crawl_detect_decodes += 1
                timing = self._resolution_timing(job.started_mono, 0, 0.0, decode_timing=job.timing)
                if any(f is not None for f in res[0]):
                    self.acct.crawl_detect_hits += 1
                    self._window_trace.setdefault("heard", []).append(["crawl", round(at, 3), round(elapsed, 3)])
                    crawl_sched.pop(ident, None)
                    reason = "end_of_turn" if res[4] else "detected"
                    out = None if self._train_incomplete(res) else self._fd_hit(res, reason, elapsed, timing)
                    if out is not None:
                        return out
                    held = self._fd_hold(res, reason, timing, lo_s)
                else:                                      # the job restored the combiners already
                    self.acct.failed_span_decodes += 1
                    # Instrument (2026-11-23, mpg10 s3 A_win_6: a rung-7 lean KEEPALIVE the whole-window decode heard at
                    # 2.45 dB was detected here and its span decode failed): what the failed crawl decode assumed.
                    self._window_trace.setdefault("missed", []).append(
                        ["crawl", round(at, 3), round(lo_s, 3), None if det_start is None else round(float(det_start), 3),
                         round(float(cand.on_air_s), 3), getattr(cand, "rung", None)])
                    self._crawl_seen.append((at - guard - float(cand.on_air_s), at - guard,
                                             det_plen,
                                             det_start if det_start is not None else at - guard - float(cand.on_air_s),
                                             getattr(self, "_crawl_metric", {}).get(ident)))
                    if det_start is not None:
                        self._crawl_missed_start[ident] = float(det_start)
                    # B5: a miss removes only the candidate that missed (taken off above); the detection's later ends
                    # stay scheduled, earliest first, so a longer frame at the same start is still decoded at its own end.
                    if self._is_commanded(cand) and det_start is not None:
                        # The commanded frame missed: how surely a payload was on the air (D4), and the sender's
                        # fade-fallback rungs decoded at their own ends from the same preamble (D3).
                        z = self._presence_z(buf, lo_s, at, cand)
                        if z is not None:
                            self._missed_presence[ident] = z
                        self._schedule_fallback(crawl_sched, ident, float(det_start), det_plen, max_span_s)
                    z = self._missed_presence.get(ident)
                    if (z is not None and z >= MISSED_FRAME_PRESENCE_Z
                            and self._missed_frame_answers(ident, det_start, crawl_sched, sched, last_hit, held,
                                                           reply_at_s)):
                        # D4 (BACKLOG 2u): every end the located frame could have was decoded and none heard it, so the
                        # peer's burst is over: answer now, as after a decode, not at the ceiling. On the bench the
                        # ceiling's reply ran past the sender's reply window and the two stations keyed into each other
                        # for four rounds (s334, `r14_onair_losses_2026-11-29.md` section 3).
                        self.acct.missed_frame_resolutions += 1
                        return self._fd_resolve(None, "missed_frame", elapsed, timing=timing)
                self._advance(cap, poll_s)
                continue

            # ---- an expected or detected frame is off the air: decode its span ------------------- #
            due = [e for e in sched if e["at"] <= elapsed + 1e-9]
            if due:
                # A decode for a frame the detector confirmed runs before a speculative one (an expected span, a reply
                # shape, a detected ACK's shape), then the earliest due. With CPU to spare the two are rarely due in the
                # same poll; behind real time every stale speculative span is due at once, and in due order they kept a
                # confirmed frame's decode waiting until the window ended: stack-sim mpg10 s3 A_win_6, a KEEPALIVE
                # confirmed (rho 0.96) at 25.2 s behind six whole-window shape decodes of 5-9 s each, never decoded;
                # the window closed on overflow at 74 s (2026-11-23, `scripts/fd_replay.py --realtime`).
                e = min(due, key=lambda x: (x["kind"] not in DETECTED_KINDS, x["at"]))
                sched.remove(e)
                kind = e["kind"]
                if kind == "kcheck":
                    score, k_start = self._known_score(buf, float(e["t0"]))
                    self.acct.known_checks += 1
                    if score >= KNOWN_CONFIRM and k_start is not None \
                            and not any(abs(k_start - s) < COHERENT_SAME_FRAME_S for s in coh_starts) \
                            and not self._fd_covered(sched, k_start, coh_k1):
                        self.acct.known_confirmations += 1
                        self.acct.coherent_detections += 1
                        coh_starts.append(k_start)
                        for k1 in coh_k1s:
                            end = k_start + k1 + DETECT_DECODE_GUARD_S
                            add(max(end, elapsed), k_start - SPAN_LEAD_S, end, "first", first=True,
                                group=round(k_start, 4), rungs=coh_fit.get(k1))
                    # No clock advance: the check read no new audio and decoded nothing, so it must not delay this
                    # poll's timer (it did by a poll, three ceiling tests, 2026-11-22).
                    continue
                if kind == "eburst" and (last_hit is not None or held is not None
                                         or self._window_trace.get("heard")):
                    # The burst-end decode is for a window that heard nothing; one that heard a frame follows it.
                    continue
                if kind in ("efirst", "shape", "dack") and self._fd_late_frame_detected(sched, e):
                    # A late reply: the detector confirmed the frame, starting in the first half of the slot this
                    # expected span assumed, and the span would cut its tail. Its own decode (a "first" entry) reads it
                    # whole; this decode would fail at full price first (80 equalizer passes, ~2.5 s on an M2 Pro, and
                    # the resolution late by that much: wall-clock sim, 2026-11-22).
                    self.acct.expected_skips += 1
                    continue
                if kind == "first" and self._fd_first_outrun(buf, e):
                    # 2ad: the frame keys on past this candidate's end, so it is a longer rung's and this decode would
                    # fail at full price (on the CM5 2-2.5 s, the window resolved 4 s late and the reply deferred:
                    # `cm5_stacksim_2026-12-07.md`). The longer candidates of the group read it, and the shorter rungs.
                    self.acct.outrun_skips += 1
                    continue
                only = e.get("rungs")
                if kind == "efirst" and only is not None and (coh_starts or last_hit is not None
                                                               or self._window_trace.get("heard")):
                    # 4c's anchor-end pass is for a window whose detector found nothing and that has heard nothing.
                    continue
                if only is None and kind in ("efirst", "shape") and coh_starts:
                    only = self._rungs_given_detected_starts(e["lo"], e["hi"], coh_starts)
                units = self._final_budget_units() if kind in ("burst", "expected", "grow", "eburst") else None

                def _restore_if(r, e=e, last=last_hit) -> bool:
                    # The rule fixed now, from the loop's state, the three restores the loop made after the decode: a
                    # burst that stopped growing; nothing heard; a probe that heard a coherent frame without the handoff
                    # and does not resolve the window (the whole burst is decoded later from clean combiners).
                    k = e["kind"]
                    got_ = [f for f in r[0] if f is not None]
                    if k == "grow" and len(got_) <= e["n_prev"] and last is not None:
                        return True
                    if not got_:
                        return True
                    resolves = (r[4] or all(isinstance(f, DetectedAckRx) for f in got_)
                                or (k in ("burst", "expected", "grow", "eburst") and k != "grow"))
                    return k in ("efirst", "first", "shape", "dack") and not resolves
                job = _await(SpanDecodeJob(
                    decode=lambda b=buf, e=e, hi=min(e["hi"], cursor / fs), only=only: self._span_decode(
                        b, e["lo"], hi, robust_only=e["robust_only"], first_slot_only=e["first"], only_rungs=only,
                        dack_mode=e.get("dack_mode")),
                    snapshot=self.link.chase_snapshot, restore=self.link.chase_restore, restore_if=_restore_if,
                    budgeted=True, budget_units=units, on_budget=self._note_final_budget,
                    timing=lambda: getattr(self, "_last_decode_timing", None)))
                res = job.res
                timing = self._resolution_timing(job.started_mono, 0, 0.0, decode_timing=job.timing)
                if kind in ("expected", "efirst", "shape", "dack", "eburst"):
                    self.acct.expected_decodes += 1
                    self.acct.scheduled_probes += 1
                got = [f for f in res[0] if f is not None]
                if got and all(isinstance(f, DetectedAckRx) for f in got):
                    # The check needs the band just after the code: wait for it (about 0.1 s past the code's end).
                    need = self._dack_check_needs_s(e["lo"])
                    while need is not None and cursor / fs < need and cap.elapsed_s() < listen_s:
                        self._advance(cap, poll_s)
                        _pump()
                if got and all(isinstance(f, DetectedAckRx) for f in got) and (
                        self._dack_too_late(e["lo"], reply_at_s) or self._dack_inside_a_keydown(buf, e["lo"], cursor / fs)
                        or self._dack_on_a_located_frame(e["lo"])):
                    # A detected ACK is a lone 0.5-3 s key-down; a code the despreader reads inside a longer one is the
                    # peer's frame (defect 2026-11-26: the armed despreader answers most coherent DATA bursts, and the
                    # window resolved 1.3 s into a 1.99 s KEEPALIVE and keyed DATA into it, `sim`). Not heard: carry on.
                    self.acct.false_dack_drops += 1
                    self._window_trace.setdefault("false_dack", []).append([kind, round(e["at"], 3)])
                    self._advance(cap, poll_s)
                    continue
                if kind == "grow" and len(got) <= e["n_prev"] and last_hit is not None:
                    # An unannounced burst that stopped growing: the silence may be a fade, so the ceiling decides
                    # (audit 4.2). The job restored the combiners already.
                    self._advance(cap, poll_s)
                    continue
                if not got:                                # the job restored the combiners already
                    self.acct.failed_span_decodes += 1
                    self._window_trace.setdefault("missed", []).append([kind, round(e["at"], 3)])
                    self._advance(cap, poll_s)
                    continue
                self._window_trace.setdefault("heard", []).append([kind, round(e["at"], 3), round(elapsed, 3)])
                if e["group"] is not None:          # the frame is found: its other candidate ends are not needed
                    sched[:] = [x for x in sched if x["group"] != e["group"]]
                if kind == "efirst" and e.get("rungs") is not None:
                    # 4c: the anchor-end pass heard the reply's first frame on the anchor; a reply is one burst on one
                    # rung, so the commanded rung's expected decode would only re-read it (0.40-0.51 s of CPU).
                    sched[:] = [x for x in sched if x["kind"] != "efirst"]
                if kind == "first":
                    # The window's expected coherent first frame is this reply (one reply a window): its later decode,
                    # timed from the declared bound, would read the same frame again at full price. Unless a whole frame
                    # of the commanded rung fits between the expected span's opening and this frame's start (step 10b's
                    # rule): then the detector's first confirmation may be a later frame of a burst whose first it
                    # missed, and a coherent burst can be followed only from its first frame (a span from inside the
                    # burst acquires no preamble). Defect 2026-11-24: with the expected decode dropped here, a stalled
                    # read's burst confirmed at frame 3 heard 1 of 4; the every-shape decodes had hidden it.
                    start = self._decoded_on_air_elapsed(res)
                    k1 = self._coherent_own_k1().get(getattr(self.link, "rx_rung", None))
                    sched[:] = [x for x in sched if x["kind"] != "efirst"
                                or (start is not None and k1 is not None and float(start) - float(x["lo"]) >= k1 - 1e-6)]
                last_hit = res
                final = kind in ("burst", "expected", "grow", "eburst")
                if res[4] or all(isinstance(f, DetectedAckRx) for f in got) or (final and kind != "grow"):
                    reason = "end_of_turn" if res[4] else ("announced_end" if kind == "burst" else "detected")
                    if reason == "announced_end":
                        self.acct.announced_end_resolutions += 1
                    out = None if self._train_incomplete(res) else self._fd_hit(res, reason, elapsed, timing)
                    if out is not None:
                        return out
                    held = self._fd_hold(res, reason, timing, e["lo"])
                    self._advance(cap, poll_s)
                    continue
                # A coherent frame without the handoff: decode the whole burst once at its announced end, or, with
                # nothing announced, one frame later for as long as the decode keeps growing.
                # (a probe: the job restored the combiners already)
                start = self._decoded_on_air_elapsed(res)
                b_lo = (start if start is not None else e["lo"]) - SPAN_LEAD_S
                end = self._announced_burst_end_elapsed(res)
                if end is not None:
                    end = self._fd_off_air(res)
                # Expectations the heard burst makes moot: a speculative span finds the earliest whole frame in it, so one
                # that opens inside the burst, or with no room for a whole frame before it, can only re-read the burst's
                # first frame. Every speculative span opens at the window's opening since 2026-11-22, so `b_lo <= lo`
                # alone stopped matching, and each later reply-shape decode re-read the heard frame at full price
                # (stack-sim 2026-11-23: 394 such decodes in 144 of 826 windows with a hit; replayed on nine of them,
                # 29 of 29 re-reads). With room for a frame before the heard one they stay: behind real time the
                # detector can confirm a burst's frame 2 first, and the expected span then finds its frame 1.
                room = b_lo + SPAN_LEAD_S        # the heard frame's own start
                sched[:] = [x for x in sched if not (x["holds"] is False and (
                    b_lo <= x["lo"] or (x["kind"] in SPECULATIVE_KINDS and room - x["lo"] < min(coh_k1s or [0.0]))))]
                if end is not None:
                    rl_d = getattr(self.link, "last_decode_link", None)
                    at_b = end - (self._coh_tail_s(rl_d) if rl_d is not None else 0.0) + DETECT_DECODE_GUARD_S
                    add(at_b, b_lo, at_b, "burst")
                else:
                    # Unannounced: grow a frame at a time.
                    n_to = len(got)
                    nxt_end = self._fd_next_frame_end(res, start, n_to, e["hi"], coh_k1)
                    rl_d = getattr(self.link, "last_decode_link", None)
                    at_g = nxt_end - (self._coh_tail_s(rl_d) if rl_d is not None else 0.0) + DETECT_DECODE_GUARD_S
                    add(at_g, b_lo, at_g, "grow", n_prev=len(got), holds=False)
                self._advance(cap, poll_s)
                continue

            # ---- the timer: only with no detected frame on the air -------------------------------- #
            if overflowed:              # every decode due within the arena has run, and nothing more will arrive
                return self._fd_resolve(last_hit, "overflow", elapsed)
            on_air = (any(x["holds"] and x["lo"] <= elapsed for x in sched)
                      or any(start <= elapsed for ents in crawl_sched.values() for _a, _c, start, _p in ents))
            # A silent ceiling in a session is followed by a recovery key-down, and a frame that began before the ceiling
            # is not detectable until its preamble is in (rule 5's lesson, audit 5.8): there the timer runs one longest
            # preamble of the plan (robust preambles run seconds; a coherent one needs a sub-window) past the ceiling.
            look = 0.0 if (getattr(self.sess, "is_idle", False) or last_hit is not None
                           or getattr(self.sess, "state", None) in (TurnState.LINGER, TurnState.DONE)) \
                else max(self.subwindow_s, float(self._window_preamble_max_s or 0.0)) + ANNOUNCED_TAIL_GUARD_S
            if look > 0.0 and elapsed >= listen_s and not look_counted:
                look_counted = True
                self.acct.keydown_defers += 1     # rule 5's counter: a silent in-session ceiling looked past itself
            if (self.idle_abort is not None and getattr(self.sess, "is_idle", False) and last_hit is None
                    and not on_air and self._decodes.pending_decodes() == 0 and self.idle_abort()):
                self._window_searched_to_s = max(0.0, elapsed - self.subwindow_s)
                return self._fd_resolve(None, "ceiling", elapsed)
            if elapsed >= listen_s + look and not on_air:
                if not ceiling_extended and self.ceiling_extension is not None:
                    ceiling_extended = True
                    extra = float(self.ceiling_extension(buf, fs) or 0.0)
                    if extra > 0.0:
                        listen_s += extra
                        self._advance(cap, poll_s)
                        continue
                self._window_searched_to_s = max(0.0, elapsed - self.subwindow_s)
                return self._fd_resolve(last_hit, "ceiling", elapsed)
            self._advance(cap, poll_s)

        raise RuntimeError(
            f"streaming poll budget exhausted before the listen ceiling: elapsed {elapsed:.3f}s of a "
            f"{listen_s:.3f}s ceiling after {max_polls} polls of {poll_s:.3f}s. The capture clock is not advancing; "
            f"see StreamingReceiver.receive_window's pacing contract.")

    def _coherent_k1s(self) -> list[float]:
        """The distinct one-frame key-downs of the coherent rungs in this window's decode plan, shortest first: the
        candidate ends a detected coherent frame is decoded at (a CONNECT on the anchor ends first)."""
        try:
            plan = self.link.rx_pass_plan(expect_control=self.sess.expects_control)
        except (AttributeError, IndexError, KeyError):
            return []
        ks = {round(self._coh_from_start_s(self.link.link(r), 1) - self._coh_tail_s(self.link.link(r)), 4) for r in plan
              if not getattr(self.link.link(r), "is_robust", False) and hasattr(self.link.link(r), "keydown_airtime_s")}
        return sorted(ks)

    def _coherent_own_k1(self) -> dict[int, float]:
        """``rung -> its one coherent frame's length from the preamble start to the decodable end`` for the plan's
        coherent rungs (the lengths :meth:`_coherent_k1s` lists)."""
        try:
            plan = self.link.rx_pass_plan(expect_control=self.sess.expects_control)
        except (AttributeError, IndexError, KeyError):
            return {}
        own = {}
        for r in plan:
            rl = self.link.link(r)
            if getattr(rl, "is_robust", False) or not hasattr(rl, "keydown_airtime_s"):
                continue
            own[r] = round(self._coh_from_start_s(rl, 1) - self._coh_tail_s(rl), 4)
        return own

    def _rungs_given_detected_starts(self, lo: float, hi: float, starts: list[float]) -> frozenset | None:
        """The plan's rungs an expected decode over ``[lo, hi]`` keeps once coherent frame starts were detected in it, or
        None (every pass) when none was.

        A coherent rung stays if a frame of it starting at a detected start could have ended by ``hi``, or if a whole
        frame of it fits between ``lo`` and the earliest detected start (an undetected earlier frame: the fallback the
        expected decode exists for, and the on-time burst whose first frame the detector missed). Any other coherent
        pass acquires the in-progress frame's preamble and fails a full turbo decode on its cut span: stack-sim
        2026-11-23 (step 10, mpg10 s2) four such failures before a rung-13 reply's own decode, heard 2.5 s after its
        end. Robust rungs are kept (their frames are the crawl detector's and these spans never cut them by design)."""
        inside = [float(s) for s in starts if lo - 1e-9 <= float(s) <= hi + 1e-9]
        if not inside:
            return None
        s0 = min(inside)
        own = self._coherent_own_k1()
        try:
            plan = self.link.rx_pass_plan(expect_control=self.sess.expects_control)
        except (AttributeError, IndexError, KeyError):
            return None
        keep = [r for r in plan if r not in own or any(s + own[r] <= hi + 1e-6 for s in inside)
                or own[r] <= s0 - lo + 1e-6]
        return None if len(keep) == len(plan) else frozenset(keep)

    def _coherent_fitting_rungs(self, k1s: list[float]) -> dict[float, frozenset]:
        """``candidate length -> the plan's coherent rungs whose one frame fits in it``, for each candidate of
        :meth:`_coherent_k1s`: a candidate's span holds a frame of its own length or shorter, so a longer rung's pass
        there is a full coherent decode that cannot succeed (stack-sim 2026-11-23, mpg10 s2: a rung-13 reply resolved
        1.8 s late behind such passes at shorter candidates). The shorter rungs keep their second chance in the longer
        span; robust rungs are the crawl detector's."""
        own = self._coherent_own_k1()
        return {k: frozenset(r for r, kr in own.items() if kr <= k + 1e-6) for k in k1s}

    @staticmethod
    def _coh_tail_s(rl) -> float:
        """A coherent key-down's tail silence (``RungLink.TAIL_SILENCE_S``): the frame is decodable this much before
        the key-down ends."""
        return float(getattr(rl, "TAIL_SILENCE_S", 0.0) or 0.0)

    @staticmethod
    def _coh_from_start_s(rl, n: int) -> float:
        """Seconds from a coherent burst's preamble start to the end of its key-down (tail silence included): the
        key-down less its lead silence (``RungLink.LEAD_SILENCE_S``, 0.3 s), which precedes the preamble."""
        return float(rl.keydown_airtime_s(int(n))) - float(getattr(rl, "LEAD_SILENCE_S", 0.0) or 0.0)

    def _fd_off_air(self, decoded) -> float | None:
        """Where the decoded burst's key-down ends on the window's clock: a robust frame's own length
        (:meth:`_decoded_burst_end_elapsed`), a coherent burst's announced length (or, unannounced, its decoded
        frames) from the acquired start. ``None`` without frames or timing."""
        heard = decoded[0] or []
        got = [i for i, f in enumerate(heard) if f is not None]
        if not got:
            return None
        rl = getattr(self.link, "last_decode_link", None)
        if rl is not None and getattr(rl, "is_robust", False):
            return self._decoded_burst_end_elapsed(decoded)
        start = self._decoded_on_air_elapsed(decoded)
        if rl is None or start is None or not hasattr(rl, "keydown_airtime_s"):
            return None
        b = max(int(getattr(heard[i], "burst_len", 0) or 0) for i in got)
        n = b if b > 0 else max(got) + 1
        return float(start) - self._coh_acq_preamble_s(rl) + self._coh_from_start_s(rl, n)

    @staticmethod
    def _coh_acq_preamble_s(rl) -> float:
        """The coherent acquisition preamble's length, s: the acquired start the link reports (``last_reply_at_s``) is the
        turbo stream's symbol 0, which follows it; the key-down's preamble begins this much earlier."""
        ota = getattr(rl, "ota", None)
        try:
            return float(ota.preamble_symbols) * float(ota.pm.sps) / float(ota.pm.audio_fs)
        except (AttributeError, TypeError, ValueError):
            return 0.0

    def _fd_next_frame_end(self, decoded, start: float | None, n_got: int, hi_s: float, k1: float) -> float:
        """Where an unannounced coherent burst's next frame would end: the decoding rung's (n+1)-frame key-down from the
        acquired start, else one frame's worth past the span."""
        rl = getattr(self.link, "last_decode_link", None)
        if start is not None and rl is not None and hasattr(rl, "keydown_airtime_s"):
            return float(start) - self._coh_acq_preamble_s(rl) + self._coh_from_start_s(rl, int(n_got) + 1)
        return float(hi_s) + float(k1)

    @staticmethod
    def _fd_late_frame_detected(sched: list, e: dict) -> bool:
        """Is the frame an expected span ``e`` was decoding for already detected, starting late enough that ``e`` would
        cut it? True when a confirmed coherent start with its own pending first-frame decode (so ``e`` did not cover
        it whole) lies in the first half of the frame slot ``e`` assumed, where no earlier frame of the same burst can
        lie whole inside ``e`` (a burst's later frame starts a frame length in; a detector that missed frame 1 and
        caught frame 2 must not drop frame 1's expected decode)."""
        slot0 = float(e["t0"]) if e.get("t0") is not None else e["lo"] + EXPECTED_LEAD_S
        half = slot0 + 0.5 * max(0.0, e["hi"] - slot0)
        return any(x["kind"] == "first" and x["group"] is not None and e["lo"] <= float(x["group"]) <= half
                   for x in sched)

    def _fd_first_outrun(self, buf: np.ndarray, e: dict) -> bool:
        """Should a detected frame's first-frame decode ``e`` at a shorter candidate's end be skipped (2ad)? True when
        the commanded rung (``link.rx_rung``) is coherent, not among ``e``'s rungs and longer than the candidate, and
        :meth:`_band_outruns` finds the frame still keying past the candidate's end.

        The commanded rung is what a DATA burst comes on; a control frame on the anchor is one frame, so it stops at its
        end and is decoded there as before (4c). A burst of the candidate's own rungs keys on past frame 1 too, but its
        rung is the commanded one or the decode is kept. The receiver already trusts ``rx_rung`` to time its expected
        decode and to keep an expected decode after a detection (step 10b)."""
        rungs, group = e.get("rungs"), e.get("group")
        if rungs is None or group is None:
            return False
        rx = getattr(self.link, "rx_rung", None)
        if rx is None or rx in rungs:
            return False
        own = self._coherent_own_k1().get(rx)
        t0 = float(group)
        k = float(e["hi"]) - DETECT_DECODE_GUARD_S - t0
        if own is None or own <= k + COHERENT_SAME_FRAME_S:
            return False
        verdict = self._band_outruns(buf, t0, t0 + k)
        self._window_trace.setdefault("outrun", []).append([round(t0, 3), round(k, 3), verdict])
        return bool(verdict)

    def _band_outruns(self, buf: np.ndarray, t0: float, t_end: float) -> bool | None:
        """Is the frame whose preamble starts at ``t0`` still on the air just past ``t_end``? In the waveform's band
        (the carrier tracker's filter): the floor in the peer's lead silence before the preamble, the frame's own
        power, and the look after ``t_end``. True when the look holds ``OUTRUN_HOLD_FRAC`` of the frame's power above
        the floor; ``None`` (undecided, so no skip) when any span is missing, the floor holds dead input, or the frame
        stands less than ``OUTRUN_MIN_SNR`` above the floor. Like ARDOP's busy detector, presence is energy in band."""
        fs = float(self.fs)
        have = buf.size / fs
        f_lo, f_hi = t0 - OUTRUN_FLOOR_S[0], t0 - OUTRUN_FLOOR_S[1]
        s_lo, s_hi = max(t0 + OUTRUN_FRAME_S[0], t_end - OUTRUN_FRAME_TAIL_S), t_end - OUTRUN_FRAME_S[1]
        a_lo, a_hi = t_end + OUTRUN_LOOK_OFFSET_S, min(have, t_end + OUTRUN_LOOK_OFFSET_S + OUTRUN_LOOK_MAX_S)
        start = f_lo - _TRACKER_PAD_S
        if start < 0.0 or s_hi - s_lo < 0.2 or a_hi - a_lo < OUTRUN_LOOK_MIN_S:
            return None
        i0 = int(start * fs)
        if _has_dead_run(buf[int(f_lo * fs):int(f_hi * fs)]):
            return None
        y = sosfilt(_tracker_sos(fs), buf[i0:int(a_hi * fs)])

        def pw(lo: float, hi: float) -> float:
            seg = y[int(lo * fs) - i0:int(hi * fs) - i0]
            return float(np.mean(seg * seg)) if seg.size else 0.0

        floor, frame, look = pw(f_lo, f_hi), pw(s_lo, s_hi), pw(a_lo, a_hi)
        sig = frame - floor
        if floor <= 0.0 or sig < OUTRUN_MIN_SNR * floor:
            return None
        return look - floor >= OUTRUN_HOLD_FRAC * sig

    def _fd_covered(self, sched: list, t0: float, k1: float) -> bool:
        """A detected coherent start that an already-scheduled span decode accounts for: a first-frame decode that will
        hold its first frame whole, or a burst being followed ("burst", "grow") whose span the start lies in.

        Every frame of a burst opens with its own PN preamble, so the confirmation finds the later frames of a burst
        too. Inside a burst the loop follows, such a start is that burst's next frame, which the burst's own decode
        re-reads from the burst's start; decoded as a first frame of its own it hears that frame alone, and a handoff
        on it would resolve the window without the frames before it (`test_mid_burst_deep_fade_does_not_truncate_the
        _burst`, after the confirmation's search was widened, 2026-11-22). So for a followed burst the start need only
        fall inside the span, not leave a whole candidate frame before its end.

        A first-frame decode covers the start only if it runs no later than the start's own decode would
        (``COVER_LATE_S``): an expected decode timed from the declared turnaround may run seconds after the frame ends."""
        own_at = t0 + k1 + DETECT_DECODE_GUARD_S
        for x in sched:
            if x["kind"] in ("efirst", "first") and x["lo"] <= t0 and t0 + k1 <= x["hi"] + 1e-9:
                if x["at"] <= own_at + COVER_LATE_S + 1e-9:
                    self.acct.coverage_skips += 1
                    return True
                self.acct.coverage_late += 1
            if x["kind"] in ("burst", "grow") and x["lo"] <= t0 <= x["hi"] + 1e-9:
                return True
        return False

    def _reply_start_estimate(self, lookback_s: float = 0.0) -> float | None:
        """When an in-session reply starts, on this window's clock: the ``REPLY_START_QUANTILE`` of the starts of the last
        ``REPLY_START_HISTORY`` replies decoded in session plus ``REPLY_START_GUARD_S``; ``None`` until ``REPLY_START_MIN``
        exist. Kept on the link, as the detector's noise reference is (a station's stream is continuous, a window is
        not); stored relative to the window's opening and returned on the capture's clock."""
        hist = list(getattr(self.link, "_fd_reply_starts", None) or [])
        if len(hist) < REPLY_START_MIN:
            return None
        return float(np.quantile(hist, REPLY_START_QUANTILE)) + REPLY_START_GUARD_S + float(lookback_s or 0.0)

    def _record_reply_start(self, start_elapsed: float | None, reply_at_s: float, lookback_s: float = 0.0) -> None:
        """Keep a decoded in-session reply's start (the lookback removed). One before the window's opening or more
        than ``2 * EXPECTED_LEAD_S`` past the bound is a burst caught from the lookback or a recovery, not a turnaround."""
        if start_elapsed is None or not np.isfinite(start_elapsed):
            return
        s = float(start_elapsed) - float(lookback_s or 0.0)
        if s < 0.0 or s > float(reply_at_s) + 2.0 * EXPECTED_LEAD_S:
            return
        hist = (list(getattr(self.link, "_fd_reply_starts", None) or []) + [s])[-REPLY_START_HISTORY:]
        try:
            self.link._fd_reply_starts = hist
            # Frame v9 (owner 2026-11-28, "measure, don't declare"): the peer's turnaround as this receiver measured it
            # on the peer's replies, the same statistic its detected-ACK spans use; the session adopts it
            # (`arq.link.absorb_window`), replacing the declared CONNECT byte (A5). PACTOR's master measures the
            # slave's response time; VARA's timing is automatic.
            if len(hist) >= REPLY_START_MIN:
                self.link.measured_turnaround_s = float(np.quantile(hist, REPLY_START_QUANTILE)) + REPLY_START_GUARD_S
        except AttributeError:
            return
        self.acct.reply_start_samples += 1

    def _missed_frame_answers(self, ident, det_start, crawl_sched: dict, sched: list, last_hit, held,
                              reply_at_s) -> bool:
        """A missed robust detection resolves its window (D4): the detection has no end left to decode, it started
        where the peer's burst starts (within :data:`MISSED_FRAME_START_TOL_S` of the expected reply start), the window
        is an in-session one expecting the peer's turn, and nothing else is on the air or held."""
        if ident in crawl_sched or crawl_sched or det_start is None or last_hit is not None or held is not None:
            return False
        if getattr(self.sess, "is_idle", False) or getattr(self.sess, "state", None) in (TurnState.LINGER,
                                                                                          TurnState.DONE):
            return False
        if any(x.get("holds") for x in sched):
            return False
        expect = float(reply_at_s) if reply_at_s is not None else 0.0
        return float(det_start) <= expect + MISSED_FRAME_START_TOL_S

    def _is_commanded(self, cand) -> bool:
        """``cand`` is the commanded rung's own data geometry (not a control frame, not a D3 fallback)."""
        try:
            return getattr(cand, "link", None) is self.link.link(self.link.rx_rung) and self._fallback_rung(cand) is None
        except (AttributeError, IndexError, KeyError):
            return False

    @staticmethod
    def _fallback_rung(cand) -> int | None:
        """The rung of a D3 fallback candidate (`_schedule_fallback`), else ``None``."""
        label = str(getattr(cand, "label", "") or "")
        return int(label.split(":", 1)[1]) if label.startswith("fallback:") else None

    def _schedule_fallback(self, crawl_sched: dict, ident, det_start: float, det_plen, max_span_s: float) -> None:
        """D3 (BACKLOG 2u, owner GO 2026-11-29): the commanded frame missed on a located preamble, so decode the same
        preamble's frame on every other robust data rung of the ladder that keys that preamble length, each at its own
        end. The sender walks its fade fallback on its own silence, which the receiver cannot count (s333: the receiver
        commanded rung 7 and listened on 7, 3 and 5 while the silent sender keyed rung 14 into 146 s windows, two
        frames at -10.7 dB@4k lost); `AdaptiveLink.fade_listen_rungs` armed two silent windows later. In-session DATA
        windows only, once a detection."""
        from modem.crawl_burst_detector import candidate_from_link  # noqa: PLC0415
        s = self.sess
        if (ident in self._fallback_scheduled or getattr(s, "is_idle", False) or getattr(s, "expects_control", False)
                or getattr(s, "state", None) in (TurnState.LINGER, TurnState.DONE)):
            return
        self._fallback_scheduled.add(ident)
        try:
            ladder = [int(r) for r in self.link._robust_ladder() if int(r) != int(self.link.rx_rung)]
        except (AttributeError, IndexError, KeyError):
            return
        for r in ladder:
            try:
                rl = self.link.link(r)
            except (IndexError, KeyError):
                continue
            c = candidate_from_link(rl, label=f"fallback:{r}")
            if det_plen is not None and len(c.pattern) != int(det_plen):
                continue
            at = min(det_start + float(c.on_air_s) + ANNOUNCED_TAIL_GUARD_S, max_span_s - 2.0 * self.poll_s)
            crawl_sched.setdefault(ident, []).append((at, c, det_start, det_plen))
            self.acct.fallback_decodes += 1

    def _presence_z(self, buf: np.ndarray, lo_s: float, hi_s: float, cand) -> float | None:
        """D4's evidence that the missed commanded frame was on the air: its payload presence z over ``[lo_s, hi_s]``
        (:meth:`modem.split_baud.SplitBaudLink.payload_presence`), or ``None`` where the early answer cannot apply.

        Only a rung that keys one block a turn (`arq.turn_layer.n_max` 1: rungs 4, 5, 6, 9 and 14): a train's later
        blocks have later ends."""
        from .phy import resample_rational  # noqa: PLC0415
        from .turn_layer import n_max  # noqa: PLC0415
        rl = getattr(cand, "link", None)
        rung = getattr(rl, "rate_idx", None)
        ota = getattr(rl, "ota", None)
        if rung is None or ota is None or not hasattr(ota, "payload_presence"):
            return None
        try:
            if n_max(int(rung), False, rl) != 1:
                return None
        except (TypeError, ValueError, KeyError, IndexError, AttributeError):
            return None
        lo = max(0, int(round(lo_s * self.fs)))
        hi = max(lo, min(int(buf.size), int(round(hi_s * self.fs))))
        span = buf[lo:hi]
        if abs(float(rl.fs) - float(self.fs)) > 1e-6:
            span = resample_rational(span, float(self.fs), float(rl.fs))
        z = float(ota.payload_presence(span))
        self._window_trace.setdefault("presence", []).append([round(lo_s, 3), round(hi_s, 3), int(rung), round(z, 1)])
        return z

    def _fd_resolve_guard_s(self) -> float:
        """After the decoded burst's key-down end, how long before the window resolves: coherent ``RESOLVE_GUARD_S``,
        robust ``ANNOUNCED_TAIL_GUARD_S``."""
        rl = getattr(self.link, "last_decode_link", None)
        return ANNOUNCED_TAIL_GUARD_S if (rl is None or getattr(rl, "is_robust", False)) else RESOLVE_GUARD_S

    def _fd_hit(self, decoded, reason: str, elapsed: float, timing: dict | None):
        """Resolve on ``decoded`` now if its burst is already off the air, else ``None`` (the caller holds)."""
        end = self._fd_off_air(decoded)
        if end is None or elapsed >= end + self._fd_resolve_guard_s() - 1e-9:
            return self._fd_resolve(decoded, reason, elapsed, timing=timing)
        return None

    def _fd_hold(self, decoded, reason: str, timing: dict | None, lo_s: float) -> dict:
        """Hold a resolution until the decoded burst is off the air (audit 4.5: never key into the peer)."""
        end = self._fd_off_air(decoded)
        end = float(end) if end is not None else 0.0
        return dict(decoded=decoded, reason=reason, until=end + self._fd_resolve_guard_s(), end=end, timing=timing,
                    lo=float(lo_s))

    def _fd_resolve(self, decoded, reason: str, elapsed: float, timing: dict | None = None) -> _PollOutcome:
        """The window's outcome: ``decoded`` when a span decode heard frames, else an empty result (nothing decoded,
        nothing stale left on the link's per-window fields)."""
        if decoded is None:
            for name, val in (("last_reply_at_s", None), ("last_decode_rung", None), ("last_decode_link", None),
                              ("last_decode_passes", 0), ("last_decode_slots", ())):
                try:
                    setattr(self.link, name, val)
                except AttributeError:
                    pass
            decoded = ([], float("nan"), np.zeros(0), OnsetEstimate(sample=None, cfar=0.0, confident=False),
                       False, None)
        out = self._resolved(decoded, reason, elapsed, None, timing=timing)
        if self._window_searched_to_s is None:
            self._window_searched_to_s = (out.decoded_end_elapsed if out.decoded_end_elapsed is not None
                                          else max(0.0, elapsed - self.subwindow_s))
        out.searched_to_elapsed = float(self._window_searched_to_s)
        return out

    def _final_budget_units(self) -> float | None:
        """The symbol-iterations a decode that resolves the window may spend, or ``None`` for no bound (switch off, or no
        ``t_symiter`` measured): `BUDGET_REPLY_MARGIN` of the reply slot (the session's turnaround + listen guard, the
        time the peer allows before its ceiling) at ``t_symiter``, at least one full frame (SP-3 §6, `_budget_units`)."""
        t = _T_SYMITER_MEASURED.get("s")
        if not self.final_decode_budget or not t:
            return None
        cfg = getattr(self.sess, "cfg", None)
        slot = float(getattr(self.sess, "turnaround_s", 0.0) or 0.0) + float(getattr(cfg, "listen_guard_s", 0.0) or 0.0)
        return max(BUDGET_REPLY_MARGIN * slot / t, self._one_frame_units())

    def _one_frame_units(self) -> float:
        """A full turbo decode of one frame of the largest coherent rung in the plan: the floor under a final decode's
        budget, so a single frame always decodes in full (SP-3)."""
        best = 0.0
        try:
            plan = self.link.rx_pass_plan(bool(getattr(self.sess, "expects_control", False)))
        except (AttributeError, IndexError, KeyError):
            return best
        for rung in plan:
            turbo = getattr(getattr(self.link.link(rung), "ota", None), "turbo", None)
            n = getattr(getattr(turbo, "cfg", None), "n_turbo", None)
            fsym = getattr(turbo, "frame_symbols", None)
            if n and fsym is not None:
                try:
                    best = max(best, float(n) * float(fsym()))
                except Exception:      # a rung whose frame size needs arguments prices nothing here
                    pass
        return best

    def _note_final_budget(self, b) -> None:
        """What the final-decode budget allowed, spent and refused, on the decode's timing (``budget_`` keys, which the
        station's ``turn_timing`` record carries)."""
        d = getattr(self, "_last_decode_timing", None)
        if d is None:
            return
        d["budget_final_units"] = round(float(b.units))
        d["budget_final_spent"] = round(float(b.spent))
        d["budget_final_refused"] = int(b.refused > 0)
        d["budget_t_symiter_s"] = float(f"{_T_SYMITER_MEASURED.get('s', 0.0):.4g}")

    def _span_decode(self, buf: np.ndarray, lo_s: float, hi_s: float, *, robust_only: bool = False,
                     first_slot_only: bool = False, only_rungs=None, also_rungs=None, dack_mode: str | None = None):
        """Decode ``buf[lo_s:hi_s]`` alone: one ``AdaptiveLink.receive`` over a frame's span, charged to the ledger.

        Returns the ``_decode_span`` tuple ``(heard, meas, span, onset, peer_done, used)`` with ``onset.span_start``
        at ``lo_s``, so every on-air estimator (``_decoded_on_air_elapsed``, ``_announced_burst_end_elapsed``,
        ``_decoded_burst_end_elapsed``) reads instants on the window's clock."""
        import time as _time  # noqa: PLC0415

        lo = max(0, int(round(lo_s * self.fs)))
        hi = max(lo, min(int(buf.size), int(round(hi_s * self.fs))))
        span = buf[lo:hi]
        onset = OnsetEstimate(sample=lo, cfar=0.0, confident=True, span_anchor="frame", span_start=lo)
        t1 = _time.perf_counter()
        c1 = _time.thread_time()
        slot_s = span.size / self.fs
        n_slots = self._decode_slots(span)
        slots_at = self.link.slots_for_span(slot_s)
        if first_slot_only:
            n_slots, slots_at = min(n_slots, 1), (lambda rung, f=slots_at: min(1, int(f(rung))))
        heard, meas, used = self.link.receive(
            span, n_slots, idle=self.sess.is_idle, expect_control=self.sess.expects_control, fs=self.fs,
            slots_at=slots_at, **({"robust_only": True} if robust_only else {}),
            **({"only_rungs": only_rungs} if only_rungs is not None else {}),
            **({"also_rungs": also_rungs} if also_rungs is not None else {}),
            **({"dack_only": True} if dack_mode == "only" else {"detect_ack": False} if dack_mode == "skip" else {}))
        t2 = _time.perf_counter()
        self.acct.span_decode_s += _time.thread_time() - c1
        self.acct.decode_calls += 1
        self.acct.span_decodes += 1
        gated = bool(self.link.last_acq[2]) if getattr(self.link, "last_acq", None) else False
        n_passes = 0 if gated else max(1, int(getattr(self.link, "last_decode_passes", 1) or 1))
        self.acct.rescue_passes += max(0, n_passes - 1)
        pass_slots = tuple(int(s) for s in getattr(self.link, "last_decode_slots", ()) or ())
        if len(pass_slots) != n_passes:
            pass_slots = (n_slots,) * n_passes
        self.acct.decode_frames += sum(pass_slots)
        peer_done = any(getattr(f, "end_of_turn", False) for f in heard if f is not None)
        self._last_decode_timing = {"localize_s": 0.0, "decode_s": round(t2 - t1, 4), "decode_passes": n_passes,
                                    "n_slots": n_slots, "pass_slots": list(pass_slots),
                                    "pass_costs": list(getattr(self.link, "last_pass_costs", []) or [])}
        return heard, meas, span, onset, peer_done, used

    def _pn_confirm(self, buf: np.ndarray, t0_s: float) -> tuple[float, float | None]:
        """``(rho, start_s)``: the normalized correlation of the acquired frame start against the known PN preamble, in
        [0, 1], and where that frame's key-down preamble starts on the window's clock (``None`` with no acquisition).

        Schmidl-Cox finds a repeated half-preamble, and a tone repeats too; the turbo stream's unique PN preamble
        does not repeat, so a tone scores what noise scores. Acquisition (:meth:`OTALink.acquire`) on a short span
        around the trigger, then ``|<pn, mf>| / (|pn| |mf|)`` at the acquired frame start. 0 when acquisition fails
        or the span cannot hold the preamble."""
        ota = self._ota()
        lo = max(0, int((t0_s - 0.2) * self.fs))
        hi = min(int(buf.size), int((t0_s + 1.2) * self.fs))
        if hi - lo < int(0.3 * self.fs):
            return 0.0, None
        try:
            mf, info = ota.acquire(buf[lo:hi])
        except ValueError:
            return 0.0, None
        sps = ota.pm.sps
        pn = ota.turbo._pn(ota.turbo.cfg.preamble_len, 0).astype(complex)
        f0 = int(info.frame_start)
        if f0 < 0:
            return 0.0, None
        # A bare acquisition fine-times on the PN over a window placed from its coarse estimate; near a rung's floor
        # the coarse estimate can land early and the true start falls outside it (stack-sim F_wgn0_s1, -1.25 dB@4k:
        # acquired 26.2 ms early, rho 0.273 there against 0.734 at the decoded start, noise 0.24-0.26). The span
        # decode survives that by timing on every known symbol; the confirmation searches the same PN over
        # +-PN_CONFIRM_SEARCH_S around the acquired start, so it sees what the decode will see.
        d = int(round(PN_CONFIRM_SEARCH_S * float(ota.pm.audio_fs)))
        top = int(mf.size) - 1 - sps * (pn.size - 1)
        taps = sps * np.arange(pn.size)
        pn_e = float(np.vdot(pn, pn).real)

        def rho_at(offs: np.ndarray) -> np.ndarray:
            x = mf[offs[:, None] + taps[None, :]]
            num = np.abs(x @ np.conj(pn))
            den = np.sqrt(np.sum(np.abs(x) ** 2, axis=1) * pn_e)
            return np.divide(num, den, out=np.zeros_like(num), where=den > 0)

        # A quarter-symbol grid, then every sample around its best: a quarter symbol off the peak keeps most of the
        # matched filter's correlation, and the grid costs a quarter of the dense search on every trigger.
        step = max(1, sps // 4)
        grid = np.arange(max(0, f0 - d), min(f0 + d, top) + 1, step)
        if grid.size == 0:
            return 0.0, None
        g = int(grid[int(np.argmax(rho_at(grid)))])
        fine = np.arange(max(0, g - step), min(g + step, top) + 1)
        r = rho_at(fine)
        k = int(np.argmax(r))
        rho, f0 = float(r[k]), int(fine[k])
        if PN_SHORT_RHO < 1.0 and self._plan_has_short_pn():
            # Rungs 0, 1, 11 and 15 open with a 60-symbol PN, the 120-symbol one's first half: against the full
            # template a clean frame of theirs reads 0.46-0.54 (2026-11-22), under the bar at any noise. The first half
            # is scored too, at its own bar (a shorter template's noise reads higher), mapped onto this one's scale.
            half = pn.size // 2
            x = mf[fine[:, None] + taps[None, :half]]
            num = np.abs(x @ np.conj(pn[:half]))
            den = np.sqrt(np.sum(np.abs(x) ** 2, axis=1) * float(np.vdot(pn[:half], pn[:half]).real))
            r2 = np.divide(num, den, out=np.zeros_like(num), where=den > 0)
            k2 = int(np.argmax(r2))
            self._last_rho_short = float(r2[k2])
            scaled = float(r2[k2]) * PN_CONFIRM_RHO / PN_SHORT_RHO
            if scaled > rho:
                rho, f0 = scaled, int(fine[k2])
        # frame_start is the turbo stream's symbol 0 (a matched-filter index at the audio rate); the key-down's
        # acquisition preamble precedes it.
        start = (lo + f0) / self.fs - float(ota.preamble_symbols) * sps / float(ota.pm.audio_fs)
        return rho, start

    def _plan_has_short_pn(self) -> bool:
        """Does any coherent rung of the session's ladder open with a shorter PN preamble than the anchor's?"""
        cached = getattr(self, "_short_pn_cache", None)
        if cached is None:
            n0 = int(self._ota().turbo.cfg.preamble_len)
            cached = False
            for r in getattr(self.link, "rungs", ()) or ():
                ota = getattr(self.link.link(r), "ota", None)
                turbo = getattr(ota, "turbo", None)
                if turbo is not None and int(turbo.cfg.preamble_len) < n0:
                    cached = True
                    break
            self._short_pn_cache = cached
        return cached

    def _known_score(self, buf: np.ndarray, start_s: float) -> tuple[float, float | None]:
        """``(score, start_s)``: the anchor frame's known symbols (preamble and pilot runs) against the audio from a
        key-down preamble start near ``start_s``, normalized like the PN rho within each run and averaged across runs
        (coherent within a run, where the channel holds; non-coherent across them, `OTALink._fine_timing_known`'s rule).
        Acquisition runs with the frame's layout, so its fine timing is the decoder's. 0 with no acquisition."""
        rl = self.link.link(self.link.anchor)
        meta = getattr(rl, "_meta", None)
        ota = rl.ota
        if meta is None or not hasattr(ota, "acquire"):
            return 0.0, None
        lo = max(0, int((start_s - 0.3) * self.fs))
        end = start_s + self._coh_from_start_s(rl, 1)
        if end * self.fs > buf.size:
            return 0.0, None                 # the frame is not all in yet (the check is scheduled at its end)
        hi = min(int(buf.size), int((end + 0.1) * self.fs))
        if hi - lo < int(0.5 * self.fs):
            return 0.0, None
        try:
            mf, info = ota.acquire(buf[lo:hi], meta=meta)
        except ValueError:
            return 0.0, None
        f0, sps = int(info.frame_start), int(ota.pm.sps)
        known = np.asarray(meta["known"], dtype=bool)
        kval = np.asarray(meta["kval"], dtype=complex)
        jk = np.where(known)[0]
        if f0 < 0 or jk.size == 0 or f0 + sps * int(jk[-1]) >= mf.size:
            return 0.0, None
        runs = np.split(jk, np.where(np.diff(jk) != 1)[0] + 1)
        x = mf[f0 + sps * jk]
        kv = kval[jk]
        scores, i = [], 0
        for r in runs:
            xr, kr = x[i:i + r.size], kv[i:i + r.size]
            i += r.size
            den = float(np.sqrt(np.vdot(xr, xr).real * np.vdot(kr, kr).real))
            if den > 0:
                scores.append(abs(np.vdot(kr, xr)) / den)
        if not scores:
            return 0.0, None
        start = (lo + f0) / self.fs - float(ota.preamble_symbols) * sps / float(ota.pm.audio_fs)
        return float(np.mean(scores)), start

    def _resolved(self, decoded, reason: str, elapsed: float,
                  carrier_drop: float | None = None, timing: dict | None = None) -> _PollOutcome:
        """Wrap a ``_decode_span`` tuple as the loop's resolution."""
        try:
            self.link.last_window_missed_frame = (reason == "missed_frame")   # Y1/Y2 research: heard, not silent
        except AttributeError:
            pass
        heard, meas, span, onset, peer_done, used = decoded
        return _PollOutcome(heard=heard, meas=meas, span=span, onset=onset,
                            peer_done=peer_done, reason=reason, elapsed=elapsed,
                            used=used, carrier_drop_elapsed=carrier_drop, timing=timing,
                            decoded_end_elapsed=(self._fd_off_air(decoded)
                                                 if self._fd_off_air(decoded) is not None
                                                 else self._decoded_off_air_elapsed(decoded)),
                            decoded_start_elapsed=self._decoded_on_air_elapsed(decoded))

    def _decoded_on_air_elapsed(self, decoded) -> float | None:
        """Capture-elapsed instant the decoded burst's first frame began (its preamble), or ``None``:
        the acquired frame start the off-air estimators count from. Never raises."""
        heard, _meas, _span, onset, _done, _used = decoded
        t0 = getattr(self.link, "last_reply_at_s", None)
        if not any(f is not None for f in (heard or [])) or t0 is None:
            return None
        try:
            return int(onset.span_start or 0) / self.fs + float(t0)
        except Exception:
            return None

    def _decoded_off_air_elapsed(self, decoded) -> float | None:
        """Capture-elapsed instant the decoded burst went off the air, from its frames, or ``None``.

        The two estimators the burst-end resolution already trusts: a coherent burst's announced count
        from the acquired frame start (:meth:`_announced_burst_end_elapsed`), a robust frame's own
        length (:meth:`_decoded_burst_end_elapsed`). Never raises: it is a measurement for H-overlap R,
        not part of the resolution."""
        heard = decoded[0] or []
        if not any(f is not None for f in heard):
            return None
        try:
            end = self._announced_burst_end_elapsed(decoded)
            return end if end is not None else self._decoded_burst_end_elapsed(decoded)
        except Exception:
            return None

    def _resolution_timing(self, t_resolve: float, spec_n: int, spec_s: float, *,
                           decode_timing: dict | None = None) -> dict:
        """The turnaround instrument's receive half, for the burst just resolved.

        ``resolve_mono`` is the monotonic instant the resolving decode began; ``localize_s`` /
        ``decode_s`` / ``decode_passes`` / ``n_slots`` are that decode's (from
        :meth:`_decode_span`); ``speculative_decodes`` / ``speculative_s`` count the earlier
        carrier-drop decodes in this window that found no handoff, work the reply also waited on."""
        d = dict((decode_timing if decode_timing is not None else getattr(self, "_last_decode_timing", None)) or {})
        d.update(resolve_mono=round(t_resolve, 4), speculative_decodes=int(spec_n),
                 speculative_s=round(spec_s, 4))
        return d

    # ---- stage 2: run the post-window state machine -------------------- #
    def _dispatch_burst(self, burst: CapturedBurst) -> BurstOutcome:
        """Run the station's post-window sequence on a captured burst.

        ``ingest`` -> ``on_peer_report`` -> ``rechunk`` -> ``advance``, then the OLLA feed —
        :func:`arq.link.absorb_window`, the one implementation ``station_v0_03`` calls too. This
        used to be ``on_burst`` -> ``on_peer_report`` -> ``rechunk``, the order the station left
        behind: ``on_burst`` builds the burst BEFORE the re-cut is recorded, so a cold-start first
        DATA burst was cut at the anchor block (the anchor-burst defect the station fixed), and
        the OLLA outer loop was never fed. The decode already ran inside the loop over the buffer
        as it stood at resolution — that is the span the state machine acts on.
        """
        n_heard = int(sum(f is not None for f in burst.heard))
        next_action = absorb_window(self.link, self.sess, burst.heard, burst.meas,
                                    getattr(self, "doppler", None), self.feed,
                                    burst_over=(burst.burst_end_reason == "announced_end"))
        return BurstOutcome(
            next_action=next_action, n_heard=n_heard, onset=burst.onset,
            burst_end_reason=burst.burst_end_reason,
            elapsed_at_stop_s=burst.elapsed_at_stop_s,
            detected_span=burst.span)

    def _reply_shape_plan(self, reply_at_s: float, robust_rx: bool) -> list[tuple[float, frozenset, str | None]]:
        """The reply-shape schedule: ``(capture time, rungs, dack_mode)`` per decode, sorted, for the detected-ACK shapes
        only (:meth:`AdaptiveLink.reply_shape_entries`' ``"dack"`` entries), each despread alone (``dack_mode="only"``):
        every shape's end from the expected reply start, the longest also from the latest start the detected-ACK search
        accepts. A frame of any other shape is found by the detectors and the expected-frame decodes, not by a
        speculative decode at a guessed end (B3 option A, the owner's choice 2026-11-24)."""
        try:
            entries = self.link.reply_shape_entries(expect_control=self.sess.expects_control, robust=robust_rx)
        except (AttributeError, IndexError, KeyError):
            return []
        dacks = [d for d, kind, _r in entries if kind == "dack"]
        if not dacks:
            return []
        g = ANNOUNCED_TAIL_GUARD_S
        longest = max(d for d, _k, _r in entries)
        search = getattr(getattr(self.link, "dack_phy", None), "window_s", None)
        ends = {round(float(reply_at_s) + d + g, 3) for d in dacks}
        if search is not None and longest in dacks:
            ends.add(round(max(float(reply_at_s), float(search)) + longest + g, 3))
        return [(e, frozenset(), "only") for e in sorted(ends)]

    def _commanded_keydown_s(self, rl0) -> float:
        """The longest key-down the peer's commanded rung ``rl0`` sends: the most frames its burst cap and the session's
        allow within the turn's key-down budget (`arq.turn.MAX_KEYDOWN_AIRTIME_S`), never fewer than one."""
        cap = int(getattr(self.sess.cfg, "max_burst_frames", 64) or 64)
        n = max(1, min(int(getattr(rl0, "max_burst_frames", 1) or 1), cap))
        while n > 1 and float(rl0.keydown_airtime_s(n)) > MAX_KEYDOWN_AIRTIME_S:
            n -= 1
        return float(rl0.keydown_airtime_s(n))

    def _decoded_burst_end_elapsed(self, decoded) -> float | None:
        """Capture-elapsed instant the burst a decode resolved will be OFF THE AIR, or ``None``.

        A decoded ``end_of_turn`` is the authority for "the handoff arrived"; it is not evidence
        that the frame's audio has finished. The split-baud family decodes from a partial frame
        with margin -- rung 18 bit-exact from 50 % of its 45.8 s frame, rung 7 from 70 % (AWGN,
        +8 and +15 dB@4k, 6/6 each, 2026-09-28) -- so a carrier-drop speculative decode inside a
        fade dip resolved the window while the peer was still keying, and the station replied into
        its transmission: measured a median 29.1 s early on rung 6 at +8 dB@4k, 14.6 s on rung 5,
        7.4 s on rung 7 (``passband-sim``, ``ccir_moderate`` + 8 Hz,
        ``crawl_receive_fidelity_2026-09-28.md`` 1a). A half-duplex station keying over the peer
        loses both bursts, which the turn protocol never intends (``TurnSession._recovery_listen``:
        the two ends must never key at once).

        For a ROBUST decode the frame's end is known exactly: one frame per key-down, the link that
        decoded it (:attr:`AdaptiveLink.last_decode_link` -- a control-sized link differs from the
        rung's DATA link) has its preamble and payload sample counts, and its acquisition put the
        preamble start at :attr:`AdaptiveLink.last_reply_at_s` seconds into the decoded span. The
        prior art does the same arithmetic instead of listening for silence: ARDOP, VARA, PACTOR
        and Mercury all know a frame's length from its type and reply after start + length
        (``docs/reference/prior_art_arq.md``). Coherent bursts are left as they were: their frame
        count is not known pre-decode and their handoff rides the LAST frame, which cannot decode
        before its own audio is in. ``None`` = no hold (a coherent decode, no timing, or the
        ``hold_to_burst_end=False`` A/B arm).
        """
        if not self.hold_to_burst_end:
            return None
        _heard, _meas, _span, onset, _done, _used = decoded
        rl = getattr(self.link, "last_decode_link", None)
        t0 = getattr(self.link, "last_reply_at_s", None)
        if rl is None or t0 is None or not getattr(rl, "is_robust", False):
            return None
        ota = rl.ota
        start_s = int(onset.span_start or 0) / self.fs + float(t0)     # preamble start
        on_air_s = ((int(ota.preamble_samples) + self._announced_blocks(decoded, rl) * int(ota.payload_samples))
                    / float(rl.fs) + float(ota.cfg.tail_silence_s))
        return start_s + on_air_s

    def _peer_burst_bound_s(self) -> float:
        """The longest burst the peer may key into this window, which sizes the capture arena: the session's
        ``max_burst_s``, or under the turn layer the longest full turn of the train rungs this in-session window decodes
        (`arq.turn_layer.plan_turn_s`)."""
        bound = float(self.sess.cfg.max_burst_s)
        from .turn_layer import plan_turn_s
        if not bool(getattr(self.sess, "is_idle", False)):
            bound = max(bound, plan_turn_s(self.link, bool(getattr(self.sess, "expects_control", False))))
        connect_s = getattr(self.link, "longest_connect_keydown_s", None)
        if connect_s is not None and getattr(self.link, "_unconfirmed_connect_scan", lambda: False)():
            # A responder whose CONNECT_ACK is unconfirmed may be hearing the initiator's next CONNECT tier (84 s on
            # rung 6). Sized for a shorter burst, the arena clamped the hold of a CONNECT decoded early from its first
            # 72 s, and the CONNECT_ACK keyed 12 s into its end (stack-sim 2026-11-10, -6 dB@4k: a 12.25 s collision).
            bound = max(bound, float(connect_s()))
        return bound

    @staticmethod
    def _announced_blocks(decoded, rl) -> int:
        """Blocks in the robust key-down a decode resolved: 1, or under the turn layer a train's announced Burst Len
        (`prd_turn_layer_2026-11-09.md` §3.5: D from any decoded block's Burst Len)."""
        if getattr(rl, "ROBUST_TRAIN_CAP", None) is None:      # not a rung link (a detected-ACK or test stand-in)
            return 1
        return max([1] + [int(getattr(f, "burst_len", 0) or 0) for f in decoded[0] if f is not None
                          and getattr(f, "burst_len", None)])

    def _train_incomplete(self, decoded) -> bool:
        """A held robust decode that announced more blocks than it decoded: a train whose later blocks were not yet on
        the air when it decoded, so the release must decode the whole span again."""
        rl = getattr(self.link, "last_decode_link", None)
        if getattr(rl, "ROBUST_TRAIN_CAP", None) is None:
            return False
        got = sum(1 for f in decoded[0] if f is not None)
        return got < self._announced_blocks(decoded, rl)

    def _narrowband_line(self, buf: np.ndarray) -> bool:
        """Is a strong in-band spectral line present (a co-channel carrier)? (part c2, v4)

        Up to one second of the newest audio (at least ``GAP_MIN_S``; v5 passes the window's
        reply gap), Hann-windowed periodogram over 300–2700 Hz: the strongest bin over the median
        bin. For noise alone the maximum of the in-band bins sits about 9 dB above the median; a CW
        carrier sits 30 dB or more above it. ``LINE_DB`` = 20 dB."""
        n = min(int(self.fs), int(np.asarray(buf).size))
        if n < int(GAP_MIN_S * self.fs):
            return False
        seg = np.asarray(buf[-n:], dtype=float) * np.hanning(n)
        p = np.abs(np.fft.rfft(seg)) ** 2
        f = np.fft.rfftfreq(n, 1.0 / self.fs)
        band = p[(f >= 300.0) & (f <= 2700.0)]
        if band.size == 0:
            return False
        med = float(np.median(band))
        return med > 0.0 and 10.0 * np.log10(float(band.max()) / med) >= LINE_DB

    def _announced_burst_end_elapsed(self, decoded) -> float | None:
        """Capture-elapsed end of a COHERENT burst from ANY of its decoded frames, or ``None``.

        :meth:`_announced_partial_end_elapsed` without the "tail not yet decoded" condition: the
        announced ``burst_len`` B and the acquisition's frame start fix the end of the whole burst
        however many of its frames are in hand (part c2). ``None`` for a robust decode, a decode
        with no frame, nothing announced, or no timing."""
        heard, _meas, _span, onset, _done, _used = decoded
        got = [i for i, f in enumerate(heard or []) if f is not None]
        if not got:
            return None
        b = max(int(getattr(heard[i], "burst_len", 0) or 0) for i in got)
        if b <= 0:
            return None
        rl = getattr(self.link, "last_decode_link", None)
        t0 = getattr(self.link, "last_reply_at_s", None)
        if rl is None or t0 is None or getattr(rl, "is_robust", False) \
                or not hasattr(rl, "keydown_airtime_s"):
            return None
        return int(onset.span_start or 0) / self.fs + float(t0) + float(rl.keydown_airtime_s(b))

    def _decode_slots(self, span: np.ndarray) -> int:
        """How many frame slots to decode over ``span``: the frames that can START inside it.

        :meth:`arq.phy.RungLink.slots_in_span` at the expected rung, ``ceil((span - preamble) /
        in-burst period)``. The slot audio starts at or before the burst's preamble (the energy
        anchor, the CFAR guard, or the whole buffer — :meth:`_slot_audio`), so the count never falls
        short of a burst the span holds.

        This used to be the live loop's full-record rule, ``int(span / frame_airtime_s) + 1``,
        which divides by a STANDALONE frame (preamble + block) while a burst pays one preamble:
        an 11-frame rung-v4-5 burst got 10 slots and its ``end_of_turn`` frame was never decoded, so
        the window ran to its 28 s ceiling (defect fixed 2026-09-14,
        ``docs/bench_results/ws2_on_air_2026-09-14.md``). The legacy full-window record keeps that
        rule deliberately: its window is PRICED in standalone airtimes
        (:meth:`arq.turn.TurnSession._peer_burst_frames` listen), so ``int(L / airtime) + 1`` there is
        always ≥ the frames it was sized for. A span is not priced; it is the burst.
        """
        return self.link.link(self.link.rx_rung).slots_in_span(span.size / self.fs)

    # ---- clock advance (backend-agnostic) ------------------------------- #
    #: Power above the band's floor (the 10th percentile of 50 ms blocks before the code), because the window is the full
    #: 48 kHz band, where +12 dB@4k is about +4 dB: the band "stays keyed" when the excess after the code is at least this
    #: fraction of the excess over it (a frame continuing reads ~1.0; a lone code's after-band sits on the floor, ~0.1);
    #: a code is clear of the floor when its power is this many times the floor's (+1.1 dB). Below that a deep true code
    #: cannot be told from a frame by energy, and the detection stands (the despreader's own false-alarm bound governs).
    FALSE_DACK_POST_FRAC = 0.5
    FALSE_DACK_CLEAR_MULT = 1.3
    _FALSE_DACK_MIN_POST_S = 0.08
    #: A lead-in block this far under the lead's median block is the receiver recovering from the station's own key-down,
    #: not the band (s380: 36 dB under; the band's own 10 ms blocks spread a few dB).
    _FALSE_DACK_LEAD_DB = 20.0
    _FALSE_DACK_LEAD_MAX_S = 0.25

    def _dack_code_end_s(self, lo_s: float) -> tuple[float, float] | None:
        """(start, end) in buffer seconds of the detected ACK the last decode reported: its lag into the span starting
        at ``lo_s`` and the matched code's length (`DackPhy.last_code_s`), else the longest shape this window arms."""
        ph = getattr(self.link, "dack_phy", None)
        lag = getattr(ph, "last_lag_s", None)
        if lag is None:
            return None
        code_s = getattr(ph, "last_code_s", None)
        if code_s is None:
            lengths = self.link.detected_ack_shapes_s(bool(getattr(self.sess, "expects_control", False)))
            if not lengths:
                return None
            code_s = max(lengths)
        start = float(lo_s) + float(lag)
        return start, start + float(code_s)

    #: How far past the expected reply start a detected ACK's code may begin (s). A detected ACK is keyed at the peer's
    #: turnaround and, since 2x, never behind a CW ID, so its code starts within the reply latency: on the rigs answers
    #: started a median 0.46 s and at most 4.4 s after the key-up (robust, p99 1.2 s; `RF-bench` s307-s364). A code read
    #: later is inside the peer's frame: the band check cannot see that at depth when the window opened on the frame
    #: (its floor is then the frame), and two false detected ACKs keyed into the peer's frame (stack-sim lockstep,
    #: `mpmm11` s3 at 18.7 s, 24.1 s overlap; -13.5 dB s2 at ~6 s, 12.4 s).
    DACK_MAX_LATE_S = 3.0

    def _dack_too_late(self, lo_s: float, reply_at_s: float | None) -> bool:
        """The detected ACK the last decode reported began more than :attr:`DACK_MAX_LATE_S` after the expected reply
        start: not a reply but a code read inside the peer's frame. ``False`` where either instant is unknown."""
        if reply_at_s is None:
            return False
        se = self._dack_code_end_s(lo_s)
        start = se[0] if se is not None else float(lo_s)    # no lag reported: the span cannot start after its code
        return start > float(reply_at_s) + self.DACK_MAX_LATE_S

    def _dack_on_a_located_frame(self, lo_s: float) -> bool:
        """The candidate detected ACK's code begins inside a robust preamble this window's crawl detector located (a
        failed or pending decode of the peer's frame): the code is that frame's start, not an acknowledgement. Stack-sim
        lockstep -13.5 dB s2: a code at 1.3 s inside a rung-5 preamble located at 1.04 s (3.96 s long), the frame's
        decode failing on its partial payload (a payload-presence test, tried, reached only z 4.9 there and was dropped)."""
        se = self._dack_code_end_s(lo_s)
        if se is None:
            return False
        starts = [(float(x[3]), float(x[2])) for x in getattr(self, "_crawl_seen", ()) if x[3] is not None and x[2]]
        starts += [(float(v), 0.0) for v in getattr(self, "_crawl_missed_start", {}).values()]
        for d0, plen in starts:
            if d0 - 0.5 <= se[0] <= d0 + max(plen, 1.0):
                self._window_trace.setdefault("dack_on_frame", []).append([round(se[0], 3), round(d0, 3)])
                return True
        return False

    def _dack_check_needs_s(self, lo_s: float) -> float | None:
        se = self._dack_code_end_s(lo_s)
        return None if se is None else se[1] + 0.02 + self._FALSE_DACK_MIN_POST_S

    def _dack_inside_a_keydown(self, buf, lo_s: float, now_s: float) -> bool:
        """Did the detected ACK the last decode reported sit inside a longer key-down (the peer's frame), not alone?

        The code starts at ``lo_s`` plus the despreader's lag and lasts the matched code's length
        (:meth:`_dack_code_end_s`); the band after it is compared with the band over it. ``False`` (the detection stands) where the
        lag is unknown, too little audio follows the code yet, or the code is not clearly above the band's floor."""
        fs = float(self.fs)
        se = self._dack_code_end_s(lo_s)
        if se is None or buf is None or len(buf) == 0:
            return False
        start, end = se
        i0, i1, i2 = int(start * fs), int(end * fs), int(float(now_s) * fs)
        if i1 >= i2 - int(self._FALSE_DACK_MIN_POST_S * fs) or i1 <= i0:
            return False
        x = np.asarray(buf, dtype=float)
        during = float(np.sqrt(np.mean(x[i0:i1] ** 2)))
        post = float(np.sqrt(np.mean(x[i1 + int(0.02 * fs):i2] ** 2)))
        pre = x[:i0]
        # The floor is the band's, so it is measured from the first live sample: a window that opens while this
        # station's capture is still muted after its own key-down starts with exact zeros (0.11-0.15 s on real-time
        # stack-sim), and counted in, two or three silent blocks put the 10th percentile at 0, every code read "clear"
        # of it and the noise after it "kept the band keyed" (defect 2026-12-01: 18 true detected ACKs dropped at
        # -12.5 dB@4k in one session, `docs/bench_results/dack_muted_floor_2026-12-01.md`).
        live = np.flatnonzero(pre != 0.0)
        pre = pre[live[0]:] if live.size else pre[:0]
        # On the rigs the capture is not muted to exact zeros but near-silent while the receiver recovers from the
        # station's own key-down: s380's window 7 opened on 60 ms at -86 dB under a -50 dB band (`RF-bench`, 2026-12-03
        # evening), one 50 ms block of the four before a code keyed 0.2 s in, so the floor read ~36 dB low and a true
        # detected ACK was dropped three times (BACKLOG 2z, `docs/bench_results/dack_offradio_2026-12-04.md`). The band
        # starts at the first 10 ms block within :attr:`_FALSE_DACK_LEAD_DB` of the window's band (the 25th percentile
        # of its 10 ms blocks so far), searched only over the first :attr:`_FALSE_DACK_LEAD_MAX_S`: the lead-in is the
        # window's opening, and a later quiet stretch before a strong frame is band, not lead-in.
        sub = int(0.01 * fs)
        seen = x[int(live[0]) if live.size else 0:i2]
        if pre.size >= 2 * sub and seen.size >= 4 * sub:
            ref = float(np.percentile(np.sqrt(np.mean(seen[:(seen.size // sub) * sub].reshape(-1, sub) ** 2, axis=1)), 25))
            m = min(pre.size // sub, int(self._FALSE_DACK_LEAD_MAX_S * fs) // sub)
            lead = np.sqrt(np.mean(pre[:m * sub].reshape(-1, sub) ** 2, axis=1))
            loud = np.flatnonzero(lead >= ref * 10 ** (-self._FALSE_DACK_LEAD_DB / 20))
            pre = pre[(int(loud[0]) if loud.size else m) * sub:]
        blk = int(0.05 * fs)
        if pre.size >= 2 * blk:              # two 50 ms blocks: a reply's code can start 0.1-0.2 s into a window
            blocks = pre[:(pre.size // blk) * blk].reshape(-1, blk)
            floor = float(np.percentile(np.sqrt(np.mean(blocks ** 2, axis=1)), 10))
        else:
            floor = None
        if floor is None:
            return False                     # no band to measure against: the detection stands
        f2 = floor * floor
        excess_code, excess_post = during * during - f2, post * post - f2
        clear = during * during >= self.FALSE_DACK_CLEAR_MULT * f2
        return bool(clear and excess_code > 0.0 and excess_post >= self.FALSE_DACK_POST_FRAC * excess_code)

    def _advance(self, cap, dt_s: float) -> None:
        """Advance the capture's clock by one poll if the backend exposes a test-driver ``advance``.

        The sim/mock backends carry an explicit ``advance`` (the virtual clock the test/sim owns);
        a real sound-card backend advances on its own wall clock and has no ``advance``, so this is
        a no-op there. Kept here so :meth:`receive_window` drives the mock/sim in a self-contained
        unit test without the caller threading the clock through every poll.
        """
        adv = getattr(cap, "advance", None)
        if callable(adv):
            adv(dt_s)
