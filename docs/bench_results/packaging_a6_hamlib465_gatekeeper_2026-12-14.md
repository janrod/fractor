# A6 without a rig: Ubuntu's Hamlib 4.6.5 on an IC-7300 stand-in, and the macOS app as a download, 2026-12-14 night

Dated record; not edited after the fact. Run unattended (owner: "go through the night, all the way through A6. We will
do a rig test in the morning"). No radio was keyed; the rigs were off. A6 had two untried paths: a real rig under
Ubuntu 26.04's packaged Hamlib (4.6.5), and the macOS app as a tester gets it, a downloaded zip through Gatekeeper.
This record takes each as far as it goes without hands or a rig; the morning's rig test and the owner's one Gatekeeper
click finish them.

## 1. The Linux leg: Hamlib 4.6.5 and the IC-7300's model (`sim`)

**The question.** On x86-box (2026-12-12, [record](x86-box_stacksim_2026-12-12.md)) Ubuntu 26.04's `rigctld` 4.6.5
answered the station's PTT read on the Dummy rig (model 1) with `RPRT -11`. A station that cannot read PTT back refuses
to key, so a Linux tester on the distribution's Hamlib might not key at all. Does it fail the same way with a real
radio's model?

**Set-up.** An `ubuntu:26.04` container (arm64, Docker on the laptop) with the distribution's `libhamlib-utils`
4.6.5-5build1 (`rigctld` SHA `8a6bd5`). The rig stand-in is Hamlib's own IC-7300 CI-V simulator
(`simulators/simic7300.c`) built from Ubuntu's 4.6.5 source package, on its own pseudo-terminal. The control is
upstream Hamlib 4.7.2 built from its tag in the same container: SHA `40f63488f`, the same build the bench Macs run.
The driver is the station's own `radio.hardware.HamlibRig` from `main` `ed96f4b1`, the tree mounted read-only. It
runs the sequence a station runs: `start()`, then `rigctld -T 127.0.0.1`, the `\set_cache 0` handshake, the PTT
guard, `preflight()`, the PTT reads, key and un-key, `release_ptt()` and `close()`. Driver, scripts and logs:
`~/fractor-bench-data/2026-12-14_A6/` on the laptop.

**Registered before any run** (21:55 JST, `REGISTRATION.md` there):
- H0: the driver reproduces x86-box's failure on 4.6.5's Dummy.
- K (known good): the IC-7300 path passes on 4.7.2 against the simulator, or H1 has no verdict.
- H1: the IC-7300 path passes on 4.6.5. It fires on any PTT read that is not `RPRT 0` or reads the wrong state.

**Two harness defects first, both in the simulator.** As registered, K failed on the first run, so H1 had no verdict.
The CI-V frames showed two simulator defects, neither of them Hamlib's:
- The simulator never answers the AGC read (`16 12`). A real IC-7300 answers it, and answers NG to an unknown `16 xx`.
- It acknowledges a PTT set as `FE FE E0 94 1C 00 01 FB FD` where a real Icom sends `FE FE E0 94 FB FD`. Both Hamlib
  versions reject that form (`RPRT -5`).

Both are patched in the harness (`sim_patch.py`).

**Results.**

| arm | Hamlib | rig | PTT read idle / keyed / un-keyed | release | close |
|---|---|---|---|---|---|
| H0 | 4.6.5 | Dummy (1) | `RPRT -11` on the first read | — | not verified |
| K | 4.7.2 | IC-7300 (3073), simulator | 0 / 1 / 0, each `RPRT 0` | CONFIRMED | verified |
| H1 | 4.6.5 | IC-7300 (3073), simulator | 0 / 1 / 0, each `RPRT 0` | CONFIRMED | verified |

H0 reproduces x86-box. K holds, and H1 holds: the IC-7300's model on Ubuntu's Hamlib reads PTT back fresh, and the
readback reaches the rig (every `t` puts a CI-V `1C 00` on the wire). Dial set and read-back (28.580 MHz) answer alike
on both versions. The simulator cannot take a data-mode or RF-power set, identically on both versions, so those are
the stand-in's limits, not 4.6.5's.

**What the source says.** For model 3073, `rigctl -u` prints the same capabilities on 4.6.5 and 4.7.2, byte for byte
apart from the version line: PTT get and set, every level, every mode. `icom_set_ptt` and `icom_get_ptt` are identical
in the two releases. `icom_get_level` differs only in how the AGC values map. Most of `ic7300.c`'s change is the
IC-7300MK2 (model 3094), which 4.6.5 lacks. The Dummy's `RPRT -11` is the Dummy's: 4.6.5's Dummy declares no PTT, and
4.7.0 gave it one. The models in 4.7.2's table and not in 4.6.5's: 11 (GQRX), 1051 (FTX-1), 2058, 3093, 3094 (IC-7300MK2),
9001, 40001, 40002, 41001, 42001 (`models_465_vs_472.txt`).

**The FTX-1's number is another radio on 4.6.5** (fixed on the same branch, `d12f29bc`). Model 1051 is not missing
from 4.6.5's table: there it is the Guohe Q900 (`RIG_MAKE_MODEL(RIG_YAESU, 51)`), which 4.7.0 moved to 40002 to give
1051 to the FTX-1. Both guards written on 2026-12-12 for this case assumed 4.6.5 has no 1051:
- The console's `hamlib_gap` checked only that 1051 is in `rigctl -l`, which it is, as the Q900, so it said nothing.
- The station's "Unknown rig num" hint never fires, because `rigctld -m 1051` starts. In the container, `main`'s
  station started 4.6.5's Q900 backend for an FTX-1F; on a real port it would have driven the radio with it.

The station now refuses a model in `MIN_HAMLIB` (1051: 4.7) before `rigctld` launches when the installed version is
older, and the console reads the gap from the version: "its model 1051 is the Guohe Q900; needs Hamlib 4.7 or later".

**A station defect found on the way** (fixed on `fix/level-read-oob` `a9e6bfd5`). With the simulator still silent on
the AGC read, `main` failed the bring-up. The preflight's AGC note timed out at the 3 s operation timeout. The timeout
dropped the main `rigctld` socket, and the next `T 1` failed "transport dropped". `_read_agc` says the note never
fails the bring-up, and `get_level` says a missing meter is not a fault; both were broken whenever a read went
unanswered. The fix has two parts:
- A level read goes over its own short-lived connection, the pattern `_mode_list` and the watchdog use, and a timeout
  is `None`. This also takes the drive calibration's meter thread off the main socket's reply stream.
- The preflight's AGC read waits past Hamlib's own retries: 4.6.5 tried the read 4 times, 2.1 s apart, about 8.5 s.
  A read abandoned mid-flight leaves `rigctld` busy, so the next command times out behind it. A rig that did not
  answer is remembered per process, so a held station pays the wait once.

With the fix, 4.6.5 against the AGC-silent simulator keys, reads 0 / 1 / 0 and releases CONFIRMED, where `main` failed;
K and H1 hold on it too. A real IC-7300 answers the AGC read, so the bench never met this. A tester's radio that
ignores a read its Hamlib model claims would have.

**What it means.** An IC-7300 is expected to work on Ubuntu 26.04's Hamlib; x86-box's failure belongs to the Dummy
rig. A rig Hamlib 4.6.5 does not know (the FTX-1, the IC-7300MK2) needs a newer Hamlib; for the FTX-1 the
console and the station now name the version. Not shown: a real radio's firmware on 4.6.5. That is the morning's rig test, an IC-7300 on a
Linux machine running the distribution's Hamlib.

## 2. The macOS leg: the app as a download (`sim`)

**Build.** `packaging/build_macos.sh` on a clean worktree of `main` `ed96f4b1`, in a fresh venv (Homebrew Python
3.13, PyInstaller 6.22.3, pywebview, `requirements.txt`; the 2026-12-07 build venv had been removed): 52 s, a 148 MB
`Fractor.app` and a 61 MB zip, `Fractor-0.1.0.dev0-ed96f4b1-macos-arm64.zip` (SHA-256 `00f6332c…`).

**As a tester gets it.** On the bench-b (macOS 27.2): the zip in `~/Downloads`, carrying the quarantine attribute a
browser writes (`0083;…;Safari;<UUID>`), opened with Archive Utility.

| check | result |
|---|---|
| quarantine carried to the extracted app and its binary | yes, as a real download |
| signature | ad hoc (PyInstaller's), `codesign --verify --deep --strict`: valid on disk, satisfies its Designated Requirement; 1478 sealed files |
| symlinks through the zip | 111 of 111 kept (`ditto -c -k --keepParent`) |
| `spctl -a -t exec` | rejected, as an unsigned app is |
| `open -n` on the quarantined app | did not launch; `open` waited until stopped (the Gatekeeper prompt) |
| from a read-only disk image, cwd `/`, `PATH=/usr/bin:/bin`: `fractor version` | names `0.1.0.dev0`, commit `ed96f4b1`, frame 10 |
| the same: `fractor station --dry-run` | `WIRING OK`, 29/29 bytes bit-exact |
| the same: `fractor ui --no-browser` | HTTP 200 after 4 s, nothing in its log |

Two failure modes are ruled out. The seal is valid, so macOS will not call the app "damaged", the prompt with no Open
Anyway. And nothing writes into the bundle, so the read-only, translocated copy that Open Anyway runs works.

**Not shown.** The prompt's wording and the Open Anyway click are the owner's: one double-click on the bench-b's
`~/Downloads/a6test/Fractor.app` (the prompt may already be on its screen), then System Settings → Privacy & Security
→ Open Anyway, then the microphone prompt. An ad-hoc signature changes with every build, so each new build asks for
the microphone again; testers should expect that. Over ssh, macOS 27's log keeps Gatekeeper's lines private, and the
screen could not be captured.

## Addendum 2026-12-14 22:54: the morning's package on Ubuntu 26.04

The amd64 package for the morning's rig test, built from the merge tree `bc0b2623` in Docker
(`python:3.11-slim-bookworm`, `linux/amd64`, about 2 min), 75 MB: `fractor_0.1.0~dev0+bc0b2623_amd64.deb`. Installed
with apt in a clean `ubuntu:26.04` amd64 container, it pulled Ubuntu's `libhamlib-utils` 4.6.5-5build1 and PortAudio
19.7.0. As a normal user, `rigctld --version` reads 4.6.5, `fractor version` names `bc0b2623`, `fractor doctor
--no-hardware` reads "install OK" (warnings only for the unset callsign and antenna), `fractor station --dry-run`
prints `WIRING OK` (29/29 bytes bit-exact), and `fractor ui --no-browser` serves the console in 3 s. The 2026-12-11
Linux checks ran on Ubuntu 24.04; this is the first on 26.04. The same file is in x86-box's home for the morning.
