"""KiwiSDR capture files as an RX front end (PRD §4, §3).

Two things are proven here, both offline:

1. The reader recovers exactly what a `kiwirecorder -w` capture holds — which is
   one ``kiwi``+``data`` chunk pair *per block*, not one data chunk, and a
   sample rate that is 11999 Hz rather than the round number anyone would
   assume.
2. A Fractor frame survives the whole path a real session would put it through:
   modem audio -> SSB (USB) -> IQ at a Kiwi's rate -> a Kiwi-layout .wav ->
   `read_iq_wav` -> the existing decode chain, CRC-valid.

(2) is the receive half of the active leg (`docs/reference/prd_channel_sounding.md`
§3), and it is testable now, before any transmitter is keyed.
"""
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from radio.sdr_rx import (
    capture_continuity,
    contiguous_runs,
    gps_timestamps,
    longest_contiguous_run,
    read_iq_wav,
)

# Measured on a real capture: kiwirecorder emits 512-sample blocks, and the IQ
# rate is 11999 Hz — not 12000. A decoder handed the round number is wrong about
# every frequency downstream by 83 ppm.
BLOCK = 512
KIWI_FS = 11999.0


def write_kiwi_wav(path: Path, iq: np.ndarray, fs: float = KIWI_FS,
                   block: int = BLOCK, gap_after: int | None = None,
                   gap_s: float = 0.0) -> None:
    """Write a capture in kiwirecorder's actual layout: a chunk pair per block."""
    pcm = np.empty((iq.size, 2), dtype="<i2")
    pcm[:, 0] = np.clip(np.real(iq) * 32767, -32768, 32767).astype("<i2")
    pcm[:, 1] = np.clip(np.imag(iq) * 32767, -32768, 32767).astype("<i2")
    raw = pcm.tobytes()
    body = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 2, int(fs), int(fs) * 4, 4, 16)
    t, n_blocks = 1000.0, (iq.size + block - 1) // block
    for i in range(n_blocks):
        sec, nsec = int(t), int(round((t - int(t)) * 1e9))
        body += struct.pack("<4sIBBII", b"kiwi", 10, 0 if i == 0 else 1, 0, sec, nsec)
        chunk = raw[i * block * 4:(i + 1) * block * 4]
        body += struct.pack("<4sI", b"data", len(chunk)) + chunk
        if len(chunk) & 1:
            body += b"\x00"
        t += block / fs + (gap_s if gap_after is not None and i == gap_after else 0.0)
    path.write_bytes(b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body)


def test_reader_round_trips_a_blocked_capture(tmp_path):
    rng = np.random.default_rng(5)
    n = BLOCK * 37 + 11          # deliberately not a whole number of blocks
    iq = rng.standard_normal(n) + 1j * rng.standard_normal(n)
    # Scaled to fit 16-bit full scale with headroom. Without this a Gaussian
    # fixture clips a handful of samples and the round-trip check fails on the
    # writer, not the reader — which is also the reason a real capture needs
    # headroom, since clipping distorts the envelope invisibly.
    iq = 0.9 * iq / np.max(np.abs(iq))
    wav = tmp_path / "c.wav"
    write_kiwi_wav(wav, iq)

    got, fs = read_iq_wav(wav)
    assert fs == pytest.approx(KIWI_FS)
    assert got.size == n, "blocks dropped — the reader kept only part of the capture"
    np.testing.assert_allclose(got, iq, atol=2e-4)


def test_rate_comes_from_the_file_not_from_an_assumption(tmp_path):
    """11999 Hz, not 12000: an 83 ppm error in every frequency downstream."""
    iq = np.zeros(BLOCK * 4, dtype=complex)
    wav = tmp_path / "r.wav"
    write_kiwi_wav(wav, iq, fs=KIWI_FS)
    _got, fs = read_iq_wav(wav)
    assert fs == 11999.0


def test_continuity_separates_a_short_capture_from_a_gapped_one(tmp_path):
    """Stopping early is usable; stalling and resuming is not (PRD §9a)."""
    iq = np.zeros(BLOCK * 100, dtype=complex)
    short = tmp_path / "short.wav"
    write_kiwi_wav(short, iq)
    c = capture_continuity(short, KIWI_FS, iq.size)
    assert c["contiguous"] is True

    gapped = tmp_path / "gapped.wav"
    write_kiwi_wav(gapped, iq, gap_after=50, gap_s=8.0)
    assert capture_continuity(gapped, KIWI_FS, iq.size)["contiguous"] is False


def test_first_block_stamp_is_zero_as_on_a_real_capture(tmp_path):
    iq = np.zeros(BLOCK * 5, dtype=complex)
    wav = tmp_path / "s.wav"
    write_kiwi_wav(wav, iq)
    stamps = gps_timestamps(wav)
    assert len(stamps) == 5
    assert stamps[0][0] == 0 and all(s[0] == 1 for s in stamps[1:])


# --- the receive half of the active leg --------------------------------------

@pytest.mark.parametrize("dial_hz,snr_db", [(0.0, 40.0), (900.0, 20.0)])
def test_a_fractor_frame_survives_the_kiwi_capture_path(tmp_path, dial_hz, snr_db):
    """modem audio -> USB -> IQ at a Kiwi's rate -> Kiwi .wav -> decode, CRC-valid.

    The Kiwi's IQ rate is ~12 kHz, far below the 192 kHz the bench SDRs use, so
    this also checks the chain survives a receiver whose bandwidth barely
    exceeds the signal — which is the case the fan-out actually runs in.
    """
    from scipy.signal import hilbert, resample_poly

    from scripts.sdr_capture_decode import AFS, _turbo_ota, decode_capture
    from arq.frame import Frame, FrameType                             # noqa: E402

    ota, code = _turbo_ota()
    msg = Frame(type=FrameType.DATA, seq=1, payload=b"SOUNDING").to_bits(code.k)
    audio, _meta = ota.transmit(msg)
    audio = np.concatenate([np.zeros(2000), np.asarray(audio, float), np.zeros(2000)])

    analytic = hilbert(audio)
    up = resample_poly(analytic, int(KIWI_FS), int(AFS))
    t = np.arange(up.size)
    iq = up * np.exp(2j * np.pi * dial_hz * t / KIWI_FS)
    p = float(np.mean(np.abs(iq) ** 2))
    rng = np.random.default_rng(11)
    n0 = p / 10 ** (snr_db / 10)
    iq = iq + np.sqrt(n0 / 2) * (rng.standard_normal(iq.size)
                                 + 1j * rng.standard_normal(iq.size))
    iq = 0.5 * iq / np.max(np.abs(iq))          # 16-bit headroom, as a real capture has

    wav = tmp_path / "frame.wav"
    write_kiwi_wav(wav, iq)
    got, fs = read_iq_wav(wav)
    assert fs == pytest.approx(KIWI_FS)

    rc = decode_capture(got, fs, 0.0, auto_tune=True)
    assert rc == 0, "the frame did not decode through the KiwiSDR capture path"


# --- salvaging a stalled stream ----------------------------------------------
#
# The guard rejecting a gapped capture is correct but wasteful: the Philippines
# capture that first tripped it held 83.7 s of audio spanning 93.4 s, about 10 s
# lost across 162 small stalls, and a 44.2 s uniformly-sampled run inside it.
# Discarding that is discarding 44 s of real channel.

def test_a_clean_capture_is_one_run(tmp_path):
    iq = np.zeros(BLOCK * 60, dtype=complex)
    wav = tmp_path / "clean.wav"
    write_kiwi_wav(wav, iq)
    runs = contiguous_runs(wav, KIWI_FS)
    assert len(runs) == 1
    a, b = longest_contiguous_run(wav, KIWI_FS)
    assert (b - a) >= iq.size - BLOCK


def test_a_stall_splits_the_record_and_the_longer_side_wins(tmp_path):
    """The run either side of the stall must be found, not the concatenation."""
    iq = np.zeros(BLOCK * 100, dtype=complex)
    wav = tmp_path / "stall.wav"
    write_kiwi_wav(wav, iq, gap_after=30, gap_s=5.0)
    runs = contiguous_runs(wav, KIWI_FS)
    assert len(runs) == 2
    a, b = longest_contiguous_run(wav, KIWI_FS)
    # The stall is after block 30, so the second run (70 blocks) is the longer.
    assert (b - a) == pytest.approx(70 * BLOCK, abs=BLOCK)
    assert a == pytest.approx(31 * BLOCK, abs=BLOCK)


def test_many_small_stalls_still_yield_a_usable_run(tmp_path):
    """The real failure was 162 small stalls, not one big one."""
    import struct as _s
    fs = KIWI_FS
    n_blocks = 300
    iq = np.zeros(BLOCK * n_blocks, dtype=complex)
    pcm = np.zeros((iq.size, 2), dtype="<i2").tobytes()
    body = _s.pack("<4sIHHIIHH", b"fmt ", 16, 1, 2, int(fs), int(fs) * 4, 4, 16)
    t = 1000.0
    for i in range(n_blocks):
        sec, nsec = int(t), int(round((t - int(t)) * 1e9))
        body += _s.pack("<4sIBBII", b"kiwi", 10, 1, 0, sec, nsec)
        chunk = pcm[i * BLOCK * 4:(i + 1) * BLOCK * 4]
        body += _s.pack("<4sI", b"data", len(chunk)) + chunk
        t += BLOCK / fs + (0.3 if i % 40 == 39 else 0.0)     # a stall every 40 blocks
    wav = tmp_path / "many.wav"
    wav.write_bytes(b"RIFF" + _s.pack("<I", 4 + len(body)) + b"WAVE" + body)

    assert capture_continuity(wav, fs, iq.size)["contiguous"] is False
    run = longest_contiguous_run(wav, fs)
    assert run is not None
    a, b = run
    assert (b - a) >= 35 * BLOCK, "no usable clean run recovered"


def test_no_stamps_means_no_runs(tmp_path):
    iq = np.zeros(BLOCK * 10, dtype=complex)
    wav = tmp_path / "nostamp.wav"
    write_kiwi_wav(wav, iq, stamps=False) if False else None
    # write_kiwi_wav always stamps; build a stampless file directly instead.
    import struct as _s
    body = _s.pack("<4sIHHIIHH", b"fmt ", 16, 1, 2, int(KIWI_FS), int(KIWI_FS) * 4, 4, 16)
    body += _s.pack("<4sI", b"data", iq.size * 4) + b"\x00" * (iq.size * 4)
    wav.write_bytes(b"RIFF" + _s.pack("<I", 4 + len(body)) + b"WAVE" + body)
    assert contiguous_runs(wav, KIWI_FS) == []
    assert longest_contiguous_run(wav, KIWI_FS) is None
