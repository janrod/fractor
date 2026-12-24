"""End-to-end test of the active-leg extraction script, with no radio.

`modem/tests/test_wideband_channel.py` validates the DSP. This validates the
**plumbing** that stands between a session directory and those numbers: reading
a kiwirecorder-shaped IQ WAV, resampling it to an exact symbol grid,
regenerating the transmitted frames from the manifest's seed, aligning, and
decoding through `RungLink`.

That path had no coverage at all on the driver side and a defect hid there until
it was tested (`start_receivers` importing `KIWIRECORDER` from the wrong module,
which would have raised on radio day). The extraction side is the same shape of
risk: it runs for the first time when the recordings already exist.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest scripts/tests/test_extract_sounding_channel.py -o addopts=
"""
import json
import os
import struct
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arq.phy import RungLink
from channel_sim.watterson import gaussian_doppler_process
from modem.wideband_channel import to_complex_baseband
from scripts.extract_sounding_channel import (
    AUDIO_FS,
    CARRIER_HZ,
    MIN_CORRELATION,
    WORK_FS,
    extract_block,
    main,
    resample_to_work_rate,
)
from scripts.run_active_sounding import frame_bits

RUNG = 3          # the deepest coherent rung: shortest frame, fastest test


def write_kiwi_iq_wav(path, iq, fs):
    """A kiwirecorder-shaped IQ WAV: many `kiwi`+`data` pairs, not one big chunk.

    Written the awkward way on purpose — a reader that keeps only the last
    `data` chunk returns 512 samples of a million and reports them as the whole
    record, which is a defect this repo has already been bitten by
    (`radio.sdr_rx.read_iq_wav`).
    """
    x = np.asarray(iq, dtype=complex)
    peak = max(float(np.max(np.abs(x))), 1e-12)
    ints = np.empty(x.size * 2, dtype="<i2")
    ints[0::2] = np.clip(np.real(x) / peak * 20000, -32767, 32767).astype("<i2")
    ints[1::2] = np.clip(np.imag(x) / peak * 20000, -32767, 32767).astype("<i2")
    raw = ints.tobytes()

    body = b"WAVE"
    body += b"fmt " + struct.pack("<IHHIIHH", 16, 1, 2, int(round(fs)),
                                  int(round(fs)) * 4, 4, 16)
    block = 512 * 4
    for off in range(0, len(raw), block):
        chunk = raw[off:off + block]
        body += b"kiwi" + struct.pack("<I", 10) + b"\x00" * 10
        body += b"data" + struct.pack("<I", len(chunk)) + chunk
        if len(chunk) & 1:
            body += b"\x00"
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)


def make_recording(rung=RUNG, repeats=2, *, lead_s=0.4, cfo_hz=9.0, snr_db=28.0,
                   lag_symbols=3, seed=5):
    """Our own transmission, as a receiver would have recorded it."""
    link = RungLink(rung)
    msgs = [frame_bits(rung, link.k, i) for i in range(repeats)]
    audio = link.transmit_burst(msgs)

    bb = to_complex_baseband(audio, AUDIO_FS, CARRIER_HZ, bw_hz=2400 * 1.35 * 1.1)
    rng = np.random.default_rng(seed)
    if lag_symbols:
        d = lag_symbols * int(AUDIO_FS / 2400.0)
        g0 = gaussian_doppler_process(bb.size, AUDIO_FS, 0.5, rng=rng)
        g1 = gaussian_doppler_process(bb.size, AUDIO_FS, 0.5, rng=rng)
        out = bb * g0
        out[d:] += bb[: bb.size - d] * g1[d:]
        bb = out
    dec = int(round(AUDIO_FS / WORK_FS))
    bb = bb[::dec]
    t = np.arange(bb.size) / WORK_FS
    bb = bb * np.exp(2j * np.pi * (CARRIER_HZ + cfo_hz) * t)

    lead = int(round(lead_s * WORK_FS))
    rec = np.zeros(lead + bb.size + lead, dtype=complex)
    rec[lead:lead + bb.size] = bb
    p = float(np.mean(np.abs(bb) ** 2))
    rec = rec + np.sqrt(p / 10 ** (snr_db / 10) / 2) * (
        rng.standard_normal(rec.size) + 1j * rng.standard_normal(rec.size))
    return rec, {"index": 0, "rung": rung, "drive": 1.0, "repeats": repeats}


def test_resampling_lands_on_an_exact_symbol_grid():
    """The receivers deliver 11999 Hz; the extractor needs an integer sps.

    11999/2400 is 4.9996, and `symbols_from_recording` refuses a non-integer
    ratio rather than silently sampling off-grid — so the resample is load
    bearing, not cosmetic.
    """
    iq = np.exp(2j * np.pi * 100 * np.arange(11999) / 11999.0)
    out = resample_to_work_rate(iq, 11999.0)
    assert abs(out.size - WORK_FS) < 50
    assert WORK_FS / 2400.0 == pytest.approx(5.0)


def test_extract_block_recovers_the_channel_and_decodes_the_same_samples():
    """The deliverable: delay spread above the floor AND a bit-exact decode."""
    rec, block = make_recording()
    r = extract_block(rec, block, n_taps=12)

    assert r["status"] == "ok", r
    assert r["correlation"] > MIN_CORRELATION
    assert r["cfo_hz"] == pytest.approx(9.0, abs=1.5)
    assert r["rms_delay_spread_us"] is not None
    assert r["above_floor"], "a 3-symbol echo must clear the pulse-shaping floor"
    assert r["rms_delay_spread_us"] == pytest.approx(3 * 1e6 / 2400.0 / 2, rel=0.45)
    assert r["frames_bit_exact"] == r["frames"], "decode from the same samples"


def test_a_flat_path_reports_no_delay_spread_above_the_floor():
    """The null. Without it the positive result above means nothing."""
    rec, block = make_recording(lag_symbols=0, seed=11)
    r = extract_block(rec, block, n_taps=12)
    assert r["status"] == "ok"
    assert not r["above_floor"], (
        f"flat path read {r['rms_delay_spread_us']} us against a "
        f"{r['delay_spread_floor_us']} us floor")


def test_a_recording_without_the_transmission_is_refused_not_measured():
    """A session keyed into a dead band must not yield a confident channel.

    This is the gate the whole script hangs on, and the same stance the passive
    leg's controls take: an estimator returns a number from noise as readily as
    from a signal.
    """
    rng = np.random.default_rng(13)
    _rec, block = make_recording()
    noise = (rng.standard_normal(200000) + 1j * rng.standard_normal(200000))
    r = extract_block(noise, block, n_taps=12)
    assert r["status"] == "no_signal"
    assert r["correlation"] < MIN_CORRELATION
    assert "rms_delay_spread_us" not in r, "no measurement may be reported"


def test_the_script_runs_a_whole_session_directory(tmp_path, capsys):
    """Manifest + WAVs in, channel.json out — the radio-day invocation."""
    rec, block = make_recording()
    session = tmp_path / "20260920T000000Z"
    (session / "tokyo").mkdir(parents=True)
    write_kiwi_iq_wav(session / "tokyo" / "cap_iq.wav", rec, 11999.0)
    (session / "manifest.json").write_text(json.dumps({
        "utc_start": "2026-09-20T00:00:00.000+00:00", "freq_hz": 14100000.0,
        "index_version": 5, "transmitted": True, "owner_gate": True, "blocks": [block],
    }))

    assert main([str(session)]) == 0
    written = json.loads((session / "channel.json").read_text())
    assert written["evidence"] == "real-HF"
    row = written["rows"][0]
    assert row["receiver"] == "tokyo" and row["status"] == "ok"
    assert row["frames_bit_exact"] == row["frames"]
    assert "bit-exact from the same samples" in capsys.readouterr().out


def test_the_script_refuses_a_no_tx_rehearsal(tmp_path):
    """A `--no-tx` manifest records that nothing was keyed. There is nothing to find."""
    session = tmp_path / "rehearsal"
    session.mkdir()
    (session / "manifest.json").write_text(json.dumps(
        {"index_version": 5, "transmitted": False, "blocks": []}))
    assert main([str(session)]) == 2


def test_the_script_refuses_a_directory_that_is_not_a_session(tmp_path):
    assert main([str(tmp_path)]) == 1


# --- PRD §9.4: the fan-out as the out-of-band detector --------------------- #


def test_a_clean_capture_reports_no_bandwidth_excess():
    """Nothing between transmitter and receiver, so nothing added.

    The null the excess figure is read against: if a clean path showed excess,
    every on-air number would be measuring the harness.
    """
    from scripts.extract_sounding_channel import out_of_band_excess
    from modem.spectrum import occupied_bandwidth

    rec, block = make_recording(lag_symbols=0, cfo_hz=0.0, snr_db=45.0, seed=17)
    link = RungLink(block["rung"])
    msgs = [frame_bits(block["rung"], link.k, i) for i in range(block["repeats"])]
    audio = link.transmit_burst(msgs)
    tx = occupied_bandwidth(audio, AUDIO_FS)
    tx_spec = {"bw26_hz": round(tx["bw26_hz"], 1)}

    got = out_of_band_excess(audio, tx_spec)
    assert got["bw26_excess_hz"] == pytest.approx(0.0, abs=1.0)


def test_clipping_the_transmitted_audio_shows_up_as_bandwidth_excess():
    """The thing the check exists to catch, induced deliberately.

    A hard-clipped copy of our own waveform is what an over-driven PA does to
    it, and it must read as excess bandwidth rather than pass unnoticed.
    """
    from scripts.extract_sounding_channel import out_of_band_excess
    from modem.spectrum import occupied_bandwidth

    link = RungLink(RUNG)
    msgs = [frame_bits(RUNG, link.k, 0)]
    audio = link.transmit_burst(msgs)
    tx = occupied_bandwidth(audio, AUDIO_FS)
    tx_spec = {"bw26_hz": round(tx["bw26_hz"], 1)}

    scale = 6.0 / max(float(np.max(np.abs(audio))), 1e-12)
    clipped = np.clip(audio * scale, -1.0, 1.0)
    got = out_of_band_excess(clipped, tx_spec)
    assert got["bw26_excess_hz"] > 200.0, (
        f"hard clipping widened the -26 dB bandwidth by only "
        f"{got['bw26_excess_hz']:.0f} Hz — the check would not catch an "
        f"over-driven transmitter")


def test_no_transmitted_reference_means_no_excess_is_claimed():
    """A manifest from before this check existed must not produce a fake number."""
    from scripts.extract_sounding_channel import out_of_band_excess
    assert out_of_band_excess(np.zeros(1000), None) == {}
    assert out_of_band_excess(np.zeros(1000), {}) == {}


def test_the_rig_passband_keeps_our_band_and_drops_a_neighbour_outside_it():
    """T-sd (2026-10-11): a KiwiSDR IQ capture spans +-6 kHz, and a neighbour at +4.8 kHz -- outside
    every rung's band but inside the capture -- reached the receiver, whose gap-method SNR counts
    broadband burst power: +34 dB on a frame at the noise floor. `rx_passband` is the rig's SSB
    filter (+100 ... +3000 Hz in IQ): a tone in it passes within 0.1 dB, the neighbour drops >= 60 dB."""
    import numpy as np
    from extract_sounding_channel import RX_PASSBAND_HZ, WORK_FS, rx_passband
    t = np.arange(int(4 * WORK_FS)) / WORK_FS
    ours = np.exp(2j * np.pi * 1500.0 * t)
    neighbour = np.exp(2j * np.pi * 4845.0 * t)
    below = np.exp(2j * np.pi * -800.0 * t)
    out = rx_passband(ours + neighbour + below)
    spec = np.abs(np.fft.fft(out)) / t.size
    f = np.fft.fftfreq(t.size, 1.0 / WORK_FS)
    at = lambda hz: spec[np.argmin(np.abs(f - hz))]
    assert 20 * np.log10(at(1500.0)) == pytest.approx(0.0, abs=0.1)
    assert 20 * np.log10(at(4845.0) + 1e-12) < -60.0
    assert 20 * np.log10(at(-800.0) + 1e-12) < -60.0
    assert RX_PASSBAND_HZ == (100.0, 3000.0)
