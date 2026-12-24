"""The rung-independent data unit (v6, `docs/reference/prd_data_unit_2026-10-11.md` §6, default since 2026-11-09): DATA
frames carry a 16-bit byte offset and every frame a 16-bit byte frontier, so a re-cut is safe with data in flight.
"""
from __future__ import annotations

import dataclasses
import random

import numpy as np
import pytest

from arq import protosim as ps
from arq import turn as T
from arq.frame import (COMPACT_K, COMPACT_WINDOW, FRAME_VERSION, Frame, FrameType, VersionMismatch, _crc16, max_data_payload_bytes)
from arq.known_frame import certain_known_bits
from scripts.run_turn_fuzz import run_episode, run_scenario


def test_every_type_round_trips_and_lean_control_fits_96_bits():
    rng, n = random.Random(1), 0
    for t in FrameType:
        data = t is FrameType.DATA
        for _ in range(200):
            f = Frame(type=t, seq=rng.randrange(1 << (16 if data else 8)), ack_seq=rng.randrange(1 << 16),
                      rate_idx=rng.randrange(16), snr_q=rng.randrange(-63, 64) & 0xFF, cmd_rung=rng.randrange(16),
                      session_id=rng.randrange(256), more_fragments=rng.random() < .5,
                      compressed=rng.random() < .5, end_of_turn=rng.random() < .5,
                      more_queued=rng.random() < .5, stream_complete=rng.random() < .5,
                      burst_len=rng.randrange(32), payload=bytes(rng.randrange(256) for _ in range(rng.randrange(40))))
            assert Frame.from_bits(f.to_bits(1458)) == f
            n += 1
    assert n == 200 * 8
    lean = Frame(type=FrameType.DISCONNECT, seq=1, ack_seq=0xFFFF, session_id=9)
    assert Frame.from_bits(lean.to_bits(96)) == lean
    c = Frame(type=FrameType.DATA, seq=0xBEEF, snr_q=7, session_id=42, end_of_turn=True, payload=b"12345")
    g = Frame.from_bits(c.to_compact_bits(COMPACT_K), session_id=42)
    assert [g.seq, g.payload] == [0xBEEF, b"12345"]
    # 16 more header bits than v5 cost two payload bytes per frame; the crawl block keeps its five.
    assert [max_data_payload_bytes(k) for k in (972, 1458, 5184)] == [108, 169, 635]
    assert max_data_payload_bytes(96, compact=True) == 5


def test_known_bit_claims_sit_where_every_type_emits_them():
    """The decoder's a-priori claims (version, rate idx, session id, top bits of length and burst len) must match
    the emitter bit for bit whatever the frame's type: the receiver claims them before it knows the type."""
    bad = []
    for k in (96, 232, 972):
        kb = certain_known_bits(k, rate_idx=5, session_id=0x5A)
        pos, val = np.flatnonzero(kb.mask), kb.values[kb.mask]
        for t in (FrameType.DATA, FrameType.ACK, FrameType.KEEPALIVE, FrameType.DISCONNECT):
            if t is FrameType.DATA and k == 96:
                continue                      # the crawl block's DATA is compact, with its own claim
            f = Frame(type=t, seq=0xAB, ack_seq=0x1234, rate_idx=5, session_id=0x5A, burst_len=1,
                      payload=b"" if k == 96 else b"x" * 3)
            if not np.array_equal(f.to_bits(k)[pos], val):
                bad.append((k, t.name))
    assert bad == []


def test_a_recut_with_data_in_flight_delivers_bit_exact(monkeypatch):
    """§6.4's known-good: k 972 -> 1458 -> 3888 -> 96 re-cuts every turn with a burst unacknowledged, clean and lossy,
    and the receiver reassembles the message exactly. Counts the re-cuts that found data in flight, so a pass
    cannot come from re-cuts that all happened with nothing in flight."""
    inflight = [0]
    orig = T.TurnSession._recut_queue

    def counted(self, lowest, start, chunk):
        inflight[0] += bool(self._sent)
        return orig(self, lowest, start, chunk)

    monkeypatch.setattr(T.TurnSession, "_recut_queue", counted)
    for seed in range(6):
        for loss in (0.0, 0.15):
            r = run_episode(seed, scenario="known_good", size=3000, kind="random",
                            recut_ks=(1458, 3888, 96, 972), max_burst_retries=16, p_drop=loss)
            assert r.ok and r.delivered == r.total, (seed, loss, r.delivered, r.total)
    assert inflight[0] > 20


def test_recut_churn_corpus_has_zero_violations():
    fails = run_scenario("recut_churn", 30)
    assert [(f.seed, f.violations) for f in fails] == []


def _v5_bits(k: int) -> np.ndarray:
    """A CRC-valid version-5 ACK in v5's 72-bit chunk-index layout, built by hand (v6 cannot emit one)."""
    val = (5 << 68) | (int(FrameType.ACK) << 65) | (7 << 49) | (1 << 20) | (1 << 10)
    body = val.to_bytes(9, "big")
    raw = body + _crc16(body).to_bytes(2, "big")
    out = np.zeros(k, dtype=np.uint8)
    bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))
    out[:bits.size] = bits
    return out


def test_an_un_upgraded_v5_peer_is_reported_not_parsed():
    seen = Frame.from_bits(_v5_bits(972))
    assert seen == VersionMismatch(seen=5, ours=FRAME_VERSION, crc_ok=True)
    noisy = _v5_bits(972)
    noisy[40] ^= 1
    assert Frame.from_bits(noisy) is None     # a v5 nibble whose CRC fails is noise, not a peer


def test_a_recut_after_a_detected_ack_keeps_its_suppression():
    """A re-cut just after a detected ACK must not release what the ACK provisionally delivered: the first build did,
    and resent delivered data on the anchor (protosim static +4, 20 kB, seed 1: 16 DATA frames against v5's 8).
    Suppression crosses a re-cut as byte spans (`TurnSession._recut_queue`)."""
    sc = dataclasses.replace({s.name: s for s in ps.default_scenarios()}["static+4"], ack_model="detected",
                             payload_bytes=20000)
    r = ps.run_one(sc, 1)
    # The bug resent delivered data; its invariant is no retransmit. The frame count was its proxy (8 on `main`'s rung 3
    # then 13); since 4b's robust call the first command at +4 dB is C-ref's one-frame probe on rung 10, then rung 13, so
    # 17 frames carry the same 20 kB with nothing resent.
    assert r["bit_exact"] and r["retransmits"] == 0, (r["retransmits"], r["data_frames_sent"])


def test_the_compact_window_accepts_near_the_frontier_and_drops_the_rest():
    """§6.8: a compact frame parses only within COMPACT_WINDOW bytes of the receiver's frontier, across the wrap."""
    for frontier in (0, 30000, 65535 - 100):
        for d, ok in ((-1025, False), (-1024, True), (-1, True), (0, True), (1023, True), (1024, False)):
            f = Frame(type=FrameType.DATA, seq=(frontier + d) % 65536, session_id=42, payload=b"abcde")
            g = Frame.from_bits(f.to_compact_bits(COMPACT_K), session_id=42, frontier=frontier)
            assert isinstance(g, Frame) is ok, (frontier, d)
        assert isinstance(Frame.from_bits(f.to_compact_bits(COMPACT_K), session_id=42), Frame)   # no frontier, no test


def test_the_window_brings_compact_false_accepts_under_the_2026_10_17_bar():
    """A uniform block passes the compact layout 2^-12 of the time (2 tail bits, a 1-of-8 length, version and type);
    the window passes a uniform offset 2W/2^16 = 1/32 of the time, so the pair is 2^-17 against v4's full-frame
    1.235e-4 and v7's control 5.3e-5 (`prd_data_unit_2026-10-11.md` §6.8): (5.3e-5 + 7.6e-6) / 1.235e-4 = 0.49x, bar
    2x. Measured here on CRC-valid layout-passing frames at uniform offsets, against the closed form."""
    rng, n = np.random.default_rng(7), 20000
    frontier = int(rng.integers(0, 1 << 16))
    hits = sum(isinstance(Frame.from_bits(Frame(type=FrameType.DATA, seq=int(s), session_id=3,
                                                payload=bytes(rng.integers(0, 256, 5, dtype=np.uint8)))
                                          .to_compact_bits(COMPACT_K), session_id=3, frontier=frontier), Frame)
               for s in rng.integers(0, 1 << 16, n))
    p = 2 * COMPACT_WINDOW / (1 << 16)
    assert abs(hits - n * p) < 4 * np.sqrt(n * p * (1 - p)), hits
    assert (5.3e-5 + 2.0 ** -12 * p) / 1.235e-4 < 2.0


def _drive(A, B, *, lose_replies=lambda turn, A, B: False, recut=lambda turn, A: None, max_turns=4000):
    """test_turn's ping-pong, with compact frames parsed as the link does: through the receiver's window, and
    without an Ack. Returns how many compact frames the window dropped."""
    from scripts.run_turn_fuzz import _as_parsed, _rung_for_k
    act, tx, rx, dropped = A.start(), A, B, 0
    for turn in range(max_turns):
        if A.session_closed and B.session_closed:
            return dropped
        frames = list(act.frames)
        for f in frames:
            if act.built_k and f.type is FrameType.DATA:
                f.rate_idx = _rung_for_k(act.built_k)
        if act.built_k == COMPACT_K:
            kept = [_as_parsed(f, rx) if f.type is FrameType.DATA else f for f in frames]
            dropped, frames = dropped + kept.count(None), [f for f in kept if f is not None]
        if rx is A and lose_replies(turn, A, B):
            frames = []
        act = rx.on_burst(frames, 10.0, None)
        if rx is A:
            recut(turn, A)
        tx, rx = rx, tx
    raise AssertionError(f"no close in {max_turns} turns: frontier {B.rx_frontier} of {len(B.received_data())}")


def test_a_sender_stale_by_more_than_the_window_still_delivers():
    """§6.8's liveness leg: the receiver holds 2 kB the sender has no ack for, then the sender drops to the crawl
    block. Its resends from its stale oldest byte fall more than COMPACT_WINDOW behind the receiver's frontier, so
    the receiver drops them as noise; the transfer must still complete, bit-exact."""
    from scripts.run_turn_fuzz import k_of_rate
    payload = bytes(np.random.default_rng(3).integers(0, 256, 4000, dtype=np.uint8))
    cfg = T.TurnConfig(frame_airtime_s=1.3, max_burst_frames=12, max_burst_retries=16, k_of_rate=k_of_rate)
    A = T.TurnSession(T.TurnRole.INITIATOR, data=payload, session_id=7, k=1458, config=cfg)
    B = T.TurnSession(T.TurnRole.RESPONDER, session_id=7, k=1458, config=cfg)
    seen = {"stale": 0, "after": 0}

    def lose(turn, A, B):
        # The replies are lost while the receiver runs ahead, and for three turns after the drop to the crawl block,
        # so the sender keys compact frames from its stale oldest byte.
        if seen["stale"]:
            seen["after"] += 1
            return seen["after"] <= 3
        return 0 < B.rx_frontier < 2 * COMPACT_WINDOW + 100

    def recut(turn, A):
        lo = A._chunk_start(min(i for i, _ in A._tx_queue)) if A._tx_queue else None
        if lo is not None and B.rx_frontier - lo > COMPACT_WINDOW and A.k != COMPACT_K:
            seen["stale"] = B.rx_frontier - lo
            A.rechunk(COMPACT_K)

    dropped = _drive(A, B, lose_replies=lose, recut=recut)
    assert seen["stale"] > COMPACT_WINDOW and dropped > 0, (seen, dropped)
    assert A.done and B.done and B.received_data() == payload


def test_the_sender_keys_no_compact_frame_past_the_window(monkeypatch):
    """The sender's half of §6.8: on the crawl block no DATA frame ends more than COMPACT_WINDOW past the oldest
    unacknowledged byte, whatever the peer is holding."""
    from scripts.run_turn_fuzz import k_of_rate
    cfg = T.TurnConfig(frame_airtime_s=1.3, max_burst_frames=31, max_burst_retries=16, k_of_rate=k_of_rate)
    A = T.TurnSession(T.TurnRole.INITIATOR, data=bytes(range(256)) * 12, session_id=7, k=COMPACT_K, config=cfg)
    B = T.TurnSession(T.TurnRole.RESPONDER, session_id=7, k=COMPACT_K, config=cfg)
    worst = [0]
    orig = T.TurnSession._build_burst

    def watched(self, cap=None):
        burst = orig(self, cap)
        if self._tx_queue and self.k == COMPACT_K:
            lo = self._chunk_start(min(i for i, _ in self._tx_queue))
            for f in burst:
                if f.type is FrameType.DATA:
                    worst[0] = max(worst[0], self._unwrap(f.seq, lo) + len(f.payload) - lo)
        return burst

    monkeypatch.setattr(T.TurnSession, "_build_burst", watched)
    rng = random.Random(5)
    _drive(A, B, lose_replies=lambda turn, A, B: rng.random() < 0.3)
    assert 0 < worst[0] <= COMPACT_WINDOW
    assert B.received_data() == bytes(range(256)) * 12


def test_unanswered_bursts_walk_the_fade_fallback_as_silence_does():
    """§6.10, the end that still hears: a run of DATA bursts the peer answered with nothing arms the same fallback walk
    a run of silent windows does, and an answer clears it."""
    from arq.link import AdaptiveLink
    silent, unanswered = AdaptiveLink(), AdaptiveLink()
    shift = unanswered._ctl.fade_fallback_after_unanswered_bursts - unanswered._ctl.fade_fallback_after_silent_windows
    assert shift == 2
    for n in (0, 2, 3, 6, 9, 12):
        silent._consecutive_silent = n
        unanswered.observe_unanswered(n + shift if n >= 3 else n)
        assert unanswered.fade_fallback_rung == silent.fade_fallback_rung, n
    unanswered.observe_unanswered(4)
    assert unanswered.fade_fallback_rung is None             # below its own threshold of 5
    unanswered.observe_unanswered(5)
    assert unanswered.fade_fallback_rung is not None
    unanswered.observe_unanswered(0)
    assert unanswered.fade_fallback_rung is None


def test_a_session_counts_bursts_the_peer_does_not_answer():
    """The session's half of §6.10: a DATA burst followed by silence or by peer frames that acknowledge none of it
    counts; an acknowledgement resets the run."""
    from scripts.run_turn_fuzz import k_of_rate
    cfg = T.TurnConfig(frame_airtime_s=1.3, max_burst_frames=4, max_burst_retries=16, k_of_rate=k_of_rate)
    A = T.TurnSession(T.TurnRole.INITIATOR, data=bytes(range(256)) * 4, session_id=7, config=cfg)
    B = T.TurnSession(T.TurnRole.RESPONDER, session_id=7, config=cfg)
    act = B.on_burst(A.start().frames, 10.0, None)
    burst = A.on_burst(act.frames, 10.0, None)            # the CONNECT_ACK; A answers with its first DATA burst
    assert any(f.type is FrameType.DATA for f in burst.frames)
    stale = B._frame(FrameType.KEEPALIVE, end_of_turn=True)   # B's ack from before any data: answers nothing
    A.on_burst([], 10.0, None)                              # silence
    assert A.unanswered_bursts == 1
    A.on_burst([dataclasses.replace(stale)], 10.0, None)    # heard, but no progress
    assert A.unanswered_bursts == 2
    act = B.on_burst(burst.frames, 10.0, None)              # B hears the burst and acknowledges it
    A.on_burst(act.frames, 10.0, None)
    assert A.unanswered_bursts == 0


def _two_way(steps=1500):
    """Two stream sessions on the crawl block, each with a message for the other, compact frames parsed as the link
    does; returns what each received."""
    from scripts.run_turn_fuzz import _as_parsed, k_of_rate
    cfg = T.TurnConfig(frame_airtime_s=1.3, max_burst_frames=1, max_burst_retries=64, k_of_rate=k_of_rate)
    a = T.TurnSession(T.TurnRole.INITIATOR, session_id=9, k=COMPACT_K, config=cfg, stream=True, callsign="JA1CALL",
                      target="JA2CALL")
    b = T.TurnSession(T.TurnRole.RESPONDER, session_id=9, k=COMPACT_K, config=cfg, stream=True, callsign="JA2CALL")
    got, act, cur, sent = {id(a): b"", id(b): b""}, a.start(), b, False
    for _ in range(steps):
        frames = list(act.frames)
        if act.built_k == COMPACT_K:
            frames = [g for g in (_as_parsed(f, cur) if f.type is FrameType.DATA else f for f in frames) if g is not None]
        act = cur.on_burst(frames, 10.0, 0.1) if frames else cur._on_timeout()
        if not sent and a.in_session and b.in_session:
            a.append(b"A" * 120)
            b.append(b"B" * 120)
            sent = True
        for s_ in (a, b):
            got[id(s_)] += s_.take_received()
        if b"A" * 120 in got[id(b)] and b"B" * 120 in got[id(a)]:
            break
        cur = a if cur is b else b
    return a, b, got[id(a)], got[id(b)]


def test_two_way_data_on_the_crawl_block_acknowledges_before_its_own_data(monkeypatch):
    """§6.9's second defect, §6.10's fix: with data both ways on the crawl block every reply was compact DATA, which
    carries no Ack, so neither end ever acknowledged the other. An end owing an acknowledgement now sends it first.
    The arm without the rule is checked to stall, so the pass is the rule's."""
    a, b, at_a, at_b = _two_way()
    assert b"B" * 120 in at_a and b"A" * 120 in at_b
    assert a.owed_acks_keyed + b.owed_acks_keyed > 0
    monkeypatch.setattr(T.TurnSession, "_ack_owed", lambda self: False)
    a, b, at_a, at_b = _two_way(steps=600)
    assert not (b"B" * 120 in at_a and b"A" * 120 in at_b)
