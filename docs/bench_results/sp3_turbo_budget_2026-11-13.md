# SP-3, the per-window turbo budget, against its falsifiers (2026-11-13)

Dated record; not edited after the fact. Owner 2026-11-13: "go for SP-3". The design and F5 were committed before any
code (`2888930`, [PRD](../reference/prd_window_turbo_budget_2026-10-19.md) §6). The build is on the branch
`sp3/turbo-budget` (`8d6d1ef`, closure pin `c83ca38`), behind `--turbo-budget` / `FRACTOR_TURBO_BUDGET=1`, off. It
is not merged.

## What was built

- **`modem/decode_budget.py`** holds one thread-local budget per decode, in symbol-iterations.
  - Every turbo loop (`turbo_qam`, `turbo_qam_fs`, `turbo_link`) charges each iteration and stops when the budget is
    refused.
  - The slot loops in `otalink` skip a slot once the budget is spent.
  - With no budget open, the decoder is byte-identical to shipped (pinned by `modem/tests/test_decode_budget.py`).
- **`StreamingReceiver`** opens the budget around each decode.
  - A speculative decode (probe, carrier-drop, rule-5 look) gets 0.5 × the capture elapsed / `t_symiter`, net of what
    the window's speculative decodes have already spent.
  - A final decode gets 0.8 × (turnaround + listen guard) / `t_symiter`, with a floor of one full frame.
  - `t_symiter` is measured on the first unbounded decode, not at start-up as §6 wrote. Robust passes are not charged.

## F1, dump replay (`sim`)

Inputs: the stack-sim slow-decode dumps of 2026-11-12. `t_symiter` = 1.313e-5 s; the reply slot is 1.5 s, which
gives 91,387 units.

| | shipped | budget |
|---|---|---|
| decode CPU per silent window | 16.7–28 s | 3.2–7.4 s |
| coherent passes, summed over the dumps | 22.8 s | 1.8 s |
| gate 11's lead-list sweep, summed | 10.3 s | 0.007 s |
| decodes lost | — | 0 |

F1 as written (window CPU ≤ the reply slot) fires: the remainder is about 4.5 s of uncharged robust passes, deferred
to F5 by the amendment.

## F5, stack-sim depth (`stack-sim`)

The laptop is A, the bench-b is the medium, the Mac Mini is B; the bundle is `8d6d1ef`. Shipped is the 2j night's
`S_` arm (`main` `f094e6e`, [record](deep_fade_design_d_2026-11-12.md)).
- **Run window:** two lanes, 06:51–09:00 JST.
- **Lost cells:** at 08:35 the laptop left the home LAN, and five cells lost their medium (f6 s1, f18x300 s1, nz s1,
  ou8 s1, the blackout).
- **Valid runs:** ten, all with zero late blocks and zero underruns.

| cell | shipped span | budget span | budget / shipped | longest overlap, shipped / budget |
|---|---|---|---|---|
| ACK path to −13 dB, s1 / s2 | 1142.9 / 888.1 | 1127.0 / 959.9 | 1.028× (mean) | 0.17, 0.90 / 0.24, 0.20 |
| data path to −13 dB, s1 / s2 | 921.1 / 969.5 | 982.7 / 1027.8 | **1.063×** | 4.75, 4.31 / 0.37, 1.69 |
| −13 dB, s1 | 948.5 | 980.7 | 1.034× | 2.35 / **4.46** |
| −18 dB 300 s, s2 | 661.1 | 707.6 | **1.070×** | 4.47 / **5.29** |
| −18 dB 600 s, s1 / s2 | 1038.1 / 1059.5 | 1132.0 / 1000.3 | 1.017× | 0.20, 2.39 / **4.61, 4.58** |
| −6 dB, s2 | 893.8 | 841.1 | 0.941× | 2.40 / 0.33 |
| New Zealand trace, s2 | 148.2 | 161.9 | **1.092×** | 0.20 / 0.35 |

Silent ceiling windows on these ten runs:

| | shipped (98 windows) | budget (107 windows) |
|---|---|---|
| overrun median / p90 / max | 20.7 / 48.0 / 60.0 s | **15.2 / 34.6 / 40.4 s** |
| final-decode CPU, median / max | 11.0 / 43.2 s | 2.8 / 9.1 s |
| speculative CPU, median / sum | 19.2 / 2430 s | 16.4 / 3001 s |
| decode CPU / window length, median | 0.60 | 0.51 |

**F5 fires on three of its four clauses.**
- **Overrun:** median 15.2 s against the 3 s bar, p90 34.6 s against 10 s.
- **Span:** three cells exceed 1.05× (data path 1.063×, −18 dB 300 s 1.070×, New Zealand 1.092×).
- **Overlap:** three cells exceed shipped + 0.5 s (−13 dB, −18 dB 300 s, −18 dB 600 s on both seeds).
- **Delivery holds:** every run delivered bit-exact.

## Why: the final decode is bounded, the speculative decodes are not

The final decode does what F1 said: its median CPU falls 4× and its maximum from 43 s to 9.1 s. The 9.1 s is
uncharged robust passes. The speculative decodes do not fall, for two reasons, each read off the logged budget
fields. Window A7 of `f13_s1` shows both: listen 47.3 s, overrun 35.2 s, speculative allowance 3.86M units, 2.5M
spent.

- **Half the speculative CPU is outside the unit count.** The 2.5M spent units are about 27 s at `t_symiter`, but the
  speculative decodes took 51.8 s of CPU. The rest is acquisition, equalizer set-up and robust passes, none of which
  charges.
- **The allowance grows with the overrun it causes.** The share is of the capture time elapsed, and that includes
  the time past the ceiling that the decodes themselves added. So the bound scales with the window it was meant to
  bound.

The unit was chosen so that sweeps stay reproducible. It prices the turbo loop exactly and the rest of a speculative
decode not at all.

## Next (a hypothesis, not built)

Price speculative decodes the way `detect_budget_frac` already prices detection (owner gate 2026-09-14,
`arq/streaming_rx.py`). That is, in measured CPU seconds of the whole decode, against a fraction of the capture capped
at the window's ceiling, with no speculative decode started once the capture passes the ceiling. Then charge robust
passes in the final decode. The falsifier is F5 as written, on the cells above plus the five lost to the network.
Re-running it needs the home LAN. F2 (bursts at the floor, on the bench-b) was running when the network dropped,
and its result is not yet read. F3 and F4 have not run.

## Afternoon: §7 built, a local pre-check, and where the overrun sits (2026-11-13, off the home LAN)

**§7 built.** Owner: "price speculative decodes". The amendment ([PRD](../reference/prd_window_turbo_budget_2026-10-19.md)
§7) was committed before any code (`cf9b6e4`); the build is `e5294eb` on the branch, off.
- Speculative decodes are priced in thread CPU of the whole call.
- A start gate copies `detect_budget_frac`.
- A refused decode keeps its hint.
- A nested second look draws on its caller's budget. As built in §6 it drew a fresh final budget, which was a defect.
- Blast radius on the branch: 3389 passed, 17 xfailed.

**A local pre-check, void.** Shipped and §7 ran side by side on the −18 dB 300 s cell, seed 2, with all six
processes on the laptop.
- **Validity:** both runs logged late blocks (8 and 11 against 0), so neither counts as `stack-sim` evidence. Two
  sessions on one machine overload the medium's clock.
- **Indicative only:** the overrun median fell 15.1 → 6.4 s and the p90 51.5 → 27.0 s. The span ratio (1.37×) is not
  read.
- **Instrument defect:** both runs lost their summary when the runner's local teardown waited 10 s for the medium and
  raised. The remote path already falls back to a kill. Fixed on `main`, and the two runs re-scored from their logs.

**The overrun sits in rule 5's deferred windows.** Split per window (the receiver's counters are cumulative, so the
split is by delta), silent ceiling windows only:

| arm | windows with no rule-5 defer: n, median / p90 overrun | windows with one: n, median / p90 |
|---|---|---|
| shipped, three machines (2j night) | 41, 0.7 / 6.4 s | 87, 23.4 / 48.3 s |
| §6, three machines (this morning) | 42, 0.7 / 6.5 s | 99, 19.7 / 34.6 s |
| shipped, local (void) | 4, 0.6 / 0.6 s | 7, 16.2 / 51.5 s |
| §7, local (void) | 4, 0.0 / 0.0 s | 10, 11.6 / 27.0 s |

- **Most silent windows at depth carry a deferral.** Rule 5 (turn layer, prd_turn_layer §3.5) defers about two in
  three silent ceilings at depth. Each one looks one preamble past the ceiling decode's end before keying a recovery.
- **The windows without one barely overrun,** in every arm.
- **The morning's reading was too narrow.** It said "speculative decodes overrun the ceiling". The CPU figures above
  stand, but the time past the ceiling accrues in the deferral path, so F5's overrun clause measures rule 5 at least
  as much as SP-3.
- **The extension alone cannot explain it.** Rule 5's coherent extension is a first frame, 0.85–3.4 s on the plan's
  coherent rungs. What else runs in a deferred window is a hypothesis: the ceiling decode's wall time, the look decode,
  and a crawl hold if the look's detector fires on noise.
- **That breakdown was not logged.** The look's CFAR crossings were never logged, and the `rx` record's counters are
  cumulative.

**Instrument added on `main`.**
- The station's `rx` record now carries `coherent_look_probes` and `stuck_carrier_resolutions`.
- A guard test pins every logged counter to a declared field of the receiver's accounting. It caught two counters
  that worked only through a default `getattr` (`crawl_detect_replaced`, `crawl_detect_outscored`); both are now
  declared.

**Next:**
1. F5 on the home LAN, on the §7 branch with the new counters, so each deferred window's time can be attributed.
2. Rule 5's cost on noise at depth, which belongs with the rule-4 replacement (owner) and is not SP-3's to bound.

## Evening: F2's proxy, a correction to the afternoon's split, and F5 on §7 (2026-11-13, home LAN)

**F2 fires (proxy, `passband-sim`).** F2 as written names gate 11's instrument (`scripts/run_rung8_flutter_floor.py`),
which decodes single blocks and has no next burst to combine. The proxy (`sp3_f2.py`, on the bench-b) decodes
multi-frame bursts at a rung's floor on `moderate` through the station chain, unbounded and under the final decode's
reply-slot budget (`t_symiter` 1.313e-5 s, 91,394 units).

| rung, SNR@4k | frames a burst | bursts | frames, unbounded | frames, budget | cut | bursts the budget refused |
|---|---|---|---|---|---|---|
| 3, +1.0 dB | 9 | 40 | 316 | 265 | 51 (16%) | 23 |
| 3, +3.0 dB | 9 | 40 | 340 | 334 | 6 (2%) | 6 |
| 13, +3.4 dB | 5 | 40 | 180 | 154 | 26 (14%) | 12 |
| 13, +5.4 dB | 5 | 40 | 199 | 195 | 4 (2%) | 1 |

- **The bar is "minus 0", and the proxy cuts frames on every row.**
- **The next burst's Chase combine cannot recover these frames,** so the proxy's count is F2's own answer, not
  only an upper bound on it.
  - Slots decode in order, so the budget cuts the burst's tail.
  - The combiner is keyed by (rung, slot), and the resent burst restarts at the receiver's next-expected frame
    ([`arq/link.py`](../../arq/link.py) "Chase state"). So a cut tail frame lands in a different slot on the resend.
  - A slot skipped outright holds no soft values at all.
- **The PRD priced this cost (§3):** one resent frame instead of a missed reply window. Whether that trade wins is F3's
  and F5's question, not F2's.

**A correction to the afternoon's split.** The afternoon's record above compared silent ceiling windows with and
without a rule-5 deferral (41 against 87 on shipped). That was not a like-for-like comparison.
- **The windows without one are a different kind of window.** 56 of the 58 are linger and idle windows. The station
  keys nothing after them (no `turn_timing` follows), and rule 5 excludes them by design.
- **Almost every silent ceiling that ends in a key-down carries a deferral:** 120 of 122 on shipped.
- **So "the windows without one barely overrun" says nothing about rule 5.**

Split by stage instead, keying windows only. Lag runs from the ceiling to the ceiling decode's start. The look is
rule 5's extension past that decode. The tail runs from the capture's stop to the window's close. Values are
median / p90, in seconds.

| arm | windows | overrun | lag | ceiling decode | rule-5 look | tail | speculative CPU |
|---|---|---|---|---|---|---|---|
| shipped (2j night) | 120 | 23.2 / 48.8 | 5.8 / 13.8 | 11.4 / 22.8 | 5.0 / 20.0 | 3.9 / 13.1 | 20.3 / 50.4 |
| §6 (this morning) | 106 | 17.2 / 34.6 | 5.7 / 14.7 | 2.9 / 6.4 | 7.3 / 19.4 | 3.8 / 11.3 | 20.7 / 51.7 |

- **Decode CPU is most of shipped's overrun,** about 17 s of the 23 s median (lag plus ceiling decode). So the morning's
  reading mostly stands.
- **§6 removed the ceiling-decode term and left the lag.** The lag is a speculative decode still running when the
  ceiling passes; §7's start gate is aimed at it.
- **Rule 5's look is a median 5 s and a p90 of 20 s:** one longest watched preamble, by construction. Bounding it is
  the rule-4/5 replacement's question.

**F5 on §7 fires; stopped after five cells (`stack-sim`).** Bundle `c9455fa` (§7 and the new counters), both bench
machines on the home LAN, two lanes from 21:37. Every run had zero late blocks and zero underruns.

| cell | shipped span | §7 span | §7 / shipped | A's reply end to resolution, shipped / §7 (median) | B's, shipped / §7 |
|---|---|---|---|---|---|
| ACK path to −13 dB, s2 | 888.1 | 908.1 | 1.023× | 0.11 / **2.86 s** | 0.11 / 0.11 s |
| −18 dB 600 s, s2 | 1059.5 | 1260.9 | **1.190×** | 0.16 / **6.83 s** | 0.19 / 0.12 s |
| −13 dB, s1 | 948.5 | 1166.0 | **1.229×** | 0.11 / **6.84 s** | 0.19 / 0.11 s |
| data path to −13 dB, s2 | 969.5 | 1311.5 | **1.353×** | 0.10 / **4.96 s** | 0.19 / 0.11 s |
| 1200 s blackout, s1 | 1211.4 (undelivered) | 1147.7 (undelivered) | — | 0.09 / 0.10 s | 0.22 / 0.11 s |

All delivered bit-exact except the blackout, which ends cleanly in both arms (Q4).

- **The start gate is the cause.** It priced "one more decode" at a process-wide mean, which the deep phase drove up on
  the station whose deep decodes were dear (A, the laptop).
  - From then on, A's gate refused the carrier-drop decode that ends a window at the reply's end: 140–172 gated
    polls a window, zero speculative decodes.
  - Each window instead resolved 5–8 s after the reply ended.
  - After the −18 dB fade cleared, each rung-3 turn took ~27 s against shipped's 16.8 s.
- **§7's own cost side was wrong.** It priced the loss at one mean decode on bursts ending just before the ceiling.
- **Where §7 worked:** the lag from the ceiling to the ceiling decode fell to a median 0.5 s on the ACK-path cell
  (shipped 4.8 s, §6 5.9 s). What remains of a silent window's overrun is rule 5's look (median 10.1 s there) and
  about 4 s of tail.
- **The other ten cells were not run.** They would only have repeated the defect.

**A second defect: `t_symiter` as built is not reproducible.** It was measured on whichever unbounded decode ran first.
The same station on the same machine read 1.6e-5 s in the §6 run and ~5.8e-6 s in the §7 run, so §7's final budgets
were 2.4–2.8× §6's. F4 asks for 20%. §6 wrote "a fixed noise decode on the anchor"; on noise alone acquisition
finds nothing on some seeds, so the fix decodes a fixed burst instead:
- four seeded anchor frames at −9 dB@4k, unbounded;
- it charges 62,208 units at −6, −9 and −12 dB@4k;
- it reads 1.40–1.59e-5 s across three seeds (M2 Max).

**The 9.68 s collision on the −13 dB cell is not §7's.**
- **Both windows overran.** At t = 711 s both stations closed silent windows within 0.03 s of each other: A 31 s past
  its ceiling (a 7.4 s ceiling decode, then rule 5's look of 23.4 s, one longest watched preamble), B ~8 s past its own.
- **Both keyed recoveries at once.** B keyed 0.03 s before A's look ended, too late for rule 5 to see.
- **It is the deaf-end collision of the 2j record.** The rule-4/5 replacement owns it.

**The coherent look fires on noise often.** Rule 5's coherent look scans every half-overlapping 0.5 s sub-window of the
audio captured during the ceiling decode, at the per-poll threshold (`onset_k` 30).
- **Per sub-window:** the CFAR false-alarm rate on AWGN is 0.75%, measured 3 of 400.
- **Over a 7 s scan:** 6 of 40 noise buffers fire.
- **On the stack-sim cells:** it probed on 5–8 of 12–15 silent windows. Some of those were the peer's real but
  undecodable bursts.
- **This inflation is already documented** for `onset_k` as a localization threshold (`arq/streaming_rx.py` module
  notes). Rule 5's use of it as a detection gate is the rule-4/5 replacement's question.

**§7.1, written before code** (PRD §7.1, `5289b4f`; built `eef3a91`, off). A window's first speculative decode always
starts, and later ones are priced at the window's own last one. `t_symiter` is calibrated on the fixed burst and logged
per window. Blast radius: 1036 passed, 13 xfailed. The falsifier is F5 as written plus F5b (reply end to resolution
within shipped + 0.5 s on every cell and station) and F4 on stack-sim (`t_symiter` within 20% per machine). It is queued
behind the fading campaign.

## Night: F5 on §7.1, a same-day off arm, and a calibration defect (2026-11-14, `stack-sim`)

**F5 on §7.1** (arm `D_`, bundle `843ddc3`, all 15 cells, 00:15–02:23). Spans against the 2j night's shipped `S_`:

| cell | shipped (2j night) | §7.1 | §7.1 / shipped |
|---|---|---|---|
| ACK path to −13 dB, s1 / s2 | 1142.9 / 888.1 | 878.1 / 1046.8 (clean repeat 1000.3) | 0.768 / 1.179 (1.126) |
| data path to −13 dB, s1 / s2 | 921.1 / 969.5 | 1196.8 / 1046.1 | 1.299 / 1.079 |
| −13 dB, s1 | 948.5 | 1249.4 | 1.317 |
| −18 dB 300 s, s1 / s2 | 580.9 / 661.1 | 731.2 / 861.8 | 1.259 / 1.304 |
| −18 dB 600 s, s1 / s2 | 1038.1 / 1059.5 | 1127.3 / 1062.1 (clean repeat 1032.2) | 1.086 / 1.002 (0.974) |
| −6 dB, s1 / s2 | 804.7 / 893.8 | 959.9 / 1028.8 | 1.193 / 1.151 |
| New Zealand trace, s1 / s2 | 153.4 / 148.2 | 279.2 / 276.9 | 1.820 / 1.868 |
| wander −8 dB, s1 | 1595.5 | 1745.9 | 1.094 |
| 1200 s blackout, s1 | 1211.4 (undelivered) | 1282.3 (undelivered) | — |

- **F5 as written fires.** The silent-window overrun is median 16.3 s, p90 29.7 s (shipped 19.6, 48.3 s). 12 cells
  exceed 1.05×, and five overlaps exceed shipped + 0.5 s.
- **F5b holds** on every cell checked: the median reply end to resolution stays within 0.1 s of shipped, e.g. A
  0.10–0.20 s and B 0.11–0.20 s.
- **F4 on stack-sim holds:** the final budget's base value per run stays within 6% on the Mac Mini and 7% on the
  laptop. §7's first-decode calibration read 2.68× across runs.
- **The overrun that remains is rule 5's look.** By stage the lag fell to 0.1–3.2 s median and the ceiling decode
  to 4–6 s; the look is a median 8–12 s.
- **Two cells were contaminated by my own blast-radius runs** on the laptop (A's station), and their clean repeats
  are in the table. Their B stations, on the Mac Mini, were not affected.

**What the spans measure, read cell by cell.** Most of the excess is not SP-3.
- **A same-day off arm** (`O_`, the same checkout with the switch off): New Zealand 164.8 / 154.9 s,
  −13 dB s1 974.9 s, −18 dB 300 s s2 815.7 s. The 2j baseline is a single seed two days old. Against it, the off arm
  alone reads up to 1.23× (−18 dB 300 s s2).
- **The rung-3 lock.** At the recovered +6 dB, rung 3 reports 0.3 dB low and the session stays on rung 3
  ([record](crawl_budget_and_estimator_2026-11-14.md) §2). This is the −13 dB s1 tail.
- **Deaf hold windows.** The crawl budget is spent on noise in long windows (same record, §1): ACK path s2, −6 dB s2.
- **The deaf-end collisions** of rule 4/5, unchanged.

**A §7.1 defect, found by the off arm and fixed** (`4e6dd31`).
- **The defect.** `calibrate_t_symiter` ran in the receiver's constructor, which the initiator first builds inside
  its first window, right after its CONNECT. That window opened 1.22–1.23 s after the key-up, in every §7.1 cell; the
  off arm opens at 0.0 s.
- **The cost.** The CONNECT_ACK's preamble was never captured, A heard nothing, and every §7.1 session fell back to
  robust establishment. On New Zealand that alone is the 1.8×: a robust opening, and a session that ends on a robust
  rung and so lingers in 30–38 s windows instead of 7–13 s.
- **The fix.** The station calibrates once before its first key-down (`turbo_budget_calibration` in its log), and the
  per-window value is logged as `budget_t_symiter_s`. Blast radius: 1657 passed, 13 xfailed.

**§7.1 with the fix, against the same-day off arm** (arms `G_` and `O_`, branch `4e6dd31`, the same checkout, the
switch on and off, 03:03–03:47):

| cell | off span | §7.1 span | §7.1 / off | longest overlap, off / §7.1 | silent overrun median, off / §7.1 |
|---|---|---|---|---|---|
| −13 dB, s1 | 974.9 | 919.6 | 0.943 | 0.26 / **6.25** | 25.9 / 13.3 s |
| −18 dB 300 s, s2 | 815.7 | 647.6 | 0.794 | 5.26 / 2.33 | 17.9 / 9.2 s |
| New Zealand, s1 | 164.8 | 156.1 | 0.947 | 0.34 / 0.33 | — |
| New Zealand, s2 | 154.9 | 161.5 | 1.043 | 0.29 / 0.32 | — |

- **Opening fixed.** Every first window now opens at 0.0 s after the key-up, in both arms.
- **No span past 1.05×.**
- **Overrun:** the silent-window overrun falls from a median 16.8 s to 9.2 s (p90 42.1 → 25.5 s).
- **F5b holds** (0.10–0.16 s).
- **The 3 s overrun bar still fires, on every arm.** What remains is rule 5's look.
- **The overlap clause fires on one cell (6.25 s).** It is not SP-3's: B decoded A's rung-7 frame, which carried A's
  periodic CW ID in front. The station's `pre_receive` trims a leading ID before decoding, so the preamble position
  the link reported, and from it the frame's end, fell one ID (5.8 s) early, and B replied into the frame's tail. A
  shipped defect, fixed on `main`: `AdaptiveLink.last_reply_at_s` is now in the caller's coordinates
  (`arq/tests/test_pre_receive_trim.py`).
- **Small sample:** four cells, one seed each. F5 as written still fires on its overrun bar. Whether the overrun bar
  should measure rule 5's look is the owner's question with the rule-4/5 replacement.

**Paired, the other cells** (`G_` §7.1 with the fix and `O_` off, the same checkout, alternating cell by cell in two
lanes, 04:00–07:02). A run with late blocks or underruns is flagged and left out of the summary.

| cell | off | §7.1 | §7.1 / off | longest overlap, off / §7.1 | overrun median, off / §7.1 | |
|---|---|---|---|---|---|---|
| ACK path to −13 dB, s1 | 732.9 | 872.8 | **1.191** | 0.23 / 0.13 | 17.5 / 9.9 s | |
| ACK path to −13 dB, s2 | 790.2 | 810.1 | 1.025 | 0.21 / 0.19 | 17.3 / 24.3 s | |
| data path to −13 dB, s2 | 1036.7 | 969.1 | 0.935 | 4.54 / 2.43 | 30.2 / 11.8 s | |
| −18 dB 300 s, s1 | 773.5 | 592.4 | 0.766 | 2.41 / 0.19 | 12.5 / 9.5 s | flagged: §7.1 1 underrun |
| −18 dB 600 s, s1 | 960.4 | 975.4 | 1.016 | 2.29 / 2.31 | 26.2 / 26.1 s | flagged |
| −18 dB 600 s, s2 | 989.5 | 1040.5 | **1.051** | 2.36 / **4.15** | 38.4 / 11.9 s | |
| −6 dB, s1 | 983.1 | 887.8 | 0.903 | 0.18 / **4.51** | 14.1 / 7.9 s | |
| −6 dB, s2 | 932.2 | 798.4 | 0.856 | 2.25 / 2.32 | 19.7 / 7.5 s | |
| wander −8 dB, s1 | 1553.5 | 1569.9 | 1.011 | 0.00 / 0.23 | 19.1 / 15.6 s | flagged: off 3 late blocks |

The data path to −13 dB, seed 1, is not in the table. Its §7.1 run is void: the remote responder's stand-in sound card
went quiet for 2 s, `CaptureStalled`, the sixth such stall across stack-sim's runs and not specific to SP-3. Its
repeat follows.
The repeat (07:01–07:17) delivered in 899.6 s against off's 968.1 s, 0.929×, with a longest overlap of 2.30 s
against 0.23 s. It logged one underrun, so it is flagged and the summary below is unchanged.

**All valid pairs, the four above and these** (10 pairs; New Zealand, −13 dB s1 and −18 dB 300 s s2 from the first
table):
- **Spans:** §7.1 against off has a geometric mean of 0.963× and a median of 0.945×.
- **Overrun:** the silent-window overrun falls from a median 18.2 s to 9.5 s, and its p90 from 50.7 s to 33.3 s.
- **F5b holds.**
- **F5 as written still fires, against the same-day off arm,** on three clauses:
  - **overrun:** 9.5 s against its 3 s bar; the remainder is rule 5's look;
  - **span:** 2 of 10 cells exceed 1.05× (1.191× and 1.051×);
  - **overlap:** three cells exceed off + 0.5 s. One is the trim defect fixed on `main` (6.25 s); two, 4.15 and
    4.51 s, are not yet traced.
- **Not proposed for default-on.** The decision belongs to the owner, with these numbers and the rule-4/5 question
  (whether the overrun bar should hold rule 5's look) beside it.

## Reproduce

- Scratch scripts: `sp3_lane.zsh`, `sp3_go.zsh`, `sp3_local.zsh` (the lanes), `sp3_cmp.py` (the tables), `sp3_f1.py`, `sp3_f2.py` (F2's proxy), `sp3_attr.py` (the stage split).
- Results: `results/stacksim/sp3_2026-11-13/` and `sp3_local_2026-11-13/` (gitignored).
