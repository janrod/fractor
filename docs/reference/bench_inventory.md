# Bench inventory — read this before asking the owner what is on the bench

**Owner's standing instruction (2026-09-27): do not ask again what hardware is available.** Check
this file, `.env` (git-ignored, keys documented in `.env.example`) and the live device list.
Update this file when the bench changes.

## What exists

| item | role | how it is reached |
|---|---|---|
| **Icom IC-7300** | HF transceiver; the rig behind every on-air campaign (the sounding corpus, A2, A4) | CAT `/dev/cu.usbserial-0003` @ 115200, hamlib model 3073; audio `USB Audio CODEC` (enumerates as an in/out pair). All in `.env`. |
| **Yaesu FTX-1F** | second HF transceiver | CAT on the Silicon Labs dual port `/dev/cu.usbserial-0003{0,1}`, Hamlib 1051 (FTX-1; 1045, written here before 2026-12-08, is the mcHF QRP); audio is a one-device combined codec (`USB Audio Device`) and needs ONE duplex stream — see memory `combined-codec-needs-duplex-stream` |
| **Icom IC-705** | third HF transceiver (bench from 2026-10-17; 10 W on external 13.8 V, 5 W on battery) | CAT on the first of its two USB serial ports, `/dev/cu.usbmodem1201` @ 115200 (`1203` does not answer), hamlib 3085; audio `USB Audio CODEC` (an in/out pair, as the IC-7300). Behind its dummy load it picked up ~30 dB less of the IC-7300's leakage than the AirSpy beside it, too little for a session; swapped out for the FTX-1F 2026-10-18 |
| **Dummy loads** | both transceivers are permanently into dummy loads | — |
| **AirSpy HF+ Discovery** | measurement receiver, 0.5 kHz–31 MHz | `airspyhf_rx` / `airspyhf_info` (Homebrew `airspyhf`), e.g. `airspyhf_rx -r x.iq -f 14.118 -a 768000 -g on -n <samples>` |
| **Two HackRF One** | noise/interference generator, 915 MHz HackRF-to-HackRF link (`docs/bench_results/ota_915_hackrf2hackrf_2026-08-22.md`) | `hackrf_info`, Homebrew `hackrf`; not always plugged in |

## Antennas — one per band, swapped BY THE OWNER

- **Single-band whips for 40 m, 20 m and 15 m, plus a Gabil GRA-7350T telescopic whip** (the 20 m whip rated
  220 W SSB, owner 2026-11-07, flown at 100 W with 129 s key-downs that night; the Gabil 7–30 MHz
  and 50 MHz by coil and length markings, extra 3.5 MHz coil; 130 W SSB rating — keep long digital
  key-downs to about 50 W on it). It covers 17 m and 12 m too, set by hand for ONE band at a time.
  Only ONE is on the IC-7300 at a time. **A band change means the owner physically swaps the
  antenna first.** Sequence: propose the band, the owner swaps, the owner says go, then tune
  and key. Never tune or key another band on the antenna currently connected; see memory
  `never-change-band-without-permission`.
- **The IC-7300's CAT SWR reads AFTER its internal tuner, so it cannot see the antenna's real
  match.** It read 1.00 on the dummy load, on the whip at 15 m, and on the whip at 10 m.
  2026-09-27 incident: 10 m was keyed without permission (4 s at ~10 W, then two 13 s FT8 CQs at
  ~46 W). The owner measured the whip at **just under 3:1** before the rig; the tuner absorbed it
  and the rig read 1.00.
- **An `--antenna-check` pass is therefore not evidence of a safe match.**
- **The antenna interlock enforces this (owner gate 2026-09-28, `radio/antenna.py`).** Set
  `FRACTOR_ANTENNA_BAND` in `.env` to the antenna connected right now: `15m`/`20m`/`40m`
  for a whip, the band the variable 10/6 m antenna is set for, `multiband` for a tuned random
  wire (any band; an ATU tune runs over CAT before the first key-down on each band, and a
  failed tune refuses), or `dummy` for the dummy load. **Unset refuses to tune or key.**
  Update it every time the antenna changes; it is the operator's statement, like the callsign.

## Receiver front-end settings — what each control really does (measured 2026-09-29, `RF-bench`)

**IC-7300 has TWO different "ATT" controls, and only one touches the receiver.**

| control | how | values | affects | CAT (hamlib 3073) |
|---|---|---|---|---|
| receiver attenuator | hold **P.AMP/ATT** 1 s (push P.AMP/ATT to clear) | **20 dB only** | receive path — signal, noise, the USB audio we record | `L ATT 0/20`, `l ATT` |
| audio-scope attenuator | **ATT** soft key on the **audio scope** screen | 0/10/20/30 dB | the FFT scope display only (manual p.74: "attenuator for the FFT scope") | none |
| preamp | push **P.AMP/ATT**; remembered **per band** | OFF / P.AMP1 (wide range, HF) / P.AMP2 (high gain, 6 m) | receive path | `L PREAMP 0/1/2` — the **index**, not dB (`L PREAMP 10`/`20` is silently ignored, reads back 0) |

Measured, FTX-1F → IC-7300, 7.065 MHz, dummies: CAT ATT 20 took SNR 18.2 → 9.2 dB@4k; the
panel's 10/20 dB (the scope ATT) changed nothing (18.1 dB, CAT read 0). The waterfall barely moves
with the real 20 dB ATT because it follows post-AGC audio. **Trust CAT readback + the recorded
audio, not the screen.** Every RX-setting run sets over CAT and verifies readback before keying.

**FTX-1F receive preamp: never AMP2 on a strong signal.** IC-7300 → FTX-1F at ~30 dB SNR: AMP2
reads the same SNR as AMP1 but ~5 dB worse equalizer-fit quality (compression) and fails 16-QAM
(rung 0 0/4 everywhere; rung 1 symbol-spaced 0/4). **AMP1** is best (30.6 dB, cleanest), **IPO**
also clean (~21 dB). All rungs decode symbol-spaced on AMP1/IPO. `coherent_rungs_bench_2026-09-28.md`.

**RF gain is not an SNR dial on the FTX-1F (measured 2026-09-30).** Leakage-coupled at ATT 12, RF
gain 1.0 / 0.8 / 0.6 all read +27 dB (7.065 MHz) — the knob scales the audio, not the SNR, because
the bench SNR is the transmitter's own noise. At RF gain 0.26 the codec gets −70 dBFS (~20 distinct
16-bit levels) and the "SNR" falls to about +3 dB only because the floor becomes the codec's, 80% of
it outside the signal band. That setting is kept deliberately as the **codec-floor condition**,
since it exposes the full-band energy-tracker defect (`ack_detected_bench_2026-09-29.md`), but it is
not a weak radio path. **For a true weak RF path, add real RF noise:** HackRF band-limited noise
(`hackrf_interferer.py --mode noise`, bench dial 28.580 MHz). At gain 12, with the IC-7300's drive
26 dB down, it gives +3.6 dB at the FTX-1F with the codec at −20 dBFS. The IC-7300's output does
not track its drive linearly (ALC), so measure each operating point rather than computing it. The
IC-7300's RF-gain dial is different: its floor stays 96% in-band (IF-filtered) and its audio at
−34 dBFS, so its lower readings are real receiver noise.

## What does NOT exist — plan around it

- **No external attenuator** (the rigs' own front-end ATT is above) and **no sampler/tap**: nothing may be cabled from a PA output to the AirSpy.
- **The radios cannot be cabled to each other.** The two-station bench is coupled by **leakage**
  from the dummy loads, not a channel (`devlog.md`, "The bench is leakage, and leakage is not a
  channel"). Any path loss is uncontrolled.
- **Sky work needs the owner to connect the right antenna** (above) and move the IC-7300 off its dummy load.

So the AirSpy measures a transmitter **by leakage pickup**: dynamic range is set by coupling,
not by a known attenuation. A spectral-width measurement (A1) needs ≥ ~45 dB between the carrier
PSD and the capture's noise floor, and has to check the AirSpy is not clipping.

## Flying a sounding session: `scripts/fly_session.py`

One command per sky flight, promoted from the 2026-09-27 session script `fly.sh`:

```
python scripts/fly_session.py <tag> --rungs 16,16-L48 --repeats 4 --freq-hz 21130000 \
    --i-have-the-owner-gate            # or --channel-plan 15m instead of --freq-hz
python scripts/fly_session.py <tag> --rungs 16 --freq-hz 21130000 --dry-run   # print only
```

- **It never keys.** Every key-down goes through the unchanged `run_active_sounding.py`
  (band-plan interlock on the read-back dial, watchdog, CW ID, listen-before-key), run as a
  subprocess. The owner's go is that harness's `--i-have-the-owner-gate`, passed through and
  never implied. Anything after `--` goes to the harness verbatim.
- Defaults are the 2026-09-27 flights': the 8-receiver 15 m roster, `--tx-peak 0.066`,
  `--rf-power 0.5`, one drive step, `--no-preflight-tone --allow-nogps`.
- After the harness prints the closing CW ID, it **reaps the KiwiSDR recorders**: one hung at
  0 audio bytes, or one whose capture stopped growing for `--stall-s` (20 s), is killed; one
  still growing is left to finish (cut at `--max-wait-s`).
- Then it decodes (`decode_sounding_session.py` → `decodes.json`, with the CW-ID control) and
  regenerates `docs/reference/ladder_scorecard.md`. The harness log is
  `results/active_sounding/fly_<session>.log`.

## Safety rules that apply to every keyed bench run

- Every key-down goes through `radio.band_plan.check_transmit` on the dial the rig **reads back**.
- Run keyed jobs with `python -u`. Before starting, check `pgrep -fl rigctld` for orphans.
- Owner's standing power instruction: start low (≈5 W) and step up deliberately.

## Bench topology and coupling (2026-10-18)

* IC-7300 on the laptop; FTX-1F (or the IC-705) and the AirSpy on **bench-b.local, ssh user `Jan`**, repo
  `~/Dev/fractor-bench`, tmux session `fractor`, `.env` per rig (`.env.ic705` kept).
* **Couple on 10 m, not 40 m.** Between the dummy loads, 7.0535 MHz gave keyed-tone presence 1–3 dB both ways;
  28.580 MHz gives 20–22 dB IC-7300 ↔ FTX-1F, about +3…+8 dB@4k in session. Too little for 64-QAM at a rig receiver.
* Each `rigctl` call to the FTX-1F takes ~2 s (hamlib backend open), so `bench_rigs` keying on it waits ~10 s before
  the audio and stays keyed ~2 s after: capture windows must allow for it. The stations hold one rigctld and do not pay it.
