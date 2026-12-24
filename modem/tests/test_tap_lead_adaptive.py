"""The ADAPTIVE tap lead: off by default, inert where there is no pre-cursor, right where there is.

``QAMTurboConfig.tap_lead_max`` makes :meth:`modem.turbo_qam.QAMTurboLink.select_tap_lead`
choose the channel estimate's lead PER FRAME from the frame's own training symbols — the
per-frame form of ``tap_lead`` (``test_tap_lead.py``), built because the FIXED lead is
channel-dependent: 2 rescues `ccir_moderate` and loses on `ccir_poor`
(``docs/bench_results/tap_lead_column_2026-09-23.md``). The rule is energy capture: of the
``n_taps``-wide windows ``−P … n_taps−1−P`` for ``P ∈ [0, tap_lead_max]``, take the smallest
``P`` whose captured energy is within ``tap_lead_tol`` of the best.

Four things are asserted, and together they are the whole contract:

1. **Default off, and byte-identical when off.** ``tap_lead_max = 0`` on both config
   families' defaults and on every ladder rung; the selector is never called; the output
   is the fixed-lead path's.
2. **A zero-delay-spread channel is unchanged bit for bit** — the known limit. On AWGN the
   selector must return 0 and the decoded bits AND the first-iteration channel LLRs must
   equal the shipped receiver's exactly, symbol-spaced and T/2, so a Chase combiner sees
   the same numbers.
3. **The selector reads the channel it is shown.** Pure pre-cursor at −2 → 2; at −4 → 4;
   a causal echo at +4 with 6 taps → 0 (the span rule the first-arrival rule gets wrong —
   `ccir_poor`'s early-anchored half); a causal tap → 0.
4. **The whole turbo loop decodes a late-anchored frame the shipped loop cannot**, and the
   fallback variant returns the shipped result bit for bit whenever shipped converges, and
   the SHIPPED result (its channel LLRs) when both passes fail.
"""

from __future__ import annotations

import numpy as np
import pytest

from modem.turbo_qam import QAMTurboConfig, QAMTurboLink, build_qam_link

# Rung 3's own coherent geometry (arq.rate_control.DEFAULT_LADDER[8].turbo_config), restated
# here only for the synthetic-channel tests that bypass the passband chain; the RungLink
# tests below use the ladder's config itself.
_RUNG8 = dict(constellation="bpsk", n_taps=6, preamble_len=120, pilot_len=20, data_block=48,
              code_rate="1/2")


def _led_channel(x: np.ndarray, h: np.ndarray, lead: int) -> np.ndarray:
    """``y[n] = Σ_j h[j]·x[n + lead − j]``: element ``j`` of ``h`` is lag ``j − lead``.

    The same reference model ``test_tap_lead.py`` measures the estimator and equalizer
    against, written once more so this file stands on its own.
    """
    n, L = x.size, h.size
    y = np.zeros(n, dtype=complex)
    for j in range(L):
        s = lead - j
        src = np.zeros(n, dtype=complex)
        lo, hi = max(0, -s), min(n, n - s)
        if lo < hi:
            src[lo:hi] = x[lo + s: hi + s]
        y += h[j] * src
    return y


def _frame(link: QAMTurboLink, seed: int):
    rng = np.random.default_rng(seed)
    msg = rng.integers(0, 2, link.code.k)
    stream, meta = link.modulate(msg)
    return msg, np.asarray(stream, dtype=complex), meta


def _noisy(x: np.ndarray, sigma: float, seed: int):
    rng = np.random.default_rng(seed)
    noise = sigma * (rng.standard_normal(x.size) + 1j * rng.standard_normal(x.size)) / np.sqrt(2)
    return x + noise, float(np.mean(np.abs(noise) ** 2))


# --------------------------------------------------------------------------- #
# 1. Default off; refusals
# --------------------------------------------------------------------------- #
def test_config_default_is_off_and_the_ladder_ships_the_fallback_alignment():
    """Two defaults, deliberately different. `QAMTurboConfig()` itself stays OFF (0 / False), so
    every config built outside the ladder -- the campaign's, the tests', the legacy TurboLink's
    corpus -- is byte-identical to the receiver before the switch existed. The LADDER's coherent
    rungs ship `tap_lead_max=4, tap_lead_fallback=True` since the 2026-09-27 owner gate
    (`docs/devlog.md` "Owner gates taken 2026-09-27" item 1; evidence bench 1742/3, real-HF 8/0,
    rung 3 at Taiwan 11 won / 0 lost the same day), so the bare `RungLink(rung)` carries it and
    `AdaptiveLink()`'s `None` means that default. `RungLink(rung, tap_lead_max=0)` is the
    pre-gate receiver."""
    from arq.rate_control import DEFAULT_LADDER, TAP_LEAD_FALLBACK_DEFAULT, TAP_LEAD_MAX_DEFAULT

    assert QAMTurboConfig().tap_lead_max == 0
    assert QAMTurboConfig().tap_lead_fallback is False
    assert (TAP_LEAD_MAX_DEFAULT, TAP_LEAD_FALLBACK_DEFAULT) == (4, True)
    for i, op in enumerate(DEFAULT_LADDER):
        if op.turbo_config is not None:
            assert op.turbo_config.tap_lead_max == 4, f"rung {i} does not ship the adaptive lead"
            assert op.turbo_config.tap_lead_fallback is True, f"rung {i} ships select, not fallback"
    from arq.phy import RungLink
    assert RungLink(3).ota.turbo.cfg.tap_lead_max == 4
    assert RungLink(3).ota.turbo.cfg.tap_lead_fallback is True
    # Owner gate 11 (2026-09-28): the fallback list-decodes over every lead on the ladder;
    # `QAMTurboConfig()` itself stays off (`modem/tests/test_opt3_front_end.py`).
    assert RungLink(3).ota.turbo.cfg.tap_lead_fallback_all is True
    assert QAMTurboConfig().tap_lead_fallback_all is False
    off = RungLink(3, tap_lead_max=0).ota.turbo.cfg
    assert off.tap_lead_max == 0 and off.tap_lead_fallback is False
    assert off.tap_lead_fallback_all is False
    from arq.link import AdaptiveLink
    assert AdaptiveLink().tap_lead_max is None


def test_the_refusals():
    with pytest.raises(ValueError, match="tap_lead_max"):
        QAMTurboConfig(n_taps=6, tap_lead_max=6)
    with pytest.raises(ValueError, match="mutually exclusive"):
        QAMTurboConfig(n_taps=6, tap_lead=2, tap_lead_max=3)
    with pytest.raises(ValueError, match="tap_lead_fallback"):
        QAMTurboConfig(n_taps=6, tap_lead_fallback=True)
    with pytest.raises(ValueError, match="tap_lead_tol"):
        QAMTurboConfig(n_taps=6, tap_lead_max=2, tap_lead_tol=1.5)


def test_off_means_the_selector_is_never_called(monkeypatch):
    link = build_qam_link(QAMTurboConfig(**_RUNG8))
    monkeypatch.setattr(QAMTurboLink, "select_tap_lead",
                        lambda self, y, meta: (_ for _ in ()).throw(AssertionError("called")))
    msg, x, meta = _frame(link, 1)
    y, nv = _noisy(x, 0.3, 2)
    res = link.demodulate(y, meta, noise_var=nv)
    assert res.converged and np.array_equal(res.message_bits, msg)
    assert link._tap_lead_chosen == 0


# --------------------------------------------------------------------------- #
# 2. The known limit: zero delay spread is unchanged bit for bit
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("frac_spaced", [False, True])
def test_zero_delay_spread_is_bit_identical_to_shipped_through_rung_link(frac_spaced):
    """AWGN through the deployable's own link: lead 0 chosen, bits and channel LLRs equal."""
    from arq.phy import RungLink
    from channel_sim.awgn import add_snr4k_noise, tx_power

    shipped = RungLink(3, frac_spaced=frac_spaced)
    select = RungLink(3, frac_spaced=frac_spaced, tap_lead_max=4)
    fallback = RungLink(3, frac_spaced=frac_spaced, tap_lead_max=4, tap_lead_fallback=True)
    for t in range(3):
        msg = np.random.default_rng(t).integers(0, 2, shipped.k)
        audio = shipped.transmit_burst([msg])
        # Receiver-only: the emitted audio does not depend on the switch.
        assert np.array_equal(audio, select.transmit_burst([msg]))
        rx, _ = add_snr4k_noise(audio, tx_power(audio), 8.0, shipped.fs,
                                np.random.default_rng(100 + t))
        rx = np.asarray(rx, dtype=np.float32)
        s = shipped.receive_burst(rx, 1)[0][0]
        assert s.bits is not None and np.array_equal(s.bits[:shipped.k], msg)
        for link in (select, fallback):
            r = link.receive_burst(rx, 1)[0][0]
            assert link.ota.turbo._tap_lead_chosen == 0
            assert np.array_equal(r.bits, s.bits)
            assert np.array_equal(r.channel_llr, s.channel_llr)


# --------------------------------------------------------------------------- #
# 3. The selector reads the channel it is shown
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("taps, expected", [
    # (lag -> gain), expected lead at n_taps=6, tap_lead_max=4
    ({0: 1.0}, 0),                     # single causal path: the shipped fit
    ({-2: 1.0, 0: 1.0}, 2),            # ccir_moderate anchored LATE: bring the first path in
    ({-4: 1.0, 0: 1.0}, 4),            # ccir_poor anchored late
    ({0: 1.0, 4: 1.0}, 0),             # ccir_poor anchored EARLY: a lead would lose the echo
    ({0: 1.0, 2: 1.0}, 0),             # ccir_moderate anchored early
    ({-1: 1.0, 0: 1.0}, 1),            # ccir_good anchored late
    # A weak pre-cursor: 0.1^2 = 1% of the energy sits before the anchor, under the 2%
    # tolerance, so the rule keeps the shipped fit. The tolerance is what stops noise
    # spending span; this pins where it starts to cost a genuinely weak first path.
    ({-2: 0.1, 0: 1.0}, 0),
    ({-2: 0.2, 0: 1.0}, 2),            # 4% before the anchor: over the tolerance, led
])
def test_select_tap_lead_reads_the_channel(taps, expected):
    link = build_qam_link(QAMTurboConfig(**_RUNG8, tap_lead_max=4))
    msg, x, meta = _frame(link, 3)
    lead = -min(min(taps), 0)
    L = max(taps) + lead + 1
    h = np.zeros(max(L, 1), dtype=complex)
    for lag, g in taps.items():
        h[lag + lead] = g
    y = _led_channel(x, h, lead)
    y, _ = _noisy(y, 0.1, 4)
    got = link.select_tap_lead(y, meta)
    assert got == expected, (taps, link._tap_lead_profile)


# --------------------------------------------------------------------------- #
# 4. The whole turbo loop, late-anchored
# --------------------------------------------------------------------------- #
def test_the_adaptive_loop_decodes_a_late_anchored_frame_the_shipped_loop_cannot():
    """Two equal paths, the anchor on the second (lag −2 and 0): shipped fails, adaptive
    decodes bit-exact, fallback decodes bit-exact via its second pass."""
    shipped = build_qam_link(QAMTurboConfig(**_RUNG8))
    select = build_qam_link(QAMTurboConfig(**_RUNG8, tap_lead_max=4))
    fallback = build_qam_link(QAMTurboConfig(**_RUNG8, tap_lead_max=4, tap_lead_fallback=True))
    msg, x, meta = _frame(shipped, 5)
    h = np.array([0.8, 0.0, 0.7 * np.exp(0.4j)], dtype=complex)   # lags −2, −1, 0
    y = _led_channel(x, h, lead=2)
    y, nv = _noisy(y, 0.25, 6)
    s = shipped.demodulate(y, meta, noise_var=nv)
    assert not (s.converged and np.array_equal(s.message_bits, msg)), \
        "the shipped causal fit should not decode a frame anchored on the second path"
    a = select.demodulate(y, meta, noise_var=nv)
    assert select._tap_lead_chosen == 2
    assert a.converged and np.array_equal(a.message_bits, msg)
    f = fallback.demodulate(y, meta, noise_var=nv)
    assert fallback._tap_lead_fallback_used and fallback._tap_lead_chosen == 2
    assert f.converged and np.array_equal(f.message_bits, msg)


def test_fallback_returns_the_shipped_result_when_shipped_converges_and_when_both_fail():
    shipped = build_qam_link(QAMTurboConfig(**_RUNG8))
    fallback = build_qam_link(QAMTurboConfig(**_RUNG8, tap_lead_max=4, tap_lead_fallback=True))
    msg, x, meta = _frame(shipped, 7)
    # (a) a frame shipped decodes, on a channel where the selector WOULD lead: the
    # shipped pass wins and nothing else runs.
    h = np.array([0.3, 0.0, 1.0], dtype=complex)                 # weak first path at −2
    y, nv = _noisy(_led_channel(x, h, lead=2), 0.15, 8)
    s = shipped.demodulate(y, meta, noise_var=nv)
    f = fallback.demodulate(y, meta, noise_var=nv)
    assert s.converged and np.array_equal(s.message_bits, msg)
    assert not fallback._tap_lead_fallback_used and fallback._tap_lead_chosen == 0
    assert np.array_equal(f.message_bits, s.message_bits)
    assert np.array_equal(f.channel_llr, s.channel_llr)
    # (b) hopeless: pure noise. Both passes fail and the SHIPPED channel LLRs come back,
    # so a Chase combiner accumulates exactly what it accumulates today.
    y = _noisy(np.zeros_like(x), 1.0, 9)[0]
    s = shipped.demodulate(y, meta, noise_var=1.0)
    f = fallback.demodulate(y, meta, noise_var=1.0)
    assert not s.converged and not f.converged
    assert fallback._tap_lead_chosen == 0
    assert np.array_equal(f.channel_llr, s.channel_llr)


def test_no_run_long_enough_falls_back_to_the_shipped_lead():
    """A geometry whose training runs cannot determine the wide window keeps lead 0."""
    # The preamble and the first pilot are contiguous known symbols, so the longest run is
    # preamble + pilot = 32 < 4W = 40 (a 30-symbol preamble would make it 42 and qualify).
    cfg = QAMTurboConfig(constellation="bpsk", n_taps=6, preamble_len=20, pilot_len=12,
                         data_block=48, tap_lead_max=4)
    link = build_qam_link(cfg)
    msg, x, meta = _frame(link, 11)
    y, _ = _noisy(_led_channel(x, np.array([1.0, 0, 1.0]), lead=2), 0.1, 12)
    assert link.select_tap_lead(y, meta) == 0
