# Open HF ARQ Protocol — Background Research & Initial Design

## 1. PACTOR: what's actually inside it

### PACTOR-I (1991)
- FSK, 200 baud, two tones, 500 Hz channel.
- Chosen specifically because 1991-era 8-bit MCUs had no DSP — FSK needs almost no processing.
- Memory ARQ + basic FEC. Ceiling ~100 bit/s effective.
- Fully open in practice (it's simple enough that everyone's cloned it); not the IP-protected part.

### PACTOR-II (1990s, still closed)
- Two-tone DPSK. Adapts modulation to channel quality automatically:
  DBPSK (200 bit/s raw) → DQPSK → 8-DPSK → 16-DPSK (700 bit/s raw, best case).
- Rate-1/2 convolutional coding on the robust end, up to rate-7/8 punctured on the fast end.
- ~7 dB better (S+N)/N tolerance than PACTOR-I from the coding gain alone.
- Link setup still negotiates in PACTOR-I FSK for backward compatibility, then hands over.
- Pseudo-Markov Compression (PMC) — adaptive Huffman-family text compression, real-time.
- **This is the layer that matters and the layer that's closed.** Frame structure and cycle timing (1.25 s ARQ cycle) are documented in SCS's own PDFs; the actual convolutional code polynomials, the DPSK constellation/training details, and PMC's probability tables are not published anywhere public.

### PACTOR-III (2000s)
- Same DPSK/coding lineage as II, but multicarrier: up to 18 tones on a 120 Hz grid, 100 baud each, DBPSK/DQPSK.
- Still uses punctured convolutional coding from PACTOR-II, not a new FEC scheme.
- Crest factor reduction (PAPR management) on the multicarrier waveform — a genuinely nontrivial bit of DSP, also undocumented.
- ~2722 bit/s uncompressed, up to 5200 bit/s with PMC on plain text.
- Negotiates via PACTOR-I FSK; falls back to PACTOR-II 500 Hz if the far end can't do III.

### PACTOR-IV
No public technical description exists at all. SCS keeps it fully closed — this is the one deliberately withheld to keep Winlink gateway traffic hardware-locked.

### Why hardware, not software
Nothing in the physics requires a standalone box. Original PACTOR-I used one because 1991 CPUs couldn't do real-time DSP. That constraint is 30 years dead — an IC-7300 + laptop already does FT8/FreeDV DSP that's harder than II/III's demodulation. The PTC-II/III/IV modems persist because the modem *is* the licensing enforcement mechanism — no published spec, no software implementation possible, sales stay locked to SCS hardware. That's the gap an open protocol closes.

---

## 2. ARDOP — the existing open answer, and where it falls short

ARDOP (winlink.org spec, GPL implementations, active fork is `pflarue/ardopcf`) is explicitly the open PACTOR-alternative project. Worth building from rather than starting at zero.

**Waveform:**
- Robust modes: 4FSK, 50 or 100 baud, no reference/pilot symbol needed (non-coherent detection — this is deliberate, avoids carrier recovery problems in fast fading).
- Faster modes: multi-carrier PSK with OFDM-style cyclic prefix, up to 2000 Hz bandwidth.
- Designed spec target: tolerate path delay spread up to 5 ms — matches CCIR "poor"/"disturbed" channel numbers (see §3).
- CRC16 per carrier, FrameType byte XOR'd with session ID for framing robustness.

**Demodulator (ardopcf specifically):**
- Default: Goertzel-algorithm 4FSK detector — cheap, but doesn't adapt to symbol timing drift.
- New optional SDFT (sliding DFT) demodulator: samples every sample instead of every symbol (240×/symbol at 50 baud), enabling real-time symbol timing tracking — at real computational cost. Still experimental as of the current changelog.
- This timing-tracking gap is a known, acknowledged weak point — directly relevant to your "robust sync under fading/Doppler" item.

**Where ARDOP is behind PACTOR-III/IV in practice:**
- No soft-decision FEC — CRC-based ARQ (retransmit on failure) rather than LDPC/soft-decision recovery of partially-corrupted frames. This is probably the single biggest throughput gap vs PACTOR-III on marginal channels.
- No adaptive per-carrier bit-loading — PACTOR-III's multicarrier scheme can push different data rates per tone based on per-tone SNR; ARDOP's multicarrier PSK modes don't do this yet.
- Timing recovery under fast fading is a live, unsolved problem in the codebase (see SDFT note above), not a solved one you'd be duplicating.

**Bottom line: ARDOP is a legitimate open PACTOR-II-class protocol, weaker than PACTOR-III on throughput mainly because of FEC choice and lack of soft-decision decoding, not because of anything fundamental.** That's your highest-leverage entry point: take ARDOP's frame/ARQ structure (already open, already interoperates with Winlink/Pat), swap in a stronger PHY.

---

## 3. HF channel physics — the actual design constraint

Everything above is downstream of the channel. The standard reference model is **Watterson** (CCIR/ITU-R F.1487), and it's what every serious HF modem — PACTOR, ARDOP, FreeDV — is designed against.

**Model structure:** tapped delay line, each tap = one ionospheric ray path. Each tap is a complex Gaussian process (Rayleigh envelope, uniform phase) with its own Doppler spread (Gaussian-shaped Doppler spectrum) and relative delay. Typically 2 taps (ordinary + extraordinary magneto-ionic ray), sometimes more for multi-hop.

**Standard CCIR 520 test channels** (2-path, this is what you design/test against):

| Channel | Delay spread | Doppler spread |
|---|---|---|
| Good | 0.5 ms | 0.1 Hz |
| Moderate | 1 ms | 0.5 Hz |
| Poor | 2 ms | 1 Hz |
| Flutter | 0.5 ms | 10 Hz |
| Disturbed (NVIS/high-lat) | up to 7 ms | up to 30 Hz |

**Design implications, directly:**
- **Symbol rate ceiling:** delay spread of 2 ms (Poor) means multipath-delayed copies of a symbol land ~2 ms late. To avoid inter-symbol interference without equalization, symbol period should be several× that — this is why PACTOR/ARDOP/FreeDV all sit at 50–100 baud per carrier rather than pushing single-carrier rate up. OFDM's cyclic prefix is the direct fix: make CP ≥ worst-case delay spread you're targeting (ARDOP targets 5 ms CP for this reason) and multipath becomes a non-issue *for ISI* — it becomes a frequency-selective fading problem instead, which pilot-based equalization handles.
- **Doppler / fade rate:** 1–10 Hz spread means channel coherence time is roughly 100 ms down to 10s of ms in Flutter conditions. Pilot symbol rate needs to beat this — FreeDV's hard lesson (below) is that this, not raw SNR, is what actually breaks HF data links.
- **Two-ray interference nulls:** with two paths and a relative delay, you get frequency-domain nulls spaced at 1/delay — at 2 ms delay that's a null every 500 Hz, which is why multicarrier schemes (PACTOR-III's 18 tones, ARDOP's OFDM PSK modes) beat single-carrier: some tones sit in a null, others don't, and per-tone coding can degrade gracefully instead of losing the whole channel.

**The genuinely hard-won lesson from FreeDV (Codec2/OFDM, David Rowe's writeups):**
- FreeDV 700D (OFDM + strong rate-0.5 LDPC) was expected to beat the older 700C (no FEC, just 2-tone transmit diversity) — it didn't, on fast-fading channels. LDPC needs a stable enough channel estimate to do soft-decision decoding well; under fast fading the channel estimate goes stale between pilot symbols and the LDPC gain evaporates.
- Fix was **long interleaving** (several seconds) across the LDPC codeword, so a codeword's bits get spread across many independent fades rather than being wiped out by one fade — this recovered ~3 dB that pure short-block LDPC was leaving on the table.
- Takeaway for your project: **LDPC without adequate interleaving is not automatically better than simple diversity on a real HF channel.** This is exactly the trap "just add LDPC" would walk into. Interleaver depth has to be chosen against Doppler spread (coherence time), not against a fixed target latency.

---

## 4. Target: beat PACTOR-4, not ARDOP. No interop requirement.

### 4.1 PACTOR-4 benchmark (the number to beat)

> **Corrected 2026-09-22: the −20 dB floor below is a SYNC/HOLD figure and is not a
> data-passing floor. It is arithmetically impossible at SCS's own published speed
> levels** — SL1 is 46.93 bps and SL2 is 85.33, and capacity in 4 kHz at −20 dB@4k makes
> SL2 **148.6% of Shannon** and SL1 **81.7%** with the K=9 r1/2 code they state. Their
> realistic SL1 traffic floor is **≈−14…−16 dB@4k**. Fractor's rung 18 passes data at
> −20 dB@4k (2.56 bps, 4.5% of capacity, self-acquiring), so it **may already beat their
> real floor by 5–7 dB**. The table is left as published by SCS; the corrected reading is
> this banner. Derivation in `RESULTS.md` (2026-09-22 entry). **Do not aim work at −20 dB
> as "the number to beat"** — see the gate correction at §7 Phase 2.6.

| Metric | PACTOR-4 |
|---|---|
| Max net throughput | 5512 bps raw (compression off) @ ~+17 dB AWGN; up to 10,500 bps with PMC on plain text |
| Low-SNR floor | link holds down to **−20 dB @ 4 kHz** (SCS's published figure — a sync/hold number; see the banner above) |
| Delay spread tolerance | equalized up to **8.8 ms** (probably an architectural span claim — 16 symbol periods at 1800 Bd — not a measured limit) |
| Speed levels | 10, adaptive, <4 dB hysteresis between steps |
| PHY approach | single-carrier wideband signal + adaptive (iterative) equalizer — explicitly **not** OFDM |

SCS's own published rationale for rejecting OFDM: splitting power across subcarriers means a deep selective fade wipes out a subset of tones entirely, creating an irreducible error floor no amount of coding fully recovers. A single wideband signal through an adaptive equalizer resolves and constructively recombines the multipath echoes instead of losing power to nulls between them. That argument is the design bet for this project too.

### 4.2 PHY decision: single-carrier serial-tone, adaptive/iterative equalization. No OFDM.

Public prior art exists for exactly this problem — **MIL-STD-188-110 (serial tone) / STANAG 4285**, fully open military-standard waveforms, same lineage of solution as PACTOR-4:

- Serial tone at 2400 sps, single carrier around 1800 Hz in a 3 kHz channel.
- **Decision-Feedback Equalizer (DFE), RLS-adapted.** RLS beats LMS here specifically because it converges fast enough to track the Watterson channel's fade rate; a plain linear equalizer can't handle the deep spectral nulls multipath creates.
- Roughly half the transmitted symbols are training/reference data, discarded before payload — the real cost of keeping RLS locked onto a channel that's moving under it in real time.
- At higher-order modulation (pushing toward 64-QAM for higher rates), conventional MMSE-DFE degrades badly. The literature is explicit: **soft turbo equalization** — iterative joint equalization + soft-decision decoding, extrinsic information fed back from decoder to equalizer each pass — is what's needed to hold performance at high rate and low SNR. Called out repeatedly as "very complicated." This is the hard, undetermined part.

This is the whole project's fork point, stated plainly: **build the turbo equalizer before anything else.** Frame format, ARQ state machine, PMC-equivalent compression, CAT/PTT plumbing are pedestal — solved problems with existing models to lean on (ARDOP's frame/ARQ structure, Codec2's LDPC code as a component, your own IC-7300 CAT chain). None of that matters if the equalizer core can't hold a link at competitive SNR. Do not build the pedestal first.

### 4.3 The monkey, stated precisely

An iterative soft-decision joint equalizer/decoder that holds a usable link deep into negative SNR, over 8+ ms delay spread, without OFDM's subcarrier-outage failure mode. (This sentence read "approaching PACTOR-4's −20 dB floor" until 2026-09-22; that floor is a sync/hold figure, §4.1 banner.)

**Build and bench this alone, against synthetic channels, before touching framing or ARQ:**

1. **Watterson channel generator.** Tapped delay line, 2+ rays, complex-Gaussian tap gains with Gaussian Doppler spectra, per CCIR 520 parameters (Good/Moderate/Poor/Disturbed table from §3). This is the test bench everything else gets measured against — build it first, it's well-specified and low-risk.
2. **MMSE-DFE with RLS adaptation — non-iterative baseline.** Fully specified in open MIL-STD-188-110/STANAG 4285 literature, no research risk, just implementation. Gets you a working (if unremarkable) single-carrier HF modem to validate the test bench against known performance curves.
3. **Wrap in a turbo loop.** Soft-output equalizer ↔ soft-decision decoder (LDPC, reusing Codec2's implementation rather than writing one), iterating extrinsic information between the two per standard turbo-equalization structure (Tüchler/Koetter/Singer-style). This is the actual novel/hard work.
4. **Sweep SNR down until it breaks** against CCIR Poor/Disturbed synthetic channels (2–7 ms delay, 1–30 Hz Doppler). That curve is the real answer to "can this beat PACTOR-4" — everything before this step is just getting to the point of being able to ask the question. (Read "down toward −20 dB" until 2026-09-22; the sweep should find the breakpoint, not aim at a number that turned out to be a sync figure.)

Only after that curve exists is it worth deciding on frame format, ARQ behavior, or compression — those choices are cheap to make later and expensive to lock in now around an equalizer core that might not hold up.

### 4b. Turn geometry (added 2026-11-09: the decision the paragraph above deferred and nobody then took)

The ladder's frame lengths fell out of fixed FEC blocks divided by rate, so robust key-downs ran 4.2–84 s with no
rule behind them: rung 8 spent 61% of its key-down on preamble, and rungs 4/5/6 carried one byte in 8.6, 17.7 and
45.8 s ([W-slot PRD](reference/prd_turn_slots_2026-11-08.md) §0). The geometry is designed, in this order:

1. **The unit is the turn**: one DATA key-down, the turnaround, the reply and the turnaround back.
2. **Its fixed terms are physics or measurement**: the preamble is sized for detection at the rung's floor, the reply
   is the detected ACK sized for the same floor (0.5 s at 0 dB, 12.7 s at −20), the turnaround is ~1 s each way.
3. **Turn efficiency sets the minimum length**: payload seconds over the whole turn, a target (0.6 to start).
4. **Loss granularity caps it**: a lost frame costs its whole slot; 60 s to start, FST4's deep end.
5. **Lengths are a small set both ends know** (4 / 8 / 15 / 30 / 60 s): a rung takes the shortest that meets step 3.
   One cycle cannot serve a ladder 46 dB deep (rung 6 needs 45.8 s per byte, rung 0 0.44 s for 171 bytes), which is
   why FST4 offers seven lengths and why VARA, ARDOP and Mercury all vary duration by mode.
6. **The code fills the slot**: the payload k is what fits, priced at its frame error rate at the floor (Step 0:
   floors move <= 0.36 dB at slot-sized blocks on `moderate`).
7. **The reply is part of the cycle, with a known length**: the receiver ends each window at start + that length
   (W-slot candidate B, measured: [record](bench_results/stacksim_wslot_ab_2026-11-09.md)). Control is never padded
   to a data slot; that is what lost candidate A its deep cells.

`scripts/derive_turn_geometry.py` computes the table from the rung's own airtimes; `FRACTOR_TURN_GEOMETRY=derived`
flies it. Status: a hypothesis until the PRD's falsifier passes on protosim and stack-sim.

**Hardware note:** no new gear needed to prototype any of this. IC-7300 + soundcard + CAT is sufficient — steps 1–3 above are pure DSP/simulation work before a radio is even involved, and step 4's real-world validation runs on what you already have.

---

## 5. Target platform: Raspberry Pi TNC — compute budget check

**Verdict: compute is not the constraint.** Back-of-envelope workload for the turbo-equalizer core:

- RLS-DFE: ~30 taps (8.8 ms delay spread at 2400 sps ≈ 21 symbols, plus feedback taps). RLS update is O(N²)/symbol ≈ 900 mult-adds × 2400 sym/s ≈ **~2.2M ops/sec**. Per-iteration soft-output MMSE passes are O(N), negligible by comparison.
- LDPC turbo loop (reusing Codec2's decoder rather than writing one): ~1–2k bit codeword, ~6 edges/bit, 5 outer × ~20 inner BP iterations ≈ 100 passes/codeword ≈ **10–20M ops per codeword**, arriving roughly once per second at these bitrates.
- Total sustained load: well under 100 MFLOPS-equivalent.

Sanity check against the incumbent: SCS's DR-7800 does PACTOR-4 on a 400 MHz quad-core DSP rated 6400 MIPS. A Pi 4 (quad Cortex-A72 @ 1.5 GHz, NEON) or Pi 5 (quad Cortex-A76 @ 2.4 GHz) exceeds that in raw throughput. More concretely: ardopcf, WSJT-X, and Codec2/FreeDV already run this class of real-time DSP workload on a Pi 4 today — existence proof, not projection.

**Real risk is timing/jitter, not FLOPS:**
- Linux isn't an RTOS — ALSA buffer scheduling can corrupt symbol-timing recovery if misconfigured. Needs explicit low-latency audio config, not a default setup.
- ARQ turnaround assumption inherited from MIL-STD-188-110 is <20 ms TX/RX switching — confirm IC-7300 CAT PTT latency holds this margin (should be fine, tighter timing than FT8 already isn't required, but verify rather than assume).
- USB audio path (Pi ↔ IC-7300's built-in USB codec) needs a stable, jitter-free sample clock. Same class of setup as a headless WSJT-X rig — low incremental risk, worth validating explicitly.

## 6. Phased development plan

**Phase 0 — Channel test bench (any machine, laptop is fine)**
Watterson channel simulator: tapped delay line, complex-Gaussian tap gains with Gaussian Doppler spectra, parameterized to CCIR 520 (Good/Moderate/Poor/Disturbed, §3 table). This is the permanent test harness everything downstream gets validated against. Low risk, well-specified.

**Phase 1 — Baseline single-carrier modem (offline/batch, no real-time constraint yet)**
Matched filtering, symbol timing recovery, non-iterative MMSE-DFE with RLS adaptation, per MIL-STD-188-110/STANAG 4285. Validate against published BER curves for that standard on the Phase 0 channel sim. Goal: a working, unremarkable HF modem — proves the harness and baseline before adding risk.

**Phase 2 — Turbo loop (still offline/batch)**
Wrap the Phase 1 equalizer in soft-output form, couple to Codec2's LDPC decoder, iterate extrinsic information equalizer↔decoder. Sweep SNR down to the breakpoint on CCIR Poor/Disturbed synthetic channels — this produces the breakpoint curve that answers "can this beat PACTOR-4," independent of any hardware or real-time concerns. **Do not proceed to Phase 3 until this curve exists and looks competitive** — this is the actual go/no-go gate for the whole project.

**Phase 3 — Real-time port to Pi**
Profile the Phase 2 algorithm (already known-good numerically) for real-time execution: NEON-optimized inner loops if needed (unlikely to be necessary given the compute headroom above, but profile rather than assume), low-latency ALSA config, verify sustained margin against wall-clock deadlines with real audio I/O jitter, not just simulated samples.

**Phase 4 — Frame format + ARQ state machine (the pedestal)**
Only after Phase 3 is validated. Frame structure, session negotiation, retransmit/speed-level logic — model on ARDOP's structure for the mechanics (not the PHY), PMC-equivalent adaptive compression as a later add-on, not a blocker.

**Phase 5 — Radio integration**
CAT/PTT via IC-7300 USB (path already proven in your shack for WSJT-X), package as a TNC daemon exposing a KISS-like or custom interface for client software.

**Phase 6 — Field validation**
Real HF link tests against your existing antennas, compare actual over-the-air breakpoint against the Phase 2 simulated curve — expect a gap and use it to find what the Watterson model didn't capture (impulsive noise, real front-end nonlinearity, actual balcony near-field effects).

## 7. Full engineering work breakdown (target: Pi 4, PREEMPT_RT)

Each phase gate-checks before the next starts. Phase 2's breakpoint curve is the hard go/no-go; everything after assumes it passed.

### Phase 0 — Channel test bench
*Tooling: Python/NumPy or Octave — algorithm dev, not real-time yet. This mirrors Codec2's own Octave-first, C-port-later workflow.*
- 0.1 Watterson tapped-delay-line generator: complex-Gaussian tap gains, Gaussian Doppler spectra, N-ray support.
- 0.2 Parameterize to CCIR 520 (Good/Moderate/Poor/Disturbed) plus a custom 8.8 ms/severe-Doppler case to match PACTOR-4's stated equalization limit — the standard CCIR table tops out lower than that, don't quietly test to an easier bar.
- 0.3 AWGN injection calibrated to "dB @ 4 kHz" convention (matches how SCS states PACTOR-4 numbers — needed for a fair comparison later, not just internal consistency).
- 0.4 Validate against published MIL-STD-188-110A BER-vs-SNR curves (open literature, MATLAB reference implementation exists) before trusting the simulator for anything else.
- **Deliverable:** channel simulator module, unit-tested against a known-published reference curve.

### Phase 1 — Baseline single-carrier modem (offline/batch)
- 1.1 Waveform definition: symbol rate (~2400 sps starting point), carrier frequency, modulation set (start BPSK/QPSK, extend toward 8PSK/16-QAM once baseline works).
- 1.2 TX chain: scrambler, training-sequence insertion, root-raised-cosine pulse shaping, baseband audio output.
- 1.3 RX chain: matched filter, training-sequence correlation for coarse timing acquisition, carrier frequency offset estimation.
- 1.4 RLS-DFE core (feedforward + feedback, ~30 taps per §5 sizing) — implement to MIL-STD-188-110/STANAG 4285 spec, no deviation yet.
- 1.5 Validate: reproduce published BER-vs-SNR curves for that standard, using the Phase 0 simulator.
- 1.6 Port core loop to C, Octave/Python and C outputs cross-checked bit-identical on the same test vectors before trusting the C path.
- **Deliverable:** working baseline serial-tone modem matching public-spec performance. This proves the harness and implementation are both correct before adding the risky part.

### Phase 2 — Turbo equalization (offline/batch — the actual go/no-go gate)
- 2.1 Convert RLS-DFE to soft-output (LLRs, not hard decisions).
- 2.2 Integrate Codec2's LDPC decoder as the soft-decision stage — reuse rather than reimplement; pick code rate/blocklength from Codec2's existing family or size one to match target frame length.
- 2.3 Build the turbo loop: equalizer LLR → LDPC decode → re-encode → feed back into equalizer, iterate.
- 2.4 Interleaver depth tied to Doppler-derived coherence time (~1/Doppler-spread), not a fixed constant — this is the direct fix for the FreeDV 700D trap (§3 lesson: LDPC without adequate interleaving underperforms simple diversity on fast fading).
- 2.5 Sweep SNR down to the breakpoint across the full CCIR + custom channel set from Phase 0. Produce BER/PER vs. SNR curves.
- 2.6 **Gate decision:** compare curve against PACTOR-4's delay-spread tolerance and its
  **real** traffic floor of ≈−14…−16 dB@4k (§4.1 banner) — **not** the published −20 dB,
  which is a sync/hold figure and impossible at their own speed levels. If it doesn't land
  competitive, iterate equalizer order / code rate / iteration count here — do not proceed
  to hardware with an unvalidated core. *(Historical note: this gate was passed in 2026
  against the −20 dB reading. The correction makes the bar easier, not harder, so the
  decision stands; what changes is that "reach −20 dB" is no longer a goal worth spending
  on. The live acceptance conditions are CLAUDE.md's G1–G4, which are Shannon-referenced
  precisely so that no incumbent's published axis can do this again.)*
- **Deliverable:** breakpoint curve + go/no-go decision memo.

### Phase 3 — Real-time port to Pi 4
- 3.1 Pi 4 + PREEMPT_RT kernel (per prior decision), baseline `cyclictest` run to confirm your specific units meet the low-latency numbers before building on top.
- 3.2 Port the Phase 2-validated core to a live ALSA stream: low-latency buffer config, `SCHED_FIFO` on audio/DSP threads. *(This line originally read "the Phase 2-validated **C** core". Two corrections, 2026-09-13: that C core was never built — Phase 1's C port was deferred, so the phrase referred to an artefact that does not exist — and the port target is now **Rust** by owner gate. The reference implementation is the Python/NumPy one, and it stays normative. See `docs/reference/prd_rust_port.md`.)*
- 3.3 Profile actual CPU load against the ~100 MFLOPS-equivalent estimate (§5) — confirm real headroom under real scheduling, not just the theoretical count.
- 3.4 Real-time symbol timing tracking — offline batch processing can resync freely; real-time needs continuous tracking. Take the lesson from ardopcf's own unresolved Goertzel-vs-SDFT tradeoff (§2) seriously here rather than assuming it's solved.
- 3.5 Loopback validation: play Phase 0 channel-impaired audio through the real-time chain (soundcard loopback or direct file feed), confirm real-time BER numbers match the offline Phase 2 curve within tolerance. Any gap here is implementation bugs, not physics — resolve before moving on.
- **Deliverable:** real-time PHY on Pi 4, audio in/out, no framing/ARQ yet.

### Phase 4 — Frame format + ARQ state machine
- 4.1 Define a robust low-rate bootstrap/connect mode — every generation of PACTOR falls back to a dead-simple, very-low-rate mode for initial handshake at poor SNR (PACTOR-I FSK, P4's 2-tone chirp at its lowest speed level). Need an equivalent here; don't assume the turbo-equalized mode can bootstrap itself from nothing.
- 4.2 Speed-level table: discrete modulation/coding operating points, selected using the live channel-quality estimate the Phase 3 equalizer already produces internally.
- 4.3 ARQ state machine: connect / data / ack-nak / disconnect / timeout-retry. Borrow the *structure* from ARDOP's state machine as a reference design — you're not adopting its frame format or aiming for interop, just not re-deriving solved mechanics from scratch.
- 4.4 Compression layer (PMC-equivalent adaptive text compression) — stub as pass-through initially, add later without touching the PHY.
- 4.5 Per-frame CRC / integrity check.
- **Deliverable:** functioning connect → data → disconnect link over a bench connection (cable/dummy-load coupled, not yet over air).

### Phase 5 — Radio integration
- 5.1 CAT/PTT via IC-7300 USB — reuse the hamlib/rigctld path already proven in your shack.
- 5.2 TNC daemon interface: no Winlink/Pat interop requirement, so a simple socket/pty interface for a basic terminal client is sufficient — don't build KISS-protocol compatibility unless a concrete future need shows up.
- 5.3 Logging/state capture sufficient to compare field results against Phase 2's simulated predictions later — build this in now, not as an afterthought in Phase 6.
- **Deliverable:** end-to-end TNC daemon running against the actual radio.

### Phase 6 — Field validation
- 6.1 Bench loopback (dummy load / short cable) before anything goes over air — catch integration bugs cheaply.
- 6.2 Real link test: your balcony setup to a second station (or a second Pi + radio you control, to isolate variables) at NVIS/short-path range first.
- 6.3 Quantify the gap between real-world breakpoint SNR and the Phase 2 simulated curve — expected sources: impulsive noise, front-end nonlinearity, and your balcony's near-field metal coupling (per your own logged environment characteristics) that the Watterson model doesn't capture.
- 6.4 Feed the gap back into equalizer/coding parameters — this is the iterate-with-real-data loop, not a one-shot validation.
- **Deliverable:** a real, defensible over-the-air number to compare against PACTOR-4's published claims — the actual answer to "did we beat it."

## Open questions for next pass
- RLS vs. other fast-converging adaptation (e.g. Kalman-filter equalizer) for tracking Watterson fade rates — worth a literature pass once the DFE baseline is running, not before.
- Turbo loop iteration count vs. latency: more iterations improve BER but cost time per ARQ cycle — needs a number from the sweep in step 4, not a guess up front.
- Whether the training-symbol overhead (roughly half of transmitted symbols in MIL-STD-188-110) can be reduced using the channel estimate carried forward between iterations, rather than re-training from scratch each frame.
