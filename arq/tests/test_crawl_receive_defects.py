"""Three crawl-rung receive defects in `StreamingReceiver`, fixed 2026-09-28.

`docs/bench_results/crawl_receive_defects_2026-09-28.md` (`passband-sim`, the measurements);
this file pins each mechanism on the receiver itself.

1. **D1 -- the onset fix did not reach robust CONTROL windows.** `_onset_is_blind` read the decode
   plan, and an idle robust-capable responder's plan is `(8,)`, coherent -- while `receive` tries
   the robust control candidates FIRST on that window. So the coherent CFAR onset still anchored
   the span and a rung-6 CONNECT arriving early in the idle window was lost (11/12 at a 1 s
   offset). The window's rule is now `AdaptiveLink.robust_rx_scan`, the gate `receive` itself runs.
2. **D2 -- a robust-only ladder crashed the receiver.** [4, 5, 6] at 4 kHz passes the
   capture-rate check, and its anchor's `ota` is a `SplitBaudLink` with no coherent `_detect`:
   `AttributeError` out of the first poll. Not a ladder the station can build (`session_rungs()`
   is coherent-first); the receiver now runs energy-only with the onset blind, as a crawl window
   does on the mixed ladder.
3. **D3 -- the station replied INTO the peer's still-running crawl burst.** A carrier-drop
   speculative decode inside a fade dip decodes a crawl frame from a partial capture (rung 6
   from 50 % of its frame, rung 7 from 70 %: AWGN, +8/+15 dB@4k, 6/6), returns `end_of_turn`,
   and the window resolved up to 29 s before the burst ended. The decoded frame's own geometry
   says when it ends; the resolution is held until then.

Each test runs the fixed receiver against the receiver before the change on the same audio
(`hold_to_burst_end=False`; the onset half, `control_onset_blind`, went with onset localization, 2026-11-22).
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np                                                  # noqa: E402
import pytest                                                       # noqa: E402

from arq.frame import Frame, FrameType                              # noqa: E402
from arq.link import AdaptiveLink                                   # noqa: E402
from arq.phy import resample_rational                               # noqa: E402
from arq.streaming_rx import OnsetEstimate, StreamingReceiver       # noqa: E402
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession  # noqa: E402
from channel_sim.awgn import snr4k_noise_var                        # noqa: E402
from radio.streaming import MockStreamingCapture, ScriptedEmission  # noqa: E402
from arq.tests._report import report

REPLY_AT_S = 0.5
REPORT_DB = {4: -12.0, 7: -9.0}


def _cfg(link: AdaptiveLink) -> TurnConfig:
    return TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                      cold_start_frame_airtime_s=(
                          max(link.rung_worst_frame_airtime_s(r) for r in link.rungs)
                          if link.robust_control_available else None),
                      k_of_rate=lambda r: link.link(r).k,
                      airtime_of_rate=link.rung_worst_frame_airtime_s)


def _in_session(link: AdaptiveLink) -> TurnSession:
    sess = TurnSession(TurnRole.INITIATOR, session_id=42, k=link.k, config=_cfg(link))
    sess.start()
    assert not sess.is_idle
    # What `absorb_window` sets once a session exists: a compact DATA frame's CRC is seeded by it.
    link.expected_session_id = 42
    return sess


def _capture(audio: np.ndarray, fs: float, *, snr4k_db: float | None, duration_s: float,
             at_s: float = REPLY_AT_S + 0.1, seed: int = 3):
    std = (1e-4 if snr4k_db is None else
           float(np.sqrt(snr4k_noise_var(float(np.mean(audio ** 2)), snr4k_db, fs, band="real"))))
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(at_s, audio)],
                               duration_s=duration_s, noise_std=std, seed=seed)
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    cap.start()
    return cap


def _decoded(burst, frames) -> bool:
    heard = [f for f in burst.heard if f is not None]
    return len(heard) == len(frames) and all(h.payload == f.payload and h.type == f.type
                                             for h, f in zip(heard, frames))


def _data_burst(rung: int, payload: bytes, fs_out: float) -> tuple[np.ndarray, list[Frame]]:
    """One DATA frame (end_of_turn) on crawl ``rung``, at the capture rate ``fs_out``."""
    tx = AdaptiveLink(rungs=[3, rung] if rung != 4 or fs_out > 4000 else [4, 5, 6],
                      adaptive=True)
    if rung in REPORT_DB and tx.anchor != rung:
        report(tx, REPORT_DB[rung], 0.1)
    assert tx.tx_rung == rung, tx.tx_rung
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=0, payload=payload,
                    end_of_turn=True)]
    audio, r = tx.transmit(frames, built_k=tx.tx_k)
    assert r == rung
    return resample_rational(audio, float(tx.link(r).fs), fs_out), frames


# --------------------------------------------------------------------------- #
# D1. A window that tries the robust control candidates cannot trust the coherent onset.
# --------------------------------------------------------------------------- #
def test_robust_rx_scan_is_receives_own_gate():
    """The predicate the receiver and the window model read is `receive`'s gate, term for term."""
    robust = AdaptiveLink(robust_control=True)
    robust.short_control_last = False  # the gate terms below, not the 2026-09-30 short-control default
    assert robust.robust_control_available
    assert robust.robust_rx_scan(idle=True, expect_control=False), "the idle availability scan"
    assert not robust.robust_rx_scan(idle=False, expect_control=False)
    assert not robust.robust_rx_scan(idle=False, expect_control=True), "not routed robustly yet"
    robust.engage_robust_establishment()
    assert robust.robust_rx_scan(idle=False, expect_control=True), "engaged: control is robust"
    plain = AdaptiveLink()
    plain.short_control_last = False  # the gate terms below, not the 2026-09-30 short-control default
    assert not plain.robust_rx_scan(idle=True, expect_control=False)


# --------------------------------------------------------------------------- #
# D2. A split-baud anchor has no coherent detector; the receiver must not need one.
# --------------------------------------------------------------------------- #
def test_a_robust_only_ladder_receives_without_a_coherent_detector():
    link = AdaptiveLink(rungs=[4, 5, 6], robust_control=True, adaptive=True)
    assert link.anchor == 4 and float(link.capture_fs) == 4000.0
    sess = _in_session(link)
    rx = StreamingReceiver(link, sess)                     # used to raise AttributeError at poll 1
    assert not rx._has_coherent_detector
    assert rx.detect_cfar(np.zeros(2000)) == (0.0, -1)
    audio, frames = _data_burst(4, b"\x5a", 4000.0)
    cap = _capture(audio, 4000.0, snr4k_db=None, duration_s=40.0)    # rung 4's 448-bit DATA frame is 29.7 s (v8)
    burst = rx.capture_burst(cap, TurnAction(listen_s=20.0), REPLY_AT_S)
    assert _decoded(burst, frames), burst.burst_end_reason
    assert rx.acct.detect_polls == 0 and burst.onset.span_anchor == "frame"   # a frame's span, never the window


# --------------------------------------------------------------------------- #
# D3. A decoded handoff is not the end of the frame's audio.
# --------------------------------------------------------------------------- #
def test_a_robust_data_decode_records_its_link_and_preamble_start():
    """`_decoded_burst_end_elapsed` needs both; a robust DATA decode used to leave
    `last_reply_at_s` None (`SplitBaudRxInfo` says `timing`, not `frame_start`)."""
    link = AdaptiveLink(rungs=[3, 4], adaptive=True)
    link._reported_snr = REPORT_DB[4]
    link.expected_session_id = 42          # in session: the compact DATA frame's CRC seed
    assert link.rx_rung == 4
    fs = float(link.capture_fs)
    audio, frames = _data_burst(4, b"\xa5", fs)
    at = 1.0
    span = np.concatenate([np.zeros(int(at * fs)), audio, np.zeros(int(fs))])
    span += 1e-4 * np.random.default_rng(1).standard_normal(span.size)
    heard, _m, used = link.receive(span, 1, idle=False, expect_control=False, fs=fs,
                                   slots_at=lambda r: link.link(r).slots_in_span(span.size / fs))
    assert used == 4 and heard[0] is not None and heard[0].payload == frames[0].payload
    assert link.last_decode_link is link.link(4) and link.last_decode_link.is_robust
    lead = float(link.link(4).ota.cfg.lead_silence_s)
    assert link.last_reply_at_s == pytest.approx(at + lead, abs=0.05)


def test_the_burst_end_is_computed_for_a_robust_decode_only():
    link = AdaptiveLink(rungs=[3, 7], adaptive=True)
    rx = StreamingReceiver(link, _in_session(link))
    onset = OnsetEstimate(sample=None, cfar=0.0, confident=False, span_start=int(2.0 * rx.fs))
    decoded = ([None], float("nan"), np.zeros(1), onset, True, 7)
    link.last_decode_link, link.last_reply_at_s = link.link(7), 1.0
    ota = link.link(7).ota
    on_air = (ota.preamble_samples + ota.payload_samples) / 4000.0 + ota.cfg.tail_silence_s
    assert rx._decoded_burst_end_elapsed(decoded) == pytest.approx(2.0 + 1.0 + on_air)
    assert on_air == pytest.approx(link.link(7).frame_airtime_s - ota.cfg.lead_silence_s)
    link.last_decode_link = link.link(3)                    # a coherent decode: no hold
    assert rx._decoded_burst_end_elapsed(decoded) is None
    link.last_decode_link, link.last_reply_at_s = link.link(7), None
    assert rx._decoded_burst_end_elapsed(decoded) is None   # no timing: no hold
    rx.hold_to_burst_end = False
    link.last_reply_at_s = 1.0
    assert rx._decoded_burst_end_elapsed(decoded) is None   # the A/B arm


def test_short_control_last_default_does_not_change_the_receive_windows():
    """Owner gate 2026-09-30: the short-control switches are on by default, but the last-resort
    short pass is not a robust-scan term, so the streaming receiver's windows (onset spans, idle
    carrier edges, blind-gap timing) are exactly what they were. Folding it in moved 18 guards."""
    robust = AdaptiveLink(robust_control=True)
    assert robust.short_control_last and robust.short_control_last_no_mirror
    assert robust.mirror_release_on_rx_snr and robust.robust_connect_while_unconfirmed   # on 2026-10-25
    assert not robust.robust_rx_scan(idle=False, expect_control=False)
