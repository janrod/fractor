"""The min-sum fast path on contiguous per-check runs is bit-identical to the scatter form it replaced
(2026-11-06, WS-R algorithms first): the same posteriors to the last bit, the same iteration count, on every
shipped coherent code, with ties at the minimum and zero (punctured) LLRs.

The reference below is the 2026-09-29 fast path (`bincount` scatters, gathers through the check index) as it
stood before the change. It is not the general ``ufunc.at`` form (``_fast = False``), which already differed from
both in the last bit (``np.add.at`` and ``bincount`` accumulate in different orders)."""
from __future__ import annotations

import numpy as np
import pytest

from arq.rate_control import DEFAULT_LADDER
from fec.bp_decoder import BPDecoder
from modem.turbo_qam import get_code

RATES = sorted({DEFAULT_LADDER[i].turbo_config.code_rate for i in range(16)
                if DEFAULT_LADDER[i].turbo_config is not None})


def _scatter_check_update(dec, vc):
    chk, m = dec._chk, dec.m
    mag = np.abs(vc)
    negcount = np.bincount(chk[vc < 0], minlength=m)
    sign_excl = (1 - 2 * (negcount[chk] % 2)) * np.where(vc < 0, -1, 1)
    min1 = np.minimum.reduceat(mag, dec._seg)
    is_min1 = mag == min1[chk]
    min2 = np.minimum.reduceat(np.where(is_min1, np.inf, mag), dec._seg)
    cnt_min1 = np.bincount(chk[is_min1], minlength=m).astype(float)
    min2 = np.where(cnt_min1 >= 2, min1, min2)
    mag_excl = np.where(is_min1, min2[chk], min1[chk])
    mag_excl = np.where(np.isinf(mag_excl), 0.0, mag_excl)
    return dec.alpha * sign_excl * mag_excl


@pytest.mark.parametrize("rate", RATES)
def test_the_run_form_equals_the_scatter_form(rate):
    code = get_code(rate)
    dec = BPDecoder(code.H, max_iter=25)
    assert dec._fast
    rng = np.random.default_rng(len(rate))
    for t in range(6):
        sd = 10 ** (-rng.uniform(-1, 4) / 20)
        vc = rng.normal(1.0, sd, dec._n_edges) * 4
        if t % 2:
            vc = np.round(vc)                                       # ties at a check's minimum
        vc[rng.integers(0, vc.size, 40)] = 0.0                      # zero messages
        a, b = dec._check_update(vc), _scatter_check_update(dec, vc)
        assert np.array_equal(a.view(np.int64), b.view(np.int64))
