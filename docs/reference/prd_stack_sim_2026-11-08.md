# PRD — stack-sim: the deployable stations in real time over a simulated medium

**Status: Built and run, 2026-11-08: tests 1–5 pass; first campaign recorded ([record](../bench_results/stacksim_campaign_2026-11-08.md), [protocol](stacksim_test_protocol.md)). An instrument (not gated); the evidence class `stack-sim` and the build are
the owner's (DECISIONS 2026-11-08).** Owner: "a real simulator stack ... a channel simulator where we have
variable AWGN ... our stack ... virtual devices where we inject and mix the AWGN ... it runs through Hamlib,
full commands ... a master simulator ... maybe between two computers ... stream the audio over TCP". First
use: W-slot's Step 1, candidate A against B in real time ([PRD](prd_turn_slots_2026-11-08.md)).

## 1. The gap it fills

| instrument | real | blind to |
|---|---|---|
| `arq.protosim` | session logic | the PHY (frames are draws from FER tables), audio, the clock |
| `arq.wallclock_sim` | session, link, passband audio | real time: a decode costs virtual seconds, never CPU against a listen window |
| `scripts/run_station_sim.py` | two whole stations | any clock |
| the RF bench | everything | repeatability, unattended noise schedules, the owner's time |

Defects found only on the bench, each in this gap: the rigctld cache echo and orphans, the FTX-1F's one-duplex-
stream codec, a rung-15 reply late because its decode took 3 s against a 3.08 s window (BACKLOG 34), the kill-9
PTT latch, the stream live-lock (BACKLOG 3c).

## 2. Design

**Baseline copied:** codec2/FreeDV and Mercury test modems by piping their real audio through a channel model in
software; the RF bench's own two-station topology. **Improvement:** the station is not re-hosted on a test
harness. Its own `main()` runs, byte for byte, with one substitution at the operating-system boundary.

* **The medium** (`stacksim/medium.py`): one process owns the RF timeline and the clock. It runs at 48 kHz in
  10 ms blocks, paced by `time.monotonic`. Each block, every station receives the sum of the other stations'
  *keyed* audio through its link, plus AWGN set by the scenario's SNR schedule for that direction. A keyed
  station's own receive is muted (half-duplex). Two keyed stations overlap on the medium: collisions are real.
  It logs ground truth: every key-down (start, end, station), the true SNR per block, every collision.
* **SNR convention:** the project's (`channel_sim.awgn`): SNR@4k against the transmit signal's mean power. The
  medium measures each key-down's mean power over its non-silent samples as it arrives and sets the noise from
  the running value. Known-good check: the receiving station's own in-burst SNR estimate must match the
  schedule on AWGN within its tested tolerance.
* **Audio, swapped below PortAudio** (`stacksim/netsd.py`): a stand-in for the `sounddevice` module, holding the
  subset the deployable calls (`query_devices`, `default`, `play`, `rec`, `playrec`, `wait`, `InputStream`,
  `OutputStream`, `Stream`), speaking to the medium over TCP. It drives callbacks with the medium's blocks
  and timestamps, so `SoundCardStreamingCapture`, `SoundDeviceAudio`, resampling and xrun accounting run as
  shipped. The station sees two devices, "stacksim in" and "stacksim out".
* **The rig, real Hamlib:** each station runs its own `HamlibRig` with `--rig-model 1` (Hamlib's Dummy; 4.7.2
  keys PTT and reads back the dial, checked 2026-11-08), through its own rigctld, its PTT guard and
  `check_transmit` on the read-back dial. The launcher reads each rigctld's port, and the stand-in reports
  PTT to the medium from it every 10 ms. Audio played with PTT off does not reach the medium (a real
  radio's behaviour, and a defect class).
* **The launcher** (`scripts/stacksim/station.py`): installs the stand-in as `sounddevice`, then runs
  `scripts/stations/station_v0_03.py`'s `main()` with the operator's own arguments.
* **The master** (`scripts/stacksim/run.py`): starts the medium, the two stations (locally, or one on the Mac
  Mini over ssh into its `fractor` tmux), the host traffic (the station's own message mode first, then
  `fractor_tnc.py` with Pat), and the scenario (SNR schedules: static, ramp, fade, the standing matrix's
  shapes). It stops on completion or a wall-clock cap and writes one record of both stations' logs against
  the medium's truth.
* **Two machines:** the medium on the laptop, one station on the Mac Mini, audio over the LAN. The medium's
  clock paces both, so sample-clock offset appears only when injected (a later option, as the medium can
  resample one direction by a set ppm).

## 3. Review — what would prove the instrument wrong (known-good tests, written before the build)

1. The stand-in alone: an `InputStream` on an idle medium returns noise at the scheduled level, with no dropped
   or repeated block across 60 s (timestamps continuous).
2. A loopback through the medium at +30 dB@4k: a station's rung-3 burst decodes bit-exact at the other.
3. The SNR convention: rung 3 bursts at a scheduled 0 dB@4k on AWGN read back by the receiver within its
   estimator's tested tolerance.
4. The first session: two stations on one machine, 3000 B at +12 dB@4k static, delivered bit-exact and closed
   clean, every key-down in the medium's log matched by a PTT edge in its station's log.
5. The same session with station B on the Mac Mini.

Not claimed: anything about RF. No PA, no rig audio chains, no splatter, no ionosphere. Those stay `RF-bench`
and `real-HF`. The channel is `channel_sim`'s, so the instrument cannot validate the channel model.

## 4. Scenarios (owner 2026-11-08: "independently variate the AWGN ... the same dB level speed shifts as the atmospheric ones")

`stacksim/scenarios.py`, settable per direction (`--snr-ab`, `--snr-ba`): static; scripted knots; a real path replayed
from the corpus's library; an Ornstein–Uhlenbeck wander with the measured statistics (σ ≈ 4 dB, τ ≈ 3–4 min,
[record](../bench_results/path_dynamics_2026-11-08.md)), reproducible by seed. The master scores each run's
adaptation per direction against the medium's truth: the station's SNR estimate against the schedule, DATA bursts on
a rung whose floor exceeds the scheduled SNR, the headroom above the floor, the rate against the fastest rung the
station's own floors allowed, and frames lost. The medium is AWGN-only until fading lands, so a station pricing on
fading floors reads conservative against it: the scores measure tracking and timing, not absolute rate choice.

## 5. Defects found in the instrument itself (2026-11-08), each with its test

* Hamlib's Dummy rig hangs on every command given `-r none`; the master passes `/dev/null`.
* The first medium referenced its noise to each transmitter's running power, a guess before its first key-down:
  the first CONNECT read +5.2 dB@4k against +12. Now a constant floor with each key-down normalised on arrival.
* The stand-in sent each `play()` whole: an 84 s CONNECT took 2.2 s to cross the LAN and was radiated past PTT.
* It then paced chunks 0.3 s ahead from a Python thread: a station decode holding the interpreter lock put 50–110 ms
  of silence inside real bursts. Those bursts failed at the receiver (1 of 9 frames at +9.7 dB, 3–7 s decodes, replies
  withdrawn), so the first three-machine campaign's ramp is void. `play()` now hands one framed buffer to a single
  `sendall` before returning, and the medium logs any underrun inside a play
  (`test_a_play_survives_the_station_holding_the_interpreter_lock` fails on the paced sender).
* An ssh-started Homebrew Python on macOS gets no LAN access (Local Network privacy); the remote responder reaches the
  medium through its ssh session's reverse forward.

## 6. Steps

1. Medium and stand-in, with tests 1–3. 2. Launcher and master, test 4. 3. The Mac Mini, test 5.
4. Scenarios (ramp, fade, the standing matrix's shapes) and Watterson fading in the medium, streaming.
5. W-slot Step 1 on it, A against B.
