# PRD — C1: a trigger that descends when the SNR cannot see the failure

**Status: Built** — C1 S2 enabled at N = 3 / extra 4 (owner gate 2026-09-26).

**2026-09-25** · Research + Solution-on-paper for a gated turn-protocol change · **no code in this
document, nothing merges on it.** Evidence classes: `sim` (`arq/protosim.py` traces run this
session, scripts in the session scratchpad, reproducible from the commands quoted) and `RF-bench`
(`docs/bench_results/arq_recovery_and_the_fade_cliff_2026-09-25.md`).

Inputs, in the order they were read: `docs/bench_results/c1_fade_cliff_measured_2026-09-25.md`,
`docs/reference/prior_art_arq.md` "The fade cliff", `CLAUDE.md` C1 and "Design discipline". Every
claim about the code below carries a `file:line`; where the code contradicts the inputs, this
document says so in §0 rather than absorbing it.

---

## 0. What the code says, and where it corrects the brief

Six findings. The first three change the shape of the problem; the rest bound the fix.

**0.1 — Mercury's element 1 already exists on the commanding end.** `AdaptiveLink.observe_silence`
(`arq/link.py:772-788`) is exactly "silence must count": an expected in-session window that decoded
nothing steps the *reported* SNR down one `olla_step_db` (0.5 dB) and the step rides `snr_q` to the
peer (`arq/turn.py:834-835`). It is wired on the deployable through `feed_outer_loop`
(`arq/link.py:1539-1541`), called from `absorb_window` (`arq/link.py:1583-1584`), called by the
station (`scripts/stations/station_v0_03.py:493`). Its tests are
`arq/tests/test_link_gate.py:879` and `:891`. The brief's "Fractor's controller only reacts to
delivery" is true of the *FER* term (`observe_delivery`, `arq/link.py:743-770`) and false of the
report as a whole.

**0.2 — In the simulation the controller does not "climb into the fade"; it selects once on a
healthy report and then freezes.** Per-window trace, seed 1 of the C1 scenario (static +12 dB,
`p_loss` 0.7, 3 kB; `scratchpad/c1_trace.py 1 0.7 12`):

| window | station | decoded | responder OLLA offset | responder reports | initiator's `_peer_snr` | initiator tx rung |
|---|---|---|---|---|---|---|
| 8 | initiator | KEEPALIVE | — | — | **12.0** | 8 → **6** |
| 9 | responder | 4 of 8 DATA | −1.79 | 10.8 | 12.0 | 6 |
| 11 | responder | 2 of 8 | −4.41 | 8.7 | 12.0 | 6 |
| 13 | responder | 1 of 8 | −7.38 | 3.9 | 12.0 | 6 |
| 15 | responder | 1 of 8 | **−10.0** (clamp) | 4.3 | 12.0 | 6 |
| 10–16 | initiator | nothing ×7 | — | — | 12.0 (frozen) | 6 → gives up |

The move 8 → 6 happens at window 8, on the first report the initiator ever hears (+12.0, before a
single DATA frame has been lost): that is `_rung_for` (`arq/link.py:480-510`) doing what the ladder
says at +12. The responder's receive-side loop then does its job — the offset hits the −10 dB clamp
in four bursts — but not one of its later reports reaches the initiator, whose `_peer_snr` stays at
12.0 while its `retries` climbs to 7 and `_on_timeout` gives up (`arq/turn.py:1532-1538`). Seeds 2
and 6 are identical in shape; seed 7 never heard a report at all (stayed on 8, `retx=0`); seeds 4
and 5 completed at 70% loss because a low report got through (`[8,8,8,5,5,5,5,5,8,8,…]` — a real
descent 5 → 8). So the measured defect is **the sender never learns what the receiver measured**,
and the receiver's evidence is fine. That is Mercury's finding stated from the other end: the only
signature the sender has is silence, and silence touches retransmission only, never rate — by
design, in words, at `arq/link.py:1581-1582`.

**0.3 — On the hardware run no rung below 8 existed.** `two_station_exchange.py:143-203` builds the
station command line and never passes `--allow-cross-fs`; without it `build()` keeps only rungs
sharing the anchor's sample rate (`scripts/stations/station_v0_03.py:522-526`), i.e. `[8,7,…,0]`.
Rungs 16–21 run at fs = 4000 and were not on the session ladder. `rung_changes=0` on the anchor
therefore means "at the bottom of the ladder it had", and the write-up's sentence *"a controller
that reacted to repeated ACK timeouts would have dropped to rung 19 or 16 and very likely
completed"* is not supported by that run: no trigger could have reached either rung. The hardware
result still shows the shape (40 retransmits, no move) but it cannot price the prize.

**0.4 — Range: the report channel cannot command the crawl family from a healthy reading.**
`olla_offset_db` clips the FER term plus the silence term at ±`olla_max_offset_db` = ±10 dB
(`arq/link.py:822-826`, `arq/rate_control.py:675`). Rung 8 has `fer_key=None`
(`arq/rate_control.py:325-326`), so under the goodput criterion it is priced as *error-free* from
reported `snr_floor_db + margin_db` = 0 + 1 = **+1.0 dB** up (`goodput_bps`,
`arq/rate_control.py:748-754`) and outranks every crawl and mid rung there (669 bps against 56.5).
The anchor → crawl handoff is therefore a hard step at reported +1.0 dB, and a station measuring
≥ +11 dB@4k cannot report below it. In the +12 dB scenario the deepest command the responder can
ever issue is +2 → rung 7/8, which is what its `rx` column shows. **"Robust rungs 16–19 never
selected" is guaranteed by the clamp, independently of any trigger.**

**0.5 — Speed: the silence rule moves 3.5 dB before the give-up budget ends the session.** With the
reverse path strong (fade +12 → −4 at t = 10 s, `ba_offset_db=+24`; `scratchpad/c1_trace.py 1 0 12
24 -4`) every responder report lands, and the initiator follows it: `_peer_snr` 13.0 → 10.5, rung
5 → 6, one 0.5 dB step per silent responder window. But the responder's own `retries` reaches 7
after seven silent windows and it gives up (`arq/turn.py:1532-1538`, `max_burst_retries=6` at
`:286`) — 7 × 0.5 = 3.5 dB of descent against the ≥ 11 dB the handoff needs from +12. Element 1's
receiver half exists and is roughly 3× too slow for its own give-up budget.

**0.6 — The sender has a silence budget, not a no-progress budget.** `advance` increments `retries`
only when the window held no own-session frame (`arq/turn.py:1505-1506` → `:1532`) and resets it
only on progress (`:1508-1511`); a heard ACK/KEEPALIVE that advances nothing leaves it untouched.
In the same asymmetric trace the initiator heard seven KEEPALIVEs in a row with `retries` = 0
throughout while `retransmits` climbed 1 → 12; only the *responder's* silence budget ended the
session. On the station the outer bound is `--max-keydowns` (`station_v0_03.py:1491`). Mercury's
element 4 ("never probe after the no-progress budget is spent") has no counterpart on the sender.

Two smaller corrections. `anchor_rescues` / `control_rung_rescues` (`arq/link.py:1184-1186`) are
counters of later-pass decodes in `rx_pass_plan`, not rescue machinery — the receiver's decode
order is the machinery (`arq/link.py:550-578`). And rung 19's floor is **−11.0 in the shipped
ladder** (`arq/rate_control.py:420`): the 2026-09-24 re-declaration to −10.0 (`85307de`) was
reverted the same day (`65466cc`), so CLAUDE.md's A2 row is stale on that point.

---

## 1. Where the change goes — the code path as it is (task a)

### 1.1 Receive side: how failure evidence reaches rate selection today

| step | site | state it reads / writes |
|---|---|---|
| window decoded | `AdaptiveLink.receive` `arq/link.py:1060-1205` | `_last_rx_rung`, `_last_rx_snr` set in `_decode_at` `:1441`; `last_decode_rung` `:1189/1194` |
| post-window order | `absorb_window` `arq/link.py:1545-1586` | `ingest → on_peer_report → rechunk → advance`, then the feed |
| bill the window | `feed_outer_loop` `arq/link.py:1519-1542` | DATA decoded → `observe_delivery(ok, lost)` against announced `burst_len` (`:1533-1537`); nothing decoded in session → `observe_silence()` (`:1539-1541`); any decode → `note_decode` (`:1532`) |
| FER term | `observe_delivery` `arq/link.py:743-770` → `RateController.observe` `arq/rate_control.py:939-1028` | `_ctl.snr_offset_db`; step ±0.5 dB × predicted FER where the curve has slope (`:1012-1015`); a rung with no curve (8, 19, 20, 21) rests on success and backs off 0.45 dB on failure (`:1016-1018`); leak 0.004 (`:677`); clamp ±10 (`:1020-1021`) |
| silence term | `observe_silence` `arq/link.py:772-788` | `_silence_offset_db` −0.5 per call, bounded −20; `_silence_rung` = the rung the hypothesis is about (`:784`) |
| clearing | `note_decode` `arq/link.py:798-819` | clears only on a decode at a rung at least as fast as `_silence_rung` (`:815-817`), else leaks (G4 flap guard) |
| the sum | `olla_offset_db` `arq/link.py:822-826` | clip(FER + silence, ±10) |
| onto the wire | `absorb_window` `:1585` → `TurnSession.snr_report_offset_db` `arq/turn.py:535` → `_frame` `arq/turn.py:832-836` | `snr_q = quantize_snr(_last_snr + offset)`, half-dB steps, −64…+63 (`arq/frame.py:172-190`) |

### 1.2 Send side: how the report becomes a rung, and where timeout evidence stops

| step | site | state |
|---|---|---|
| report decoded | `TurnSession.ingest` `arq/turn.py:1479-1481` | `_peer_snr`, `_peer_doppler` from the burst's **last** frame |
| absorbed | `absorb_window` `:1573-1574` → `AdaptiveLink.on_peer_report` `arq/link.py:731-741` | `_peer_snr`; `rung_changes` counts a `tx_rung` move; `_cmd_rungs` last four distinct |
| selection | `tx_rung` `arq/link.py:513-515` → `_rung_for` `:480-510` → `RateController._select_corrected` `arq/rate_control.py:854-878` | **stateless**: `_select_corrected`, not `select` — no up-hysteresis on the live path (`arq/link.py:507`); the sender adds no offset of its own (`:483-488`, the one-map rule) |
| keyed | `AdaptiveLink.transmit` `arq/link.py:844-966` | control-only bursts pin the anchor (`:931`); DATA flies `tx_rung`, retargeted only for `built_k` (`:938-948`); refuses a burst over `max_burst_frames` (`:955-958`, H6); stamps `rate_idx` with the rung keyed (`:965`) |
| silent window | `advance` `arq/turn.py:1505-1506` → `_on_timeout` `:1515-1590` | `retries += 1` (`:1532`); give-up above `max_burst_retries` (`:1533-1538`); unacked `_sent` → `retransmits += len(_sent)`, resend via `_send_turn` (`:1567-1579`) at whatever `tx_rung` says |
| where it stops | `absorb_window` `arq/link.py:1581-1582` | *"Sender timeouts touch retransmission only, never rate."* The link is never told a timeout happened |

`retries` is available to the link — `absorb_window` is handed `sess` — so reading the sender's
consecutive-timeout count needs no new state. What is missing is a rung the sender may fall to
that the receiver will decode without having been told (§3.1).

### 1.3 The state each element would need

| element | new state | where it would live |
|---|---|---|
| 1 sender fallback | consecutive DATA timeouts at the current rung; `fallback_rung` or `None`; `fallback_fires` (instrument) | `AdaptiveLink` (it owns rungs); fed from `sess.retries` in `absorb_window` |
| 1 receiver listen | "my last in-session window was silent" → widen the next ceiling and add the fallback rung to the pass plan | `AdaptiveLink.rx_pass_plan` `:550-578` + `TurnSession._listen_for` `arq/turn.py:1072-1121`, which today prices the window at `_peer_rate_idx` (`:1111-1117`) |
| 2 downgrade-only hold | "hold the fallback until a current ack": `TurnSession._consume_ack` already computes `ack_is_current` (`arq/turn.py:1963-1964`) and exposes `_ack_synced` | `AdaptiveLink`, read from `sess` |
| 3 bounded hold | consecutive held turns, re-armed by `ack_is_current` | same |
| 4 no-progress budget | consecutive turns with `will_resend > 0` and no frontier advance (`_consume_ack` `:1910-1913`, `:1959-1962`) | `TurnSession` beside `retries` |

---

## 2. What Fractor already has, element by element (task c)

| Mercury element | Fractor today | status |
|---|---|---|
| 1 — advance the retry counter on ACK timeout | `retries` advances on a silent window (`arq/turn.py:1532`); the **receiver's** report steps down on a silent window (`observe_silence`). Neither reaches the **sender's** rung: the report must arrive, and the timeout is walled off from rate by design (`arq/link.py:1582`) | **half built** — the commanding end has it; the acting end does not |
| — the same pattern, elsewhere | `ROBUST_ESTABLISH_AFTER_RETRIES = 3` (`station_v0_03.py:93`, `:501-509`; mirrored `arq/protosim.py:122`, `:570-573`): after three failed coherent CONNECTs the initiator latches the robust waveform, and an IDLE responder listens for it on *availability* (`arq/link.py:1147-1148`), so no report is needed. This is element 1 exactly — a retry-count-driven waveform drop the other end decodes without being told — scoped to establishment | **built for CONNECTING only** |
| — control survives when data cannot | M7 anchor pin for control-only bursts (`arq/link.py:931`); recovery KEEPALIVE rides the anchor (`arq/turn.py:1281-1282`, `:1587-1588`); the receiver always has an anchor pass (`arq/link.py:571-572`) | built — a wire-free fallback that already exists for control and not for DATA |
| — robust control routing | `_route_control_robust` (`arq/link.py:425-436`) routes control onto rungs 17/18 when `_peer_snr < −5` or establishment is engaged | built, but **keyed on the reported SNR** — the signal that is stale or absent in a fade, so it has the C1 defect at a second site |
| 2 — downgrade-only probing while unacked | none. `_rung_for` re-selects statelessly on every report (`arq/link.py:507`); `sel_smoothing`/`CRAWL_REPORT_SMOOTHING` (`arq/link.py:142`) smooth the *report*, not the sender's choice. The quiet probe (`arq/turn.py:1266-1271`, `recut_stall_turns` `:268`) is a frontier probe at the anchor, not a rate probe | **absent** |
| 3 — bounded asymmetric-link hold | the sender holds its last report indefinitely when the reverse path dies (`_peer_snr` frozen, §0.2); the only bound is the silence give-up | **implicit and unbounded** in the ack-arrives case (§0.6) |
| 4 — no probe after the no-progress budget | `max_burst_retries=6` gives up on **silence** (`arq/turn.py:1533-1538`); a heard no-progress ack neither counts nor resets (§0.6); station bound is `--max-keydowns` | **absent** for the no-progress case |
| — Chase on the retry | `ChaseRx` stacks a same-codeword repeat (`arq/link.py:290-316`); a rung change drops the accumulators (`_drop_foreign_combiners` `:1289`) | built — and it is why the first retry at the same rung is not waste at −5/−6 dB |

Nothing in this table should be rebuilt. The change is a *connection* — sender timeout → sender
rung, plus the receiver's side of the timing contract — and a bound on two budgets.

---

## 3. What it touches that is load-bearing (task b)

### 3.1 Wire: no bits move, but "controller-local" is also wrong

The question is not whether a frame field changes (none does) but whether the receiver can decode
what the sender falls back to.

* **To the anchor: wire-free and decodable by construction.** `rx_pass_plan` always ends in the
  anchor (`arq/link.py:571-572`), and `transmit` already stamps the keyed rung into `rate_idx`
  (`:965`) so the receiver's re-chunk guard (`arq/turn.py:1717-1730`) and next-window pricing
  (`:1485`) follow. A sender that resends DATA at the anchor after N timeouts is a one-end change.
  It fixes the simulated case (frozen on rung 6) and does nothing for the hardware case (already on
  the anchor, and no rung below it on that ladder).
* **Below the anchor: a two-end timing rule, no wire format change.** Three things stop an
  unannounced drop to a crawl/mid rung from being heard. (i) The receiver's listen ceiling is
  priced at the *last rung it heard* (`_listen_for`, `arq/turn.py:1111-1117`): an 8-frame rung-6
  window is ~7 s, `_recovery_listen` 1.75× that for the responder (`:1123-1135`), and the fallback
  frames are 13.26 s (rung 20), 14.60 (16), 18.16 (21), 25.56 (19) — a rung-19 frame ends after
  the window closes. (ii) The fallback rung is not in the pass plan unless a report commanded it.
  (iii) The capture is at the anchor's 48 kHz and the crawl family decodes at 4 kHz; `receive(fs=)`
  resamples per rung (`arq/link.py:1125-1132`) so this one is already handled. So the receiver
  must, on its own evidence (its last in-session window was silent), widen its next ceiling to the
  fallback rung's airtime and add that rung to its plan. Both ends run a deterministic rule on
  their *own* silence, not on a shared count — the two counts differ under asymmetric loss (the
  sender counts lost acks, the receiver lost data), which is why nothing can be agreed by
  arithmetic alone and the receiver has to over-listen. CLAUDE.md classes a change to turn timing
  as a turn-protocol change: **gated, but not a wire-format change.**
* **Not proposed: a sender-side SNR offset.** That is the two-maps failure — with each end
  applying its own offset the chosen rungs disagreed on 24 of 26 bursts and a clean burst was
  discarded (`docs/bench_results/timed_turn_protocol_2026-09-13.md:157-169`;
  `arq/link.py:481-488`). A fallback is a *rung* decision the receiver can enumerate, not an SNR
  the receiver would have to guess.

### 3.2 The OLLA offset

The FER term and the silence term are receiver state (`arq/link.py:263-278`) and a sender-side
fallback touches neither, so there is no double counting. Two interactions are real. When the
receiver decodes the fallback burst, `observe_delivery` corrects `_last_rx_rung` = the fallback
rung; 19/20/21 have no curve, so successes rest and failures back off 0.45 dB (`arq/rate_control.py:1016-1018`) — the right direction. And `note_decode` will *not* clear the silence term on a
decode at the slower fallback rung (`arq/link.py:815-818`, the G4 rule), so the receiver's report
stays depressed and does not immediately re-command the rung that just failed. That is a free
piece of element 2, on the receiving end.

The clamp is the range limit of §0.4. Widening `olla_max_offset_db` is **not** the fix: at +12 it
would need ≥ 11 dB of offset, C3 already attributes a −6.6 dB resting offset to the clamp on a
healthy path, and a wider clamp makes that worse. The fallback bypasses the clamp because it is a
rung, not an SNR.

### 3.3 The floor-plus-margin rule and rung 19's `fer_key=None`

The 8 → crawl handoff is a floor-rule step at reported +1.0 dB (§0.4), and rung 19 is eligible
from reported −10.0 (`−11.0 + margin_db`, `arq/rate_control.py:801`). Between those two numbers
the goodput argmax is decided by a *fictional* FER of 0 on rung 8 and a fictional 0 on rung 19,
i.e. by raw rate. Two consequences for a fallback:

* A fallback that lands on rung 19 while the report still reads ≥ +1.0 is undone by the next
  report that arrives, because the live path re-selects statelessly (`arq/link.py:507`). Without
  element 2 the sender will oscillate fallback ↔ rung 8 once acks resume — the gear-shift C3 names
  and the "knife-edge" the A2 row records for the 16/19 tie. The hold must be on the sender, and
  its release must be a *current* ack (`ack_is_current`, `arq/turn.py:1963`), not any ack.
* Measuring rung 19's crawl-surface row (`run_crawl_fer_surface.py`, no radio — the A2 row's own
  "next") does not remove this: rung 8's `fer_key=None` is the other half of the step, and rung 8
  has no surface row either (`fer_sources` prices it on the cliff model in every protosim run).

### 3.4 H6 sits on this path

A burst built at rung 8 (cap 64) and keyed after a drop to a robust rung (cap 1) raises in
`transmit` (`arq/link.py:955-958`); `arq/tests/test_burst_survives_a_late_rung_drop.py` registers
it as `xfail(strict=True)` and protosim reproduces it at 0 dB (`docs/bench_results/protosim_t6_2026-09-23.md`). A fallback from the anchor to any robust rung is that drop, made deliberately, every
time it fires. **The fix must key the one frame the rung can carry and re-queue the rest** — H6's
own stated correct behaviour — in the same change, or the trigger converts a stall into a crash.

### 3.5 Cross-fs is off by default on the station

`session_rungs()` returns `[8,7,6,5,4,3,2,1,0,20,21,19,16,17,18]` (`arq/phy.py:174-209`), but the
station keeps only the anchor's sample rate unless `--allow-cross-fs` (`station_v0_03.py:522-526`).
A fallback below the anchor is unreachable on the default station regardless of this PRD; the
cross-fs path has flown (`docs/bench_results/robust_establish_on_air_2026-09-24.md`) but its
default is a separate owner call.

---

## 4. Solution on paper

**Baseline copied:** Mercury's four elements (`prior_art_arq.md` "The fade cliff") and Fractor's own
`ROBUST_ESTABLISH_AFTER_RETRIES` pattern (§2), which is the same rule already proven on air for
establishment. **Improvement:** the receiver's OLLA and silence rule already exist, so the sender's
fallback does not replace rate control — it is a bounded override that engages only when the
report channel is provably not arriving, and it is released by the same currency test the re-cut
already uses. Staged so each stage is separately measurable and the cheapest ships first.

**S0 — instruments, ungated.** (a) A rung-dependent loss term in `protosim.Scenario` (the C1
write-up's own "what this does not establish"): `p_loss` as a per-rung map, or a delay-spread
proxy that erases coherent frames and spares the split-baud family. (b) A metric for the run of
consecutive in-session silent windows per station on the clean scenarios — this is what sets N
(§5.1). (c) `fallback_fires`, `fallback_turns`, `hold_releases` in `_metrics` and the station's
session record beside `rung_changes`.

**S1 — resend at the anchor after N consecutive DATA timeouts.** In `absorb_window`, when
`sess.retries ≥ N` and the last action was a DATA resend, `AdaptiveLink` sets `fallback_rung =
anchor`; `transmit` honours it for DATA the way it honours `built_k` (`arq/link.py:938-948`).
Receiver: nothing — the anchor pass exists. State: one int, one counter. Clears on `ack_is_current`
(element 2/3 in its simplest form). This alone fixes the frozen-on-rung-6 case of §0.2.

> **MEASURED 2026-09-25 — N is 3, and N alone is not enough.**
> `docs/bench_results/protosim_rung_dependent_loss_2026-09-25.md` §4 settles N from the
> clean-link distribution §5.1 asked for, and corrects its stated mechanism. Across 96 clean
> sessions (`static+12`, `static+4`, `drift+10`, `p_loss = 0`) the DATA sender's longest run of
> consecutive silent windows is **1**; the receiver reaches 2 twice. So **N = 1 fails F1** (fires
> in 12–34% of clean sessions), N = 2 is the floor the Chase argument independently gives, and
> **N = 3** is the recommendation — 0/96 in either role, one run of margin, four windows left
> before give-up. The mechanism is *not* turn-handoff dynamics as §5.1 says: all 35 silent
> windows fall in sessions with `frames_failed > 0` and the 49 zero-failure sessions have none,
> so clean-link silence is the ladder's own FER at floor + 1 dB landing on single-frame bursts.
>
> **But N is one of three coupled numbers, and moving it alone moves nothing.**
> `docs/bench_results/c1_the_descent_budget_2026-09-25.md`: the descent authority is
> `max_burst_retries` × `olla_step_db` = 7 × 0.5 = **3.5 dB** against an **11.0 dB** gap from the
> anchor's floor to rung 16/19 — §0.5's arithmetic, now reproduced end-to-end. Spending 3 of the
> 7 windows on N leaves **2.0 dB**. So S1's gate must move N, the step and the budget together,
> and the measurement also shows the shortfall is **not fade-specific**: a `static−15` channel
> with no dynamics at all, robust rungs priced at FER 0.000, still never descends (0/8). S1 as
> written fixes §0.2's frozen rung; it does not by itself open the robust half of the ladder.

**S2 — the pre-agreed fade rung below the anchor.** After M further timeouts *at* the anchor, the
sender keys the shallowest robust rung on the session ladder (`session_rungs()` orders them
20 → 21 → 19 → 16 → 17 → 18 by floor, `arq/phy.py:207-208`; rung 20, 13.26 s, −2.0 dB). The
receiver, whenever its own last in-session window was silent, prices its next ceiling at that
rung's airtime and appends it to `rx_pass_plan`. Requires the H6 fix (one frame keyed, the rest
re-queued). This is the stage that turns the simulated fade into delivered bytes *if* the robust
rung survives what the coherent one did not — unmeasured (§5.4).

**S3 — downgrade-only hold, bounded.** While a fallback is engaged the sender ignores any report
that would select a faster rung until `ack_is_current`; a held report that keeps arriving without
currency for K turns releases the hold anyway (Mercury's `ARQ_REVERSE_HOLD_MAX = 3`), so a one-way
path cannot pin the sender low forever.

**S4 — a no-progress budget on the sender.** Count turns where `_consume_ack` sees `will_resend >
0` and no frontier advance; add them to the give-up test. Today only silence counts (§0.6).

Cost side: no wire format change; a turn-timing change on the receiver (S2); a second selection
mechanism beside the one map, which must be visible in telemetry; longer silent windows on
already-silent turns (S2); the H6 fix as a prerequisite.

---

## 5. What it forecloses and the new failure modes (task d)

**5.1 Spurious fire on a healthy link.** Silent in-session windows occur with `p_loss = 0`: in the
seed-1 control the responder billed two silent windows in sixteen (`silent=2`, offset −1.0) and
the initiator retransmitted twice, on a channel that lost nothing — turn-handoff dynamics, not
loss. So N = 1 fires on a clean link, and every false fire costs a whole fallback turn (S1: one
anchor burst, ~2 s at 669 bps for 972 bits; S2: 13.3–25.6 s) plus the Chase accumulators the rung
change evicts (`_drop_foreign_combiners`, `arq/link.py:1289`) at exactly the SNR where combining
pays. N must sit above the clean-link silent-run distribution (S0b), and the first retry should
stay at the same rung so Chase gets its look — which is also Mercury's order: retry, then
downgrade.

**5.2 Oscillation.** Stateless re-selection (§3.3) plus a report that recovers to +12 the moment
one ack lands means fallback → rung 6 → timeout → fallback, each cycle costing a fallback turn.
S3's currency-gated release is the guard; without it S1/S2 can be *worse* than the freeze on a
link with intermittent acks. Falsifier F4.

**5.3 A hold that outlives the fade.** S3 pins the sender low until a current ack; on a path that
recovers while the reverse leg is still lossy the sender stays on the fade rung for K turns longer
than the channel warrants. Bounded by K; the price is K fallback turns of goodput.

**5.4 The prize is unpriced, and the sim cannot price it as it stands.** `p_loss` is rung-
independent (`arq/protosim.py:459`): every rung loses 70%, so a descent finds nothing and the
existing runs cannot show benefit. Physically a 34-baud M-ary rung (symbol 29 ms) should survive a
7 ms delay spread that a 2000 Bd rung with `n_taps=6` (3 ms span) cannot, but the coherent surface
was measured on Watterson at 1 ms and the crawl surface on Doppler, not spread; C4 says the `poor`
column is within ±1.3 dB of `moderate` on Doppler and says nothing about spread. S0a is the
instrument; until it runs, "descending would help" is a hypothesis.

**5.5 What it forecloses.** Nothing on the wire. It does add a second way a rung gets chosen, and
the invariant `rx_rung == peer.tx_rung` (`arq/link.py:12`) becomes "…or the pre-agreed fallback",
which every future receiver rule must keep. It also commits the receiver to over-listening on
silent windows (S2), which lengthens the very windows H2 wants to shorten; the two rows should be
gated together.

---

## 6. The measurements that would prove it wrong (task e) — written before any sweep

All `sim` unless stated; `arq/protosim.py` A/B with `compare`, 8 seeds minimum, branch ÷ base per
scenario.

* **F0 — reproduce this document.** Before any change, the branch's instrumented trace must
  reproduce §0.2 (offset −10.0 by the fourth decoded burst, `_peer_snr` frozen) and §0.5 (3.5 dB
  of descent before give-up). If it does not, this analysis is wrong, not the code.
* **F1 — no cost on a clean link.** On `static+12`, `static+4`, `drift+10-at--6dB/h` with
  `p_loss = 0`: `fallback_fires = 0` in ≥ 95% of seeds and goodput ratio ≥ 0.98. A single
  scenario below that and N is wrong or the trigger is.
* **F2 — the benefit exists only if the loss is rung-dependent.** With S0a erasing coherent frames
  at 0.7 and robust frames at ≤ 0.1: delivered bytes go from the current ~1500/3000 mean (5 of 8
  seeds gave up) to complete in ≥ 6 of 8. And with the *rung-independent* 0.7 the ratio must be
  ≈ 1.0 — a "benefit" there would be an artefact.
* **F3 — the oscillation count.** On `static+12-loss0.5` (acks intermittent), fallback engagements
  per session ≤ 2. More means S3 is missing or its release is wrong.
* **F4 — the hold is bounded.** With `ba_offset_db = −20` (reverse path dead) the sender releases
  or gives up within K + `max_burst_retries` turns; a session that runs to `max_virtual_s` fails
  liveness.
* **F5 — hardware, the actual claim.** Session E at peak 0.08 re-run **with** `--allow-cross-fs`,
  three sessions: `delivered > 0` with `fallback_fires ≥ 1`, against the recorded 0 B / 40 retx.
  Without cross-fs the run cannot pass and must not be quoted as a test of this PRD (§0.3).
* **The stop rule** (Mercury's, adopted): if F2's rung-dependent arm shows the robust rung failing
  at the same rate as the coherent one under the modelled spread, the trigger is not the lever and
  the row closes as "waveform-limited, not control-limited".

---

## 7. Not proposed, and why

* **Widening `olla_max_offset_db`** — §3.2; it would also widen C3's resting-offset defect.
* **A sender-side SNR offset** — the measured two-maps failure (§3.1).
* **A delivery-driven mode ceiling** — Mercury built it, measured it 23% worse and reverted it
  (`CLAUDE.md` C1 row); on an ISI channel goodput rises with mode speed despite erasure, so
  capping the re-climb loses. The hold in S3 is time-bounded and currency-released, not a ceiling.
* **Counting a heard no-progress ack as a timeout** — it would make S1 fire on the quiet-probe
  path (`arq/turn.py:1266-1271`), whose acks are *supposed* to carry no progress. S4 counts it
  toward give-up, not toward fallback.

---

## 7b. GATE TAKEN — 2026-09-25 (owner)

**S2, not S1. H6 first.**

The measurement that decided it is `c1_the_descent_budget_2026-09-25.md`, and it is arithmetic
rather than a judgement: `olla_step_db` 0.5 × `max_burst_retries` 7 windows = **3.5 dB** of
downward authority, against an **11.0 dB** gap from the anchor's floor to rung 16/19, with a
20 dB clamp the loop never approaches. No value of N makes a 0.5 dB walk cross 11 dB inside the
budget, so §8 Q1 is answered: the fallback is **the shallowest robust rung, reached by jumping**,
not the anchor reached by stepping.

Consequences recorded rather than absorbed:

* **S1 is explicitly NOT taken.** It fixes §0.2's frozen-rung case, which is real, and N = 3 is
  measured — but it spends 3 of the 7 windows and leaves 2.0 dB, so on its own it cannot open the
  robust half of the ladder. If it is added later it is for the frozen-rung case on its own merits.
* **H6 is the prerequisite and its gate is taken with this one.** S2 keys a rung whose burst
  capacity differs from the one the action was built under, which is exactly H6's crash.
* **§8 Q2 (N and M) is now partly moot for N** and entirely open for M. M is the number of
  timeouts at the anchor before the jump, and nothing here measures it.
* The receiver half of S2 still stands as written: it must price its listen ceiling for the
  fallback rung and add it to `rx_pass_plan`, or the jump transmits into a window that is not
  listening for it (`turn.py:1111-1117`).

**IMPLEMENTED AND ENABLED 2026-09-26 at N = 3 / extra = 4** (owner gate), including the
receiver half above: `fade_listen_rungs` arms the **whole** robust family once a run of silence
begins, because the two ends' silence counters diverge — measured, the sender counted a run of
25 consecutive silent windows while the receiver's longest was 5, so any scheme deriving the
rung from each end's own count mis-aims. Two further deviations the plan did not contain: the
jump **deepens** through the family rather than landing once (the shallowest robust rung's
−2.0 floor is no refuge from a −6 dB fade), and a station that is still hearing **mirrors its
peer's rung** off the `rate_idx` already on the wire.

**And a limit found immediately after, which is where this row now sits.** The descent reaches
rungs 16/17/18 in `tx_rung` and never keys them, because an all-control burst is pinned to the
anchor: at −13 dB the anchor's FER is 1.000 against rung 18's 0.000, so the peer's ACKs die and
the sender learns nothing. Lifting that pin takes two dead fade arms from 0/16 to 13/16 and
14/16 with no regression on the other eight. That is a separate owner gate and is not merged —
`docs/bench_results/c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`.

## 8. Open questions for the gate

1. **Is the fallback rung the shallowest robust rung (20) or the anchor's family only (S1 alone)?**
   S1 is a one-end change with no timing contract and fixes the simulated shape; S2 is the only
   stage that can reach the crawl family and it needs H6, cross-fs on by default, and the
   over-listen rule. They can be gated separately.
2. **N and M.** Set from S0b's clean-link distribution, not chosen. The Chase argument (§5.1) says
   N ≥ 2 regardless.
3. **Should the receiver's silence rule be faster?** 0.5 dB per window is one `snr_q` quantum and
   was chosen so every step is visible on the wire (`arq/link.py:777-778`). A larger step is a
   receiver-only change, needs no wire, and would shorten §0.5's 3.5 dB — but it is a second
   knob on the same behaviour and G4's flap finding (`:804-807`) was measured on the current step.
4. **H2 and this row share the receiver's window.** Gate them together or one will undo the other.
5. **Rung 8's `fer_key=None`.** The +1.0 dB step in §3.3 exists because the anchor has no curve
   below +4 dB. Measuring it (the coherent surface's grid bottom is +4; rung 8's cliff is at 0) is
   the same shape of work as rung 19's crawl row and removes a knife-edge this PRD otherwise has to
   guard with a hold.
