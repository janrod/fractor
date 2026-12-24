#!/usr/bin/env python3
"""Decode a keyed sounding session from its captures and PERSIST the result.

Why this exists. The session manifest records everything about the *transmission* --
the rung, the commanded power, the measured watts, ALC, SWR, and the key-on/key-off
stamps to the millisecond -- and nothing at all about whether anything was received.
The decode outcome has only ever existed as text on a terminal, so the campaign's
headline results ("rung 4 decoded 3.7 dB below its floor") could not be regenerated
from ``results/``; they had to be recovered by grepping saved logs. On 2026-09-23 that
cost an hour of archaeology across 40 log files and still produced a table with two
rungs wrongly showing zero decodes, because their session's log was not among the
files to hand.

So this writes ``decodes.json`` next to ``manifest.json``. The manifest is the emitter
truth; this is the receiver truth; together they are the evidence, and the log becomes
a convenience rather than the record.

**The receiver is the gate, not the correlator** (CLAUDE.md standing rules): a block
counts as received only when the rung's own receiver returns bits equal to what was
transmitted. Correlation is not consulted.

**Absent captures are recorded, not skipped.** Roughly half of any KiwiSDR roster fails,
several modes of which write a zero-byte or header-only file (`docs` A2b). A receiver
that recorded nothing is evidence about the roster, so it gets a row with a status
rather than vanishing.

Usage::

    python scripts/decode_sounding_session.py results/active_sounding/20260923T114847Z
    python scripts/decode_sounding_session.py <session> --receivers portugal_10965km

Re-running overwrites ``decodes.json``; the captures are the evidence and this is
derived, so recomputing it with a better receiver is expected (compare
``reanalyze_sounding_captures.py``, which exists for the same reason on the passive leg).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "scripts"))

from active_sounding_plan import keyed_spec, link_for  # noqa: E402
from extract_sounding_channel import (  # noqa: E402
    WORK_FS,
    recording_to_audio,
    resample_to_work_rate,
    waveform_carrier_hz,
)
from radio.sdr_rx import read_iq_wav  # noqa: E402
import run_active_sounding as ras  # noqa: E402

#: Seconds of slack each side of the keyed window. The manifest timestamps the key-on
#: to the millisecond but the recording's own start time is only known to the second
#: from its filename, so the slice needs a guard wider than that quantisation.
GUARD_S = 6.0

#: A slice shorter than this fraction of the expected window means the recording ended
#: mid-block (or started late) and the block was never fully captured. Decoding a
#: truncated burst would report a failure that is the recorder's, not the path's.
MIN_COVERAGE = 0.8

STATUS_DECODED = "decoded"
STATUS_NO_DECODE = "no_decode"
STATUS_TRUNCATED = "window_outside_recording"
STATUS_NO_CAPTURE = "no_capture"


def recording_start(path: str) -> dt.datetime:
    """UTC start of a kiwirecorder capture, from its filename stamp."""
    base = os.path.basename(path).split("_")[0]  # 20260923T114847Z
    return dt.datetime.strptime(base, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)


def rung_key(raw):
    """Manifest rungs are ints for ladder rungs and strings for swept arms."""
    if isinstance(raw, str) and not raw.lstrip("-").isdigit():
        return raw
    return int(raw)


def capture_for(session: Path, receiver: str) -> str | None:
    """The receiver's capture, or None when it wrote nothing usable."""
    d = session / receiver
    wavs = sorted(f for f in os.listdir(d) if f.endswith(".wav"))
    if not wavs:
        return None
    path = str(d / wavs[0])
    # A header-only file is a failed capture wearing a capture's name.
    return path if os.path.getsize(path) > 1024 else None


#: The co-channel interference signature (H-occ, 2026-10-09): a coherent block whose acquisition
#: locked well off the dial at a high metric locked onto someone else's carrier. On 7.056 MHz a
#: station at 7.0586 drew 13-26 of 52 blocks per flight to ~+100 Hz at metric ~1.0, while real
#: locks sat within a few Hz of the dial (metric 0.14-0.45 on the Kiwis, ~1.07 at +57 dB on the
#: bench AirSpy -- on frequency). Clean flights read 0-10%, interfered ones 25-50%.
LOCK_CFO_HZ = 30.0
LOCK_METRIC = 0.8
LOCK_WARN_FRAC = 0.20


def interference_lock(rows: list[dict]) -> dict:
    """How many of a receiver's coherent blocks carry the interference signature."""
    from arq.rate_control import DEFAULT_LADDER
    coh = [r for r in rows
           if isinstance(r.get("rung"), int) and 0 <= r["rung"] < len(DEFAULT_LADDER)
           and DEFAULT_LADDER[r["rung"]].mode == "turbo"
           and r.get("status") in (STATUS_DECODED, STATUS_NO_DECODE)
           and r.get("cfo_hz") is not None and r.get("acq_metric") is not None]
    locked = sum(abs(float(r["cfo_hz"])) > LOCK_CFO_HZ and float(r["acq_metric"]) > LOCK_METRIC
                 for r in coh)
    return {"coherent": len(coh), "locked": int(locked),
            "frac": (locked / len(coh)) if coh else 0.0}


#: The BROADBAND interference signature (H-occ2, 2026-10-10): the share of half-second gap frames
#: whose 300-2700 Hz power sits >= OCC_LOUD_DB above the gaps' own floor. After sunrise on
#: 2026-10-10 SSB-like bursts read 14-19% loud and p90 +10...+15 dB at ecoh and cost whole flights
#: while LOCK said clean; the clean daytime flights read <= 4% and p90 +1...+4.
OCC_LOUD_DB = 8.0
OCC_WARN_LOUD = 0.10
OCC_WARN_P90_DB = 8.0


def gap_occupancy(iq: np.ndarray, t0: dt.datetime, others: list) -> dict | None:
    """In-band occupancy of the capture OUTSIDE every keying (±1 s), in half-second frames."""
    n = int(WORK_FS * 0.5)
    if iq.size < 4 * n:
        return None
    fr = np.fft.fftfreq(n, 1.0 / WORK_FS)
    band = (fr > 300.0) & (fr < 2700.0)
    starts = np.arange(0, iq.size - n, n)
    t = np.array([(t0 + dt.timedelta(seconds=float(i) / WORK_FS)).timestamp() for i in starts])
    gap = np.ones(starts.size, bool)
    for on, off in others:
        gap &= ~((t >= on.timestamp() - 1.0) & (t <= off.timestamp() + 1.0))
    if gap.sum() < 8:
        return None
    win = np.hanning(n)
    p = np.array([10 * np.log10(np.mean(np.abs(np.fft.fft(iq[i:i + n] * win))[band] ** 2) + 1e-20)
                  for i in starts[gap]])
    floor = float(np.percentile(p, 20))
    loud = float(np.mean(p > floor + OCC_LOUD_DB))
    p90 = float(np.percentile(p, 90) - floor)
    return {"gap_frames": int(gap.sum()), "loud_frac": round(loud, 3), "p90_db": round(p90, 1),
            "busy": bool(loud > OCC_WARN_LOUD or p90 > OCC_WARN_P90_DB)}


def keyings(manifest: dict) -> list[tuple[dt.datetime, dt.datetime]]:
    """Every key-down in a session -- data blocks and CW IDs -- as ``(on, off)`` datetimes."""
    out = []
    recs = list(manifest.get("blocks", [])) + list(
        ((manifest.get("station_id") or {}).get("keyed")) or [])
    for r in recs:
        on, off = r.get("utc_key_on"), r.get("utc_key_off")
        if on and off:
            out.append((dt.datetime.fromisoformat(on), dt.datetime.fromisoformat(off)))
    return out


def blank_other_keyings(seg: np.ndarray, t0: dt.datetime, lo: int, block: dict,
                        others: list) -> np.ndarray:
    """Replace the samples of ``seg`` (which starts at sample ``lo`` of a capture that starts at
    ``t0``) that belong to keyings other than ``block`` -- everything before the midpoint of the
    gap to the previous key-off, and from the midpoint of the gap to the next key-on -- with
    noise at the power of this block's own gaps.

    Noise, not zeros: the coherent receiver takes its noise variance (and the reported SNR) from
    the gap ahead of the burst (`OTALink._snr_estimates`), so a silent stretch would understate
    N0 and make every LLR over-confident. Seeded from the block's key-on, so a re-decode is
    reproducible."""
    on = dt.datetime.fromisoformat(block["utc_key_on"])
    off = (dt.datetime.fromisoformat(block["utc_key_off"]) if block.get("utc_key_off")
           else on + dt.timedelta(seconds=float(block["airtime_s"])))
    start, end = None, None
    for o_on, o_off in others:
        if o_on == on:
            continue
        if o_off <= on:
            cut = o_off + (on - o_off) / 2
            start = cut if start is None or cut > start else start
        elif o_on >= off:
            cut = off + (o_on - off) / 2
            end = cut if end is None or cut < end else end
    if start is None and end is None:
        return seg

    def idx(t):
        return max(0, min(seg.size, int(round((t - t0).total_seconds() * WORK_FS)) - lo))
    i_start = idx(start) if start is not None else 0
    i_end = idx(end) if end is not None else seg.size
    i_on, i_off = idx(on), idx(off)
    gaps = np.concatenate([seg[i_start:i_on], seg[i_off:i_end]])
    if gaps.size < int(0.2 * WORK_FS):          # no clean gap to measure: the window's median
        gaps = seg[i_start:i_end]
    p = float(np.median(np.abs(gaps) ** 2)) / np.log(2.0) if gaps.size else 0.0  # median -> mean
    rng = np.random.default_rng(int(on.timestamp() * 1000) % (2 ** 32))
    out = np.array(seg, copy=True)
    for a, b in ((0, i_start), (i_end, seg.size)):
        if b > a:
            if np.iscomplexobj(out):
                out[a:b] = np.sqrt(p / 2) * (rng.standard_normal(b - a)
                                             + 1j * rng.standard_normal(b - a))
            else:
                out[a:b] = np.sqrt(p) * rng.standard_normal(b - a)
    return out


def block_audio(iq: np.ndarray, t0: dt.datetime, block: dict, link,
                others: list | None = None, passband: bool = True) -> tuple:
    """One keyed block's window out of one receiver's capture, as audio at the rung's rate.

    Returns ``(audio, msgs)``; ``audio`` is ``None`` when the recording does not cover
    the keyed window (``MIN_COVERAGE``). ``msgs`` are the frames the block keyed, from the
    manifest's seed. One function so that anything re-decoding the corpus with a different
    receiver (``redecode_coherent_captures.py``) slices the SAME samples this script scored
    — otherwise a "reproduces decodes.json" gate compares two slicings, not two receivers.

    ``others`` (``keyings(manifest)``) replaces every OTHER keying in the window with noise. The window
    is the keyed span ± ``GUARD_S`` (6 s), wider than the gap between blocks in a single-frame
    flight (~5 s), so it held the tail of the previous block and the preamble of the next --
    the same waveform and payload -- and the coherent receiver locked onto a neighbour's
    truncated frame (RF-bench 2026-10-09: a rung-22 block at +57 dB failed, and "decoded"
    only when the window was slid 0.5 s off the next block). Each neighbour is cut at the
    midpoint of the gap, so a recording timestamp off by up to half a gap still keeps the
    block whole. The window's geometry is unchanged (noise-filled, not trimmed), so the robust
    path's per-repeat offsets still hold.
    """
    rung = rung_key(block["rung"])
    repeats = int(block["repeats"])
    msgs = ras.block_payloads(rung, link.k, repeats, bool(block.get("identical_repeats")),
                              block.get("payload_block"))
    tx = ras.render_repeats(link, msgs)
    carrier = waveform_carrier_hz(tx, float(link.fs))

    key_on = dt.datetime.fromisoformat(block["utc_key_on"])
    # The KEYED window must itself be inside the recording (defect 2, 2026-09-27): a block
    # keyed before the recording started was cut from sample 0 of the wrong minutes and scored
    # as a failed decode -- 30 blocks across the corpus.
    k0 = (key_on - t0).total_seconds()
    k1 = k0 + float(block["airtime_s"])
    covered = max(0.0, min(k1, iq.size / WORK_FS) - max(k0, 0.0))
    if covered < MIN_COVERAGE * float(block["airtime_s"]):
        return None, msgs
    offset_s = k0 - GUARD_S
    want = int((float(block["airtime_s"]) + 2 * GUARD_S) * WORK_FS)
    lo = max(0, int(offset_s * WORK_FS))
    seg = iq[lo : lo + want]
    if seg.size < want * MIN_COVERAGE:
        return None, msgs
    if others:
        seg = blank_other_keyings(seg, t0, lo, block, others)
    audio = recording_to_audio(seg, 0, 0.0, seg.size, fs=float(link.fs), carrier_hz=carrier,
                               passband=passband)
    return audio, msgs


def chase_combine(link, llrs: list, expected) -> tuple[bool, bool]:
    """Sum the channel LLRs of identical copies and decode once (lever 2, 2026-10-08).

    The ARQ layer's own Chase path, `arq.link.ChaseCombiner` + `fec.bp_decoder.BPDecoder` on the
    rung's code and decoder settings, applied to a block keyed with ``--identical-repeats``.
    Returns ``(converged, bit_exact)``: a 972-bit exact match against the keyed payload cannot
    happen by chance, so ``bit_exact`` is the evidence and ``converged`` alone is not.
    """
    from fec.bp_decoder import BPDecoder
    good = [np.asarray(l, float) for l in llrs if l is not None]
    if len(good) < 2 or any(g.size != good[0].size for g in good):
        return False, False
    dec = BPDecoder(link.code.H, max_iter=link.decoder_iters, alpha=link.decoder_alpha)
    out = dec.decode(np.sum(good, axis=0))
    bits = np.asarray(link.code.message_bits(out.bits)).astype(int)[: link.k]
    return bool(out.success), bool(np.array_equal(bits, np.asarray(expected)[: link.k]))


def decode_block(iq: np.ndarray, t0: dt.datetime, block: dict,
                 others: list | None = None) -> dict:
    """Decode one block through up to four windows, keeping every bit-exact frame any of them finds.

    The windows, in order: the rig's receive passband with the other keyings blanked, then without
    the blanking, then both again without the passband. Each later window runs only while the
    block still lacks frames. Every pass is real evidence -- a bit-exact match of the payload
    cannot happen by chance, the rule the robust repeats' several windows follow (defect 1,
    2026-09-27) -- so the union can never lose a frame a single window finds.

    Blanking recovered 13 frames across the 40 sky sessions of 2026-10-07/09 (rung 10 15 -> 25)
    but flipped 5 marginal ones the other way; the passband (T-sd, 2026-10-11) recovered 37 on
    the 19 sessions of 2026-10-09 and flipped 3 marginal ones (in-burst -6 ... -3 dB, two of them a
    wrong carrier alias) -- hence the union, per FRAME, not per block (the old corpus lost 2 -> 0 /
    2 -> 1 on repeat blocks when the fallback only ran on a block that decoded nothing). The
    reported SNR and the row's other fields come from the first window that decoded the most
    frames, so a filtered window's SNR wins a tie (`sounding_snr_passband_2026-10-11.md`)."""
    windows = [(others, True, "blanked"), (None, True, "unblanked")]
    if others is None:
        windows = windows[1:]
    windows += [(o, False, w + "+wideband") for o, _p, w in windows]
    best, got, found_in = None, set(), []
    for oth, pb, name in windows:
        row = _decode_block_once(iq, t0, block, oth, pb)
        if row.get("status") == STATUS_TRUNCATED:
            return row
        these = set(row.get("frames_decoded") or []) if row.get("bit_exact") else set()
        if best is None or len(these) > len(set(best.get("frames_decoded") or [])
                                              if best.get("bit_exact") else set()):
            best = row
        if these - got:
            found_in.append(name)
        got |= these
        if len(got) >= int(row.get("frames_total") or 1):
            break
    best["frames_decoded"] = sorted(got)
    best["bit_exact"] = bool(got)
    best["window"] = "+".join(found_in) if found_in else windows[0][2]
    return best


def _decode_block_once(iq: np.ndarray, t0: dt.datetime, block: dict,
                       others: list | None = None, passband: bool = True) -> dict:
    """Decode one keyed block out of one receiver's capture."""
    rung = rung_key(block["rung"])
    repeats = int(block["repeats"])
    # What was KEYED, not what the rung ships today: a robust rung's preamble is per rung since
    # owner gate 9 (2026-09-28), and every block before that keyed L192 (`keyed_spec`).
    link = link_for(keyed_spec(block))
    if DD_TAPS and hasattr(getattr(link, "ota", None), "turbo"):
        from dataclasses import replace
        link.ota.turbo.cfg = replace(link.ota.turbo.cfg, dd_n_taps=DD_TAPS)
    audio, msgs = block_audio(iq, t0, block, link, others, passband)

    row = {
        "rung": rung,
        "drive": block.get("drive"),
        "repeats": repeats,
        "airtime_s": block.get("airtime_s"),
        "utc_key_on": block.get("utc_key_on"),
        "watts_mean": block.get("watts_mean"),
    }
    if "payload" in block:      # which payload the rung keyed (rung 6 since its 2026-10-02 re-point)
        row["payload"] = block["payload"]
    if audio is None:
        return {**row, "status": STATUS_TRUNCATED, "bit_exact": False,
                "repeat_index": None, "snr4k_inburst_db": None}

    # EVERY FRAME, not one acquisition per block (defect fixed 2026-09-27). Until then this
    # called `receive_burst(audio, 1)`: a coherent block decoded only its first frame, and a
    # robust block -- `repeats` separate key-downs, each with its own preamble -- was scored
    # by whichever single frame the acquisition locked onto. Re-decoding the 2026-09-27 15 m
    # flights per repeat found 7 frames where this found 3 blocks, and turned a "discordant"
    # P11 pair into a tie. Robust repeats are decoded in their own windows (the inverse of
    # `render_repeats`, offset by the capture guard, ±0.5 s margin); a coherent burst is
    # decoded as the multi-frame burst it is.
    if not link.is_robust or repeats <= 1:              # by family: a v8 robust key-down may be a train
        got, info = link.receive_burst(audio, repeats if not link.is_robust else 1)
        frames = list(got) if got else []
    else:
        # Several windows per repeat, and a frame counts if ANY decodes it (defect 1,
        # 2026-09-27): near threshold, a window that acquires a few ms differently flips the
        # result, and a single fixed margin lost the corpus's −16.4 dB decode. A 96-bit exact
        # match cannot happen by chance, so every pass is real evidence.
        g = int(GUARD_S * float(link.fs))
        span = int(round(float(link.frame_airtime_s) * float(link.fs)))
        frames, info = [], None
        for j in range(repeats):
            best = None
            for margin_s in (0.5, 1.0, 2.0):
                mg = int(margin_s * float(link.fs))
                seg = audio[max(0, g + j * span - mg): g + (j + 1) * span + mg]
                got_j, info_j = link.receive_burst(seg, 1)
                info = info if info is not None else info_j
                fr = got_j[0] if got_j else None
                if fr is not None and fr.bits is not None and np.array_equal(
                        np.asarray(fr.bits)[: link.k], msgs[j]):
                    best = fr
                    break
                best = best or fr
            frames.append(best)
        # ... and the old whole-block single acquisition, which may lock onto any repeat.
        whole, _wi = link.receive_burst(audio, 1)
        if whole and whole[0] is not None and whole[0].bits is not None:
            wb = np.asarray(whole[0].bits)[: link.k]
            for j, m in enumerate(msgs):
                if np.array_equal(wb, m) and not (frames[j] is not None and frames[j].bits is not None
                                                  and np.array_equal(np.asarray(frames[j].bits)[: link.k], m)):
                    frames[j] = whole[0]

    def _match(fr):
        if fr is None or fr.bits is None:
            return None
        b = np.asarray(fr.bits)[: link.k]
        return next((i for i, m in enumerate(msgs) if np.array_equal(b, m)), None)

    matched = [_match(fr) for fr in frames]
    frame_snr = [None if (fr is None or not np.isfinite(getattr(fr, "snr4k_inburst_db", np.nan)))
                 else round(float(fr.snr4k_inburst_db), 2) for fr in frames]
    decoded_slots = [j for j, mi in enumerate(matched) if mi is not None]
    found = matched[decoded_slots[0]] if decoded_slots else None
    first = frames[decoded_slots[0]] if decoded_slots else (frames[0] if frames else None)
    # In-burst SNR is measured by the split-baud receiver only; the coherent receiver leaves it NaN
    # but reports the gap-method estimate (`snr4k_db`, within 0.3 dB of realised SNR on AWGN and
    # ccir_moderate, C3). Fall back to it, and say which method produced the number.
    snr = float(getattr(first, "snr4k_inburst_db", float("nan"))) if first is not None \
        else float("nan")
    snr_method = "inburst"
    if not np.isfinite(snr) and first is not None:
        snr = float(getattr(first, "snr4k_db", float("nan")))
        snr_method = "gap"
    # snr4k_inburst is only about OUR signal on a CRC-valid frame. On a failed block it
    # reads the band, so it is kept but must never be quoted as a level for this station.
    # The sync fields are kept so a FAILED block can later be asked whether it
    # acquired -- the acquire-vs-decode split (T7). `metric` is an argmax over a
    # correlation surface and is NOT a detection on its own: on pure noise rung 4
    # reads ~0.60 and rung v4-9 ~0.09, so it is only interpretable against that rung's
    # own noise-only calibration (`scripts/run_acquire_vs_decode.py`). Stored raw
    # here, never thresholded here.
    chase = {}
    if block.get("identical_repeats"):
        llrs = [getattr(fr, "channel_llr", None) for fr in frames if fr is not None]
        conv, exact = chase_combine(link, llrs, msgs[0])
        chase = {"chase_looks": sum(l is not None for l in llrs), "chase_converged": conv,
                 "chase_bit_exact": exact, "_llrs": llrs, "_expected": msgs[0], "_link": link}
    metric = float(getattr(info, "metric", float("nan"))) if info is not None else float("nan")
    cfo = float(getattr(info, "cfo_hz", float("nan"))) if info is not None else float("nan")
    return {
        **row,
        "status": STATUS_DECODED if found is not None else STATUS_NO_DECODE,
        "bit_exact": found is not None,
        "repeat_index": found,
        "frames_decoded": decoded_slots,
        "frames_total": repeats,
        "frame_snr4k_inburst_db": frame_snr,
        "snr4k_inburst_db": snr if np.isfinite(snr) else None,
        "snr_method": snr_method if np.isfinite(snr) else None,
        "acq_metric": None if np.isnan(metric) else metric,
        "cfo_hz": None if np.isnan(cfo) else cfo,
        **chase,
    }


#: R-eq prototype (`prd_req_long_delay_2026-10-10.md`): `--dd-taps N` widens the coherent
#: receiver's decision-directed span to N taps (`QAMTurboConfig.dd_n_taps`). 0 = the shipped receiver.
DD_TAPS = 0

#: Which receiver wrote a decodes.json. `link_for(rung)` is the bare `RungLink`, i.e. the
#: SHIPPED receiver, and the shipped coherent receiver changed on 2026-09-27 (owner gate: the
#: fallback channel-estimate alignment on by default) and again on 2026-09-28 (the
#: peak-relative coarse-acquisition energy gate, `acq_gate_validation_2026-09-28.md`).
#: A decodes.json without this key was written by the pre-gate receiver; `redecode_coherent_
#: captures.py` reproduces each session's frame-0 outcome with the arm this names
#: (`STAMP_TO_ARM`), so the corpus stays reproducible across receiver generations. Bump the
#: date when the shipped receiver changes again, and add the new stamp to that map.
RECEIVER_ARM = "shipped@2026-09-28-opt3"


def decode_session(session: Path, only: set[str] | None = None) -> dict:
    manifest = _load_manifest(session / "manifest.json")
    blocks = manifest.get("blocks", [])
    receivers = sorted(
        p.name for p in session.iterdir()
        if p.is_dir() and not p.name.startswith("_")
    )
    if only:
        receivers = [r for r in receivers if r in only]

    results = []
    for name in receivers:
        path = capture_for(session, name)
        if path is None:
            print(f"\n== {name}  no capture")
            results.append({"receiver": name, "capture": None,
                            "capture_s": 0.0, "blocks": [
                                {"rung": rung_key(b["rung"]), "status": STATUS_NO_CAPTURE,
                                 "bit_exact": False, "repeat_index": None,
                                 "snr4k_inburst_db": None, "drive": b.get("drive"),
                                 "repeats": int(b["repeats"]),
                                 "airtime_s": b.get("airtime_s"),
                                 "utc_key_on": b.get("utc_key_on"),
                                 "watts_mean": b.get("watts_mean"),
                                 **({"payload": b["payload"]} if "payload" in b else {})}
                                for b in blocks]})
            continue

        iq, fs = read_iq_wav(path)
        iq = resample_to_work_rate(np.asarray(iq), fs)
        t0 = recording_start(path)
        print(f"\n== {name}  {iq.size / WORK_FS:.0f} s")
        rows = []
        others = keyings(manifest)
        for block in blocks:
            row = decode_block(iq, t0, block, others)
            rows.append(row)
            if row["status"] == STATUS_TRUNCATED:
                tag = "window outside recording"
            elif row["bit_exact"]:
                tag = (f"BIT-EXACT {len(row['frames_decoded'])}/{row['frames_total']} "
                       f"{row['frames_decoded']}")
            else:
                tag = "no decode"
            snr = row["snr4k_inburst_db"]
            snr_s = f"{snr:+.1f} dB" if snr is not None else "     ? dB"
            print(f"   rung {str(row['rung']):<12} drive {row['drive']:.2f}  "
                  f"{tag:<24} snr4k_inburst {snr_s}")
            if "chase_looks" in row:
                print(f"        chase {row['chase_looks']} looks -> "
                      f"{'BIT-EXACT' if row['chase_bit_exact'] else 'no decode'}")
        # Lever 2 across blocks: every identical copy of one rung's frame, summed once.
        session_chase = {}
        by_rung: dict = {}
        for row in rows:
            if row.get("_llrs"):
                by_rung.setdefault(str(row["rung"]), []).append(row)
        for rk, rs in by_rung.items():
            llrs = [l for r in rs for l in r["_llrs"]]
            conv, exact = chase_combine(rs[0]["_link"], llrs, rs[0]["_expected"])
            session_chase[rk] = {"looks": sum(l is not None for l in llrs), "blocks": len(rs),
                                 "converged": conv, "bit_exact": exact}
            print(f"   CHASE rung {rk:<6} {session_chase[rk]['looks']} looks over {len(rs)} blocks -> "
                  f"{'BIT-EXACT' if exact else 'no decode'}")
        for row in rows:
            for k in ("_llrs", "_expected", "_link"):
                row.pop(k, None)
        occ = gap_occupancy(iq, t0, others)
        if occ is not None:
            print(f"   OCC   gaps {occ['loud_frac']:.0%} loud (> {OCC_LOUD_DB:.0f} dB over their floor), "
                  f"p90 {occ['p90_db']:+.1f} dB -- "
                  + ("BROADBAND INTERFERENCE LIKELY: move the dial" if occ["busy"] else "clean"))
        lock = interference_lock(rows)
        if lock["coherent"]:
            warn = lock["frac"] > LOCK_WARN_FRAC
            print(f"   LOCK  {lock['locked']}/{lock['coherent']} coherent blocks acquired "
                  f"> {LOCK_CFO_HZ:.0f} Hz off the dial at metric > {LOCK_METRIC} -- "
                  + ("CO-CHANNEL INTERFERENCE LIKELY: move the dial" if warn else "clean"))
        # The CW-ID control: did this receiver hear THIS transmitter at all?
        # Local-null rule (2026-09-27): off-tone bins at the same time are the null, the search
        # is held to ±1 s of the manifest's key-on, and the receiver verdict needs every ID to
        # peak at one common offset. Verdicts: heard / not heard / indeterminate, and "not
        # covered" when no ID fell inside the capture. `run_cw_id_validation.py`.
        cw, cw_rx = [], None
        if manifest.get("station_id"):
            from decode_cw_id import detect
            keyed = [(b["utc_key_on"], b["utc_key_off"]) for b in blocks
                     if b.get("utc_key_on") and b.get("utc_key_off")]
            keyed += [(k["utc_key_on"], k["utc_key_off"])
                      for k in manifest["station_id"].get("keyed", []) if k.get("utc_key_off")]
            res = detect(Path(path), manifest["station_id"], keyed=keyed)
            cw, cw_rx = res["ids"], res["receiver"]
            for c in cw:
                if c["status"] != "measured":
                    print(f"   CW ID {c['position']:<5} outside the recording")
                    continue
                print(f"   CW ID {c['position']:<5} r {c['r']:.3f}  z {c['z']:6.1f}  "
                      f"timing {c['offset_s']:+.2f} s  {c['verdict']}")
            print(f"   CW ID -> {cw_rx['verdict'].upper()} (z {cw_rx['z']}, "
                  f"{cw_rx['n_ids']} ID(s))")
        results.append({"receiver": name, "capture": os.path.basename(path),
                        "capture_s": round(iq.size / WORK_FS, 1), "blocks": rows,
                        "chase": session_chase, "interference_lock": lock,
                        "gap_occupancy": occ,
                        "cw_id": cw, "cw_id_receiver": cw_rx})

    attempted = [b for r in results for b in r["blocks"]
                 if b["status"] in (STATUS_DECODED, STATUS_NO_DECODE)]
    decoded = [b for b in attempted if b["bit_exact"]]
    return {
        "session": session.name,
        "index_version": 5,          # rungs in v5 numbering (W-v5 B2)
        "freq_hz": manifest.get("freq_hz"),
        "utc_start": manifest.get("utc_start"),
        "payload_seed": manifest.get("payload_seed"),
        "receiver_arm": RECEIVER_ARM,
        "receivers": results,
        "summary": {
            "receivers_total": len(results),
            "receivers_with_capture": sum(1 for r in results if r["capture"]),
            "blocks_attempted": len(attempted),
            "blocks_decoded": len(decoded),
            "frames_attempted": sum(b.get("frames_total", 0) for b in attempted),
            "frames_decoded": sum(len(b.get("frames_decoded", [])) for b in attempted),
        },
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("session", help="a results/active_sounding/<stamp> directory")
    p.add_argument("--receivers", default="", help="comma-separated subset")
    p.add_argument("-o", "--out", default=None,
                   help="output path (default: <session>/decodes.json)")
    p.add_argument("--dd-taps", type=int, default=0,
                   help="R-eq prototype: decision-directed span in taps (0 = shipped receiver)")
    args = p.parse_args(argv)
    global DD_TAPS
    DD_TAPS = int(args.dd_taps)

    session = Path(args.session)
    if not (session / "manifest.json").exists():
        print(f"no manifest.json in {session}", file=sys.stderr)
        return 2

    only = {s for s in args.receivers.split(",") if s} or None
    record = decode_session(session, only)

    out = Path(args.out) if args.out else session / "decodes.json"
    out.write_text(json.dumps(record, indent=1) + "\n")

    s = record["summary"]
    print(f"\n==== {s['blocks_decoded']}/{s['blocks_attempted']} blocks decoded bit-exact "
          f"({s['receivers_with_capture']}/{s['receivers_total']} receivers captured) ====")
    for r in record["receivers"]:
        for b in r["blocks"]:
            if b["bit_exact"]:
                snr = b["snr4k_inburst_db"]
                snr_s = f"{snr:+.1f} dB" if snr is not None else "?"
                print(f"   {r['receiver']:<20} rung {b['rung']}  snr4k_inburst {snr_s}")
    print(f"\nwrote {out}")
    return 0


def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


if __name__ == "__main__":
    raise SystemExit(main())
