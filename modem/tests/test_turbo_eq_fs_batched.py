"""The batched MMSE design in `equalize_time_varying_fs` equals the per-block loop to rounding.

Not bit-identical: the stacked matmul takes another BLAS path (measured 1e-14 relative). The
decision-level check is `scripts/validate_fast_convolve.py` over a decode corpus."""
import numpy as np
import pytest

import modem.turbo_eq_fs as eqfs


@pytest.mark.parametrize("seed,n,L,nw,block,P", [(1, 97, 6, 12, 16, 0), (2, 400, 12, 12, 16, 2),
                                                  (3, 33, 4, 6, 8, 1), (4, 16, 6, 12, 16, 0)])
def test_batched_equals_loop(seed, n, L, nw, block, P):
    rng = np.random.default_rng(seed)
    Q = 2
    r = [rng.standard_normal(n) + 1j * rng.standard_normal(n) for _ in range(Q)]
    h = [rng.standard_normal((n, L)) + 1j * rng.standard_normal((n, L)) for _ in range(Q)]
    la = rng.standard_normal(n) * 3
    kw = dict(noise_var=0.3, la=la, half_window=nw, block=block, tap_lead=P)
    eqfs._EQ_BATCHED = False
    try:
        ref = eqfs.equalize_time_varying_fs(r, h, **kw)
    finally:
        eqfs._EQ_BATCHED = True
    got = eqfs.equalize_time_varying_fs(r, h, **kw)
    np.testing.assert_allclose(got, ref, rtol=1e-9, atol=1e-11)
    assert np.array_equal(np.sign(ref), np.sign(got))
