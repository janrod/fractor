"""Every coherent rung's decode has a stated worst case (`docs/reference/prd_realtime_budget_2026-11-25.md` §2 item 2,
the baseline copied: Mercury's fixed LDPC caps, WSJT-X's fixed passes).

The unit is `modem.decode_budget`'s symbol-iteration (one turbo iteration of a frame costs its data symbols), which no
machine changes. The worst case is the most one slot's decode spends over noise alone and the frame at each SNR of
`scripts/rung_cost_table.WORST_GRID_DB`, seeded as the instrument seeds them: noise alone is not every rung's worst
case (rungs 0, 11 and 13 acquire nothing on it), a frame below its floor is. Stated 2026-11-25 from the instrument's
run (laptop, `passband-sim`); identical across repeats and machines, since the count is deterministic.

A change that makes a rung's decode do more work fails here until the new worst case is stated, with its reason; one
that does less passes and should restate it. The robust rungs run no iterative loop (a fixed Viterbi pass and a
CRC-gated retry), so their worst case is a fixed amount of work and appears in the instrument's CPU table only.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("rung_cost_table", REPO / "scripts" / "rung_cost_table.py")
RCT = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RCT)

#: rung -> the most symbol-iterations one slot's decode spends (2026-11-25).
STATED_WORST_SYMBOL_ITERATIONS = {0: 3888, 2: 5184, 3: 15552, 10: 31104, 11: 31104, 12: 15552, 13: 31104,
                                  15: 10368}


@pytest.fixture(scope="module")
def link():
    from arq.stack import StackSettings, build_stack
    from arq.turn import TurnRole
    lk, _s = build_stack(StackSettings(), role=TurnRole.RESPONDER, session_id=1)
    return lk


def test_every_coherent_rung_of_the_ladder_has_a_stated_worst_case(link):
    coherent = {r for r in link.rungs if not link.link(r).is_robust}
    assert coherent == set(STATED_WORST_SYMBOL_ITERATIONS), coherent ^ set(STATED_WORST_SYMBOL_ITERATIONS)


@pytest.mark.parametrize("rung", sorted(STATED_WORST_SYMBOL_ITERATIONS))
def test_a_rungs_decode_stays_within_its_stated_worst_case(link, rung):
    from channel_sim.awgn import add_snr4k_noise, tx_power
    rl = link.link(rung)
    fs, seed = float(rl.fs), 1
    rng = np.random.default_rng([seed, rung])
    bits = rng.integers(0, 2, rl.k).astype(np.int8)
    burst = np.asarray(rl.transmit_burst([bits]), dtype=float)
    pad = np.zeros(int(RCT.PAD_S * fs))
    x = np.concatenate([pad, burst, pad])
    p = tx_power(burst)
    spans = [add_snr4k_noise(np.zeros_like(x), p, 20.0, fs, rng=np.random.default_rng([seed, rung, 2]))[0]]
    spans += [add_snr4k_noise(x, p, g, fs, rng=np.random.default_rng([seed, rung, 10 + i]))[0]
              for i, g in enumerate(RCT.WORST_GRID_DB)]
    worst = max(RCT._units(rl, y) for y in spans)
    assert worst <= STATED_WORST_SYMBOL_ITERATIONS[rung], (rung, worst)
