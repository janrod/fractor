# H-ceil built behind a flag: the deployable reproduces the prototype (2026-10-19)

Dated record; not edited after the fact. Evidence class `passband-sim` (the prototype's own instrument,
`scripts/run_crawl_expected_end.py`, AWGN, one-way, 6 seeds, coded ACK). Owner GO 2026-10-19: build H-ceil behind a flag.
The prototype and its reading rule are [`crawl_expected_end_2026-10-18.md`](crawl_expected_end_2026-10-18.md).

**Built.** `StreamingReceiver.expected_end_decode` (default off; the station's `--expected-end-decode`): in an
in-session window that expects DATA (`not is_idle and not expects_control`), a crawl detection keeps only the commanded
rung's candidate geometry when it is among them, so gate 12's two-decode budget is not spent on shorter geometries that
end while the commanded rung's frame is on the air. The prototype narrowed the RESPONDER's in-session windows only; the
deployable form applies to any DATA window, which in a two-way session is either station.

**Check.** Arm `flag` (the class flag, nothing else) against the shipped rows and the prototype's `expect` rows:

| SNR | shipped | prototype `expect` | deployable `flag` | keydowns shipped → flag | done |
|---|---|---|---|---|---|
| −11 dB | 820 s | — | 821 s (1.00×) | 19 → 19 | 6/6 |
| −15 dB | 936 s | ~945 s | 945 s (1.01×) | 19 → 19 | 6/6 |
| −20 dB | 3622 s | ~1304 s | **1251 s (0.35×)** | 57 → 19 | 6/6 |

42 of 48 heard DATA windows at −20 dB resolve before the ceiling (87.5%, the prototype's rule ≥ 80%; the harness's own
"mechanism confirmed" line keys on the arm name `expect` and so prints False for this arm). 7 of 18 sessions are
identical to the prototype's; the rest differ by under 1 s at −15 dB and run ~4% faster at −20 dB, the wider scope.

Not shown: fading and two-way, which the owner's gate asks for before default-on.
