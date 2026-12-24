# PRD — continuous receive: no robust frame lost at a window edge

**Status: Landed default-on 2026-10-06 night** (owner mandate, overnight task, decisions by best
practice and recorded in [`DECISIONS.md`](../DECISIONS.md)). Results:
[`continuous_receive_2026-10-06.md`](../bench_results/continuous_receive_2026-10-06.md).
Evidence that started it: [`bench_defaults_2026-10-06.md`](../bench_results/bench_defaults_2026-10-06.md)
(B1b). Instrument: `scripts/run_idle_straddle.py`.

## Problem, measured

On `RF-bench` B1b two of three 84 s rung-18 CONNECTs were lost because each straddled the boundary
between the responder's 150 s idle listen windows, and the third decoded only at the window's
ceiling, 64 s after it ended — which put the CONNECT_ACK after the initiator stopped listening.
Reproduced in `passband-sim` at −9 dB@4k (`run_idle_straddle.py`, 4 seeds per offset): the shipped
receiver loses every CONNECT that starts 2–25 s before the ceiling and decodes the rest 6–62 s late.

Two mechanisms, both window-scoped:

* **The ceiling fires mid-frame.** The ceiling only fires with the carrier down, but the energy
  tracker cannot see a weak robust carrier until 25–40 s of it has arrived.
* **Each window starts empty.** The capture discards audio between windows
  (`SoundCardStreamingCapture`, "between captures the callback discards audio"), so the next
  window cannot reach back to a frame already in progress.

## What the incumbents do

ARDOP and VARA demodulate continuously: an always-running leader search over the incoming audio,
and a frame decoded when its known length has arrived. There is no window edge for a frame to fall
into. ([`prior_art_arq.md`](prior_art_arq.md) "Nobody guesses at turnaround timing".)

## Solution — the incumbents' property, on our streaming receiver

1. **Continuous detection.** The crawl burst detector (gate 12, `modem/crawl_burst_detector.py`)
   finds a robust frame's preamble anywhere in the stream, holds the window open until the frame
   is off the air, and decodes it there (+0.3 s), not at the ceiling.
2. **Continuous history.** Every capture backend keeps recent audio and `start(lookback_s)` opens a
   window that far in the past (`radio/streaming.py`, `arq/wallclock_sim.py`). An idle window that
   directly follows an idle window which decoded nothing, with nothing keyed in between, opens one
   longest-robust-preamble earlier (`arq.streaming_rx.idle_lookback_s`: 16.1 s for rung 18's L384
   plus a 2 s guard). With (1) holding any frame whose preamble was seen, only a frame whose
   PREAMBLE straddles the boundary needs the lookback, so it is bounded by the preamble, not the
   frame. Station `--continuous-rx` (default on); the `rx` record logs `lookback_s`.

**Never hears itself.** The lookback applies only idle → idle, where the responder never keys, so
our own transmission cannot be in it.

## Review — falsifiers, written before the 4-arm sweep ran

* **F_C1** — with both pieces, the straddling CONNECT decodes at every offset: ≥ 3/4 seeds at each
  offset in (0, 84) s and ≥ 95% overall, at −9 dB@4k.
* **F_C2** — no regression: no seed that the shipped receiver decodes is lost by the continuous arm.
* **F_C3** — each piece is necessary: lookback alone (detector off) still loses most straddlers
  that start 8–25 s before the ceiling, and the detector alone loses some that start ~2 s before.
  If either piece alone passes F_C1, the other is unnecessary and must not ship.
* **F_C4** — a window after our own key-down never gets a lookback (unit test).

The detector's default flip has its own criteria (below), because it was held opt-in on CPU and on
detections whose mechanism was unexplained.

## The detector's default — criteria written before the session A/B ran

Gate 12 held the detector opt-in on the owner's pass rule, "complete as often as without, at no more
CPU": completion passed 8/8, receive CPU failed at +18% (`gate12_session_2026-10-05.md`). Its excess
decodes came from the mis-timed detections, now explained and fixed (cross-length suppression,
[`continuous_receive_2026-10-06.md`](../bench_results/continuous_receive_2026-10-06.md)). Re-run on the
same harness and operating point (`run_crawl_fidelity_e2e.py --ladder full --snr -15
--max-virtual-s 1500`, seeds 1–8, `real` arm, `det` vs `nodet`, continuous receive on in both):

* **D1 completion**: the detector arm completes at least as many seeds as without.
* **D2 CPU**: total receive `process_time` with the detector is no more than without, within 5%
  (same machine, same run, interleaved jobs). Above +5% the detector stays opt-in.
* **D3 noise**: the false-alarm calibration is untouched by the fix (it changes scheduling only, not
  the correlators or thresholds), so no new noise run is needed; asserted by diff.

If D1–D3 pass, the detector goes default-on with `--no-crawl-detector` as the kill switch, which also
makes continuous receive whole: lookback alone loses the x = 25 s straddlers. If D2 fails, continuous
receive still ships (lookback alone never decodes less than the shipped receiver, F_C2 on the
`lookback` arm), and the detector stays opt-in with the cost recorded.

### Result, and the scoped variant — criteria written before its run

**D1 passes, D2 fails.** Quiet re-run (8 jobs, nothing else on the machine): 8/8 completed and
bit-exact in both arms; receive CPU 2465 s with the detector against 2132 s without (**+15.6%**;
the first, loaded run read +13.9%); median reply latency 4.9 s against 3.7 s. So the detector as
built stays opt-in. The excess is now explained (evidence record, "Where the detector's CPU goes"):
in session windows one preamble pattern names several geometries and the shorter candidate's
decode fires inside the real frame and misses, while A3's scheduled end (default since
2026-10-06) already ends those windows from the first decoded frame.

**Hypothesis: the detector's benefit is in idle windows, its cost in session windows.** Variant
`crawl_detector="idle"`: the detector is built only for a window opened while the session is idle,
the one where nothing announces a length and where B1b lost its handshake. Same harness, seeds and
operating point; it passes, and becomes the default, only if all of:

* **D1** completes at least as many seeds as without the detector;
* **D2** total receive CPU within 5% of without;
* **D4** median reply latency no worse than without by more than 0.3 s;
* **F_C1** still holds on the straddle sweep (idle windows are unchanged by construction, so this
  is a check that the scoping did not switch the detector off where it is needed).

**Result: passes.** D1 8/8; D2 2165 s against 2151 s (+0.6%); D4 3.69 s against 3.70 s; F_C1 40/40 at
−15 dB, all 0.28 s after the frame ends. The idle scope is the default.

## What this forecloses, and what it leaves open

* **Not forecloses**: `--crawl-detector-scope all` keeps every-window detection for A/Bs.
* **Left open**: the geometry ambiguity (one preamble pattern, several frame lengths) is why
  session-window detection costs CPU; the incumbents' answer is a frame-type header after the
  leader, a wire change. The protosim window model (`arq/rx_window_model.py`) has no idle-scope
  variant yet. And none of this has run on a rig: the B1b bench re-run is the proof.
