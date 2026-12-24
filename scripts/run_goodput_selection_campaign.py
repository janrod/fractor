#!/usr/bin/env python3
"""Is *expected delivered goodput* a better rate-selection criterion than the error-free floor?

Speed roadmap lever 2 (`docs/archive/project_tracker.md`). The ladder in `arq.rate_control` picks the
fastest rung whose **error-free** SNR floor the channel clears. The throughput-optimal rule is
the fastest rung by **expected delivered goodput**, which can prefer a rung that fails a
quarter of the time — because a rung twice as fast that loses 25% of its frames still wins.
Every incumbent gear-shifts this way (PACTOR speed levels, VARA's ACK2/ACK3, Mercury's
outer-loop link adaptation — `docs/reference/prior_art_arq.md`), so this is the proven baseline we are
copying; the improvement is that we seed it from a measured FER surface instead of probing.

`docs/archive/capability_audit.md` §1b estimated the forfeit at ~1.3-1.5x above +15 dB **on the good
channel only**, and explicitly refused to act on it: at N=16 blocks no rung reached FER = 0 on
`moderate` and the per-rung ranking jumped between adjacent SNR points. That is the gap this
script closes. It does three things the audit did not:

1. **Enough blocks to rank.** FER is estimated over N blocks (default 256, vs the audit's 16),
   so the standard error at FER 0.5 is ~0.03 rather than ~0.12.
2. **Paired comparison.** Every rung at a given (profile, SNR, block index) is measured against
   the *same* seed, so rungs are compared on common random numbers and the difference between
   two rungs has far less variance than either rung's absolute FER.
3. **A stability statement, not a point estimate.** Bootstrap over blocks reports how often
   each rung wins, so "rung X is best at +16 dB" comes with the fraction of resamples in which
   that is true. A winner that only wins 55% of resamples is not actionable and says so.

Rungs are priced with the shipped airtime model itself (`arq.two_station_sim.CostModel`),
not a copy of it: the burst structure after speed-roadmap lever 1 is one acquisition preamble
per key-down, n frames behind it, then a turnaround and an ACK. `--check-cost-model` prints
the ladder-indexed and rung-agnostic entry points side by side. The last time this project let
a model and an implementation describe the same burst structure separately they drifted, and
every published goodput figure came out optimistic (CLAUDE.md, "Measurement discipline").

Retransmissions are charged their **full** airtime and Chase combining is ignored, so the
goodput figures are a lower bound: the aggressive rungs, which fail more often, are exactly
the ones Chase would help most (`fec.harq.ChaseCombiner`, measured 0% -> 100% delivery at
equal airtime). If the aggressive criterion wins here it wins by more in the real link.

Usage:
    python scripts/run_goodput_selection_campaign.py --blocks 256
    python scripts/run_goodput_selection_campaign.py --check-cost-model
    python scripts/run_goodput_selection_campaign.py --analyze results/goodput_selection_campaign.json
See docs/RESULTS.md, docs/archive/capability_audit.md §1b.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Pin each worker to one BLAS thread, BEFORE numpy is imported — inlined rather than
# imported from a helper precisely because it must run first, and an import that pulls in
# numpy on the way would be too late. These sweeps are embarrassingly parallel across
# processes, so NumPy's own threading inside each worker is pure contention: measured 4
# workers x 4 BLAS threads on 4 vCPUs (load 14), and pinning to 1 thread each made an
# identical workload **2.4x faster** back-to-back under the same background load. The effect
# grows with core count, so this matters more on a big machine, not less.
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

from arq.two_station_sim import CostModel
from channel_sim import get_profile
from channel_sim.awgn import add_snr4k_noise, tx_power
from channel_sim.watterson import WattersonChannel
from modem.passband import SHIPPED_SYMBOL_RATE
from modem.turbo_qam import QAMTurboConfig, build_qam_link

# The symbol rate is the x-axis of every curve this file emits, not a detail: `OFF_DB`
# below converts Es/N0 to SNR@4k, and `SYMBOL_RATE` also sets the Watterson channel's
# sample rate and the bps each candidate is ranked on. A surface emitted at the old
# 2400 Bd is **0.79 dB pessimistic** for the waveform we transmit (measured +0.69 dB end
# to end at rung 3, `docs/reference/decision_occupied_bandwidth_2026-09-21.md`), so it
# follows `modem.passband.SHIPPED_SYMBOL_RATE` and is never written by hand here.
SYMBOL_RATE = SHIPPED_SYMBOL_RATE
# Es/N0 -> SNR@4k, the units the rate ladder and RESULTS.md use.
OFF_DB = 10 * np.log10(SYMBOL_RATE / 4000.0)

# The two framing geometries the ladder already ships, verbatim from arq.rate_control:
# "lean" is the good-channel geometry (sparse pilots, short preamble) the Doppler-gated
# rungs use; "safe" is the moderate-robust geometry (dense pilots, more taps) the
# ungated rungs use. Which geometry a rung uses is part of the rung, so both are swept.
LEAN = dict(preamble_len=60, pilot_len=12, data_block=96, n_taps=4, half_window=8, n_turbo=10)
SAFE = dict(preamble_len=120, pilot_len=20, data_block=48, n_taps=6, half_window=10, n_turbo=8)


@dataclass(frozen=True)
class Rung:
    """One candidate operating point: a constellation, a code rate, and a framing geometry."""

    name: str
    constellation: str
    code_rate: str
    geometry: str          # "lean" | "safe"
    n_kept: int | None = None
    in_ladder: bool = False   # is this rung selectable today?
    # Per-rung equalizer overrides. The framing geometry and the *equalizer* geometry were
    # historically bundled into "lean" and "safe", but they answer different questions —
    # pilots buy channel knowledge, taps and window buy the ability to invert what the channel
    # did — and `run_equalizer_geometry_sweep.py` found the bundled choice is 1.5-2.0x off on
    # `moderate` while being within 5% of optimal on `good`. So they separate here.
    n_taps: int | None = None
    half_window: int | None = None
    pilot_len: int | None = None

    def config(self) -> QAMTurboConfig:
        geo = dict(LEAN if self.geometry == "lean" else SAFE)
        for key, val in (("n_taps", self.n_taps), ("half_window", self.half_window),
                         ("pilot_len", self.pilot_len)):
            if val is not None:
                geo[key] = val
        return QAMTurboConfig(constellation=self.constellation, code_rate=self.code_rate,
                              n_kept=self.n_kept, **geo)


# The candidate set: everything the PHY can run, whether or not the ladder selects it.
# The `in_ladder` rungs are the incumbent criterion's choices; the rest are what the
# error-free criterion forfeits. Names match arq.rate_control where they overlap.
RUNGS: tuple[Rung, ...] = (
    Rung("lean-qpsk-r12", "qpsk", "1/2", "lean", in_ladder=True),
    Rung("lean-8psk-r12", "8psk", "1/2", "lean", in_ladder=True),
    Rung("lean-16qam-r12", "16qam", "1/2", "lean", in_ladder=True),
    Rung("lean-16qam-r35", "16qam", "1/2", "lean", n_kept=1620, in_ladder=True),
    Rung("lean-16qam-r34", "16qam", "3/4", "lean"),
    Rung("lean-64qam-r12", "64qam", "1/2", "lean"),
    Rung("lean-64qam-r23", "64qam", "2/3", "lean"),
    Rung("lean-64qam-r34", "64qam", "3/4", "lean"),
    Rung("safe-qpsk-r12", "qpsk", "1/2", "safe", in_ladder=True),
    # BPSK r1/2, the ANCHOR every session opens on -- and until 2026-09-22 the campaign had
    # no BPSK candidate at all, which is why `DEFAULT_LADDER[8].fer_key is None` and why the
    # surface has never contained the waveform the station actually starts on. The `safe`
    # preset reproduces rung 3's geometry field for field (preamble_len 120, pilot_len 20,
    # data_block 48, n_taps 6, half_window 10, n_turbo 8), so this IS rung 3, not an analogue.
    Rung("safe-bpsk-r12", "bpsk", "1/2", "safe", in_ladder=True),
    # The same code on the lean framing + wide equalizer the fast rungs fly, to answer
    # whether the anchor's reach is limited by its waveform or by its framing geometry.
    Rung("wide-bpsk-r12", "bpsk", "1/2", "lean"),

    Rung("safe-8psk-r12", "8psk", "1/2", "safe", in_ladder=True),
    Rung("safe-16qam-r12", "16qam", "1/2", "safe", in_ladder=True),
    # Re-tuned equalizer geometry for the harder slow channel. The shipped taps/window were
    # chosen for `good` and are near-optimal there (within 5%); on `moderate` they cost
    # 1.5-2.0x of delivered goodput (`run_equalizer_geometry_sweep.py`, N=128 over +10..+26).
    # Longer window is the dominant term; the extra taps help at high SNR where the residual
    # ISI, not the noise, is what limits a dense constellation.
    #
    # These are **receiver-only** parameters: verified that a transmitter at 4 taps / window 8
    # and one at 6 / 20 emit a bit-identical stream with the same frame symbols and the same
    # info_bps. So this is not a new rung and not a wire change — it is a better demodulator
    # for frames that are already being sent, adoptable by one end alone. 6 taps also stays
    # inside the existing 12-symbol pilot run (least squares needs 2L-1 = 11), so channel
    # tracking is preserved without spending a single extra transmitted symbol. The `-t10`
    # variant is the exception and is measured to show the contrast: 10 taps needs 19 pilot
    # symbols, which *is* a wire change, and it pays for itself nowhere.
    Rung("wide-16qam-r34", "16qam", "3/4", "lean", n_taps=6, half_window=20),
    Rung("wide-16qam-r34-t10", "16qam", "3/4", "lean", n_taps=10, half_window=20,
         pilot_len=19),
    Rung("wide-16qam-r12", "16qam", "1/2", "lean", n_taps=6, half_window=20),
    Rung("wide-16qam-r35", "16qam", "1/2", "lean", n_kept=1620, n_taps=6, half_window=20),
    Rung("wide-qpsk-r12", "qpsk", "1/2", "lean", n_taps=6, half_window=20),
    Rung("wide-8psk-r12", "8psk", "1/2", "lean", n_taps=6, half_window=20),
    # High-rate codes on 16-QAM: the design's stated "SNR-efficient path to the speed ceiling"
    # (turbo_qam.py get_code, qc_ldpc.py) — spend less parity on a robust constellation rather
    # than climb to 64-QAM, whose FER is too high to win on delivered goodput at any measured
    # SNR (`run_equalizer_geometry_sweep.py`, even at its best window). These use a purpose-built
    # high-rate QC-LDPC (not puncturing) and the wide equalizer. r3/4 tops the ladder at 5554
    # bps; r5/6 and r7/8 raise the raw ceiling to ~6170 and ~6480 the robust way — the question
    # this measures is whether their FER stays low enough that the extra raw rate survives.
    Rung("wide-16qam-r45", "16qam", "4/5", "lean", n_taps=6, half_window=20),
    Rung("wide-16qam-r56", "16qam", "5/6", "lean", n_taps=6, half_window=20),
    Rung("wide-16qam-r78", "16qam", "7/8", "lean", n_taps=6, half_window=20),
)


@dataclass(frozen=True)
class BurstCost:
    """The shipped airtime model (:class:`arq.two_station_sim.CostModel`) at a fixed burst size.

    Deliberately a thin binding, not a second implementation: a turn is key up, one
    acquisition preamble, ``n_frames`` back to back, key down, turnaround, the peer's ACK,
    turnaround — and that structure is defined once, in `arq.two_station_sim`. The last
    time this project described one burst structure in two places they drifted and every
    published goodput figure came out optimistic (CLAUDE.md, "Measurement discipline"), so
    this script prices rungs with the same code the link does.

    ``n_frames`` defaults to the measured best compromise
    (``arq.turn.TurnConfig.max_burst_frames``); ``--burst`` sweeps it, because the
    preamble's share of a burst is the whole reason that number matters.
    """

    model: CostModel
    n_frames: int = 16

    @property
    def preamble_s(self) -> float:
        return self.model.preamble_s

    @property
    def turnaround_s(self) -> float:
        return self.model.turnaround_s

    def block_s(self, info_bps: float, k: int) -> float:
        return self.model.block_s(info_bps, k)

    def cycle_s(self, info_bps: float, k: int) -> float:
        return self.model.cycle_s(info_bps, self.n_frames, k)

    def goodput_bps(self, info_bps: float, k: int, fer: float) -> float:
        return self.model.goodput_bps(info_bps, self.n_frames, fer, k)


import datetime as _dt
import subprocess as _sp


def _git_rev() -> str:
    """Short HEAD revision for the surface header; 'unknown' outside a checkout."""
    try:
        r = _sp.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5)
        rev = r.stdout.strip() or "unknown"
        dirty = _sp.run(["git", "status", "--porcelain"], capture_output=True, text=True, timeout=5).stdout.strip()
        return rev + ("+dirty" if dirty else "")
    except Exception:  # noqa: BLE001 -- a header decoration must never block the emit
        return "unknown"


def _measure(task):
    """FER of one rung at one (profile, SNR) over N blocks. Returns per-block successes.

    Blocks are seeded from ``(SNR value, block index)`` only — *not* from the rung — so every
    rung at a given operating point sees the same seed sequence. That makes the comparison
    between rungs paired (common random numbers), which is what lets a 256-block campaign
    rank rungs that a 16-block one could not.

    The seed keys on the SNR *value* rather than its position in the grid, so re-running a
    subset of operating points reproduces the full sweep's numbers exactly. Keying on grid
    position would make a targeted re-run a different experiment that merely looked like the
    same one — and this campaign exists to settle a question a noisier one already muddled.
    """
    rung, profile, _grid_pos, snr4k_db, n_blocks, seed_base = task
    snr_key = int(round(snr4k_db * 10))
    # (The blanket RuntimeWarning suppression here was hiding the Watterson
    # under-resolution warning -- and every OTHER RuntimeWarning with it, which is
    # why nobody saw the fade degenerate. The warning is gone: the generator now
    # resolves the spectrum by construction (channel_sim.watterson, P1 E4), so the
    # suppression is deleted rather than narrowed.)
    link = build_qam_link(rung.config())
    code = link.code
    P = channel_profile(profile)
    info_bps = code.k / link.frame_symbols() * SYMBOL_RATE
    ok = np.empty(n_blocks, dtype=bool)
    for b in range(n_blocks):
        rng = np.random.default_rng(seed_base + 100003 * snr_key + b)
        m = rng.integers(0, 2, code.k)
        stream, meta = link.modulate(m)
        # SNR reference = the TRANSMIT power, measured before the channel
        # (review 2026-09-05 R3): referencing the FADED power renormalises every
        # frame to its own fade and divides the flat-fading outage out of the
        # curve -- 7.6 dB at FER 0.05 (rung 3, `good`, 2400 sps, N=200).
        p_tx = tx_power(stream)
        faded = (stream if P is None
                 else WattersonChannel(P, fs=SYMBOL_RATE, rng=rng).apply(stream))
        y, s2 = add_snr4k_noise(faded, p_tx, snr4k_db, SYMBOL_RATE, rng)
        res = link.demodulate(y, meta, noise_var=s2, true_message=m)
        ok[b] = not np.any(res.message_bits != m)
    return (rung.name, profile, snr4k_db, int(code.k), float(info_bps), ok)


#: Profile name meaning "no channel at all" -- the AWGN column (C2b). The controller's
#: surface has only fading columns, so a constellation that wins on a clean path can never
#: be selected; measuring that column is what makes the question answerable.
#:
#: **It is a BYPASS, not a Watterson profile, and that distinction is load-bearing.** The
#: obvious construction -- a single tap with ``doppler_spread_hz=0`` -- is documented as
#: "static (non-fading)" and is indeed static, but its gain is *one draw from the complex
#: Gaussian held constant*. Measured over six seeds that gives channel power ratios of
#: 0.0166, 0.397, 0.155, 5.35, 0.228 and 1.20 -- a spread of **-17.8 to +7.3 dB** -- so each
#: seed would silently run at a different SNR from the one requested. The mean over seeds is
#: ~1.0, which is exactly why the error survives a sanity check that averages.
AWGN_PROFILE = "awgn"


def channel_profile(profile: str):
    """The channel for a column, or ``None`` for the AWGN bypass.

    Returning ``None`` rather than an identity ``ChannelProfile`` keeps the bypass out of
    ``channel_sim``: there is no unit-gain Watterson tap, and inventing one would mean
    changing core DSP to express "no channel".
    """
    return None if profile == AWGN_PROFILE else get_profile(profile)


def bootstrap_winner(records, cost, n_boot, rng):
    """How often does each rung win on resampled blocks? The stability statement.

    ``records`` is ``{rung_name: (k, info_bps, ok_array)}`` at one operating point. Blocks
    are resampled with a shared index draw, preserving the pairing across rungs. Returns
    ``(win_fraction, goodput_ci)`` — a rung that wins only half the resamples is not an
    actionable selection and the caller says so.
    """
    names = list(records)
    n_blocks = len(records[names[0]][2])
    wins = {n: 0 for n in names}
    samples = {n: [] for n in names}
    for _ in range(n_boot):
        idx = rng.integers(0, n_blocks, n_blocks)   # shared draw => still paired
        best, best_g = None, -1.0
        for n in names:
            k, bps, ok = records[n]
            g = cost.goodput_bps(bps, k, 1.0 - float(ok[idx].mean()))
            samples[n].append(g)
            if g > best_g:
                best, best_g = n, g
        wins[best] += 1
    ci = {n: (float(np.percentile(samples[n], 2.5)), float(np.percentile(samples[n], 97.5)))
          for n in names}
    return {n: wins[n] / n_boot for n in names}, ci


def check_cost_model(cost: BurstCost) -> int:
    """Show the ladder-indexed and rung-agnostic entry points agreeing, rung by rung.

    Both are :class:`arq.two_station_sim.CostModel`; this campaign needs the second form
    because it prices candidate rungs the ladder does not contain. The equality is
    guaranteed in the test suite (``test_rung_agnostic_cost_matches_ladder_indexed``);
    printing it here makes the burst arithmetic visible next to the goodput numbers it
    produces, rather than only inside a test.
    """
    from arq.rate_control import DEFAULT_LADDER

    shipped = cost.model
    worst = 0.0
    print("Cost-model cross-check — burst airtime, ladder-indexed vs rung-agnostic\n")
    print(f"  {'rung':<32} {'n':>3} {'by index':>9} {'by bps':>9} {'delta':>8}")
    for idx, pt in enumerate(DEFAULT_LADDER):
        if pt.mode != "turbo":
            continue
        for n in (1, 4, 16):
            a = shipped.burst_s(idx, n)
            b = cost.preamble_s + n * cost.block_s(pt.info_bps, shipped.k)
            worst = max(worst, abs(a - b) / a)
            print(f"  {pt.name:<32} {n:>3} {a:>8.3f}s {b:>8.3f}s {abs(a-b)/a:>7.2%}")
    print(f"\nWorst relative disagreement: {worst:.3%}")
    if worst > 1e-9:
        print("MISMATCH — the two entry points disagree on the burst structure.")
        return 1
    print("Entry points agree exactly.")
    return 0


# Campaign rung <-> shipped ladder rung. The campaign sweeps the PHY's candidate space; the
# ladder is the subset the controller can select today. Scoring the *shipped* ladder rather
# than re-deriving an error-free pick matters: "error-free" is an N-dependent bar, and the
# ladder's tabulated floors came from N=16 runs where a rung at FER 0.05 reads error-free
# almost half the time. Re-deriving it at N=256 would make the incumbent look worse than it
# is and inflate the gain. So the headline baseline is what `RateController` actually picks.
LADDER_RUNG = {
    "turbo-good-16qam-r35-4344bps": "lean-16qam-r35",
    "turbo-good-16qam-3703bps": "lean-16qam-r12",
    "turbo-good-qpsk-1984bps": "lean-qpsk-r12",
    "turbo-16qam-2757bps": "safe-16qam-r12",
    "turbo-8psk-2184bps": "safe-8psk-r12",
    "turbo-qpsk-1523bps": "safe-qpsk-r12",
}

# Doppler handed to the controller per profile, so the Doppler gate on the lean rungs behaves
# as it would on that channel: `good` is 0.1 Hz (gate open, GOOD_DOPPLER_HZ = 0.15), `moderate`
# is 0.5 Hz (gate shut, so the controller is restricted to the moderate-safe rungs).
PROFILE_DOPPLER = {"good": 0.1, "moderate": 0.5, "poor": 1.0}


# The adoption threshold from docs/archive/project_tracker.md, fixed before the campaign reported.
ADOPT_GAIN = 1.15


def load_blocks(outdir: Path, blocks: int) -> dict:
    """Per-block outcomes from a checkpoint, if one was written.

    Returns ``{(profile, snr): {rung: (k, info_bps, ok_array)}}`` — the same shape the
    bootstrap consumes, and the reason the checkpoint records k and info_bps alongside the
    outcomes rather than only the outcomes.

    Optional on purpose: a campaign run before checkpointing existed still analyses, just
    without the resample-based statistics.
    """
    ckpt = outdir / "goodput_selection_points.jsonl"
    if not ckpt.exists():
        return {}
    got: dict = {}
    for line in ckpt.read_text().splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        if d.get("blocks") != blocks:
            continue
        got.setdefault((d["profile"], d["snr"]), {})[d["rung"]] = (
            int(d["k"]), float(d["info_bps"]), np.array(d["ok"], dtype=bool))
    return got


def gain_stability(rec: dict, shipped: str, candidates: list[str], cost: BurstCost,
                   n_boot: int, rng) -> dict:
    """How often does the goodput criterion actually beat the shipped pick, and by how much?

    This is the decision-relevant statistic, and it is deliberately *not* "how often does rung
    X win". Two near-identical rungs (64-QAM r1/2 and r2/3, say) split the vote between them,
    so a criterion that reliably beats the incumbent can show every individual rung below an
    80% win bar — a false reject of the change we are actually deciding on. The question the
    adoption rule asks is whether the *criterion* wins, not which rung it happens to name, so
    the ratio of best-available to shipped is what gets resampled.

    Blocks are resampled with one shared index draw across every rung, keeping the common
    random numbers that make the comparison paired.
    """
    k_ship, bps_ship, ok_ship = rec[shipped]
    n = len(ok_ship)
    ratios = []
    for _ in range(n_boot):
        idx = rng.integers(0, n, n)
        base = cost.goodput_bps(bps_ship, k_ship, 1.0 - float(ok_ship[idx].mean()))
        if base <= 0:
            continue
        best = max(cost.goodput_bps(rec[c][1], rec[c][0], 1.0 - float(rec[c][2][idx].mean()))
                   for c in candidates)
        ratios.append(best / base)
    if not ratios:
        return {}
    r = np.array(ratios)
    return {"p_beats_shipped": float((r > 1.0).mean()),
            "p_gain_at_least": float((r >= ADOPT_GAIN).mean()),
            "gain_median": float(np.median(r)),
            "gain_ci95": [float(np.percentile(r, 2.5)), float(np.percentile(r, 97.5))]}


def analyze(path: Path, cost: BurstCost) -> int:
    """Re-score a saved campaign against the ladder as it actually ships.

    Three selections are compared at every operating point:

    ``shipped``
        What :meth:`arq.rate_control.RateController.select_stateless` picks — tabulated
        error-free floor, margin, Doppler gate and all. The real incumbent.
    ``goodput (gated)``
        The best rung by expected delivered goodput, restricted to the same rungs the
        controller is allowed to select on this profile. This isolates the change of
        *criterion* from any change of eligibility.
    ``goodput (open)``
        The best rung by goodput over the whole candidate set, Doppler gate included. A
        measured FER surface subsumes the gate — a lean rung that cannot hold on `moderate`
        simply scores badly — so this is what the criterion is worth if it replaces the gate
        rather than sitting behind it.
    """
    from arq.rate_control import DEFAULT_LADDER, RateController

    data = json.loads(path.read_text())
    print(f"Re-scored from {path} — {data['blocks']} blocks/point, burst {data['burst']}, "
          f"turnaround {data['turnaround_s']}s\n")
    blocks = load_blocks(path.parent, data["blocks"])
    if blocks:
        print(f"Per-block outcomes found for {len(blocks)} points — reporting P(gain >= "
              f"{ADOPT_GAIN:.2f}x) as well as the point estimate.\n")
    ctl = RateController()
    out = {}
    for key, pt in data["points"].items():
        prof, snr_s = key.split("/")
        snr = float(snr_s)
        gp, fer = pt["goodput_bps"], pt["fer"]
        dop = PROFILE_DOPPLER.get(prof)

        shipped_pt = ctl.select_stateless(snr, fast_fading=False, doppler_hz=dop)
        shipped = LADDER_RUNG.get(shipped_pt.name)
        # A ladder pick outside the campaign's candidate set (the BPSK rung, below the grid)
        # cannot be scored here; say so rather than silently substituting something else.
        shipped_gp = gp.get(shipped) if shipped else None

        gated_names = [LADDER_RUNG[p.name] for p in DEFAULT_LADDER
                       if p.name in LADDER_RUNG
                       and ctl._regime_doppler_ok(p, False, dop)]
        gated = max(gated_names, key=lambda n: gp[n]) if gated_names else None
        openp = max(gp, key=lambda n: gp[n])
        stab = {}
        rec = blocks.get((prof, snr))
        if rec and shipped in rec:
            stab = gain_stability(rec, shipped, list(rec), cost, 2000,
                                  np.random.default_rng(0xC0FFEE))
        out[key] = {**stab, "shipped": shipped, "shipped_goodput_bps": shipped_gp,
                    "gated": gated, "open": openp,
                    "gain_gated": None if not shipped_gp else gp[gated] / shipped_gp,
                    "gain_open": None if not shipped_gp else gp[openp] / shipped_gp}

    for prof in sorted({k.split("/")[0] for k in data["points"]}):
        print(f"=== {prof} (Doppler {PROFILE_DOPPLER.get(prof)} Hz to the controller) ===")
        print(f"  {'SNR@4k':>7}  {'shipped pick':<17}{'bps':>6} {'FER':>5}   "
              f"{'goodput, gated':<17}{'bps':>6} {'gain':>6}   "
              f"{'goodput, open':<17}{'bps':>6} {'gain':>6} {'win%':>5}")
        keys = sorted((k for k in data["points"] if k.startswith(prof + "/")),
                      key=lambda k: float(k.split("/")[1]))
        for k in keys:
            p, o, snr = data["points"][k], out[k], float(k.split("/")[1])
            sg = o["shipped_goodput_bps"]
            f = "  —  " if o["shipped"] is None else f"{p['fer'][o['shipped']]:.3f}"
            g1 = "   —  " if not o["gain_gated"] else f"{o['gain_gated']:5.2f}x"
            g2 = "   —  " if not o["gain_open"] else f"{o['gain_open']:5.2f}x"
            extra = ""
            if "p_gain_at_least" in o:
                extra = (f"   P(>={ADOPT_GAIN:.2f}x)={o['p_gain_at_least']:>4.0%}"
                         f"  CI[{o['gain_ci95'][0]:.2f},{o['gain_ci95'][1]:.2f}]")
            print(f"  {snr:+6.0f}   {o['shipped'] or '(below grid)':<17}"
                  f"{sg or 0:>6.0f} {f:>5}   "
                  f"{o['gated']:<17}{p['goodput_bps'][o['gated']]:>6.0f} {g1:>6}   "
                  f"{o['open']:<17}{p['goodput_bps'][o['open']]:>6.0f} {g2:>6} "
                  f"{p['win_fraction'][o['open']]:>5.0%}{extra}")
        print()

    dst = path.with_name(path.stem + "_scored.json")
    dst.write_text(json.dumps(out, indent=2, default=float))
    print(f"Scored selections written to {dst}")
    return 0


def emit_surface(dst: Path, outdir: Path, blocks: int, grid: list[float]) -> int:
    """Write the measured FER surface as a Python module the rate controller can import.

    Generated, never hand-typed: ~200 numbers transcribed by hand is ~200 chances to publish a
    figure that no longer matches the measurement behind it. Regenerating is one command, so
    the surface and the campaign cannot drift.
    """
    pts = load_blocks(outdir, blocks)
    if not pts:
        print(f"No checkpoint in {outdir} at {blocks} blocks — run the campaign first.")
        return 1
    profiles = sorted({k[0] for k in pts})
    rungs = sorted({r for v in pts.values() for r in v})
    lines = [
        '"""Measured frame-error surface for the rate ladder — FER(rung, channel, SNR@4k).',
        "",
        "GENERATED by ``scripts/run_goodput_selection_campaign.py --emit-surface``. Do not edit",
        "by hand; re-run the campaign and regenerate, so this file and the measurement behind it",
        "cannot drift apart.",
        "",
        "This is what makes goodput-based rate selection possible. The error-free criterion needs",
        "one number per rung (the SNR its floor sits at); expected delivered goodput needs the",
        "whole curve, because a rung that fails a tenth of the time can still be the right choice",
        "and a floor cannot express that. Every incumbent gear-shifts on delivery rather than on a",
        "guarantee (PACTOR speed levels, VARA ACK2/ACK3, Mercury's outer loop --",
        "``docs/reference/prior_art_arq.md``); the improvement here is that the loop starts from a measured",
        "surface instead of probing the channel to find one.",
        "",
        f"Regenerated {_dt.date.today().isoformat()} at git {_git_rev()} under the TRANSMIT-POWER",
        "noise convention (channel_sim.awgn.tx_power BEFORE the fade -- P1 task 1.1, R3 in",
        "docs/reference/engineering_review_2026-09-05) on the time-continuous Watterson generator",
        "(P1 task 1.3, R11). Surfaces emitted before 2026-09-06 normalised noise to the realised",
        "faded power per frame and read 5-8 dB optimistic at FER <= 0.05; they are not comparable.",
        "",
        f"Measured over {blocks} blocks per point on real Watterson fading, with common random",
        "numbers across rungs so the rungs are compared on identical channel realizations.",
        "``good`` is 0.5 ms / 0.1 Hz, ``moderate`` 1 ms / 0.5 Hz. Outside the swept SNR range the",
        "controller clamps to the nearest measured end rather than extrapolating -- a fitted tail",
        "on a fading curve is a guess, and this ladder's tabulated floors were already too",
        "optimistic once for exactly that kind of reason (docs/RESULTS.md).",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        '__all__ = ["FER_SURFACE", "SNR_GRID_DB", "CHANNELS", "GENERATED_AT_SYMBOL_RATE"]',
        "",
        "#: The symbol rate this surface was SWEPT at, emitted so the surface and the modem can",
        "#: assert against each other. A FER curve's x-axis is Es/N0 converted to SNR@4k, and that",
        "#: conversion IS the symbol rate -- a surface measured at one rate and consumed at another",
        "#: is not slightly wrong, it is a different curve. The surface shipped between the",
        "#: 2026-09-21 narrowing and 2026-09-22 was swept at 2400 Bd and consumed at 2000, which put",
        "#: every FER ~0.79 dB pessimistic and could not be detected because nothing recorded the",
        "#: rate. `arq/tests/test_surface_geometry_is_declared.py` is the guard.",
        f"GENERATED_AT_SYMBOL_RATE: float = {float(SYMBOL_RATE)!r}",
        "",
        f"SNR_GRID_DB: tuple[float, ...] = {tuple(float(g) for g in grid)!r}",
        f"CHANNELS: tuple[str, ...] = {tuple(profiles)!r}",
        "",
        "# {rung name: {channel: (FER at each SNR in SNR_GRID_DB, ...)}}",
        "FER_SURFACE: dict[str, dict[str, tuple[float, ...]]] = {",
    ]
    for r in rungs:
        lines.append(f"    {r!r}: {{")
        for prof in profiles:
            vals = []
            for g in grid:
                rec = pts.get((prof, float(g)), {}).get(r)
                vals.append(round(1.0 - float(rec[2].mean()), 4) if rec is not None else None)
            lines.append(f"        {prof!r}: {tuple(vals)!r},")
        lines.append("    },")
    lines.append("}")
    dst.write_text("\n".join(lines) + "\n")
    print(f"Wrote {dst}: {len(rungs)} rungs x {len(profiles)} channels x {len(grid)} SNR points")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--blocks", type=int, default=256,
                    help="blocks per (rung, profile, SNR) point")
    ap.add_argument("--profiles", nargs="*", default=["good", "moderate"])
    ap.add_argument("--snr-grid", nargs="*", type=float,
                    default=[4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26],
                    help="SNR@4k grid in dB")
    ap.add_argument("--burst", type=int, default=16, help="frames per key-down")
    ap.add_argument("--turnaround", type=float, default=0.5)
    ap.add_argument("--boot", type=int, default=2000, help="bootstrap resamples")
    ap.add_argument("--seed", type=int, default=20260826)
    ap.add_argument("--jobs", type=int, default=0, help="worker processes (0 = all cores)")
    ap.add_argument("--outdir", type=Path, default=Path("results"))
    ap.add_argument("--resume", action="store_true",
                    help="reuse points already checkpointed in the outdir's .jsonl")
    ap.add_argument("--analyze", type=Path, default=None,
                    help="re-score a saved campaign JSON against the ladder as it ships")
    ap.add_argument("--emit-surface", type=Path, default=None,
                    help="write the measured FER surface as a Python module for the controller")
    ap.add_argument("--check-cost-model", action="store_true",
                    help="cross-check the cost model against arq.two_station_sim and exit")
    args = ap.parse_args(argv)
    # (The blanket RuntimeWarning suppression here was hiding the Watterson
    # under-resolution warning -- and every OTHER RuntimeWarning with it, which is
    # why nobody saw the fade degenerate. The warning is gone: the generator now
    # resolves the spectrum by construction (channel_sim.watterson, P1 E4), so the
    # suppression is deleted rather than narrowed.)

    cost = BurstCost(CostModel(turnaround_s=args.turnaround), n_frames=args.burst)
    if args.check_cost_model:
        return check_cost_model(cost)
    if args.analyze is not None:
        return analyze(args.analyze, cost)
    if args.emit_surface is not None:
        return emit_surface(args.emit_surface, args.outdir, args.blocks, args.snr_grid)

    args.outdir.mkdir(parents=True, exist_ok=True)
    tasks = [(r, prof, i, snr, args.blocks, args.seed)
             for prof in args.profiles
             for i, snr in enumerate(args.snr_grid)
             for r in RUNGS]
    jobs = args.jobs or mp.cpu_count()

    # Checkpoint every finished point, and skip the ones a previous run already did. A full
    # campaign is hours of compute; holding all of it in memory and writing once at the end
    # means a crash on the last point costs the whole run. Points are pure functions of
    # (rung, profile, SNR, blocks, seed), so resuming is exact rather than approximate —
    # a resumed run gives bit-identical results to an uninterrupted one.
    ckpt = args.outdir / "goodput_selection_points.jsonl"
    results, done = [], set()
    if args.resume and ckpt.exists():
        for line in ckpt.read_text().splitlines():
            if not line.strip():
                continue
            d = json.loads(line)
            if d.get("blocks") != args.blocks or d.get("seed") != args.seed:
                continue        # a different campaign — not resumable into this one
            results.append((d["rung"], d["profile"], d["snr"], d["k"], d["info_bps"],
                            np.array(d["ok"], dtype=bool)))
            done.add((d["rung"], d["profile"], d["snr"]))
        print(f"Resuming from {ckpt}: {len(done)} points already measured.")
    todo = [t for t in tasks if (t[0].name, t[1], t[3]) not in done]

    print(f"Goodput-selection campaign — {len(RUNGS)} rungs x {len(args.snr_grid)} SNR "
          f"x {len(args.profiles)} profiles, {args.blocks} blocks/point, {jobs} workers")
    print(f"Burst {args.burst} frames/key-down, turnaround {args.turnaround}s, "
          f"retransmissions charged full airtime (no Chase).")
    print(f"{len(todo)} points to measure, checkpointing to {ckpt}\n")

    t0 = time.time()
    with mp.Pool(jobs) as pool, ckpt.open("a") as fh:
        for i, r in enumerate(pool.imap_unordered(_measure, todo, chunksize=1), 1):
            results.append(r)
            name, prof, snr, k, bps, ok = r
            fh.write(json.dumps({"rung": name, "profile": prof, "snr": snr, "k": k,
                                 "info_bps": bps, "blocks": args.blocks, "seed": args.seed,
                                 "ok": [int(v) for v in ok]}) + "\n")
            fh.flush()
            if i % 10 == 0 or i == len(todo):
                el = time.time() - t0
                print(f"  {i}/{len(todo)} points  {el:6.0f}s elapsed  "
                      f"{el / i * (len(todo) - i):6.0f}s left", flush=True)

    by_point: dict[tuple[str, float], dict] = {}
    for name, prof, snr, k, bps, ok in results:
        by_point.setdefault((prof, snr), {})[name] = (k, bps, ok)

    rng = np.random.default_rng(args.seed)
    ladder_names = {r.name for r in RUNGS if r.in_ladder}
    summary = {"blocks": args.blocks, "burst": args.burst, "turnaround_s": args.turnaround,
               "snr_grid": args.snr_grid, "offset_db": OFF_DB,
               "evidence": "sim", "snr_convention": "transmit_power", "points": {}}

    for prof in args.profiles:
        print(f"\n=== {prof} ===")
        print(f"  {'SNR@4k':>7}  {'error-free pick':<22}{'bps':>7}   "
              f"{'goodput pick':<22}{'bps':>7} {'win%':>5}  {'gain':>6}")
        for snr in args.snr_grid:
            rec = by_point[(prof, snr)]
            gp = {n: cost.goodput_bps(bps, k, 1.0 - float(ok.mean()))
                  for n, (k, bps, ok) in rec.items()}
            fer = {n: 1.0 - float(ok.mean()) for n, (k, bps, ok) in rec.items()}

            # Incumbent criterion: fastest *ladder* rung that was error-free here.
            ef = [n for n in ladder_names if fer[n] == 0.0]
            ef_pick = max(ef, key=lambda n: rec[n][1]) if ef else None
            ef_gp = gp[ef_pick] if ef_pick else 0.0

            gp_pick = max(gp, key=lambda n: gp[n])
            wins, ci = bootstrap_winner(rec, cost, args.boot, rng)
            gain = (gp[gp_pick] / ef_gp) if ef_gp > 0 else float("inf")
            gs = "  n/a " if ef_gp == 0 else f"{gain:5.2f}x"
            print(f"  {snr:+6.0f}   {ef_pick or '(none error-free)':<22}{ef_gp:>7.0f}   "
                  f"{gp_pick:<22}{gp[gp_pick]:>7.0f} {wins[gp_pick]:>5.0%}  {gs}")

            summary["points"][f"{prof}/{snr:+.0f}"] = {
                "fer": fer, "goodput_bps": gp, "win_fraction": wins,
                "goodput_ci95": ci, "error_free_pick": ef_pick,
                "error_free_goodput_bps": ef_gp, "goodput_pick": gp_pick,
                "gain": None if ef_gp == 0 else gain}

    out = args.outdir / "goodput_selection_campaign.json"
    out.write_text(json.dumps(summary, indent=2, default=float))
    print(f"\nSummary written to {out}")
    print("A pick whose win% is not decisive is not actionable — say so rather than acting.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
