# Deep turns wait for the ceiling; decoding at the commanded rung's end takes a −20 dB session 0.36× (2026-10-18)

Dated record; not edited after the fact. Found tracing H-dack20 ([record](dack_trace_2026-10-18.md)):
at depth the responder resolves a rung-26 DATA burst at its window ceiling, ~30 s after the burst ends.
Evidence class `passband-sim`: the station's full-ladder session of `scripts/run_dack_depth.py` (1500 B,
one-way, 6 seeds, AWGN, the streaming receiver with the crawl detector on every window). Harness
`scripts/run_crawl_expected_end.py`, reading rule written before the run; rows
`results/crawl_expected_end/`. The shipped arm, re-run here for its window tally, reproduced every
committed row (`results/dack_depth/runs_fixed.json`) exactly. SNR labels are the coherent anchor's; robust
frames run 6.6 dB above them (natural drive).

## The mechanism

The O2 crawl detector finds a rung-26 burst (12/12 at −15 … −10 dB of its own SNR) and schedules a
decode at the end of every candidate geometry of the detected preamble length, shortest first. Rungs 17,
19, 20, 21 and 26 share the 192-symbol preamble, and the candidates include control frames. Gate 12's
damage bound (owner, 2026-10-05: `CRAWL_DETECT_WINDOW_DECODES` = 2, a miss drops the whole detection)
spends both decodes on geometries that end while rung 26's 42.6 s frame is still on the air. The window
then falls back to its ceiling, whose decode finds the frame. Rung 26 landed on 2026-10-14, after the
bound was set.

## The arm

``expect`` copies the incumbents' rule, a burst's end from the known length of the mode the peer was told
to use (`prior_art_arq.md`, "Nobody guesses at turnaround timing"). In the responder's in-session windows
(the DATA receiver in this one-way scenario), a detection whose candidates include the commanded rung's
link (`AdaptiveLink.rx_rung`) schedules that geometry's end only. The 2-decode budget and the miss rule
are unchanged; it adds no decode. A diagnostic, not a design.

## Measured

| dB@4k | ACK | shipped: median, key-downs | expect: median, key-downs | expect / shipped | responder windows stopped before the ceiling, shipped → expect | median reply latency, shipped → expect |
|---|---|---|---|---|---|---|
| −11 | coded | 820 s, 19 | 821 s, 19 | 1.00× | 42/48 → 42/48 | 0.97 → 0.97 s |
| −11 | detected | 825 s, 19 | 825 s, 19 | 1.00× | 24/48 → 24/48 | 1.85 → 1.85 s |
| −15 | coded | 936 s, 19 | 945 s, 19 | 1.01× | 42/48 → 42/48 | 0.88 → 0.91 s |
| −15 | detected | 942 s, 19 | 951 s, 19 | 1.01× | 24/48 → 24/48 | 2.09 → 2.15 s |
| −20 | coded | 3622 s, 57 | **1304 s, 19** | **0.36×** | 33/90 → 36/48 | 19.6 → 2.34 s |
| −20 | detected | 2427 s, 42 | 1766 s, 29 | 0.73× | 19/96 → 24/72 | 18.1 → 3.22 s |

Every arm completes on every seed. The detected ACKs heard at −20 dB: shipped 3/41, expect 6/30.

**With the detected ACK's search widened from 3 s to 6 s** (`SEARCH_S=6`, the same arm): at −20 dB
**18/18 heard**, 1306 s, 19 key-downs (0.54× the shipped detected session, equal to coded under
`expect`); at −11 and −15 dB 18/18, 825 and 951 s, as before. A wider search costs CPU in proportion to
its width.

## Verdict, by the rule written first

* **The mechanism criterion, as written, is not met**: under `expect` 75% (coded) and 33% (detected) of
  the responder's heard in-session windows stopped before the ceiling at −20 dB, against 80%. A trace of
  one coded −20 dB session shows what remains. One is the establishment window, idle when it opened,
  which the harness counted as in-session because it reads the state after the window. The other is the
  first DATA window, flown before the commanded rung takes effect. Every steady-state DATA window stopped
  at 45 s against its 77.5 s ceiling (shipped: at the ceiling, 12 of 13 in the traced session). In the
  detected sessions the remaining late windows follow missed ACKs.
* **The value**: at −20 dB the coded session takes 0.36× the time (3622 → 1304 s, 57 → 19 key-downs)
  and the reply comes 2.34 s after the burst instead of 19.6 s; at −11 and −15 dB nothing moves (data
  rungs there are resolved before the ceiling already). Gate 12's bound is the owner's, so this goes to
  the owner (BACKLOG H-ceil).
* **The detected ACK still needs a wider search**: with prompt replies its median reply latency is 3.2 s
  at −20 dB (on the sim's M4-class decode cost; a Pi is several times slower), the edge of the 3 s
  search. At 6 s it is heard 18/18. ARDOP and VARA measure the turnaround rather than fix it
  (`prior_art_arq.md`); the station already measures its own (A5's `--declare-turnaround`). Owner,
  BACKLOG H-dack20.

## Limits

The 6 seeds give near-identical sessions (AWGN; −20 dB times within ±3 s per arm), so the effective
sample is small. Fading channels, a two-way transfer and a Pi-class decode cost are not run, and
protosim has no model of the detector to widen the scenario set.
