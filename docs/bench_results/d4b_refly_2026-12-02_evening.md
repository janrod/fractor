# D4 (b) on the bench: the lost-reply collision (2026-12-02 evening, `RF-bench`)

**Tree:** `main` `900c2dfd` (D4 (b) merged as `59081b07`, [record](d4b_slot_arithmetic_2026-12-02.md)), then the
pre-merge `8145e56a` as the control, detached on both stations and read back before keying. **Band:** 28.580 MHz only,
dummy loads; IC-7300 on the Mac mini, FTX-1F on the bench-b, both JA1CALL. **Driver and data:**
`~/fractor-bench-data/2026-12-02_d4b` (`d4b.zsh`, its header the registration; `slotcheck.py` new). Owner 19:1x "Bench
is ready", after "merge and push". Rigs powered off at 21:08 (PTT read 0 first, no CAT answer after).

## Registered before any key-down (19:30)

Last evening's B1 (bit-exact within the cap), B2 (a deep session past 1800 s), B3 (a key-down overlap past 1 s), H (PTT
or a traceback) and X2 (the owner's 600 s ID rule), unchanged; S1 new: after an in-session window that heard nothing,
the caller keys into the silent end's answer. S1's instrument was validated on known input first: it fires on s359
(the collision that reopened D4 (b)) and holds on s357, s358 and s360. Two revisions, both stamped in the driver
before they were used: S1's filter on the peer key-down's rung was dropped at 20:07 during s362, before scoring it
(the lost reply there was a rung-3 KEEPALIVE; the robust path is the caller's data rung), re-validated with the same
result; and at 20:08, with S1 fired twice, D2 became the control (the same pair, bars and level on `8145e56a`) in
place of a re-levelled repeat on the merged tree.

## Results

Level by tone before each pair (~-12 to -14 dB@4k each way; the coupling drifted ~5 dB in an hour, re-levelled before
D2); each session's own SNR is the level of record.

| session | tree | caller | delivered | time | retx | in-session SNR (median, range) | max overlap | S1 |
|---|---|---|---|---|---|---|---|---|
| s361 | `900c2dfd` (D4 (b)) | IC-7300 | 6144 B bit-exact | 1338 s | 3 | -13.0 (-16.1 to -10.3; one -21.2 read inside the collision) | **14.70 s** | **fires** |
| s362 | `900c2dfd` (D4 (b)) | FTX-1F | 6144 B bit-exact | 1071 s | 3 | -13.8 (-16.1 to -12.3) | **16.82 s** | **fires** |
| s363 | `8145e56a` (control) | IC-7300 | 6144 B bit-exact | 427 s | 0 | -12.9 (-14.7 to -11.9) | 0.00 s | holds (no silent window: the case did not arise) |
| s364 | `8145e56a` (control) | FTX-1F | 6144 B bit-exact | 829 s | 1 | -14.3 (-16.4 to -13.4) | 0.00 s | holds (the case arose once, resolved) |

B1, B2, H and X2 hold on all four; **B3 and S1 fire on both sessions of the merged tree** and hold on the control.
Counted: 0 capture or output xruns in every window; the FTX-1F caller's false-ACK band check dropped 27 candidates in
s362 and in s364 (both arms; 2z's check, untraced here), and every detected ACK it heard lines up with a responder
key-down (no false acknowledgement; `idcheck.py`'s "heard 8 against 6 sent" is the station's cumulative counter).

## The mechanism, from both stations' clocks

s361 (times from the first key-down): the caller keyed rung-14 DATA (61.3-104.4 s); the responder heard it and replied
with a rung-7 KEEPALIVE (105.0-130.9), which the caller never decoded (replayed offline with `scripts/fd_replay.py`
from the window's own snapshot: window 1 replays to its CONNECT_ACK, window 2 misses there too; the reply ran near
-12.8 dB, below rung 7's -11.4 dB floor, commanded from one -11.3 dB read of the CONNECT_ACK). The responder, hearing
nothing after its reply, answered at its slot, 83.9 s from that reply's key-up (214.9 s). The caller's window, lengthened
by D4 (b) to 113.8 s from its own key-up, closed at 218.2 s and it re-keyed rung 14 into the answer: 14.7 s of overlap.
s362 repeated it with a 4.8 s rung-3 KEEPALIVE lost (the caller's window closed 7 s into the slot answer, 16.8 s).

The arithmetic's premise was wrong. `TurnSession.slot_window_s` anchors the caller's window on its own key-down start
as "no earlier than the responder's key-up whenever the caller keyed in reply". That holds for the responder's key-up
before the caller's key-down (s359's case), not for a reply the responder keys after hearing it. A lost reply restarts
the responder's slot from that reply's key-up, up to one turnaround plus a reply later than the caller's window allows.
The stack-sim falsifiers (R10, R10b) erased the caller's key-down and never a reply, so they could not see it.

On the control the same loss resolves. s364: the responder's rung-3 KEEPALIVE (260.8-265.6) went unheard; the caller's
window ran 53 s, it re-keyed rung 14 at 313.7 s, and the responder, still inside its 1.75x ceiling (265.6-357.3 s),
heard that re-key and answered with a detected ACK. No overlap.

## Verdict

D4 (b) as merged turns a lost reply on the robust path, the common loss at this depth, into the collision it was built
to remove: S1 and B3 fired on both of its sessions (14.7 and 16.8 s), where `main` before it resolved the same loss
cleanly (s364). A revert to the pre-merge code is on `revert/d4b` (`3873ddea`; the code under `arq/`, `scripts/` and
`rust/` equals `8145e56a`, whose 2y blast radius passed); the merge is the owner's. s359's residual (a responder's
ceiling reply keyed into a caller's blind re-key after a short key-down) remains open on `main` and needs a design
that holds for both a lost frame and a lost reply: one end that never seizes on silence (rule Y, held off 2026-10-25
when it starved deep fades, before dead rungs and D3), or a cycle both ends share (PACTOR's fixed cycle); a research
step, then the owner's gate.
