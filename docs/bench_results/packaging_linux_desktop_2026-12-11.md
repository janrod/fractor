# The Linux package in a desktop session and on Ubuntu 24.04, 2026-12-11 night

Dated record; not edited after the fact. Run unattended (owner asleep, the night's calls delegated) in Docker on the
laptop (arm64, Apple silicon). Evidence class `sim` for the station's dry run; the rest is a container with a virtual
display and a null sound card. No radio, no real desktop hardware. It takes two of the three paths the
[2026-12-07 record](packaging_linux_2026-12-07.md) left untried: the desktop entry with the microphone path, and an
Ubuntu install of the Debian 12 build. The third, the station keying a rig from the package, is the bench's.

## The build

`packaging/build_linux.sh` in `python:3.11-slim-bookworm` (arm64) on `merge/night-1210-all` `e9f1eb0d` passes in about
3 min: a 65 MB `.deb`, 250 MB installed. It found one defect. The control file is written by an expanding heredoc, so
the description's two backticked commands were command-substituted on the build machine. The build printed
`fractor: not found` and shipped "Run  to open the console in the browser;  checks the wiring". On a machine with
`fractor` on `PATH` the build would have opened the console and run the dry run. The fix is on `fix/deb-description`
`d731dda0`, merged as `ee0cc5c4`. Rebuilt there, the description reads as written and the shell's error is gone.

## Results (the `e9f1eb0d` package)

| check | Debian 12 desktop (`debian:bookworm`) | Ubuntu 24.04 (`ubuntu:24.04`, glibc 2.39) |
|---|---|---|
| `apt-get install ./fractor_….deb` | pass: `libportaudio2` and `libhamlib-utils` pulled in | pass |
| `fractor version` from a normal user's home | — | `0.1.0.dev0`, commit `e9f1eb0d`, frame 10 |
| `fractor station --dry-run` | — | `WIRING OK`, 29/29 bytes bit-exact |
| the desktop entry, `gtk-launch fractor` with no terminal (Xvfb, D-Bus session, no window manager) | pass: Firefox ESR opens `http://127.0.0.1:7373/` 2 s after launch, and the Station page renders the setup cards | not tried (no browser outside a snap) |
| `fractor ui --no-browser`, then HTTP | inside the row above | 200 after 2 s |
| the data folder | `~/.local/share/fractor` (inbox, sent, sessions, reports, the UI's state) | — |
| the frozen app's PortAudio (the distribution's V19.6.0) through ALSA's `pulse` plugin, PulseAudio with a null sink | pass: devices `pulse` and `default` listed; 1 s played and 1 s recorded at 48 kHz | not tried |

The console's own log line on a fresh install names what is missing: "station not started: no callsign (Station →
Identity); no antenna declared …".

## Not yet tried

- PipeWire, the default sound server of Debian 12's and Ubuntu's GNOME, through `pipewire-alsa`; a real USB codec.
- A desktop with a window manager and a browser the user already runs (a snap Firefox on Ubuntu).
- Gatekeeper on a downloaded macOS zip (A6's other half).
- The station keying a rig from the package (the bench, owner).

## Addendum, 01:59: PipeWire

The same package in `debian:bookworm` with PipeWire 0.3.65, WirePlumber, `pipewire-pulse` and `pipewire-alsa`, and a
null sink as the "codec". The frozen app lists the `pipewire` and `default` devices; it plays and records 1 s each.
A simultaneous play and record (`sd.playrec`, 2 s at 48 kHz) returns the 1 kHz tone through the sink's monitor, its
spectrum peaking at 1000.0 Hz. It comes back at rms 0.2000 against 0.1414 sent (+3.0 dB), which fits the monitor
summing the stereo sink's two channels to mono (a hypothesis; the mix is the sound server's, not the station's). So
the frozen app's audio path runs live through PipeWire's ALSA plugin, which leaves a real USB codec and a desktop
with a window manager untried.
