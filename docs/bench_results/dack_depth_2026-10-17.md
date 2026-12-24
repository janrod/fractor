# The detected ACK at depth: a false-detection defect found and fixed (2026-10-17)

Dated record; not edited after the fact. The station keys its acknowledgements as detected ACKs by default
(`--detected-ack`, since 2026-09-30), proven on the bench at strong SNR. Whether they work in the station's
own full-ladder sessions at depth had never been measured (research list item 2, 2026-10-17). Evidence
class `passband-sim`: `run_crawl_fidelity_e2e.one`'s full-ladder session (48 kHz, robust control latched
after the coherent CONNECTs fail, the streaming receiver with the crawl detector, real audio through
`RadioChannel`, AWGN), coded against detected ACK, paired by seed. Harness `scripts/run_dack_depth.py`,
reading rule written before the first run.

## The instrument, twice

The first run sent 60 B, which fits one 110-byte frame on the deep data rungs: one acknowledgement a
session, and the first is always a full frame, so no detected ACK was keyed. Uninformative, not a pass.
Re-run at 1500 B (about 14 frames), with an SNR whose detected arm keys none reported VOID.

## Before the fix (2 seeds, 1500 B)

| SNR@4k | coded: time | detected: time | detected ACKs heard / keyed |
|---|---|---|---|
| −11 dB | 817–818 s | 994–997 s | 12 / 8 |
| −15 dB | 937 s | 1256–1366 s | 10 / 6 |
| −20 dB | 3332–3718 s | 2639–2884 s | 2 / 15 |

More heard than keyed. A trace of one −15 dB session logged every key and every detection: the responder
keyed 3 detected ACKs and the initiator heard all 3, plus 2 more, on 6.5 s and 7.1 s windows where nothing
was keyed. **False acknowledgements**, which suppress resends until a full ACK corrects them: the extra
key-downs and the 18–31% slower sessions.

## The defect

`modem.detected_ack.DetectedAck.detect` zero-pads audio shorter than the code plus the search window, and
normalises each segment's correlation by that segment's energy. Past the received audio the energy falls
to its floor, and a correlation leaking in from the real samples, divided by that floor, reads as a huge
statistic. On pure noise (`DackPhy.detect`, the station's own call):

| noise window | fired, before | fired, after the fix |
|---|---|---|
| 5 s | 60 / 60 (all on the 24 576-chip code, ~12.3 s long) | 0 / 60 |
| 7 s | 60 / 60 | 0 / 60 |
| 10 / 25 s | 0 / 60 | 0 / 60 |

The bench never met it: the detector runs only when nothing coded decoded, which at strong SNR is rare.
Deep sessions produce short failed windows all the time. **Fix (a defect, ungated):** score only lags at
which the whole code lies inside the received audio. A real ACK at each design length + 3 dB is still
found 20 / 20. Pinned by `modem/tests/test_detected_ack.py`. Integrity was never at risk: by design a false
ACK only delays a resend (`prd_ack_ir_2026-09-29.md`, the provisional acknowledgement).

## After the fix (6 seeds, 1500 B)

| SNR@4k | coded: key-downs, time | detected: key-downs, time | detected ACKs heard / keyed |
|---|---|---|---|
| −11 dB | 19, 816–826 s | 19, 820–831 s | **18 / 18** |
| −15 dB | 19, 935–939 s | 19, 940–943 s | **18 / 18** |
| −20 dB | 53–59, 3321–3718 s | 36–54, 2213–2994 s | **3 / 41 (7%)** |

* −11 and −15 dB: the rule holds; every keyed ACK is heard, nothing false, sessions within 0.5% of coded.
* −20 dB: by the rule as written it reads LOSING (7% heard, far below the 24 576-chip code's −20 dB design
  point), yet every session completes, and 1.2–1.6× faster than with coded ACKs. That a mostly-missed short
  ACK beats a long rung-18 coded ACK is a hypothesis, not traced. It goes to the owner as a research
  question (the code's in-session reach at −20 dB, and whether its sizing or the fallback should move), not
  as a defect.
