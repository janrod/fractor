# Over-the-air HackRF↔HackRF bit-exact link — full experiment log (2026-08-22)

![Two HackRF + PortaPack Mayhem stations on the bench — the clone (HackRF One, clear/red Mayhem Pro case) that transmitted the first over-the-air Fractor frames](../photos/bench_hackrf_mayhem_pro_clone.jpeg)

*The bench: a HackRF One "clone" under a clear/red PortaPack Mayhem Pro, one of the two
independent radios in the link. The full photo set from this session is in
[`docs/photos/`](../photos/).*

## Result

![The full ARQ handshake over the air, both directions bit-exact — payload "CQ DE FRACTOR — first ARQ handshake over the air 73"](../photos/milestone_full_arq_handshake_ota.jpeg)

**A full bidirectional ARQ handshake ran over the air between two independent HackRFs**,
915 MHz, ~4 m — the complete Fractor stack (LDPC/turbo modem → coarse-CFO acquisition →
ARQ frame format) end to end over real RF:

```
1) CONNECT      clone → Pro     ✅  +26.5 dB
2) CONNECT_ACK  Pro   → clone   ✅  +24.2 dB
3) DATA         clone → Pro     ✅  "CQ DE FRACTOR -- first ARQ handshake over the air 73"  +26.0 dB
4) ACK          Pro   → clone   ✅  +23.6 dB
```

Every frame decoded **bit-exact** and was parsed by its **CRC-16** — i.e. genuinely
*unknown* frames recovered at the receiver, not pre-shared. Independent oscillators (real
CFO, handled by the coarse-CFO stage). Both directions confirmed bit-exact:

| Link | RX device | Result |
|---|---|---|
| Clone HackRF TX → **NESDR** | RTL-SDR (TCXO) | ✅ bit-exact (×10+, reliable) |
| Pro HackRF TX → **NESDR** | RTL-SDR | ✅ bit-exact |
| **Clone HackRF TX → Pro HackRF RX** | HackRF | ✅ **BIT-EXACT, +26.5 dB** |
| **Pro HackRF TX → Clone HackRF RX** | HackRF | ✅ **BIT-EXACT, +23.4 dB** |

![Session screenshot: the full over-the-air matrix, all bit-exact — Clone→NESDR, Pro→NESDR, and Clone→Pro HackRF-to-HackRF at +26.5 dB SNR](../photos/milestone_ota_matrix_bit_exact.jpeg)

This is the first fully-RF (radiated, two independent radios, bidirectional, full ARQ)
validation of Fractor. It complements the sound-card / WAV / two-Pi bench work (bit-exact
through C6) and the sim. Reproduce: `scripts/bench/hackrf_arq_handshake.py` (handshake),
`hackrf_stream_decode.py` (single-frame stream decode).

## The waveform under test

- Coherent single-carrier **BPSK turbo** frame (`modem/otalink.py` `OTALink`): 972 info
  bits, rate-1/2 802.11n LDPC, turbo equalizer, Schmidl-Cox + fine-CFO acquisition.
- Carried on IQ via `radio/hackrf_iq.audio_to_iq` / `iq_to_audio`: modem passband audio
  resampled to the HackRF rate and shifted to an IF.
- **Coarse-CFO pilot:** a 0.3 s CW at **+200 kHz** prepended to the frame IQ. Two
  free-running radios have a carrier offset the frame's own ±75 Hz acquisition can't
  cover, so the receiver measures the pilot's offset (wide FFT), de-rotates, then the
  frame decodes normally. This is the one piece the sound-card bench never needed and is
  the bridge to real, un-synchronised radios.
- IQ sample rate **2 Msps** (HackRF minimum), tune **915.000 MHz** (ISM, license-free;
  NESDR can also receive it, unlike 2.4 GHz).

## Final hardware topology (the one that worked)

| Node | Device | Host | Role |
|---|---|---|---|
| Clone | HackRF One **clone**, Mayhem 2.4.0 | MacBook (`jan.rod@…149`) | TX |
| Pro | **HackRF Pro** (Board ID 5, API 1.13), Mayhem | Mac Mini (`user@…31`) | RX |
| NESDR | Nooelec NESDR SMArt v5 (RTL2838, 0.5 ppm TCXO) | Pi (`bench@bench1.local`) | reference RX, midpoint |

- HackRFs **4 m apart**; NESDR at the **midpoint (2 m from each)**.
- Both HackRFs on **their own internal crystals** (free-running — see finding #2).
- 915 MHz @ ≥4 m cleared the radiated-safety preflight (worst-case RX −23 dBm, 23 dB
  below damage); all transmits amp-off (`-a 0`).

<table>
<tr>
<td><img src="../photos/bench_portapack_black_station.jpeg" alt="The second station — HackRF Pro under a black PortaPack, telescopic antenna up"></td>
<td><img src="../photos/bench_mayhem_pro_receiver_config.jpeg" alt="PortaPack Mayhem Pro receiver signal chain, LNA/mixer/VGA gains set for the link"></td>
</tr>
</table>

*Left: the second node (HackRF Pro, black PortaPack) with its whip up. Right: the Mayhem
receiver signal-chain screen — LNA/mixer/VGA gains as set for the 915 MHz link.*

## The four root-cause findings (the journey)

Getting here took a long debugging chain. Every blocker turned out to be a
**host/tooling/firmware** issue, **not** the modem, the code, or the RF path — the NESDR
decoded the identical transmits bit-exact throughout, which repeatedly isolated the fault
away from the waveform.

### 1. The "HackRF can't RX next to a HackRF TX" wall = the Raspberry Pi's USB

On two Pis, a HackRF receiver stalled to **0 bytes** ("Couldn't transfer any bytes for
one second") the instant the other HackRF transmitted — surviving standalone, dying on
concurrent TX, latching until a power-cycle. Ruled out (all no-change): TX power, small
freq offset, band, a shared clock, firmware 2.0→2.4, distance to 5 m, and removing the RX
antenna (still stalled → conducted, not antenna-path).

![Session screenshot: "IT WORKS — clone RX SURVIVED and the clock is coherent" — the clone RX captured 16 MB during a concurrent Pro TX on a Mac host, and the shared OWON clock brought CFO to −11.5 Hz](../photos/milestone_clone_rx_survived_coherent.jpeg)

*The moment both walls fell at once: on a Mac host the clone RX survived a co-located HackRF
transmit (finding #1), and — at this point — a shared OWON clock made the pair coherent
(CFO −11.5 Hz). The shared clock later turned out to be the wrong lever; see finding #2.*

**Decisive test:** the *same* clone HackRF moved to a **Mac** *survived the concurrent
transmit* (16 MB captured) where it stalled 100% on the Pi. → It was the **Pi's USB
subsystem**, not the HackRF. (Known-issue territory: hackrf #783/#657 — port/host-specific
"couldn't transfer" USB stalls.) **Fix: Mac hosts** (or a HackRF-friendly USB2 path on the Pi).

### 2. A marginal external clock injects LO phase noise that kills coherent BPSK

To get CFO≈0 we fed both HackRFs a shared 10 MHz from an OWON HDS2202S AWG (**2.5 V sine**
— below the spec 3.3 V *square* on CLKIN). Both locked (CFO −11.5 Hz), the clone RX even
survived a concurrent TX (Mac host + coherent), **but frames would not decode** while
**CW tones came through fine.**

<table>
<tr>
<td><img src="../photos/owon_awg_10mhz_sine_shared_clock.jpeg" alt="OWON HDS2202S generating a 10 MHz sine, 2.5 V high / 0 V low — the marginal shared clock"></td>
<td><img src="../photos/owon_scope_shared_clock_bench.jpeg" alt="The OWON handheld scope/AWG on the bench, coax feeding the two HackRFs' CLKIN"></td>
</tr>
</table>

*The culprit, on screen: the OWON putting out a **10 MHz, 2.5 V sine** — below the 3.3 V
square-wave CLKIN spec. It locked both radios but injected enough LO phase noise to smear
the BPSK constellation. A clean free-running crystal beat it.*

**Measured cause:** the received pilot (a pure CW) was **smeared across ~kHz** — pilot
energy within ±50 Hz / ±2 kHz was **0.02–0.08 with the OWON**, vs **0.74 free-running**
(clock off), at the same +30 dB SNR and no clipping. A CW tolerates that phase noise;
**coherent BPSK cannot** (constellation smears). **A marginal external reference is worse
than a clean free-running crystal.** **Fix: free-running crystals** + let coarse-CFO
handle the (clean, constant) offset. (A proper 3.3 V square-wave reference would also work.)

### 3. `hackrf_transfer` blank-first-capture (#1438) — the "control issue in the code"

Even with a healthy Mac-hosted Pro RX radiating-confirmed (Looking Glass on the PortaPack
showed the frames *perfectly* in the spectrum), host-side `hackrf_transfer` captures came
back **all-zeros** (std ~0.03, values only −1/0/1).

![PortaPack Looking Glass spectrum at 915.000 MHz — the transmitted frame's carrier clearly present in the waterfall](../photos/portapack_looking_glass_915mhz.jpeg)

*The check that pinned the bug to software, not RF: the PortaPack's Looking Glass showed the
transmitted frame's carrier sitting cleanly at 915.000 MHz — the RF path was perfect while
the host-side `hackrf_transfer` capture came back all-zeros (the #1438 blank-first-capture bug).* This is the known
`hackrf_transfer` **first-TX/RX-after-connect/reset-is-blank** bug (greatscottgadgets
hackrf **#1438**; sibling **#624** is first-run-*only*). Switching the Pro out of Looking
Glass back into HackRF mode is exactly the "reset" that arms it.

**Fix: warm-up** — discard the first capture, keep the second; or **stream continuously**
(the first buffer is junk, the stream keeps flowing). The single-shot approach was
fighting this bug on every attempt.

### 4. 100 % duty (`-R`) overwhelms the RX *and* stresses the TX → use ~50 % duty

Looping the TX file with `hackrf_transfer -t -R` is **100 % duty**. That (a) risks the TX
chain thermally and (b) drove the Pro RX back into an all-zeros blank. Building a
**50 %-duty file** (`[frame][equal-length silence]`, looped with `-R`) **un-blanked the RX**
(clean frames ~15 dB above the gaps) and rests the PA. The gaps also delineate frames for
the stream decoder.

## The winning recipe (reproduction)

1. **Both HackRFs on Mac hosts**, free-running (no external clock).
2. **915 MHz**, 2 Msps, **amp off**, ≥4 m apart (preflight-cleared).
3. **TX:** 50 %-duty looped frame — `[frame.iq][equal silence]` → `hackrf_transfer -t
   frame_dc.iq -R -x 40 -a 0` (frame = 0.3 s +200 kHz pilot + BPSK-turbo modem frame).
4. **RX:** **discard the first capture** (warm-up for #1438), then a long **continuous**
   capture (`-n 20e6`, ~10 s → several frames). LNA on (`-l 32 -g 24`); the modem is
   otherwise gain-tolerant.
5. **Decode (`t6_stream.py` recipe):** coarse-CFO from the +200 kHz pilot (narrow FFT
   search, CFO≈0) → de-rotate → detect frame-burst onsets from the pilot-band power
   envelope → for each burst, skip the 0.3 s pilot, feed the modem frame through
   `iq_to_audio` → `OTALink.receive` with a small residual-CFO scan.

Winning shot: onset 2.36 s, coarse CFO +626 Hz, residual −80 Hz, **SNR +26.5 dB, BER 0**.
Trimmed capture saved at `captures/hackrf2hackrf_915_win_2026-08-22.iq.gz` (gunzip to use) (int8 IQ @ 2 Msps).

## Honest caveats

- **Half-duplex, orchestrated.** Each handshake leg is a separate TX-loop→RX-stream→decode
  step driven by the host (`hackrf_arq_handshake.py`), not a free-running real-time link.
  Turning this into a live `ArqSession` loop (triggered half-duplex turnaround, adaptive
  rate) is the next engineering step; the PHY + frame + coarse-CFO pieces are all proven.
- The **clone** is a marginal receiver (needs high LNA + the continuous-stream trick;
  #624 first-run-only, flaky USB enumeration). It works with the recipe (both directions
  decoded bit-exact), but a second genuine HackRF would make it robust.
- Per-device RX quirks handled in the recipe: **Pro = #1438** (discard first capture),
  **clone = #624** (use the first/continuous run) — both are `hackrf_transfer` bugs, not
  the modem.
- 915 MHz, symbol-rate-over-IQ, bench distances — not HF, not the ionosphere. But the
  waveform is band-agnostic; this validates the DSP + coarse-CFO over real, independent RF.
- All findings are `hackrf_transfer`/host/clock issues, **not** the modem — proven by the
  NESDR decoding every identical transmit bit-exact.

## Credit

The debugging was steered by the operator's hypotheses, each of which proved correct:
"is it the Pi?" (yes — USB), "marginal clock?" (yes — phase noise), "it's a control issue
in the code — can we stream instead of single captures?" (yes — #1438), "~50 % duty"
(yes — un-blanked the RX and protected the PA), and the Looking-Glass spectrum check that
pinned the fault to software, not RF.

## Live bidirectional link + fragmentation

Beyond the orchestrated handshake, the full `ArqSession` state machine ran **free-running**
over the radio transport (`hackrf_arq_live.py` — the sim's `run_session` ping-pong with the
radio replacing the channel; SNR feedback flows via the frame header):

- **Short message (35 B):** CONNECT · CONNECT_ACK · DATA/ACK · DISCONNECT/ACK — delivered
  bit-exact, **0 retransmits**, 6 frames.
- **Long message (233 B):** the session chunked it into **3 DATA fragments**, stop-and-wait
  ACK per fragment, reassembled bit-exact — **0 retransmits**, 10 frames:
  `CONNECT · CONNECT_ACK · DATA0/ACK0 · DATA1/ACK1 · DATA2/ACK2 · DISCONNECT/ACK`.

<table>
<tr>
<td><img src="../photos/milestone_live_arqsession_loop.jpeg" alt="Session screenshot: live ArqSession loop over the radios — CONNECT/ACK/DATA/DISCONNECT trace, delivered, 0 retransmits"></td>
<td><img src="../photos/milestone_fragmentation_reassembly_ota.jpeg" alt="Session screenshot: fragmentation + reassembly over the air — a 233-byte message chunked into 3 DATA fragments, reassembled bit-exact"></td>
</tr>
</table>

*Left: the live `ArqSession` state machine driving CONNECT · ACK · DATA · DISCONNECT over
the radios, 0 retransmits. Right: a 233-byte message chunked into 3 DATA fragments,
stop-and-wait ACK'd each, reassembled bit-exact at the far end.*

The **complete ARQ layer** (connect, stop-and-wait, fragmentation/reassembly, disconnect,
SNR feedback) is validated over real RF. Link SNR held **+23–27 dB** throughout. PHY is the
fixed BPSK-turbo rung — the frame's `rate_idx` metadata is carried and the SNR loop runs,
but the PHY is not yet *rate-switched* over the radio (see stretch goals).

## Next steps & performance tests on 915 MHz (stretch goal)

With the bidirectional link + fragmentation proven, the natural follow-on is performance
characterization on this exact 915 MHz two-HackRF bench:

1. **Raw PHY FER vs SNR — the real-RF breakpoint.** Inject calibrated software noise
   (`radio.soundcard.inject_snr4k` / `channel_sim`) onto the received IQ before decode,
   sweep SNR@4k, measure FER over N frames/point. The over-the-air analogue of the sim's
   Phase-2 breakpoint curve (the project's go/no-go gate): does the real chain match the
   sim's ~4 dB BPSK threshold?
2. **QAM ladder over RF — the OTA ceiling.** Wire `modem/turbo_qam.py` (QPSK/16-QAM/64-QAM)
   to the radio path; find the highest bit-exact rung at the measured link SNR. OTA analogue
   of the sound-card ceiling (16-QAM r3/4 ≈ 3164 bps, phase-noise-limited on $3 codecs).
   At +26 dB with clean crystals, QPSK/16-QAM should close — and this is where the two
   HackRFs' own phase noise sets the real ceiling.
3. **Link budget: SNR vs distance & TX power.** Sweep distance (2/4/8 m) × TX-VGA; map
   received SNR + decode margin. (Currently +23–27 dB at 4 m, amp off.)
4. **On-air throughput & efficiency.** Info bits / airtime at each rung, and end-to-end
   message time — *separating* PHY airtime from the orchestration overhead (warm-up + scp +
   decode ≈ 15 s/leg), which is a bench artifact of the single-shot `hackrf_transfer` path,
   not the protocol.
5. **CFO drift over a long session.** Log the per-frame coarse-CFO across a multi-minute
   run (two free-running crystals); confirm the estimator tracks the drift with no
   cumulative failure.
6. **Reliability run.** Retransmit-free FER over 50–100 frames each direction — the raw
   over-the-air frame-error rate at this link SNR.
7. **End-to-end rate adaptation.** With the QAM ladder wired, drive `RateController` from
   the measured OTA SNR and watch it climb/fall as power/distance change — the adaptive
   link the sim validated, now over RF.

**Prerequisite for meaningful throughput/latency numbers:** replace the per-leg
warm-up+capture+scp transport with a **continuous streaming interface** (SoapySDR /
persistent `hackrf` stream), which removes the ~15 s/leg #1438-warm-up artifact. That
streaming transport is itself the highest-value next engineering step.

## Perf-test findings — what's measurable on this bench (attempted 2026-08-22)

Ran perf-#1 (coherent breakpoint) and scoped perf-#2 (floor breakpoint). Both hit real
walls that are themselves informative:

**#1 — coherent OTALink is acquisition-/impairment-limited over real RF, not AWGN-limited.**
Capture one clean frame (decoder SNR@4k +26 dB, BER 0), then inject calibrated AWGN and
re-decode. Result: **1 % added RMS noise → ~33 % FER while the decoder still reads +25 dB**;
FER climbs with the est-SNR barely moving (still +20 dB at 20 % noise). A turbo-BPSK at
+25 dB should be flawless — so the failures are **not** AWGN. They're the fine-CFO/timing
**acquisition** on the RF chain's residual phase noise + coarse-CFO residual: it decodes
clean but has near-zero margin, and any perturbation tips it to a garbage decode. So a clean
AWGN waterfall is **not** measurable with the coherent mode over these radios — the RF
impairments dominate the margin (matches the design note that coherent-over-real-audio is
"shallower than the idealized sim"). The link still works for the ARQ (handshake + live loop
decoded at +23–27 dB, 0 retransmits) — it just has no *spare* AWGN margin to sweep.

**#2 — the deep-SNR floor mode is infeasible over the HackRF (frame length).** The floor
rungs are low-bps by design, so at the HackRF's 2 Msps minimum the IQ is enormous:

| rung | frame | IQ @ 2 Msps |
|---|---|---|
| 6.0 bps (fastest) | 162 s | 647 MB |
| 3.0 bps | 324 s | 1.3 GB |
| 0.19 bps (deepest) | 5179 s | 20.7 GB |

Can't practically transmit these over a 2 Msps SDR. **The deep-floor FER-vs-SNR breakpoint
therefore stays a sim result** (already the project's Phase-2 gate); it is not reproducible
on this radiated bench.

**Net:** a clean OTA FER-vs-SNR breakpoint is not achievable on this HackRF bench — coherent
is acquisition-limited, floor is too long to transmit. The OTA's value is the *end-to-end
operational* proof (bit-exact, full ARQ, both directions), which is done. Paths that would
yield a real OTA breakpoint number:
- **Genie-acquisition decode threshold** (feasible, coherent): acquire once on the clean
  frame, reuse its timing/CFO, inject noise only into the decode → isolates the turbo
  decoder's AWGN threshold over the real-RF signal and quantifies the phase-noise gap vs the
  sim's ~4 dB. Needs a small OTALink refactor to split acquire from decode.
- **A lower-rate streaming SDR** (or decimated IQ) to fit the floor frames — the only way to
  fly the deep floor over the air.
- **Actual HF radios** — the real channel, where the deep floor matters.

### Genie-acquisition decode threshold — DONE (2026-08-23)

Split `OTALink.acquire` from `demodulate`: acquire once on a clean OTA frame → the
matched-filtered symbols `y` (real-RF impairments baked in), then inject AWGN **only on `y`**
and turbo-decode (perfect/genie acquisition). Same noise swept on ideal TX symbols for
reference (`hackrf_genie_decode_threshold.py`):

```
Es/N0 (dB):        8    6    5    4    3    2    1    0   -1     error-free floor
IDEAL (sim):      .00  .00  .00  .00  .00  .00  .00  .28  1.0        1 dB
REAL-RF (genie):  .00  .00  .00  .00  .00  .00  .80  1.0  1.0        2 dB
```

**Result: with perfect acquisition, the turbo decoder over the real-RF symbols is only
+1 dB worse than ideal** (Es/N0 floor 2 dB vs 1 dB). The HackRF phase noise + quantization
cost ~1 dB in the *decode* — the decoder is fundamentally sound over real RF.

**This resolves the perf-#1 mystery.** The gap between "decodes clean at +26 dB but with ~0
AWGN margin" (full `receive`) and "decode threshold Es/N0 = 2 dB" (genie) is **entirely the
acquisition**, not the decode: the fine-CFO/timing acquisition on the RF phase noise +
coarse-CFO residual is the fragile part. **The lever for a robust coherent OTA link is better
acquisition (coarse-CFO / timing / preamble length), not the decoder.**

### Hardening the acquisition — the residual-CFO wall, root-caused and fixed (2026-08-23)

Following the genie result ("the limiter is acquisition, not the decode"), a stage-by-stage
diagnosis on the real clone-TX capture (`/tmp/rx.iq`, TX skirt 0.52) pinned *which* part of
acquisition fails. All numbers are a calibrated `inject_snr4k` sweep on the recovered clean
frame (full `ota.receive`, N=40), against a **pristine synthetic control** that decodes
error-free down to **−1 dB SNR@4k** (exactly the rate-1/2 turbo threshold — so the harness is
sound and the RF frame's marginality is real impairment, not a measurement artifact).

1. **It is not coarse timing or coarse CFO.** Under added noise the coarse frame-start and
   coarse CFO are *bit-identical* between passing and failing trials (std 0.00) and match the
   genie — so those stages are rock-solid. The failures are downstream, in-frame.
2. **The dominant culprit is a residual CFO beyond the fine-CFO grid.** The frame's carrier
   phase, data-modulation removed, drifts across the 3344-symbol frame; a |h|-weighted
   periodogram of the 1400 pilot phases finds a **~+5.3 Hz residual**. The fine-CFO refine
   searched only **±0.6 Hz** (`fine_cfo_range_hz`, sized for an in-band Schmidl-Cox coarse
   that pins CFO to <0.5 Hz) — it saturates and never removes the several-Hz residual, which
   then accumulates phase across the frame and starves the coherent decode. Cause of the
   residual: this bench takes coarse CFO from an **out-of-band +200 kHz pilot** while the data
   sits at +4 kHz IF; under a sample-clock offset that over-corrects the data band by
   `(200k−4k)·ppm` (~250 ppm → ~50 Hz swing, ~5 Hz after Schmidl-Cox). The *real* modem hits
   the same wall more mildly whenever Schmidl-Cox's coarse estimate on a noisy preamble leaves
   >0.6 Hz.
3. **Fix: a two-stage fine-CFO** (`modem/otalink.py`, `_refine_cfo`). A cheap wide coarse
   pre-stage (`fine_cfo_coarse_range_hz=12`, 0.1 Hz grid) brings the residual inside the fine
   span, then the unchanged ±0.6 Hz stage resolves it to <0.1 Hz. At **zero** residual the
   coarse stage returns exactly 0.0, so the fine stage — and every validated symbol-rate
   result — is bit-identical (402 tests pass; new regression `test_fine_cfo_two_stage_captures_several_hz_residual`).

   Full-`receive` FER on the real RF frame, old default vs shipped two-stage:

   ```
   SNR@4k (dB):     30    24    18      locked CFO
   old ±0.6 Hz:    0.30  0.30  0.85     +75.10 Hz
   two-stage:      0.03  0.07  0.45     +80.42 Hz   (captures the +5.3 Hz)
   ```

   A **10× cut in FER at +30 dB** and the high-SNR breakpoint moves +30 → +24 dB.

4. **What remains is genuine LO phase-noise wander, not an engineering gap.** Even with the
   residual CFO removed, this marginal skirt-0.52 capture still fails below ~+18 dB: the
   carrier phase has ±20 rad of *non-linear* wander across the frame (free-running-crystal
   phase noise). Pilot-aided phase *pre*-correction does **not** help — a per-pilot phase
   estimate is itself noisy and fights the turbo's own pilot-cluster/DD estimator (measured:
   makes it worse). (An apparent "genie" fix that rotated every symbol onto its true value was
   a **data leak**, not a real ceiling — discarded.) So the coherent OTA floor on a phase-noisy
   crystal is set by the transmitter's phase noise; the levers are a cleaner reference (a
   proper 3.3 V square external clock) or the non-coherent floor mode, which needs no phase
   reference. The residual-CFO fix is the honest, shippable win from this round.

## Gallery — more from the session

<table>
<tr>
<td><img src="../photos/bench_mayhem_pro_upright_antenna.jpeg" alt="PortaPack Mayhem station standing upright with its telescopic whip extended"></td>
<td><img src="../photos/bench_portapack_tuned_2450mhz.jpeg" alt="Black PortaPack receiver tuned, 8 dB LNA / 20 dB VGA, signal-chain screen"></td>
</tr>
<tr>
<td><img src="../photos/field_portapack_window_range_test.jpeg" alt="A PortaPack station at a window during an informal range test, second unit visible outside through the glass"></td>
<td><img src="../photos/bench_hackrf_desk_harmony_peace_calm.jpeg" alt="A HackRF on the working desk mid-session, next to a hand-written 'harmony / peace / calm' note"></td>
</tr>
</table>

*Clockwise from top-left: a Mayhem station with its whip up; the receiver signal-chain screen
with gains dialled in; an informal window range test (the second radio visible through the
glass); and the bench desk mid-session — the note kept the debugging honest. The end-of-session
summary that closed the day:*

![Session screenshot: "Where things stand" — HackRF↔HackRF over the air bit-exact both ways, full experiment log recorded, everything pushed to main. "Sleep well — great session. 73"](../photos/milestone_session_summary_pushed.jpeg)
