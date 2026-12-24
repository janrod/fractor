"""The detected ACK: right code, right onset, and a false-alarm rate inside its closed-form bound."""
import numpy as np
import pytest

from channel_sim.awgn import add_snr4k_noise, tx_power
from modem.detected_ack import DetectedAck

FS = 48000.0


def _window(ack, code, offset_s, window_s, snr_db, rng):
    tx = ack.audio(code)
    n = int(round((window_s + ack.n_chips / 2000.0 + 0.2) * FS))
    x = np.zeros(n)
    if code is not None:
        off = int(round(offset_s * FS))
        x[off:off + tx.size] = tx[: n - off]
    if snr_db is None:
        return x
    y, _ = add_snr4k_noise(x, tx_power(tx), snr_db, FS, rng=rng)
    return y


@pytest.mark.parametrize("code", range(8))
def test_clean_code_is_identified_with_its_onset(code):
    ack = DetectedAck(256)
    rng = np.random.default_rng(code)
    y = _window(ack, code, 0.123, 0.5, 30.0, rng)
    d = ack.detect(y, 0.5)
    assert d.code == code
    assert d.lag_s == pytest.approx(0.123, abs=1.0 / 2000)


def test_codes_are_generated_identically_at_both_ends():
    a, b = DetectedAck(512), DetectedAck(512)
    assert np.array_equal(a.codes, b.codes)
    # distinct codes within a set: normalised cross-correlation well below 1 at zero lag
    c = a.codes @ a.codes.T / a.n_chips
    assert np.allclose(np.diag(c), 1.0) and np.max(np.abs(c - np.eye(a.m))) < 0.25


def test_closed_form_threshold_matches_simulated_noise():
    # 120 noise windows: the empirical 95% quantile of the best statistic sits on the closed form
    ack = DetectedAck(4096)
    rng = np.random.default_rng(3)
    s = []
    for _ in range(120):
        n = int(round((0.5 + ack.n_chips / 2000.0 + 0.2) * FS))
        noise, _ = add_snr4k_noise(np.zeros(n), 1.0, 0.0, FS, rng=rng)
        s.append(ack.detect(noise, 0.5).stat)
    thr = ack.threshold(1000, 0.05)
    assert 0.9 * thr < np.quantile(s, 0.95) < 1.05 * thr


def test_detects_at_0db_with_256_chips_awgn():
    ack = DetectedAck(256)
    rng = np.random.default_rng(7)
    hits = sum(ack.detect(_window(ack, t % 8, rng.uniform(0, 0.5), 0.5, 0.0, rng), 0.5).code
               == t % 8 for t in range(40))
    assert hits >= 38                       # chain measurement: 0.992 on fading at this length


def test_false_alarm_rate_is_inside_the_closed_form_bound():
    # pfa is set high so the bound can be checked with few windows; Bonferroni is conservative,
    # so the empirical rate must not exceed pfa (binomial allowance for 200 windows).
    ack = DetectedAck(256)
    rng = np.random.default_rng(11)
    pfa = 0.05
    fa = 0
    for _ in range(200):
        n = int(round((0.5 + 0.128 + 0.2) * FS))
        noise, _ = add_snr4k_noise(np.zeros(n), 1.0, 0.0, FS, rng=rng)
        fa += ack.detect(noise, 0.5, pfa=pfa).code is not None
    assert fa <= 18                          # mean 10 at pfa; P(>18) < 1% if the bound held


def test_rejects_a_length_that_is_not_whole_segments():
    with pytest.raises(ValueError):
        DetectedAck(300)


@pytest.mark.parametrize("rung", [13, 0])
def test_a_strong_coded_frame_is_not_an_ack(rung):
    # The peer's full KEEPALIVE (or a DATA burst) arriving strong in the reply window is not one
    # of our codes and must not be detected as one. Two fixes made this hold: per-segment energy
    # normalisation, and DC-BALANCED code segments -- a short KEEPALIVE is mostly padding, which
    # codes to a pure carrier, and plain random +-1 codes were "detected" in 38/60 strong coded
    # rung-3 KEEPALIVEs and 53/60 rung-0 ones (the first station dry run, 2026-09-29). Rung 3
    # itself (BPSK at our own chip rate) still clears it ~10% of the time at +20 dB; that case is
    # closed at the LINK, which decodes first (`arq/tests/test_detected_ack_link.py`).
    from arq.frame import Frame, FrameType
    from arq.phy import RungLink
    link = RungLink(rung)
    rng = np.random.default_rng(_v4(rung))
    for t in range(12):
        f = Frame(type=FrameType.KEEPALIVE, rate_idx=rung, session_id=int(rng.integers(1, 127)),
                  ack_seq=int(rng.integers(0, 255)), end_of_turn=True)
        tx = link.transmit_burst([f.to_bits(link.k)])
        n = int(round((1.5 + 0.13 + 0.3) * FS)) + tx.size
        x = np.zeros(n)
        off = int(rng.uniform(0.2, 1.2) * FS)
        x[off: off + tx.size] = tx
        y, _ = add_snr4k_noise(x, tx_power(tx), 20.0, FS, rng=rng)
        for chips in (256, 1024, 4096):
            assert DetectedAck(chips).detect(y, 1.5).code is None, (rung, t, chips)


def test_codes_are_dc_balanced_per_segment():
    for chips in (256, 4096):
        a = DetectedAck(chips)
        assert np.all(a.codes.reshape(a.m, a.nseg, a.seg).sum(axis=2) == 0)


def test_a_window_shorter_than_the_code_does_not_fire_on_noise():
    """Only lags where the whole code lies inside the received audio may hold an ACK. Before the fix the
    zero padding past a short window drove each segment's energy to its floor, and the 24576-chip code
    fired on 60 of 60 noise windows of 5 and 7 s (2026-10-17), keying false ACKs in deep sessions."""
    from modem.detected_ack import DESIGN_POINTS
    ack = DetectedAck(DESIGN_POINTS[-1][1])
    code_s = ack.n_chips / ack.pb.symbol_rate
    rng = np.random.default_rng(17)
    fs = ack.pb.audio_fs
    for win_s in (2.0, 5.0, code_s - 0.5):
        hits = sum(ack.detect(rng.standard_normal(int(win_s * fs)), 3.0).code is not None for _ in range(10))
        assert hits == 0, (win_s, hits)


def test_a_whole_long_code_is_still_found_in_a_window_that_holds_it():
    from modem.detected_ack import DESIGN_POINTS
    snr, chips = DESIGN_POINTS[-1]
    ack = DetectedAck(chips)
    fs = ack.pb.audio_fs
    a = ack.audio(5)
    rng = np.random.default_rng(3)
    win = np.zeros(int(0.5 * fs) + a.size + int(1.0 * fs))
    win[int(0.5 * fs):int(0.5 * fs) + a.size] = a
    from channel_sim.awgn import add_snr4k_noise, tx_power
    y, _ = add_snr4k_noise(win, tx_power(a), snr + 3.0, fs, rng=rng)
    assert ack.detect(y, 3.0).code == 5


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


@pytest.mark.parametrize("chips", [256, 4096])
def test_airtime_is_the_emitted_length_computed_once(chips, monkeypatch):
    """``airtime_s`` is the emitted sample count over the audio rate, and modulating the waveform to get it
    happens once per detector: a control window reads it for every reply shape, and re-modulating on each read
    cost the initiator ~0.22 s a window (BACKLOG 2q, `stack-sim` from 2026-11-11, `RF-bench` 2026-11-21)."""
    a = DetectedAck(chips)
    expect = a.audio(0).size / a.pb.audio_fs
    calls = []
    real = DetectedAck.audio
    monkeypatch.setattr(DetectedAck, "audio", lambda self, code: calls.append(code) or real(self, code))
    assert a.airtime_s == expect
    assert a.airtime_s == expect
    assert len(calls) == 1


def _full_search(ack, x, window_s):
    """The pre-2026-11-25 search: every lag of the window computed at once, the ones the audio cannot hold zeroed."""
    pb, sps = ack.pb, ack.pb.sps
    w_chips = max(1, int(round(window_s * pb.symbol_rate)))
    nfft = 1 << int(np.ceil(np.log2(w_chips + ack.seg)))
    segs = ack.codes.reshape(ack.m, ack.nseg, ack.seg)
    cc = np.conj(np.fft.fft(segs, nfft, axis=2))
    need = (ack.nseg - 1) * ack.seg + nfft
    best = (-np.inf, None, float("nan"))
    for phase in (0, sps // 2):
        n_sym = max(0, (x.size - phase) // sps - 2 * pb.span - 2)
        r = pb.from_audio(x[phase:], n_sym) if n_sym > 0 else np.zeros(0, complex)
        valid = r.size - ack.nseg * ack.seg + 1
        if valid <= 0:
            continue
        if r.size < need:
            r = np.concatenate([r, np.zeros(need - r.size, complex)])
        p2 = np.abs(r) ** 2
        csum = np.concatenate([[0.0], np.cumsum(p2)])
        starts = np.arange(ack.nseg)[:, None] * ack.seg + np.arange(w_chips)[None, :]
        energy = np.maximum(csum[starts + ack.seg] - csum[starts], max(float(np.median(p2)) * ack.seg * 1e-3, 1e-30))
        win = np.lib.stride_tricks.sliding_window_view(r, nfft)[:: ack.seg][: ack.nseg]
        corr = np.fft.ifft(np.fft.fft(win, axis=1)[None] * cc, axis=2)[:, :, :w_chips]
        stat = ((np.abs(corr) ** 2) / energy[None]).sum(axis=1)
        stat[:, max(valid, 0):] = 0.0
        j = np.unravel_index(int(np.argmax(stat)), stat.shape)
        if stat[j] > best[0]:
            best = (float(stat[j]), int(j[0]), (int(j[1]) + phase / sps) / pb.symbol_rate)
    return best


@pytest.mark.parametrize("chips, code, offset_s, snr_db", [(256, 3, 0.9, 0.0), (1024, 5, 2.1, -6.0), (256, None, 0.0, 0.0)])
def test_incremental_search_over_growing_audio_matches_the_full_search(chips, code, offset_s, snr_db):
    """Defect fixed 2026-11-25 (`RF-bench` s298): a window's speculative detected-ACK searches each computed every lag
    of the window again. With ``resume`` each call computes only the lags new audio holds whole; on every prefix of a
    growing window, with an ACK in it and without, the statistic, code and onset equal the full search's (to rounding).
    """
    ack = DetectedAck(chips)
    rng = np.random.default_rng(11)
    if code is None:
        n = int(round((3.0 + ack.n_chips / 2000.0 + 0.2) * FS))
        y, _ = add_snr4k_noise(np.zeros(n), tx_power(ack.audio(0)), snr_db, FS, rng=rng)
    else:
        y = _window(ack, code, offset_s, 3.0, snr_db, rng)
    res = {}
    found = []
    for hi in np.linspace(0.6, y.size / FS, 9):
        x = y[: int(hi * FS)]
        got = ack.detect(x, 3.0, resume=res)
        ref_stat, ref_code, ref_lag = _full_search(ack, x, 3.0)
        plain = ack.detect(x, 3.0)
        for d in (got, plain):
            if np.isfinite(ref_stat):
                assert d.stat == pytest.approx(ref_stat, rel=1e-9)
                assert d.lag_s == pytest.approx(ref_lag, abs=1e-12)
            else:
                assert not np.isfinite(d.stat)
        assert got.code == plain.code
        found.append(got.code)
    assert found[-1] == code, found   # known-good: the full window hears the ACK it holds (or nothing in noise)
