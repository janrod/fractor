"""The split-baud acquirer's edge lock, and the guard that fixes it (defect fix 2026-09-28).

`FSKAcquirer`'s metric is the FRACTION of a window's energy that lands on the preamble tones.
At high SNR that fraction is blind to how much of the window is signal: a window lying almost
entirely in a quiet lead, whose last few symbols clip the burst and match the pattern, scores
within 1e-3 of 1 and can beat the true alignment. Measured (`results/per_rung_preamble/
edge.json`, AWGN, 24 seeds a cell, 10 s of noise before the burst, +30 dB@4k): rung 4 at L48
0/24, rung 4 at L192 11/24, rung 7 1/24, rung 6 8/24 -- every shipped rung, and a shorter
preamble brings it down to +15 dB. `min_energy_spread` rejects a candidate whose median
per-symbol energy is far below its mean; with it every cell reads 24/24 and no cell at or
below +5 dB moves. `docs/bench_results/per_rung_preamble_2026-09-28.md` "The edge lock".
"""
from __future__ import annotations

import numpy as np
import pytest

from channel_sim.awgn import add_snr4k_noise, tx_power
from modem.split_baud import _ACQ_MIN_ENERGY_SPREAD, SplitBaudLink, rung_config


def _trial(link: SplitBaudLink, lead_s: float, snr: float, seed: int) -> bool:
    fs = link.cfg.fs
    rng = np.random.default_rng((seed, int(lead_s * 10), int(snr) + 100))
    m = rng.integers(0, 2, link.message_bits)
    clean = link.transmit(m)
    x = np.concatenate([np.zeros(int(lead_s * fs)), clean, np.zeros(int(lead_s * fs))])
    y, _ = add_snr4k_noise(x, tx_power(clean), snr, fs, rng)
    bits, _info = link.receive(y)
    return bool(np.array_equal(np.asarray(bits), m))


def test_the_shipped_receiver_arms_the_guard():
    assert _ACQ_MIN_ENERGY_SPREAD > 0
    assert SplitBaudLink(rung_config(4)).acq.min_energy_spread == _ACQ_MIN_ENERGY_SPREAD


def test_a_strong_burst_behind_a_long_quiet_lead_locks_on_its_edge_without_the_guard():
    link = SplitBaudLink(rung_config(4))            # L48 since owner gate 9
    link.acq.min_energy_spread = 0.0                  # the historical acquirer
    got = [_trial(link, 10.0, 30.0, s) for s in range(4)]
    assert not all(got), "the defect this guard exists for no longer reproduces"


@pytest.mark.parametrize("pre", [48, 192])
def test_the_guard_decodes_it(pre):
    from dataclasses import replace
    link = SplitBaudLink(replace(rung_config(4), preamble_len=pre))
    assert all(_trial(link, 10.0, 30.0, s) for s in range(4))
    # ... and a weak burst, where the ladder lives, is untouched.
    assert all(_trial(link, 3.0, -5.0, s) for s in range(4))
