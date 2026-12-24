# Fractor field testing — from bench to real radios

The plan to retire **Monkey #2** — *does the hybrid PHY work on real radios over a
real HF ionospheric path?* — as cheaply and safely as possible. Most of it is doable
solo on a bench; only the final stage needs a second operator and the real ionosphere.

This is the campaign doc: staged plan, near-term experiments, what to measure, and
the shopping list. For *why* this is the frontier see [`docs/archive/project_tracker.md`](../archive/project_tracker.md);
for what's already proven (and to what evidence class) see [`RESULTS.md`](../RESULTS.md).

## Where we are

Simulation and the two hardware benches (sound cards, 915 MHz HackRF RF) are done and
bit-exact — the DSP + PHY + ARQ stack survives a real analog RF chain, end to end,
adaptively (details and evidence classes in [`RESULTS.md`](../RESULTS.md)). What no bench
here can prove is survival of a real *HF* channel: 915 MHz has no multipath, Doppler,
or fading (room delays are nanoseconds). That is Monkey #2, and only real HF radios
close it.

Two radios are on hand for it: a **Yaesu FTX-1F** and a **Lab599 Discovery TX-500**,
both QRP SDRs — so the campaign is a **short-range / NVIS** exercise, not DX.

| | Yaesu FTX-1F | Lab599 TX-500 |
|---|---|---|
| Class | HF/50/144/430, ~6 W portable SDR | HF/6 m, 10 W QRP SDR |
| PC connection | single USB-C (built-in USB audio + 2 virtual COM ports) | Digirig Mobile (CP2102 CAT + CM108 codec, one USB) |
| CAT | Yaesu CAT (hamlib `rig 1042`-class) | Kenwood/Elecraft-like over USB-C serial |
| PTT | CAT / Standard COM port | CAT, or Digirig RTS |

The FTX-1F side is one cable; the TX-500 side wants a Digirig. Budget one per station.

## What real radios add over the bench

1. **Independent clocks** — a carrier-frequency offset (dial + oscillator, tens of Hz)
   and a sample-clock offset (sound-card ppm, a slow timing drift). Acquisition handles
   both; validated in sim and on the HackRF bench (see [`docs/archive/acquisition_progress.md`](../archive/acquisition_progress.md)).
2. **A real SSB audio chain** — codec/compander, ALC/AGC, TX/RX filters. A single-carrier
   waveform is unforgiving of compression; this is the biggest unknown a real radio adds
   over the HackRF (which had no SSB audio processing). E2 below de-risks it.
3. **Real noise & QRM** — impulsive noise, carriers, adjacent QRM, not clean AWGN. Expect
   the real breakpoint to sit worse than the Watterson sim; the gap is the thing to learn
   (design.md §6.3).

## The staged plan (FTX-1F ↔ TX-500)

Do as much as possible solo on a bench with attenuators and our own channel emulator;
defer the second operator and the real ionosphere to the last stage. R1–R4 are one
person, one location; only R5 needs a partner and distance. (The software stages —
frame→WAV with injected CFO/timing, and sound-card loopback — are already done; see
`run_wav_loopback.py`.)

### R1 — one radio into a dummy load, monitored
FTX-1F transmits the modem audio into a **dummy load**; receive a few feet away on the
TX-500 or an SDR. QRP (≤10 W), 40 m (7 MHz) is a good default, high SNR. **Question:**
does the waveform survive a real SSB TX→RX chain (codecs, ALC/AGC, PTT)? Tune levels.
**Gear:** dummy loads, 2× Digirig, coax — no new RF test gear.

### R2 — two radios, conducted, flat channel (the key breakpoint)
FTX-1F → **power attenuator → step attenuator** → TX-500, all on coax, **no antennas,
no radiation**. Sweep the step attenuator to sweep SNR; measure BER/PER vs SNR@4k — the
first real breakpoint number to overlay on the sim curve.

**Attenuation budget (safety-critical).** TX 10 W = +40 dBm; the RX front end must
**never** see more than ~−10 dBm. Keep **≥60 dB of attenuation at all times**, and the
first pad must be power-rated:
- **Power pad:** 30–40 dB, rated **≥25 W**, sits at the TX (+40 dBm → ~0…+10 dBm).
- **Step attenuator:** 0–90 dB, low power, DC–3 GHz — sets the sweep; keep ≥20 dB dialed
  so RX input stays ~−20 dBm (strong) down to ~−110 dBm (breakpoint).
- **Golden rule: dial maximum attenuation before every key-up; never key with the step at 0.**

### R3 — two radios, conducted + injected channel (the solo Monkey-#2 rehearsal)
R2's cabled path with a **controlled channel** inserted, to test *fading through the real
radios* without a remote site — cheapest first:
1. **Audio-domain `channel_sim`:** FTX-1F audio-out → `channel_sim` (software) → TX-500
   audio-in. Repeatable CCIR profiles through both radios' SSB chains, ~free.
2. **HackRF store-and-forward emulator** spliced into the RF path (see E1).

Run the CCIR ladder (Good/Moderate/Poor/flutter, and the 8.8 ms stress) at swept SNR.
This is the most valuable pre-partner test: real radios, known channel, repeatable, no
ionosphere lottery, no second operator.

### R4 — over the air, short range (optional)
Real antennas, both stations local, low power. At HF this is near-field/groundwave —
benign and flat — so it adds little over R2/R3 except proving the real antenna→air→antenna
path and ambient noise. Can be folded into R5 prep.

### R5 — over the air, real HF channel (NVIS) — the actual monkey, needs a partner
Two stations, two sites, real NVIS antennas; one transmits on a schedule, the other logs;
overlay the measured BER/PER-vs-SNR on the sim curve.
- **Distance ~50–300 km** — the NVIS sweet spot (high-angle skywave). Close enough to be
  reliable, far enough for real ionospheric multipath + Doppler + fading. <50 km risks
  groundwave-only; >400 km leaves the NVIS cone.
- **40 m (7 MHz) daytime, 80 m (3.5 MHz) nighttime**, in a data-legal segment, under license.
- **QRP (5–10 W)** — legal, gentle, and near the deep-SNR regime where the floor mode matters.
- **Antennas:** a low dipole (~0.1–0.2 λ up) per station for high-angle radiation.
- **Long-lead item:** recruiting and coordinating the **second licensed operator** 50–300 km
  away (frequency, schedule, callsign ID, logging format). Everything up through R3 (arguably
  R4) is doable while that's being arranged — start it now.

### Decision gates
- **R2 breakpoint ≈ sim (within a few dB):** the model holds through real radios → proceed.
  If far off, attribute the gap (ALC, codec, front end) before spending on antennas/partners.
- **R3 fading ladder closes:** the hybrid PHY works through real radios on a *known* fading
  channel → the real ionosphere is the only unknown left → recruit the partner, go to R5.
- **R5:** the real answer. Overlay on sim, attribute residuals, feed back into the channel model.

## Near-term experiments (existing gear, solo) — E1, E2, E3

The subset that needs no purchases and no partner. Each is framed to **prove or falsify** —
the point is to learn, not just to make it work. Order = increasing realism.

### E1 — HackRF channel injector (+ 2.4 GHz bookend), then retire the bench
**Setup:** store-and-forward emulator (`scripts/bench/hackrf_channel_emulator.py`, core
validated in `--dry-run`): HackRF A TX modem → HackRF B emulates a CCIR/Watterson channel
(RX-capture → `channel_sim` → re-TX) → SDR receives → decode. Plus a 2.4 GHz run of the
coherent breakpoint (worst-case phase noise, ~+8 dB vs 915 MHz).
- **Prove:** the modem decodes through emulated CCIR channels over real RF (floor error-free
  on flutter; coherent on Good/Moderate); coherent still floors ~0 dB at 2.4 GHz.
- **Falsify:** a failure through an emulated channel where sim says pass → the sim→RF gap is
  bigger than phase noise, a red flag to chase before spending on radios.
- **Gear (have):** 2× HackRF, 1× SDR, bench Macs. **Status: ☑ VALIDATED ON HARDWARE (2026-08).**
  Full 3-node store-and-forward — clone(local) TX → Pro(Mac Mini) applies the CCIR channel →
  **NESDR(Pi, rtl_sdr) RX** → decode — runs `scripts/bench/hackrf_channel_injector_e1.py`.
  Real-RF results (coherent turbo BPSK, BER 0): **good @+16.9, moderate @+17.5, flutter @+11.6 dB**
  — the Phase-2 CCIR results hold through a real 2-hop RF chain + a controlled channel. Key: the RX
  uses **n_taps=8** (auto_taps) so the CCIR multipath echoes are spanned (n_taps=2 — right for the
  flat bench — cannot span 'good's ~1.2-symbol echo). Individual hops verified: clone→NESDR and
  Pro→NESDR both BER 0. **2.4 GHz bookend — DONE:** at 2.45 GHz the pilot **skirt drops to ~0.22**
  (vs 915's ~0.5) — phase noise ~8 dB worse, ∝ frequency as predicted. Effect: the **robust rungs
  survive** (QPSK, 16-QAM r1/2 bit-exact) while the **high-order ceiling is phase-noise-limited**
  (16-QAM r3/4, 64-QAM smear; all passed at 915). So the coherent *floor* is phase-noise-robust across
  the whole UHF range, and since HF (3–30 MHz) phase noise is far lower than even 915, **the ladder is
  a non-issue at the real HF target.** (`FRACTOR_FREQ=2450000000 python hackrf_qam_fly.py`.)
  **✅ HackRF BENCH RETIRED — everything it can prove is proven; next is the real radios (E2/E3).**

### E2 — real radio → dummy load → real radio RX (SSB-chain integrity)
**Setup:** TX-500 → Digirig → **dummy load** (loop a modem frame at **1 W**); FTX-1F on a
**short whip** a foot or two away → Digirig → the existing passband decode. The whip detects
the near-field leak (load body, connectors, common-mode current on the coax).
- **Prove:** a frame decodes **bit-exact / CRC-OK** on the FTX-1F at high SNR.
- **Falsify (the value):** if it won't decode even at high SNR, a real SSB radio's audio
  processing mangles the waveform (compression/ALC, filter roll-off eating the RRC band,
  codec artifacts) — a concrete problem to fix before any OTA.
- **Gear (have):** both radios, 2× Digirig, dummy load, a short whip. **Nothing to buy.**

**Run sheet:**
1. TX-500 ANT → dummy load; TX-500 ↔ Digirig A ↔ Mac. FTX-1F ANT → short whip ~1–2 ft from
   the load; FTX-1F ↔ Digirig B ↔ Mac. Both radios: same freq, **USB / data mode**, a clear
   licensed frequency (6 m e.g. 50.150 MHz, or 40 m).
2. **Levels first:** TX-500 at 1 W; play a steady tone into Digirig A and **raise the drive
   until the ALC just moves, then back off** (overdrive is the classic SSB-modem killer). No
   clipping. Confirm the FTX-1F hears it; if the AGC pins/distorts, lower power or shrink/move
   the whip.
3. **Run — one command, full CAT control on both radios:**
   ```
   python scripts/bench/run_e2_dummyload.py \
     --tx-device <Digirig-A> --rx-device <Digirig-B> \
     --tx-rig-port <TX-500 serial> --rx-rig-port <FTX-1F serial> \
     --freq 50150000 --mode USB --save rx.wav
   ```
   Sets freq + mode over CAT on **both** the TX-500 and the FTX-1F, keys the TX-500 via CAT,
   plays the frame out Digirig-A, concurrently records Digirig-B, unkeys, decodes, prints
   PASS/FAIL, saves the RX audio. `--dry-run` proves the wiring + decode with no hardware
   (already PASSes). **Rig models — verified against the installed Hamlib 4.7.2:**
   - **TX-500** via Digirig = **Kenwood TS-2000 → `--tx-rig-model 2014`** (Stable).
   - **FTX-1F** = **`--rx-rig-model 1051`** (Beta; 38400 baud, firmware ≥ 1.08).
   - **Fallback** if a radio's CAT PTT is flaky: `--ptt rts --ptt-port <serial>` (Digirig serial
     line — no model needed). CAT still sets freq/mode; only the keying moves to RTS.
   - **SDR RX (the path E2 actually ran — single machine).** A clean SDR receiver isolates the
     TX-500's SSB TX chain (any failure is unambiguously the transmitter). RSPdx-R2 + TX-500 + Digirig
     **all on one Mac** (the Pi's internal VIA USB hub browned out under the Bias-T load and wedged the
     port `err -71` — one machine sidesteps that and the SSH orchestration). Capture + TX + decode local:
     ```
     # capture (brew python3 — has the SoapySDR binding; --bias-t powers the active coil)
     /opt/homebrew/bin/python3 soapy_capture.py --freq 14.075e6 --fs 192000 --secs 20 \
       --gain 20 --antenna "Antenna B" --bias-t --out frame.iq
     # TX (venv): RTS key + 50%-duty frame, drive peak-normalized
     .venv/bin/python run_e2_dummyload.py --tx-only --amp 0.85 --ptt rts \
       --ptt-port /dev/cu.usbserial-0003 --tx-device 1 --loops 3
     # decode (venv)
     .venv/bin/python sdr_capture_decode.py --capture frame.iq --auto-tune
     ```
     **macOS stack:** `brew install soapysdr cmake`; SDRplay API 3.15.1 pkg (Apple-notarized, from the
     WPDM/SharePoint link off sdrplay.com — the old `/software/*.run` URL is dead); build SoapySDRPlay3
     from source; then `install_name_tool -add_rpath /usr/local/lib` on the module (it links
     `@rpath/libsdrplay_api.so.3` with no matching rpath). Run capture under brew python (has the
     binding), decode under `.venv`. **Two gotchas:** SoapySDRPlay3 0.5.2 maps "gain" to IF
     gain-*reduction* (HIGHER `--gain` = LESS sensitive; RFGR already 0 = max RF gain, so RX gain is
     not an SNR lever); open by the enumerated kwargs (serial), not `driver=` alone (else
     `Device::make() no match`).
4. **PASS = bit-exact / CRC-OK** (payload `CQ DE FRACTOR`). Log freq, power, Digirig TX level,
   RX S-level, decoded BER/CRC, estimated CFO/SNR. Qualitative only — the swept breakpoint
   waits for the attenuators (R2).
5. **If it fails** but the Mac loopback (`run_wav_loopback.py`) passes → the SSB chain is the
   culprit: back off ALC, use the **widest** data/SSB filter (the RRC BPSK spans ~300–2700 Hz),
   turn any speech compressor/processor **off**, match USB both ends.

**✅ E2 RESULT (2026-08-23) — PASS (`SSB-chain`, see [`RESULTS.md`](../RESULTS.md)).** A Fractor frame
decoded **bit-exact / CRC-OK** (`CQ DE FRACTOR E2`, +18 dB SNR@4k) through the TX-500's real SSB TX
chain: 2 W into a dummy load at 14.075 MHz USB (3.1 kHz filter), received on an **RSPdx-R2 at 30 cm**,
USB-demodulated and turbo-decoded. The SSB chain (ALC/compander/crystal filter/mic codec/PTT/Digirig)
**does not mangle the waveform** — E2's core question, answered in the good direction.

![The E2 transceiver bench — a Lab599 TX-500 on 14.075 MHz USB (left), a dummy load and Digirig, and an SDRplay RSPdx-R2 SDR receiver, all on one desk](../photos/fractor-rf-bench.jpeg)

*The E2 bench: the TX-500 keyed at 2 W into a dummy load, received 30 cm away on the RSPdx-R2 —
the whole real SSB transmit chain (ALC, compander, crystal filter, mic codec, Digirig, PTT) sitting
between the modem and the SDR. Stage 4 of the [validation journey](../../README.md#the-validation-ladder).*

![Terminal output: the decoded Fractor frame reading CQ DE FRACTOR E2, CFO −61.5 Hz, SNR +18.1 dB, with an "E2 PASS" banner](../photos/fractor-first-rf.jpeg)

*E2 PASS — the first Fractor frame through a real ham transceiver: out the TX-500's SSB transmit chain,
back through USB-demod and the turbo equalizer, decoded **bit-exact** (`CQ DE FRACTOR E2`) at +18 dB SNR@4k.*

- **Everything on one Mac** (TX-500+Digirig+RSPdx): `soapy_capture.py` (brew python + SoapySDRPlay3)
  captures IQ → `sdr_capture_decode.py --auto-tune` (`.venv`) decodes. RTS keying, 50%-duty frame loop.
- **What it took:** the frame is ~8 dB quieter (RMS) than a tone and spread over 2.4 kHz — first tries
  were signal-starved. Fixes that mattered: peak-normalize the drive (`--amp 0.85`), and enough link
  (2 W + coil at 30 cm, not 2.3 m). RSPdx is at max RF gain, so RX gain is not a lever.
- **First key-up was a tone** (`--tx-only --tone`): +35 dB line at +977 Hz, 3 bursts at 50% duty —
  validated the whole TX→RF→SDR path before risking the frame. Good practice, keep it.
- **SNR floor = sim floor (`e2_snr_floor.py`).** Inject AWGN onto the captured frame and onto a
  synthetic one, sweep to threshold: both decode down to **−4 to −5 dB SNR@4k** (12 trials/pt). The
  real SSB chain costs **≈ 0 dB** — transparent to the waveform's noise performance, not just one
  high-SNR decode. (Real reads ~1 dB "better" — method scatter; the cropped-window SNR axis is ±1 dB.)
- **Real weak-signal breakpoint on the sim curve.** Drive-swept BPSK (`--amp` 0.85→0.035) *into the
  real noise* (RSPdx front-end + ambient 14 MHz, not injected AWGN): last decode **−4.7 dB**, first
  fail **−6.1 dB** SNR@4k — same ≈ −5 dB floor as the AWGN sim. So the real analog noise behaves like
  AWGN and the low-drive chain has no hidden nonlinearity. The most real-world of the three floor
  checks (single-trial/level; the SNR@4k is the modem's own estimate on a near-field-limited link,
  real analog noise but not an ionospheric channel).
- **Whole coherent ladder survives the chain (`--constellation`).** BPSK, QPSK, 16-QAM (r1/2) and
  **64-QAM r2/3** all decode **bit-exact** through the SSB chain at ~+13–18 dB SNR@4k (QAM is higher
  PAPR → lower RMS at the same 0.85 peak → ~+13 dB vs BPSK's +18). Every Fractor constellation passes.
- **RX auto-tune bug — found and FIXED.** `coarse_tune_hz` slid a 3 kHz window over a ~2.4 kHz
  signal, so a ~600 Hz *plateau* of positions all held full energy and `argmax` picked a
  noise-dependent point in it (BPSK landed +40, 16-QAM +76 → outside the modem's CFO range → 16-QAM
  failed while the harder 64-QAM passed). Fix: return the **contiguous plateau midpoint** (= the dial),
  ignoring disconnected in-band spurs. On-air verification: **16-QAM auto-tune 10/10** at a rock-steady
  tune −8 Hz (was 0/4 before the fix); QPSK 2/2, 64-QAM 2/2; 95 radio tests pass. (SDRplay aside: the
  RSPdx latches off USB after ~25 rapid capture cycles and needs a replug — an SDRplay quirk, not the
  fix; for long runs keep the device open across captures rather than re-opening each round.)

### E3 — 350 m, 6 m (50 MHz) LOS hop, **two-way ARQ contact** (first real OTA)
**Setup (primary — a real QSO):** home station = **IC-7300** (Hamlib **3073**; USB codec = audio +
CAT over one cable — *no Digirig*) on the outside antenna, running an **autonomous ARQ responder**
that listens on a fixed 6 m simplex freq; mobile station = **TX-500 + MA350J** at the roof (**1 W**)
running the **initiator**. Both key via CAT, 1 W. **The radio link is the coordination — no
clock-sync needed** (the responder just listens; you call when ready); GitHub is the log + control.
- **Prove:** the **contact completes** (CONNECT → CONNECT_ACK → DATA → ACK) — two-way, bit-exact, at
  1 W over 350 m. That's the crisp result: *did the QSO happen?*
- **Falsify:** if the contact won't close at 350 m LOS (where physics gives ~+80 dB margin), the real
  antenna/feedline/noise or the **half-duplex turnaround timing** is the problem.
- **Scope (honest):** LOS at 50 MHz is a **flat** channel — real air, real ambient noise, real
  two-way radio chain, but no ionospheric multipath/Doppler (ground-bounce delay is sub-ns). The
  fading channel comes from E1's injector or the NVIS test (R5).
- **Antenna note:** the home antenna (a 15 m-band / compromised-on-6 m antenna) is **fine for RX** —
  receive is forgiving and 350 m has ~80 dB of margin, so efficiency barely matters. For the IC-7300
  to *transmit* (the responder's replies), high SWR on 6 m will fold back its power; at 1 W into a
  mismatch enough still radiates for 350 m, but watch the SWR / let the tuner do what it can.
- **Gear (have):** IC-7300 + outside antenna (home), TX-500 + MA350J (mobile), a laptop each, battery.

**Run sheet (two-way):**
1. **Home, unattended on the Mac Mini** (dumb — no AI): start the responder —
   `python scripts/bench/e3_field/run_e3_link.py --role responder --audio-device <IC-7300>
   --rig-port <IC-7300 serial> --freq 50150000 --mode USB --issue <N> --repo <you/fractor>`.
   It loops forever: listen → on a CONNECT, run the contact → **post a QSO result comment** → repeat.
2. **Mobile, at the roof** (MacBook — where you + I analyze): 6 m USB, 1 W, level below ALC. Fire a
   contact — `python scripts/bench/e3_field/run_e3_link.py --role initiator --audio-device
   <Digirig> --rig-port <TX-500 serial> --freq 50150000 --message "…" --issue <N>`. It reports
   **completed / retransmits** and posts a comment.
3. **Watch the issue** (the QSO log). Retune / stop via the control block in the issue body.
4. **PASS = contact completed.** Sweep power down over successive contacts for the two-way breakpoint.
   `--dry-run` on either role runs a full initiator↔responder contact in-process (turbo PHY + AWGN) —
   already PASSes. Built on the proven `ArqSession` (bidirectional ARQ was bit-exact on the HackRF).
   **The one thing to tune on-air: the half-duplex turnaround** (`--listen` window vs PTT/TX-RX
   switch latency) — start generous (~4 s) and tighten.

**One-way fallback (scheduled windows, if two-way turnaround is fiddly).** The operator is
at the parking lot; the RX Mac Mini runs unattended at home. Both ends fire on **UTC-aligned
windows** (WSPR-style — no live handshake) and coordinate through a **GitHub tracking issue**: its
*body* holds a control JSON both ends read each window; each end posts a small *result comment*.
`scripts/bench/e3_field/{e3_common,run_e3_tx,run_e3_rx}.py` (dry-run validated; hardware paths
untested — expect to tune capture length / device args on the first run).

Run sheet:
1. **Create the tracking issue** with a control block in the body (edit to control both ends;
   `run:false` stops them):
   ```
   <!--E3CONTROL {"run":true,"period_min":5,"tx_secs":45,"guard_secs":3,"freq_hz":50150000,"mode":"USB","power_note":"1W"} E3CONTROL-->
   ```
2. **At home, before leaving** (unattended on the Mini): start the RX loop —
   `python scripts/bench/e3_field/run_e3_rx.py --issue <N> --repo <you/fractor> --sdr
   --iq-dir ~/e3_iq` (freq/mode come from the control JSON). It captures each window, decodes, saves the raw IQ
   locally, and posts an **RX comment** (decoded?/SNR/CFO). (`--rx-device <Digirig>` for FTX-1F audio instead.)
3. **Drive to the roof** with TX-500 + MA350J + laptop + battery. Set 6 m USB, 1 W, level below
   ALC (as E2). Start the TX loop —
   `python scripts/bench/e3_field/run_e3_tx.py --issue <N> --repo <you/fractor>
   --tx-device <Digirig> --tx-rig-port <serial>`. It joins the *same* UTC schedule.
4. **Monitor from your phone**: the issue thread shows RX comments per window (did it decode? SNR?).
   **Retune / sweep power / stop** by editing the issue body (change `freq_hz`, `power_note`, or
   `run`) — both ends pick it up next window. For the breakpoint, step the radio's TX power down
   over successive windows and watch the RX SNR/decode-rate fall.
5. **PASS = decoded windows at 1 W;** deliverable = a power-swept breakpoint vs real ambient noise.
   Raw IQ for every window is saved on the Mini for offline re-analysis; overlay on the sim/AWGN
   curve. (`--dry-run` on either script proves the schedule + decode + bus logic with no hardware.)

The SDR capture→decode enabler (`radio/sdr_rx.py`, `scripts/sdr_capture_decode.py`) and
the async harness above are built and offline-validated; **I'm the monitoring agent** — invoke me to
pull the issue and analyze the run, but the run loops themselves are dumb scheduled scripts (robust,
unattended, no token cost).

## What to measure & log (from R1/E2 onward — design.md §5.3)

- **SNR@4kHz per frame** — from a known gap or the preamble-vs-guard, so BER/PER plots on the
  same axis as the sim.
- **Raw received audio / IQ (WAV or `.iq`) for every run** — so any run can be re-analysed
  offline with a better RX later.
- Decoded BER/PER, turbo iteration count, estimated CFO / timing drift, and the channel-estimate
  delay profile (which doubles as a real-world channel sounding vs the Watterson profiles).
- TX level, RX level, band, power, antenna, distance, time — the metadata that explains outliers.

## Shopping list & logistics

- **Buy now (~$150, unblocks R1–R3):** a **≥25 W, 30–40 dB power attenuator** + a **0–90 dB step
  attenuator** + coax jumpers, PL-259↔SMA/N adapters, and 50 Ω dummy loads. That covers all the
  *controlled* real-radio tests solo — the bulk of the remaining validation.
- **Start arranging now (long lead):** a **second licensed operator ~50–300 km away** with a
  matching station, for R5. Nothing else gates on it — arrange it in parallel.
- **Antennas:** two low NVIS dipoles for 40/80 m (cheap/DIY) — only needed at R4/R5.
- **No need to buy:** a commercial channel emulator (`channel_sim` + the HackRF injector cover
  R3); a TCXO (software fixes already recovered the value).

## Safety & regulatory

- Both radios are QRP; still, use a **dummy load or heavy attenuation** for R1–R3, and **never**
  transmit the two radios into each other's antenna ports directly.
- Start every experiment at **1 W**, keep RX antennas **small**, and set TX audio **below ALC onset**.
- OTA (R4/R5, E3) under the operator's license, with the appropriate band/mode privileges, a
  data-mode-legal frequency, and periodic callsign **ID**.
