"""The consolidated station, end to end in simulation — the gate before the air.

Two complete stations talk to each other through a simulated HF audio channel: the burst-mode
turn protocol (:mod:`arq.turn`) over the adaptive link (:mod:`arq.link`) over the ladder
(:mod:`arq.phy`). Nothing is pinned, nothing is hand-wired, nothing is faked — the rung is
chosen from the SNR each end *measures* and reports, and both ends derive the same rung from
the same report.

This is the acceptance run for the consolidation. What it proves, per SNR point:

* **Delivery** — the payload arrives bit-exact.
* **Clean close** — both ends reach DONE, so the 400 m field failure cannot recur silently.
* **Rate adaptation actually moved** — the rung selected tracks the channel instead of
  sitting on the anchor, which is the thing no live station has ever done.
* **Telemetry is real** — the SNR reported on the wire is measured, it is compared here
  against the channel's true SNR, and since todo 1.6b that comparison is **gated**
  (:func:`snr_tolerance_db`) so a fabricated or broken estimate cannot pass.

The sample-rate plumbing mirrors ``scripts/stations/station_v0_03.py`` line for line: the
default ladder is the anchor's own rate (``--allow-cross-fs`` restores the 4 kHz crawl rungs),
the channel is built at the card's 48 kHz, and each burst is charged the airtime of the rung it
was actually keyed at (todo 1.12).

Run::

    python scripts/run_station_sim.py                      # default sweep
    python scripts/run_station_sim.py --snrs 6 12 18 --bytes 2000
    python scripts/run_station_sim.py --no-adaptive        # pinned-anchor control
    python scripts/run_station_sim.py --allow-cross-fs     # keep the crawl rungs on the ladder
"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np  # noqa: E402

from arq.compression import compress as _compress  # noqa: E402
from arq.frame import dequantize_snr, quantize_snr  # noqa: E402
from arq.link import COHERENT_CONTROL_FLOOR_DB  # noqa: E402
from arq.phy import RungLink, session_rungs  # noqa: E402
from arq.rate_control import DEFAULT_LADDER, RateController  # noqa: E402
from arq.stack import StackSettings, build_stack  # noqa: E402  (the one wiring, owner GO 2026-11-25)
from arq.turn import TurnRole  # noqa: E402
from radio.hardware import MockAudio, MockRig, run_transaction  # noqa: E402
from radio.tnc import make_hf_channel, make_measured_hf_channel  # noqa: E402
from scripts._sweep import write_result
from arq.link import DeliveryFeed  # noqa: E402
# The station's own post-decode body: the gate must exercise what `live()` runs after a window
# decodes, not a restatement of it (WS2 wiring prep).
from scripts.stations.station_v0_03 import RxTurn, SessionLog  # noqa: E402


_WORDS = (
    "field day report coastal site conditions marginal morning heavy fading twenty metres "
    "improving after local noon ionosphere settled logged contacts search pounce across "
    "pacific surprised everyone antenna compromise vertical seawater ground battery held "
    "better expected solar controller absorption next time second radio proper dipole "
    "forty start log earlier weather turned overcast wind picked up tent held station "
    "operators rotated every hour coffee ran out before the final session propagation "
    "opened briefly toward europe then closed again just as quickly grid square locator "
    "signal report five nine both ways thanks for the contact seventy three"
).split()


def _prose(n_bytes: int, seed: int = 11) -> bytes:
    """Deterministic natural-language-like text of exactly ``n_bytes``.

    NOT a repeated template. An earlier version of this harness repeated one sentence, which
    compresses ~10x and turned a goodput measurement into a statement about the test data --
    it reported 24 kbps effective where realistic prose gives ~1.7x. Sampling words from a
    fixed vocabulary reproduces natural-language redundancy (and so a realistic compression
    ratio) without repeating verbatim.
    """
    rng = np.random.default_rng(seed)
    out = bytearray()
    while len(out) < n_bytes:
        out += (" ".join(_WORDS[i] for i in rng.integers(0, len(_WORDS), 12))).encode() + b". "
    return bytes(out[:n_bytes])


# --------------------------------------------------------------------------- #
# The SNR tolerance schedule (todo 1.6b).
#
# `snr_error_db` has been computed and PRINTED by this harness since it was written and read
# by no gate anywhere, which is how the v0.01 station flew a fabricated constant 10.0 dB
# report for months. The gate below closes that. Every number in it is DERIVED LIVE from the
# three constants that decide what an SNR error costs, so a controller or ladder change breaks
# the test rather than silently moving the gate:
#
#   1. the ladder's own floor spacing  (`DEFAULT_LADDER[r].snr_floor_db`)
#   2. the controller's guard band     (`RateController().margin_db` = 1.0 dB, applied as
#                                       `snr4k_db >= floor + margin_db`)
#   3. the wire quantiser              (`arq.frame.quantize_snr`, signed half-dB, so the wire
#                                       itself spends +-0.25 dB before the estimator errs)
#
# The requirement, stated before any measurement: a reported SNR must not be able to move the
# rung selection by more than ONE rung on its own.
# --------------------------------------------------------------------------- #
def _family_floors(same_fs_as_anchor: bool, regime: str | None = None) -> list[float]:
    """Sorted distinct `snr_floor_db` of the session ladder's coherent (or crawl) family, optionally
    only the rungs scored on one regime (`arq.rate_control.own_regime`). Since programme B
    (2026-10-11) each floor is measured on its rung's own regime, so floors of the calm (`good`)
    and moderate rungs are on different channels and their difference is no selection boundary:
    spacing is taken within a regime."""
    from arq.rate_control import own_regime
    rungs = session_rungs()
    anchor_fs = RungLink(rungs[0]).fs
    return sorted({DEFAULT_LADDER[r].snr_floor_db for r in rungs
                   if (RungLink(r).fs == anchor_fs) is same_fs_as_anchor
                   and (regime is None or own_regime(DEFAULT_LADDER[r]) == regime)})


def _gaps(floors: list[float]) -> list[float]:
    return [b - a for a, b in zip(floors, floors[1:]) if b > a]


_COHERENT_FLOORS = _family_floors(True, "moderate")   # the dense family: [-3, 1, 4.7, 8.5, 9.7]
_CALM_FLOORS = _family_floors(True, "good")             # the lean family: [5.2, 9.3, 17.9]
_CRAWL_FLOORS = _family_floors(False)              # [-22.5, -17, -11, -7, -2]
_MARGIN_DB = RateController().margin_db            # 1.0
_QUANT_STEP_DB = dequantize_snr(quantize_snr(0.0) + 1) - dequantize_snr(quantize_snr(0.0))
_MIN_RUNG_GAP_DB = min(_gaps(_COHERENT_FLOORS) + _gaps(_CALM_FLOORS))   # 1.2 (rungs 2/12) since B
# Within each block-size family (k = 96 crawl 16/17/18; k = 972 mid 19/20/21). Rungs 4 and 7
# declared the same -11.0 until programme B and `_gaps` skips equal floors, so that pair was never in
# this spacing; their measured floors differ by 0.7 dB (-11.9 / -11.2) and rung 7 dominates rung 4
# for data, so the pair still is not a selection boundary this gate should be sized on.
_CRAWL_BY_K = [sorted({DEFAULT_LADDER[r].snr_floor_db for r in session_rungs()
                       if DEFAULT_LADDER[r].mode == "robust" and DEFAULT_LADDER[r].block_bits == k})
               for k in (96, 972)]
_MIN_CRAWL_GAP_DB = min(g for fam in _CRAWL_BY_K for g in _gaps(fam))   # 3.9 (rungs 8/9)
# Deep-band tolerance. `gap - margin` was right while the deep family was only 16/17/18, whose
# floors are 3-6 dB apart. Rung 7 (2026-09-22) lands at -10.0 dB, ONE dB above rung 4's -11,
# and `gap - margin` then collapses to 0.0 -- a tolerance inside the wire quantiser's own
# rounding, which the assertion below correctly refuses.
#
# The coherent family has had a 1.0 dB pair all along (rung v4-7 at +2 against rung v4-4 at +3) and
# answers it with HALF THE GAP, not gap-minus-margin: half the spacing is what stops an error
# reaching the neighbour's boundary from the midpoint. Applying the same rule here leaves the
# old family's tolerance unchanged (gap 3 -> max(2.0, 1.5) = 2.0) and gives the new pair the
# coherent rule (gap 1 -> max(0.0, 0.5) = 0.5).
#
# The real consequence, recorded rather than hidden: between -11 and -10 dB@4k the SNR report
# must be good to 0.5 dB, because rung 7 carries 3.7x rung 4's rate and one dB separates
# them. That is the same accuracy the coherent tight pair already demands, and the station
# measures 0.1-0.2 dB against channel truth.
#
# Rung 6's P9 re-point (2026-10-02, -20.0 -> -22.5 dB) widened the tightest crawl spacing from
# 3.0 to 4.0 dB, so this derivation would LOOSEN the deep band 2.0 -> 3.0 dB. It is an upper bound
# ("an error this size cannot skip a rung"), not a target: the station enforces the shipped
# ``modem.snr.SNR_REPORT_TOL_ROBUST_DB`` (2.0) and its estimator meets it, so a ladder change that
# opens a gap must not quietly relax the gate the in-burst N0 work was measured against. Clamped
# at the shipped constant; a ladder change that TIGHTENS the spacing still tightens it.
from modem.snr import SNR_REPORT_TOL_ROBUST_DB as _SHIPPED_ROBUST_TOL_DB  # noqa: E402
_DEEP_TOL_DB = min(max(_MIN_CRAWL_GAP_DB - _MARGIN_DB, _MIN_CRAWL_GAP_DB / 2.0),
                   _SHIPPED_ROBUST_TOL_DB)
# The top of the pair that sets the minimum spacing, and the first ladder floor above it: the
# boundary where the ladder's fast half begins and a wrong rung costs the most throughput.
_TIGHT_PAIR = next((a, b) for fam in (_COHERENT_FLOORS, _CALM_FLOORS)
                   for a, b in zip(fam, fam[1:]) if b - a == _MIN_RUNG_GAP_DB)
_TIGHT_PAIR_TOP = _TIGHT_PAIR[1]
# The band edge: the first floor above the tight pair, or the pair's own lower floor when the pair
# tops its family (rungs 2/12 at +8.5/+9.7 since programme B). Clamped at the +6.0 dB edge the
# station has enforced since 2026-09-22, as the tolerances are: a ladder change may widen the
# strict band, it must not quietly shrink it.
_FAST_BAND_DB = min(min([f for f in _COHERENT_FLOORS if f > _TIGHT_PAIR_TOP] or [_TIGHT_PAIR[0]]),
                    6.0)

#: ``((snr4k_db floor, tolerance_db), ...)``, most permissive band last. Derived, not fitted:
#:
#: * ``>= +6 dB``  -> **0.5 dB**, half the ladder's minimum rung spacing. The controller's
#:   1.0 dB margin absorbs the rest, and the +-0.25 dB quantiser sits inside it.
#: * ``-5 .. +6 dB`` -> **1.0 dB**, exactly ``margin_db``. An error this size can cost one rung
#:   but cannot skip one. -5.0 dB@4k is :data:`arq.link.COHERENT_CONTROL_FLOOR_DB`, the anchor's
#:   own control floor, so the band edge is the link's number, not a chosen one.
#: * ``< -5 dB`` -> **2.0 dB**: below the coherent control floor only the crawl family exists
#:   and its floors are spaced 3-6 dB, so ``min_crawl_gap - margin_db`` still cannot skip a rung.
# Fast band clamped at the shipped coherent constant, exactly as the deep band is clamped above:
# retiring rung v4-4 (2026-10-10, rung 11 replaces it at rung v4-7's +2.0 floor) removed the 1.0 dB
# pair and would LOOSEN this band 0.5 -> 1.0 dB. A ladder change may tighten the gate the
# station enforces; it must not quietly relax it.
from modem.snr import SNR_REPORT_TOL_COHERENT_DB as _SHIPPED_COHERENT_TOL_DB  # noqa: E402
_FAST_TOL_DB = min(_MIN_RUNG_GAP_DB / 2.0, _SHIPPED_COHERENT_TOL_DB)
SNR_TOLERANCE_SCHEDULE: tuple[tuple[float, float], ...] = (
    (_FAST_BAND_DB, _FAST_TOL_DB),
    (COHERENT_CONTROL_FLOOR_DB, _MARGIN_DB),
    (float("-inf"), _DEEP_TOL_DB),
)
assert all(tol > _QUANT_STEP_DB / 2.0 for _edge, tol in SNR_TOLERANCE_SCHEDULE), \
    "a tolerance inside the wire quantiser's own rounding would gate noise, not the estimator"

#: A row with fewer finite reports than this has no SNR claim to gate (it records
#: ``"insufficient-reports"`` and does not affect the section's pass).
MIN_SNR_REPORTS = 3


def snr_tolerance_db(snr4k_db: float) -> float:
    """Tolerance on ``|reported - true|`` SNR@4k at an operating point of ``snr4k_db``."""
    for edge, tol in SNR_TOLERANCE_SCHEDULE:
        if snr4k_db >= edge:
            return tol
    raise AssertionError("SNR_TOLERANCE_SCHEDULE must end at -inf")     # pragma: no cover


def describe_snr_schedule() -> str:
    """The schedule and the three live constants it is derived from, for the printed header."""
    bands = []
    for edge, tol in SNR_TOLERANCE_SCHEDULE:
        bands.append(f"{tol:.2f} dB below {SNR_TOLERANCE_SCHEDULE[-2][0]:+.1f} dB"
                     if edge == float("-inf") else f"{tol:.2f} dB at >= {edge:+.1f} dB")
    return (", ".join(bands) + f" [derived: min rung gap {_MIN_RUNG_GAP_DB:.1f} dB, "
            f"margin_db {_MARGIN_DB:.1f}, wire quantiser {_QUANT_STEP_DB:.2f} dB, "
            f"min crawl gap {_MIN_CRAWL_GAP_DB:.1f} dB]")


def _gate_label(row: dict) -> str:
    """``pass (tol 1.00)`` — the gate verdict and the tolerance it was taken against."""
    return f"{row['snr_gate']} (tol {row['snr_tolerance_db']:.2f})"


def session_ladder(allow_cross_fs: bool = False) -> list[int] | None:
    """The rungs a station flies, mirroring ``station_v0_03.build`` (its R1/D-1 block).

    The ladder spans two sample rates -- 48 kHz coherent, 4 kHz robust crawl -- while a sound
    card runs at exactly one, so the live station keeps only the rungs that share the ANCHOR's
    rate unless the operator passes ``--allow-cross-fs``. The harness has to make the same
    choice or it measures a configuration no station flies.
    """
    if allow_cross_fs:
        return None
    all_rungs = session_rungs()
    anchor_fs = RungLink(all_rungs[0]).fs
    return [r for r in all_rungs if RungLink(r).fs == anchor_fs]


def harness_settings(*, frac_spaced: bool = False, acq_gate_k: float | None = None,
                     robust_control: bool = False) -> StackSettings:
    """This harness's :class:`arq.stack.StackSettings`: the station's, except where `arq.stack.HARNESS_DIFFERENCES`
    declares a reason (the one wiring, owner GO 2026-11-25, `prd_harnesses_2026-11-25.md` §6; before it this module
    copied the station's link and TurnConfig blocks, and the copy ran the adaptive burst cap at TurnConfig's 64 where the
    station caps it at 16, and the coded acknowledgement where the station runs the detected ACK)."""
    return StackSettings(t2=bool(frac_spaced), robust_establish=bool(robust_control), known_bits="off",
                         allow_cross_fs=True, acq_gate_k=acq_gate_k)


def build_stack_pair(*, adaptive: bool = True, chase: bool = True, frac_spaced: bool = False,
                     acq_gate_k: float | None = None, allow_cross_fs: bool = False, rungs: list[int] | None = None,
                     robust_control: bool = False, payload: bytes = b"", session_id: int = 42,
                     declared_doppler: float | None = None):
    """Both ends through `arq.stack.build_stack`, the station's own wiring. An explicit ``rungs`` pins the ladder (the
    way the A-table pins a rung) and overrides the fs filter; ``None`` takes :func:`session_ladder`."""
    settings = harness_settings(frac_spaced=frac_spaced, acq_gate_k=acq_gate_k, robust_control=robust_control)
    ladder = rungs if rungs is not None else session_ladder(allow_cross_fs)
    arms = {"adaptive": adaptive, "chase": chase}
    a = build_stack(settings, role=TurnRole.INITIATOR, session_id=session_id, data=payload,
                    declared_doppler=declared_doppler, rungs=ladder, link_kwargs=arms)
    b = build_stack(settings, role=TurnRole.RESPONDER, session_id=session_id, declared_doppler=declared_doppler,
                    rungs=ladder, link_kwargs=arms)
    return a, b


def run_session(payload: bytes, snr4k_db: float, *, doppler_hz: float | None = 0.3,
                cfo_hz: float = 8.0, adaptive: bool = True, chase: bool = True,
                frac_spaced: bool = False, max_keydowns: int = 60, seed: int = 1,
                acq_gate_k: float | None = None, allow_cross_fs: bool = False,
                robust_control: bool = False,
                rungs: list[int] | None = None, olla: bool = True,
                measured: str | None = None, measured_partner: str | None = None,
                measured_delay_ms: float = 1.0) -> dict:
    """One complete two-station session through a simulated channel.

    The sample-rate plumbing is the STATION'S, line for line (``station_v0_03.dry_run``), not a
    restatement of it: a :class:`~radio.hardware.MockAudio` card at 48 kHz with the channel
    built at the card's rate, each burst played at the KEYED rung's rate, the capture taken at
    the ladder's widest rate, and the airtime charged at ``audio.size / fs_tx``. Before this the
    harness built the channel at the anchor's rate and charged every burst at it, which
    mis-scaled a 4 kHz crawl key-down's noise by 10.8 dB and under-charged its airtime 12x
    (todo 1.12). A harness that resamples by hand can drift from the station again; a harness
    that calls the station's own five lines cannot.
    """
    # `declared_doppler` as `station_v0_03.build` passes it (`--doppler`): the station's post-decode body falls back to
    # the NEGOTIATED operand, which needs both ends to declare.
    (a_link, A), (b_link, B) = build_stack_pair(
        adaptive=adaptive, chase=chase, frac_spaced=frac_spaced, acq_gate_k=acq_gate_k,
        allow_cross_fs=allow_cross_fs, rungs=rungs, robust_control=robust_control, payload=payload,
        declared_doppler=doppler_hz)
    # The mock models the CARD, not a rung: one device rate (48 kHz, what a USB codec does),
    # resampling around each play/record, so ONE channel at that rate is correct for both PHY
    # families. `cap_fs` is the ladder's widest rate — a 4 kHz capture would irreversibly
    # destroy the top half of a coherent burst.
    cap_fs = a_link.capture_fs
    rig = MockRig()
    if measured:
        chan = make_measured_hf_channel(
            48000.0, measured, partner=measured_partner,
            delay_ms=measured_delay_ms, cfo_hz=cfo_hz, snr4k_db=snr4k_db, seed=seed)
    else:
        chan = make_hf_channel(48000.0, cfo_hz=cfo_hz, snr4k_db=snr4k_db, seed=seed)
    dev = MockAudio(device_fs=48000.0, channel=chan)

    action, tx, rx = A.start(), (A, a_link), (B, b_link)
    keydowns = 0
    rungs_used: list[int] = []
    snr_reports: list[float] = []
    airtime_s = 0.0
    # One station post-decode body per end, carrying its session's OLLA high-water and peer
    # record. `SessionLog(None)` is the station's own no-op log; prints off for the harness.
    quiet = SessionLog(None, {})
    turns = {id(A): RxTurn(a_link, A, quiet, verbose=False,
                           feed=DeliveryFeed() if olla else None),
             id(B): RxTurn(b_link, B, quiet, verbose=False,
                           feed=DeliveryFeed() if olla else None)}

    for _step in range(max_keydowns):
        if A.done and B.done:
            break
        heard: list = []
        snr, used = float("nan"), None
        if action.frames:
            audio, rung = tx[1].transmit(action.frames, built_k=action.built_k)
            rungs_used.append(rung)
            fs_tx = tx[1].link(rung).fs        # the KEYED rung's rate, not the anchor's
            airtime_s += audio.size / fs_tx
            keydowns += 1
            got = run_transaction(audio, fs_tx, rig, dev,
                                  record_seconds=audio.size / fs_tx + 0.5,
                                  record_fs=cap_fs)
            heard, snr, used = rx[1].receive(got, len(action.frames),
                                             idle=rx[0].is_idle,
                                             expect_control=rx[0].expects_control,
                                             fs=cap_fs)
            if np.isfinite(snr):
                snr_reports.append(snr)
            # No genie here: the sender learns our measurement only from the wire report it
            # decodes (`after_decode` below, on its own turn), as the station does. Until
            # 2026-10-11 this line handed the sender the receiver's raw SNR, which survived
            # whenever the reply was lost (radio/tests/test_station_transition.py, the 0 B
            # boundary session).
        # Everything after the decode is the STATION's code (`RxTurn.after_decode`, the body of
        # `station_v0_03.live()`): ingest -> on_peer_report -> rechunk -> advance, the OLLA feed,
        # the peer record, robust-establish. The window's own SNR passes UNCHANGED (NaN on a
        # silent window, the ON_BURST SNR CONTRACT) -- this harness used to hand in the last
        # finite report from EITHER direction with NaN mapped to 0.0, which the station never does.
        action = turns[id(rx[0])].after_decode(
            heard, snr, used, keyed=bool(action.frames), n=keydowns,
            slots=len(action.frames), listen_s=0.0)
        tx, rx = rx, tx

    delivered = B.received_data()
    ok = delivered == payload
    # Two rates, and they must travel together. `goodput_bps` is what the operator experiences
    # (original bytes / airtime) and rises with however well THIS payload compresses;
    # `compressed_payload_bps` is the compressed payload divided by airtime. It EXCLUDES
    # control frames, headers and retransmissions, so it is a LOWER BOUND on the wire rate, and
    # it is a derived column, not a measurement: `compressed_payload_bps == goodput_bps /
    # compression_ratio` identically on a delivered row. It was called `wire_bps`, which is the
    # number `TurnSession.wire_bytes_sent` would give and does not exist yet (todo 1.11,
    # deferred: `arq/turn.py` is frozen). Quoting goodput alone turns a throughput result into a
    # statement about the test corpus -- a repeated-template payload once reported 24 kbps.
    on_air = len(_compress(payload))
    goodput = (len(delivered) * 8 / airtime_s) if airtime_s > 0 else 0.0
    compressed_payload_bps = (on_air * 8 / airtime_s) if airtime_s > 0 else 0.0
    ratio = (len(payload) / on_air) if on_air else 1.0
    err = (float(np.mean(snr_reports)) - snr4k_db) if snr_reports else float("nan")
    tol = snr_tolerance_db(snr4k_db)
    gate = ("insufficient-reports" if len(snr_reports) < MIN_SNR_REPORTS
            else ("pass" if abs(err) <= tol else "fail"))
    return {
        "snr4k_db": snr4k_db, "delivered": len(delivered), "wanted": len(payload),
        "bit_exact": bool(ok), "clean_close": bool(A.done and B.done),
        "keydowns": keydowns, "airtime_s": airtime_s, "goodput_bps": goodput,
        "compressed_payload_bps": compressed_payload_bps, "compression_ratio": ratio,
        "rungs_used": rungs_used,
        "distinct_rungs": sorted(set(rungs_used)),
        "top_rung_bps": max((DEFAULT_LADDER[r].info_bps for r in rungs_used), default=0.0),
        "snr_reported_mean": float(np.mean(snr_reports)) if snr_reports else float("nan"),
        "snr_error_db": err,
        "snr_reports_n": len(snr_reports),
        "snr_tolerance_db": tol,
        "snr_gate": gate,
        "allow_cross_fs": bool(allow_cross_fs),
        "robust_control": bool(robust_control),
        "chase_combines": a_link.combines + b_link.combines,
        "anchor_rescues": a_link.anchor_rescues + b_link.anchor_rescues,
        "retransmits": A.retransmits + B.retransmits,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--snrs", type=float, nargs="*", default=[2.0, 6.0, 10.0, 16.0, 22.0],
                    help="SNR@4k points to sweep")
    ap.add_argument("--bytes", type=int, default=600, help="payload size")
    ap.add_argument("--doppler", type=float, default=0.3,
                    help="Doppler spread reported to the peer (gates the good rungs)")
    ap.add_argument("--cfo", type=float, default=8.0)
    ap.add_argument("--no-adaptive", action="store_true", help="pin the anchor rung (control)")
    ap.add_argument("--no-chase", action="store_true")
    ap.add_argument("--t2", action="store_true")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--acq-gate", type=float, default=None,
                    help="CFAR acquisition gate k for BOTH stations (merge gate of "
                         "docs/reference/prd_acquisition_gate.md §8)")
    ap.add_argument("--robust-establish", dest="robust_control", action="store_true",
                    help="advertise robust_control, as the station's --robust-establish does. "
                         "INERT without --allow-cross-fs (needs rung 6 on the ladder).")
    ap.add_argument("--allow-cross-fs", action="store_true",
                    help="keep the 4 kHz crawl rungs on the ladder (the station's own flag); "
                         "off by default, so the harness flies the ladder the station flies")
    ap.add_argument("--snr-gate", dest="snr_gate", action="store_true", default=True,
                    help="gate |reported - true| SNR against snr_tolerance_db (default on)")
    ap.add_argument("--no-snr-gate", dest="snr_gate", action="store_false")
    ap.add_argument("--measured", default=None,
                    help="fade through a MEASURED path from channel_sim.measured instead of "
                         "the static echo — the whole stack has only ever been simulated on a "
                         "channel that does not fade")
    ap.add_argument("--measured-partner", default=None,
                    help="second measured ray, giving delay spread a captured carrier cannot")
    ap.add_argument("--measured-delay-ms", type=float, default=1.0)
    ap.add_argument("--out", default="results/station_sim.json")
    args = ap.parse_args(argv)

    payload = _prose(args.bytes)
    assert len(payload) == args.bytes, "payload generator too short"
    mode = "pinned" if args.no_adaptive else "adaptive"
    print(f"station sim: {mode}, {len(payload)} B, CFO {args.cfo} Hz, "
          f"Doppler {args.doppler} Hz, chase={'off' if args.no_chase else 'on'}"
          f"{', T/2' if args.t2 else ''}"
          f"{', cross-fs ladder' if args.allow_cross_fs else ''}")
    print(f"  SNR gate {'ON' if args.snr_gate else 'off'}: {describe_snr_schedule()}; "
          f">= {MIN_SNR_REPORTS} finite reports required to gate a row")
    print(f"{'SNR@4k':>7} {'exact':>6} {'close':>6} {'keyd':>5} {'cpayload':>9} "
          f"{'goodput':>9} {'x':>5} {'top rung':>9} {'rungs':>12} {'SNRerr':>7} {'gate':>21}")

    rows = []
    for snr in args.snrs:
        r = run_session(payload, snr, doppler_hz=args.doppler, cfo_hz=args.cfo,
                        adaptive=not args.no_adaptive, chase=not args.no_chase,
                        frac_spaced=args.t2, seed=args.seed, acq_gate_k=args.acq_gate,
                        allow_cross_fs=args.allow_cross_fs,
                        measured=args.measured, measured_partner=args.measured_partner,
                        measured_delay_ms=args.measured_delay_ms)
        rows.append(r)
        print(f"{snr:>7.1f} {str(r['bit_exact']):>6} {str(r['clean_close']):>6} "
              f"{r['keydowns']:>5} {r['compressed_payload_bps']:>9.0f} "
              f"{r['goodput_bps']:>9.0f} "
              f"{r['compression_ratio']:>5.2f} {r['top_rung_bps']:>8.0f}b "
              f"{str(r['distinct_rungs']):>12} {r['snr_error_db']:>+7.1f} "
              f"{_gate_label(r):>21}")

    # Through the shared envelope (scripts/_sweep.write_result) like run_acceptance and
    # the headline harnesses, so results/station_sim.json carries script/argv provenance
    # and a per-row evidence class -- the P1 final review found this the one artefact in
    # the family still written with a bare json.dumps.
    write_result(args.out, {
        "mode": mode, "bytes": len(payload), "doppler_hz": args.doppler,
        "allow_cross_fs": bool(args.allow_cross_fs), "fs_model": "per-rung",
        "snr_convention": "transmit_power",
        "snr_gate_enforced": bool(args.snr_gate),
        "snr_tolerance_schedule": [list(t) for t in SNR_TOLERANCE_SCHEDULE],
        "rows": rows}, evidence="sim")
    n_ok = sum(r["bit_exact"] and r["clean_close"]
               and not (args.snr_gate and r["snr_gate"] == "fail") for r in rows)
    n_snr_fail = sum(r["snr_gate"] == "fail" for r in rows)
    n_thin = sum(r["snr_gate"] == "insufficient-reports" for r in rows)
    print(f"\n{n_ok}/{len(rows)} points delivered bit-exact, closed cleanly and reported a "
          f"believable SNR ({n_snr_fail} SNR-gate failures, {n_thin} rows with "
          f"< {MIN_SNR_REPORTS} finite reports) -> {args.out}")
    return 0 if n_ok == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
