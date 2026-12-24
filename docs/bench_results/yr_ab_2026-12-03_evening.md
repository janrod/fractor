# Yr v10 against `main` at one level: the A/B the morning could not fly (2026-12-03 evening, `RF-bench`)

**Owner, 2026-12-03 ~18:50:** "bench is available ... you can finish the runs we had to interrupt in the morning"; the
afternoon decision (DECISIONS 2026-12-03): the one-level A/B at -11 to -13 dB per session, then the `build/yr-v10`
merge. **Driver and data:** `~/fractor-bench-data/2026-12-03_yr2` (`yr2.zsh`, then `yr2b.zsh` for the re-fly; each
header the registration, written before its first key-down). The morning: [`yr_refly_2026-12-03.md`](yr_refly_2026-12-03.md).

## Trees and setup

| arm | tree | what |
|---|---|---|
| CAND | `5315a226` | `main` `32d32348` + `build/yr-v10` `46578caf` (Yr v10 default-on, the session record's counters, the answering end's give-up at its configured hold plus one recovery listen) |
| CTRL | `32d32348` | `main`: the false-detected-ACK fix and the capture-stall reopen |

Neither arm carries `fix/dack-robust-cfo` (BACKLOG 2ac). 28.580 MHz into dummy loads; IC-7300 on the Mac mini, FTX-1F
on the bench-b (battery 12.04-12.32 V). Sessions interleaved one arm at a time (CAND, CTRL, CAND, CTRL), so path
drift lands on both. Deep: 6144 B, cap 2400 s, every window dumped; strong: 20480 B, cap 900 s. Registered validity
rule for YR1: a deep CAND/CTRL pair counts only if both sessions' median in-session SNR, each direction, lies in -10 to
-15 dB@4k and the two are within 2 dB per direction.

## Sessions

| session | arm | init | level | FTX->IC / IC->FTX median (dB@4k) | result | key-downs | retx | data rungs | max overlap |
|---|---|---|---|---|---|---|---|---|---|
| s369 | CAND | IC | IC 0.06 / FTX 0.7 | -11.4 / -11.0 | bit-exact, 446 s | 6 | 3 | 7 | 0.00 s |
| s370 | CTRL | IC | same | **-9.8** / -11.1 | bit-exact, 324 s | 5 | 0 | 7 | 0.00 s |
| s371 | CAND | FTX | same | **-9.8** / -11.1 | bit-exact, 315 s | 5 | 0 | 7 | 0.00 s |
| s372 | CTRL | FTX | same | **-9.4** / -11.7 | bit-exact, 448 s | 6 | 3 | 7 | 0.00 s |
| s377 | CAND | IC | IC 0.06 / FTX 0.42 | -12.6 / -11.8 | bit-exact, 449 s | 8 | 0 | 7, 14 | 0.00 s |
| s378 | CTRL | IC | same | -12.8 / -11.6 | bit-exact, 450 s | 7 | 0 | 7, 14 | 0.00 s |
| s379 | CAND | FTX | same | -13.5 / -11.5 | bit-exact, 676 s | 11 | 0 | 14 | 0.00 s |
| s380 | CTRL | FTX | same | -13.0 / -11.6 | bit-exact, 810 s | 12 | 1 | 14 | 0.00 s |
| s373 | CAND | IC | strong (`setS10`) | +7.0 / +5.9 | bit-exact, 106 s | 5 | 0 | 10, 13 | 0.00 s |
| s374 | CTRL | IC | same | +8.5 / +6.0 | bit-exact, 98 s | 5 | 0 | 10, 13 | 0.02 s |
| s375 | CAND | FTX | same | +7.2 / +6.0 | bit-exact, 119 s | 4 | 0 | 13 | 0.00 s |
| s376 | CTRL | FTX | same | +10.4 / +9.8 | bit-exact, 111 s | 4 | 0 | 12, 13 | 0.03 s |

Session time is the initiator's, from its start to its exit. Tones at the first deep level read -9.0 / -10.0 (IC->FTX /
FTX->IC) and the sessions -11 / -9.4 to -11.4; after the re-level, tones -9.5 / -12.3 and sessions -11.5 to -11.8 /
-12.6 to -13.5. On this bench this evening the tone overstated IC->FTX by about 2 dB and understated FTX->IC by up to
0.6 dB.

## The bars

| bar | verdict |
|---|---|
| B1 bit-exact within the cap | holds, 12 of 12 |
| B2 deep session > 1800 s | holds (longest 810 s) |
| B3 CAND overlap > 1 s | holds (0.00 s on all six CAND sessions; CTRL max 0.03 s) |
| H PTT / Traceback | holds (PTT 0 after every session, 0 tracebacks, 0 capture or output xruns) |
| X2 ID within 600 s | holds |
| S1 the caller keys into the silent end's answer | holds (two silent robust windows in all, s369 CAND and s380 CTRL, each answered without overlap) |
| YR1 CAND deep below 0.80x CTRL, valid pairs | **holds: 1.12x** (CAND 12288 B in 1125 s, s377 + s379; CTRL in 1260 s, s378 + s380) |
| YR2 CAND strong below 0.80x CTRL, same initiator | **holds: 0.92x** (IC: 106 against 98 s) **and 0.93x** (FTX: 119 against 111 s; CTRL's path ran 3-4 dB higher and used rung 12) |

The first block (s369-s372) is not scored: the FTX->IC median of s370, s371 and s372 sat 0.2-0.6 dB above the
registered band, so the FTX-1F was taken from 0.7 to 0.42 and the four sessions flown again as s377-s380, as the
registration provides. Unscored, the first block ran level: CAND 12288 B in 761 s, CTRL in 772 s, each arm losing one
answer in one session (3 retransmits each).

## What it shows

- **At -11 to -13 dB Yr and `main` deliver alike**, every session bit-exact and no overlap on either arm. The two
  ends rarely lose each other here (two silent robust windows in eight deep sessions), so this level tests that Yr
  costs nothing where the silent turn is rare; the collision it removes was measured this morning at -15 to -22 dB
  (`main` collided on both its sessions, Yr on neither, [record](yr_refly_2026-12-03.md)).
- **The coherent path is unchanged in kind**: the strong pairs fly the same rungs and key-down counts, and the 7-8%
  differences sit inside the pairs' 1.5-3.5 dB level differences.
- **Counted on CTRL s380:** the initiator's false-ACK band check dropped 18 candidate detected ACKs (BACKLOG 2z's
  mechanism) and its log counts 8 detected ACKs heard against the responder's 6 keyed; both untraced, no cost to the
  session (1 retransmit).
- **Detected ACKs at this level**: in every deep session the initiator's log counts as many heard as its peer keyed
  (22 keyed in all; 24 counted, s380's two extra the untraced pair above, so one of its six could be a miss hidden
  behind a false hit). The answers lost were robust frames: s369's 4.2 s rung-7 KEEPALIVE
  and one in s372, each a 3-frame resend. At -11 to -13 dB the ACK's 6.6 dB drive gap (BACKLOG 2aa) still leaves it
  inside its design, as `arq.dack_curve` predicts.

## Correction (2026-12-04, 09:00)

Two lines above were wrong about s380's detected ACKs. The "18 candidate detected ACKs dropped" was the scorer summing
`false_dack_drops`, a running per-session counter, over six windows: the drops were 3, all in the initiator's window 7.
The "8 heard against 6 keyed" was not two false hits: `dack_rx` counts detector hits, and in window 7 the detector hit
the responder's true code (keyed ~0.2 s after the window opened, just after the initiator's own 43 s key-down) three
times, each dropped by the false-ACK check; the session accepted 5 of the 6 keyed (`dack_accepted`), and the sixth cost
a 52 s ceiling and the session's one retransmit. So no false detected ACK was accepted in block K's deep sessions, and
s380 lost a true one to the check, BACKLOG 2z's mechanism; which of the two checks (the band check or the 2026-12-03
presence check) dropped it is not logged. The scorer reads the counter's last value now.
