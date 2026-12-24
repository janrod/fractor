# stack-sim test protocol — testing a whole HF modem stack in real time, without a radio

How Fractor tests its link layer (turn-taking, rate switching, acknowledgements, recovery) end to end: the deployable
stations run unmodified, on separate machines, in real time, over a software medium whose channel we control exactly.
Evidence class `stack-sim` (`docs/RESULTS.md`). Design and history: [`prd_stack_sim_2026-11-08.md`](prd_stack_sim_2026-11-08.md).

## Why

A bench of two transceivers into dummy loads exercises the real radios but gives little control of the channel: no
calibrated attenuators, no repeatable fades, one scenario per evening. A simulator with a virtual clock repeats any
channel but never runs the real code against a real clock: a decode that takes 14 s of CPU costs it nothing. The
failures that matter at depth live between the two: a slow decode that makes a reply late, a peer that times out and
keys into it, a control frame on a rung the path no longer supports. stack-sim runs the real stations, on real CPUs, in
real time, over a channel scripted to the decibel.

## The setup

```
            master (scripts/stacksim/run.py): scenario, payload, cap, scoring
                                   │ ssh
   ┌───────────────────────────────┴────────────────────────────────┐
   │ medium (stacksim/medium.py) on its own machine: the clock       │
   │   48 kHz, 10 ms blocks; sums keyed audio (collisions are real); │
   │   each key-down normalised, placed at its scheduled SNR@4k over │
   │   a constant noise floor; logs ground truth                     │
   └──────▲───────────────┬──────────────────────▲──────────┬────────┘
     TX + PTT        RX (TCP)                 TX + PTT    RX
          │               ▼                      │          ▼
   station A: the deployable, unmodified    station B: the same, another machine
   sounddevice → stacksim.netsd (TCP)       (reached through its ssh session's
   rig → Hamlib Dummy via its own rigctld    reverse forward)
```

* **The station is not modified.** `scripts/stacksim/station.py` swaps two things at the operating-system boundary:
  `sounddevice` becomes `stacksim.netsd`, and the rig is Hamlib's Dummy, tuned to 14.118 MHz PKTUSB, so preflight, the
  band-plan interlock, the PTT guard and every keying path run as shipped.
* **The medium owns the clock.** Every station's sample clock is the medium's, so the stations never drift apart unless
  a scenario injects it.
* **The channel is scripted per direction: AWGN, or Watterson fading on top** (`--fading moderate`, `--fading-ab`,
  `--fading-ba`; since 2026-11-13, `stacksim/fading.py`). Each directed path runs one continuous CCIR realisation in
  real time, keyed or not, so a burst and its resend see consecutive stretches of one fade. The schedule's SNR@4k is
  the faded key-down's mean. Streamed frames decode as the offline channel's do (rung 3 `moderate` FER 0.150 against
  0.150, `sim`, [record](../bench_results/stacksim_fading_2026-11-13.md)). Frame error rates still belong to the PHY
  sweeps; what stack-sim tests is everything around the frames, now on a path that fades within a turn.

## Scenarios (`stacksim/scenarios.py`)

| type | spec | what it exercises |
|---|---|---|
| static | `12` | the baseline: one rung, steady turns |
| scripted | `0:12,240:-6,600:-6,840:12` | a 4.5 dB/min descent, a long trough, a recovery: downshift and upshift timing |
| fade | `0:6,10:6,12:-6,612:-6,614:6` | a 12 dB step for 10 minutes: establishment and the fade fallback |
| wander | `ou:mean=4,sigma=4,tau=210,seed=1` | a random path with the statistics measured on 1611 real readings (σ ≈ 4 dB, correlation ≈ 3–4 min) |
| real trace | `trace:newzealand_9212km@2026-11-07:offset=2400` | a recorded ionospheric path replayed: New Zealand's +11 → −5 dB swings within minutes |
| asymmetric | `--snr-ab 10 --snr-ba -3` | a strong forward path and a weak return: the acknowledgement path alone |

Each direction is scheduled independently. The real-path statistics are in
[`path_dynamics_2026-11-08.md`](../bench_results/path_dynamics_2026-11-08.md).

## Scoring (per run, against the medium's ground truth)

* **Delivery:** the responder's inbox against the payload, bit for bit; goodput over the span of key-downs, and
  goodput to delivery (the initiator's first key-down to the end of its last DATA burst: the transfer time an
  incumbent comparison counts, without the responder's linger and the closing CW IDs; since 2026-11-14).
* **Collisions:** every interval in which both stations were keyed, from the medium's key-down log.
* **Timing:** the medium's late blocks (its own clock falling behind) and underruns (a station's audio arriving too late
  to radiate whole): both must be zero for a run to count.
* **Adaptation, per direction:** the station's SNR estimate against the scheduled SNR; DATA bursts on a rung whose floor
  exceeds the true SNR (over-rated); the rung's rate against the fastest rung the station's own floors allowed; DATA
  frames sent against decoded.
* **Decode cost:** each window's decode CPU per pass (`turn_timing.pass_costs`), so a late reply names its cause.
* **The timeline plot** (`scripts/stacksim/plot_run.py`): scheduled SNR, every key-down, every transmit rung, slow
  decodes and collisions on one time axis.

## What it found on its first night (2026-11-08)

In the instrument itself, each now with a test: a noise reference that was a guess before the first key-down; audio
sent whole and radiated late; audio paced from a Python thread and starved by the station's own decode (bursts with
50–110 ms of silence); no jitter buffer behind an ssh tunnel; macOS refusing LAN access to an ssh-started Python; log
directories reused across runs.

In the stack, on clean runs: the stations track a 4.5 dB/min descent rung by rung and climb back on the first fresh
report; at −6 dB both stations repeatedly spend 3–14 s decoding a window that holds only an acknowledgement, and the
late reply that follows is when the peer keys into it (the collisions); report-bearing replies go on the anchor rung
while data runs on a rung whose floor is 4 dB lower, so between −3 and +1 dB the data arrives and the replies do not.
Results: [`stacksim_campaign_2026-11-08.md`](../bench_results/stacksim_campaign_2026-11-08.md).
