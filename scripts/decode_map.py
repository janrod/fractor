"""An interactive map of every real-HF decode in the sounding corpus (`docs/reference/decode_map.html`).

Reads every ``results/active_sounding/*/decodes.json`` the way `scripts/ladder_scorecard.py` does: rungs in v5
numbering (`active_sounding_plan.v4_spec_to_v5`), each block credited to the variant it really keyed
(`active_sounding_plan.credited_key`), local receivers (the bench AirSpy) excluded, one physical receiver per label
(`run_sounding_campaign.canonical_label`). A receiver's position is the one its session's manifest recorded,
else `run_sounding_campaign.RECEIVER_POSITIONS`. Bit-exact single frames only; Chase is not counted.

The page is one self-contained HTML file: the aggregated rows and a world basemap (Natural Earth 1:110m land, public
domain, as `world-atlas` 2.0.2 TopoJSON, ISC, vendored in `scripts/data/land-110m.json`) are embedded; only Leaflet
loads from the network. No tile server: OSM's refuses a page opened from disk and CARTO's asks for a key. Evidence class `real-HF`; positions are good to ~10 km at best (`RECEIVER_POSITIONS`).

    python scripts/decode_map.py            # writes docs/reference/decode_map.html
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import math
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))

from active_sounding_plan import credited_key, load_manifest, v4_spec_to_v5  # noqa: E402
from run_sounding_campaign import RECEIVER_POSITIONS, canonical_label  # noqa: E402

#: The station (JA1CALL, PM95tq), as `ladder_scorecard.HOME`.
HOME = (35.69, 139.62)

BANDS = ((1.8, 2.0, "160m"), (3.5, 4.0, "80m"), (7.0, 7.3, "40m"), (10.1, 10.15, "30m"), (14.0, 14.35, "20m"),
         (18.068, 18.168, "17m"), (21.0, 21.45, "15m"), (24.89, 24.99, "12m"), (28.0, 29.7, "10m"),
         (50.0, 54.0, "6m"))


def band_of(freq_hz) -> str:
    """The amateur band a dial lies in, or ``"?"``."""
    try:
        mhz = float(freq_hz) / 1e6
    except (TypeError, ValueError):
        return "?"
    return next((b for lo, hi, b in BANDS if lo <= mhz < hi), "?")


def great_circle_km(a, b) -> float:
    p1, l1, p2, l2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def great_circle_path(a, b, n: int = 48) -> list[tuple[float, float]]:
    """``n + 1`` points along the great circle from ``a`` to ``b`` (lat, lon in degrees), longitudes unwrapped so
    a path across the antimeridian draws as one line."""
    p1, l1, p2, l2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    v1 = (math.cos(p1) * math.cos(l1), math.cos(p1) * math.sin(l1), math.sin(p1))
    v2 = (math.cos(p2) * math.cos(l2), math.cos(p2) * math.sin(l2), math.sin(p2))
    om = math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(v1, v2)))))
    pts, prev = [], None
    for i in range(n + 1):
        t = i / n
        if om < 1e-9:
            w1, w2 = 1 - t, t
        else:
            w1, w2 = math.sin((1 - t) * om) / math.sin(om), math.sin(t * om) / math.sin(om)
        x, y, z = (w1 * u + w2 * v for u, v in zip(v1, v2))
        lat, lon = math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))
        if prev is not None:
            while lon - prev > 180:
                lon -= 360
            while lon - prev < -180:
                lon += 360
        prev = lon
        pts.append((round(lat, 3), round(lon, 3)))
    return pts


LAND_TOPOJSON = REPO / "scripts" / "data" / "land-110m.json"


def topojson_rings(topo: dict, name: str) -> list[list[list[tuple[float, float]]]]:
    """The polygons of TopoJSON object ``name`` as lists of rings of (lat, lon) (the TopoJSON spec: quantized arcs
    are delta-encoded and scaled by ``transform``; a negative arc index ``~i`` is arc ``i`` reversed; consecutive
    arcs of a ring share their joining point). Longitudes are unwrapped along each ring, so a ring may leave
    [-180, 180]; the page draws three copies 360 degrees apart."""
    tf = topo.get("transform")
    arcs = []
    for arc in topo["arcs"]:
        pts, x, y = [], 0, 0
        for dx, dy in arc:
            if tf:
                x, y = x + dx, y + dy
                pts.append((x * tf["scale"][0] + tf["translate"][0], y * tf["scale"][1] + tf["translate"][1]))
            else:
                pts.append((dx, dy))
        arcs.append(pts)

    def ring(idx: list[int]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for i in idx:
            a = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.extend(a if not out else a[1:])
        # Unwrap longitude so a ring that crosses the antimeridian (Chukotka, Fiji) does not jump +180 -> -180:
        # Leaflet draws such a jump as a line across the whole map (seen 2026-11-07).
        pts, prev = [], None
        for lon, lat in out:
            if prev is not None:
                while lon - prev > 180:
                    lon -= 360
                while lon - prev < -180:
                    lon += 360
            prev = lon
            pts.append((round(lat, 2), round(lon, 2)))
        return pts

    def polys(g: dict) -> list:
        t = g.get("type")
        if t == "GeometryCollection":
            return [p for h in g["geometries"] for p in polys(h)]
        if t == "Polygon":
            return [[ring(r) for r in g["arcs"]]]
        if t == "MultiPolygon":
            return [[ring(r) for r in poly] for poly in g["arcs"]]
        return []

    return polys(topo["objects"][name])


def rung_info() -> dict[str, dict]:
    """Name, info rate, floor and class of every shipped rung, keyed as `credited_key` keys them."""
    from arq.rate_control import DEFAULT_LADDER
    out = {}
    for i, op in enumerate(DEFAULT_LADDER):
        robust = op.robust_config is not None
        out[str(i)] = {"name": op.name, "bps": round(float(op.info_bps), 1), "floor": float(op.snr_floor_db),
                       "family": "robust" if robust else "coherent"}
    return out


def collect(root: Path) -> dict:
    """Aggregate the corpus under ``root`` into receivers and (receiver, rung, band, date) rows."""
    rows = collections.defaultdict(lambda: {"fr": 0, "frok": 0, "blk": 0, "blkok": 0, "best": None, "deep": None,
                                            "sess": set()})
    recv: dict[str, dict] = {}
    for f in sorted(glob.glob(str(root / "*" / "decodes.json"))):
        try:
            d = json.load(open(f))
        except (OSError, ValueError):
            continue
        sd = os.path.dirname(f)
        if d.get("index_version") != 5:      # recorded before the v5 renumbering: v4 rung numbers
            for r in d.get("receivers", []):
                for b in r.get("blocks", []):
                    if "rung" in b:
                        b["rung"] = v4_spec_to_v5(b["rung"])
        try:
            man = load_manifest(os.path.join(sd, "manifest.json"))
        except (OSError, ValueError):
            man = {}
        pos = {r.get("label"): (r.get("lat"), r.get("lon")) for r in (man.get("receivers") or [])
               if isinstance(r, dict)}
        band = band_of(d.get("freq_hz") or man.get("freq_hz"))
        date = str(d.get("utc_start") or man.get("utc_start") or "")[:10]
        for r in d.get("receivers", []):
            label = str(r.get("receiver", ""))
            if not r.get("capture") or label.startswith("airspy"):
                continue
            canon = canonical_label(label)
            la, lo = pos.get(label, (None, None))
            if la is None:
                la, lo = RECEIVER_POSITIONS.get(canon, (None, None))
            if la is None:
                continue
            rx = recv.setdefault(canon, {"lat": float(la), "lon": float(lo)})
            for b in r.get("blocks", []):
                if b.get("status") not in ("decoded", "no_decode"):
                    continue
                key = credited_key(b["rung"], b)
                ft = b.get("frames_total") or b.get("repeats") or 1
                fd = len(b.get("frames_decoded") or ([] if not b.get("bit_exact") else [0]))
                x = rows[(canon, key, band, date)]
                x["fr"] += ft
                x["frok"] += fd
                x["blk"] += 1
                x["blkok"] += bool(fd)
                if fd:
                    x["sess"].add(os.path.basename(sd))
                    s = b.get("snr4k_inburst_db")
                    if s is not None and math.isfinite(s):
                        x["deep"] = s if x["deep"] is None else min(x["deep"], s)
                        x["best"] = s if x["best"] is None else max(x["best"], s)
    for canon, rx in recv.items():
        rx["km"] = round(great_circle_km(HOME, (rx["lat"], rx["lon"])))
        rx["path"] = great_circle_path(HOME, (rx["lat"], rx["lon"]))
    out_rows = [{"rx": rx, "rung": k, "band": band, "date": date, "fr": v["fr"], "frok": v["frok"],
                 "blk": v["blk"], "blkok": v["blkok"], "best": v["best"], "deep": v["deep"],
                 "sess": sorted(v["sess"])}
                for (rx, k, band, date), v in sorted(rows.items())]
    land = topojson_rings(json.loads(LAND_TOPOJSON.read_text()), "land")
    return {"home": HOME, "receivers": recv, "rows": out_rows, "rungs": rung_info(), "land": land}


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Decode Map</title>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js"></script>
<style>
:root { --bg:#fbfbfa; --fg:#1d1d1b; --muted:#6b6b66; --panel:#ffffff; --line:#e3e2dd; --sea:#dfe8ef; --land:#f4f2ec; --coast:#b9c3cb;
        --coh:#2f6fd0; --rob:#d0742f; --none:#9a9a94; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg:#161615; --fg:#ecebe6; --muted:#a3a29c; --panel:#1f1f1d; --line:#34332f; --none:#77766f;
  --sea:#13202b; --land:#2a2a27; --coast:#46505a; } }
:root[data-theme="dark"] { --bg:#161615; --fg:#ecebe6; --muted:#a3a29c; --panel:#1f1f1d; --line:#34332f; --none:#77766f;
  --sea:#13202b; --land:#2a2a27; --coast:#46505a; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:14px/1.45 system-ui, -apple-system, sans-serif; }
header { padding:12px 16px; border-bottom:1px solid var(--line); }
h1 { font-size:17px; margin:0 0 2px; }
.sub { color:var(--muted); font-size:12.5px; }
.wrap { display:grid; grid-template-columns: 300px 1fr; height: calc(100vh - 58px); }
@media (max-width: 760px) { .wrap { grid-template-columns: 1fr; grid-template-rows: auto 60vh; height:auto; } }
aside { padding:12px 16px; overflow:auto; border-right:1px solid var(--line); background:var(--panel); }
#map { height:100%; min-height:360px; background:var(--sea); }
fieldset { border:1px solid var(--line); border-radius:6px; margin:0 0 10px; padding:6px 10px 8px; }
legend { color:var(--muted); font-size:12px; padding:0 4px; }
label { display:inline-flex; align-items:center; gap:4px; margin:2px 10px 2px 0; font-size:13px; }
select { width:100%; background:var(--bg); color:var(--fg); border:1px solid var(--line); border-radius:4px; padding:3px; }
table { border-collapse:collapse; width:100%; font-size:12.5px; }
td, th { text-align:left; padding:2px 4px; border-bottom:1px solid var(--line); }
th { color:var(--muted); font-weight:500; }
.num { text-align:right; font-variant-numeric: tabular-nums; }
.key i { display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:5px; vertical-align:-1px; }
.leaflet-popup-content { font-size:12.5px; }
</style>
</head>
<body>
<header>
  <h1>Fractor: real-HF decodes</h1>
  <div class="sub">JA1CALL (PM95tq) to public KiwiSDRs, every sounding session in the corpus. Bit-exact single frames;
  generated by <code>scripts/decode_map.py</code> on __GENERATED__.</div>
</header>
<div class="wrap">
<aside>
  <fieldset><legend>Family</legend>
    <label><input type="checkbox" class="fam" value="coherent" checked> coherent</label>
    <label><input type="checkbox" class="fam" value="robust" checked> robust</label>
    <label><input type="checkbox" class="fam" value="variant" checked> flown variants</label>
  </fieldset>
  <fieldset><legend>Rung</legend><select id="rung"><option value="">all rungs</option></select></fieldset>
  <fieldset><legend>Band</legend><div id="bands"></div></fieldset>
  <fieldset><legend>Date</legend><select id="date"><option value="">all dates</option></select></fieldset>
  <fieldset><legend>Show</legend>
    <label><input type="checkbox" id="silent" checked> receivers with no decode</label>
    <label><input type="checkbox" id="paths" checked> paths</label>
  </fieldset>
  <div class="key sub"><i style="background:var(--coh)"></i>a coherent rung decoded
    &nbsp; <i style="background:var(--rob)"></i>robust only &nbsp; <i style="background:var(--none)"></i>none</div>
  <h3 style="font-size:13px;margin:12px 0 4px">Totals for the selection</h3>
  <div id="totals" class="sub"></div>
  <table id="byrung" style="margin-top:6px"></table>
</aside>
<div id="map"></div>
</div>
<script>
const DATA = __DATA__;
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const map = L.map('map', { worldCopyJump: true }).setView([10, 150], 2);
// The basemap is embedded (Natural Earth 1:110m land): no tile server. OSM's refuses a page opened from disk (403,
// no Referer) and CARTO's asks for a key (both 2026-11-07). Three copies so a Pacific path never runs off the land.
map.attributionControl.addAttribution('Land: <a href="https://www.naturalearthdata.com/">Natural Earth</a>');
for (const dx of [-360, 0, 360]) {
  DATA.land.forEach(poly => L.polygon(poly.map(ring => ring.map(([la, lo]) => [la, lo + dx])),
    { stroke: true, color: css('--coast'), weight: 0.6, fillColor: css('--land'), fillOpacity: 1, interactive: false }).addTo(map));
}
L.circleMarker(DATA.home, { radius: 7, color: '#111', weight: 2, fillColor: '#ffd23f', fillOpacity: 1 })
  .addTo(map).bindPopup('<b>JA1CALL</b><br>PM95tq, the station');
const layer = L.layerGroup().addTo(map);
const fam = k => (DATA.rungs[k] ? DATA.rungs[k].family : 'variant');
const rname = k => DATA.rungs[k] ? `rung ${k} <span style="color:var(--muted)">${DATA.rungs[k].name}</span>` : k;
const bands = [...new Set(DATA.rows.map(r => r.band))].sort();
const dates = [...new Set(DATA.rows.map(r => r.date))].sort().reverse();
document.getElementById('bands').innerHTML = bands.map(b =>
  `<label><input type="checkbox" class="band" value="${b}" checked> ${b}</label>`).join('');
const rungSel = document.getElementById('rung');
const keys = [...new Set(DATA.rows.map(r => r.rung))].sort((a, b) =>
  (isNaN(a) - isNaN(b)) || (+a - +b) || String(a).localeCompare(String(b)));
keys.forEach(k => rungSel.add(new Option(DATA.rungs[k] ? `${k}  ${DATA.rungs[k].name}` : k, k)));
const dateSel = document.getElementById('date');
dates.forEach(d => dateSel.add(new Option(d, d)));
const fmt = x => x === null || x === undefined ? '' : (x > 0 ? '+' : '') + x.toFixed(1);

function draw() {
  const fams = new Set([...document.querySelectorAll('.fam:checked')].map(e => e.value));
  const bs = new Set([...document.querySelectorAll('.band:checked')].map(e => e.value));
  const rk = rungSel.value, dt = dateSel.value;
  const silent = document.getElementById('silent').checked, paths = document.getElementById('paths').checked;
  const rows = DATA.rows.filter(r => fams.has(fam(r.rung)) && bs.has(r.band) && (!rk || r.rung === rk) && (!dt || r.date === dt));
  const per = {};
  rows.forEach(r => { const p = per[r.rx] = per[r.rx] || { fr: 0, frok: 0, coh: false, rungs: {} };
    p.fr += r.fr; p.frok += r.frok; if (r.frok && fam(r.rung) === 'coherent') p.coh = true;
    const q = p.rungs[r.rung] = p.rungs[r.rung] || { fr: 0, frok: 0, deep: null, best: null, sess: new Set(), bands: new Set() };
    q.fr += r.fr; q.frok += r.frok; r.sess.forEach(s => q.sess.add(s)); if (r.frok) q.bands.add(r.band);
    if (r.deep !== null) q.deep = q.deep === null ? r.deep : Math.min(q.deep, r.deep);
    if (r.best !== null) q.best = q.best === null ? r.best : Math.max(q.best, r.best); });
  layer.clearLayers();
  let nrx = 0, nok = 0, fr = 0, frok = 0;
  Object.entries(per).sort((a, b) => a[1].frok - b[1].frok).forEach(([name, p]) => {
    const rx = DATA.receivers[name]; nrx++; fr += p.fr; frok += p.frok; if (p.frok) nok++;
    if (!p.frok && !silent) return;
    const col = p.frok ? (p.coh ? css('--coh') : css('--rob')) : css('--none');
    if (p.frok && paths) L.polyline(rx.path, { color: col, weight: 1.4, opacity: 0.55 }).addTo(layer);
    const rows = Object.entries(p.rungs).sort((a, b) => (isNaN(a[0]) - isNaN(b[0])) || (+a[0] - +b[0]))
      .map(([k, q]) => `<tr><td>${rname(k)}</td><td class="num">${q.frok}/${q.fr}</td><td class="num">${fmt(q.deep)}</td>`
        + `<td class="num">${q.sess.size}</td><td>${[...q.bands].join(' ')}</td></tr>`).join('');
    const html = `<b>${name}</b> &middot; ${rx.km} km<br>${p.frok}/${p.fr} frames bit-exact`
      + `<table><tr><th>rung</th><th class="num">frames</th><th class="num">deepest dB@4k</th><th class="num">sessions</th><th>bands</th></tr>${rows}</table>`;
    const r = p.frok ? 4 + Math.min(10, Math.sqrt(p.frok)) : 3.5;
    for (const dx of [-360, 0, 360]) {
      L.circleMarker([rx.lat, rx.lon + dx], { radius: r, color: col, weight: 1, fillColor: col, fillOpacity: p.frok ? 0.85 : 0.35 })
        .addTo(layer).bindPopup(html, { maxWidth: 460 });
    }
  });
  document.getElementById('totals').textContent =
    `${nok} of ${nrx} receivers decoded at least one frame; ${frok} of ${fr} frames bit-exact.`;
  const byr = {};
  rows.forEach(r => { const q = byr[r.rung] = byr[r.rung] || { fr: 0, frok: 0, rx: new Set(), sess: new Set() };
    q.fr += r.fr; q.frok += r.frok; if (r.frok) { q.rx.add(r.rx); r.sess.forEach(s => q.sess.add(s)); } });
  document.getElementById('byrung').innerHTML = '<tr><th>rung</th><th class="num">frames</th><th class="num">rx</th><th class="num">sess</th></tr>'
    + Object.entries(byr).sort((a, b) => (isNaN(a[0]) - isNaN(b[0])) || (+a[0] - +b[0]))
      .map(([k, q]) => `<tr><td>${k}</td><td class="num">${q.frok}/${q.fr}</td><td class="num">${q.rx.size}</td><td class="num">${q.sess.size}</td></tr>`).join('');
}
document.querySelectorAll('input, select').forEach(e => e.addEventListener('change', draw));
draw();
</script>
</body>
</html>
"""


def render(data: dict, generated: str) -> str:
    """The page with ``data`` embedded (``</`` escaped so no row can close the script)."""
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    return PAGE.replace("__DATA__", blob).replace("__GENERATED__", generated)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(REPO / "results" / "active_sounding"))
    ap.add_argument("--out", default=str(REPO / "docs" / "reference" / "decode_map.html"))
    args = ap.parse_args(argv)
    data = collect(Path(args.root))
    import datetime as dt
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    Path(args.out).write_text(render(data, stamp))
    n_ok = len({r["rx"] for r in data["rows"] if r["frok"]})
    print(f"wrote {args.out}: {len(data['receivers'])} receivers ({n_ok} with a decode), {len(data['rows'])} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
