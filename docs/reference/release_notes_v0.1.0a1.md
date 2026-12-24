# Fractor v0.1.0a1 — release notes (draft)

Status: draft, 2026-12-13 night, A6's Linux findings added 2026-12-21, the site 2026-12-24 (Claude, for the owner's edit before the tag, BACKLOG A12 / O-rel). Version, date and
the package names are placeholders until the release commit; every claim links its home.

---

**Fractor v0.1.0a1** is the first public alpha of a free (PolyForm Noncommercial 1.0.0) HF data modem and protocol.
It runs on a plain sound card and needs no proprietary hardware. This alpha exists so that licensed operators test it
on the air: what the bench and the simulators cannot show, your contacts will. The project in brief, and a simulator of
the ladder on the shipped selector and waveform, are at [fractor.app](https://fractor.app).

## Who it is for

Two licensed amateur operators, each with an SSB transceiver, a sound-card interface and CAT/PTT through Hamlib, on
macOS 13+ (Apple silicon) or Debian 12 / Ubuntu 24.04+ / 64-bit Raspberry Pi OS (a Pi as a station is not in this
alpha). It is research code: not for unattended stations, gateways, emergency traffic, or interoperability with
PACTOR, VARA, ARDOP or Winlink RMS gateways (Pat's peer-to-peer mode works between two Fractor stations).

## Install

- **macOS:** `Fractor-0.1.0a1-<commit>-macos-arm64.zip`, unsigned: open it once, then System Settings → Privacy &
  Security → Open Anyway, and allow the microphone (each new build asks again).
- **Linux:** `sudo apt install ./fractor_0.1.0a1+<commit>_<arch>.deb`, then `fractor`. An FTX-1 or FTX-1F needs Hamlib
  4.7 or later, built from source on Ubuntu 24.04 (4.5.5, no model 1051) and 26.04 (4.6.5, where 1051 is another
  radio); the station refuses an older one in one line. Set the radio's USB codec to 100% output volume (Sound
  settings or `wpctl set-volume`): at PipeWire's default the drive check finds no safe level and refuses to key.

Set the station up once on the console's Station tab (callsign, rig, sound card, jurisdiction), run the PTT test, and
make a first contact on a dummy load. Details: [README, Quickstart](../../README.md#quickstart) and
[what your station needs](../../README.md#what-your-station-needs).

## What works, and how it was shown

- **Two real transceivers** (an IC-7300 and an FTX-1F into dummy loads) deliver bit-exact both ways at the shipped
  defaults, strong (20 kB in about 100 s) and deep (6 kB at −11 to −16 dB SNR in a 4 kHz bandwidth), and Pat completes
  Winlink peer-to-peer exchanges over them (`RF-bench`; [maturity](../../README.md#maturity-stated-plainly)).
- **The waveform crosses the ionosphere:** 13 of the 15 rungs have decoded bit-exact on public KiwiSDRs, to 9213 km
  (`real-HF`, one-way).
- **An uncalibrated station is safe and works:** a band with no drive calibration keys a conservative peak and links
  climb one probe frame at a time (`RF-bench`, 2026-12-13).

## What is not proven yet

- **No two-way session has crossed an ionospheric path.** That is the reason for this alpha.
- Rungs 0 and 15 (the top two) have never decoded over a real path.
- Throughput against PACTOR-4 and VARA on a common grid is behind at high SNR
  ([against the incumbents](../../README.md#against-the-incumbents)); these are simulator and bench figures.

## Safety

The station keys only where its band plan allows data for your declared jurisdiction (Japan, the USA, Canada,
Australia, Germany; undeclared, only where all five allow it), on the dial the rig reads back. It identifies in CW
every 600 s and at the end of a session, and a crashed or killed console never leaves the transmitter keyed; a guard
process un-keys the rig if the station itself is killed mid-transmission (0.27 s on the Linux package,
[record](../bench_results/a6_linux_ftx1f_linux-box_2026-12-16.md)). Its rig
control (`rigctld`) and its API listen on this computer's loopback only, and the TNC does too unless you give
it `--host`, so by default no other host can key it. Emission
was measured at ≤ 2.8 kHz at −26 dB through the PA on both bench rigs at their default, calibrated drive, to
35 W (unmeasured above). Your licence, your band plan and your emission remain your responsibility.

## Compatibility

This release speaks **frame v9** (version nibble 10, wire revision 0; [`PROTOCOL.md`](../PROTOCOL.md)). Every
v0.1.x release will interoperate with it. A later wire change negotiates on the CONNECT's wire-revision field; a
frame from an older frame version is reported as such, never parsed. Session logs carry
`schema` 1 (`LOG_SCHEMA_VERSION`, [the session log](station_v0_03.md)); the package is `fractor 0.1.0a1`.

## Reporting

After a session, use the console's **Session report** button (or the "Session report" issue form) and attach the
session log it names; `--worked` marks a contact that completed. Security issues: GitHub's private advisories
([`SECURITY.md`](../../SECURITY.md)).

73 — the Fractor project
