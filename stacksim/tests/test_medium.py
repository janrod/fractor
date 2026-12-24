"""The medium against closed forms: the noise convention, half-duplex muting, PTT gating, the truth log."""
from __future__ import annotations

import numpy as np
import pytest

from channel_sim.awgn import snr4k_noise_var
from stacksim.medium import Medium, _Station, collisions, parse_knots, piecewise


def _medium(snr_db: float = 0.0, **kw) -> Medium:
    m = Medium(lambda tx, rx, t: snr_db, **kw)
    for name in ("A", "B"):
        m.stations[name] = _Station(name=name, sock=None)
    return m


def _keyed_tone(m: Medium, st: _Station, amp: float, blocks: int) -> None:
    # 1517.3 Hz, not a divisor of 48 kHz: a 1500 Hz sine is exactly 0 every 16th sample, and the medium (like
    # `channel_sim.awgn.tx_power`) leaves exact zeros out of the reference power as silence.
    t = np.arange(blocks * m.block) / m.fs
    drive = st.queue_tx((amp * np.sin(2 * np.pi * 1517.3 * t)).astype(np.float32), m.p_ref)
    assert drive == pytest.approx(0.5 * amp ** 2, rel=0.01)
    st.ptt_wanted = True


def test_the_noise_floor_is_constant_whatever_the_schedule():
    for snr in (-10.0, 6.0, 30.0):
        m = _medium(snr_db=snr)
        y = np.concatenate([m.step()["B"] for _ in range(200)])
        assert np.var(y) == pytest.approx(snr4k_noise_var(m.p_ref, 0.0, m.fs, band="real"), rel=0.05)


@pytest.mark.parametrize("amp,snr", [(0.2, 0.0), (0.03, 9.0)])
def test_a_key_down_lands_at_its_scheduled_snr_whatever_its_drive(amp, snr):
    m = _medium(snr_db=snr)
    _keyed_tone(m, m.stations["A"], amp=amp, blocks=300)
    y = np.concatenate([m.step()["B"] for _ in range(300)])
    sig = np.var(y) - m.noise_var
    assert 10 * np.log10(sig / m.p_ref) == pytest.approx(snr, abs=0.2)


def test_a_keyed_station_hears_nothing_and_unkeyed_audio_is_not_radiated():
    m = _medium(snr_db=30.0)
    a, b = m.stations["A"], m.stations["B"]
    _keyed_tone(m, a, amp=0.2, blocks=20)
    got = m.step()
    assert not np.any(got["A"])                       # half-duplex: A is keyed, its receive is muted
    b.tx.append(np.full(m.block, 0.3, dtype=np.float32))  # B plays with PTT off
    m.stations["A"].ptt_wanted = False
    for _ in range(3):
        got = m.step()
    assert b.unkeyed_audio_blocks == 1
    assert np.var(got["A"]) == pytest.approx(m.noise_var, rel=0.3)   # noise only: B's unkeyed audio never reached A


def test_the_truth_log_records_keydowns_and_their_overlap():
    m = _medium()
    a, b = m.stations["A"], m.stations["B"]
    _keyed_tone(m, a, amp=0.1, blocks=50)
    for _ in range(20):
        m.step()
    _keyed_tone(m, b, amp=0.1, blocks=50)
    for _ in range(30):
        m.step()
    a.ptt_wanted = False
    for _ in range(10):
        m.step()
    b.ptt_wanted = False
    m.step()
    kd = {k["station"]: k for k in m.keydowns}
    assert kd["A"]["t_start"] == 0.0 and kd["A"]["t_end"] == pytest.approx(0.5)
    assert kd["A"]["mean_power"] == pytest.approx(m.p_ref, rel=0.02)   # normalised on arrival
    (c,) = collisions(m.keydowns)
    assert c["overlap_s"] == pytest.approx(0.3)


def test_a_schedule_interpolates_between_knots():
    f = piecewise(parse_knots("0:12,60:-6,300:-6,320:12"))
    assert [f(0), f(30), f(200), f(310), f(999)] == pytest.approx([12.0, 3.0, -6.0, 3.0, 12.0])
    assert parse_knots("8") == [(0.0, 8.0)]


def test_the_first_key_down_of_a_session_reads_its_scheduled_snr():
    """The regression that set the design: the first build's first CONNECT read +5.2 dB@4k against +12."""
    from arq.frame import Frame, FrameType
    from arq.phy import RungLink
    link = RungLink(3)
    bits = np.asarray(Frame(FrameType.DATA, seq=1, payload=b"x").to_bits(link.k), dtype=int)
    burst = np.asarray(link.transmit_burst([bits]), dtype=np.float32)
    m = _medium(snr_db=12.0)
    ys = [m.step()["B"] for _ in range(100)]
    a = m.stations["A"]
    a.queue_tx(0.066 * burst / np.max(np.abs(burst)), m.p_ref)
    a.ptt_wanted = True
    ys += [m.step()["B"] for _ in range(int(np.ceil(burst.size / m.block)) + 5)]
    a.ptt_wanted = False
    ys += [m.step()["B"] for _ in range(50)]
    rx, _ = link.receive_burst(np.concatenate(ys).astype(float), 1)
    assert rx and np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)
    assert float(rx[0].snr4k_db) == pytest.approx(12.0, abs=1.0)


def test_a_play_waits_for_its_jitter_buffer_and_then_radiates_whole():
    """A play radiates only once PREBUFFER_S of it has arrived; then chunks arriving inside that lead leave no gap."""
    from stacksim.medium import PREBUFFER_S
    m = _medium(snr_db=30.0)
    a = m.stations["A"]
    pre, block = int(PREBUFFER_S * m.fs), m.block
    n = int(1.0 * m.fs)
    x = (0.1 * np.sin(2 * np.pi * 1517.3 * np.arange(n) / m.fs)).astype(np.float32)
    a.play_left, a.gain = n, 1.0
    chunk = int(0.1 * m.fs)
    a.extend_tx(x[:chunk])                                   # half the buffer has arrived
    assert not np.any(a.take(block, prebuffer=pre))          # held: silence, nothing consumed
    assert sum(c.size for c in a.tx) == chunk and not a.play_started
    a.extend_tx(x[chunk:2 * chunk])                          # the buffer is full: it starts
    got = [a.take(block, prebuffer=pre)]
    assert a.play_started and np.allclose(got[0], x[:block])
    nxt = 2 * chunk
    while a.play_left:                                       # one chunk per 0.1 s of playout, i.e. in time
        for _ in range(chunk // block):
            got.append(a.take(block, prebuffer=pre))
        if nxt < n:
            a.extend_tx(x[nxt:nxt + chunk])
            nxt += chunk
    y = np.concatenate(got)[:n]
    assert np.allclose(y, x) and a.underruns == 0            # the whole play, in order, no gap


def test_a_transmitters_key_down_drift_reaches_the_receiver():
    """`--drift-cfo-hz` / `--drift-hz-s` (BACKLOG 2p): A's tone arrives shifted by +offset, B's by -offset; off, the
    audio is untouched."""
    for cfo, sign_a in ((20.0, 1.0), (0.0, 0.0)):
        m = _medium(snr_db=40.0, drift_cfo_hz=cfo)
        a = m.stations["A"]
        _keyed_tone(m, a, 0.1, 400)
        y = np.concatenate([m.step()["B"] for _ in range(400)])[48000:]
        f = np.fft.rfftfreq(y.size, 1 / m.fs)
        peak = f[np.argmax(np.abs(np.fft.rfft(y * np.hanning(y.size))))]
        assert peak == pytest.approx(1517.3 + sign_a * cfo, abs=1.0)


def test_a_real_time_play_starts_when_the_card_says_it_does():
    """2026-11-26 (`prd_harnesses_2026-11-25.md` §9 item 1): a play sent whole used to radiate at the next block, about
    0.21 s before the stand-in card's stated latency, while the station held PTT that long past its audio. The header's
    ``delay_s`` now holds it: silence until the card's start, then the whole play, in order."""
    from stacksim.medium import PREBUFFER_S
    m = _medium(snr_db=30.0)
    a = m.stations["A"]
    n, block = int(0.5 * m.fs), m.block
    x = (0.1 * np.sin(2 * np.pi * 1517.3 * np.arange(n) / m.fs)).astype(np.float32)
    m.index = 10 * block
    m._on_txhdr(a, {"samples": n, "power": None, "delay_s": 0.22})
    a.extend_tx(x)                                           # the whole play has arrived at once
    start = 10 * block + int(round(0.22 * m.fs))
    got, i = [], m.index
    while a.play_left:
        got.append((i, a.take(block, prebuffer=int(PREBUFFER_S * m.fs), index=i)))
        i += block
    first = next(j for j, blk in got if np.any(blk))
    assert start - block < first <= start                    # radiates from the block holding the card's start
    assert not any(np.any(blk) for j, blk in got if j + block <= start)
    y = np.concatenate([blk for j, blk in got if j >= first])[:n]
    assert np.allclose(y, x) and a.underruns == 0


def _played_tone(m: Medium, st: _Station, power: float, blocks: int) -> None:
    """A play through the live path (header, then audio), as `stacksim.netsd` sends it, keyed at mean ``power``."""
    t = np.arange(blocks * m.block) / m.fs
    x = (np.sqrt(2.0 * power) * np.sin(2 * np.pi * 1517.3 * t)).astype(np.float32)
    m._on_txhdr(st, {"samples": x.size, "power": float(np.mean(x.astype(np.float64) ** 2)), "delay_s": 0.0})
    st.extend_tx(x)
    st.ptt_wanted = True


def _arrival_db(m: Medium, power: float, snr: float) -> float:
    _played_tone(m, m.stations["A"], power, blocks=400)
    y = np.concatenate([m.step()["B"] for _ in range(400)])[60 * m.block:]       # past the jitter buffer
    return 10 * np.log10((np.var(y) - m.noise_var) / m.p_ref) - snr


@pytest.mark.parametrize("snr_ref,anchor_db,robust_db", [("anchor", 0.0, 6.63), ("robust", -6.63, 0.0)])
def test_keyed_drive_lands_each_family_at_its_keyed_power(snr_ref, anchor_db, robust_db):
    """BACKLOG 2aa: with ``drive="keyed"`` a station's plays share one gain, so the robust family (keyed 6.63 dB above
    the anchor with no drive set) arrives that far above it, and the schedule names ``snr_ref``'s arrival SNR. The
    normalised medium lands both at the schedule, which is how the detected ACK's 6.8 dB gap went unseen."""
    from arq.phy import KEYED_POWER_ANCHOR, KEYED_POWER_ROBUST
    for power, want in ((KEYED_POWER_ANCHOR, anchor_db), (KEYED_POWER_ROBUST, robust_db)):
        m = _medium(snr_db=20.0, drive="keyed", snr_ref=snr_ref)     # well above the band noise: a clean read
        assert _arrival_db(m, power, 20.0) == pytest.approx(want, abs=0.1)
        m = _medium(snr_db=20.0)
        assert _arrival_db(m, power, 20.0) == pytest.approx(0.0, abs=0.1)


def test_keyed_drive_logs_each_plays_offset_and_refuses_an_unknown_mode(tmp_path):
    from arq.phy import KEYED_POWER_ROBUST
    import json
    log = tmp_path / "m.jsonl"
    m = _medium(snr_db=0.0, drive="keyed", log_path=log)
    _played_tone(m, m.stations["A"], KEYED_POWER_ROBUST, blocks=4)
    m._log_f.flush()
    tx = [json.loads(line) for line in log.read_text().splitlines() if '"tx"' in line]
    assert tx and tx[0]["arrival_offset_db"] == pytest.approx(6.63, abs=0.05)
    with pytest.raises(ValueError):
        Medium(lambda *_: 0.0, drive="loud")
    with pytest.raises(ValueError):
        Medium(lambda *_: 0.0, drive="keyed", snr_ref="data")


def test_keyed_drive_flags_a_play_off_both_references(tmp_path):
    """2026-12-03: stack-sim's stations keyed `--tx-peak 0.066`, 16.7 dB under the keyed label, and nothing said so."""
    import json
    log = tmp_path / "m.jsonl"
    m = _medium(snr_db=0.0, drive="keyed", log_path=log)
    _played_tone(m, m.stations["A"], 0.00218, blocks=4)          # a 0.066 peak: neither family's shipped drive
    from arq.phy import KEYED_POWER_ANCHOR
    _played_tone(m, m.stations["B"], KEYED_POWER_ANCHOR, blocks=4)
    m._log_f.flush()
    ev = [json.loads(line) for line in log.read_text().splitlines()]
    off = [e for e in ev if e["event"] == "drive_off_reference"]
    assert m.drive_mismatches == 1 and len(off) == 1 and off[0]["station"] == "A"


def test_keyed_runs_key_the_shipped_drive():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("stacksim_run", Path(__file__).resolve().parents[2] / "scripts"
                                                  / "stacksim" / "run.py")
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    keyed = run.station_common("keyed")
    assert "--tx-peak" not in keyed and "--no-calibrate-drive" in keyed
    assert run.station_common("normalised") == run.COMMON


def test_a_stations_noise_is_its_own_whatever_its_peer_does():
    """2t C3 (2026-12-12): one shared noise stream drawn in station order let a peer's departure, which lockstep does
    not sequence, shift the remaining station's noise by a block. Each station's noise now depends on the seed, its
    name and the block alone: B hears the same samples whether A is on the medium, keyed, or gone."""
    alone = _medium(seed=7)
    del alone.stations["A"]
    ref = np.concatenate([alone.step()["B"] for _ in range(40)])

    leaves = _medium(seed=7)
    ys = [leaves.step()["B"] for _ in range(20)]
    del leaves.stations["A"]
    ys += [leaves.step()["B"] for _ in range(20)]
    assert np.array_equal(np.concatenate(ys), ref)

    keyed = _medium(seed=7)                               # A keys silence: radiates nothing, so B's floor is its own
    keyed.stations["A"].ptt_wanted = True
    assert np.array_equal(np.concatenate([keyed.step()["B"] for _ in range(40)]), ref)
    other = _medium(seed=8)
    assert not np.array_equal(ref, np.concatenate([other.step()["B"] for _ in range(40)]))
