# fractor.app

The public site: a short account of the project (`index.html`) and an interactive simulator (`sim.html`). Static
files, no build step, no third-party requests; it opens from any static server (`python -m http.server -d site`).

**Where the numbers come from.** Everything in `data/` is exported from the shipped code by
`scripts/site/export_site_data.py`: the ladder (`arq.rate_control.DEFAULT_LADDER`), the measured FER rows
(`arq/fer_surface_chain.py`, `arq/fer_surface_crawl.py`), the selector's choice over SNR, Doppler and calibration
(`RateController`, called as `arq.link.AdaptiveLink` calls it), one real frame of audio per rung
(`RungLink.transmit_burst`), and the KiwiSDR decode corpus (`docs/reference/decode_map.html`, receiver labels reduced
to place names). Re-run the export after any change to those; `scripts/tests/test_site.py` fails while `data/` is stale.

**The media** in `img/` and `data/audio/clips/` come from `scripts/site/make_media.py`. Eight KiwiSDR recordings
(waterfall and audio, listed in `data/clips.json`) are cut from git-ignored 2026-11-07 captures, each at least a second
clear of the station's CW identification and named by place, never by the receiver's directory (which carries its
operator's callsign); the first is the hero figure, the rest play from the map. The photos are re-encoded from
`docs/photos` without their camera metadata. `test_site.py` checks all of it.

The hand-written parts are the prose, the timeline and the incumbent table, each cited to `docs/RESULTS.md`,
`docs/devlog.md` or a dated record. The channel (Watterson two-path, white noise in 4 kHz) and the receiver views
(constellation, tone grid) are models in `js/common.js` and `js/sim.js`, labelled as models on the page; the session
panel is a toy on the selector's table, not stack-sim.

**Publishing** is the owner's: `scripts/site/publish_pages.sh <public repository URL> [--push]` checks the export,
runs the site tests, fills in the repository link and pushes a `gh-pages` branch. `CNAME` names `fractor.app`; the
domain's DNS points at GitHub Pages separately.

Fonts: Manrope and JetBrains Mono under the SIL Open Font License 1.1 (`fonts/FONTS.md`).
