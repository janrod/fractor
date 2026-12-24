# QRM / co-channel carrier — in-session survivability of the coherent stack (WS5.5)

**Evidence class:** `sim` (`channel_sim` AWGN + `carrier()` overlay, own-acquisition — never genie).
**Date:** 2026-08-30. Harness: `scripts/run_qrm_bench.py` (`results/qrm_bench.json`).

## The question

WS5.5's acceptance (`todo_from_review_2026-08-29.md`): *"co-channel carrier at 0 dB SIR
survivable in-session (the measured excision result, now through the full stack)."* A standalone
result already exists (`docs/archive/adversarial_review.md`): frequency-domain excision moves the
single-carrier cliff from ~+6 dB SIR to ~0 dB SIR. But it was measured on `TurboLink` (the
BPSK-family link) in isolation. This bench asks what the **deployable coherent stack** does
end-to-end, because that path is not the one the standalone result measured.

## What the deployable coherent path actually carries

- **Frame-level `excise_narrowband`** (`modem/excision.py`) is wired only into `TurboLink`
  (`modem/turbo_link.py:527`). The coherent ladder rungs the deployable flies use **`QAMTurboLink`**
  (via `build_qam_link`), whose `QAMTurboConfig` has **no `excise_qrm` field** and whose
  `demodulate` does **no frame-level excision**. So the standalone excision result does not apply
  to the coherent ladder as shipped.
- **Acquisition-stage tone-subtraction** (`modem/otalink._subtract_tones`, in the CFAR gate) **is**
  reachable — every coherent rung acquires through `OTALink`. Measured 20/20 CONNECT at C/S ±10 dB
  (`prd_acquisition_gate.md`). It defends *detection*, ahead of the turbo equalizer.

## Measurement — the coherent carrier cliff (50 seeds, SNR@4k +10, carrier @ 1500 Hz)

FER (frame decoded AND bit-exact); SIR = −C/S.

| rung | SIR +9 | SIR +6 | SIR +3 | **SIR 0** | SIR −3 |
|------|--------|--------|--------|-----------|--------|
| 8 `turbo-bpsk-803bps` | 0.00 | 0.00 | 0.00 | **0.40** | 1.00 |
| 7 `turbo-qpsk-1523bps` | 0.00 | 0.00 | 0.00 | **1.00** | 1.00 |

## Verdict — 0 dB SIR is NOT survivable on the shipped coherent path

The coherent stack is clean to **+3 dB SIR** and breaks at **0 dB SIR** (rung 8 at 40% FER, rung 7
total). This is essentially the "raw single-carrier tolerates ~+6 dB SIR" standalone cliff: the
acquisition-stage tone-subtraction restores CONNECT *detection* under a carrier, but it does not
rescue frame *decode* at 0 dB SIR — the carrier is still in the equalizer input at decode time,
and `QAMTurboLink` has no frame-level notch. **WS5.5's 0 dB SIR acceptance is unmet as shipped.**

## The gated proposal (owner decision — NOT merged on this session's judgment)

Reaching 0 dB SIR in-session on the coherent ladder means porting the measured frame-level
`excise_narrowband` into `QAMTurboLink.demodulate` (the same FFT bin-nulling that took `TurboLink`
from +6 → 0 dB SIR standalone), behind an off-by-default `excise_qrm` config — additive and
receiver-only, but a **PHY receive-path change**, so it is design-touching and gated
(`CLAUDE.md`: Research→Solution→Review→Gate→Code). The Research step is this measurement.

- **Baseline copied:** the shipped `excise_narrowband` result on `TurboLink` (+6 → 0 dB SIR, zero
  cost to a clean channel).
- **Improvement:** make it reachable on the coherent ladder, which is where the deployable's
  goodput lives — today only the off-ladder BPSK link has it.
- **Cost / risk to name:** a per-frame FFT bin-null ahead of the QAM equalizer could clip a
  wanted subcarrier on the higher constellations (16-QAM); the `max_frac=0.2` cap bounds it but
  the QAM path was never measured with it. Gate needs a clean-channel no-regression leg on the
  full coherent ladder (not just BPSK) before it merges.
- **Deferred either way:** the station `--excise-qrm` CLI flag lives in `station_v0_03.py` (the
  Hamlib track) — not touched here.

**What is proven, and shippable now:** the acquisition-stage carrier defense (`_subtract_tones`,
C/S ±10 dB) is reachable and measured on the coherent path; a co-channel carrier no longer blinds
CONNECT. Frame delivery under a *strong* (≤+3 dB SIR) carrier is the open item above.
