# Packaging spike, 2026-12-07 — the station and UI as one frozen macOS app

Evidence class: `sim` (the station's dry run) and a local launch; no radio. Branch `build/packaging` `22654e69`
(`packaging/fractor.spec`, `packaging/fractor_entry.py`), not for `main`. Owner 2026-12-07: per-OS packages for
the alpha, unsigned ([DECISIONS](../DECISIONS.md)).

## What was built

PyInstaller 6.22.3 (onedir, `BUNDLE` to `Fractor.app`), Python 3.13.15, NumPy 2.5.5, SciPy 1.18.1, NiceGUI 3.19.0,
on the laptop (M2 Max, macOS arm64). One executable, `fractor`, runs the repository's scripts with `runpy`: with a
command (`ui`, `station`, `tnc`, `doctor`) or a script path, so the UI's `[sys.executable, ".../fractor_tnc.py", ...]`
launch works unchanged. Build 47 s; the bundle 134 MB, PortAudio included (sounddevice's wheel).

## Results

| check | result |
|---|---|
| `fractor station --dry-run` on `PATH=/usr/bin:/bin` | `WIRING OK`, 29/29 bytes bit-exact, closed cleanly |
| `fractor ui --no-browser` | serves its page 8 s after start |
| the UI starts the always-on station | the TNC daemon launched through the frozen executable; it refuses the placeholder `N0CALL` as on a clone |

## Found on the way (each fixed in the spike or listed for the build)

1. `radio/station_config.py` reads its docstrings with `inspect.getsource`, and frozen modules carry no source:
   fixed by keeping our packages' source beside the bytecode (`module_collection_mode` `pyz+py`).
2. NiceGUI's multiprocessing resource tracker re-runs the executable with `-B -S -I -c`: fixed with
   `multiprocessing.freeze_support()`.
3. Paths derived from `__file__` (`config_store`, `station_cmd`, `app.py`) break when the scripts are compiled into
   the archive as top-level modules: fixed by running them from their files (analysed only for their imports).
4. The station's `.env` is read beside the repository root, which in a bundle is inside the app, replaced on every
   update. For the build: the configuration moves to the data directory (`datadir.py`'s
   `~/Library/Application Support/Fractor`, `~/.local/share/fractor`).
5. `rigctld` and `rigctl` are found on `PATH` only (`radio/hardware.py:740`, `scripts/gui/discovery.py:222`), and an
   app opened from Finder gets `/usr/bin:/bin:/usr/sbin:/sbin`. On macOS bundle Hamlib's `rigctld`, `rigctl`,
   `libhamlib.4.dylib` and `libusb-1.0.0.dylib` (Homebrew Hamlib 4.7.2), re-pointed with `install_name_tool`; on
   Linux depend on the distribution's package.
6. The UI's station-busy check (`session_ctl.rigctld_holding`) matches any process whose command line contains
   `rigctld` and the port: in the spike it matched the test's own shell. Harmless for an operator; noted.

## Not yet tried

- The native window (`ui.run(native=True)`, pywebview), the owner's reason for an app.
- A double-click launch from Finder of a quarantined download: Gatekeeper, and the microphone permission. An ad-hoc
  signature changes with every build, so macOS may ask for the microphone again after each update (a hypothesis).
- `fractor version` and `doctor` without git in the bundle (the commit must be written in at build time).
- Linux packages (Debian 12 / Ubuntu 24.04 / Pi OS, amd64 and arm64).
