# Radio-day runbook: the active sounding leg

Everything needed to run the active leg from a cold start, in order. The design rationale is
`prd_channel_sounding.md`; this is the operating procedure.

**Two owner gates are still open and this runbook does not close them:** §9.3 (the exact 20 m
band-plan edges against 告示第80号) and §9.5 (go/no-go on the campaign). The driver refuses to
transmit without `--i-have-the-owner-gate`, which *records* that §9.5 was taken; it does not
grant it. §9.1 (licence) and §9.2 (equipment filing) were cleared by the owner on 2026-09-19.

**Where this sits:** [`field_campaign_v03.md`](field_campaign_v03.md) **Stage 4a** — the
ionospheric leg that needs no second operator. That section carries the session plan (band,
radio, distance ladder, gates); this file is the operating procedure.

## What this session is for

One thing the passive campaign structurally cannot reach: **delay spread**. A carrier is one
tone, so it is one tap. Our frames are 2.4 kHz wide and resolve ~400 µs, which is enough to
separate the 0.5 ms and 2 ms cases that decide whether the controller's off-surface ceiling is
protecting the link or costing up to 2× — on **49% of daylight channel-time**
(`bench_results/measured_surface_2026-09-19.md`, `bench_results/sounding_diurnal_2026-09-19.md`).

It is also the only route to a `real-HF` **link** row. Every keyed frame is a decode trial at a
known rung, with a payload derived from a recorded seed, so each capture is checkable
bit-for-bit rather than merely plausible.

## One-time setup: `.env`

Callsign, rig port and audio device live in a **git-ignored `.env`** at the repository root —
they are operator- and machine-specific, and a callsign is personally identifying. Copy the
committed template and fill it in:

```bash
cp .env.example .env    # then edit; `rigctl -l` lists rig model numbers
```

Precedence is flag > environment variable > `.env`, and every flag keeps the fallback it had
before, so this is optional: with no `.env` everything behaves as it always did. The keys this
runbook uses are `FRACTOR_CALLSIGN`, `FRACTOR_RIG_MODEL`, `FRACTOR_RIG_PORT`,
`FRACTOR_PTT_PORT`, `FRACTOR_AUDIO_DEVICE` and `FRACTOR_SOUNDING_FREQ_HZ`. Leave the frequency
blank until the §9.3 band-plan edges are confirmed.

## Before the radio is connected

```bash
# 1. Cost and check the plan. Transmits nothing, touches nothing.
OMP_NUM_THREADS=1 .venv/bin/python scripts/run_active_sounding.py --dry-run
```

Expect the default session: **rungs 0–8, 3 frames each, drive 1.00 / 0.35 / 0.10 — 81 frames,
1.2 min keyed, 3.4 min wall, 36% duty, longest key-down 5.0 s.** If it prints `REFUSED`, the
plan is outside the PTT watchdog bound, the session budget or the 50% duty cap; shorten
`--repeats` or drop the slowest rung rather than raising the bound.

**The spectral pre-flight runs at render time and can refuse too (exit 5).** Each rung's audio
is measured at the loudest drive step; the session stops if it clips or exceeds `--max-obw-hz`,
because occupied bandwidth is a legal constraint (無線局運用規則第257条, PRD §9.4).

**占有周波数帯幅 means the 99% power bandwidth**, not the −26 dB width — and on that
definition the shipped waveform occupies **2798 Hz**, clearing the 3 kHz 狭帯域 threshold, so
this fires only if `--tx-peak` is clipping or the modem geometry has changed. The pre-flight
measures the *waveform*, over 20 000 symbols of continuous modulation; measuring one keyed
burst instead reads ~3.2 kHz because its preamble and on/off transients are broadband. PAPR
runs 8.1–11.6 dB and rises with constellation order — rung 0 peaks hardest, and that is where a
PA misbehaves first.

## Rehearsal, with receivers but no RF

```bash
# 2. Full dress rehearsal: the KiwiSDR fan-out really records, nothing is keyed.
OMP_NUM_THREADS=1 .venv/bin/python scripts/run_active_sounding.py --no-tx \
    --freq-hz 14105000 --receivers tokyo,fairbanks,philippines
```

This is the step that catches the expensive failures before any airtime is spent: a receiver
that is busy or has lost GNSS lock, a frequency the roster cannot hear, a kiwirecorder that
will not connect. It costs nothing but wall time. **Do it at the frequency and time of day the
real session will use** — receiver availability is the variable.

Check afterwards that each receiver wrote a WAV of roughly the expected size and that
`manifest.json` lists every block with plausible UTC stamps.

## The session

```bash
# 3. The real thing.
OMP_NUM_THREADS=1 .venv/bin/python scripts/run_active_sounding.py \
    --i-have-the-owner-gate \
    --freq-hz 14105000 \
    --rig-port /dev/tty.usbserial-0003 --rig-model 2 \
    --receivers tokyo,fairbanks,philippines
```

**Stay at the keyboard.** PRD §6 specifies attended automation: Ctrl-C aborts, releases PTT and
still writes the manifest for whatever was completed.

What the driver does, in order, and why:

1. **Renders every rung's audio before anything is keyed.** Turbo modulation under PTT would
   waste airtime and put an unbounded computation inside the watchdog's window.
2. **Starts one continuous recording per receiver**, then waits 20 s. kiwirecorder takes seconds
   to connect, and a per-block capture would miss the start of every block it was meant to catch.
3. **Refuses to key if no receiver is recording.** A session keyed into nothing is airtime spent
   for no measurement.
4. Keys each block, loudest drive first while the operator is certainly watching, rungs ascending
   inside a step so a truncated session still holds the robust rungs.
5. Writes `manifest.json` with a UTC key-on/key-off pair per block. **Without it the captures
   are unsearchable** — a 20-minute recording with no index of which second holds rung 3.

## During the session, watch for

| symptom | meaning | action |
|---|---|---|
| `*** PTT WATCHDOG ***` | a key-down ran past its bound; the watchdog un-keyed | stop, do not re-run — find out why the main thread blocked |
| `PTT RELEASE UNVERIFIED` | the rig may still be keyed | check the rig physically, now |
| a receiver's WAV stops growing | kiwirecorder dropped | note it; the session continues, that path is lost |
| near receiver shows `adc_ov` | we cooked its front end | drop the top drive step next session |

## Afterwards

The recordings and `manifest.json` land in `results/active_sounding/<UTC stamp>/`. Run the
extraction on the directory:

```bash
OMP_NUM_THREADS=1 .venv/bin/python scripts/extract_sounding_channel.py \
    results/active_sounding/<stamp>
```

It reads the manifest, finds each keyed block in each receiver's recording, and writes
`channel.json` beside them: RMS delay spread against the **257 µs** pulse-shaping floor,
per-tap Doppler spread and shift, differential Doppler, the scattering function, and the
per-rung decode from the same samples.

It also prints the **out-of-band check**: the received occupied bandwidth against the
transmitted figure the manifest carries, on the strongest capture. That difference is the
transmitter's own contribution, and it is the half of PRD §9.4 a radio is needed for. Read it
only on a strong capture — noise widens every bandwidth convention, so a weak receiver reports
its own floor as splatter.

**Read the correlation column first.** Any block below 0.25 is reported `no_signal` and
excluded — a session keyed into a dead band must not yield a confident channel estimate of its
own noise. A `*` after the delay spread means it cleared the floor; without it the path is
"flat within our resolution", not flat.

**Keep the raw IQ.** Every figure in both passive campaigns is recomputed from raw IQ rather
than taken from the harness's own log, and recomputation moved several spread figures by more
than 2× against what the code running at the time recorded.

## Known limits to state in the write-up

- The passive leg resolves `fd ≤ gain_fs/10` — 20 Hz at the 200 Hz gain rate. That is above
  everything observed (corpus max 2.757 Hz) and **below the CCIR `disturbed` class** (30 Hz).
- Public KiwiSDRs have unknown antennas and unknown feedline loss, so absolute link budget is
  uncertain. Delay and Doppler *structure* is not affected (PRD §8.5).
- One transmitter, a handful of receivers, one point in the solar cycle. Nothing generalises to
  other seasons or geometry.
