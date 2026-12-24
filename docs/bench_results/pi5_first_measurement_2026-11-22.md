# The receiver on a real Pi 5 (CM5), first measurement — 2026-11-22

WS-R, BACKLOG 8b's first step ("today's receiver measured on a real Pi 5"). Evidence class `passband-sim` on named
hardware: simulated or recorded audio, timed on the Pi. Nothing here is `RF-bench` or `real-HF`; no radio was
attached and nothing keyed. Brief: `~/fractor-bench-data/pi5/BRIEF.md` (owner session, 2026-11-22).

## The machine

| | |
|---|---|
| model (`/proc/device-tree/model`) | Raspberry Pi Compute Module 5 Lite Rev 1.0 (`raspberrypi,5-compute-module brcm,bcm2712`, revision `e041a0`) |
| carrier | ClockworkPi uConsole (`dtoverlay=cm5-host-uconsole-cm5`): handheld cooling and power, not a Pi 5 board's |
| CPU | 4 × Cortex-A76, 2.4 GHz maximum |
| RAM | 15 GiB (+ 511 MiB swap, unused) |
| OS | Debian 12 bookworm, aarch64, kernel `7.1.4-v8-16k+` (16 KiB pages) |
| Python | 3.11.2 (Debian's), venv: numpy 2.4.6, scipy 1.17.1 (scipy-openblas 0.3.31, `DYNAMIC_ARCH`, pinned to one thread) |
| governor | `ondemand` as found; set to `performance` (sudo) for every timed run, 2400 MHz read before each run; restored afterwards |
| power | on AC throughout (`axp22x-ac online=1`), battery charging at 100% |
| load | desktop session idle (labwc, load 0.00 before the first run); each timed process pinned to core 2 (`taskset -c 2`) |

The temperature and throttle state before and after every run are in the tables' notes and in the run logs.

## Trees

- `main` at `2f6fc66`, with one instrument fix on top (below), as `a1793be` on the Pi.
- `rx/frame-driven-step4` at `4f8aa30` (unmerged; PRD `docs/reference/prd_frame_driven_receiver_2026-11-22.md`).

Shipped by git bundle (`main`, `rx/frame-driven-step4`), cloned on the Pi; nothing pushed. The raw logs, the run wrappers and the JSON outputs are in
`~/fractor-bench-data/pi5/logs_2026-11-22/`, outside the repo.

## Falsifier, as written before step 2 ran

Copied from the brief, which was written before any Pi run (16:14). This record was opened while the first
envelope run was in flight, before any result had been read.

The Pi 5 is **not** real-time capable with today's receiver if any of these holds:
- a selectable coherent rung's envelope RTF is ≥ 0.8 (the detect budget's share, `DEFAULT_DETECT_BUDGET_FRAC`);
- on the branch, an idle bench window's CPU exceeds 0.8× its audio length;
- any CONNECT goes unheard on the Pi where the laptop heard it.

This is a hypothesis test, not a gate. If it does not fire, the next bar is the reply window: the decode inside the
declared turnaround (BACKLOG R-env, ≈ 1.05 s against 0.5 s), not attempted here.

## Step 1: install

`python3 scripts/check_fresh_install.py` on the Pi (Debian's `/usr/bin/python3`, 3.11.2) failed before its first
step on `main` (`2f6fc66`): `TarFile.extractall()` got an unexpected keyword argument `filter`. The `filter=`
argument arrived in Python 3.11.4, and Debian 12 ships 3.11.2, inside the declared 3.11 floor
(`requires-python = ">=3.11"`). The T-ci record passed on Debian 12 only because its Docker image carried 3.11.17.

This is an instrument defect, so it was fixed without a gate (on `wsr/pi5-measure`): extract with
`filter="data"` where `tarfile.data_filter` exists, plainly otherwise. The archive is the repo's own HEAD. On the
fixed tree every step passes on the Pi: every file compiles, the venv, `pip install -r requirements.txt` (aarch64
wheels for everything; `libportaudio2` already installed), the six runtime imports, the station's `--dry-run`
prints `WIRING OK`, the editable install and the out-of-checkout imports. So the operator install works on a CM5
with stock Debian 12.

Whether anything else in the tree needs Python > 3.11.2 is not known: the compile step passed, but the suite was not
run on the Pi.

## Step 2: the envelope per rung (main)

`scripts/run_realtime_envelope.py --seeds 3 --reps 3` on `main`, at T/2 (the default), pinned to core 2, run twice
(passes 1 and 2, 17:26–17:28 and 18:07–18:09 on the Pi's clock). It times one `RungLink.receive_burst` per burst:
eight frames on a coherent rung, one on a robust rung, at the rung's floor + 3 dB on the calibrated passband channel
(CFO 8 Hz), median of 9. RTF = receive CPU / burst airtime; 1/RTF is "× real time". The state before and after:
40.0 → 43.9 °C (pass 1), 47.7 → 48.3 °C (pass 2), `throttled=0x0` both times, 2400 MHz, on AC.

The laptop column is the last laptop record, `wsr_algorithms_first_2026-11-06.md` (M2 Max, its "new" tree). It
gives rung 3, 0 and 15 singly and the rest as groups, so the ratio is per group where the record groups. That
tree predates the Doppler feed, v8 and the 11-12 rung-4 splice, so the ratio carries the tree difference too. The
laptop was not re-run (another session's real-time campaign held it). A same-tree laptop run is owed.

| rung | frames | SNR dB@4k | airtime s | Pi CPU s (pass 1 / 2) | Pi RTF | Pi × real time (1 / 2) | laptop × real time (11-06) | Pi / laptop | decoded |
|---|---|---|---|---|---|---|---|---|---|
| 3 (anchor) | 8 | +4.0 | 12.15 | 0.239 / 0.231 | 0.020 | 50.9 / 52.7 | 91.6 | 0.56–0.58 | 24/24, 24/24 |
| 10 | 8 | +0.0 | 23.13 | 0.464 / 0.448 | 0.020 | 49.9 / 51.6 | 79.3–96.8 (group) | ≈ 0.5 | 24/24, 24/24 |
| 13 | 8 | +6.4 | 23.13 | 0.463 / 0.443 | 0.020 | 49.9 / 52.3 | (group) | ≈ 0.5 | 24/24, 24/24 |
| 11 | 8 | +8.2 | 18.35 | 0.338 / 0.327 | 0.018 | 54.2 / 56.2 | (group) | ≈ 0.6 | 24/24, 24/24 |
| 2 | 8 | +11.5 | 4.81 | 0.112 / 0.107 | 0.023 | 43.0 / 44.9 | (group) | ≈ 0.5 | 24/24, 24/24 |
| 1 | 8 | +12.3 | 3.75 | 0.092 / 0.086 | 0.024 | 40.9 / 43.6 | (group) | ≈ 0.5 | 24/24, 24/24 |
| 12 | 8 | +12.7 | 12.15 | 0.313 / 0.300 | 0.026 | 38.8 / 40.6 | (group) | ≈ 0.45 | 24/24, 24/24 |
| 0 | 8 | +20.9 | 3.06 | 0.180 / 0.177 | 0.059 | 17.0 / 17.3 | 41.7 | 0.41 | 24/24, 24/24 |
| 15 (64-QAM, `--top-rung`) | 8 | +26.7 | 6.68 | 0.871 / 0.863 | 0.130 | 7.7 / 7.7 | 22.2 | 0.35 | 24/24, 24/24 |
| 8 | 1 | −0.3 | 13.26 | 0.341 / 0.338 | 0.026 | 38.9 / 39.3 | 88–235 (group) | ≈ 0.3–0.45 | 3/3, 3/3 |
| 9 | 1 | −4.2 | 18.16 | 0.597 / 0.591 | 0.033 | 30.4 / 30.7 | (group) | | 3/3, 3/3 |
| 7 | 1 | −8.2 | 25.56 | 0.512 / 0.501 | 0.020 | 49.9 / 51.0 | (group) | | 3/3, 3/3 |
| 4 | 1 | −9.2 | 29.68 | 0.468 / 0.448 | 0.016 | 63.4 / 66.2 | (group) | | 3/3, 3/3 |
| 14 | 1 | −11.4 | 42.76 | 0.786 / 0.787 | 0.018 | 54.4 / 54.4 | (group) | | 3/3, 3/3 |
| 5 | 1 | −15.1 | 17.72 | 0.242 / 0.244 | 0.014 | 73.1 / 72.7 | (group) | | 3/3, 3/3 |
| 6 | 1 | −19.7 | 45.76 | 0.827 / 0.847 | 0.018 | 55.3 / 54.0 | (group) | | 3/3, 3/3 |

The two passes agree within 5% on every rung. The worst selectable coherent rung is rung 15 at RTF 0.130
(7.7× real time); the shipped top, rung 12, is 0.026; rung 0 is 0.059. Every coherent rung is at least 6× under
the falsifier's 0.8. The Pi runs at about half the M2 Max's speed on the 16-QAM/8PSK rungs, and at about a third
on rung 15 (`passband-sim`, one `receive_burst` a burst, on the trees named).

This envelope is one single-rung pass a burst. It is not the station's receive: a window can run several passes
(the commanded rung, the previous command, the anchor, robust candidates), plus detection on every block. Step 3
measures that whole receive.

## Step 3: the idle window, both receivers

**Method.** The eleven RF-bench idle windows of 2026-11-22 were used: s241–s251, the responder's
`resp/resp_connect_1.npy` (48 kHz) and `resp/resp.jsonl`, copied from `~/fractor-bench-data/2026-11-22_bench/`.
Each window was replayed through the station's own `RxTurn.receive_streaming` on a `MockStreamingCapture`, one
window a process, pinned to core 2. The driver is `scripts/pi/replay_idle_window.py` on this branch. It is the
frame-driven step-1 replay (`f2q/replay_fd.py`) with its frame-driven assertion dropped, so the same driver runs
both trees. It prints the window's `time.process_time` CPU, the audio's length, and the keep-up ratio (CPU / audio
length; below 1 keeps up). It also prints the frames heard, the resolution instant on the mock clock, and the
receiver's accounting. Each tree was replayed twice (passes 1 and 2).

**What the lag column is.** The mock clock does not advance with CPU, so the resolution instant is where the
receiver decides, not when it would decide in real time on this CPU. The column is that instant minus the
CONNECT's end, taken as the logged `reply_at_s` + 1.99 s, the rung-3 CONNECT's length. s241's opening CONNECT was
decoded live on robust rung 7, not rung 3, so that formula does not apply to it: its −8.8 s is not a lag. In real
time the lag adds the CPU of the decode that resolves the window; that is the reply-window bar (BACKLOG R-env),
not measured here.

**The branch, `rx/frame-driven-step4` at `4f8aa30`.** Passes 1 (17:28–17:36) and 2 (18:09–18:17): 42.8 → 48.3 °C
peak, `throttled=0x0` throughout, 2400 MHz, AC.

| window | audio s | heard (1 / 2) | resolved s | lag s | CPU s (1 / 2) | keep-up (1 / 2) | coherent triggers / confirmed | span decodes / failed | crawl detections / decodes |
|---|---|---|---|---|---|---|---|---|---|
| s241 | 79.19 | CONNECT / CONNECT | 65.7 | (robust CONNECT) | 21.06 / 20.88 | 0.266 / 0.264 | 190 / 8 | 9 / 8 | 2 / 1 |
| s242 | 69.89 | CONNECT / CONNECT | 57.8 | −0.31 | 11.86 / 11.88 | 0.170 / 0.170 | 186 / 6 | 8 / 7 | 6 / 2 |
| s243 | 74.60 | CONNECT / CONNECT | 65.2 | −0.29 | 17.57 / 17.49 | 0.236 / 0.234 | 228 / 7 | 8 / 7 | 2 / 1 |
| s244 | 73.77 | CONNECT / CONNECT | 65.8 | −0.34 | 17.21 / 17.26 | 0.233 / 0.234 | 211 / 7 | 8 / 7 | 2 / 1 |
| s245 | 62.46 | CONNECT / CONNECT | 56.2 | −0.33 | 10.62 / 10.55 | 0.170 / 0.169 | 158 / 5 | 7 / 6 | 5 / 2 |
| s246 | 83.37 | CONNECT / CONNECT | 67.5 | −0.30 | 22.70 / 22.75 | 0.272 / 0.273 | 239 / 8 | 9 / 8 | 3 / 1 |
| s247 | 59.73 | CONNECT / CONNECT | 55.1 | −0.36 | 11.00 / 11.03 | 0.184 / 0.185 | 184 / 5 | 7 / 6 | 5 / 2 |
| s248 | 68.46 | CONNECT / CONNECT | 66.0 | −0.36 | 12.97 / 12.94 | 0.189 / 0.189 | 204 / 7 | 8 / 7 | 2 / 1 |
| s249 | 56.92 | CONNECT / CONNECT | 53.1 | −0.30 | 15.94 / 15.93 | 0.280 / 0.280 | 359 / 5 | 7 / 6 | 4 / 2 |
| s250 | 85.61 | CONNECT / CONNECT | 71.6 | −0.29 | 18.26 / 18.34 | 0.213 / 0.214 | 213 / 9 | 10 / 9 | 3 / 1 |
| s251 | 61.95 | CONNECT / CONNECT | 53.4 | −0.29 | 15.86 / 15.91 | 0.256 / 0.257 | 359 / 5 | 7 / 6 | 5 / 2 |

The branch heard 11 of 11 CONNECTs in both passes, each at the same instant to 0.1 s, and resolved each at about
its key-down end (−0.29 to −0.36 s against the rung-3 formula). The window CPU was 10.6–22.8 s, a keep-up ratio of
0.169–0.280, and the passes agree within 1%. On the laptop the same eleven windows ran 3.5–7.6 s a window (M2 Max,
under the stack-sim campaign's load, `rx_frame_driven_audit_2026-11-22.md` §13), so the Pi takes about 3× as long.
The laptop record gives a range, not a per-window table, so the ratio is a range too.

Where the branch's CPU goes, from its own counters: coherent detection took 5.5–11.0 s a window (`coherent_detect_s`)
and the crawl detector 1.7–2.4 s. Each window confirmed 5–9 coherent starts, of which all but one span decode failed:
the peer's ramp and CW ID pass the PN confirmation, and each costs a full span decode. s249 and s251 ran 359
coherent triggers against 158–239 elsewhere, and spent 10.9–11.0 s in detection. This is a hypothesis for where
the Pi margin goes next: the false confirmations and the trigger count, not the CONNECT's own decode.

**Main, `2f6fc66` (+ the checker fix).** Pass 1 (17:36–18:07): 47.2 → 49.4 °C peak, `throttled=0x0`, 2400 MHz, AC.

| window | audio s | heard | resolved s | lag s | CPU s (pass 1) | keep-up (pass 1) | decode calls / frames | detect polls |
|---|---|---|---|---|---|---|---|---|
| s241 | 79.19 | CONNECT | 65.8 | (robust CONNECT) | 158.64 | 2.003 | 21 / 61 | 658 |
| s242 | 69.89 | CONNECT | 57.8 | −0.31 | 127.96 | 1.831 | 19 / 59 | 578 |
| s243 | 74.60 | CONNECT | 65.3 | −0.19 | 150.46 | 2.017 | 21 / 56 | 653 |
| s244 | 73.77 | CONNECT | 65.9 | −0.24 | 139.25 | 1.888 | 19 / 57 | 659 |
| s245 | 62.46 | CONNECT | 56.2 | −0.33 | 129.22 | 2.069 | 16 / 54 | 562 |
| s246 | 83.37 | CONNECT | 67.6 | −0.20 | 169.90 | 2.038 | 21 / 59 | 676 |
| s247 | 59.73 | CONNECT | 55.2 | −0.26 | 112.25 | 1.879 | 16 / 54 | 552 |
| s248 | 68.46 | CONNECT | 66.2 | −0.16 | 124.14 | 1.813 | 18 / 54 | 662 |
| s249 | 56.92 | CONNECT | 53.1 | −0.30 | 127.56 | 2.241 | 16 / 52 | 531 |
| s250 | 85.61 | CONNECT | 71.7 | −0.19 | 208.89 | 2.440 | 23 / 65 | 717 |
| s251 | 61.95 | CONNECT | 53.4 | −0.29 | 120.63 | 1.947 | 17 / 53 | 534 |

Pass 2 (18:17–18:48, 48.3–50.5 °C, `throttled=0x0`) heard all eleven at the same instants. The CPU was 158.85,
127.79, 150.37, 139.78, 129.16, 170.20, 112.24, 123.93, 127.52, 208.79 and 120.41 s (s241 → s251), a keep-up ratio
of 1.81–2.44, within 0.5% of pass 1 on every window.

Main heard all eleven CONNECTs too, but only because the mock clock waits for the decoder. Its window CPU was
112–209 s, a keep-up ratio of 1.81–2.44: on this Pi main spends about twice the window's length decoding it, so in
real time it falls behind and its windows overrun. On the laptop, main's `_decode_span` calls alone took 40.6–67.0 s on s244, s248 and
s250 (`prd_frame_driven_receiver_2026-11-22.md`, "Why"). The Pi's figure is the whole window, decodes plus detection
polls, and those three ran 139.3, 124.1 and 208.9 s. That is about 2–3.5× the laptop's decode-only range, an upper
bound on the Pi/laptop ratio for main, with a loose pairing (the laptop gives a range over the three). Window for window,
the branch spends 8–12× less CPU than main on the Pi (s250: 18.3 against 208.9 s).

## Step 4: the Rust kernels

rustup's minimal profile installed rustc 1.100.0 on the Pi. `cargo test --release` passes in both crates on
aarch64, golden vectors included (`fractor_fec`, the min-sum LDPC decoder; `fractor_modem`, the T/2 equalizer, FIR,
demap and acquisition). So the kernels are bit-exact (FEC) and within tolerance (modem) on this CPU, as on the
laptop. The kernel benches were pinned to core 2 and run twice (18:51, 45.5 → 46.1 °C, `throttled=0x0`): the Rust
`examples/bench` against `rust/tools/bench_bp_python.py` and `bench_eq_python.py`, median of 21 per case. These are
kernel ratios only. Nothing here is wired into the receiver.

| kernel | case | Pi Python µs | Pi Rust µs | Pi Python / Rust (pass 1 / 2) | laptop Python / Rust |
|---|---|---|---|---|---|
| min-sum LDPC | all 30 cases, summed | | | 2.32 / 2.32 | 3.6× (2026-10-21, against the pre-11-06 Python) |
| | per code (5 codes) | | | 2.16–2.58 / 2.18–2.58 | |
| T/2 equalizer | rung 3 (leads 0/1/2) | 2826–2836 | 1146–1160 | 2.45–2.47 / 2.45–2.47 | 2.3–2.6× (`rust_banded_eq_2026-11-06.md`) |
| | rung 10 | 2816–2837 | 1149–1152 | 2.47 / 2.45 | 2.4× |
| | rung 12 (leads 0/1/2) | 3872–3923 | 1869–1874 | 2.07–2.09 / 2.08–2.10 | 1.8–1.9× |
| | rung 15 (calls 0/2) | 3874–3918 | 1868–1872 | 2.07–2.08 / 2.09–2.10 | 1.9–2.0× |

On the equalizer the Pi keeps the laptop's Rust advantage, 2.1–2.5× against 1.8–2.6×, so Rust is not losing ground
on the A76. Both sides are about 3× slower than the M2 Max (rung 3 Python 2830 against 939 µs, Rust 1147 against
390 µs). The LDPC's laptop figure is from 2026-10-21, before the 11-06 run-form min-sum sped the Python up, so the
Pi's 2.3× cannot be set against it. A same-day laptop run of `bench_bp_python.py` is owed.

## Void runs

None of the timed runs is void: every timed run was on AC at 2400 MHz under `performance`, and `throttled=0x0`
held before and after each of them (peak 51.0 °C). The one failed run was the first `check_fresh_install.py` on
`main`, an instrument defect, not a timing (step 1). The replay driver's process time includes about 20 s of
imports and station build a window. That time sits outside the timed `receive_streaming` span and is not in the
tables.

## The falsifier, read

| clause | bar | measured on the Pi | fired? |
|---|---|---|---|
| a selectable coherent rung's envelope RTF | ≥ 0.8 | worst rung 15 at 0.130 (rung 12, the shipped top, 0.026) | no |
| on the branch, an idle bench window's CPU | > 0.8× its audio | 0.169–0.280 (11 windows × 2 passes) | no |
| a CONNECT unheard on the Pi that the laptop heard | any | 11/11 heard on both trees, both passes | no |

The falsifier does not fire: on this hypothesis test the CM5 is real-time capable with the frame-driven receiver
(`passband-sim` on named hardware, recorded RF-bench audio). Main, the shipped receiver, is not. Its idle windows
cost 1.81–2.44× their audio, so in real time it would fall behind on every one of the eleven bench windows. The
falsifier's window clause was written for the branch, so this is not a firing; it is the reason the branch matters.

## What it means

- **For BACKLOG 8b.** The Pi 5's real-time question now hangs on which receiver ships, not on the CPU. With main,
  the Pi does not keep up with an idle window. With the frame-driven receiver it keeps up with 3.6–5.9× margin
  (keep-up 0.17–0.28), and every single-rung decode runs ≥ 7.7× real time. This supports (b), the recommended
  option: ship the alpha on desktops, and let the Pi 5 join the build that carries the frame-driven receiver once
  its own falsifiers hold and the reply window is measured. (a) becomes plausible only if the frame-driven
  receiver is in the alpha. The owner decides.
- **The next bar is the reply window** (BACKLOG R-env): the decode that resolves a window must finish inside the
  declared turnaround (≈ 1.05 s measured against 0.5 s). Not measured here. As a hypothesis: on the laptop a
  CONNECT's own span decode cost 0.13–0.15 s CPU (`rx_frame_driven_audit_2026-11-22.md` §10), and the Pi runs about
  3× slower, so ≈ 0.4–0.5 s, which is inside 1.05 s but not clearly inside 0.5 s.
- **For the Rust port (R2).** The Pi needs no port to keep up idle on the branch. The port's case is now latency (the
  reply window) and margin, not throughput. The kernels hold their laptop ratios on the A76 (equalizer 2.1–2.5×,
  LDPC 2.3×). On the branch's idle windows, detection, not decoding, is the biggest cost (coherent detection 5.5–11
  of 10.6–22.8 s), and false PN confirmations on the peer's ramp and CW ID each cost a span decode. A hypothesis
  for the next lever: detection (Schmidl–Cox and the PN confirmation) before the decode kernels.
- **The Pi 4 aspiration.** Measured the same evening on a CM4 (below). The hypothesis written here first (A72
  2–3× slower than the A76) was wrong: the CM4 runs the receiver 3.0–4.6× slower than the CM5.

## Addendum: the Pi 4 (CM4), the same evening

The owner offered a second board on the LAN (19:00). The method and the trees are the CM5's. The bars are the
falsifier's, applied unchanged to the Pi 4: I wrote that down after the first replay window had been read (s241,
0.932) and before the other ten.

**The machine.** Raspberry Pi Compute Module 4 Rev 1.1 (`raspberrypi,4-compute-module brcm,bcm2711`, revision
`c03141`), the Pi 4's silicon: 4 × Cortex-A72 at 1.5 GHz maximum. It sits in a second ClockworkPi uConsole
(`dtoverlay=cm5-host-uconsole`). 3.7 GiB RAM. Debian 13 trixie (DragonOS image), kernel `6.12.67-v8+`,
Python 3.13.5. The venv is pinned to the CM5's numpy 2.4.6 and scipy 1.17.1, so the Python version (3.13 against
3.11) is the one software difference left between the boards. `ondemand` as found, `performance` for the timed runs
at 1500 MHz. On AC throughout, battery charging at 90–95%. `throttled=0x0` before and after every run, 38.4–43.8 °C.
SSH was off on the image, and the service failed until the owner regenerated its host keys (`ssh-keygen -A`).
`check_fresh_install.py` passes on the branch tree with Debian 13's Python 3.13.5.

**Envelope (`main`'s receiver, T/2, two passes within 8%).**

| rung | Pi 4 RTF (1 / 2) | Pi 4 × real time | CM5 × real time | CM4 / CM5 CPU | decoded |
|---|---|---|---|---|---|
| 3 | 0.082 / 0.085 | 12.1 / 11.8 | 50.9 / 52.7 | 4.2–4.5 | 24/24 |
| 10 | 0.088 / 0.087 | 11.3 / 11.5 | 49.9 / 51.6 | 4.4–4.5 | 24/24 |
| 13 | 0.087 / 0.085 | 11.5 / 11.8 | 49.9 / 52.3 | 4.3–4.4 | 24/24 |
| 11 | 0.071 / 0.070 | 14.1 / 14.2 | 54.2 / 56.2 | 3.8–3.9 | 24/24 |
| 2 | 0.099 / 0.098 | 10.1 / 10.2 | 43.0 / 44.9 | 4.3–4.4 | 24/24 |
| 1 | 0.100 / 0.094 | 10.0 / 10.6 | 40.9 / 43.6 | 4.1 | 24/24 |
| 12 | 0.104 / 0.104 | 9.7 / 9.6 | 38.8 / 40.6 | 4.0–4.2 | 24/24 |
| 0 | 0.240 / 0.222 | 4.2 / 4.5 | 17.0 / 17.3 | 3.8–4.1 | 24/24 |
| 15 | 0.483 / 0.467 | 2.1 / 2.1 | 7.7 / 7.7 | 3.6–3.7 | 24/24 |
| robust 4–9, 14 | 0.052–0.128 | 7.8–19.4 | 30.4–73.1 | 3.4–4.0 | 3/3 each |

The worst coherent rung is rung 15 at 0.483, so the envelope clause holds on the Pi 4 too. Rung 15 is the opt-in
top (`--top-rung`); rung 12, the shipped top, runs at 0.104.

**Idle window, the frame-driven receiver (two passes within 1%).**

| window | audio s | heard | CPU s (1 / 2) | keep-up (1 / 2) | CM5 keep-up | coherent detection s |
|---|---|---|---|---|---|---|
| s241 | 79.19 | CONNECT ×2 | 73.84 / 73.22 | **0.932 / 0.925** | 0.266 | 24.8 |
| s242 | 69.89 | CONNECT ×2 | 42.51 / 42.03 | 0.608 / 0.601 | 0.170 | 23.3 |
| s243 | 74.60 | CONNECT ×2 | 62.03 / 61.32 | **0.831 / 0.822** | 0.236 | 28.3 |
| s244 | 73.77 | CONNECT ×2 | 61.14 / 61.13 | **0.829 / 0.829** | 0.233 | 26.6 |
| s245 | 62.46 | CONNECT ×2 | 37.69 / 37.61 | 0.603 / 0.602 | 0.170 | 20.2 |
| s246 | 83.37 | CONNECT ×2 | 80.52 / 80.30 | **0.966 / 0.963** | 0.272 | 29.6 |
| s247 | 59.73 | CONNECT ×2 | 39.36 / 39.33 | 0.659 / 0.658 | 0.184 | 22.7 |
| s248 | 68.46 | CONNECT ×2 | 46.24 / 46.43 | 0.676 / 0.678 | 0.189 | 25.7 |
| s249 | 56.92 | CONNECT ×2 | 56.55 / 56.52 | **0.994 / 0.993** | 0.280 | 39.5 |
| s250 | 85.61 | CONNECT ×2 | 64.70 / 64.23 | 0.756 / 0.750 | 0.213 | 27.3 |
| s251 | 61.95 | CONNECT ×2 | 56.50 / 56.53 | **0.912 / 0.912** | 0.257 | 39.2 |

Every CONNECT was heard at the CM5's instants, on the mock clock. The keep-up ratio was 0.601–0.994, and 6 of 11
windows are over the 0.8 bar in both passes, so the falsifier's idle-window clause fires on the Pi 4. The CM4 takes
3.0–3.6× the CM5's CPU window for window. Coherent detection is 20–40 s of each window, a third to two-thirds of the
CPU. The two windows with 359 coherent triggers (s249, s251) spend 39 s in it and sit at 0.99 and 0.91. The
crawl detector takes 5.6–8.1 s.

**Idle window, `main`, one pass on the laptop's three traced windows.**

Pass 1 (20:26–20:58, 40.4–42.3 °C, `throttled=0x0`):

| window | audio s | heard | CPU s | keep-up | CM5 keep-up | decode calls / frames |
|---|---|---|---|---|---|---|
| s244 | 73.77 | CONNECT | 487.81 | 6.612 | 1.888 | 19 / 57 |
| s248 | 68.46 | CONNECT | 427.28 | 6.241 | 1.813 | 18 / 54 |
| s250 | 85.61 | CONNECT | 713.01 | 8.329 | 2.440 | 23 / 65 |

`main` takes 3.4–3.5× the CM5's CPU and runs 6.2–8.3× behind real time. It would fall far behind any idle window,
and hears its CONNECTs here only because the mock clock waits.

**Rust kernels.** rustc 1.100.0. `cargo test --release` passes in both crates on the A72. Benches pinned to core 2,
two passes (21:01–21:02, 39.4–40.9 °C, `throttled=0x0`):

| kernel | case | Pi 4 Python µs | Pi 4 Rust µs | Pi 4 Python / Rust (1 / 2) | CM5 Python / Rust |
|---|---|---|---|---|---|
| min-sum LDPC | all 30 cases, summed | | | 3.08 / 3.09 | 2.32 |
| | per code | | | 2.86–3.33 / 2.85–3.38 | 2.16–2.58 |
| T/2 equalizer | rung 3 (leads 0/1/2) | 13376–13439 | 3823–3848 | 3.48–3.49 / 3.50–3.51 | 2.45–2.47 |
| | rung 10 | 13399–13408 | 3857–3875 | 3.46 / 3.47 | 2.45–2.47 |
| | rung 12 (leads 0/1/2) | 17442–17623 | 6061–6161 | 2.88–2.89 / 2.83–2.88 | 2.07–2.10 |
| | rung 15 (calls 0/2) | 17405–17555 | 6055–6071 | 2.89–2.90 / 2.87–2.88 | 2.07–2.10 |

Rust's advantage grows on the A72: 2.9–3.5× on the equalizer and 3.1× on the LDPC, against 2.1–2.5× and 2.3× on
the A76. The Python kernels slow down more than the Rust ones: the rung-3 equalizer takes 4.7× the CM5's time in
Python (13.4 against 2.83 ms) and 3.3× in Rust (3.84 against 1.15 ms). These are kernel ratios only. On the Pi 4
the port buys more than on the Pi 5, and that is where it is needed.

**What the Pi 4 means.** The frame-driven receiver does not keep up idle on a Pi 4 with margin: it averages about
0.8 of real time, and its worst window sits at 0.99. In real time the detection backlog would sit on the edge of
falling behind, and any decode on top (a frame, a reply) pushes it over. `main` falls far behind. For the
aspiration, the lever these numbers point at is detection: Schmidl–Cox over every sub-window, and the false PN
confirmations on the peer's ramp and CW ID. That is a hypothesis, not a measurement of a fix. A 1.25× cut in window
CPU would bring every window inside 0.8. Rust buys more on the A72 than on the A76 (above), so the port is the
second lever on this board. Neither lever is measured on the receiver. Stack-sim on the two boards (the owner's
proposal, 19:45) would show whether a 0.8–1.0 keep-up breaks a session in real time.

| clause (applied to the Pi 4 unchanged) | bar | on the CM4 | fired? |
|---|---|---|---|
| a selectable coherent rung's envelope RTF | ≥ 0.8 | worst rung 15 at 0.483 (rung 12 0.104) | no |
| on the branch, an idle bench window's CPU | > 0.8× its audio | 0.601–0.994, 6 of 11 windows over, both passes | **yes** |
| a CONNECT unheard that the laptop heard | any | 11/11 on the branch, 3/3 on `main` | no |

Verdict: with today's receiver, a Pi 4 is not real-time capable. The frame-driven receiver alone leaves it on the
edge, and `main` far behind. The Pi 5 is the floor, as G4 states it (owner, 2026-11-22). The Pi 4 stays an
aspiration that would need detection made cheaper and probably the Rust port. Raw logs:
`~/fractor-bench-data/pi4/logs_2026-11-22/`.

## Owner decision (2026-11-22, after these measurements)

The Pi target stops at the Pi 5, G4's floor. The Pi 4 is not pursued now; a later experiment may try it with the
Rust kernels and cheaper detection. It is recorded in `docs/DECISIONS.md` on this branch. The lines below still say
"Pi 4 aspiration": read them as "deferred".

## Lines the main stream would change (not edited here)

- `CLAUDE.md` G4 row: "**not started**" → "a CM5 (Pi 5 silicon, uConsole) measured 2026-11-22: the frame-driven
  receiver keeps up idle at 0.17–0.28 of real time, the shipped receiver does not (1.81–2.44); envelope ≥ 7.7× real
  time on every rung (`passband-sim`, a link to this record); next the
  reply window (R-env)".
- `CLAUDE.md` G4 row, the Pi 4 clause: "a CM4 measured the same day: the frame-driven receiver 0.60–0.99 of real
  time idle (6 of 11 windows over 0.8), `main` 6.2–8.3; the Pi 4 needs cheaper detection and probably the Rust port".
- `CLAUDE.md` WS-R row: a new head entry with the CM5 and CM4 numbers and the Rust kernel ratios on both cores.
- `docs/RESULTS.md`: a Pi 5 (CM5) row under the real-time envelope, per rung, with its evidence class and
  platform. The idle-window keep-up ratio for both receivers.
- `docs/BACKLOG.md` 8b: its first step done; the recommendation (b) restated against the measurement. R-env named
  as the next Pi step. A new item for a same-tree laptop envelope and `bench_bp_python.py` run, so the Pi/laptop
  ratio is on one tree.
- `docs/ARCHITECTURE.md` release readiness: G4's line updated as in CLAUDE.md.
- `docs/LESSONS.md` gotchas: Debian 12's Python 3.11.2 lacks `tarfile`'s `filter=` (3.11.4); the declared floor is
  3.11, so floor checks need the distribution's own patch release, not a newer 3.11.
