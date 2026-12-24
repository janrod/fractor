# D1 — charging the keying bracket picks better rungs, and never worse

Date 2026-09-22 · evidence class **`sim`** · harness `scripts/run_d1_bracket_repricing.py` ·
raw `results/d1_bracket_repricing.json` · gate `docs/reference/prd_pedestal_2026-09-21.md` §D1
(owner, 2026-09-22: "measure first, then default on").

**Answer to the gate's question: yes.** Over 156 (burst, channel, SNR) points × 32 paired
seeds, the bracketed model never selected a worse rung, and at the 5 points where the two
arms differ it selected one delivering **1.11–1.45× more** on a truth arm that prices real
sessions from emitted audio. The default is flipped.

**Answer to the gate's secondary question, and it cuts both ways.** The crossover moves by a
**full rung at 5 of 156 points** — all of them at burst 4, 8 or 32 — so the change is not
cosmetic by the PRD's literal test. At the **shipped `RateController.burst_frames` = 16**,
which is the only value the deployed `AdaptiveLink` ever constructs, the two arms pick
**identically at every point in +2…+26 dB@4k on both channels**. So: an honest model, a
measured gain where the burst is small, and **zero change to what the deployable selects
today**. The station sim reproduces that — 5/5 bit-exact with a clean close and a
byte-identical rung sequence under both models.

**D1 is an accounting correction, not a speedup.** Nothing got faster. The model stopped
under-charging by 0.41000 s per coherent key-down, so figures derived from it went *down*.

---

## 0. Sanity point, before any other number

| check | result |
|---|---|
| the bracket, derived from the emitter | **0.41000 s/key-down** = lead 0.3 + tail 0.1 + RRC runout 0.01000 at 2000 Bd (`RungLink.LEAD_SILENCE_S/TAIL_SILENCE_S/shaping_tail_s`), matching `CostModel.UNCHARGED_KEYDOWN_S` to 1e-12 |
| truth arm prices what the PHY emits | rungs 0 and 8, n = 1 and 4: priced seconds == `RungLink.transmit_burst(...).size / fs` **exactly to 1e-9 s** |
| known-good input decodes | rung 0, 3600 B, FER 0, seed 3 → bit-exact, clean close, 1643.7 delivered bps over 17.521 s, 6 key-downs, silence 13.7 % of the air |
| `selectable_rungs` after the charge | **unchanged**, `[0,1,2,3,4,5,6,7,8,16,17,18]`, and unchanged even in the counterfactual where `rung_airtime_s` charged the bracket per frame: the tightest rung is then 18 at 45.804 s against a 64 s cap (71.6 %) |

The last row answers the PRD's "`selectable_rungs`' airtime caps also tighten" directly and
twice over: they do not tighten at all as shipped (§4 — `rung_airtime_s` prices at zero on
purpose), and **no rung's selectability would change even if they did** — the coherent rungs
sit at 0.75–1.99 s against a 15 s cap with the bracket added.

## 1. The three arms

| arm | what it is |
|---|---|
| **unbracketed** | `CostModel()` as it shipped 2026-09-21 — `keydown_silence_s = 0.0` |
| **bracketed** | `CostModel(keydown_silence_s=CostModel.UNCHARGED_KEYDOWN_S)`, the bracket read off `RungLink` |
| **truth** | a real `TurnSession` pair per seed (`arq.pedestal_audit.audit_session`), frames dropped by an independent Bernoulli mask at the FER surface's own value, **every key-down the protocol built then priced from emitted audio** — keying bracket and 0.5 s turnaround both charged, control anchored at rung 8 the way `AdaptiveLink.transmit` anchors it |

Paired throughout: the same 32 seeds score every rung at every point, so an arm-to-arm
difference is a difference of *choice*, not of draw. `fast_fading=False` and
Doppler 0.1 Hz (`good`) / 0.5 Hz (`moderate`) reproduce
`run_goodput_selection_campaign.py`'s own re-scoring convention. The truth arm pins
`max_burst_frames` to the burst size the model arms priced and disables the adaptive sizer,
so all three describe the same burst structure.

## 2. Selection — U = unbracketed, B = bracketed, `*` = they differ

Cells are `U/B`, columns are SNR@4k from +2 to +26 dB in 2 dB steps.

```
 burst  1  good        8/8   4/4   4/4   4/4   3/3   3/3   0/0   0/0   0/0   0/0   0/0   0/0   0/0
 burst  1  moderate    8/8   4/4   4/4   4/4   3/3   3/3   2/2   0/0   0/0   0/0   0/0   0/0   0/0
 burst  2  good        8/8   4/4   4/4   4/4   3/3   3/3   0/0   0/0   0/0   0/0   0/0   0/0   0/0
 burst  2  moderate    8/8   4/4   4/4   4/4   3/3   3/3   2/2   0/0   0/0   0/0   0/0   0/0   0/0
 burst  4  good        8/8   4/4   4/4  3/4*   3/3  2/3*   0/0   0/0   0/0   0/0   0/0   0/0   0/0
 burst  4  moderate    8/8   4/4   4/4  3/4*   3/3   3/3   2/2   0/0   0/0   0/0   0/0   0/0   0/0
 burst  8  good        8/8   4/4   4/4   3/3   3/3   2/2   0/0   0/0   0/0   0/0   0/0   0/0   0/0
 burst  8  moderate    8/8   4/4   4/4   3/3   3/3  2/3*   2/2   0/0   0/0   0/0   0/0   0/0   0/0
 burst 16  good        8/8   4/4   4/4   3/3   3/3   2/2   0/0   0/0   0/0   0/0   0/0   0/0   0/0
 burst 16  moderate    8/8   4/4   4/4   3/3   3/3   2/2   2/2   0/0   0/0   0/0   0/0   0/0   0/0
 burst 32  good        8/8   4/4   4/4   3/3  2/3*   2/2   0/0   0/0   0/0   0/0   0/0   0/0   0/0
 burst 32  moderate    8/8   4/4   4/4   3/3   3/3   2/2   2/2   0/0   0/0   0/0   0/0   0/0   0/0
 SNR@4k       +2    +4    +6    +8   +10   +12   +14   +16   +18   +20   +22   +24   +26
```

Every difference is exactly **one ladder rung**, and in every case the bracketed arm picks
the *more robust* one. That is the mechanism, not a coincidence: the bracket is a fixed cost
per key-down, so it is a larger share of the faster rung's shorter cycle, and the faster
rung's higher FER then no longer pays for itself. It is also why the differences cluster at
burst 4–8: the fixed cost amortises away at burst 16 and the two models agree again.

## 3. Truth — what each pick actually delivers

Mean over 32 paired seeds, priced from emitted audio (bracket + turnaround charged, control
anchored at rung 8). `oracle` is the best rung of the whole coherent family on the same
truth arm at that point.

| burst | channel | SNR@4k | U → B | 539 B: U → B | ×  | 3600 B: U → B | × | oracle rung |
|---|---|---|---|---|---|---|---|---|
| 4 | good | +8 | 3 → 4 | 171.8 → 213.8 | 1.245 | 425.8 → 563.4 | 1.323 | 4 |
| 4 | good | +12 | 2 → 3 | 205.8 → 228.5 | 1.110 | 565.4 → 638.1 | 1.129 | 3 |
| 4 | moderate | +8 | 3 → 4 | 171.0 → 221.9 | 1.298 | 420.9 → 577.7 | 1.372 | 4 |
| 8 | moderate | +12 | 2 → 3 | 216.7 → 279.2 | 1.288 | 686.1 → 859.2 | 1.252 | 3 |
| 32 | good | +10 | 2 → 3 | 183.5 → 242.5 | 1.321 | 499.4 → 726.1 | 1.454 | 3 (539 B: 4) |

Paired per-seed, every one of the ten rows is ≥ 3 standard errors from zero (e.g.
burst 8 / moderate / +12 dB, 3600 B: **+173.0 bps, se 19.6**). At the other 151 points the
two arms pick the same rung, so the difference is identically zero.

**Against the oracle**, averaged over all 156 points: 0.8795 → **0.8857** at 539 B and
0.9066 → **0.9137** at 3600 B. Per burst size, where it is not identical:

| burst | 539 B, U → B | 3600 B, U → B |
|---|---|---|
| 4 | 0.9183 → **0.9383** | 0.9310 → **0.9552** |
| 8 | 0.8383 → **0.8467** | 0.9240 → **0.9317** |
| 32 | 0.8296 → **0.8383** | 0.8062 → **0.8167** |

Neither model is the oracle — both leave 6–19 % on the table at these operating points —
but the bracketed one is never further from it.

## 4. What was flipped, and what deliberately was not

**Flipped.** `CostModel.keydown_silence_s` now defaults to `KEYDOWN_BRACKET_S` (a new
module-level constant, so the field default and `CostModel.UNCHARGED_KEYDOWN_S` are one
arithmetic rather than two). `uncharged_keydown_s` therefore reads **0.0** at the default
and still reports the full bracket for a caller who sets `keydown_silence_s=0.0` to
reproduce a pre-2026-09-22 figure.

**Not flipped, and this is the load-bearing scoping decision.**
`arq.phy.rung_airtime_s` and `RungLink.frame_airtime_s` now price at
`keydown_silence_s=0.0` explicitly. They are **per-frame** quantities and every consumer
multiplies them by a frame count — `TurnSession._burst_cap`'s `by_time` divides an airtime
budget by one, `_listen_for` sizes a window from one — while the bracket is paid **once per
key-down**. Letting the flip reach them would have invented 3.3 s of airtime in a 9-frame
rung-8 burst and silently shrunk that burst from 9 frames to 7. The once-per-key-down
occupancy already has an emitter-truth home in `RungLink.keydown_airtime_s`. D1's
measurement was of rung *selection*; what a rung *declares* as its airtime is F2 in the PRD
and stays open.

Consequences of that scoping, all verified:

* `selectable_rungs()` unchanged (sanity table above).
* The floor rungs' ladder `frame_airtime_s` literals still agree with `RungLink` to 1e-3
  (`test_crawl_selection.py`), which they would not have under a blanket flip — and would
  have been wrong to "fix" by moving the literals, since `FloorOTALink` brackets 0.4 s of
  its own with no RRC runout and that has never been asserted against its emitter.
* `scripts/run_station_sim.py`: **identical output** under both models — 5/5 bit-exact,
  clean close, rung 669 → 4629 bps, SNR error −0.2…−0.5 dB.

**Tests that moved, and how.** Thirteen assertions were pinned to the old default. None was
fixed by editing a literal (`arq/tests/test_pedestal_audit.py`'s own lesson):

| test | fix |
|---|---|
| `test_cost_model_undercharges_every_keydown_by_exactly_the_bracket` | passes `keydown_silence_s=0.0` explicitly — it owns the SIZE of what was missing, which is only visible against the pre-D1 model |
| `test_the_gap_is_what_the_cost_model_itself_now_reports` | asserted at **both** settings, so it cannot decay into `0 == 0` |
| `test_the_shipped_default_is_unchanged_…` → `…charges_the_bracket_the_phy_emits` | asserts the default equals `RungLink`'s lead + tail + runout, and that the bracket is charged once per key-down rather than once per frame |
| `test_cost_model_burst_structure_matches_what_the_phy_transmits` | **re-pointed from `OTALink` to `RungLink`** — pointing it at the bracket-free emitter is how this defect survived (PRD §2 C3) |
| `test_cost_model_charges_exactly_one_preamble_per_burst` | renamed `…one_preamble_and_one_bracket_per_burst`; the saving over n separate transmissions is `(n-1)` of both |
| `test_doubling_the_rate_at_half_delivery_does_not_pay` | its `free` model now says `keydown_silence_s=0.0` too — "free" means no fixed per-key-down cost, and the constructor has to say all of it |
| `test_receiver_slot_count_covers_every_frame_a_burst_carries` (rungs 0/1/2) | compares the modulated span against `cm.burst_s(...) - cm.keydown_silence_s`, taken from the model's own field |

## 5. `KEYDOWN_LOSS_COST = 1.59` — re-derived, and it does not move

The PRD flagged it as "fitted against the unbracketed model and would need re-deriving".
It does not, and the reason is structural rather than lucky: `KEYDOWN_LOSS_COST` is consumed
only by `CostModel.keydown_goodput_bps`, whose denominator is `keydown_cycle_s(frame_airtime_s,
ack_airtime_s)` — frame + ACK + two turnarounds — and **that function never reads
`keydown_silence_s`**. It prices from the crawl rungs' emitter-truth `frame_airtime_s`
(`SplitBaudLink.total_airtime_s`, which has always had its keying silence *inside* it).

Checked, not argued: `keydown_goodput_bps` is bit-identical under both models at rungs
16/17/18 × FER {0, 0.2, 0.5}. And the fit reproduces — the regression's own denominator,
30.2 s, is `2 × 14.604 + 2 × 0.5` at rung 16 under either model, against the measured
48.0 s (se 2.6) for a lost key-down, giving 48.0 / 30.2 = **1.589**.
(`~/fractor-bench-data/2026-09-17_crawl_surface/control_rung/seeds16/lost_frame_cost.txt`,
215 delivered robust wall-clock sessions.)

**`KEYDOWN_LOSS_COST` stays 1.59.**

## 6. Published figures restamped

Two rows in `docs/RESULTS.md` are computed live through `CostModel` and move. Both were
*already* stale from the 2026-09-21 narrowing to 2000 Bd, so the decomposition is given
rather than one delta:

| figure | published (2400 Bd, unbracketed) | 2000 Bd, unbracketed | 2000 Bd, bracketed (shipped) |
|---|---|---|---|
| stop-and-wait delivered, rungs 0 → 8 | 203–450 bps | 162–381 bps | **135–259 bps** |
| …its turnaround share | 27–59 % | 23–55 % | **19–37 %** |
| turnaround sweep, 0 → 3 s (rung `turbo-16qam-2757bps`) | 792 → 109 bps | 605 → 97 bps | **347 → 87 bps** |
| …its turnaround share | 0 → 86 % | 0 → 84 % | **0 → 75 %** |

The turnaround *share* falls because the denominator grew, not because turnaround got
cheaper. D1's own contribution at the top rung is **−32.0 %** (381 → 259 bps, rung 0,
stop-and-wait, one frame per key-down) and **−16.7 %** at rung 8 — larger than the PRD's
"up to 18 %", which was a *session* figure at burst 16; a stop-and-wait cycle is one frame
per key-down, the shortest cycle there is, and a fixed charge bites hardest there. No ratio
here without its rung and burst size.

Figures **not** moved, checked rather than assumed: everything stored in a results JSON at
measurement time and merely restated (the 2026-09-07 goodput-selection gains, the FER
surface, the ladder profile's `delivered = info_bps × (1 − FER)`), and everything priced
from `RungGeometry` rather than `CostModel` (the whole of `prd_pedestal_2026-09-21.md` §1).
One caveat for whoever next runs `run_goodput_selection_campaign.py --analyze`: its
bootstrap columns (`win%`, `P(gain ≥ 1.15×)`, the CI) *are* priced live, and on the
pre-convention corpus `gain_median` at `good/+6` reads 1.261 under the bracketed model
against 1.300 under the unbracketed one.

`results/station_sim.json` is regenerated in this commit. Its `top_rung_bps` moves
803.3 → 669.4 and its airtime 12.77 → 14.84 s: that is the **2000 Bd narrowing** catching up
with a stale artifact, not D1 — the before/after arms of the station sim are byte-identical
to each other.

## 7. Threats to validity

* **No channel and no decoder in the truth arm.** Frames are dropped by an independent
  Bernoulli mask at the FER surface's value for (rung, SNR, channel). It prices the
  protocol's seconds per delivered byte and cannot see fading correlation inside a burst,
  clustered losses (which flatter selective repeat here), or what Chase would deliver — the
  same threat list as `prd_pedestal_2026-09-21.md` §6.
* **The FER surface's fading columns carry the two-symbol timing defect**
  (`shipped_rung_genie_ladder_2026-09-22.md`), so both model arms and the truth arm are
  ranking rungs on a surface that measures that defect as well as the channel. The
  comparison between arms is unaffected — they read the same surface — but the *absolute*
  bps and the oracle's identity would move with a regenerated surface.
* **`turnaround_s = 0.5` is a config default, not a measurement.** On-air reply latency was
  0.30 s (IC-7300) / 0.53 s (FTX-1F).
* **The rung is held fixed inside each truth session.** Rate control does not run, so a
  point is one operating point rather than a climbing session.
* Two channels and one payload pair. 539 B and 3600 B were chosen because the pedestal's
  share differs ~5× between them; nothing here generalises to a 20 kB transfer, where the
  handshake amortises.

## 8. Reproduce

```
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  .venv/bin/python scripts/run_d1_bracket_repricing.py --json results/d1_bracket_repricing.json
```

≈ 4.5 min, single process, 156 points × 32 paired seeds × 2 payloads × the whole coherent
family as an oracle.
