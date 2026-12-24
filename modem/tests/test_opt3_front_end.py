"""Owner gate 11 (2026-09-28): `opt3` is the coherent receiver's default front end.

Two receiver-only changes, each with a switch that rebuilds the receiver before the gate
(`arq.phy.RX_BEFORE_OPT3`), pinned here with no radio and no sweep:

1. **List-decoding fallback** (`QAMTurboConfig.tap_lead_fallback_all`). A failed P=0 pass is
   followed by every lead 1..tap_lead_max in turn, the selector never consulted; a frame the
   shipped pass decodes comes back bit for bit; a double failure returns the P=0 result (its
   channel LLRs are what a Chase combiner accumulates). Mirrored on the T/2 path.
2. **Frame timing from every known symbol** (`OTALinkConfig.fine_timing_ref = "known"`). The
   per-run non-coherent score over preamble + pilots on a window `fine_timing_extra_symbols`
   wider; on a clean frame it lands where the PN rule lands; when the coarse estimate is 60
   symbols early -- the class-A error a 10 Hz Schmidl-Cox plateau produces, which parks the
   true start outside the PN rule's window -- it still finds the frame; the PN rule (`meta`
   absent, or `"preamble"`) is unchanged to the sample; the windowed matched filter is widened
   with the search so the wide window never reads zeros.

The numbers (rung 3 `flutter` 0.064 -> 0.001 pooled +14..+26, 112/7 at the knees of rungs 0-3)
are `docs/bench_results/rung8_flutter_floor_2026-09-28.md`; this file pins the mechanism.
"""
from __future__ import annotations

import numpy as np
import pytest

from modem.turbo_qam import QAMTurboConfig, QAMTurboLink, build_qam_link

_RUNG8 = dict(constellation="bpsk", n_taps=6, preamble_len=120, pilot_len=20, data_block=48,
              code_rate="1/2")


def _led_channel(x: np.ndarray, h: np.ndarray, lead: int) -> np.ndarray:
    n, L = x.size, h.size
    y = np.zeros(n, dtype=complex)
    for j in range(L):
        s = lead - j
        src = np.zeros(n, dtype=complex)
        lo, hi = max(0, -s), min(n, n - s)
        if lo < hi:
            src[lo:hi] = x[lo + s:hi + s]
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
# 1. Defaults and refusals
# --------------------------------------------------------------------------- #
def test_the_ladder_ships_opt3_and_the_switches_rebuild_the_receiver_before_it():
    from arq.phy import RX_BEFORE_OPT3, RungLink
    from arq.rate_control import DEFAULT_LADDER, TAP_LEAD_FALLBACK_ALL_DEFAULT
    from modem.otalink import OTALinkConfig

    assert TAP_LEAD_FALLBACK_ALL_DEFAULT is True
    assert QAMTurboConfig().tap_lead_fallback_all is False          # outside the ladder: off
    assert OTALinkConfig().fine_timing_ref == "known"                # the receiver's own default
    for i, op in enumerate(DEFAULT_LADDER):
        if op.turbo_config is not None:
            assert op.turbo_config.tap_lead_fallback_all is True, f"rung {i} ships the selector fallback"
    new = RungLink(3)
    assert new.ota.turbo.cfg.tap_lead_fallback_all and new.ota.cfg.fine_timing_ref == "known"
    old = RungLink(3, **RX_BEFORE_OPT3)
    assert not old.ota.turbo.cfg.tap_lead_fallback_all and old.ota.cfg.fine_timing_ref == "preamble"
    # An explicit 2026-09-27-style override still names that receiver's fallback exactly.
    f27 = RungLink(3, tap_lead_max=4, tap_lead_fallback=True).ota.turbo.cfg
    assert f27.tap_lead_fallback and not f27.tap_lead_fallback_all
    assert RungLink(3, tap_lead_max=4, tap_lead_fallback=True,
                    tap_lead_fallback_all=True).ota.turbo.cfg.tap_lead_fallback_all
    # Switching the alignment off drops the list decode with it rather than raising.
    off = RungLink(3, tap_lead_max=0).ota.turbo.cfg
    assert off.tap_lead_max == 0 and not off.tap_lead_fallback and not off.tap_lead_fallback_all
    # Every variant transmits the identical stream: receiver-only.
    msg = np.zeros(new.k, dtype=int)
    ref = new.transmit_burst([msg])
    for link in (old, RungLink(3, tap_lead_max=4, tap_lead_fallback=True), RungLink(3, tap_lead_max=0)):
        assert np.array_equal(ref, link.transmit_burst([msg]))


def test_the_refusals():
    from modem.otalink import OTALinkConfig
    with pytest.raises(ValueError, match="tap_lead_fallback_all"):
        QAMTurboConfig(n_taps=6, tap_lead_max=4, tap_lead_fallback_all=True)
    with pytest.raises(ValueError, match="fine_timing_ref"):
        OTALinkConfig(fine_timing_ref="pilots")
    with pytest.raises(ValueError, match="fine_timing_extra_symbols"):
        OTALinkConfig(fine_timing_extra_symbols=-1)


# --------------------------------------------------------------------------- #
# 2. The list-decoding fallback
# --------------------------------------------------------------------------- #
class _Res:
    def __init__(self, conv):
        self.converged = conv


def _link_with_scripted_passes(monkeypatch, ok_at: set[int]):
    link = build_qam_link(QAMTurboConfig(**_RUNG8, tap_lead_max=4, tap_lead_fallback=True,
                                         tap_lead_fallback_all=True))
    calls: list[int] = []

    def fake_at(self, y, meta, nv, tm, gd, gh, lead):
        calls.append(int(lead))
        return _Res(int(lead) in ok_at)

    monkeypatch.setattr(QAMTurboLink, "_demodulate_at", fake_at)
    monkeypatch.setattr(QAMTurboLink, "select_tap_lead",
                        lambda self, y, meta: (_ for _ in ()).throw(AssertionError("selector consulted")))
    return link, calls


def test_fallback_all_walks_every_lead_and_never_consults_the_selector(monkeypatch):
    link, calls = _link_with_scripted_passes(monkeypatch, ok_at={0})
    r = link.demodulate(np.zeros(4), {"known": [], "kval": [], "data_pos": [], "n": 0})
    assert r.converged and calls == [0] and link._tap_lead_chosen == 0
    assert not link._tap_lead_fallback_used
    link, calls = _link_with_scripted_passes(monkeypatch, ok_at={3})
    r = link.demodulate(np.zeros(4), {})
    assert r.converged and calls == [0, 1, 2, 3] and link._tap_lead_chosen == 3
    assert link._tap_lead_fallback_used
    link, calls = _link_with_scripted_passes(monkeypatch, ok_at=set())
    r = link.demodulate(np.zeros(4), {})
    assert not r.converged and calls == [0, 1, 2, 3, 4] and link._tap_lead_chosen == 0


def test_fallback_all_returns_shipped_bits_when_p0_converges_and_p0_llrs_on_a_double_failure():
    shipped = build_qam_link(QAMTurboConfig(**_RUNG8))
    fb_all = build_qam_link(QAMTurboConfig(**_RUNG8, tap_lead_max=4, tap_lead_fallback=True,
                                           tap_lead_fallback_all=True))
    msg, x, meta = _frame(shipped, 7)
    h = np.array([0.3, 0.0, 1.0], dtype=complex)                 # weak first path at −2
    y, nv = _noisy(_led_channel(x, h, lead=2), 0.15, 8)
    s = shipped.demodulate(y, meta, noise_var=nv)
    f = fb_all.demodulate(y, meta, noise_var=nv)
    assert s.converged and np.array_equal(s.message_bits, msg)
    assert not fb_all._tap_lead_fallback_used and fb_all._tap_lead_chosen == 0
    assert np.array_equal(f.message_bits, s.message_bits)
    assert np.array_equal(f.channel_llr, s.channel_llr)
    y = _noisy(np.zeros_like(x), 1.0, 9)[0]
    s = shipped.demodulate(y, meta, noise_var=1.0)
    f = fb_all.demodulate(y, meta, noise_var=1.0)
    assert not s.converged and not f.converged
    assert fb_all._tap_lead_fallback_used and fb_all._tap_lead_chosen == 0
    assert np.array_equal(f.channel_llr, s.channel_llr)


def test_fallback_all_decodes_a_late_anchored_frame_at_the_first_lead_that_converges():
    """Two equal paths, the anchor on the second (lags −2 and 0): the P=0 pass fails and the
    list decode finds the frame -- at a lead that captures the first path, whichever the
    selector would have named."""
    shipped = build_qam_link(QAMTurboConfig(**_RUNG8))
    fb_all = build_qam_link(QAMTurboConfig(**_RUNG8, tap_lead_max=4, tap_lead_fallback=True,
                                           tap_lead_fallback_all=True))
    msg, x, meta = _frame(shipped, 5)
    h = np.array([0.8, 0.0, 0.7 * np.exp(0.4j)], dtype=complex)   # lags −2, −1, 0
    y, nv = _noisy(_led_channel(x, h, lead=2), 0.25, 6)
    s = shipped.demodulate(y, meta, noise_var=nv)
    assert not (s.converged and np.array_equal(s.message_bits, msg))
    f = fb_all.demodulate(y, meta, noise_var=nv)
    assert f.converged and np.array_equal(f.message_bits, msg)
    assert fb_all._tap_lead_fallback_used and 1 <= fb_all._tap_lead_chosen <= 2


def test_the_t2_path_mirrors_the_list_decode(monkeypatch):
    from modem import turbo_qam_fs
    link = build_qam_link(QAMTurboConfig(**_RUNG8, tap_lead_max=4, tap_lead_fallback=True,
                                         tap_lead_fallback_all=True))
    calls: list[int] = []
    monkeypatch.setattr(turbo_qam_fs, "_demodulate_fs_at",
                        lambda link, y0, y1, meta, nv, tm, lead: (calls.append(int(lead)), _Res(int(lead) == 2))[1])
    monkeypatch.setattr(QAMTurboLink, "select_tap_lead",
                        lambda self, y, meta: (_ for _ in ()).throw(AssertionError("selector consulted")))
    r = turbo_qam_fs.demodulate_fs(link, np.zeros(4), np.zeros(4), {}, None)
    assert r.converged and calls == [0, 1, 2] and link._tap_lead_chosen == 2 and link._tap_lead_fallback_used


# --------------------------------------------------------------------------- #
# 3. Frame timing from every known symbol
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def clean():
    """One clean rung-8 frame at 48 kHz with the station's keying bracket, at a known offset."""
    from arq.phy import RX_BEFORE_OPT3, RungLink
    new, old = RungLink(3), RungLink(3, **RX_BEFORE_OPT3)
    rng = np.random.default_rng(11)
    bits = rng.integers(0, 2, new.k)
    tx = new.transmit_burst([bits])
    off = int(0.7 * new.fs)
    audio = np.zeros(off + tx.size + int(0.5 * new.fs))
    audio[off:off + tx.size] = tx
    audio += 0.01 * rng.standard_normal(audio.size)
    return new, old, bits, audio


def test_known_symbol_timing_lands_where_the_pn_rule_lands_on_a_clean_frame(clean):
    new, old, bits, audio = clean
    mf, info = old.ota.acquire(audio)
    s_pn, c_pn = old.ota._fine_timing(mf, info.coarse_timing)
    assert (s_pn, c_pn) == old.ota._fine_timing_pn(mf, info.coarse_timing)  # meta absent: PN
    assert old.ota._fine_timing(mf, info.coarse_timing, old._meta) == (s_pn, c_pn)  # "preamble"
    s_k, c_k = new.ota._fine_timing(mf, info.coarse_timing, new._meta)
    assert s_k == s_pn and c_k > 0.0
    # and the shipped receive path uses it: the recovered start is the same and the frame decodes
    rx, inf = new.receive_burst(audio, 1)
    assert inf.frame_start == s_pn
    assert np.array_equal(np.asarray(rx[0].bits)[:bits.size], bits)


def test_known_symbol_timing_recovers_a_coarse_estimate_60_symbols_early_where_the_pn_rule_cannot(clean):
    """Class A of the flutter floor: the PN rule's window ends 8 symbols past the nominal start,
    so a coarse estimate 60 symbols early parks the true start outside it and a sidelobe wins;
    the known-symbol rule searches `fine_timing_extra_symbols` further and finds the frame."""
    new, old, bits, audio = clean
    sps = new.ota.pm.sps
    mf, info = old.ota.acquire(audio)
    truth, _ = old.ota._fine_timing(mf, info.coarse_timing)
    early = info.coarse_timing - 60 * sps
    s_pn, _ = old.ota._fine_timing(mf, early, old._meta)
    assert s_pn != truth, "the PN rule's window should not reach a start 60 symbols late"
    s_k, _ = new.ota._fine_timing(mf, early, new._meta)
    assert s_k == truth
    assert new.ota.cfg.fine_timing_extra_symbols >= 84   # the measured class-A errors reach 84


def test_the_windowed_matched_filter_is_widened_with_the_search(clean):
    """`_complete_acquire(need_symbols=...)` filters a window it will consume; the known-symbol
    search runs `fine_timing_extra_symbols` further than the PN one, so the window must grow by
    the same amount or the wide search reads zeros. Pinned by decoding from a coarse estimate 60
    symbols early through the WINDOWED filter and getting the full-filter answer."""
    new, old, bits, audio = clean
    ota = new.ota
    sps = ota.pm.sps
    bb, acq = ota._detect(audio)
    n_stream = int(new._meta["n"])
    truth = ota._complete_acquire(bb, acq, None, new._meta)[1].frame_start
    acq.timing = acq.timing - 60 * sps
    mf_w, info_w = ota._complete_acquire(bb, acq, n_stream, new._meta)
    assert info_w.frame_start == truth
    assert ota._fine_timing_extra(new._meta) == ota.cfg.fine_timing_extra_symbols
    assert ota._fine_timing_extra(None) == 0 and old.ota._fine_timing_extra(old._meta) == 0
    # and the window really holds the frame: the last consumed sample is non-zero
    assert mf_w[truth + sps * (n_stream - 1)] != 0


def test_a_frame_that_does_not_fit_the_filter_falls_back_to_the_wide_pn_rule(clean):
    new, old, bits, audio = clean
    mf, info = new.ota.acquire(audio)
    n = int(new._meta["n"])
    short = mf[: info.frame_start + new.ota.pm.sps * (n // 2)]      # half the frame is missing
    s, c = new.ota._fine_timing(short, info.coarse_timing, new._meta)
    assert (s, c) == new.ota._fine_timing_pn(short, info.coarse_timing,
                                             new.ota.cfg.fine_timing_extra_symbols)
