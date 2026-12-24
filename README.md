# Fractor

**A free, source-available HF data modem: clean-sheet, single-carrier, built to match or beat PACTOR-4.**

> **FRACTOR** = **F**ree **R**ate-**A**daptive **C**oded **T**eleprinting **O**ver **R**adio.
> It follows the `-TOR` lineage (SITOR → AMTOR → PACTOR → FRACTOR), keeping
> *TOR = Teleprinting Over Radio* and naming in the prefix what this mode brings: it is
> free for noncommercial use (PolyForm Noncommercial 1.0.0) and rate-adaptive across one coded protocol, from weak-signal-beacon
> sensitivity to multi-kbps data.

Fractor is a software HF data protocol and modem that runs on a plain sound card and a laptop,
with no proprietary hardware. A Raspberry Pi 5 is measured but not yet in a build (G4). It aims at par with
[PACTOR-4](https://en.wikipedia.org/wiki/PACTOR) and VARA HF: multi-kbps on good channels, and a floor
below theirs, in one open protocol. It is **not there yet at the top of the ladder**: measured against the one
published head-to-head of the incumbents, on its own channels and SNRs, the shipped station delivers well under
their rate at high SNR (see "Against the incumbents" below). The project in brief, and a simulator running the shipped
rate selector on the real waveform: [fractor.app](https://fractor.app) (the source is [`site/`](site/README.md)).

## Protocol

The wire format, frame types, handshake, rate ladder and session procedures: [`docs/PROTOCOL.md`](docs/PROTOCOL.md).
Why each rule is the way it is, and where it lives in code: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Maturity, stated plainly

Fractor is a validated research prototype, not a fielded product.

- **Two real transceivers, the shipped defaults.** An FTX-1F and an IC-7300 on dummy loads deliver bit-exact both
  ways, strong (20 kB) and deep: 12 of 12 sessions at −9 to −13.5 dB@4k in the 2026-12-03 A/B
  ([record](docs/bench_results/yr_ab_2026-12-03_evening.md)), deep 3 kB at a median −15 dB@4k one way on 2026-12-05
  ([record](docs/bench_results/night_bench_2026-12-05.md)), and on 2026-12-05 a session rode a
  restart of the computer's audio daemon and delivered ([record](docs/bench_results/coreaudiod_s395_2026-12-05.md)).
  Pat completes Winlink P2P exchanges over them both ways, a 20 kB attachment included
  ([O5-2](docs/bench_results/o52_pat_bench_more_2026-10-23.md)). Dummy loads: a flat, steady channel (`RF-bench`).
- **Contacts over the air.** v0.01 made 5/5 deliveries at 400 m and 5 km on 6 m (2026-08-23); v0.03's
  first (400 m, 10 m) adapted live but did not close cleanly, a receive defect since fixed
  ([`ota_10m_field_v03.md`](docs/bench_results/ota_10m_field_v03.md)); the radiated repeat is pending.
- **The waveform crosses the ionosphere; a two-way link still does not.** Since 2026-09-21 frames from one station
  have decoded bit-exact on public KiwiSDRs, now to 9213 km and on 13 of the 15 rungs, and the simulated SNR floors
  hold to ~2 dB, slightly conservative (`real-HF`, [scorecard](docs/reference/ladder_scorecard.md)). One acquisition
  has carried 12 of 16 frames, so frames fail individually within a burst, which is what the SACK layer is for. **No
  two-way exchange, ARQ or turn-taking has crossed an ionospheric path**: that needs a second transmitting station.
  Every "matches PACTOR-4" figure below remains a `sim` or bench claim.
- **Where it may key, and what is still unproven.** The keying interlock applies Japan's, the USA's,
  Canada's, Australia's or Germany's plan with `--jurisdiction` (and `--licence-class` outside Japan);
  undeclared, only inside segments all five allow data, clear of their keep-outs (on 20 m 14.084–14.095 and
  14.102–14.147 MHz); elsewhere it refuses, and 30 m is closed to it in Canada, Germany and Japan
  ([survey](docs/reference/jurisdiction_survey_2026-10-17.md)). Unproven: two-way over the air (A3),
  a station on a Pi (a Pi 5 decodes every rung inside real time, `passband-sim`, and holds a simulated session as the
  answering station, `stack-sim`; it joins a later alpha build, and the Pi 4 is deferred), and 2 of the 15
  rungs never decoded over a real path: 0 and 15 ([scorecard](docs/reference/ladder_scorecard.md)).
  Since 2026-11-15 the station measures Doppler itself, and since 2026-12-05 it keeps the measurement across a
  rung switch, so rungs 0, 11 and 15 need no declared `--doppler`.

Full positioning against the incumbents: [`docs/reference/comparison.md`](docs/reference/comparison.md).

## Headline results

Each figure carries its evidence class: `sim`, `passband-sim` (the real audio chain), `stack-sim` (the deployable
stations in real time over a simulated medium), `sound-card`, `RF-bench` (real radios into dummy loads; the first such
bench was two HackRFs at 915 MHz) and `real-HF` (a Fractor waveform over a real ionospheric path, **one-way only**, see
the last row). Three early-campaign rows keep their own names: `SSB-chain` (one transceiver's SSB transmit chain into an
SDR), `SSB-pair` (two transceivers through dummy loads) and `real-radio-OTA` (two transceivers over a short radiated
path). Conditions, caveats and reproduction scripts: **[`docs/RESULTS.md`](docs/RESULTS.md)**.

| Regime | Result | Evidence |
|---|---|---|
| **Deep floor (fast fading)** | **live: −22.7 dB SNR@4kHz** (crawl rung 6 since its 2026-10-02 re-point, own acquisition; bench-confirmed 6/6 at −22.8 dB through real radios). The **−26/−30 dB** figures are genie-sync PHY bounds and are **not reachable in a session**: the FSK floor family that carried them keyed for 162–5184 s against a 15 s cap and was deleted on 2026-10-11, and with real acquisition the family's self-acquiring floor is ≈−17/−18 dB (−20 dB genie measures 92% FER). `ConvFloorLink` (−30) is not on the ladder at all. | `passband-sim`; live floor `sim` (own-acq) |
| **Speed ceiling (good channel)** | **6568 bps** at +15.0 dB on AWGN (64-QAM r3/4 + purpose-built LDPC, at the shipped 2000 Bd), ~12 kbps effective with compression on text; not error-free on fading, and not on the ladder. PACTOR-4 is 5512 net / 10 500 compressed | `sim` |
| **Over real RF** | coherent ladder to 64-QAM (**5644 bps**) and the floor mode both decode **bit-exact**; adaptive-rate ARQ across four PHY families | `RF-bench` (HackRF, 915 MHz) |
| **Through a real HF transceiver** | whole coherent ladder BPSK → 64-QAM **bit-exact** through a TX-500's SSB TX chain, ~0 dB penalty to threshold | `SSB-chain` |
| **Through two transceivers** | full ladder 270/270 frames bit-exact across two pairings; timed 3 kB exchange bit-exact both ways with a clean close | `SSB-pair` |
| **Deployable station on air** | v0.03 at 400 m / 2 W on 10 m (2026-08-28, at the then 2400 Bd): delivered, SACKed, rate-adapted to **5554 bps** on the responder's reply | `real-radio-OTA` |
| **Over the ionosphere** | 13 of the 15 rungs **bit-exact** on real paths, to **9213 km** (2026-11-07, 20 m, New Zealand), coherent rungs included, with multi-frame bursts (8/8 and 12/16 frames from one acquisition); `sim` SNR floors held to **~2 dB, slightly conservative**. **One-way, no ARQ, no session** | `real-HF` |
| **vs PACTOR-4 (PHY)** | rung 15 6750 bps from +23.7 dB@4k against PACTOR-4's 5512 net at +17 dB on AWGN; delay spread ≈ 6 ms on the coherent rungs; the −20 dB floor matched under genie sync only (the live floor is rung 6 at −22.7 dB, 3.3 bps). Sessions against the incumbents: below | `sim` / `passband-sim` |

> **PHY ≠ deployable.** The waveform figures above are what the modem has been shown to do. What a
> session delivers against PACTOR-4 and VARA is in "Against the incumbents" below; verify the PHY with
> `python scripts/run_acceptance.py`.

![The two-HackRF over-the-air bench: a HackRF One under a PortaPack Mayhem, one of two independent radios that ran the full Fractor stack bit-exact over real RF at 915 MHz](docs/photos/bench_hackrf_mayhem_pro_clone.jpeg)

*First real-RF validation: two HackRFs at 915 MHz, ~4 m apart; the whole stack ran bit-exact over the air both ways
([log and photos](docs/bench_results/ota_915_hackrf2hackrf_2026-08-22.md)).*

## The validation ladder

Each stage adds one layer of realism. Everything through the two-transceiver bench is done and
bit-exact; the ionosphere is ahead. The staged plan for the open stages, with equipment,
safety and run sheets, is [`docs/reference/field_testing.md`](docs/reference/field_testing.md).

| Stage | What it adds | Status |
|---|---|---|
| **1. Simulation** | Watterson/CCIR channel + calibrated AWGN; the PHY proven end-to-end | ✅ done |
| **2. Audio bench** (sound cards) | real DAC → cable → ADC, two independent clocks (Digirig, two Raspberry Pis) | ✅ bit-exact |
| **3. RF bench** (HackRF, 915 MHz) | a real analog RF front-end + LO phase noise, no ionosphere | ✅ bit-exact |
| **4. Transceiver bench** (TX-500 SSB TX → SDR RX) | a real SSB chain: ALC/AGC, compander, crystal filter, mic codec | ✅ whole ladder bit-exact, ~0 dB penalty |
| **5. Two-transceiver bench** (FTX-1F ↔ IC-7300, dummy loads) | a real *receive* chain at both ends, and the timed turn protocol on real radios | ✅ ladder 270/270; timed 3 kB exchange clean both ways |
| **6. Short-range OTA, station v0.01** (400 m and 5 km, 6 m LOS) | two independent transceivers, real antennas, ambient noise; a flat channel | ✅ 5/5 delivered, 4/5 clean close, 3/3 clean at 5 km |
| **7. Short-range OTA, station v0.03** (same paths, power-swept) | the consolidated ladder station: burst mode, adaptive rate, measured telemetry, streaming receive | ◐ **here**: first contact made at 400 m / 2 W on 10 m; radiated repeat with streaming receive, power sweep and 5 km pending ([`field_campaign_v03.md`](docs/reference/field_campaign_v03.md)) |
| **8. Real HF path** | the ionosphere: real multipath, Doppler and fading | ◐ one-way: 13 of 15 rungs decoded on 40 / 20 / 15 m, to 9213 km (`real-HF`); two-way ARQ not yet |

Field history (August 2026, 10 m and 6 m): [`ota_10m_field_v03.md`](docs/bench_results/ota_10m_field_v03.md).

![The transceiver bench: a Lab599 TX-500 tuned to 14.075 MHz keyed into a dummy load, received on an SDRplay RSPdx-R2 SDR, on one desk](docs/photos/fractor-rf-bench.jpeg)

*Stage 4: a Fractor frame out the TX-500's SSB transmit chain, decoded bit-exact on the SDR across the whole coherent
ladder ([`field_testing.md`](docs/reference/field_testing.md) E2).*

## Alpha (v0.1) — scope and what blocks it

Full scope contract: **[`docs/reference/alpha_v0.1_spec.md`](docs/reference/alpha_v0.1_spec.md)**.

**What the alpha is:** the deployable station, its ladder and its turn protocol, with the operator console on top,
shipped as one unsigned app per platform (`Fractor.app` on macOS, a `.deb` for Debian, Ubuntu and Raspberry Pi OS;
owner 2026-12-07) and with honest documentation, *not* new capability. Two licensed operators, two SSB transceivers,
sound cards, CAT/PTT through Hamlib, on a laptop or desktop.

**Minimal feature set** — all of these work today:

1. Two-station half-duplex transfer over SSB audio: text or a file (up to 200 kB) from the station, and Winlink messages through Pat (below)
2. An adaptive ladder of 15 rungs, `rate_idx` 0–15 since the v5 renumbering (index 1 reserved since 2026-12-10) ([map](docs/reference/v5_rung_map.md); records before 2026-10-21 use v4 numbers) with **receiver-commanded** rate (the PACTOR CS4/CS5 model)
3. Burst turn protocol: selective repeat, SACK, bounded teardown, clean close
4. Frame v9 wire format ([`PROTOCOL.md`](docs/PROTOCOL.md)), versioned on the wire, data named by byte offset, the turn layer; a VARA-compatible TNC (`fractor_tnc.py`) for Pat
5. Hamlib CAT + PTT, sound-card I/O, split-codec support
6. Station identity and hardware in one file, `station.env` in the data directory (a clone's `.env` in a checkout)
7. A reproducible acceptance run (`scripts/run_acceptance.py`)
8. **A band-plan safety interlock on every keying path**, inside the station, on the dial the rig reads back

**Explicit non-goals.** No on-air interoperability with PACTOR/VARA/ARDOP (clean-sheet by design;
Winlink clients connect through the host interface). No Raspberry Pi build yet (the Pi 5 joins a later one) and no
Windows. No unattended operation: with "Answer calls" on (the default) the open console answers calls, so the operator
stays at the station while it is open.

**Beyond the alpha:** the path to a worldwide standard is
[`docs/reference/roadmap_worldwide_standard.md`](docs/reference/roadmap_worldwide_standard.md); its first phase is
freezing the waveform geometry. That freeze was forced once already: at 2400 Bd the emission measured 3082 Hz at
−26 dB against the USA's 2800 Hz, so the symbol rate went to 2000 Bd on 2026-09-21
([decision](docs/reference/decision_occupied_bandwidth_2026-09-21.md)). Through the PA (IC-7300, 5–100 W) the coherent
family measures 2520–2550 Hz at −26 dB ([record](docs/bench_results/a1_emission_through_pa_2026-09-27.md),
`RF-bench`); drive calibration keeps both bench rigs within the USA's 2800 Hz at −26 dB (FTX-1F ≤ 2680 Hz). Unmeasured: other bands.

**What remains before the alpha** is one list, [`docs/BACKLOG.md`](docs/BACKLOG.md) ("Part 1 — the alpha"); no known
defect ships (owner 2026-11-25). Closed: the interlock on every keying path, the emission through the PA on both bench
rigs, the PTT guard (kill-9), antenna guidance, the desktop real-time envelope. Not an alpha gate (owner 2026-10-17): a
two-way session over an ionospheric path, which needs a second station on air; the testers are how it gets one.

## Against the incumbents

The one published head-to-head of the incumbents is the Winlink/N5TW IONOS-simulator study (Take Three, 2020-11-02):
PACTOR-4, VARA HF and ARDOP in bytes per minute against SNR in 3 kHz, on white noise and two two-path Watterson
channels. Fractor's deployable stations ran the same channels and SNRs on 2026-11-14, counting on-air bytes over the
transfer (`stack-sim`, one seed a cell; [record](docs/bench_results/incumbent_parity_2026-11-14.md)).

| channel, SNR dB@3k (bps) | PACTOR-4 | VARA HF | Fractor as shipped then | Fractor, receiver fix (pre-merge run) | Fractor `main` 2026-12-08 (lockstep) |
|---|---|---|---|---|---|
| WGN 20 | 5373 | 3147 | 2025 | 2813 | 2406 |
| WGN 10 | 2107 | 733 | 1049 | 1275 | 1213 |
| WGN 5 | 547 | 307 | 475 | 1142 | 758 |
| WGN 0 | 213 | 160 | 234 | — | 270 |
| MPG (0.1 Hz / 0.5 ms) 20 | 2867 | 1573 | 1876 | — | 1952 |
| MPG 10 | 1027 | 413 | 577 | 1019 | 1080 |
| MPP (1 Hz / 2 ms) 15 | 2027 | 960 | 1447 | — | 1471 |
| MPP 0 | 133 | 133 | 140 | — | 114 |

- **On `main` (2026-12-08, lockstep):** level or ahead of PACTOR-4 at WGN 0–5 and MPG 5–10 (1.05–1.39×), behind it
  from 10 dB up (0.45× at WGN 20, 0.49× with D2 merged that day), at MPG 0 and at MPP 0 and 10 (MPP 5 ahead on three seeds of four); ahead of VARA on WGN from 15 dB down and on MPG/MPP from 5 to 20 dB
  ([record](docs/bench_results/g1_main_rerun_2026-12-08.md)). The study's Take Two sits 5–10 dB lower for the incumbents; against it Fractor is behind
  everywhere.
- **The top:** rung 15 (6750 bps) flies by default for a calibrated station since 2026-12-11 (a limp-mode one keys
  none). At WGN 30 it reads 0.99× PACTOR-4 once up, 0.64× over a 60 kB session and 0.78× over 120 kB, because a session
  opens on rung 12 for 46 s; at WGN 20–25 the top is rung 0, 0.61× once up (2026-12-21, lockstep,
  [record](docs/bench_results/g1_top_rung15_2026-12-21.md); G1, BACKLOG N4).
- **Below 0 dB@3k** Fractor keeps passing data to its deepest data rung, 14 (28 bps to −14.4 dB@4k, `sim`). PACTOR-4's
  −20 dB is a sync figure; its lowest level needs about −13…−15 dB@4k for traffic
  ([`prior_art_phy.md`](docs/reference/prior_art_phy.md) §12.1).

| Mode | Open? | Runs on |
|---|---|---|
| PACTOR-4 | ❌ | SCS hardware (~$1.5k) |
| VARA HF | ❌ (licence) | sound card, Windows |
| ARDOP | ✅ | sound card |
| **Fractor** | ✅ source-available (PolyForm NC) | sound card, macOS / Linux (a Pi 5 measured, not yet in a build) |

## Quickstart

**A tester, with the app** (not published yet: `packaging/build_macos.sh` and `packaging/build_linux.sh` build it,
with `pip install pyinstaller pywebview`; unsigned, owner 2026-12-07):
- **macOS 13+ (Apple silicon):** unzip `Fractor-<version>-<commit>-macos-arm64.zip` into Applications. An unsigned app
  needs one permission: open it once, then System Settings → Privacy & Security → Open Anyway ([record](docs/bench_results/packaging_a6_hamlib465_gatekeeper_2026-12-14.md)),
  and allow the microphone (each new build asks again). Hamlib's `rigctld` is inside the app.
- **Debian 12, Ubuntu 24.04+ (glibc), 64-bit Pi OS:** `sudo apt install ./fractor_<version>+<commit>_<arch>.deb` (it pulls
  in PortAudio and Hamlib; add yourself to `dialout` for the CAT port), then run `fractor`; the console opens in the browser.
  Set the codec's output volume to 100% (Sound settings or `wpctl set-volume`): PipeWire's default left one 23 dB short of drive.
  An FTX-1/FTX-1F needs Hamlib 4.7+, built from source on Ubuntu 24.04 and 26.04 (their 4.5.5 and 4.6.5 lack it; the station refuses), flown so on 24.04 ([record](docs/bench_results/a6_linux_ftx1f_linux-box_2026-12-16.md)); an IC-7300 on 4.6.5 passes on Hamlib's simulator ([record](docs/bench_results/packaging_a6_hamlib465_gatekeeper_2026-12-14.md)). A Pi station is not in this alpha.
- Set up the station once on the Station tab. Its file is `station.env` in the data directory:
  `~/Library/Application Support/Fractor` (macOS) or `~/.local/share/fractor` (Linux); `FRACTOR_DATA_DIR` moves the
  directory, `FRACTOR_ENV` names the file itself. The same executable runs the command line:
  `/Applications/Fractor.app/Contents/MacOS/fractor station --dry-run` (`fractor station --dry-run`), `tnc`, `version`.

**From a clone,** one script installs, then the console runs in the browser:
```bash
git clone <this-repo> fractor && cd fractor
./install.sh     # macOS (Homebrew) or Debian 12 / Ubuntu 24.04 / Raspberry Pi OS; asks before sudo
./fractor ui     # the operator console: set up the station once, then a contact, a file, or Pat
```
It ends on `./fractor doctor`, the station's own dry run included (no radio touched). A clone keeps its configuration in
a git-ignored `.env` at the repository root when one exists. **A developer** (Python 3.11+; Linux also
`apt install libportaudio2`, every OS Hamlib's `rigctld`):

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
pip install -r requirements-dev.txt && python -m pytest -n 8   # the full suite and its test deps
python scripts/run_acceptance.py                      # the whole deployable, end to end, one verdict
python scripts/stations/station_v0_03.py --dry-run    # the deployable on a mock loopback, no hardware
```

**The operator console** (`scripts/gui/`, merged 2026-12-06, flown on the bench, `RF-bench`): Station (identity, band
plan, antenna, rig, audio, the frequency, drive calibration, display), Contact, Options, Messages and History. The
console runs one always-on station. With **Answer calls** on (the default) it answers anyone who calls; Send makes a
call. The band and dial are set once over CAT, only where the declared country's plan allows data. Localhost only (a
LAN needs its token); `--dev` adds the engineering cockpit.

**On the air from the command line.** Each operator needs a licence, an SSB rig with Hamlib CAT and a sound-card
interface, and the configuration above: `FRACTOR_CALLSIGN` (it will not key as N0CALL), `FRACTOR_ANTENNA_BAND` (unset,
it will not key), `FRACTOR_JURISDICTION` and, outside Japan, `FRACTOR_LICENCE_CLASS`, `FRACTOR_RIG_MODEL` (Hamlib
number: 3073 IC-7300, 1051 FTX-1), `FRACTOR_RIG_PORT`, and `FRACTOR_AUDIO_DEVICE` by name; every key is in
[`.env.example`](.env.example). Both rigs on the same dial, where data is allowed; the station reads the dial back and
refuses to key anywhere its band plan forbids. The caller picks the session id; the answering station adopts it.

```bash
python scripts/stations/station_v0_03.py --role responder --serve                    # station B
python scripts/stations/station_v0_03.py --role initiator --message "hello from JA1XYZ"   # station A
```
**A file:** `--message-file PATH` (≤ 200 000 bytes) on A, `--inbox DIR` (`FRACTOR_INBOX`) on B; each verified delivery lands as `DIR/<UTC>_<CALL>_<sid>.bin` with a SHA-256 `.json` sidecar (the name does not travel).
It identifies in CW at the start, every 600 s and at the end. Two-way over a real HF path is not yet proven (blocker 2).
**Winlink through Pat:** `fractor_tnc.py --radio -- <station flags>` serves VARA's ports 8300/8301; set Pat's `varahf` `addr` to it and connect P2P (`varahf:///CALL?p2p=true`, calls without `/`). Pat must dial as a callsign with a confirmed Winlink account: an unconfirmed one loops on Pat's activation prompt (answer abort; `continue` starts an over-the-air activation). Pat's disconnect is answered once its bytes are in the session, which then delivers them and closes on its own; a new connect meanwhile is answered `OK` and dialled once it has.

The field runbooks of the August 2026 campaign ([`field_runbook_scripted.md`](docs/reference/field_runbook_scripted.md),
[`field_runbook_gui.md`](docs/reference/field_runbook_gui.md)) predate the console and the app; they are kept as the
record.

Every validated result in the docs has a runnable script under [`scripts/`](scripts/) that reproduces it. Starting points:

| Script | Shows |
|---|---|
| `run_monkey_sweep.py` | the coherent turbo over 8.8 ms delay spread, down to about −3 dB@4k |
| `run_floor_mode_validation.py` | the non-coherent floor mode: about −20 dB@4k on AWGN, −16…−17 on 10 Hz flutter |
| `run_deep_floor.py` | the deleted floor family's genie-sync bound, −26/−27 dB@4k (not on the ladder) |
| `run_qam_ladder.py` | the 2400 Bd research ladder, QPSK → 16-QAM |
| `run_wav_loopback.py` | the whole chain through real WAV files, bit-exact |

## What your station needs

Fractor is a two-station protocol on plain SSB audio, and **the antenna decides which half of
the ladder you will see.** Measured on real paths (`real-HF`, [`docs/RESULTS.md`](docs/RESULTS.md)):

* **A short loaded whip reaches the robust rungs on most paths, the coherent ones on the best.** An IC-7300 into one
  HF20X loaded vertical at 80 W on 20 m measured −9…−22 dB@4k at DX receivers (robust rungs only, to 8294 km; rung 4
  later reached 9212 km). The coherent rungs (669–4629 bps) need +1…+18 dB@4k: on 2026-11-07 a 20 m whip at 100 W
  reached them on the evening path to New Zealand (rungs 13, 11, 2, 12, 1 at 9213 km), not beside it.
* **A resonant full-size antenna** — a dipole, a ground plane with radials, or a beam — is what
  puts the coherent rungs in reach on a typical DX path, roughly 15–20 dB more than the whip.
* **Short paths need NVIS or line of sight.** A short vertical's overhead null rules out NVIS, so
  a 20–500 km path on 20 m is skip zone for it; use a band and antenna that return NVIS, or 6 m
  line of sight.
* **Calibrate the drive once per band** (Station → Transmit drive → Calibrate drive: a CW ID, then a short ALC ramp read
  over CAT), as VARA's Tune and WSJT-X's Pwr are set once. The drive is stored per band and nothing ramps at runtime; a
  band not yet calibrated keys at a safe peak of 0.066 (both bench rigs within 2.8 kHz at −26 dB) in limp mode, rungs
  15 and 0 off until it is, as the console says; a link to it climbs to the coherent rungs one probe frame at a time. The command line without a drive table ramps at start and on a band
  change instead. A rig whose CAT has no ALC meter needs `--tx-peak`, set by the ALC meter.

Default sessions use the whole ladder (robust rungs included), so a weak station still connects and delivers, slowly.

## Repository layout

```
channel_sim/   Watterson/CCIR HF channel simulator + 4 kHz-calibrated AWGN (the test bench)
modem/         the PHY: turbo equalizer, QAM constellations, FSK floor and crawl modes,
               acquisition/sync, passband audio, Doppler estimation
fec/           LDPC codecs (802.11n + purpose-built high-rate QC-LDPC), BP decoder,
               convolutional/Viterbi, interleaver, puncturer, Chase/IR HARQ
arq/           link layer: framing, turn protocol, rate control, compression, streaming
               receive, two-station testbed and wall-clock sim
radio/         the hardware bridge: WAV, sound card, Hamlib CAT/PTT, Digirig self-test
net/           IP packets over a Fractor frame (a stretch-goal experiment)
scripts/       runnable validation harnesses (one per documented result);
               scripts/stations/ the live station, its TNC and its API; scripts/gui/ the operator console
stacksim/      stack-sim: the deployable stations in real time over a simulated medium
packaging/     the per-OS app builds (PyInstaller: Fractor.app, the .deb)
rust/          Rust ports of the receiver's kernels (golden-vector tested, not wired in)
docs/          design, status, results, devlog and runbooks; see docs/README.md
```

Dependencies are one-directional (`channel_sim` → `fec`/`modem` → `arq`/`radio`); hardware dependencies
(`sounddevice`, Hamlib) are import-guarded, so the offline simulation never needs them.

## Documentation

The full project log is public: rationale, every experiment and every dead end. The map is
**[`docs/README.md`](docs/README.md)**; the spine, each file with one job:

- **[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)** — *where it stands*: the system as built,
  layer by layer, its gaps, and what blocks a release. **Start here.**
- **[`docs/PROTOCOL.md`](docs/PROTOCOL.md)** — *what goes on the wire*.
- **[`docs/RESULTS.md`](docs/RESULTS.md)** — *what is proven*: every claim with its evidence class.
- **[`docs/BACKLOG.md`](docs/BACKLOG.md)** — *what is next*. **[`docs/DECISIONS.md`](docs/DECISIONS.md)** — *what was decided*.
- **[`docs/LESSONS.md`](docs/LESSONS.md)** — gotchas, dead ends, settled questions.
- **[`docs/design.md`](docs/design.md)** — *why*: the physics and the anti-OFDM bet.
- **[`docs/devlog.md`](docs/devlog.md)** — *how it was learned*, in order.

The working method, borrowed from Astro Teller's X, is "monkey first": attack the part most likely to kill the project
before building the pedestal around it. Fractor's monkey was whether a clean-sheet single-carrier waveform holds a link
at PACTOR-4's −20 dB floor on fast-fading multipath; it was beaten to −30 dB in simulation under genie sync (the live
floor is rung 6 at −22.7 dB). Monkey #2 is the real ionospheric path
([`project_tracker.md`](docs/archive/project_tracker.md)).

## Why Fractor, and contributing

Fractor exists because there is no free, open, cross-platform alternative to PACTOR and VARA
for HF data, and because building one is a way to learn RF from first principles and to find
out how far AI-assisted engineering can be pushed on a hard, measurable problem. The longer
version, in the author's own words, is [`docs/why.md`](docs/why.md).

It is a **solo research project**, developed largely in collaboration with AI, pushed as far as one operator with
their own gear can take it; the frontier is over-the-air validation on real HF paths. Contributions, replications,
reviews and on-air reports are welcome: [`CONTRIBUTING.md`](CONTRIBUTING.md); security issues: [`SECURITY.md`](SECURITY.md).

## License

Copyright © 2026 Jan Rod. All rights reserved except as granted below.

Fractor is **source-available** under the [PolyForm Noncommercial License 1.0.0](LICENSE).
Anyone may read, use, modify and share it for **noncommercial purposes**: personal and
amateur-radio use, hobby projects, research, education, and use by charitable, educational,
public-safety, public-health and government organizations. Amateur-radio operation is
noncommercial by definition, so the license costs a ham operator nothing.

**Commercial use requires a separate license from the maintainer.** That includes selling
Fractor or anything built on it, bundling it with hardware, and running it in a commercial
service. Contact Jan Rod (KO6HBK) to arrange one. Because commercial use is restricted, Fractor
is not "open source" in the OSI sense.

The name "Fractor" identifies this project. Using it for a product or service needs
permission. Contributions are made under the contributor [`CLA.md`](CLA.md); see
[`CONTRIBUTING.md`](CONTRIBUTING.md).

---

*73 — Jan, KO6HBK | JL1EFX*
