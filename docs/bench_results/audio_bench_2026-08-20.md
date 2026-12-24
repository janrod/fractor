# Two-Digirig audio-path bring-up — bench results (2026-08-20)

First hardware rung for Fractor: the real DAC→cable→ADC audio path between two
Digirig USB sound cards cross-wired on one Mac, characterized in escalating,
safety-first stages **before** any modem frame. This is the step between the
software/WAV loopback and real RF. Run locally on the operator's Mac (the cloud
session that built the tooling has no audio hardware).

## Setup

- **Host:** macOS (Apple Silicon), Python 3.13 venv, PortAudio 19.7 (`brew`),
  sounddevice 0.5.6, numpy 2.5.2, scipy 1.18.
- **Cards:** two Digirigs, each enumerating as `USB Audio Device` (CM108-class),
  at indices 1 & 2, both `48 kHz / 1-in / 2-out`.
- **Wiring:** TRRS crossover — `A.Tip(OUT) → B.Ring1(IN)`, `B.Tip(OUT) → A.Ring1(IN)`,
  sleeves common, PTT (Ring2) n/c. Verified correct (not a splitter): tone crosses
  OUT→IN both legs.
- **Levels:** no hardware trimmer opened (new Digirigs, not disassembled). Levels set
  entirely in software (Audio MIDI Setup): **output 0 dB, input +18 dB** on both cards.
  AFOUT is on the **left** channel (mono playback → ch 0 reaches the jack; right-only
  does not).
- **Sim baseline before touching hardware:** `pytest radio/` 33/33 green;
  `run_audio_bench.py --dry-run` all 7 stages PASS.

## Staged audio bench — results

Command (final, hardened transport):
`python scripts/run_audio_bench.py --dev-a 1 --dev-b 2 --first-amp 0.2 --wav-dir <dir>`

| # | Stage | Result | Measured |
|---|-------|--------|----------|
| 1 | Input noise floor (zero output) | ✅ PASS | card A −43.0, card B −47.5 dBFS RMS (both < −40) |
| 2 | First light (1500 Hz A→B) | ✅ PASS | peak 1500 Hz, clean |
| 3 | Level ramp (auto-stop on clip) | ✅ PASS | operating drive amp 0.5 (−6 dBFS), no clipping |
| 4 | Both crossover legs | ✅ PASS | A→B −23.4, B→A −21.0 dBFS; symmetric within 2.4 dB |
| 5 | Frequency response (400–2800 Hz) | ⚠️ CAUTION | **14 dB high-pass tilt** across the band |
| 6 | Sample-clock offset | ✅ PASS | **−2.2 ppm** (tracker limit ±1500) |
| 7 | Path integrity (PN burst) | ✅ PASS | **corr 0.646**, stable 44.8 ms latency |

Six PASS, one CAUTION. The path is **linear, symmetric, low-ppm, and intact.**

### Reading the numbers (diagnosis, not just report)

- **Noise floor.** At input +18 dB both cards sit under −40 dBFS. A low-level ~1 kHz +
  2/4 kHz interferer is present on both inputs — **USB Start-of-Frame noise** (1 ms
  frames = 1 kHz + harmonics) coupling into the bus-powered codec. It's ~−41 dBFS,
  buried under any real signal; it only matters when the intended signal is absent.
- **Clock offset −2.2 ppm.** The two independent USB card clocks are ~700× inside the
  modem timing tracker's ±1500 ppm — excellent, essentially locked.
- **Integrity 0.646** at a single clean 44.8 ms lag — the PN crosses intact; the 44.8 ms
  is USB/buffer latency (absorbed by the modem's timing acquisition).
- **Frequency response — the one caveat.** The path is a strong **high-pass**: rising
  monotonically from −13.8 dB @ 300 Hz to +5 dB @ 2800 Hz (and still rising to 3400).
  This is the signature of **Digirig-to-Digirig AC coupling** — two series coupling
  caps back-to-back with no radio between them to set impedances, forming a high-pass
  corner up in the voice band. **Not a blocker:** the coherent turbo equalizer absorbs
  passband tilt as routine ISI, and the FSK floor mode can place tones in the flatter
  upper half. Worth knowing: 300–500 Hz is genuinely weak on this cable.

Raw captures for stage 5–7 are committed under [wav/](wav/) (raw, **un-normalized**
16-bit PCM at the 8 kHz analysis rate, so absolute dBFS is preserved).

## Modem self-test

`python scripts/run_digirig_selftest.py --dev-a 1 --dev-b 2 --snr4k -12`
(floor rung 1.5 bps, modem fs 4000, channel noise injected in software to −12 dB SNR@4k)

Run at rung **6.0 bps** (the default 1.5 bps rung is a 972-bit message = **650 s per
frame**, ~22 min for the test — impractical; 6.0 bps is ~160 s/frame).

```
[PASS] 1. tone A->B   peak 1004 Hz, -36.4 dBFS, tone/rest +31.8 dB
[PASS] 2. tone B->A   peak 1004 Hz, -38.5 dBFS, tone/rest +31.1 dB
[FAIL] 3. modem A->B  decoded=False, BER=0.520, CFO +49.7 Hz @ SNR@4k -12
[FAIL] 4. modem B->A  decoded=False, BER=0.529, CFO -1.4 Hz @ SNR@4k -12
```

**Both tone legs PASS; both modem frames fail to decode (BER ~0.5).** Per the handoff's
own rule — *modem fails but tone passes ⇒ level/SNR, not wiring* — the cable is fine.
Three measured factors gang up on the floor mode at −12 dB over this path:

1. **Low tone level (−36/−38 dBFS).** The self-test probes at **1000 Hz**, deep in the
   *weak* end of the 14 dB high-pass tilt — the modem's low tones are ~13 dB down before
   any noise is injected.
2. **FSK band ∩ USB 1 kHz interferer.** At fs=4000 the floor tones sit around 1 kHz —
   exactly where the USB SoF noise (1/2/4 kHz) lives — corrupting specific tone bins.
3. **A→B mis-locked acquisition (+49.7 Hz CFO)**; B→A synced fine (−1.4 Hz) yet still
   didn't decode → the **true per-tone SNR over this path is well below the nominal −12
   dB**, so even with good sync the decoder starves.

Not a wiring or code fault. The self-test at the 1.5 bps rung also soaked the `TwoCardLink`
transport for 8+ minutes of continuous play with **zero stall** — the stall fix holds.

### RESOLVED — dropped samples in TwoCardLink; the modem decodes BIT-EXACT over the real cable

Initially both PHY families read BER ~0.5 over the real Digirig-to-Digirig path at every SNR
(including clean), and several first-pass diagnoses (the 1 kHz USB interferer, level, the 14 dB
tilt, clocks, nonlinearity, then a "structural acquisition failure") were all wrong — each ruled
out by the clean TX audio decoding BER 0 in software under the same manipulation. The actual cause:
instrumenting `OTALink.receive` against the captured frame showed the **preamble correlates 0.92**
(frame-start correct) but the **pilots later in the frame are noise** (phase scatter 25 rad, not a
CFO) — the fingerprint of a **mid-stream sample slip**. Source: **`TwoCardLink`'s blocking Python
read loop silently overran the input ring buffer under load and dropped samples** (the `overflowed`
flag was ignored). A continuous tone survives a slip (so the level bench passed); a modem frame
does not (BER → 0.5).

**Fix:** `TwoCardLink` rewritten to **persistent callback streams** — PortAudio copies every
block in its own high-priority thread, so no samples are lost (drop-free), while the streams stay
open (stall-free). Result over the real two-Digirig cable, **both legs, bit-exact**:

```
BPSK turbo (coherent)  A->B & B->A: BER 0 (BIT-EXACT), 3/3 runs each, 0 overflows, to 0 dB SNR@4k
Floor FSK (non-coherent) 6 bps A->B: BER 0 clean AND at -6/-12/-15 dB SNR@4k, 0 overflows
```

So **both PHY families close over two real, independently-clocked sound cards** — the coherent
turbo path both directions to its 0 dB floor, and the non-coherent deep-SNR floor mode to
−15 dB SNR@4k. The sim-vs-real gap was a capture bug, not a DSP gap. Real modem-exchange
audio is committed under [wav/10_modem_exchange/](wav/10_modem_exchange/) (`tx_bpsk.wav` +
`rx_bpsk_A2B.wav`, the latter decodes bit-exact).

**Hardware caveat — one output at a time (USB power).** Only **one card's output drives at a
time**; which one flips on re-enumeration (A→B alive / B→A dead, then the reverse after an audio
reset). Two bus-powered CM108 codecs brown out the shared USB power, so both outputs can't drive
at once — hence each *leg* is proven bit-exact but not *simultaneously*. This is also the source
of the output-codec stalls throughout the bring-up. **Fix: a powered USB hub** (or a USB isolator
with its own supply) so each card has adequate current — needed for a real full-duplex both-legs
link, and it will also cut the in-band USB interferers.

## Compression — validated (mode-agnostic, software)

`arq.compression` works perfectly regardless of the PHY (it acts on payload bytes). Measured
on realistic payloads, byte-exact round-trip:

| Payload | Raw | Compressed | Ratio |
|---|---|---|---|
| Short ham message | 69 B | 55 B | 1.25× |
| Winlink-style email | 498 B | 141 B | **3.53×** |
| Highly repetitive | 780 B | 26 B | 30× (self-cap) |

So the effective-throughput multiplier is real; it just has no *coherent* high-rate carrier to
ride on this cable yet.

## QAM ceiling on the audio chain — BUILT, and bit-exact on hardware

_(An earlier draft of this doc said the QAM ceiling had no audio chain and would need a real
build. That was wrong — see below.)_ It turned out `OTALink` **duck-types** its turbo link and
`PassbandModem.to_audio` already upconverts *complex* baseband, so a `QAMTurboLink` drops
straight into the passband/acquisition chain — the only code change was making `OTALink`'s
pilot-timing complex-safe (`np.real` vs a float cast). QPSK/16-QAM close **bit-exact in sim** and
then **over the real two-Pi link, both legs**:

| Constellation / rate | k (info bits) | over-the-air info bps | result |
|---|---|---|---|
| BPSK r1/2 | 972 | 803 | bit-exact |
| QPSK r1/2 | 972 | 1363 | bit-exact |
| 16-QAM r1/2 | 972 | 2109 | bit-exact |
| 16-QAM r3/4 (QC-LDPC) | 1458 | **3164** | bit-exact |
| 64-QAM r1/2 | 972 | 2604 | bit-exact |
| 64-QAM r2/3 | 1296 | 3471 | BER 0.11–0.14 ✗ |
| 64-QAM r3/4 | 1458 | 3905 | BER 0.18–0.20 ✗ |

Error-free both directions up to **16-QAM r3/4 (3164 bps, ~4× BPSK) / 64-QAM r1/2 (2604 bps)**
at +37 dB SNR (`scripts/run_two_pi_qam.py`). Rates are single-frame over-the-air (include the
per-frame acquisition preamble); a streaming link amortizes that toward the ladder's genie
figures.

**The dense 64-QAM rungs (r2/3, r3/4) fail — a hardware EVM limit, not a modem limit.** 64-QAM
r1/2 uses the *same* capture path and gap-SNR (+36 dB) and decodes bit-exact, so it's not a slip
or acquisition fault; the higher rungs pack the 64 constellation points tighter and strip coding
protection, and the **cheap GeneralPlus USB cards' phase noise / EVM** exceeds what they need
(the gap-SNR estimate doesn't see phase noise; a 64-point constellation does — the sim closes
64-QAM r3/4 at +15.8 dB AWGN). Practical bit-exact ceiling on these $3 cards: **16-QAM r3/4**.
Cleaner hardware (real radios, better codecs) is expected to open the top 64-QAM rungs — the
modem itself is validated for them in sim.

**Can we tune past it? Diagnosis + levers (a clean phase-noise characterization).** A drive-level
sweep (peak 0.9→0.25) and extra turbo iterations moved 64-QAM r2/3 **not at all** (BER 0.11–0.19)
→ it is neither nonlinearity- nor convergence-limited. **Denser pilots fixed it** → the limit is
**phase noise**, and the effective knob is **long pilot clusters** (`pilot_len=24`, a less-noisy
per-pilot phase estimate; short clusters at any spacing failed). With dense long-cluster pilots
both 64-QAM rungs go bit-exact both legs — but the ~50 % pilot overhead costs exactly the
constellation gain:

| Config (dense pilots) | both-legs bit-exact | bps |
|---|---|---|
| 64-QAM r2/3 (pl24/db24) | ✅ | 2681 |
| 64-QAM r3/4 (pl24/db24) | ✅ | 3017 |
| **16-QAM r3/4 (champion)** | ✅ | **3164** |

So on these cards **tuning buys robustness, not throughput** — tuned 64-QAM r3/4 (3017) lands just
under 16-QAM r3/4 (3164), which stays the ceiling. The binding constraint is the codec's phase
noise (gap-SNR reads +36 dB but doesn't see phase jitter); *more* throughput needs a
lower-phase-noise codec / real-radio audio chain, which would open the default-pilot 64-QAM r3/4
(3905 bps) directly. Pilot density is the robustness lever to remember for noisy real links.

## Operational finding: USB codec output stall (and the fix)

During the first full bench run, **card A's output went dead mid-run** — after ~20
rapid tones plus one 5 s tone. Root cause: the original `cross_play_record` opened and
closed a fresh PortAudio input+output stream pair **per burst**; bus-powered USB codecs
(CM108) stall their output PLL under that churn (and under a single long playback). The
input and the other card stayed perfectly healthy — a **soft driver stall, not
hardware damage** (confirmed: headphones straight into the jack played fine, and the
signals involved were line-level-or-below into a correct crossover, which has no damage
mechanism).

**Recovery:** playing system audio through the device (or `sudo killall coreaudiod`)
clears the stall; a warm re-plug into the same port often does not.

**Durable fix (committed):** `radio.hardware.TwoCardLink` — a persistent full-duplex
transport that opens each card's in+out stream **once** and reuses them for every burst,
with a stale-input drain per capture. The full bench + modem self-test now run without
stalling a card. `run_audio_bench.py` and `run_digirig_selftest.py` both use it.

## Tooling changes made this session (branch `claude/work-session-zd503p`)

- `radio/hardware.py`: **`TwoCardLink`** persistent-stream transport; `settle_s`
  mitigation on `cross_play_record`.
- `scripts/run_audio_bench.py`: `--wav-dir` raw capture (+ manifest), `--first-amp`
  (raise the first-light probe on a heavily padded Digirig-to-Digirig path), wired to
  `TwoCardLink`.
- `scripts/run_digirig_selftest.py`: wired to `TwoCardLink`.

## Where Fractor stands vs the field

Moved out of this bench log — see `../comparison.md` for the landscape table and `../RESULTS.md`
for the claims register (numbers + evidence class).

## Cross-machine full-duplex attempt (two computers) — not achieved, use the Pis

Tried both legs simultaneously with one Digirig on this Mac and one on a networked Mac Mini over
SSH; it did not close. Two **separately mains-earthed desktops are a poor audio bench** — a
cross-machine ground loop put ~50–65 Hz hum at −6 dBFS on the cable (clipping the input), a USB
isolator didn't break it (shared mains ground; needs a 1:1 audio isolation transformer), and macOS
TCC/level churn compounded it. **Use two Raspberry Pis instead** (the Phase-3 target,
`run_two_pi_test.py`): no per-app mic gate over SSH, common-groundable low-voltage supplies, stable
headless ALSA, one Digirig each — done below.

## Two-Raspberry-Pi two-station link — BIT-EXACT (and a hardware post-mortem)

Moved the two-station bench to **two Raspberry Pi 4s** (`bench1`/`bench2`, Debian 13,
one Digirig each) — the Phase-3 target and the fix for every macOS/analog issue above.
Setup: `scripts/pi_bench_node.py` deployed to each Pi (only `numpy`+`sounddevice`; the
DSP/decode stays on the orchestrating Mac, driving both nodes over SSH — the analogue of
`run_two_pi_test.py`), CM108 **Auto Gain Control disabled** (critical — AGC fights a
modem signal), drop-free **callback** capture on both play and record.

**Result — the modem decodes BIT-EXACT across two independent computers:**

```
BPSK turbo bench1 -> bench2: BER 0 (BIT-EXACT), 3/3 runs, xrun 0, RMS -28 dBFS,
                             CFO ~0, SNR@4k +13..+15 dB
```

Clean idle floors (**no ground-loop hum** — the floating Pi supplies removed the
mains-earth loop that beat two Macs), stable ALSA enumeration, zero xruns. This is the
first bit-exact modem decode across **two separate machines with independent clocks and
power** — a genuine two-station link on the deployment platform.

**Hardware outcome — one Digirig port was damaged during the session.** The reverse leg
(`bench2 -> bench1`) never closed and survived reboots; **swapping the two Digirigs
flipped the dead direction**, which localizes the fault to **one card's port** (that
card's output or the other's input — the swap can't separate the pair), *not* the cable,
Pi, or software.

**Replacement with cheap USB cards — BOTH legs bit-exact (full-duplex-capable).** Swapped
both Digirigs for cheap **GeneralPlus** USB dongles (also enumerate as `USB Audio Device`,
so `pi_bench_node.py` auto-detect is unchanged). They're noisier (idle RMS ~−17 dBFS, HF
hash ~3.3–3.7 kHz — but *out of band*, rejected by the passband demod) and have very hot
gain (a 0.5-amp tone clipped at Mic 100%/Speaker 100%, +1.7 dBFS peak 1.006 — trimmed to
**Mic 32% / Speaker 100%, AGC off**, persisted via `alsactl store`). At that operating
point the modem decodes **bit-exact in BOTH directions**:

```
bench1 -> bench2: BER 0, xrun 0, peak 0.49, RMS -19.4 dBFS, SNR@4k +38.5 dB
bench2 -> bench1: BER 0, xrun 0, peak 0.49, RMS -19.5 dBFS, SNR@4k +38.8 dB
```

So the two-station link is now proven **both legs, bit-exact, with ~6 dB clip headroom** —
ready for the ARQ two-station handshake. (The one damaged Digirig port is moot; the cheap
expendable cards are the right bench tool.)

**Full ARQ handshake over the link — the whole stack, end to end.** Ran a real
`arq.session.ArqSession` handshake between the two Pis (`scripts/run_two_pi_handshake.py`:
both state machines on the Mac, each protocol frame carried by BPSK-turbo `OTALink` over
the Pi audio path, turn by turn — the hardware analogue of `run_two_station_sim.py`):

```
CONNECT -> CONNECT_ACK -> DATA -> ACK -> DISCONNECT -> ACK   (both sessions DONE)
message DELIVERED bit-exact, 79 B, 6 frames, 0 retransmits, ~+38 dB SNR@4k every frame
```

Connect handshake, data, stop-and-wait ACK, and disconnect teardown all completed over the
real audio link between two independent computers, message delivered **bit-exact with zero
retransmits**. That's the entire chain exercised on hardware: LDPC/turbo modem → passband
audio → two real independently-clocked sound cards → ARQ protocol state machine → a
delivered message. The sim-to-hardware bridge is closed for the coherent path end to end.

**Real-message traffic — fragmentation + compression, all bit-exact**
(`scripts/run_two_pi_messages.py`): five varied messages over the link, each a full
handshake:

| Message | bytes | comp | DATA frames | retx | goodput | result |
|---|---|---|---|---|---|---|
| CQ call | 33 | 1.7× | 1 | 0 | 29 bps | BIT-EXACT |
| QSO report | 96 | 1.2× | 1 | 0 | 85 bps | BIT-EXACT |
| Winlink email | 237 | 1.4× | **2** | 0 | 157 bps | BIT-EXACT |
| NTS radiogram | 143 | 1.3× | 1 | 0 | 126 bps | BIT-EXACT |
| binary blob | 160 | 1.0× | **2** | 0 | 106 bps | BIT-EXACT |

5/5 delivered **bit-exact, 0 retransmits**. The email and binary blob each **fragmented
into 2 DATA frames** (seq'd + reassembled); text compressed 1.2–1.7× (flag rides the DATA
frames), the binary blob correctly got 1.0× (compression skipped) and still delivered.
Goodput (29–157 bps over the 803 bps BPSK rung) is handshake-overhead-dominated for
one-shot messages — 5 of every 6–8 frames are control — so a persistent multi-message
session and the QAM rungs are where the throughput lives; the point here is **reliable,
fragmented, compressed real traffic over the real link.**

**Post-mortem / lesson (why it likely happened):** the clean cross-wired line-level tones
and frames are not a damage path. The insult was the earlier **two-Mac phase**: a ground
loop between **two mains-earthed machines** (input clipping + a ground-potential
difference across the audio cable) combined with **repeated hot-plugging** of the Digirigs
(ports, a USB isolator, swaps) — hot-swapping USB audio whose jack is tied to another
grounded machine can put a transient across the I/O stage, and a ground loop pushes
current through the cable shield. **Discipline going forward** (which the Pi setup
embodies): floating/common-grounded low-voltage supplies, AGC off, **no hot-plugging while
a stream is open or across un-commoned grounds**, and stop-on-abnormal (clipping,
all-zeros, a stall) — never drive or hot-swap into a stressed state. The two-Mac
improvisation should have been this from the start.

## Next steps

The coherent modem now closes over the real cable (both legs, bit-exact). Remaining:

1. **Move the two-station bench to two Raspberry Pis** (the Phase-3 target; `run_two_pi_test.py`):
   Linux/ALSA has no mic-permission gate, common-groundable low-voltage supplies kill the loop,
   stable headless enumeration, one Digirig per Pi (no brownout). This is the clean path to a real
   full-duplex both-legs link and the ARQ two-station handshake. **Or**, staying on one Mac, a
   **powered USB hub** (common ground, both cards powered) for both-legs.
2. **QAM ceiling on-cable:** build the QAM passband chain (generalize `PassbandModem` to a
   `Constellation`, route `QAMTurboLink` through up/down-convert + acquisition) — a real feature,
   to get 16/64-QAM over hardware.
3. **ARQ two-station handshake over the link** (`run_soundcard_loopback.py`), now that a frame
   decodes — then `docs/reference/live_operation.md` §3 (dummy-load → RF).
