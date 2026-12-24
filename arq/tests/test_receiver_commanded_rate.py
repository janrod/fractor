"""Receiver-commanded rate (tracker WS2.y): one map, one wire number, both ends.

The defect (measured on real radios 2026-09-13, `docs/bench_results/timed_turn_protocol_2026-09-13.md`
§"A rung-prediction miss"): `tx_rung` and `rx_rung` both ran `select_stateless`, which added THAT
station's own OLLA offset. The sender selected on ``peer_snr + offset_sender`` while the receiver
expected ``reported_snr + offset_receiver`` — two maps — so a clean burst flew at a rung the
receiver never tried.

The fix copies PACTOR CS4/CS5 and VARA ACK2/ACK3 (`docs/reference/prior_art_arq.md`): the
RECEIVER commands the speed level. It folds its own OLLA offset into the SNR it reports (`snr_q`),
the sender maps that wire number with no offset of its own, and the receiver predicts with the
same map on the same number — so ``rx_rung == peer.tx_rung`` by construction.

G1 is the defect signature (0 frames before, 100 % after). G2 replays the real capture. G3 is the
agreement invariant across a rate-adaptation sequence.
"""

from __future__ import annotations

import os
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from arq.frame import Frame, FrameType, quantize_snr  # noqa: E402
from arq.link import DeliveryFeed, absorb_window  # noqa: E402
from arq.turn import TurnRole, TurnSession  # noqa: E402

run_station_sim = pytest.importorskip("scripts.run_station_sim")
from radio.tnc import make_hf_channel  # noqa: E402

DOPPLER_HZ = 0.3


def _payload(n: int = 2400, seed: int = 5) -> bytes:
    rng = np.random.default_rng(seed)
    return bytes(rng.integers(33, 127, n).astype(np.uint8))


def _pair(payload: bytes):
    (a_link, A), (b_link, B) = run_station_sim.build_stack_pair(payload=payload, declared_doppler=DOPPLER_HZ)
    return a_link, b_link, A, B


def _lockstep(a_link, b_link, A, B, snr_of_step, *, feeds: bool, max_steps: int,
              on_tx=None, stop=None):
    """Two stations, one keyed burst per step, the station's own post-decode body.

    ``snr_of_step(step) -> SNR@4k`` lets a test move the path mid-session. Every channel is the
    real 48 kHz HF channel at the ladder's capture rate (all session rungs share it).
    """
    cap_fs = a_link.capture_fs
    feed = {id(A): DeliveryFeed() if feeds else None, id(B): DeliveryFeed() if feeds else None}
    action, tx, rx = A.start(), (A, a_link), (B, b_link)
    for step in range(max_steps):
        if (A.done and B.done) or (stop is not None and stop()):
            break
        heard: list = []
        meas = float("nan")
        if action.frames:
            if on_tx is not None:
                on_tx(tx, rx, action)
            audio, rung = tx[1].transmit(action.frames, built_k=action.built_k)
            ch = make_hf_channel(cap_fs, cfo_hz=6.0, snr4k_db=snr_of_step(step), seed=100 + step)
            heard, meas, _used = rx[1].receive(ch(audio), len(action.frames),
                                               idle=rx[0].is_idle,
                                               expect_control=rx[0].expects_control, fs=cap_fs)
            if on_tx is not None and hasattr(on_tx, "after_rx"):
                on_tx.after_rx(tx, rx, action, rung, heard)
        action = absorb_window(rx[1], rx[0], heard, meas, DOPPLER_HZ, feed[id(rx[0])])
        tx, rx = rx, tx


def test_g1_sender_olla_offset_cannot_desync_the_rung():
    """G1 — the defect signature. Sender (A) OLLA offset forced to −3 dB, receiver (B) at 0.

    Operating point: SNR@4k +12 dB, Doppler 0.3 Hz. Pre-change A flies map(+12 − 3) = rung 1
    while B tries map(+12) = rung v4-2 and the anchor (rung 3), so B decodes NOTHING. With the
    offset folded into what A *reports*, A's transmit rung is B's report through the one map,
    so B decodes every DATA frame A keys. Feeds are off so the forced offsets hold for the run.
    """
    # 12 kB since 2026-10-11: at +12 dB the map now commands rung 12 (N4), whose 486-byte frames
    # carry the old 2.4 kB in one burst; the guard needs at least two to judge.
    a_link, b_link, A, B = _pair(_payload(12000))
    a_link._ctl.snr_offset_db = -3.0
    b_link._ctl.snr_offset_db = 0.0
    tally = {"keyed": 0, "decoded": 0, "bursts": 0}

    def on_tx(tx, rx, action):
        pass

    def after_rx(tx, rx, action, rung, heard):
        if tx[0] is A and any(f.type is FrameType.DATA for f in action.frames):
            tally["bursts"] += 1
            tally["keyed"] += len(action.frames)
            tally["decoded"] += sum(h is not None and h.type is FrameType.DATA for h in heard)

    on_tx.after_rx = after_rx
    _lockstep(a_link, b_link, A, B, lambda _s: 12.0, feeds=False, max_steps=14, on_tx=on_tx,
              stop=lambda: tally["bursts"] >= 4)
    assert tally["bursts"] >= 2, f"too few DATA bursts to judge: {tally}"
    assert tally["decoded"] == tally["keyed"], (
        f"receiver decoded {tally['decoded']}/{tally['keyed']} DATA frames over "
        f"{tally['bursts']} bursts")


def test_g3_rx_rung_equals_peer_tx_rung_on_every_burst():
    """G3 — the agreement invariant across a rate-adaptation sequence, OLLA live at both ends.

    The path steps +8 → +16 → +11 dB@4k (Doppler 0.3 Hz: rungs 1 → 0 → 2/3), both ends feed their
    outer loops, and the two offsets start deliberately apart (A −2 dB, B +1.5 dB) — the condition
    that desynchronised the pre-change maps. On every keyed burst, the receiver's expectation must
    be the sender's selection (`rx.rx_rung == tx.tx_rung`), and the rung must actually move.
    """
    a_link, b_link, A, B = _pair(_payload(3000))
    a_link._ctl.snr_offset_db = -2.0
    b_link._ctl.snr_offset_db = 1.5
    pairs: list[tuple[int, int]] = []

    def on_tx(tx, rx, action):
        pairs.append((tx[1].tx_rung, rx[1].rx_rung))

    def schedule(step: int) -> float:
        return 8.0 if step < 8 else (16.0 if step < 18 else 11.0)

    _lockstep(a_link, b_link, A, B, schedule, feeds=True, max_steps=40, on_tx=on_tx)
    split = [(i, t, r) for i, (t, r) in enumerate(pairs) if t != r]
    assert not split, f"rx_rung != peer tx_rung on bursts (index, tx, rx): {split} of {pairs}"
    assert len({t for t, _r in pairs}) >= 2, f"the rate never adapted: {pairs}"


def test_g4_a_failing_rung_once_left_is_never_re_commanded():
    """G4 in the lock-step session, on the ladder as it stands.

    Operating point: SNR@4k +1.0 dB, Doppler 0.3 Hz, receiver (B) holding a stale +10 dB FER
    offset. B commands rung 1, which decodes 4/9 there; the command steps to rung 11 (6/6) and
    must never return to rung 1.

    RE-PINNED 2026-10-10 for rung 11 (N4: rung v4-4's 4x-codeword twin, priced on its measured
    chain row from -2 dB). The earlier pins (+3, +1, -0.5 dB; see git history) built a rung that
    decoded NOTHING, and with rung 11 on the ladder none occurs here at any operating point tried
    (-3 ... +6 dB, stale offsets 10-14 dB, the offset clamps at 10): the receiver steps off a
    failing rung before it goes silent. The silence-clearing rule that guard targeted is pinned
    directly by `test_g4_a_slower_decode_never_clears_the_silence_that_left_a_dead_rung`.
    """
    a_link, b_link, A, B = _pair(_payload(200000))
    b_link._ctl.snr_offset_db = 10.0
    seq: list[tuple[int, int, int]] = []          # (rung flown, keyed, DATA decoded)

    def on_tx(tx, rx, action):
        pass

    def after_rx(tx, rx, action, rung, heard):
        if tx[0] is A and any(f.type is FrameType.DATA for f in action.frames):
            seq.append((rung, len(action.frames),
                        sum(h is not None and h.type is FrameType.DATA for h in heard)))

    on_tx.after_rx = after_rx
    _lockstep(a_link, b_link, A, B, lambda _s: 1.0, feeds=True, max_steps=400, on_tx=on_tx,
              stop=lambda: len(seq) >= 24)
    rungs = [r for r, _k, _d in seq]
    assert len(seq) >= 20, f"too few DATA bursts to judge: {seq}"
    # Failing: a burst that delivered under half its frames, the anchor's cold-start burst aside. Re-pinned 2026-11-28
    # (rc-alpha): with the reply carrying the window it answers, the first DATA burst already flies the commanded rung
    # 12 (0/9) instead of the anchor, so skipping `rungs[0]` skipped the failing rung, and rung 11's single lost
    # frames (5/6) are its spread, not a failing rung (`rc_alpha_2026-11-28.md`).
    failing = [r for r, k, d in seq if 2 * d < k and r != 3]
    assert failing, f"no commanded rung failed at this operating point, test proves nothing: {seq}"
    bad = failing[0]
    first = rungs.index(bad)
    left = next((i for i in range(first, len(rungs)) if rungs[i] != bad), None)
    assert left is not None, f"never left the failing rung {bad}: {rungs}"
    returns = [i for i in range(left, len(rungs)) if rungs[i] == bad]
    assert not returns, f"re-commanded failing rung {bad} at bursts {returns}: {seq}"


def test_g5_session_closes_when_the_last_two_commands_exclude_the_anchor():
    """G5 — the 2026-09-14 on-air close failure (sessions 110/111), in the lock-step sim.

    Operating point: Doppler 0.3 Hz, SNR@4k +16 dB for the first 4 steps (the responder commands
    rung 0), then +11 dB (rung 1). The responder's last two distinct commands are then (1, 0),
    neither of them the anchor. The initiator's DISCONNECT flies the anchor (M7), and an ACTIVE
    responder cannot anticipate it (`expects_control` is False), so under the two-pass rule it
    decoded at rungs 1 and 0 and heard nothing. The third anchor pass (owner gate 2026-09-14,
    option A) must hear it. Feeds are off so the commands follow the path.

    Measured on the two-pass code: all 9 DISCONNECTs were missed, while the responder kept
    keying KEEPALIVEs. It reached DONE only by its own post-delivery timeout, so ``B.done`` alone
    cannot tell a close from a give-up. The pin is that the first DISCONNECT is heard.
    """
    # 12 kB since v8: the layer's trains moved 6 kB before the commands left the anchor, so the precondition failed.
    a_link, b_link, A, B = _pair(_payload(12000))
    seen = {"disc_keyed": 0, "disc_anchorless": 0, "disc_heard": 0}

    def on_tx(tx, rx, action):
        if tx[0] is A and any(f.type is FrameType.DISCONNECT for f in action.frames):
            seen["disc_keyed"] += 1
            seen["disc_anchorless"] += int(b_link.anchor not in b_link.rx_rungs)

    def after_rx(tx, rx, action, rung, heard):
        if tx[0] is A and any(h is not None and h.type is FrameType.DISCONNECT for h in heard):
            seen["disc_heard"] += 1

    on_tx.after_rx = after_rx
    # +20 then +11 dB since 2026-10-11: +16 and +11 both command rung 12 now (N4), which leaves the
    # anchor in the responder's pair; +20 commands rung 0, +11 rung 12, so the pair is (12, 0).
    _lockstep(a_link, b_link, A, B, lambda s: 20.0 if s < 4 else 11.0, feeds=False,
              max_steps=40, on_tx=on_tx)
    assert seen["disc_anchorless"] >= 1, (
        f"precondition: no DISCONNECT met an anchorless pass pair, test proves nothing: {seen}, "
        f"responder rx_rungs {b_link.rx_rungs}")
    assert B.delivery_complete and B.received_data() == _payload(12000)
    assert seen["disc_heard"] >= 1 and seen["disc_keyed"] == 1, (
        f"the responder did not hear the first anchor-rung DISCONNECT: {seen}")
    assert A.done and B.done and not A.gave_up


CAPTURE = Path.home() / "fractor-bench-data" / "2026-09-13_timed_x4_instrumented" \
    / "B_ftx1f_resp_rxfail_1.npy"

#: The symbol rate the bench captures below were RECORDED at. The ladder narrowed to
#: 2000 Bd on 2026-09-21 (`modem.passband`), and a recording is a fixed waveform: a
#: 2400-baud burst can never be decoded by a 2000-baud receiver, at any SNR. So the two
#: replay tests build their link explicitly at the recorded geometry instead of inheriting
#: the shipped default. Nothing about them is weakened by that — they still assert the
#: receiver-commanded-rate rule on real RF, which is what makes them worth keeping; what
#: they no longer do is silently re-test the shipped waveform, which they could not.
#: When a capture is made at the new rate, drop this and the helper with it.
RECORDED_BAUD_HZ = 2400.0


def _pin_links_to_the_recorded_baud(link) -> None:
    """Rebuild every coherent rung of ``link`` at :data:`RECORDED_BAUD_HZ`.

    `AdaptiveLink.link()` caches a `RungLink` per rung, so pre-populating that cache is
    the whole of it — the equalizer, code, interleaver and decoder are untouched and only
    the passband geometry (symbol rate, samples/symbol) moves. Receiver-side only: these
    tests never transmit through the pinned links.
    """
    from arq.phy import RungLink
    from arq.rate_control import DEFAULT_LADDER
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem

    for idx in link.rungs:
        if DEFAULT_LADDER[idx].turbo_config is None:
            continue                       # floor/crawl rungs carry their own 4 kHz geometry
        rl = link.link(idx)
        pm = PassbandModem(symbol_rate=RECORDED_BAUD_HZ)
        rl.ota = OTALink(rl.ota.turbo, pm,
                         OTALinkConfig(ls=RungLink._OTA_LS, m=RungLink._OTA_M,
                                       whiten_qrm=rl.whiten,
                                       lead_silence_s=RungLink.LEAD_SILENCE_S))
        rl.fs = pm.audio_fs
        assert rl.ota.pm.symbol_rate == RECORDED_BAUD_HZ


@pytest.mark.skipif(not CAPTURE.exists(), reason=f"bench capture absent: {CAPTURE}")
def test_g2_real_capture_decodes_when_the_last_two_reports_include_rung_6(monkeypatch):
    """G2 — the 2026-09-13 FTX-1F capture: a 3-frame DATA burst the initiator flew at rung 2
    while the responder expected rung v4-5 and discarded it. Live path: rx_rung 12 → 0 frames,
    rx_rung 2 → 3 DATA.

    Under the new receive rule the responder decodes at its last TWO reported rungs. Build the
    responder exactly as the station did (T/2, adaptive, coherent ladder, negotiated Doppler
    None), put two reports on the wire — +10 dB (rung 2) then +14 dB (rung v4-5), so the most
    recent expectation is the WRONG one — and the second pass must deliver all three frames.
    """
    station = pytest.importorskip("scripts.stations.station_v0_03")
    import argparse

    from arq.tests._legacy_frames import parse_as_flown
    # The capture flew frame v4; since W-v5 B3 a later build reports it as a v4 peer and parses
    # nothing, so the replay parses as the build that flew it.
    monkeypatch.setattr(Frame, "from_bits", classmethod(parse_as_flown(Frame.from_bits)))
    args = argparse.Namespace(role="responder", message="", pinned=False, no_chase=False,
                              t2=True, acq_gate=None, acq_gate_audit=0,
                              robust_establish=False, allow_cross_fs=False, session_id=94,
                              callsign="JA2CALL", max_burst=16, doppler=None)
    link, _sess = station.build(args)
    _pin_links_to_the_recorded_baud(link)   # the capture is 2400 Bd; see RECORDED_BAUD_HZ
    # +14 dB maps to rung 12 since 2026-10-11 (N4: rung v4-5 retired for its 4x twin); the guard is
    # unchanged: the most recent expectation is still the wrong rung, and the second pass must
    # deliver the burst the initiator flew at rung 2.
    assert link._rung_for(10.0) == 2 and link._rung_for(14.0) == 12, "rung map moved"
    for snr in (10.0, 14.0):
        ka = Frame(type=FrameType.KEEPALIVE, session_id=94, end_of_turn=True,
                   snr_q=quantize_snr(snr))
        link.transmit([ka], built_k=0)
    assert link.rx_rungs == (12, 2), link.rx_rungs
    audio = np.load(CAPTURE).astype(np.float64)
    heard, _snr, used = link.receive(audio, 3, fs=link.capture_fs)
    data = [h for h in heard if h is not None and h.type is FrameType.DATA]
    assert len(data) == 3 and used == 2, (len(data), used)


CAPTURE_111 = Path.home() / "fractor-bench-data" / "2026-09-14_ws2_timing2_s3" \
    / "A_ic7300_resp_rxfail_1.npy"


def test_a_robust_connect_ack_is_not_a_fade_to_mirror():
    """BACKLOG 2h (stack-sim 2026-11-10, -2 dB@4k): after a robust CONNECT the initiator keyed rung 8 while the
    responder, from the same -1.7 dB report, commanded rung 10, so both 10-block trains went unheard. The CONNECT_ACK
    flies the CONNECT tier's robust geometry (rung 7), and the S2 mirror read that `rate_idx` as a peer that had
    descended. An establishment frame names its tier, not a fallback: the initiator keys the commanded rung."""
    from arq.link import AdaptiveLink
    from arq.turn import TurnConfig
    link = AdaptiveLink(robust_control=True, adaptive=True)
    link.engage_robust_establishment()
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k,
                     airtime_of_rate=link.rung_worst_frame_airtime_s)
    sess = TurnSession(TurnRole.INITIATOR, data=b"x" * 3000, session_id=42, k=link.k, config=cfg)
    sess.start()
    link._last_rx_rung, link._last_rx_snr = 7, -2.08      # the CONNECT_ACK's decode
    ack = Frame(FrameType.CONNECT_ACK, session_id=42, rate_idx=7, snr_q=quantize_snr(-1.7))
    # Frame v9: the responder's link stamps the command its report maps to (`AdaptiveLink.transmit`).
    ack.cmd_rung, ack.cmd_count, ack.cmd_tier = AdaptiveLink(robust_control=True, adaptive=True).command_for(ack.snr_q, ack.report_doppler_q)
    absorb_window(link, sess, [ack], -2.08, None, None)
    assert link._rung_for(-1.7) == 10
    assert link.fade_fallback_rung is None and link.tx_rung == 10
    # A robust frame that is not establishment is still the mirror's evidence.
    link._peer_tx_rung = 7
    assert link.fade_fallback_rung is not None


def test_a_connect_ack_does_not_reach_the_mirror_through_a_later_empty_window():
    """The 2h guard one window later (2026-12-01 evening, `RF-bench` s359, 28.580 MHz, ~-13 dB@4k each way): the
    initiator heard the CONNECT_ACK (rung 7, the CONNECT tier's geometry) at -12.7 dB, the responder commanded rung 14
    from the CONNECT's -13.7, the first rung-14 DATA was answered with a report the initiator missed, and on that empty
    window `absorb_window` copied the session's `_peer_rate_idx` -- still the CONNECT_ACK's 7 -- into the mirror. The
    initiator keyed rung 7 below its floor (restored link state, window 3: `_peer_tx_rung` 7, mirror 7, command 14),
    the responder missed it, and the two ends locked into ceiling collisions for ~6 min. A window that heard nothing
    carries no new evidence of the rung the peer keys: the mirror's operand stays what the last heard frame set."""
    from arq.link import AdaptiveLink
    from arq.turn import TurnConfig
    link = AdaptiveLink(robust_control=True, adaptive=True)
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k,
                     airtime_of_rate=link.rung_worst_frame_airtime_s)
    sess = TurnSession(TurnRole.INITIATOR, data=b"x" * 6144, session_id=42, k=link.k, config=cfg)
    sess.start()
    link._last_rx_rung, link._last_rx_snr = 7, -12.7      # the CONNECT_ACK's decode
    ack = Frame(FrameType.CONNECT_ACK, session_id=42, rate_idx=7, snr_q=quantize_snr(-13.7))
    ack.cmd_rung, ack.cmd_count, ack.cmd_tier = AdaptiveLink(robust_control=True, adaptive=True).command_for(
        ack.snr_q, ack.report_doppler_q)
    absorb_window(link, sess, [ack], -12.7, None, None)
    assert link.tx_rung == int(ack.cmd_rung) and link._peer_tx_rung is None
    assert sess._peer_rate_idx == 7                          # the session keeps it to price its listen
    # The first DATA's reply is missed: an empty window.
    absorb_window(link, sess, [], float("nan"), None, None)
    assert link._peer_tx_rung is None, link._peer_tx_rung
    assert link._peer_fade_mirror() is None
    # A frame heard on a robust rung after establishment is still the mirror's evidence (the 2h test's last clause).
    ka = Frame(FrameType.KEEPALIVE, session_id=42, rate_idx=5, snr_q=quantize_snr(-14.0))
    ka.cmd_rung, ka.cmd_count, ka.cmd_tier = ack.cmd_rung, ack.cmd_count, ack.cmd_tier
    absorb_window(link, sess, [ka], -14.0, None, None)
    assert link._peer_tx_rung == 5


def test_g6_one_end_measuring_doppler_cannot_split_the_map():
    """G6 — a fallback both ends share (2026-11-14, `stack-sim`, branch `fix/t2-doppler-feed`).

    With the T/2 Doppler feed, the end that decodes the peer's DATA measures a Doppler and the end
    that hears only control frames does not, so the latter reports `doppler_q` unknown. The sender
    used to fall back to ITS OWN measurement for that unknown value while the receiver predicted with
    a different fallback: the responder keyed its replies on rung 0 that the initiator never tried
    (a 450 s stall on MPG +18.75 dB@4k). Both ends now fall back to the CONNECT-negotiated operand.
    Here nothing is declared, B measures 0.05 Hz and A measures nothing, at +20 dB@4k.
    """
    payload = _payload(6000)
    (a_link, A), (b_link, B) = run_station_sim.build_stack_pair(payload=payload)
    measured = {id(A): None, id(B): None}          # B's tracker fills only once it decodes A's DATA
    cap_fs = a_link.capture_fs
    pairs: list[tuple[int, int]] = []
    action, tx, rx = A.start(), (A, a_link), (B, b_link)
    for step in range(16):
        if A.done and B.done:
            break
        heard: list = []
        meas = float("nan")
        if action.frames:
            pairs.append((tx[1].tx_rung, rx[1].rx_rung))
            audio, _rung = tx[1].transmit(action.frames, built_k=action.built_k)
            ch = make_hf_channel(cap_fs, cfo_hz=6.0, snr4k_db=20.0, seed=200 + step)
            heard, meas, _used = rx[1].receive(ch(audio), len(action.frames), idle=rx[0].is_idle,
                                               expect_control=rx[0].expects_control, fs=cap_fs)
        if rx[0] is B and any(h is not None and h.type is FrameType.DATA for h in heard):
            measured[id(B)] = 0.05
        action = absorb_window(rx[1], rx[0], heard, meas, measured[id(rx[0])], None)
        tx, rx = rx, tx
    split = [(i, t, r) for i, (t, r) in enumerate(pairs) if t != r]
    assert len(pairs) >= 4, pairs
    assert not split, f"rx_rung != peer tx_rung (index, tx, rx): {split} of {pairs}"
