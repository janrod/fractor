# P11's staged short preambles through real radios at their floors — 2026-10-01 (`RF-bench`)

**What the gates were missing.** P11 staged `21-L48` and `19-L96` (and `20-L48`) on `passband-sim`
evidence; its own caveat, and P9's for the rung-18 candidate, is that *the acquirer's behaviour
through a real receiver's AGC at deep SNR is unmeasured*. This measures it for rungs 21 and 19.

**Setup.** IC-7300 (this laptop) keys through `bench_rigs.keyed_remote_capture` — power cap,
read-back dial through the band plan, antenna interlock, PTT verified down — into dummy loads at
28.580 MHz; the FTX-1F on the Mac Mini records inside its tmux session. Band noise from the HackRF
(`hackrf_interferer.py --mode noise`) at **TX gain 20, RF amp off** — the tool's documented cap for
its 70 cm whip; the HackRF manual gives 5-15 dBm maximum TX power at HF with both gain stages up,
so this is ~−23 dBm, and it states no mismatch hazard. A wrapper refused to key unless
`hackrf_transfer` was confirmed transmitting and aborted if it stopped (it never did). Drive stepped
in software; each pair keyed back to back, order alternating every repeat; every capture decoded
bit-exact against its known payload, with the shipped receiver and with the CRC-gated timing retry
(`robust_payload_timing_2026-10-01.md`). SNR@4k from each capture's energy (burst band power over
the noise-only stretches, 250-2050 Hz), because the split-baud in-burst estimator saturates on the
radios' group-delay dispersion (it read +4 dB where energy read +18).

| pair | SNR@4k (energy, median) | shipped preamble: shipped / retry | candidate: shipped / retry |
|---|---|---|---|
| rung 21 vs `21-L48` | −5.7 dB | 6/6 / 6/6 | 6/6 / 6/6 |
| | −8.0 dB | 4/6 / 6/6 | 3/6 / 6/6 |
| | −11.1 dB | 0/6 / 0/6 | 0/6 / 0/6 |
| rung 19 vs `19-L96` | −10.6 dB | 6/6 / 6/6 | 6/6 / 6/6 |
| | −14.0 dB | 0/6 / 1/6 | 0/6 / 2/6 |
| | −16.6 dB | 0/6 / 0/6 | 0/6 / 0/6 |

**Reading.**
* **No acquisition penalty from the shorter preambles through a real receiver.** `21-L48` and
  `19-L96` tie L192 at every step, at and below the floors (pooled over both pairs, 36 captures
  each: L192 16 and the candidates 15 with the shipped receiver; 19 and 20 with the retry). Six repeats per step: suggestive,
  not decisive — P11's gates now have real-receiver evidence where they had none.
* **The declared floors hold on hardware**: rung 21 decodes fully at −5.7 and with the retry at
  −8.0 (declared −7.0); rung 19 fully at −10.6 (declared −11.0); both fail ~3 dB below.
* **The timing retry helps near the floor on rungs that tolerate the offset**: 5 extra frames at
  rung 21's −8 dB step, 3 at rung 19's −14.

**What "with the retry" means in these tables.** The harness decodes each capture twice: shipped,
and with the payload timing search on every frame (`payload_timing_search=True`, the variant
measured and rejected). The deployable's CRC-gated retry re-times only when the shipped decode
fails, so its outcome is *shipped OR search*, and that is what the "retry" columns count. In the
rung 21/19 runs the search never lost a frame the shipped decode got, so the two counts coincide
there; in the P9 run below they do not.

## P9: rung 18 (shipped, L384) against `p9-L384`, the same night, reversed topology

Bench rearranged (dummy loads far apart): FTX-1F keys on THIS laptop (0.3 W, interlocks as above),
the **IC-7300 receives on the Mac Mini** at **ATT 0** (at ATT 20 it heard neither the FTX-1F nor
the HackRF), with the HackRF at gain 20 beside it, driven over ssh by a wrapper that refuses to key
unless `hackrf_transfer` is confirmed running. 4 + 6 repeats per arm per step, order alternating.

| drive step | SNR@4k (energy) | rung 18: shipped / with retry | `p9-L384`: shipped |
|---|---|---|---|
| −10 dB | −13.7 dB | 4/4 / 4/4 | 4/4 |
| −14 dB | −18.0 dB | 4/4 / 4/4 | 4/4 |
| −15 dB | −19.2 dB | 5/6 / 5/6 | 5/6 |
| −16 dB | −21.8 dB | 2/6 / 2/6 | 3/6 |
| −17 dB | −21.7 dB | 4/6 / 6/6 | 6/6 |
| −18 dB | −25.7 dB | 0/4 / 0/4 | 0/4 |

The −16 and −17 dB steps landed at the same SNR (bench drift), so they pool: at **−21.8 dB the
candidate decoded 9/12 against rung 18's 6/12** with the shipped receiver, 9 against **8** once
rung 18's timing retry is counted. Consistent with P9's `passband-sim` claim (floor −22.5 against
the L192 rung 18's −20.0) in direction, not established at n = 12; rung 18 itself now ships L384,
which removed most of the acquisition ceiling P9's advantage was built on. The candidate's column
has no retry: the harness's timing search applies only to `RungLink` robust rungs, and `p9-L384` is
an `ArmLink` -- deployed, it would get the retry too.
`20-L48` was not A/B'd at its floor because rung 20 needs the timing fix to decode at all through
these radios; with it, both 20 and 20-L48 decoded every high-SNR capture.

Reproduce: `scripts/bench/two_station_bench/preamble_ab.py` (PAIRS, DRIVE_STEPS_DB, REPEATS, DRY=0);
captures `~/fractor-bench-data/preamble_ab_2026-10-01/{ab21_gain20,ab19_gain20}`.
