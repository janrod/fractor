"""IEEE 802.11n quasi-cyclic LDPC base (prototype) matrices.

Phase 2 FEC (docs/design.md §7 Phase 2.2). We picked the 802.11n QC-LDPC family
over DVB-S2 within the "structured code" decision: DVB-S2's 16200/64800-bit
blocks are enormous for an ARQ protocol (huge latency), whereas 802.11n's
648/1296/1944-bit blocks match the design-doc §5 "~1–2k codeword" sizing and
keep ARQ latency low.

A base matrix entry is a cyclic *shift* value: ``s >= 0`` means a Z×Z identity
cyclically right-shifted by ``s``; ``-1`` means an all-zero Z×Z block. The full
parity-check matrix H is the Z-fold expansion (see :mod:`fec.ldpc`).

Provenance / verification
-------------------------
These are the standard IEEE 802.11n (now 802.11-2016 Annex) rate-1/2 matrices.
There is **no interop requirement** for this project, so exact-standard fidelity
is not load-bearing; what matters is a good rate-1/2 QC-LDPC. The matrix is
therefore *verified programmatically* rather than trusted blindly — the tests in
``fec/tests`` check the girth is ≥ 6 (no length-4 cycles, which a transcription
error would create), the expected row/column weights, and that the AWGN
waterfall lands near the code's known threshold. If a length were ever added and
its table mis-transcribed, those checks fail loudly.
"""

from __future__ import annotations

import numpy as np

__all__ = ["BASE_MATRIX_R12", "Z_R12", "get_base_matrix"]

# Lifting size Z for the rate-1/2, N=1944 code.
Z_R12 = 81

# IEEE 802.11n rate-1/2, N=1944 (Z=81) base matrix, 12 rows x 24 columns.
# Right 12x12 block is the dual-diagonal parity structure.
BASE_MATRIX_R12 = np.array(
    [
        [57, -1, -1, -1, 50, -1, 11, -1, 50, -1, 79, -1,  1,  0, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1],
        [ 3, -1, 28, -1,  0, -1, -1, -1, 55,  7, -1, -1, -1,  0,  0, -1, -1, -1, -1, -1, -1, -1, -1, -1],
        [30, -1, -1, -1, 24, 37, -1, -1, 56, 14, -1, -1, -1, -1,  0,  0, -1, -1, -1, -1, -1, -1, -1, -1],
        [62, 53, -1, -1, 53, -1, -1,  3, 35, -1, -1, -1, -1, -1, -1,  0,  0, -1, -1, -1, -1, -1, -1, -1],
        [40, -1, -1, 20, 66, -1, -1, 22, 28, -1, -1, -1, -1, -1, -1, -1,  0,  0, -1, -1, -1, -1, -1, -1],
        [ 0, -1, -1, -1,  8, -1, 42, -1, 50, -1, -1,  8, -1, -1, -1, -1, -1,  0,  0, -1, -1, -1, -1, -1],
        [69, 79, 79, -1, -1, -1, 56, -1, 52, -1, -1, -1,  0, -1, -1, -1, -1, -1,  0,  0, -1, -1, -1, -1],
        [65, -1, -1, -1, 38, 57, -1, -1, 72, -1, 27, -1, -1, -1, -1, -1, -1, -1, -1,  0,  0, -1, -1, -1],
        [64, -1, -1, -1, 14, 52, -1, -1, 30, -1, -1, 32, -1, -1, -1, -1, -1, -1, -1, -1,  0,  0, -1, -1],
        [-1, 45, -1, 70,  0, -1, -1, -1, 77,  9, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1,  0,  0, -1],
        [ 2, 56, -1, 57, 35, -1, -1, -1, -1, -1, 12, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1,  0,  0],
        [24, -1, 61, -1, 60, -1, -1, 27, 51, -1, -1, 16,  1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1,  0],
    ],
    dtype=int,
)


def get_base_matrix(rate: str = "1/2") -> tuple[np.ndarray, int]:
    """Return ``(base_matrix, Z)`` for a supported 802.11n code rate.

    Only rate 1/2 (N=1944) is implemented so far; other 802.11n rates/lengths
    share the same expansion machinery and can be added as tables here.
    """
    if rate in ("1/2", "12", "r12"):
        return BASE_MATRIX_R12.copy(), Z_R12
    raise NotImplementedError(
        f"802.11n base matrix for rate {rate!r} not tabulated yet; only 1/2 "
        f"(N=1944) is present."
    )
