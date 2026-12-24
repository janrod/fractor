# Bench 2026-10-21: the v5 ladder on the radios, and B2's calibrated drive (sessions 183–184)

Dated record; not edited after the fact. Evidence class `RF-bench`. The IC-7300 (bench-a, initiator,
RFPOWER 0.086 ≈ 9 W, preamp on, AGC FAST) and the FTX-1F (bench-b, responder, 5 W, AMP1) are into dummy loads at
28.580 MHz PKTUSB; the laptop orchestrates. Both station repos were synced to `7cdb340` (the v5 numbering, W-v5
B1+B2) by git bundle before keying.

- **Preflight.** Two-way keyed tone check passes: IC-7300 → FTX-1F presence 24.0 dB, FTX-1F → IC-7300 26.6 dB.
  - The FTX-1F's notch, contour and narrow registers read off.
  - Its `CO02` register reads `0001`, and a write to `0000` did not take; left as found (session 182 delivered with
    it).

## Session 183: the v5 ladder, strong path, default flags

**3000 of 3000 bytes bit-exact in 51 s.**
- 3 key-downs each side, 0 retransmits, both PTTs read back 0.
- Key-downs: CONNECT on rung 3 (the anchor, v4's 8), five DATA frames on rung 11 (v4's 23), DISCONNECT on rung 3.
- Session 182 (v4 numbering, the day before, same setup): 3000 B bit-exact in 52 s, 3 key-downs.
- The renumber changed nothing a session does on the radios.

## Session 184: `--calibrate-drive` at both ends (B2: R3 the one rule, rung 15 only with `--top-rung`)

**3000 of 3000 bytes bit-exact, both PTTs read back 0.** The two ramps (drive peak → ALC):

| rig | ramp | decision |
|---|---|---|
| IC-7300 | 0.020→0.0, 0.030→0.0, 0.045→0.0, 0.066→0.233 | R3: ALC rises gradually (largest step 0.23 < 0.35) → **natural drive, uncapped** |
| FTX-1F | 0.020…0.220 → 0.078 (its floor), 0.320 → 0.703 | R3: abrupt step ≥ 0.35 → **capped at 0.220** (the 2026-10-20 pick) |

- **Bit 6 stayed off.** Both CONNECTs carried capabilities `0x37`, without bit 6 (`0x40`): a calibrated station no
  longer offers rung 15 unless `--top-rung` is given.
- **The clean rig is no longer capped.** Before B2, SP-4 would have capped the IC-7300 at R1's linear pick; it now
  keys at its natural drive.
- **The first CONNECT went unanswered,** so the initiator keyed it twice: 4 key-downs against 3, and the retry came
  92 s later.
  - The IC-7300 had already finished its 4-step ramp and was keying while the FTX-1F was still in its 8-step ramp.
  - A station that is transmitting its ramp cannot hear the peer, so this is consistent with the two ramps
    overlapping. The two logs sit on different clocks, so the overlap itself is inferred, not timed.
  - This is P-drive's open "listen before the ramp" step, seen on the radios: a ramp keyed into a peer's CONNECT
    costs a CONNECT retry, and on air it would also key over another station.
