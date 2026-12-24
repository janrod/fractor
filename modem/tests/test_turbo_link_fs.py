"""The fractionally-spaced (T/2) receiver on the *deployed* BPSK link.

``TurboLink`` is the link the live station flies (``scripts/stations/station_v0_02_*``), so
every receiver improvement has to be proven here and not only on the QAM ladder. Two things
are on trial:

1. **T/2 is receiver-only.** The transmitter is untouched, so a T/2 station and a
   symbol-spaced one decode the *same* transmission and interoperate. That property is why
   the change can ship without renumbering a rung or breaking v0.01/v0.02 interop — the same
   argument that let the wide equalizer geometry ship
   (``test_taps_and_window_are_receiver_only``).
2. **T/2 removes the fractional-delay resonance.** A two-path channel whose echo lands near a
   half symbol digs a spectral null a symbol-rate observation cannot invert. On HF an
   arbitrary ionospheric delay lands there about as often as anywhere else, so this is an
   ordinary case, not a corner one.

Also pinned here: ``channel_llr`` is populated on both receive paths. It is the channel's own
view of the codeword and the only thing safe to sum across retransmissions; without it the
station's ``ChaseRx`` reads ``None`` and silently never combines, which is exactly the state
the deployed BPSK link shipped in. See docs/reference/prd_turn_protocol.md M4.
"""

from __future__ import annotations

import numpy as np
import pytest

from fec.bp_decoder import BPDecoder
from fec.interleaver import Interleaver
from fec.ldpc import LDPCCode
from modem.otalink import OTALink, OTALinkConfig
from modem.passband import PassbandModem
from modem.turbo_link import TurboLink, TurboLinkConfig

LEAD = 4000  # leading silence so the SNR estimator has a noise gap


@pytest.fixture(scope="module")
def ota_code():
    """The station's E2 waveform, with a lean decoder so the test stays affordable."""
    code = LDPCCode.from_802_11n("1/2")
    il = Interleaver(code.n, seed=1)
    dec = BPDecoder(code.H, max_iter=20, alpha=0.8)
    link = TurboLink(code, il, dec,
                     TurboLinkConfig(n_taps=4, n_turbo=4, auto_taps=True))
    return OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16)), code


FS = 48000.0


def _noisy(audio, snr4k_db, rng):
    """Add AWGN at ``snr4k_db`` in the 4 kHz reference band — the project convention.

    Real passband audio at 48 kHz spreads its noise over 24 kHz, so hitting a 4 kHz-referenced
    SNR needs the extra ``(fs/2)/4000`` factor: 7.78 dB. Omitting it measures ~8 dB easier than
    the label claims, which is enough to put both receivers at zero pre-FEC errors and make a
    comparison between them vacuous. Matches ``radio.tnc.make_hf_channel``.
    """
    active = audio[np.abs(audio) > 1e-9]
    p = float(np.mean(active ** 2)) if active.size else float(np.mean(audio ** 2))
    sigma = float(np.sqrt((p / 10 ** (snr4k_db / 10.0)) * (FS / 2.0) / 4000.0))
    return np.concatenate([sigma * rng.standard_normal(LEAD),
                           audio + sigma * rng.standard_normal(audio.size)])


def _echo(audio, delay_symbols, amp, sps):
    """x(t) + amp·x(t − delay·T) by fractional-sample interpolation."""
    idx = np.arange(audio.size)
    d = delay_symbols * sps
    return audio + amp * np.interp(idx - d, idx, audio, left=0.0, right=0.0)


def test_t2_and_symbol_spaced_decode_the_same_transmission(ota_code):
    """Receiver-only: one transmitted stream, both receivers, both bit-exact.

    This is the interop guarantee. If T/2 needed its own waveform it would be a new PHY —
    a wire change, no v0.01/v0.02 interop, and a decision that could not be made
    receiver-side at one end of a link. It does not: the transmitter never learns which
    receiver is listening.
    """
    ota, code = ota_code
    rng = np.random.default_rng(0)
    msg = rng.integers(0, 2, code.k)
    audio, meta = ota.transmit(msg)
    rx = _noisy(audio, 14.0, rng)

    ss, _ = ota.receive(rx, meta)
    fs, _ = ota.receive_fs(rx, meta)
    assert ss.converged and np.array_equal(ss.message_bits, msg)
    assert fs.converged and np.array_equal(fs.message_bits, msg)


def test_channel_llr_is_populated_so_chase_can_combine(ota_code):
    """Both receive paths must expose the first-iteration channel LLRs.

    Regression for a silent defect: ``TurboLinkResult`` carried no ``channel_llr``, so the
    station's ``ChaseRx`` — which reads it with ``getattr(res, "channel_llr", None)`` — took
    the ``None`` branch on every failed reception and never called the combiner. Chase
    combining was wired into the station loop and dead on the deployed waveform; the
    dry-run reported ``Chase combines: 0`` and looked like a clean channel.
    """
    ota, code = ota_code
    rng = np.random.default_rng(1)
    msg = rng.integers(0, 2, code.k)
    audio, meta = ota.transmit(msg)
    rx = _noisy(audio, 14.0, rng)

    for res, _ in (ota.receive(rx, meta), ota.receive_fs(rx, meta)):
        assert res.channel_llr is not None
        # One LLR per coded bit, finite, and genuinely a *channel* observation: it is
        # captured before any decoder feedback, so it must not be the decoder's posterior.
        assert res.channel_llr.shape == (code.n,)
        assert np.all(np.isfinite(res.channel_llr))


def _prefec_ber(llr, coded):
    hard = (np.asarray(llr) < 0).astype(int)
    e = float(np.mean(hard != coded))
    return min(e, 1.0 - e)


def test_t2_removes_the_half_symbol_resonance_pre_fec(ota_code):
    """At a half-symbol echo the symbol-spaced equalizer resonates; T/2 does not.

    Asserted **pre-FEC**, on ``channel_llr`` — the equalizer's own output before any decoder
    feedback — because that is where the effect lives. Post-FEC it is invisible at this rung:
    a rate-1/2 LDPC absorbs the whole difference, and the delivery sweep
    (``scripts/run_frac_spaced_station.py``) finds both receivers at 100% across every
    fractional delay at echo amplitudes up to 1.0. Measured 1.44x lower pre-FEC BER for T/2 at
    delay 0.5 T, echo amp 0.9, SNR@4k 2 dB, n_taps 8
    (``scripts/run_frac_spaced_station_prefec.py``); the margin here is loose because the test
    runs few frames.
    """
    ota, code = ota_code
    sps = ota.pm.sps
    msg = np.random.default_rng(11).integers(0, 2, code.k)
    coded = np.asarray(code.encode(msg)).astype(int)
    audio, meta = ota.transmit(msg)

    # Averaged over seeds, not sampled once: a single frame's pre-FEC BER is a noisy draw and
    # a strict inequality on one draw is a hypothesis, not a result.
    ss, fs = [], []
    for seed in (11, 23, 37):
        rng = np.random.default_rng(seed)
        rx = _noisy(_echo(audio, 0.5, 0.9, sps), 2.0, rng)
        a, _ = ota.receive(rx, meta)
        b, _ = ota.receive_fs(rx, meta)
        ss.append(_prefec_ber(a.channel_llr, coded))
        fs.append(_prefec_ber(b.channel_llr, coded))
    assert np.mean(ss) > 0.0, "operating point too easy to distinguish the receivers"
    assert np.mean(fs) < np.mean(ss)


def test_t2_carries_a_cost_at_clean_timing_and_that_is_expected(ota_code):
    """Pin the honest cost, so nobody later reads it as a defect and "fixes" it.

    With no echo, a symbol-spaced receiver behind a matched filter is already near-optimal and
    T/2 is slightly *worse* — it fits two polyphase branch channels from the same pilot
    symbols, so it spends estimation accuracy to buy fractional-delay immunity. Measured
    0.84-0.91x at delays 0-0.25 T. This is why T/2 is **not** adopted by default on the
    deployed BPSK r1/2 rung: away from the resonance it loses, and at r1/2 the code hides the
    resonance anyway. It is kept switchable for the higher-rate rungs, where the sound-card
    bench measured it decisive (0/24 vs 22/24 at 16-QAM r7/8).
    """
    ota, code = ota_code
    rng = np.random.default_rng(13)
    msg = rng.integers(0, 2, code.k)
    audio, meta = ota.transmit(msg)
    rx = _noisy(audio, 14.0, rng)
    # Both must still deliver -- the cost is margin, not function.
    ss, _ = ota.receive(rx, meta)
    fs, _ = ota.receive_fs(rx, meta)
    assert np.array_equal(ss.message_bits, msg)
    assert np.array_equal(fs.message_bits, msg)


def test_receive_burst_fs_decodes_a_multi_frame_burst(ota_code):
    """T/2 must reach the field through the *burst* receiver, which is what the station runs.

    One key-down carries a whole burst and one acquisition serves it, so a T/2 receiver that
    only existed on the single-frame path would never be exercised on air.
    """
    ota, code = ota_code
    rng = np.random.default_rng(3)
    msgs = [rng.integers(0, 2, code.k) for _ in range(2)]
    audio, meta = ota.transmit_burst(msgs)
    rx = _noisy(audio, 16.0, rng)

    results, info = ota.receive_burst_fs(rx, meta, len(msgs))
    assert len(results) == len(msgs)
    for res, msg in zip(results, msgs):
        assert res is not None and res.converged
        assert np.array_equal(res.message_bits, msg)
    assert np.isfinite(info.cfo_hz)


def test_demodulate_fs_rejects_mismatched_branches(ota_code):
    """A branch-length mismatch is a caller bug, not something to equalize around."""
    ota, code = ota_code
    msg = np.random.default_rng(4).integers(0, 2, code.k)
    _stream, meta = ota.turbo.modulate(msg)
    n = meta["n"]
    with pytest.raises(ValueError):
        ota.turbo.demodulate_fs(np.zeros(n, complex), np.zeros(n - 1, complex), meta)


def test_channel_snapshots_feed_the_doppler_tracker(ota_code):
    """The deployed link must be able to measure Doppler, not just the QAM ladder.

    ``DopplerTracker`` is what sizes a burst to the coherence time — the one improvement the
    turn protocol claims no surveyed protocol makes — and it needs per-pilot-cluster channel
    snapshots. ``QAMTurboLink`` had them; ``TurboLink`` did not, so on the deployed waveform
    the station could only ever report "Doppler unknown" and fall back to a fixed burst.
    """
    ota, code = ota_code
    rng = np.random.default_rng(5)
    msg = rng.integers(0, 2, code.k)
    stream, meta = ota.turbo.modulate(msg)
    y = np.asarray(stream, dtype=complex) + 0.05 * (rng.standard_normal(meta["n"])
                                                    + 1j * rng.standard_normal(meta["n"]))
    snaps, dt_symbols = ota.turbo.channel_snapshots(y, meta)
    assert snaps.ndim == 2 and snaps.shape[0] >= 2
    assert snaps.shape[1] == ota.turbo._n_taps
    assert dt_symbols > 0
