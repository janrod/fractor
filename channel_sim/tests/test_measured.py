"""Numerical tests for replayed measured fading and its Gaussian twin.

The module exists to answer one question — does the Gaussian Doppler model
flatter the modem? — so the properties that matter are the ones that decide
whether that comparison is fair. A twin of the wrong width, or a twin delivering
different average power, would produce a difference that had nothing to do with
spectrum shape and everything to do with the pairing being wrong.

**No upward imports.** `channel_sim` sits below `modem` in the one-directional
package layering (CLAUDE.md), and its source honours that — the references to
`modem` in this package are all prose. So width is checked here against
`watterson`'s OWN documented closed form, ``|R(tau)| = exp(-2*pi^2*sigma^2*tau^2)``,
inverted, rather than by borrowing `modem.doppler`'s estimator. The tests that
genuinely need the modem live in `scripts/tests/test_measured_vs_gaussian.py`,
beside the experiment that consumes them.

Run (from repo root):
    OMP_NUM_THREADS=1 .venv/bin/python -m pytest channel_sim/tests/test_measured.py -o addopts=
"""
import numpy as np
import pytest

from channel_sim.measured import (
    DEFAULT_CORPUS,
    MeasuredFading,
    ProcessMeta,
    gaussian_twin,
    list_processes,
    load_process,
)
from channel_sim.watterson import gaussian_doppler_process

HAS_CORPUS = DEFAULT_CORPUS.exists()
corpus_only = pytest.mark.skipif(not HAS_CORPUS, reason="no measured-fading corpus")

STORE_FS = 25.0


def width_from_correlation(g, dt_s, tau_s):
    """2-sigma Doppler width implied by |R(tau)|, via watterson's closed form.

    ``|R(tau)| = exp(-2*pi^2*sigma_f^2*tau^2)`` inverts to
    ``sigma_f = sqrt(-ln|R| / (2*pi^2*tau^2))``, and the Watterson convention is
    ``fd = 2*sigma_f``. Using the model's own identity keeps this package free of
    an upward import and tests the replay against the definition rather than
    against another estimator's opinion of it.
    """
    m = int(round(tau_s / dt_s))
    assert 1 <= m < g.size // 2, "lag outside the record"
    r = float(np.abs(np.mean(np.conj(g[:-m]) * g[m:])) / np.mean(np.abs(g) ** 2))
    r = min(max(r, 1e-6), 1 - 1e-9)
    sigma = np.sqrt(-np.log(r) / (2 * np.pi ** 2 * tau_s ** 2))
    return float(2 * sigma)


def _synthetic(spread_hz=1.0, seconds=200.0, seed=0):
    """A known-width Gaussian process standing in for a capture."""
    g = gaussian_doppler_process(int(STORE_FS * seconds), STORE_FS, spread_hz, 0.0,
                                 rng=np.random.default_rng(seed))
    return g / np.sqrt(np.mean(np.abs(g) ** 2))


# --- the replay itself -------------------------------------------------------

def test_replay_preserves_unit_average_power():
    """An SNR set by a caller must still mean what it says after fading."""
    g = _synthetic()
    m = MeasuredFading(g, STORE_FS, fs=2400.0)
    out = m.gains(int(2400 * 150))
    assert float(np.mean(np.abs(out) ** 2)) == pytest.approx(1.0, abs=0.08)


def test_replay_preserves_the_width_it_was_given():
    """Splining 25 Hz up to a symbol rate must not change the fading speed.

    The width is the one thing the twin is matched on, so a replay that altered
    it would make every comparison a width comparison.
    """
    g = _synthetic(spread_hz=1.5, seconds=300.0, seed=3)
    fs = 200.0
    m = MeasuredFading(g, STORE_FS, fs=fs)
    out = m.gains(int(fs * 280))
    # A quarter of a coherence time: far enough for |R| to have moved, near
    # enough that it is still well above the noise on the estimate.
    assert width_from_correlation(out, 1.0 / fs, 0.15) == pytest.approx(1.5, rel=0.25)


def test_the_fade_continues_across_calls():
    """A burst and its retransmission must see different stretches of the path.

    The P1 D-4 lesson in `channel_sim.profiles`: a fixture that restarts per call
    gave a frame and its repeat the *same* fade, which is the opposite of what an
    ARQ harness needs and hid the fact that Chase combining was never effective.
    """
    m = MeasuredFading(_synthetic(seed=7), STORE_FS, fs=1000.0)
    a = m.gains(4000)
    b = m.gains(4000)
    assert not np.allclose(a, b)


def test_reset_makes_a_replay_repeatable():
    m = MeasuredFading(_synthetic(seed=9), STORE_FS, fs=1000.0)
    a = m.gains(3000)
    m.reset()
    assert np.allclose(a, m.gains(3000))


def test_running_off_the_end_either_wraps_or_refuses():
    """Repeating the same fading is sometimes acceptable and sometimes not, so
    the caller chooses rather than the module guessing."""
    g = _synthetic(seconds=40.0, seed=11)
    wrap = MeasuredFading(g, STORE_FS, fs=100.0, on_exhaust="wrap")
    assert wrap.gains(int(100 * 120)).size == int(100 * 120)

    strict = MeasuredFading(g, STORE_FS, fs=100.0, on_exhaust="error")
    with pytest.raises(IndexError):
        strict.gains(int(100 * 120))


def test_malformed_construction_raises():
    with pytest.raises(ValueError):
        MeasuredFading(np.ones(2, dtype=complex), STORE_FS, fs=1000.0)
    with pytest.raises(ValueError):
        MeasuredFading(_synthetic(), 0.0, fs=1000.0)
    with pytest.raises(ValueError):
        MeasuredFading(_synthetic(), STORE_FS, fs=1000.0, on_exhaust="shrug")


# --- the twin, which is what makes the comparison fair -----------------------

def _meta(spread_hz, name="t"):
    return ProcessMeta(name=name, store_fs=STORE_FS, duration_s=400.0,
                       spread_hz=spread_hz, shift_hz=0.0, coherence_s=1.0,
                       fades=1000.0, presence_db=50.0, gaussian_ratio=5.0)


@pytest.mark.parametrize("spread,tau", [(0.7, 0.30), (2.0, 0.10)])
def test_the_twin_has_the_width_it_was_asked_for(spread, tau):
    """Same speed, model shape. A twin of another width would measure the width."""
    fs = 200.0
    twin = gaussian_twin(_meta(spread), fs, seed=5)
    out = twin.apply(np.ones(int(fs * 300), dtype=complex))
    assert width_from_correlation(out, 1.0 / fs, tau) == pytest.approx(spread, rel=0.25)


def test_the_twin_is_one_tap_at_zero_delay():
    """A measured carrier process is one tap. A two-path twin would differ in
    delay spread as well as in spectrum shape, confounding the comparison."""
    twin = gaussian_twin(_meta(1.0), 2400.0, seed=1)
    assert len(twin.profile.taps) == 1
    assert twin.profile.taps[0].delay_s == 0.0


def test_the_twin_carries_the_bulk_shift():
    """A bulk shift is not what is under test — CFO tracking removes it — so
    omitting it from the twin alone would hand the twin an easier channel."""
    meta = ProcessMeta(name="t", store_fs=STORE_FS, duration_s=400.0, spread_hz=1.0,
                       shift_hz=0.7, coherence_s=1.0, fades=1000.0,
                       presence_db=50.0, gaussian_ratio=5.0)
    assert gaussian_twin(meta, 2400.0).profile.taps[0].doppler_shift_hz == 0.7


def test_the_twin_delivers_unit_power_like_the_measured_arm():
    twin = gaussian_twin(_meta(1.5), 400.0, seed=2)
    out = twin.apply(np.ones(int(400 * 200), dtype=complex))
    assert float(np.mean(np.abs(out) ** 2)) == pytest.approx(1.0, abs=0.1)


# --- the corpus --------------------------------------------------------------

@corpus_only
def test_every_stored_process_has_usable_metadata():
    procs = list_processes()
    assert procs, "corpus is empty"
    for m in procs:
        assert m.store_fs > 0 and m.duration_s > 0
        assert 0 < m.spread_hz < m.store_fs / 2, m.name
        assert m.presence_db >= 20.0, f"{m.name} below the campaign's presence gate"
        assert m.gaussian_ratio > 0


@corpus_only
def test_every_stored_process_holds_enough_independent_fades():
    """A frame-error sweep needs many; duration x spread is what supplies them."""
    for m in list_processes():
        assert m.fades >= 200, f"{m.name} holds only {m.fades:.0f} fades"
        assert m.fades == pytest.approx(m.duration_s / m.coherence_s, rel=0.01)


@corpus_only
def test_the_stored_width_is_the_replayed_width_not_the_capture_width():
    """Decimating and re-splining soften the spectrum by a few percent.

    `spread_hz` is the width as STORED, which is what the twin matches;
    `spread_capture_hz` is what the original capture measured. Keeping both makes
    the difference visible instead of silently absorbing it into the comparison.
    """
    for m in list_processes():
        if m.spread_capture_hz > 0:
            assert m.spread_hz == pytest.approx(m.spread_capture_hz, rel=0.25)


@corpus_only
def test_the_corpus_is_the_non_gaussian_evidence_it_claims_to_be():
    """These processes exist because real spectra are not Gaussian; if the corpus
    were full of Gaussian-looking paths the experiment would have nothing to see."""
    ratios = [m.gaussian_ratio for m in list_processes()]
    assert max(ratios) > 3.0, f"no strongly non-Gaussian process in the corpus: {ratios}"


@corpus_only
def test_an_unknown_process_name_says_what_is_available():
    with pytest.raises(KeyError):
        load_process("no_such_path", 2400.0)
