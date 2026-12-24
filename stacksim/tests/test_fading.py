"""Streaming Watterson fading against closed forms and the offline channel it streams."""
from __future__ import annotations

import numpy as np
import pytest

from channel_sim.watterson import ChannelProfile, WattersonTap, _TapFadeReader
from stacksim.fading import StreamingFade, _CachedTapReader, path_seed
from stacksim.medium import Medium, _Station

FS = 48000.0
BLOCK = 480


def _blocks(fade: StreamingFade, x: np.ndarray) -> np.ndarray:
    return np.concatenate([fade.process(x[i:i + BLOCK]) for i in range(0, x.size, BLOCK)])


def _static(delays_s=(0.0,), gains_db=None) -> ChannelProfile:
    gains_db = gains_db or [0.0] * len(delays_s)
    return ChannelProfile("static", tuple(WattersonTap(delay_s=d, gain_db=g, doppler_spread_hz=0.0)
                                          for d, g in zip(delays_s, gains_db)))


def test_the_cached_reader_reads_exactly_what_the_offline_reader_reads():
    tap = WattersonTap(delay_s=0.0, doppler_spread_hz=0.5)
    a = _TapFadeReader(tap, FS, int(5 * FS), np.random.default_rng(3))
    b = _CachedTapReader(tap, FS, int(5 * FS), np.random.default_rng(3))
    for n in [BLOCK] * 2000 + [7]:                        # 20 s of blocks, past the 5 s hint: the buffer extends
        np.testing.assert_allclose(b.take(n), a.take(n), rtol=0, atol=1e-12)


@pytest.mark.parametrize("f_hz", [300.0, 1000.0, 2800.0])
def test_the_analytic_signal_of_a_tone_has_a_flat_envelope(f_hz):
    """An imperfect Hilbert transformer leaves an image, which beats with the tone: the envelope ripples by twice
    the image's relative amplitude. Under 1% from 300 Hz up means the image sits more than 46 dB down."""
    fade = StreamingFade(_static(), FS, seed=0)
    t = np.arange(int(2 * FS)) / FS
    xa = np.concatenate([fade.analytic(np.cos(2 * np.pi * f_hz * t[i:i + BLOCK])) for i in range(0, t.size, BLOCK)])
    env = np.abs(xa[fade.h.size:])
    assert env.max() - env.min() < 0.01


def test_the_analytic_signal_is_the_positive_frequency_one():
    """`scipy.signal.hilbert`'s convention: cos(wt) -> exp(+jwt), group-delayed. The conjugate passes the envelope test."""
    fade = StreamingFade(_static(), FS, seed=0)
    t = np.arange(int(FS)) / FS
    xa = fade.analytic(np.cos(2 * np.pi * 1000.0 * t))
    ref = np.exp(2j * np.pi * 1000.0 * (t - fade.group_delay / FS))
    k = fade.h.size
    assert abs(np.mean(xa[k:] * np.conj(ref[k:])) - 1.0) < 0.01


def test_a_static_two_tap_path_delays_each_ray_by_its_own_delay():
    prof = _static(delays_s=(0.0, 1e-3))
    fade = StreamingFade(prof, FS, seed=4)
    g = np.array([r.take(1)[0] for r in fade.readers]) * fade.amps      # static: the gains never move
    t = np.arange(int(1 * FS)) / FS
    x = np.cos(2 * np.pi * 1000.0 * t)
    y = _blocks(fade, x)
    d = fade.group_delay
    want = np.real(g[0] * np.exp(2j * np.pi * 1000.0 * (t - d / FS))
                   + g[1] * np.exp(2j * np.pi * 1000.0 * (t - d / FS - 1e-3)))
    k = d + 48 + fade.h.size                                           # past both filters' start-up
    np.testing.assert_allclose(y[k:], want[k:], atol=0.01 * np.abs(g).sum())


def test_streaming_in_blocks_is_one_continuous_path():
    x = np.random.default_rng(1).standard_normal(int(3 * FS))
    a = StreamingFade("moderate", FS, seed=9)
    b = StreamingFade("moderate", FS, seed=9)
    np.testing.assert_allclose(_blocks(a, x), b.process(x), rtol=0, atol=1e-9)


def test_a_fading_path_preserves_the_mean_power():
    """Unit total tap power: over many coherence times the faded signal keeps its power (flutter, 10 Hz, so 30 s
    holds ~300 coherence times; the 2-sigma bound for that many is ~10%)."""
    rng = np.random.default_rng(2)
    x = rng.standard_normal(int(30 * FS))
    y = _blocks(StreamingFade("flutter", FS, seed=5), x)
    assert np.mean(y ** 2) / np.mean(x ** 2) == pytest.approx(1.0, abs=0.1)


def test_the_envelope_fades_at_the_profiles_doppler_rate():
    """A tone through one fading ray: the envelope's level-crossing rate at its RMS is `sqrt(pi)·sigma_f·e^-1`·2·rho
    with rho = 1 (`gaussian_doppler_process`'s closed form, 2-sigma spread fd = 2·sigma_f)."""
    fd = 2.0
    prof = ChannelProfile("one", (WattersonTap(delay_s=0.0, doppler_spread_hz=fd),))
    fade = StreamingFade(prof, FS, seed=11)
    t = np.arange(int(120 * FS)) / FS
    y = _blocks(fade, np.cos(2 * np.pi * 1000.0 * t))
    env = np.abs(np.convolve(y ** 2, np.ones(48) / 48, mode="same")) ** 0.5   # 1 ms RMS: the 1 kHz cycle averaged
    env = env[::48]
    rms = np.sqrt(np.mean(env ** 2))
    ups = np.sum((env[:-1] < rms) & (env[1:] >= rms))
    want = 2.0 * np.sqrt(np.pi) * (fd / 2.0) * np.exp(-1.0) * 120.0
    assert ups == pytest.approx(want, rel=0.25)


def _medium(fading):
    m = Medium(lambda tx, rx, t: 20.0, fading=fading, seed=3)
    for name in ("A", "B"):
        m.stations[name] = _Station(name=name, sock=None)
    return m


def test_the_medium_fades_only_the_named_path_and_leaves_the_noise_alone():
    plain, fading = _medium(None), _medium({("A", "B"): "moderate"})
    for m in (plain, fading):
        t = np.arange(400 * m.block) / m.fs
        m.stations["A"].queue_tx((0.1 * np.sin(2 * np.pi * 1517.3 * t)).astype(np.float32), m.p_ref)
        m.stations["A"].ptt_wanted = True
    yp = np.concatenate([plain.step()["B"] for _ in range(400)])
    yf = np.concatenate([fading.step()["B"] for _ in range(400)])
    assert not np.allclose(yp, yf)
    assert set(fading._fades) == {("A", "B")}
    # Unkeyed, B hears only noise: the same realisation with and without fading (the fade has its own stream).
    for m in (plain, fading):
        m.stations["A"].ptt_wanted = False
        for _ in range(60):
            m.step()
    np.testing.assert_array_equal(plain.step()["B"], fading.step()["B"])


def test_each_direction_fades_independently():
    assert path_seed(1, "A", "B") != path_seed(1, "B", "A")
    assert path_seed(1, "A", "B") != path_seed(2, "A", "B")


def test_a_long_flutter_path_keeps_its_buffer_and_its_block_cost_bounded(monkeypatch):
    """Real time, however long the session: the read part of the buffer is dropped at each extension and the spline
    is local, so a block never pays for the whole record (the first build stalled the medium's clock 0.1 s on
    `flutter`, stack-sim 2026-11-13)."""
    import time
    import stacksim.fading as fd
    monkeypatch.setattr(fd, "FADE_HINT_S", 5.0)            # extend every few seconds instead of every ten minutes
    fade = fd.StreamingFade("flutter", FS, seed=2)
    fade.warm()
    x = np.zeros(BLOCK)
    sizes, worst = [], 0.0
    for _ in range(6000):                                    # 60 s, a dozen extensions
        t0 = time.perf_counter()
        fade.process(x)
        worst = max(worst, time.perf_counter() - t0)
        sizes.append(fade.readers[0]._buf.size)
    assert max(sizes) <= 3 * sizes[0]
    assert worst < 0.010


def test_the_medium_builds_its_fades_before_the_clock_runs():
    m = _medium({("A", "B"): "flutter", ("B", "A"): "poor"})
    assert set(m._fades) == {("A", "B"), ("B", "A")}
    assert all(rd._spline is not None for f in m._fades.values() for rd in f.readers)
