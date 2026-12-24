"""The detected ACK in the turn protocol (``prd_ack_ir_2026-09-29.md`` step 2, behind a flag).

The session half of the design, driven station against station with no PHY: the receiving end
marks an acknowledgement-only reply to be keyed as a code, and the sending end hears ONLY the code
and reconstructs the acknowledgement. The properties are the design's falsifiers in miniature:
bytes are never lost or corrupted by a detected ACK -- lost, false or wrong-tag -- and the
default (flag off) is untouched (``test_turn.py`` passes unchanged).
"""
from __future__ import annotations

import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.turn import CAP_DETECTED_ACK, TurnConfig, TurnRole, TurnSession

MSG = bytes(range(256)) * 12          # ~3 kB, many chunks, several bursts


def _pair(a_dack=True, b_dack=True, cfg=None, data=MSG):
    cfg = cfg or TurnConfig()
    return (TurnSession(TurnRole.INITIATOR, data=data, session_id=9, config=cfg,
                        compress=False, detected_ack=a_dack),
            TurnSession(TurnRole.RESPONDER, session_id=9, config=cfg, detected_ack=b_dack))


def run(A, B, *, drop=None, false_ack=None, retag=False, snr=lambda step: 3.0,
        snr_rx=None, max_steps=600, dop=lambda step: 0.2, on_dack=None):
    """Ping-pong like ``test_turn.run``; a detected-ACK reply reaches the peer as its CODE.

    ``drop(step, i, frame)`` loses a frame (a detected ACK is one frame). ``false_ack(step,
    action)`` returns True to make the listener "detect" an all-received code where the real
    reply was a full frame -- a noise false alarm that happens to carry the right tag.
    ``retag`` flips the tag of every detected code (they must all be rejected). ``dop(step)`` is
    the Doppler each end measures on the burst it ingests; ``on_dack(frame)`` sees every keyed
    detected ACK as its keyer recorded it.
    """
    act = A.start()
    rx = B
    steps = 0
    while steps < max_steps:
        steps += 1
        if A.done and B.done:
            break
        s = snr(steps) if snr_rx is None else snr_rx(rx)
        frames = act.frames
        d = dop(steps)
        if len(frames) == 1 and frames[0].detected_ack is not None:
            code = frames[0].detected_ack
            if on_dack:
                on_dack(frames[0])
            if drop and drop(steps, 0, frames[0]):
                act = rx.on_burst([], s, d)
            else:
                if retag:
                    code = (code + 3) % 6
                act = rx.accept_detected_ack(code, s, d)
        elif false_ack and frames and false_ack(steps, act) and rx._sent and rx._inflight_end is not None:
            # the tag the listener expects: its in-flight end byte's (v7, `TurnSession._dack_tag`)
            act = rx.accept_detected_ack(TurnSession.dack_code(rx._dack_tag(rx._inflight_end), 0), s, d)
        else:
            heard = [None if (drop and drop(steps, i, f)) else f for i, f in enumerate(frames)]
            act = rx.on_burst(heard, s, d)
        rx = A if rx is B else B
    return steps


def test_clean_session_uses_detected_acks_and_delivers_bit_exact():
    A, B = _pair()
    run(A, B)
    assert A.done and B.done and not A.gave_up
    assert B.received_data() == MSG
    assert B.detected_acks_sent > 0
    assert A.detected_acks_accepted == B.detected_acks_sent
    assert A.detected_acks_rejected == 0


def test_capability_is_negotiated_not_assumed():
    for a, b in ((True, False), (False, True), (False, False)):
        A, B = _pair(a, b)
        run(A, B)
        assert B.received_data() == MSG
        assert B.detected_acks_sent == 0 and not A.detected_ack_agreed
    assert CAP_DETECTED_ACK == 1 << 5


def test_full_frame_at_least_every_k():
    cfg = TurnConfig(detected_ack_full_every=3)
    A, B = _pair(cfg=cfg)
    seen = []
    orig = B._maybe_detect_ack

    def spy(f):
        orig(f)
        seen.append(f.detected_ack is not None)
    B._maybe_detect_ack = spy
    run(A, B)
    assert B.received_data() == MSG
    runs, cur = [], 0
    for x in seen:
        cur = cur + 1 if x else 0
        runs.append(cur)
    assert max(runs) <= 2                  # at most K-1 detected in a row


def test_lost_detected_ack_recovers_bit_exact():
    A, B = _pair()
    run(A, B, drop=lambda step, i, f: f.detected_ack is not None and step % 2 == 0)
    assert B.received_data() == MSG and A.done and not A.gave_up


def test_false_ack_costs_a_resend_never_data():
    # Every data burst loses its middle frame, and the sender "detects" an all-received code
    # anyway every time the receiver's real answer was a full frame reporting the loss. Layer 2
    # (suppress, don't retire) must turn each false ACK into a later resend.
    A, B = _pair()
    run(A, B, drop=lambda step, i, f: f.type is FrameType.DATA and i == 1,
        false_ack=lambda step, act: all(f.type is not FrameType.DATA for f in act.frames))
    assert B.received_data() == MSG, "a false detected ACK lost or corrupted data"
    assert A.detected_acks_accepted > 0


def test_wrong_tag_is_rejected_as_silence():
    A, B = _pair()
    run(A, B, retag=True)
    assert B.received_data() == MSG
    assert A.detected_acks_accepted == 0 and A.detected_acks_rejected > 0


@pytest.mark.parametrize("seed,loss", [(s, p) for s in range(6) for p in (0.1, 0.3)])
def test_random_loss_is_bit_exact(seed, loss):
    rng = np.random.default_rng(seed)
    A, B = _pair()
    run(A, B, drop=lambda step, i, f: rng.random() < loss, max_steps=3000)
    assert B.received_data() == MSG or A.gave_up or B.gave_up
    if B.received_data():
        assert MSG.startswith(B.received_data())


def test_rate_command_tracks_the_report_between_full_frames():
    # The receiver's report climbs 1 dB per turn; between full frames the sender's reconstructed
    # report must follow within one step, and a full frame resynchronises it exactly.
    A, B = _pair()
    run(A, B, snr=lambda step: 0.0 + 0.5 * step)
    assert B.received_data() == MSG
    # the sender's reconstructed reference tracks the receiver's sent one
    assert A._dack_rx_ref_q is not None and B._dack_tx_ref_q is not None
    assert abs(int(A._dack_rx_ref_q) - int(B._dack_tx_ref_q)) <= 2


def test_a_detected_ack_holds_the_doppler_of_its_last_full_frame():
    # Frame v9: the receiver's command rides its frames, mapped from the report and the Doppler the session stamped
    # (`Frame.report_doppler_q`, `AdaptiveLink.command_for`); a detected ACK carries no command, so the sender keys the
    # last full frame's. The detected ACK must therefore hold that frame's Doppler, never its fresh measurement: a keyed
    # frame that kept its fresh Doppler split the map whenever it crossed a gate between full reports (stack-sim
    # 2026-11-21, R_mpm15_s1, MPM 15 dB@3k: 0.604 -> 0.428 Hz across the 0.5 Hz chain-surface cut, the sender keyed
    # rung 2 into a receiver listening on rung 12, 45 frames lost, 140 s).
    big = MSG * 30
    A, B = _pair(cfg=TurnConfig(max_burst_frames=2), data=big)
    full, keyed = [], []
    orig = B._note_full_ack

    def spy(f, *a, **kw):
        orig(f, *a, **kw)
        full.append(B._dack_tx_ref_dq)
    B._note_full_ack = spy
    run(A, B, dop=lambda step: 0.1 * (step % 7), on_dack=lambda f: keyed.append((f.report_doppler_q, full[-1])))
    assert B.received_data() == big
    assert keyed, "no detected ACK was keyed"
    assert all(got == want for got, want in keyed), keyed
    assert len({got for got, _ in keyed}) > 1, "the Doppler never moved between full frames (the check is trivial)"


def test_a_detected_ack_that_would_change_the_command_flies_full():
    """Where the detected ACK's stepped report would command another rung than its last full frame's, the receiver
    keys a full frame (v8's sender re-mapped the stepped report; v9's keys the last full frame's command)."""
    big = MSG * 30
    A, B = _pair(cfg=TurnConfig(max_burst_frames=2), data=big)
    B.command_of = lambda snr_q, dq: (int(snr_q) // 4 % 16, 7)       # a 2 dB-wide "rung" per report
    reasons, keyed = [], []
    orig = B._maybe_detect_ack

    def spy(f):
        orig(f)
        reasons.append(B.last_dack_reason)
    B._maybe_detect_ack = spy
    run(A, B, snr=lambda step: 3.0 + (step % 5) * 0.6,
        on_dack=lambda f: keyed.append((B.command_of(f.snr_q, f.report_doppler_q), B._dack_tx_ref_cmd)))
    assert B.received_data() == big
    assert "cmd_changed" in reasons, reasons
    assert keyed and all(got == want for got, want in keyed), keyed


def test_reconstructed_ack_carries_the_peers_rung_not_ours():
    # The link mirrors the peer's keyed rung off `rate_idx` (`_peer_rate_idx` -> `_peer_tx_rung`).
    # A rebuilt ACK stamped with OUR rung told it the peer had moved: at -15 dB protosim then flew
    # rung 4 into its own failure region, +28% key-downs and no gain, until this was fixed.
    A, B = _pair()
    A.start()
    got = []
    orig = A._reconstruct_detected

    def spy(code):
        f = orig(code)
        if f is not None:
            got.append((f.rate_idx, A._peer_rate_idx))
        return f
    A._reconstruct_detected = spy
    A.rate_idx, B.rate_idx = 1, 5      # distinct, so a mix-up is visible
    run(A, B)
    assert got, "no detected ACK was reconstructed"
    assert all(r == peer for r, peer in got)


def test_asymmetric_path_still_uses_detected_acks():
    # The first bench run (IC-7300 <-> FTX-1F, 31 dB one way and 18 the other) keyed NO detected
    # ACK: one reference served both roles, so each end overwrote the report it had SENT with the
    # peer's report of the OTHER direction and every reply read as a 13.5 dB drift. Symmetric
    # tests and a symmetric dry run could not see it.
    A, B = _pair()
    run(A, B, snr_rx=lambda rx: 31.0 if rx is A else 18.0)
    assert B.received_data() == MSG
    assert B.detected_acks_sent > 0, B.last_dack_reason
    assert A.detected_acks_accepted == B.detected_acks_sent


def test_a_lost_connect_ack_does_not_split_the_agreement():
    """`RF-bench` 2026-10-07 (`bench_b1b_rerun_2026-10-07.md`): the CONNECT_ACK was lost, the
    session opened on a later frame, and the responder -- which had heard the initiator's
    capability byte -- keyed detected ACKs the initiator was never listening for (all 9 lost, each
    a full resend). As there: every CONNECT_ACK and every CONNECT after the first are lost, so the
    session opens on the responder's KEEPALIVE. The initiator never hears the responder's byte, yet
    listens (`detected_ack_listen`), accepts the codes, and the message delivers."""
    A, B = _pair()
    seen = {"connect": 0}

    def drop(step, i, f):
        if f.type is FrameType.CONNECT:
            seen["connect"] += 1
            return seen["connect"] > 1
        return f.type is FrameType.CONNECT_ACK
    run(A, B, drop=drop)
    assert B.received_data() == MSG and A.done and not A.gave_up
    assert not A._peer_caps_known and not A.detected_ack_agreed and A.detected_ack_listen
    assert B.detected_ack_agreed and B.detected_acks_sent > 0
    assert A.detected_acks_accepted == B.detected_acks_sent and A.detected_acks_rejected == 0


def test_a_peer_that_declared_no_detected_ack_is_not_listened_for():
    """The liberal listener stops at a peer whose byte said no."""
    A, B = _pair(True, False)
    run(A, B)
    assert A._peer_caps_known and not A.detected_ack_listen
    assert not TurnSession(TurnRole.INITIATOR, session_id=9, detected_ack=False).detected_ack_listen
