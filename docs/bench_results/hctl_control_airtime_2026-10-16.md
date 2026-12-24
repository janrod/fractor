# H-ctl re-scoped: control is most of a robust session's airtime (2026-10-16)

Dated record; not edited after the fact. Evidence class `sim` (protosim). BACKLOG H-ctl (tiered robust
control, owner GO for the direction 2026-10-07) was to be re-scoped after rung 26 and S2-r8; S2-r8 was
fixed 2026-10-16 ([record](s2r8_strand_2026-10-16.md)). This is the measurement that re-scope starts
from. No shipped code changes.

`scripts/run_hctl_control_airtime.py`: robust sessions (robust control, `moderate`, 3 kB, 8 seeds each, all
completed) on the tree at `9de4a9d`. Every key-down is classed as data (it carries a DATA frame) or
control-only, and the control airtime is split by the rung it flew on.

| SNR@4k | median session | control-only share of key-down time (median) | control airtime by rung |
|---|---|---|---|
| −5 | 910 s | **70%** | 18: 44%, 21: 43%, 17: 9%, 8: 2%, 20: 1% |
| −8 | 1073 s | **66%** | 18: 38%, 19: 37%, 17: 15%, 21: 9%, 8: 1% |
| −12 | 1363 s | **59%** | 18: 30%, 26: 28%, 19: 22%, 17: 19%, 8: 1% |
| −15 | 1961 s | **56%** | 26: 51%, 17: 27%, 18: 21%, 8: 1% |

* **Control is most of the airtime** in a robust session at −5…−15 dB: 56–70% of key-down time carries
  no data.
* **Rung 18 is the largest single control rung at −5 to −12 dB.** It carries 30–44% of control airtime,
  in 45.8 s frames, where the path would carry rung 19's 4.16 s short frame. That is the establishment
  CONNECT / CONNECT_ACK, which robust establishment puts on rung 18 whatever the depth, plus deep lean
  control.
* The rest rides the data rungs the mirror selects (19, 21, 26).

**What it means for H-ctl.** The tiered-control direction (the anchor at or above rung 8's floor, the
rung-19 short frame to −11 dB, rung 17 to −17, rung 18 below) is aimed at the larger share of robust-session
time. The next step is its design and a falsifier written before any build. The incumbents' baseline is a
short dedicated control waveform (VARA's 842 ms ACK; PACTOR's 0.12 s control signal). Establishment is the
open question: the path is unmeasured before the first CONNECT, so a depth-tiered CONNECT needs a probe or
a ladder of attempts.
