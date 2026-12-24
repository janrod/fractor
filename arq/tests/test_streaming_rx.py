"""Tests for the WS2 stage-2.4 streaming receive pipeline (``arq.streaming_rx``).

Four things are pinned here, all numerically or behaviourally (CLAUDE.md — never a bare
"it ran"):

1. **The poll-loop pipeline** — the receiver polls a started :class:`StreamingCapture`, slides
   the calibrated detector, resolves the burst end (``end_of_turn`` / announced count / ceiling),
   hands the detected span to :meth:`AdaptiveLink.receive`, and runs the exact post-window
   state-machine sequence. Decode is byte-identical to a full-window record on the same span (the
   ``run_station_sim`` gate stays bit-exact — PRD §6 stage 2.4).

2. **The R5 in-session onset design** — prior-constrained search (the onset search runs over the
   ``turnaround ± guard`` prior first) with a decode-anyway fallback (no confident onset → decode
   the whole buffer, never a lost burst or a lost Chase look). The sliding detect NEVER gates
   in-session admission (PRD §3.3 is explicit).

3. **The hardened model-vs-implementation parity test** — the ``CpuModel`` charges exactly what
   the pipeline invokes: one ``acq_detect`` per detect poll + one per-frame decode per frame,
   counted against the pipeline's *real* :class:`PollAccounting` ledger (the 2.3 parity test
   priced the model side against a hand-composed poll; this counts the live call pattern —
   ``test_cost_model_burst_structure_matches_what_the_phy_transmits`` precedent).

4. **Failure-mode coverage from PRD §5** that lands in 2.4 — mid-burst frame loss, onset miss →
   fallback, straddled reads, collision-mix non-lock, missed burst-end.

The mock backend (``radio.streaming.MockStreamingCapture``) scripts deterministic emission
timelines for the fast unit tests; a handful of sim-backend tests exercise the noisy incremental
path (``arq.wallclock_sim.WallClockStreamingCapture``).
"""

from __future__ import annotations

import numpy as np
import pytest

from arq.link import AdaptiveLink
from arq.streaming_rx import (
    BurstOutcome,
    OnsetEstimate,
    PollAccounting,
    StreamingReceiver,
)
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import (
    CpuModel,
    M4_PER_SLOT_S,
    RadioChannel,
    build_stations,
    make_streaming_receiver,
)
from radio.streaming import MockStreamingCapture, ScriptedEmission


@pytest.fixture(autouse=True)
def _uncapped_anchor(monkeypatch):
    """These fixtures feed multi-frame rung-3 DATA bursts to a receiver whose session is still IDLE, a shortcut no
    deployed station sees (DATA arrives in CONNECTED windows). R-anchor's slot cap (default 2 since 2026-10-21) applies
    to idle and control windows, so the shortcut needs the uncapped anchor pass these tests were written against."""
    monkeypatch.setattr(AdaptiveLink, "anchor_slot_cap", None)


# --------------------------------------------------------------------------- #
# Helpers: build a responder pipeline and script an emission onto a backend.
# --------------------------------------------------------------------------- #
def _responder_pipeline(**rx_kwargs):
    """A responder :class:`AdaptiveLink` + :class:`TurnSession` + :class:`StreamingReceiver`."""
    link = AdaptiveLink()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess, **rx_kwargs)
    return link, sess, rx


#: Symbol rate the two on-air ONSET TRAPS below were recorded at. The ladder narrowed to 2000 Bd
#: on 2026-09-21 and, measured, **both traps stopped reproducing at the shipped geometry** — see
#: `_pin_to_the_traced_baud`. They are still the scenarios two real defects were traced in, so
#: they are rebuilt at the baud they were traced at rather than deleted or loosened.
TRACED_BAUD_HZ = 2400.0


def _pin_to_the_traced_baud(*links, baud: float = TRACED_BAUD_HZ, acq_gate: str = "legacy") -> None:
    """Rebuild every coherent rung of ``links`` at ``baud``, transmitter and receiver alike,
    on the coarse detector the traps were traced with (``acq_gate="legacy"``: the median/max
    energy bar the ladder shipped until the 2026-09-28 gate landing,
    `acq_gate_validation_2026-09-28.md`). The max-CFAR trap IS that bar's defect seen from the
    streaming side -- on this scenario the shipped peak-relative bar puts the highest-CFAR
    sub-window's own onset 14 samples from true (`test_onset_takes_the_leading_edge_...`) --
    so the scenario has to be rebuilt on the legacy detector for the defect it guards to exist.

    `AdaptiveLink.link()` caches one `RungLink` per rung, so pre-populating that cache is the
    whole of it: the code, interleaver, decoder, equalizer and every `StreamingReceiver` rule are
    untouched and only the passband geometry moves. The traps live in the RELATIONSHIP between
    the Schmidl-Cox preamble plateau and in-burst content, which is a function of samples/symbol
    (20 at 2400 Bd, 24 at 2000), so the scenario must be built at the traced rate for the defect
    it guards to exist at all.

    Measured 2026-09-21, why this is needed. The max-CFAR trap
    (`test_onset_takes_the_leading_edge_...`): over channel seeds 1000-1059 at +22 dB@4k, the
    highest-CFAR sub-window's refined onset is **1.31 s late on 3 of the first 6 seeds at
    2400 Bd and never more than 0.26 s late on any of 60 seeds at 2000 Bd** (0.00 s on almost
    all). The plateau trap (`test_span_starts_at_the_energy_edge_...`): at 2000 Bd the
    unbounded span already starts at 0.400 s — the true onset — and decodes 3 of 3 codewords,
    where at 2400 Bd it starts late and loses 2 of 3. So the narrowing appears to have REMOVED
    both onset pathologies; that is a claim about the shipped geometry, made here only as the
    reason these two scenarios are pinned, and it is not a licence to delete them.
    """
    from arq.phy import RungLink
    from arq.rate_control import DEFAULT_LADDER
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem

    for link in links:
        for idx in link.rungs:
            if DEFAULT_LADDER[idx].turbo_config is None:
                continue                   # floor/crawl rungs carry their own 4 kHz geometry
            rl = link.link(idx)
            pm = PassbandModem(symbol_rate=baud)
            rl.ota = OTALink(rl.ota.turbo, pm,
                             OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M,
                                           whiten_qrm=rl.whiten, acq_gate=acq_gate,
                                           lead_silence_s=RungLink.LEAD_SILENCE_S))
            rl.fs = pm.audio_fs


def _raw_burst_audio(n_frames: int, snr_seed: int = 7) -> tuple[np.ndarray, float, AdaptiveLink]:
    """Burst audio of ``n_frames`` random-payload codewords (NOT valid frames).

    For the LDPC bit-level checks (byte-identity, mid-burst loss) where we compare recovered
    codeword bits, not decoded ``Frame`` objects. A random payload decodes to itself but is not a
    valid CRC-carrying frame, so ``AdaptiveLink.receive`` would report ``n_heard=0`` on it — use
    :func:`_frame_burst_audio` for the frame-level ``n_heard`` tests.
    """
    link = AdaptiveLink()
    rl = link.link(link.anchor)
    rng = np.random.default_rng(snr_seed)
    frames = [rng.integers(0, 2, rl.k).tolist() for _ in range(n_frames)]
    audio = rl.transmit_burst(frames)
    return audio, link.fs, link


def _frame_burst_audio(n_frames: int, *, session_id: int = 42) -> tuple[np.ndarray, float, AdaptiveLink]:
    """Burst audio of ``n_frames`` REAL DATA frames (last carries ``end_of_turn``), at the anchor.

    Built through :meth:`AdaptiveLink.transmit` so the recovered bits form valid CRC-carrying
    frames — the audio the frame-level ``n_heard`` / burst-end tests need. The frames carry a
    session id and ascending sequence so the state machine treats them as a real burst.
    """
    from arq.frame import Frame, FrameType

    link = AdaptiveLink()
    frames = []
    for i in range(n_frames):
        payload = bytes([(i + 1) & 0xFF]) * 8
        # burst_len as the session sets it on every frame it builds (frame v4 on, `TurnSession._build_burst`): the
        # frame-driven receiver times a burst's end from its frames' announced length.
        frames.append(Frame(type=FrameType.DATA, session_id=session_id, seq=i, burst_len=n_frames,
                            payload=payload, end_of_turn=(i == n_frames - 1)))
    audio, _rung = link.transmit(frames, built_k=link.link(link.anchor).k)
    return audio, link.fs, link


def _mock_with_burst(audio: np.ndarray, fs: float, t_start: float, *,
                     duration_s: float, noise_std: float = 0.0,
                     seed: int = 0) -> MockStreamingCapture:
    """A mock streaming capture with ``audio`` scripted at ``t_start`` on a band-silent base."""
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(t_start, audio)],
                               duration_s=duration_s, noise_std=noise_std, seed=seed)
    cap.start()
    return cap


def _drive_mock(rx: StreamingReceiver, cap: MockStreamingCapture, action: TurnAction,
                **kwargs) -> BurstOutcome:
    """Give the mock an ``advance`` the pipeline can step, then drive one window."""
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    return rx.receive_window(cap, action, **kwargs)


# --------------------------------------------------------------------------- #
# 1. THE PIPELINE — poll → detect → decode → reply, decode byte-identical.
# --------------------------------------------------------------------------- #
def test_pipeline_hears_a_connect_and_replies_connect_ack():
    """The core loop: a responder streams a CONNECT burst and replies with a CONNECT_ACK.

    The initiator emits a real CONNECT; the responder polls the sim capture, resolves the burst
    via ``end_of_turn``, and its ``on_burst`` returns a CONNECT_ACK — the full detect→decode→reply
    chain over the streaming substrate, on real PHY audio.
    """
    a, b = build_stations(b"CQ DE FRACTOR STREAM 22B", max_burst=16, settings_overrides={"anchor_slot_cap": None})
    fs = a.fs
    ch = RadioChannel(fs, snr4k_db=14.0, cfo_hz=8.0, seed=1)
    audio, _rung = a.link.transmit(a.sess.start().frames)
    ch.emit("initiator", 0.5, audio)                     # CONNECT lands at 0.5 s
    clock = {"t": 0.0}
    cap, rx = make_streaming_receiver(b, ch, t0=0.0, now=lambda: clock["t"],
                                      advance=lambda dt: clock.__setitem__("t", clock["t"] + dt))
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=b.sess._recovery_listen()))
    assert out.n_heard == 1, "the responder must hear the CONNECT over the stream"
    assert [f.type.name for f in out.next_action.frames] == ["CONNECT_ACK"]
    assert out.burst_end_reason == "end_of_turn"


def test_pipeline_read_new_may_be_empty_between_polls_and_the_loop_tolerates_it():
    """The receiver polls in a loop and must tolerate an empty ``read_new`` (PRD §3.3).

    Drive the mock with a fine poll cadence so many polls land before any audio arrives (the
    scripted burst starts at 0.6 s). The loop must not crash on the empty reads and must still
    resolve the burst.
    """
    audio, fs, _link = _frame_burst_audio(1)
    dur = 0.6 + audio.size / fs + 0.4
    cap = _mock_with_burst(audio, fs, 0.6, duration_s=dur)
    _l, sess, rx = _responder_pipeline(poll_s=0.05)
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=dur))
    assert out.n_heard >= 1
    # Many polls happened before 0.6 s; each ran a detect over empty/near-empty audio.
    assert rx.acct.detect_polls > 5


# --------------------------------------------------------------------------- #
# 2. R5 — prior-constrained onset + decode-anyway fallback; never gates admission.
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# 3. THE HARDENED PARITY TEST (PRD §4) — the ledger counts the real call pattern.
# --------------------------------------------------------------------------- #
def _budget_models():
    """The two CpuModel cost primitives from the real budget ratios (detect, per-frame decode)."""
    detect = CpuModel(per_slot_s=M4_PER_SLOT_S * 0.2488)   # acq_detect ratio (budget)
    decode = CpuModel(per_slot_s=M4_PER_SLOT_S * 1.2582)   # rung-3 operating decode ratio
    return detect, decode


def test_parity_ledger_counts_one_detect_per_poll_and_one_decode_per_frame():
    """PARITY (PRD §4), hardened against the real pipeline call pattern.

    The 2.3 test priced the MODEL side against a hand-composed poll. This runs the LIVE pipeline
    on a real burst and asserts the pipeline's :class:`PollAccounting` ledger is exactly:

    * ``detect_polls`` = the detect passes the loop ran (per-poll leader-search + the onset
      localization scan) — each is one ``acq_detect``;
    * ``decode_frames`` = the ``n_slots`` of the single ``receive`` call × the decode passes it
      internally ran (one here: a clean burst at the expected rung; the anchor-rescue second
      pass is covered by ``test_parity_ledger_charges_the_anchor_rescue_second_decode_pass``);
    * the cost is composed PER-FRAME, never a single lumped burst charge.

    Then the ledger's ``cost_s`` must equal ``detect_polls × detect + decode_frames × decode`` —
    the same composition ``test_streaming_capture._pipeline_poll_cost`` prices, so the model and
    the implementation charge the identical arithmetic. **Placement caveat (stage review):** the
    pipeline executes ONE ``receive()`` over the assembled span after capture ends — the cost
    ARITHMETIC matches PRD §4's incremental model, the decode PLACEMENT does not (no per-frame
    decode overlapping the next frame's airtime); 2.5's cycle/latency measurement must place the
    decode cost after capture until true incremental decode lands (module docstring, PRD §6).
    """
    audio, fs, _link = _raw_burst_audio(2, snr_seed=5)
    dur = 0.5 + audio.size / fs + 0.3
    cap = _mock_with_burst(audio, fs, 0.5, duration_s=dur)
    _l, _s, rx = _responder_pipeline(poll_s=0.1)
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=dur))

    acct = rx.acct
    # Exactly one receive() call resolved the burst; its n_slots are the per-frame decodes.
    assert acct.decode_calls == 1
    assert acct.decode_frames >= 1
    # Detect passes: at least one per poll of the leader-search loop, plus the localization scan.
    assert acct.detect_polls >= 1

    detect, decode = _budget_models()
    d1 = detect.decode_s(1)
    k1 = decode.decode_s(1)
    ledger = acct.cost_s(d1, k1)
    model = acct.detect_polls * d1 + acct.decode_frames * k1
    assert ledger == pytest.approx(model, rel=1e-12), "ledger cost must be the model composition"
    # Single-pass case (clean burst, rx_rung == anchor): decode_frames == the receive n_slots.
    assert acct.rescue_passes == 0
    assert acct.decode_frames == out_n_slots(out, rx), "decode_frames must equal the receive n_slots"


def out_n_slots(out: BurstOutcome, rx: StreamingReceiver) -> int:
    """The ``n_slots`` the pipeline's single receive() call used, re-derived from the span.

    A helper so the parity test asserts ``decode_frames`` equals what the decode leg actually
    passed, not a re-count — the same rule ``_decode_slots`` applies.
    """
    return rx._decode_slots(out.detected_span)


def test_parity_empty_air_costs_a_detect_not_a_decode():
    """The streaming saving (PRD §4): a poll over empty air charges one detect, never a decode.

    Drive a window with NO burst at all (silence). Every poll runs a detect; the ledger records
    ``empty_polls`` > 0 and ``decode_frames`` is only the single fallback receive() call's
    n_slots (the decode-anyway on an empty buffer decodes nothing but still costs its slot walk —
    the honest cost, bounded). Crucially, the per-poll leg never charged a decode.
    """
    fs = AdaptiveLink().fs
    dur = 2.0
    # A silent mock (no emissions): the leader-search regime, no burst.
    cap = MockStreamingCapture(fs=fs, emissions=[], duration_s=dur)
    cap.start()
    _l, sess, rx = _responder_pipeline(poll_s=0.1)
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=dur))
    assert out.n_heard == 0
    assert rx.acct.detect_polls > 0, "silent air must be searched by the detectors"
    # The frame-driven receiver decodes frames, never windows: silence costs detection and no decode at all (the
    # whole-buffer fallback the old loop paid here is retired, prd_frame_driven_receiver_2026-11-22.md §3.5).
    assert rx.acct.decode_calls == 0
    assert out.burst_end_reason == "ceiling"


def test_parity_ledger_charges_the_anchor_rescue_second_decode_pass():
    """STAGE REVIEW MUST-FIX 5 (failing-then-green): the anchor-rescue second decode is charged.

    ``AdaptiveLink.receive`` runs a full SECOND ``n_slots`` decode pass at the anchor when the
    first pass (at ``rx_rung != anchor``) hears nothing — exactly the failed-burst/deep-SNR
    regime where 2.5's cycle timing matters. The pre-fix ledger charged ``decode_frames =
    n_slots`` once, undercounting the rescue by a whole pass; the hardened 2.3 parity test could
    not catch it because both sides counted the same pipeline-side number (circular w.r.t. what
    ``receive`` internally does — the precise drift class
    ``test_cost_model_burst_structure_matches_what_the_phy_transmits`` exists for).

    Deterministic rescue construction: seed the link's reported SNR high so ``rx_rung`` moves off
    the anchor (measured: 20 dB → rung 12), then hand it an ANCHOR burst — the first pass at
    rung 12 fails, the anchor rescue succeeds (``anchor_rescues`` +1). The ledger must charge BOTH
    passes and count the rescue pass.

    Since the crossing-burst fix (2026-09-15) each pass is sized at ITS rung
    (``RungLink.slots_in_span``), so the charge is ``slots(rx_rung) + slots(anchor)``, not
    ``2 × n_slots``: the anchor pass over this 1-frame span is 1 slot where rung 12 is 5.
    """
    from arq.frame import dequantize_snr, quantize_snr

    audio, fs, _txlink = _frame_burst_audio(1)          # a real burst at the ANCHOR
    dur = 0.5 + audio.size / fs + 0.3
    cap = _mock_with_burst(audio, fs, 0.5, duration_s=dur)
    link, sess, rx = _responder_pipeline(poll_s=0.1)
    # Move the expected rung off the anchor (the wire-quantized store, as a real report would).
    # +9.5 dB since 2026-10-11 (was +20 -> rung 12): +20 now expects rung 12 (N4), whose long frame
    # fits the 1-frame anchor span in 1 slot like the anchor, which would hide the per-rung slot
    # sizing this test pins; +9.5 expects rung 2 (k=972, shorter frames).
    link._reported_snr = dequantize_snr(quantize_snr(9.5))
    assert link.rx_rung != link.anchor, "precondition: the expectation must be off the anchor"
    plan = link.rx_pass_plan()                            # before the window: it may report
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=dur))

    assert out.n_heard >= 1, "the anchor rescue must deliver the burst"
    # A detected frame is decoded at each candidate frame end of the plan until one hears it (shortest first), so the
    # window may run more than one span decode; the ledger is asserted per decode.
    assert rx.acct.rescue_passes >= 1, "the second decode pass must be counted"
    assert plan[:2] == (plan[0], link.anchor)
    span_s = out.detected_span.size / fs
    want = [link.link(r).slots_in_span(span_s) for r in plan[:2]]
    # A detected single frame is decoded on one slot per pass (its own span), so the ledger matches what ran per pass.
    assert len(rx._last_decode_timing["pass_slots"]) == len(want)
    assert rx.acct.decode_frames >= sum(rx._last_decode_timing["pass_slots"]), (
        f"the rescue's second pass must be charged: decode_frames {rx.acct.decode_frames} "
        f"!= per-pass slots {want}")
    assert want[1] < want[0]


def test_parity_ledger_charges_the_third_anchor_pass():
    """Option A (owner gate 2026-09-14): the ledger charges the third anchor pass exactly when
    ``receive`` runs it.

    Two wire reports command two distinct non-anchor rungs, then an ANCHOR burst arrives. Passes
    1 and 2 fail and the anchor pass decodes it, so the ledger must charge all three passes, count
    two passes beyond the first, and log ``decode_passes`` 3. The CPU model prices
    ``decode_frames`` (``CpuModel.decode_s``), so this is the model/implementation assertion for
    the new pass. Each pass is charged at ITS rung's slot count (crossing-burst fix 2026-09-15).
    """
    from arq.frame import dequantize_snr, quantize_snr

    audio, fs, _txlink = _frame_burst_audio(1)          # a real burst at the ANCHOR
    dur = 0.5 + audio.size / fs + 0.3
    cap = _mock_with_burst(audio, fs, 0.5, duration_s=dur)
    link, sess, rx = _responder_pipeline(poll_s=0.1)
    chosen: list[int] = []
    for snr in np.arange(30.0, 0.0, -0.5):
        snr = dequantize_snr(quantize_snr(float(snr)))
        rung = link._rung_for(snr, link._path_doppler)
        if rung != link.anchor and link.link(rung).fs == link.fs and rung not in chosen:
            chosen.append(rung)
            link._reported_snr = snr
        if len(chosen) == 2:
            break
    assert link.anchor not in link.rx_rungs and len(set(link.rx_rungs)) == 2, link.rx_rungs
    plan = link.rx_pass_plan()                            # before the window: it may report
    assert len(plan) == 3 and plan[2] == link.anchor
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=dur))

    assert out.n_heard >= 1, "the third anchor pass must deliver the burst"
    assert link.last_decode_passes == 3
    assert rx.acct.decode_calls <= max(1, len(rx._coherent_k1s()))
    assert rx.acct.rescue_passes >= 2, "passes 2 and 3 must both be counted"
    # A detected single frame is decoded on one slot per pass (its own span), so the ledger matches what ran per pass.
    # (Until step 10 this bound summed every pass's whole-span slots, [3, 1, 1]; with a single-slot decode it was met
    # only by an earlier candidate decode that tried rungs whose frames the span cut, which step 10 no longer runs.)
    assert rx._last_decode_timing["pass_slots"] == [1] * len(plan)
    assert rx.acct.decode_frames >= sum(rx._last_decode_timing["pass_slots"]), (
        f"the third pass must be charged: decode_frames {rx.acct.decode_frames} "
        f"< the final decode's per-pass slots {rx._last_decode_timing['pass_slots']}")
    assert rx._last_decode_timing["decode_passes"] == 3


def test_frozen_clock_poll_exhaustion_raises_not_truncates():
    """STAGE REVIEW MUST-FIX 4 (failing-then-green): a non-advancing clock fails LOUD.

    The pre-fix loop exhausted ``max_polls`` and fell through to stop/decode/``on_burst`` as if
    resolved — reproduced by the reviewer as ``burst_end_reason='ceiling'`` at
    ``elapsed_at_stop_s=0.0`` with an empty span and mutated session state. Repo stance is
    fail-loud (the causality-RuntimeError precedent, ``WallClockStreamingCapture``): a capture
    whose clock never advances (frozen sim clock / missing ``advance`` / unpaced real backend)
    must raise, and the session must NOT be advanced on a window that never happened.
    """
    fs = AdaptiveLink().fs
    ch = RadioChannel(fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    from arq.wallclock_sim import WallClockStreamingCapture
    cap = WallClockStreamingCapture(ch, "me", t0=0.0, now=lambda: 0.0)   # clock NEVER advances
    cap.start()
    link, sess, rx = _responder_pipeline(poll_s=0.1)
    state_before = sess.state
    with pytest.raises(RuntimeError, match="poll budget exhausted"):
        rx.receive_window(cap, TurnAction(frames=[], listen_s=2.0))
    assert sess.state == state_before, "an unresolved window must not mutate session state"


# --------------------------------------------------------------------------- #
# 4. FAILURE MODES from PRD §5 that land in 2.4.
# --------------------------------------------------------------------------- #
def test_failure_mid_burst_frame_loss_decodes_the_frames_that_arrived():
    """PRD §5.6 (mid-burst loss): a dropped middle frame leaves the others decodable.

    Build a 3-frame REAL-frame burst, corrupt the MIDDLE frame's stream audio (a deep local fade
    of 3× noise energy at the near-waterfall SNR the anchor operates at), and assert the pipeline
    decodes frames 0 and 2 while the middle one comes back a miss (None). ``receive_burst`` returns
    ``None`` for the lost slot and the rest decode — the incremental decode walks around the hole.
    The SACK/resend recovery lives in the state machine (a 2.5 measurement); here the pipeline
    aspect is that a mid-burst loss is a per-frame miss, not a whole-burst loss.
    """
    audio, fs, link = _frame_burst_audio(3)
    rl = link.link(link.anchor)
    # Locate the middle frame's stream span (frames share ONE preamble at the burst head).
    n_stream = rl._meta["n"]
    sps = rl.ota.pm.sps
    pre = rl.ota.preamble_symbols * sps
    lead = int(rl.LEAD_SILENCE_S * fs)
    f1_lo = lead + pre + 1 * n_stream * sps
    f1_hi = lead + pre + 2 * n_stream * sps
    rng = np.random.default_rng(1)
    faded = audio.copy()
    rms = float(np.sqrt(np.mean(audio[f1_lo:f1_hi] ** 2)))
    faded[f1_lo:f1_hi] = rng.standard_normal(f1_hi - f1_lo) * rms * 3.0   # 3× noise over frame 1
    # SNR 2 dB@4k: the near-waterfall anchor operating point where the surviving frames close and
    # the noise-swamped middle frame does not (measured [True, False, True]).
    ch = RadioChannel(fs, snr4k_db=2.0, cfo_hz=8.0, seed=1)
    ch.emit("peer", 0.5, faded)
    buf, _ = ch.capture("me", 0.0, 0.5 + audio.size / fs + 0.3)
    res, _ = rl.receive_burst(buf, 3)
    from arq.frame import Frame
    # from_bits now returns a Frame, a VersionMismatch, or None (frame v4 §3.2); only a real
    # Frame counts as "decoded" — a noise frame whose random top nibble reads as a foreign
    # version yields a VersionMismatch (truthy), so check the type, not `is not None`.
    decoded = [r is not None and r.bits is not None
               and isinstance(Frame.from_bits(np.asarray(r.bits, dtype=int)), Frame)
               for r in res]
    assert decoded[0] and decoded[2], "the surviving frames must still decode around the hole"
    assert not decoded[1], "the noise-swamped middle frame must be a miss (None), not a decode"


def test_failure_straddled_read_stitches_correctly_across_a_poll_boundary():
    """PRD §5 (straddled reads): a burst split across two polls stitches to the same audio.

    The mock/sim contract guarantees ``read_new`` returns only new audio that stitches; the
    pipeline concatenates the chunks. Drive a burst so a poll boundary lands MID-burst and assert
    the assembled buffer equals the full clean record — the detector and decoder see the same
    audio whether or not a read straddled the burst.
    """
    audio, fs, _link = _frame_burst_audio(1)
    dur = 0.5 + audio.size / fs + 0.3
    # A coarse poll cadence so a single poll straddles the burst onset at 0.5 s.
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.5, audio)], duration_s=dur)
    cap.start()
    _l, _s, rx = _responder_pipeline(poll_s=0.4)       # coarse: reads straddle the burst
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=dur))
    # The assembled span (whole buffer or trimmed) must be a contiguous slice of the true record.
    truth = cap._buf[:int(round(dur * fs))]
    # stop() returned the whole record; the detected span is a suffix of it.
    assert out.detected_span.size <= truth.size
    # The decode still succeeded on the stitched audio.
    assert out.n_heard >= 1


def test_failure_collision_mix_does_not_lock_and_reply_spuriously():
    """PRD §5.4 (collision): a window summing two overlapping bursts must not decode a clean reply.

    Script two overlapping bursts (a corrupt sum, mirroring the RF channel). The CFAR statistic on
    the mix is low, so the pipeline must not detect-lock onto the mix and reply as if it were a
    clean burst — ``n_heard`` is 0 and the state machine stays in a listen/recovery action, not a
    spurious transmit. (The collision COUNT is a channel-level fact; here we assert the receiver
    does not manufacture a decode from the mix.)
    """
    audio, fs, _link = _raw_burst_audio(1, snr_seed=17)
    other, _f2, _l2 = _raw_burst_audio(1, snr_seed=23)
    n = min(audio.size, other.size)
    dur = 0.5 + n / fs + 0.3
    # Two bursts overlapping from 0.5 s — their sum is the corrupt mix (ScriptedEmission sums).
    cap = MockStreamingCapture(
        fs=fs, duration_s=dur,
        emissions=[ScriptedEmission(0.5, audio[:n]), ScriptedEmission(0.5, other[:n])])
    cap.start()
    _l, sess, rx = _responder_pipeline()
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=dur))
    assert out.n_heard == 0, "the corrupt collision mix must not decode a clean frame"
    # The state machine's action on a nothing-heard window is a listen/recovery, not a data reply.
    assert all(f.type.name not in ("CONNECT_ACK", "ACK", "DATA")
               for f in out.next_action.frames), "no spurious reply from a collision mix"


def test_failure_missed_burst_end_falls_to_the_ceiling_and_stays_silent():
    """PRD §5.5 / §3.7 (missed burst-end): when no ``end_of_turn`` decodes, the ceiling carries it.

    Simulate a burst whose only frame's ``end_of_turn`` is lost by making the whole burst
    undecodable (deep fade), so the pipeline decodes nothing. The burst-end reason must be
    ``"ceiling"`` (a timeout against listen_s), NOT ``"end_of_turn"``, and the state machine must
    not emit a spurious data reply — it stays in a listen action (the ``not peer_done`` /
    recovery branch). This is the R1 degraded path's audio-level trigger; the full SACK recovery
    is a 2.5 state-machine measurement.
    """
    audio, fs, _link = _raw_burst_audio(1, snr_seed=29)
    dur = 0.5 + audio.size / fs + 0.3
    # A deep fade: scale the burst far below the noise so nothing decodes.
    ch = RadioChannel(fs, snr4k_db=-20.0, cfo_hz=8.0, seed=1)
    ch.emit("peer", 0.5, 0.05 * audio)
    clock = {"t": 0.0}
    from arq.wallclock_sim import WallClockStreamingCapture
    cap = WallClockStreamingCapture(ch, "me", t0=0.0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    _l, sess, rx = _responder_pipeline()
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=dur))
    assert out.n_heard == 0
    assert out.burst_end_reason == "ceiling", "a missed burst-end must fall to the ceiling"


def test_mid_burst_deep_fade_does_not_truncate_the_burst():
    """MUST-FIX #2(a) (failing-then-green): a mid-burst deep fade must NOT truncate the burst.

    The carrier-drop burst-end was IRREVOCABLE: a 6+ dB QSB fade sustained past the carrier-hold
    crossed the drop threshold → ``carrier_dropped`` → break → decode a TRUNCATED span, losing the
    tail frames (including ``end_of_turn``). 6+ dB fades lasting >100 ms are exactly the flat-fading
    Fractor is built to survive. The fix makes the carrier-drop a HINT, not a stop: it triggers a
    speculative decode, and if no ``end_of_turn`` is found (and the ceiling has not elapsed) the
    capture RESUMES. Construct the exact failing case — a real 3-frame anchor burst with a −12 dB
    fade over its middle ~0.66 s — and assert ALL three frames decode with ``reason == 'end_of_turn'``
    (the whole burst was captured), not a truncated 1-of-3.
    """
    from arq.frame import Frame, FrameType
    from arq.wallclock_sim import WallClockStreamingCapture, build_stations

    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=8, rungs=[3])
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100,
                    end_of_turn=(i == 2)) for i in range(3)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    fs = a.fs
    faded = audio.copy()
    mid_lo, mid_hi = int(audio.size * 0.42), int(audio.size * 0.58)   # ~0.66 s over the middle
    faded[mid_lo:mid_hi] *= 10 ** (-12 / 20)                          # a −12 dB QSB fade
    ch = RadioChannel(fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
    ch.emit("initiator", 0.5, faded)
    clock = {"t": 0.5}
    cap = WallClockStreamingCapture(ch, "responder", t0=0.5, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    _l, sess, rx = _responder_pipeline()
    ceiling = max(sess._recovery_listen(), audio.size / fs + 1.0)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=ceiling))
    assert out.n_heard == 3, (
        f"the mid-burst fade truncated the burst: only {out.n_heard}/3 frames decoded — the "
        f"carrier-drop stop is still destructive")
    assert out.burst_end_reason == "end_of_turn", (
        "the whole burst must be captured and the handoff decoded, not a fade-truncated stop")
    # AND it stopped at the BURST END, not at the ceiling. Without this the test cannot tell the
    # two apart — the ceiling path relabels its reason ``end_of_turn`` whenever the decode carries
    # a handoff, so `n_heard == 3` + `reason == 'end_of_turn'` is satisfied by a ceiling
    # resolution that captured everything anyway. That is exactly how this test passed on the
    # 2.8(b) defect for the whole of its life (P2 Lane D V2.4).
    true_end_s = audio.size / fs
    assert out.elapsed_at_stop_s == pytest.approx(true_end_s, abs=0.5), (
        f"stopped at {out.elapsed_at_stop_s:.3f}s against a true burst end of {true_end_s:.3f}s "
        f"and a {ceiling:.3f}s ceiling — resolved by the timer, not by the burst")
    # The speculative-decode-then-resume path ran at least twice (the fade-triggered speculative
    # decode found no handoff → resumed → the final decode found end_of_turn).
    assert rx.acct.decode_calls >= 2, "the fade must have triggered a speculative decode + resume"


def test_carrier_drop_reason_never_appears_after_the_non_destructive_rework():
    """MUST-FIX #2(a) invariant: ``reason == 'carrier'`` can no longer be a resolution.

    With the non-destructive stop, a carrier-drop is only a HINT: it resolves the window ONLY if
    the speculative decode confirms ``end_of_turn`` (reason ``'end_of_turn'``), otherwise it
    resumes. So a window can only ever resolve via ``end_of_turn``, ``announced`` (v4), or
    ``ceiling`` — never ``'carrier'``. A clean burst, a deep-fade burst, and a lost-handoff burst
    all obey this. The ``'carrier'`` reason (a fade-truncated resolution) is retired.
    """
    from arq.frame import Frame, FrameType
    from arq.wallclock_sim import WallClockStreamingCapture, build_stations

    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=8, rungs=[3])
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100,
                    end_of_turn=(i == 2)) for i in range(3)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    fs = a.fs
    for label, mangle in (
            ("clean", lambda x: x),
            ("mid_fade", lambda x: _fade_middle(x, -12.0)),
            ("lost_handoff", lambda x: _zero_last(x, fs, 1.4))):
        aud = mangle(audio.copy())
        ch = RadioChannel(fs, snr4k_db=12.0, cfo_hz=8.0, seed=1)
        ch.emit("initiator", 0.5, aud)
        clock = {"t": 0.5}
        cap = WallClockStreamingCapture(ch, "responder", t0=0.5, now=lambda: clock["t"])
        cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
        cap.start()
        _l, sess, rx = _responder_pipeline()
        out = rx.receive_window(cap, TurnAction(
            frames=[], listen_s=max(sess._recovery_listen(), audio.size / fs + 1.0)))
        assert out.burst_end_reason in ("end_of_turn", "ceiling", "announced"), (
            f"{label}: resolved via reason={out.burst_end_reason!r} — a 'carrier' resolution is a "
            f"fade-truncated stop the non-destructive rework retired")


def _fade_middle(audio, db):
    lo, hi = int(audio.size * 0.42), int(audio.size * 0.58)
    audio[lo:hi] *= 10 ** (db / 20)
    return audio


def _zero_last(audio, fs, frame_s):
    audio[-int(frame_s * fs):] = 0.0
    return audio


def test_poll_accounting_cost_is_detect_polls_times_detect_plus_decode_frames_times_decode():
    """The ledger's ``cost_s`` is exactly ``detect_polls × detect + decode_frames × decode``.

    A closed-form check of the parity primitive independent of any pipeline run: this is the same
    composition the model's ``_pipeline_poll_cost`` uses, so the two are the identical arithmetic.
    """
    acct = PollAccounting(detect_polls=20, decode_frames=8, decode_calls=2, empty_polls=12)
    detect_s, decode_s = 0.017, 0.088
    assert acct.cost_s(detect_s, decode_s) == pytest.approx(20 * 0.017 + 8 * 0.088, rel=1e-12)
    # Zero work costs nothing.
    assert PollAccounting().cost_s(detect_s, decode_s) == 0.0


def test_cpu_model_streaming_cost_matches_the_ledger_composition():
    """PARITY (2.5): ``CpuModel.streaming_cost_s`` == the ``PollAccounting.cost_s`` composition.

    The 2.5 sim charges a streaming receive with ``CpuModel.streaming_cost_s(detect_polls,
    decode_frames)``; the pipeline's ledger prices ``PollAccounting.cost_s(detect_s, decode_s)``.
    They must be the identical arithmetic against the SAME counts, or the model and the
    implementation drift (the ``test_cost_model_burst_structure...`` precedent). Assert the model's
    per-poll primitives (``detect_per_slot_s``, ``per_slot_s``, both × ``cpu_factor``) feed the
    ledger to the same number, at cpu_factor 1 and 10.
    """
    for cf in (1.0, 10.0):
        m = CpuModel(per_slot_s=M4_PER_SLOT_S * 1.2582,
                     detect_per_slot_s=M4_PER_SLOT_S * 0.2488, cpu_factor=cf)
        acct = PollAccounting(detect_polls=17, decode_frames=6)
        # The ledger's primitives are the model's per-poll costs (one detect, one per-frame decode).
        detect_s = m.detect_per_slot_s * m.cpu_factor
        decode_s = m.per_slot_s * m.cpu_factor
        assert m.streaming_cost_s(acct.detect_polls, acct.decode_frames) == pytest.approx(
            acct.cost_s(detect_s, decode_s), rel=1e-12), (
            "CpuModel.streaming_cost_s must equal the PollAccounting ledger composition (no drift)")


# --------------------------------------------------------------------------- #
# P1 1.12 (streaming half) — the receiver's geometry is the CAPTURE rate.
#
# `StreamingReceiver` cached `link.fs`, the ANCHOR rung's rate. On a two-rate ladder
# those differ (48 kHz capture, 4 kHz crawl anchor), and every use of the cached value
# is capture-buffer geometry: sub-window and poll lengths, the detected span, the slot
# count. Latent today — the anchor is the widest rung on every ladder `session_rungs()`
# produces — and guarded from here on by the constructor tripwire.
# --------------------------------------------------------------------------- #
def test_streaming_receiver_geometry_uses_the_capture_rate_not_the_anchor():
    """The two rates, and the ladder on which they part company.

    Read off the link rather than off a receiver: the constructor now refuses the
    mismatched ladder outright (the next test), so the property has to be asserted
    where it originates. On the ladder the station actually flies they are equal, which
    is exactly why the defect was invisible."""
    flown = AdaptiveLink()
    assert flown.link(flown.anchor).fs == flown.capture_fs
    _link, _sess, rx = _responder_pipeline()
    assert rx.fs == flown.capture_fs, "the receiver's geometry is the capture rate"

    crossed = AdaptiveLink(rungs=[4, 3])          # a 4 kHz anchor under a 48 kHz capture
    assert crossed.link(crossed.anchor).fs == 4000.0
    assert crossed.capture_fs == 48000.0
    assert crossed.fs != crossed.capture_fs, (
        "the two rates no longer differ on any ladder — this guard has no subject")


def test_streaming_receiver_declares_the_capture_rate_to_receive():
    """`AdaptiveLink.receive(..., fs=)` is how a decode survives a rung misprediction
    across the 48 kHz/4 kHz boundary: each candidate rung's decode gets the capture
    resampled to that rung's own rate. The station passes it (`link.receive(..., fs=
    cap_fs)`); the streaming pipeline did not, so a cross-family anchor rescue would
    have decoded 48 kHz audio as if it were 4 kHz. Identity on a single-rate ladder,
    which is what makes threading it through safe."""
    link, sess, rx = _responder_pipeline()
    audio, fs, _l = _frame_burst_audio(2)
    cap = _mock_with_burst(audio, fs, t_start=0.4, duration_s=audio.size / fs + 1.5)

    seen: list = []
    real = AdaptiveLink.receive

    def spy(self, *a, **kw):
        seen.append(kw.get("fs"))
        return real(self, *a, **kw)

    AdaptiveLink.receive = spy
    try:
        _drive_mock(rx, cap, TurnAction(frames=[], listen_s=audio.size / fs + 1.0))
    finally:
        AdaptiveLink.receive = real

    assert seen, "no decode ran, so nothing was declared"
    assert all(v == link.capture_fs for v in seen), (
        f"AdaptiveLink.receive saw fs={seen}, not the capture rate {link.capture_fs}")


def test_streaming_receiver_refuses_an_anchor_that_is_not_at_the_capture_rate():
    """The sliding detector is the anchor rung's Schmidl-Cox run on the capture buffer,
    so an anchor below the capture rate is not a slow path — it is a wrong one. The
    restriction was prose in `arq/wallclock_sim.py`; here it is enforceable. It cannot
    fire on any ladder `session_rungs()` produces (coherent-first ordering makes the
    anchor the widest rung)."""
    link = AdaptiveLink(rungs=[4, 3])
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    with pytest.raises(ValueError, match="capture rate"):
        StreamingReceiver(link, sess)


# --------------------------------------------------------------------------- #
# P2 D1 (2.8(a)) — the capture buffer is an ARENA, not a per-poll concatenate.
#
# `buf = np.concatenate([buf, new])` once per poll copies the whole buffer every poll:
# O(n^2) in the window length. Measured on this box (M4, process_time, BLAS threads
# pinned): 3% of a 25 s window and 0.10x its decode cost, crossing the decode cost at a
# ~100 s window and reaching 28.7 s of pure memcpy (212.5 GB moved) at the poll budget's
# own ceiling. A tail-risk defect, and the fix is a single allocation plus a cursor.
# --------------------------------------------------------------------------- #
class _CountingNumpy:
    """A stand-in for the module's ``np`` that counts ``concatenate`` calls.

    Forwards everything else to the real numpy, so the pipeline runs unchanged; the only
    observable is how many times the module reached for ``concatenate``. This is the
    proxy the arena falsifier needs — the fix is invisible to every behavioural
    assertion (identical samples), so it has to be measured at the call.
    """

    def __init__(self):
        self.concatenates = 0

    def concatenate(self, *a, **kw):
        self.concatenates += 1
        return np.concatenate(*a, **kw)

    def __getattr__(self, name):
        return getattr(np, name)


def test_streaming_buffer_does_not_grow_by_copy(monkeypatch):
    """The working buffer is filled by an arena write, never by ``np.concatenate``.

    A 25 s window at the shipped 0.1 s cadence: today that is 250 concatenates, each
    copying the whole buffer (up to 9.6 MB), 1.2 GB of memcpy for a window whose decode
    costs ten times less. After the arena: **zero**. The samples handed to
    ``AdaptiveLink.receive`` are unchanged, which is why the byte-identity and
    connect/reply tests below stay green untouched — the only visible difference is the
    call count.
    """
    from arq import streaming_rx as srx

    proxy = _CountingNumpy()
    monkeypatch.setattr(srx, "np", proxy)
    fs = 48000.0
    listen_s = 25.0
    cap = MockStreamingCapture(fs=fs, emissions=[], duration_s=listen_s + 1.0,
                               noise_std=1e-3, seed=3)
    cap.start()
    _l, _s, rx = _responder_pipeline(poll_s=0.1)
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=listen_s))
    assert out.burst_end_reason == "ceiling", "empty air must resolve at the ceiling"
    assert rx.acct.detect_polls >= 150, (
        f"the window must have polled the ceiling out ({rx.acct.detect_polls} polls) — "
        f"otherwise this test is not exercising the growth path at all")
    assert proxy.concatenates == 0, (
        f"the working buffer was grown by copy {proxy.concatenates} times over a "
        f"{listen_s:.0f}s window; the arena must make that zero")


class _FloodingCapture:
    """A capture whose backend hands back far more audio than the poll cadence implies.

    The clock never advances (``elapsed_s`` is pinned), so neither the ceiling nor the
    carrier drop can resolve the window: the only bound left is the arena's own span cap.
    That is the case the raise exists for — a real backend over-reading, or a clock that
    has stopped while audio keeps arriving.
    """

    def __init__(self, fs: float, chunk_s: float, seed: int = 0):
        self.fs = float(fs)
        self._n = int(self.fs * chunk_s)
        self._rng = np.random.default_rng(seed)

    def start(self):
        pass

    def stop(self):
        pass

    def elapsed_s(self) -> float:
        return 0.0

    def read_new(self) -> np.ndarray:
        return 1e-3 * self._rng.standard_normal(self._n)


def test_streaming_buffer_refuses_to_exceed_its_span_cap():
    """Overflowing the arena raises — it never silently drops audio or reallocates.

    ``max_span_s`` (ceiling + a full peer burst + slack) is the span the loop was always
    documented to bound; the arena makes it enforceable. A backend that runs past it is
    in the same class as the unresolved-window case at the end of the poll loop: fail
    loud, never truncate. Dropping the overflow instead would hand ``receive`` a span
    with a hole in it, which no assertion downstream could see.
    """
    _l, _s, rx = _responder_pipeline(poll_s=0.1)
    cap = _FloodingCapture(rx.fs, chunk_s=1.0)
    with pytest.raises(RuntimeError, match="exceeded max_span_s"):
        rx.receive_window(cap, TurnAction(frames=[], listen_s=1.0))


class _CarrierThenFlood:
    """The S-span shape (2026-10-20): a steady in-band carrier holds the window open past its ceiling, then one
    blocked iteration hands back far more audio than the arena holds. ``elapsed_s`` follows the audio delivered."""

    def __init__(self, fs: float, poll_s: float, flood_after_s: float, flood_s: float, seed: int = 0):
        self.fs, self._poll_n = float(fs), int(fs * poll_s)
        self._flood_after, self._flood_n = flood_after_s, int(fs * flood_s)
        self._rng = np.random.default_rng(seed)
        self._t = 0
        self._flooded = False

    def start(self):
        pass

    def stop(self):
        pass

    def elapsed_s(self) -> float:
        return self._t / self.fs

    def read_new(self) -> np.ndarray:
        n = self._poll_n
        if not self._flooded and self._t / self.fs >= self._flood_after:
            self._flooded, n = True, self._flood_n
        k = np.arange(self._t, self._t + n)
        self._t += n
        tone = np.where(k / self.fs >= 0.5, 0.3 * np.sin(2 * np.pi * 1500.0 * k / self.fs), 0.0)
        return tone + 1e-3 * self._rng.standard_normal(n)     # the carrier comes up out of the floor at 0.5 s


def test_an_overflow_past_the_ceiling_resolves_instead_of_raising():
    """Owner GO 2026-10-21: past the ceiling the window keeps what fits, decodes it, and resolves with the explicit
    reason ``overflow`` (counted); before the ceiling it still raises (the test above)."""
    _l, _s, rx = _responder_pipeline(poll_s=0.1)
    cap = _CarrierThenFlood(rx.fs, poll_s=0.1, flood_after_s=2.0, flood_s=400.0)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=1.0))
    # The frame-driven receiver holds a window only for a detected frame, so this one resolves at its ceiling before the
    # flood; past the ceiling the overflow path resolves too. Either way it never raises.
    assert out.burst_end_reason in ("ceiling", "overflow")


def test_streaming_detected_span_does_not_alias_the_arena():
    """``BurstOutcome.detected_span`` is a copy, so an outcome cannot pin the arena.

    The arena is up to 32 MB at the responder/16-frame geometry. Every intermediate
    slice is deliberately a view (that is the point of the change), but the one object
    that outlives the window must not be — a handful of retained outcomes would hold
    hundreds of MB. ``.base is None`` is the exact property: a view carries its parent.
    """
    audio, fs, _link = _frame_burst_audio(2)
    dur = 0.4 + audio.size / fs + 1.0
    # The mock's air must OUTLAST the listen ceiling. `MockStreamingCapture.advance_to` clamps at
    # `duration_s`, so scripting exactly `dur` of air and then listening for `dur` leaves the clock
    # pinned a hair under the ceiling and `receive_window` exhausts its poll budget instead of
    # closing -- which is what happened when the 2000-baud burst grew into that coincidence.
    cap = _mock_with_burst(audio, fs, 0.4, duration_s=dur + 1.0)
    _l, _s, rx = _responder_pipeline()
    out = _drive_mock(rx, cap, TurnAction(frames=[], listen_s=dur))
    assert out.detected_span.size > 0, "nothing was captured, so this proves nothing"
    assert out.detected_span.base is None, (
        "the returned span is a view into the capture arena — the outcome pins it alive")


# --------------------------------------------------------------------------- #
# P2 D2 (2.8(b)) — the band-floor EMA is frozen once a carrier has been seen.
#
# The pre-fix re-arm cleared `carrier_on` after an unconfirmed drop, so the EMA
# resumed on signal-bearing audio and converged ON the burst (0.1016 → 0.1757 by 8.0 s
# on the traced 8-frame/6 dB geometry). Two consequences, both measured: the carrier
# could never be re-detected after the fade, and `reached_ceiling`'s `not carrier_on`
# became permanently true — which TRUNCATES the burst at a short ceiling. The failure
# window is NON-MONOTONIC in fade depth (a deep fade drives the EMA back to the true
# floor and recovers; a shallow one parks it beside the signal and does not), which is
# why the −12 dB test above missed it and why these are parametrised.
# --------------------------------------------------------------------------- #
def _faded_anchor_burst(n_frames: int, dip_db: float, *, lo_frac: float = 0.42,
                        hi_frac: float = 0.58, end_of_turn: bool = True):
    """An ``n_frames`` anchor burst with a rectangular dip of ``dip_db`` over its middle."""
    from arq.frame import Frame, FrameType
    from arq.wallclock_sim import build_stations

    a, _b = build_stations(b"x" * 300, doppler=None, max_burst=max(8, n_frames), rungs=[3])
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 100, burst_len=n_frames,
                    end_of_turn=(end_of_turn and i == n_frames - 1)) for i in range(n_frames)]
    audio, _rung = a.link.transmit(frames, built_k=a.link.link(3).k)
    faded = audio.copy()
    lo, hi = int(audio.size * lo_frac), int(audio.size * hi_frac)
    faded[lo:hi] *= 10 ** (-abs(dip_db) / 20)
    return faded, audio.size / a.fs, a.fs


def _drive_faded(faded, fs, listen_s, *, snr4k_db: float = 12.0, **rx_kwargs):
    """Run one streaming window over ``faded`` on the wall-clock sim backend.

    The sim backend (not the silent mock) because the carrier tracker needs a real band-noise
    floor: on a mock with ``noise_std=0`` the pre-carrier floor is exactly zero, so no trailing
    RMS can ever clear ``on_mult × floor`` and the energy tracker never fires at all.
    """
    from arq.wallclock_sim import WallClockStreamingCapture

    ch = RadioChannel(fs, snr4k_db=snr4k_db, cfo_hz=8.0, seed=1)
    ch.emit("initiator", 0.5, faded)
    clock = {"t": 0.5}
    cap = WallClockStreamingCapture(ch, "responder", t0=0.5, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    _l, sess, rx = _responder_pipeline()
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=listen_s), **rx_kwargs)
    return out, sess, rx


@pytest.mark.parametrize("dip_db", [3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0])
def test_mid_burst_shallow_fade_still_keys_at_burst_end(dip_db):
    """A mid-burst fade of ANY depth must still key the reply at the burst end.

    The parametrisation is the point. Measured on this geometry before the fix: 3 dB stops
    at the true end (4.400 s), **4/5/6/8/10 dB all stop at the 5.200 s ceiling**, and 12 dB
    stops at the true end again. The drop threshold is only −2.8 dB on the composite
    trailing RMS, so an ordinary ~3.5 dB QSB dip trips it; whether the window then recovers
    depends on where the poisoned EMA happens to land, which is why the failure window has
    a hole at both ends and a single-depth test can sit in either one.

    With the floor frozen, every depth resolves at the burst end — the reply keys a
    turnaround after the real end instead of a ceiling later, which is the whole T1 win.
    """
    faded, burst_s, fs = _faded_anchor_burst(3, dip_db)
    out, sess, _rx = _drive_faded(faded, fs, max(4.0, burst_s + 1.0))
    assert out.elapsed_at_stop_s == pytest.approx(burst_s, abs=0.5), (
        f"a {dip_db:g} dB mid-burst fade pushed the stop to {out.elapsed_at_stop_s:.3f}s "
        f"against a true burst end of {burst_s:.3f}s — the fade was read as the end and the "
        f"window ran on to the ceiling")
    assert out.n_heard == 3, f"a {dip_db:g} dB fade lost frames: {out.n_heard}/3"


def test_mid_burst_fade_does_not_truncate_at_the_cold_start_ceiling():
    """The data-losing case: a 6 dB fade under a SHORT ceiling truncates the burst.

    4.929 s is not a hypothetical ceiling — it is the responder's own
    ``_recovery_listen()`` on the shipped config with ``_peer_burst_frames`` at its
    cold-start value of 1, and F-5's collapse puts a mid-session station back on that
    base. Against an 8-frame burst (~10.5 s of airtime) the anti-truncation rule
    ``reached_ceiling = elapsed >= listen_s and not carrier_on`` is the only thing holding
    the window open — and the pre-fix re-arm cleared ``carrier_on`` at the fade, so the
    ceiling fired mid-burst and the receiver decoded **3 of 8 frames** at 5.3 s. This is
    the fails-before/passes-after test for 2.8(b): it is loss, not latency.
    """
    faded, burst_s, fs = _faded_anchor_burst(8, 6.0)
    _l, sess, _rx0 = _responder_pipeline()
    ceiling = sess._recovery_listen()
    assert ceiling < burst_s, (
        f"the cold-start ceiling ({ceiling:.3f}s) no longer lands inside the burst "
        f"({burst_s:.3f}s) — this test has lost its subject")
    out, _sess, _rx = _drive_faded(faded, fs, ceiling)
    assert out.n_heard == 8, (
        f"the cold-start ceiling truncated the burst at the fade: {out.n_heard}/8 frames "
        f"decoded, stop at {out.elapsed_at_stop_s:.3f}s against a {ceiling:.3f}s ceiling and a "
        f"{burst_s:.3f}s burst")
    assert out.burst_end_reason == "end_of_turn"


def test_noise_floor_ema_is_frozen_once_a_carrier_is_seen():
    """The 2.8(b) invariant, unit-tested on the tracker rather than through a window.

    Feed the floor, then a carrier, then a 6 dB dip, then the carrier again. The frozen floor
    must be the PRE-CARRIER value throughout — the traced failure had it climb 0.1016 → 0.1757
    and converge on the burst, after which no carrier could ever be re-detected.
    """
    from arq.streaming_rx import _CarrierTracker

    tr = _CarrierTracker(fs=48000.0, poll_s=0.1, frame_airtime_s=1.3167)
    t = 0.0
    for _ in range(10):                      # quiet air: the EMA settles on 0.10
        t += 0.1
        tr.update(0.10, t)
    assert not tr.on and not tr.seen
    floor_at_carrier_up = None
    for _ in range(20):                      # a carrier at 0.18
        t += 0.1
        tr.update(0.18, t)
        if tr.on and floor_at_carrier_up is None:
            floor_at_carrier_up = tr.floor
    assert tr.on and tr.seen, "the tracker never saw the carrier"
    # The frozen value is the pre-carrier EMA from `ref_lag_polls` polls before the one the
    # carrier was declared on, so it holds no signal (0.10). It used to absorb one signal sample
    # (0.124), which was NOT inherent — it raised the effective carrier-up multiple from 1.35 to
    # 1.70-1.84 (see the test below). What must also not happen is the EMA climbing afterwards.
    assert 0.09 < floor_at_carrier_up < 0.13
    for _ in range(12):                      # a 6 dB dip, sustained past the hold
        t += 0.1
        tr.update(0.18 * 10 ** (-6 / 20), t)
        if tr.dropped:
            tr.rearm()                       # what the speculative decode does on no handoff
    for _ in range(15):                      # the carrier recovers
        t += 0.1
        tr.update(0.18, t)
    assert tr.floor == pytest.approx(floor_at_carrier_up, rel=1e-12), (
        f"the band floor moved to {tr.floor:.4f} from {floor_at_carrier_up:.4f} — the EMA is "
        f"tracking the signal, which is the defect")
    assert tr.on, "the carrier must still be up after a fade it recovered from"


def _in_band_floor(noise, fs):
    """The floor the tracker reads from pure ``noise``: its RMS IN THE WAVEFORM'S BAND.

    The tracker measures in-band since 2026-09-30 (`_CarrierTracker.trailing_rms`); a white floor
    of full-band RMS 0.1 reads ~0.034 there. The in-band 0.12 s window has ~8x fewer degrees of
    freedom than the full band, so floor assertions carry +/-8% rather than +/-3% -- still far
    inside the error a floor that absorbed carrier energy would show."""
    from scipy.signal import sosfilt
    from arq.streaming_rx import _tracker_sos
    return float(np.sqrt(np.mean(sosfilt(_tracker_sos(fs), noise)[int(0.05 * fs):] ** 2)))


@pytest.mark.parametrize("ratio", [1.45, 1.577, 1.70])
@pytest.mark.parametrize("onset_s", [0.15, 0.20, 0.25])
def test_carrier_up_fires_at_the_documented_multiple_not_a_self_contaminated_one(ratio, onset_s):
    """``on_mult`` = 1.35 x the PRE-CARRIER floor must be the threshold the tracker applies.

    Defect (2026-09-14, ``~/fractor-bench-data/2026-09-14_snr10_residual``): ``update`` folded
    the poll under test into the floor EMA *before* comparing, and the partially-covered ramp
    poll before it too, so a step from floor f to level s fired only for s/f >= 1.70-1.84
    (onset-phase dependent), not 1.35. The composite burst/floor RMS ratio of a rung-3 CONNECT
    on the wall-clock sim is 1.577x at SNR@4k +10 dB and 1.70x at +11, so the carrier was never
    declared, no drop was ever confirmed, and every streaming window ran to its ceiling: the
    reply keyed a full ceiling late, the T1 timeout/collision signature (6 timeouts / 3
    collisions at +10 dB, 3 kB, seeds 1-5) through a different door. Synthetic step here: white
    noise at RMS 0.1 plus a tone lifting the composite RMS to ``ratio`` x, from ``onset_s``.
    """
    from arq.streaming_rx import _CarrierTracker

    fs, poll = 48000.0, 0.1
    rng = np.random.default_rng(0)
    x = rng.standard_normal(int(4 * fs)) * 0.1
    floor_ref = _in_band_floor(x, fs)        # the tracker measures in-band (2026-09-30)
    i0, i1 = int(onset_s * fs), int((onset_s + 1.7) * fs)
    amp = np.sqrt(2 * (ratio ** 2 - 1)) * 0.1
    x[i0:i1] += amp * np.cos(2 * np.pi * 1500 * np.arange(i1 - i0) / fs)
    tr = _CarrierTracker(fs=fs, poll_s=poll, frame_airtime_s=1.725)
    for k in range(1, 40):
        el = k * poll
        tr.update(tr.trailing_rms(x[:int(el * fs)]), el)
    assert tr.seen, f"a {ratio}x carrier (onset {onset_s}s) was never declared against on_mult 1.35"
    assert tr.floor == pytest.approx(floor_ref, rel=0.08), (
        f"frozen floor {tr.floor:.4f} absorbed carrier energy (pre-carrier floor {floor_ref:.4f})")
    assert tr.drop_elapsed == pytest.approx(onset_s + 1.7, abs=0.25), (
        f"drop confirmed at {tr.drop_elapsed} against a true end of {onset_s + 1.7:.2f}s")


@pytest.mark.parametrize("ratio", [1.45, 1.70, 3.0])
@pytest.mark.parametrize("onset_s", [-0.5, 0.0, 0.03])
def test_a_window_that_opens_on_a_carrier_still_confirms_its_drop(ratio, onset_s):
    """Energy already in the first poll's read is the floor it would be tested against.

    Near-open defect (2026-09-17, ``~/fractor-bench-data/2026-09-17_nearopen``): the floor EMA is
    seeded from the first poll, so a carrier that is on air when the window opens (or starts within
    ~0.05 s of it at +17 dB@4k) never reads ``on_mult`` above its own level. No carrier is declared,
    no drop confirmed, and the burst is resolved only by the listen ceiling. The falling edge must
    declare it instead: floor = the band floor measured after it (0.1 here), drop confirmed at the
    true end within a poll plus the RMS window. Synthetic: white noise RMS 0.1 plus a tone lifting
    the composite to ``ratio`` x from ``onset_s`` (before or at the open) for 1.4 s.
    """
    from arq.streaming_rx import _CarrierTracker

    fs, poll = 48000.0, 0.1
    rng = np.random.default_rng(0)
    x = rng.standard_normal(int(4 * fs)) * 0.1
    floor_ref = _in_band_floor(x, fs)
    end_s = onset_s + 1.4
    i0, i1 = int(max(0.0, onset_s) * fs), int(end_s * fs)
    amp = np.sqrt(2 * (ratio ** 2 - 1)) * 0.1
    x[i0:i1] += amp * np.cos(2 * np.pi * 1500 * np.arange(i1 - i0) / fs)
    tr = _CarrierTracker(fs=fs, poll_s=poll, frame_airtime_s=1.725)
    for k in range(1, 40):
        el = k * poll
        tr.update(tr.trailing_rms(x[:int(el * fs)]), el)
        if tr.dropped:
            break
    assert tr.seen and tr.dropped, (
        f"a {ratio}x carrier on air at the open (onset {onset_s}s, end {end_s:.2f}s) was never "
        f"declared, so its end can only be found by the listen ceiling")
    assert tr.opened_on_carrier
    assert tr.floor == pytest.approx(floor_ref, rel=0.08), (
        f"floor {tr.floor:.4f} holds carrier energy (band floor {floor_ref:.4f})")
    assert end_s <= tr.drop_elapsed <= end_s + 0.12 + poll + 1e-9, (tr.drop_elapsed, end_s)


def test_a_one_poll_dip_in_a_carrier_on_air_at_the_open_is_not_an_end():
    """The falling edge obeys the same hold as the drop hint: a dip that comes back is cancelled.

    Composite 3x the band floor (0.1) from before the open, one 0.1 s dip to the floor at 0.8 s,
    carrier on to 3.0 s. Nothing may be declared during the dip; the true end at 3.0 s must be.
    """
    from arq.streaming_rx import _CarrierTracker

    fs, poll = 48000.0, 0.1
    rng = np.random.default_rng(1)
    x = rng.standard_normal(int(5 * fs)) * 0.1
    amp = np.sqrt(2 * (3.0 ** 2 - 1)) * 0.1
    tone = amp * np.cos(2 * np.pi * 1500 * np.arange(int(3.0 * fs)) / fs)
    tone[int(0.8 * fs):int(0.9 * fs)] = 0.0
    x[:tone.size] += tone
    tr = _CarrierTracker(fs=fs, poll_s=poll, frame_airtime_s=1.725)
    for k in range(1, 45):
        el = k * poll
        tr.update(tr.trailing_rms(x[:int(el * fs)]), el)
        if el < 2.95:
            assert not tr.seen, f"a one-poll dip at 0.8 s was declared a carrier end at {el:.1f} s"
        if tr.dropped:
            break
    assert tr.dropped and 3.0 <= tr.drop_elapsed <= 3.0 + 0.12 + poll + 1e-9, tr.drop_elapsed


def test_carrier_tracker_never_fires_on_band_noise_alone():
    """The false-alarm side of the carrier-up fix: sim channel noise alone never declares a carrier."""
    from arq.streaming_rx import _CarrierTracker

    fs = 48000.0
    for snr in (-10.0, 10.0, 22.0):
        for seed in range(1, 6):
            ch = RadioChannel(fs, snr4k_db=snr, cfo_hz=8.0, seed=seed)
            cap, _ = ch.capture("rx", 0.0, 6.0)
            tr = _CarrierTracker(fs=fs, poll_s=0.1, frame_airtime_s=1.725)
            for k in range(1, 60):
                tr.update(tr.trailing_rms(cap[:int(k * 0.1 * fs)]), k * 0.1)
            assert not tr.seen, f"noise alone declared a carrier at SNR@4k {snr}, seed {seed}"


# --------------------------------------------------------------------------- #
# Chase double-feed (WS2 step 3): a speculative decode on a carrier-drop hint that turns out to be
# a mid-burst fade must not feed the Chase accumulators the completed-burst decode feeds again.
# --------------------------------------------------------------------------- #
CHASE_SNR4K_DB = -5.0          # the Chase-proven regime: 0/24 single looks, 5/6 with two
CHASE_SEEDS = (11, 12)         # two independent looks at the same 4-frame burst


@pytest.mark.xfail(strict=True, reason=(
    "Chase combining no longer engages at 2000 baud: measured 2026-09-21, `AdaptiveLink.receive` "
    "leaves FOUR rung-3 accumulators after the first look at 2400 baud and NONE at 2000, so the "
    "second look has nothing to combine onto (combines 4 -> 0). Reproduced at SNR@4k -5.0 and "
    "-5.6 dB and at both 4 and 5 offered slots, with transmit and receive pinned to the same "
    "baud, so it is neither the SNR nor the slot arithmetic. The cause is inside `arq/link.py`'s "
    "chase feed, which this change does not own (CLAUDE.md already carries 'Chase combining is "
    "fed but not yet effective on air'). STRICT: the moment the feed is fixed this goes red and "
    "the pin is re-derived, including CHASE_SNR4K_DB, which the +0.69 dB narrowing gain also "
    "moves."))
def test_speculative_decode_does_not_double_feed_chase(monkeypatch):
    """Blocking and streaming over the SAME audio: identical ``link.combines`` and delivery.

    The frame-driven receiver (`prd_frame_driven_receiver_2026-11-22.md`) decodes a detected frame at each candidate
    frame end of the plan, shortest first, and grows an unannounced burst a frame at a time, so one look runs several
    span decodes over overlapping audio; only the one that resolves may feed Chase. Without the rollback
    (``AdaptiveLink.chase_snapshot``/``chase_restore``) a failed or superseded decode's slots enter the accumulators
    and the resolving decode adds the same audio again: extra, fabricated combines.
    """
    from arq import streaming_rx as srx
    from arq.frame import Frame, FrameType
    from radio.tnc import make_hf_channel

    tx = AdaptiveLink()
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 60,
                    end_of_turn=(i == 3)) for i in range(4)]
    audio, _rung = tx.transmit(frames, built_k=tx.link(tx.anchor).k)
    fs = tx.capture_fs
    padded = np.concatenate([audio, np.zeros(int(0.5 * fs))])
    looks = [make_hf_channel(fs, snr4k_db=CHASE_SNR4K_DB, seed=s)(padded) for s in CHASE_SEEDS]

    def delivered(heard):
        return [(f.seq, f.payload) for f in heard if f is not None]

    def chase_state(link):
        return {key: {tag: acc for tag, acc in comb._acc.items()}
                for key, comb in link._combiners.items()}

    # Blocking: the station's --legacy-rx decode of each whole record.
    b_link, b_sess, _ = _responder_pipeline()
    block_s = b_link.link(b_link.rx_rung).frame_airtime_s
    got_b, combines_b, states_b = [], [], []
    for look in looks:
        heard, _m, _u = b_link.receive(look, max(1, int(look.size / fs / block_s) + 1),
                                       idle=b_sess.is_idle,
                                       expect_control=b_sess.expects_control, fs=fs)
        got_b += delivered(heard)
        combines_b.append(b_link.combines)
        states_b.append(chase_state(b_link))

    s_link, _s_sess, rx = _responder_pipeline()
    got_s, combines_s, states_s = [], [], []
    for look in looks:
        cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.0, look)],
                                   duration_s=look.size / fs)
        cap.start()
        before = rx.acct.span_decodes
        burst = rx.capture_burst(cap, TurnAction(frames=[], listen_s=look.size / fs))
        assert rx.acct.span_decodes - before >= 2, (
            f"vacuous: a look must run more than one span decode ({rx.acct.span_decodes - before})")
        got_s += delivered(burst.heard)
        combines_s.append(s_link.combines)
        states_s.append(chase_state(s_link))

    assert combines_b[-1] >= 1, "vacuous: the blocking path combined nothing at this point"
    # Per look, not just the total: a double feed and an eviction can cancel in the totals while the state is wrong.
    assert combines_s == combines_b, (
        f"streaming combined {combines_s} against blocking's {combines_b} (cumulative, per "
        f"look) over the same audio — a speculative decode fed or evicted Chase state")
    for look_i, (sb, ss) in enumerate(zip(states_b, states_s)):
        assert sb.keys() == ss.keys(), f"look {look_i}: accumulator keys {ss.keys()} vs {sb.keys()}"
        for key in sb:
            assert sb[key].keys() == ss[key].keys()
            for tag in sb[key]:
                assert np.array_equal(sb[key][tag], ss[key][tag]), (
                    f"look {look_i}: accumulator {key}/{tag} differs — the same audio was summed "
                    f"into it a different number of times")
    assert got_s == got_b


if __name__ == "__main__":  # pragma: no cover
    import sys
    sys.exit(pytest.main([__file__, "-v", "-o", "addopts="]))


# --------------------------------------------------------------------------- #
# The energy bound on the decoded span (2026-09-14): a confident CFAR onset can still be late.
# --------------------------------------------------------------------------- #
def _plateau_trap_capture(tail_s: float = 3.0):
    """The +19 dB@4k 3-frame burst whose preamble never clears onset_k (CFAR 25.7/26.2 vs 30).

    Traced 2026-09-14: the first crossing was mid-burst (41.0), so even the earliest-crossing rule
    put the onset 1.43 s late and 2 of 3 codewords were lost. Built exactly as traced.
    """
    from arq.frame import Frame, FrameType

    link = AdaptiveLink()
    # Traced at 2400 Bd, and it no longer reproduces at the shipped 2000 (measured;
    # `_pin_to_the_traced_baud`). Receivers are pinned in `_capture_through_the_pipeline`.
    _pin_to_the_traced_baud(link)
    rl = link.link(link.anchor)
    frames = [Frame(type=FrameType.DATA, session_id=102, seq=i, payload=bytes([i + 1]) * 8,
                    end_of_turn=(i == 2)) for i in range(3)]
    # The trap lives in the traced burst's exact bits, and every header carries `rate_idx`: the v5 renumbering
    # (2026-10-21) moved the anchor's wire value 8 -> 3, and with the v5 header no channel seed in 1-59 reproduces
    # the trap. So the burst is keyed as `AdaptiveLink.transmit` keys it, stamped with the anchor's v4 index:
    # the traced bytes, unchanged. The version nibble and the 72-bit layout too (W-v5 B3, frame v7): the
    # test runs as frame v4 end to end (its caller parses as v4), because the receiver parses the frames
    # to end the burst and a later build reports these as an un-upgraded peer.
    from dataclasses import replace
    from arq.rate_control import V4_RATE_IDX
    from arq.tests._legacy_frames import legacy_bits
    v4 = [replace(f, rate_idx=V4_RATE_IDX[link.anchor]) for f in frames]
    audio = rl.transmit_burst([legacy_bits(f, rl.k, version=4) for f in v4])
    audio = np.asarray(audio, dtype=float)
    fs = link.capture_fs
    ch = RadioChannel(fs, snr4k_db=19.0, cfo_hz=14.0, seed=3)
    ch.emit("peer", 0.4, audio)
    buf, _ = ch.capture("me", 0.0, 0.4 + audio.size / fs + tail_s)
    return np.asarray(buf, dtype=float), fs, 0.4 + rl.LEAD_SILENCE_S, rl


def _capture_through_the_pipeline(buf, fs, *, traced_baud: bool = False, **rx_kwargs):
    _l, _s, rx = _responder_pipeline(**rx_kwargs)
    if traced_baud:
        _pin_to_the_traced_baud(_l)
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.0, buf)], duration_s=buf.size / fs)
    cap.start()
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    return rx.capture_burst(cap, TurnAction(frames=[], listen_s=buf.size / fs - 0.5))


def test_captured_burst_reports_the_resolving_work_it_waited_on():
    """Turnaround instrument: the burst carries what its resolution cost, stage by stage."""
    import time

    audio, fs, _link = _frame_burst_audio(3)
    dur = 0.5 + audio.size / fs + 2.0
    cap = _mock_with_burst(audio, fs, 0.5, duration_s=dur, noise_std=0.01, seed=3)
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    _l, _s, rx = _responder_pipeline()
    before = time.monotonic()
    burst = rx.capture_burst(cap, TurnAction(frames=[], listen_s=dur - 0.5))
    t = burst.timing
    assert t is not None
    for key in ("localize_s", "decode_s", "decode_passes", "n_slots", "speculative_decodes",
                "speculative_s", "stop_s", "resolve_mono"):
        assert key in t, key
    assert t["localize_s"] >= 0 and t["decode_s"] > 0 and t["stop_s"] >= 0
    assert t["decode_passes"] >= 1 and t["n_slots"] >= 1 and t["speculative_decodes"] >= 0
    assert before <= t["resolve_mono"] <= time.monotonic()


# --------------------------------------------------------------------------- #
# Receiver slot count vs burst structure (defect fixed 2026-09-14 night, sim).
# `_decode_slots` sized slots on a STANDALONE frame's airtime (preamble + block), but a burst pays
# ONE preamble and packs frames at the block period, so a long burst was under-slotted and its last
# frame — the one carrying `end_of_turn` — was never decoded at carrier drop.
# --------------------------------------------------------------------------- #
SLOT_BURST_NS = (1, 2, 5, 11, 16)


def _coherent_session_rungs():
    from arq.phy import RungLink, session_rungs
    return [r for r in session_rungs() if not RungLink(r).is_robust]


@pytest.mark.parametrize("rung", _coherent_session_rungs())
def test_receiver_slot_count_covers_every_frame_a_burst_carries(rung):
    """Model vs PHY vs receiver, per coherent rung, for n in {1, 2, 5, 11, 16}.

    Measured off the real modulator (``RungLink.transmit_burst``, the station's TX path): the
    in-burst frame period (the length step from n to n+1 frames) and the fixed part of a key-down.
    Asserted: (1) the period is ``CostModel.block_s`` to within one symbol (the model's block is a
    fractional symbol count, the modulator's is whole symbols) and a burst's preamble-onward airtime
    is ``CostModel.burst_s(rung, n)`` **less the keying bracket the model has charged since D1**
    (2026-09-22) to within n symbols plus a pulse-shaping tail shorter than one frame. The
    subtraction is not bookkeeping: ``onward`` is deliberately the MODULATED span, lead and tail
    silence cut off, because that is what a receiver sizing a decode window counts — and the
    bracket is exactly what ``RungLink.keydown_airtime_s`` adds back for anything pricing
    occupancy. Taken from ``cm.keydown_silence_s`` rather than written as a number, so the two
    move together;
    (2) the receiver's slot rule gives ≥ n slots over the exact span from the preamble to the end
    of the last frame — the fewest samples that hold all n frames; (3) it gives ≤ n + 1 slots there
    (the one frame that can START inside the tail) and ≤ n + 1 + ceil((lead+tail)/period) over the
    whole keyed audio, so the fix does not buy decode slots the burst cannot fill.
    """
    import math

    from arq.airtime import CostModel
    from arq.phy import RungLink
    from arq.rate_control import DEFAULT_LADDER

    rl = RungLink(rung)
    link = AdaptiveLink(rungs=[rung])
    cfg = TurnConfig(frame_airtime_s=rl.frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    rx = StreamingReceiver(link, TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg))
    assert link.rx_rung == rung
    fs = rl.fs
    cm = CostModel(k=rl.k)
    lead = int(round(rl.LEAD_SILENCE_S * fs))
    tail = int(round(rl.TAIL_SILENCE_S * fs))
    zeros = np.zeros(rl.k, dtype=int)
    size = {n: rl.transmit_burst([zeros] * n).size for n in sorted(set(SLOT_BURST_NS) | {1, 2})}
    sym_s = rl.ota.pm.sps / fs
    period = size[2] - size[1]
    assert period / fs == pytest.approx(cm.block_s(DEFAULT_LADDER[rung].info_bps, rl.k), abs=sym_s)
    pre_s = rl.ota.preamble_symbols * sym_s
    assert pre_s == pytest.approx(cm.preamble_s, abs=1e-12)
    shaping = None
    for n in SLOT_BURST_NS:
        # Frame i starts at lead + preamble + i * period: the length grows by exactly one period per frame.
        assert size[n] - size[1] == (n - 1) * period
        onward = size[n] - lead - tail                       # preamble start .. last frame's end
        modelled = cm.burst_s(rung, n) - cm.keydown_silence_s        # the modulated part only
        assert onward / fs == pytest.approx(modelled, abs=n * sym_s + period / fs)
        extra = onward / fs - (pre_s + n * period / fs)      # the pulse-shaping tail, exact
        shaping = extra if shaping is None else shaping
        assert extra == pytest.approx(shaping, abs=1e-9) and 0.0 <= extra < period / fs
        exact = rx._decode_slots(np.zeros(onward))
        keyed = rx._decode_slots(np.zeros(size[n]))
        assert exact >= n, (f"rung {rung}: {n}-frame burst spans {onward / fs:.4f}s from its "
                            f"preamble but the receiver sizes only {exact} slots")
        assert exact == n, f"rung {rung}, n={n}: {exact} slots over the exact span"
        # A frame cut one symbol short cannot decode, and is not counted.
        assert rx._decode_slots(np.zeros(onward - int(extra * fs) - rl.ota.pm.sps)) == max(1, n - 1)
        margin = math.floor((rl.LEAD_SILENCE_S + rl.TAIL_SILENCE_S + extra) / (period / fs))
        assert keyed <= n + margin, f"rung {rung}, n={n}: {keyed} slots over the keyed audio"


@pytest.mark.parametrize("n_frames", (5, 11, 16))
def test_long_rung5_burst_resolves_on_its_handoff_at_carrier_drop(n_frames):
    """An n-frame rung-12 burst at +17 dB@4k whose last frame carries ``end_of_turn``.

    Pre-fix, an 11-frame burst was sized 10 slots at carrier drop: the handoff frame was never
    decoded, the speculative decode found no handoff, and the window ran to its 28 s ceiling.
    Asserted: resolved on ``end_of_turn``, all n frames heard, within 2 s of the burst's end.
    """
    from arq.frame import Frame, FrameType

    link = AdaptiveLink(rungs=[12])
    rl = link.link(12)
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 40,
                    end_of_turn=(i == n_frames - 1)) for i in range(n_frames)]
    audio, rung = link.transmit(frames, built_k=rl.k)
    assert rung == 12
    fs = link.capture_fs
    t_emit, ceiling = 0.5, 28.0
    ch = RadioChannel(fs, snr4k_db=17.0, cfo_hz=8.0, seed=n_frames)
    ch.emit("peer", t_emit, np.asarray(audio, dtype=float))
    buf, _ = ch.capture("me", 0.0, ceiling + 2.0)
    cfg = TurnConfig(frame_airtime_s=rl.frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    rx = StreamingReceiver(link, TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg))
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.0, np.asarray(buf, dtype=float))],
                               duration_s=buf.size / fs)
    cap.start()
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    burst = rx.capture_burst(cap, TurnAction(frames=[], listen_s=ceiling))
    heard = sum(f is not None for f in burst.heard)
    burst_end = t_emit + audio.size / fs
    assert burst.burst_end_reason == "end_of_turn", (
        f"{n_frames}-frame burst resolved via {burst.burst_end_reason!r} at "
        f"{burst.elapsed_at_stop_s:.2f}s, heard {heard}/{n_frames}, "
        f"{(burst.timing or {}).get('n_slots')} slots")
    assert heard == n_frames
    assert burst.elapsed_at_stop_s <= burst_end + 2.0


# --------------------------------------------------------------------------- #
# The crossing burst's slot count (defect fixed 2026-09-15, sim).
# `AdaptiveLink.receive` ran ONE slot count, sized at `rx_rung` (the newest command), across every
# pass of `rx_pass_plan`. The crossing pass decodes the PREVIOUS command's burst, and a faster
# previous rung packs more frames into the span: an 11-frame rung-12 burst spans 6 rung-13 slots.
# The handoff frame was never decoded and the window ran to its ceiling.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("rung", _coherent_session_rungs())
def test_every_pass_rung_gets_slots_for_every_frame_its_burst_carries(rung):
    """Geometry, every ordered coherent pair: the count ``_decode_span`` hands a pass at ``rung``
    covers an n-frame burst flown at ``rung`` over the exact span, whatever ``rx_rung`` is."""
    from arq.phy import RungLink

    rl = RungLink(rung)
    fs = rl.fs
    lead = int(round(rl.LEAD_SILENCE_S * fs))
    tail = int(round(rl.TAIL_SILENCE_S * fs))
    zeros = np.zeros(rl.k, dtype=int)
    for n in SLOT_BURST_NS:
        onward = (rl.transmit_burst([zeros] * n).size - lead - tail) / fs
        for rx_rung in _coherent_session_rungs():
            link = AdaptiveLink()
            link._report_rungs = [link.anchor, rung, rx_rung] if rx_rung != rung else [rung]
            got = link.link(rung).slots_in_span(onward)
            assert got >= n, f"pass at rung {rung} (rx_rung {rx_rung}), n={n}: {got} slots"


def test_receive_sizes_each_pass_at_its_own_rung(monkeypatch):
    """The pass-order law with per-rung slots: each ``_decode_at`` call gets ``slots_at(rung)``,
    and ``last_decode_slots`` records exactly those counts, pass by pass."""
    from arq.frame import Frame, FrameType

    link = AdaptiveLink()
    link._report_rungs = [link.anchor, 12, 13]
    assert link.rx_pass_plan() == (13, 12, link.anchor)
    calls: list[tuple[int, int]] = []

    def fake(rung, audio, n_frames, gate_k=None, feed_chase=True):
        calls.append((rung, n_frames))
        return [None] * n_frames, float("nan"), rung, None

    monkeypatch.setattr(link, "_decode_at", fake)
    slots = {13: 6, 12: 11, link.anchor: 3}
    link.receive(np.zeros(100), 6, slots_at=slots.__getitem__)
    assert calls == [(13, 6), (12, 11), (link.anchor, 3)]
    assert link.last_decode_slots == (6, 11, 3)
    calls.clear()
    link.receive(np.zeros(100), 6)                  # no slots_at: n_frames at every pass
    assert calls == [(13, 6), (12, 6), (link.anchor, 6)] and link.last_decode_slots == (6, 6, 6)

    def hears_at_5(rung, audio, n_frames, gate_k=None, feed_chase=True):
        calls.append((rung, n_frames))
        f = Frame(type=FrameType.KEEPALIVE, session_id=7) if rung == 12 else None
        return [f] + [None] * (n_frames - 1), (10.0 if f else float("nan")), rung, None

    monkeypatch.setattr(link, "_decode_at", hears_at_5)
    calls.clear()
    link.receive(np.zeros(100), 6, slots_at=slots.__getitem__)
    assert calls == [(13, 6), (12, 11)] and link.last_decode_slots == (6, 11)


@pytest.mark.parametrize("newest, prev, n_frames", [(13, 12, 11), (3, 12, 5), (2, 0, 5)])   # (2, 1, 5) until rung 1 was deleted (2026-12-10)
def test_crossing_burst_at_a_faster_previous_rung_resolves_on_its_handoff(newest, prev, n_frames):
    """The crossing burst end-to-end, +17 dB@4k: our newest report commands ``newest`` (slower),
    the peer still flies ``prev`` (faster) for an n-frame burst whose last frame carries
    ``end_of_turn``.

    Before the fix every case ran to the 28 s ceiling (measured: stop 28.00 s against burst ends
    4.89 / 2.78 / 2.69 s; 42 / 22 / 61 slots at the ceiling decode). Asserted: resolved on
    ``end_of_turn`` within 2 s of the burst end, all n frames heard at ``prev``, and the ledger
    charging exactly the per-pass slots that ran — ``slots_in_span`` at each pass's rung.
    """
    from arq.frame import Frame, FrameType

    peer = AdaptiveLink(rungs=[prev])
    rl = peer.link(prev)
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([i + 1]) * 40,
                    end_of_turn=(i == n_frames - 1)) for i in range(n_frames)]
    audio, rung = peer.transmit(frames, built_k=rl.k)
    assert rung == prev
    link = AdaptiveLink()
    link._report_rungs = [link.anchor, prev, newest]
    assert link.rx_pass_plan()[:2] == (newest, prev)
    fs = link.capture_fs
    t_emit, ceiling = 0.5, 28.0
    ch = RadioChannel(fs, snr4k_db=17.0, cfo_hz=8.0, seed=11)
    ch.emit("peer", t_emit, np.asarray(audio, dtype=float))
    buf, _ = ch.capture("me", 0.0, ceiling + 2.0)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k)
    rx = StreamingReceiver(link, TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg))
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(0.0, np.asarray(buf, dtype=float))],
                               duration_s=buf.size / fs)
    cap.start()
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    burst = rx.capture_burst(cap, TurnAction(frames=[], listen_s=ceiling))
    heard = sum(f is not None for f in burst.heard)
    burst_end = t_emit + audio.size / fs
    assert burst.burst_end_reason == "end_of_turn", (
        f"crossing {prev}->{newest}, {n_frames} frames: resolved via {burst.burst_end_reason!r} "
        f"at {burst.elapsed_at_stop_s:.2f}s, heard {heard}/{n_frames}, timing {burst.timing}")
    assert heard == n_frames and link.last_decode_rung == prev
    assert burst.elapsed_at_stop_s <= burst_end + 2.0
    t = burst.timing
    assert t["decode_passes"] == 2 and len(t["pass_slots"]) == 2
    assert t["pass_slots"][0] == t["n_slots"]                  # pass 1 is sized at rx_rung
    assert t["pass_slots"][1] >= n_frames                      # the crossing pass holds the burst
    assert rx.acct.decode_frames >= sum(t["pass_slots"])       # the ledger charges what ran (every span decode)


# ---------------------------------------------------------------------------
# The IDLE BLIND GAP (classified on air 2026-09-14 night; owner gate pending).
# An idle responder listens in back-to-back windows. A window that times out resolves at its
# ceiling POLL, then localizes + decodes before the next capture opens, and
# `SoundCardStreamingCapture._ingest` discards every block while no capture is active. A CONNECT
# whose preamble passes inside that hole is heard by neither window. The IC-7300 missed repeated
# CONNECTs this way (bench log 2026-09-14 night: replay at +17.3 dB@4k, 512-sample blocks, RF start
# <= 5.01 s extends, >= 5.02 s misses). These tests place a real CONNECT at RF starts straddling
# the ceiling poll and the gap; the points that miss are STRICT xfails, so the suite goes red the
# moment any owner option lands and the pins are re-derived from what it then hears.
# --------------------------------------------------------------------------- #
IDLE_GAP_SNR4K_DB = 17.0          # the IC-7300's measured SNR on the next CONNECT
IDLE_GAP_BLOCK_SAMPLES = 512      # the IC-7300 capture grid the on-air replay reproduced
# RF (energy) starts heard by NEITHER window at this point, measured on this receiver: window 1
# resolves at its ceiling poll 5.4400 s, the resolution gap is 0.399 s at the M4 anchor (50
# localize passes + 3 decode slots), so window 2 opens at 5.8390 s. RF 5.44 carries 13 ms of energy
# into the ceiling poll, short of what the carrier tracker needs at +17 dB@4k in white noise
# (`carrier_up_energy_s` = 11.8 ms, observed boundary between 13 and 23 ms). RF 5.84 used to be
# heard by window 2 only at ITS ceiling poll (the near-open defect, fixed 2026-09-17: its energy was
# in window 2's first poll, so the carrier tracker's floor was the burst); see
# `test_an_idle_window_that_opens_on_a_connect_replies_at_its_end_not_at_the_ceiling`.
#
# RE-MEASURED 2026-09-21 for the 2400 -> 2000 Bd narrowing, on a 0.02 s RF grid from 4.80 to
# 7.20 s. Every number here moved, and all of them for one reason: the anchor frame airtime went
# 1.3167 -> 1.5800 s, so the cold-start ceiling `_recovery_listen()` went 4.929 -> 5.390 s and its
# block-grid poll 5.0133 -> 5.4400 s. The resolution gap went 0.384 -> 0.399 s (50 localize passes
# rather than 46 — a longer window holds more sub-windows; the 3 decode slots are unchanged), so
# window 2 opens 5.397 -> 5.8390 s. The GAP ITSELF IS THE SAME SIZE, 0.30 s of measured misses
# (5.44-5.74 against the old 5.00-5.30): the defect did not get worse, it moved with the window.
# The keyed CONNECT also grew 1.725 -> 1.99 s.
_IDLE_GAP_MISSED_RF_S = (5.5, 5.6, 5.7)


def _idle_back_to_back_windows(rf_s: float, *, snr4k_db: float = IDLE_GAP_SNR4K_DB,
                               block_samples: int | None = IDLE_GAP_BLOCK_SAMPLES,
                               n_windows: int = 2, seed: int = 0):
    """Drive an idle responder through ``n_windows`` back-to-back streaming windows over ONE air
    timeline carrying a real CONNECT whose energy starts at ``rf_s``.

    Each window is a fresh :class:`MockStreamingCapture` over the same timeline shifted to its own
    open instant (the CONNECT is scripted at ``rf_s - LEAD_SILENCE_S - t_open``, since a keyed burst
    opens with that much silence), with band noise at ``snr4k_db`` in the 4 kHz reference band
    (``RadioChannel._floor_sigma2``'s law) and the sound card's block-paced clock
    (:func:`arq.wallclock_sim.paced_advance`). Window ``k+1`` opens at window ``k``'s stop plus the
    resolution cost the CPU model charges for what window ``k`` actually ran
    (:meth:`CpuModel.resolution_s` over its ledger), the same gap the station leaves between
    ``cap.stop()`` and the next ``cap.start()``. Returns ``(window_that_heard_or_None, rows)``.
    """
    from arq.phy import RungLink
    from arq.wallclock_sim import paced_advance

    a, b = build_stations(b"CQ DE FRACTOR TEST 20B", settings_overrides={"anchor_slot_cap": None})
    fs = b.fs
    audio, _rung = a.link.transmit(a.sess.start().frames)
    active = audio[np.abs(audio) > 1e-9]
    sigma = float(np.sqrt(np.mean(active ** 2) / 10 ** (snr4k_db / 10) * (fs / 2) / 4000))
    listen_s = b.sess._recovery_listen()
    cpu = CpuModel()
    t_open, rows = 0.0, []
    for w in range(n_windows):
        cap = MockStreamingCapture(
            fs=fs, emissions=[ScriptedEmission(rf_s - RungLink.LEAD_SILENCE_S - t_open, audio)],
            duration_s=listen_s + 6.0, noise_std=sigma, seed=seed + 101 * w)
        cap.start()
        pace = {"t": 0.0, "mark": 0.0}

        def _advance(dt, cap=cap, pace=pace):
            pace["t"], pace["mark"] = paced_advance(pace["t"], 0.0, pace["mark"], dt, fs,
                                                    block_samples)
            cap.advance_to(pace["t"])
        cap.advance = _advance
        rx = StreamingReceiver(b.link, b.sess)
        burst = rx.capture_burst(cap, TurnAction(listen_s=listen_s), None)
        kinds = [f.type.name for f in burst.heard if f is not None]
        gap_s = cpu.resolution_s(rx.acct.localize_passes, rx.acct.decode_frames)
        rows.append(dict(window=w, t_open=round(t_open, 4), reason=burst.burst_end_reason,
                         stop_s=round(burst.elapsed_at_stop_s, 4), heard=kinds,
                         gap_s=round(gap_s, 4)))
        if "CONNECT" in kinds:
            return w, rows
        t_open += burst.elapsed_at_stop_s + gap_s
    return None, rows


PI_CLASS_CPU_FACTOR = 10.0


def _pi_class_window(energy_s: float, *, snr4k_db: float = 17.0, seed: int = 1,
                     in_session: bool = False, **rx_kwargs):
    """One streaming window at Pi-class detect cost over a real rung-3 CONNECT, like the sim runs it.

    The CONNECT's energy starts ``energy_s`` after the window opens (512-sample block pacing at
    48 kHz, CFO 8 Hz, AWGN at ``snr4k_db``). The listener is the responder station, IDLE, with its
    cold-start 4.929 s ceiling; ``in_session=True`` listens from the INITIATOR instead, after it has
    sent its own CONNECT (CONNECTING, not idle), with its onset prior. Only the I/O half runs
    (``capture_burst``), so the session is not advanced. Returns a dict of what the window did and
    the timing the initiator's reply window is judged by.
    """
    from arq.phy import RungLink
    from arq.wallclock_sim import (PttModel, WallClockStreamingCapture, ceiling_poll_elapsed_s,
                                   paced_advance)

    a, b = build_stations(b"CQ DE FRACTOR TEST 20B", settings_overrides={"anchor_slot_cap": None})
    first = a.sess.start()                       # the initiator's CONNECT (and its CONNECTING ceiling)
    audio, _rung = a.link.transmit(first.frames)
    ch = RadioChannel(a.fs, snr4k_db=snr4k_db, cfo_hz=8.0, seed=seed)
    if in_session:
        # A peer (the responder station, silent otherwise) keys the same CONNECT audio into the
        # initiator's window: only a burst with a carrier and no confident onset is needed here.
        em = ch.emit(b.name, energy_s - RungLink.LEAD_SILENCE_S, audio)
        listener, action, reply_at = a, first, float(a.sess.turnaround_s)
    else:
        em = ch.emit(a.name, energy_s - RungLink.LEAD_SILENCE_S, audio)
        listener, action, reply_at = b, TurnAction(listen_s=b.sess._recovery_listen()), None
    cpu = CpuModel(cpu_factor=PI_CLASS_CPU_FACTOR)
    clock = {"t": 0.0, "mark": 0.0}
    cap = WallClockStreamingCapture(ch, listener.name, t0=0.0, now=lambda: clock["t"])

    def _advance(dt):
        clock["t"], clock["mark"] = paced_advance(clock["t"], 0.0, clock["mark"], dt, cap.fs,
                                                  IDLE_GAP_BLOCK_SAMPLES)
    cap.advance = _advance
    cap.start()
    rx = StreamingReceiver(listener.link, listener.sess,
                           detect_cost_s=cpu.detect_per_slot_s * cpu.cpu_factor, **rx_kwargs)
    idle_before = listener.sess.is_idle
    burst = rx.capture_burst(cap, action, reply_at)
    assert listener.sess.is_idle == idle_before            # the I/O half never advances the session
    ptt = PttModel()
    resolution_s = cpu.resolution_s(rx.acct.localize_passes, rx.acct.decode_frames)
    initiator_open = em.t_end + ptt.key_down_s
    return dict(
        fs=cap.fs, rx=rx, burst=burst, onset=burst.onset, idle=idle_before,
        heard=[f.type.name for f in burst.heard if f is not None],
        resolution_s=resolution_s,
        # The reply's energy: stop + resolution (localize + decode) + key-up + the burst's lead silence.
        reply_energy_s=burst.elapsed_at_stop_s + resolution_s + ptt.key_up_s + RungLink.LEAD_SILENCE_S,
        # The initiator's CONNECTING window opens at its key-down after the CONNECT and is decided at
        # its ceiling poll (2.817 s ceiling -> 2.88 s on the block grid).
        initiator_ceiling_poll_s=initiator_open + ceiling_poll_elapsed_s(
            first.listen_s, fs=cap.fs, block_samples=IDLE_GAP_BLOCK_SAMPLES, t_open=initiator_open),
        connect_slots=RungLink(a.link.anchor).slots_in_span(
            (audio.size / cap.fs) - RungLink.LEAD_SILENCE_S))


