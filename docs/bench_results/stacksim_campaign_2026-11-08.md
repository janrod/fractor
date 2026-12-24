# stack-sim's first campaign: six scenarios on three machines, and what the real-time stack does at depth (2026-11-08)

Dated record; not edited after the fact. Evidence class `stack-sim` ([protocol](../reference/stacksim_test_protocol.md),
[PRD](../reference/prd_stack_sim_2026-11-08.md)). Medium on the bench-b, station A (initiator) on the laptop (M2 Max),
station B (responder) on the Mac Mini (M2 Pro) through its ssh session's reverse forward; `main` `4e17e96` on all three
(the jitter buffer of `f041345` not yet deployed). 30 000 B per run, cap 1800 s, AWGN only. Scored on the last session in
each log (`scripts/stacksim/run.py`), timelines in `plots/stacksim/campaign4_2026-11-08_*.png`.

An earlier three-machine campaign the same evening is void: the stand-in's paced audio let a station's own decode starve
its output and put 50–110 ms of silence inside real bursts (PRD §5).

| scenario | time | goodput | DATA frames sent → decoded | collisions (total) | SNR estimate − truth, A→B | rate vs best (median) |
|---|---|---|---|---|---|---|
| static +12 | 118 s | 2034 bps | 39 → 39 | 0 | −0.14 ± 0.14 dB | 1.00 |
| ramp +12 → −6 (4.5 dB/min), 6 min, back | 728 s | 330 bps | 114 → 112 | 3 (8.9 s) | −0.14 ± 0.35 | 1.00 |
| fade +6 → −6 for 600 s | 955 s | 251 bps | 54 → 54 | 0 | +0.45 ± 2.42 (window-edge reads) | 1.00 |
| wander (σ 4 dB, τ 210 s, independent per direction) | 523 s | 459 bps | 112 → 106 | 1 (0.7 s) | −0.18 ± 0.68 | 1.00 |
| real trace (New Zealand / Sydney, 2026-11-07, from minute 40) | 188 s | 1277 bps | 39 → 39 | 0 | −0.02 ± 0.18 | 1.00 |
| asymmetric +10 forward, −3 return | 1546 s | 155 bps | 164 → 136 | 2 (9.2 s) | −0.17 ± 0.38 | 0.68 |

Every run delivered bit-exact and closed clean; the medium was never late; two harmless underruns (inside a reply's
leading keying silence, behind the ssh tunnel), since buffered.

* **Tracking works.** On the ramp A stepped 2 → 13 → 3 → 10 → 8 → 9 on time going down and climbed back on the first
  fresh report; the median burst ran the fastest rung the station's own floors allowed, in every scenario but one.
* **At depth both stations spend 3–14 s of CPU on windows that hold only an acknowledgement or nothing**, on most turns
  of the ramp's −6 dB trough (both machines). Each collision coincides with one: the late reply misses the peer's
  listen ceiling and the peer's recovery keys into it. Per-pass costs are being measured (`turn_timing.pass_costs`).
* **Report-bearing replies ride the anchor (rung 3, floor +1.0 dB) whatever the data rung.** While A's data ran on rung
  10 (floor −3.0), B's KEEPALIVEs at −1.4, −3.7 and −6.2 dB on rung 3 were lost, and A learned of the descent only by
  its three-miss fallback. On the asymmetric path this costs most: forward data decodes on rung 2, the −3 dB return
  loses most replies, A resends whole bursts (46 retransmits), and the fade fallback never latches because some short
  acknowledgements still get through: 155 bps against the forward path's ~1800. This is the deviation
  `prior_art_arq.md` already lists ("control on the anchor rather than below the data entry"); Mercury keeps all
  control on its most robust mode.
* **The 0.5 s short acknowledgement is not detected at −4 dB;** its 2.5 s form is at −6 dB.
* **Upshift is one step per report:** after the fade lifted to +6 dB, A climbed robust 9 → 10 → 13 over two reports
  (~40 s) where its floors allowed 13 at once.
* B's single-frame robust bursts are planned as 2–3 receive slots, so a window's `slots` is not frames sent; the score
  counts frames sent from the transmitter's log.
