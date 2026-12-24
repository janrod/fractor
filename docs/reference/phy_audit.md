# PHY family audit (2026-08-27)

Every waveform in the tree, what it is for, what proves it, and whether it should still
exist. Point-in-time; numbers link to [`RESULTS.md`](../RESULTS.md), which owns them.

## What counts as a family

A **family** carries a payload end to end: modulate → channel → demodulate. Seven qualify.
Everything else in `modem/` is a *component* (equalizer, acquisition, passband wrapper,
estimator) and is audited separately at the bottom.

## The seven

| # | Family | Role today | Best evidence | Verdict |
|---|---|---|---|---|
| 1 | **`QAMTurboLink`** (`turbo_qam`, 365 ln, 18 tests) | **The PHY.** Ladder rungs 0–8, QPSK→64-QAM on the MMSE soft-IC turbo equalizer | **`SSB-chain`** — whole ladder incl. 64-QAM r2/3 bit-exact through a real TX-500; and `RF-bench` radiated to 64-QAM r3/4 | **Keep. This is the project.** Strongest evidence chain in the tree: `sim` → `passband-sim` → `sound-card` → `RF-bench` → `SSB-chain`. Only a real ionospheric path is untested. |
| 2 | **`TurboLink`** (`turbo_link`, 739 ln, 9 tests) | BPSK + direct-sequence spreading, beachhead bootstrap, BEM/Kalman/Wiener trackers. **No production role since v0.03** | `real-radio-OTA` — flew the first two-radio contact | **Demote to research.** Largest module in `modem/`, and the deep-SNR machinery it exists for is served on the ladder by the floor mode instead. Keep for the fast-fading research line; do not grow it. |
| 3 | **`FloorLink`** (`floor_link`, 136 ln, 4 tests) | Ladder rungs 9–15: LDPC-1/2 + interleaved repetition + non-coherent M-FSK | `RF-bench` bit-exact; `passband-sim` error-free at −20/−21 dB | **Keep, but it cannot be used live.** 162–5184 s per frame, so `session_rungs()` excludes every rung. It is the deep-SNR answer and the live link has no access to it. |
| 4 | **`ConvFloorLink`** (`conv_floor_link`, 144 ln, 6 tests) | K=15 convolutional + BFSK — the −28/−29/−30 dB ladder | `passband-sim`, FER 0/48 with Wilson CIs | **Orphan — the most important finding here.** See below. |
| 5 | **`NoncoherentFSK`** (`fsk_floor`, 213 ln, 8 tests) | The tone waveform under families 3 and 4 | via 3/4 | **Keep** — a component in family clothing. |
| 6 | **`SerialToneModem`** (`serial_tone`, 218 ln, 5 tests) | Phase-1 MIL-STD-188-110/STANAG-4285-style baseline: RLS-DFE + midambles | `sim` | **Archive candidate.** It did its job — gave the bench a known-style modem to validate against — and turbo superseded it. Zero production path. |
| 7 | **`BPSKModem`** (`reference_bpsk`, 171 ln, 7 tests) | Phase-0 validation stub: BER vs closed-form theory | `sim` vs `0.5·erfc(√(Eb/N0))` | **Keep.** Small, and it is the only thing that checks the channel bench against analysis. |

Plus one that never became a family:

| | **`ControlLink`** (`control_link`, 167 ln, **0 own tests**) | Cheap-ACK waveform, K=15 conv BPSK | Airtime 13.5% of a data burst — in the prior-art band | **Dead as built.** Needs ≈+6 dB where a data block closes at −4 dB: a ~10 dB gap, and losing an ACK costs a whole burst, so control must be *more* robust than data, not ten decibels less. Tested only indirectly via `arq/tests/test_control_frame.py`. |

## Findings

### 1. The −30 dB deep floor is unreachable from the deployable

`RESULTS.md` line 54 claims a deep-floor ladder at **−28 / −29 / −30 dB**, produced by
`ConvFloorLink`. **`ConvFloorLink` is not on the rate ladder.** Every floor rung builds
`FloorLink` via `_floor(m, repeat)` → `FloorLinkConfig`; nothing constructs a
`ConvFloorLinkConfig` outside its own tests and three bench scripts.

So the deepest operating point Fractor can actually *transmit* is **floor-0.19bps at −26 dB**,
not −30. The claim is true and the code is tested — it simply has no path to the air. Either
put the conv rungs on the ladder or mark the −30 dB result as a bench capability rather than a
system capability.

### 2. The fast-fading hole, sharpened

Every coherent rung declares `regimes={"slow"}`; only the floor rungs carry `"fast"`. The floor
rungs are unkeyable for live ARQ. Therefore **the only fast-fading-capable waveform in the
system is one a live session cannot use.** Families 3 and 4 exist precisely for that regime and
neither is reachable from `AdaptiveLink`. This is the single largest architectural gap.

### 3. Evidence is inverted against risk

The QAM ladder — the easy regime, good SNR, slow paths — carries five evidence classes up to a
real SSB transceiver. The floor mode — the hard regime, the thing that would justify the
"−20 dB like PACTOR-4" claim — has `passband-sim` plus one `RF-bench` bit-exact point, and
`ConvFloorLink` has no hardware evidence at all. The best-proven part of the system is the part
least likely to fail.

### 4. Dead weight

`serial_tone` + `lms_dfe` + `rls_dfe` = 483 lines, 12 tests, zero production path. They are
complete Phase-1 deliverables, not defects — but they should be labelled as finished rather
than read as live options. `ControlLink` is 167 lines with no tests of its own and a measured
10 dB shortfall.

### 5. `TurboLink` is now the largest module with no production role

739 lines carrying spreading, the beachhead bootstrap and three channel estimators
(BEM / Kalman / Wiener) — machinery for the deep-SNR fast-fading edge that the ladder answers
with the floor mode instead. Since v0.03 the station does not use it. It remains the waveform
that made the first two-radio contact, so it is history worth keeping; it is not a thing to
extend.

## Components (not families)

| Module | Role | Note |
|---|---|---|
| `turbo_eq` / `turbo_eq_fs` | MMSE soft-IC equalizer, symbol-spaced and T/2 | The core of the bet. `_fs` is signature-compatible, which is why T/2 is receiver-only. |
| `otalink` / `floor_otalink` | Passband + acquisition wrappers | `otalink` is the most-imported module in the tree (48). |
| `passband` / `fsk_passband` | RRC + up/downconversion | |
| `acquisition` / `fsk_acquisition` | Schmidl-Cox and tone acquisition | |
| `turbo_robust_acq` | Floor-mode tone preamble on a turbo frame, for acquisition below ~−5 dB | **Bench-only** — no `arq`/`radio`/station path. A real capability that is not wired in. |
| `channel_est`, `doppler`, `excision`, `robust_mode`, `snr`, `spectrum`, `constellation` | Estimators and utilities | `doppler` now reachable from both links via `channel_snapshots`. |
| `lms_dfe` / `rls_dfe` | Phase-1 non-iterative DFE baselines | Complete; superseded by turbo. |

## Recommended actions, ranked

1. **Decide `ConvFloorLink`'s fate** — put it on the ladder, or restate the −30 dB claim as a
   bench capability. Right now `RESULTS.md` reads as a system claim.
2. **Close the fast-fading hole** — it needs an operating point that is both fast-capable and
   keyable. That is a design task, not a config change.
3. **Wire or retire `turbo_robust_acq`** — deep-SNR acquisition that exists and is unused.
4. **Retire `ControlLink`** with a superseded banner, or give it tests and a plan.
5. **Label the Phase-1 baselines complete** (`serial_tone`, `lms_dfe`, `rls_dfe`) so they are
   not mistaken for options.

## Method note — how this audit's own first draft was wrong

The first pass of this audit stated that "QAM has never been through a real SSB transceiver".
That was **false**: `RESULTS.md` §"Real-radio SSB chain (E2)" records the whole coherent ladder
including 64-QAM r2/3 bit-exact through a TX-500, a decode floor equal to the sim floor, and a
real weak-signal breakpoint at ≈−5 dB.

The error came from searching `bench_results/*.md` for radio model names instead of reading
`RESULTS.md` top to bottom. E2's results live only in `RESULTS.md` and have no companion
narrative file, so a grep over the narrative missed them. The same mistake had already been
made once in the same session about the sound-card bench, in the same direction: understating
what was proven.

The lesson is not "grep harder". It is that **`RESULTS.md` is the designated single source of
truth for claims, and it only works if it is read first, in full.** An audit that searches
around the source of truth will reliably rediscover the sprawl it was meant to remove.
