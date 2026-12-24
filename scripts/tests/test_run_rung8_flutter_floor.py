"""`scripts/run_rung8_flutter_floor.py` -- the instrument behind
`docs/bench_results/rung8_flutter_floor_2026-09-28.md`.

Pinned with no radio: every arm is a receiver-only variant of `RungLink(8)` transmitting
byte-identical audio; the genie timing patch rewrites only the full-filter call (the wrap
scan's segment keeps the shipped estimator); the segmented fine timing agrees with the
shipped one on a clean block; the list-decoding fallback returns the shipped result bit for
bit when the P=0 pass converges and walks every lead when it does not; and the failure
classifier reads the traces the way the doc's table does.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

_REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def h():
    spec = importlib.util.spec_from_file_location("_flutter_t", _REPO / "scripts" / "run_rung8_flutter_floor.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_flutter_t"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def clean_block(h):
    """One AWGN +20 dB chain block (bits, audio, true frame start) on the shipped link."""
    link = h.link_for(3, "C")
    bits, noisy, off = h.stc.chain_audio(link, "awgn", 20.0, 0)
    return link, bits, noisy, h.true_start(link, off)


def test_every_arm_is_receiver_only(h):
    from arq.phy import RungLink
    msg = np.zeros(RungLink(3).k, dtype=int)
    ref = RungLink(3).transmit_burst([msg])
    for arm in h.ARMS:
        assert np.array_equal(ref, h.link_for(3, arm).transmit_burst([msg])), arm
    assert h.link_for(3, "noAlign").ota.turbo.cfg.tap_lead_max == 0
    assert h.link_for(3, "legacy").ota.cfg.acq_gate == "legacy"
    assert h.link_for(3, "noFC").ota.cfg.fine_cfo is False
    assert h.link_for(3, "fcb").ota.cfg.fine_cfo_baseline_s == h.FCB_S
    assert h.link_for(3, "noTrack").ota.cfg.track_timing is False
    c = h.link_for(3, "C").ota
    assert c.cfg.fine_cfo and c.cfg.track_timing and c.cfg.acq_gate == "peak"


def test_true_start_is_the_shipped_receivers_start_on_a_clean_block(h, clean_block):
    link, bits, noisy, ts = clean_block
    d, _ = h.decode(link, noisy, bits, ts)
    assert d["ok"] == 1 and d["ts_err"] == 0.0 and abs(d["cfo_err"]) < 0.5


def test_segmented_fine_timing_agrees_with_shipped_on_a_clean_block(h, clean_block):
    link, bits, noisy, ts = clean_block
    seg = h.link_for(3, "segT")
    d, _ = h.decode(seg, noisy, bits, ts)
    assert d["ok"] == 1 and d["ts_err"] == 0.0
    # and it is the shipped gather with a segmented sum: same candidate set, same first-max rule
    ota = link.ota
    mf, info = ota.acquire(noisy)
    s0, _ = ota._fine_timing(mf, info.coarse_timing)
    s1, c1 = h.segmented_fine_timing(ota, mf, info.coarse_timing)
    assert s0 == s1 and c1 > 0.0


def test_wide_and_pilot_timing_agree_with_shipped_on_a_clean_block(h, clean_block):
    link, bits, noisy, ts = clean_block
    ota = link.ota
    mf, info = ota.acquire(noisy)
    s0, _ = ota._fine_timing(mf, info.coarse_timing)
    s_wide, _ = h.wide_fine_timing(ota, mf, info.coarse_timing)
    s_pilot, c_pilot = h.pilot_timing(ota, link._meta, mf, info.coarse_timing)
    assert s_wide == s0 == s_pilot == ts and c_pilot > 0.0
    # the wide window really is wider: its upper edge sits WIDE_SYMBOLS later
    assert h.WIDE_SYMBOLS >= 96                      # covers the 47-84 symbol early coarse errors
    for arm in ("wideT", "pilotT", "opt2", "opt3"):
        d, _ = h.decode(h.link_for(3, arm), noisy, bits, ts)
        assert d["ok"] == 1 and d["ts_err"] == 0.0, arm


def test_genie_timing_patch_rewrites_only_the_full_filter_call(h, clean_block):
    _link, bits, noisy, ts = clean_block
    g = h.link_for(3, "gT")
    g.ota._diag_audio_n = noisy.size
    g.ota._diag_true_start = ts + 7 * g.ota.pm.sps       # deliberately wrong "truth"
    d, _ = h.decode(g, noisy, bits, ts + 7 * g.ota.pm.sps)
    assert d["ts_err"] == 0.0                              # the decode loop used the handed value
    short = np.zeros(1000, dtype=complex)
    s, c = g.ota._fine_timing(short, 0)                    # a wrap-scan-sized segment: shipped path
    assert (s, c) == (0, -1.0)                             # the shipped "nothing scored" answer


def test_fb_all_returns_shipped_when_p0_converges_and_walks_every_lead_otherwise(h):
    class _Res:
        def __init__(self, conv):
            self.converged = conv

    class _Turbo:
        def __init__(self, ok_at):
            from modem.turbo_qam import QAMTurboConfig
            self.cfg = QAMTurboConfig(n_taps=6, tap_lead_max=4, tap_lead_fallback=True)
            self.calls = []
            self.ok_at = ok_at

        def _demodulate_at(self, y, meta, nv, tm, gd, gh, lead):
            self.calls.append(lead)
            return _Res(lead in self.ok_at)

    t = _Turbo(ok_at={0})
    r = h._fb_all_demodulate(t, np.zeros(4), {}, None)
    assert r.converged and t.calls == [0] and t._tap_lead_chosen == 0 and not t._tap_lead_fallback_used
    t = _Turbo(ok_at={3})
    r = h._fb_all_demodulate(t, np.zeros(4), {}, None)
    assert r.converged and t.calls == [0, 1, 2, 3] and t._tap_lead_chosen == 3 and t._tap_lead_fallback_used
    t = _Turbo(ok_at=set())
    r = h._fb_all_demodulate(t, np.zeros(4), {}, None)
    assert not r.converged and t.calls == [0, 1, 2, 3, 4] and t._tap_lead_chosen == 0


def test_classify_reads_the_traces(h):
    base = {"ok": 0, "ts_err": 0.0, "cfo_err": 0.0, "lead": 0, "fb": 0}
    assert h.classify({**base, "ok": 1}) == "ok"
    assert h.classify({**base, "ts_err": None}) == "no-acq"
    assert h.classify({**base, "ts_err": -205.1}) == "gross-timing"
    assert h.classify({**base, "ts_err": 1.04}) == "late-anchor/selector-0"
    assert h.classify({**base, "ts_err": 1.04, "lead": 1, "fb": 1}) == "late-anchor/lead-tried"
    assert h.classify({**base, "ts_err": -1.0}) == "early-anchor"
    assert h.classify({**base, "cfo_err": -4.45}) == "fade-as-cfo"
    assert h.classify({**base, "ts_err": 0.25, "cfo_err": 0.3}) == "synced-but-failed"


def test_paired_counts_wins_and_losses_block_for_block(h):
    a = {"ok": [1, 0, 1, 0]}
    b = {"ok": [1, 1, 0, 0]}
    assert h.paired(a, b) == (1, 1)
