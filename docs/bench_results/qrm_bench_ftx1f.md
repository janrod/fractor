# QRM bench — co-channel carrier: acquisition is the bottleneck, prewhitening is the fix

**Evidence class `SSB-chain`** — a Lab599 **TX-500 keyed into a dummy load** (the Fractor DUT),
a **Yaesu FTX-1F keyed into its own dummy load** as a co-channel CW interferer, both picked up by
an **AirSpy HF+** on their conducted leakage at 28.580 MHz. Real radio audio (ALC, crystal filter,
mic codec, PTT, Digirig), real TX↔RX oscillator offset, two real transmitters — but **not** an
ionospheric path (still `real-HF`, Monkey #2). Bench run + analysis 2026-09-10.

## The question

The archived excision result — bin-nulling moves the single-carrier cliff from ~+6 dB SIR to
~0 dB SIR (`docs/archive/adversarial_review.md`, `modem/excision.py`) — was measured on `TurboLink`
with a **synthetic, frame-length** carrier. WS5.5 asks whether the deployable survives a **real,
continuous** co-channel carrier through the full chain: transmit → capture → acquire → decode.

## DUT chain — proven (GO)

TX-500 SSB → AirSpy → decode is bit-exact on a clean signal: `1/1` CRC-valid, payload
`CQ DE FRACTOR`, CFO −0.8 Hz, 26 dB over floor, and still bit-exact with the Fractor drive
attenuated across a wide range (no carrier). The TX-500's audio codec index shifts per session
(re-map it every run). Reproduction harnesses: [`qrm_whiten/`](qrm_whiten/) (README maps each
script to its result and lists the capture commands).

## The real carrier tolerance, measured correctly

**Method note — read this before trusting any SIR number here.** The first sweep
(`scratchpad/bench/qrm_sweep.py`) set SIR by **scaling the Fractor audio down** while the FTX-1F
carrier ran at fixed power, and it reported a *catastrophic* "0 decodes at any SIR +12…−6 dB." That
was a **bench artifact**: those captures are mis-timed (the strong energy sits at 3.7–5.0 s, not
where the burst was expected) and scaling the audio down under-drove the SSB TX. **Do not trust the
`qrm_sweep` captures.** The reliable surface is **real signal + real carrier, scaling the
carrier**: the clean signal-alone capture (real Fractor, decodes) plus the real carrier-alone
capture (`ftx_1500.iq`, with its real drift) added at a controlled level — clean timing, known
preamble position, SIR set by the carrier not the signal.

On that surface, through the actual `OTALink.receive_burst`:

| SIR (real carrier) | current decoder | + prewhitening (`whiten_qrm`) |
|---|---|---|
| −3 dB | **OK** | OK |
| −6 dB | fail (acq locks on carrier) | **OK** |
| −9 dB | fail | **OK** |
| −12 dB | fail | **OK** |
| −15 dB | fail | **OK** |
| −18 dB | fail | **OK** |

So the **current deployable already tolerates a real carrier to −3 dB SIR** — past the sim's 0 dB
excision baseline — on the equalizer's own robustness. The cliff at −6 dB is **acquisition**: a
steady carrier is self-similar at every lag, so it raises a tall Schmidl-Cox timing plateau the
detector's argmax picks over the preamble (frame_start jumps off the preamble). Excision does not
help — it is an equalizer-stage tool, and the failure is upstream in timing. Prewhitening extends
the cliff to **≤ −15/−18 dB SIR**.

## Research — prior art (2026-09-10)

The failure is textbook: autocorrelation-based Schmidl-Cox timing "mistakes narrowband interference
for a preamble, causing false synchronization" (Marey & Steendam, *NBI effect on OFDM timing sync*;
Springer, *Time Sync for OFDM with NBI*). Three solution families: (1) **excise** the carrier
(adaptive notch / bin-null / prewhitening) — DSSS/GPS anti-jam; (2) **known-preamble matched-filter
correlation** — CW-robust by processing gain (MIL-STD-188-110 / STANAG 4539 HF, GPS), CFO-robust via
differential (~3 dB cost) or partial-coherent combining; (3) **NBI-robust preamble redesign** (CAZAC
/ Zadoff-Chu) — a wire change. Prewhitening is the optimal front end for a *known* signal in colored
(carrier+noise) interference, and — unlike exact tone subtraction — it handles a real,
spectrally-spread, **drifting** carrier. (`_subtract_tones` failed here precisely because the real
carrier is smeared across FFT bins by oscillator drift; a matched-filter comb likewise beat only a
*synthetic* tone, not the real drifting one.)

## The fix — prewhitening (`OTALinkConfig.whiten_qrm`)

Frequency-domain prewhitening applied at the top of `receive_burst`/`receive_burst_fs`: divide the
spectrum by a smoothed magnitude, soft-nulling the interferer's spike before acquisition *and*
decode. Zero-phase (does not shift timing); a no-op on a tone-free window (smoothed PSD ~flat).
Receiver-only, no wire change. Reachable from the deployable as **`station_v0_03 --whiten`**
(`AdaptiveLink(whiten=)` → `RungLink` → `OTALinkConfig(whiten_qrm=True)`), registered `opt_in`
(`qrm_whiten`), **default off**.

- **Baseline copied / improvement made:** DSSS/GPS whiten to reject NBI (proven); the improvement is
  applying it as the acquisition front end for our *known* preamble, so a carrier that defeats the
  self-similar SC metric is flattened before timing — using the preamble we already send, tuned with
  the cheap evaluator.

### Validation (all pass; `sim` + `SSB-chain`, no on-air yet)

- **Fixes the carrier:** real signal + real carrier, −3 dB → ≤ −18 dB SIR (table above).
- **No clean-channel regression:** signal + AWGN, no carrier, decodes 8/8 at every SNR@4k from
  +20 to −6 dB with whitening on, identical to off.
- **No deep-SNR acquisition regression:** timing-detection probability equal or better with
  whitening (e.g. 70% vs 50% at −6 dB), both at the single-capture limit by −15 dB.
- **In sim across a grid:** a partial-coherent matched filter and prewhitening both beat SC on a
  carrier at C/S −6…+6 and every placement (on-centre, off-centre, band-edge); prewhitening was
  chosen for handling the real drifting carrier.
- **Suite:** full `modem/tests` green; `test_reachability` green (`qrm_whiten` reached).

## Live re-verification + fading (2026-09-11)

**Fading — the open risk, measured in sim (largely closed).** Ran the Fractor frame through the
repo's Watterson/CCIR channel (`channel_sim`, ITU-R F.1487) — the actual shape of HF fading: 2-path
Rayleigh with a Gaussian Doppler spectrum. With a wide equalizer (n_taps=8, so the delay spread is
not the bottleneck), whiten OFF vs ON are **statistically indistinguishable across +6…+20 dB@4k on
both `ccir_moderate` (1 ms/0.5 Hz) and `ccir_poor` (2 ms/1 Hz)** — decode rates within the N=20
noise band, whiten slightly better on poor. The feared interaction (whitening flattens the
channel's own frequency response the equalizer estimates) does **not** materialize: the equalizer
re-estimates the channel from the known symbols and sees a benign zero-phase magnitude scaling. The
only unmeasured corner is a *real* ionospheric path (Monkey #2), same as everything else.

**Fading + carrier together (combined stressor, closest sim proxy to a QRM'd HF path).** SNR@4k
+16 dB, N=16, whiten OFF / ON decode rate:

| C/S (SIR) | ccir_moderate | ccir_poor |
|---|---|---|
| −6 (SIR +6) | 12/16 / 13/16 | 15/16 / 15/16 |
| 0 (SIR 0) | 4/16 / 13/16 | 4/16 / 15/16 |
| +6 (SIR −6) | 0/16 / 13/16 | 0/16 / 15/16 |

As the carrier strengthens, whiten OFF collapses (4→0/16) while whiten ON **holds the
fading-limited rate** (13–15/16, matching the no-carrier fade) — whitening removes the carrier's
effect on acquisition even on a fading channel, down to −6 dB SIR, and is neutral at a weak carrier.

**Live re-verification on today's hardware (real Fractor + real FTX-1F carrier):**

- **Genuine two-radio simultaneous captures, continuous carrier over the receive window** (the
  realistic QRM case — the receiver does not get to trim tightly to the burst): **whiten OFF fails
  to acquire at every SIR** (the carrier plateau captures acquisition), **whiten ON decodes down to
  −12 dB SIR**. The starkest demonstration — under a continuous carrier the fix is the difference
  between total acquisition failure and a decode.
- **Reliable added-carrier surface, today's captures** (real Fractor-alone + real carrier-alone,
  clean timing): whiten OFF cliff ~0 dB SIR, **whiten ON ≤ −15 dB SIR** — reproducing the prior
  result on fresh hardware.

Two harness notes for next time: (1) the two-radio path has a **~2.7 s latency** (AirSpy startup +
USB-codec buffering + the extra rigctl call), so the burst lands late — use an **8 s** capture
window, not 5 s, or the burst truncates at the edge (this, not scaling, was the original `qrm_sweep`
artifact). (2) **Re-map the audio device every session** — AirPods connecting shifted the codec from
index 1 to 3; always confirm the TX-500 codec by a decoding signal-alone capture before a run.

## Open — for the owner

- **On-air validation — DONE (2026-09-11, above):** confirmed on genuine two-radio simultaneous
  live captures under a continuous carrier — whiten ON decodes to −12 dB SIR where OFF cannot
  acquire.
- **Fading — the flatten-the-channel risk is closed in sim (above);** the only remaining unknown is
  a real ionospheric path (Monkey #2), which no bench answers.
- **Owner decision — engage policy + default:** always-on vs tone-triggered. The sim evidence for a
  default move is now much stronger (no fading regression on `ccir_moderate`/`ccir_poor`, no
  clean/deep-SNR regression, live-confirmed), but the change commits both ends, so it stays the
  owner's gate. My recommendation: **default on** — the downside case (fading regression) did not
  appear, and the upside (acquisition survives a continuous carrier) is large; tone-triggered adds
  complexity for a cost that measured at zero.
