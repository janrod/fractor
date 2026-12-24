# H-dack20 built behind a flag: the reply-sized detected-ACK search misses the first deep ACK (2026-10-19)

Dated record; not edited after the fact. Owner GO 2026-10-19: build H-dack20 behind a flag, the search sized from
the measured reply time. Evidence class `passband-sim` for the session legs (the prototype's instrument,
`scripts/run_crawl_expected_end.py`, AWGN, one-way, 6 seeds, the detected ACK, with the deployable H-ceil on) and
`sim` for the detector checks. Rows: `results/crawl_expected_end/rs_2026-10-19.json`.

## Built

`DackPhy.reply_sized_search` (default off; the station's `--reply-sized-search`, via `AdaptiveLink.reply_sized_search`).
The baseline copied is RFC 6298's estimator, as `TurnSession` sizes its listen ceiling and as ARDOP and VARA time their
ACK windows from the measured round trip. The search width is `max(3 s, SRTT + 4 RTTVAR)`, doubled per armed window
that heard nothing and capped at 12 s. Samples come from `absorb_window`, one per armed window: a detection's lag, or a
coded reply's `last_reply_at_s`.

## A defect found on the way, fixed: a strong long ACK read as the wrong code

`DackPhy.detect` tried the design lengths shortest first and returned the first that cleared. On a strong longer ACK,
a shorter length's statistic rides just over its own threshold on the wrong code (`sim`, a clean ACK 1 s into the
window, 1e-3 noise, codes 0–3):

| keyed length | read back, shipped | the shorter length that fired (code 0) |
|---|---|---|
| 1024 | 0, 1, 2, 3 | — |
| 4096 | 1, 1, 2, 4 | 1024 chips: 52.4 against 51.6 |
| 8192 | 3, 5, 5, 7 | 1024: 54.9 vs 51.6; 4096: 132.7 vs 122.7; the true 8192: 8192 vs 206 |
| 24576 | 2, 0, 0, 6 | — |

With moderate noise (0.2, roughly +6 dB@4k by the sim's scaling) some codes still read wrong (8192 chips: 0, 1, 6, 3).
A wrong code with the wrong tag is rejected and costs a resend; with the right tag and the wrong command it nudges
the rate reference the wrong way; NAK and BREAK codes are not acted on. The fix tries every length and keeps the
hit with the largest statistic-to-threshold ratio: the true length clears by tens of times. All four codes read
back at 4096, 8192 and 24576 chips (`arq/tests/test_reply_sized_search.py`). A miss already tried every length, so a
hit now costs what a miss does. The fix ships on by default (a defect fix), and every row below carries it.

## The falsifier, by the rule written before the run

| SNR | arm | done | median | key-downs | detected ACKs heard |
|---|---|---|---|---|---|
| −11 dB | shipped / reply-sized | 6/6 / 6/6 | 825 / 825 s (1.00×) | 19 / 19 | 18/18 / 18/18 |
| −15 dB | shipped / reply-sized | 6/6 / 6/6 | 942 / 951 s (1.01×) | 19 / 19 | 18/18 / 18/18 |
| −20 dB | shipped / reply-sized | 6/6 / 6/6 | 2427 / **1352 s (0.56×)** | 42 / 21 | 3/41 / **18/24** |

* **F1 fails**: 75% heard at −20 dB against the 90% bar. Each of the six sessions missed exactly one ACK, its first
  deep one: the only samples before it are coded control replies 1–2 s in, which leave the window at 3 s, and the
  first deep reply lands 3.1 s in. The miss doubles the window to 6 s, and every later ACK is heard.
* **F2 holds**: 1352 s against the 6 s search's 1306 s (bar 1371 s). The bootstrap miss costs one resend, ~46 s.
* **F3 holds**: 1.00× / 1.01×, 18/18 heard, every seed done.

The flag stays off. Two candidate fixes for the owner, neither measured: seed the window from what the listener
itself just keyed (a 6 s initial window after a burst on a deep robust rung, whose peer decodes longer before it
replies), or keep the shape and accept one resend per deep session. Not shown: fading and two-way, which the owner's gate asks for before default-on.
