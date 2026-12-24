# G1's robust bar, read from the FST4-shaped arms P9 already measured (2026-10-12)

Dated record; not edited after the fact. No new run: an analysis of existing evidence, both `sim`
(the crawl harness, `ccir_moderate` + 8 Hz dial, own acquisition, key-down basis).

**The criterion** (owner 2026-10-10, `DECISIONS.md`; [`prd_g1_path_2026-10-07.md`](../reference/prd_g1_path_2026-10-07.md)
§6): robust rungs 18–21 at parity with an FST4-shaped arm measured the same way on key-down. The PRD:
"P9 already built 4-FSK + (240,100) LDPC arms, so this is a re-run, not a build. Set the robust bar
at that number." Its funded item 2, never run as such.

**The arms** ([`p9_constant_airtime_2026-09-28.md`](p9_constant_airtime_2026-09-28.md), rate over
Shannon in the arm's −26 dB key-down bandwidth at its FER ≤ 0.10 crossing, block bits per key-down):

| FST4-shaped arm (240,100 LDPC) | crossing dB@4k | key-down s | bw26 Hz | % C (key-down) |
|---|---|---|---|---|
| `pre-ldpc-cap-L384-m4-R4` | −22.99 | 63.35 | 643 | **4.95** |
| `ldpc-r18air-m4-R3` | −20.89 | 45.8 | 429 | 4.42 |
| `ldpc-r18air-m8-R4` | −20.90 | 45.8 | 643 | 4.36 |
| `ldpc-cap-m4-R4` | −21.17 | 63.32 | 381 | 3.59 |

**The robust rungs on the same basis** ([`g1_rescore_2026-10-11.md`](g1_rescore_2026-10-11.md),
`moderate`): rung 19 **9.6%**, rung 18 **6.9%**, rung 21 **6.8%**, rung 20 **4.0%**.

**Reading.** Against the best FST4-shaped arm (4.95%), rungs 19, 18 and 21 meet the bar and rung 20
is short (4.0%, roughly 1 dB). The same P9 run found the code half equal: the (240,100) LDPC matched
the shipped K = 9 r1/3 convolutional code at the same geometry (its F4 fired).

**Rung 20 and the staged shorter preambles (P11).** Rung 20's key-down figure is held down by its
L192 preamble: 13.26 s of key-down against 7.22 s at the staged `20-L48`, which shows no paired
payload cost at the measured floor (16:15, p = 1.0, [`preamble_rule_rerun_2026-10-11.md`](preamble_rule_rerun_2026-10-11.md)).
At an unchanged crossing that is 4.0% × 13.26 / 7.22 ≈ **7.4%**, over the bar; likewise `21-L48`
≈ 10.2% and `19-L96` ≈ 11.4% (estimates, `sim`; P11 flies them, an owner gate after A-fl).

**Why this goes to the owner rather than into G1's status.** These arms carry this project's own
acquisition preamble (L192 / L384, up to 16 s of the key-down), while FST4 embeds its sync in the
frame. So the PRD's "FST4-shaped" bar is lenient, and the PRD itself predicted that a like-for-like FST4
lands near 13–17%, which no robust rung meets. Two readings: (1) take the bar as the PRD defined
it, and G1's robust half is three of four rungs met; (2) build an arm with FST4's embedded sync and
no preamble for the stricter bar. Owner's call (BACKLOG N4).
