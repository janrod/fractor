# The new defaults on real radios: a robust session opens at depth, and two receiver gaps show

**2026-10-06 evening · `RF-bench`** · FTX-1F (bench-b, Apple M1 Pro) → IC-7300 (Mac Mini,
Apple M2 Pro), dummy loads, 28.580 MHz PKTUSB, FTX-1F at 10 W, `main` `e3c0f35` on both stations
(N1, A1–A4 defaults live). Tone check before each run: forward +12.8…+13.2, reverse +16.2…+16.4 dB.
Logs: `/tmp/fractor_bench/2026-10-07/` on the stations.

## B1a — normal level (A5's settings: drives 0.09 / 0.15, 20 kB)

**Not delivered in 1500 s; a regression against A5**, which delivered 20 kB on rung 8 in 522.6 s at
the same level. Sequence: the coherent CONNECT went unanswered once, robust establishment opened
the session, and the robust estimator then reported −2.0…−4.0 dB@4k, so the selector kept data on
rung 19 (57 bps, one 110 B chunk per 25.6 s key-down) and later rung 17. On the same bench the
coherent receiver measured +1.5…+1.7 dB (A5/A6) and rung 8 worked; rung 20 failed here.

**Cause:** the two receiver families report SNR ~4 dB apart on one channel, and the selector
prices every rung on that one number (C3, the per-family calibration gap, latent while the default
ladder was coherent-only). The A4 upshift (U1c) fires only near the robust estimator's ceiling, so
it never climbed. Two incumbent fixes are candidates: per-mode SNR offsets (Mercury) and
delivery-driven probe-up (VARA ACK2, PACTOR CS4/CS5). BACKLOG.

## B1b — weak level (drives 0.03 / 0.05, 1 kB)

**Robust establishment worked: a rung-18 CONNECT decoded at −9.4 dB@4k**, where the three coherent
CONNECTs went unanswered (on 2026-10-06 this level could not open a coherent-only session at all).
**But no session formed**, for two receiver reasons, both on the responder's window-scoped
receive (responder clock, s):

| rung-18 CONNECT | on air | responder window boundary | result |
|---|---|---|---|
| #1 | 311 → 395 | 333 | straddled two windows, lost |
| #2 | 489 → 573 | 504 | straddled two windows, lost |
| #3 | 673 → 763 | 675 | inside one window — decoded, **but only at the window ceiling, 827 s, 64 s late** |

The late decode put the 84 s CONNECT_ACK (827 → 911) after the initiator's listen window had
expired; the initiator re-keyed CONNECT #4 at ≈ 854 over the arriving ACK, then gave up on its
CONNECT retry count (7 key-downs).

**What it says:** a window-scoped receiver costs deep sessions twice — frames lost at window
boundaries, and frames decoded up to a window late, which breaks the handshake's timing. ARDOP and
VARA receive continuously and decode a frame when it completes. That is the overnight task
(owner, 2026-10-06): continuous robust detection. Same straddle defect was seen 2026-09-14.
