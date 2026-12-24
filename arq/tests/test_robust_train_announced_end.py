"""A robust TRAIN whose last block is lost ends at its announced end and is answered (defect fixed 2026-11-27).

The frame-driven receiver holds a robust train that announced more blocks than it decoded to the end those blocks
announce, decodes the span again (audit 4.6), and resolves there. It resolved with the robust branch's label,
"detected", so the turn never saw the burst as over (`TurnConfig.reply_at_announced_end`, owner gate 2026-10-06: every
incumbent replies at start + known length): a train whose handoff block was lost went unanswered until the sender's
ceiling and was resent whole. Traced on protosim's -13 dB fade (`docs/bench_results/v9_r3_step2_2026-11-26.md`): two
of three rung-7 blocks decoded, no reply, the whole train keyed again 104 s later.

Reproduced here as `test_announced_end.py` does for a coherent burst: a three-block rung-7 train, its last block
replaced at the source by noise of the same power, into an in-session receiver that commands rung 7.
"""
import numpy as np
import pytest

from arq.frame import Frame, FrameType
from arq.link import AdaptiveLink
from arq.phy import resample_rational
from arq.streaming_rx import StreamingReceiver
from arq.turn import TurnAction, TurnConfig, TurnRole, TurnSession
from arq.wallclock_sim import RadioChannel, WallClockStreamingCapture

RUNG = 7
N = 3
SNR_DB = 0.0          # well above rung 7's -11 dB floor: only the jammed block can fail


def _run(jam_last: bool):
    tx = AdaptiveLink(robust_control=True)
    rl = tx.link(RUNG)
    frames = [Frame(type=FrameType.DATA, session_id=42, seq=i * 100, rate_idx=RUNG, payload=bytes([i + 1]) * 100,
                    burst_len=N, end_of_turn=(i == N - 1)) for i in range(N)]
    audio = np.asarray(rl.transmit_burst([f.to_bits(rl.k) for f in frames]), dtype=float)
    fs = rl.fs
    burst_s = audio.size / fs
    if jam_last:
        frame_s = rl.keydown_airtime_s(N) - rl.keydown_airtime_s(N - 1)
        active = np.flatnonzero(np.abs(audio) > 1e-9)
        end = active[-1] / fs
        i0, i1 = int((end - frame_s) * fs), int(end * fs)
        rms = float(np.sqrt(np.mean(audio[active] ** 2)))
        audio = audio.copy()
        audio[i0:i1] = rms * np.random.default_rng(7).standard_normal(i1 - i0)
    link = AdaptiveLink(robust_control=True)
    fs_cap = float(link.capture_fs)                  # the station captures at the link's rate, not rung 7's 4 kHz
    audio = resample_rational(audio, fs, fs_cap)
    ch = RadioChannel(fs_cap, snr4k_db=SNR_DB, cfo_hz=0.0, seed=1)
    t0 = 0.5
    ch.emit("initiator", t0, audio)
    clock = {"t": t0}
    cap = WallClockStreamingCapture(ch, "responder", t0=t0, now=lambda: clock["t"])
    cap.advance = lambda dt: clock.__setitem__("t", clock["t"] + dt)
    cap.start()
    link._report_rungs = [link.anchor, RUNG]          # our newest command named rung 7: the train is expected there
    cfg = TurnConfig(frame_airtime_s=link.link(link.anchor).frame_airtime_s, k_of_rate=lambda r: link.link(r).k)
    sess = TurnSession(TurnRole.RESPONDER, session_id=42, k=link.k, config=cfg)
    rx = StreamingReceiver(link, sess)
    out = rx.receive_window(cap, TurnAction(frames=[], listen_s=burst_s + 60.0), reply_at_s=0.0)
    return out, rx, burst_s


@pytest.mark.slow
def test_a_robust_train_whose_last_block_is_lost_resolves_at_its_announced_end():
    out, rx, burst_s = _run(jam_last=True)
    assert out.n_heard == N - 1, out.n_heard
    assert out.burst_end_reason == "announced_end"
    assert rx.acct.announced_end_resolutions == 1
    assert out.elapsed_at_stop_s < burst_s + 10.0, (out.elapsed_at_stop_s, burst_s)


@pytest.mark.slow
def test_a_whole_robust_train_is_unchanged():
    out, rx, _burst_s = _run(jam_last=False)
    assert out.n_heard == N and out.burst_end_reason == "end_of_turn"
    assert rx.acct.announced_end_resolutions == 0
