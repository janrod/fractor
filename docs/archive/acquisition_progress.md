# Acquisition progress — the bridge from sim to two radios

Tracks the "turn the monkey into a real waveform" work (docs/reference/field_testing.md):
the algorithms an over-the-air link needs that the shared-clock sim didn't.
design.md Phase 1.3, now on the critical path because the two-radio test can't
happen without it.

## Done — carrier-frequency-offset + frame-sync acquisition

`modem/acquisition.py`. A **repeated preamble** (M copies of a length-Ls PN
sequence) prepended to the frame; the RX autocorrelates adjacent Ls-blocks:

- **Timing** (frame start) from the correlation-metric peak — CFO-immune
  (self-referencing), located to ±1–2 symbols.
- **CFO** from the autocorrelation phase, unambiguous for |CFO| < fs/(2·Ls).
  Ls=16, M=16 at 2400 sps → **±75 Hz range, ~0.1 Hz accuracy** — ample for two
  HF radios (TCXO error + dial mismatch is tens of Hz).

**Validated (`modem/tests/test_acquisition.py` + end-to-end):** the estimator is
accurate across the full ±75 Hz range; and in the full OTA-style chain
(guard + acquisition preamble → fading channel → radio CFO → estimate → correct →
turbo decode) the data BER is **0 for radio CFO from −45 to +60 Hz**, where an
*uncorrected* 30 Hz offset already destroys the link (BER ≈ 0.6). A residual
sub-Hz CFO after correction is absorbed by the decision-directed channel tracker
(it looks like a very slow fade).

## Done — passband real-audio chain

`modem/passband.py`. 2400-baud BPSK on a 1500 Hz audio carrier at 48 kHz
(48000/2400 = 20, clean integer oversampling); RRC shaping; RX downconvert →
matched filter → symbol-rate decimation. **Validated (`test_passband.py`):**
noiseless roundtrip is bit-exact, and real AWGN at a target **SNR @ 4 kHz on the
audio** produces a BER matching BPSK theory (Eb/N0 = SNR@4k + 10·log10(4000/Rs))
— so **SNR @ 4 kHz is now a *measured* quantity on the real waveform**, the exact
convention PACTOR-4 is quoted in. The radios' SSB filters simply become part of
the channel the turbo equalizer already estimates. This produces the actual WAV
the FTX-1F will transmit.

## Done — full OTA integration (one end-to-end path)

`modem/otalink.py` (`OTALink`). The whole chain wired as one object: message →
`TurboLink.modulate` (coding + framing) → prepend the repeated acquisition
preamble → `PassbandModem.to_audio` (real SSB audio). RX: downconvert + matched
filter → `estimate_cfo_timing` (coarse frame timing + CFO from the repeated
preamble) → de-rotate by −CFO → **fine timing by correlating the frame's own
unique PN preamble** (the repeated preamble is self-similar, so it's ambiguous
to ±Ls symbols and its plateau peak sits a few symbols off; the non-repeating
turbo preamble pins the start to one sample) → decimate → `TurboLink.demodulate`.
The acquisition preamble is folded into the transmitted frame.

**Validated (`test_otalink.py`):** with a leading guard (frame start unknown),
a **static 2-ray multipath applied at audio rate** (1 ms echo — it becomes part
of the channel the turbo equalizer estimates, exactly like the radios' SSB
filters), a **real SSB carrier-frequency offset** (analytic-signal frequency
shift, what a dial/TCXO mismatch does), and **real AWGN at a target SNR@4kHz**,
the link reaches **BER 0 end-to-end for CFO −45..+30 Hz at 8 dB SNR@4kHz**, and
an *uncorrected* 30 Hz offset breaks it (BER > 0.2) — the CFO correction is
load-bearing. This is the sim-side validation of the two-radio path; the audio
is the WAV the FTX-1F would transmit.

## Done — sample-clock / timing-drift tracking

Two independent sound cards run a few ppm apart, so the RX symbol-sampling
instant creeps across a long frame — a few hundred ppm drifts by more than a
whole symbol and breaks the link on its own (measured: 500 ppm ⇒ BER 0.35
uncorrected). `OTALink` now carries a **pilot-aided linear timing tracker**
(`track_timing`, on by default): it walks the frame's known runs (preamble +
pilots) left to right, searching each run's timing offset over ±½ symbol *around
the running estimate* so the between-run drift stays unambiguous, sub-sample
parabolic-refines each, least-squares-fits the timing ramp, and resamples the
data at the drifted instants (linear interpolation of the matched-filter output).
A single clock *ratio* is the right model — ppm is effectively constant over one
frame.

**Validated (`test_otalink.py`):** the estimated clock offset matches the
injected one within ~10 %, and the link reaches **BER 0 for ±1500 ppm** where the
untracked receiver fails at 1000 ppm; and clock drift **composes** with CFO +
audio-rate multipath + AWGN (35 Hz + 800 ppm + 1 ms echo @8 dB SNR@4kHz → BER 0).
Random sub-symbol jitter (a Gardner loop's domain) is beyond this linear model
and not separately tracked.

## Done — SNR estimation from received audio (gap method)

`modem/snr.py` (`estimate_snr4k_db`) + `OTALink` integration. A short silence
before the burst gives a **noise-only** slice; a slice inside the burst gives
**signal+noise**. With σ² the gap mean-square and P the burst mean-square,
S = P − σ² and SNR@4k = 10·log10(S / (σ²·4000/(fs/2))) — the *same* "dB @ 4 kHz"
calibration the AWGN bench and passband chain use, run backwards to recover the
working SNR from a measurement. `OTALink.receive` locates the gap from the coarse
frame timing (robust to an unknown recording offset) and reports `info.snr4k_db`.

**Validated (`test_snr.py`, `test_otalink.py`):** recovers an injected SNR@4kHz
to within a few tenths of a dB for SNR ≳ 4 dB (the P − σ² subtraction gets noisy
near 0 dB, as any power-difference estimator does), and reads ≈ the working SNR
end-to-end through the full OTA chain (a small positive bias when a multipath ray
adds received power — physically the honest received SNR).

## Measured — the acquisition floor (how deep sync holds)

`scripts/run_acquisition_floor.py`. The full-chain monkey (spread data + real
turbo equalizer) closes at negative SNR@4kHz with real sync, but the *acquisition
preamble is unspread*, so it sets its own depth limit. The repeated-preamble
Schmidl-Cox estimator gains as √(preamble length); sweeping repeat count M vs
SNR@4kHz on the real passband audio (CFO-estimate RMS error, Hz, cfo_true 25 Hz):

| preamble | −6 dB | −10 dB | −14 dB | −18 dB |
|---|---|---|---|---|
| M=16   (256 sym)   | 1.8 | 7.3 | 22.8 | 33.1 |
| M=64   (1024 sym)  | 1.5 | 1.3 | 13.1 | 34.9 |
| M=256  (4096 sym)  | 0.8 | 1.3 | 3.7  | 9.4  |
| M=1024 (16384 sym) | 0.3 | 1.1 | 2.5  | 5.4  |

The default 256-symbol preamble holds CFO sync to ≈ −6 dB; a few-thousand-symbol
preamble reaches −14…−18 dB. So **the deep-SNR sync gap is a bounded preamble-
length choice, not a fundamental barrier** — the same shape as the equalizer/
estimation result (the −20 dB "wall" was recoverable loss). A residual CFO of a
few Hz remains at the deepest points, more than the decision-directed tracker
absorbs; a **data-aided fine-CFO stage** (after despreading, where the full
processing gain is available) is the floor-mode design follow-on.

**Open design decision (flagged, not resolved):** the floor-mode preamble length
and whether to add a spread/data-aided fine-CFO stage is a waveform-design call —
it trades acquisition depth against overhead and depends on the target floor-mode
rate. Quantified here; the number should be picked with the user, not silently.

## Floor mode → real passband audio — done

The deep-SNR **floor mode** now has its own real-audio chain too
(`modem/fsk_passband.py`), the analogue of `passband.py` for the non-coherent
waveform. It is simpler than the BPSK passband: FSK tones are already audio-band
sinusoids, so TX is just `√2·Re(tones)` (a real multi-tone burst) and RX is
energy detection of the real audio against the complex tone bank (no RRC, no
up/down-conversion; the negative-frequency image averages to zero over a symbol).
The real/complex power+noise bookkeeping (√2 TX boost + the `snr.py` real-audio
noise convention) keeps the per-symbol SNR at a given SNR@4kHz identical to the
complex sim, so the deep floor is preserved on real audio:
`scripts/run_fsk_passband_validation.py` gives **3 bps error-free at −20 dB @ 4 kHz
on AWGN/stable/flutter at the real 48 kHz sound-card rate**, SNR@4kHz reading back
accurately (injected +6 → measured +6.07). Symbol timing is assumed known (as
`passband.py` was before acquisition); floor-mode acquisition (next) closes that.

## Floor-mode acquisition — done (spectrogram timing + CFO)

`modem/fsk_acquisition.py` + `modem/floor_otalink.py`. Schmidl-Cox (the turbo
mode's acquisition) is the **wrong tool** for the floor mode: its CFO range is
`fs/(2·Ls_samples)`, and floor-mode symbols are long (low baud for processing gain,
sps ≈ fs/12), so an 8-symbol preamble gives a ±0.75 Hz range — useless against two
radios' tens-of-Hz offset. Instead, the floor mode acquires the way weak-signal FSK
actually does (FT8/WSPR): a known **tone preamble** and a joint **2-D
(timing × CFO) spectrogram correlation**. A CFO shifts every tone equally, so a fine
frequency grid resolves it directly (no phase-unwrap range limit), and the preamble
length gives the processing gain to find the pattern *below the noise floor* (where
energy-onset detection is blind). The correlation is **energy-normalized** (a
*fraction* of window energy in the pattern tones) so a deep fade — lots of energy,
wrong pattern — cannot win a spurious peak; a parabolic refine takes CFO sub-grid
(needed: a 5 Hz residual costs ~2.6 dB/symbol at baud 12). No fine PN-timing stage
and no clock tracker — non-coherent detection tolerates fraction-of-a-symbol timing.

`FloorOTALink` is the floor analogue of `OTALink`: transmit → real audio with the
preamble folded in; receive → analytic signal → acquire → de-rotate by −CFO →
`FloorLink` decode. Validated (`scripts/run_floor_ota_validation.py`): the floor
mode **self-acquires (timing + CFO) and decodes over real audio with a real ±40 Hz
dial offset on 10 Hz flutter**, CFO recovered to a few Hz. Honest cost: acquisition +
CFO residual cost the genie floor **~2–3 dB**, so the over-the-air usable point is
≈ −17/−18 dB at moderate FER (an ARQ operating point — retransmit), and the error-free
−20 dB genie floor is heavily retransmitted over the air. Closing that gap (a longer
preamble for robust acquisition below −18, a finer CFO refine) is future tuning; the
reverse-link/ARQ layer (next) is what turns the moderate FER into reliable delivery.
Both PHY families are now self-synchronizing over the air.

## Done — deep-SNR acquisition for the TURBO mode (tone preamble + fine-CFO)

`modem/turbo_robust_acq.py` (`RobustAcqOTALink`), `scripts/run_turbo_robust_acq_validation.py`,
plus a fine-CFO refinement folded into `OTALink` itself. Answers "how deep can the
*coherent* turbo mode's sync go over audio, and what actually limits it?"

**The wall was acquisition, then residual CFO — not the decoder.** OTALink acquires
with Schmidl-Cox on a repeated BPSK preamble, whose normalized metric stops finding
the preamble below ~−5 dB SNR@4kHz — so the turbo link was *acquisition*-limited
before it was decode-limited. Porting the floor mode's **tone-preamble acquisition**
(the 2-D timing×CFO energy-spectrogram correlation of `modem/fsk_acquisition.py`)
onto the turbo frame removes that wall cleanly: measured over the real 48 kHz chain,
the tone preamble recovers timing + CFO **2/2 at −6 and −14 dB where Schmidl-Cox gets
0/2**.

**But acquisition alone did not close the decode** — a second, subtler barrier
surfaced. A genie isolation (real acquisition, then swap in genie CFO vs genie
timing) showed a **+49-sample timing error is harmless** (the equalizer absorbs it as
channel phase) but a **0.15 Hz residual CFO kills the decode** that closes at 0.01 Hz.
Coherent turbo with spreading needs the CFO an order of magnitude tighter than the
tone preamble (or Schmidl-Cox) delivers, because a spread frame is R symbols long and
the residual phase accumulates across all of it. The fix is a **fine-CFO refinement**
from the frame's own known (preamble + pilot) symbols: grid-search the residual that
maximizes the coherent sum over the known symbols — a full-frame baseline resolves it
to <0.1 Hz. This is a general OTALink improvement (a Schmidl-Cox-only run went from
0/6 to 3/6 at +8 dB with it), so it lives in `OTALink._refine_cfo` (config
`fine_cfo=True`) and both front-ends use it. Chain: tone preamble (coarse timing +
CFO) → wide PN fine-timing → fine-CFO → turbo decode.

**With sync solved, turbo's depth over audio is set by its equalizer/estimator, not
acquisition** (1 ms echo, stable, dial-offset CFO): spread-8 (~100 bps) closes **6/6
at +6 dB, ~2/6 at +2, 0 at −2**; spread-32 (~27 bps) reaches **~−2 dB**. The
depth-vs-spread trade is real but shallower than the idealized symbol-rate monkey
sweep (which reached −15 at R=32) — low-SNR channel estimation over the real audio
chain costs implementation margin. And over the **8.8 ms** delay spread the turbo
decode fails even at +6 dB *regardless of sync* — that is the CSI-bootstrap /
long-ISI wall the non-coherent floor mode exists for (docs/archive/floor_mode_rethink.md), not
an acquisition problem. Net: this removes the acquisition wall so the coherent mode's
real (equalizer-limited) depth is what shows over the air — it does not move the
−20 dB / fast-fading floor, which stays the floor mode's job. 208 unit tests pass.

## Next — the rest of the bridge

1. **Radio control**: hamlib CAT for both rigs (FTX-1F Yaesu CAT; TX-500 via
   Digirig, Kenwood-like), PTT via CAT/Digirig, a key→play→record→unkey daemon.

The pure-DSP bridge blocks are now all in place and sim-validated — the full
chain (framing → real audio → CFO/timing/clock/SNR acquisition → turbo decode)
runs end to end. What remains (item 1) is the hardware I/O layer: a Phase 3-style
radio-control daemon, the first code that actually touches a serial port and a
sound card.
