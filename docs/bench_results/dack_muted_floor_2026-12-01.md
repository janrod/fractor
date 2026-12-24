# True detected ACKs dropped at depth: the false-ACK band check read a muted lead-in as the floor (2026-12-01)

Dated record; not edited after the fact. A defect fix (it restores the check's own stated intent), found tracing the
2v real-time sweep's retransmits (`rung4_lock_2v_2026-11-30.md` on `build/2v-lock`).

## The defect

In the 22 real-time runs at -12.5 and -13 dB@4k every session resent 3-11 rung-14 frames although the responder heard
every DATA frame but the erased one. Traced on `8eb4ce85_-12.5_s2` (`stack-sim`, bench-b): the initiator's 6 dark
windows each held the responder's 4.9 s detected ACK, keyed 0.5-0.6 s into the window like the heard ones, at the
medium's full -12.5 dB (every key-down's mean power -30.11 dB); the carrier offset held before each window was
0.0-0.1 Hz (not the 2026-11-21 offset cliff). The station's own `DackPhy.detect` finds code 0 at 1.0-1.07 s in all
three dumped dark windows (`A_rxfail_1..3.npy`), and the receiver's account reads `false_dack_drops: 18`: the code was
detected and then dropped by `StreamingReceiver._dack_inside_a_keydown`, the 2026-11-26 check that a detected ACK
stands only where the band falls back after it (`aade735d`).

The check's floor is the 10th percentile of 50 ms block RMS before the code. Each dumped window opens on 0.11-0.15 s of
exact zeros, the capture still muted after the station's own key-down: 2-3 of 20 blocks, so the floor read 0 (0.061 in
the two-block case) against 0.075 on the live samples. Every code was then "clear" of the floor (+1.1 dB) and the noise
after it "kept the band keyed" (excess at least half the code's), so every deep detected ACK that followed a muted
lead-in was dropped. The check's docstring states the intended behaviour at depth: a code not clearly above the band's
floor stands.

## The fix (`fix/dack-muted-floor`)

The floor is measured from the first live sample of the window. Replayed on the three dumped dark windows: `main`'s
check drops all three, the fixed check lets all three stand. A unit test (`arq/tests/test_false_detected_ack.py`, a
-11 dB lone 4.5 s code after a 0.15 s muted lead-in) fails on `main` and passes; a code inside a longer key-down after
the same lead-in is still dropped; the 9 tests of `aade735d` pass unchanged.

## Falsifiers (written before the runs below)

| id | measurement | fires if |
|---|---|---|
| M1 | the unit tests above | the new test passes on `main` or any of the 11 fails on the fix |
| M2 | `aade735d`'s falsifier 2, the receiver-path probe (`~/fractor-bench-data/dack_rx_probe.py`: 40 random 8-frame rung-3 DATA bursts at +12 dB@4k, the receiver armed for a detected ACK) | fewer than 40 of 40 heard whole |
| M3 | stack-sim phase C, lockstep, 33 pairs against `main` | a session lost, any run not bit-exact, an overlap past 1 s, or geomean under 0.98 |
| M4 | real-time stack-sim (bench-b), the merge candidate with the fix on 2v's deep cells -12.5 dB s2 and s3, -13 dB s2 and s3, against the same cells' D2-D4 + 2v runs (`879c995e`, the candidate's code) | any session undelivered, any overlap past 1 s, `false_dack_drops` above 1 in any data phase, or retransmits not lower on at least 3 of the 4 cells |

## Verdicts

| id | reading | verdict |
|---|---|---|
| M1 | the new test fails on `main` and passes on the fix; the guard case and `aade735d`'s 9 tests pass (11 of 11) | holds |
| M2 | the receiver-path probe, brought to today's wire (its 8-bit `snr_q` draw replaced by `quantize_snr` of a random SNR; frame v9's command fields always), 40 bursts per tree on the same seeds (Mac mini): the fix 40 of 40 heard whole, `main` 40 of 40; a detected ACK in 3 of 40 windows on both, none losing its burst | holds |
| M3 | phase C lockstep (Mac mini), the merge candidate with the fix (`94624257`) against `main` `b7de3f1e`: 33 of 33 decision-identical | holds |

The merge candidate with the fix (`merge/alpha-2u-2v-1130` `94624257`): blast radius `select_tests.py --range
b7de3f1e..HEAD --run` green, 5196 passed, 4 skipped, 12 xfailed (Mac mini).

M4's first round (bench-b, real time, every run valid): -12.5 dB s2 19.5 bps, 2 resends, 1 dark window of 22,
`false_dack_drops` 0; -12.5 dB s3 19.8 bps, 2 resends, 1 dark of 22, 0 drops; no overlap; the frame after the erased one
decoded in both. The same cells on the same code without the fix (`879c995e`): 13.4 bps with 7 resends and 11.0 bps with
11 resends.

**M4 holds** (bench-b, real time, 01:41-02:33; every run valid, 0 late blocks): the candidate with the fix against
the same cells' runs without it (`879c995e`, 2026-11-30):

| cell | goodput, bps (without) | resends (without) | dark initiator windows | detected ACKs dropped |
|---|---|---|---|---|
| -12.5 s2 | 19.5 (13.4) | 2 (7) | 1 of 22 | 0 |
| -12.5 s3 | 19.8 (11.0) | 2 (11) | 1 of 22 | 0 |
| -13 s2 | 19.5 (13.4) | 2 (7) | 1 of 22 | 0 |
| -13 s3 | 19.5 (15.5) | 2 (5) | 1 of 22 | 0 |

All four delivered bit-exact, no key-down overlap, the frame after the erased one decoded in each; resends lower on 4
of 4 cells, goodput 1.26-1.80x. The remaining resends are the erased frame's and one other. Rung 14's one-block turns
now run at about 0.70 of its 28.3 bps raw rate on this path, against 0.40-0.55 before.

**On the rigs, the defect did not fire** (read 2026-12-01 03:00 from the 2026-11-29 bench logs, `RF-bench`, every session
since the check landed): `false_dack_drops` is 0 in all 34 station logs (s321-s346, both ends), the deep s333/s334
included (their dark windows are the rung-14 losses `r14_onair_losses_2026-11-29.md` traced, not dropped codes). The
exact-zero lead-in is how stack-sim models half-duplex (the medium hands a keying station nothing); a rig's receive
audio after its own key-down is low but not digital silence. So 2w's measured gain (M4) is a `stack-sim` gain: it
restores the deep path's real-time stack-sim to what the rigs already do, and the 2v/2u real-time numbers before it
under-read the deep path by the dropped detected ACKs. Open, and not measured: whether a rig's near-silent lead-in can
drag the 10th-percentile floor far enough to drop a deep code (the fix only excludes exact zeros); the bench logs say
it has not happened.

**The whole deep grid on the final merge candidate** (`2ea68116`, code-identical to `94624257`; bench-b real time,
02:36-04:18, every run valid, 0 late blocks): the other seven cells (-12.5 dB s1, s4, s5, s6; -13 dB s1, s4, s5) all
delivered bit-exact, no overlap, the frame after the erased one decoded, 0 detected ACKs dropped, 2 resends each;
goodput 40.5 (s1, -12.5) and 19.5 bps on the other six. With M4's four, the 11 cells read **11 of 11 delivered, median
19.5 bps, no key-down overlap**, against `main`'s 9 of 11, median 11.0 bps and overlaps on 8 cells (2026-11-30 sweep).
