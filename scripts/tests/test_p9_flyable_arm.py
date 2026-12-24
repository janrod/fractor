"""Owner gate 7 (2026-09-28): P9's L384 candidate flies as a named arm, not as a rung.

`p9-L384` is `pre-r18air-L384-m8-R2` from `scripts/run_p9_constant_airtime.py` -- rung 6's own
96-bit block and 45.8 s key-down, m=8 R2 at 141 ms symbols behind an L384 preamble, floor
-22.5 dB@4k against rung 6's -20.0 (`p9_constant_airtime_2026-09-28.md`, `passband-sim`). The
gate is "on-air check first", so what has to hold before a flight is that the sounding harness
can key it, that the emission is legal where it will be keyed, and that the decoder recovers it.
"""
from __future__ import annotations

import os
import sys
from functools import partial

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from active_sounding_plan import build_plan, keyed_spec, link_for  # noqa: E402

KEY = "p9-L384"


@pytest.fixture(scope="module")
def link():
    return link_for(KEY)


def test_the_alias_is_the_measured_p9_arm_byte_for_byte(link):
    import run_p9_constant_airtime as p9
    arm = p9.ARMS_BY_KEY["pre-r18air-L384-m8-R2"]
    ref = p9.build(arm)
    assert link.k == 96 and link.fs == 4000.0 and link.max_burst_frames == 1
    assert link._link.cfg.preamble_len == 384 and link._link.cfg.payload_m == 8
    # Rung 6's key-down, within one symbol (P9's constant-airtime construction).
    assert link.frame_airtime_s == pytest.approx(45.76, abs=0.05)
    m = np.random.default_rng(1).integers(0, 2, 96)
    assert np.array_equal(link.transmit_burst([m]), ref.transmit(m))


def test_it_adds_no_rung_and_moves_no_rate_idx(link):
    from arq.rate_control import DEFAULT_LADDER
    assert len(DEFAULT_LADDER) == 16            # + P-mid (10), N4's 11/12/13, P9's deep data rung 14 and T-qam's 15, none of them this arm
    assert all("p9" not in p.name and "L384" not in p.name for p in DEFAULT_LADDER)
    # A manifest block names it verbatim, and the decoder keeps the name.
    assert keyed_spec({"rung": KEY}) == KEY


def test_the_sounding_plan_costs_it_as_one_key_down_per_frame():
    # Like-for-like against rung 6 as P9 measured it (binary payload at L192, 45.8 s). Since the
    # 2026-10-02 re-point rung 6 IS this arm's geometry (45.756 s at L384), and the pre-re-point
    # control flies as "18-m2-L192" / "18-m2".
    plan = build_plan([KEY, "18-m2-L192", 6], repeats=1, drive_steps=(1.0,))
    t = {x.rung: x for x in plan.transmissions}
    assert t[KEY].frame_airtime_s == pytest.approx(t["18-m2-L192"].frame_airtime_s, abs=0.1)
    assert t[6].frame_airtime_s == pytest.approx(45.756, abs=0.01)


def test_its_emission_is_measured_and_passes_the_band_plan(link):
    """-26 dB and 99% widths over 20 frames at nperseg 8192 (the `BW_SPLIT_BAUD_HZ` convention),
    and `check_transmit` on the reading at the two dials it would fly (20 m and 15 m data)."""
    from modem.spectrum import occupied_bandwidth
    from radio.band_plan import check_transmit
    rng = np.random.default_rng(11)
    audio = np.concatenate([link.transmit_burst([rng.integers(0, 2, link.k)])
                            for _ in range(20)])
    bw = occupied_bandwidth(audio, link.fs, nperseg=8192)
    # P9 published 643 Hz at -26 dB (the preamble's own splatter sets it); 99% is ~429 Hz.
    assert bw["bw26_hz"] == pytest.approx(643.0, rel=0.03)
    assert bw["bw99_hz"] == pytest.approx(429.0, rel=0.05)
    assert bw["bw26_hz"] <= 2800.0                       # 47 CFR 97.307, US
    # How far above the dial the emission reaches: the highest frequency still within 26 dB
    # of the PSD peak, plus nothing -- the -26 dB edge is the legal edge.
    from scipy.signal import welch
    f, pxx = welch(audio, fs=link.fs, nperseg=8192)
    top = float(f[np.nonzero(pxx >= pxx.max() * 10 ** (-26 / 10))[0][-1]])
    assert top < 1200.0
    for dial in (14.118e6, 21.130e6):
        assert check_transmit(dial, bw["bw99_hz"], emission_span_hz=top) == [], dial


def test_render_channel_decode_round_trip_is_bit_exact_at_plus_10_db(link):
    """What a flight does to it: the harness's own payload and renderer, `ccir_moderate` with the
    crawl surface's 8 Hz dial offset at +10 dB@4k with noise either side, then the decoder the
    session decoder calls (`receive_burst` on a `link_for(keyed_spec(block))` link)."""
    import run_active_sounding as ras
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    fs = link.fs
    msgs = [ras.frame_bits(KEY, link.k, i) for i in range(2)]
    tx = ras.render_repeats(link, msgs)
    rx_link = link_for(keyed_spec({"rung": KEY}))
    for j, m in enumerate(msgs):
        span = int(round(link.frame_airtime_s * fs))
        x = np.concatenate([np.zeros(int(fs)), tx[j * span:(j + 1) * span],
                            np.zeros(int(0.5 * fs))])
        ch = compose(make_profile("ccir_moderate", fs, snr4k_db=10.0, seed=40 + j,
                                  single_shot=True),
                     partial(dial_offset_hz, fs=fs, offset_hz=8.0))
        got, _info = rx_link.receive_burst(ch(x), 1)
        assert got[0].bits is not None and np.array_equal(np.asarray(got[0].bits), m), j
