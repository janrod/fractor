"""The decode map (`scripts/decode_map.py`): its geometry against the closed form, and its aggregation against a
corpus built by hand, crediting rungs the way the scorecard does."""
import json
import math

import pytest

from scripts import decode_map as dm


def test_the_path_ends_at_both_stations_and_its_length_is_the_great_circle():
    """Summing the drawn segments recovers the haversine distance; the ends are the two stations."""
    home, nz = dm.HOME, (-40.35, 175.61)
    pts = dm.great_circle_path(home, nz, n=200)
    assert pts[0] == pytest.approx(home, abs=1e-3)
    assert (pts[-1][0], pts[-1][1] % 360) == pytest.approx((nz[0], nz[1] % 360), abs=1e-3)
    length = sum(dm.great_circle_km(a, b) for a, b in zip(pts, pts[1:]))
    assert length == pytest.approx(dm.great_circle_km(home, nz), rel=1e-4)


def test_a_path_across_the_antimeridian_draws_as_one_line():
    """Tokyo to Hawaii: longitudes are unwrapped, so no segment jumps across the map."""
    pts = dm.great_circle_path(dm.HOME, (20.02, -155.67))
    assert max(abs(b[1] - a[1]) for a, b in zip(pts, pts[1:])) < 5


@pytest.mark.parametrize("hz, band", [(14_118_000, "20m"), (7_053_500, "40m"), (21_090_000, "15m"),
                                      (28_120_000, "10m"), (None, "?"), (5_000_000, "?")])
def test_band_of(hz, band):
    assert dm.band_of(hz) == band


def _session(root, name, *, v5, freq, receivers, decodes):
    d = root / name
    d.mkdir()
    (d / "manifest.json").write_text(json.dumps({
        "utc_start": "2026-11-07T11:05:01+00:00", "freq_hz": freq, "blocks": [],
        "receivers": receivers, **({"index_version": 5} if v5 else {})}))
    (d / "decodes.json").write_text(json.dumps({
        "session": name, "freq_hz": freq, "utc_start": "2026-11-07T11:05:01+00:00",
        **({"index_version": 5} if v5 else {}), "receivers": decodes}))


def test_collect_counts_frames_credits_v4_rungs_and_drops_local_receivers(tmp_path):
    """One v5 session and one v4 session: frames add per (receiver, rung); v4 rung 22 is credited to v5 rung 10
    (`active_sounding_plan.v4_spec_to_v5`); the bench AirSpy never appears; the manifest's position wins."""
    blk = lambda rung, ft, fd, snr: {"rung": rung, "status": "decoded" if fd else "no_decode", "frames_total": ft,
                                     "frames_decoded": list(range(fd)), "bit_exact": bool(fd),
                                     "snr4k_inburst_db": snr, "payload": {"m": 8}}
    _session(tmp_path, "a", v5=True, freq=14_118_000,
             receivers=[{"label": "sydney_mwrs", "lat": -33.7, "lon": 151.2}],
             decodes=[{"receiver": "sydney_mwrs", "capture": "x.wav", "blocks": [blk(14, 3, 3, -4.9), blk(13, 5, 2, 4.3)]},
                      {"receiver": "airspy12k", "capture": "y.wav", "blocks": [blk(14, 3, 3, 60.0)]}])
    _session(tmp_path, "b", v5=False, freq=7_053_500, receivers=[],
             decodes=[{"receiver": "tokyo", "capture": "z.wav", "blocks": [blk(22, 4, 1, -2.0), blk(22, 4, 0, None)]}])
    data = dm.collect(tmp_path)
    assert set(data["receivers"]) == {"sydney_mwrs", "tokyo"}
    assert data["receivers"]["sydney_mwrs"]["lat"] == -33.7          # the manifest's, not the table's
    rows = {(r["rx"], r["rung"], r["band"]): r for r in data["rows"]}
    assert rows[("sydney_mwrs", "14", "20m")]["frok"] == 3
    assert rows[("sydney_mwrs", "13", "20m")]["fr"] == 5 and rows[("sydney_mwrs", "13", "20m")]["frok"] == 2
    t = rows[("tokyo", "10", "40m")]
    assert (t["fr"], t["frok"], t["blk"], t["blkok"], t["deep"]) == (8, 1, 2, 1, -2.0)
    assert data["receivers"]["tokyo"]["km"] == round(dm.great_circle_km(dm.HOME, dm.RECEIVER_POSITIONS["tokyo"]))


def test_the_page_embeds_its_rows_so_no_row_can_close_the_script():
    html = dm.render({"home": dm.HOME, "receivers": {}, "rows": [{"rx": "</script><b>"}], "rungs": {}}, "now")
    assert html.count("</script>") == html.count("<script")         # every opened script closes once, no more
    assert "<\\/script><b>" in html


def test_the_page_needs_no_tile_server():
    """tile.openstreetmap.org answered a page opened from disk with 403 and CARTO asked for a key (2026-11-07, the
    owner's screenshots); the basemap is embedded, so the page loads only Leaflet from the network."""
    import re
    html = dm.render({"home": dm.HOME, "receivers": {}, "rows": [], "rungs": {}, "land": []}, "now")
    assert "tileLayer" not in html
    loaded = re.findall(r'<script[^>]*\bsrc="(https://[^/"]+)', html) + re.findall(r'<link[^>]*\bhref="(https://[^/"]+)', html)
    assert loaded and set(loaded) == {"https://cdnjs.cloudflare.com"}      # an <a href> is a link, not a load


def test_topojson_rings_decodes_a_quantized_delta_encoded_square():
    """A hand-built topology: two arcs make one square, the second used reversed; quantized with a transform."""
    topo = {"type": "Topology", "transform": {"scale": [0.5, 0.25], "translate": [10.0, 20.0]},
            "arcs": [[[0, 0], [4, 0], [0, 4]],          # (10,20) -> (12,20) -> (12,21)
                     [[0, 0], [0, 4], [4, 0]]],         # (10,20) -> (10,21) -> (12,21)
            "objects": {"sq": {"type": "Polygon", "arcs": [[0, ~1]]}}}
    (ring,), = dm.topojson_rings(topo, "sq")
    assert ring == [(20.0, 10.0), (20.0, 12.0), (21.0, 12.0), (21.0, 10.0), (20.0, 10.0)]     # (lat, lon), closed


def test_the_vendored_basemap_has_land_where_the_receivers_are():
    """Natural Earth 1:110m land decodes to closed rings, and Japan, Australia and New Zealand are all inside one."""
    import json
    polys = dm.topojson_rings(json.loads(dm.LAND_TOPOJSON.read_text()), "land")
    assert len(polys) > 50
    assert all(r[0][0] == r[-1][0] and (r[0][1] - r[-1][1]) % 360 == 0 for poly in polys for r in poly)   # closed
    assert all(abs(b[1] - a[1]) < 180 for poly in polys for r in poly for a, b in zip(r, r[1:]))     # no wrap jump

    def inside(pt, ring):                                   # even-odd ray cast in (lon, lat)
        y, x = pt
        c = False
        for (y1, x1), (y2, x2) in zip(ring, ring[1:]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                c = not c
        return c

    for site in [(36.0, 138.5), (-25.0, 134.0), (-38.5, 176.0)]:       # Honshu, central Australia, North Island
        assert any(inside(site, poly[0]) for poly in polys), site
