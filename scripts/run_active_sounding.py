#!/usr/bin/env python3
"""The active sounding leg: key our own frames, catch them on the KiwiSDR fan-out.

`docs/reference/prd_channel_sounding.md` §3 and §6. This is the leg the passive
campaign cannot replace, for one structural reason: **a carrier is one tone, so
it carries no delay spread**, and delay spread is what decides whether the
controller's off-surface ceiling is protecting the link or costing up to 2x
(`docs/bench_results/measured_surface_2026-09-19.md`). Our own frames are
2.4 kHz wide and resolve ~400 us, which separates the 0.5 ms and 2 ms cases that
decide it.

It is also the only path to a `real-HF` *link* row. Every frame keyed here is a
decode trial at a known rung over a real ionospheric path, and the payloads are
ours, so every capture is checkable bit-for-bit rather than plausible.

**Two halves that must agree on time.** The transmit side keys a plan built by
`active_sounding_plan.py`; the receive side records continuously on the same
KiwiSDR roster the passive campaign used, whose GNSS stamps are the shared
clock. The manifest this writes is what lets the analysis find a given keyed
block inside a 20-minute recording — without it the captures are unsearchable.

    # what would be keyed, and whether it is legal and safe — transmits nothing
    python3 scripts/run_active_sounding.py --dry-run

    # rehearse the whole thing including the receiver fan-out, still no RF
    python3 scripts/run_active_sounding.py --no-tx --receivers tokyo,fairbanks

    # the real thing (requires the owner gate, PRD 9.5)
    python3 scripts/run_active_sounding.py --i-have-the-owner-gate \
        --rig-port /dev/tty.usbserial-0003 --freq-hz 14100000


**It refuses to transmit by default** and needs `--i-have-the-owner-gate`,
because PRD §9.5 is an explicit owner go/no-go and an AI session does not take
it (CLAUDE.md design discipline). The flag records that the owner took it; it
does not grant it.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from arq.phy import RungLink, RungRx  # noqa: E402
from modem.spectrum import occupied_bandwidth, papr_db  # noqa: E402
from radio.band_plan import check_transmit, classify, declared_jurisdiction  # noqa: E402
from radio.antenna import MULTIBAND, AntennaGuard, check_antenna  # noqa: E402

#: The antenna interlock's per-process state (`radio.antenna`); reads FRACTOR_ANTENNA_BAND.
ANTENNA_GUARD = AntennaGuard()
from active_sounding_plan import (  # noqa: E402
    DEFAULT_DRIVE_STEPS,
    STEP_GAP_S,
    gap_after,
    FRAME_GAP_S,
    SessionPlan,
    build_plan,
    check_plan,
    default_sounding_rungs,
    link_for,
    payload_of,
    preamble_len_of,
)
from radio.station_env import (  # noqa: E402
    load_dotenv,
    station_default,
    station_default_int,
)
from radio.station_id import (  # noqa: E402
    CW_WPM,
    ID_INTERVAL_S,
    IdTimer,
    NoCallsignError,
    cw_duration_s,
    id_text,
    normalise_callsign,
    render_cw,
    resolve_callsign,
)
from run_carrier_doppler import KIWIRECORDER  # noqa: E402
from run_sounding_campaign import ROSTER, canonical_label, host_port, pick_receivers  # noqa: E402

AIRSPYHF_FS = 768_000   # airspyhf_rx supports only this rate; complex float32 on disk

# Payload seed. Fixed and recorded, so a capture analysed on another machine
# reconstructs the exact transmitted bits without shipping them — every frame is
# then a bit-exactness test, not a "looks like a frame" test.
# Legal occupied-bandwidth limit, in the sense Japanese law means it.
#
# **占有周波数帯幅 is the 99% power bandwidth** (電波法施行規則; ITU RR 1.153 —
# the width outside which the mean power above and below each equals 0.5% of the
# total). It is NOT the -26 dB width, which is what VARA and ARDOP quote.
#
# 3000 Hz is the JARL band plan's 狭帯域 threshold, governing 28.2-29.00 MHz,
# 14.100-14.350 MHz and most other HF segments. Segments marked 全電波型式 carry
# no limit (29.00-29.30 MHz on 10 m), so a session there may raise this.
#
# **The shipped waveform passes: 2336 Hz at beta = 0.35** (2000 Bd RRC,
# `scripts/run_rolloff_sweep.py`, 20000 symbols). Nominal (1+beta) is 2700 Hz and
# the -26 dB width is 2648 Hz; both are wider than the legal figure and neither
# is it. At the 2400 Bd this project shipped until 2026-09-21 the three read
# 2798 / 3240 / 3082 Hz -- legal here, but 282 Hz over the FCC's 2800 Hz -26 dB
# cap, which is why the symbol rate narrowed.
#
# **Measure a long continuous stream, not one keyed burst.** A burst carries its
# acquisition preamble and on/off keying transients, which are broadband, and a
# short PSD has too few averages -- together they read 3113-3238 Hz and make a
# compliant waveform look non-compliant. That mistake was made here on 2026-09-20
# and shipped to main before the validated instrument was consulted; the repo had
# already recorded a sibling of it on 2026-08-28 (reading the -26 dB width as
# occupied bandwidth). Occupied bandwidth is a property of the pulse shaping, not
# of one burst, so it is measured from the modem geometry.
MAX_OCCUPIED_BW_HZ = 3000.0

# A tone must clear the probe receiver's noise floor by this much before the
# session commits to keying 27 blocks. Our own 10 W at 22 km reads tens of dB; a
# transmitter that is keying but not radiating reads ~0. 12 dB is far below the
# former and far above the latter, so it separates them without needing the path
# to be good.
MIN_PREFLIGHT_SNR_DB = 12.0

# Symbols to modulate for the occupied-bandwidth measurement. Matches
# `run_rolloff_sweep.py`; `modem.spectrum.occupied_bandwidth` warns that too few
# averages bias every width narrow, and a burst is far too short.
OBW_MEASUREMENT_SYMBOLS = 20000

# Our measured occupied bandwidth, 99% power (`scripts/run_rolloff_sweep.py`).
# Used by the band-plan check; the spectral pre-flight re-measures it per run.
# 2798.0 until the 2026-09-21 narrowing to 2000 Bd. One number, one home: `radio.band_plan`.
from radio.band_plan import STATION_OBW_HZ as MEASURED_OBW_HZ  # noqa: E402

# Seconds each fallback un-key may take when the normal release has already
# failed. Short: this runs after `release_ptt` has spent its own budget, and an
# operator staring at a keyed transmitter must not wait twice.
PTT_FALLBACK_BUDGET_S = 3.0

# Audio rate the ladder transmits at (`modem.passband.PassbandModem`).
AUDIO_FS = 48000.0

# The modem's audio carrier, so the preflight tone lands where a real emission
# does (`modem.passband.PassbandModem.carrier_hz`). Kept in step with it by a test.
CARRIER_HZ = 1500.0

PAYLOAD_SEED = 0xF2AC7042


# The receiver fan-out records for the whole session in one go rather than per
# block: kiwirecorder takes seconds to connect and a per-block capture would miss
# the start of every block it was supposed to catch.
RECEIVER_LEAD_S = 20.0
RECEIVER_TAIL_S = 15.0


def frame_bits(rung: int, k: int, index: int) -> np.ndarray:
    """The payload for one frame, reproducible from (rung, index) alone.

    Keyed on the rung as well as the index so two rungs never transmit the same
    bits — otherwise a decode at the wrong rung could be scored as a success at
    the right one.
    """
    # `rung` is an int for a ladder rung and a key for a swept arm; hash the key
    # stably so an arm's payload is reproducible and never collides with a rung's.
    # A ladder rung seeds with its v4 index (W-v5 B2's rule for rung-seeded RNGs): the corpus was keyed under
    # v4 numbers and is translated to v5 on load, so seeding with the v5 number rebuilt the wrong payload and no
    # pre-v5 frame scored bit-exact again (found 2026-11-06, 0 of 3639 coherent frames re-decoded).
    if isinstance(rung, (int, np.integer)):
        from arq.rate_control import V4_RATE_IDX
        tag = int(V4_RATE_IDX.get(int(rung), int(rung)))
    else:
        tag = int.from_bytes(__import__("hashlib").sha256(str(rung).encode()).digest()[:4], "big")
    rng = np.random.default_rng((PAYLOAD_SEED, tag, index))
    return rng.integers(0, 2, k).astype(int)


#: Lever 2 (2026-10-08): every repeat of a block carries the SAME frame, so the receiver can sum the
#: copies' channel LLRs (Chase, as the ARQ layer does for retransmissions): N copies buy up to
#: 10*log10(N) dB. Set from ``--identical-repeats``; recorded per block in the manifest.
IDENTICAL_REPEATS = False

#: BACKLOG T-pp (2026-10-11): every block of a rung carries its OWN payloads, so the channel
#: extractor estimates the delay spread per block rather than aligning a whole flight to one
#: instance (`sky_tests_2026-10-09.md`: "every rung-4 block carried the same payload"). Block n's
#: frames are ``frame_bits(rung, k, PAYLOAD_BLOCK_STRIDE * (n + 1) + i)``; the stride clears the
#: decoys (`extract_sounding_channel.DECOY_INDICES`, < 1000) and the wrong-payload controls
#: (`run_known_bits_real_captures.WRONG_OFFSET`, 1000 + j). The manifest records each block's
#: ``payload_block``; a block without one (every session before this change) uses the old indices.
PAYLOAD_BLOCK_STRIDE = 10_000
PER_BLOCK_PAYLOADS = True


def block_payloads(rung, k: int, repeats: int, identical: bool = False,
                   block: int | None = None) -> list:
    """The frames one block keys: distinct per repeat, or ``repeats`` copies of repeat 0.
    ``block`` (the manifest's ``payload_block``) offsets the indices; ``None`` is the old layout."""
    base = 0 if block is None else PAYLOAD_BLOCK_STRIDE * (int(block) + 1)
    return ([frame_bits(rung, k, base)] * repeats if identical
            else [frame_bits(rung, k, base + i) for i in range(repeats)])


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def render_repeats(link: RungLink, msgs: list) -> np.ndarray:
    """``repeats`` frames as ONE keyed waveform, for either PHY family.

    The coherent rungs carry a genuine multi-frame burst behind a single acquisition preamble
    (``max_burst_frames`` > 1). The floor and robust families are **one frame per key-down by
    design** — own acquisition, ``max_burst_frames == 1`` — so their repeats are rendered as
    consecutive self-contained bursts, each with its own preamble and silence bracket,
    concatenated into one key-down.

    Before 2026-09-22 both this and `extract_sounding_channel` called ``transmit_burst(msgs)``
    directly, which RAISES on a robust rung given more than one message. The mid-ladder
    flight command — ``--rungs 7,4 --repeats 3`` — aborted here, before anything was keyed.

    Pair this with :func:`decode_repeats`. They are the model and the emitter of one burst
    structure and they must agree: the extractor builds its correlation reference with this
    function, so a change to one that is not made to the other makes every capture unsearchable.
    """
    # By family, not by `max_burst_frames`: since v8 a robust key-down may be a train of blocks, but a sounding repeat
    # stays a self-contained burst so the records stay comparable with every block flown before.
    robust = getattr(link, "is_robust", link.max_burst_frames == 1)    # an `ArmLink` is split-baud, one frame
    if len(msgs) <= 1 or not robust:
        return link.transmit_burst(msgs)
    return np.concatenate([link.transmit_burst([m]) for m in msgs])


def decode_repeats(link: RungLink, audio: np.ndarray, n_frames: int):
    """The inverse of :func:`render_repeats` — decode ``n_frames`` repeats from one key-down.

    For the single-frame families the repeats are consecutive independent bursts, so each is
    located and decoded on its own acquisition over its own ``frame_airtime_s`` slice; a short
    or missing slice yields a failed frame rather than an exception, matching
    ``receive_burst``'s contract.

    Returns ``(results, info)`` like :meth:`arq.phy.RungLink.receive_burst`, with ``info``
    taken from the first repeat that produced one.
    """
    if n_frames <= 1 or not getattr(link, "is_robust", link.max_burst_frames == 1):
        return link.receive_burst(audio, n_frames=n_frames)

    span = int(round(link.frame_airtime_s * link.fs))
    results, first_info = [], None
    for j in range(n_frames):
        seg = audio[j * span:(j + 1) * span]
        if seg.size < span:
            results.append(RungRx(bits=None))
            continue
        got, info = link.receive_burst(seg, 1)
        results.extend(got)
        if first_info is None:
            first_info = info
    return results, first_info


def payload_blocks(plan: SessionPlan) -> list[int | None]:
    """Each transmission's ``payload_block``: its ordinal among the plan's blocks of the same rung,
    or ``None`` for every block when :data:`PER_BLOCK_PAYLOADS` is off."""
    seen: dict = {}
    out: list[int | None] = []
    for t in plan.transmissions:
        n = seen.get(t.rung, 0)
        seen[t.rung] = n + 1
        out.append(n if PER_BLOCK_PAYLOADS else None)
    return out


def build_block_audio(plan: SessionPlan) -> list[tuple[np.ndarray, int, float]]:
    """Every transmission's own audio, rendered before anything is keyed (see :func:`build_audio`),
    with its own payloads (:data:`PER_BLOCK_PAYLOADS`). Same waveform, frame count and length as
    the rung's :func:`build_audio` entry; only the bits differ."""
    out = []
    for t, blk in zip(plan.transmissions, payload_blocks(plan)):
        link = link_for(t.rung)
        msgs = block_payloads(t.rung, link.k, t.repeats, IDENTICAL_REPEATS, blk)
        out.append((render_repeats(link, msgs), link.k, float(link.fs)))
    return out


def build_audio(plan: SessionPlan) -> dict[int, tuple[np.ndarray, int, float]]:
    """Pre-render every rung's key-down audio, before anything is keyed.

    Rendering under PTT would put turbo modulation inside the key-down, which
    both wastes airtime and puts an unbounded computation inside the watchdog's
    window. Everything is built first; the keyed section is then only I/O.

    **Each rung carries its own sample rate.** The coherent rungs render at
    48 kHz; the robust crawl rungs render at **4 kHz**. Playing a crawl rung as
    though it were 48 kHz compresses 14.6 s of waveform into 1.2 s and shifts
    its 1500 Hz carrier to 18 kHz, which is above the transceiver's SSB transmit
    filter — so the block is keyed, the log looks right, and essentially nothing
    radiates. That is R1 in `arq/phy.py`'s own docstring, on the transmit side.
    """
    out: dict = {}
    for t in plan.transmissions:
        if t.rung in out:
            continue
        link = link_for(t.rung)
        msgs = block_payloads(t.rung, link.k, t.repeats, IDENTICAL_REPEATS)
        out[t.rung] = (render_repeats(link, msgs), link.k, float(link.fs))
    return out


def spectral_report(audio: np.ndarray, peak: float) -> dict:
    """Occupied bandwidth of the WAVEFORM, and the peak of this particular burst.

    Two different things, deliberately measured two different ways:

    * **Occupied bandwidth** is a property of the pulse shaping, not of one
      burst, so it is measured from `OBW_MEASUREMENT_SYMBOLS` of continuous
      modulation through the same `PassbandModem` the ladder transmits. A keyed
      burst carries its acquisition preamble and on/off transients, which are
      broadband, and a short PSD has too few averages to resolve the skirts --
      together those read ~3.2 kHz against the true 2798 Hz.
    * **Peak** is a property of *this* burst at *this* drive, so it comes from
      the audio handed in. Clipping is what the drive ladder can actually cause.
    """
    from modem.passband import PassbandModem

    pm = PassbandModem()
    rng = np.random.default_rng(0)          # fixed: this is a geometry constant
    syms = (rng.integers(0, 2, OBW_MEASUREMENT_SYMBOLS) * 2 - 1).astype(complex)
    bw = occupied_bandwidth(pm.to_audio(syms), pm.audio_fs)
    return {"bw26_hz": round(bw["bw26_hz"], 1),
            "bw99_hz": round(bw["bw99_hz"], 1),
            "bw3_hz": round(bw["bw3_hz"], 1),
            "papr_db": round(papr_db(audio), 2),
            "sample_peak": round(float(peak), 4)}


def start_receivers(labels: list[str], freq_hz: float, seconds: float,
                    out_dir: Path, gain_db: int,
                    ok_states: tuple[str, ...] = ("ok",)) -> list[dict]:
    """Launch one continuous kiwirecorder per receiver, all before the first key-down.

    `ok_states` widens what counts as usable. GPS lock is a *Doppler* requirement
    -- it separates path Doppler from a drifting receiver oscillator -- and has
    nothing to do with whether a frame demodulates. Filtering on it silently
    dropped `daegu`, the closest receiver on the roster at ~1100 km, from a
    frame-capture run whose whole problem was path loss at 7600 km.
    """
    jobs = []
    # A LOCAL measurement receiver: the AirSpy HF+ on the bench (`docs/reference/
    # bench_inventory.md`). It hears the transmitter by leakage from the dummy load, which is
    # what A1 needs -- the emission's spectral WIDTH through the PA -- and it lets a bench run
    # key through this harness's interlocked path with no KiwiSDR involved. AGC off and a fixed
    # attenuator so levels compare across drive steps; `FRACTOR_AIRSPYHF_ATT` = 0..8 x 6 dB.
    if "airspyhf" in labels:
        slot = out_dir / "airspyhf"
        slot.mkdir(parents=True, exist_ok=True)
        att = os.environ.get("FRACTOR_AIRSPYHF_ATT", "0")
        cmd = ["airspyhf_rx", "-r", str(slot / "capture.cf32"), "-f", f"{freq_hz / 1e6:.6f}",
               "-a", str(AIRSPYHF_FS), "-n", str(int(seconds * AIRSPYHF_FS)),
               "-g", "off", "-t", att]
        err = (slot / "airspyhf_rx.stderr").open("w")
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err,
                                start_new_session=True)
        print(f"  {'airspyhf':<14} recording {seconds:.0f} s locally (AirSpy HF+, att {att})")
        jobs.append({"label": "airspyhf", "state": "ok", "proc": proc, "dir": str(slot),
                     "host": "local", "port": None, "fs": AIRSPYHF_FS, "att_steps": int(att),
                     "t_start_unix": time.time()})
        labels = [x for x in labels if x != "airspyhf"]
        if not labels:
            return jobs
    # Probe only the receivers asked for: probing the whole roster serially took ~60 s, all
    # of it after the AirSpy above had started its fixed-length capture (RF-bench 2026-10-09:
    # first key at +87 s of a 103 s capture).
    roster = [r for r in ROSTER if r[2] in labels] if labels else ROSTER
    picks = pick_receivers(roster, freq_hz)
    for label, state, rx in picks:
        if labels and label not in labels:
            continue
        if state not in ok_states:
            print(f"  {label:<14} SKIP ({state})")
            jobs.append({"label": label, "state": state, "proc": None})
            continue
        host, port = host_port(rx.get("url", ""))
        slot = out_dir / label
        slot.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(KIWIRECORDER), "-s", host, "-p", str(port),
               "-f", f"{freq_hz / 1000.0:.2f}", "-m", "iq", "-w",
               "-L", "-6000", "-H", "6000", "-g", str(gain_db),
               "--nb", "0", "-d", str(slot), "--tlimit", str(int(seconds))]
        err = (slot / "kiwirecorder.stderr").open("w")
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err,
                                start_new_session=True)
        print(f"  {label:<14} recording {seconds:.0f} s from {host}:{port}")
        jobs.append({"label": label, "state": "ok", "proc": proc, "dir": str(slot),
                     "host": host, "port": port, "lat": rx.get("lat"),
                     "lon": rx.get("lon"), "gps_good": rx.get("gps_good")})
    return jobs


# --- station identification (A8 ID half, owner gate 2026-09-24, option A) ------------- #
#
# `docs/reference/prd_station_identification.md`. The 63 sessions keyed before this carried
# no callsign at all: the payload is `frame_bits`, bit-for-bit reproducible so a capture can
# be SCORED, and putting a callsign inside it would invalidate every comparison against the
# corpus. So identification is a SEPARATE emission — a CW identifier keyed through the same
# PTT path (`_key_and_play`) and the same band-plan interlock (`check_transmit` on the dial
# the rig reads back) as the data, and recorded in its own `station_id` manifest section so
# the `blocks` list, which the extractor and every decode script index, is unchanged.
#
# Where the PRD left a choice, the conservative option, recorded here:
# * position — before the first block (after the receiver lead-in, so the fan-out records
#   it), and after the last. The PRD says "before/after each sounding session".
# * interval — ALSO re-identify before any block that would otherwise end more than
#   `ID_INTERVAL_S` (ARDOP's 600 s) after the last ID started. The PRD names ARDOP's
#   interval for the deployable; applying it here too costs one ~5 s ID per 10 minutes and
#   means a 30-minute session is never 25 minutes unidentified.
# * an operator abort (Ctrl-C) or an exception does NOT key a closing ID: an abort means
#   "stop transmitting", and keying again after it is the worse failure.
# * tone — the modem's own audio carrier, so the ID sits inside the passband the data
#   already occupies and the band-plan check it passes is no looser than the data's.
# * level — the audio leaves at `--tx-peak` (full drive for the audio ladder); with
#   `--drive-as-rf-power` it goes at whatever RFPOWER the rig holds at that moment.
#
# Not a legal determination: whether a keyed tone through SSB, this text and this schedule
# satisfy a jurisdiction's identification rule is the licensee's call (the PRD, "Why this is
# the owner's call").

#: The ID's audio tone. The data's own carrier, for the reason above.
ID_TONE_HZ = CARRIER_HZ
#: Silence between an ID and the block it precedes, and before the closing ID's key.
ID_GAP_S = 2.0
#: Added to a block's rendered length when asking whether it would overrun the interval:
#: PTT assert/release and the meter-polling loop in `_key_and_play` hold the key a little
#: past the audio. Generous on purpose — the cost of over-estimating is an ID a few seconds
#: early.
ID_KEY_SLACK_S = 1.0


def render_station_id(callsign: str, peak: float) -> dict:
    """The CW identifier's audio and the numbers the interlock needs, rendered before keying.

    Occupied bandwidth is measured on the rendered ID itself — for a keyed tone the keying IS
    the modulation, so unlike the data waveform there is no longer stream to measure instead.
    """
    text = id_text(callsign)
    audio = render_cw(text, AUDIO_FS, ID_TONE_HZ, wpm=CW_WPM, peak=peak)
    bw = occupied_bandwidth(audio, AUDIO_FS)
    return {"callsign": normalise_callsign(callsign), "text": text, "audio": audio,
            "wpm": CW_WPM, "tone_hz": ID_TONE_HZ, "duration_s": audio.size / AUDIO_FS,
            "obw99_hz": float(bw["bw99_hz"]), "bw26_hz": float(bw["bw26_hz"])}


def id_emission_problems(dial_hz: float, sid: dict) -> list[str]:
    """`check_transmit` for the CW ID: its own width, reaching tone + half its width."""
    return check_transmit(float(dial_hz), sid["obw99_hz"],
                          emission_span_hz=sid["tone_hz"] + sid["obw99_hz"] / 2.0,
                          jurisdiction=declared_jurisdiction())


def key_station_id(rig, dev, sid: dict) -> dict:
    """Key the CW identifier through the SAME path as the data. Raises rather than key wrong.

    The dial is **read back** from the rig at the moment of keying and the band plan is
    re-checked against that value — the standing rule, and the reason a rig that drifted or
    was re-tuned between blocks cannot carry the ID somewhere the plan forbids. Keying then
    goes through `_key_and_play`, so PTT, the watchdog and `_unkey`'s never-raising release
    are exactly the data's.
    """
    dial = rig.get_frequency()
    if dial is None:
        raise RuntimeError("the rig would not report its dial; refusing to key the "
                           "station ID on a frequency we cannot read back")
    ANTENNA_GUARD.before_tune(float(dial))
    problems = id_emission_problems(float(dial), sid)
    if problems:
        raise RuntimeError("the dial the radio is actually on may not carry the station "
                           "ID: " + "; ".join(problems))
    rec = {"text": sid["text"], "dial_hz": int(dial), "utc_key_on": utc_now()}
    t0 = time.monotonic()
    _key_and_play(rig, dev, sid["audio"], AUDIO_FS)
    rec["utc_key_off"] = utc_now()
    rec["keyed_s_measured"] = round(time.monotonic() - t0, 3)
    return rec


def block_key_s(audio_by_rung: dict, rung) -> float:
    """What a block actually keys, in seconds: its RENDERED audio, not the plan's price.

    `plan.transmissions[i].keyed_s` is the plan's cost model, and for a coherent rung it
    omits the 0.41 s keying bracket the emitter adds (rung 0: 0.44 s priced, 0.85 s
    rendered) — CLAUDE.md's "`frame_airtime_s` is a PRICE" trap. The ID schedule must not
    under-count a key-down, so it measures the audio, plus :data:`ID_KEY_SLACK_S`.
    """
    audio, _k, fs = audio_by_rung[rung]
    return audio.size / float(fs) + ID_KEY_SLACK_S


def planned_id_blocks(plan: SessionPlan, key_s: list[float], id_s: float,
                      interval_s: float) -> list[int]:
    """Block indices the session will identify before, replayed on a virtual clock.

    Uses the real :class:`IdTimer` and the same look-ahead the loop uses, so it predicts the
    loop's schedule when the blocks key for ``key_s`` each. It sizes the receivers' record
    span; the loop itself decides on the real clock, and the record span carries one spare
    ID slot for the case where real keying runs longer than rendered. The closing ID is not
    in the list; a completed session always sends exactly one.
    """
    now = [0.0]
    timer = IdTimer(interval_s, clock=lambda: now[0])
    out: list[int] = []
    for i, t in enumerate(plan.transmissions):
        if timer.due(upcoming_s=key_s[i]):
            timer.mark()
            out.append(i)
            now[0] += id_s + ID_GAP_S
        now[0] += key_s[i] + gap_after(t)
    return out


def main(argv: list[str] | None = None) -> int:
    # Rig wiring and the dial frequency come from a git-ignored `.env` when
    # present (`radio/station_env.py`, `.env.example`); an explicit flag wins.
    load_dotenv()

    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keep-order", action="store_true",
                    help="key --rungs in the order given, duplicates included, to "
                         "interleave an A/B pair (default: sorted, grouped by arm)")
    ap.add_argument("--rungs", default=None,
                    help="comma-separated rung indices AND/OR swept arm keys "
                         "(mid-200-m8, mid-100-m8, ...); default: the soundable ladder, "
                         "the same set active_sounding_plan.py costs")
    ap.add_argument("--identical-repeats", action="store_true",
                    help="every repeat of a block carries the SAME frame, so the decoder can Chase-"
                         "combine the copies (lever 2, 2026-10-08): N copies buy up to 10log10(N) dB")
    ap.add_argument("--repeats", type=int, default=3,
                    help="frames per (rung, drive) block — one point is a hypothesis")
    ap.add_argument("--drive-steps", default=None,
                    help=f"comma-separated fractions of full output; default "
                         f"{','.join(str(d) for d in DEFAULT_DRIVE_STEPS)}")
    ap.add_argument("--freq-hz", type=float,
                    default=station_default_int("FRACTOR_SOUNDING_FREQ_HZ"),
                    help="dial frequency; required for anything but --dry-run "
                         "($FRACTOR_SOUNDING_FREQ_HZ)")
    ap.add_argument("--receivers", default=None,
                    help="comma-separated labels from the campaign roster; default all")
    ap.add_argument("--agc-gain", type=int, default=40,
                    help="receiver gain with AGC off (PRD §8.1)")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--watchdog-max-key-s", type=float, default=None,
                    help="PTT watchdog bound; default derived from the plan")
    ap.add_argument("--session-budget-s", type=float, default=1800.0)
    ap.add_argument("--dry-run", action="store_true",
                    help="cost and check the plan; touch no radio and no receiver")
    ap.add_argument("--no-tx", action="store_true",
                    help="run the receiver fan-out and the schedule, but never key")
    ap.add_argument("--i-have-the-owner-gate", action="store_true",
                    help="records that the owner took the PRD §9.5 go/no-go")
    # rig wiring, mirroring station_v0_03's flags so one set of notes covers both
    ap.add_argument("--rig-model", default=station_default("FRACTOR_RIG_MODEL") or "2")
    ap.add_argument("--rig-port", default=station_default("FRACTOR_RIG_PORT"))
    ap.add_argument("--rig-baud", type=int,
                    default=station_default_int("FRACTOR_RIG_BAUD", 19200))
    ap.add_argument("--ptt-type", default=None)
    ap.add_argument("--ptt-port", default=station_default("FRACTOR_PTT_PORT"))
    ap.add_argument("--civaddr", default=None)
    ap.add_argument("--audio-device", default=station_default("FRACTOR_AUDIO_DEVICE"))
    ap.add_argument("--callsign", default=station_default("FRACTOR_CALLSIGN"),
                    help="station callsign for the CW identifier keyed before and after "
                         "every session and at least every 600 s within one "
                         "($FRACTOR_CALLSIGN, else .env). Required to key anything: the "
                         "run refuses with no callsign, or with the N0CALL placeholder. "
                         "The data payload never carries it, so every frame stays "
                         "bit-comparable with the existing corpus.")
    ap.add_argument("--preflight-only", action="store_true",
                    help="key the tone, check one --receivers label hears it, and "
                         "stop. No session. The quick 'are we on the air' test.")
    ap.add_argument("--no-preflight-tone", action="store_true",
                    help="skip the keyed tone check. Only for a session where no "
                         "receiver can hear you at all.")
    ap.add_argument("--preflight-seconds", type=float, default=4.0)
    ap.add_argument("--allow-nogps", action="store_true",
                    help="accept receivers without GPS lock. The lock is "
                         "required to tell path Doppler from a drifting "
                         "receiver oscillator; it is irrelevant to whether a "
                         "frame demodulates, and excluding these silently "
                         "dropped the closest receiver on the roster.")
    ap.add_argument("--pulse", action="store_true",
                    help="send the presence signal as an ON/OFF pulse train "
                         "instead of one long key: more integrated energy at "
                         "a third of the duty cycle, and the rhythm itself "
                         "discriminates against noise and band-floor drift")
    ap.add_argument("--pulse-on", type=float, default=1.0)
    ap.add_argument("--pulse-off", type=float, default=2.0)
    ap.add_argument("--pulse-count", type=int, default=10)
    ap.add_argument("--antenna-check", action="store_true",
                    help="key a tone and read the rig's own SWR/ALC/power "
                         "meters instead of asking a receiver — tells an "
                         "antenna from a mismatch when nobody hears us")
    ap.add_argument("--antenna-check-seconds", type=float, default=4.0)
    ap.add_argument("--drive-as-rf-power", action="store_true",
                    help="treat each --drive-steps value as an RFPOWER setting commanded "
                         "over CAT before the block, instead of an audio scale factor. "
                         "The audio then always leaves at --tx-peak. This is the correct "
                         "power axis: sweeping audio drive runs into ALC compression, "
                         "which flattened a nominal 18.4 dB ladder into a measured 7.1 dB "
                         "on 2026-09-23. RFPOWER is monotonic, repeatable and READ BACK, "
                         "which is what a ladder needs. It is NOT linear in dB and must not "
                         "be quoted as one: commanding 0.80 -> 0.05 is 12.3 dB as a fraction "
                         "of rating and the transmitter moved 16.0 dB, so the step is "
                         "whatever the meter says it was, not whatever was asked for. Pair "
                         "it with an audio level below the ALC knee (~0.11 --tx-peak on the "
                         "station measured 2026-09-23) so ALC stays near zero and its meter "
                         "becomes a per-block validity check rather than a confound. Steps "
                         "must be >= 0.05 (the rig's RFPOWER floor).")
    ap.add_argument("--rf-power", type=float, default=None,
                    help="PA output as a fraction of the rig's rating "
                         "(0.1 = 10%% of 100 W). Set and read back over CAT; "
                         "omit to leave the front-panel setting alone.")
    ap.add_argument("--max-obw-hz", type=float, default=MAX_OCCUPIED_BW_HZ,
                    help="occupied-bandwidth limit for the segment being used, as "
                         "99%% power (占有周波数帯幅). Default 3000 = the JARL 狭帯域 "
                         "threshold. A 全電波型式 segment (e.g. 29.00-29.30 MHz on "
                         "10 m) carries no limit and may raise this.")
    ap.add_argument("--tx-peak", type=float, default=0.45,
                    help="peak audio amplitude at full drive, before the drive ladder")
    args = ap.parse_args(argv)
    global IDENTICAL_REPEATS
    IDENTICAL_REPEATS = bool(args.identical_repeats)

    # A comma list of ladder rung indices and/or swept arm keys, e.g.
    #   --rungs 4,mid-200-m8
    rungs = ([int(r) if r.strip().lstrip('-').isdigit() else r.strip()
              for r in args.rungs.split(",")] if args.rungs
             else default_sounding_rungs())
    drive = (tuple(float(d) for d in args.drive_steps.split(","))
             if args.drive_steps else DEFAULT_DRIVE_STEPS)
    plan = build_plan(rungs, repeats=args.repeats, drive_steps=drive,
                      keep_order=getattr(args, "keep_order", False))

    # The watchdog bound is DERIVED from the plan, not guessed: 1.5x the longest
    # key-down plus 5 s for PTT settle and card start latency, the same rule
    # station_v0_03 uses. It is a bound, not a measurement.
    # The watchdog must bound the LONGEST key this run can produce, which is not
    # always the session plan's. The preflight tone and the antenna check key on
    # their own schedule, and a 30 s presence tone under a 12.4 s bound (1.5 x a
    # 5 s frame + 5) is un-keyed a third of the way through while the detector is
    # still told to look for 30 s of carrier -- a silent miss that looks exactly
    # like a station nobody can hear.
    longest_key = plan.longest_key_down_s
    if args.preflight_only or not args.no_preflight_tone:
        # A pulse train's longest key is ONE pulse, not the whole train -- the
        # reason it is gentler on the transmitter as well as more sensitive.
        longest_key = max(longest_key, args.pulse_on if args.pulse
                          else args.preflight_seconds)
    if args.antenna_check:
        longest_key = max(longest_key, args.antenna_check_seconds)
    # The CW identifier is a key-down of its own, so the watchdog must clear it too. Its
    # length depends on the callsign; with none configured a keyed run refuses below.
    try:
        id_key_s = cw_duration_s(id_text(resolve_callsign(args.callsign)))
    except NoCallsignError:
        id_key_s = 0.0
    longest_key = max(longest_key, id_key_s)
    max_key_s = args.watchdog_max_key_s or (1.5 * longest_key + 5.0)

    print(f"Active sounding session: {len(plan.transmissions)} blocks, "
          f"{plan.frames()} frames")
    print(f"  rungs        {rungs}")
    print(f"  drive steps  {', '.join(f'{d:.2f}' for d in plan.drive_steps)}")
    print(f"  keyed        {plan.keyed_s / 60:.1f} min of {plan.wall_s / 60:.1f} min "
          f"wall ({plan.duty_cycle:.0%} duty)")
    print(f"  longest key  {plan.longest_key_down_s:.1f} s "
          f"(watchdog un-keys at {max_key_s:.1f} s)")

    problems = check_plan(plan, watchdog_max_key_s=max_key_s,
                          session_budget_s=args.session_budget_s)
    for p in problems:
        print(f"  REFUSED: {p}", file=sys.stderr)
    if problems:
        return 2

    if args.dry_run:
        print("\n--dry-run: nothing keyed, no receiver touched.")
        return 0

    if not args.freq_hz:
        ap.error("--freq-hz is required for anything but --dry-run")

    # Every path that KEYS needs the gate -- not only the data. `--antenna-check` and
    # `--preflight-only` key a tone even under `--no-tx`, and until 2026-09-27 this check read
    # `--no-tx` alone, so `--no-tx --antenna-check` keyed without the owner's go. Same expression
    # as `keys_radio` below, so the two cannot disagree about what keys.
    if ((not args.no_tx) or args.antenna_check or args.preflight_only) \
            and not args.i_have_the_owner_gate:
        print("\nREFUSED: transmitting needs the owner's PRD §9.5 go/no-go.\n"
              "  Re-run with --no-tx to rehearse everything except the keying, or\n"
              "  with --i-have-the-owner-gate once the owner has taken it.",
              file=sys.stderr)
        return 3

    # The dial, against the band plan — **before** a radio is opened, and on every
    # path that can key. This check existed inside the spectral pre-flight and was
    # bypassed on 2026-09-21 by a throwaway diagnostic that talked to the rig
    # directly: it keyed a tone in the 14 MHz CW-exclusive segment, on 14.300
    # (Maritime Mobile Service Net) and on 7.100 (IARU R3 emergency centre of
    # activity), then stuck keyed on the second. A guard that lives in one script
    # protects one script.
    for dial_hz in [args.freq_hz]:
        seg = classify(dial_hz)
        problems = check_transmit(dial_hz, MEASURED_OBW_HZ,
                                  emission_span_hz=args.max_obw_hz,
                                  jurisdiction=declared_jurisdiction())
        print(f"\ndial {dial_hz / 1e6:.6f} MHz -> "
              f"{seg.name if seg else 'OUTSIDE ANY AMATEUR SEGMENT'}")
        if problems:
            print("\nREFUSED: this dial is not somewhere this station may key —",
                  file=sys.stderr)
            for x in problems:
                print(f"  - {x}", file=sys.stderr)
            print("  Nothing was opened and nothing was keyed.", file=sys.stderr)
            return 8

    # Station identification — refused BEFORE a radio is opened, like the dial. With no
    # callsign the CW identifier cannot be built, and this harness no longer keys anything
    # unidentified (A8; the PRD). A `--no-tx` session keys nothing, so it only warns and
    # rehearses without the ID; `--antenna-check` and `--preflight-only` open the radio and
    # key regardless of `--no-tx`, so they need a callsign like a session does.
    keys_radio = (not args.no_tx) or args.antenna_check or args.preflight_only
    # The antenna interlock (owner gate 2026-09-28), before a radio is opened: every dial this
    # session may tune must be on the band the connected antenna is declared for.
    if keys_radio:
        refusals = [p for d in [args.freq_hz] for p in check_antenna(d)]
        if refusals:
            print("\nREFUSED (antenna interlock):", file=sys.stderr)
            for x in dict.fromkeys(refusals):
                print(f"  - {x}", file=sys.stderr)
            print("  Nothing was opened and nothing was keyed.", file=sys.stderr)
            return 11
    sid = None
    try:
        callsign = resolve_callsign(args.callsign)
    except NoCallsignError as e:
        if keys_radio:
            print(f"\nREFUSED: {e}. This harness keys a CW identifier before and after "
                  f"every session and will not transmit without one.\n"
                  f"  Set --callsign, $FRACTOR_CALLSIGN or FRACTOR_CALLSIGN in .env.\n"
                  f"  Nothing was opened and nothing was keyed.", file=sys.stderr)
            return 9
        print(f"  note: {e}; --no-tx rehearses without the station ID", file=sys.stderr)
    else:
        if args.tx_peak > 1.0:
            print(f"\nREFUSED: --tx-peak {args.tx_peak} would clip the station ID before "
                  f"it reaches the radio. Nothing was keyed.", file=sys.stderr)
            return 5
        sid = render_station_id(callsign, args.tx_peak)
        id_problems = [p for d in [args.freq_hz]
                       for p in id_emission_problems(d, sid)]
        print(f"station ID   CW '{sid['text']}' {sid['wpm']:.0f} WPM at "
              f"{sid['tone_hz']:.0f} Hz, {sid['duration_s']:.1f} s, "
              f"OBW99 {sid['obw99_hz']:.0f} Hz")
        if id_problems:
            print("\nREFUSED: the station ID may not be keyed on this dial —",
                  file=sys.stderr)
            for x in id_problems:
                print(f"  - {x}", file=sys.stderr)
            print("  Nothing was opened and nothing was keyed.", file=sys.stderr)
            return 8
        if plan.longest_key_down_s > ID_INTERVAL_S:
            print(f"\nREFUSED: a {plan.longest_key_down_s:.0f} s block cannot be covered by "
                  f"the {ID_INTERVAL_S:.0f} s identification interval — the station would "
                  f"be unidentified for longer than it allows. Use fewer --repeats.",
                  file=sys.stderr)
            return 9

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out_dir or f"results/active_sounding/{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)

    # --antenna-check: the rig's own meters, not a receiver's opinion.
    #
    # 2026-09-21: the station keyed correctly, drove correct ALC, showed forward
    # power on an in-line meter, and NO receiver at 22 km, 835 km or 3244 km heard
    # a thing. Audio, CAT, band plan, daemons and codec were all verified good, so
    # the only unmeasured link left was PA -> feedline -> antenna. The radio
    # measures that itself. A high SWR under key means the RF never reaches the
    # air; a low SWR with nobody hearing it means it reaches a load that is not
    # radiating (a dummy load, or a whip with no ground).
    if args.antenna_check:
        rig = dev = None
        try:
            rig, dev = _open_radio(args, max_key_s)
            print(f"\nkeying {args.antenna_check_seconds:.0f} s at {CARRIER_HZ:.0f} Hz "
                  f"on {args.freq_hz / 1e6:.4f} MHz — reading the rig's own meters")
            rows = antenna_check(rig, dev, args.antenna_check_seconds, args.tx_peak)
            time.sleep(ID_GAP_S)
            print(f"  station ID: {key_station_id(rig, dev, sid)['text']}")
        finally:
            if rig is not None:
                _release(rig)
        if not rows:
            print("\n  the rig reported no meters at all", file=sys.stderr)
            return 7
        names = [n for n in METER_NAMES if any(r.get(n) is not None for r in rows)]
        if not names:
            print("\n  this rig exposes none of "
                  f"{', '.join(METER_NAMES)} over CAT", file=sys.stderr)
            return 7
        print("\n  " + "".join(f"{n:>16}" for n in ["t (s)"] + names))
        for r in rows:
            cells = [f"{r['t']:>16.2f}"]
            for n in names:
                v = r.get(n)
                cells.append(f"{'--':>16}" if v is None else f"{v:>16.3f}")
            print("  " + "".join(cells))
        swr = [r["SWR"] for r in rows if r.get("SWR") is not None]
        if swr:
            worst = max(swr)
            print(f"\n  peak SWR {worst:.2f}")
            print("  BAD MATCH — the antenna system is not accepting power; this is "
                  "why nobody\n  hears us. Check the feedline, the connector and "
                  "the whip's ground/radials." if worst >= 2.0 else
                  "  The rig is delivering into a good match. RF is leaving the PA "
                  "and reaching\n  a load — so if no receiver hears it, that load "
                  "is absorbing rather than radiating\n  (dummy load still in "
                  "line, or a whip with no counterpoise).")
        return 0

    # --preflight-only: key the tone, check one receiver hears it, stop. No
    # session, no fan-out, no 27 blocks. This is the standing quick test after
    # the 2026-09-21 session that keyed everything and radiated nothing — a few
    # seconds of RF to answer "are we on the air", before spending a window.
    if args.preflight_only:
        if not args.receivers:
            print("--preflight-only needs --receivers with exactly one label",
                  file=sys.stderr)
            return 2
        probe = [x.strip() for x in args.receivers.split(",") if x.strip()]
        rig = dev = None
        try:
            rig, dev = _open_radio(args, max_key_s)
            if args.pulse:
                on_s, off_s, n = args.pulse_on, args.pulse_off, args.pulse_count
                print(f"\n{n} x {on_s:.0f} s pulses ({off_s:.0f} s gaps) at "
                      f"{CARRIER_HZ:.0f} Hz on {args.freq_hz / 1e6:.4f} MHz — "
                      f"{on_s * n:.0f} s keyed over {(on_s + off_s) * n:.0f} s "
                      f"({on_s / (on_s + off_s):.0%} duty)")
            else:
                print(f"\nkeying {args.preflight_seconds:.0f} s at {CARRIER_HZ:.0f} Hz "
                      f"on {args.freq_hz / 1e6:.4f} MHz")
            res = tone_preflight(rig, dev, out_dir, args.freq_hz, probe,
                                 seconds=args.preflight_seconds, peak=args.tx_peak,
                                 pulse=pulse_spec(args),
                                 ok_states=ok_states(args))
            time.sleep(ID_GAP_S)
            print(f"  station ID: {key_station_id(rig, dev, sid)['text']}")
        finally:
            if rig is not None:
                _release(rig)
        print(f"\n  {'receiver':<14}{'peak Hz':>9}{'rise dB':>9}{'gate':>7}"
              f"{'pctile':>9}")
        heard = False
        for r in res:
            if not r.get("ok"):
                print(f"  {r['receiver']:<14}{r.get('why'):>34}")
                continue
            heard = heard or r["detected"]
            print(f"  {r['receiver']:<14}{r['peak_hz']:>9.1f}{r['rise_db']:>+9.1f}"
                  f"{r['gate_db']:>7.1f}{r['pctile']:>8.2f}%"
                  f"  {'HEARD' if r['detected'] else '-'}")
        ok = heard
        print("\n  ON THE AIR — transmission confirmed." if ok else
              "  NOT ON THE AIR — the radio keyed but little or no RF reached it.\n"
              "    1. orphaned daemons:  pgrep -fl rigctld\n"
              "    2. IC-7300 MENU>SET>Connectors>MOD Input: DATA MOD = USB, "
              "USB MOD Level ~50%\n"
              "    3. the Mac's output volume for the codec (mutes on reconnect)")
        for r in res:
            if r.get("ok"):
                print(f"  capture: {r['wav']}")
        return 0 if ok else 6

    # Render before anything is keyed or recorded — see build_audio.
    print("\nrendering audio...")
    audio_by_rung = build_audio(plan)
    audio_by_block = build_block_audio(plan)
    block_ids = payload_blocks(plan)
    spectra: dict[int, dict] = {}
    over = []
    for r, (a, k, rung_fs) in sorted(audio_by_rung.items(), key=lambda kv: (isinstance(kv[0], str), kv[0])):
        # Measured at the loudest drive step, which is the one that can clip.
        loudest = a * (args.tx_peak * max(plan.drive_steps))
        rep = spectral_report(loudest, float(np.max(np.abs(loudest))))
        spectra[r] = rep
        flag = ""
        if rep["sample_peak"] > 1.0:
            flag = "  CLIPPING"
            over.append((r, "sample peak %.2f exceeds full scale" % rep["sample_peak"]))
        elif rep["bw99_hz"] > args.max_obw_hz:
            flag = "  TOO WIDE"
            over.append((r, "occupied bandwidth (99%% power, the legal definition) "
                         "%.0f Hz over the %.0f Hz limit"
                         % (rep["bw99_hz"], args.max_obw_hz)))
        print(f"  rung {r:<3} {len(a) / AUDIO_FS:6.2f} s  k={k:<5} "
              f"OBW99 {rep['bw99_hz']:>6.0f} Hz  bw26 {rep['bw26_hz']:>6.0f}  "
              f"PAPR {rep['papr_db']:>5.2f} dB  peak {rep['sample_peak']:.2f}{flag}")
    if over:
        print("\nREFUSED: the audio is out of spec before it reaches the radio —",
              file=sys.stderr)
        for r, why in over:
            print(f"  rung {r}: {why}", file=sys.stderr)
        print("  Occupied bandwidth is a legal constraint (無線局運用規則第257条, PRD §9.4)\n"
              "  and 占有周波数帯幅 means the 99% POWER bandwidth, not the -26 dB width.\n"
              "  The shipped waveform measures 2798 Hz and passes, so this firing means\n"
              "  either --tx-peak is clipping or the modem geometry has changed.",
              file=sys.stderr)
        return 5

    # Historical labels (`ROSTER_ALIASES`) resolve to the receiver they name.
    labels = ([canonical_label(s.strip()) for s in args.receivers.split(",")]
              if args.receivers else [])
    # The IDs are keyed inside the recording window, so it must be long enough to hold them:
    # the ones the schedule puts before blocks, plus the closing one.
    key_s = [block_key_s(audio_by_rung, t.rung) for t in plan.transmissions]
    if sid is not None and max(key_s) > ID_INTERVAL_S:
        print(f"\nREFUSED: a {max(key_s):.0f} s block cannot be covered by the "
              f"{ID_INTERVAL_S:.0f} s identification interval. Nothing was keyed.",
              file=sys.stderr)
        return 9
    id_blocks = (planned_id_blocks(plan, key_s, sid["duration_s"], ID_INTERVAL_S)
                 if sid else [])
    # + the closing ID, + one spare slot (see `planned_id_blocks`).
    id_total_s = ((len(id_blocks) + 2) * (sid["duration_s"] + ID_GAP_S)) if sid else 0.0
    record_s = RECEIVER_LEAD_S + plan.wall_s + id_total_s + RECEIVER_TAIL_S

    rig = dev = None
    # Open the radio BEFORE the receivers start: `record_s` budgets lead-in + plan + IDs, not
    # the radio's start-up, and opening it after the recorders started cost ~60 s on the
    # IC-7300 (RF-bench 2026-10-09: the AirSpy's 103 s capture ended before 5 of 6 blocks
    # keyed, and the closing CW ID fell outside every Kiwi recording all of 2026-10-08).
    if not args.no_tx:
        rig, dev = _open_radio(args, max_key_s)
    print(f"\nstarting receivers for {record_s:.0f} s")
    try:
        jobs = start_receivers(labels, args.freq_hz, record_s, out_dir, args.agc_gain,
                               ok_states=ok_states(args))
    except BaseException:
        if rig is not None:
            _release(rig)
        raise
    live = [j for j in jobs if j.get("proc")]
    if not live:
        if rig is not None:
            _release(rig)
        print("REFUSED: no receiver is recording — the session would key into nothing.",
              file=sys.stderr)
        return 4

    manifest: dict = {
        "utc_start": utc_now(), "freq_hz": args.freq_hz, "payload_seed": PAYLOAD_SEED,
        "index_version": 5,          # rungs in v5 numbering (W-v5 B2); a manifest without it is v4
        "transmitted": not args.no_tx, "owner_gate": bool(args.i_have_the_owner_gate),
        "rungs": [r if isinstance(r, int) else str(r) for r in rungs], "repeats": args.repeats, "drive_steps": list(plan.drive_steps),
        "tx_peak": args.tx_peak, "watchdog_max_key_s": max_key_s,
        "receivers": [{k: v for k, v in j.items() if k != "proc"} for j in jobs],
        # The transmitted reference the post-session OOB comparison needs.
        "tx_spectrum": {str(r): rep for r, rep in spectra.items()},
        "blocks": [],
        # Its own section, so `blocks` — which every decode script indexes — is unchanged.
        "station_id": None if sid is None else {
            "callsign": sid["callsign"], "text": sid["text"], "mode": "CW",
            "wpm": sid["wpm"], "tone_hz": sid["tone_hz"],
            "duration_s": round(sid["duration_s"], 3),
            "obw99_hz": round(sid["obw99_hz"], 1), "interval_s": ID_INTERVAL_S,
            "planned_before_blocks": id_blocks, "keyed": []},
    }
    # `time.monotonic` is looked up here, not bound at import, so the schedule runs on the
    # same clock as every sleep in this loop.
    id_timer = IdTimer(ID_INTERVAL_S, clock=time.monotonic)

    def identify(position: str, before_block: int | None) -> None:
        """One CW ID at `position`, keyed (or rehearsed under --no-tx) and recorded."""
        if sid is None:
            return
        id_timer.mark()
        if args.no_tx:
            rec = {"text": sid["text"], "utc_key_on": utc_now(),
                   "note": "no-tx rehearsal: nothing keyed"}
            time.sleep(sid["duration_s"])
            rec["utc_key_off"] = utc_now()
        else:
            rec = key_station_id(rig, dev, sid)
        rec.update(position=position, before_block=before_block)
        manifest["station_id"]["keyed"].append(rec)
        print(f"  [ID] {position:<8} CW '{sid['text']}'")

    try:
        if not args.no_tx and rig is None:
            # The bound is passed in, not recomputed: `_open_radio` deriving its
            # own would let the manifest record a bound the watchdog was not
            # running -- the defect station_v0_03's watchdog comment warns about.
            # (With --channel-plan the radio is already open, on the chosen dial.)
            rig, dev = _open_radio(args, max_key_s)
        if rig is not None and not args.no_preflight_tone:
            probe_rx = (labels or [j["label"] for j in live])[0]
            print(f"\ntone preflight: {args.preflight_seconds:.0f} s at "
                  f"{CARRIER_HZ:.0f} Hz, checking {probe_rx} hears it")
            rs = tone_preflight(rig, dev, out_dir, args.freq_hz, [probe_rx],
                                seconds=args.preflight_seconds,
                                peak=args.tx_peak)
            r = rs[0] if rs else {"ok": False, "why": "no result"}
            if not r.get("ok"):
                print(f"  INCONCLUSIVE: {r.get('why')}", file=sys.stderr)
                print("  Proceeding — the probe could not judge, which is not the "
                      "same as no RF.", file=sys.stderr)
            elif not r.get("detected"):
                print(f"\nREFUSED: {probe_rx} did not hear the tone — "
                      f"{r['rise_db']:+.1f} dB at {r['peak_hz']:.1f} Hz against a "
                      f"{r['gate_db']:.1f} dB gate ({r['pctile']:.1f}th percentile "
                      f"of its own control band).\n"
                      f"  The radio keyed but little or no RF reached the air. Check, "
                      f"in this order:\n"
                      f"    1. orphaned daemons:  pgrep -fl rigctld\n"
                      f"    2. IC-7300 MENU>SET>Connectors>MOD Input: DATA MOD = USB, "
                      f"USB MOD Level ~50%\n"
                      f"    3. the Mac's output volume for the codec (it can be muted "
                      f"after a reconnect)\n"
                      f"  Nothing further was keyed.", file=sys.stderr)
                return 6
            else:
                print(f"  {probe_rx} heard it at {r['rise_db']:+.1f} dB over its floor "
                      f"— RF confirmed on the air")

        print(f"\nreceiver lead-in {RECEIVER_LEAD_S:.0f} s "
              f"(kiwirecorder needs time to connect)")
        time.sleep(RECEIVER_LEAD_S)

        for i, t in enumerate(plan.transmissions):
            # Identify first if this block would otherwise end past the interval (always
            # true before the first block). It reads only the block's length: the data
            # below is scaled and keyed exactly as it was before the ID existed.
            if sid is not None and id_timer.due(upcoming_s=key_s[i]):
                identify("open" if i == 0 else "interval", i)
                time.sleep(ID_GAP_S)
            audio, _k, rung_fs = audio_by_block[i]
            # NORMALISE TO UNIT PEAK FIRST, so `--tx-peak` means what it says.
            #
            # Until 2026-09-22 this was `audio * (tx_peak * drive)` -- a bare multiplier
            # against audio whose own peak varies 4.5x BY FAMILY: the coherent rungs render
            # at peak 0.316 and the FSK/split-baud family at 1.414. At the default
            # --tx-peak 0.45 that put rung 3 on the air at 0.142 and rungs 4-7 at 0.636:
            # a silent **13 dB cross-family drive error**, with the FSK family close to
            # clipping while the coherent family was 10 dB under-driven.
            #
            # The drive ladder is the instrument for "how does this rung behave at this
            # power", so a ladder that is not comparable across rungs measures nothing. Peak
            # is the right normaliser for SSB: PEP is what sets IMD, and IMD at -25..-35 dBc
            # is what widens the emission past the -26 dB legal threshold.
            #
            # BEHAVIOUR CHANGE, stated loudly: the coherent rungs now transmit ~10 dB hotter
            # at the same --tx-peak than they did before this line changed. Re-check the
            # rig's ALC before a session, and treat cross-family comparisons from sessions
            # before 2026-09-22 as confounded by this.
            peak = float(np.max(np.abs(audio)))
            # --drive-as-rf-power: the ladder is PA output, not audio level. The audio is
            # held at --tx-peak so ALC stays where it was calibrated, and the step is
            # commanded over CAT and read back (2026-09-23; see the flag's help for why
            # sweeping audio instead compresses the ladder).
            audio_scale = args.tx_peak if args.drive_as_rf_power else args.tx_peak * t.drive
            scaled = (audio / peak) * audio_scale if peak > 0 else audio
            rec = {"index": i, "rung": t.rung, "drive": t.drive,
                   "repeats": t.repeats, "airtime_s": t.keyed_s,
                   "identical_repeats": bool(IDENTICAL_REPEATS),
                   "peak": float(np.max(np.abs(scaled)))}
            if block_ids[i] is not None:
                rec["payload_block"] = block_ids[i]      # T-pp: this block's own payloads
            # The preamble a split-baud block keyed, recorded because it is no longer a ladder
            # constant (owner gate 9, 2026-09-28): the decoder re-points an integer rung at it
            # (`active_sounding_plan.keyed_spec`), so a rung whose shipped preamble changes
            # later is still decoded as what was actually sent.
            pre = preamble_len_of(link_for(t.rung))
            if pre is not None:
                rec["preamble_len"] = pre
                rec["k"] = int(link_for(t.rung).k)        # rung 4's DATA block moved 96 -> 448 bits at v8
            pay = payload_of(link_for(t.rung))
            if pay is not None:
                rec["payload"] = pay
            if args.drive_as_rf_power and not args.no_tx:
                rec["rf_power"] = set_power_and_verify(rig, t.drive)
                rec["audio_scale"] = round(audio_scale, 4)
            print(f"  [{i + 1}/{len(plan.transmissions)}] rung {t.rung:<3} "
                  f"drive {t.drive:.2f}  {t.keyed_s:5.1f} s", end="", flush=True)
            rec["utc_key_on"] = utc_now()
            t0 = time.monotonic()
            if args.no_tx:
                time.sleep(t.keyed_s)
                rec["note"] = "no-tx rehearsal: nothing keyed"
            else:
                block_meters: list = []
                _key_and_play(rig, dev, scaled, rung_fs, meters=block_meters)
                rec.update(summarise_meters(block_meters))
            rec["utc_key_off"] = utc_now()
            rec["keyed_s_measured"] = round(time.monotonic() - t0, 3)
            manifest["blocks"].append(rec)
            print(f"  done in {rec['keyed_s_measured']:.1f} s")
            # After every block, the last one included — the plan counts this
            # gap in its duty cycle, so the session has to actually take it.
            time.sleep(gap_after(t))
        # Closing ID, on a completed session only (an abort does not key again).
        identify("close", None)
    except KeyboardInterrupt:
        print("\nABORTED by operator", file=sys.stderr)
        manifest["aborted"] = True
    finally:
        if rig is not None:
            _release(rig)
        manifest["utc_end"] = utc_now()
        (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))
        print(f"\nwaiting for receivers to finish...")
        for j in live:
            try:
                j["proc"].wait(timeout=record_s + 120)
            except Exception:                                    # noqa: BLE001
                j["proc"].kill()
        wavs = sorted(out_dir.rglob("*.wav"))
        print(f"wrote {out_dir}/manifest.json and {len(wavs)} recordings")
        for w in wavs:
            print(f"  {w.relative_to(out_dir)}  {w.stat().st_size / 1e6:.1f} MB")
    return 0


def _audio_device(spec):
    """``--audio-device``: an index, ``"IN,OUT"`` for a split codec, or a NAME.

    Same grammar as `station_v0_03._audio_dev`, because an operator should not
    have to learn two. A **name** is preferred and is what `.env` should carry:
    PortAudio indices are only valid inside the process that read them, and this
    repo has already had two stations open the wrong devices after a phone
    microphone shifted the CoreAudio table between one process reading "2,1" and
    another opening it. A name is resolved per direction, so the IC-7300's two
    "USB Audio CODEC" endpoints each match the one that can carry that direction.
    """
    if spec is None:
        return None
    t = str(spec).strip()
    if not t:
        return None
    if "," in t:
        a, b = (x.strip() for x in t.split(",", 1))
        if not (a.lstrip("-").isdigit() and b.lstrip("-").isdigit()):
            raise ValueError(f"--audio-device pair must be two indices, got {spec!r}")
        return [int(a), int(b)]
    return int(t) if t.lstrip("-").isdigit() else t


def rigctld_holding(port: str) -> list[int]:
    """PIDs of any `rigctld` already holding this serial port.

    `HamlibRig.start()` spawns its daemon with `start_new_session=True`, so it is
    **detached and nothing reaps it** when the caller exits. Several at once
    contend for the one serial fd, and the failure is silent in the worst way:
    on 2026-09-21 three orphans were holding this port, a 27-block session
    reported every key-down at its correct duration, the manifest looked
    perfect, and **no RF came out** — the 22 km groundwave control leg saw
    nothing. Afterwards CAT returned empty strings until the cable was replugged.

    So this refuses rather than adding a fourth. `station_v0_03.py` announces its
    daemon's pid for the same reason (its "ANNOUNCE THE DAEMON" note).
    """
    # `ps`, not `pgrep -fa`: the -a flag is Linux-only and silently returns
    # nothing on macOS, which made this guard pass while three daemons were
    # actually holding the port.
    try:
        out = subprocess.run(["ps", "-eo", "pid=,args="], capture_output=True,
                             text=True, timeout=5).stdout
    except Exception:                                            # noqa: BLE001
        return []
    # Match the EXECUTABLE, not any mention of the word. Matching anywhere in the
    # command line made this report its own caller: a shell running a script that
    # merely contains the string "rigctld" shows that text in `ps` args, so the
    # guard refused every session with a phantom holder.
    pids = []
    me = os.getpid()
    for line in out.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if not pid.isdigit() or int(pid) == me:
            continue
        argv = cmd.split()
        if not argv or not Path(argv[0]).name.startswith("rigctld"):
            continue
        if port and port not in cmd:
            continue
        pids.append(int(pid))
    return pids


def port_holders(port: str) -> list[tuple[int, str]]:
    """Any process holding this serial port -- `(pid, name)` -- not just rigctld.

    `rigctld_holding` knows one program and one spelling of the device. On
    2026-09-21 **WSJT-X** held the radio while the guard reported "none", because
    WSJT-X opens `/dev/tty.usbserial-0003` and the station uses the `cu.` name
    for the same hardware. Contending for it produces the silent failure the
    orphan-daemon guard exists to prevent: PTT asserts, every timing looks right,
    and no RF comes out.

    So: ask the kernel who has the device, and ask about **both** spellings --
    `tty.*` (blocking, modem-control) and `cu.*` (call-out) are two names for one
    serial port and holding either one excludes the other.
    """
    if not port:
        return []
    name = Path(port).name
    for prefix in ("tty.", "cu."):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    paths = [f"/dev/tty.{name}", f"/dev/cu.{name}"]
    try:
        out = subprocess.run(["lsof", *paths], capture_output=True,
                             text=True, timeout=5).stdout
    except Exception:                                            # noqa: BLE001
        return []
    me = os.getpid()
    seen: dict[int, str] = {}
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2 or not parts[1].isdigit():
            continue
        pid = int(parts[1])
        if pid != me:
            seen.setdefault(pid, parts[0])
    return sorted(seen.items())


def tone_preflight(rig, dev, rec_dir: Path, freq_hz: float, labels,
                   seconds: float = 4.0, peak: float = 0.45,
                   pulse: tuple[float, float, int] | None = None,
                   ok_states: tuple[str, ...] = ("ok",)) -> list[dict]:
    """Key a short tone and check a receiver actually hears it. **Before** 27 blocks.

    The check that was missing on 2026-09-21. Everything upstream reported
    success — PTT asserted, audio played, key-down durations correct to a tenth
    of a second, manifest clean — and the transmitter was silent, because three
    orphaned `rigctld` daemons were contending for the serial port. The whole
    session ran and the fault was only visible afterwards, in the extraction.

    A tone is the right probe: it needs no acquisition, no decode and no
    alignment, so a negative result means "no RF" rather than "something in the
    modem". Measured as in-band power against an out-of-band reference on the
    *same* capture, so it is a ratio and needs no absolute calibration.

    Returns the measurement; the caller decides. `None` for `snr_db` means the
    receiver produced nothing to look at.
    """
    import subprocess as sp

    from run_carrier_doppler import KIWIRECORDER
    from run_sounding_campaign import host_port, pick_receivers
    from radio.sdr_rx import read_iq_wav

    if isinstance(labels, str):
        labels = [labels]
    air_s = ((pulse[0] + pulse[1]) * pulse[2]) if pulse else seconds
    picks = {p[0]: p for p in pick_receivers(ROSTER, freq_hz)}

    # **One key-down, every receiver listening.** A distance ladder costs the same
    # airtime as a single check, and on 20 m the nearest receiver is the least
    # informative one (22 km is groundwave-only at 14 MHz), so judging a session
    # on one local capture is what wasted 2026-09-21.
    procs = {}
    for label in labels:
        p = picks.get(label)
        if not p or p[1] not in ok_states:
            procs[label] = None
            continue
        host, port = host_port(p[2].get("url", ""))
        slot = rec_dir / f"_preflight_{label}"
        slot.mkdir(parents=True, exist_ok=True)
        cmd = [sys.executable, str(KIWIRECORDER), "-s", host, "-p", str(port),
               "-f", f"{freq_hz / 1000.0:.2f}", "-m", "iq", "-w",
               "-L", "-6000", "-H", "6000", "-g", "40", "--nb", "0",
               "-d", str(slot), "--tlimit", str(int(air_s + 16))]
        procs[label] = (sp.Popen(cmd, stdout=sp.DEVNULL,
                                 stderr=(slot / "kiwirecorder.stderr").open("w"),
                                 start_new_session=True), slot)

    hung: set[str] = set()
    live = [k for k, v in procs.items() if v]
    if not live:
        return [{"receiver": l, "ok": False, "why": "receiver unavailable"}
                for l in labels]
    try:
        time.sleep(8.0)                       # let the recorders connect
        if pulse:
            on_s, off_s, n_pulses = pulse
            t = np.arange(int(on_s * AUDIO_FS)) / AUDIO_FS
            burst = peak * np.sin(2 * np.pi * CARRIER_HZ * t)
            # Schedule each pulse against an ABSOLUTE grid, never "play then
            # sleep(off_s)". `dev.play` costs a constant 0.18-0.32 s of stream
            # setup on top of the audio, so play-then-sleep gives a period of
            # 3.18-3.32 s with +-0.14 s of jitter where the detector assumes
            # 3.00 s -- by the tenth pulse the assumed rhythm has walked ~3 s
            # out of step and the matched filter is looking for the wrong
            # pattern. The train goes out; nothing can see it.
            t0 = time.time()
            for k in range(n_pulses):
                due = t0 + k * (on_s + off_s)
                slack = due - time.time()
                if slack > 0:
                    time.sleep(slack)
                _key_and_play(rig, dev, burst)   # each pulse un-keys through _unkey
        else:
            t = np.arange(int(seconds * AUDIO_FS)) / AUDIO_FS
            _key_and_play(rig, dev, peak * np.sin(2 * np.pi * CARRIER_HZ * t))
    finally:
        # A KiwiSDR that is full, or that will not serve IQ, does not refuse --
        # kiwirecorder connects and blocks forever. Three receivers did that on
        # 2026-09-21 and the run reported a bland "recorded nothing", which reads
        # like an empty band rather than a receiver we never reached.
        for label, v in procs.items():
            if v:
                try:
                    v[0].wait(timeout=int(seconds) + 40)
                except Exception:             # noqa: BLE001
                    v[0].kill()
                    hung.add(label)

    out = []
    for label in labels:
        v = procs.get(label)
        if not v:
            out.append({"receiver": label, "ok": False, "why": "unavailable"})
            continue
        wavs = sorted(v[1].glob("*.wav"), key=lambda p: p.stat().st_size)
        if not wavs:
            out.append({"receiver": label, "ok": False,
                        "why": "never delivered data (connection hung -- receiver "
                               "full, or IQ not permitted)" if label in hung
                               else "recorded nothing"})
            continue
        iq, fs = read_iq_wav(str(wavs[-1]))
        d = (detect_pulsed(iq, fs, on_s=pulse[0], off_s=pulse[1],
                           n_pulses=pulse[2]) if pulse
             else detect_tone(iq, fs, keyed_s=seconds))
        if not d.get("ok"):
            out.append({"receiver": label, "ok": False, "why": d.get("why")})
            continue
        d.update({"receiver": label, "wav": str(wavs[-1])})
        out.append(d)
    return out


#: Meters worth reading under key, in the order they are printed. Not every rig
#: reports every one; `get_level` returns None for the ones it does not.
def detect_tone(iq, fs: float, f0: float = None, keyed_s: float = 5.0,
                tol_hz: float = 12.0) -> dict:
    """Is a keyed carrier present near `f0`? Coherent, and judged against its own null.

    **Why this replaced the first version.** The original summed a 160 Hz window
    in 0.25 s blocks and asked for +12 dB. For a steady carrier that throws away
    almost all the available gain: 6 s of tone concentrates into a ~0.2 Hz bin,
    so integrating 160 Hz of noise around it costs ~29 dB. Calibrated against the
    incumbent, that detector needed roughly 0 dB SNR in 2500 Hz, while FT8 decodes
    at about -24 dB — so it called a station "NOT ON THE AIR" that PSKReporter
    showed being heard across six countries on 2026-09-21.

    1 s windows (≈1 Hz bins) rather than the full key-down: ionospheric Doppler
    spreads a carrier by a fraction of a Hz to a few Hz, and a coherence time
    longer than the path's smears the very peak being looked for.

    The verdict is a **rank, not a threshold**: the same best-sustained-run
    statistic is computed across the rest of the passband, and the tone must beat
    the 99.9th percentile of that control. Nine findings in this project died to
    controls they did not have, most recently two captures reporting Doppler from
    an empty channel.
    """
    f0 = CARRIER_HZ if f0 is None else f0
    n = int(fs)
    hop = n // 2
    if iq.size < n * 3:
        return {"ok": False, "why": "capture too short to integrate"}
    nb = 1 + (iq.size - n) // hop
    w = np.hanning(n)
    db = 10.0 * np.log10(np.maximum(np.array([
        np.abs(np.fft.fftshift(np.fft.fft(iq[i * hop:i * hop + n] * w))) ** 2
        for i in range(nb)]), 1e-30))
    f = np.fft.fftshift(np.fft.fftfreq(n, 1.0 / fs))
    run = max(2, int(keyed_s / (hop / fs)) - 2)
    if nb <= run + 1:
        return {"ok": False, "why": "capture too short for the key-down"}

    if nb - run < 6:
        return {"ok": False, "why": "capture too short relative to the key-down "
                                    "to leave an off-air reference"}

    kern = np.ones(run) / run
    best = np.full(db.shape[1], -np.inf)
    when = np.zeros(db.shape[1])
    for j in range(db.shape[1]):
        r = np.convolve(db[:, j], kern, mode="valid")
        i0 = int(np.argmax(r))
        # The reference must EXCLUDE the keyed window. Taking the median over all
        # time silently inverts the detector on long keys: at a 60 s key in a 74 s
        # capture the tone is 81% of the record, so the median IS the tone level
        # and the measured rise collapses toward zero. Measured before this fix:
        # detection fell from 6/6 at a 6 s key to 3/6 at 60 s on the SAME SNR,
        # i.e. integrating longer made it worse.
        off = np.ones(nb, bool)
        off[i0:i0 + run] = False
        best[j] = r[i0] - np.median(db[off, j])
        when[j] = i0 * hop / fs

    ok = np.isfinite(best)
    tgt = ok & (np.abs(f - f0) < tol_hz)
    ctl = ok & (np.abs(f - f0) > 200.0) & (np.abs(f) < 0.45 * fs)
    if not tgt.any() or ctl.sum() < 50:
        return {"ok": False, "why": "no usable control band"}
    j = int(np.flatnonzero(tgt)[int(np.argmax(best[tgt]))])
    # Family-wise, not per-bin. The verdict is the MAX over ~2*tol_hz target bins,
    # so a 99.9th-percentile gate is tested ~24 times and fires on noise about 1
    # run in 6. Spend the 0.1% across the family instead.
    q = 100.0 * (1.0 - 0.001 / max(1, int(tgt.sum())))
    gate = float(np.percentile(best[ctl], min(q, 99.9999)))
    return {"ok": True, "detected": bool(best[j] > gate),
            "peak_hz": float(f[j]), "rise_db": float(best[j]),
            "at_s": float(when[j]), "gate_db": gate,
            "pctile": float((best[ctl] < best[j]).mean() * 100.0)}


def detect_pulsed(iq, fs: float, f0: float = None, on_s: float = 1.0,
                  off_s: float = 2.0, n_pulses: int = 10,
                  tol_hz: float = 12.0) -> dict:
    """Find a keyed ON/OFF pulse train. Gentler on the PA and sharper than a tone.

    **Why pulsed.** A single long key is the obvious way to buy integration gain
    and it is the wrong way: 30 s at 40 W is a real thermal load, while a 5 s key
    floors the detector at about -22 dB in 2500 Hz -- and this station was
    measured at **-25 dB over 2678 km** (BA3KY, 2026-09-21), so the short key
    would miss and teach nothing. Ten 1 s pulses spend 10 s of energy at 33% duty.

    The pattern also **is** the discriminator. Rather than "did power rise", this
    asks "did power rise *in this specific rhythm*", and the OFF slots sit
    interleaved with the ON slots so receiver AGC and ionospheric fading affect
    both equally and divide out. A steady carrier, a noise burst, or a rising
    band floor all fail it -- which is what the retired best-sustained-run
    statistic could not tell apart.

    Returns the best ON/OFF ratio in dB over all alignments, ranked against the
    same statistic on the rest of the passband.
    """
    f0 = CARRIER_HZ if f0 is None else f0
    n = int(fs * on_s)
    hop = max(1, n // 4)
    if iq.size < n * 4:
        return {"ok": False, "why": "capture too short to integrate"}
    nb = 1 + (iq.size - n) // hop
    w = np.hanning(n)
    P = np.array([np.abs(np.fft.fftshift(np.fft.fft(iq[i * hop:i * hop + n] * w))) ** 2
                  for i in range(nb)])
    f = np.fft.fftshift(np.fft.fftfreq(n, 1.0 / fs))

    # The expected rhythm, at hop resolution: one slot per pulse period.
    onn = max(1, int(round(on_s * fs / hop)))
    nominal = (on_s + off_s) * fs / hop

    # Search the PERIOD, not just the phase. The transmitter is scheduled on an
    # absolute grid now, but a receiver's sample clock, a resampler, or any
    # residual scheduling slop still stretches the rhythm slightly, and a
    # matched filter that is wrong about the period loses the whole train.
    periods = sorted({int(round(nominal * k)) for k in
                      (0.94, 0.96, 0.98, 1.0, 1.02, 1.04, 1.06)})
    shapes = []
    for per in periods:
        span = per * n_pulses
        if per <= onn or nb < span + per:
            continue
        m = np.zeros(span, bool)
        for k in range(n_pulses):
            m[k * per:k * per + onn] = True
        shapes.append((span, m))
    if not shapes:
        return {"ok": False, "why": "capture too short for the pulse train"}

    best = np.full(P.shape[1], -np.inf)
    when = np.zeros(P.shape[1])
    for j in range(P.shape[1]):
        col = P[:, j]
        for span, m in shapes:
            for lag in range(0, nb - span, max(1, onn // 2)):
                seg = col[lag:lag + span]
                off_p = seg[~m].mean()
                if off_p <= 0:
                    continue
                v = 10.0 * np.log10(seg[m].mean() / off_p)
                if v > best[j]:
                    best[j] = v
                    when[j] = lag * hop / fs

    ok = np.isfinite(best)
    tgt = ok & (np.abs(f - f0) < tol_hz)
    ctl = ok & (np.abs(f - f0) > 200.0) & (np.abs(f) < 0.45 * fs)
    if not tgt.any() or ctl.sum() < 50:
        return {"ok": False, "why": "no usable control band"}
    j = int(np.flatnonzero(tgt)[int(np.argmax(best[tgt]))])
    q = 100.0 * (1.0 - 0.001 / max(1, int(tgt.sum())))
    gate = float(np.percentile(best[ctl], min(q, 99.9999)))
    return {"ok": True, "detected": bool(best[j] > gate),
            "peak_hz": float(f[j]), "rise_db": float(best[j]),
            "at_s": float(when[j]), "gate_db": gate,
            "pctile": float((best[ctl] < best[j]).mean() * 100.0)}


METER_NAMES = ("SWR", "ALC", "RFPOWER_METER_WATTS", "RFPOWER_METER",
               "RFPOWER", "VD_METER", "ID_METER")


def antenna_check(rig, dev, seconds: float, peak: float) -> list[dict]:
    """Key a steady tone and sample the rig's meters while it is keyed.

    The meters only mean anything *under key*, so the tone plays on a background
    thread while this one polls CAT. Only this thread touches the rig, which is
    what keeps the shared rigctld socket single-writer.

    Un-keys through :func:`_unkey` like every other keying path here — the
    2026-09-21 stuck-PTT happened because a diagnostic had its own teardown.
    """
    import threading

    t = np.arange(int(seconds * AUDIO_FS)) / AUDIO_FS
    tone = peak * np.sin(2 * np.pi * CARRIER_HZ * t)
    rows: list[dict] = []
    player = threading.Thread(target=lambda: dev.play(tone, AUDIO_FS), daemon=True)

    rig.ptt(True)
    try:
        player.start()
        t0 = time.time()
        while player.is_alive() and time.time() - t0 < seconds + 2.0:
            row: dict = {"t": time.time() - t0}
            for name in METER_NAMES:
                try:
                    row[name] = rig.get_level(name)
                except Exception:                     # noqa: BLE001 - a meter the
                    row[name] = None                  # rig lacks must not stop the key
            rows.append(row)
            time.sleep(0.3)
        player.join(timeout=5.0)
    finally:
        _unkey(rig)
    return rows


#: How far the read-back dial may sit from the one we asked for. A CI-V set is
#: exact, so anything past this is a rig that did not take the command.
DIAL_TOLERANCE_HZ = 10.0
TX_MODE = "PKTUSB"


def tune_and_verify(rig, freq_hz: float, span_hz: float,
                    obw_hz: float = None, emission_mode: str = None) -> int:
    """Set the dial, **read it back**, and re-check the band plan against what the
    radio actually says. Returns the verified dial. Raises rather than key wrong.

    **This is the 2026-09-21 defect.** `_open_radio` never set the frequency at
    all — `--freq-hz` fed the band-plan guard and told the KiwiSDRs where to
    listen, and the transmitter was left on whatever the front panel last had.
    So the guard cleared 14.118 MHz, printed the segment name, and the radio
    keyed a tone on **14.074 MHz — the FT8 watering hole** — while every receiver
    in the fan-out listened 44 kHz away and reported silence. Three hours were
    spent suspecting the antenna.

    Two separate faults, and they cover for each other, so both are fixed here:

    1. the dial was never commanded, so the plan described a different radio;
    2. nothing was read back, so a set that silently failed would look identical.

    The band plan is re-checked on the **read-back** value, not the requested
    one. A guard that validates the number we hoped for is not a guard —
    `radio.band_plan` can only protect the frequency the radio is really on.
    """
    from radio.band_plan import check_transmit, classify, declared_jurisdiction

    # The antenna interlock (owner gate 2026-09-28, `radio.antenna`): refuse before the dial is
    # even commanded -- a rig must not be retuned to a band its antenna is not for -- and again
    # on the read-back value below, where a `multiband` antenna also gets its ATU tune.
    ANTENNA_GUARD.before_tune(freq_hz)
    rig.set_frequency(freq_hz)
    try:
        rig.set_mode(TX_MODE, 3000)
    except Exception as e:                                       # noqa: BLE001
        raise RuntimeError(f"could not set {TX_MODE}: {e}") from e

    dial = rig.get_frequency()
    mode = rig.get_mode()
    if dial is None:
        raise RuntimeError("the rig would not report its dial; refusing to key "
                           "a frequency we cannot read back")
    if abs(dial - freq_hz) > DIAL_TOLERANCE_HZ:
        raise RuntimeError(
            f"asked for {freq_hz / 1e6:.6f} MHz, the rig reports "
            f"{dial / 1e6:.6f} MHz. Refusing to key: the band-plan check and the "
            f"receivers are both pointed at the frequency we asked for.")
    if mode and mode.upper() != TX_MODE:
        raise RuntimeError(f"asked for {TX_MODE}, the rig reports {mode}; "
                           f"refusing to key (wrong mode means no USB audio "
                           f"reaches the modulator)")

    # `obw_hz` and `emission_mode` default to the ladder's own emission, so every
    # existing caller is unchanged. `ft8_probe` overrides both: it transmits a
    # ~50 Hz FT8 signal into the FT8 sub-band, which `radio.band_plan` permits
    # only for an emission narrow enough to actually be that mode.
    problems = check_transmit(float(dial),
                              MEASURED_OBW_HZ if obw_hz is None else obw_hz,
                              emission_span_hz=span_hz,
                              emission_mode=emission_mode,
                              jurisdiction=declared_jurisdiction())
    seg = classify(float(dial))
    print(f"  dial read back {dial / 1e6:.6f} MHz {mode or '?'} -> "
          f"{seg.name if seg else 'OUTSIDE ANY AMATEUR SEGMENT'}")
    if problems:
        raise RuntimeError("the dial the radio is actually on may not be keyed: "
                           + "; ".join(problems))
    ANTENNA_GUARD.before_tune(float(dial))       # the read-back dial, not the requested one
    return int(dial)


#: Above this the operator is raising power deliberately; the driver says so
#: rather than quietly keying an order of magnitude harder than last time.
LOUD_RF_POWER = 0.25


def set_power_and_verify(rig, frac: float) -> float:
    """Command PA output as a fraction of rating, then read it back.

    Read back for the same reason the dial is: a setting that silently failed
    looks exactly like one that worked, and the difference here is 10 dB of
    signal into a shared band.
    """
    if not 0.0 < frac <= 1.0:
        raise RuntimeError(f"--rf-power must be in (0, 1], got {frac}")
    rig.set_level("RFPOWER", frac)
    got = rig.get_level("RFPOWER")
    if got is None or abs(got - frac) > 0.02:
        raise RuntimeError(f"asked for RFPOWER {frac:.3f}, the rig reports "
                           f"{'nothing' if got is None else f'{got:.3f}'}; "
                           f"refusing to key at an unverified power")
    note = "  *** raising power ***" if frac > LOUD_RF_POWER else ""
    print(f"  RF power set to {frac:.0%} of rating (~{frac * 100:.0f} W "
          f"on a 100 W rig){note}")
    return got


def ok_states(args) -> tuple[str, ...]:
    """Receiver states this run will accept. `nogps` is usable for frames."""
    return ("ok", "nogps") if getattr(args, "allow_nogps", False) else ("ok",)


def pulse_spec(args) -> tuple[float, float, int] | None:
    """`(on_s, off_s, count)` when `--pulse` is set, else None."""
    if not getattr(args, "pulse", False):
        return None
    return (args.pulse_on, args.pulse_off, args.pulse_count)


def _open_radio(args, max_key_s: float):
    """Rig + audio device, with the PTT watchdog already wrapped around the rig.

    ``max_key_s`` is the caller's derived bound (1.5x the plan's longest key-down
    plus 5 s for PTT settle and card start latency, the rule station_v0_03 uses).
    It is a parameter rather than a local default so that the value the manifest
    records and the value the watchdog holds cannot differ.
    """
    from radio.hardware import HamlibRig, PttWatchdog, SoundDeviceAudio

    others = port_holders(args.rig_port or "")
    if others:
        raise RuntimeError(
            "another program already has the radio: "
            + ", ".join(f"{n} (pid {p})" for p, n in others)
            + f".\n    Sharing {args.rig_port} is the silent failure mode -- PTT "
              f"asserts, the timings look right and no RF comes out. Close it "
              f"first (WSJT-X holds the tty. spelling of this same port).")
    held = rigctld_holding(args.rig_port or "")
    if held:
        raise RuntimeError(
            f"rigctld already holds {args.rig_port} (pid {held}). Starting another "
            f"contends for the one serial fd, and that failure is silent: the radio "
            f"keys, the timings look right, and no RF comes out. Reap them first:\n"
            f"    kill {' '.join(str(p) for p in held)}")
    rig = HamlibRig(model=str(args.rig_model), device=args.rig_port,
                    baud=args.rig_baud, ptt_type=args.ptt_type,
                    ptt_device=args.ptt_port or None, civaddr=args.civaddr)
    if hasattr(rig, "start"):
        rig.start()
    tune_and_verify(rig, args.freq_hz, args.max_obw_hz,
                    obw_hz=getattr(args, "emission_obw_hz", None),
                    emission_mode=getattr(args, "emission_mode", None))
    if args.rf_power is not None:
        set_power_and_verify(rig, args.rf_power)
    rig = PttWatchdog(rig, max_key_s=max_key_s,
                      on_trip=lambda why: print(f"*** PTT WATCHDOG: {why} ***",
                                                file=sys.stderr, flush=True))
    # `SoundDeviceAudio` lives in radio.hardware, not radio.soundcard, and takes
    # `device` / `device_fs` -- the first attempt guessed a class that does not
    # exist and the ImportError only surfaced with a radio attached, because
    # nothing tests this path. `device` accepts "IN,OUT" for a split codec, which
    # is what the IC-7300 enumerates as.
    dev = SoundDeviceAudio(device=_audio_device(args.audio_device),
                           device_fs=48000.0)
    return rig, dev


def _key_and_play(rig, dev, audio: np.ndarray, fs: float = None,
                  meters: list | None = None) -> None:
    """Key, play, un-key. `play` needs the audio's own rate as its second argument.

    `AUDIO_FS` is the rate the ladder renders at; the device resamples to whatever
    the card runs at (`device_fs`). Passing the wrong rate here would transmit at
    the wrong speed rather than fail, which is why it is named rather than
    defaulted.

    **Pass `meters` to record what actually went out (2026-09-23).** Until this
    existed the session recorded only the *nominal* audio drive — ``drive 1.00``,
    ``drive 0.35`` — and never a watt. Two things measured on the 2026-09-23 flight
    make that inadequate:

    * the waveform's PAPR is ~3.05 dB, so **average power is about half the peak**
      the meter shows: an "80 W" session radiates nearer 35-40 W average; and
    * **the rungs do not produce the same power at the same nominal drive** — rung 4
      read 22-67 W against rung 7's 12-32 W at drive 1.00. The 2026-09-22 `--tx-peak`
      change normalised the audio PEAK, and the RF did not follow, so a drive step is
      not comparable across rungs without this.

    Sampled on the keying thread while audio plays on a background one, the same
    single-writer discipline :func:`antenna_check` uses for the shared rigctld socket.
    A meter the rig lacks records ``None`` and must never interrupt a key-down.
    """
    import threading

    # Antenna interlock at the key itself: a `multiband` antenna gets its ATU tune before the
    # first key-down on each band (the dial is read back for it). Single-band and dummy
    # settings were already enforced at every retune, so they cost no CAT round-trip here.
    if ANTENNA_GUARD.setting == MULTIBAND:
        dial = rig.get_frequency()
        if dial is None:
            raise RuntimeError("the rig would not report its dial; refusing to key without "
                               "knowing which band the multiband antenna must be tuned for")
        ANTENNA_GUARD.before_key(rig, float(dial))

    rate = AUDIO_FS if fs is None else float(fs)
    if meters is None:
        rig.ptt(True)
        try:
            dev.play(audio, rate)
        finally:
            _unkey(rig)
        return

    player = threading.Thread(target=lambda: dev.play(audio, rate), daemon=True)
    rig.ptt(True)
    try:
        player.start()
        t0 = time.time()
        span = audio.size / rate
        while player.is_alive() and time.time() - t0 < span + 2.0:
            row: dict = {"t": round(time.time() - t0, 2)}
            for name in METER_NAMES:
                try:
                    row[name] = rig.get_level(name)
                except Exception:                     # noqa: BLE001 - see docstring
                    row[name] = None
            meters.append(row)
            time.sleep(0.3)
        player.join(timeout=10.0)
    finally:
        _unkey(rig)


def summarise_meters(rows: list) -> dict:
    """Per-block power summary: what the transmitter actually did under key.

    Reports the mean and peak of the forward-power meter and the mean ALC and peak
    SWR. The **mean** is the number a link budget wants (the meter is peak-reading on
    this rig, and a ~3 dB PAPR waveform averages well below it); the peak is what the
    PA and the -26 dB emission see. Both are recorded because they answer different
    questions and quoting one for the other is how "80 W" became a session that
    radiated nearer 35.
    """
    def _vals(name):
        return [r[name] for r in rows
                if r.get(name) is not None and float(r[name]) > 0.0]

    w = _vals("RFPOWER_METER_WATTS")
    alc = _vals("ALC")
    swr = _vals("SWR")
    out: dict = {"meter_samples": len(rows)}
    if w:
        out["watts_mean"] = round(float(np.mean(w)), 1)
        out["watts_peak"] = round(float(np.max(w)), 1)
    if alc:
        out["alc_mean"] = round(float(np.mean(alc)), 3)
    if swr:
        out["swr_peak"] = round(float(np.max(swr)), 2)
    return out


def _unkey(rig) -> None:
    """Drop PTT, and keep trying if the normal path fails. **Never raises.**

    This is where a stuck transmitter is actually prevented. `rig.ptt(False)`
    raised `RigError: RPRT -9` twice on 2026-09-21 and the exception propagated
    straight out of the keying helper, leaving the radio transmitting — the
    fallback added to the outer teardown never ran, because the loop that keys
    died first. A release path that can throw is not a release path.
    """
    for attempt in (lambda: rig.ptt(False),
                    lambda: rig.ptt_off_oob(PTT_FALLBACK_BUDGET_S),
                    lambda: rig.ptt_off_bounded(PTT_FALLBACK_BUDGET_S),
                    lambda: rig.ptt(False)):
        try:
            attempt()
            return
        except Exception:                                        # noqa: BLE001
            continue
    print("*** COULD NOT UN-KEY — check the transmitter at the front panel ***",
          file=sys.stderr, flush=True)


def _release(rig) -> None:
    """Un-key, then **close** — which is what stops the daemon.

    `release_ptt` alone leaves the detached `rigctld` running. The documented
    order is `release_ptt` -> `PttWatchdog.close()` -> `HamlibRig.close()`, and
    only that last step frees the serial port. Omitting it leaked one daemon per
    run until three were contending and the transmitter fell silent
    (2026-09-21).
    """
    from radio.hardware import PttRelease, release_ptt
    try:
        verdict = release_ptt(rig)
    except Exception:                                            # noqa: BLE001
        verdict = PttRelease.UNVERIFIED
    if verdict is not PttRelease.CONFIRMED:
        # The out-of-band path: its own socket to the daemon, so it works when the
        # main transport is poisoned. On 2026-09-21 a `T 0` returned RPRT -9 after
        # a frequency change inside a keyed session, the exception propagated, and
        # the transmitter stuck keyed. Teardown must try harder than once.
        for attempt in (getattr(rig, "ptt_off_oob", None),
                        getattr(rig, "ptt_off_bounded", None)):
            if not callable(attempt):
                continue
            try:
                attempt(PTT_FALLBACK_BUDGET_S)
                verdict = PttRelease.ASSUMED
                break
            except Exception:                                    # noqa: BLE001
                continue
    if verdict is PttRelease.UNVERIFIED:
        print("*** PTT RELEASE UNVERIFIED — check the rig is not keyed ***",
              file=sys.stderr, flush=True)
    closer = getattr(rig, "close", None)
    if callable(closer):
        try:
            closer()
        except Exception as exc:                                 # noqa: BLE001
            print(f"*** rig close failed ({exc}) — check for an orphaned rigctld: "
                  f"pgrep -fl rigctld ***", file=sys.stderr, flush=True)


if __name__ == "__main__":
    sys.exit(main())
