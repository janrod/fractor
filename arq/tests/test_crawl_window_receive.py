"""The in-session streaming window must not lose a crawl burst it could decode.

Two defects, found 2026-09-27 (`docs/bench_results/crawl_window_ceiling_2026-09-27.md`,
`passband-sim`, `scripts/run_crawl_window_ceiling.py`), both in `StreamingReceiver`:

1. **The onset detector is blind to the crawl family.** The sliding detector is the anchor's
   COHERENT Schmidl-Cox; a split-baud preamble does not register, so the first CFAR crossing in
   the prior window is noise or burst content -- and a crawl burst that starts at the turnaround
   has that crossing INSIDE it. The decoded span then starts after the preamble. Measured on
   rung 4, ccir_moderate + 8 Hz, 24 paired seeds: -8 dB@4k 6/24 -> 24/24, 0 dB 14/24 -> 24/24
   once the whole-buffer fallback is used; the lost span started a median 4.9 s inside the burst.
2. **The window after a rate command is priced for the previous rung.** `advance` freezes the
   action's `listen_s` before the report that commands the new rung is keyed, so a responder that
   had just commanded rung 7 listened 5.39 s for a 25.56 s frame: cut at the ceiling when the
   carrier tracker is blind, an arena overrun (RuntimeError out of the station loop) when it is
   not.

Each test runs the fixed receiver against the pre-fix one (`commanded_ceiling=False`) on the same audio. (The
onset half of the fix, `robust_onset_blind`, went with the onset localization it guarded: the frame-driven receiver
decodes each frame over its own span, `prd_frame_driven_receiver_2026-11-22.md`.)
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
from arq.streaming_rx import (OnsetEstimate, StreamingReceiver,     # noqa: E402
                              commanded_listen_floor_s)
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession  # noqa: E402
from channel_sim.awgn import snr4k_noise_var                        # noqa: E402
from radio.streaming import MockStreamingCapture, ScriptedEmission  # noqa: E402
from arq.tests._report import report

PRE = dict(commanded_ceiling=False)
REPLY_AT_S = 0.5
#: A crawl-rung report for each ladder: rung 4 and rung 7 both declare -11.0 dB@4k.
REPORT_DB = {4: -12.0, 7: -9.0}


def _session(link: AdaptiveLink) -> TurnSession:
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s,
                     k_of_rate=lambda r: link.link(r).k,
                     airtime_of_rate=link.rung_worst_frame_airtime_s)
    sess = TurnSession(TurnRole.INITIATOR, session_id=42, k=link.k, config=cfg)
    sess.start()
    assert not sess.is_idle
    return sess


def _receiver(rung: int, **kw):
    """A receiver whose last keyed report commanded crawl ``rung`` (on ladder [8, rung])."""
    link = AdaptiveLink(rungs=[3, rung], adaptive=True)
    link._reported_snr = REPORT_DB[rung]            # recorded as keyed: rx_rung follows
    assert link.rx_rung == rung
    sess = _session(link)
    link.expected_session_id = 42     # as `absorb_window` sets in session: the compact DATA CRC seed
    return link, sess, StreamingReceiver(link, sess, **kw)


def _burst48(rung: int, payload: bytes) -> tuple[np.ndarray, list[Frame]]:
    """One real DATA frame (end_of_turn) keyed on crawl ``rung``, resampled to the 48 kHz card."""
    tx = AdaptiveLink(rungs=[3, rung], adaptive=True)
    report(tx, REPORT_DB[rung], 0.1)
    assert tx.tx_rung == rung
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=0, payload=payload,
                    end_of_turn=True)]
    audio, r = tx.transmit(frames, built_k=tx.tx_k)
    assert r == rung
    return resample_rational(audio, float(tx.link(r).fs), float(tx.capture_fs)), frames


def _capture(audio48: np.ndarray, *, snr4k_db: float | None, duration_s: float, seed: int = 3):
    fs = 48000.0
    std = (1e-4 if snr4k_db is None else
           float(np.sqrt(snr4k_noise_var(float(np.mean(audio48 ** 2)), snr4k_db, fs,
                                         band="real"))))
    cap = MockStreamingCapture(fs=fs, emissions=[ScriptedEmission(REPLY_AT_S + 0.1, audio48)],
                               duration_s=duration_s, noise_std=std, seed=seed)
    cap.advance = lambda dt: cap.advance_to(cap.elapsed_s() + dt)
    cap.start()
    return cap


def _decoded(burst, frames) -> bool:
    heard = [f for f in burst.heard if f is not None]
    return len(heard) == len(frames) and all(h.payload == f.payload
                                             for h, f in zip(heard, frames))


# --------------------------------------------------------------------------- #
# 1. The coherent onset is not evidence about a crawl burst.
# --------------------------------------------------------------------------- #

def test_the_commanded_floor_holds_one_frame_of_the_commanded_rung_and_is_idle_inert():
    link, sess, _rx = _receiver(7)
    frame_s = link.rung_worst_frame_airtime_s(7)
    assert frame_s == pytest.approx(25.563, abs=0.01)
    floor = commanded_listen_floor_s(link, sess)
    assert floor == pytest.approx(frame_s + sess.turnaround_s + sess.cfg.listen_guard_s)

    idle = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k,
                       config=TurnConfig(frame_airtime_s=1.58))
    assert idle.is_idle and commanded_listen_floor_s(link, idle) == 0.0


def test_a_silent_window_after_commanding_rung_7_waits_for_a_rung_7_frame():
    """The under-priced ceiling as the station has it: 5.39 s, the anchor-priced window the
    harness traced. With the tracker blind (no carrier), the pre-fix window closes at 5.39 s,
    ~20 s before a rung-7 frame that started at the turnaround could have finished."""
    stops = {}
    for name, kw in (("pre", PRE), ("fixed", {})):
        link, _sess, rx = _receiver(7, **kw)
        cap = MockStreamingCapture(fs=48000.0, emissions=[], duration_s=40.0,
                                   noise_std=1e-3, seed=5)
        cap.advance = lambda dt, c=cap: c.advance_to(c.elapsed_s() + dt)
        cap.start()
        burst = rx.capture_burst(cap, TurnAction(listen_s=5.39), REPLY_AT_S)
        stops[name] = (burst.burst_end_reason, float(burst.elapsed_at_stop_s))
    # The pre-fix window closes long before a rung-7 frame could finish (since v8 one rule-5 look, a preamble, past it).
    assert stops["pre"][0] == "ceiling" and stops["pre"][1] < REPLY_AT_S + link.rung_worst_frame_airtime_s(7), stops
    assert stops["fixed"][0] == "ceiling"
    assert stops["fixed"][1] >= REPLY_AT_S + link.rung_worst_frame_airtime_s(7), stops


def test_a_strong_rung_7_frame_after_the_command_no_longer_overruns_the_arena():
    """With the carrier up the ceiling defers, so the pre-fix window ran past its 24.4 s arena
    (max(5.39, 15) + 5.39 + 4) and RAISED -- out of `receive_streaming`, out of the station
    loop. The fixed window holds the frame and decodes it.

    Since 2026-09-30 the pre-fix configuration no longer raises either: the stuck-carrier bound
    (`acct.stuck_carrier_resolutions`, ceiling + the longest burst) resolves it inside the arena. It
    is kept as the control that the bound, not luck, is what stops the overrun."""
    audio, frames = _burst48(7, b"FRACTOR" * 8)
    _l, _s, pre = _receiver(7, **PRE)
    pre.capture_burst(_capture(audio, snr4k_db=None, duration_s=60.0),
                      TurnAction(listen_s=5.39), REPLY_AT_S)          # must not raise
    _l, _s, fixed = _receiver(7)
    burst = fixed.capture_burst(_capture(audio, snr4k_db=None, duration_s=60.0),
                                TurnAction(listen_s=5.39), REPLY_AT_S)
    assert _decoded(burst, frames), burst.burst_end_reason


def test_the_commanded_floor_holds_the_mirror_rungs_frame_too(monkeypatch):
    """stack-sim 2026-11-09 (ramp): after keying rung-9 DATA the window was priced for the commanded coherent rung, and
    the peer's 18.2 s mirror KEEPALIVE on rung 9 outlasted it; the next DATA keyed into it (12.3 s collision)."""
    link = AdaptiveLink(rungs=[3, 9, 10], adaptive=True)
    sess = _session(link)
    coherent = commanded_listen_floor_s(link, sess)
    monkeypatch.setattr(AdaptiveLink, "_mirror_listen_rung", lambda self: 9)
    with_mirror = commanded_listen_floor_s(link, sess)
    assert with_mirror == pytest.approx(link.rung_worst_frame_airtime_s(9) + sess.turnaround_s
                                        + sess.cfg.listen_guard_s)
    assert with_mirror > coherent + 10.0, (coherent, with_mirror)
