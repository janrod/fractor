"""Sim gate for the DEPLOYABLE streaming receive (WS2 step 3): a late reply keys at burst end.

The defect it guards (measured on real radios, 2026-09-13): the station's blocking full-window
record made every reply key at window END, so the initiator's window closed ~1 s before the
responder's reply began (+0.77..+1.83 s). The replies were late by a fixed ~1.05 s past the
turnaround. This drives the station's OWN receive path — ``RxTurn.receive_streaming``, i.e.
``StreamingReceiver.capture_burst`` + ``RxTurn.after_decode``, what ``live()`` calls every turn —
over :class:`radio.streaming.MockStreamingCapture`, with every reply scripted that late
(``t_start = turnaround + 1.05 s``). Every turn must decode the whole burst, resolve on the
decoded handoff (``burst_end_reason == "end_of_turn"``) and stop capturing within a poll-scale
margin of the burst's true end, not at the ceiling. The whole session must deliver bit-exact
and close, and the forensic ``rx`` records must carry the streaming window fields.
"""

from __future__ import annotations

import argparse
import json
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import pytest  # noqa: E402

from radio.streaming import MockStreamingCapture, ScriptedEmission  # noqa: E402

station = pytest.importorskip("scripts.stations.station_v0_03")

LATE_S = 1.05              # the measured on-air lateness past the turnaround
NOISE_STD = 0.01           # a band floor, so the carrier tracker has something to rise above
# How far past the burst's true end capture may stop: the 0.12 s trailing RMS window, the 0.1 s
# drop hold, one 0.1 s poll quantum, plus the speculative decode's own poll. A ceiling-bound
# stop would overshoot by seconds.
STOP_MARGIN_S = 0.6
MSG = "CQ CQ DE N0CALL STREAMING RX GATE -- late replies key at burst end"


def _args(role: str, message: str = "") -> argparse.Namespace:
    return argparse.Namespace(role=role, message=message, pinned=True, no_chase=False, t2=False,
                              acq_gate=None, acq_gate_audit=0, robust_establish=False,
                              allow_cross_fs=False, session_id=42, callsign="N0CALL",
                              max_burst=16, doppler=0.1)


def test_deployable_streaming_receive_decodes_late_replies_at_burst_end(tmp_path):
    a_link, A = station.build(_args("initiator", MSG))
    b_link, B = station.build(_args("responder"))
    cap_fs = a_link.capture_fs
    paths = {id(A): tmp_path / "a.jsonl", id(B): tmp_path / "b.jsonl"}
    turns = {id(s): station.RxTurn(lk, s, station.SessionLog(str(paths[id(s)]), {}),
                                   verbose=False)
             for s, lk in ((A, a_link), (B, b_link))}
    actions = {id(A): A.start(), id(B): B.start()}
    tx, rx = (A, a_link), (B, b_link)
    seen = []
    for n in range(1, 30):
        act_tx = actions[id(tx[0])]
        if not act_tx.frames:
            break
        audio, rung = tx[1].transmit(act_tx.frames, built_k=act_tx.built_k)
        assert tx[1].link(rung).fs == cap_fs
        t_start = rx[0].turnaround_s + LATE_S
        burst_end_s = t_start + audio.size / cap_fs
        listen_s = actions[id(rx[0])].listen_s
        cap = MockStreamingCapture(fs=cap_fs, emissions=[ScriptedEmission(t_start, audio)],
                                   duration_s=max(listen_s, burst_end_s) + 2.0,
                                   noise_std=NOISE_STD, seed=n)
        nxt, burst, _t_stop, burst_end = turns[id(rx[0])].receive_streaming(
            cap, actions[id(rx[0])], n=n, cap_fs=cap_fs)
        heard = sum(f is not None for f in burst.heard)
        seen.append((n, [f.type.name for f in act_tx.frames], burst.burst_end_reason,
                     round(burst.elapsed_at_stop_s, 2), round(burst_end_s, 2), heard))
        assert heard == len(act_tx.frames), f"turn {n} lost frames: {seen[-1]}"
        assert burst.burst_end_reason == "end_of_turn", f"turn {n} did not resolve: {seen[-1]}"
        assert burst.elapsed_at_stop_s <= burst_end_s + STOP_MARGIN_S, (
            f"turn {n} kept capturing {burst.elapsed_at_stop_s - burst_end_s:.2f}s past the "
            f"burst end: the reply would key late again ({seen[-1]})")
        # The frame-driven receiver ends a burst from its decoded frames, not a carrier drop (no energy tracker).
        actions[id(rx[0])] = nxt
        tx, rx = rx, tx

    assert len(seen) >= 4, f"the session never got past the handshake: {seen}"
    assert B.received_data() == MSG.encode(), f"not bit-exact: {seen}"
    assert A.done and not A.gave_up, f"initiator did not close cleanly: {seen}"

    recs = [json.loads(line) for p in paths.values() if p.exists()
            for line in p.read_text().splitlines() if line]
    rx_recs = [r for r in recs if r["event"] == "rx"]
    assert len(rx_recs) == len(seen)
    for r in rx_recs:
        assert r["rx_mode"] == "streaming"
        assert r["burst_end_reason"] == "end_of_turn"
        assert r["burst_end_mono"] is not None and r["elapsed_at_stop_s"] is not None
        assert r["window_close_mono"] >= r["window_open_mono"]


@pytest.mark.parametrize("arg, want", [
    ("3", 3), ("2,1", [2, 1]), (" 2 , 1 ", [2, 1]),
    ("USB Audio CODEC", "USB Audio CODEC"), ("USB Audio Device", "USB Audio Device"),
])
def test_audio_device_arg_accepts_an_index_a_pair_or_a_name(arg, want):
    """A name is kept verbatim for the station to resolve in its own process (2026-09-14 drift)."""
    assert station._audio_dev(arg) == want


@pytest.mark.parametrize("arg", ["", "  ", "2,USB Audio CODEC", "USB Audio,1"])
def test_audio_device_arg_rejects_empty_or_mixed_pairs(arg):
    with pytest.raises(ValueError):
        station._audio_dev(arg)


def test_audio_resolution_is_skipped_for_devices_that_are_not_sound_cards():
    assert station._audio_resolution(object()) is None


def test_turn_timing_record_is_exact_arithmetic_over_the_stamps():
    rx = {"burst_end_mono": 100.0, "resolve_mono": 100.107, "localize_s": 0.15, "decode_s": 0.1,
          "decode_passes": 1, "n_slots": 3, "speculative_decodes": 0, "speculative_s": 0.0,
          "stop_s": 0.002, "window_close_mono": 100.36, "after_decode_done_mono": 100.37}
    tx = {"tx_built_mono": 100.38, "ptt_on_start": 100.381, "ptt_on_done": 100.431,
          "play_done": 102.231, "release_done": 102.431, "release_verdict": "confirmed",
          "release_attempts": 1,
          "play": {"path": "duplex", "first_feed_delay_s": 0.04, "dac_wait_s": 0.2}}
    r = station.turn_timing_record(rx, tx, airtime_s=1.725)
    assert r["burst_end_to_resolve_s"] == pytest.approx(0.107)
    assert r["resolve_to_close_s"] == pytest.approx(0.253)
    assert r["after_decode_s"] == pytest.approx(0.01)
    assert r["tx_build_s"] == pytest.approx(0.01)
    assert r["ptt_on_s"] == pytest.approx(0.05)
    assert r["play_s"] == pytest.approx(1.8) and r["play_overhead_s"] == pytest.approx(0.075)
    assert r["release_s"] == pytest.approx(0.2) and r["keyed_s"] == pytest.approx(2.05)
    assert r["reply_latency_s"] == pytest.approx(0.431)
    assert r["play_path"] == "duplex" and r["dac_wait_s"] == 0.2


def test_turn_timing_record_leaves_missing_stages_as_none():
    r = station.turn_timing_record(None, {"ptt_on_start": 1.0, "ptt_on_done": 1.1}, airtime_s=1.0)
    assert r["reply_latency_s"] is None and r["localize_s"] is None and r["play_s"] is None
    assert r["ptt_on_s"] == pytest.approx(0.1)


@pytest.mark.slow
def test_an_idle_connect_inside_a_weak_longer_detection_resolves_at_its_own_end():
    """The station's own receiver on B's first idle window at -6 dB@4k (stack-sim 2026-11-11, replayed): three
    undecodable coherent CONNECTs, then a rung-7 CONNECT at 56 s. A weak L384 crossing scheduled an 84 s span and the
    CONNECT's own preamble was suppressed inside it: seed 2 resolved 77.9 s after the CONNECT's end (5 of 12 seeds
    late before the fix, 0 after). The reply then came late, was deferred, and the connect degenerated."""
    import numpy as np
    from arq.frame import Frame, FrameType
    from arq.link import _ROBUST_CONNECT_BITS, AdaptiveLink
    from arq.phy import resample_rational
    from arq.streaming_rx import StreamingReceiver
    from arq.turn import TurnRole, TurnSession
    from channel_sim.awgn import snr4k_noise_var
    from radio.streaming import MockStreamingCapture, ScriptedEmission
    from scripts.tests.test_idle_dead_burst import _args
    fs = 48000.0

    def burst(link, rung):
        f = Frame(type=FrameType.CONNECT, session_id=42, end_of_turn=True, burst_len=1, rate_idx=rung,
                  payload=TurnSession(TurnRole.INITIATOR, session_id=42)._connect_payload())
        return resample_rational(np.asarray(link.transmit_burst([f.to_bits(link.k)]), float), float(link.fs), fs)

    a = AdaptiveLink(robust_control=True)
    r7, c3 = burst(a._robust_ctl_link(7, _ROBUST_CONNECT_BITS), 7), burst(a.link(3), 3)
    p = float(np.mean(r7 ** 2))
    c3 = c3 * np.sqrt(p / np.mean(c3 ** 2))
    em = [ScriptedEmission(t, c3) for t in (3.0, 27.0, 34.0)] + [ScriptedEmission(56.0, r7)]
    end = 56.0 + r7.size / fs
    cap = MockStreamingCapture(fs=fs, emissions=em, duration_s=end + 160.0, seed=2,
                               noise_std=float(np.sqrt(snr4k_noise_var(p, -6.0, fs, band="real"))))
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    cap.start()
    link, sess = station.build(_args(["--role", "responder", "--session-id", "42", "--callsign", "JA1CALL"]))
    act = sess.start()
    rx = StreamingReceiver(link, sess, scheduled_end=None, crawl_detector=True)
    out = rx.capture_burst(cap, act, None)
    assert any(h is not None and getattr(h, "type", None) is FrameType.CONNECT for h in out.heard)
    assert float(out.elapsed_at_stop_s) - end < 1.0, float(out.elapsed_at_stop_s) - end


def test_every_logged_receiver_counter_is_a_field_of_the_receivers_accounting():
    """The `rx` record's counters are read with a default of 0, so a misspelt name would log zeros for ever."""
    import dataclasses

    from arq.streaming_rx import PollAccounting

    fields = {f.name for f in dataclasses.fields(PollAccounting)}
    assert set(station._CRAWL_COUNTS) <= fields, set(station._CRAWL_COUNTS) - fields
