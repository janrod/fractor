# Phase C's fires traced: wgnm2 is a rate-selection coin toss, mpg5 s5's overlap is the silent-window overrun (2026-11-24 morning)

Dated record; not edited after the fact. Evidence class `stack-sim` (the logs of the phase C grid on `b8771b4`,
[record](frame_driven_phaseC_grid_2026-11-24.md)); read on the laptop after its lane ended.

## F3 on wgnm2 (−3.25 dB@4k): which rung the session ends on, not the receiver

Each session's goodput is set by one decision: whether A upshifts from rung 8 to rung 10 once, 240–325 s in. With it
a session delivers at 222–228 bps, without it at 199.6–200.1 bps. The candidate upshifted on 2 of 6 seeds (s4, s5),
main on 5 of 6 (all but s4); two-sided Fisher exact p = 0.24. The SNR the responder reports is the same in both arms
(seed 6, its rung-8 readings: candidate −3.57…−3.16 dB, main −3.81…−3.12 dB): the rung 8/10 boundary sits at the
cell's own SNR, so one reading on either side of it decides. The candidate's opening is faster on that seed (the
coherent CONNECT heard at 4.8 s; main missed it and opened on rung 7 at 24.6 s). The falsifier fires as registered;
the cause is the rate selector at a boundary, the WS-C class of mpg5's rung 13
([record](frame_driven_steps7_9_2026-11-23.md)), not the receiver.

## F4 on mpg5 s5: two silent windows overran their ceilings, and the recovery keyed into the peer

A's window (ceiling 5.7 s) ran 63.7 s on speculative decodes, closed silent, and A keyed an 18.2 s rung-9 resend.
B's window (ceiling 34.4 s) ran 66.5 s; when its loop reached the timer, A's robust frame had been on the air 5.4 s,
too young for its preamble to be detected, so B's window closed silent and its recovery KEEPALIVE keyed into the
resend (the medium's 2.35 s overlap at t = 432 s). Rule 5's look past a silent ceiling had long elapsed, because the
window was already 32 s past it. This is audit row 5.5, the overrun the plan's B3 bounds
([PRD](../reference/prd_speculative_decode_bound_2026-11-23.md)); F5's fading cells (mpg10, mpg5) and F8 trace there
too.
