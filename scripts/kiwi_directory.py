#!/usr/bin/env python3
"""Rank public KiwiSDR receivers as sounding targets for a given station.

The instrument behind `docs/reference/prd_channel_sounding.md` §4. The public
directory at http://kiwisdr.com/public/ embeds, as HTML comments, exactly the
fields a channel-sounding campaign needs to choose targets:

    gps=(52.98, 6.49)   grid=JO32fx   gps_good=8   clk_ext_gps=0,1
    bands=0-30000000    snr=44,42     users=1/8    adc_ov=5   asl=10

Selection intent (PRD §4). **GPS lock is the criterion that matters**: a
GPS-disciplined receiver clock means a measured frequency shift is Doppler on
the path rather than the receiver's oscillator drifting, and without it the two
are inseparable — which costs us half the measurement (the per-path Doppler
shift that `channel_sim` sets to zero everywhere, `watterson.py:120`). Distance
bins are the other axis: a 200 km path is one steep hop and a 2000 km path is
two shallow ones, and they produce different delay spreads. That spread across
distance is what the fixed CCIR profiles cannot give us (`design.md` §3).

The directory sits behind a click-gate (a token header, then a cookied second
request); `--fetch` replicates it. Without `--fetch`, pass a saved copy.

    python3 scripts/kiwi_directory.py --fetch --grid PM95tq --band 14100000
    python3 scripts/kiwi_directory.py page.html --grid PM95tq --gps-only
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import math
import re
import sys
import urllib.parse
import urllib.request

DIRECTORY_URL = "http://kiwisdr.com/public/"
#: The dyatlov map-maker's mirror of the same list, regenerated every couple of
#: minutes and served as JSON with no click-gate. **Prefer it**: the gate on
#: `DIRECTORY_URL` began returning the landing page to `fetch()` some time before
#: 2026-09-23, so `--fetch` reports `entries=0` -- an empty roster that looks like
#: a dead directory rather than a failed fetch. The mirror carries every field the
#: selection needs and adds `users`/`users_max`, which the HTML comments also have
#: but which nothing here was reading.
MIRROR_URL = "http://rx.linkfanel.net/kiwisdr_com.js"
# The gate's own token, served in the landing page's script and echoed back by its
# play button. Not a secret; it exists to keep naive crawlers off the list.
GATE_HEADER = "x-kiwi-auth"
GATE_TOKEN = "d6c42e1bab015889879826f6406cd57df497f465d1d22e4d72e23b341eed3f00"

EARTH_RADIUS_KM = 6371.0

_ENTRY = re.compile(r"<div class='cl-entry[^']*'>(.*?)</div>\s*</div>", re.S)
_FIELD = re.compile(r"<!--\s*([a-z_]+)=(.*?)\s*-->", re.S)
_URL = re.compile(r"<a href='(http[^']+)' target='_blank'>")
_LATLON = re.compile(r"\(\s*([-\d.]+)\s*,\s*([-\d.]+)\s*\)")
_BANDS = re.compile(r"(\d+)-(\d+)")


def parse(html: str) -> list[dict]:
    """Extract one record per receiver from a saved directory page."""
    out: list[dict] = []
    for block in _ENTRY.findall(html):
        rx: dict = dict(_FIELD.findall(block))
        url = _URL.search(block)
        if url:
            rx["url"] = url.group(1)
        pos = _LATLON.match(rx.get("gps", ""))
        if pos:
            rx["lat"], rx["lon"] = float(pos.group(1)), float(pos.group(2))
        out.append(rx)
    return out


def fetch(url: str = DIRECTORY_URL, timeout: float = 30.0) -> str:
    """Fetch the directory, passing its click-gate.

    Two round trips, as the page's own play button does: the first carries the
    gate token and sets a cookie but returns no body, the second returns the
    list. A single token-bearing request yields the landing page, silently — so
    the caller would see zero receivers rather than an error.
    """
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [("User-Agent", "Mozilla/5.0")]
    gate = urllib.request.Request(url, headers={GATE_HEADER: GATE_TOKEN})
    opener.open(gate, timeout=timeout).read()  # noqa: S310 (fixed host)
    with opener.open(url, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("utf-8", errors="replace")


def fetch_mirror(url: str = MIRROR_URL, timeout: float = 60.0) -> list[dict]:
    """Fetch the receiver list from the JSON mirror, in `parse`'s record shape.

    The body is a JavaScript assignment whose value is a JSON array with a
    trailing comma, so it is neither valid JSON nor worth a JS parser: take the
    bracketed span and drop the trailing commas.

    Records come back with the same keys `parse` produces -- `gps`, `bands`,
    `offline`, `gps_good`, `snr`, `url` -- plus `lat`/`lon` already resolved, so
    every downstream helper works on either source unchanged.
    """
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        body = resp.read().decode("utf-8", errors="replace")
    try:
        span = body[body.index("["):body.rindex("]") + 1]
    except ValueError as e:
        raise RuntimeError(f"{url} did not return a receiver array") from e
    records = json.loads(re.sub(r",(\s*[\]}])", r"\1", span))
    out = []
    for rx in records:
        rx = dict(rx)
        pos = _LATLON.match(rx.get("gps", "") or "")
        if pos:
            rx["lat"], rx["lon"] = float(pos.group(1)), float(pos.group(2))
        out.append(rx)
    return out


def endpoint(rx: dict) -> tuple[str, int] | None:
    """The ``(host, port)`` `kiwirecorder` would connect to, or None.

    The directory publishes a browser URL, which is not the same thing. A Kiwi
    serves its WebSocket on a plain host:port; a receiver fronted by TLS or a CDN
    is reachable in a browser and **not** by the recorder.
    """
    url = (rx.get("url") or "").strip()
    if not url:
        return None
    parsed = urllib.parse.urlparse(url if "//" in url else f"http://{url}")
    if not parsed.hostname:
        return None
    return parsed.hostname, parsed.port or 8073


def responds(rx: dict, timeout: float = 6.0) -> bool:
    """Does this receiver answer a status query on the port the recorder uses?

    **This is the A2b liveness check.** A KiwiSDR that is full, restricted, or
    simply not listening on its published port does not refuse a recorder -- it
    blocks until the fan-out's timeout, and the session records that as
    "recorded nothing", which is indistinguishable from an open band that was
    silent. Asking first costs one HTTP round trip and turns a wasted key-down
    into a roster line.

    Measured 2026-09-23: `kiwi.kf7k.com` is listed live with a free channel and a
    GPS lock, sits 63 km from the furthest point our own signal reached, and
    answers only on 443 behind a CDN. It was added to the roster on the
    directory's word and came back ``SKIP (absent)`` on the air.
    """
    ep = endpoint(rx)
    if ep is None:
        return False
    host, port = ep

    # A redirect is a FAILURE here, not a success. `urllib` follows 3xx silently
    # while `kiwirecorder` does not, so a host that redirects looks perfectly
    # healthy to a naive probe and then logs "HTTP 307 redirect" forever without
    # recording a byte. Measured 2026-09-23: `21805.proxy.kiwisdr.com` sits 31 km
    # from the strongest point of our 40 m footprint, answers `/status`, reports a
    # free channel and a GPS lock, and produced no recording at all.
    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(_NoRedirect)
    try:
        req = urllib.request.Request(f"http://{host}:{port}/status",
                                     headers={"User-Agent": "Mozilla/5.0"})
        with opener.open(req, timeout=timeout) as fh:             # noqa: S310
            return b"gps" in fh.read(4096).lower()
    except Exception:                                             # noqa: BLE001
        return False


def check_all(rxs: list[dict], timeout: float = 6.0, workers: int = 16) -> list[dict]:
    """`rxs` that actually answer, probed concurrently. Order is preserved."""
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=workers) as pool:
        ok = list(pool.map(lambda r: responds(r, timeout), rxs))
    return [r for r, good in zip(rxs, ok) if good]


def free_slot(rx: dict) -> bool:
    """Is a receive channel free right now?

    A full Kiwi does not refuse a connection, it blocks forever -- which the
    fan-out records as "recorded nothing", indistinguishable from a path that was
    open and silent. Filtering on this before the roster is built is the cheap
    half of that fix.
    """
    try:
        users, umax = int(rx.get("users", 0) or 0), int(rx.get("users_max", 0) or 0)
    except ValueError:
        return True
    return umax == 0 or users < umax


def great_circle_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance in km between (lat, lon) pairs, degrees.

    Spherical earth: the path-length error against a WGS-84 geodesic is a few
    tenths of a percent, far below what a distance *bin* cares about.

    The ``atan2`` form, not the law of cosines. ``acos`` is ill-conditioned at
    both ends of this campaign's range: it NaNs on a null path unless clamped
    (the 22 km control leg) and loses precision near antipodal (the 17 753 km
    Argentina leg), where it came out ~10 cm short of a half circumference.
    ``atan2`` of the cross- and dot-products is exact at both. (PRD §5.)
    """
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlon = lon2 - lon1
    y = math.hypot(
        math.cos(lat2) * math.sin(dlon),
        math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon),
    )
    x = math.sin(lat1) * math.sin(lat2) + math.cos(lat1) * math.cos(lat2) * math.cos(dlon)
    return EARTH_RADIUS_KM * math.atan2(y, x)


def grid_to_latlon(grid: str) -> tuple[float, float]:
    """Maidenhead locator -> (lat, lon) at the centre of the square.

    4-character locators give a 1 deg x 2 deg square, 6-character ones a
    2.5' x 5' subsquare; the centre offset is half of whichever applies.
    """
    g = grid.strip()
    if len(g) < 4 or not g[0:2].isalpha() or not g[2:4].isdigit():
        raise ValueError(f"not a Maidenhead locator: {grid!r}")
    lon = (ord(g[0].upper()) - 65) * 20.0 - 180.0 + int(g[2]) * 2.0
    lat = (ord(g[1].upper()) - 65) * 10.0 - 90.0 + int(g[3]) * 1.0
    if len(g) >= 6 and g[4:6].isalpha():
        lon += (ord(g[4].lower()) - 97) * (5.0 / 60.0)
        lat += (ord(g[5].lower()) - 97) * (2.5 / 60.0)
        return lat + 1.25 / 60.0, lon + 2.5 / 60.0
    return lat + 0.5, lon + 1.0


def covers(rx: dict, hz: float) -> bool:
    """Does this receiver's tuning range include ``hz``?"""
    m = _BANDS.match(rx.get("bands", ""))
    return bool(m) and int(m.group(1)) <= hz <= int(m.group(2))


def gps_locked(rx: dict) -> bool:
    """Is the receiver's clock GPS-disciplined right now? (PRD §4.)"""
    try:
        return int(rx.get("gps_good", 0) or 0) > 0
    except ValueError:
        return False


def hf_noise_db(rx: dict) -> int:
    """The receiver's self-reported 1.8-30 MHz noise figure; 0 when unreported.

    Selection only — never a Fractor SNR. KiwiSDRs sit where people live, so a
    Kiwi's floor is not a deployed station's (PRD §8.3).
    """
    try:
        return int(rx.get("snr", "0,0").split(",")[1])
    except (ValueError, IndexError):
        return 0


def candidates(rxs: list[dict], home: tuple[float, float], hz: float,
               gps_only: bool = False, free_only: bool = False) -> list[dict]:
    """Live, positioned, band-covering receivers, each stamped with ``km``."""
    out = []
    for rx in rxs:
        if rx.get("offline") != "no" or "lat" not in rx or not covers(rx, hz):
            continue
        if gps_only and not gps_locked(rx):
            continue
        if free_only and not free_slot(rx):
            continue
        rx = dict(rx)
        rx["km"] = great_circle_km(home, (rx["lat"], rx["lon"]))
        out.append(rx)
    return out


# The legs of PRD §5: a control pair, the NVIS/one-hop/two-hop ladder, then the
# long hauls. Edges are where the *path geometry* changes, not round numbers.
DEFAULT_BINS = ((0, 100), (100, 300), (300, 800), (800, 1600), (1600, 3000),
                (3000, 5000), (5000, 6500), (6500, 8500), (8500, 12000), (12000, 20100))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("page", nargs="?", help="saved directory page (omit with --fetch)")
    ap.add_argument("--fetch", action="store_true",
                    help="fetch the live directory through its click-gate (see --mirror)")
    ap.add_argument("--mirror", action="store_true",
                    help="fetch from the JSON mirror instead; prefer this, the gate "
                         "on the HTML directory returns an empty list")
    ap.add_argument("--free-only", action="store_true",
                    help="only receivers with a channel free now (a full Kiwi blocks "
                         "forever rather than refusing)")
    ap.add_argument("--near", default="",
                    help="comma-separated Maidenhead locators -- list receivers within "
                         "--within km of any of them, instead of by distance bin. Feed "
                         "it the grids ft8_probe.py saw us reported from.")
    ap.add_argument("--within", type=float, default=600.0,
                    help="radius in km for --near (default 600)")
    ap.add_argument("--check", action="store_true",
                    help="probe each candidate's status port and list only those "
                         "that answer. A Kiwi that does not answer will HANG a "
                         "recorder rather than refuse it, and the session records "
                         "that as silence")
    ap.add_argument("--grid", help="your Maidenhead locator, e.g. PM95tq")
    ap.add_argument("--band", type=float, default=14.1e6, help="Hz (default 14.1 MHz)")
    ap.add_argument("--gps-only", action="store_true", help="GPS-disciplined receivers only")
    ap.add_argument("--top", type=int, default=6, help="receivers listed per distance bin")
    args = ap.parse_args(argv)

    if args.mirror:
        rxs = fetch_mirror()
        html = None
    elif args.fetch:
        html = fetch()
    elif args.page:
        html = open(args.page, encoding="utf-8", errors="replace").read()
    else:
        ap.error("give a saved page or --fetch")

    if html is not None:
        rxs = parse(html)
    live = [r for r in rxs if r.get("offline") == "no" and "lat" in r]
    print(f"entries={len(rxs)} live_with_position={len(live)} "
          f"gps_locked={sum(gps_locked(r) for r in live)}")
    for label, hz in (("80m", 3.6e6), ("40m", 7.1e6), ("20m", 14.1e6), ("10m", 28.5e6)):
        print(f"  covers {label}: {sum(covers(r, hz) for r in live)}")
    if not args.grid:
        return 0

    home = grid_to_latlon(args.grid)
    cand = candidates(rxs, home, args.band, gps_only=args.gps_only,
                      free_only=args.free_only)
    print(f"\n{args.grid} = ({home[0]:.2f}, {home[1]:.2f}), {args.band/1e6:.3f} MHz, "
          f"{len(cand)} candidates")

    if args.check:
        before = len(cand)
        cand = check_all(cand)
        print(f"  liveness: {len(cand)}/{before} answered on the port a recorder uses")

    if args.near:
        # Selection by measured footprint rather than by distance bin: each anchor
        # is somewhere our own signal was actually decoded, so a receiver near one
        # sits on a path we have evidence is open. Silence from it then means
        # something, which is the whole point (`ft8_probe.py`).
        anchors = []
        for g in (t.strip() for t in args.near.split(",") if t.strip()):
            try:
                anchors.append((g, grid_to_latlon(g)))
            except ValueError:
                print(f"  skipping {g!r}: not a Maidenhead locator")
        for g, pos in anchors:
            near = sorted(
                ((great_circle_km(pos, (r["lat"], r["lon"])), r) for r in cand),
                key=lambda t: t[0])
            near = [(d, r) for d, r in near if d <= args.within]
            print(f"\n== within {args.within:.0f} km of {g} "
                  f"({len(near)} rx, {sum(gps_locked(r) for _, r in near)} GPS-locked)")
            for d, r in near[:args.top]:
                limits = "LIM" if "Limits" in r.get("sdr_hw", "") else "   "
                print(f"  {d:5.0f} km from anchor  {r['km']:6.0f} km path  "
                      f"{r.get('grid', ''):<8} snr={r.get('snr', '?'):<8}"
                      f" gps={r.get('gps_good', '0'):<3}"
                      f" {r.get('users', '?')}/{r.get('users_max', '?')} {limits}"
                      f"  {r.get('url', '')}")
        return 0

    for lo, hi in DEFAULT_BINS:
        binned = sorted((r for r in cand if lo <= r["km"] < hi), key=lambda r: -hf_noise_db(r))
        if not binned:
            continue
        print(f"\n== {lo}-{hi} km: {len(binned)} rx, "
              f"{sum(gps_locked(r) for r in binned)} GPS-locked")
        for r in binned[:args.top]:
            limits = "LIM" if "Limits" in r.get("sdr_hw", "") else "   "
            print(f"  {r['km']:6.0f} km  {r.get('grid', ''):<8} snr={r.get('snr', '?'):<8}"
                  f" gps={r.get('gps_good', '0'):<3}"
                  f" {r.get('users', '?')}/{r.get('users_max', '?')} {limits}"
                  f"  {r.get('url', '')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
