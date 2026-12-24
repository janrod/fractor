"""WS5.1 — the delay-spread bench: the deployable's per-rung decode cliff vs delay spread.

The question the WS5.2 geometry gate needs answered (todo_from_review_2026-08-29.md WS5):
the flown coherent rungs pin ``n_taps=6`` (≈5 symbols of tap support at 2400 baud ≈
2.08 ms), against a 2 ms / 4 ms / 8.8 ms delay-spread ladder (channel_sim.profiles
WS0.2 fixtures ``watterson_2ms_1hz`` / ``watterson_4ms_1hz`` / ``watterson_8p8ms_1hz``,
all at 1 Hz Doppler to isolate delay spread from fast fading). PACTOR-4 claims 8.8 ms.
So: does the deployable survive 2 ms, how fast does it fail at 4 and 8.8 ms, is the
failure a cliff or a slope, and — the bound on what a geometry change could buy without
a wire break — does widening the receiver's ``n_taps`` 6 → 10 (the most the moderate-safe
rungs' 20-symbol pilot run allows: LS needs ``2L-1`` known symbols, so
``L_max = (pilot_len+1)/2`` = 10) recover the 4 ms case?

Method (evidence class: **sim**). For each coherent rung and each delay profile, drive one
frame per seed through the *deployable* PHY (``RungLink``'s coherent build path:
``build_qam_link`` → ``OTALink`` / ``PassbandModem``, the same geometry every OTA result on
this project flew) at the flown ``n_taps=6``, over the WS0.2 Watterson channel at a range of
SNR@4k that brackets the rung's breakpoint. Report per (rung, delay_ms, snr):

  * **pre-FEC BER** — hard-decision disagreement of the first-turbo-iteration channel LLRs
    against the true codeword (``LLR < 0 ⇒ bit 1``, project convention). On punctured rungs
    (0, 1) it is measured over the *transmitted* (kept) positions only, since the punctured
    positions carry a zero LLR that is not a channel observation.
  * **FER / delivered** — a frame counts delivered iff it decoded *and* is bit-exact.
  * **SNR@4k (measured)** — the estimator's read on the wire, as a sanity check on injection.

``--n-taps`` overrides the receiver tap budget on the coherent rungs (the 6 → 10 recovery
control, question 3). It is receiver-only — the transmitted stream is bit-identical — but
capped per rung at ``(pilot_len+1)/2`` by the LS estimator's ``2L-1`` pilot-run requirement
(``modem.turbo_qam.QAMTurboLink._min_run_for``); a request past that is skipped with a note,
because a run one symbol short is underdetermined and ``estimate_channel_ls`` returns NaN.

Operating-point discipline (CLAUDE.md): every number in the JSON carries its (rung, delay_ms,
snr, n_taps, seeds). BLAS threads are pinned to 1 before ``import numpy`` (the 2.4× sweep
speedup the repo documents).

    # smoke grid (fast; the in-agent default)
    python scripts/run_delay_spread_bench.py --seeds 50
    # the 6 → 10 recovery control on the moderate-safe rungs
    python scripts/run_delay_spread_bench.py --seeds 50 --rungs v4-5 6 7 8 --n-taps 10
    # a deeper, denser run for a later session
    python scripts/run_delay_spread_bench.py --full

Fidelity caveat, stated up front (measurement discipline): the deployable frame is ~1.7 s of
audio, which is short against a 1 Hz Doppler's coherence, so each seed sees a near
quasi-static realisation of the fade — the per-frame fade rate is under-resolved (the
Watterson model warns of it). That is fine for a *delay-spread* cliff, which is a tap-support
effect and is what this bench isolates; all three profiles share the identical 1 Hz Doppler,
so the comparison across delay is like-for-like. Fast-fading collapse is WS5.4's question, not
this one, and is not what these numbers bound.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
           "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np  # noqa: E402

from arq.rate_control import DEFAULT_LADDER  # noqa: E402
from channel_sim.profiles import make_profile  # noqa: E402

# The delay-spread ladder: name → nominal delay in ms (for the JSON / table axis). The three
# 1 Hz WS0.2 fixtures are the measurement (channel_sim.profiles); ``ccir_good`` (0.5 ms) and
# ``ccir_moderate`` (1 ms) are the *low-delay anchors* — same 2-path Watterson model, shorter
# delay — so the delay-spread cliff can be read against a baseline and the quasi-static-fade
# outage floor (a short frame vs 1 Hz Doppler; see the module docstring) separated from the
# incremental cost of delay. They carry a higher Doppler (0.1 / 0.5 Hz), so they are anchors,
# not part of the fixed-Doppler 1 Hz sweep — read them for the low-delay end only.
DELAY_PROFILES: dict[str, float] = {
    "ccir_good": 0.5,
    "ccir_moderate": 1.0,
    "watterson_2ms_1hz": 2.0,
    "watterson_4ms_1hz": 4.0,
    "watterson_8p8ms_1hz": 8.8,
    # WS5.2 delay-spread ISOLATION variants (0.1 Hz Doppler; near-static fade). Re-run of the
    # three delay points with the flat-fading confound removed (channel_sim.profiles; the
    # WS5.1 note's Confound 1). --low-doppler selects these in place of the 1 Hz fixtures.
    "watterson_2ms_0p1hz": 2.0,
    "watterson_4ms_0p1hz": 4.0,
    "watterson_8p8ms_0p1hz": 8.8,
}

# The measurement profiles proper: fixed 1 Hz Doppler, delay swept. The default sweep.
MEASUREMENT_PROFILES = ["watterson_2ms_1hz", "watterson_4ms_1hz", "watterson_8p8ms_1hz"]

# WS5.2 isolation sweep: the same three delays at 0.1 Hz Doppler (delay isolated from fading).
LOW_DOPPLER_PROFILES = [
    "watterson_2ms_0p1hz", "watterson_4ms_0p1hz", "watterson_8p8ms_0p1hz"]

# The coherent (deployable) rungs — indices into DEFAULT_LADDER whose turbo_config is set.
COHERENT_RUNGS = [i for i, p in enumerate(DEFAULT_LADDER) if p.turbo_config is not None]

# A representative default subset spanning BPSK → 16-QAM in both frame families, so a
# smoke-scale in-agent run finishes: the moderate-safe family (pilot_len=20, widenable to
# L=10) 8/7/6/5 and two good-channel rungs (pilot_len=12, L-capped at 6) 4/2. Full ladder
# via --full / explicit --rungs.
DEFAULT_RUNGS = [3, 13, 2, 12, 11]

SYMBOL_RATE = 2400.0  # modem.passband default baud; one symbol ≈ 0.4167 ms.


class DeployableRung:
    """The deployable coherent PHY for one rung, with an optional receiver tap override.

    Mirrors ``arq.phy.RungLink._build_coherent`` (the single consolidated build path — never
    a hand-wired PHY, CLAUDE.md) but exposes the pieces the bench needs: the true codeword
    for pre-FEC BER, the puncturer's kept positions, and the ability to rebuild the receive
    equalizer at a wider ``n_taps`` without changing the transmitted stream (receiver-only,
    per ``RungLink``'s ``frac_spaced`` precedent).
    """

    def __init__(self, rate_idx: int, n_taps: int | None = None,
                 pilot_len: int | None = None):
        from modem.otalink import OTALink, OTALinkConfig
        from modem.passband import PassbandModem
        from modem.turbo_qam import QAMTurboLink, build_qam_link

        self.rate_idx = int(rate_idx)
        self.plan = DEFAULT_LADDER[self.rate_idx]
        cfg = self.plan.turbo_config
        if cfg is None:
            raise ValueError(f"rung {rate_idx} ({self.plan.name}) is not coherent")
        self.flown_n_taps = cfg.n_taps
        self.flown_pilot_len = cfg.pilot_len

        # The dense-pilot lever (WS5.2). A ``pilot_len`` override widens the pilot RUN so a
        # wider equalizer's LS estimate is DETERMINED — the fix the WS5.1 n_taps=10 leg
        # lacked (it cranked n_taps on the shipped 12/20-symbol runs, so LS was
        # underdetermined and BER went worse — a methodology artefact, not "wider doesn't
        # help"; docs/bench_results/delay_spread_ws5.md Confound 2). Unlike the receiver-only
        # n_taps override, a wider pilot run changes the *transmitted* frame — this IS a
        # candidate dense-pilot wire, and its pilot-overhead cost (below) is the WS5.2 price.
        self.flown_pilot_len = cfg.pilot_len
        eff_pilot = self.flown_pilot_len if pilot_len is None else int(pilot_len)
        self.pilot_len = eff_pilot
        self.pilot_widened = eff_pilot != self.flown_pilot_len
        # LS needs 2L-1 known symbols in a run (QAMTurboLink._min_run_for); the pilot run is
        # the binding one, and the (widened) pilot_len is what sets the cap now.
        self.max_n_taps = (eff_pilot + 1) // 2

        eff_taps = self.flown_n_taps if n_taps is None else int(n_taps)
        self.requested_n_taps = eff_taps
        self.n_taps_capped = eff_taps > self.max_n_taps
        eff_taps = min(eff_taps, self.max_n_taps)
        self.n_taps = eff_taps

        # Build TX+RX with the effective (n_taps, pilot_len). When pilot_len is overridden the
        # transmitted stream changes with it (a real dense-pilot frame); when only n_taps is
        # overridden the wire is bit-identical to the flown TX (receiver-only, per RungLink's
        # frac_spaced precedent). Either way TX and RX share one config, so the frame the
        # receiver expects is exactly the one transmitted.
        rx_cfg = QAMTurboConfig_with_taps(cfg, eff_taps, eff_pilot)
        link = build_qam_link(rx_cfg)
        self.link: QAMTurboLink = link
        self.code = link.code
        self.ota = OTALink(link, PassbandModem(), OTALinkConfig(ls=16, m=16))
        self.fs = self.ota.pm.audio_fs
        self._meta = link.modulate(np.zeros(self.code.k, dtype=int))[1]
        self._kept = None if link.punc is None else np.asarray(link.punc.kept_idx)

        # Pilot-overhead accounting (WS5.2 cost side). frame_symbols scales with pilot_len;
        # compare the widened frame against the flown geometry to price the dense-pilot frame.
        self.frame_symbols = int(self.link.frame_symbols())
        flown_link = build_qam_link(
            QAMTurboConfig_with_taps(cfg, self.flown_n_taps, self.flown_pilot_len))
        self.flown_frame_symbols = int(flown_link.frame_symbols())
        # Airtime overhead ratio: dense-pilot frame airtime / flown frame airtime, at the
        # SAME payload (both carry code.k info bits). >1.0 = the pilot cost; goodput scales
        # by its inverse when the frame delivers.
        self.airtime_overhead = self.frame_symbols / self.flown_frame_symbols

    @property
    def k(self) -> int:
        return int(self.code.k)

    def transmit(self, message: np.ndarray) -> np.ndarray:
        audio, _ = self.ota.transmit_burst([np.asarray(message, dtype=int)])
        # Bracket the keying silence the SNR estimator needs (RungLink.LEAD/TAIL_SILENCE_S).
        lead = np.zeros(int(round(0.3 * self.fs)))
        tail = np.zeros(int(round(0.1 * self.fs)))
        return np.concatenate([lead, np.asarray(audio, dtype=float), tail])

    def receive(self, audio: np.ndarray):
        """Return (pre_fec_ber, delivered, converged, snr4k_db) for one frame or a miss."""
        try:
            results, info = self.ota.receive_burst(audio, self._meta, 1)
        except Exception:
            return None
        if not results or results[0] is None:
            snr = getattr(info, "snr4k_db", float("nan")) if info is not None else float("nan")
            return dict(pre_fec_ber=None, delivered=False, converged=False, snr4k_db=snr)
        return results[0], info


def QAMTurboConfig_with_taps(cfg, n_taps, pilot_len=None):
    """A copy of the ladder rung's QAMTurboConfig with ``n_taps`` (and optionally
    ``pilot_len``) overridden.

    dataclasses.replace on the frozen-ish config; keeps every other geometry field (framing,
    puncturing, code rate) exactly as the ladder pins it. Overriding ``n_taps`` alone is a
    receiver-only change; overriding ``pilot_len`` too widens the pilot RUN (a real
    dense-pilot frame — the WS5.2 lever) so a wider equalizer's LS estimate is determined.
    """
    import dataclasses

    if pilot_len is None:
        return dataclasses.replace(cfg, n_taps=int(n_taps))
    return dataclasses.replace(cfg, n_taps=int(n_taps), pilot_len=int(pilot_len))


def pre_fec_ber(result, codeword: np.ndarray, kept_idx) -> float | None:
    """Hard-decision pre-FEC BER from the first-iteration channel LLRs.

    ``LLR < 0 ⇒ bit 1`` (fec.bp_decoder / modem.constellation convention). On a punctured
    rung the depunctured LLR is zero at punctured positions (fec.puncturer.depuncture) — those
    are not channel observations, so the rate is taken over the transmitted (kept) positions
    only. ``None`` if the receiver produced no channel LLR (e.g. acquisition failed).
    """
    llr = getattr(result, "channel_llr", None)
    if llr is None:
        return None
    llr = np.asarray(llr, dtype=float)
    hard = (llr < 0).astype(int)
    cw = np.asarray(codeword, dtype=int)
    if kept_idx is not None:
        return float(np.mean(hard[kept_idx] != cw[kept_idx]))
    return float(np.mean(hard != cw))


def sweep_point(rung: DeployableRung, profile: str, snr_db: float, seeds: int,
                base_seed: int) -> dict:
    """One (rung, profile, snr) cell: aggregate pre-FEC BER / FER over ``seeds`` trials."""
    delivered = 0
    converged = 0
    pre_bers: list[float] = []
    snr_meas: list[float] = []
    misses = 0
    for s in range(seeds):
        seed = base_seed + 1_000_003 * s
        rng = np.random.default_rng(seed)
        msg = rng.integers(0, 2, rung.k)
        cw = rung.code.encode(msg)
        audio = rung.transmit(msg)
        # Fresh channel realisation per seed (fade + AWGN both keyed off ``seed``).
        ch = make_profile(profile, fs=rung.fs, snr4k_db=snr_db, seed=seed)
        rx = ch(audio)
        out = rung.receive(rx)
        if out is None or isinstance(out, dict):
            misses += 1
            if isinstance(out, dict) and np.isfinite(out.get("snr4k_db", np.nan)):
                snr_meas.append(out["snr4k_db"])
            continue
        result, info = out
        pb = pre_fec_ber(result, cw, rung._kept)
        if pb is not None:
            pre_bers.append(pb)
        snr = getattr(info, "snr4k_db", float("nan"))
        if np.isfinite(snr):
            snr_meas.append(snr)
        if result.converged:
            converged += 1
        if result.converged and not np.any(np.asarray(result.message_bits) != msg):
            delivered += 1
    fer = 1.0 - delivered / seeds
    return {
        "rung": rung.rate_idx,
        "name": rung.plan.name,
        "profile": profile,
        "delay_ms": DELAY_PROFILES[profile],
        "snr4k_db": snr_db,
        "n_taps": rung.n_taps,
        "seeds": seeds,
        "delivered": delivered,
        "converged": converged,
        "acq_misses": misses,
        "fer": fer,
        "pre_fec_ber_mean": (float(np.mean(pre_bers)) if pre_bers else None),
        "pre_fec_ber_median": (float(np.median(pre_bers)) if pre_bers else None),
        "snr4k_meas_mean": (float(np.mean(snr_meas)) if snr_meas else None),
    }


def run(rungs, profiles, snrs, seeds, base_seed, n_taps_override, pilot_len_override=None):
    rows = []
    for ridx in rungs:
        try:
            rung = DeployableRung(ridx, n_taps=n_taps_override,
                                  pilot_len=pilot_len_override)
        except ValueError as e:
            print(f"  skip rung {ridx}: {e}")
            continue
        note = ""
        if rung.n_taps_capped:
            note = (f"  (requested n_taps={rung.requested_n_taps} capped to "
                    f"{rung.n_taps} by pilot_len={rung.pilot_len} → L_max={rung.max_n_taps})")
        pilot_note = ""
        if rung.pilot_widened:
            pilot_note = (f"  DENSE PILOT: pilot_len {rung.flown_pilot_len}→{rung.pilot_len}, "
                          f"airtime {rung.airtime_overhead:.3f}× flown "
                          f"({rung.frame_symbols} vs {rung.flown_frame_symbols} sym)")
        print(f"\nrung {ridx} {rung.plan.name}  n_taps={rung.n_taps} "
              f"(flown {rung.flown_n_taps}, cap {rung.max_n_taps}){note}{pilot_note}")
        print(f"  {'delay':>6} {'snr':>5}  {'FER':>6} {'preBER':>7} "
              f"{'deliv':>7} {'acqmiss':>7} {'snrMeas':>7}")
        for profile in profiles:
            for snr in snrs:
                r = sweep_point(rung, profile, snr, seeds, base_seed)
                r["pilot_len"] = rung.pilot_len
                r["flown_pilot_len"] = rung.flown_pilot_len
                r["pilot_widened"] = rung.pilot_widened
                r["frame_symbols"] = rung.frame_symbols
                r["flown_frame_symbols"] = rung.flown_frame_symbols
                r["airtime_overhead"] = rung.airtime_overhead
                rows.append(r)
                pb = "-" if r["pre_fec_ber_mean"] is None else f"{r['pre_fec_ber_mean']:.3f}"
                sm = "-" if r["snr4k_meas_mean"] is None else f"{r['snr4k_meas_mean']:.1f}"
                print(f"  {r['delay_ms']:>5.1f}m {snr:>5.1f}  {r['fer']:>6.3f} "
                      f"{pb:>7} {r['delivered']:>3}/{seeds:<3} {r['acq_misses']:>7} {sm:>7}")
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rungs", type=int, nargs="*", default=None,
                    help=f"coherent rung indices (default {DEFAULT_RUNGS}); "
                         f"coherent rungs are {COHERENT_RUNGS}")
    ap.add_argument("--profiles", nargs="*", default=None,
                    help="delay-spread profiles (default: the three 1 Hz WS0.2 fixtures; "
                         "--full adds the ccir_good/ccir_moderate low-delay anchors)")
    ap.add_argument("--snrs", type=float, nargs="*", default=None,
                    help="SNR@4k grid in dB (default a coarse bracket 4..20)")
    ap.add_argument("--seeds", type=int, default=50, help="trials per point (>=50 to see the cliff)")
    ap.add_argument("--base-seed", type=int, default=20260829)
    ap.add_argument("--n-taps", type=int, default=None,
                    help="override the receiver tap budget (the 6->10 recovery control); "
                         "capped per rung at (pilot_len+1)/2")
    ap.add_argument("--pilot-len", type=int, default=None,
                    help="override the pilot RUN length (the WS5.2 dense-pilot lever). "
                         "Widen this ALONGSIDE --n-taps so a wider equalizer's LS estimate "
                         "is determined (needs pilot_len >= 2*n_taps-1). Changes the "
                         "transmitted frame; the pilot-overhead cost is recorded per row.")
    ap.add_argument("--low-doppler", action="store_true",
                    help="WS5.2 isolation: sweep the 0.1 Hz Doppler delay variants "
                         "(delay spread isolated from flat fading) instead of the 1 Hz fixtures")
    ap.add_argument("--full", action="store_true",
                    help="full coherent ladder, denser SNR grid, 100 seeds")
    ap.add_argument("--out", default="results/delay_spread_bench.json")
    args = ap.parse_args(argv)

    rungs = args.rungs if args.rungs is not None else (COHERENT_RUNGS if args.full else DEFAULT_RUNGS)
    if args.profiles is not None:
        profiles = args.profiles
    elif args.low_doppler:
        profiles = LOW_DOPPLER_PROFILES
    elif args.full:
        profiles = list(DELAY_PROFILES)  # anchors + the three measurement fixtures
    else:
        profiles = MEASUREMENT_PROFILES
    if args.snrs is not None:
        snrs = args.snrs
    elif args.full:
        snrs = [4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0]
    else:
        snrs = [6.0, 10.0, 14.0, 18.0]
    seeds = 100 if args.full else args.seeds

    mode = "WS5.2 delay-spread ISOLATION (0.1 Hz)" if args.low_doppler else "WS5.1 delay-spread"
    print(f"{mode} bench — deployable coherent PHY, flown n_taps=6 "
          f"(override n_taps={args.n_taps}, pilot_len={args.pilot_len}); "
          f"{seeds} seeds/point; evidence class: sim")
    print(f"profiles={profiles}  snrs={snrs}  rungs={rungs}")

    with warnings.catch_warnings():
        # The Doppler under-resolution over a ~1.7 s frame is expected and documented in the
        # module docstrings — at 1 Hz for delay isolation, and doubly so at 0.1 Hz where a
        # near-static fade is precisely the point (isolate delay spread from the fade rate).
        warnings.filterwarnings("ignore", message="Doppler spectrum under-resolved")
        rows = run(rungs, profiles, snrs, seeds, args.base_seed, args.n_taps,
                   pilot_len_override=args.pilot_len)

    out = {
        "evidence_class": "sim",
        "mode": "isolation_0p1hz" if args.low_doppler else "ws5.1_1hz",
        "flown_n_taps": 6,
        "flown_pilot_len": {5: 20, 6: 20, 7: 20, 8: 20, 0: 12, 1: 12, 2: 12, 3: 12, 4: 12},
        "n_taps_override": args.n_taps,
        "pilot_len_override": args.pilot_len,
        "symbol_rate_baud": SYMBOL_RATE,
        "seeds_per_point": seeds,
        "profiles": {p: DELAY_PROFILES[p] for p in profiles},
        "snrs_db": snrs,
        "rungs": rungs,
        "rows": rows,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2))
    print(f"\nwrote {len(rows)} rows -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
