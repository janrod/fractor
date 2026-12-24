"""The stand-in `sounddevice` over a live medium, in real time: continuity, and a rung decoded through it.

PRD known-good tests 1 and 2 (`docs/reference/prd_stack_sim_2026-11-08.md` §3).
"""
from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from stacksim import netsd
from stacksim.medium import Medium


@pytest.fixture
def medium():
    m = Medium(lambda tx, rx, t: 30.0)
    port = m.serve("127.0.0.1", 0)
    yield m, port
    m.stop()


def test_an_input_stream_is_continuous_and_reads_the_scheduled_noise(medium):
    m, port = medium
    c = netsd.configure("127.0.0.1", port, "B")
    s = netsd.InputStream(device=0, samplerate=c.fs, channels=1, blocksize=1024)
    s.start()
    time.sleep(3.0)
    k = s.read_available
    y, overflowed = s.read(k)
    t_end = s.time
    s.close()
    assert y.shape == (k, 1) and not overflowed
    assert k >= 2.5 * c.fs
    assert t_end == pytest.approx(c.vindex / c.fs, abs=1.0)  # the stream's clock is the medium's sample count
    assert c.gaps == 0                                       # every block, none dropped or repeated
    assert np.var(y) == pytest.approx(m.noise_var, rel=0.1)


def test_a_callback_stream_still_serves_the_revisions_before_2t(medium):
    """Every revision before 2026-12-12 captures on a callback stream, and lockstep_diff runs both revisions under this
    one harness: its blocks arrive re-cut, stamped back to back, none dropped, and a blocking read on it is refused."""
    m, port = medium
    c = netsd.configure("127.0.0.1", port, "B")
    got, stamps = [], []
    lock = threading.Lock()

    def cb(indata, frames, ti, status):
        with lock:
            got.append(indata[:, 0].copy())
            stamps.append(ti.inputBufferAdcTime)

    s = netsd.InputStream(device=0, samplerate=c.fs, channels=1, blocksize=1024, callback=cb)
    s.start()
    time.sleep(3.0)
    with pytest.raises(netsd.PortAudioError):
        s.read(16)
    s.close()
    with lock:
        y, ts = np.concatenate(got), np.array(stamps)
    assert y.size >= 2.5 * c.fs
    assert np.allclose(np.diff(ts), 1024 / c.fs)       # every block, none dropped or repeated
    assert c.gaps == 0
    assert np.var(y) == pytest.approx(m.noise_var, rel=0.1)


def test_a_rung_3_burst_decodes_bit_exact_through_the_medium(medium):
    from arq.frame import Frame, FrameType
    from arq.phy import RungLink
    m, port = medium
    a = netsd._Client("127.0.0.1", port, "A")
    b = netsd.configure("127.0.0.1", port, "B")
    link = RungLink(3)
    assert float(link.fs) == b.fs
    bits = np.asarray(Frame(FrameType.DATA, seq=1, payload=b"stack-sim").to_bits(link.k), dtype=int)
    burst = np.asarray(link.transmit_burst([bits]), dtype=np.float32)
    n = burst.size + int(1.0 * b.fs)
    rec = netsd.rec(n, samplerate=b.fs)
    time.sleep(0.2)
    a.ptt(True)
    time.sleep(0.05)
    a.send(netsd.wire.TX, burst.astype("<f4").tobytes())
    time.sleep(burst.size / b.fs + 0.1)
    a.ptt(False)
    netsd.wait()
    rx, _ = link.receive_burst(np.asarray(rec[:, 0], dtype=float), 1)
    assert rx and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)
    kd = [k for k in m.keydowns if k["station"] == "A"]
    assert len(kd) == 1 and kd[0]["t_end"] - kd[0]["t_start"] == pytest.approx(burst.size / b.fs + 0.15, abs=0.08)


#: About 0.5-1.5 s of `sum(range(...))` on the bench Macs: longer than the old sender's 0.3 s lead.
STALL_N = 60_000_000


@pytest.fixture
def medium_process():
    """The medium in its own process, as it runs in use: an in-process medium is frozen by the stall under test."""
    import json
    import socket
    import subprocess
    import sys
    from pathlib import Path
    with socket.socket() as s_:
        s_.bind(("127.0.0.1", 0))
        port = s_.getsockname()[1]
    log = Path(__file__).parent / f"_medium_{port}.jsonl"
    p = subprocess.Popen([sys.executable, "-m", "stacksim.medium", "--host", "127.0.0.1", "--port", str(port),
                          "--snr", "30", "--log", str(log)], cwd=Path(__file__).resolve().parents[2])
    # Wait for the medium to listen, not a fixed 1.5 s: under a loaded blast radius (12 workers on the Mac mini,
    # 2026-12-08) the child had not bound its port by then and the station's connect was refused.
    deadline = time.monotonic() + 20.0
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            break
        except OSError:
            if p.poll() is not None or time.monotonic() > deadline:
                p.terminate()
                raise
            time.sleep(0.1)
    yield port, log
    p.terminate()
    p.wait(10)
    log.unlink(missing_ok=True)


def test_a_play_survives_the_station_holding_the_interpreter_lock(medium_process):
    """A real sd.play hands its buffer to PortAudio's C side, so the station's own CPU cannot starve its output.

    Three senders failed this on 2026-11-08 (paced 0.3 s ahead from a thread; all at once from a thread; and the
    thread itself never starting until the stall ended). Here A's main thread holds the lock in one C call for
    ~0.5-1.5 s right after play() returns, while a 3 s tone plays; B must hear the tone with no silent block."""
    import json
    from stacksim.medium import P_REF
    from channel_sim.awgn import snr4k_noise_var
    port, log = medium_process
    a = netsd.configure("127.0.0.1", port, "A")
    b = netsd._Client("127.0.0.1", port, "B")
    got, lock, done = [], threading.Lock(), threading.Event()

    def reader():                       # the capture's I/O thread: take what is queued, never block holding a lock
        while not done.is_set():
            k = s.read_available
            if k:
                x, _ = s.read(k)
                with lock:
                    got.append(x[:, 0].copy())
            time.sleep(0.005)

    s = netsd.InputStream(device=0, samplerate=b.fs, channels=1, blocksize=480)
    s._c = b
    s.start()
    th = threading.Thread(target=reader, daemon=True)
    th.start()
    time.sleep(0.3)
    a.ptt(True)
    t = np.arange(int(3.0 * a.fs)) / a.fs
    netsd.play((0.05 * np.sin(2 * np.pi * 1517.3 * t)).astype(np.float32), samplerate=a.fs)
    # One long call inside C holds the interpreter lock throughout (a pure-Python loop hands it over every 5 ms,
    # which is why that form of this test passed against the broken sender).
    sum(range(STALL_N))
    netsd.wait()
    a.ptt(False)
    time.sleep(0.5)
    done.set()
    th.join(2.0)
    s.close()
    with lock:
        y = np.concatenate(got)
    r = np.sqrt(np.mean(y[: y.size // 480 * 480].reshape(-1, 480) ** 2, axis=1))
    noise = np.sqrt(snr4k_noise_var(P_REF, 0.0, b.fs, band="real"))
    keyed = r > 3 * noise
    first, last = np.argmax(keyed), len(keyed) - 1 - np.argmax(keyed[::-1])
    assert last - first >= int(2.9 / 0.01)                        # the whole tone arrived
    assert keyed[first:last + 1].all()                            # with no silent block inside it
    events = [json.loads(line)["event"] for line in open(log)]
    assert "tx_underrun" not in events
