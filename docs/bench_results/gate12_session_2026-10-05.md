# Gate 12 (O2 crawl burst detector) landed OPT-IN: what the session tests found

**Owner gate 12, taken 2026-09-28:** O2 is a split-baud preamble detector that ends a robust-rung
window at the detected burst's end instead of at its ceiling. It never landed then; its receiver A/B
and end-to-end session were unrun.
**Landed 2026-10-05, opt-in, default off** (`--crawl-detector`), per the owner's pass rule.
Evidence class `passband-sim` throughout. Detector: `modem/crawl_burst_detector.py`.
Receiver: `arq/streaming_rx.py`.

## Receiver A/B (`run_crawl_receive_fidelity.py det-ab`) — all four falsifiers hold

Paired on identical audio, `ccir_moderate`, with the detector against without. Latency is how long the
window stays open after the burst ends (median).

| point | without | with | decodes |
|---|---|---|---|
| rung 16 at −11 dB | +8.45 s | +0.27 s | 15/15 both |
| rung 17 at −15 dB | +22.33 s | +0.32 s | 16/16 both |
| rung 18 at −20 dB | +36.23 s | +0.30 s | 16/16 both |
| rung 19 at −11 dB | +21.27 s | +0.30 s | 15/15 both |
| idle deep CONNECT at −15 dB, 1 s into the window | +64.79 s | +0.29 s | 12/12 both |

* **F_lat:** every blind window ends within 1 s of the burst, never early.
* **F_loss:** no discordant decode anywhere.
* **F_seen:** where the energy tracker already worked, the stops are identical.
* **F_idle:** the idle CONNECT resolves at its end at every offset.

The table is unchanged after the threshold recalibration and the damage bound (v2 run, explicit arms).

## The session test (`run_crawl_fidelity_e2e.py`, full ladder, −15 dB@4k, 1500 s cap)

| version | completed (with / without detector) | receive CPU (with / without) | diagnosis |
|---|---|---|---|
| as built (1 false alarm per 600 s) | **0/3** / 3/3 | 1.8× | 38 detections, 23 at times with nothing on air; 49 scheduled decodes, 6 hits |
| recalibrated (1 per 6000 s) | 2/3 / 3/3 | — | half the detections were mis-timed real bursts |
| + damage bound (landed), 8 seeds | **8/8** / 8/8 | **2855 / 2415 s (+18%)** | finishes sooner on 6 of 8 seeds (median 1417 / 1434 s) |

**What was found:**

* **False alarms on noise.** At 1 per 600 s per pattern length, about an hour of listening per session
  gave about 20 noise detections. Each bought up to six whole-buffer robust decodes. The detector was
  recalibrated to 1 per 6000 s (`noise --hours 40 --heldout-hours 10`). Held-out rates are
  0.80 / 0.91 / 0.31 per hour, and 0.2 / 1.1 / 0.5 through the 48 kHz station path, against a 0.6/h
  target. **The reach cost:** 6 of 276 decodable bursts go undetected (2%), all below their rung's
  floor. A missed detection loses no decode; the window still decodes at its ceiling.
* **Mis-timed real bursts.** After recalibration, 16 of 32 detections in a failing seed had start
  times when nothing was on the air (checked against the channel's own emissions log). They sat about
  one preamble length before short-preamble bursts, and there were also payload re-crossings 11–25 s
  into long-preamble bursts. **Their mechanism is not identified.** A noise-floor guard (median
  per-symbol energy against the window's opening noise) was built in measurement mode and
  **falsified**: rung 18's real hits at its floor sit at about 1.0×, and the mis-timed ones overlap
  the hits' range.
* **The damage bound that landed (owner choice).** At most 2 detection-triggered decodes run per
  window (`CRAWL_DETECT_WINDOW_DECODES`), and a miss drops the whole detection, so the window returns
  to its ceiling rule.

**Verdict against the owner's pass rule** ("complete as often as without, at no more CPU"):
completion passes (8/8), **CPU fails (+18%)**. Median reply latency is also higher (6.5 against
4.6 s), even though median session time is slightly lower. So it lands **opt-in, default off**. The
reachability row is `opt_in`, the harness arms name the setting explicitly, and the station default
is unchanged from before gate 12.

## Open

* **The mechanism of the mis-timed detections.** Fixing it, rather than bounding it, is what would
  make default-on pass.
* **Bench and sky A/Bs**, now possible with `--crawl-detector`.
* **The +18% CPU.** It matters for the Pi (G4) more than for the laptop.
