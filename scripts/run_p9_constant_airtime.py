#!/usr/bin/env python3
"""P9 at CONSTANT AIRTIME: order x block x code inside the 64 s cap, like-for-like against rung 6.

Why this exists
---------------
WS-P **P9** (`docs/reference/prd_p9_airtime_for_depth.md`) established that slowing the keying
clock at a fixed block keeps Eb/N0 (+0.23 dB for 2 dB of depth at 972 bits) where repetition
does not, and that the 64 s cap binds after ONE halving at 972 bits while FST4 carries 77 bits in
every one of its seven rows. Its own next step, verbatim: *"order vs rate at CONSTANT airtime,
>=64 seeds with bisection not a first-failure walk, then the like-for-like question against
rung 6."* Three measurements on that row were discarded and are NOT repeated here:

1. a harness swept ``rung_config(7)``'s ``message_len=96`` while the rung flies k=972 -- every
   arm here declares its block explicitly, and the run is GATED on reproducing rung 7's
   published -11.0 dB crossing AND rung 6's -20.0 dB crossing before any other number is read;
2. a sweep halved ``payload_baud`` leaving ``payload_tone_spacing`` fixed -- every arm here keys
   its tones at exactly 1/T (``spacing = fs/sps``), the orthogonality minimum, so each arm is
   the same waveform at a different clock and not a different comb;
3. an order comparison at fixed baud that was an AIRTIME comparison (m=32/8/2 at 41.6/66.9/196 s)
   -- every arm in a family here keys the SAME payload airtime, so at a fixed block the energy
   per information bit is identical across arms at any SNR and an arm-to-arm difference is the
   waveform, not the budget.

What is held, what moves
------------------------
Held on every arm: the shipped L192 m=2 acquisition preamble at pre-baud 4000/168 (the only
component in this project with `real-HF` evidence; an ``L384`` variant exists for the
acquisition-ceiling question and says so in its key), ``ccir_moderate`` with the crawl surface's
own 8 Hz dial offset, 1.0 s of lead and 0.5 s of tail noise around the burst (the surface's own
framing), own acquisition, never genie timing.

Two airtime families, both at k=96 (rung 6's block, so ONE payload byte per frame under the v4
header -- `arq.frame.Frame.max_payload_bytes`):

* ``r18air`` -- rung 6's own 37.44 s payload / 45.80 s key-down. Any arm deeper than the
  shipped m=2 R3 geometry at 128 paired seeds beats rung 6 like-for-like: same block, same
  airtime, same payload bytes per keyed second, deeper floor.
* ``cap96`` -- 55.0 s payload / 63.4 s key-down, the 64 s cap
  (`arq.phy.MAX_ROBUST_FRAME_AIRTIME_S`). The deepest floor a 96-bit block reaches inside the
  cap; 1.67 dB more energy per bit than ``r18air``.

Then the block-size axis at the cap: ``cap77`` (FST4's 77 bits -- ZERO payload bytes under the
v4 header, so it answers "how deep" and not "how much"), ``cap192`` (13 payload bytes),
``cap972`` (rung 7's block, 110 bytes), and ``ldpc`` -- the (240,100) QC-LDPC
`fec.qc_ldpc.make_qc_ldpc(rate="5/12", z=10, n_blocks=24)` (FST4's block and rate, P9's
"missing" code) as the payload code behind the same preamble, at both airtimes. k=100 also
carries exactly one payload byte, so the ``ldpc-r18air`` arms are like-for-like with rung 6.

Within a family, the arms are an (order m, repetition R) grid. At fixed k, code and airtime,
``n_symbols = n_coded(k, code) * R / log2(m)`` and the symbol period follows, so the grid is a
grid of symbol durations per order -- which is the interaction P10 measured and could not
explain (optimum order falling with rate; m>=8 failing outright at 4 bps).

Threshold method
----------------
Bisection on SNR@4k to 0.5 dB, ``--seeds`` (default 64) at EVERY evaluated point, with a
contiguous-pass rule (the floor is the deepest point of the passing run that reaches down
from the top, so one lucky deep point below a failing one is never a floor). Every arm in the
run advances one point per round so the pool stays full. ``--leg confirm`` re-measures the
decision points at 128 paired seeds with an exact McNemar test against the reference arm.
P(acquire) -- the preamble timing landing within a quarter preamble symbol of the truth -- is
reported beside P(decode) at every point (T7's split), so an acquisition-limited floor is
visible as such.

FALSIFIERS, WRITTEN BEFORE THE SWEEP
------------------------------------
* **F0 (gate).** ``cal-r19`` must cross FER 0.10 within 0.75 dB of the published -11.1 dB and
  ``cal-r18`` within 0.75 dB of the published -20.3 dB (`arq.fer_surface_crawl`, moderate).
  Otherwise the harness is not validated and no other number from it means anything.
* **F1 (order at rung 6's own airtime).** If no ``r18air`` arm is deeper than ``cal-r18`` by
  >= 0.5 dB with McNemar p < 0.05 at 128 paired seeds, rung 6's m=2 R3 geometry is already at
  this family's optimum at -20 dB, the order lever is dead there, and P10's "binary wins at
  4 bps" generalises to the whole block-and-airtime point.
* **F2 (the cap).** If no arm with k >= 96 reaches FER <= 0.10 at <= -21.0 dB@4k inside 64 s --
  a full dB deeper than rung 6, which is less than the 1.67 dB its extra energy predicts at
  constant efficiency -- then the cap buys no depth beyond what rung 6 already has, and the
  like-for-like verdict is: rung 6 stands.
* **F3 (block size).** ``cap77`` carries 0.96 dB more energy per bit than ``cap96``. If its
  best arm is not deeper than ``cap96``'s best by MORE than that, a short block buys nothing
  beyond energy per bit, and FST4's 77 bits is not what buys its 23 dB span.
* **F4 (the code).** If the (240,100) LDPC arms are not within 1 dB of the k9_r13 arms at the
  same (m, R, airtime), the base code is not what separates this family from FST4's ~4.2 dB
  Eb/N0.
* **F5 (acquisition ceiling).** If P(acquire) at the deepest floors falls below 0.9 while
  P(decode | acquire) stays above 0.9, the floor is the PREAMBLE's, not the payload's, and the
  ``L384`` arm must recover it; if it does not, the preamble bounds depth inside the cap.

Evidence class: ``passband-sim`` (real generated audio through a Watterson channel, own
acquisition). Never an on-air number. No ladder change is proposed by this script.

Usage::

    python scripts/run_p9_constant_airtime.py --leg geometry
    python scripts/run_p9_constant_airtime.py --leg sanity    --seeds 16 --jobs 3
    python scripts/run_p9_constant_airtime.py --leg calibrate --seeds 64 --jobs 3
    python scripts/run_p9_constant_airtime.py --leg bisect --family r18air --seeds 64 --jobs 3
    python scripts/run_p9_constant_airtime.py --leg confirm --arm cal-r18 --arm r18air-m4-R3 \\
        --snrs -20 -20.5 -21 -21.5 --seeds 128 --ref cal-r18
    python scripts/run_p9_constant_airtime.py --leg bandwidth
    python scripts/run_p9_constant_airtime.py --leg report
"""

from __future__ import annotations

import os

# BLAS threads pinned BEFORE numpy (CLAUDE.md): the pool fans out with multiprocessing and
# NumPy would otherwise start its own thread pool inside every worker.
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import argparse  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import multiprocessing as mp  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from dataclasses import asdict, dataclass, replace  # noqa: E402
from functools import partial  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arq.frame import Frame, max_data_payload_bytes  # noqa: E402
from arq.phy import MAX_ROBUST_FRAME_AIRTIME_S  # noqa: E402
from channel_sim.profiles import compose, dial_offset_hz, make_profile  # noqa: E402
from fec.bp_decoder import BPDecoder  # noqa: E402
from fec.convolutional import ConvCode  # noqa: E402
from fec.interleaver import Interleaver  # noqa: E402
from fec.qc_ldpc import make_qc_ldpc  # noqa: E402
from modem.fsk_floor import NoncoherentFSK  # noqa: E402
from modem.split_baud import SplitBaudConfig, SplitBaudLink, rung_config  # noqa: E402
from modem.spectrum import occupied_bandwidth  # noqa: E402

PROFILE = "ccir_moderate"
FS = 4000.0
CFO_HZ = 8.0                 # the crawl surface's own dial offset (run_crawl_fer_surface.py)
LEAD_NOISE_S = 1.0           # noise before the burst, as the surface frames it
TAIL_NOISE_S = 0.5
GATE_FER = 0.10
SANITY_SNR_DB = 10.0
PRE_SPS = 168                # the fs=4000 rung's drift-free preamble sps
PRE_BAUD = FS / PRE_SPS      # 23.8095... -- pinned, every arm keys the shipped preamble
F0_HZ = 300.0
PRE_SPACING_HZ = 120.0
MIN_DB, MAX_DB = -32.0, -6.0
STEP_DB = 0.5

#: Published crossings on `ccir_moderate` (`arq.fer_surface_crawl`, 400 blocks/point): rung 7
#: 0.080 at -11.0 / 0.160 at -11.5 -> -11.1; rung 6 0.065 at -20.0 / 0.1275 at -20.5 -> -20.3.
PUBLISHED_CROSSING_DB = {"cal-r19": -11.1, "cal-r18": -20.3}
CALIBRATION_TOL_DB = 0.75

#: Rung 6's own payload airtime (936 symbols x 160 sps / 4000) and the cap family's.
R18_PAYLOAD_S = 936 * 160 / FS          # 37.44 s -> 45.804 s key-down
# Rung 6's payload before its 2026-10-02 P9 re-point (binary, 25 baud, repeat 3, shipped comb):
# the geometry every P9 calibration and "r18air" comparison was measured against.
LEGACY_R18_PAYLOAD = dict(payload_baud=25.0, repeat=3, payload_m=None,
                          payload_tone_spacing=None, payload_f0=None)
CAP_PAYLOAD_S = 55.0                    # -> 63.36 s key-down at L192, inside the 64 s cap
CAP_PAYLOAD_S_L384 = CAP_PAYLOAD_S - 192 * PRE_SPS / FS   # the longer preamble is paid for
LDPC_CODE = dict(rate="5/12", z=10, n_blocks=24)          # (240,100), FST4's block and rate

RESULTS_DIR = Path(__file__).resolve().parents[1] / "results" / "p9_constant_airtime"


# =========================================================================== #
# The (240,100) LDPC payload behind the split-baud preamble.
# =========================================================================== #
class LdpcPayload:
    """A `modem.conv_floor_link.ConvFloorLink`-shaped payload with an LDPC base code.

    Same chain as `modem.floor_link.FloorLink` (encode, repeat, interleave, M-FSK; energy
    LLRs, de-interleave, soft-combine, BP decode) on an arbitrary `fec.ldpc.LDPCCode` instead
    of the fixed 802.11n one, exposing exactly the attributes `SplitBaudLink` reads off its
    payload. Harness-local and default-unused: nothing on the ladder builds one.
    """

    def __init__(self, code, m: int, baud: float, fs: float, f0: float, tone_spacing: float,
                 repeat: int, soft: str = "full", interleaver_seed: int = 99):
        self.code = code
        self.repeat = int(repeat)
        self.soft = soft
        self.fsk = NoncoherentFSK(baud=baud, fs=fs, f0=f0, tone_spacing=tone_spacing, m=m)
        self.dec = BPDecoder(code.H, max_iter=50, method="sumproduct")
        self._n_coded = code.n * self.repeat
        self._il = Interleaver(self._n_coded, seed=interleaver_seed)

    @property
    def message_bits(self) -> int:
        return int(self.code.k)

    @property
    def info_bps(self) -> float:
        return (self.fsk.effective_baud * self.fsk.bits_per_symbol
                * self.code.k / self._n_coded)

    @property
    def n_symbols(self) -> int:
        return int(np.ceil(self._n_coded / self.fsk.bits_per_symbol))

    def transmitted_bits(self, message: np.ndarray) -> np.ndarray:
        message = np.asarray(message, dtype=int)
        if message.size != self.code.k:
            raise ValueError(f"message must be {self.code.k} bits, got {message.size}")
        coded = self.code.encode(message).astype(int)
        return self._il.interleave(np.repeat(coded, self.repeat))

    def modulate(self, message: np.ndarray) -> np.ndarray:
        return self.fsk.modulate(self.transmitted_bits(message))

    def symbol_tones(self, message: np.ndarray) -> np.ndarray:
        return self.fsk.symbol_indices(self.transmitted_bits(message))

    def coded_llr(self, rx: np.ndarray, noise_var: float) -> np.ndarray:
        llr_tx = self.fsk.demodulate_llr(rx, self._n_coded, noise_var, soft=self.soft)
        return self._il.deinterleave(llr_tx).reshape(self.code.n, self.repeat).sum(axis=1)

    def decode_llr(self, llr: np.ndarray, known=None) -> np.ndarray:
        if known is not None:
            raise NotImplementedError("a-priori decoding is not wired for the LDPC payload")
        out = self.dec.decode(np.asarray(llr, dtype=float))
        # `message_bits` extracts `info_cols` -- the generator is NOT systematic in the first
        # k positions (the harness error `short_ldpc_exists_2026-09-23.md` records).
        return np.asarray(self.code.message_bits(out.bits)).astype(int)

    def demodulate(self, rx: np.ndarray, noise_var: float, known=None) -> np.ndarray:
        return self.decode_llr(self.coded_llr(rx, noise_var), known=known)

    def noise_var_for_snr4k(self, snr4k_db: float, signal_power: float = 1.0) -> float:
        return self.fsk.noise_var_for_snr4k(snr4k_db, signal_power)


class SplitBaudLdpcLink(SplitBaudLink):
    """`SplitBaudLink` with its convolutional payload swapped for an `LdpcPayload`.

    The preamble, the acquirer, the two-baud handoff, the noise measurement and the in-burst
    SNR are the shipped ones, untouched; only the object behind ``self.payload`` differs.
    """

    def __init__(self, config: SplitBaudConfig, code):
        super().__init__(config)
        self.payload = LdpcPayload(
            code, m=self.payload_m, baud=config.payload_baud, fs=config.fs,
            f0=self.payload_f0, tone_spacing=self.payload_tone_spacing,
            repeat=config.repeat, soft=config.soft)
        self.fsk = self.payload.fsk


_LDPC = None


def ldpc_code():
    global _LDPC
    if _LDPC is None:
        _LDPC = make_qc_ldpc(**LDPC_CODE)
        assert (_LDPC.n, _LDPC.k) == (240, 100), (_LDPC.n, _LDPC.k)
    return _LDPC


# =========================================================================== #
# Arms.
# =========================================================================== #
@dataclass(frozen=True)
class Arm:
    """One payload geometry behind the shipped preamble, sized to a payload airtime.

    ``sps`` is derived, not named: ``floor(payload_s * fs / n_symbols)``, so every arm in a
    family keys within one symbol of the same airtime and the tone spacing is exactly 1/T.
    ``exact_rung`` builds a calibration arm byte-for-byte from `rung_config` instead.
    """

    key: str
    family: str
    k: int
    code: str            # "k9_r13" | "k7_r14" | "ldpc240_100"
    m: int
    repeat: int
    payload_s: float
    preamble_len: int = 192
    exact_rung: int | None = None

    @property
    def is_ldpc(self) -> bool:
        return self.code.startswith("ldpc")

    @property
    def n_coded(self) -> int:
        if self.is_ldpc:
            return 240 * self.repeat
        return ConvCode.named(self.code).encoded_len(self.k) * self.repeat

    @property
    def n_symbols(self) -> int:
        return int(math.ceil(self.n_coded / math.log2(self.m)))

    @property
    def sps(self) -> int:
        return int(math.floor(self.payload_s * FS / self.n_symbols))

    @property
    def baud(self) -> float:
        return FS / self.sps

    @property
    def f0(self) -> float:
        """Phase-continuous lowest tone: the first whole number of cycles per symbol >= 300 Hz."""
        return float(math.ceil(F0_HZ / self.baud) * self.baud)

    @property
    def symbol_ms(self) -> float:
        return 1000.0 * self.sps / FS

    @property
    def payload_bytes(self) -> int:
        """Payload bytes one DATA frame carries in this block (the compact frame on k = 96; frame v7)."""
        return max_data_payload_bytes(self.k, compact=True)


def _family(name: str, k: int, payload_s: float, grid: list[tuple[int, int]],
            code: str = "k9_r13", preamble_len: int = 192, tag: str = "") -> list[Arm]:
    return [Arm(f"{name}-{tag}m{m}-R{r}", name, k, code, m, r, payload_s, preamble_len)
            for m, r in grid]


#: The calibration arms: the shipped rungs, built from `rung_config`, and nothing else.
CAL_ARMS = (
    Arm("cal-r19", "cal", 972, "k9_r13", 32, 1, 588 * 117 / FS, exact_rung=7),
    Arm("cal-r18", "cal", 96, "k9_r13", 2, 3, R18_PAYLOAD_S, exact_rung=6),
)

#: Rung 6's own airtime, k=96: the (order, repetition) grid, plus the k7_r14 code.
R18AIR_ARMS = tuple(
    _family("r18air", 96, R18_PAYLOAD_S,
            [(2, 1), (2, 3), (2, 6), (4, 1), (4, 3), (4, 6), (8, 2), (8, 4), (8, 8),
             (16, 2), (16, 4), (16, 8), (32, 4), (32, 8), (32, 16)])
    + _family("r18air", 96, R18_PAYLOAD_S, [(2, 3), (4, 3), (8, 4)], code="k7_r14", tag="r14-")
)

#: The 64 s cap, k=96.
CAP96_ARMS = tuple(
    _family("cap96", 96, CAP_PAYLOAD_S,
            [(2, 2), (2, 4), (4, 2), (4, 4), (8, 4), (8, 8), (16, 4), (16, 8), (32, 8), (32, 16)])
    + _family("cap96", 96, CAP_PAYLOAD_S, [(2, 4), (4, 4)], code="k7_r14", tag="r14-")
    # The acquisition-ceiling question (F5): a twice-as-long preamble paid for out of the
    # payload airtime, on the two shapes P10 found best at the deep end.
    + _family("cap96", 96, CAP_PAYLOAD_S_L384, [(2, 4), (4, 4)], preamble_len=384, tag="L384-")
)

#: FST4's block, the cap. Zero payload bytes under v4 -- a "how deep", not a "how much".
CAP77_ARMS = tuple(_family("cap77", 77, CAP_PAYLOAD_S, [(2, 4), (4, 4), (8, 8), (16, 8)]))

#: Twice rung 6's block (13 payload bytes), the cap.
CAP192_ARMS = tuple(_family("cap192", 192, CAP_PAYLOAD_S,
                            [(2, 2), (4, 2), (8, 4), (16, 4), (32, 8)]))

#: Rung 7's block (110 payload bytes), the cap. m32 R1 is rung 7's own geometry slowed
#: 3.2x, the P9 mechanism continued past the halving the cap allowed.
CAP972_ARMS = tuple(_family("cap972", 972, CAP_PAYLOAD_S, [(32, 1), (16, 1), (8, 1)]))

#: The (240,100) QC-LDPC payload, at both airtimes.
LDPC_ARMS = tuple(
    _family("ldpc", 100, R18_PAYLOAD_S, [(2, 3), (4, 3), (8, 4)], code="ldpc240_100",
            tag="r18air-")
    + _family("ldpc", 100, CAP_PAYLOAD_S, [(2, 4), (4, 4), (8, 4), (8, 8), (16, 8)],
              code="ldpc240_100", tag="cap-")
)

#: Added after round 1 of the first bisection showed every L192 arm's FER at -21/-22 dB tracking
#: 1 - P(acquire) almost one for one while both L384 arms sat at FER 0.000 / P(acq) 1.00: the
#: preamble, not the payload, is the ceiling. The like-for-like test that follows is a longer
#: preamble at rung 6's OWN key-down, paid for out of the payload (same block, same airtime,
#: same payload bytes per keyed second), plus the length scaling at the cap and on the other
#: blocks. Family "pre".
R18_PAYLOAD_S_L384 = R18_PAYLOAD_S - 192 * PRE_SPS / FS       # 29.376 s payload, 45.80 s key-down
R18_PAYLOAD_S_L288 = R18_PAYLOAD_S - 96 * PRE_SPS / FS
CAP_PAYLOAD_S_L576 = CAP_PAYLOAD_S - 384 * PRE_SPS / FS
PRE_ARMS = tuple(
    _family("pre", 96, R18_PAYLOAD_S_L384, [(2, 3), (4, 3), (4, 1), (8, 2)],
            preamble_len=384, tag="r18air-L384-")
    + _family("pre", 96, R18_PAYLOAD_S_L288, [(4, 3)], preamble_len=288, tag="r18air-L288-")
    + _family("pre", 96, CAP_PAYLOAD_S_L576, [(4, 4), (2, 4)], preamble_len=576, tag="cap96-L576-")
    + _family("pre", 96, CAP_PAYLOAD_S_L384, [(8, 4)], preamble_len=384, tag="cap96-L384-")
    + _family("pre", 77, CAP_PAYLOAD_S_L384, [(4, 4)], preamble_len=384, tag="cap77-L384-")
    + _family("pre", 192, CAP_PAYLOAD_S_L384, [(4, 2)], preamble_len=384, tag="cap192-L384-")
    + _family("pre", 100, CAP_PAYLOAD_S_L384, [(4, 4)], code="ldpc240_100", preamble_len=384,
              tag="ldpc-cap-L384-")
)

#: Ladder consistency programme step 5 (2026-10-11): rung 5 onto the 1/T comb. Rung 5 is the one
#: data rung still on the original 120 Hz phase-stepping BFSK payload (936 symbols at 50 Bd, R3,
#: 18.72 s for 96 bits, 5.13 bps, measured floor -17.5 dB@4k); rung 6's P9 re-point moved it from
#: the same payload to the comb. Two families behind the shipped L192 preamble, k = 96, k9_r13:
#: "r17air" at rung 5's own payload airtime (how much deeper does the comb go at the same rate?)
#: and "t10" at half of it (~10.2 bps, the engineered-ladder PRD's T10: twice the rate at rung 5's
#: floor). Falsifier, written before the run: rung 5 is re-pointed only if a "t10" arm crosses
#: FER <= 0.10 at or below -17.5 dB@4k (confirmed at 128 paired seeds against `cal-r17`), or,
#: failing that, an "r17air" arm is >= 1.0 dB deeper than `cal-r17` with McNemar p < 0.05; and
#: its -26 dB width is no wider than rung 4's 619 Hz (the robust width rule: no wider as it
#: descends, Mercury's narrowing). Otherwise rung 5 stays as it is.
R17_PAYLOAD_S = 936 * 80 / FS           # 18.72 s -> 27.08 s key-down
CAL17_ARMS = (Arm("cal-r17", "cal17", 96, "k9_r13", 2, 3, R17_PAYLOAD_S, exact_rung=5),)
R17AIR_ARMS = tuple(_family("r17air", 96, R17_PAYLOAD_S,
                            [(4, 2), (8, 2), (8, 4), (16, 2), (16, 4), (32, 4)]))
T10_ARMS = tuple(_family("t10", 96, R17_PAYLOAD_S / 2,
                         [(4, 1), (8, 1), (8, 2), (16, 1), (16, 2), (32, 2)]))

FAMILIES: dict[str, tuple[Arm, ...]] = {
    "cal": CAL_ARMS, "r18air": R18AIR_ARMS, "cap96": CAP96_ARMS, "cap77": CAP77_ARMS,
    "cap192": CAP192_ARMS, "cap972": CAP972_ARMS, "ldpc": LDPC_ARMS, "pre": PRE_ARMS,
    "cal17": CAL17_ARMS, "r17air": R17AIR_ARMS, "t10": T10_ARMS,
}
ARMS: tuple[Arm, ...] = tuple(a for fam in FAMILIES.values() for a in fam)
ARMS_BY_KEY: dict[str, Arm] = {a.key: a for a in ARMS}
assert len(ARMS_BY_KEY) == len(ARMS), "duplicate arm key"

#: Where each family's bisection starts: the depth the family is asked about.
START_DB = {"cal17": -17.0, "r17air": -18.0, "t10": -16.0,
            "cal": -20.0, "r18air": -20.0, "cap96": -21.0, "cap77": -22.0,
            "cap192": -19.0, "cap972": -14.0, "ldpc": -20.0, "pre": -22.0}
START_DB_BY_KEY = {"cal-r19": -11.0}


def build(a: Arm) -> SplitBaudLink:
    """Arm -> link. Everything not named in `Arm` is the shipped split-baud geometry."""
    if a.exact_rung is not None:
        # The rung AS P9 MEASURED IT: at the arm's preamble (L192), not whatever the rung ships
        # today -- rung 6 moved to L384 on the 2026-09-28 owner gate, and without this the
        # calibration arm would silently become a different waveform from the published one.
        cfg = replace(rung_config(a.exact_rung, message_len=a.k, fs=FS),
                      preamble_len=a.preamble_len)
        if a.exact_rung == 6:
            # ...and at its PAYLOAD as P9 measured it: rung 6 was re-pointed at P9's own m=8 R2
            # arm on 2026-10-02, so `rung_config(18)` is no longer the calibration reference.
            cfg = replace(cfg, **LEGACY_R18_PAYLOAD)
        return SplitBaudLink(cfg)
    cfg = SplitBaudConfig(
        message_len=a.k, payload_baud=a.baud, repeat=a.repeat,
        conv_code="k9_r13" if a.is_ldpc else a.code,
        payload_m=a.m, payload_tone_spacing=a.baud, payload_f0=a.f0, fs=FS,
        m=2, preamble_len=a.preamble_len, pre_baud=PRE_BAUD, f0=F0_HZ,
        tone_spacing=PRE_SPACING_HZ)
    if a.is_ldpc:
        return SplitBaudLdpcLink(cfg, ldpc_code())
    return SplitBaudLink(cfg)


def arms_for(families: list[str] | None, keys: list[str] | None) -> list[Arm]:
    out: list[Arm] = []
    for f in families or []:
        if f not in FAMILIES:
            raise SystemExit(f"unknown family {f!r}; have {sorted(FAMILIES)}")
        out += list(FAMILIES[f])
    for k in keys or []:
        if k not in ARMS_BY_KEY:
            raise SystemExit(f"unknown arm {k!r}")
        if ARMS_BY_KEY[k] not in out:
            out.append(ARMS_BY_KEY[k])
    return out or list(ARMS)


# =========================================================================== #
# One trial. Paired seeds: the seed index fixes the message and the fade, so arm A and
# arm B at the same (snr, seed) see the same bits and the same channel realisation.
# =========================================================================== #
def _channel(snr: float, seed: int):
    """Exactly `scripts/run_crawl_fer_surface.py::_channel` for the fading profile."""
    base = make_profile(PROFILE, FS, snr4k_db=snr, seed=seed, single_shot=True)
    return compose(base, partial(dial_offset_hz, fs=FS, offset_hz=CFO_HZ))


_LINKS: dict[str, SplitBaudLink] = {}


def _link(key: str) -> SplitBaudLink:
    L = _LINKS.get(key)
    if L is None:
        L = _LINKS[key] = build(ARMS_BY_KEY[key])
    return L


def _trial(job: tuple[str, float, int]) -> tuple:
    key, snr, seed = job
    link = _link(key)
    msg = np.random.default_rng(7000 + seed).integers(0, 2, link.message_bits)
    x = np.concatenate([np.zeros(int(LEAD_NOISE_S * FS)), link.transmit(msg),
                        np.zeros(int(TAIL_NOISE_S * FS))])
    # No try/except: an API error must surface as an error, never as a frame error
    # (CLAUDE.md, "never trust a harness that has not decoded a known-good input").
    y = _channel(snr, 100 + seed)(x)
    decoded, info = link.receive(y)
    truth = int(round((LEAD_NOISE_S + link.cfg.lead_silence_s) * FS))
    terr = int(info.timing) - truth
    acq_ok = int(abs(terr) <= link._pre_fsk.sps // 4)
    fe = int(decoded.size != msg.size or bool(np.any(decoded != msg)))
    return key, float(snr), int(seed), fe, terr, acq_ok, float(info.metric)


def run_points(jobs: list, n_jobs: int) -> list[tuple]:
    """Fan the trials out; the pool is terminated by handle on every exit path."""
    if n_jobs <= 1:
        return [_trial(j) for j in jobs]
    pool = mp.Pool(n_jobs)
    try:
        return pool.map(_trial, jobs, chunksize=max(1, min(8, len(jobs) // (4 * n_jobs) or 1)))
    finally:
        pool.terminate()
        pool.join()


def aggregate(results: list[tuple]) -> dict[tuple[str, float], dict]:
    agg: dict[tuple[str, float], dict] = {}
    for key, snr, seed, fe, terr, acq, metric in results:
        a = agg.setdefault((key, snr), {"n": 0, "fe": 0, "acq": 0, "fe_given_acq": 0,
                                        "terr": [], "err_by_seed": {}})
        a["n"] += 1
        a["fe"] += fe
        a["acq"] += acq
        a["fe_given_acq"] += fe * acq
        a["terr"].append(terr)
        a["err_by_seed"][seed] = fe
    for a in agg.values():
        a["fer"] = a["fe"] / a["n"]
        a["p_acq"] = a["acq"] / a["n"]
        a["p_decode_given_acq"] = (1.0 - a["fe_given_acq"] / a["acq"]) if a["acq"] else None
        a["timing_err_median"] = float(np.median(a["terr"]))
        del a["terr"]
    return agg


def ebn0_db(k: int, payload_s: float, snr4k_db: float) -> float:
    """Eb/N0 at an SNR referenced to 4 kHz, on the PAYLOAD info rate (k / payload seconds --
    the repo's convention, `ConvFloorLink.info_bps`, preamble excluded)."""
    return snr4k_db + 10.0 * math.log10(4000.0 * payload_s / k)


def capacity_bps(snr4k_db: float, bw_hz: float) -> float:
    """Shannon capacity in ``bw_hz`` at an SNR referenced to 4 kHz (`run_ladder_profile`)."""
    s = 10.0 ** (snr4k_db / 10.0) * (4000.0 / bw_hz)
    return bw_hz * math.log2(1.0 + s)


# =========================================================================== #
# Bisection with a contiguous-pass rule.
# =========================================================================== #
def next_point(evaluated: dict[float, float], start: float) -> float | None:
    """The next SNR to evaluate for one arm, or None when the arm is resolved.

    ``evaluated`` maps SNR -> FER. Rules: nothing yet -> ``start``; the top point fails ->
    step up 2 dB (to `MAX_DB`); otherwise walk the contiguous passing run down from the top to
    its deepest point ``fp``; no failing point below it -> step down 2 dB (to `MIN_DB`); else
    bisect between ``fp`` and the nearest failing point below until they are `STEP_DB` apart.
    """
    if not evaluated:
        return start
    pts = sorted(evaluated, reverse=True)
    if evaluated[pts[0]] > GATE_FER:
        return None if pts[0] >= MAX_DB else min(pts[0] + 2.0, MAX_DB)
    fp = pts[0]
    for s in pts[1:]:
        if evaluated[s] <= GATE_FER:
            fp = s
        else:
            break
    below = [s for s in pts if s < fp and evaluated[s] > GATE_FER]
    if not below:
        return None if fp <= MIN_DB else max(fp - 2.0, MIN_DB)
    ff = max(below)
    if fp - ff <= STEP_DB + 1e-9:
        return None
    mid = round((fp + ff) / 2.0 / STEP_DB) * STEP_DB
    if not (ff < mid < fp):
        return None
    return float(mid)


def floor_of(evaluated: dict[float, float]) -> tuple[float | None, float | None, float | None]:
    """(deepest contiguous passing SNR, nearest failing SNR below it, interpolated crossing)."""
    if not evaluated:
        return None, None, None
    pts = sorted(evaluated, reverse=True)
    if evaluated[pts[0]] > GATE_FER:
        return None, pts[0], None
    fp = pts[0]
    for s in pts[1:]:
        if evaluated[s] <= GATE_FER:
            fp = s
        else:
            break
    below = [s for s in pts if s < fp and evaluated[s] > GATE_FER]
    ff = max(below) if below else None
    cross = None
    if ff is not None and evaluated[ff] > evaluated[fp]:
        cross = fp + (ff - fp) * (GATE_FER - evaluated[fp]) / (evaluated[ff] - evaluated[fp])
    return fp, ff, cross


def leg_bisect(arms: list[Arm], seeds: int, n_jobs: int, out: Path, resume: bool) -> dict:
    state: dict = {"seeds": seeds, "profile": PROFILE, "arms": {}}
    if resume and out.exists():
        state = json.loads(out.read_text())
        assert state["seeds"] == seeds, "resume with the seed count the checkpoint was made at"
    for a in arms:
        state["arms"].setdefault(a.key, {"points": {}})
    t0 = time.time()
    rnd = 0
    while True:
        todo = []
        for a in arms:
            ev = {float(s): p["fer"] for s, p in state["arms"][a.key]["points"].items()}
            nxt = next_point(ev, START_DB_BY_KEY.get(a.key, START_DB[a.family]))
            if nxt is not None:
                todo += [(a.key, nxt, s) for s in range(seeds)]
        if not todo:
            break
        rnd += 1
        n_arms = len({j[0] for j in todo})
        print(f"round {rnd}: {n_arms} arms x {seeds} seeds = {len(todo)} trials ...",
              flush=True)
        agg = aggregate(run_points(todo, n_jobs))
        for (key, snr), v in agg.items():
            state["arms"][key]["points"][f"{snr:g}"] = {
                "fer": v["fer"], "n": v["n"], "p_acq": v["p_acq"],
                "p_decode_given_acq": v["p_decode_given_acq"],
                "timing_err_median": v["timing_err_median"],
                "err_by_seed": [v["err_by_seed"][s] for s in range(seeds)]}
            print(f"  {key:>22} {snr:+6.1f} dB  FER {v['fer']:.3f}  P(acq) {v['p_acq']:.2f}",
                  flush=True)
        state["wall_s"] = round(time.time() - t0, 1)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(state, indent=1))
    for a in arms:
        ev = {float(s): p["fer"] for s, p in state["arms"][a.key]["points"].items()}
        fp, ff, cross = floor_of(ev)
        state["arms"][a.key].update({"floor_db": fp, "fail_db": ff,
                                     "crossing_db": None if cross is None else round(cross, 2)})
    out.write_text(json.dumps(state, indent=1))
    return state


# =========================================================================== #
# Other legs.
# =========================================================================== #
def leg_geometry(arms: list[Arm]) -> dict:
    """Rate, airtime, comb and preamble invariants, computed from the BUILT links."""
    ref = build(CAL_ARMS[1])
    rows = []
    for a in arms:
        link = build(a)
        fsk = link.fsk
        gram = np.abs(fsk._tones @ fsk._tones.conj().T) / fsk.sps
        off = float(np.abs(gram - np.eye(fsk.m)).max())
        pre_same = bool(link.effective_pre_baud == ref.effective_pre_baud
                        and link._pre_fsk.m == 2 and link._pre_fsk.tone_spacing == 120.0
                        and (a.preamble_len != 192 or np.array_equal(link.pattern, ref.pattern)))
        rows.append({
            "key": a.key, "family": a.family, "k": a.k, "code": a.code, "m": a.m,
            "repeat": a.repeat, "preamble_len": a.preamble_len,
            "n_symbols": link.n_symbols, "sps": fsk.sps, "baud": round(fsk.effective_baud, 4),
            "symbol_ms": round(1000.0 * fsk.sps / FS, 1),
            "spacing_hz": round(fsk.tone_spacing, 4),
            "spacing_over_1_over_T": round(fsk.tone_spacing / fsk.effective_baud, 4),
            "f0_hz": round(float(fsk.tone_hz[0]), 3), "top_tone_hz": round(float(fsk.tone_hz[-1]), 1),
            "inside_nyquist": bool(fsk.tone_hz[-1] < FS / 2),
            "max_offdiag": round(off, 9), "orthogonal": bool(off < 1e-9),
            "info_bps": round(link.info_bps, 3),
            "payload_s": round(link.payload_samples / FS, 3),
            "airtime_s": round(link.total_airtime_s, 3),
            "under_cap": bool(link.total_airtime_s <= MAX_ROBUST_FRAME_AIRTIME_S),
            "payload_bytes": a.payload_bytes,
            "preamble_bit_identical_to_shipped": pre_same,
            "acq_timing_grid_drift_samples": link.acq_timing_grid_drift_samples,
        })
    return {"leg": "geometry", "rows": rows,
            "all_under_cap": all(r["under_cap"] for r in rows),
            "all_orthogonal": all(r["orthogonal"] for r in rows),
            "all_inside_nyquist": all(r["inside_nyquist"] for r in rows),
            "all_preambles_shipped": all(r["preamble_bit_identical_to_shipped"] for r in rows)}


def leg_sanity(arms: list[Arm], seeds: int, n_jobs: int) -> dict:
    """Every arm decodes a known-good input at +10 dB@4k BEFORE any other number is read."""
    jobs = [(a.key, SANITY_SNR_DB, s) for a in arms for s in range(seeds)]
    agg = aggregate(run_points(jobs, n_jobs))
    rows = {a.key: {"fer": agg[(a.key, SANITY_SNR_DB)]["fer"],
                    "p_acq": agg[(a.key, SANITY_SNR_DB)]["p_acq"]} for a in arms}
    bad = {k: v for k, v in rows.items() if v["fer"] > 0.0}
    return {"leg": "sanity", "snr4k_db": SANITY_SNR_DB, "seeds": seeds, "rows": rows,
            "pass": not bad, "failed_arms": bad}


def leg_calibrate(seeds: int, n_jobs: int) -> dict:
    """F0: the shipped rungs 7 and 6 reproduce their published crossings, or the run aborts."""
    grid = {"cal-r19": [-10.5, -11.0, -11.5, -12.0], "cal-r18": [-19.5, -20.0, -20.5, -21.0]}
    jobs = [(k, s, i) for k, snrs in grid.items() for s in snrs for i in range(seeds)]
    agg = aggregate(run_points(jobs, n_jobs))
    res = {"leg": "calibrate", "seeds": seeds, "arms": {}, "pass": True}
    for key, snrs in grid.items():
        fer = {s: agg[(key, s)]["fer"] for s in snrs}
        fp, ff, cross = floor_of(fer)
        pub = PUBLISHED_CROSSING_DB[key]
        ok = cross is not None and abs(cross - pub) <= CALIBRATION_TOL_DB
        res["arms"][key] = {"fer": {f"{s:g}": fer[s] for s in snrs},
                            "p_acq": {f"{s:g}": agg[(key, s)]["p_acq"] for s in snrs},
                            "floor_db": fp, "crossing_db": None if cross is None else round(cross, 2),
                            "published_crossing_db": pub, "pass": ok}
        res["pass"] &= ok
    return res


def _mcnemar(a_err: list[int], b_err: list[int]) -> dict:
    """Exact paired McNemar on two arms' per-seed error flags at one SNR."""
    from scipy.stats import binomtest
    a, b = np.asarray(a_err), np.asarray(b_err)
    n = min(a.size, b.size)
    a, b = a[:n], b[:n]
    bb = int(np.sum((a == 1) & (b == 0)))    # ref failed, arm did not
    cc = int(np.sum((a == 0) & (b == 1)))
    p = 1.0 if bb + cc == 0 else float(binomtest(bb, bb + cc, 0.5).pvalue)
    return {"ref_fail_arm_ok": bb, "ref_ok_arm_fail": cc, "p": p}


def leg_confirm(arms: list[Arm], snrs: list[float], seeds: int, n_jobs: int,
                ref: str | None) -> dict:
    """Decision points at >=128 PAIRED seeds, with McNemar against ``ref``."""
    jobs = [(a.key, s, i) for a in arms for s in snrs for i in range(seeds)]
    agg = aggregate(run_points(jobs, n_jobs))
    rows = {}
    for a in arms:
        rows[a.key] = {}
        for s in snrs:
            v = agg[(a.key, s)]
            row = {"fer": v["fer"], "n": v["n"], "p_acq": v["p_acq"],
                   "p_decode_given_acq": v["p_decode_given_acq"],
                   "err_by_seed": [v["err_by_seed"][i] for i in range(seeds)]}
            if ref and ref != a.key and (ref, s) in agg:
                row["mcnemar_vs_ref"] = _mcnemar(
                    [agg[(ref, s)]["err_by_seed"][i] for i in range(seeds)], row["err_by_seed"])
            rows[a.key][f"{s:g}"] = row
    return {"leg": "confirm", "seeds": seeds, "snrs": snrs, "ref": ref, "rows": rows}


def leg_bandwidth(arms: list[Arm], frames: int = 20) -> dict:
    """-26 dB width of the WHOLE key-down (preamble + payload) over 20 frames at nperseg 8192.

    That is the convention `run_ladder_profile.BW_SPLIT_BAUD_HZ` was measured with, and it
    reproduces it here: rung 6 287.1 Hz (published 287.1), rung 7 1219.7 (published 1219.0).
    A payload-only measurement was tried first and read 15% narrower on both, because the
    preamble's two-tone comb and its splatter are part of the emission and, on the slow narrow
    arms, most of it. Never one keyed burst (the 2026-09-20 error).
    """
    rows = []
    for a in arms:
        link = build(a)
        rng = np.random.default_rng(11)
        need = frames
        audio = np.concatenate([link.transmit(rng.integers(0, 2, link.message_bits))
                                for _ in range(need)])
        bw = occupied_bandwidth(audio, FS, nperseg=8192)
        rows.append({"key": a.key, "frames": need, "bw26_hz": round(bw["bw26_hz"], 1),
                     "bw99_hz": round(bw["bw99_hz"], 1)})
        print(f"  {a.key:>22}  -26 dB {bw['bw26_hz']:7.1f} Hz   99% {bw['bw99_hz']:7.1f} Hz",
              flush=True)
    return {"leg": "bandwidth", "nperseg": 8192, "rows": rows}


def report_rows(bisect_files: list[Path], bandwidth_file: Path | None,
                confirm_files: list[Path] | None = None) -> list[dict]:
    """One row per arm from the bisection checkpoints (+ bandwidth, + confirm overrides)."""
    bw = {}
    if bandwidth_file and bandwidth_file.exists():
        bw = {r["key"]: r for r in json.loads(bandwidth_file.read_text())["rows"]}
    confirmed: dict[str, dict] = {}
    for f in confirm_files or []:
        if f.exists():
            c = json.loads(f.read_text())
            for key, pts in c["rows"].items():
                confirmed.setdefault(key, {}).update(
                    {float(s): v for s, v in pts.items()})
    rows = []
    for f in bisect_files:
        if not f.exists():
            continue
        st = json.loads(f.read_text())
        for key, arm in st["arms"].items():
            a = ARMS_BY_KEY[key]
            link = build(a)
            ev = {float(s): p["fer"] for s, p in arm["points"].items()}
            fp, ff, cross = floor_of(ev)
            # A 128-seed confirm overrides the 64-seed bisection at the points it measured.
            conf = confirmed.get(key, {})
            if conf:
                ev2 = dict(ev)
                ev2.update({s: v["fer"] for s, v in conf.items()})
                fp, ff, cross = floor_of(ev2)
            pt = arm["points"].get(f"{fp:g}") if fp is not None else None
            if fp is not None and fp in conf:
                pt = conf[fp]
            air = link.total_airtime_s
            pay_s = link.payload_samples / FS
            payload_bits = 8 * a.payload_bytes
            row = {"key": key, "family": a.family, "k": a.k, "code": a.code, "m": a.m,
                   "repeat": a.repeat, "preamble_len": a.preamble_len,
                   "symbol_ms": round(1000.0 * link.fsk.sps / FS, 1),
                   "airtime_s": round(air, 2), "block_bps_keydown": round(a.k / air, 3),
                   "payload_bytes": a.payload_bytes,
                   "payload_bps_keydown": round(payload_bits / air, 3),
                   "floor_db": fp, "fail_db": ff,
                   "crossing_db": None if cross is None else round(cross, 2),
                   "fer_at_floor": None if pt is None else pt["fer"],
                   "n_at_floor": None if pt is None else pt["n"],
                   "p_acq_at_floor": None if pt is None else pt["p_acq"],
                   "p_dec_given_acq_at_floor": None if pt is None else pt["p_decode_given_acq"],
                   "ebn0_db": None if fp is None else round(ebn0_db(a.k, pay_s, fp), 2),
                   "bw26_hz": bw.get(key, {}).get("bw26_hz"),
                   "confirmed": bool(conf)}
            if fp is not None and row["bw26_hz"]:
                cap = capacity_bps(fp, row["bw26_hz"])
                row["pct_shannon_block"] = round(100.0 * (a.k / air) / cap, 2)
                row["pct_shannon_payload"] = round(100.0 * (payload_bits / air) / cap, 2)
            rows.append(row)
    return rows


def print_report(rows: list[dict]) -> None:
    print("| arm | k | code | m | R | T_sym ms | key-down s | block bps | payload B | payload bps"
          " | floor dB | FER@floor (n) | P(acq) | crossing | Eb/N0 dB | bw26 Hz | %C block"
          " | %C payload |")
    print("|" + "---|" * 18)
    for r in rows:
        fl = "none" if r["floor_db"] is None else f"{r['floor_db']:+.1f}"
        fer = "-" if r["fer_at_floor"] is None else f"{r['fer_at_floor']:.3f} ({r['n_at_floor']})"
        pa = "-" if r["p_acq_at_floor"] is None else f"{r['p_acq_at_floor']:.2f}"
        cr = "-" if r["crossing_db"] is None else f"{r['crossing_db']:+.2f}"
        eb = "-" if r["ebn0_db"] is None else f"{r['ebn0_db']:.2f}"
        bw = "-" if r["bw26_hz"] is None else f"{r['bw26_hz']:.0f}"
        pb = "-" if "pct_shannon_block" not in r else f"{r['pct_shannon_block']:.2f}"
        pp = "-" if "pct_shannon_payload" not in r else f"{r['pct_shannon_payload']:.2f}"
        print(f"| {r['key']} | {r['k']} | {r['code']} | {r['m']} | {r['repeat']} | "
              f"{r['symbol_ms']} | {r['airtime_s']} | {r['block_bps_keydown']} | "
              f"{r['payload_bytes']} | {r['payload_bps_keydown']} | {fl} | {fer} | {pa} | {cr} | "
              f"{eb} | {bw} | {pb} | {pp} |")


# =========================================================================== #
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--leg", choices=["geometry", "sanity", "calibrate", "bisect", "confirm",
                                      "bandwidth", "report"], default="geometry")
    ap.add_argument("--family", action="append", help="one of " + ", ".join(FAMILIES))
    ap.add_argument("--arm", action="append")
    ap.add_argument("--seeds", type=int, default=64)
    ap.add_argument("--jobs", type=int, default=3,
                    help="worker processes (3: other jobs share the cores, CLAUDE.md)")
    ap.add_argument("--snrs", type=float, nargs="+")
    ap.add_argument("--ref", default="cal-r18", help="confirm: the McNemar reference arm")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--tag", default="", help="bisect: checkpoint file suffix")
    args = ap.parse_args(argv)

    arms = arms_for(args.family, args.arm)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    if args.leg == "geometry":
        res = leg_geometry(arms)
        print(f"{'arm':>22} {'k':>4} {'code':>11} {'m':>3} {'R':>3} {'sps':>5} {'T_sym':>8} "
              f"{'baud':>7} {'top':>7} {'air s':>7} {'B':>3}  cap orth pre")
        for r in res["rows"]:
            print(f"{r['key']:>22} {r['k']:>4} {r['code']:>11} {r['m']:>3} {r['repeat']:>3} "
                  f"{r['sps']:>5} {r['symbol_ms']:>7.1f}ms {r['baud']:>7.2f} {r['top_tone_hz']:>7.1f} "
                  f"{r['airtime_s']:>7.2f} {r['payload_bytes']:>3}  "
                  f"{'ok ' if r['under_cap'] else 'OVER'} "
                  f"{'ok' if r['orthogonal'] else 'NO'}   "
                  f"{'ok' if r['preamble_bit_identical_to_shipped'] else 'NO'}")
        print(f"\nall under cap: {res['all_under_cap']}  all orthogonal: {res['all_orthogonal']}"
              f"  all inside Nyquist: {res['all_inside_nyquist']}  "
              f"all preambles shipped: {res['all_preambles_shipped']}")
    elif args.leg == "sanity":
        res = leg_sanity(arms, args.seeds, args.jobs)
        print(f"sanity at +{SANITY_SNR_DB:.0f} dB@4k, {args.seeds} seeds: "
              f"{'PASS' if res['pass'] else 'FAIL'}")
        for k, v in res["rows"].items():
            print(f"  {k:>22}  FER {v['fer']:.3f}  P(acq) {v['p_acq']:.2f}")
        if not res["pass"]:
            print("  !! read no other number from this harness until this is understood")
    elif args.leg == "calibrate":
        res = leg_calibrate(args.seeds, args.jobs)
        for k, v in res["arms"].items():
            print(f"{k}: " + "  ".join(f"{s} dB FER {f:.3f}" for s, f in v["fer"].items())
                  + f"  -> crossing {v['crossing_db']} (published {v['published_crossing_db']}) "
                  + ("PASS" if v["pass"] else "FAIL"))
        print("F0 " + ("PASS -- the harness reproduces both published crossings"
                       if res["pass"] else
                       "FAIL -- ABORT: no other number from this harness means anything"))
    elif args.leg == "bisect":
        out = args.out or RESULTS_DIR / f"bisect{('_' + args.tag) if args.tag else ''}.json"
        res = leg_bisect(arms, args.seeds, args.jobs, out, args.resume)
        print()
        for a in arms:
            r = res["arms"][a.key]
            print(f"  {a.key:>22}  floor {r['floor_db']}  fail {r['fail_db']}  "
                  f"crossing {r['crossing_db']}")
        print(f"wrote {out}")
        return 0
    elif args.leg == "confirm":
        if not args.snrs:
            raise SystemExit("--snrs required")
        res = leg_confirm(arms, args.snrs, args.seeds, args.jobs, args.ref)
        for k, pts in res["rows"].items():
            for s, v in pts.items():
                mc = v.get("mcnemar_vs_ref")
                extra = "" if not mc else (f"  vs {args.ref}: ref-fail/arm-ok {mc['ref_fail_arm_ok']}"
                                           f" arm-fail/ref-ok {mc['ref_ok_arm_fail']} p={mc['p']:.3f}")
                print(f"  {k:>22} {float(s):+6.1f} dB  FER {v['fer']:.3f} ({v['n']})  "
                      f"P(acq) {v['p_acq']:.2f}{extra}")
    elif args.leg == "bandwidth":
        res = leg_bandwidth(arms)
    else:
        files = sorted(RESULTS_DIR.glob("bisect*.json"))
        rows = report_rows(files, RESULTS_DIR / "bandwidth.json",
                           sorted(RESULTS_DIR.glob("confirm*.json")))
        print_report(rows)
        res = {"leg": "report", "rows": rows}
    if args.out and args.leg != "bisect":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=1))
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
