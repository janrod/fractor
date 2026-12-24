# FG5: the radiated family gap in limp mode (BACKLOG 2ag)

Evidence: `RF-bench`, 2026-12-13 05:19–05:52 JST. IC-7300 (the Mac mini) and FTX-1F (the bench-b) into dummy loads at
28.580 MHz, both stations on `main` `04df3a4f`, driven from the laptop
(`~/fractor-bench-data/2026-12-13_fg5/f.zsh`; the plan and both amendments are in its header, each written before the
sessions it governs). Owner 05:15: "A1 and B1+B2 go, fly FG5 first, rigs are on". Rigs off 05:52 (PTT 0, then
`set_powerstat 0` on both).

FG5 as registered ([PRD](../reference/prd_family_gap_teardown_2026-12-12.md) §5) is a measurement, not a pass bar. Above
6.63 dB, A1's limp-mode rule is needed on air. The instrument is `family_gap.py`: a robust reading paired with the median
coherent reading within 60 s, from decoded windows of one station's log.

## Sessions

Limp mode is `--drive-table` naming an empty table, so the coherent family keys at `DRIVE_SAFE_PEAK` 0.066 with bit 3
clear. Both stations logged `limp_mode` (band 10m, source safe). The control arm is the shipped CLI's ramp.

| session | arm, initiator | level | delivered |
|---|---|---|---|
| s501 | limp, IC-7300 | setP5 (IC 0.05, FTX 0.5, both preamps on) | 20480 B bit-exact, 95 s, 0 retx |
| s502 | limp, FTX-1F | setP5 | 20480 B bit-exact, 86 s, 0 retx |
| s503 | control, IC-7300 (IC natural 3.81 W, FTX peak 0.15) | setP5 | 20480 B bit-exact, 104 s, 0 retx |
| s504 | control, FTX-1F | setP5 | 20480 B bit-exact, 102 s, 0 retx |
| s505 | limp, IC-7300 | IC 0.10, the FTX-1F's preamp off | 20480 B bit-exact, 135 s, 0 retx |
| s506 | control, IC-7300 | as s505 | 20480 B bit-exact, 132 s, 0 retx |

Every session closed with PTT 0 on both rigs, 0 overlap and 0 tracebacks. Tone checks: setP5 IC→FTX +13.0, FTX→IC
+16.1 dB@4k. With the preamp off at IC 0.05 the IC→FTX tone read +3.5, under the amendment's +5 bar. At IC 0.10 it read
+7.7 (FTX→IC +17.6).

## The gap (robust minus coherent, dB)

| direction (receiver) | limp | control |
|---|---|---|
| FTX-1F → IC-7300 | +10.88 (s501), +11.85 (s502), +12.00 (s505) | +5.55 (s504), +4.56 (s506) |
| IC-7300 → FTX-1F, preamps on | +1.19 (s501) | −0.93 (s503) |
| IC-7300 → FTX-1F, FTX-1F preamp off | +4.37 (s505, 2 pairs) | +2.20 (s506) |

A strong session keys one robust frame each way: the call and, when it reads under +6 dB, its answer. So each session
gives one pair in a direction, or none where the answer flew coherent (s502 to s504, the FTX-1F's side).

- **FTX-1F → IC-7300.** Limp mode reads +11.6 dB (median of three) against the control's +5.1. The IC-7300's receiver
  reads this direction linearly: the FTX-1F's coherent frames fell 8.5 dB between s503 (+12.0 to +13.1) and limp
  (+3.7 to +4.4), where its audio peak fell 7.1 dB (0.15 to 0.066). The control agrees with the December logs' +4.21
  (25 pairs, [PRD](../reference/prd_family_gap_teardown_2026-12-12.md) §1). The limp gap is above 6.63 dB, so **A1's
  limp-mode rule is needed on air** in this direction.
- **IC-7300 → FTX-1F.** Not taken as the IC-7300's radiated gap. At setP5 the IC's coherent frames fell 3.7 dB between
  arms where its own meter fell 12.0 dB (3.81 W natural, 0.24 W at 0.066, s503's ramp), and its robust frames read +5.4
  to +7.0 where the tone read +13.0. That points to the FTX-1F's receive chain compressing (preamp 10 dB, a
  hypothesis), the 05:39 amendment.
  - With the preamp off the gap widened (limp +4.37, control +2.20). The coherent change between those arms was still
    2.0 dB, not the 12 dB on the meter, so the amendment's linearity check (within 3 dB) fails.
  - Either the chain still compresses or the meter's 0.24 W reading is wrong at that power. The direction is reported,
    not read.
- **No harm at this level.** All six sessions delivered, because at setP5 a limp coherent frame still arrived near
  +4 dB, above rung 3's floor. The case 2ag names is a robust reading between about +6 and +15 dB. There, 4b's coherent
  answer or a coherent control frame lands near or under rung 3's floor. s502 shows the size: a call read +15.5 dB,
  and the FTX-1F's coherent frames read +3.3 to +3.8.

## What this changes

FG5 sizes the limp gap at about 11.6 dB on the FTX-1F, inside the PRD's projected 12–15 dB. That is the case for A1's
limp rule, built on `build/2ag-family-gap` (`ed44861d`) and under FG1–FG4 in stack-sim. The calibrated drive's gap
(+4.6 to +5.6 dB) sits under the 6.63 dB offset A1 prices a calibrated peer's crossing at, so on these rigs that price is
1–2 dB conservative.
