"""WS5.5 — the QRM bench: does the deployable coherent stack survive a co-channel carrier
in-session, and where is its cliff?

The question (todo_from_review_2026-08-29.md WS5.5): "co-channel carrier at 0 dB SIR
survivable in-session (the measured excision result, now through the full stack)." A
standalone result exists (docs/archive/adversarial_review.md: frequency-domain excision moves
the single-carrier cliff from ~+6 dB SIR to ~0 dB SIR), but it was measured on ``TurboLink``
(the BPSK-family link) in isolation, not through the deployable's coherent receive path.

Measurement-first discipline (CLAUDE.md): the frame-level ``excise_narrowband`` lives only in
``TurboLink``; the coherent ladder rungs the deployable flies use ``QAMTurboLink`` (via
``build_qam_link``), which has **no frame-level excision**. What the coherent path DOES carry
is the OTALink acquisition gate's tone-subtraction escalation (``modem.otalink._subtract_tones``,
measured 20/20 CONNECT at C/S ±10 dB, prd_acquisition_gate.md) — a carrier defense at the
*acquisition* stage, ahead of the turbo equalizer. So before proposing a frame-level excision
port into the QAM demod (a gated receive-path change), measure what the shipped coherent stack
already does against a co-channel carrier end-to-end: transmit → ``carrier()`` overlay at a
C/S sweep → own-acquisition → decode. If the acquisition defense + the turbo equalizer's own
robustness already clear 0 dB SIR, the acceptance is met with no PHY change; if not, this bench
is the number the owner's gate decision reads.

Method (evidence class: **sim**). For each coherent rung and each C/S point, drive one frame
per seed through the *deployable* PHY (``build_qam_link`` → ``OTALink`` / ``PassbandModem``, the
consolidated coherent build path, never a hand-wired PHY) over an AWGN-at-fixed-SNR@4k channel
with a steady in-band CW carrier overlaid at the requested C/S (``channel_sim.profiles.carrier``).
Report per (rung, c_over_s_db, snr): FER / delivered (decoded AND bit-exact), and the estimator's
measured SNR@4k as an injection sanity check. C/S is the carrier-to-signal ratio the overlay
names; SIR = −C/S (0 dB SIR ⇔ C/S 0 dB; the +6→0 dB SIR cliff move is C/S −6 → 0).

Operating-point discipline: every JSON row carries its (rung, c_over_s_db, snr, seeds). The
carrier sits at ``--freq-offset`` Hz in the audio passband (default 1500, inside the ~300–2500
Hz SSB window, clear of the pilot tones). BLAS threads pinned to 1 before ``import numpy``.

    python scripts/run_qrm_bench.py --seeds 50                    # smoke grid
    python scripts/run_qrm_bench.py --seeds 200 --rungs 3 --full  # a deeper single-rung sweep
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np  # noqa: E402

from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from channel_sim.profiles import carrier, make_profile  # noqa: E402

# Coherent (deployable) rungs — those with a turbo_config.
COHERENT_RUNGS = [i for i, p in enumerate(DEFAULT_LADDER) if p.turbo_config is not None]

# Default subset: the BPSK anchor (rung 3, the deepest coherent rung the deployable holds on a
# disturbed path) + one mid QPSK rung, so a smoke run finishes. Full ladder via --rungs.
DEFAULT_RUNGS = [3, 13]

# The C/S sweep straddling the standalone result's two cliffs: raw single-carrier ~+6 dB SIR
# (C/S −6), excision ~0 dB SIR (C/S 0). Read the coherent stack's own cliff against these.
DEFAULT_CS_DB = [-9.0, -6.0, -3.0, 0.0, 3.0]


class CoherentRung:
    """The deployable coherent PHY for one rung (mirrors arq.phy.RungLink._build_coherent —
    the single consolidated build path, never a hand-wired PHY, CLAUDE.md)."""

    def __init__(self, rate_idx: int):
        from modem.otalink import OTALink, OTALinkConfig
        from modem.passband import PassbandModem
        from modem.turbo_qam import build_qam_link

        self.rate_idx = int(rate_idx)
        self.plan = DEFAULT_LADDER[self.rate_idx]
        if self.plan.turbo_config is None:
            raise ValueError(f"rung {rate_idx} ({self.plan.name}) is not coherent")
        link = build_qam_link(self.plan.turbo_config)
        self.link = link
        self.code = link.code
        self.ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16))
        self.fs = self.ota.pm.audio_fs
        self._meta = link.modulate(np.zeros(self.code.k, dtype=int))[1]

    @property
    def k(self) -> int:
        return int(self.code.k)

    def transmit(self, message: np.ndarray) -> np.ndarray:
        audio, _ = self.ota.transmit_burst([np.asarray(message, dtype=int)])
        lead = np.zeros(int(round(0.3 * self.fs)))
        tail = np.zeros(int(round(0.1 * self.fs)))
        return np.concatenate([lead, np.asarray(audio, dtype=float), tail])

    def receive(self, audio: np.ndarray, message: np.ndarray):
        """Return (delivered, snr4k_db) for one frame; delivered = decoded AND bit-exact."""
        try:
            results, info = self.ota.receive_burst(audio, self._meta, 1)
        except Exception:
            return False, float("nan")
        snr = getattr(info, "snr4k_db", float("nan")) if info is not None else float("nan")
        bits = getattr(results[0], "message_bits", None) if results and results[0] else None
        if bits is None:
            return False, snr
        got = np.asarray(bits, dtype=int)
        delivered = got.size == message.size and np.array_equal(got, message)
        return bool(delivered), snr


def run_point(rung: CoherentRung, snr_db: float, cs_db: float, freq_offset: float,
              seeds: int) -> dict:
    delivered = 0
    snr_meas = []
    for s in range(seeds):
        rng = np.random.default_rng(10_000 * _v4(rung.rate_idx) + 1000 * int(round(-cs_db)) + s)
        msg = rng.integers(0, 2, rung.k)
        tx = rung.transmit(msg)
        # AWGN at the requested SNR@4k, then a steady co-channel carrier at the requested C/S.
        base = make_profile("awgn4k", fs=rung.fs, snr4k_db=snr_db, seed=s)
        ch = carrier(base, rung.fs, c_over_s_db=cs_db, freq_offset_hz=freq_offset, seed=s)
        ok, m = rung.receive(ch(tx), msg)
        delivered += int(ok)
        if np.isfinite(m):
            snr_meas.append(m)
    return dict(
        rung=rung.rate_idx, name=rung.plan.name, snr_db=snr_db, c_over_s_db=cs_db,
        sir_db=-cs_db, seeds=seeds, delivered=delivered, fer=1.0 - delivered / seeds,
        snr4k_meas=float(np.median(snr_meas)) if snr_meas else float("nan"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seeds", type=int, default=50)
    ap.add_argument("--rungs", type=int, nargs="+", default=None)
    ap.add_argument("--snr", type=float, default=10.0,
                    help="SNR@4k in dB (clean-channel operating point; carrier is the stressor)")
    ap.add_argument("--cs-db", type=float, nargs="+", default=None,
                    help="carrier-to-signal ratios in dB (SIR = -C/S)")
    ap.add_argument("--freq-offset", type=float, default=1500.0,
                    help="carrier audio frequency in Hz (inside the SSB window, off the pilots)")
    ap.add_argument("--full", action="store_true", help="all coherent rungs")
    ap.add_argument("--out", type=str, default="results/qrm_bench.json")
    args = ap.parse_args()

    rungs = args.rungs or (COHERENT_RUNGS if args.full else DEFAULT_RUNGS)
    cs_grid = args.cs_db or DEFAULT_CS_DB
    print(f"WS5.5 QRM bench | SNR@4k {args.snr:+.0f} dB | carrier @ {args.freq_offset:.0f} Hz | "
          f"{args.seeds} seeds | rungs {rungs}")
    rows = []
    for idx in rungs:
        r = CoherentRung(idx)
        cells = []
        for cs in cs_grid:
            row = run_point(r, args.snr, cs, args.freq_offset, args.seeds)
            rows.append(row)
            cells.append(f"C/S{cs:+.0f}(SIR{-cs:+.0f}) f{row['fer']:.2f}")
        print(f"  rung {idx} {r.plan.name}: " + "  ".join(cells))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(
        snr_db=args.snr, freq_offset_hz=args.freq_offset, seeds=args.seeds, rows=rows),
        indent=2))
    print(f"wrote {out}")


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    main()
