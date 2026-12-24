# PRD — the release operator UI and installer

Written 2026-10-02; revision 2, 2026-11-21. Status: **Built: merged 2026-12-06 (`6292ab34`) and flown on the bench**;
the install moved to per-OS packages on 2026-12-07 (owner; BACKLOG 9a), so this PRD's clone-only install and its "one
home, `.env`" are superseded by `station.env` in the data directory. Was: GO 2026-11-21 (owner: "release it with the
UI"), on the release spine (BACKLOG step 6a, O10), built on branch `ws-ui/release`. The decisions §8 takes by recommendation are open to the owner's veto until
the merge. Revision 1 (2026-10-02, built on `ws-ui/alpha-operator-ui` 2026-10-03..07, never merged) is in
git; §1.3 says what this revision keeps from it. Scope contract it extends: [`alpha_v0.1_spec.md`](alpha_v0.1_spec.md).
It supersedes the deferral of 2026-10-06 and 2026-10-17 in [`prd_alpha_wso_operator_release_2026-10-16.md`](prd_alpha_wso_operator_release_2026-10-16.md) §4.

## 0. The one-paragraph version

A licensed operator with an SSB rig, a sound-card interface and a laptop gets from a fresh machine to a
completed Fractor contact **without a terminal after the first command and without reading `docs/`**. That
needs an installer that proves the install with no radio, and an operator UI built around the contact
rather than the station's 66 options. Since revision 1 the station has grown most of what the UI had to
fake (schema'd telemetry, an inbox, file send, an addressed CONNECT, drive calibration, a TNC for Pat), so
this revision is mostly a UI on top of real station features. The station stays the only thing that keys.

## 1. Where we are (read 2026-11-21 from main, `9669576`)

### 1.1 The station and its neighbours

| fact | consequence for the UI |
|---|---|
| `scripts/stations/station_v0_03.py`, one process per session (`--serve` loops a responder), 66 options | the UI launches and supervises a process, as revision 1 did |
| JSONL telemetry (`--log`), every record carries `schema` (`LOG_SCHEMA_VERSION = 1`); every event documented in [`station_v0_03.md`](station_v0_03.md) "The session log", pinned by `radio/tests/test_station_v0_03_doc.py` (O6) | revision 1's S1 is done station-side; the UI consumes a documented contract |
| `--message-file PATH` (≤ 200 kB) and `--inbox DIR` (verified deliveries + JSON sidecars), H-file 2026-11-07, `sim`, unflown | file send and the inbox are station features; the UI-side parsing of `received: b'…'` goes |
| `--target CALL`: the v5 addressed CONNECT; a responder answers only a CONNECT naming its callsign or no one (`RF-bench` 2026-10-20) | "Call JA1XYZ" is now real; revision 1's "no destination" rule is retired |
| `--calibrate-drive` default-on (P-drive, 2026-10-22): a ramp keyed at start, ALC read over CAT, `drive_calibration` logged | the wizard's TX-level step becomes "what the calibration measured", with `--tx-peak` for a rig without a CAT ALC meter |
| `scripts/stations/fractor_tnc.py --radio -- <station flags>`: VARA's ports 8300/8301; Pat's P2P Winlink exchange flown both ways (`RF-bench` 2026-10-23, 2026-11-21) | a second contact mode: the UI runs the TNC and Pat is the mail client |
| Interlocks inside the station on the read-back dial: band plan per `--jurisdiction`, antenna declaration, callsign, rig preflight, verified PTT release, watchdog, CW ID | the UI shows these verdicts and never re-derives legality |
| `tx` is logged just before a key-down, `turn_timing` after it (with `ptt_on_s`, `release_verdict`); no `ptt` on/off event and no byte-progress event | S2 and S3 below, both instruments |
| `--no-preflight` skips the band-plan check for data key-downs (the rig report is never fetched), found 2026-10-07, still on main | the UI never offers the flag (pinned by a test); the station fix is an owner call (§8) |
| exit codes 2 / 3 / 4 = preflight refused / PTT release unverified / watchdog tripped | already mapped to banners in `scripts/gui/procs.py` |
| `scripts/bug_report.py` (O-bug) and `scripts/check_fresh_install.py` (T-ci, no hosted CI since 2026-10-17) | the UI's bug report calls the former; the installer check extends the latter |

### 1.2 Packaging as it is

`pyproject.toml` is `fractor 0.1.0.dev0`; `sounddevice` and `pyserial` are runtime requirements (O-pkg
2026-10-16); `pip install -e .` works. `nicegui` is not declared anywhere on main. There is no launcher and
no doctor command, although the WS-O PRD §4 promises "a `fractor` launcher whose doctor command proves the
install". `--dry-run` printing `WIRING OK` is the closest thing. Linux needs `libportaudio2` and Hamlib from
the OS; nothing checks them, and nothing tells a non-`dialout` user why the CAT port will not open.

### 1.3 The GUI on main and revision 1's branch

`scripts/gui/` on main is the engineering cockpit: Setup, Operate, Harness, 42 tests green on 2026-11-21.
It defaults the owner's callsign and rig model (`app.py` lines 63–66), mirrors station flags by hand and
has never driven a radio.

`ws-ui/alpha-operator-ui` (8 commits, 39 files, +6164 lines, base `4510fb9`, 507 commits behind main)
built revision 1 in full on the UI side: installer, launcher, doctor, the four views, readiness, the inbox,
a token gate, data dir, a curated options catalogue read from the station's parser, and three safety tests.
It also fixed four defects in the cockpit (an unguarded PTT test, a browser reload orphaning a running
station, the T/2 checkbox, the owner identity in defaults). Its 120 tests were green on its base.

The branch is not rebased. This revision cuts a fresh branch from main and ports module by module:

| keep, re-tested on main | rewrite | drop |
|---|---|---|
| `auth.py` (token gate), `datadir.py`, `config_store.py` (`.env` in place), `session_ctl.py` (one process-wide controller, flock), `readiness.py` + `readiness_probe.py` (re-pointed at today's station functions), `rig_profile.py` (presets), `audio_meter.py`, `version.py`, `install.sh`, `fractor`, `scripts/fractor.py`, `doctor.py`, the four defect fixes, the safety and UI tests | `station_options.py` (catalogue against 66 options; 12 deleted since), `station_cmd.py` (`--message-file`, `--target`, `--inbox`), `inbox.py` (reads the station's sidecars), `contact.py` (telemetry v1 events, S2/S3), `operator_views.py` (Contact gains a callsign and a Pat mode), `bugreport.py` (wraps `scripts/bug_report.py`), the telemetry contract test (against the documented schema) | `.github/workflows/install.yml` (no hosted CI, owner 2026-10-17), the `received: b'…'` parser, the text-only file path, `requirements-station.txt` (folded into `requirements.txt`) |

## 2. Research — what the incumbents ship

Unchanged from revision 1; there is no `prior_art_ui.md`, and this survey is the research step. It draws on
the incumbents' published documentation; nothing was re-verified this session.

| system | engine | operator surface | what to copy |
|---|---|---|---|
| **VARA HF** | Windows TNC; host TCP 8300/8301 | a small TNC window: link state, S/N, bps/level, retries; mail in a separate client (Winlink Express, Pat) | the TNC face's four facts: who, state, S/N, speed |
| **ARDOP** | headless `ardopc`; TCP 8515/8516 | optional GUI: waterfall, constellation, state | engine and UI as separate processes |
| **Pat** | Go binary driving ARDOP/VARA/AX.25 | browser UI on localhost, mailbox-first | localhost by default; messages are the product, the link is plumbing |
| **WSJT-X / JS8Call** | single app | waterfall, decode list, a red TX indicator, Enable TX / Halt TX | the TX indicator and Halt as the most prominent controls; monitor first |
| **Mercury** (`prior_art_arq.md`) | TCP TNC | Debian/Windows/macOS packages, three GUIs | packaging is a deliverable, not an afterthought |

What it implies, and what changed since revision 1:

1. **Two surfaces, one engine.** Fractor now has both: a direct contact (station) and a TNC that Pat drives.
   The UI runs either. In Pat mode it is VARA's TNC window, and Pat is the mailbox; the UI does not build
   a second mail client.
2. **The TNC face is small.** Four facts on the main face, the forty in telemetry behind a disclosure.
3. **Localhost by default**, a token for the LAN.

The improvement Fractor makes on the baseline: the UI shows the station's own safety verdicts before the
first key-down (band plan on the read-back dial, antenna declaration, callsign, DATA mode, PTT verified). No
incumbent surveyed has an antenna or band-plan interlock to show; these were built after real incidents
(14.300 MHz, a 15 m whip keyed on 10 m).

## 3. Who it is for, and the one job

**User:** a licensed amateur who has run FT8 or VARA, on macOS or Debian-family Linux, with a partner
coordinated out of band. They accept research code and have not read `docs/`.

**The one job:** send a message or a file to my partner over HF, or exchange Winlink mail through Pat, and
know whether it arrived intact.

Supporting jobs, in order: set up the station once and prove it before keying; see whether the band and the
partner are there; watch a contact in plain language; read what was received and sent, later; stop safely,
always; send the developers a useful report.

Non-jobs, each said in the UI where a user would look for it: a mail system of our own (Pat is it), unattended
operation, keyboard chat, interoperability with other modes, Windows, real time on a Raspberry Pi.

## 4. The solution

### 4.1 Architecture: the subprocess and the contract

```
 browser (localhost)       fractor ui (NiceGUI)             station_v0_03.py  |  fractor_tnc.py --radio
 ─────────────────── ws    ────────────────────  argv/env   ─────────────────────────────────────────
 Station · Contact ·  <──> config store (.env)   ────────>  interlocks, ladder, turn layer, PTT,
 Messages · History        session supervisor    <────────  audio, CAT; Pat on 8300/8301 in TNC mode
 (cockpit: --dev)          telemetry reader       JSONL
```

- **The station stays the only thing that keys.** The UI never opens PTT and never calls `check_transmit`
  to decide anything. The one exception is the confirm-gated setup PTT test, which goes through
  `check_transmit` and the antenna check on the read-back dial (revision 1's defect fix 1).
- **The UI renders telemetry events**; stdout is shown raw in a details feed and never parsed for state.
- **Configuration has one home, `.env`** (`radio/station_env.py`, flag > env > file), so a setting made in
  the UI is the CLI's default too.
- **NiceGUI stays** (Python, browser-served, tested; 3.16 in the dev venv).

### 4.2 Station-side changes

| # | change | kind | state |
|---|---|---|---|
| S1 | telemetry schema and document | instrument | **done** on main (O6, 2026-10-16) |
| S2 | `ptt` events, `on` / `off` with monotonic time and the release verdict, logged where the station keys and releases | instrument, ungated | to build |
| S3 | `progress` events: bytes acknowledged / total on the sender, bytes verified on the receiver, once per turn | instrument, ungated | to build |
| S4 | the readiness probe: callsign, antenna, CAT read-back, band plan and DATA mode, before Start | UI-side, a subprocess calling the station's own check functions on a CAT read-back; no station change | port from revision 1 |
| S5 | `--inbox DIR` | behaviour | **done** on main (H-file) |
| S6 | `--message-file PATH`, no filename on the wire | behaviour | **done** on main (H-file) |
| S7 | session id shown large, "tell your partner"; with `--target` the partner's callsign does the pairing | UI only | to build |

S2 and S3 add records and change no behaviour; the doc test forces their rows into `station_v0_03.md`.
Until S2 lands, revision 1's UI-side indicator (on at `tx`, off at `turn_timing`, amber when both are
overdue) is the fallback, and the contract test pins the order it relies on.

### 4.3 Information architecture

| view | purpose |
|---|---|
| **Station** | first-run wizard; afterwards identity, rig, audio, antenna, jurisdiction, drive and the self-tests |
| **Contact** (default) | readiness, monitor, start a contact (direct or Pat), watch it, stop it |
| **Messages** | the station's inbox and the sent list, with integrity verdicts; open, save, resend |
| **History** | every session from its JSONL; export a bug report |

`fractor ui --dev` adds today's cockpit (Setup / Engineering / Harness) and every station option read from the
station's parser. The operator view shows a curated catalogue only.

A persistent header carries callsign · antenna · read-back dial with band-plan verdict · rig/PTT · **TX
indicator** · session state. The TX indicator is red, large, and turns amber ("unknown") if telemetry stops
while a session runs; a stalled stream is never shown as un-keyed.

### 4.4 Contact view

```
┌ JA1CALL · antenna 15m · 21.090.0 USB-D ✓ JA · IC-7300 CAT ✓ · ● RX · connected ────────────────────────┐
│ READY TO TRANSMIT            │  ( Message to a station )  ( Winlink through Pat )                      │
│  ✓ callsign                  │  to  [ JA1XYZ        ]  or anyone listening   ○ Call  ● Listen          │
│  ✓ antenna declared: 15m     │  ┌ message / file ──────────────────────────────────────────┐          │
│  ✓ dial in band (JA)         │  │ drop a file or type…                             2.1 kB   │          │
│  ✓ DATA mode                 │  └───────────────────────────────────────────────────────────┘          │
│  ✓ PTT release verified      │  [ Start ]                                       [ ■ STOP ]             │
│  ○ last contact 12 min ago   │  LINK  calling → CONNECTED (JA1XYZ)                                     │
├──────────────────────────────┤  rate  669 bps (rung 8)       S/N  you +3.1 dB · they +1.4 dB         │
│ waterfall [Fractor band]     │  sent  ██████████░░░░ 1.4 / 2.1 kB      turns ▮TX ▯RX ▮TX               │
│                              │  ▸ details (raw telemetry, command line)                                │
└──────────────────────────────┴─────────────────────────────────────────────────────────────────────────┘
```

- **Start is disabled until every hard readiness item is green**, each in the station's own words. Hard:
  callsign, antenna, dial in band, DATA mode, PTT verified. Soft and shown with its age: the last
  completed contact (the owner's two-way rule, which a partner may not be there to satisfy).
- Plain link states from telemetry: idle · listening · calling · connected · sending · receiving · closing ·
  delivered · failed (the station's reason, in a sentence).
- Numbers the station measured only: the current rung's information rate labelled as such, delivered
  bytes and the end-to-end CRC verdict; goodput after the session from the station's `goodput_bps`. No
  Shannon fraction, no incumbent comparison, no nominal peak.
- **Call** takes an optional callsign (`--target`); empty means anyone listening with the session id.
- **Pat mode** starts `fractor_tnc.py --radio` with the same station settings, shows the TNC's state and
  the four facts, and prints the Pat `varahf` configuration to paste, including the rule that Pat must dial as
  a callsign with a confirmed Winlink account.
- **Stop** keeps today's semantics exactly: SIGINT, wait out the teardown, SIGTERM, then stop and say so;
  the red banner on rc 3/4 or no response, with the manual un-key commands.
- Expectation in place: a contact running only on the robust rungs gets a one-line note linking the antenna
  guidance.

### 4.5 Station view — the first-run wizard

Shown when `.env` lacks a callsign or an antenna declaration; re-runnable.

1. **Identity**: callsign (`normalise_callsign`, `N0CALL` refused), jurisdiction and licence class (the
   band plan's five regions, or undeclared = where all five allow); CW ID is automatic, and why.
2. **Antenna**: a band, `multiband` or `dummy`, with three lines on why the station refuses without it.
3. **Rig**: Hamlib model, port, baud, PTT method, with presets for the rigs flown (IC-7300, FTX-1F) and the
   earned gotchas in them (the IC-7300's second USB codec, PKTUSB, the FTX-1F on AMP1/IPO), then **Probe
   CAT**, which must read back a frequency and mode.
4. **Audio**: auto-detect, level meter, and on macOS the two silent failures this repo hit: a codec at
   volume 0 or muted after reconnect, and a microphone-permission denial.
5. **Drive**: drive calibration is default-on and runs at the first contact; the step says what it does, shows
   the last `drive_calibration` record, and offers `--tx-peak` for a rig without a CAT ALC meter.
6. **Self-tests**: the guarded PTT test, then the station's `--dry-run` (whole stack, mock loopback, no RF).

### 4.6 Messages and History

- **Inbox**: rows from the station's `--inbox` sidecars (peer, time, size, integrity, a text preview when
  the bytes are UTF-8). Nothing executes or auto-opens; save under a name the operator picks.
- **Sent**: every initiated session with its payload hash, outcome and Resend.
- **History**: one row per session JSONL in the user data dir. **Export bug report** runs
  `scripts/bug_report.py` on that session and shows what it collected before saving.

### 4.7 Safety and security (non-negotiable)

1. Localhost by default; `--host 0.0.0.0` warns and requires a one-time token.
2. No keying outside the station except the guarded PTT test; a structural test asserts no module under
   `scripts/gui/` reaches a PTT primitive any other way.
3. No SIGKILL of a possibly-keyed station, on Stop, browser close, UI quit or crash (`test_procs.py`).
4. Received data is untrusted: no auto-open, no filename from the wire, the station's size cap.
5. One station per rig: a lock file, and Start refuses while a `rigctld` holds the configured port.
6. The operator surface never offers `--no-preflight`, `--allow-voice-mode` or a bench-only option.

## 5. The installer

```bash
git clone <repo> && cd fractor
./install.sh          # macOS (Homebrew) or Debian 12 / Ubuntu 24.04+ / Raspberry Pi OS bookworm
./fractor ui          # opens the browser on the Station wizard
```

A clone, because this software keys a transmitter and the operator should see what they install, and because
testers send fixes back. Packages (`.deb`, `.dmg`, PyPI) are after the release.

`install.sh`, idempotent, sudo only for the system step and only after asking, logged to `install.log`:
detect the platform; system packages (Python ≥ 3.11, PortAudio, Hamlib, and check that `rigctld` runs;
`--no-system` prints the commands instead); `./.venv`; Python dependencies from `requirements.lock`
(hashes, generated by `uv pip compile --universal --python-version 3.11`); the Linux `dialout` check; `.env`
from `.env.example` if absent, never overwritten; the `./fractor` launcher; then `fractor doctor`, and the
install reports success only if it passes.

| subcommand | does |
|---|---|
| `fractor ui [--dev] [--host H] [--port P] [--token]` | the operator UI |
| `fractor doctor [--no-hardware]` | imports; `rigctl`/`rigctld` and version; audio devices; serial ports openable; `.env` sanity; version and commit; the station `--dry-run` to `WIRING OK`. Green/red per line, exit code; no radio, no keying |
| `fractor station …` / `fractor tnc …` | passthrough to the station and the TNC; the CLI stays first-class |
| `fractor update` | `git pull --ff-only`, re-sync from the lock, doctor; refuses with local changes |
| `fractor version` | package, commit, frame version, `LOG_SCHEMA_VERSION` |

User data (inbox, sent, session logs, bug reports) goes to `~/Library/Application Support/Fractor` or
`~/.local/share/fractor`, not `results/`.

Packaging fixes that come with it (defects, ungated): `nicegui` a runtime requirement; the version read from
one place by the launcher, the UI footer and the station banner; the README Quickstart moved to
`./install.sh` / `./fractor doctor`; `scripts/check_fresh_install.py` gains a leg that runs `install.sh
--no-system` and `fractor doctor --no-hardware` from `git archive HEAD`.

## 6. Review — how this could be wrong, written before it is built

| # | claim | falsifier |
|---|---|---|
| F1 | one command to a passing doctor | `./install.sh` does not reach a green `fractor doctor` unattended (bar the sudo prompt) within 15 min on a fresh macOS account and a fresh Debian 12 container, Python 3.11 |
| F2 | a second operator completes a contact from the UI alone | an operator other than the owner, given only the README, cannot reach a passing doctor and a dry-run contact within 60 min, or opens a terminal for anything but the install command; each terminal visit is a defect against this PRD |
| F3 | the readiness panel is truthful | a session the station refuses (rc 2) after an all-green panel, or a red row the station would accept; run the probe and a real start back to back over: no antenna, voice mode, out-of-band dial, `N0CALL`, stale CAT, a jurisdiction that excludes the dial |
| F4 | the TX indicator never lies green | a stalled telemetry stream while keyed (bench, dummy load) does not turn it amber within 2 s; PTT read on the rig only between runs |
| F5 | subprocess + contract is responsive | telemetry-to-screen latency above 1 s at p95 on the slowest supported machine, stated as a ratio with its platform |
| F6 | no safety regression | the stop semantics in `procs.py`/`test_procs.py` change, or the structural keying test cannot be written green |
| F7 | hiding the knobs costs nothing | a bench session that succeeds from the CLI with default flags fails from the UI with default settings; asserted as "UI defaults emit no flag" in `test_argv.py` |
| F8 | Pat mode is the CLI's TNC | a Pat P2P exchange that completes with `fractor_tnc.py` from a terminal fails with the TNC the UI started, same flags, on the bench |

## 7. Milestones

| M | contents | done when | needs |
|---|---|---|---|
| **M0 install** | `install.sh`, `fractor` with doctor/ui/station/tnc/version/update, the lock file, `nicegui` declared, the fresh-install leg | F1 on macOS and Debian 12 (Docker) | none |
| **M1 contract** | S2, S3 in the station and its doc; the telemetry contract test against v1 | the doc test and the contract test green; the indicator and progress bar driven by them | none |
| **M2 operator UI** | the four views, header, readiness, wizard, inbox from sidecars, `--target`, token, data dir, `--dev` cockpit, owner identity out of defaults | F3 (offline cases), F6, F7 green; the page test drives a fake station through a whole contact | none |
| **M3 Pat mode** | the TNC supervised from Contact, Pat configuration shown | a `--sim` TNC session through the UI; F8 on the bench | none, then bench |
| **M4 acceptance** | a bench contact both ways and a Pat exchange driven from the UI; F4 on the bench; F2 with one outside operator; `field_runbook_gui.md` rewritten | the release exit criterion in the WS-O PRD §5 | bench, a person |

M0–M3's offline parts need no radio and run in the worktree; M4 needs the bench and the owner.

## 8. Decisions taken by recommendation (the owner may veto before the merge)

1. **"v1" is the release on the spine, `v0.1.0a1`.** A different version name is a one-line change in
   `pyproject.toml` and the release notes.
2. **Two contact modes, direct and Pat**; no mail client of our own.
3. **S2/S3 in the station** as instruments; S4 stays a UI-side probe on the station's own functions.
4. **`nicegui` becomes a runtime requirement** of the one install, rather than an optional UI extra: the UI is
   the release's front door.
5. **macOS and Debian-family Linux**; Windows stays out (owner 2026-10-17).
6. **The token for LAN serving**, the cockpit behind `--dev`, the last-contact row soft (revision 1's gate
   2026-10-03, kept).

Owner calls this revision does not take:

- **The `--no-preflight` band-plan gap** (§1.1): a keying-path change in the station. The recommendation
  is that the band plan runs on a read-back dial even with `--no-preflight`, or the flag is deleted.
- **Outside operators for F2**: who, and when.

## 9. Build status

Branch `ws-ui/release`, worktree `../fractor-ui`, cut from main `6ea21b4` on 2026-11-21.

| M | state | evidence |
|---|---|---|
| M0 install | built; F1 holds on macOS (from `git archive`) and Debian 12 / Python 3.11 (187 s) | [record](../bench_results/o10_build_2026-11-21.md) |
| M1 contract | built; S3 on the `tx` record, S2 the documented pair | same |
| M2 operator UI | built; F3, F4, F6, F7 offline halves hold; a probe defect (jurisdiction) fixed | same |
| M3 Pat mode | built; F8 offline half holds | same |
| M4 acceptance | not started: the bench (a contact both ways, a Pat exchange, F4 keyed), F2, the runbook | — |
