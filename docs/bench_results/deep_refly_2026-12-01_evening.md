# The merged deep path on the bench, 2026-12-01 evening (`RF-bench`)

**Tree:** `main` `02eda1d5` (2s, 2u D2–D4, 2v and its completing-burst fix, 2w, 2x, the TNC's double-closed fix) on both
stations, read back before keying, 0 dirty. **Rigs:** IC-7300 on the Mac mini, FTX-1F on the bench-b, both JA1CALL,
28.580 MHz into dummy loads (the only band keyed). **Driver and raw data:** `~/fractor-bench-data/2026-12-01_eve/`
(`eve.zsh`, its header written before any key-down; `idcheck.py`; window dumps of every session). Rigs powered off at
00:02 (PTT 0, then `set_powerstat 0` on both).

## Why

2u D2–D4, 2v and 2x merged on simulation evidence alone; the owner's rule is that each transmission is identified within
600 s of the last ID. Payload 6144 B of the text file (3 kB deep sessions end before the periodic ID falls due, so 2x
would never run).

## Falsifiers, registered before the run (driver header)

B1 any session not bit-exact; B2 any deep session past 1800 s (the morning's 900 s per 3 kB, scaled); B3 any key-down
overlap past 1 s; B4 Pat: a dial not exiting 0, fewer than 2 messages, or a WRONG on the second dial; H a PTT read-back
not 0 or a Traceback; X1 a detected ACK carrying the periodic ID where 2x owed it early on a full frame (the checker
fires on the morning's pre-2x s354: owed at 523 s, keyed on a detected ACK at 611 s); X2 any key-down ending more than
600 s after the last ID without one.

## Level

By two-way tone before each pair (dB@4k, IC→FTX / FTX→IC): E1 at IC 3.9 W / FTX 4.0 W, −10.6 / −11.1; E2 at IC 2.0 W /
FTX 2.5 W, −12.5 / −12.9 (ATT 20 / 12, preamps off). In session the IC→FTX direction read 1.5–3 dB below its tone, and
the coupling drifted ~1 dB between readings minutes apart.

## Results

| session | caller | in session (caller hears / callee hears, dB@4k) | time | retx | data rungs | overlap | IDs (station, s, on) | X1 / X2 |
|---|---|---|---|---|---|---|---|---|
| s357 | IC | −12.1…−11.1 / −13.1…−11.6 | 572 s | 1 | 14, 7 | 0.00 s | FTX 395 r7 report | clear |
| s358 | FTX | −13.8…−11.6 / −11.6…−10.2 | 380 s | 0 | 7 | 0.00 s | IC 334 r14 report | clear |
| s359 | IC | −14.1…−12.7 / −15.0…−13.3 | 1301 s | 6 | 14, 7, 5 | **18.10 s** | IC 602, 1231; FTX 645, 1012 r14, 1322 | clear |
| s360 | FTX | −15.3…−13.8 / −13.4…−12.4 | 828 s | 1 | 14 | 0.00 s | FTX 577; IC 426 r14, 761 r14 | clear |
| r6 (Pat ×2, strong path) | FTX | — | dials 23:50 → 23:55:59, → 00:01:28 | — | — | — | — | — |

All four sessions bit-exact (6144 of 6144 B); xruns 0 in every capture and playback; PTT 0 after each; no Traceback.
Detected ACKs: s357 5 of 5 heard, s358 1 of 1, s359 7 of 7, s360 5 of 6 (below). Pat: both dials exited 0, 2 messages in
N1CALL's inbox, no WRONG.

**Verdicts:** B1, B2, B4, H, X1, X2 hold. **B3 fires on s359** (18.1 s). 2x ran on air on every responder that keyed
detected ACKs past 300 s: each took its periodic ID on a full report, none on a detected ACK.

## s359: the lock (two defects, traced)

Wall clocks mapped through each station's window stamps:

| wall (s) | IC-7300 (sender) | FTX-1F | |
|---|---|---|---|
| 1373–1416 | rung-14 DATA | hears it at −13.3 | |
| 1417–1460 | listening | rung-14 report | IC locates a burst, decode fails (`missed_frame`) |
| 1465–1491 | **rung-7 DATA** | listening | FTX misses it (ceiling) |
| 1546–1572 | keys at its ceiling | keys at its ceiling | collision |
| 1652–1676, 1773–1793 | the same | the same | collisions, until a report is heard at ~1840 |

1. **The CONNECT_ACK's rung reached the S2 mirror one window late (BACKLOG 2y).** `absorb_window` keeps an establishment
   frame's `rate_idx` out of `link._peer_tx_rung` only on the window that heard it (2h, 2026-11-10); the next window that
   heard nothing re-copied the session's `_peer_rate_idx`, still the CONNECT_ACK's rung 7. With the IC's own command 14
   ("peer obeyed" false) the mirror fired: the restored window-3 state reads `_peer_tx_rung` 7, mirror 7, command 14,
   `tx_rung` 7. Rung 7 (floor −12.4) at −13.3 was lost. s357 did not do this: its command was rung 7 itself (inferred).
   Fixed on `fix/mirror-connect-ack-leak` (`f772c691`): a window that heard no frame leaves the operand alone; a test
   that fails on `main` (transmit rung 7) and passes with the fix.
2. **The ceiling collision is D4 (b)'s case (2u).** The FTX never located the rung-7 frame, so it answered at its
   ceiling (89 s after opening) while the IC's reply window had closed at 55 s; both then time out within ~5 s of each
   other each round. D4 (a) covers only a robust window that located its frame; (b), the sender's window widened to
   the responder's ceiling reply, was dropped on 2026-11-30 because its residual had not occurred in 22 real-time runs.
   It occurred here.

The missed rung-14 report (1417–1460) and s357's missed first rung-7 report (147 s) are not traced: the offline
reference decode heard neither, but it also misses a window the live receiver decoded at −12.1 dB (s357 window 6), so it
cannot separate them at this depth; no capture slip (longest exact-zero run 3 samples).

## s360: a true detected ACK dropped by the false-ACK band check (BACKLOG 2z)

The FTX's window 4 received the IC's detected ACK (keyed at 280 s) three times and dropped it each time
(`false_dack` at 5.9, 14.1 and 44.1 s; the window ran to its ceiling and cost the one retransmit). Replayed on the
dumps: at −14 dB the code raises the band ~4%, the check's floor is the 10th percentile of the 50 ms blocks before the
code, and against it every rung-14 window of s360 reads during/floor 1.10–1.21 and post-excess/code-excess ≈ 1 —
noise on both sides of a "clear" bar of 1.3. The windows that were accepted (3, 7, 9) also drop for 3 of 9 plausible
(code start, length) pairs. So at this depth the check is a coin flip on the lag: 2w's open "near-silent rig lead-in"
in another form. The fix needs the false case's ratio (the 2026-11-26 code inside a KEEPALIVE) measured first, so the
bar separates the two; not built. (The scorer's 27 is a cumulative counter summed over windows; the true count is 3.)
