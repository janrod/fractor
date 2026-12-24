# DS3''' on air, and a level survey of the bench path (2026-12-05 late morning, `RF-bench`)

**Owner, 2026-12-05:** ~10:30 "Fly the DS3 as recommended, radios on Tailscale"; 12:16 "Mornings we get a lot of
light in the room which may ionize the air and improve transmission? Can we run a survey run". **Driver and data:**
`~/fractor-bench-data/2026-12-05_2ab` (`g.zsh`, its header the registration, written 10:33 before any key-down;
`ds3ppp.py`, `ds3ppp_K3.txt`; `survey.zsh`, `survey_key.py`, `survey_score.py`, `survey.log`). Tree on both
stations `f58c8784` (`main`: 2z + the reworked 2ab), 0 dirty. 28.580 MHz into dummy loads, the stations reached
through the Tailscale jump host (window dumps copy at ~2-3 MB/s, a few minutes a session).

## Levels

Set by tone at 10:36 (`tone_at.py`): IC-7300 0.004 / FTX-1F 0.05, ATT 20 / 12, read IC->FTX -8.6, FTX->IC -15.2 dB@4k,
about 4 dB above K2's at the same settings. The registered move (the FTX-1F once to 0.025) did not take: the FTX-1F
reads back 0.05, its minimum, and the IC-7300's ATT is at its 20 dB maximum, so FTX->IC could not reach -17 to -19.

## Block K3

| session | init | FTX->IC / IC->FTX median (dB@4k) | result | key-downs | retx | data rungs | dACKs keyed / heard |
|---|---|---|---|---|---|---|---|
| s391 | IC | -16.4 / -10.6 | bit-exact, 364 s | 6 | 0 | 7 | 1 / 1 |
| s392 | FTX | -22.7 / -16.6 | capped 1800 s | 16 | - | 6 | 5 / 3 |
| s393 | IC | -19.8 (-24.3 to -17.4) / -15.3 | bit-exact, 1539 s | 18 | 2 | 5, 7, 14 | 6 / 4 |

s394 was not flown (stopped for the survey, owner). 0 xruns, 0 tracebacks, no key-down overlap; S1 and X2 hold; PTT 0
after each. s392's responder was stopped after its initiator capped (nothing delivered, so no payload check lost).

- **The path moved 6-8 dB within the block with no setting changed**: both drive calibrations identical in every
  session, the IC-7300's floor -48.7 dBFS in every window (-83.6 in the median in-band bin), so the arriving signal
  fell in both directions after s391 and came back during s393.
- **Each first call escalated tier by tier** (rung 7, then 5, then 6) because the answering direction was too weak
  for the shorter tiers: s391's FTX-1F heard the rung-7 call at -9.7 and answered on rung 7, which the IC-7300 missed
  at ~-16; s392's IC-7300 heard the FTX-1F's fourth call at -22.3. A replay of s392's idle windows (`fd_replay.py`,
  known-good s387 first) reproduced the misses on `main` and on `ec860a2c` alike; read against the -22 dB arrivals
  they are the path, not an idle-decode defect.

**DS3''' holds by its letter** over s391-s393 (`ds3ppp_K3.txt`): 9 counted, 5 heard, expected 4.50, 90% interval
[3, 6]; 3 outside the count (no heard robust frame from the keyer in either adjacent window).

- The curve clamps at its weakest row, so three arrivals at -26.5 to -31.9 carry P 0.13 where the truth is near 0;
  without the clamp the expectation is ~4.1 and 5 heard still sits inside.
- One miss predicted at P 0.981 (s392 t=1216, -22.8) replays as no code above noise (statistic 493 against 510 at
  the station's -11.2 Hz): its reference window read -15.2 while the path was swinging, so the per-ACK reference
  is noisy on this morning's bench.
- With DS3''' held, DS1's precondition is met by its letter
  ([`ds1_option_a_2026-12-05.md`](ds1_option_a_2026-12-05.md)); option A's merge is the owner's.

## The level survey

Registered in `survey.zsh`'s header (12:19, before its first key-down): every 5 min a two-way keyed tone at the K3
settings, each key-down identifying itself ("DE JA1CALL" in CW at 800 Hz, then 2.5 s at 1500 Hz, through bench_rigs'
safety sequence and the band plan on the read-back dial); per direction the tone's power, the receiver's in-band noise
floor and SNR in 4 kHz (`survey_score.py`, fixed after P1 to search each direction's known tone: P1's FTX->IC read
was a noise bin, rescored from its saved capture). Fourteen valid points, 12:21-14:46 and 18:19; the laptop slept
between, so P14 and P15 (16:09, 18:17) re-scored stale captures with no CAT read and are void.

| direction | SNR dB@4k | tone power dBFS | receiver floor dBFS/Hz |
|---|---|---|---|
| IC-7300 -> FTX-1F | -12.5 to -9.7 (median -11.1) | -63.8 to -61.0 | -87.3 to -87.2 |
| FTX-1F -> IC-7300 | -16.9 to -15.2 (median -16.5) | -66.0 to -64.3 | -85.2 to -85.0 |

- **The brief-tone path held within ~3 dB from midday to after dark** (sunset ~16:30), both floors constant to
  0.2 dB: no light or time-of-day effect at this resolution. Room light does not ionise air at a level that matters,
  and none was seen; heat on the bench would show as drift, and none beyond 3 dB did.
- **The sessions' 6-8 dB dips did not reproduce in 2.5 s tones.** Sessions key for up to 84 s (rung 6), so a rig's
  output sagging over a long key-down at its minimum power setting remains a candidate (a hypothesis: the in-session
  dumps at -22 dB@4k are too weak to resolve it). A long-tone test (one 60 s key-down each way, its level read in
  5 s pieces) would separate it.
- The FTX-1F's supply fell 12.25 -> 10.56 V over the afternoon and its RFPOWER read-back moved 0.05 -> 0.083 from
  14:29 (most likely the rig's battery power scale; the station never set it); the survey was stopped at 19:15 on the low supply and both
  rigs powered off at 19:16 (PTT 0 first).

## The long-tone test (19:37, `RF-bench`)

Registered 19:21 in `long_score.py`'s header (owner ~19:19 "FTX on external power now"): one 60 s tone each way after the
CW ID, at the survey's settings, the FTX-1F on external power (12.25 V); its level in 5 s slices against the first; a
sag of 3 dB or more supports the long-key-down hypothesis, within 1 dB refutes it. The scorer's key-down finder (blocks
over 4x the median) found nothing, since a 60 s tone fills the median; it was moved to the 10th percentile before any
slice was read. **Refuted**: IC-7300 -> FTX-1F -0.5 dB over the minute (slices 0.0 to -1.0), FTX-1F -> IC-7300 +0.7 dB
(0.0 to +1.0). Neither rig's output sags across a long key-down at its minimum setting, so the sessions' 6-8 dB dips
(10:50 to ~12:05) were a change in the path itself, recovered by 12:21, cause unknown.

