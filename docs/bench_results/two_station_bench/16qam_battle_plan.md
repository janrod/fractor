# 16QAM-through-the-FTX-1F: battle plan

> **Resolved 2026-09-12 (revised that evening):** two things were wrong at once — the receiver was
> driven into overload, and the equalizer was symbol-spaced. Fix the level (burst peak 0.11, detector
> OOB −0.3 dB) and use the **shipped `--t2`** option, and the FTX-1F decodes the whole 16QAM ladder:
> rung 0 (5554 bps) 4/4, rung 1 4/4, rung 2 4/4. No tap-count change is needed — the earlier finding
> that span mattered (n_taps 12–20) held only while the radio was overloaded, and at a clean level the
> dispersion signature collapses from +4.1 dB to −0.57 dB. See README §3. The plan below is kept as
> the record of how it was found; §2's suspects (spur, in-burst leveling, reciprocal mixing) were all
> measured and falsified, and §B Step 2 is what first exposed the equalizer half of it.

## Next bench session — the two tests worth doing

### Hardware to set up (2 dummy loads, so one pair at a time)

**Test 1 needs TX-500 + FTX-1F** (swap the FTX back in for the IC-7300), AirSpy in place as monitor.

| | restore to |
|---|---|
| FTX-1F (receiving) | DATA-U/PKTUSB, **28.580.000**, AGC **OFF** (`L AGC 0`), IPO **AMP2** (`L PREAMP 20`), ATT off, RF max (`L RF 1.0`), NB/DNR/DNF off, IF WIDTH 4000, LCUT off, HCUT off/4000, USB OUT LEVEL 50 |
| TX-500 (transmitting) | **DIG** mode, 28.580.000, FIL-1 **3.10 kHz**, **5 W**, Mac Output (USB Audio Device 1) **0.0 dB** |
| Mac | FTX-1F capture input as it was (+13 dB gave RXpk ≈0.4 at peak 0.45) — leave it; we change level with `PEAK`, which is definitely upstream of the overload, unlike the Mac slider |

### Run sheet

```bash
cd ~/Dev/fractor
# 0. readiness — reads only, never keys
TX=tx500 RX=ftx1f .venv/bin/python scripts/bench/two_station_bench/bench_preflight.py

# 1. the level sweep: finds where the FTX leaves its overload state (~10 min, 30 short bursts)
TX=tx500 RX=ftx1f PEAKS=0.45,0.32,0.22,0.16,0.11 RUNGS=2,1,0 N=2 \
  OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  .venv/bin/python scripts/bench/two_station_bench/qam_level_sweep.py

# 2. confirm at the chosen peak (set PEAK to the best row from step 1)
TX=tx500 RX=ftx1f PEAK=<chosen> N=4 RUNGS=2,1,0 SEED=91 \
  OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  .venv/bin/python scripts/bench/two_station_bench/qam_eq_sweep.py
```

**How to read step 1.** The `OOB` column is the detector: in-burst 3300–3900 Hz minus the same band in
the keyed gap, where the FTX's IF filter sits ~50 dB down. Calibrated on every capture we hold:

| receiver | OOB |
|---|---|
| IC-7300 receiving | −4.8 … −0.8 dB |
| TX-500 receiving | −5.1 … +2.9 dB |
| FTX-1F, the set where rung 0 *mostly decoded* | +45.0 … +52.7 dB |
| FTX-1F, the failing set | +53.4 … +58.5 dB |

So it separates radios emphatically — but note the third row: **the FTX-1F was in the dirty state in
every capture we own, including the ones that decoded.** Do not wait for OOB ≈ 0; on this radio it may
be unreachable at any level that still delivers usable SNR. What actually distinguished decoding from
failing was ~7 dB of OOB and ~1 dB of level. So: take the peak that **minimises OOB while still
decoding**, read the trend rather than an absolute threshold, and treat a drop toward the −5…+3 dB
band (what the other two radios show) as the ideal rather than the expectation.

**Pass criteria for the session.** At the chosen level: OOB ≈ 0 dB, and rung 0 (5554 bps) decoding with
T/2 n12/n20 where it was 0/4 before. That would complete the story on both axes — span (the equalizer)
and level (the overload) — and put the full coherent ladder on the FTX.

**Test 2, if there's time: IC-7300 transmitting into the FTX-1F receiving.** Dispersive transmit into
dispersive receive, the combination never measured. Swap the TX-500 out, keep the FTX. Run
`bench_preflight.py` with `TX=ic7300 RX=ftx1f`, then `drive_knee.py` (the 7300's ALC clamps early — it
needed ~15 dB of drive backoff, and `AMPS=` lets you sweep a lower range), then `qam_eq_sweep.py`.
Its power is capped at 10 W in code and the harness refuses to key above it.

Everything else is offline: equalizer variants re-decode from the saved captures for free.

**Goal.** Get the forward link (TX-500 → FTX-1F) to decode a **16QAM** rung (rung 2 = 3703 bps, then
rungs 1/0) bit-exact, closing the coherent ladder above the current **8PSK 2901 bps** ceiling. "Done"
= ≥ 8/10 bit-exact on rung 2 through the FTX's own receiver, with the AirSpy control still ≥ 9/10
(proving we didn't just crank power into distortion).

**Prime directive unchanged.** Dummy loads only (or attenuated coax, §A). 1–8 W. PTT fail-closed,
verified `t`=0 after every key-down. Never leave a transmitter keyed. One lever at a time — change a
single setting, re-measure, write it down, revert if it didn't help, before touching the next.

---

## 1. What we already know (don't re-run these)

Forward carries the coherent ladder to **8PSK rung 3**. 16QAM (rungs 0/1/2) fails through the FTX
receiver at every setting swept 2026-09-11, while the **AirSpy decoded the identical bursts 10/10 at
+37–49 dB**. So it is specifically the FTX *receive chain*. Eliminated as causes:

| cause | how it was ruled out |
|---|---|
| transmitter / waveform | AirSpy control 10/10 on all 16QAM rungs, same bursts, incl. 8 W |
| Mac codec hard-clip | clip fraction (\|x\|>0.95) = **0.0 %** at every level, even failing |
| DSP filter shape (contour/width/notch) | recovered-audio passband **flat ±1 dB**, 300–2700 Hz, FTX ≈ AirSpy (middle of the band only — the skirts are the next row) |
| RX band-edge filtering (LCUT/HCUT/IF width/crystal skirts) | Fractor occupies **0–3120 Hz** (−20 dB; −6 dB at 324–2677 Hz), so the skirts ride the FTX's LCUT/HCUT/3200 Hz default width. Sim: 16QAM **6/6 at +16 and +20 dB** through LCUT 100 + HCUT 3200 (the 09-11 config), FIR widths 3000/2700/2400 Hz, and an elliptic "crystal" 300–2700 Hz — `why_edges.py` |
| carrier offset / SSB fold over DC | an uncorrected offset folds the sub-\|cfo\| skirt over DC (the AirSpy harness corrects it in IQ; the FTX does not). Sim: 16QAM **6/6** at −80, −37, 0, +37 Hz, with and without the 09-11 filters |
| AGC pumping | fails with AGC fully **off** |
| pure SNR | sim decodes all three 16QAM rungs **6/6 at +14 dB@4k**; bench had +20 |
| memoryless amplitude compression | sim: 16QAM survives tanh drive ×8 (equalizer absorbs it) — `why_sim.py` |
| oscillator phase noise | sim: only breaks at 1.5°/sample and breaks 8PSK *too*, not the clean split — `why_sim.py` |
| sub-3 ms delay-spread ISI | sim: 16QAM only dies at 3 ms echo (no such multipath on a flat bench); wider taps/T2 don't change <3 ms — `why_isi.py` |

**Level bracket already mapped (AGC off, AMP2):** RXpk 0.08/+6 dB starved (0/10); **RXpk 0.42/+16.8
dB = the only decodes seen, 1/3**; RXpk 0.65/+20.7 = 0/12; RXpk 0.86–0.98/+20–22 = 0/9. More
level/power made it **worse**.

## 2. The leading hypothesis after all that

**First, a blind spot in every SNR number above.** `snr4k_db` is *gap-based*: noise from the silence
before the burst, signal from inside it. Anything the receiver adds *on top of the burst* —
compression, in-burst leveling, spur/intermod products, a reciprocal-mixing pedestal — is counted as
**signal**. So the FTX's "+20 dB" is signal-over-gap-noise, not SINR; its true SINR is unmeasured and
could be under the +14 dB 16QAM needs. Validated in sim (`sinr_tools.py`): tanh compression at +40 dB
reads **+23 dB** on `otalink` while the real SINR is **10.6 dB**. And the AirSpy control (+37–49 dB)
was never brought down to the FTX's SNR, so "AirSpy decodes, FTX doesn't" has not yet separated
FTX-added distortion from simply too little SINR. Step 0 now measures both.

A clean simulator with the *same* `receive_burst` can't kill 16QAM while sparing 8PSK using
compression, phase noise, realistic ISI, band-edge filtering, or carrier offset. So the FTX adds
something a clean channel doesn't. The
signatures that survive: **(a) an in-band spur / birdie** in the FTX RX (a fixed or drifting tone,
IF/USB-clock/display/CPU origin) — a dense 16QAM constellation can't tolerate an interferer that
sparse 8PSK shrugs off, and this is *exactly* the co-channel-carrier failure `whiten_qrm` was built
for; **(b) a structured, time-varying gain artifact** (residual AGC/leveling acting within the burst
even when "off", or the FTX USB codec's own AGC); **(c) reciprocal mixing** — AMP2 (20 dB, worst
dynamic range) mixing a strong signal against a noisy LO, raising an in-band noise pedestal that reads
as good wideband SNR@4k but is death to 16QAM. All three are *measurable* — so step 0 is to look,
not guess.

## 3. Reference configuration (start every test from here)

**FTX-1F** (front panel + CAT `rigctl -m 1051 -r /dev/cu.usbserial-0002 -s 38400`):
- Mode **DATA-U** (PKTUSB), VFO-A, **28.580.000 MHz** (verify `f` reads 28580000 — a bumped dial cost us the reverse once).
- **IPO = AMP2** (CAT `L PREAMP 20`) — needed for the weak radiated coupling; on coax use IPO/AMP1 (§A).
- **ATT OFF**, **AGC OFF** (CAT `L AGC 0`), **RF GAIN fully clockwise / max** — and do **NOT** set RF gain over CAT with AGC off (it forces a low manual IF gain → receiver goes deaf at +6 dB; front-panel knob only, leave maxed).
- DSP all flat/off: **DNR OFF, DNF OFF, NB OFF, CONTOUR OFF, APF OFF**, NAR **off** (NAR WIDTH 300 Hz applies only when NARROW is engaged); **IF WIDTH = 4000 Hz** (DATA-U default is 3200 Hz, centred on DATA SHIFT → about −100…3100 Hz, right at Fractor's 3120 Hz upper skirt), **SHIFT = 0**; **LCUT = OFF**, **HCUT = OFF or 4000 Hz**. Sim says none of these is the cause (§1) — this is hygiene so the skirts stay intact.
- **DATA SHIFT (SSB) = 1500 Hz** (centres the DSP filter on Fractor's 1500 Hz carrier), **AF TREBLE / MIDDLE / BASS GAIN = 0** (flat RX audio), **VOX OFF** (VOX on would key the rig from the USB audio).
- **USB OUT LEVEL = 50** (Menu; the FTX-side gain into its own USB codec — never swept; §B step 3. Note it was 70 during the 09-11 runs).
- TX-side settings don't touch the forward test but matter for the reverse: MIC EQ OFF, PROC OFF, TX BPF 50–3050 Hz, MOD SOURCE USB, USB MOD GAIN 50. **AMC LEVEL 100** — check the ALC meter when the FTX transmits QAM in the reverse direction.
- MOD SOURCE = USB (TX side; irrelevant to RX but keep consistent).

**Mac (Audio MIDI Setup)**: FTX-1F = the **2-input** "USB Audio Device"; TX-500 = the **1-input** one
(indices shift per session — the harnesses auto-detect by channel count, never hardcode). Set the
**FTX input volume so a rung-3 (8PSK) burst reads RXpk ≈ 0.40** in the harness — not 0.98 (near clip),
not 0.08 (starved). This is the single Mac-side number that matters; write down the slider position
that gives 0.40.

**Mac audio levels logged 2026-09-12 (Audio MIDI Setup, 48 kHz, 16-bit):**

| device | role | Output (drive into radio) | Input (radio RX audio into Mac) |
|---|---|---|---|
| USB Audio Device 1 (1 in / 2 out) | **TX-500** | 0.494 = **−11.0 dB** (range −37…0) | 0.395 = **+10.0 dB** (range −12…+23) |
| USB Audio Device 2 (2 in / 2 out) | **FTX-1F** | 0.533 = **−10.0 dB** | 0.51 = **+13.0 dB** |

At these settings with the TX-500 on 4 W: AirSpy +31.5 dB, FTX +1.3 dB (8PSK fails). The FTX sits
~30 dB below the AirSpy in every session (−28 on 09-11 at 8 W, −32 last try, −30 now), so FTX SNR
tracks the TX-500's actual RF output — which the Output (drive) slider sets as much as the front-panel
power does. Record the drive slider with every result.

**TX-500** (`rigctl -m 2050 -r /dev/cu.usbserial-0003 -s 9600`): **DIG mode**, 28.580.000, preamp OFF,
ATT OFF, **power = 4 W** (front panel — CAT power is rejected by its firmware), and confirm the ALC
meter is **not pegged** on transmit (a pegged ALC would splatter the 16QAM amplitude at the *source*;
the AirSpy says it's clean at ≤8 W, but re-verify if you raise drive).

## A. The one big lever: attenuated coax coupling (do this first if you have the parts)

The whole dynamic-range squeeze — needing AMP2 (worst overload behaviour) just to reach +14 dB SNR —
is an artifact of **radiated dummy-to-dummy coupling being ~40 dB too weak**. Replace it with a
**conducted path: coax from each rig's antenna port into a 40–60 dB attenuator** (or a pad + a short
run), so the FTX sees a strong, clean signal. Then set **IPO** (no RF amp, best intermod/dynamic
range) or **AMP1**, AGC off, and 16QAM has real linear headroom. This also unlocks the *reverse*
coherent rungs. If the parts exist, start here — it likely closes 16QAM outright and makes the rest of
§B a confirmation sweep rather than a hunt. Keep the AirSpy on a sniff (loose coupling / a T) as the
control.

## B. Systematic lever sweep (order matters — cheapest & highest-information first)

Run each step from the §3 reference config, change **only** the named lever, use
`qam_airspy_control.py` (rung 2, 3 trials) unless noted, record `deliver / SNR@4k / RXpk / clip%`,
and revert before the next step. Stop as soon as rung 2 hits ≥ 8/10 — then confirm rungs 1 and 0.

**Before Step 0 — gain-stage the TX-500 (`drive_knee.py`).** The Mac Output slider for the TX-500
(USB Audio Device 1) is its drive, and it sets RF output as much as the front-panel power does. On
2026-09-12 at −11.0 dB the TX-500 was still fully linear at 0.9 digital: a stepped tone tracked the
ideal within 1.1 dB over 19 dB on the AirSpy, so it was running *below* its 4 W set power, and the FTX
fell to +1 dB SNR@4k (8PSK failed). The same test showed the FTX tracking within 0.4 dB, so AGC OFF is
genuinely off and the FTX does no RX leveling. (An earlier "FTX flat across the steps" reading was an
artifact: a lock-in at nominal 1500 Hz in 0.1 s windows against a tone the FTX hears 37 Hz low.)
Procedure: raise the slider, re-run until a top step lands >1 dB under ideal on the AirSpy (the
ALC / set-power knee), then back off ~2 dB. That is maximum clean power with no ALC compression on the
16QAM peaks. Log the slider and front-panel power with every result.

**Step 0 — INSTRUMENT (no radio changes, decides everything below).** `qam_diagnose.py` captures one
16QAM burst on FTX+AirSpy, **saves both to .npy** (we deleted them last time — don't), and prints the
in-band spur ratio, envelope stats, both decodes, and — the numbers that decide it — the
**LS-SINR vs gap-SNR** of each chain (`sinr_tools.ls_sinr`, fit against the known TX waveform) plus
two **SNR-matched AirSpy controls** (the clean capture with noise added down to the FTX's gap-SNR, and
down to the FTX's LS-SINR). Read it first:
- **AirSpy decodes at the FTX's gap-SNR but the FTX fails**, and FTX LS-SINR ≪ gap-SNR → the FTX adds in-band distortion. The size of that gap (`distortion dBc`) is the target every lever below has to shrink.
- **AirSpy also fails at the FTX's gap-SNR** → the FTX isn't special; the link is simply short of SINR for 16QAM (TX chain or coupling). Go straight to §A (coax) and more signal.
- **AirSpy decodes at the FTX's LS-SINR but the FTX doesn't** → the FTX's distortion is worse than Gaussian noise of the same power (structured: spur, bursts, gain steps). Spur hunt (Step 7) and whiten (Step 1).

Then eyeball the saved constellations. The distortion *type*:
- **Spur/birdie** (FTX in-band peak/median ≫ AirSpy, a spike at a fixed Hz, present in idle too) → go to Step 1 (whiten) and hunt the source (Step 7).
- **Envelope compressed** (FTX p99/max pulled in vs AirSpy) → overload → Steps 2–4, and §A.
- **Constellation rotating / smeared radially** → LO/phase → Step 5 (IPO to cut reciprocal mixing).
- **Clean-looking but still fails** → Step 6 (software re-decode variants) and re-examine SNR truthfulness.

**Step 1 — whiten_qrm ON (software, free, no radio).** Re-decode the saved FTX capture with
`RungLink(2, whiten=True)` (or `station_v0_03 --whiten`). If it rescues 16QAM, the culprit **was an
in-band spur** — biggest, cheapest win, and it needs no radio change. Also try it live.

**Step 2 — wider equalizer / T2 (software, free).** Re-decode the saved capture with `n_taps=12`,
`n_taps=20`, and `frac_spaced=True` (`--t2`). Sim says these don't help sub-3 ms ISI, but the real
distortion is unknown — it's free to try on a saved capture.

**Step 3 — USB OUT LEVEL sweep (FTX menu): 30 → 50 → 70 → 100.** The FTX-side gain into its own USB
codec — **never swept yet**, and a prime suspect for soft-overload of the FTX codec ahead of the Mac.
Hypothesis: a *lower* USB OUT LEVEL de-overloads the FTX codec. Pass: 16QAM decodes at some level.

**Step 4 — Mac input volume: target RXpk 0.25 / 0.40 / 0.60.** Independent of Step 3 (different gain
stage). clip% was 0 so this is lower priority, but the level bracket says lower is better — find the
RXpk that maximises rung-2 deliver.

**Step 5 — IPO / AMP1 / AMP2 × ATT.** On radiated coupling AMP2 is forced (AMP1/IPO starve SNR ~7–14
dB). Worth one pass: **AMP1 + higher TX power** (5–8 W) to hold SNR while cutting RF-amp overload; and
**AMP2 + ATT ON** (20 dB pad ahead of the amp — odd but tests whether front-end overload is the
mechanism). On coax (§A) this step becomes IPO vs AMP1 and is where 16QAM should open up.

**Step 6 — AGC OFF vs SLOW(long delay) vs MID.** OFF overloads on peaks; a **SLOW AGC with DELAY set
to 4000 ms** sets a level and holds it (2400 baud is far faster than any AGC delay, so it shouldn't
pump the symbols) — test whether a slow-hold AGC linearizes better than off. Set via CAT `L AGC 3`
(SLOW) / `L AGC 5` (MID); set the delay in the AGC menu. Pass: 16QAM decodes.

**Step 7 — spur hunt (only if Step 0 showed one).** With the FTX in RX and no TX, watch the FTX
spectrum scope and the `ftx_idle.npy` FFT. Toggle likely birdie sources one at a time: display/scope
brightness, the **D-LEVEL / scope** activity, DNF auto-notch ON (let the radio notch its own spur),
Bluetooth OFF, USB cable/ferrite, a different USB port. Identify the tone, then either notch it (DNF)
or rely on whiten (Step 1).

**Step 8 — TX-500 power window: 2 / 3 / 4 / 5 W.** At the best config from above, find the power that
maximises rung-2 deliver (we saw 4 W ≫ 8 W — more power made it worse). Confirm TX-500 ALC unpegged at
each.

**Step 9 — mode: DATA-U vs USB vs CW-U.** Last resort — does routing the signal through a different
demod path (e.g. plain USB, or CW with wide filter) change the 16QAM result? Cheap to try, sometimes
the "data" path has processing the SSB path doesn't.

## C. Decision & exit

- **16QAM decodes** → lock the config, re-run the full forward ladder (rungs 8→0) and log it; then
  attack the **reverse** coherent rungs with the same coupling/settings; update the README §3 table.
- **Still no 16QAM after §A + §B** → that is itself a publishable result: *this consumer SSB receiver
  cannot carry 16QAM even with a clean strong signal* — name the mechanism Step 0 revealed. Then the
  coherent ceiling for a TX-500↔FTX-1F pair is 8PSK, and the ladder's job is to fall to it (which it
  does). Record it and move on to the real-antenna path (Monkey #2), where the SNR/dynamic-range
  regime is entirely different.

## D. Quick reference — CAT levers that work vs don't

- **FTX-1F CAT (work):** `L AGC 0|2|3|5` (off/fast/slow/mid), `L PREAMP 0|10|20` (IPO/AMP1/AMP2), `f`/`m` read freq/mode. **Don't:** `L RF <x>` with AGC off (deafens); RFPOWER (not the issue here).
- **TX-500 CAT:** PTT `T 1|0`, `t` read. **Power is front-panel only** (Hamlib RFPOWER rejected).
- **AirSpy:** `airspyhf_rx -r out.iq -f 28.580 -a 768000 -g off -n <samples>`; decode via `sdr_capture_decode.sdr_iq_to_audio(iq, 768000, fs, tune_hz=-35, usb=True)`.
- **Harnesses:** `qam_diagnose.py` (Step 0), `qam_airspy_control.py` (dual capture per step),
  `qam_level_bracket.py` (level sweep), `qam_spectrum_diag.py` (passband shape). All fail-closed,
  auto-detect codecs, wide capture windows (~2.7 s two-radio latency).
