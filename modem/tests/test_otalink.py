"""Tests for the full over-the-air link (symbols -> real audio -> decode).

These wire the whole chain — TurboLink framing, passband audio, a real
carrier-frequency offset, an audio-rate multipath, and real AWGN — and assert
the link closes end to end. They are the sim-side validation of the two-radio
path (docs/ota_test_plan.md) before any radio is connected.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from scipy.signal import hilbert

from channel_sim.profiles import make_profile
from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig, _cfo_grid_points, _cfo_segments
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig


@pytest.fixture(scope="module")
def link():
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=20, alpha=0.8)
    turbo = TurboLink(code, il, dec, TurboLinkConfig(n_taps=8, n_turbo=8))
    return OTALink(turbo, PassbandModem(), OTALinkConfig(ls=16, m=16)), code


def _ssb_freq_shift(audio: np.ndarray, cfo_hz: float, fs: float) -> np.ndarray:
    """A faithful real-passband CFO: shift the analytic signal, take the real part.

    This is exactly what a dial/TCXO offset between two SSB radios does to the
    received audio — a rigid frequency translation of the whole passband.
    """
    if cfo_hz == 0.0:
        return audio
    t = np.arange(audio.size)
    return np.real(hilbert(audio) * np.exp(2j * np.pi * cfo_hz * t / fs))


def _add_awgn_at_snr4k(audio, clean, snr4k_db, fs, rng):
    """Real AWGN at a target SNR measured in the 4 kHz reference band."""
    s = np.mean(clean**2)
    sigma2 = (s / 10 ** (snr4k_db / 10)) * (fs / 2.0) / 4000.0
    return audio + np.sqrt(sigma2) * rng.standard_normal(audio.size)


def test_transmit_is_real_audio(link):
    ota, code = link
    rng = np.random.default_rng(0)
    audio, meta = ota.transmit(rng.integers(0, 2, code.k))
    assert np.isrealobj(audio)
    # Audio holds the acquisition preamble + the whole turbo stream, oversampled.
    expected = (ota.preamble_symbols + meta["n"]) * ota.pm.sps
    assert audio.size >= expected


def test_noiseless_roundtrip_closes(link):
    ota, code = link
    rng = np.random.default_rng(1)
    msg = rng.integers(0, 2, code.k)
    audio, meta = ota.transmit(msg)
    # A leading guard: the receiver must not assume the frame starts at sample 0.
    audio = np.concatenate([np.zeros(137), audio])
    res, info = ota.receive(audio, meta, true_message=msg)
    assert res.converged
    assert np.array_equal(res.message_bits, msg)


def test_receive_fs_decodes_qam_through_full_chain():
    """The fractionally-spaced (T/2) receive path decodes a QAM frame through the real
    passband / acquisition / matched-filter chain — the receiver the soundcard bench runs.

    OTALink duck-types its turbo link, so a ``QAMTurboLink`` plugs straight in;
    :meth:`OTALink.receive_fs` samples the matched-filter output at two phases per symbol and
    hands them to :func:`modem.turbo_qam_fs.demodulate_fs`. Validated on real cross-wired USB
    sound cards (docs/bench_results/soundcard_frac_spaced.md); here we pin that it closes.
    """
    from modem.turbo_qam import build_qam_link, QAMTurboConfig

    qam = build_qam_link(QAMTurboConfig(constellation="16qam", code_rate="3/4"))
    ota = OTALink(qam, PassbandModem(), OTALinkConfig(ls=16, m=16))
    msg = np.random.default_rng(1).integers(0, 2, qam.code.k)
    audio, meta = ota.transmit(msg)
    audio = np.concatenate([np.zeros(137), audio]) + 0.01 * np.random.default_rng(2).standard_normal(
        audio.size + 137)
    res, info = ota.receive_fs(audio, meta, true_message=msg)
    assert np.array_equal(res.message_bits, msg)


@pytest.mark.parametrize("cfo_hz", [0.0, 30.0, -45.0])
def test_link_closes_with_cfo_multipath_awgn(link, cfo_hz):
    ota, code = link
    pm = ota.pm
    rng = np.random.default_rng(2)
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota.transmit(msg)

    audio = np.concatenate([np.zeros(137), clean])
    # Static 2-ray multipath at audio rate (1 ms echo -> part of the channel the
    # turbo equalizer estimates), then a real CFO, then AWGN.
    d = int(round(1.0e-3 * pm.audio_fs))
    h = np.zeros(d + 1)
    h[0], h[d] = 1.0, 0.5
    audio = np.convolve(audio, h)
    audio = _ssb_freq_shift(audio, cfo_hz, pm.audio_fs)
    audio = _add_awgn_at_snr4k(audio, clean, 8.0, pm.audio_fs, rng)

    res, info = ota.receive(audio, meta, true_message=msg)
    assert info.cfo_hz == pytest.approx(cfo_hz, abs=1.0)
    assert res.converged
    assert np.array_equal(res.message_bits, msg)


def _clock_offset(audio: np.ndarray, ppm: float) -> np.ndarray:
    """Resample as if the RX sound card ran ``ppm`` faster than the TX's."""
    if ppm == 0.0:
        return audio
    eps = ppm * 1e-6
    n = audio.size
    idx = np.arange(int(n / (1.0 + eps))) * (1.0 + eps)
    idx = idx[idx <= n - 1]
    return np.interp(idx, np.arange(n), audio)


@pytest.mark.parametrize("ppm", [500.0, -1000.0, 1500.0])
def test_clock_drift_tracked(link, ppm):
    # A few-hundred-ppm sound-card mismatch drifts symbol timing by more than a
    # symbol across the frame and breaks the link; the pilot-aided timing tracker
    # estimates the clock ratio and resamples, closing the link again.
    ota, code = link
    rng = np.random.default_rng(4)
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota.transmit(msg)
    audio = _clock_offset(np.concatenate([np.zeros(137), clean]), ppm)

    res, info = ota.receive(audio, meta, true_message=msg)
    assert info.clock_ppm == pytest.approx(-ppm, rel=0.1)  # sign per resampler
    assert res.converged
    assert np.array_equal(res.message_bits, msg)


def test_clock_drift_breaks_link_untracked(link):
    # Same drift with tracking disabled fails — the tracker is load-bearing.
    ota, code = link
    cfg = OTALinkConfig(ls=ota.cfg.ls, m=ota.cfg.m, track_timing=False)
    ota_notrack = OTALink(ota.turbo, ota.pm, cfg)
    rng = np.random.default_rng(4)
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota_notrack.transmit(msg)
    audio = _clock_offset(np.concatenate([np.zeros(137), clean]), 1000.0)
    res, _ = ota_notrack.receive(audio, meta, true_message=msg)
    assert np.mean(res.message_bits != msg) > 0.2


def test_snr_estimated_from_leading_gap(link):
    # With a silence gap before the burst, the receiver reads the working SNR off
    # the recording (gap method) to within a few tenths of a dB. The 6000-sample (125 ms)
    # gap leaves 123 ms of noise, just under `modem.snr.min_report_gap_samples` (126 ms on
    # the coherent rungs, megatest 2026-09-15 block E): the estimate still reaches the
    # demodulator (`snr_demod_db`) but is not REPORTED.
    ota, code = link
    pm = ota.pm
    rng = np.random.default_rng(11)
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota.transmit(msg)
    snr4k_db = 8.0
    s = np.mean(clean**2)
    sigma2 = (s / 10 ** (snr4k_db / 10)) * (pm.audio_fs / 2.0) / 4000.0
    audio = np.concatenate([np.zeros(6000), clean])
    audio = audio + np.sqrt(sigma2) * rng.standard_normal(audio.size)
    res, info = ota.receive(audio, meta, true_message=msg)
    assert info.snr_demod_db == pytest.approx(snr4k_db, abs=0.6)
    assert np.isnan(info.snr4k_db)
    assert res.converged


def test_spread_mode_closes_below_zero_db_through_full_chain():
    # The robust spread mode composes with the whole passband + real-acquisition
    # chain: at R=8 the link closes at a *negative* SNR@4kHz (the monkey on the
    # real waveform with real sync), where the unspread chain has already failed.
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=30, alpha=0.8)
    turbo = TurboLink(
        code, il, dec,
        TurboLinkConfig(n_taps=8, n_turbo=6, spread_factor=8, data_block=48),
    )
    ota = OTALink(turbo, PassbandModem(), OTALinkConfig(ls=16, m=16))
    pm = ota.pm
    rng = np.random.default_rng(5)
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota.transmit(msg)

    snr4k_db = -3.0
    s = np.mean(clean**2)
    sigma2 = (s / 10 ** (snr4k_db / 10)) * (pm.audio_fs / 2.0) / 4000.0
    audio = np.concatenate([np.zeros(6000), clean])
    d = 48  # 1 ms echo at 48 kHz
    h = np.zeros(d + 1)
    h[0], h[d] = 1.0, 0.4
    audio = np.convolve(audio, h)
    audio = _ssb_freq_shift(audio, 20.0, pm.audio_fs)
    audio = audio + np.sqrt(sigma2) * rng.standard_normal(audio.size)

    res, info = ota.receive(audio, meta, true_message=msg)
    assert info.cfo_hz == pytest.approx(20.0, abs=1.5)  # sync survives at -3 dB
    assert res.converged
    assert np.array_equal(res.message_bits, msg)


def _decimate_stream(ota, mf, frame_start, meta):
    """Symbol-rate samples of the turbo stream from a matched filter (no timing
    tracking) — the decode path receive() uses, factored out for the fine-CFO test."""
    n = int(meta["n"])
    pos = frame_start + ota.pm.sps * np.arange(n)
    return ota._interp(mf, pos)


def test_fine_cfo_two_stage_captures_several_hz_residual(link):
    """Two-stage fine-CFO must clean up a several-Hz coarse residual.

    The 0.6 Hz fine span assumes Schmidl-Cox pins the coarse CFO to <0.5 Hz. Over
    a real RF link that breaks — a noisy preamble (and, on the HackRF bench, an
    out-of-band coarse pilot read across a sample-clock offset) leaves a
    several-Hz residual (measured ~+5.3 Hz on a 915 MHz HackRF capture) that the
    narrow fine grid cannot reach, so the leftover CFO spins the constellation
    across the frame and the coherent decode fails. The wide coarse pre-stage
    captures it; disabling that stage reproduces the failure.
    """
    ota, code = link
    pm = ota.pm
    rng = np.random.default_rng(11)
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota.transmit(msg)
    audio = np.concatenate([np.zeros(137), clean])

    # Coarse acquisition on the clean frame (residual ~0), then manufacture the
    # RF condition: a several-Hz shift the coarse stage did NOT remove.
    _, info = ota.acquire(audio)
    res_hz = 6.0
    shifted = _ssb_freq_shift(audio, res_hz, pm.audio_fs)
    t = np.arange(shifted.size)
    bb = shifted * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs))
    bb_c = bb * np.exp(-1j * 2 * np.pi * info.cfo_hz * t / pm.audio_fs)  # coarse only
    mf_res = np.convolve(bb_c, pm.rrc)

    # Default (two-stage): the coarse pre-stage reaches +6 Hz and the decode closes.
    mf_two, cfo_two = ota._refine_cfo(shifted, mf_res, meta, info)
    assert cfo_two - info.cfo_hz == pytest.approx(res_hz, abs=0.3)
    y_two = _decimate_stream(ota, mf_two, info.frame_start, meta)
    got = ota.turbo.demodulate(y_two, meta, true_message=msg)
    assert np.array_equal(got.message_bits, msg)

    # Single-stage narrow (coarse pre-stage disabled): the fine grid is clamped to
    # +/-0.6 Hz, so it cannot reach the +6 Hz residual and leaves almost all of it
    # in place. (On a clean synthetic frame the turbo DD tracker still absorbs a
    # pure linear ramp; on a real noisy/phase-noisy RF frame that leftover CFO is
    # what breaks the decode — measured FER 0.30 -> 0.03 at +30 dB SNR@4k once the
    # two-stage captures it, docs/bench_results.)
    narrow = OTALink(
        ota.turbo, pm,
        OTALinkConfig(ls=16, m=16, fine_cfo_coarse_range_hz=0.0),
    )
    _, cfo_n = narrow._refine_cfo(shifted, mf_res, meta, info)
    residual_left = abs(cfo_n - info.cfo_hz)
    assert residual_left <= narrow.cfg.fine_cfo_range_hz + 1e-9  # clamped to fine span
    assert residual_left < res_hz - 1.0  # the several-Hz residual is NOT captured


def test_timing_tracker_gated_off_without_drift(link):
    """The drift tracker must self-gate: with no clock drift, applying its LS ramp only
    fits pilot noise and hurts the decode (measured: coherent floor +2 dB and a high-SNR
    error floor over real RF). The receiver scores tracked-vs-fixed pilot correlation and
    keeps the fixed grid when there is nothing to track — while still tracking genuine
    multi-ppm drift (test_clock_drift_tracked). docs/bench_results/coherent_depth_ota.md.
    """
    ota, code = link  # default config has track_timing=True
    pm = ota.pm
    rng = np.random.default_rng(5)
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota.transmit(msg)
    audio = np.concatenate([np.zeros(137), clean])  # no clock drift
    audio = _add_awgn_at_snr4k(audio, clean, 10.0, pm.audio_fs, rng)
    res, info = ota.receive(audio, meta, true_message=msg)
    assert res.converged and np.array_equal(res.message_bits, msg)
    assert info.clock_ppm == 0.0  # gate skipped the tracker (nothing real to track)


def test_uncorrected_cfo_would_break_link(link):
    # Sanity that the CFO correction is load-bearing: a 30 Hz offset left in
    # place spins the constellation and the turbo equalizer cannot decode.
    ota, code = link
    pm = ota.pm
    rng = np.random.default_rng(3)
    msg = rng.integers(0, 2, code.k)
    clean, meta = ota.transmit(msg)
    audio = _ssb_freq_shift(clean, 30.0, pm.audio_fs)
    # Decode the turbo stream with NO CFO correction (bypass acquire()).
    n_stream = meta["n"]
    t = np.arange(audio.size)
    bb = audio * (2.0 * np.exp(-2j * np.pi * pm.carrier_hz * t / pm.audio_fs))
    mf = np.convolve(bb, pm.rrc)
    start = 2 * pm._filter_delay + ota.preamble_symbols * pm.sps
    y = mf[start + pm.sps * np.arange(n_stream)]
    res = ota.turbo.demodulate(y, meta, true_message=msg)
    assert np.mean(res.message_bits != msg) > 0.2


# --------------------------------------------------------------------------- #
# Burst transmit/receive — one acquisition per key-down (project_tracker speed roadmap)
# --------------------------------------------------------------------------- #

def _burst_link():
    from fec.bp_decoder import BPDecoder
    from fec.interleaver import Interleaver
    from fec.ldpc import LDPCCode
    from modem.otalink import OTALink, OTALinkConfig
    from modem.passband import PassbandModem
    from modem.turbo_link import TurboLink, TurboLinkConfig

    code = LDPCCode.from_802_11n("1/2")
    link = TurboLink(code, Interleaver(code.n, seed=1),
                     BPDecoder(code.H, max_iter=30, alpha=0.8),
                     TurboLinkConfig(n_taps=2, n_turbo=8, auto_taps=True))
    return OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16)), code


def test_one_acquisition_serves_a_whole_burst():
    """The speed roadmap's first lever: pay the preamble once per key-down, not per frame.

    Four frames behind one preamble, through a real HF channel with 8 Hz of carrier offset,
    must all decode bit-exact — otherwise burst mode's measured advantage is fiction.
    """
    from radio.tnc import make_hf_channel

    ota, code = _burst_link()
    rng = np.random.default_rng(0)
    msgs = [rng.integers(0, 2, code.k) for _ in range(4)]
    burst, meta = ota.transmit_burst(msgs)
    rx = make_hf_channel(48000.0, cfo_hz=8.0, snr4k_db=10.0, seed=1)(burst)
    results, _info = ota.receive_burst(rx, meta, len(msgs))
    assert len(results) == len(msgs)
    for r, m in zip(results, msgs):
        assert r is not None
        assert np.array_equal(np.asarray(r.message_bits), m)


def test_burst_saves_the_preamble_on_every_frame_after_the_first():
    """Airtime, not just correctness: the saving is what makes this worth doing."""
    ota, code = _burst_link()
    rng = np.random.default_rng(1)
    msgs = [rng.integers(0, 2, code.k) for _ in range(8)]
    burst, _meta = ota.transmit_burst(msgs)
    per_frame = sum(ota.transmit(m)[0].size for m in msgs)
    assert burst.size < per_frame
    # One preamble instead of eight — plus one pulse-shaping tail instead of eight, since
    # each separate to_audio() call flushes the RRC filter. Both are fixed costs the burst
    # pays once.
    tail = ota.pm.span * 2
    saved_symbols = (per_frame - burst.size) / ota.pm.sps
    assert saved_symbols == pytest.approx(7 * (ota.preamble_symbols + tail), rel=0.02)


def test_frames_past_the_end_of_the_recording_are_misses_not_crashes():
    """A truncated recording is normal for a receiver; it must not raise."""
    ota, code = _burst_link()
    rng = np.random.default_rng(2)
    msgs = [rng.integers(0, 2, code.k) for _ in range(2)]
    burst, meta = ota.transmit_burst(msgs)
    results, _info = ota.receive_burst(burst, meta, n_frames=6)   # ask for more than sent
    assert len(results) == 6
    assert results[-1] is None


# --- Burst-path telemetry (P2 2.10 d, e) ---------------------------------------


def test_channel_snapshots_come_only_from_decoded_slots():
    """A slot with no signal in it must not feed the live Doppler estimate.

    ``QAMTurboLink.channel_snapshots`` fits LS against the *known* pilots, so a
    noise-only slot still yields a finite estimate — it fits the noise. Measured
    before the gate: a 6-frame burst whose transmitter stopped after 3 frames
    fed all 6 slots and reported 0.6038 Hz against the all-present 0.0298 Hz, a
    20x over-estimate, on an ordinary selective-repeat outcome.
    """
    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from modem.doppler import estimate_doppler_spread_hz

    link = RungLink(0)
    rng = np.random.default_rng(4)
    msgs = [rng.integers(0, 2, link.code.k).astype(np.uint8) for _ in range(6)]
    audio = link.transmit_burst(msgs)
    p = tx_power(audio)          # transmit power, measured BEFORE the fade
    n_stream = link._meta["n"]
    sps = link.ota.pm.sps
    truncated = audio.copy()
    truncated[int(len(audio) - 3 * n_stream * sps):] = 0.0

    def run(sig):
        y, _ = add_snr4k_noise(sig, p, 20.0, link.fs, np.random.default_rng(9),
                               band="real")
        _, info = RungLink(0).receive_burst(y, 6)
        snaps = info.channel_snaps
        allsn = np.concatenate([s for s, _ in snaps]) if snaps else np.zeros((0, 1))
        fd = (estimate_doppler_spread_hz(allsn, snaps[0][1])
              if allsn.shape[0] >= 4 else None)
        return len(snaps), fd

    n_full, fd_full = run(audio)
    n_cut, fd_cut = run(truncated)
    assert n_full == 6
    assert n_cut == 3               # only the slots that actually decoded
    assert fd_full is not None and fd_cut is not None
    # The defect signature is an OVER-estimate: ungated, the truncated arm fitted the
    # noise-only slots and reported 0.6038 Hz against the all-present 0.0298 Hz. So the
    # gate must hold the truncated arm at or below the full one, and far under the
    # defect's absolute value. `<=`, not `<`: this channel is static AWGN, so BOTH arms
    # may legitimately floor at exactly 0.0 Hz -- which is what the shipped 2000-baud
    # geometry does (2400 baud read 0.0298 / 0.0 here; the estimate got better, not worse,
    # and a strict `<` turned that improvement into a failure).
    assert fd_cut <= 2.0 * fd_full + 1e-9
    assert fd_cut < 0.2, f"{fd_cut:.4f} Hz is in the defect's 0.60 Hz class, not the gated one"


def test_receive_burst_reports_clock_ppm():
    """``receive_burst`` must report the sample-clock offset it already tracks.

    ``receive`` writes ``info.clock_ppm = b/sps*1e6``; the burst path computed
    the same per-symbol slope, applied it, and threw it away — so the field read
    0.0 for every burst while the docs claimed the burst path reports it. This
    is also what makes the +-50 ppm/pair claim checkable on the path that flies.

    Rung 3 (BPSK, 42 pilot snapshots per frame) is the geometry where the slope
    is well determined; at rung 0's 7 snapshots per frame the same estimate is
    dominated by its own variance (measured +16.6 / -7.2 / +45.5 ppm at a true
    +10 / +30 / -30), so a tolerance test there would be pinning noise.

    Sign convention, inherited from ``receive``: ``b`` is the growth of the
    *sampling index* per symbol, so an RX clock running ``+ppm`` fast reads the
    frame in fewer samples and the reported figure is negative.
    """
    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from channel_sim.profiles import clock_ppm

    link = RungLink(3)
    rng = np.random.default_rng(12)
    msgs = [rng.integers(0, 2, link.code.k).astype(np.uint8) for _ in range(4)]
    audio = link.transmit_burst(msgs)
    # clock_ppm wraps a channel, so compose it over a pass-through.
    skewed = clock_ppm(lambda a: a, link.fs, ppm=30.0)(audio)
    y, _ = add_snr4k_noise(skewed, tx_power(audio), 20.0, link.fs,
                           np.random.default_rng(13), band="real")
    rx, info = link.receive_burst(y, 4)
    assert all(r is not None and r.bits is not None for r in rx)
    assert info.clock_ppm < 0.0                       # today: exactly 0.0
    assert abs(abs(info.clock_ppm) - 30.0) < 10.0


def test_reported_snr_survives_an_ssb_receive_filter():
    """P2 2.11 — the SNR the wire carries must survive a real receiver's filter.

    ``info.snr4k_db`` is the sole input to ``AdaptiveLink._rung_for`` on air, and it was computed
    on the assumption that the recording's noise is white to Nyquist. A real SSB receiver's
    crystal filter confines the noise to ~2.4 kHz while the estimator kept dividing by
    fs/2 = 24 kHz, so it over-stated SNR by ``10·log10(24000/2400)`` ≈ **+10 dB** — measured at
    **+9.52 dB** on the flown PHY (rung 3 / anchor, ``make_hf_channel`` + a modelled Butterworth-6
    300–2700 Hz filter, −2/+4/+10 dB@4k, median of 4 seeds), and at +9.67…+9.75 dB on rung 0.
    Downstream that is a rung-selection error of 1–2 rungs above +10 dB@4k and **9–10 rungs below
    +2 dB@4k**, worst exactly where Fractor's deep-SNR claim lives, and it mis-branches the
    Stage-2 runbook's own calibration decision tree (a true +16 dB path reads +25.5 and is sent
    to "add attenuation").

    This is the fails-before/passes-after test for the estimator change: it exercises the real
    transmit → channel → receive path, not a synthetic recording, so it pins the number the
    station would actually put on the wire. Evidence class **sim** — the filter is modelled, not
    a rig; the ``RF-bench`` version is step 4 of the runbook's calibration pre-step
    (``docs/reference/field_campaign_v03.md`` §"Calibration first").
    """
    from scipy.signal import butter, sosfiltfilt

    from arq.phy import RungLink
    from radio.tnc import make_hf_channel

    rl = RungLink(3)
    fs = rl.fs
    sos = butter(6, [300.0 / (fs / 2), 2700.0 / (fs / 2)], btype="band", output="sos")
    for true_snr in (-2.0, 4.0, 10.0):
        errors = []
        for seed in range(3):
            rng = np.random.default_rng(100 + seed)
            bits = rng.integers(0, 2, rl.k).tolist()
            audio = rl.transmit_burst([bits])
            ch = make_hf_channel(fs, cfo_hz=4.0, snr4k_db=true_snr, seed=seed)
            heard = sosfiltfilt(sos, ch(audio))      # the receiver's SSB filter
            _frames, info = rl.receive_burst(heard, 1)
            errors.append(float(info.snr4k_db) - true_snr)
        median = float(np.median(errors))
        # The residual is systematic, not noise: the assumed 300-2700 Hz band includes the
        # Butterworth-6 filter's skirts, and 12 seeds put the median at -0.46..-0.50 dB at all
        # three SNRs (P2 review must-fix 4). 0.7 dB is the per-geometry tolerance
        # test_snr.py uses for the same reason; the +9.5 dB defect this guards is 13x larger.
        assert abs(median) <= 0.7, (
            f"at a true {true_snr:g} dB@4k through a 300–2700 Hz SSB filter the link reported a "
            f"median error of {median:+.2f} dB (per-seed {['%+.2f' % e for e in errors]}) — the "
            f"noise-bandwidth convention is wrong on the wire")


# --- CFO wrap resolution (P2 2.7 / R7) ----------------------------------------


def _rung8_frame(dial_hz: float, snr4k_db: float = 20.0, seed: int = 11):
    """One rung-8 frame through a dial offset and real AWGN, at the transmit-power
    convention (power measured before the channel)."""
    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise, tx_power
    from channel_sim.profiles import dial_offset_hz

    link = RungLink(3)
    msg = np.random.default_rng(3).integers(0, 2, link.code.k).astype(np.uint8)
    audio = link.transmit_burst([msg])
    p = tx_power(audio)                      # transmit power, BEFORE the channel
    y = dial_offset_hz(lambda a: a, link.fs, offset_hz=dial_hz)(audio)
    y, _ = add_snr4k_noise(y, p, snr4k_db, link.fs, np.random.default_rng(seed),
                           band="real")
    return link, msg, y


def _capture_hz() -> float:
    """The Schmidl-Cox unambiguous half-range at the SHIPPED geometry, ``fs/(2·ls·sps)``.

    62.5 Hz at 2000 baud (48000/(2·16·24)); it was 75.0 Hz at the 2400 baud retired
    2026-09-21. Derived, not retyped: the offsets the two tests below are parametrized on
    are "inside" and "outside" this bound, and hardcoding it silently reclassified a 74 Hz
    offset from inside to outside when the symbol rate moved.
    """
    from arq.phy import RungLink
    return RungLink(3).ota._cfo_capture_hz()


@pytest.mark.parametrize("dial", [90.0, 120.0, 150.0, -120.0])
def test_cfo_beyond_the_capture_range_decodes(dial):
    """A dial offset past the capture range must still decode — it is inside the modelled range.

    Schmidl-Cox reads the CFO from one autocorrelation lag, so it is unambiguous only
    within ``fs/(2·ls·sps)`` = ±62.5 Hz at the shipped 2000 baud (±75 Hz at 2400), while
    ``channel_sim.profiles.dial_offset_hz`` documents and enforces ±150 Hz for two SSB
    radios' dial + TCXO error. Between the
    two the estimate *aliases* by one step — and does so silently: measured before the
    wrap scan, a true +120 Hz read −32.91 Hz with ``metric`` 0.982 and ``cfar_ratio``
    249, i.e. indistinguishable from a good acquisition, and the frame did not decode.
    All four offsets here failed before ``cfo_wrap_candidates``; the offsets inside the
    range decoded then and still do (the no-regression control below).

    Every offset parametrized here is past the capture range at BOTH bauds, so the test
    keeps asking the same question it always asked — asserted, not assumed.
    """
    cap = _capture_hz()
    assert abs(dial) > cap, f"{dial} Hz is inside the ±{cap} Hz capture range; nothing to resolve"
    link, msg, y = _rung8_frame(dial)
    rx, info = link.receive_burst(y, 1)
    assert info.cfo_capture_hz == pytest.approx(cap)
    assert not info.cfo_wrap_resolved                       # a non-zero k was adopted
    assert info.cfo_hz == pytest.approx(dial, abs=1.0)
    assert rx[0].bits is not None
    assert np.array_equal(np.asarray(rx[0].bits), msg)


@pytest.mark.parametrize("frac", [0.0, 0.27, 0.80, 0.985])
def test_cfo_inside_the_capture_range_is_bit_identical_with_the_scan(frac):
    """Inside the capture range the scan must change nothing at all.

    The wrap resolver ships ON by default, so the no-regression claim is the load-bearing
    one: for an offset the coarse estimator already reads correctly the scan must pick
    ``k = 0`` and the receiver must produce the *same* frame start, the same CFO and the
    same bits as ``cfo_wrap_candidates=0``. That is guaranteed by construction rather
    than by luck — the windowed scan only ranks the candidates, and the winning ``k`` is
    then run through the ordinary full-capture path.

    The offsets are FRACTIONS of the capture range, not Hz, because the range moves with the
    symbol rate: 0.985 is the point the todo's rejected ``|cfo| > 0.9·fs/(2·Ls)`` flag would
    have declared unreliable while it decodes bit-exact (74.0 Hz of 75.0 at the retired
    2400 baud, 61.6 Hz of 62.5 at the shipped 2000). Retyped in Hz, that case silently became
    an OUT-of-range offset when the baud narrowed — testing the opposite of its own name.
    """
    from dataclasses import replace

    from arq.phy import RungLink

    dial = round(frac * _capture_hz(), 3)
    on, msg, y = _rung8_frame(dial)
    off = RungLink(3)
    off.ota.cfg = replace(off.ota.cfg, cfo_wrap_candidates=0)

    rx_on, info_on = on.receive_burst(y, 1)
    rx_off, info_off = off.receive_burst(y, 1)

    assert info_on.frame_start == info_off.frame_start
    assert info_on.cfo_hz == info_off.cfo_hz
    assert np.array_equal(np.asarray(rx_on[0].bits), np.asarray(rx_off[0].bits))
    assert np.array_equal(np.asarray(rx_on[0].bits), msg)
    assert info_on.cfo_wrap_resolved                  # scan ran and agreed with k = 0
    assert not info_off.cfo_wrap_resolved             # scan did not run


def test_wrap_scan_margin_at_the_rung_waterfall():
    """The wrap discriminant must outlive the decode it protects.

    A hypothesis test that only works above the rung's waterfall is useless: the frames
    that need it most are the weak ones. Measured on the PN-preamble correlation at dial
    +120 Hz, rung 3, the best/second-best margin is 4.89 / 4.82 / 4.43 / 3.45 / **2.81**
    at SNR@4k 20 / 10 / 5 / 0 / −3 dB — still a clean argmax at −3 dB, which is *below*
    rung 3's own waterfall (the frame there is not expected to decode). This test pins
    the selection at that operating point, on the pre-refinement value so it measures the
    scan and not ``_refine_cfo``.
    """
    link, _msg, y = _rung8_frame(120.0, snr4k_db=-3.0)
    bb, acq = link.ota._detect(y)
    assert abs(acq.cfo_hz) < _capture_hz()            # the coarse read is the alias
    cfo, resolved = link.ota._resolve_cfo_wrap(bb, acq)
    assert not resolved                               # k = +1, not k = 0
    # The assertion is on the branch, not on the value: at −3 dB the *coarse* estimate
    # carries several Hz of its own noise (measured −25.19 Hz here against the −30.0 Hz
    # alias of +120), which the fine stage removes afterwards. What the scan owns is the
    # 150 Hz step it added.
    step = 2.0 * link.ota._cfo_capture_hz()
    assert round((cfo - acq.cfo_hz) / step) == 1
    assert abs(cfo - 120.0) < 10.0


@pytest.mark.parametrize("dial,branch", [(8.0, 0), (120.0, 1), (-120.0, -1)])
def test_wrap_scan_survives_a_faded_pn_preamble_on_every_known_symbol(dial, branch):
    """The scan must not hang a frame on its first 60 ms (`cfo_wrap_ref="known"`, 2026-10-08).

    A fade over the turbo PN preamble left the preamble-only scan choosing between three
    aliases of noise, and on `ccir_moderate` it lost 5-12% of frames to a ±125 Hz alias
    (`docs/bench_results/p_mid_cfo_wrap_2026-10-08.md`). Here the 120 PN symbols are BLANKED
    outright, a fade the preamble rule cannot see through, and the known-symbol ranking must
    still put the frame on the right branch from the 47 pilot runs that follow -- at an
    in-range dial, and at ±120 Hz where the coarse read is an alias and the scan must move.
    """
    link, msg, y = _rung8_frame(dial, snr4k_db=0.0)
    ota = link.ota
    sps = ota.pm.sps
    lead = int(round(link.LEAD_SILENCE_S * link.fs))
    a = lead + ota.preamble_symbols * sps
    y = y.copy()
    y[a - 2 * sps:a + (ota.turbo.cfg.preamble_len + 2) * sps] = 0.0
    bb, acq = ota._detect(y)
    step = 2.0 * ota._cfo_capture_hz()
    cfo, _resolved = ota._resolve_cfo_wrap(bb, acq, link._meta)
    assert ota.cfg.cfo_wrap_ref == "known"
    assert round((cfo - acq.cfo_hz) / step) == branch
    assert abs(cfo - dial) < 10.0


# --- noise variance derived from the measured SNR (P2 2.10 b) ------------------


def _spy_noise_var(link):
    """Record ``(y, noise_var)`` for each frame's demodulate call."""
    seen: list = []
    inner = link.ota.turbo.demodulate

    def spy(y, meta, noise_var=None, **kw):
        seen.append((np.asarray(y).copy(), noise_var))
        return inner(y, meta, noise_var=noise_var, **kw)

    link.ota.turbo.demodulate = spy
    return seen


def test_receive_burst_derives_noise_var_from_the_measured_snr():
    """The equalizer must be handed the SNR the receiver already measured.

    ``receive_burst`` measures the working SNR off the keying gap and then passed the
    turbo link no noise variance at all, so it fell back to ``mean|y|² × 0.1`` — a
    hardwired 10 dB symbol-rate SNR that is right only where the path happens to sit
    there (measured −6.9 dB out at SNR@4k 0 dB and +14.2 dB out at 24 dB, rung 0). Here
    the derived value must (a) reach ``demodulate`` on every frame, (b) invert back to
    the reported SNR exactly — it is an algebraic conversion, ``snr4k + 10log10(4000/
    2400)`` — and (c) sit far from the fallback at an operating point where the fallback
    is wrong. FER is unchanged at today's rungs (the r1/2 LDPC absorbs the scale error);
    the reason to fix it is the high-rate QC-LDPC rungs, which will not.
    """
    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise, tx_power

    link = RungLink(0)
    rng = np.random.default_rng(7)
    msgs = [rng.integers(0, 2, link.code.k).astype(np.uint8) for _ in range(2)]
    audio = link.transmit_burst(msgs)
    true_snr = 16.0
    y, _ = add_snr4k_noise(audio, tx_power(audio), true_snr, link.fs,
                           np.random.default_rng(8), band="real")
    seen = _spy_noise_var(link)
    rx, info = link.receive_burst(y, 2)

    assert len(seen) == 2
    assert np.isfinite(info.snr4k_db)
    assert info.snr4k_db == pytest.approx(true_snr, abs=1.0)   # the gap estimate itself
    baud = link.ota.pm.audio_fs / link.ota.pm.sps              # 2400
    for (y, nv), r in zip(seen, rx):
        assert r.bits is not None
        assert nv is not None and np.isfinite(nv) and nv > 0.0     # (a) it reached the frame
        mean_p = float(np.mean(np.abs(y) ** 2))                    # S + N in the symbol band
        # (b) N = (S+N)/(1 + snr_sym), snr_sym = snr4k + 10log10(4000/2400) = +2.22 dB
        snr_sym = 10.0 ** ((info.snr4k_db + 10.0 * np.log10(4000.0 / baud)) / 10.0)
        assert nv == pytest.approx(mean_p / (1.0 + snr_sym), rel=1e-9)
        # ...and the SNR the equalizer therefore sees is the one on the channel
        implied4k = 10.0 * np.log10(mean_p / nv - 1.0) - 10.0 * np.log10(4000.0 / baud)
        assert implied4k == pytest.approx(true_snr, abs=1.5)
        # (c) far from the fallback: 0.1·mean|y|² is a fixed 10 dB symbol SNR, this is ~18
        assert nv < 0.1 * mean_p / 3.0


def test_receive_burst_falls_back_when_the_snr_is_nan():
    """No keying gap, no derivation — the old fallback must run unchanged.

    ``_estimate_snr`` returns NaN when the recording carries too little leading silence
    to measure a noise floor (and ``-inf`` when the burst power does not exceed it);
    ``np.isfinite`` covers both. The frame must then be demodulated with ``noise_var=
    None`` exactly as before, so a caller that hands the receiver an unbracketed capture
    degrades to the status quo rather than to a NaN LLR scale.
    """
    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise, tx_power

    link = RungLink(0)
    rng = np.random.default_rng(9)
    msgs = [rng.integers(0, 2, link.code.k).astype(np.uint8) for _ in range(2)]
    # ota.transmit_burst, NOT RungLink.transmit_burst: no LEAD_SILENCE_S bracket.
    audio, meta = link.ota.transmit_burst(msgs)
    y, _ = add_snr4k_noise(audio, tx_power(audio), 16.0, link.fs,
                           np.random.default_rng(10), band="real")
    seen = _spy_noise_var(link)
    _rx, info = link.ota.receive_burst(y, meta, 2)

    assert not np.isfinite(info.snr4k_db)              # no gap to measure
    assert [nv for _y, nv in seen] == [None, None]     # the callee's fallback, untouched


# --------------------------------------------------------------------------- #
# The residual-CFO stage's two synchronisation defects (`_refine_cfo`).
#
# Neither can bite a 0.7-1.7 s coherent rung frame, and both are fatal to the long
# frames the -10...0 dB spread family needs, which is why they survived: every
# `OTALinkConfig` grid constant encodes a frame length.
# --------------------------------------------------------------------------- #
SPREAD_CFG = TurboLinkConfig(symbol_rate=2000.0, spread_factor=8, n_taps=6, half_window=10,
                             pilot_len=20, data_block=768, preamble_len=120, n_turbo=8,
                             eq_block=64, dd_window=512)


@pytest.fixture(scope="module")
def spread_link():
    """A LONG-frame link (R=8 at 2000 chips/s, T = 8.06 s) with SPARSE pilot clusters.

    Both the length and the sparsity matter. The periodogram `_refine_cfo` maximizes has
    a ``1/T`` main lobe, and clusters spaced ``data_block`` apart add grating lobes, so a
    grid that is 8x oversampled for a rung-8 frame lands on the wrong lobe here. This is
    `scripts/run_midladder_rungs.py`'s geometry, transcribed.
    """
    code = LDPCCode.from_802_11n("1/2")
    turbo = TurboLink(code, Interleaver(code.n, seed=1),
                      BPDecoder(code.H, max_iter=25, alpha=0.8), SPREAD_CFG)
    pm = PassbandModem(symbol_rate=2000.0, audio_fs=48000.0, carrier_hz=1500.0, rolloff=0.35)
    return turbo, pm, OTALinkConfig(ls=16, m=64, lead_silence_s=0.3), code


def _mf_at(ota, audio, cfo_hz):
    """Matched filter derotated by the COARSE estimate only -- `_refine_cfo`'s input."""
    t = np.arange(audio.size)
    bb = (audio * 2.0 * np.exp(-2j * np.pi * ota.pm.carrier_hz * t / ota.pm.audio_fs)
          * np.exp(-1j * 2 * np.pi * cfo_hz * t / ota.pm.audio_fs))
    return np.convolve(bb, ota.pm.rrc)


def _residual_corrections(spread_link, arms, fixture, snr4k_db, n_frames):
    """|fine-stage correction| per frame, for several receiver configs on ONE set of frames.

    The frames are acquired once, by the first arm, and every arm refines from the same
    coarse estimate -- so the arms differ only in their search, never in their input.
    """
    turbo, pm, _base, code = spread_link
    otas = {name: OTALink(turbo, pm, cfg) for name, cfg in arms.items()}
    ref = next(iter(otas.values()))
    out = {name: [] for name in arms}
    rng = np.random.default_rng(3)
    for i in range(n_frames):
        msg = rng.integers(0, 2, code.k)
        clean, meta = ref.transmit(msg)
        keyed = np.concatenate([np.zeros(int(0.3 * pm.audio_fs)), clean])
        rx = make_profile(fixture, fs=pm.audio_fs, snr4k_db=snr4k_db,
                          seed=100 + i, single_shot=True)(keyed)
        bb, acq = ref._detect(rx)
        _, info = ref._complete_acquire(bb, acq, None)
        for name, ota in otas.items():
            _, cfo = ota._refine_cfo(rx, _mf_at(ota, rx, info.cfo_hz), meta, info)
            out[name].append(abs(cfo - info.cfo_hz))
    return {k: np.array(v) for k, v in out.items()}


def test_cfo_search_grid_is_sized_to_the_frame_not_to_a_constant():
    """>=4 points per ``1/T`` main lobe, and never coarser than the shipped constants.

    The periodogram's resolution is set by the baseline the known symbols span, so a
    fixed point count is a fixed frame length in disguise: 241 points over +-12 Hz is
    0.1 Hz, which is 8x oversampled at rung 3's T = 1.21 s (lobe 0.83 Hz) and coarser
    than the lobe itself at T = 8.06 s (lobe 0.124 Hz).
    """
    span, over = 12.0, 4.0
    # Short frame: the shipped floor already satisfies the rule, so the grid is untouched.
    assert _cfo_grid_points(span, 1.21, over, 241) == 241
    assert _cfo_grid_points(0.6, 1.21, over, 121) == 121
    for baseline in (1.0, 2.0, 4.0, 8.056, 16.0, 64.0):
        for floor, sp in ((241, span), (121, 0.6)):
            pts = _cfo_grid_points(sp, baseline, over, floor)
            assert pts % 2 == 1                      # centre on the grid: a zero residual
            assert pts >= floor                      # never coarser than what shipped
            step = 2.0 * sp / (pts - 1)
            assert step <= 1.0 / (over * baseline) + 1e-12   # >= `over` points per lobe
    # Disabling the rule (oversample 0) returns exactly the historical constants.
    assert _cfo_grid_points(span, 64.0, 0.0, 241) == 241


def test_cfo_estimator_baseline_is_bounded_by_the_coherence_time():
    """Segments span at most the bound, and a short frame stays ONE coherent segment."""
    rate = 2000.0
    short = np.arange(0.0, 0.5 * rate, 7.0)          # 0.5 s of known symbols
    assert len(_cfo_segments(short, 0.75, rate)) == 1
    assert len(_cfo_segments(short, None, rate)) == 1
    long_ = np.arange(0.0, 8.0 * rate, 7.0)          # 8 s
    segs = _cfo_segments(long_, 0.75, rate)
    assert len(segs) >= 8.0 / 0.75 - 1
    assert sum(s.size for s in segs) == long_.size   # a partition, nothing dropped
    assert np.array_equal(np.concatenate(segs), np.arange(long_.size))
    for s in segs:
        assert (long_[s][-1] - long_[s][0]) <= 0.75 * rate + 1e-9
    assert len(_cfo_segments(long_, None, rate)) == 1  # None = the historical whole frame


def test_long_frame_cfo_search_finds_what_the_fixed_grid_misses(spread_link):
    """Defect 1: the shipped 241-point grid mis-reads an 8 s frame's residual CFO.

    The residual itself is ~0.09 Hz here (both sized-grid arms agree on it), and the
    tolerance for a T = 8.06 s frame is a cliff at ~1.0-1.5 Hz (about ten cycles across
    the frame, which the decision-directed estimator absorbs as channel rotation --
    `scripts/run_midladder_rungs.py`). The under-sampled grid's own answer is over that
    cliff, so the receiver derotates a good frame into a broken one -- the signature
    being a decode that does not improve with SNR (measured through the full chain at
    R=8 on AWGN: 14/48 at -6 dB@4k with the shipped grid, 40/48 with it sized).
    """
    _turbo, _pm, base, _code = spread_link
    got = _residual_corrections(
        spread_link,
        {"sized": base, "shipped": replace(base, cfo_grid_oversample=0.0,
                                           fine_cfo_baseline_s=None)},
        "awgn4k", 0.0, 6)
    assert np.median(got["sized"]) < 0.3            # the true residual, resolved
    assert got["sized"].max() < 1.0                 # every frame inside the tolerance
    assert np.median(got["shipped"]) > 1.0          # over the cliff on most frames
    assert got["shipped"].max() > 2.0


def test_residual_cfo_stage_does_not_fit_the_fade(spread_link):
    """Defect 2: an unbounded baseline reads the channel's phase wander as a CFO.

    Over 8 s of a 0.5 Hz path the known symbols' phases carry the fade, so the
    whole-frame periodogram's maximum is displaced by it and the frame is derotated by a
    number that was never a carrier offset (measured through the full chain at R=8,
    ccir_moderate, +20 dB@4k: 25/48 with the whole-frame baseline against 43/48 with the
    stage disabled entirely). Bounding the baseline by the coherence time restores it:
    45/48 at that point, at or above the stage-off control at every SNR measured.
    """
    _turbo, _pm, base, _code = spread_link
    got = _residual_corrections(
        spread_link,
        {"bounded": base, "whole": replace(base, fine_cfo_baseline_s=None)},
        "ccir_moderate", 20.0, 6)
    assert got["bounded"].max() < 1.0               # never leaves the tolerance
    assert got["whole"].max() > 1.5                 # the fade, read as a carrier offset
    # Re-pinned 2026-09-28 from `median(whole) > 2 * median(bounded)`: that six-frame median
    # ratio (0.310 vs 0.115) rested on ONE frame the legacy coarse detector mis-acquired
    # (seed 101: metric 0.29, coarse CFO -0.55 Hz, from the legacy median bar on a window
    # that is 96% signal), which fed both arms a bad estimate and inflated the whole-frame
    # arm's fitted "CFO". On the peak-relative gate that frame acquires cleanly (metric 0.97)
    # and the medians read 0.217 vs 0.115; the other five frames are identical under both
    # gates (`acq_gate_validation_2026-09-28.md`). The claim that survives is the worst case:
    # the unbounded baseline fits the fade by several times what the bounded one ever moves.
    assert got["whole"].max() > 5.0 * got["bounded"].max()


def test_short_frame_keeps_the_historical_search(link):
    """A coherent rung's frame is short enough that neither fix changes its grid.

    Rungs 0-3 run 0.7-1.7 s frames, under the ~2.5 s (coarse) and ~25 s (fine) crossovers
    where the shipped constants stop meeting the >=4-points-per-lobe rule, so the search
    they run is the historical one point for point.
    """
    ota, code = link
    _stream, meta = ota.transmit(np.zeros(code.k, dtype=int))
    baseline_s = int(meta["n"]) / ota.pm.symbol_rate
    assert baseline_s < 2.5
    cfg = ota.cfg
    assert _cfo_grid_points(cfg.fine_cfo_coarse_range_hz, baseline_s,
                            cfg.cfo_grid_oversample,
                            cfg.fine_cfo_coarse_points) == cfg.fine_cfo_coarse_points
    assert _cfo_grid_points(cfg.fine_cfo_range_hz, baseline_s, cfg.cfo_grid_oversample,
                            cfg.fine_cfo_points) == cfg.fine_cfo_points


def test_cfo_segments_never_leave_a_lone_known_symbol_alone():
    """A one-symbol segment has no phase ramp; a flat metric would argmax at -span Hz.

    Sparse geometry: known symbols farther apart than the bound, so equal-width binning
    would give every segment one member. The guard merges them, and the result stays a
    partition in order.
    """
    rate = 2000.0
    sparse = np.arange(0.0, 20.0 * rate, 1.0 * rate)   # one known symbol per second
    segs = _cfo_segments(sparse, 0.75, rate)
    assert all(s.size >= 2 for s in segs)
    assert np.array_equal(np.concatenate(segs), np.arange(sparse.size))
    # One trailing straggler after a full cluster must not be left on its own either.
    ragged = np.concatenate([np.arange(0.0, 0.7 * rate, 7.0), [3.0 * rate]])
    segs = _cfo_segments(ragged, 0.75, rate)
    assert all(s.size >= 2 for s in segs)
    assert np.array_equal(np.concatenate(segs), np.arange(ragged.size))


@pytest.mark.parametrize("points,K", [(1, 5), (2, 40), (61, 300), (201, 300), (1001, 17)])
def test_the_factored_grid_periodogram_equals_the_direct_one(points, K):
    """The residual-CFO search's periodogram by two exponential tables and a matrix product (2026-11-06) equals
    the points × K exponentials it replaced, and picks the same grid point."""
    from modem.otalink import _grid_periodogram
    rng = np.random.default_rng(points * 1000 + K)
    ks = np.sort(rng.choice(5000, K, replace=False)).astype(float)
    ps = rng.standard_normal(K) + 1j * rng.standard_normal(K)
    grid = rng.uniform(-3.0, 3.0) + np.linspace(-2.0, 2.0, points)
    ref = np.abs(np.exp(-2j * np.pi * np.outer(grid, ks) / 2000.0) @ ps) ** 2
    got = _grid_periodogram(grid, ks, ps, 2000.0)
    assert got.shape == ref.shape
    assert np.max(np.abs(got - ref)) <= 1e-12 * np.max(ref)
    assert int(np.argmax(got)) == int(np.argmax(ref))


def test_a_repeated_burst_receive_reuses_the_acquisition_and_decides_the_same(link):
    """`AdaptiveLink.receive`'s lead-list sweep re-decodes the same audio with alternate equaliser leads, which only the
    turbo demodulator reads; its acquisition is remembered (stack-sim 2026-11-11: a 190 s window 5.1-5.5 s of CPU
    uncached, 4.0 s cached). The second receive of one buffer is a cache hit and returns the same decision and info;
    a different buffer is not."""
    import dataclasses
    ota, code = link
    rng = np.random.default_rng(7)
    msgs = [rng.integers(0, 2, code.k) for _ in range(2)]
    audio, meta = ota.transmit_burst(msgs)
    audio = _add_awgn_at_snr4k(np.concatenate([np.zeros(2000), audio, np.zeros(2000)]), audio, 6.0,
                               ota.pm.audio_fs, rng)
    hits0 = getattr(ota, "acq_memo_hits", 0)
    first, info1 = ota.receive_burst(audio, meta, 2)
    second, info2 = ota.receive_burst(audio, meta, 2)
    assert getattr(ota, "acq_memo_hits", 0) == hits0 + 1
    assert [np.array_equal(a.message_bits, b.message_bits) for a, b in zip(first, second)] == [True, True]
    assert np.array_equal([info1.frame_start, info1.cfo_hz, info1.snr4k_db],
                          [info2.frame_start, info2.cfo_hz, info2.snr4k_db], equal_nan=True)
    other = audio.copy()
    other[:50] += 1e-3
    ota.receive_burst(other, meta, 2)
    assert getattr(ota, "acq_memo_hits", 0) == hits0 + 1
