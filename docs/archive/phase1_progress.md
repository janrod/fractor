# Phase 1 — Baseline serial-tone modem: progress memo

Status: **baseline built and behaving correctly**, several Phase 1 sub-tasks
deliberately deferred (listed below). This is a checkpoint, **not** a go/no-go
gate — the project's actual gate is Phase 2's SNR breakpoint curve
(docs/design.md §7 Phase 2.6).

> Process note: Phase 0 acceptance was met (docs/archive/phase0_validation.md) and this
> Phase 1 work was carried forward under a "go as far as you can" mandate. Two
> things genuinely want a human decision before going further: the MIL-STD
> acceptance scope call (below) and the Phase 2 open questions (LDPC
> rate/blocklength, interleaver depth — CLAUDE.md). Flagged, not silently
> resolved.

## What Phase 1 delivers

A single-carrier serial-tone BPSK modem in the MIL-STD-188-110 / STANAG-4285
*style* (docs/design.md §4.2, §7 Phase 1):

| Component | Module |
|---|---|
| RLS decision-feedback equalizer | `modem/rls_dfe.py` |
| Serial-tone framing (preamble + midambles + postamble flush) + RLS-DFE | `modem/serial_tone.py` |
| RRC / matched-filter front end (extended from Phase 0) | `modem/reference_bpsk.py` |
| Phase 1 validation runner | `scripts/run_phase1_validation.py` |

The frame carries ~50% training (a leading PN preamble plus periodic PN
midambles), which is what keeps the RLS-DFE locked onto a channel that is moving
under it — the serial-tone design's core tactic (docs/design.md §4.2, "roughly
half the transmitted symbols are training").

Run it:

```bash
python scripts/run_phase1_validation.py   # curves -> results/phase1_*.png
python -m pytest modem                     # modem unit tests
```

## Results (representative; regenerate with the script)

**AWGN** — the equalizer must not wreck a benign channel. Data BER tracks BPSK
theory with a small misadjustment penalty (~1–2 dB at low SNR) from the 29
adaptive taps and the forgetting factor:

| Eb/N0 | data BER | BPSK theory |
|---:|---:|---:|
| 4 | 1.8e-2 | 1.25e-2 |
| 8 | 7e-4 | 1.9e-4 |
| 12 | ~0 | 9e-9 |

**CCIR moderate / poor** — the RLS-DFE resolves the multipath that floors a
memoryless slicer. Data BER (RLS-DFE) vs the genie-phase memoryless floor:

| Eb/N0 | moderate DFE | poor DFE | poor floor |
|---:|---:|---:|---:|
| 4 | 7e-2 | 1.2e-1 | 2.0e-1 |
| 8 | 2.5e-2 | 5.7e-2 | 1.7e-1 |
| 12 | 9e-3 | 2.5e-2 | 1.1e-1 |
| 16 | 1.9e-3 | 1.6e-2 | 1.1e-1 |

The DFE curves descend with SNR while the memoryless floor stays flat — the
whole point of equalization. The residual gap to AWGN theory is the
hard-decision / multipath penalty that Phase 2 (soft output + LDPC +
interleaving) is meant to close.

**RLS vs LMS on fading** (2 ms delay, data BER @14 dB) — the concrete
justification for RLS over LMS (docs/design.md §4.2):

| Doppler | RLS-DFE | LMS-DFE (preamble only) |
|---:|---:|---:|
| 1 Hz | 8e-3 | 0.35 |
| 2 Hz | 1.3e-2 | 0.50 |
| 5 Hz | 6e-2 | 0.50 |
| 10 Hz | 1.2e-1 | 0.50 |

RLS tracks and degrades gracefully with Doppler; LMS (which cannot follow the
fade rate off a one-shot preamble) collapses to chance.

### The forgetting-factor trade-off (a real design knob)

`lam` controls the tracking/misadjustment balance and is not one-size-fits-all:

- `lam = 1.0` (growing memory): matches AWGN theory exactly, **cannot track** a
  fading channel.
- `lam ≈ 0.97`: tracks fast fading well, costs ~3–4 dB on a benign channel.
- `lam = 0.995` (the modem default): a sane single-mode compromise.

Choosing `lam` (and tap counts, training density) per channel condition is
really the **speed-level table** decision (docs/design.md §7 Phase 4.2) — noted
here so it isn't mistaken for a fixed constant.

## Deliberately deferred / not done in Phase 1

- **Bit-exact MIL-STD-188-110A compliance + its published BER curve.** This is a
  *style*-compatible serial-tone modem, not the standard's exact waveform
  (training patterns, symbol rate, interleaver differ). The published-curve
  match (design.md §7 Phase 1.5) needs the standard document; still open — this
  is the same scope call flagged in docs/archive/phase0_validation.md.
- **Symbol-timing and carrier-frequency-offset acquisition** (design.md §7 Phase
  1.3). The offline baseline assumes TX/RX share a clock. Preamble-based frame
  sync + CFO estimation is the natural next step.
- **C port + bit-exact cross-check** (design.md §7 Phase 1.6). Not started;
  premature before the algorithm is frozen.
- **Higher-order modulation** (QPSK/8-PSK/16-QAM, design.md §7 Phase 1.1). BPSK
  only so far.

## Next gate

Phase 2 (design.md §7 Phase 2) is the real go/no-go: convert this RLS-DFE to
soft-output (LLRs), couple to an LDPC decoder, iterate extrinsic information
(turbo equalization), add Doppler-matched interleaving, and sweep SNR toward
−20 dB to produce the breakpoint curve. **Its key parameters (LDPC
rate/blocklength, Codec2-decoder reuse, interleaver depth) are open questions in
CLAUDE.md that should be decided with the user before starting** — they are not
Phase 1 details to resolve unilaterally.
