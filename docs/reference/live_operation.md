# Live operation — running FRACTOR on real radios

> **Superseded for radio operation** (stamped 2026-10-11): §4 drives `run_live_station.py`, which
> no longer exists; the station is [`station_v0_03.md`](station_v0_03.md) and the procedures are the README's
> Quickstart. §3's `run_soundcard_loopback.py` was deleted 2026-12-07 (T2); `run_digirig_selftest.py` is current (it flew
> v4 rungs 19 and 16, today's 5 and 4, after the floor family it used was deleted on 2026-10-11).

This is the operator's guide to taking the sim-validated modem onto real hardware:
a sound card for audio and Hamlib for PTT/CAT. Everything below runs on *your*
machine — the sim environment has no audio device or serial port, so these steps
cannot be exercised by the test suite; what the suite *does* prove is the wiring, via
`scripts/run_live_station.py --dry-run` (mock sound card + rig, loopback channel).

The path is deliberately staged: **software loopback → sound-card loopback → one
radio into a dummy load → two radios over the air.** Each stage catches a different
class of problem before the next.

## 0. Install the host dependencies

The DSP stack (NumPy/SciPy) is already required. The hardware layer adds two
optional dependencies, imported lazily so the sim never needs them:

```
pip install sounddevice          # PortAudio bindings for the sound card
# Hamlib (rigctl) via the OS package manager, e.g.:
sudo apt install libhamlib-utils  # provides `rigctl`
```

`radio/hardware.py` shells out to `rigctl` for PTT/CAT and uses `sounddevice` for
audio; both raise a clear error if missing.

## 1. Software loopback (no hardware) — already passing

```
python scripts/run_wav_loopback.py           # turbo path: message -> tx.wav -> channel -> rx.wav -> decode
python scripts/run_two_station_sim.py --audio # two stations, real floor audio, generated noise floor
python scripts/run_live_station.py --dry-run  # the live wiring, mock sound card + rig
```

These confirm framing, acquisition, decode, and the ARQ handshake end to end. Run
them first; if any fail, the radio will not help.

## 2. Pick the sound card and the rig

List audio devices:

```
python -c "import sounddevice as sd; print(sd.query_devices())"
```

Note the **index** (or a unique name substring) of the interface wired to the
radio's audio in/out (a Digirig, a SignaLink, or the rig's built-in USB codec).
Pass it as `--audio-device`.

Find the Hamlib model id for each rig (`rigctl -l | grep -i <model>`):

- **Yaesu FTX-1F** — a recent Yaesu; use its Hamlib id (the newest matching Yaesu
  entry, or the generic Yaesu CAT id if a specific one is not yet in your Hamlib
  build). CAT over its USB serial port sets frequency/mode and keys PTT.
- **Lab599 TX-500** — has no USB; it is operated through a **Digirig** (or similar)
  that provides the audio codec and a CAT/PTT serial line. The TX-500's CAT is
  Kenwood-like; use the Kenwood-compatible Hamlib id the Digirig docs recommend, or
  drive PTT via the Digirig's RTS/DTR line if CAT PTT is not available.

Sanity-check rig control before transmitting:

```
rigctl -m <model> -r <port> f          # read frequency (CAT link works?)
rigctl -m <model> -r <port> T 1; sleep 1; rigctl -m <model> -r <port> T 0   # PTT on/off (INTO A DUMMY LOAD)
```

## 3. Sound-card loopback (no RF) — with an injected channel

Before RF, close the audio loop **physically** with two sound cards cabled together —
node A line-out → node B line-in and back — and run the real stack over it. This

> **Hardware note (Raspberry Pi 4).** The Pi 4's single 3.5 mm jack is a 4-pole TRRS
> that is **output-only** (stereo audio + composite video); the board has **no audio
> input**. So each Pi needs a **USB sound card** that has both an out and a line/mic
> **in** (a ~$5 CM108-type dongle works; a USB audio interface with a real line-in is
> cleaner) — the same class of adapter used to interface to a radio. Wire it as a
> bidirectional pair with **two** 3.5 mm male–male TRS leads:
> `Pi1 OUT → Pi2 IN` and `Pi2 OUT → Pi1 IN`. Keep the USB card's output level low
> (~20–30 %); if you see hum or a DC offset between the two independently-powered Pis,
> an inline audio isolation transformer ("ground-loop isolator") clears it. The USB
> card runs 44.1/48 kHz natively while the robust rungs use fs = 4000, so
> `SoundDeviceAudio` must set (or resample to) the modem's rate.

shakes out what the pure-software loopback cannot: the real **DAC→cable→ADC** analog
path, two **independent sample clocks** (the cards drift ppm apart, exactly as two
radios do), quantisation, DC offset, and **levels/clipping**. Keep the drive low: the
robust rungs are weak-signal waveforms, so a clean, uncompressed, unclipped audio path
matters far more than level.

A bare cable is nearly noiseless, so the channel is **injected in software** to a
chosen SNR@4kHz (`--snr4k`, the same dB@4kHz convention as the sim) — this is what
lets the cable test confirm the modem still closes at *depth* over the real audio
path, not just at high SNR. Each node runs `scripts/run_soundcard_loopback.py` (no
rig / no PTT — a cable is always live). Two Raspberry Pi 4s are the intended nodes
(also the Phase-3 target hardware, so this doubles as real-platform bring-up):

Bench bring-up order (do these in sequence — each rules out a layer):

```
# 0) prove the software with no hardware:
python scripts/run_soundcard_loopback.py --dry-run --snr4k -10

# 1) find the Digirig's device index:
python scripts/run_soundcard_loopback.py --list-devices

# 2) SELF-LOOP tone check (one Digirig + a Tip<->Ring1 self-loop plug): confirms
#    RIG_AFOUT -> RIG_AFIN and sets the level BEFORE any modem frame. Aim -20..-6
#    dBFS, no clipping, peak frequency matching, tone/rest SNR > ~10 dB:
python scripts/run_soundcard_loopback.py --tone-check --audio-device <idx> --tone-hz 1000

# 3) build the Tip<->Ring1 crossover between the two Digirigs, then RIGOROUSLY
#    characterize the AUDIO PATH before any modem frame — a safety-first staged bench
#    (discovery -> input noise floor with NO output -> a -34 dBFS first tone -> a level
#    ramp that STOPS the instant the far input clips -> both crossover legs -> frequency
#    response -> the two cards' sample-clock offset in ppm -> a PN-burst integrity check).
#    It never transmits a modem waveform and never drives blindly toward a rail:
python scripts/run_audio_bench.py            # auto-detect, or --dev-a/--dev-b
#    (--dry-run shows the staged report through a mock cable, no hardware.)

# 4) only once the audio bench is all green, the modem self-test — tone check BOTH
#    crossover legs + a real modem frame each way, PASS/FAIL and exit code:
python scripts/run_digirig_selftest.py --snr4k -8
#    (--dry-run runs the same checks through a mock cable, no hardware.)
```

The self-test is the one command to run on a fresh wiring: it exercises both
directions of the crossover and the modem over the real DAC→cable→ADC path with two
independent card clocks, and exits non-zero if any leg fails — so it scripts and
repeats cleanly. If a modem leg fails but its tone leg passed, the cable is fine and
it is a level/SNR issue (raise `--snr4k`, check gains); if a tone leg fails, that
crossover conductor is wrong.

The sound card runs at 48 kHz while the robust rungs use 4 kHz; `--device-fs 48000`
(the default) resamples transparently, so you don't fight PortAudio over rates. Then
run the contact — on the two Pis (one each), or orchestrated over SSH:

```
# then on the two Pis (one each), or orchestrate both over SSH from a controller:
python scripts/run_two_pi_test.py \
    --initiator ssh://pi@piA --responder ssh://pi@piB \
    --repo /home/pi/fractor --message "PING de FRACTOR" \
    --snr4k -10 --initiator-device <A-idx> --responder-device <B-idx>
# add --dry-run to just print the two SSH commands and run them by hand.
```

Operate in the robust rung's regime for this test: inject **−4 … −11 dB** on rung 19 (its
floor is −11.2 dB@4k on `ccir_moderate`).
Start at a shallow `--snr4k -10` to confirm the cable and clocks, then walk it deeper
toward the rung's floor. The single-radio audio-loopback variant (patch a radio's
audio out back to its own in, with PTT) still works via `run_live_station.py
--dry-run`'s live path; the two-node cable test above is the more faithful precursor
to the two-radio contact.

## Repeatable test procedures

The staged bring-up above brings a fresh wiring to life once; the procedures here
turn that into a repeatable pass/fail battery, with the numbers that count as a pass
and a two-station link protocol the loopback in §3 doesn't cover. Every step is
stop-on-abnormal: if a reading is wrong (clipping, all-zeros, a stall), fix it before
driving anything further — never drive or hot-swap into a stressed state. Results from
the first full run are in
[bench_results/audio_bench_2026-08-20.md](../bench_results/audio_bench_2026-08-20.md).

### Ground rules

A few wiring rules that a BER sweep won't catch but a real bench will:

- **Common ground, floating supplies.** For a two-box link, power each node from an
  isolated low-voltage supply (Pi wall-warts are fine) and let the audio cable's
  sleeve be the only ground path between them. Two mains-earthed desktops make a
  ground loop (hum, clipping). Don't add a second ground path (shared powered hub,
  wired Ethernet to a common switch) in parallel with the audio cable; use WiFi for
  control.
- Never hot-plug a USB codec while a stream is open or across un-commoned grounds — a
  transient across the jack can kill an I/O stage. Stop all audio, then re-plug.
- Disable Auto Gain Control on the USB codec (`amixer -c <card> sset "Auto Gain
  Control" off`); AGC fights a modem signal.
- Capture drop-free. Use callback streams (never a blocking read loop) — a dropped
  input block slips a frame (preamble aligns, the rest is noise → BER ~0.5), and a
  tone survives it so a level check won't catch it. Every capture must report `xrun 0`.
- Never clip: aim for a received peak ≲ 0.5 (≈ 6 dB headroom). Cheap codecs are hot;
  trim `Mic`/`Speaker` and re-check before driving a frame, then `alsactl store`.

### Pass criteria for the §3 bench

The §3 commands each have a reading that counts as a pass:

- **Audio bench** (`run_audio_bench.py`): all stages green — noise floor < −40 dBFS,
  tone/rest > ~10 dB, clock offset inside ±1500 ppm, PN integrity corr > 0.3. A tone
  crossing is not a clean-enough path for a modem; a padded or tilted path passes the
  tone bench but needs the modem test to prove it, so read each stage's numbers rather
  than just the green light.
- **Digirig self-test** (`run_digirig_selftest.py`): all four checks PASS, exit 0
  (tone A→B, tone B→A, a floor-mode frame each way). It uses the persistent
  `TwoCardLink` transport, so no per-burst stream churn stalls the codec.

### Two-station link (two nodes, one card each)

The real topology, and the one §3's single-machine cross-wiring can't exercise:
`scripts/pi_bench_node.py` on each node, DSP/decode on the orchestrating host over
SSH. Setup per node — a venv with `numpy`+`sounddevice` (`apt install libportaudio2`
on Linux), the node script copied over, and the mixer set clean:

```
python3 -m venv ~/fractor-node && ~/fractor-node/bin/pip install numpy sounddevice
scp scripts/pi_bench_node.py <node>:~/node.py
amixer -c <card> sset "Auto Gain Control" off
amixer -c <card> sset Speaker 100% unmute ; amixer -c <card> sset Mic 32% cap
sudo alsactl store
```

Run the checks in order; each is stop-on-abnormal:

- **C1 — idle floor / ground-loop.** `node.py floor` on each. Pass: not all-zeros, no
  clipping, no dominant 50/60 Hz spike (a hum spike is a second ground path — fix the
  wiring, don't add copper).
- **C2 — tone both legs.** Play a 1.5 kHz tone one way, record the other, both
  directions. Pass: the tone is live (> ~−50 dBFS) and not clipping on each leg. If one
  leg is dead and stays dead across a reboot, swap the cards — a fault that follows the
  card is a bad port.
- **C3 — modem frame (coherent).** A BPSK-turbo `OTALink` frame each way, decoded on
  the host. Pass: BER 0 (bit-exact), `xrun 0`, both legs.
- **C4 — ARQ handshake.** `scripts/run_two_pi_handshake.py` — CONNECT → CONNECT_ACK →
  DATA → ACK → DISCONNECT. Pass: both sessions DONE, message delivered bit-exact, 0
  retransmits.
- **C5 — real-message traffic.** `scripts/run_two_pi_messages.py` — short, Winlink-
  style, and incompressible binary messages. Pass: all bit-exact; the >112-byte ones
  fragment into multiple DATA frames and reassemble; text compresses, binary doesn't.
- **C6 — QAM ladder.** `scripts/run_two_pi_qam.py` — QPSK / 16-QAM / 64-QAM at various
  code rates, both legs. Pass: the highest bit-exact rung is the hardware ceiling for
  that codec. A dense-QAM rung that fails at high gap-SNR is phase-noise-limited —
  confirm with a drive-level sweep (no effect) and a long-pilot-cluster variant
  (`pilot_len=24` recovers it, at a throughput cost); that is a codec limit, not a
  modem limit.

Through C6 the whole stack (LDPC/turbo + non-coherent FSK floor → passband audio →
independently-clocked sound cards → ARQ) is proven bit-exact on a two-Pi link. What
remains untested is RF itself — ionosphere, real multipath/Doppler/QRM — which is the
next section.

## 4. One radio into a dummy load, then two over the air

With a dummy load, run the responder on one station and the initiator on another and
confirm a full handshake keys, transmits, and decodes. Then go on the air:

```
# Station A (has traffic):
python scripts/run_live_station.py --role initiator --message "CQ de FRACTOR" \
    --audio-device <idx> --rig-model <A-model> --rig-port <A-port> \
    --frequency 14074000 --mode USB --rate 1.5

# Station B (listening):
python scripts/run_live_station.py --role responder \
    --audio-device <idx> --rig-model <B-model> --rig-port <B-port> \
    --frequency 14074000 --mode USB --rate 1.5
```

Start on a **robust, slow rung** (`--rate 1.5`, error-free to −21 dB in sim) for the
first contact; move up (`--rate 3.0`, `6.0`) once you see it decode. The runner
currently holds a **fixed** operating point; the closed-loop adaptive rate is
validated in `arq/two_station_sim` and folding it into the live loop (so the link
picks the rung from the measured SNR automatically) is the next step.

## Known limits of the first live runner

- **Half-duplex turnaround is timed, not triggered.** `--listen` is a fixed record
  window; a real deployment wants a tone/VOX-triggered turnaround or a scheduled
  slot (WSPR/FT8-style) so the receiver is listening exactly when the peer keys.
- **Fixed rate.** Adaptive rate is in the sim, not yet the live loop.
- **One message per session.** Multi-message / fragment-reassembly is a small ARQ
  extension (the frame format already carries the more-fragments flag).
- **Frequency alignment.** The acquisition corrects a dial offset up to ±60 Hz; set
  both radios to the same nominal frequency so the offset stays in range.
```
