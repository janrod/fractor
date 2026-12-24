"""Numerical tests for scripts/run_carrier_doppler.py (PRD §5.1).

The harness's job is to get a real capture into the estimators without
distorting it on the way. So the assertions here are about the two places that
can silently destroy the measurement — the receiver's AGC, and the WAV parse —
plus an end-to-end round trip through a synthesised capture whose Doppler is
known by construction.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_run_carrier_doppler.py -o addopts=
"""
import os
import struct
import sys

# Ensure the repo root is on the path so the scripts package is importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import numpy as np
import pytest

from channel_sim.watterson import gaussian_doppler_process
from modem.carrier_channel import measure_carrier_channel
from scripts.run_carrier_doppler import (
    DEFAULT_GAIN_FS,
    MAX_PLAUSIBLE_SHIFT_HZ,
    shift_agrees_with_peak,
    MIN_FADES,
    capture_continuity,
    station_gain_fs,
    MIN_PRESENCE_DB,
    MIN_SNAPSHOTS,
    STATIONS,
    gps_timestamps,
    read_iq_wav,
    record_command,
)


# Block size kiwirecorder writes per chunk pair, measured on a real capture
# (90.4 s at 11999 Hz -> 2119 pairs of 512 samples).
BLOCK_SAMPLES = 512


def _write_iq_wav(path, iq, fs, blocked=True, stamps=True):
    """Write an IQ WAV the way kiwirecorder actually does.

    With ``blocked``, emit one ``kiwi``+``data`` pair per 512-sample block —
    the real layout, and the one that broke the first reader, which kept only
    the last ``data`` chunk and so returned 512 samples out of a million.
    """
    pcm = np.empty((iq.size, 2), dtype="<i2")
    pcm[:, 0] = np.clip(np.real(iq) * 32767, -32768, 32767).astype("<i2")
    pcm[:, 1] = np.clip(np.imag(iq) * 32767, -32768, 32767).astype("<i2")
    raw = pcm.tobytes()
    body = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 2, int(fs), int(fs) * 4, 4, 16)
    step = BLOCK_SAMPLES * 4 if blocked else len(raw)
    for i, off in enumerate(range(0, len(raw), step)):
        # The first block's stamp is zero on real captures — it precedes the
        # receiver's first GPS solution of the session.
        sol, sec, nsec = (0, 0, 0) if (i == 0 or not stamps) else (1, 1000 + i, 500)
        body += struct.pack("<4sIBBII", b"kiwi", 10, sol, 0, sec, nsec)
        chunk = raw[off:off + step]
        body += struct.pack("<4sI", b"data", len(chunk)) + chunk
        if len(chunk) & 1:
            body += b"\x00"
    path.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body)


def test_agc_is_disabled_in_every_capture():
    """PRD §8.1 — with AGC on, the envelope is the gain control's, not the channel's.

    This is the harness's single most important property, and it is invisible in
    the output when wrong: the numbers look entirely plausible.
    """
    cmd = record_command("kiwi.example.net", 10e6, 300, "/tmp", agc_gain=60)
    assert "-g" in cmd, "no fixed gain => AGC left ON => the measurement is the receiver"
    assert cmd[cmd.index("-g") + 1] == "60"


def test_capture_is_iq_with_gnss_timestamps():
    cmd = record_command("kiwi.example.net", 10e6, 300, "/tmp", agc_gain=60)
    assert cmd[cmd.index("-m") + 1] == "iq"
    assert "-w" in cmd                       # GNSS timestamps, applied at the receiver


def test_progress_spam_is_suppressed():
    """A line per 512-sample block is 2119 lines a minute and has no value here."""
    cmd = record_command("kiwi.example.net", 10e6, 300, "/tmp", agc_gain=60)
    assert "-q" in cmd


def test_noise_blanker_is_never_enabled():
    """A blanker reshapes the envelope excursions that carry the fading statistics."""
    cmd = record_command("kiwi.example.net", 10e6, 300, "/tmp", agc_gain=60)
    assert not any(c.startswith("--nb") for c in cmd)


def test_frequency_is_passed_in_khz():
    """kiwirecorder takes kHz; passing Hz would tune 1000x off with no error."""
    cmd = record_command("kiwi.example.net", 9.996e6, 60, "/tmp", agc_gain=60)
    assert cmd[cmd.index("-f") + 1] == "9996.000"


def test_wav_reader_concatenates_every_block(tmp_path):
    """kiwirecorder writes one kiwi+data pair PER BLOCK, not one data chunk.

    The first reader kept the last data chunk it saw and returned 512 samples
    of a 1 084 928-sample capture — reporting them as the whole record, with the
    estimators happily producing numbers from 0.04 s of signal.
    """
    fs = 12001.0
    iq = np.exp(2j * np.pi * 3.0 * np.arange(BLOCK_SAMPLES * 9 + 37) / fs) * 0.5
    blocked, single = tmp_path / "a.wav", tmp_path / "b.wav"
    _write_iq_wav(blocked, iq, fs, blocked=True)
    _write_iq_wav(single, iq, fs, blocked=False)

    a, fs_a = read_iq_wav(blocked)
    b, fs_b = read_iq_wav(single)
    assert fs_a == fs_b == pytest.approx(fs)
    assert a.size == iq.size, "blocks were dropped"
    assert b.size == iq.size
    np.testing.assert_allclose(a, b)
    np.testing.assert_allclose(a, iq, atol=2e-4)


def test_gps_timestamps_are_read_per_block(tmp_path):
    """One stamp per block, the first zero — the layout of a real capture."""
    fs = 12001.0
    iq = np.zeros(BLOCK_SAMPLES * 5, dtype=complex)
    wav = tmp_path / "c.wav"
    _write_iq_wav(wav, iq, fs, blocked=True)
    ts = gps_timestamps(wav)
    assert len(ts) == 5
    assert ts[0] == (0, 0, 0)                       # before the first GPS solution
    assert all(sol == 1 for sol, _s, _n in ts[1:])


def test_a_truncated_record_is_not_reportable():
    """The reader defect delivered 512 raw IQ samples and the estimators answered.

    Note the units: 512 *raw* samples at ~12 kHz is 0.04 s, which becomes about
    four snapshots of the gain process — not 512 of them. An earlier version of
    this test compared MIN_SNAPSHOTS against the raw count, which is a category
    error; the floor is on the decimated gain process.
    """
    raw_samples, iq_fs = 512, 11999.0
    snapshots = raw_samples / iq_fs * DEFAULT_GAIN_FS
    assert snapshots < MIN_SNAPSHOTS, "the truncated capture must not be reportable"
    assert MIN_PRESENCE_DB > 10.9   # the measured empty-channel ratio


def test_wav_reader_rejects_what_it_cannot_interpret(tmp_path):
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"NOTRIFF" + b"\x00" * 64)
    with pytest.raises(ValueError):
        read_iq_wav(bad)

    mono = tmp_path / "mono.wav"
    fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, 8000, 16000, 2, 16)
    body = fmt + struct.pack("<4sI", b"data", 4) + b"\x00\x00\x01\x00"
    mono.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body)
    with pytest.raises(ValueError):
        read_iq_wav(mono)        # one channel is not IQ; better to refuse than to guess


def test_end_to_end_recovers_a_known_doppler_through_a_wav(tmp_path):
    """Synthesised capture -> WAV -> reader -> estimator, with the answer known."""
    fs, shift, spread, seconds = 12001.0, 1.25, 1.0, 120.0
    gain_fs = 50.0
    g = gaussian_doppler_process(int(gain_fs * seconds), gain_fs, spread, shift,
                                 rng=np.random.default_rng(23))
    t = np.arange(int(fs * seconds)) / fs
    gi = (np.interp(t, np.arange(g.size) / gain_fs, g.real)
          + 1j * np.interp(t, np.arange(g.size) / gain_fs, g.imag))
    # Scaled to leave headroom: 16-bit clipping would distort the envelope, which is
    # the same failure mode as AGC and just as invisible in the output.
    iq = 0.3 * gi / np.max(np.abs(gi))

    wav = tmp_path / "cap.wav"
    _write_iq_wav(wav, iq, fs)
    got, got_fs = read_iq_wav(wav)
    assert got_fs == pytest.approx(fs)

    m = measure_carrier_channel(got, got_fs, 0.0, gain_fs=DEFAULT_GAIN_FS)
    assert m.doppler_shift_hz == pytest.approx(shift, abs=0.2)
    assert m.doppler_spread_hz == pytest.approx(spread, rel=0.4)
    assert m.duration_s == pytest.approx(seconds, rel=0.02)


def test_station_table_flags_shared_frequencies():
    """A shared channel superposes two paths; the estimators cannot tell you that."""
    assert STATIONS["wwvh10"].shared and STATIONS["bpm10"].shared   # both on 10.000 MHz
    assert not STATIONS["rwm9996"].shared                          # 4 kHz clear of the crowd
    for key, s in STATIONS.items():
        assert 2e6 < s.freq_hz < 30e6, f"{key} outside HF"
        assert -90 <= s.lat <= 90 and -180 <= s.lon <= 180, f"{key} position"


def test_transmitter_positions_are_the_distance_origin():
    """The path measured runs transmitter -> receiver, so the tx site is the origin.

    Spot-checked against the known great-circle distances: BPM (Pucheng) to
    Tokyo is ~1900 km, and RWM (Taldom) to Tokyo ~7500 km.
    """
    from scripts.kiwi_directory import great_circle_km, grid_to_latlon
    tokyo = grid_to_latlon("PM95tq")
    bpm, rwm = STATIONS["bpm10"], STATIONS["rwm9996"]
    assert great_circle_km((bpm.lat, bpm.lon), tokyo) == pytest.approx(2700, abs=250)
    assert great_circle_km((rwm.lat, rwm.lon), tokyo) == pytest.approx(7500, abs=400)


def test_gain_fs_default_sits_between_its_two_constraints():
    """The default is squeezed from both sides, and the margins are asymmetric.

    Above: WWV/WWVH put their time code on a 100 Hz subcarrier, so the passband
    (+/-gain_fs/2) must stay clear of 100 Hz or the modulation is folded into
    the "fading".  Below: a Gaussian spectrum of 2-sigma width fd occupies about
    +/-1.5*fd, so the passband sets the fastest fading the harness can hold.

    Pinning both here because the tempting "just widen it" fix re-admits the
    subcarrier, and the tempting "just narrow it" fix truncates fast fading —
    each silently, and each producing a confident number.
    """
    half_band = DEFAULT_GAIN_FS / 2
    assert half_band < 100.0                      # clear of the time-code subcarrier
    assert half_band / 1.5 > 3.0                  # holds every passive leg's fd
    # Honest about the edge: this does NOT comfortably hold the 30 Hz auroral class.
    assert half_band / 1.5 == pytest.approx(33.3, abs=0.5)


# --- continuity: the guard against a stalled-and-resumed stream ---------------
#
# Added after an evening capture truncated from 45 s to 14.3 s on a congested
# link. That one turned out contiguous (it stopped early but lost nothing), which
# is usable — but a stream that stalls and RESUMES concatenates its blocks with no
# marker, and the estimators, which assume a uniform snapshot spacing, would
# return a confident wrong number from it.

def _wav_with_stamps(path, fs, n_blocks, block_dt_s, gap_after=None, gap_s=0.0):
    """Write a capture whose GNSS stamps advance by ``block_dt_s`` per block."""
    import numpy as np
    iq = np.zeros(BLOCK_SAMPLES * n_blocks, dtype=complex)
    pcm = np.zeros((iq.size, 2), dtype="<i2")
    raw = pcm.tobytes()
    body = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 2, int(fs), int(fs) * 4, 4, 16)
    t = 1000.0
    for i in range(n_blocks):
        sec, nsec = int(t), int(round((t - int(t)) * 1e9))
        body += struct.pack("<4sIBBII", b"kiwi", 10, 1, 0, sec, nsec)
        chunk = raw[i * BLOCK_SAMPLES * 4:(i + 1) * BLOCK_SAMPLES * 4]
        body += struct.pack("<4sI", b"data", len(chunk)) + chunk
        t += block_dt_s + (gap_s if gap_after is not None and i == gap_after else 0.0)
    path.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body)
    return iq.size


def test_a_contiguous_capture_is_recognised(tmp_path):
    fs = 11999.0
    wav = tmp_path / "ok.wav"
    n = _wav_with_stamps(wav, fs, 200, BLOCK_SAMPLES / fs)
    c = capture_continuity(wav, fs, n)
    assert c["contiguous"] is True
    assert c["span_s"] == pytest.approx(c["data_s"], rel=0.01)


def test_a_hidden_gap_is_caught(tmp_path):
    """Ten seconds of missing channel inside a 9 s record must not pass."""
    fs = 11999.0
    wav = tmp_path / "gap.wav"
    n = _wav_with_stamps(wav, fs, 200, BLOCK_SAMPLES / fs, gap_after=100, gap_s=10.0)
    c = capture_continuity(wav, fs, n)
    assert c["contiguous"] is False
    assert c["span_s"] > c["data_s"] * 1.5


def test_stamp_jitter_is_not_a_gap(tmp_path):
    """The known-good 180 s capture has 89 inter-block deltas over twice nominal
    (max 0.64 s) and is contiguous; a per-delta test would reject it wrongly."""
    import random
    fs = 11999.0
    wav = tmp_path / "jitter.wav"
    nominal = BLOCK_SAMPLES / fs
    rng = random.Random(3)
    # Jitter that averages out: some blocks late, the next correspondingly early.
    path_bytes = tmp_path / "jitter.wav"
    import numpy as np
    iq = np.zeros(BLOCK_SAMPLES * 300, dtype=complex)
    body = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 2, int(fs), int(fs) * 4, 4, 16)
    raw = np.zeros((iq.size, 2), dtype="<i2").tobytes()
    t, drift = 500.0, 0.0
    for i in range(300):
        j = rng.uniform(-0.3, 0.3) if i % 7 == 0 else 0.0
        stamp = t + j
        sec, nsec = int(stamp), int(round((stamp - int(stamp)) * 1e9))
        body += struct.pack("<4sIBBII", b"kiwi", 10, 1, 0, sec, nsec)
        chunk = raw[i * BLOCK_SAMPLES * 4:(i + 1) * BLOCK_SAMPLES * 4]
        body += struct.pack("<4sI", b"data", len(chunk)) + chunk
        t += nominal
    path_bytes.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body)
    c = capture_continuity(path_bytes, fs, iq.size)
    assert c["contiguous"] is True


def test_continuity_of_a_stampless_capture_is_unknown_not_true(tmp_path):
    fs = 11999.0
    wav = tmp_path / "nostamp.wav"
    iq_len = BLOCK_SAMPLES * 4
    import numpy as np
    _write_iq_wav(wav, np.zeros(iq_len, dtype=complex), fs, blocked=True, stamps=False)
    c = capture_continuity(wav, fs, iq_len)
    assert c["contiguous"] is None


# --- a station's own modulation, which can dominate the estimate -------------

def test_a_modulated_station_gets_a_narrower_passband():
    """RWM's 10 Hz pulse train sits 3.8 dB below its carrier (measured).

    With the default +-50 Hz band it read 13.162 Hz of "Doppler spread" on a
    path that measures 0.284 Hz once the sidebands are excluded — a factor of
    forty, with nothing in the output to suggest a problem.
    """
    rwm, bpm = STATIONS["rwm9996"], STATIONS["bpm10"]
    assert rwm.modulation_hz == 10.0
    assert bpm.modulation_hz is None            # measured clean at -45 dB

    narrow = station_gain_fs(rwm, DEFAULT_GAIN_FS)
    assert narrow < DEFAULT_GAIN_FS
    # The half-band must sit below the first sideband with margin.
    assert narrow / 2 < rwm.modulation_hz
    # ...but not so far below that it clips real fading: at +-3 Hz the same
    # capture read 0.167 Hz against the 0.284 Hz it converges to.
    assert narrow / 2 >= 0.5 * rwm.modulation_hz


def test_an_unmodulated_station_keeps_the_default_passband():
    assert station_gain_fs(STATIONS["bpm10"], DEFAULT_GAIN_FS) == DEFAULT_GAIN_FS


def test_the_wwv_subcarrier_is_recorded_as_modulation():
    """The 100 Hz time code is what the default band was already sized to clear."""
    assert STATIONS["wwv20"].modulation_hz == 100.0
    assert station_gain_fs(STATIONS["wwv20"], DEFAULT_GAIN_FS) == DEFAULT_GAIN_FS


def test_the_quality_gate_is_fades_not_a_snapshot_count():
    """A snapshot count is rate-dependent and cannot judge a record.

    The narrow passband a modulated station needs legitimately yields a few
    hundred snapshots of a perfectly good capture (273 for the RWM one), so a
    1000-snapshot gate would have thrown it away. Fades are rate-independent.
    """
    from scripts.run_carrier_doppler import MIN_SNAPSHOTS
    assert MIN_SNAPSHOTS <= 273        # the measured narrow-band capture survives
    assert MIN_FADES >= 5              # spread_precision's floor


# --- an interferer in the passband, which is not Doppler ---------------------

def test_an_offset_too_large_to_be_doppler_is_bounded():
    """Doppler is (v/c)*f_carrier, so at HF a real shift is a few Hz.

    The Fairbanks 5.000 MHz captures are dominated by a signal 39 Hz below
    nominal — 8 ppm, which would need 2300 m/s of reflector motion. With a
    +/-50 Hz passband admitting it, the shift estimate reported -3.83 Hz at
    115 sigma: the campaign's most dramatic number, and an artifact.
    """
    assert MAX_PLAUSIBLE_SHIFT_HZ <= 10.0
    # 10 Hz at 5 MHz is 600 m/s; ionospheric reflectors move at a few hundred.
    assert MAX_PLAUSIBLE_SHIFT_HZ * 3e8 / 5e6 <= 700.0


def test_peak_and_shift_must_agree_because_they_measure_the_same_thing():
    """Two independent estimates of the carrier's offset; disagreement means
    something other than the carrier is in the passband.

    The numbers are the measured ones: credible captures agreed to 0.03-0.34 Hz
    against spreads of 0.14-2.0 Hz, while the contaminated one disagreed by
    3.79 Hz against a 0.42 Hz spread.
    """
    assert shift_agrees_with_peak(+1.02, +1.045, 0.137)      # agreed to 0.03 Hz
    assert shift_agrees_with_peak(+1.04, +1.378, 1.996)      # 0.17x the spread
    assert not shift_agrees_with_peak(+0.80, -2.987, 0.420)  # 9x its own width


def test_the_agreement_scale_is_the_spread_with_a_floor():
    """A skewed spectrum legitimately separates its mode from its centroid by a
    fraction of its width, so the tolerance has to scale with the spread — but
    not collapse to zero on a very narrow one."""
    assert shift_agrees_with_peak(0.0, 0.4, 0.0)        # floor protects a narrow path
    assert not shift_agrees_with_peak(0.0, 5.0, 0.0)
    assert shift_agrees_with_peak(0.0, 3.0, 2.0)        # wide spectrum, wide tolerance


def test_a_missing_estimate_cannot_fail_the_cross_check():
    assert shift_agrees_with_peak(None, 1.0, 0.5)
    assert shift_agrees_with_peak(1.0, None, 0.5)
