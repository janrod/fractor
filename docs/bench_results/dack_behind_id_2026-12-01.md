# A detected ACK behind the CW ID is missed (2026-12-01)

Status of the record: defect traced and fixed on `fix/dack-id-early`; falsifiers registered 10:1x 2026-12-01 before
any run; verdicts below as they land.

**The defect.** The station keys its periodic CW ID in front of the burst due when the 600 s interval runs out
(`StationId.prepend`). When that key-down is a detected ACK, its code starts ~6 s into the peer's window (the 5.6 s ID
and its gap), past the detected-ACK search's 3 s width (`DackPhy.window_s`), and the peer misses it: a resend, and the
two ends' silent ceilings exposed to each other. `excise_cw_tone` trims only an ID found within 3 s of the window's
start, and at -12.5 dB@4k `find_id` finds none.

**Evidence.**
- Real-time stack-sim, -12.5 dB@4k seed 2 (2u's cell), both `main`-equivalent arms (the candidate's 2w_rt run and the
  2v-due V6 run): the responder's TX 11 is a detected ACK behind its ID (10.3 s), and the initiator logs a decode miss
  at the same turn on both. On the dumped windows (`A_rxfail_1.npy`) `DackPhy.detect` finds code 0 at lag 6.65 s
  with a 12 s search and nothing with the 3 s one, with or without the excision (`sim` on the recorded audio). On
  the 2v-due arm the miss led to an 18.1 s key-down overlap (both silent ceilings within 7 s of each other).
- Bench 2026-12-01 s354 (`RF-bench`): one of the four detected ACKs the FTX-1F missed was the IC-7300's 10.6 s key-down
  (582.6-593.2 s), a detected ACK behind its ID.

**The fix** (`StationId.on_this_keydown`). A station that keys detected ACKs takes its periodic ID early, up to
300 s ahead, on a full frame (located by its preamble behind the ID, as every ID'd DATA frame is); strictly due, it
identifies on whatever key-down comes, so no ID is ever later than today. A station keying no detected ACKs is
unchanged. Rejected: searching again at the ID's offset on the receiver (~1.2 s CPU on every window without a detected
ACK, the Pi budget's cost); keying the ID behind the code (the false-ACK band check reads a keyed band after the code).

## Falsifiers (registered before any run)

| | measurement | fires if |
|---|---|---|
| D1 | the unit test (`test_a_station_keying_detected_acks_takes_its_id_early_on_a_full_frame`) | fails |
| D2 | real-time stack-sim -12.5 dB@4k seed 2, the initiator's 4th key-down erased from 12 s, 3000 B (bench-b) | a detected ACK keyed behind an ID; a missed detected ACK at an ID turn; any station's periodic IDs more than 600 s apart |
| D3 | stack-sim phase C, lockstep, 33 pairs against `main` (Mac mini) | geomean under 0.97, any run not bit-exact, or an overlap past 1 s |
| D4 | 2u's 11 real-time cells on 2v-due + this fix, against 2v-due's V6 runs | overlaps past 1 s on more cells than 2v-due's; any session undelivered; a lower median goodput |

**D1 holds** (45 CW ID tests pass).

## Verdicts

**D3 holds** (Mac mini, 09:59-10:15): phase C lockstep, 33 of 33 pairs decision-identical to `main` `dd473385`, so
geomean 1.000, bit-exact as `main`, no new overlap. Phase C's sessions end before the early-ID horizon opens, so the
rule never acts there; D2 and D4 are where it does.

**D4 holds** (bench-b 11:55-14:34, `build/2vdue-dackid` `d470aee1` = 2v-due + this fix, against 2v-due's V6 runs):
-12.5 dB s1 and s2 first came back void (one late block each) and were re-run, both valid. 11 of 11 delivered
bit-exact; overlaps past 1 s on 0 of 11 cells (2v-due 1); median goodput 21.1 bps (2v-due 19.5): -12.5 dB s3 39.7, s4
41.3, every other cell 21.0-21.1 (2v-due: s1 and s5 40.5, s2 15.3, the rest 19.5; these cells flip between a ~20 and a
~40 bps path run to run). Resends: 1 a session on all 11 (2v-due: 2 on 8, 3 on 2, 5 on 1), the one the ID turn cost gone.

**D2:** no detected ACK keyed behind an ID on any of the 11 runs (2v-due: the responder did on 10 of 11, once a session
~600 s in); -12.5 dB s2 (re-run) no missed detected ACK at the initiator (2v-due's run: 3 misses, 5 resends, the 18.1 s
overlap). The ID clause **fires as written**: the initiator's periodic IDs are 619-620 s apart on most runs. It fires
on 2v-due's runs too (623-632 s), so the clause as registered measures the wrong thing: the station's rule
(`StationId.due_before`) is that no key-down ends more than 600 s after the last ID without carrying one, and the gap
between IDs grows by the silence between key-downs. Measured as that rule (`d2_check.py`: every key-down's end
against the last ID, or the anchoring first key-down), 0 breaks on every run of both arms. The clause's verdict stands
as fired; whether the rule needs a tighter interval is a compliance question (the owner's), not this fix's.

Instruments: `~/fractor-bench-data/{rt_combo.zsh, rt_combo_rerun.zsh, d2_check.py, score_combo*.py}` on the bench-b.
