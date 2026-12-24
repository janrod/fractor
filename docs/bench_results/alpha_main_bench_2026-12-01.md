# Bench 2026-12-01: the merged main (2u D2-D4, 2v, 2w) and Pat's redial

Evidence class `RF-bench`. IC-7300 (Mac mini) and FTX-1F (bench-b) into dummy loads at 28.580 MHz only; laptop
orchestrates. Trees: `main` `3531ac92` for s351-s354 and r4, then `fix/tnc-double-closed` `9e762d5c` (main + the TNC
fix) for r5 and s355-s356. Driver, falsifiers and level notes: `~/fractor-bench-data/2026-12-01_bench/refly.zsh`
(header written before each key-down); trace notes `NOTES_s353.md`. Rigs powered off at 07:49.

Falsifiers (registered before the run): B1 any session not bit-exact; B2 a weak session over 900 s (2026-11-29: 309 s
and 414 s); B3 a key-down overlap over 1 s; B4 Pat: a connect not exiting 0, under 2 messages, or a refused redial;
H a PTT read-back not 0 or a Traceback. Counted: capture slips and xruns (2u D1), dropped detected ACKs (2w).

## Levels

The weak setting of 2026-11-28 (IC 0.8 W, FTX 1.1 W, ATT 20/12) read nothing both ways (<= -20 dB@4k against -7.2 /
-9.2 then), though both rigs keyed and the strong check passed (20.3 / 24.9 dB presence): the dummy-load coupling was
~12-16 dB weaker, and drifted ~8 dB within the hour (7.8 W read -13.7 at 05:34; 7.5 W read -4.5 at 07:23). Each leg
was re-levelled by tone just before it keyed; the sessions' own SNR is the level of record.

## Sessions

| session | tree | caller | in-session SNR (data / reply) | elapsed | retx | data rungs | bit-exact | overlap | xruns | dACK drops |
|---|---|---|---|---|---|---|---|---|---|---|
| s351 | main | IC | -9.9 / -5.2 | 248 s | 0 | 7 | yes | 0.00 s | 0/0 | 0/0 |
| s352 | main | FTX | ~-5 / -9.6 | 265 s | 0 | 7 | yes | 0.00 s | 0/0 | 0/0 |
| s353 | main | IC | -13.5..-14.9 / -13.3..-16.2 | 983 s | 4 | 14, 5 | yes | 0.00 s | 0/0 | 0/0 |
| s354 | main | FTX | / -14.9..-15.6 | 981 s | 4 | 14, 5 | yes | 0.00 s | 0/0 | 0/0 |
| s355 | fix | IC | / -11.5 | 260 s | 0 | 7 | yes | 0.00 s | 0/0 | 0/0 |
| s356 | fix | FTX | / -11.5..-12.8 | ~300 s | 0 | 7, 5 | yes | 0.00 s | 0/0 | 0/0 |

B1, B3 and H hold on all six. **B2 fires on s353 and s354** (983 s, 981 s), on a path 1.5-3 dB deeper than
2026-11-29's -12.8 dB. s355/s356, re-levelled for a like-for-like reading, landed ~1.3 dB stronger and flew rung 7,
so B2 has no reading at 2026-11-29's level today.

s353 traced: the FTX decoded every rung-14 DATA; the IC missed 4 of 6 of the FTX's 43 s rung-14 full reports at an
energy SNR of -14.8..-16.2 dB@4k. The ungated offline decode misses the same windows; block power is steady and no
exact-zero run exceeds 4 samples, so there was no capture slip (D1: none in 13 + 13 windows). The FTX's full reports
are by design (decoded offline: TX 9 answered the stream's completing burst, TX 10-11 its resends). The IC's ledger
billed those windows at 2v's base run (4), predicting a detected ACK, so rung 14 died two rounds late: a 2v predicate
gap, fixed on `fix/2v-completing-due` (`e949e029`, unmerged, its test fails on `main`; V1-V6 owed). s354: the FTX
missed 4 of 8 of the IC's detected ACKs at -15 dB; each cost a resend.

## Pat (O-redial)

r4 on `main`: the first dial delivered (exit 0, 201 s); the second got OK, then DISCONNECTED 11 s later (exit 1):
**B4 fires**. Traced to the radio engine reporting `closed` twice per session (the station's report dialled the held
call; the engine's own after `run_held` read as its failure; the `--sim-pair` engine reports once). Fixed on
`fix/tnc-double-closed` (`9e762d5c`; test fails on `main`; blast radius 1018 passed). r5 on the fix: both dials exit 0
(210 s, 216 s; the second held through the drain, CONNECTED after 105 s), 2 messages in N1CALL's inbox, no WRONG, no
Traceback: B4 holds.
