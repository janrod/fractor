# Modelled drive in the three simulators, the detected ACK's station-gate curve, and DS3 (2026-12-03/04, `sim` + `stack-sim`)

Instrument record for BACKLOG 2aa (owner 2026-12-03: model drive in the simulators first, then size the ACK by its
arrival SNR through the gate). Branch `research/drive-model` (head `df65174f`), unmerged; defaults unchanged
everywhere, a run asks for `keyed` and names its reference. The design it serves:
[`prd_dack_sizing_2026-12-03.md`](../reference/prd_dack_sizing_2026-12-03.md). The finding:
[`dack_drive_gap_2026-12-03.md`](dack_drive_gap_2026-12-03.md).

## What each family keys at

With no drive set, at the card's 48 kHz, mean power over the keyed samples (`arq.phy.KEYED_POWER_*`, pinned by
`test_keyed_reference_powers_match_the_modulator`):

| waveform | mean power | vs rung 3 |
|---|---|---|
| coherent rungs 0-3, 10-13, 15 | 0.0206-0.0222 | -0.31 to +0.01 dB |
| detected ACK, every length | 0.0207-0.0222 | -0.29 to +0.02 dB |
| robust rungs 4-9, 14 | 0.1014-0.1024 | +6.62 to +6.66 dB |

## The three simulators

| simulator | shipped | `keyed` |
|---|---|---|
| stack-sim (`run.py --drive keyed --snr-ref anchor\|robust`) | each `play()` normalised to `P_REF`; stations keyed `--tx-peak 0.066` | one gain per station; stations key the shipped natural drive (`--no-calibrate-drive`, no `--tx-peak`); each play's offset logged, `drive_off_reference` logged for a play more than 1.5 dB from both families |
| wall-clock sim (`RadioChannel(drive="keyed")`) | blocking capture: noise off each window's active power; streaming floor: the first burst | noise from the named family's keyed power in every capture and both floors |
| protosim (`Scenario(drive="keyed")`) | every token at the label; a detected ACK's fate from its route rung's FER | each token at its family's offset; a detected ACK from the station-gate curve (`arq.dack_curve`) |

Two harness gaps found on the way: stack-sim's stations keyed one peak for every waveform (`--tx-peak 0.066`, a 3.9 dB
family gap where the shipped drive keys 6.6 dB), which the bench and the deployable never do; and the first keyed DS3
batch (stopped void at ~22:33, before any number was read) ran on that drive, every play 16.7 dB under the label.

## The station gate's curve

`scripts/run_dack_station_curve.py`, `arq.link.DackPhy.detect` as the station runs it (every length, P(fa) 1e-3 a
window over the 3 s search), 40 trials a point, the code 0.3-1.2 s into the window, 0 false detections in 400
noise-only windows; rows in `arq.dack_curve` (offset removed). By its reading rule, written before the run:

- **every design point holds through the station's gate** on ccir_moderate: 256 chips 40/40 at 0 dB, 1024 40/40 at -5,
  4096 40/40 at -10, 8192 39/40 at -15, 24576 39/40 at -20;
- **the unremoved 12.5 Hz offset (BACKLOG 2ac) costs about 3 dB** on the long codes: 24576 chips at -20 dB on moderate
  39/40 removed, 24/40 raw; on AWGN at -24 dB 39/40 against 4/40;
- **s366 reconciles**: robust frames at -17 to -19 dB put the ACK at about -23.6 to -25.6 dB; raw, AWGN, that is 0-4
  of 40, against 0 of 7 heard on air.

## DS3: does the modelled harness reproduce the bench?

Registered before the runs (`~/fractor-bench-data/2026-12-03_drive/ds3b.zsh`): lockstep stack-sim, AWGN, 3000 B,
`--drift-cfo-hz 12.5`, seeds 1-3, `main`'s station code; fires if K18 hears half or more of the detected ACKs keyed, or
K13 fewer than three in four.

| cell | detected ACKs heard | delivered bit-exact | session to delivery |
|---|---|---|---|
| K13: keyed, robust label -13 dB | 36 of 36 (1.00) | 3 of 3 | 1095 s each |
| K18: keyed, robust label -18 dB | 124 of 208 (0.60) | 2 of 3 | 11483, 9503 s (s2 ended undelivered) |
| K18F: K18 on `main` + the 2ac fix (`ca710bbb`) | 124 of 208 (0.60), the same counts seed by seed | 1 of 3 (s1 hit the wall-clock cap) | |
| N18: the shipped normalised harness, -18 dB | 232 of 233 (1.00) | 3 of 3 | 9870, 5659, 6441 s |

**DS3 fired by its letter** (K18 0.60, the bar under 0.5); K13 holds. Traced: the simulated initiator measured the rig
offset on a data-path decode of a rung-6 KEEPALIVE (window 5, -12.5 Hz, held in 135 of its 139 windows), so its ACKs met
the gate's offset-removed curve (about 0.74 predicted at the -24.6 dB arrival on AWGN, 0.60 measured). On the bench s366's
initiator decoded the same frame on the robust-control path (`expect_control` true), which records no offset, so it
searched raw; replayed, that window's robust receiver measured -11.6 to -11.9 Hz and the station discarded it (2ac).
K18F confirms it: with the fix the counts are identical, because the simulated session already held the offset. So
the drive model reproduces the gate's physics; the bench's 0 of 7 includes 2ac's raw search, which this cell did not.
By the PRD's wording the harness is not used for DS1 until a DS3 registered against the condition the bench flew
passes; that re-registration is the owner's.

What the modelled harness shows regardless: at a robust label of -18 dB, modelling drive alone takes the detected ACK
from heard 1.00 to 0.60, loses one session in three, and the delivered ones take 1.4x as long as the shipped harness
says (10493 s mean against 7323 s).
