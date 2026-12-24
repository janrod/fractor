# Deep-turn defaults, the per-family reply estimate, the overflow resolve and the anchor cap (2026-10-21)

Dated record; not edited after the fact. This record builds four of the owner's calls of 2026-10-21 (DECISIONS):
H-ceil and H-dack20 default-on, H-dack20 with a per-family reply-time estimate, S-span "resolve past the ceiling", and
the R-anchor 2-slot cap behind a flag.

## Per-family reply estimate: F1 fails, not shipped (`passband-sim`)

Built: one RFC 6298 state (SRTT, RTTVAR, miss backoff) per reply family, coherent and robust. The family comes from
the rung of the listener's last keyed burst, so a deep DATA burst's ACK is searched on robust-family samples only.
Falsifier written before the run (DECISIONS 2026-10-21): at −20 dB AWGN, one-way 1500 B, detected ACK, ≥ 90% of
detected ACKs heard. Instrument `scripts/run_crawl_expected_end.py`, 6 paired seeds; rows in
`results/crawl_expected_end/family_2026-10-21.json`.

| dB@4k | shipped: done, median | both flags + per-family: done, median | ratio | ACKs heard / keyed, shipped → both |
|---|---|---|---|---|
| −11 | 6/6, 825 s | 6/6, 825 s | 1.00× | 18/18 → 18/18 |
| −15 | 6/6, 942 s | 6/6, 951 s | 1.01× | 18/18 → 18/18 |
| −20 | 6/6, 2427 s | 6/6, 1352 s | 0.56× | 3/41 → 18/24 |

The −20 dB row matches the single-estimate build of 2026-10-19 exactly (18/24, 0.56×). So **F1 fails** (75% against a
90% bar), and the change made no measurable difference. It was reverted. The flags ship default-on with the single
estimate. Each session still misses its first deep ACK. That miss is not explained by control-reply samples polluting a
shared estimate; separating the families did not move it. Hypothesis, unmeasured: the robust family has its own short
control-reply samples (CONNECT_ACK and similar, sub-second lags), so its estimate is still too short when the first
deep reply arrives.

## Default-on: `--expected-end-decode` and `--reply-sized-search`

Both now default on in the station (`--no-…` turns either off). `StreamingReceiver.expected_end_decode` and
`DackPhy.reply_sized_search` default True; reachability rows `required`. Evidence: AWGN 0.36× / 0.56× at −20 dB,
`moderate` fading 0.48× at −15 dB, two-way on the radios 1500 B in 21.8 min where shipped hit its 45-minute cap
(records of 2026-10-19/20, linked from BACKLOG H-ceil / H-dack20).

Strong-path regression on the radios (`RF-bench`, session 182, IC-7300 on the Mac Mini ↔ FTX-1F on the bench-b,
the new defaults): 3000 B delivered bit-exact in 52 s, 3 key-downs each side, no retransmits, both PTTs read back down.

## S-span: an overflow resolves instead of raising

A window that would exceed `max_span_s` with the carrier still held now fills the arena's remaining room, decodes
what it holds and resolves as `"overflow"` (`acct.overflow_resolutions` counts them). It used to raise and end the
session (session 179). Test: `test_an_overflow_past_the_ceiling_resolves_instead_of_raising` (a carrier rising from
the noise floor, then a 400 s flood).

## R-anchor: `--anchor-slot-cap N`, opt-in

`AdaptiveLink.anchor_slot_cap` (default `None`, every slot): in control and idle windows the anchor pass decodes at
most N slots; every other pass is untouched. It copies the Step 0 harness's `CAP_MODE=control`, whose re-run measured
41–53% less window-decode CPU in robust sessions with outcomes unchanged (`r_anchor_rerun_2026-10-21.md`).
Reachability row `anchor_slot_cap` (`opt_in`).

Gate: `select_tests.py --worktree --run`, 2511 passed, 2 skipped, 14 xfailed.
