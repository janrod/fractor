# x86-box as the responding station in stack-sim, against the bench-b (2026-12-12)

Dated record; not edited after the fact. Evidence class `stack-sim`: the deployable stations in real time over the
medium, the responder (B, the data receiver) on x86-box against the same responder on the bench-b. BACKLOG A7 (R-env:
real time on a user's machine; [the per-rung cost table](realtime_x86-box_2026-12-11.md) left "the reply in a session"
unmeasured). The method is [the CM5's of 2026-12-07](cm5_stacksim_2026-12-07.md), bars unchanged. The registration
(`~/fractor-bench-data/x86-box_a7_2026-12-12/header.txt` on the bench-b) was written at 13:03 JST before any grid run
and amended twice, each before the run it names; the drivers, the scorer (`score.py`, the CM5's with x86-box's state
samples) and the runs are in the same folder and in `~/Dev/fm-a7/results/stacksim/a7prd/`.

**Set-up.** Master, medium and initiator A on the bench-b (M1 Pro, on mains), tree `main` `a909aad0` both ends,
deployable defaults, the same station `.env`, seed 1. Arm P: B on x86-box (Intel i5-6500T, 4 cores, Ubuntu 26.04,
governor `powersave` as found, its clock 0.8–2.96 GHz over the runs, load at most 0.68), over the home LAN with
`--no-b-tunnel`, Python 3.11.18 in a uv environment in user space (owner 2026-12-12). Arm L, the control: B on the
bench-b. Four cells, P and L interleaved: `wgn20` and `mpm15` (`--fading moderate`) 10 kB, `wgn0` 10 kB, `wgnm15`
(−15 dB@4k) 3 kB. Bars: F-P1 a P run not bit-exact where L delivered; F-P2 P goodput to delivery below 0.90x L; F-P3
B's median reply gap (A's key-up to B's key-down, the medium's log) more than 0.5 s above L's, or a P collision over
0.5 s that L lacks. One seed a cell: a fire is traced, not read as a verdict.

## Harness defects first: x86-box had no Hamlib that answers as the station asks

x86-box has no `rigctld`, and no root to install one. The first smoke run's responder exited on "could not launch
rigctld". Ubuntu's Hamlib 4.6.5 packages, unpacked into the tree without root, then failed differently: B keyed its
CONNECT_ACK and the medium never saw it unkey. Traced on x86-box: 4.6.5's Dummy rig answers `RPRT -11` to every PTT read
when rigctld's cache is off, as the station runs it (a fresh read-back), where 4.7.2 answers 1 or 0. Debian's 4.7.2
build (the bench-b's, SHA `40f63488f`) unpacked the same way fixed it; the fourth smoke run (3 kB at 20 dB) was the
known-good. The station code is unchanged; both amendments are in the registration. What this may mean for a Linux
station on its distribution's Hamlib is under "What it means".

## Results

Grid 13:26–14:46 JST, the re-run 14:46–15:16.

| cell | P bps to delivery | L bps | P / L | B reply gap median P / L (s) | B worst resolve P / L (s) | B costliest window CPU P / L (s) | F-P1 | F-P2 | F-P3 |
|---|---|---|---|---|---|---|---|---|---|
| wgn20, 10 kB | 2313.1 | 2313.1 | 1.000 | 0.32 / 0.17 | 0.24 / 0.33 | 1.05 / 0.47 | holds | holds | holds |
| mpm15, 10 kB | 2178.4 | 2218.8 | 0.982 | 0.55 / 0.27 | 0.29 / 0.29 | 1.57 / 0.56 | holds | holds | holds |
| wgn0, 10 kB | 462.7 | 371.6 | 1.245 | 0.40 / 0.16 | 0.33 / 0.32 | 0.48 / 0.21 | holds | holds | holds |
| wgnm15, 3 kB | 14.8 | void (13.9, 15.8) | — | 1.03 / void (0.65, 0.61) | 0.39 / void (0.39, 0.38) | 1.15 / void (0.63, 0.60) | no verdict | no verdict | no verdict |

Every run delivered bit-exact. Every P run was valid, with no collision over 0.06 s. On `wgnm15` both L runs were void
and are read for their trace only. The first (13:45–14:16) had 3 late blocks and the re-run (14:46–15:16) had 4. Each
was one stall of the medium of 0.07–0.09 s on consecutive blocks, at 1097 s and 1057 s. The registration allows one
re-run, so the cell has no valid control. Both stalls fell in the all-local arm, where the bench-b runs the medium,
A and B; x86-box's run of the same cell had none. All three `wgnm15` runs lingered to the 1800 s cap after delivery (P
at 1626 s, the voids at 1722 s and 1523 s). Read against the voids, P is 1.06x and 0.94x, and its reply gap is 0.38 s
and 0.42 s longer, under F-P3's 0.5 s.

`wgn0`'s 1.245x is the control's slower timeline on one seed: L keyed 32 times to P's 26, and its longest B silence (110
s) matches P's. It is untraced; it is not x86-box outrunning the bench-b.

## What it means

- x86-box holds a session as the responder on the strong path, on `moderate` fading and at 0 dB: every P run bit-exact
  and valid, goodput 0.98–1.00x the bench-b where the timelines match, every bar held.
- Its cost shows only in the reply. Its costliest decode window takes 2.1–2.8x the bench-b's CPU, and B answers
  0.15–0.29 s later on the strong cells and about 0.4 s later at depth. Nothing collided, and nothing crossed a bar.
- Against the CM5 (2026-12-07), x86-box holds where the CM5 lost 22–30% (`mpm15` 0.78x, `wgn0` 0.70x there). The trees
  differ: the CM5 ran `f4a0cc08`, before 2ad's fix of the doomed first-frame decode that caused those losses. The
  comparison is therefore not of the machines alone.
- At −15 dB there is no verdict: the control was void twice, on a stall in the all-local arm, not on x86-box.
- Found on the way, outside the bars: Ubuntu 26.04's `rigctld` (Hamlib 4.6.5) answers the station's extended PTT read
  (`+t`) on the Dummy rig with `RPRT -11`, before and after `\set_cache 0`, where Debian's 4.7.2 answers it (probed on
  x86-box 15:00 JST). The Linux package takes Hamlib from the distribution. Whether a real rig's backend under 4.6.5 fails
  the same way is untested, and a station that cannot read PTT back refuses to key. A Linux tester's first session is
  the test (BACKLOG A6).
- A7 closes on this: a user's x86 machine of 2016–2018 holds a session as the responder in real time, `stack-sim`. Not
  measured: x86-box as the initiator, a real codec on it.
