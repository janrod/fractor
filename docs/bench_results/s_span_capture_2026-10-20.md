# S-span reproduced and captured: the detected-ACK search stalls the streaming loop past its arena (2026-10-20)

Dated record; not edited after the fact. Evidence class `RF-bench` for the capture, `sim` (laptop replay of the
captured window) for the profile. BACKLOG S-span; follows [`depth_pair_2026-10-20.md`](depth_pair_2026-10-20.md),
whose flags session crashed with the window unsaved. Instrument: `StreamingReceiver.overflow_dump_path` (10d5c4a)
saves the arena and the loop's state before the receiver raises. Logs `~/fractor-bench-data/2026-10-20_bench/s180`.

**Session 180** repeated session 179 (IC-7300 on the Mac Mini → FTX-1F, `--expected-end-decode --reply-sized-search`
on both, 1500 B, the same operating point). It moved data on rungs 26 and 19 with every reply a detected ACK the
IC-7300 heard, then crashed the same way in its 15th window: "capture span exceeded max_span_s = 61.2 s".

## What the dump shows

| field | value |
|---|---|
| ceiling `listen_s` / arena `max_span_s` | 28.6 s / 61.2 s |
| polls before the overflow | 178 (17.8 s of polling) |
| one `read_new()` at the overflow | **27.3 s of audio**: the loop was blocked 27 s inside one iteration |
| the carrier tracker | up at 0.96 s, dropped at 26.35 s (a 25.4 s burst, a rung-19 frame), then `on` and `awaiting_recovery` with its level at the floor (peak 0.00319 vs floor 0.00322) |

So the window outlived its ceiling because the tracker still held a carrier it was waiting to see recover, and then
one blocked iteration delivered more audio than the arena (sized in audio time: ceiling + one burst + 4 s) could hold.

## Where the 27 s went

* The Mac Mini is not slow: one rung-19 robust decode costs 0.26 s on it and 0.26–0.29 s on the M2 Max (`sim`).
  Its two background indexers each held a core, which this does not show to matter.
* One `AdaptiveLink.receive` on the captured window (laptop replay, detected ACK armed, the reply-sized window at its
  12 s cap as the session's 6.9 s replies grow it) took **7.0 s of CPU, 5.0 s of it in `DackPhy.detect`**. The robust
  decoders took 1.9 s. A miss costs 1.0 s at the shipped 3 s search and 4.2 s at 12 s (60 s of noise).
* The streaming loop calls `receive` several times per deep window, the crawl detector's scheduled decodes, the drop
  hint and the end-of-burst decode, and each call that decodes nothing re-runs the detector over the same leading
  audio. Four or five such calls at 12 s are the 27 s.

## Reading

S-span is flag-related: `--reply-sized-search` multiplies a per-call cost that the loop pays repeatedly, and a false
carrier hold leaves the stall inside a window that should have closed. The shipped arm pays the 3 s version of the same
cost, which is consistent with its 17–31 s per-window decode times in session 178. Fix candidates (defect, ungated):
run the detector once per window span rather than once per `receive`; never hold a window past its ceiling on a
tracker whose level is at the floor; and resolve, rather than raise, a window that has passed its ceiling. Not
shown: which of the loop's calls ran in this window, and the shipped arm's own overflow margin.

## A correction to the depth pair

The IC-7300's reverse-path readings that looked scattered are mostly right: two decoded windows of session 179 give an
independent in-band SNR of +1.8 … +2.1 dB@4k against the station's +2.46 / +2.35. So at 0.5 W the FTX-1F → IC-7300
path ran near +2 dB on robust frames, about 13 dB stronger than the forward path, and the outliers are the low
readings (−0.2 dB in 176 at 3 W, −16.8 dB in 177). The shipped arm's lost detected ACKs (3 of 10 heard) were therefore
not lost to SNR but most likely to timing, the failure H-dack20 targets. Shipped's reply latency ran 20–89 s and the
flags arm's 1–7 s (`turn_timing`), which is H-ceil's mechanism, as the sim predicted.
