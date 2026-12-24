# The detected ACK keys ~6.8 dB below the robust frames it stands in for (2026-12-03, `sim` + `RF-bench`)

Found tracing the morning's bench ([`yr_refly_2026-12-03.md`](yr_refly_2026-12-03.md)). An instrument finding, not a
fix: the remedy changes what a deep station keys, so it is the owner's.

## On air

s366 (Yr v10, FTX-1F initiating, IC-7300 answering; the in-session path -15 to -19 dB@4k). The answering IC keyed 16
answers into the initiator's 26 windows:

| answer | keyed | heard by the initiator |
|---|---|---|
| robust control (rung 5 CONNECT_ACK, rung 6 KEEPALIVE) | 9 | **9**, at -16.9 to -19.2 dB |
| detected ACK (24576 chips, 12.3 s, the -20 dB design point) | 7 | **0** |

Each missed ACK cost a re-send round. The live receiver's replay (`scripts/fd_replay.py`) reproduces both a decoded
window (4) and a missed one (5). A brute-force scan of the code over the 7 missed windows, searching the first 4 s,
peaks at a statistic of 470-492 (z 4.4-5.5 over the Gamma(384) noise mean). Two windows with no ACK keyed (3 and 10)
peak at z 4.1-4.3, so the code is at most barely present. At its -20 dB design point it would clear the 505 threshold
with probability >= 0.99. The other sessions: heard 5 of 5 on s365 (-12 to -15 dB), 2 of 8 on s367 (-13 to -23 dB), 5
of 6 on s368 (most after the path rose to -9 dB).

## Why: the keyed power

With no drive set (`cap_natural_drive`, this bench's IC-7300), each waveform as keyed:

| waveform | peak | PAPR | mean power |
|---|---|---|---|
| robust rungs 5, 6, 14 (FSK) | 0.450 (the cap) | 3.0 dB | -9.8 to -9.9 dB |
| coherent rung 3 | 0.315 (natural) | 6.8 dB | -16.6 dB |
| detected ACK, every length | 0.318 (natural) | 6.9 dB | -16.6 dB |

`arq.link.AdaptiveLink.transmit` sizes the ACK as `chips_for_floor(route rung's floor)`: as if it arrived at the SNR of
the robust control frame it replaces. It arrives about 6.8 dB lower in the audio. At its route rung's floor it sits
outside its own design point on every robust route:

| route rung | floor | ACK keyed | ACK at the floor | design point |
|---|---|---|---|---|
| 4 | -12.2 | 8192 | -18.9 | -15 |
| 5 | -18.1 | 24576 | -24.9 | -20 |
| 6 | -22.7 | 24576 | -29.5 | -20 |
| 7 | -11.2 | 8192 | -17.9 | -15 |
| 9 | -7.2 | 4096 | -14.2 | -10 |
| 14 | -14.4 | 8192 | -21.0 | -15 |

Coherent routes are covered (the ACK and the coherent frames key at the same natural peak). On air the gap is set by
each rig's ALC as well. The FTX-1F's ALC leaves its floor at an audio peak of 0.22, so its 0.45 robust frames are
compressed and its ACKs (keyed at the calibrated 0.15) are not. A power-subtraction measurement of the received
levels could not resolve signals this far below the noise (the noise reference's spread equals the signal), so the
on-air gap is bounded, not measured. The ACK arrived below about -20 dB while the frames on the same path read -17 to
-19 dB.

## The simulators miss it

Both normalise each key-down to the scheduled SNR whatever its drive: `arq.wallclock_sim` calibrates a window's
noise off its own active power, and `stacksim.medium` scales every `play()` to `P_REF`. So every simulated detected
ACK arrived at the frames' SNR, about 6.8 dB better than on air, and the deep-path stack-sim results since the detected
ACK went default-on priced it so (P5's real time, 2w, 2x). The same normalisation hides the robust/coherent family gap
at natural drive (6.7 dB against rung 3, where `cap_natural_drive`'s docstring says 1.5 dB), which bears on any
cross-family rate decision made from one family's measured SNR; not traced here.

## Options (the owner's)

1. Size the ACK by the SNR it arrives at: `chips_for_floor(route floor - keyed gap)`, and key the coded robust control
   frame where no design point covers it (rungs 5, 6 and 14 at their floors). No wire change; at depth the answer
   becomes the robust KEEPALIVE that s366 heard 9 of 9 times, 46-52 s against 12.7 s.
2. Key the ACK at the robust family's peak (0.45 against 0.318, +3.0 dB), leaving the 3.9 dB PAPR difference to (1).
   An emission question: the ACK is the coherent family's passband at the top of its measured peak range (G2,
   RF-bench).
3. Model drive in both simulators (a station-relative reference instead of per-key-down normalisation), so the sims
   price the ACK and the family gap as the air does. An instrument fix, a precondition for measuring (1) or (2).

## Correction and a second cause (2026-12-03, 16:05)

Added the same day, tracing before building option 3; the sections above stand as written.

- **The gap is not new.** It was measured on 2026-10-18 (6.9 dB on the natural drive, ~1.8 dB with `--tx-peak`,
  [`dack_trace_2026-10-18.md`](dack_trace_2026-10-18.md), LESSONS "An SNR label belongs to one waveform"). On AWGN
  then, sizing alone did not bind: with the search widened, the 8192-chip ACK was heard 18 of 19 at 5 dB under its
  design point, and timing (replies landing past the 3 s search) was the fault fixed.
- **The simulator line above is wrong in part.** `arq.wallclock_sim`'s streaming capture keys every emission as the
  station drives it, against a band floor referenced to the first burst on the medium (the 2026-10-18 record's
  arms ran there); its blocking and robust captures normalise per window. Protosim prices every rung at the label
  and draws a detected ACK's fate from its route rung's FER. Stack-sim normalises every `play()`.
- **Timing is ruled out on s366.** By the two stations' wall clocks the 7 codes were keyed 0.3-1.1 s into the
  initiator's windows, inside the 3 s search.
- **A second cause: the rig offset is never taken out on a robust route (BACKLOG 2ac).** The detector de-rotates by
  `last_cfo_hz` (2026-11-21), which only a DATA decode set. s366's initiator heard only robust control, so none of its
  26 windows measured an offset; the path was 12.5 Hz (the responder's DATA decodes: 12.2-14.2 Hz). On AWGN the
  24576-chip code then loses about 3 dB (`sim`, 6 trials a point, the 4 s search; z is the statistic over noise):

  | arrival dB@4k | 0 Hz | 12.5 Hz |
  |---|---|---|
  | -22 | 6/6, z 13.1 | 4/6, z 6.6 |
  | -24 | 5/6, z 9.5 | 2/6, z 6.1 |
  | -26 | | 0/6, z 4.7 |

  s366's missed windows peaked at z 4.4-5.5: at 12.5 Hz an arrival of -25 dB or lower, against robust frames read at
  -17 to -19 dB, so a gap of at least ~6 dB, consistent with the 6.8 dB computed above.

So s366's 0 of 7 has two causes, the drive gap and the unrotated offset. 2ac is a defect fix (on
`fix/dack-robust-cfo`); the drive gap's remedy stays the owner's ordering (model drive in the simulators, then size
by the arrival SNR through the gate).
