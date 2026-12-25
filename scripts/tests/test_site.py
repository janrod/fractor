"""The public site (``site/``): its data is the shipped code's, it carries no private identity, and its pages resolve.

The simulator's numbers are exported by ``scripts/site/export_site_data.py`` from the selector, the FER rows and the
modulator; these tests hold the committed export to the code and the channel model to its closed-form limits.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "site"
sys.path.insert(0, str(REPO / "scripts" / "site"))
sys.path.insert(0, str(REPO / "scripts"))

import export_site_data as ex  # noqa: E402
try:                                     # private repository only: the public snapshot drops the tool, having audited
    from make_public_snapshot import AUDIT  # noqa: E402   # its own tree when it was built
except ImportError:
    AUDIT = []

TEXT = [p for p in SITE.rglob("*") if p.is_file() and p.suffix in {".html", ".js", ".css", ".json", ".md", ""}]


def _load(name: str):
    return json.loads((SITE / "data" / name).read_text())


def test_site_data_is_the_code_s_export():
    """The committed JSON equals a fresh export: a change to the ladder, the rows or the selector must re-export."""
    fresh = ex.build()
    stale = [n for n, t in fresh.items() if (SITE / "data" / n).read_text() != t]
    assert not stale, f"re-run scripts/site/export_site_data.py: stale {stale}"


def test_selector_table_honours_calibration_and_the_doppler_gate():
    """Rung 15 only from a calibrated transmitter; rungs 0 and 15 never in limp mode; 0, 11, 15 never without Doppler."""
    sel = _load("selector.json")
    t, snr = sel["table"], sel["snr"]
    top = t["calibrated|0.1"]["choice"][snr.index(30.0)]
    assert top == 15, "a calibrated station on a quiet path at +30 dB@4k flies rung 15"
    assert 15 not in t["uncalibrated|0.1"]["choice"]
    assert not {0, 15} & set(t["limp|0.1"]["choice"])
    for mode in sel["modes"]:
        assert not {0, 11, 15} & set(t[f"{mode}|unknown"]["choice"])
    # The selector never names a rung its own price puts at zero while another is priced above zero.
    for key, row in t.items():
        for i, r in enumerate(row["choice"]):
            g = {k: v[i] for k, v in row["goodput"].items()}
            if max(g.values()) > 0:
                assert g[str(r)] > 0, (key, snr[i], r)


def test_ladder_matches_the_scorecard_floors():
    lad = {d["rung"]: d for d in _load("ladder.json")}
    assert sorted(lad) == sorted(ex.selectable_rungs())
    assert lad[15]["info_bps"] == 6750.0 and lad[15]["floor_db"] == 23.7
    assert lad[6]["floor_db"] == -22.7 and lad[6]["family"] == "robust"
    assert lad[15]["needs_calibrated_drive"] and lad[0]["needs_calibrated_family"]


def test_audio_clips_are_the_rungs_and_their_durations():
    meta = _load("audio.json")
    assert meta["fs"] == 8000
    for r in ex.selectable_rungs():
        clip = meta["clips"][str(r)]
        with wave.open(str(SITE / "data" / clip["file"])) as w:
            assert w.getframerate() == 8000 and w.getnchannels() == 1 and w.getsampwidth() == 2
            assert abs(w.getnframes() / 8000 - clip["seconds"]) < 1e-3


def test_receiver_labels_are_places_not_stations():
    """No callsign or grid locator survives in a receiver's name (the corpus labels carry some)."""
    dec = _load("decodes.json")
    for rx in dec["receivers"]:
        assert not re.search(r"(?i)\b[a-z]{1,2}\d[a-z]{1,4}\b|\b[a-r]{2}\d\d", rx["place"]), rx["place"]
    assert len(dec["receivers"]) >= 50 and sum(r[5] for r in dec["rows"]) > 1000


@pytest.mark.parametrize("pat", AUDIT)
def test_site_passes_the_public_snapshot_audit(pat):
    """Every pattern the public snapshot refuses is absent from every text file of the site."""
    for p in TEXT:
        assert not re.search(pat, p.read_text(errors="replace")), (p.relative_to(REPO), pat)


def test_pages_reference_only_files_that_exist():
    for page in SITE.glob("*.html"):
        html = page.read_text()
        for ref in re.findall(r'(?:src|href)="([^"#:]+)"', html):
            assert (SITE / ref).exists(), (page.name, ref)
    js = " ".join(p.read_text() for p in (SITE / "js").glob("*.js"))
    for name in re.findall(r"loadData\(\[([^\]]+)\]", js):
        for n in re.findall(r"'(\w+)'", name):
            assert (SITE / "data" / f"{n}.json").exists(), n
    assert (SITE / "CNAME").read_text().strip() == "fractor.app"
    for ref in re.findall(r"'((?:img|data)/[^']+\.(?:webp|png|jpg|wav|json))'", js):
        assert (SITE / ref).exists(), ref


def test_station_tour_views_match_their_screenshots():
    """station.js declares each console screenshot's size (the page reserves its box) and places spots in percent."""
    from PIL import Image
    js = (SITE / "js" / "station.js").read_text()
    views = re.findall(r"img: '(img/console/[^']+)', w: (\d+), h: (\d+)", js)
    assert len(views) == 6
    for ref, w, h in views:
        assert Image.open(SITE / ref).size == (int(w), int(h)), ref
    spots = re.findall(r"\[(\d+(?:\.\d+)?), (\d+(?:\.\d+)?), '", js)
    assert len(spots) >= 20
    assert all(0 < float(x) < 100 and 0 < float(y) < 100 for x, y in spots)
    assert set(re.findall(r"\b[A-Z]{2}\d[A-Z]{3,4}\b", js)) <= {"JA1CALL", "JA2CALL"}


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")
def test_channel_model_against_closed_form_limits():
    """The site's JS DSP (common.js): FFT, Hilbert, the SNR-in-4-kHz noise, Watterson taps of unit power."""
    out = json.loads(subprocess.run(["node", str(REPO / "scripts/site/dsp_check.mjs")], capture_output=True,
                                    text=True, check=True).stdout)
    assert abs(out["fft_bin64"] - 1) < 1e-9 and out["fft_roundtrip_err"] < 1e-9
    assert out["analytic_env_err"] < 1e-3
    assert all(abs(e) < 0.1 for e in out["awgn_snr_err_db"])          # 80 000 samples: the estimate's spread ~0.02 dB
    assert abs(out["tap_mean_power"] - 1) < 0.05
    assert abs(out["fading_mean_gain"] - 1) < 0.1
    assert out["interp"] == [0.75, 1, 0]


def test_site_images_carry_no_camera_metadata():
    """The bench photos' EXIF holds GPS to about a metre: no image on the site may carry EXIF or XMP."""
    imgs = [p for p in SITE.rglob("*") if p.suffix.lower() in {".webp", ".jpg", ".jpeg", ".png"}]
    assert len(imgs) >= 5
    for p in imgs:
        b = p.read_bytes()
        if p.suffix == ".webp":
            assert b[:4] == b"RIFF" and b[8:12] == b"WEBP", p.name
            assert b"EXIF" not in b[12:200] and b"XMP " not in b[12:200], p.name   # chunk tags sit in the header
            assert b"VP8X" not in b[12:16], p.name                                 # the extended header metadata needs
        else:
            assert b"Exif\x00\x00" not in b and b"GPS" not in b, p.name


def test_kiwisdr_clips_stay_clear_of_the_cw_id_and_name_only_places():
    """Each clip is cut from a capture that also holds the station's CW ID (its callsign) and was recorded on a
    receiver whose directory name carries its operator's callsign: neither may reach the site."""
    import make_media as mm

    clips = _load("clips.json")
    assert [c["id"] for c in clips] == [c[0] for c in mm.CLIPS]
    ladder = {r["rung"] for r in _load("ladder.json")}
    text = " ".join(p.read_text(errors="replace") for p in TEXT)
    for c, (cid, _session, rx, img_t, clip_t) in zip(clips, mm.CLIPS):
        assert abs(c["img_s"] - (img_t[1] - img_t[0])) < 0.05 and abs(c["clip_from_s"] - (clip_t[0] - img_t[0])) < 0.05
        spans = [(0.0, c["img_s"]), (c["clip_from_s"], c["clip_from_s"] + c["clip_s"])]
        for a, b in c["cw_id_s"]:
            for t0, t1 in spans:
                assert not (t0 < b + mm.ID_GUARD_S and a - mm.ID_GUARD_S < t1), (cid, (a, b), (t0, t1))
        assert c["cw_id_s"], cid                       # the session's ID was read, not missing
        with wave.open(str(SITE / c["audio"])) as w:
            assert w.getframerate() == 8000 and abs(w.getnframes() / 8000 - c["clip_s"]) < 0.01
        assert abs(c["clip_s"] - (clip_t[1] - clip_t[0])) < 0.01
        assert (SITE / c["img"]).exists()
        assert c["bursts"] and all(b["rung"] in ladder and 0 <= b["on_s"] < c["img_s"] for b in c["bursts"]), cid
        assert not re.search(r"(?i)\b[a-z]{1,2}\d[a-z]{1,4}\b", c["place"]), c["place"]
        here = [r for r in _load("decodes.json")["receivers"] if r["place"] == c["place"]
                and abs(r["lat"] - c["lat"]) < 0.25 and abs(r["lon"] - c["lon"]) < 0.25]
        assert here, f"{cid}: no point on the map to click"   # story.js renderClips pairs them by place
        for part in rx.split("_"):                    # the directory's callsign or operator's name
            if part.lower() not in c["place"].lower().replace(" ", "") and not re.fullmatch(r"\d+(km)?", part):
                assert not re.search(rf"(?i)\b{re.escape(part)}\b", text), (rx, part)


def test_every_page_carries_the_same_top_bar():
    """One menu on every page: only the current page's aria-current mark differs."""
    bars = {}
    for page in SITE.glob("*.html"):
        found = re.findall(r'<div class="bar".*?</div></div>', page.read_text(), flags=re.S)
        assert len(found) == 1, page.name
        bars[page.name] = found[0]
    assert {"index.html", "sim.html", "station.html"} <= set(bars)
    plain = {n: b.replace(' aria-current="page"', "") for n, b in bars.items()}
    assert len(set(plain.values())) == 1, sorted(plain)
    for name, own in (("sim.html", 'href="sim.html"'), ("station.html", 'href="station.html"')):
        assert f'{own} aria-current="page"' in bars[name], name


def test_every_page_carries_the_same_footer():
    feet = {p.name: re.findall(r"<footer>.*?</footer>", p.read_text(), flags=re.S) for p in SITE.glob("*.html")}
    assert all(len(f) == 1 for f in feet.values()), feet.keys()
    assert len({f[0] for f in feet.values()}) == 1
