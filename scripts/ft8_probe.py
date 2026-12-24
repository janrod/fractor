#!/usr/bin/env python3
"""Measure **our own** antenna's footprint by transmitting FT8 and scraping PSKReporter.

The problem this solves. Choosing KiwiSDR targets by geography puts receivers
outside the footprint, where silence means nothing (`run_sounding_campaign.ROSTER`
carries that lesson from 2026-09-21). The 2026-09-21 fix was to pick receivers by
where PSKReporter showed this station being heard -- done by hand, once.

Choosing them from *other* stations' spots is the trap one step further in. On
2026-09-23 a live scrape of 20 m FT8 showed Japan reaching EM/FN/FM -- the US east
coast, 11 000 km -- but those senders run real antennas. JA1CALL is a centre-coil
loaded whip, so their footprint is an upper bound on Japan's propagation and says
nothing about ours. **The only instrument that measures our antenna is our antenna.**

So: transmit a real FT8 CQ, let the world's receivers report it, and read our own
footprint back out of PSKReporter.

Why FT8 is the right probe, and why the comparison is fair:

* it is decoded by thousands of always-on receivers that upload spots automatically,
  which is a fan-out no sounding roster can buy; and
* **its PAPR is 3.02 dB against our ladder's 3.05-3.09 dB** (measured, rung 7 and
  rung 4). Constant-envelope GFSK and our split-baud waveform load the PA almost
  identically, so at the same ``--tx-peak`` and the same ``RFPOWER`` the probe
  radiates the average power the ladder does. The footprint transfers.

We do not re-implement FT8. ``ft8code`` -- WSJT-X's reference encoder -- produces the
79 channel symbols; this module renders only the waveform, transcribed from WSJT-X's
``lib/gen_ft8wave.f90`` (GFSK, BT=2.0, modulation index h=1). The renderer is gated
on WSJT-X's own decoder reading our audio back (``--self-test``), per the standing
rule that a harness which has not decoded a known-good input is not evidence.

Keying goes through the station interlock in `run_active_sounding` -- dial commanded
and read back, band plan checked on the read-back, PTT watchdog, meters sampled --
because every keying path in this project does (`docs/design.md`, and the 14.050
incident in the devlog).

    python scripts/ft8_probe.py --self-test
    python scripts/ft8_probe.py --scrape-only --since 3600
    python scripts/ft8_probe.py --cycles 3 --rf-power 0.8 --i-have-the-owner-gate
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.special import erf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from radio.station_env import (  # noqa: E402
    load_dotenv, station_default, station_default_int)

FT8CODE_CANDIDATES = (
    "/Applications/wsjtx.app/Contents/MacOS/ft8code",
    "/usr/local/bin/ft8code",
    "ft8code",
)
JT9_CANDIDATES = (
    "/Applications/wsjtx.app/Contents/MacOS/jt9",
    "/usr/local/bin/jt9",
    "jt9",
)

NSYM = 79
NSYM_DATA = 58
SLOT_S = 15.0
#: WSJT-X starts its transmission 0.5 s after the slot boundary, and its decoder
#: reports DT relative to that. Verified 2026-09-23: rendering at +0.0 s decodes
#: at DT -0.5, at +0.5 s it decodes at DT 0.0.
TX_OFFSET_S = 0.5
BAUD = 6.25
TONE_SPACING_HZ = BAUD                     # modulation index h = 1
AUDIO_TONE_HZ = 1500.0
#: 8 tones at 6.25 Hz plus GFSK skirts. Two orders of magnitude inside every
#: amateur data segment, but the interlock is told the truth rather than our
#: ladder's 2648 Hz, which would be a false declaration in the safe direction.
FT8_EMISSION_HZ = 50.0

COSTAS = np.array([3, 1, 4, 0, 6, 5, 2])
SYNC_AT = (0, 36, 72)

#: The FT8 calling frequency on each band, and the antenna each one needs.
#:
#: **One band per run, always.** This station has a single feedline and the
#: antenna is changed by hand between bands, so a probe that swept bands would
#: measure a footprint the antenna could not have produced on most of them. The
#: CLI therefore takes exactly one ``--band`` and prints the antenna it assumes
#: before it keys anything -- the operator has to be standing at the right one.
#:
#: Choosing the band IS the experiment: the footprint is a different shape on
#: each, and that shape is what tells us which paths a Fractor flight can use.
FT8_BANDS: dict[str, float] = {
    "160m": 1_840_000.0,
    "80m": 3_573_000.0,
    "40m": 7_074_000.0,
    "30m": 10_136_000.0,
    "20m": 14_074_000.0,
    "17m": 18_100_000.0,
    "15m": 21_074_000.0,
    "12m": 24_915_000.0,
    "10m": 28_074_000.0,
    "6m": 50_313_000.0,
}

def available_bands() -> dict[str, float]:
    """The bands this station may actually probe, band plan being the judge.

    `FT8_BANDS` is a fact about FT8 and is the same everywhere; which of them this
    licence permits is a separate question, and `radio.band_plan` answers it.
    Deriving the CLI's choices from the guard rather than hand-maintaining a
    second list is what keeps the two from drifting -- the failure mode being a
    dial that is legal in one table and refused in the other, at the radio, at night.

    Measured consequence, 2026-09-23: **12 m is excluded.** JARL's 24 MHz
    CW-exclusive segment runs to 24.920, so the world-standard 12 m FT8 frequency
    at 24.915 is inside it and this station cannot key FT8 there at all.
    """
    from radio.band_plan import check_transmit, declared_jurisdiction
    return {b: hz for b, hz in FT8_BANDS.items()
            if not check_transmit(hz, FT8_EMISSION_HZ, FT8_EMISSION_HZ,
                                  emission_mode="FT8", jurisdiction=declared_jurisdiction())}


def band_refusals() -> dict[str, list[str]]:
    """Why each unavailable band is unavailable -- shown rather than swallowed."""
    from radio.band_plan import check_transmit, declared_jurisdiction
    out = {}
    for b, hz in FT8_BANDS.items():
        problems = check_transmit(hz, FT8_EMISSION_HZ, FT8_EMISSION_HZ,
                                  emission_mode="FT8", jurisdiction=declared_jurisdiction())
        if problems:
            out[b] = problems
    return out


#: The dial a Fractor flight uses on each band, for the hand-off after a probe.
#: Only bands the sounding campaign has an agreed dial for appear here.
FRACTOR_DIAL: dict[str, float] = {
    "20m": 14_118_000.0,
    # 40 m uses the ALTERNATE channel, not the primary 7.040. The primary puts the
    # emission top 2.0 kHz below the FT4 sub-band at 7.045, and IMD3 at -25...-35 dBc
    # reaches past the -26 dB width (A1), so that margin is thinner than it reads.
    # 7.055 doubles it to 4.0 kHz and keeps 14 kHz to FT8. Owner call, 2026-09-23.
    "40m": 7_055_000.0,
}

PSKREPORTER_URL = "https://retrieve.pskreporter.info/query"
#: PSKReporter asks for no more than one query per callsign per 5 minutes, and
#: receivers batch their uploads on roughly that period anyway -- querying sooner
#: reads an empty window and calls it a dead path.
PSK_MIN_INTERVAL_S = 300.0


# --------------------------------------------------------------------------- encode

def _tool(candidates: tuple[str, ...], what: str) -> str:
    for path in candidates:
        try:
            subprocess.run([path], capture_output=True, timeout=20)
            return path
        except (OSError, subprocess.SubprocessError):
            continue
    raise RuntimeError(
        f"{what} not found. It ships with WSJT-X; install WSJT-X or pass its path. "
        f"Looked in: {', '.join(candidates)}")


def channel_symbols(message: str) -> np.ndarray:
    """The 79 FT8 channel tones for `message`, from WSJT-X's reference encoder.

    Source encoding, the 14-bit CRC and the (174,91) LDPC all happen inside
    ``ft8code``. Re-implementing them here would put a second, unvalidated FT8
    encoder in a repo whose whole point is measuring a *different* waveform.
    """
    out = subprocess.run([_tool(FT8CODE_CANDIDATES, "ft8code"), message],
                         capture_output=True, text=True, check=True).stdout
    if "Channel symbols" not in out:
        raise RuntimeError(f"ft8code did not encode {message!r}:\n{out}")
    block = out.split("Channel symbols")[1].split("\n", 1)[1]
    digits = re.sub(r"[^0-7]", "", block)
    if len(digits) != NSYM:
        raise RuntimeError(f"expected {NSYM} channel symbols, parsed {len(digits)}")
    tones = np.array([int(c) for c in digits], dtype=int)
    for off in SYNC_AT:
        if not np.array_equal(tones[off:off + 7], COSTAS):
            raise RuntimeError(
                f"Costas sync array missing at symbol {off} (got {tones[off:off+7]}); "
                f"ft8code's output format has changed and the parse is wrong")
    return tones


def _gfsk_pulse(bt: float, t: np.ndarray) -> np.ndarray:
    """WSJT-X's ``gfsk_pulse``: a Gaussian-filtered rectangle, 3 symbols long."""
    c = np.pi * np.sqrt(2.0 / np.log(2.0)) * bt
    return (erf(c * (t + 0.5)) - erf(c * (t - 0.5))) / 2.0


def render(tones: np.ndarray, fs: float = 48000.0, f0: float = AUDIO_TONE_HZ,
           bt: float = 2.0, hmod: float = 1.0) -> np.ndarray:
    """GFSK audio for `tones`, transcribed from WSJT-X ``lib/gen_ft8wave.f90``.

    Phase is continuous and the instantaneous frequency is the tone sequence
    convolved with a 3-symbol Gaussian pulse, so the emission is the ~50 Hz one
    FT8 receivers are matched to rather than the splattered comb a hard-keyed
    8-FSK would put on the band.
    """
    if fs % BAUD:
        raise ValueError(f"fs={fs} is not an integer number of samples per symbol")
    nsps = int(round(fs / BAUD))
    nsym = len(tones)
    pulse = _gfsk_pulse(bt, (np.arange(3 * nsps) - 1.5 * nsps) / nsps)

    dphi_peak = 2 * np.pi * hmod / nsps
    dphi = np.zeros((nsym + 2) * nsps)
    for j, tone in enumerate(tones):
        dphi[j * nsps: j * nsps + 3 * nsps] += dphi_peak * pulse * tone
    # ramp-up and ramp-down symbols repeat the first and last tone
    dphi[:nsps] += dphi_peak * tones[0] * pulse[nsps:2 * nsps]
    dphi[(nsym + 1) * nsps:(nsym + 2) * nsps] += dphi_peak * tones[-1] * pulse[:nsps]
    dphi += 2 * np.pi * f0 / fs

    nwave = nsym * nsps
    phi = np.concatenate(([0.0], np.cumsum(dphi[nsps:nsps + nwave])[:-1]))
    wave = np.sin(phi)

    nramp = nsps // 8
    ramp = (1.0 - np.cos(2 * np.pi * np.arange(nramp) / (2 * nramp))) / 2.0
    wave[:nramp] *= ramp
    wave[-nramp:] *= ramp[::-1]
    return wave


def transmission_s() -> float:
    """12.64 s -- the keyed span of one FT8 transmission."""
    return NSYM / BAUD


# ----------------------------------------------------------------------- self-test

def self_test(message: str, tmpdir: Path) -> dict:
    """Render `message` and require WSJT-X's own decoder to read it back.

    The standing rule is that a harness which has not decoded a known-good input
    is not evidence. Here the input is ours and the decoder is the incumbent's,
    which is the strongest form available: if `jt9` reads our audio, every FT8
    receiver on the band will too.
    """
    import scipy.io.wavfile as wavfile

    tmpdir.mkdir(parents=True, exist_ok=True)
    tones = channel_symbols(message)
    fs = 12000.0                                  # jt9 reads 12 kHz mono
    wave = render(tones, fs=fs)
    slot = np.zeros(int(SLOT_S * fs))
    start = int(TX_OFFSET_S * fs)
    slot[start:start + wave.size] = wave * 0.5

    # jt9 takes the UTC stamp from the filename, so it has to look like a slot.
    path = tmpdir / "260923_0000.wav"
    wavfile.write(path, int(fs), (slot * 32767).astype(np.int16))
    # `cwd=tmpdir`: jt9 writes `decoded.txt`, `jt9_wisdom.dat` and `timer.out` into
    # whatever directory it runs from, and running the self-test from the repo root
    # dropped all three there (2026-09-23). A gate that pollutes the tree it is
    # guarding is a gate people switch off.
    out = subprocess.run([_tool(JT9_CANDIDATES, "jt9"), "-8", "-d", "3", path.name],
                         capture_output=True, text=True, timeout=120,
                         cwd=str(tmpdir)).stdout

    decoded = None
    for line in out.splitlines():
        if message.split()[1] in line:
            decoded = line.strip()
            break
    papr = float(10 * np.log10((wave ** 2).max() / (wave ** 2).mean()))
    result = {"message": message, "decoded": decoded, "papr_db": round(papr, 2),
              "keyed_s": round(transmission_s(), 3), "raw": out.strip()}
    if decoded is None:
        raise RuntimeError(
            f"jt9 did not decode our own rendered {message!r}. The renderer is "
            f"wrong and nothing may be keyed with it.\n{out}")
    return result


# ---------------------------------------------------------------------- pskreporter

def scrape(callsign: str, since_s: int = 3600, contact: str = "") -> list[dict]:
    """Reception reports for `callsign` over the last `since_s` seconds.

    Returns one dict per report with the receiver's callsign, grid, distance-bearing
    inputs and the SNR it decoded us at. An empty list means *nobody reported us*,
    which on a live band is itself the measurement.
    """
    params = {"senderCallsign": callsign, "flowStartSeconds": -int(abs(since_s)),
              "rronly": "1", "nolocator": "0"}
    if contact:
        params["appcontact"] = contact
    url = f"{PSKREPORTER_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "fractor-sounding/0.1"})
    with urllib.request.urlopen(req, timeout=60) as fh:
        xml = fh.read().decode("utf-8", "replace")

    reports = []
    for chunk in re.findall(r"<receptionReport ([^/]+)/>", xml):
        a = dict(re.findall(r'(\w+)="([^"]*)"', chunk))
        reports.append({
            "rx_call": a.get("receiverCallsign", ""),
            "rx_grid": a.get("receiverLocator", ""),
            "snr_db": int(a["sNR"]) if a.get("sNR", "").lstrip("-").isdigit() else None,
            "freq_hz": int(a["frequency"]) if a.get("frequency", "").isdigit() else None,
            "mode": a.get("mode", ""),
            "utc": datetime.fromtimestamp(int(a.get("flowStartSeconds", 0)),
                                          timezone.utc).isoformat(timespec="seconds"),
        })
    return reports


def grid_to_latlon(grid: str) -> tuple[float, float] | None:
    """Maidenhead centre, to the precision the locator actually carries."""
    g = (grid or "").strip().upper()
    if len(g) < 4 or not g[:2].isalpha() or not g[2:4].isdigit():
        return None
    lon = (ord(g[0]) - 65) * 20.0 - 180.0 + int(g[2]) * 2.0
    lat = (ord(g[1]) - 65) * 10.0 - 90.0 + int(g[3]) * 1.0
    if len(g) >= 6 and g[4:6].isalpha():
        lon += (ord(g[4]) - 65) * (2.0 / 24) + (1.0 / 24)
        lat += (ord(g[5]) - 65) * (1.0 / 24) + (0.5 / 24)
    else:
        lon += 1.0
        lat += 0.5
    return lat, lon


def great_circle_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    p1, p2 = np.radians(a[0]), np.radians(b[0])
    dl = np.radians(b[1] - a[1])
    return float(6371.0 * np.arccos(np.clip(
        np.sin(p1) * np.sin(p2) + np.cos(p1) * np.cos(p2) * np.cos(dl), -1, 1)))


# ------------------------------------------------------------------------ transmit

def wait_for_slot(parity: int | None = 0, offset_s: float = TX_OFFSET_S) -> float:
    """Block until the start of the next FT8 transmit slot, and return its UTC epoch.

    FT8 divides UTC into 15 s slots and transmits in the first 12.64 s of one,
    starting `offset_s` in. A probe that keys off-slot is not decoded by anything
    and measures nothing, so this is load-bearing rather than cosmetic.

    `parity` picks even (0) or odd (1) slots within each 30 s period so the other
    slot stays clear -- we are putting a real CQ on a shared calling frequency and
    somebody may answer it.
    """
    while True:
        now = time.time()
        slot_index = int(now // SLOT_S) + 1
        boundary = slot_index * SLOT_S
        if parity is None or slot_index % 2 == parity:
            delay = boundary + offset_s - time.time()
            if delay > 0.05:
                time.sleep(delay)
                return boundary
        time.sleep(min(0.2, max(0.0, boundary - time.time())))


def transmit(args, message: str) -> list[dict]:
    """Key `args.cycles` FT8 transmissions through the station interlock.

    Everything about how the radio is opened, tuned, verified and un-keyed is
    `run_active_sounding`'s -- dial commanded and read back, band plan checked on
    the read-back value, PTT watchdog sized to the key-down, meters sampled while
    audio plays. This function only decides *what* and *when*.
    """
    from run_active_sounding import (_key_and_play, _open_radio, _unkey,
                                     set_power_and_verify, summarise_meters)

    tones = channel_symbols(message)
    fs = 48000.0
    audio = render(tones, fs=fs) * args.tx_peak
    keyed = transmission_s()
    max_key_s = keyed * 1.5 + 5.0

    print(f"FT8 probe: {message!r}  {args.cycles} transmissions")
    print(f"  band       {args.band or '(explicit dial)'}  -- "
          f"CHECK THE ANTENNA IS THE ONE FOR THIS BAND")
    print(f"  dial       {args.freq_hz / 1e6:.6f} MHz")
    print(f"  keyed      {keyed:.2f} s per cycle, "
          f"watchdog un-keys at {max_key_s:.1f} s")
    print(f"  audio peak {args.tx_peak:.3f}   PAPR "
          f"{10 * np.log10((audio ** 2).max() / (audio ** 2).mean()):.2f} dB")
    print(f"  emission   {FT8_EMISSION_HZ:.0f} Hz declared to the band-plan check")

    # What the interlock is told about this emission. `radio.band_plan` permits
    # the FT8 sub-band only for a signal narrow enough to actually be FT8, so
    # these two are what let the probe key 14.074 at all -- and what stop the
    # ladder's 2648 Hz waveform doing the same.
    args.emission_mode = "FT8"
    args.emission_obw_hz = FT8_EMISSION_HZ
    args.max_obw_hz = FT8_EMISSION_HZ
    rig, dev = _open_radio(args, max_key_s=max_key_s)
    rows: list[dict] = []
    try:
        if args.rf_power is not None:
            set_power_and_verify(rig, args.rf_power)
        for i in range(args.cycles):
            boundary = wait_for_slot(parity=args.slot_parity)
            stamp = datetime.fromtimestamp(boundary, timezone.utc)
            meters: list[dict] = []
            t0 = time.time()
            _key_and_play(rig, dev, audio, fs=fs, meters=meters)
            summary = summarise_meters(meters)
            rows.append({"cycle": i + 1, "utc": stamp.isoformat(timespec="seconds"),
                         "keyed_s": round(time.time() - t0, 2), **summary})
            w = summary.get("watts_mean")
            print(f"  [{i + 1}/{args.cycles}] {stamp:%H:%M:%S}Z  "
                  f"{rows[-1]['keyed_s']:.1f} s  "
                  f"{('%.1f W mean, %.1f W peak' % (w, summary['watts_peak'])) if w else 'no power meter'}"
                  f"  ALC {summary.get('alc_mean', float('nan')):.3f}", flush=True)
    finally:
        try:
            _unkey(rig)
        finally:
            for obj in (dev, rig):
                try:
                    obj.close()
                except Exception:                                   # noqa: BLE001
                    pass
    return rows


# ----------------------------------------------------------------------------- cli

def _report_table(reports: list[dict], home: tuple[float, float]) -> list[dict]:
    seen: dict[str, dict] = {}
    for r in reports:
        pos = grid_to_latlon(r["rx_grid"])
        if pos is None:
            continue
        r = dict(r, km=great_circle_km(home, pos), lat=pos[0], lon=pos[1],
                 field=r["rx_grid"][:2].upper())
        best = seen.get(r["rx_call"])
        if best is None or (r["snr_db"] if r["snr_db"] is not None else -99) > \
                           (best["snr_db"] if best["snr_db"] is not None else -99):
            seen[r["rx_call"]] = r
    return sorted(seen.values(), key=lambda r: -r["km"])


def main(argv: list[str] | None = None) -> int:
    # Station wiring, callsign and grid come from the git-ignored `.env` exactly as
    # they do for `run_active_sounding` -- the probe must open the same radio the
    # flights do, or the footprint it measures is not the one we fly.
    load_dotenv()

    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--call", default=station_default("FRACTOR_CALLSIGN"),
                   help="our callsign ($FRACTOR_CALLSIGN)")
    p.add_argument("--grid", default=station_default("FRACTOR_GRID") or None,
                   help="our Maidenhead locator ($FRACTOR_GRID). The CQ carries the "
                        "first 4 characters, which is what an FT8 standard message "
                        "holds; distances are computed from the full locator")
    usable = available_bands()
    p.add_argument("--band", choices=sorted(usable, key=lambda b: usable[b]),
                   default=None,
                   help="the ONE band to probe. The antenna is changed by hand "
                        "between bands, so a run covers exactly one. Choices are "
                        "the bands the band plan permits FT8 on; --list-bands "
                        "shows the rest and why.")
    p.add_argument("--list-bands", action="store_true",
                   help="print the probe-able bands and why the others are not")
    p.add_argument("--freq-hz", type=float, default=None,
                   help="override the dial --band implies; rarely wanted")
    p.add_argument("--cycles", type=int, default=3, help="number of transmissions")
    p.add_argument("--slot-parity", type=int, default=0, choices=(0, 1),
                   help="transmit on even (0) or odd (1) slots, leaving the other free")
    p.add_argument("--tx-peak", type=float, default=0.11,
                   help="audio peak; 0.11 is the measured clean point below the ALC knee")
    p.add_argument("--rf-power", type=float, default=None,
                   help="PA output as a fraction of rating, commanded and read back")
    p.add_argument("--self-test", action="store_true",
                   help="render and decode with WSJT-X's jt9, then exit")
    p.add_argument("--scrape-only", action="store_true",
                   help="query PSKReporter without transmitting")
    p.add_argument("--since", type=int, default=1800,
                   help="scrape window, seconds back from now")
    p.add_argument("--scrape-after", type=float, default=PSK_MIN_INTERVAL_S,
                   help="seconds to wait after the last transmission before scraping")
    p.add_argument("--contact", default="", help="appcontact for PSKReporter")
    p.add_argument("--out", default="results/ft8_probe",
                   help="directory for the probe record")
    p.add_argument("--i-have-the-owner-gate", action="store_true",
                   help="record that the owner took the gate for this transmission")
    # station wiring, mirrored from run_active_sounding
    p.add_argument("--rig-model", default=station_default("FRACTOR_RIG_MODEL") or "2")
    p.add_argument("--rig-port", default=station_default("FRACTOR_RIG_PORT"))
    p.add_argument("--rig-baud", type=int,
                   default=station_default_int("FRACTOR_RIG_BAUD", 19200))
    p.add_argument("--ptt-type", default=None)
    p.add_argument("--ptt-port", default=station_default("FRACTOR_PTT_PORT"))
    p.add_argument("--civaddr", default=None)
    p.add_argument("--audio-device", default=station_default("FRACTOR_AUDIO_DEVICE"))
    p.add_argument("--max-obw-hz", type=float, default=FT8_EMISSION_HZ)
    args = p.parse_args(argv)

    if args.list_bands:
        print("bands this station may probe with FT8:")
        for b, hz in sorted(usable.items(), key=lambda kv: kv[1]):
            print(f"  {b:<5} {hz / 1e6:9.4f} MHz")
        refused = band_refusals()
        if refused:
            print("\nnot available to this licence:")
            for b, why in sorted(refused.items(), key=lambda kv: FT8_BANDS[kv[0]]):
                print(f"  {b:<5} {FT8_BANDS[b] / 1e6:9.4f} MHz -- {why[0]}")
        return 0

    if args.band and args.freq_hz:
        raise SystemExit("give --band or --freq-hz, not both: the band table is "
                         "there so the dial and the antenna cannot disagree.")
    if not (args.scrape_only or args.self_test) and not args.band and not args.freq_hz:
        raise SystemExit(
            "which band? Pass --band (" + ", ".join(
                sorted(usable, key=lambda b: usable[b])) + ").\n"
            "    One band per run -- the antenna is changed by hand between them, "
            "so a footprint is only meaningful for the band it was measured on.")
    if args.band:
        args.freq_hz = usable[args.band]

    if not args.call or not args.grid:
        raise SystemExit(
            "no callsign or grid. Set FRACTOR_CALLSIGN and FRACTOR_GRID in .env, "
            "or pass --call/--grid. We are putting a real CQ on a shared calling "
            "frequency and it must identify the station transmitting it.")
    scratch = Path(args.out)
    # The CQ carries 4 characters because that is what an FT8 standard message
    # holds; every DISTANCE is computed from the full locator.
    #
    # They were the same value until 2026-09-23 and the error was invisible at DX
    # and gross locally: PM95's field centre is (35.50, 139.00) against PM95tq's
    # (35.69, 139.62), ~60 km away. On an 8884 km path that is 0.7%; on the short
    # paths this probe exists to find, it printed 64 km and 75 km for receivers
    # 15-24 km away -- and those were the spots used to argue a local path could
    # carry a coherent rung.
    message = f"CQ {args.call} {args.grid[:4].upper()}"

    if args.self_test:
        r = self_test(message, scratch / "selftest")
        print(f"rendered {message!r}: {r['keyed_s']} s keyed, PAPR {r['papr_db']} dB")
        print(f"jt9 decoded it back: {r['decoded']}")
        return 0

    home = grid_to_latlon(args.grid)
    if home is None:
        raise SystemExit(f"--grid {args.grid!r} is not a Maidenhead locator")
    if len(args.grid) < 6:
        print(f"note: --grid {args.grid!r} is {len(args.grid)} characters, so every "
              f"distance carries up to ~70 km of grid-square error. Harmless at DX, "
              f"decisive on a short path.")

    record: dict = {"call": args.call, "grid": args.grid, "message": message,
                    "band": args.band, "freq_hz": args.freq_hz, "home": home}

    if not args.scrape_only:
        if not args.i_have_the_owner_gate:
            raise SystemExit(
                "refusing to key without --i-have-the-owner-gate.\n"
                "    This transmits a real CQ from a real callsign on a shared "
                "calling frequency; somebody may answer it.")
        # Fail before keying, not after: a renderer fault must never reach the PA.
        self_test(message, scratch / "selftest")
        print("renderer self-test passed (jt9 decoded our own audio)\n")
        record["transmissions"] = transmit(args, message)
        record["owner_gate"] = True
        print(f"\nwaiting {args.scrape_after:.0f} s for receivers to upload spots...")
        time.sleep(args.scrape_after)

    reports = scrape(args.call, since_s=args.since, contact=args.contact)
    record["reports"] = reports
    table = _report_table(reports, home)
    record["heard_by"] = table

    # Save FIRST. Everything below is presentation, and presentation must never be
    # able to destroy a measurement that cost a key-down.
    scratch.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = scratch / f"{stamp}.json"
    path.write_text(json.dumps(record, indent=2))

    print(f"\nPSKReporter: {len(reports)} reports, {len(table)} distinct receivers")
    if not table:
        print("  nobody reported us. On a live band that is the measurement: at this "
              "power and antenna the footprint is below the FT8 decode threshold.")
    else:
        print(f"  {'km':>7}  {'SNR':>4}  {'grid':<7} {'field':<5} receiver")
        for r in table:
            # PSKReporter omits sNR on some reports, and formatting None as an int
            # killed a run AFTER the radio had been keyed and BEFORE the record was
            # written -- the transmission was spent and the data thrown away
            # (2026-09-23, 86 reports lost on the 15 m probe).
            snr = f"{r['snr_db']:4d}" if r['snr_db'] is not None else "   ?"
            print(f"  {r['km']:7.0f}  {snr}  {r['rx_grid']:<7} "
                  f"{r['field']:<5} {r['rx_call']}")
        fields = sorted({r["field"] for r in table})
        print(f"\n  fields reached: {', '.join(fields)}")
        print(f"  furthest: {table[0]['rx_call']} at {table[0]['km']:.0f} km "
              f"({table[0]['snr_db']} dB)")
        anchors = ",".join(dict.fromkeys(r["rx_grid"][:4] for r in table[:12]))
        # In --scrape-only there is no band and no dial, so there is nothing to
        # suggest a search frequency with. Printing the hint is optional; crashing
        # after the record is written is not acceptable either way.
        dial = FRACTOR_DIAL.get(args.band) or args.freq_hz
        if dial:
            print(f"\n  next -- Kiwis on these proven-open paths:\n"
                  f"    python scripts/kiwi_directory.py --mirror --grid {args.grid} "
                  f"--band {int(dial)} --free-only --check \\\n"
                  f"      --near {anchors} --within 500")
        else:
            print(f"\n  next -- grids to search near: {anchors}")

    print(f"\nwrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
