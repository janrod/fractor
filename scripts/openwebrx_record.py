#!/usr/bin/env python3
"""Record USB audio from a public OpenWebRX receiver to a 12 kHz mono WAV (instrument).

Why: KiwiSDRs measured 10-23 dB below real stations hearing the same FT8 CQ (2026-10-08,
`results/sky_2026-10-07/ft8_kiwi_cal/`), and the SpyServer directories were down. OpenWebRX
(receiverbook.de lists ~450) is the other scriptable public receiver class; this records it so
one FT8 transmission can be scored three ways: PSKReporter spotters, a KiwiSDR, an OpenWebRX.

Protocol (OpenWebRX 1.x / OpenWebRX+, as its own browser client speaks it): a websocket at
``/ws/``; the client announces itself, sets the output rate, picks the profile whose band covers
the frequency, starts the DSP and sets USB with the demodulator ``offset_freq`` so the USB dial
lands on ``--freq-hz``. Audio arrives as binary frames of type 2; with the server's default
``audio_compression: adpcm`` it is IMA ADPCM with an in-band ``SYNC`` word, decoded here exactly
as ``ImaAdpcmCodec.decodeWithSync`` does in the browser.

The file name carries the UTC start (``YYYYmmddTHHMMSSZ``), as kiwirecorder's does, so slot-aligned
FT8 decoding (``jt9``) and the sounding decoder can find a given instant. Receive only.

    python scripts/openwebrx_record.py --url https://sdr.dyne.family/ --list
    python scripts/openwebrx_record.py --url https://sdr.dyne.family/ --freq-hz 28074000 --seconds 90 --out-dir d/
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import ssl
import sys
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly

STEP = [7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60,
        66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371,
        408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707,
        1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484,
        7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385,
        24623, 27086, 29794, 32767]
INDEX_ADJ = [-1, -1, -1, -1, 2, 4, 6, 8]


class ImaAdpcmSync:
    """IMA ADPCM with OpenWebRX's in-band sync (``SYNC`` + int16 stepIndex + int16 predictor,
    then 1000 data bytes), a line-for-line port of the browser's ``decodeWithSync``."""

    def __init__(self):
        self.phase, self.matched, self.sbuf, self.counter = 0, 0, bytearray(), 0
        self.step_index, self.predictor = 0, 0

    def _nibble(self, n: int) -> int:
        step = STEP[self.step_index]
        diff = step >> 3
        if n & 1: diff += step >> 2
        if n & 2: diff += step >> 1
        if n & 4: diff += step
        if n & 8: diff = -diff
        self.predictor = max(-32768, min(32767, self.predictor + diff))
        self.step_index = max(0, min(88, self.step_index + INDEX_ADJ[n & 7]))
        return self.predictor

    def decode(self, data: bytes) -> list[int]:
        out, i = [], 0
        while i < len(data):
            if self.phase == 0:
                if data[i] != b"SYNC"[self.matched]:
                    self.matched = 0
                    if data[i] == ord("S"):
                        self.matched = 1
                else:
                    self.matched += 1
                i += 1
                if self.matched == 4:
                    self.phase, self.sbuf = 1, bytearray()
            elif self.phase == 1:
                self.sbuf.append(data[i]); i += 1
                if len(self.sbuf) == 4:
                    si, pr = np.frombuffer(bytes(self.sbuf), dtype="<i2")
                    self.step_index, self.predictor = int(si), int(pr)
                    self.counter, self.phase, self.matched = 1000, 2, 0
            else:
                while i < len(data):
                    b = data[i]; i += 1
                    out.append(self._nibble(b & 0x0F)); out.append(self._nibble(b >> 4))
                    self.counter -= 1
                    if self.counter == 0:
                        self.phase = 0
                        break
        return out


def ws_url(url: str) -> str:
    u = url.rstrip("/")
    return ("wss://" + u[len("https://"):] if u.startswith("https://")
            else "ws://" + u[len("http://"):] if u.startswith("http://") else "ws://" + u) + "/ws/"


async def run(url: str, freq_hz: float | None, seconds: float, out_dir: Path | None,
              list_only: bool, profile: str | None = None) -> int:
    import websockets
    ctx = ssl.create_default_context() if url.startswith("https") else None
    # ping_interval=None: these servers do not answer websocket pings, and the library's default
    # (20 s ping, 20 s timeout) killed every recording at ~40 s (2026-10-08, first three-way run).
    async with websockets.connect(ws_url(url), ssl=ctx, max_size=None, open_timeout=20,
                                  ping_interval=None,
                                  user_agent_header="Mozilla/5.0 fractor-openwebrx-record") as ws:
        await ws.send("SERVER DE CLIENT client=openwebrx.js type=receiver")
        await ws.send(json.dumps({"type": "connectionproperties",
                                  "params": {"output_rate": 12000, "hd_output_rate": 48000}}))
        config, profiles, compression = None, None, "adpcm"
        deadline = asyncio.get_event_loop().time() + 15
        while (config is None or profiles is None) and asyncio.get_event_loop().time() < deadline:
            m = await asyncio.wait_for(ws.recv(), 15)
            if isinstance(m, str) and m.startswith("{"):
                j = json.loads(m)
                if j.get("type") == "config":
                    config = {**(config or {}), **j["value"]}
                    compression = config.get("audio_compression", compression)
                elif j.get("type") == "profiles":
                    profiles = j["value"]
        if list_only:
            print("config:", {k: config.get(k) for k in ("center_freq", "samp_rate", "sdr_id",
                                                         "profile_id", "audio_compression")} if config else None)
            for p in profiles or []:
                print("  profile", p.get("id"), "|", p.get("name"))
            return 0
        # pick the profile whose name or band covers the frequency; then confirm with its config
        # The profile is named explicitly (`--profile`, a substring of its name): matching on digits
        # picked "128-130 Airband" for 28 MHz on the first server tried.
        want = None
        for p in profiles or []:
            if profile and profile.lower() in p.get("name", "").lower():
                want = p["id"]; break
        if want and want != f"{config.get('sdr_id')}|{config.get('profile_id')}":
            await ws.send(json.dumps({"type": "selectprofile", "params": {"profile": want}}))
            t_end = asyncio.get_event_loop().time() + 10
            while asyncio.get_event_loop().time() < t_end:
                m = await asyncio.wait_for(ws.recv(), 10)
                if isinstance(m, str) and m.startswith("{"):
                    j = json.loads(m)
                    if j.get("type") == "config" and "center_freq" in j["value"]:
                        config.update(j["value"]); compression = config.get("audio_compression", compression)
                        break
        cf, sr = float(config["center_freq"]), float(config["samp_rate"])
        offset = freq_hz - cf
        if abs(offset) > sr / 2 - 3000:
            print(f"REFUSED: {freq_hz/1e6:.6f} MHz is outside the selected profile "
                  f"({cf/1e6:.4f} MHz +- {sr/2e6:.4f}); profiles: "
                  f"{[p.get('name') for p in profiles or []]}", file=sys.stderr)
            return 3
        await ws.send(json.dumps({"type": "dspcontrol", "action": "start"}))
        await ws.send(json.dumps({"type": "dspcontrol", "params": {
            "low_cut": 100, "high_cut": 3000, "offset_freq": int(round(offset)), "mod": "usb",
            "squelch_level": -150, "secondary_mod": False}}))
        codec = ImaAdpcmSync() if compression == "adpcm" else None
        t0 = dt.datetime.now(dt.timezone.utc)
        pcm: list[int] = []
        loop = asyncio.get_event_loop(); t_stop = loop.time() + seconds
        while loop.time() < t_stop:
            try:
                m = await asyncio.wait_for(ws.recv(), max(0.1, t_stop - loop.time()))
            except asyncio.TimeoutError:
                break
            except websockets.exceptions.ConnectionClosed as e:
                # keep what arrived: a recording cut short is still evidence for the slots it covers
                print(f"connection closed after {len(pcm) / 12000:.1f} s: {e}", file=sys.stderr)
                break
            if isinstance(m, bytes) and m and m[0] == 2:
                body = m[1:]
                pcm.extend(codec.decode(body) if codec else np.frombuffer(body, "<i2").tolist())
        out_rate = int(config.get("output_rate", 12000) or 12000)
    x = np.asarray(pcm, dtype=np.float64)
    if out_rate != 12000 and x.size:
        x = resample_poly(x, 12000, out_rate)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = out_dir / f"{t0.strftime('%Y%m%dT%H%M%SZ')}_{int(freq_hz)}_usb.wav"
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    wavfile.write(name, 12000, (x / peak * 20000 if peak else x).astype(np.int16))
    print(f"wrote {name}  {x.size / 12000:.1f} s  center {cf/1e6:.4f} MHz offset {offset:+.0f} Hz "
          f"compression {compression}  rms {np.sqrt(np.mean(x**2)) if x.size else 0:.1f}")
    return 0 if x.size else 4


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", required=True)
    ap.add_argument("--freq-hz", type=float, default=28074000.0, help="USB dial frequency")
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--out-dir", type=Path, default=Path("results/openwebrx"))
    ap.add_argument("--profile", default=None, help="substring of the profile name to select, e.g. 10m")
    ap.add_argument("--list", action="store_true", help="print the server's profiles and exit")
    a = ap.parse_args(argv)
    return asyncio.run(run(a.url, a.freq_hz, a.seconds, a.out_dir, a.list, a.profile))


if __name__ == "__main__":
    sys.exit(main())
