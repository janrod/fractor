"""fec — Phase 2 forward error correction (LDPC).

NumPy LDPC codec for the turbo loop (docs/design.md §7 Phase 2), built on the
IEEE 802.11n rate-1/2 QC-LDPC family:

    LDPCCode          802.11n QC-LDPC code (construction, systematic encode)
    BPDecoder         normalized min-sum belief-propagation decoder
    expand_base_matrix / systematic_generator   construction helpers

Decisions behind this (see chat / CLAUDE.md): NumPy belief-propagation decoder
(not Codec2's C decoder — that's a Phase 3 speed option), structured 802.11n
code (not a plain regular code, and not DVB-S2 whose blocks are too long for ARQ
latency). Interleaver depth for the turbo loop stays a *swept* parameter tied to
Doppler coherence time (design.md §7 Phase 2.4) — not fixed here.
"""

from __future__ import annotations

from .bp_decoder import BPDecoder, DecodeOutput
from .gf2 import gf2_rank, systematic_generator
from .ldpc import LDPCCode, expand_base_matrix

__all__ = [
    "LDPCCode",
    "expand_base_matrix",
    "BPDecoder",
    "DecodeOutput",
    "systematic_generator",
    "gf2_rank",
]
