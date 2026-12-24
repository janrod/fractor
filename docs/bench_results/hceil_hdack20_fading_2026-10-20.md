# H-ceil + H-dack20 on a fading channel: 0.48x at −15 dB, both arms stall at −20 dB (2026-10-20)

Dated record; not edited after the fact. Evidence class `passband-sim`. The fading leg the owner's gate asks for
before default-on (DECISIONS 2026-10-19: "fading and two-way falsifiers before default-on"); the two-way leg ran on the
radios ([`s_span_fix_check_2026-10-20.md`](s_span_fix_check_2026-10-20.md)). Instrument
`scripts/run_crawl_expected_end.py` with `FADE=moderate` (the repo's Watterson `moderate`, every emission an
independent fade), arms `shipped` and `both` (`expected_end_decode` + `reply_sized_search`, the deployable pair, with
the S-span detector fix), detected ACK, one-way 1500 B, 8 paired seeds, 6000 s virtual cap. Rows
`results/crawl_expected_end/fade_2026-10-20.json`.

| `moderate`, dB@4k (coherent label) | shipped: completed bit-exact, median | both: completed bit-exact, median | ratio | detected ACKs heard / keyed, shipped → both |
|---|---|---|---|---|
| −15 | 8/8, 2320 s | 8/8, 1121 s | **0.48×** | 3/39 → 21/29 |
| −20 | 0/8, 5956 s | 1/8, 5994 s | 1.006× | 67/170 → 97/237 |

At −20 dB two shipped sessions (seeds 4, 8) ended early (3612 s, 2112 s) without delivering; the end-to-end CRC-32
rules out a wrong delivery, so these are give-ups. Every other −20 dB session in both arms ran to the cap.

**By the rule written before the run** (in the harness docstring):
* **F1 holds**: `both` completes every seed `shipped` completes (8 of 8 at −15, none to match at −20, where it completes
  one shipped does not), bit-exact, with no exception.
* **F2 holds at −15 dB** (0.48× against a ≤ 1.02× bar) **and fails by its letter at −20 dB**: 1.006× against ≤ 1.00×.
  There both arms mostly hit the 6000 s cap, so the medians are the cap and the 0.6% is the spread of where each ran
  out, not a measured cost of the flags.

**Reading.** On a fading path at −15 dB the pair halves the session, as on AWGN at −20 dB, and the detected ACK goes
from mostly missed (3/39) to mostly heard (21/29). At −20 dB `moderate` neither arm delivers 1500 B within 100 minutes;
that point is beyond what one-way 1500 B can do on this channel today, not a question these flags answer. Default-on
is the owner's call with this, the AWGN rows and the two-way bench session in hand.
