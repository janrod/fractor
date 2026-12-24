# Linux packages, 2026-12-07 — the frozen app as a .deb, arm64 and amd64

Dated record; not edited after the fact. Evidence class `sim` (the station's dry run) and a local launch of the
console; no radio. Branch `build/linux-pkg` `ad87c395` (`packaging/build_linux.sh`, two changes to
`packaging/fractor.spec` and `packaging/fractor_entry.py`). Owner 2026-12-07: per-OS packages, unsigned
([DECISIONS](../DECISIONS.md)); the macOS side is the [packaging spike](packaging_spike_2026-12-07.md).

## What was built

The same PyInstaller spec as the macOS app, onedir, then a `.deb` (`/opt/fractor`, `/usr/bin/fractor`, a desktop entry)
and a tarball of the same folder. Two Linux differences:
- **No argument opens the console in the default browser**, not a native window: pywebview needs GTK's or Qt's WebKit,
  which the package does not carry. The console is the same page.
- **Hamlib and PortAudio come from the distribution:** the `.deb` declares `Depends: libportaudio2, libhamlib-utils`,
  as a clone's install already asks. macOS still bundles Hamlib.

| target | where built | Python | .deb | tarball |
|---|---|---|---|---|
| Debian 12 arm64 (Pi OS's base) | the CM5 (Raspberry Pi CM5, Debian 12) | 3.11.2 | 67.4 MB | — |
| Debian 12 amd64 | Docker `python:3.11-slim-bookworm --platform linux/amd64` on the laptop | 3.11 | 74.0 MB | 96.5 MB |

x86-box (Ubuntu 26.04, Python 3.14) was the planned amd64 host. Its Python has no `ensurepip` and no pip, and
installing `python3.14-venv` needs sudo, so the amd64 build ran in the container instead.

## Results

| check | arm64 (CM5) | amd64 (container) |
|---|---|---|
| build | pass | pass |
| `fractor version` on `PATH=/usr/bin:/bin` | `0.1.0.dev0`, commit `ad87c395`, frame 10, log 1 | pass |
| `fractor station --dry-run` | `WIRING OK`, 29/29 bytes bit-exact | `WIRING OK` |
| `fractor ui --no-browser`, then HTTP to the console | 200 | 200 |
| `apt-get install ./fractor_….deb` | pass: `libhamlib-utils` pulled in, `/usr/bin/fractor` and the desktop entry installed; `version` and the dry run pass from `/usr/bin` | not tried |
| `apt-get remove fractor libhamlib-utils` | pass: the CM5 back as before (its own `/usr/local/bin/rigctld` untouched) | — |

## Not yet tried

- A desktop session: the desktop entry opening the browser, and the microphone (ALSA/PulseAudio/PipeWire) through the
  frozen PortAudio.
- Ubuntu 24.04/26.04 installs of the Debian 12 build (glibc is older on Debian 12, so the build should run there).
- The station keying a rig from the package (the bench, owner).

## Addendum, 2026-12-07 22:58: the amd64 build on Ubuntu 26.04

The Debian 12 amd64 tarball unpacked on x86-box (Ubuntu 26.04 LTS, x86_64, no PortAudio installed, no install step):
`fractor version` passes, `fractor station --dry-run` prints `WIRING OK` (29/29 bytes bit-exact), and `fractor ui`
answers HTTP 200 after 3 s. The `.deb` itself was not installed there (no sudo).
