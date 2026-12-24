# Two shipped behaviours found under SP-3's F5: deaf hold windows and a rung-3 SNR bias (2026-11-14)

Dated record; not edited after the fact. Found while tracing F5 on SP-3 §7.1
([record](sp3_turbo_budget_2026-11-13.md)). Both are `main`'s shipped behaviour, present in every arm including
shipped. `stack-sim`, the 2j cells (AWGN, scripted fades), four arms: shipped (`S_`, the 2j night), §6 (`B_`), §7
(`C_`, five cells), §7.1 (`D_`).

## 1. A long window's two crawl decodes are spent on noise, and the window goes deaf

Gate 12 gives each receive window `CRAWL_DETECT_WINDOW_DECODES` = 2 crawl decodes. That is the path robust frames are
decoded on while the window's plan is coherent. Once both are spent, every later detection is refused
(`crawl_detect_refused`). Speculative and ceiling decodes run the coherent plan and do not decode the robust frame.

At depth a station's window can run far longer than one peer turn:
- a responder's hold window: 150–742 s ceilings on these cells;
- a stuck-carrier window.

Noise detections in the silent stretch before the peer keys spend both decodes, and the window then sits deaf through
the peer's robust bursts until its ceiling.

**Two traced cases** (§7.1, B the responder, the A-to-B path at +6 dB or −6 dB):
- **ACK path to −13 dB, seed 2.** B's window ran 477 s against a 447.8 s ceiling. A keyed four single-frame rung-7
  bursts into it over a clean +6 dB path. Both crawl decodes went on detections before A's first burst, 97 detections
  were refused, and B heard nothing. The cell ran 1.179× shipped.
- **−6 dB fade, seed 2.** B's window ran 383 s against a 742 s ceiling. Of A's four bursts, B heard only the last, with
  18 detections refused. The cell ran 1.151×.

**Across all arms**, counting windows that span two or more of the peer's key-downs with at least 10 crawl decodes
refused:

| arm | such windows | peer key-downs unheard in them | window time |
|---|---|---|---|
| shipped (15 cells) | 10 | 33 | 4689 s |
| §6 (15) | 8 | 31 | 3968 s |
| §7 (5) | 4 | 22 | 2397 s |
| §7.1 (partial) | 5 | 20 | 2333 s |

Not every unheard key-down was decodable: some fell below their rung's floor in the fade. Still, a deep shipped
session routinely spends minutes in a window that cannot hear its peer, and which windows go deaf depends on where
noise happens to fire. The randomness shows in F5's spans: a cell's span moves 15–30% with that luck alone.

**Recommendation, for the owner (gate 12 is the owner's):** replenish the window's crawl budget by one decode for
each full peer turn that elapses in it, the longest `full_turn_s` of the rungs it schedules. A window as long as one
turn keeps today's two decodes; a hold window keeps hearing. Falsifier, to write before any run: the 2j cells on
stack-sim, shipped against the refill, two seeds an arm. It fails if any cell is undelivered, if the deaf-window count
does not fall, or if any cell's span exceeds 1.05× shipped.

## 2. Rung 3's SNR estimate reads 0.3 dB low, which locks a +6 dB session on rung 3

On the recovered +6 dB stretch of the fade cells (after 720 s, every arm, scheduled exactly +6.0 dB@4k by the
medium):

| rung of the decoded burst | bursts | reported SNR, median (IQR) |
|---|---|---|
| 3 | 111 | 5.73 (5.67–5.78) dB |
| 13 | 24 | 6.03 (6.01–6.06) dB |

The step-up to rung 13 lies between the two readings.
- **A session on rung 13 when the fade clears** reads 6.0 dB and stays on rung 13.
- **A session on rung 3** reads 5.7 dB and stays on rung 3: eleven 9-frame rung-3 bursts against five rung-13 ones on
  the −13 dB cell, seed 1. That made §7.1's cell 1.317× shipped, with no SP-3 mechanism involved: F5b held, and the
  overrun fell from 39.4 to 16.5 s.
- **On a real path** the bias only moves a boundary by 0.3 dB. Here it decides the tail of every fade cell that
  recovers to exactly +6 dB.

**Recommendation:** measure rung 3's estimator bias on the chain (`passband-sim`, AWGN and `moderate`) before
calibrating. A correction changes rate selection, so it is the owner's call.
