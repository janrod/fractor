# Bench 2026-12-12 evening: C4'' holds, B1 no verdict under a key-down, L4 and F4 hold

Evidence: `RF-bench`, IC-7300 (the Mac mini) and FTX-1F (the bench-b) into dummy loads at 28.580 MHz, driven from the
laptop (`~/fractor-bench-data/2026-12-12_bench/`, `b.zsh`; every amendment below was appended there before the
session it governs). Rigs on by the owner ~19:05 ("Both rigs up"), off 20:45 (PTT 0, then `set_powerstat 0` on both).

## Tone check (19:10, before any session)

Keyed two-way tone at s494's level (setP5): IC-7300 -> FTX-1F +11.2 dB@4k, FTX-1F -> IC-7300 +9.6 dB@4k. The AirSpy
now sits at the mini (owner, 10:39), so the 19:10 amendment asked for the FTX-1F's tone at >= 30 dB over the AirSpy's
floor before the envelope clause could stand. It read ~35 dB (1500 Hz, 0.1 s blocks; the IC-7300 beside it 71.4 dB).
A first read said "not seen": the script's band edges excluded 1500 Hz exactly.

## C4'' (2t split, BACKLOG A3; [PRD](../reference/prd_capture_ring_2026-12-12.md))

Both stations on `build/2t-capture-only` `9c5e7740`, read back before each session; clauses as registered at 10:20
([split record](capture_ring_split_2026-12-12.md)), re-flown under the 19:10 amendment after the 10:45 unattended run
flew no valid session.

| session | path (dB@4k as the stations read it) | delivered | the mini's capture | overlap |
|---|---|---|---|---|
| s494 strong, FTX-1F initiates, the AirSpy recording | +4.2 to +5.0 both ways | 20480 B bit-exact, 114 s, 0 retx | 9 windows, 0 gaps, 0 overflows | 0.00 s |
| s495 strong, IC-7300 initiates | +4.3 to +5.0 | 20480 B bit-exact, 105 s, 0 retx | 5 windows, 0, 0 | 0.00 s |
| s496 deep (setE, FTXATT 0), IC-7300 initiates | IC->FTX -7.3 to -7.9; FTX->IC -22.0 to -23.9 | 6144 B bit-exact, 800 s, 0 retx | 8 windows, 0, 0 | 0.00 s |
| s497 deep, FTX-1F initiates | FTX->IC below rung 6's reach | none: 4 CONNECTs unheard; void on level | 7 windows, 0, 0 (holds to 0.098 s) | 0.00 s |
| s498 re-fly of s497 (FTX-1F power 1.0) | FTX->IC -6.7; IC->FTX -4.6 to -5.5 | 6144 B bit-exact, 304 s, 0 retx | 9 windows, 0, 0 | 0.00 s |

- **s494's envelope.** On the AirSpy copy every FTX-1F frame (CONNECT, rungs 3 and 13) radiated whole: 0.26–0.39 s
  short of its logged airtime, 0.08–0.28 s late. That is the range `main`'s whole key-downs read on s489. s488's
  failure, by contrast, cut frames 1.2–1.6 s short.
  - The FTX-1F's frames stood 8–12 dB over the wideband floor, so a cut reads as an early end, not as a 10 dB step.
    s488's tail fell more than 14 dB, which this read would still catch.
  - Instrument correction, made after the session: `keydown_envelope.py` first aligned on the drive ramp and locked
    onto the IC-7300's ramp, which runs on the same cadence ~30 dB louder at the AirSpy. Aligning on the logged frames
    (`KD_ALIGN=tx`, 5 of 5 within 0.3 s) gives the read above. The default is unchanged.
- **s497 and s498.** At setE the FTX->IC direction ran ~10 dB deeper than the 2026-12-11 deep point (-11 to -16), and
  with the FTX-1F initiating, the data rides that direction.
  - The 19:46 amendment, written before s497's outcome, voided its delivery clause on the bench's level, kept its
    capture and overlap clauses, and named s498 at setE plus the IC-7300's preamp.
  - That setting cannot exist: on the IC-7300, ATT on cancels the preamp (read back `pre=0`). The 20:04 amendment
    raised the FTX-1F's power from 0.15 to 1.0 instead, expecting -14 to -16 dB.
  - The path came up ~16 dB rather than ~8, so s498 flew at mid depth, not deep.
  - s497 was stopped at 19:50 (initiator SIGTERM, FTX-1F PTT read 0) once its outcome could not change.
- **Verdict.** C4'' holds: 0 capture overflows on the mini in every session, every valid session bit-exact within its
  cap, overlap 0.00 s, and the FTX-1F's key-downs whole on the air. The deep FTX-initiated cell was flown at mid depth.
  The merge is the owner's.

## B1 (2af, BACKLOG A2; [PRD](../reference/prd_output_stall_2026-12-11.md) section 4)

s499 under the 20:14 amendment: the C4'' trees, which carry 2af's fix `95c10105`; the bench-b's duplex path is
`main`'s callback stream and `play()`. The IC-7300 initiated, 12288 B at s498's level, cap 1800 s.

- The bench-b's keep-awake was stopped and `pmset displaysleepnow` sent at 20:16:37.
- `CGSSessionScreenIsLocked` read Yes from that moment through 20:26:10: 19 of 19 reads. The lock followed the
  display at once, not after the 300 s delay.
- The FTX-1F keyed all 8 of its session key-downs under the lock. There was no err-35, PlaybackStalled or
  SoundCardDead, and the session delivered 12288 B bit-exact in 457 s with 0 retx, PTT 0 on both rigs.
- B1 as registered: no verdict, because the lock did not break the stream. Unlike this morning's B1, the station
  keyed throughout. s450 (2026-12-11) remains the one observed break.

## L4 (A13, [PRD](../reference/prd_calibrated_default_2026-12-11.md) section 5) and F4 (U13)

The console as it ships: the mini's bench clone detached at `main` `211624e3` (left there), `app.py --host 0.0.0.0
--port 7374` with `FRACTOR_DATA_DIR=/tmp/l4data`.

- **The data directory.** It holds copies of the mini console's `station.env`, `drive.json` (6 m only, so 10 m
  uncalibrated) and `ui_state.json`, with the remembered dial set to 10 m 28.580 MHz; the original remembers
  51.945 MHz, which only pre-fills the selector. The owner's data directory was not touched.
- **The run.** The packaged Fractor.app was already running on the mini (localhost:7373, no station) and was left
  alone. The console was driven headless from the laptop (Playwright, the laptop's Chrome). Its station, the TNC
  daemon, came up listening at 20:36. A responder on the bench-b (`9c5e7740`, s500) answered.
- **L4 holds.**
  - The console's station logged `limp_mode` (band 10m, source safe, peak 0.066, withheld [0, 15]). Two identical
    records landed at bring-up, t = 0.031 and 0.032 s: a duplicate, not a clause.
  - The console's feed showed "Limp mode on 10m: not calibrated, so the safe level and no fastest modes. Calibrate
    drive for full output" as the call began.
  - The message (376 B text, 397 B on the wire) went out on rung 7 only, no rung 15: delivered to JA1CALL ✓, 5
    key-downs, 0 retx, the peer at -7.1 to -7.3 dB.
- **F4 holds.**
  - With the station running, the Station page refused 28.0000 MHz with Set radio disabled: "✗ 28 MHz CW 専用 is
    CW-exclusive; no data emission belongs there".
  - Set radio at 28.5810 MHz gave "Radio set to 28.5810 MHz", the header chip 28.5810 ✓, and a station `tune` record
    with ok and `dial_hz` 28581000, the station's own CAT read back. Then 28.5800 MHz gave the same, `dial_hz`
    28580000.
  - After the TNC (SIGTERM, ended in 2 s with its PTT guard) and the console were stopped, CAT read both rigs at
    28580000 Hz, PTT 0. The 28.581 MHz read is the station's read-back, not a separate read after a stop.
- **For A13.** The FTX-1F's ramp at RFPOWER 1.0 read 1.5–45.6 W on its meter (peak 0.045–0.320, kept 0.220 by R3).
  That is past a 10 W rig's rating, so it is a meter reading, unverified, and a lead for A13's power reading on this
  rig.
