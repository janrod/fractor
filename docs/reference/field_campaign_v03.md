# Field campaign — station v0.03 on real radios

> **Superseded 2026-12-08 as an operating guide** (kept as the record of the August–September 2026 campaign). It
> predates the operator console, the app and frame v9: there is no session id to agree, no `--doppler` to declare, no
> `--pinned`, no QRM excision (deleted 2026-12-07). Run a station from the README's Quickstart and
> [`alpha_v0.1_spec.md`](alpha_v0.1_spec.md).

The test protocol for putting the consolidated station on the air. Three stages, each one
answering a question the previous stage cannot, and each producing a machine-readable log that
`scripts/analyze_field_campaign.py` turns into a table.

Everything below the station has already met a radio: the coherent ladder including 64-QAM
r2/3 is bit-exact through a real TX-500 SSB chain ([`RESULTS.md`](../RESULTS.md) §Real-radio
SSB chain). **What has never met a radio is everything above the waveform** — bursts, the turn
protocol, PTT turnaround, derived listen windows, measured telemetry, rate adaptation, and a
clean close. That is what this campaign is for.

---

## v0.4 update (2026-08-30): the GUI cockpit, the par gate, and the new-feature validation

Everything below is unchanged — same 10 m frequency plan, same power-as-SNR-axis idea, same
Stage 1–4 skeleton. What changed since the v03 field day is (a) the station grew a large set of
new, sim-proven features, (b) it now has a **GUI cockpit** (`scripts/gui/`), and (c) the program
has a **one-command par gate**. This section is how those fold into the campaign; the stages below
execute it.

### Pre-air gate — nothing keys until these are green
The discipline is: do not set up a station to test code that proves nothing in sim first.

1. **Par suite green.** `python scripts/run_acceptance.py` — all sections (A ladder … G channel
   readiness) PASS. This is the program's merge bar; it replaces "N tests pass" and it is the
   single command that says the deployable is worth a key-down.
2. **kill-9 PTT-safety bench test** (`prd_hamlib_rig.md` §5) — **owner decision 2026-08-30: run it
   BEFORE the first unattended daemon-path key-down.** `kill -9` the station mid-key for each PTT
   type (CAT-via-rigctld, RTS-via-rigctld, raw `--ptt-rts`) and read the rig's PTT state (SDR /
   `rigctl t`). Prediction: raw `--ptt-rts` drops the line; the daemon paths latch (→ rig TOT is
   the backstop). Any raw-RTS *latch* kills the "prefer RTS" claim. Until this passes, the
   HamlibRig/rigctld path is not cleared for unattended use.
3. **Spectrum survey at both sites** — one 5 s HF+ Discovery capture per site, confirm 28.580
   floor-flat before keying (the portable end can have its own birdies). Run it from the GUI
   Harness tab.

Two operator sheets carry the `do` (this section is the `why`): the human-driven cockpit path
[`field_runbook_gui.md`](field_runbook_gui.md) (the two-station field day), and the CLI path an
agent drives from a shell [`field_runbook_scripted.md`](field_runbook_scripted.md) (the par gate,
sim benches, loopback proof, one station end, analysis).

### The GUI cockpit — one browser per operator
`python scripts/gui/app.py` at each end; the station CLI runs underneath as a supervised
subprocess (`scripts/gui/procs.py`), so `station_argv` guarantees the GUI keys **exactly** the
field commands below (call-shape parity — verified by a test). The upgrade over the v03 field day
is real-time feedback instead of reading scrollback at a windy site:

- **Setup** — discover the rig → `HamlibRig`, set `--set-mode PKTUSB` (the load-bearing DATA-mode
  lesson), pin the audio device (IC-7300 split-codec), 28.580 USB, declare `--doppler 0.1`.
- **Operate** — responder first (`--serve`, one launch per outing), then initiator with a ≥10 kB
  payload; set watts / distance / tag for the log; arm the new features (below). Forensics are
  on by default (WS6.3), so every session self-logs.
- **Monitor** — live **waterfall** (the band, QRM, the peer's bursts) + **constellation** (decode
  quality). This is the operator's real-time read.
- **Harness** — run the par suite and the spectrum survey from the same UI.

The Operate/Setup tabs expose the new flags (`--robust-establish`, `--acq-gate`, `--doppler`,
`--distance-m`) so the cockpit can arm every shipped feature — owner decision 2026-08-30.

### New-feature validation — layered onto Stages 2–3, each with a falsifier
These are objectives on the *existing* runs, not a new stage. Most validate for free on every
session; two need a deliberate setup.

| Feature | Where / how | Falsifier |
|---|---|---|
| Callsign on wire (WS6.7a) | every session — peer logs decoded callsign | peer callsign empty → v4 callsign not really on air |
| Forensics (WS6.3) | every session — auto-log + RX-audio dump on a missed reply | no dump on a genuine miss → inert |
| Honest exit (WS6.4) | one run — kill the peer mid-CONNECT, check nonzero exit | exits 0 on a give-up → dishonest |
| CFO-wrap (WS6.8) | one run — offset the dial ~±70 Hz, watch the warning + decode past ±75 | no warning near the edge → inert |
| Robust establishment (WS4.5 / `--robust-establish`) | Stage 3 — drop power / detune until the coherent CONNECT fails; confirm the crawl CONNECT opens the link (both ends set the flag) | a link a coherent CONNECT can't open, the crawl can't either → establishment-at-depth is sim-only |
| Acq-gate audit (WS1) | Stage 3 — `--acq-gate 30 --acq-gate-audit 20` both ends; read the audit counters | audit shows the gate erred → not default-on-ready |

**QRM / excision → validated on the bench, not the field** (owner decision 2026-08-30): the
0 dB SIR co-channel test needs a controlled interferer, so it runs on the HackRF bench (inject a
carrier, excise on vs off) rather than polluting a field outing. On-air QRM stays an
opportunistic capture (forensics on) if a real interferer appears — never a controlled claim.

### First execution task (before the field day)
Wire the four new flags into the GUI (`scripts/gui/app.py` `station_argv` + the Operate/Setup
tabs) and add the call-shape-parity assertion. Small, bounded; it is what makes "run the whole
campaign from the cockpit" true rather than aspirational.

---

## Frequency plan (2026-08-28): the campaign moves to 10 m

**Primary dial: 28.580 MHz USB.** Alternates 28.600 / 28.540, listen-first at both ends.
Planned paths: **~500 m**, then **~6 km** (TX-500 ↔ IC-7300, coil-loaded verticals tuned to
28 MHz; operator holds a 2nd-class JA licence, so no band restriction applies).

28.560 was the first pick and was **rejected by measurement**: a spectrum survey from the
responder site (HF+ Discovery on the Mini, 5 s at 768 kS/s, 2026-08-28) found a steady ~23 Hz
carrier at 28.5626 MHz — +21 dB over the floor, present in every frame — i.e. a local birdie
sitting at dial + 2.6 kHz, inside the USB channel. The 28.580 and 28.600 channels measured
floor-flat (mean −0.3 dB vs floor); 28.540 had a weak +7 dB feature at +1.9 kHz. Survey one
5 s capture at the field site too before keying — the portable end can have its own birdies.

Why the move off 50.153:

- **August is peak sporadic-E season** — 6 m can open continent-wide without warning, putting
  QRM into a controlled test and the test into other people's openings. 10 m sees Es too, but
  28.50–29.00 stays quiet even then (activity concentrates at 28.074 FT8 and 28.30–28.50 SSB).
- **The monitor SDR covers it.** The Airspy HF+ Discovery (0.5 kHz–31 MHz + 60–260 MHz)
  **cannot receive 6 m** — 50 MHz falls in its coverage gap — but 28 MHz is in-band, and its
  daemon-free driver stack avoids the SDRplay service wedge documented in
  [`bench_runbook_stage1.md`](bench_runbook_stage1.md) §7.
- **~5 dB less free-space loss** than 50 MHz at the same distance — relevant margin, since the
  5 km run on 6 m closed near threshold at 4 W and this campaign stretches to 6 km.
- More HF-like evidence, a step toward the real target rather than sideways.

Band-plan position (JARL band plan, revised 2023-09-25): 28.20–29.00 MHz is **NB All Modes** —
any emission with occupied bandwidth < 3 kHz. 28.580 keeps the signal (dial … dial + ~3 kHz)
clear of FT8 (28.074), FT4 (28.180), the IBP beacon + emergency frequency (28.200), the SSB DX
window (28.30–28.50), SSTV (28.680), the 10-10 net (28.800), FM (≥29.0) and satellites
(29.30–29.51). The 28.07–28.20 CW/NB-Data segment is equally legal but hosts the digital
watering holes; a controlled test is safer above them.

**Monitor SDR — verified recipe (Mini, 2026-08-28).** The HF+ Discovery needs no SoapySDR and
no service daemon; `brew install airspyhf`, then:

```bash
# capture (Mini): raw cf32 IQ at 768 kS/s — airspyhf_rx supports only 768 k
airspyhf_rx -r session.iq -f 28.580 -a 768000 -g on
# decode any Fractor frame out of it (repo venv; ÷16 resample is internal)
python scripts/sdr_capture_decode.py --capture session.iq --fmt cf32 \
    --sdr-fs 768000 --auto-tune ...
```

768 kS/s cf32 is ~6.1 MB/s ≈ 370 MB/min — size the disk for the session length. AGC on is
fine for evidence capture; the device streams indefinitely until Ctrl-C (`-n` to bound).

**Compliance — roll-off (measured 2026-08-28, `run_rolloff_sweep.py`).** The JA "NB" cap is
occupied bandwidth < 3 kHz, where occupied bandwidth is the regulatory **99 %-power** figure.
The deployed β = 0.35 measures **2795 Hz at 99 % power — compliant as-is** (its −26 dB
emission bandwidth is 3082 Hz, a different measure; the rig's SSB filter bounds the skirts on
air regardless). The field test flies the proven β = 0.35. β = 0.15 (2507 Hz at 99 %, ~1.13×
bits/Hz, +1.0 dB PAPR) remains speed-roadmap lever 4 — adopt it later with a proper sweep,
not days before a field test; both stations must set the same β (matched filters).

---

## The organising idea: power is an SNR axis

Dropping 4 W → 1 W is **6 dB**. A power sweep walks the link down its own breakpoint curve on a
real path, and the station now *measures and logs* SNR@4k, so each power step lands a real
point next to the simulated curve. That comparison is the deliverable. A run that only reports
"it worked at 4 W" cannot be compared to anything.

Two consequences worth planning around:

- **6 dB is a narrow sweep.** The ladder steps roughly every 4 dB, so 4 W → 1 W should move
  one or two rungs — enough to *see* adaptation, not enough to *find the floor*.
- **On a short groundwave path, 1 W may still be far too strong.** If every power step decodes
  perfectly the campaign has measured nothing about the breakpoint. See "Calibration first".

---

## Read this before keying: three settings that silently halve the result

**1. Seed the Doppler with `--doppler 0.1`, even though the receiver now measures it.**

`AdaptiveLink` gates the good-channel rungs on Doppler, and it now **measures the fading rate
live** — a `DopplerTracker` fed the coherent decode's channel snapshots, converging after ~15
frames (~29 s of traffic). Until it converges the station uses the declared `--doppler` as the
seed/fallback, and unknown-and-unmeasured keeps the good rungs locked:

| invocation | before the tracker warms up | best rate |
|---|---|---|
| `--doppler` omitted (unknown) | rungs 5–8 only | **2298 bps** |
| `--doppler 0.1` (groundwave) | rungs 0–4 open | **4629 bps** (rung 0 from ≈ +12 dB reported) |

Both rates are the shipped **2000 Bd** figures. They read 2757 and 5554 until 2026-09-26, which
was the 2400 Bd geometry retired on 2026-09-21; the *rung names* still carry the old numbers, so
read rates from `DEFAULT_LADDER[i].info_bps`, never from a name.

A 300 m or 6 km groundwave path genuinely has ~0 Hz Doppler, so **pass `--doppler 0.1`** — it
opens the good rungs from the first key-down instead of waiting ~29 s for the measurement to
agree. Once the tracker converges it takes over (a fast-fading path it measures will re-lock the
good rungs regardless of the seed — the declaration can no longer misreport a live session, only
the opening seconds). The measured value is logged per key-down as `doppler_meas_hz`.

**2. Both ends must run v0.03.** v0.01 and v0.02 are retired to `scripts/stations/archive/` and
do not interoperate — different protocol *and* different waveform. A mismatched pair hears
nothing, which is a clean failure but a wasted trip.

**3. The station Mac's audio belongs to the station** (`RF-bench`, 2026-09-30,
`../bench_results/two_machine_bench_2026-09-30.md`). Two ways macOS takes it without an error:
- **No dictation or voice input on a station Mac while a session runs.** macOS lowers other
  apps' audio while it listens; on the bench that sagged the IC-7300's transmitted level 3–6 dB
  inside a burst and cost frames and retransmissions. On a real path it would read as fading.
- **A station started over plain ssh records digital silence** — every input, 0 of 96 000
  samples non-zero, because the process has no microphone permission. Start it from Terminal,
  or inside a tmux session started from Terminal (`~/fractor-mic-setup.sh` on the bench Mac
  Mini). It still *transmits* normally, so the failure looks like a path that only works one way.

---

## Stage 1 — bench. TX-500 → dummy load → SDR — **done 2026-08-28: GO**

**Result: the burst holds.** All 8 sweep runs bit-exact, **55/55 frames**, one acquisition per
key-down (qpsk f8 = 8/8, even f16 = 16/16; bpsk/8psk/16qam f8 all 8/8) — run on 6 m
(50.153 MHz, RSPdx Ant B + Bias-T). Full writeup:
[`../bench_results/burst_ssb_chain_stage1.md`](../bench_results/burst_ssb_chain_stage1.md).
**Stage 2 is a go.**

**One radio, no partner, ~30 minutes.** Open loop: key up, capture IQ on the SDR, decode
offline. Step-by-step laptop sheet with the full sweep matrix, capture lengths and
failure-mode reading: [`bench_runbook_stage1.md`](bench_runbook_stage1.md).

**Question:** does a *burst* survive the SSB chain? Every radio result this project has
produced sent a single frame. The burst receiver re-tracks timing per frame across a long
key-down from one preamble, and a real crystal filter plus a real TX/RX clock offset are
exactly what decides whether one acquisition can serve a whole burst.

**Falsifies:** if frame 1 decodes and frames 2–8 do not, one acquisition cannot hold a
key-down through a real radio, and the turn protocol's core assumption is wrong — which is far
cheaper to learn here than at 5 km with a second operator.

```bash
# TX (radio machine) — start the SDR capture first
python scripts/bench/run_e2_dummyload.py --tx-only --frames 8 \
    --constellation qpsk --code-rate 1/2 --amp 0.85 --loops 3 --callsign JA1CALL

# RX (offline, from the captured IQ)
python scripts/sdr_capture_decode.py --capture rx.iq --fmt cf32 \
    --sdr-fs 192000 --auto-tune --frames 8 --constellation qpsk --code-rate 1/2
```

**Sweep:** `--frames 1, 2, 4, 8, 16` at one rung, then `--frames 8` across
`--constellation bpsk qpsk 8psk 16qam`. Record frames-decoded/frames-sent per run.

**Gate:** ≥7/8 frames bit-exact at `--frames 8` on at least QPSK. Then proceed.

---

## Stage 2 — 300 m, IC-7300 ↔ TX-500, power sweep

**Two operators, two sites, ~2 hours.** The first closed loop through radios: PTT turnaround,
derived listen windows, ACKs, rate adaptation, clean close.

At 300 m on 6 m this is groundwave — flat, no multipath, no Doppler. **That is the point:** it
isolates the protocol and the power/SNR axis from the ionosphere. Anything that fails here is a
protocol or radio-chain fault, not a channel one.

### Calibration first — the SNR the log prints must mean something

**Do the six steps below before the 4 W key-up.** The decision tree that follows branches on the
*reported* SNR, and until Stage 2 has measured this rig's noise-bandwidth residual that number
carries a known, unmeasured offset — modelled at **+9.5 dB** on the 48 kHz coherent rungs
(evidence class `sim`: `RungLink(8)`/`RungLink(0)` through `make_hf_channel` and a Butterworth-6
300–2700 Hz filter, −2…+10 dB@4k). A true +16 dB path would read +25.5 and be sent to "add
attenuation", i.e. the branch would be inverted by the miscalibration it exists to detect. The
estimator now measures the noise PSD in the waveform's own band instead of assuming it is flat to
Nyquist (`modem/snr.py`), which is what these steps confirm on the actual radio.

1. **Both rigs: AGC off** (or manual gain, fixed), **NB, notch, DSP-NR and speech processor off**,
   **RF gain fixed and logged**. The runbook already does this for the monitor SDR (`-g off`
   below); the stations' own rigs had no such instruction. AGC is not a bandwidth problem and no
   software correction can undo it: it raises gain in the keying gap and pulls it down inside the
   burst, so σ²_gap and P_burst are measured at different gains and the gap method fails outright.
2. **Key nothing. Record 10 s of band noise** at the operating frequency through the station's own
   capture path (`radio/hardware.py` record at `capture_fs`). Save the WAV beside the run's JSONL.
3. **Offline, from that WAV**, compute the noise PSD, its −3 dB band edges, and the number that
   matters: `Δ = 10·log10( (σ²/(fs/2)) / N0_in_band )` — the dB by which the *pre-fix* estimator
   over-states SNR on this rig. Predicted: **+9.5 dB at fs 48000**, ≈**+1 dB at fs 4000**.
4. **Key one calibration frame at a known injected SNR** (a calibrated attenuator step, or a
   measured power step against the same noise recording) and read `info.snr4k_db` back.
   **Gate: |reported − known| ≤ 1.0 dB.**
5. **Only then** run the 4 W key-up below.
6. **If step 4 misses by more than 1 dB**, the residual is AGC or a filter shape the model does not
   cover (a crystal filter is not a Butterworth: the modelled residual is ≤0.22 dB across
   2.1/2.4/2.8 kHz widths, which is evidence the correction is shape-*insensitive*, not proof it
   holds against ripple and a steep skirt). Record the residual and report that session's on-air
   SNR with an explicit uncertainty band. **Do not hand-tune a constant** — a per-rig number drifts
   with filter setting, band and AGC with no mechanism to notice it is stale, which is the
   `sess.on_burst(heard, 10.0, None)` failure class this project already has on record.

Step 4 is the falsifier for the estimator change: if |bias| > 1 dB with AGC off, the in-band PSD
model is insufficient and the fix must move to a receiver-internal quality metric (post-equalizer
SINR or LDPC syndrome weight, both already computable in `TurboLink`) rather than a better noise
measurement. A pass upgrades the +9.5 dB figure in `docs/RESULTS.md` from `sim` to `RF-bench`.

### The 4 W key-up

Run a single session at 4 W and read the reported SNR from the log. That number decides the
whole campaign:

- **SNR > +25 dB** → 1 W will still be at the top of the ladder and the sweep measures nothing.
  Add attenuation, detune an antenna, cross-polarise, or move to 5 km early.
- **SNR +10…+25 dB** → the sweep will move the ladder. Proceed as written.
- **SNR < +10 dB** → already near the interesting region; consider adding a 5th point above 4 W
  or shortening the path.

Do not skip this. It is one key-up and it is the difference between a campaign and an anecdote.

### The runs

Four power points × two modes = 8 sessions. Same message, same session id per pair.

```bash
# Responder (IC-7300 site) — start first
python scripts/stations/station_v0_03.py --role responder --auto-audio \
    --callsign JA1CALL --session-id 42 \
    --rig-model 3073 --rig-port /dev/cu.usbserial-0003 --rig-baud 115200 --doppler 0.1 \
    --tag s2-300m-4w --watts 4 --distance-m 300 --log ~/captures/s2.jsonl

# Initiator (TX-500 site)
python scripts/stations/station_v0_03.py --role initiator --auto-audio \
    --callsign JA1CALL --session-id 42 \
    --rig-model 2014 --rig-port /dev/cu.usbserial-0003 --rig-baud 9600 --doppler 0.1 \
    --message "CQ DE JA1CALL FRACTOR V0.03 300M 4W" \
    --tag s2-300m-4w --watts 4 --distance-m 300 --log ~/captures/s2.jsonl
```

Repeat at `--watts 3`, `2`, `1`, changing `--tag` to match. Then repeat the whole sweep with
`--pinned` on both ends (`--tag s2-300m-4w-pinned`, …).

**`--callsign` and `--session-id` are mandatory as a pair.** Pass the operator's callsign
(`--callsign JA1CALL`, or export `FRACTOR_CALLSIGN`) — it goes into the default message, the
startup banner and every JSONL record; an unattended `--serve` responder left at the `N0CALL`
default warns loudly and must not transmit (JA identification). `--session-id` now defaults to
a *random* 1..255 chosen at launch (a fixed default collided with every other pair and our own
restarts), so **both ends must be given the same explicit id** — pick one per pair, as above.

**Send a long message, or the run tests nothing.** The example above is illustrative; the
real runs must carry a payload of **at least ~10 kB** (paste a long text into `--message`).
A short message compresses to under one frame, so the session is over in a handful of
key-downs — no multi-frame burst, no sustained top-rung throughput, and no block-size
re-chunk. The arithmetic: one full 16-frame burst at rung 0 carries 2752 B, so exercising
even a few bursts at the top rate needs several kB *after* compression. This is also what
makes the max-rate claim testable at all: with `--doppler 0.1` declared, **rung 0 (4629 bps)
is selected from a reported SNR of ≈ +12 dB up** — comfortably inside a 4 W / 300 m
groundwave path — and climbing to it mid-transfer crosses the 972 → 1458 block-size
boundary, which is exactly the `rechunk` path the sim gate exercises and the air has not.

**Why the `--pinned` control matters.** Adaptive vs pinned at the *same power* is the only
measurement that shows whether rate adaptation is worth anything on air. Without it, a good
adaptive result is unattributable — it might just be a good path. This is the single most
important comparison in the campaign, and it is why the run count doubles.

### What each run must produce

| measured | from | why |
|---|---|---|
| SNR@4k per key-down | `rx` records | the axis; also the first real check that the reported SNR is not fiction |
| rung(s) selected | `tx` records | adaptation actually moved, or did not |
| delivered goodput | `session` record | the number that compares to sim |
| clean close | `session.done` | the 400 m failure must not recur |
| retransmits, frame hit rate | both | where the loss is |
| Chase combines, anchor rescues | `rx` records | whether the new receivers engaged at all |

```bash
python scripts/analyze_field_campaign.py ~/captures/s2.jsonl
```

### Gates

- **Clean close at every power point** → the turn protocol works on real radios. This alone
  retires the 400 m failure.
- **Rung tracks power monotonically** → rate adaptation works on air, for the first time.
- **Adaptive ≥ pinned on goodput** at ≥2 of 4 power points → adaptation earns its place.
- **Measured SNR falls ~6 dB across 4 W → 1 W** → the telemetry is real. If it does not move,
  the SNR estimate is broken or the path is saturated, and every rung decision is suspect.

If nothing fails to close, say so plainly: the sweep did not reach the breakpoint. Do not
report a floor the campaign never found.

---

## Stage 3 — the 400 m hardening series (the road to alpha)

**Replaced the 5–6 km leg (owner call, 2026-08-28): a longer groundwave path is the same
experiment.** 400 m and 6 km on 28 MHz groundwave differ only by ~23.5 dB of path loss —
no ionosphere, no Doppler, no multipath class change — and the SNR axis is already ours to
set at 400 m by turning power down or detuning an antenna ("calibration first", above). The
first field day proved the expensive lessons are protocol and operations, not path length;
a 6 km trip would have spent a day re-learning them farther from the bench. The real
discontinuity is the ionosphere, and no groundwave distance buys evidence toward it.

The series instead: **rapid 400 m sessions, each outing exercising the full current feature
set until the contact is boring.** Per-outing checklist, every run through
`analyze_field_campaign.py`:

1. `--serve` responder (multi-session — one launch per outing, not per contact).
2. Acquisition gate armed both ends (`--acq-gate 30 --acq-gate-audit 20`); read the audit
   counters afterwards — one clean outing is the evidence for default-on.
3. Power stepped down until runs *fail*: the breakpoint is below 2 W and unfound.
4. Clean close rate tracked explicitly — the teardown gap is 0-for-2 on real air.
5. Turn cadence measured from the JSONL (`timing` events now carry `gated`): target is the
   design ~2.5–3 s against the 8.4 s of the first contact.
6. Larger payloads (kilobytes, then a file) — goodput-on-air has never been measured over
   more than 20 bytes.

**Exit criterion (alpha):** three consecutive outings where every session delivers, closes
cleanly, and the cadence holds — with zero code changes between them.

## Stage 4a — the ionosphere **without a second operator**: transmit to the KiwiSDR fan-out

**Run this on the next radio day, alongside the two-station work.** It is the cheapest
ionospheric result available to us and it removes Stage 4's blocking dependency: the far end is
a network of GPS-disciplined public receivers, so no second licensed operator has to be
anywhere.

Design: [`prd_channel_sounding.md`](prd_channel_sounding.md) §3/§6. Operating procedure:
[`runbook_active_sounding.md`](runbook_active_sounding.md). Driver
`scripts/run_active_sounding.py`, extraction `scripts/extract_sounding_channel.py`.

### What it answers that nothing else can

1. **Delay spread on a real path.** The passive campaign measured Doppler and fading over 151
   captures but a carrier is one tone, so it carries no delay spread. That number decides
   whether the rate controller's off-surface ceiling is protecting the link or costing up to
   **2×** on the **49% of daylight channel-time** that sits above 0.5 Hz
   (`bench_results/measured_surface_2026-09-19.md`, `sounding_diurnal_2026-09-19.md`). Our
   frames resolve to a measured **257 µs** floor, against which 0.5 ms is 1.9× and 2 ms is
   7.8× — enough to separate the two cases.
2. **Per-tap Doppler, and so differential Doppler.** Two hops arriving with different shifts
   fit no single CFO correction. The passive leg's "single Doppler mode" null said nothing
   about this, because one tone is one unresolved tap.
3. **The first `real-HF` link row.** Every keyed frame is a decode trial at a known rung with a
   payload we chose, so success is bit-exactness, not plausibility. `RESULTS.md`'s `real-HF`
   class has read "None yet" for the life of the project.

### The distance ladder from PM95tq

Computed from the receiver coordinates the passive campaign recorded:

| receiver | km from PM95tq | what it is |
|---|---|---|
| **tokyo** | **22** | **the control leg** — groundwave, no ionosphere. If this does not decode, the fault is ours, not the path's |
| philippines | 3244 | ~1 hop |
| thailand | 4590 | ~2 hops |
| fairbanks | 5665 | ~2 hops, auroral |

The 22 km leg is what makes the rest interpretable, and it is also the one most at risk of
front-end overload — which is the whole reason §6 specifies a descending drive ladder inside a
single key-down. Check `adc_ov` on the near receiver's `/status` after the loud step.

### Band: 20 m first, then 10 m — and a correction about why

**Corrected 2026-09-20 (second pass).** An earlier version of this section claimed our waveform
exceeds Japan's 3 kHz narrow-band limit and that only 29.00–29.30 MHz was available. **That was
wrong**, and the error is worth recording because the repo had already made a sibling of it.

> **占有周波数帯幅 is the 99% power bandwidth** (電波法施行規則; ITU RR 1.153). Measured
> correctly — 20 000 symbols of continuous modulation through the shipped `PassbandModem`,
> `scripts/run_rolloff_sweep.py` — the waveform occupies **2798 Hz at β = 0.35**, comfortably
> under 3 kHz. Nominal `(1+β)` is 3240 Hz and the −26 dB width is 3082 Hz; **neither is the
> legal figure IN JAPAN.**
>
> **Corrected 2026-09-21 — this was generalised and should not have been.** 占有周波数帯幅 is
> the right measure for 電波法; it is *not* the right measure everywhere. **47 CFR
> §97.3(a)(8) defines amateur bandwidth as the −26 dB width**, and §97.307 caps data at
> 2.8 kHz on 160–10 m, so in the USA the 3082 Hz figure dismissed here **is** the legal one
> and this waveform is over by 282 Hz. The number was measured and in hand both times the
> "compliance scare" was raised; what was wrong was dropping the jurisdiction from the
> conclusion. See [`decision_occupied_bandwidth_2026-09-21.md`](decision_occupied_bandwidth_2026-09-21.md).

The bad measurement came from a *single keyed burst*, which carries its acquisition preamble
and on/off keying transients — both broadband — through a PSD with far too few averages to
resolve the skirts. That reads ~3.2 kHz. `modem.spectrum.occupied_bandwidth`'s own docstring
warns to give it tens of thousands of symbols; the devlog for 2026-08-28 records the same
conclusion (2795 Hz) and names the adjacent trap of reading the −26 dB width as occupied
bandwidth. The pre-flight now measures the waveform's geometry rather than one burst.

**So every HF segment is open to us**, and the band choice is a propagation question again, not
a legal one.

| segment | class | limit | us |
|---|---|---|---|
| 14.100–14.350 MHz | 狭帯域の全電波型式 | ≤ 3 kHz | **yes** (2798 Hz) |
| 28.2–29.00 MHz (incl. 28.580) | 狭帯域の全電波型式 | ≤ 3 kHz | **yes** |
| 29.00–29.30 MHz | 全電波型式 | none | yes |
| 14.000–14.070, 28.0–28.07 | CW 専用 | — | no |
| 14.070–14.100, 28.07–28.20 | CW・狭帯域データ | ≤ 3 kHz | legal, but FT8/FT4 live there — stay out |

### Band by time of day — measured, not assumed

The band that wins depends on the hour, and the passive campaign measured exactly this on these
receivers. Presence over the noise floor at 5 and 10 MHz, by UTC hour
(`sounding_diurnal_2026-09-19.md`):

| hour | JST | 10 MHz → fairbanks | 5 MHz → fairbanks | 10 MHz → philippines | 5 MHz → philippines |
|---|---|---|---|---|---|
| 10Z | 19:00 | 52.9 dB | 53.5 dB | 51.3 dB | 55.1 dB |
| **11Z** | **20:00** | **35.1 dB** | **52.3 dB** | **45.1 dB** | **52.8 dB** |
| 12Z | 21:00 | 40.1 dB | 53.1 dB | 48.0 dB | 50.6 dB |

**By 20:00 JST the MUF has fallen and lower frequencies win** — 5 MHz beats 10 MHz by 17.2 dB
to Fairbanks and 7.7 dB to the Philippines. Thailand, marginal at 27.7 dB at 19:00, is **not
heard at all** by 20:00.

Solar geometry at 11:00 UTC agrees. Tokyo is 28° past sunset; the Tokyo→Philippines path is
dark end to end; Thailand is on the grey line; only the Fairbanks path has a **sunlit midpoint**
(zenith 51°), which is why a high-latitude path can still carry a higher frequency when both
endpoints are dark.

**So for an evening session, 40 m — not 20 m.** 7 MHz sits just above the 5 MHz that is winning
and well below the 10 MHz that is fading. 14 MHz is above the band that is already dying by that
hour, and 28 MHz is shut.

There is a second reason, and it is the better one: **a lower band at night gives more hops and
more modes, so more delay spread** — which is the whole quantity the active leg exists to
measure. A single clean hop is the least informative case for separating 0.5 ms from 2 ms.

**The band plan for 40 m:** 7.030–7.200 MHz is 狭帯域の全電波型式 with no mode restriction
(≤ 3 kHz; we occupy 2798 Hz). A USB dial puts our signal at dial…dial+3 kHz, so keep the dial
at or below ~7.197. Avoid FT8 (7.074) and FT4 (7.047.5) with 3 kHz of clearance, and **survey
the channel from the site before choosing**, exactly as §Frequency plan did for 28.580 — 40 m at
20:00 JST is prime time and congested.

### Which band is worth the antenna change — by session

The operator runs **single-band whips**, so each band costs a reconfiguration, and the right
band depends on when the session runs (above). For an **evening (20:00 JST) session, run 40 m**.
For an afternoon session, **20 m**:

1. **It is the band these paths actually work on.** 3244–5665 km is 20 m's home ground, daily.
   10 m at those distances needs the band open, and solar cycle 25 is past its peak — a shut
   band spends a session for no measurement.
2. **It is more informative for the question being asked.** Lower frequency means more modes
   and more hops, so *more* delay spread — and delay spread is the entire point of the active
   leg. A 10 m path that is open is likely a clean single hop, which is the least interesting
   case for separating 0.5 ms from 2 ms.
3. 10 m stays the **second** session, and is also the fallback if 20 m is congested: the
   campaign's two-station work already lives at 28.580 with a surveyed-clean channel.

**20 m needs the §9.3 gate** — the exact band-plan edges against 告示第80号 — which is live
again now that the waveform fits. From the JARL plan in force since 2023-09-25: 14.000–14.070
is CW 専用, 14.070–14.100 is CW・狭帯域データ (FT8/FT4 territory), and **14.100–14.350 is
狭帯域の全電波型式, ≤ 3 kHz** — which is where we belong. Pick a dial with 3 kHz of clear space
above it and survey the channel first, as §Frequency plan did for 28.580.

### Radio and power

**Use the IC-7300 as the transmitter for the first session.** The FTX-1F measured **+10…+16 dB
of out-of-band energy at full drive** (`megatest_2026-09-15.md`), falling to +0.9 dB at the −9 dB
step; the IC-7300's transmit chain is dispersive but that is a *receiver-side equalizer*
question (`--t2` handles it) and not a legality one. Out-of-band energy on a shared band is the
thing with consequences outside this repo.

**Two different knobs, do not confuse them.** The driver's drive ladder (1.00 / 0.35 / 0.10) is
**audio** drive into the rig — it is the ALC/splatter axis, and the reason the megatest's OOB
figure collapsed at −9 dB. **RF power is set at the rig** and is the link-budget axis. For a
first session: set RF power conservatively and fixed, let the audio ladder do its job, and read
the resulting occupied bandwidth off the fan-out afterwards.

### The session

Default plan, from `scripts/active_sounding_plan.py`: **rungs 0–8, 3 frames each, drive 1.00 /
0.35 / 0.10 — 81 frames, 1.2 min keyed, 3.4 min wall, 36% duty, longest key-down 5.0 s.**
Short enough to repeat at several times of day, which §6 requires because one point is a
hypothesis.

```bash
# 1. costs and checks the plan; transmits nothing, touches nothing
python3 scripts/run_active_sounding.py --dry-run

# 2. full rehearsal: receivers really record, nothing is keyed.
#    Do this at the frequency and hour the real session will use.
python3 scripts/run_active_sounding.py --no-tx --freq-hz 14105000 \
    --receivers tokyo,philippines,thailand,fairbanks

# 3. the session — needs the §9.5 owner gate
python3 scripts/run_active_sounding.py --i-have-the-owner-gate \
    --freq-hz 14105000 \
    --receivers tokyo,philippines,thailand,fairbanks

# 4. extraction
python3 scripts/extract_sounding_channel.py results/active_sounding/<stamp>
```

### Gates

| # | gate | why it is the bar |
|---|---|---|
| 1 | **the control leg decodes — but only on a band where 22 km is a real path** | **invalid on 20 m and above**; see the warning below |
| 2 | correlation ≥ 0.25 on at least one DX receiver | below that the extraction refuses, and rightly: a confident channel estimate of a receiver's own noise is worse than no result |
| 3 | RMS delay spread reported **against the 257 µs floor** | at or below it the honest statement is "flat within our resolution", never "flat" |
| 4 | occupied bandwidth on the strongest capture within ~300 Hz of the transmitted **2798 Hz (99% power)** | this is the PRD §9.4 measurement. Read it on the **strongest** capture only — noise widens every convention — and compare the 99% figure, not the −26 dB one |

> **Gate 1 does not apply on 20 m, and assuming it did cost a morning
> (2026-09-21).** The 22 km Tokyo leg was written in as a groundwave control, on
> the reasoning that "if this does not decode, the fault is ours". At 14 MHz that
> is wrong: the band sits far above the critical frequency for near-vertical
> incidence, so there is **no NVIS and a skip zone of several hundred km**, and
> the path is left to groundwave — which attenuates fast at 14 MHz over urban
> ground. A local receiver hearing DX at +28 dB says nothing about 22 km.
>
> The control leg is a control only where the distance is a real path: **40 m and
> 80 m, where NVIS works.** On 20 m and above, treat a silent local receiver as
> *uninformative* and judge the session on the DX legs. A true 20 m control needs
> a receiver at skip distance — a few hundred km at least — not the nearest one.
>
> Measured at the station while this was being chased, all good: ALC 0.24,
> forward power ~10 W, the operator's own meter, a real 20 m antenna (HF20X),
> split/RIT/XIT all off.

A session that meets 1 and fails 2 is still a result: it says the band was shut, and costs one
line in the log.

### What this does **not** settle

- It is **one-way**. There is no ARQ, no turn protocol, no Chase — the fan-out cannot transmit.
  The two-station work remains the only test of the link layer.
- Public KiwiSDRs have unknown antennas and feedline loss, so **absolute link budget means
  nothing**; delay and Doppler *structure* is unaffected (PRD §8.5).
- Blocked on the owner: **§9.5** (go/no-go) and, for 20 m, **§9.3** (band edges). The driver
  refuses to transmit without `--i-have-the-owner-gate`.

---

## Stage 4 — the ionosphere, two-way (was: the 5 km leg's real successor)

**Stage 4a above now comes first**, and changes what this stage is for. 4a gets delay spread,
per-tap Doppler and a one-way `real-HF` decode with no second operator; what 4 still uniquely
adds is a **two-way** link — ARQ, the turn protocol, rate adaptation closing the loop over a
real path. Run 4a first: it is cheaper, it needs nobody else, and its delay-spread number tells
you what `n_taps` a two-way attempt should even fly.

After alpha, skip straight to [`field_testing.md`](field_testing.md) R5: NVIS, 40 m day /
80 m night, ~50–300 km, a second licensed operator. That is Monkey #2, the only question no
bench or groundwave path can answer — and the multipath/Doppler/`n_taps` questions the old
Stage 3 hoped to probe arrive here for real, not as 6 km maybes.

---

## Safety and legality

- Licensed operators, callsign ID per session, a data-legal segment — **28.560 MHz USB** per
  the frequency plan above (50.153 MHz USB-data was used for the previous 6 m field test).
- 1–4 W into real antennas at ~500 m / ~6 km — no attenuator maths needed; this is ordinary QRP
  operation, unlike the conducted R2 test which requires ≥60 dB of rated attenuation.
- **Both radios in DATA mode, not voice USB — this is load-bearing.** The IC-7300 in plain
  USB modulates from **MIC** ("DATA OFF MOD"); USB audio only reaches the modulator in
  **USB-D (hamlib `PKTUSB`)**. Found 2026-08-28 the hard way: the radio keyed, ALC read 0,
  the PA emitted ~nothing, and only a −26 dB carrier leak reached the co-sited HF+ — while
  every harness banner looked healthy. In PKTUSB the same tone drove ALC 0.875 and full PO.
  As of 2026-08-29 the station **can** set this over CAT: `--set-mode PKTUSB` puts the rig in
  USB-D at bring-up (the default `HamlibRig` path holds a rigctld open — see
  `prd_hamlib_rig.md`). Front-panel setting remains the fallback for the no-CAT paths
  (`--vox`, `--ptt-rts/--ptt-dtr`).
- IC-7300: MOD source = USB/ACC, USB MOD level > 0. Speech processor **off** both ends.
- **Drive level on the 7300:** frame audio at peak 0.50 → ALC ≈ 0.67 and 4/4 CRC-valid
  through the HF+; peak 0.85 would pin ALC (0.6 tone already read 0.875). Start at 0.5.
- **IC-7300 responder chain, measured on the Mini (2026-08-28):** CAT answers at
  **115200 baud only** (9600/19200/38400 all silent — pass `--rig-baud 115200` explicitly);
  macOS enumerates the 7300 codec as **two** "USB Audio CODEC" output devices and only the
  *second* (index 3 on the Mini) reaches the radio — the first is a phantom that plays to
  nowhere, so pin the device by index, not name. Verified end-to-end: CAT-keyed 3 s tone at
  28.580 USB / 5 % power, captured on the co-sited HF+ (`airspyhf_rx -g off -t 8` — AGC off,
  48 dB attenuation, or the co-sited signal clips), tone recovered at +984 Hz (−16 Hz
  TX↔RX offset). Radio left at 28.580 USB, RF power 5 %.
- Never `kill -9` a station mid-TX — it latches the rig PTT. v0.03 registers PTT-off on exit
  (atexit + SIGTERM/SIGINT); use Ctrl-C. **With the default `HamlibRig`/rigctld path this rule
  is if anything sharper:** the daemon (not the station) holds the serial port, so a `kill -9`
  orphans it with PTT still asserted for RTS *and* CAT — the "line drops when the process
  dies" property only holds for the raw-serial `--ptt-rts` path. For an unattended CAT-dead
  radio, prefer `--ptt-rts`; otherwise set the rig's TX timeout (TOT) as the hard-kill
  backstop. The kill-9 latch behaviour per PTT type is the outstanding bench test
  (`prd_hamlib_rig.md` §5) — run it before the first unattended field use of the daemon path.
- macOS: mic access works only from a GUI Terminal, never over SSH.

## Known limits this campaign will not resolve

- **Chase combining will not show a benefit.** A retransmitted frame is not the same codeword
  (live `snr_q`/`doppler_q` change between a frame and its repeat), so the combiner accumulates
  mismatched codewords. Expect `combines > 0` and no delivery gain. CRC-guarded, so harmless.
- **The floor rungs are unreachable.** 162–5184 s per frame; `session_rungs()` excludes them.
  Nothing below rung 8 (803 bps) can be exercised on air.
- **No fast-fading operating point exists.** Every coherent rung is `regimes={"slow"}`. A
  groundwave path is slow, so this campaign will not hit the gap — but an ionospheric one may.
