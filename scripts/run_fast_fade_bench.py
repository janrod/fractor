"""WS5.4 — the fast-fade bench: does the coherent ladder hold at 1 Hz, collapse at 10 Hz, and
does the WS4 crawl deliver where coherent cannot?

The acceptance (todo_from_review_2026-08-29.md WS5.4): "1–2 Hz disturbed profile doesn't
collapse the coherent ladder; 10 Hz flutter session delivers via WS4 crawl." The selector
design is already in place — ``arq.rate_control`` gates coherent rungs to the slow regime and
the robust crawl rungs (16/17/18) carry ``regimes={"slow","fast"}`` (they are the ≥1 Hz
fallback). What was never measured is the PHY truth the regime gate encodes: that the *deployable*
coherent PHY actually decodes at 1 Hz and actually fails at 10 Hz, and that the crawl waveform
actually delivers at 10 Hz. This bench measures all three through the shipped links, so the
regime gate rests on a number rather than an assumption.

Method (evidence class: **sim**). Own-acquisition throughout (never genie). Two link families,
both the consolidated build paths (never a hand-wired PHY, CLAUDE.md):

  * **coherent** — ``build_qam_link`` → ``OTALink`` / ``PassbandModem`` (arq.phy.RungLink's
    coherent path), one frame/seed over a Watterson profile at a bracketing SNR@4k. Delivered
    = decoded AND bit-exact.
  * **crawl** — ``modem.split_baud.SplitBaudLink`` at a shipped robust rung (16/17/18 via
    ``rung_config``), one 96-bit crawl-DATA frame/seed over the same profile family.

The Doppler axis: ``ccir_poor`` (2 ms / 1 Hz) is the "coherent should hold" point; ``flutter_10hz``
(0.5 ms / 10 Hz) is the "coherent should collapse, crawl should deliver" point. ``ccir_moderate``
(1 ms / 0.5 Hz) anchors the slow end. Report per (family, rung, profile, snr): FER / delivered,
detection rate (crawl), measured SNR@4k.

Fidelity caveat (measurement discipline, same as the delay-spread bench): a coherent frame is
~1.7 s of audio; at 1 Hz that is near quasi-static, so per-seed fade nulls dominate the coherent
FER at 1 Hz — read the coherent-1Hz number as "does it decode a non-null realisation," averaged
over seeds, not as a link-budget floor (a live session ARQ-retransmits through a null; this
single-frame bench does not). The 10 Hz point is the one that matters here: at 10 Hz the fade
turns over *within* the frame, which no equalizer tracking a slow pilot cadence can follow — the
collapse this bench must show. BLAS threads pinned to 1 before ``import numpy``.

    python scripts/run_fast_fade_bench.py --seeds 50                 # smoke grid
    python scripts/run_fast_fade_bench.py --seeds 200 --full         # deeper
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
from channel_sim.profiles import make_profile  # noqa: E402

# The Doppler axis: slow anchor, the 1 Hz "coherent holds" point, the 10 Hz "coherent collapses"
# point. All Watterson two-path (channel_sim.profiles).
SLOW_PROFILE = "ccir_moderate"      # 1 ms / 0.5 Hz
HOLD_PROFILE = "ccir_poor"          # 2 ms / 1 Hz
FAST_PROFILE = "flutter_10hz"       # 0.5 ms / 10 Hz

COHERENT_RUNGS = [i for i, p in enumerate(DEFAULT_LADDER) if p.turbo_config is not None]
# Default coherent subset: BPSK anchor + one QPSK rung (smoke). Full via --full.
DEFAULT_COHERENT = [8, 7]
# The shipped crawl rungs (modem.split_baud.ROBUST_CRAWL_RUNGS).
CRAWL_RUNGS = [4, 5, 6]


class CoherentRung:
    """Deployable coherent PHY for one rung (mirrors arq.phy.RungLink._build_coherent)."""

    def __init__(self, rate_idx: int):
        from modem.otalink import OTALink, OTALinkConfig
        from modem.passband import PassbandModem
        from modem.turbo_qam import build_qam_link

        self.rate_idx = int(rate_idx)
        self.plan = DEFAULT_LADDER[self.rate_idx]
        link = build_qam_link(self.plan.turbo_config)
        self.link = link
        self.code = link.code
        self.ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16))
        self.fs = self.ota.pm.audio_fs
        self._meta = link.modulate(np.zeros(self.code.k, dtype=int))[1]

    @property
    def k(self) -> int:
        return int(self.code.k)

    def transmit(self, message):
        audio, _ = self.ota.transmit_burst([np.asarray(message, dtype=int)])
        lead = np.zeros(int(round(0.3 * self.fs)))
        tail = np.zeros(int(round(0.1 * self.fs)))
        return np.concatenate([lead, np.asarray(audio, dtype=float), tail])

    def receive(self, audio, message):
        try:
            results, info = self.ota.receive_burst(audio, self._meta, 1)
        except Exception:
            return False, float("nan")
        snr = getattr(info, "snr4k_db", float("nan")) if info is not None else float("nan")
        bits = getattr(results[0], "message_bits", None) if results and results[0] else None
        if bits is None:
            return False, snr
        got = np.asarray(bits, dtype=int)
        return bool(got.size == message.size and np.array_equal(got, message)), snr


def run_coherent(rung: CoherentRung, profile: str, snr_db: float, seeds: int) -> dict:
    delivered = 0
    snr_meas = []
    for s in range(seeds):
        rng = np.random.default_rng(20_000 * _v4(rung.rate_idx) + 137 * s)
        msg = rng.integers(0, 2, rung.k)
        tx = rung.transmit(msg)
        ch = make_profile(profile, fs=rung.fs, snr4k_db=snr_db, seed=s)
        ok, m = rung.receive(ch(tx), msg)
        delivered += int(ok)
        if np.isfinite(m):
            snr_meas.append(m)
    return dict(family="coherent", rung=rung.rate_idx, name=rung.plan.name, profile=profile,
                snr_db=snr_db, seeds=seeds, delivered=delivered, fer=1.0 - delivered / seeds,
                snr4k_meas=float(np.median(snr_meas)) if snr_meas else float("nan"))


def run_crawl(rung_idx: int, profile: str, snr_db: float, seeds: int, fs: float = 4000.0) -> dict:
    from modem.split_baud import SplitBaudLink, rung_config

    link = SplitBaudLink(rung_config(rung_idx, message_len=96, fs=fs))
    delivered = det = 0
    for s in range(seeds):
        rng = np.random.default_rng(30_000 * rung_idx + 137 * s)
        msg = rng.integers(0, 2, 96)
        tx = link.transmit(msg)
        ch = make_profile(profile, fs=fs, snr4k_db=snr_db, seed=s)
        got, info = link.receive(ch(tx))
        if not np.isnan(info.metric):
            det += 1
        if got is not None and np.array_equal(np.asarray(got, dtype=int), msg):
            delivered += 1
    return dict(family="crawl", rung=rung_idx, name=f"crawl-{rung_idx}", profile=profile,
                snr_db=snr_db, seeds=seeds, delivered=delivered, det=det / seeds,
                fer=1.0 - delivered / seeds)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seeds", type=int, default=50)
    ap.add_argument("--coherent-snr", type=float, default=16.0,
                    help="SNR@4k for the coherent legs (high, so fading not noise is the limiter)")
    ap.add_argument("--crawl-snr", type=float, default=-5.0,
                    help="SNR@4k for the crawl legs at 10 Hz (well above the crawl floor)")
    ap.add_argument("--rungs", type=int, nargs="+", default=None, help="coherent rungs")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--out", type=str, default="results/fast_fade_bench.json")
    args = ap.parse_args()

    coh = args.rungs or (COHERENT_RUNGS if args.full else DEFAULT_COHERENT)
    print(f"WS5.4 fast-fade bench | coherent SNR@4k {args.coherent_snr:+.0f} | "
          f"crawl SNR@4k {args.crawl_snr:+.0f} | {args.seeds} seeds")
    rows = []

    # Coherent: hold at slow/1 Hz, collapse at 10 Hz.
    for idx in coh:
        r = CoherentRung(idx)
        cells = []
        for prof in (SLOW_PROFILE, HOLD_PROFILE, FAST_PROFILE):
            row = run_coherent(r, prof, args.coherent_snr, args.seeds)
            rows.append(row)
            cells.append(f"{prof} f{row['fer']:.2f}")
        print(f"  coherent {idx} {r.plan.name}: " + "  ".join(cells))

    # Crawl: deliver at 10 Hz flutter (the fast-fade fallback).
    for idx in CRAWL_RUNGS:
        cells = []
        for prof in (HOLD_PROFILE, FAST_PROFILE):
            row = run_crawl(idx, prof, args.crawl_snr, args.seeds)
            rows.append(row)
            cells.append(f"{prof} d{row['det']:.2f}/f{row['fer']:.2f}")
        print(f"  crawl {idx}: " + "  ".join(cells))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(
        coherent_snr_db=args.coherent_snr, crawl_snr_db=args.crawl_snr, seeds=args.seeds,
        rows=rows), indent=2))
    print(f"wrote {out}")


def _v4(rung):
    """The rung's v4 index: seeds drawn from it keep the inputs these runs used before the v5 renumbering."""
    from arq.rate_control import V4_RATE_IDX
    return V4_RATE_IDX.get(int(rung), int(rung))


if __name__ == "__main__":
    main()
