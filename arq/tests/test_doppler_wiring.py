"""Live Doppler measurement wired end-to-end: OTALink → AdaptiveLink → last_doppler_hz.

The field station used to trust an operator-declared ``--doppler``; the rate controller gates the
good-channel rungs on it, so a wrong declaration silently caps (or wrongly opens) the ladder. The
receiver already produces the raw material — per-pilot-cluster channel taps
(:meth:`modem.turbo_qam.QAMTurboLink.channel_snapshots`) — so these tests prove the plumbing that
turns them into a live estimate:

  1. a coherent decode surfaces per-frame ``channel_snaps`` on the OTALink info;
  2. :class:`arq.link.AdaptiveLink` feeds them to a rolling :class:`modem.doppler.DopplerTracker`
     and exposes a measured ``last_doppler_hz`` once it has converged;
  3. it stays ``None`` until then (so the station's declared fallback holds), and never NaN.

Own-acquisition throughout; the links are the consolidated build paths (never a hand-wired PHY).
"""

from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from arq.frame import Frame, FrameType  # noqa: E402
from arq.link import AdaptiveLink  # noqa: E402
from arq.phy import RungLink  # noqa: E402
from channel_sim.profiles import make_profile  # noqa: E402
from radio.tnc import make_hf_channel  # noqa: E402


def _frame_bits(k: int, seq: int) -> np.ndarray:
    """A valid k-bit DATA frame (real CRC) so AdaptiveLink._to_frame accepts the decode — random
    bits decode bit-exact but fail the frame parse, so they never trigger the Doppler feed."""
    return Frame(type=FrameType.DATA, seq=seq, session_id=1, end_of_turn=True,
                 payload=bytes([seq & 0xFF]) * 8).to_bits(k)


def test_otalink_surfaces_channel_snapshots_on_a_coherent_decode():
    """A decoded coherent burst carries per-frame (snaps, dt_s) for the Doppler feed."""
    link = RungLink(3)                                  # BPSK anchor — the deployable coherent rung
    fs = link.fs
    rng = np.random.default_rng(0)
    msgs = [rng.integers(0, 2, link.k) for _ in range(4)]
    ch = make_hf_channel(fs, cfo_hz=5.0, snr4k_db=25.0, seed=1)
    _results, info = link.receive_burst(ch(link.transmit_burst(msgs)), 4)
    snaps = getattr(info, "channel_snaps", None)
    assert snaps, "receive_burst surfaced no channel_snaps for a coherent decode"
    s0, dt0 = snaps[0]
    assert s0.ndim == 2 and s0.shape[0] >= 2 and dt0 > 0.0
    assert np.all(np.isfinite(dt0))


def test_robust_rung_surfaces_no_snapshots():
    """A robust rung has no channel_snapshots — the feed must be empty, not an error."""
    link = RungLink(4)
    fs = link.fs
    rng = np.random.default_rng(0)
    ch = make_hf_channel(fs, cfo_hz=0.0, snr4k_db=25.0, seed=1)
    _results, info = link.receive_burst(ch(link.transmit_burst([rng.integers(0, 2, link.k)])), 1)
    assert not getattr(info, "channel_snaps", [])       # empty list, no crash


def test_adaptivelink_measures_doppler_and_starts_unknown():
    """last_doppler_hz is None before any decode, then converges to a finite value on a known
    Doppler channel — the station's declared fallback holds until the measurement is real."""
    link = AdaptiveLink(adaptive=False)                 # pin to the anchor for a controlled path
    r8 = link.link(link.anchor)
    fs = r8.fs
    assert link.last_doppler_hz is None                 # nothing measured yet → declared fallback

    decoded_any = False
    for b in range(4):                                  # 4 × 16-frame bursts ≫ the 300-snapshot warm-up
        msgs = [_frame_bits(r8.k, i) for i in range(16)]
        ch = make_profile("ccir_moderate", fs=fs, snr4k_db=25.0, seed=b)   # 1 ms / 0.5 Hz Doppler
        heard, _snr, _used = link.receive(ch(r8.transmit_burst(msgs)), 16)
        decoded_any = decoded_any or any(h is not None for h in heard)

    assert decoded_any, "no frames decoded — the harness did not exercise the feed"
    d = link.last_doppler_hz
    assert d is not None, "the Doppler tracker never converged over 64 frames"
    assert np.isfinite(d) and d > 0.0, f"measured Doppler {d} is not a finite positive rate"
    # Loose sanity: the profile's true 2σ spread is ~0.5 Hz; the tracker's own accuracy is tested
    # in modem/tests. Here we only assert the wired estimate is a sane fading rate — a bad dt_s
    # (baud vs audio_fs mix-up) would read ~20× off, which this bound catches.
    assert d < 5.0, f"measured Doppler {d:.2f} Hz is implausibly high for a ~0.5 Hz channel"


# --- The T/2 receiver, the station's default since 2026-09-13 (fix/t2-doppler-feed, 2026-11-14) -------------------


def test_t2_receiver_feeds_the_same_snapshots_as_the_symbol_spaced_one():
    """`receive_burst_fs` fed no snapshots, so the station's DopplerTracker never filled and rungs 0/1/11/15 were
    reachable only through a declared `--doppler` (stack-sim, every run: 7049 receive events, none with a measured
    Doppler). The T/2 path fits its on-time phase, the same samples the symbol-spaced path fits."""
    rng = np.random.default_rng(0)
    ss, t2 = RungLink(3), RungLink(3, frac_spaced=True)
    msgs = [rng.integers(0, 2, ss.k) for _ in range(4)]
    audio = make_hf_channel(ss.fs, cfo_hz=5.0, snr4k_db=25.0, seed=1)(ss.transmit_burst(msgs))
    _r, info_ss = ss.receive_burst(audio, 4)
    _r, info_t2 = t2.receive_burst(audio, 4)
    assert len(info_t2.channel_snaps) == len(info_ss.channel_snaps) == 4
    for (a, da), (b, db) in zip(info_ss.channel_snaps, info_t2.channel_snaps):
        assert da == db and a.shape == b.shape
        assert np.allclose(a, b, atol=1e-6 * float(np.max(np.abs(a))))


def test_t2_receiver_feeds_only_decoded_slots():
    """The decode gate holds on the T/2 path too: a burst cut after 3 of 6 frames feeds 3 slots, not the noise."""
    from channel_sim.awgn import add_snr4k_noise, tx_power
    link = RungLink(0, frac_spaced=True)
    rng = np.random.default_rng(4)
    audio = link.transmit_burst([rng.integers(0, 2, link.k).astype(np.uint8) for _ in range(6)])
    p = tx_power(audio)
    cut = audio.copy()
    cut[int(len(audio) - 3 * link._meta["n"] * link.ota.pm.sps):] = 0.0
    y, _ = add_snr4k_noise(cut, p, 20.0, link.fs, np.random.default_rng(9), band="real")
    _r, info = RungLink(0, frac_spaced=True).receive_burst(y, 6)
    assert len(info.channel_snaps) == 3


def test_a_t2_adaptivelink_measures_doppler():
    """End to end on the station's receiver: a T/2 AdaptiveLink converges to a finite fading rate on `moderate`."""
    link = AdaptiveLink(adaptive=False, frac_spaced=True)
    r = link.link(link.anchor)
    assert link.last_doppler_hz is None
    for b in range(4):
        msgs = [_frame_bits(r.k, i) for i in range(16)]
        ch = make_profile("ccir_moderate", fs=r.fs, snr4k_db=25.0, seed=b)
        link.receive(ch(r.transmit_burst(msgs)), 16)
    d = link.last_doppler_hz
    assert d is not None and np.isfinite(d) and 0.0 < d < 5.0


COHERENT_RUNGS = (0, 2, 3, 10, 11, 12, 13, 15)


def _clean_two_frame_burst(rung: int):
    link = RungLink(rung)
    rng = np.random.default_rng(rung)
    msgs = [rng.integers(0, 2, link.k) for _ in range(2)]
    one = link.transmit_burst(msgs[:1]).size
    audio = link.transmit_burst(msgs)
    ch = make_hf_channel(link.fs, cfo_hz=0.0, snr4k_db=40.0, seed=rung)
    _results, info = link.receive_burst(ch(audio), 2)
    return link, (audio.size - one) / link.fs, info


def test_the_doppler_feed_spaces_snapshots_at_the_frame_period():
    """The Doppler tracker stacks a burst's frames and lags them as if every snapshot were ``dt_s`` apart, across
    frame joins too, so ``dt_s`` must be the frame's duration over its snapshots: frames sit back to back in a burst.
    The mean gap between pilot clusters is not that where the clusters are irregular (rung 0's 7 clusters: gaps 18-138
    symbols, read 8% low; B1 5.8% low on the chain; `b1_stepA_doppler_spacing_2026-12-11.md`)."""
    for rung in COHERENT_RUNGS:
        _link, frame_s, info = _clean_two_frame_burst(rung)
        snaps = getattr(info, "channel_snaps", None)
        assert snaps, f"rung {rung}: no snapshots on a clean burst"
        for s, dt_s in snaps:
            assert s.shape[0] * dt_s == pytest.approx(frame_s, rel=1e-9), f"rung {rung}"


def test_rung_0_reads_an_ideal_doppler_without_the_spacing_bias():
    """Numerical: ideal Rayleigh taps with a Gaussian Doppler spectrum (2σ = 0.5 Hz) sampled at rung 0's true pilot
    cluster times, frames back to back in ~13 s bursts (the span the tracker's calibration rows cover; shorter bursts
    extrapolate below its 4.41 s row), read by the shipped tracker at the feed's spacing: the median of 40 seeds is
    within 4% of the truth (1.006 of it). At the mean cluster gap it read 0.925 of it (`sim`, 2026-12-11)."""
    from channel_sim.watterson import gaussian_doppler_process
    from modem.doppler import DopplerTracker
    link, frame_s, info = _clean_two_frame_burst(0)
    s, dt_s = info.channel_snaps[0]
    k = s.shape[0]
    meta = link._meta
    idx = np.where(meta["known"])[0]
    runs = np.split(idx, np.where(np.diff(idx) != 1)[0] + 1)
    turbo = link.ota.turbo
    centres = np.array([r.mean() for r in runs if len(r) >= turbo._min_run_for(turbo.cfg.n_taps)])
    n_sym = meta["known"].size
    assert centres.size == k
    baud = n_sym / frame_s
    reads = []
    for seed in range(40):
        rng = np.random.default_rng(7000 + seed)
        fpb, bursts, gap = max(1, round(13.0 / frame_s)), 6, int(2.0 * baud)
        n = bursts * (n_sym * fpb + gap) + n_sym
        taps = np.stack([gaussian_doppler_process(n, baud, 0.5, rng=rng) for _ in range(4)], axis=1)
        trk = DopplerTracker()
        t0 = 0
        for _ in range(bursts):
            trk.new_burst()
            for f in range(fpb):
                trk.update(taps[(t0 + f * n_sym + centres).astype(int)], dt_s)
            t0 += n_sym * fpb + gap
        reads.append(trk.estimate())
    med = float(np.median([r for r in reads if r is not None]))
    assert med == pytest.approx(0.5, rel=0.04)
