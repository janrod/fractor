# Adversarial architecture + code review — 2026-08-29

Full-stack review of the v0.03 deployable requested by the owner: architecture against
PACTOR-4 / VARA / best practice, then a fanned-out adversarial code review. Method: 3
architecture lenses + 7 subsystem reviewers (each reading its files in full), every
blocker/major finding passed to an independent verifier instructed to refute it from the
code. 43 agents total. **Every blocker/major finding submitted for verification was
CONFIRMED — none refuted — and the decisive ones were reproduced by executing the shipped
code**, not by reading it. Findings carry file:line and an operating point; "measured this
review" means an agent ran the code and observed the number.

Status of everything below: **found, not fixed.** Nothing in the tree was changed by this
review. Fix batches at the end; design-touching items need the owner gate per CLAUDE.md.

## Verdict

The architecture bet survives review — again. All three lenses agree the single-carrier /
turbo-equalization / adaptive-ladder copy is the right family (PACTOR-4's own), raw-rate
parity is real on bench evidence, and the openness + PAPR/ALC advantages are genuine (the
ALC half bench-proven at 2 W; the dB value unmeasured). What does not survive is the
assumption that the deployable implements the architecture: the review found the **turn
timing layer is structurally broken and has never been tested** (the sim exchanges bursts
atemporally — no layer consumes `action.listen_s`), a **reproduced silent-data-loss bug**,
the **fabricated-telemetry defect class reintroduced** in a worse form than the v0.01
hardcoded 10.0 dB, and the rate controller able to **pin itself underwater with no
drop-to-safety** under the campaign's own recommended flag. Two of the confirmed bugs were
introduced by the 2026-08-28 night shift and passed its 646-test gate.

## The structural discovery: the turn-timing layer was never simulated

Three confirmed blockers are one family, and together they quantitatively explain the
field contact's 8.4 s cadence and 3 RF collisions (previously attributed mostly to decode
CPU):

1. **The sender's listen window structurally cannot contain the peer's reply**
   (`arq/turn.py:409`). The receiver records its FULL derived window before decoding
   (`station_v0_03.py:424` → `radio/hardware.py:128` — `sd.rec + wait`, fixed length, no
   early exit), then decodes, then keys. The sender budgets one `turnaround_s + guard`.
   Measured at the field configuration (anchor rung 8, 1.3167 s/frame): initiator window
   2.82 s vs responder reply latency ≥ 5.7 s. The initiator times out **every data turn**,
   retransmits, and keys into the responder's reply — the measured collision signature.
2. **Windows are priced at the anchor rung's airtime forever**
   (`TurnConfig.frame_airtime_s` pinned once at build, `station_v0_03.py:93`): at rung 2 a
   responder listens 28.0 s for a 3.4 s burst — ~24 s of dead air per turn, with the
   initiator retransmitting into it.
3. **Nothing on the wire announces burst length** (`_peer_burst_frames` updates only from
   the last-heard DATA count, `turn.py:711`; the "peer's announced burst" docstrings are
   false). The first burst ≥ ~4.4 s of airtime overruns the responder's 4.93 s
   post-CONNECT_ACK window mid-burst.

The sim gate is 5/5 **and structurally blind to all three**: `two_station_sim` /
`run_station_sim` hand bursts across directly and never consume `action.listen_s` or model
wall-clock. This is the repo's worst defect class (sim/live drift) in a new flavor: the sim
doesn't fabricate what live measures — it **omits what live suffers**. Every incumbent
avoids the problem structurally (PACTOR: synchronous cycle; ARDOP/VARA: continuous receive,
decode on leader detect, reply when the burst *ends*). The fix is a design item (streaming /
early-exit receive + honest window pricing + a burst-length field), not a constant tweak.

Corroboration already in the record: the sim gate's rung climb tops at 4344 bps (rung 1) —
rung 0's 5554 has never appeared in a session-level result (see finding T5).

## Tier 0 — confirmed blockers to fix before the next key-down

| # | Where | What (operating point) | Status |
|---|---|---|---|
| T1 | `arq/turn.py:409`, `station_v0_03.py:424` | Turn-timing family above — cause of the field cadence/collisions | CONFIRMED, arithmetic reproduced from shipped constants + field log |
| T2 | `station_v0_03.py:327` | `serve()`'s per-session `atexit._run_exitfuncs()` runs and clears the whole process atexit stack, including sounddevice's `Pa_Terminate` handler → **responder audio dead from session 2 onward**, retried forever as "session error … re-listening". Introduced by the night-shift fd-leak fix | CONFIRMED, reproduced in the repo venv |
| T3 | `arq/turn.py:697,774-778` | **SACK renege data loss**: receiver drops SACKed out-of-order frames on a rate/k change after the sender irrevocably retired them → both ends close DONE, payload corrupt. Repro: 1300 B, chunk s2 lost, rung change → delivered 333/1300, `bit_exact False`, both `done True` | CONFIRMED, reproduced by execution (two configs) |
| T4 | `station_v0_03.py:453` → `turn.py:525,353` | **Fabricated snr_q**: empty listen window → NaN mapped to 0.0 → stored unconditionally → next KEEPALIVE/fresh frame carries `snr_q=0` (wire has no SNR-unknown sentinel; Doppler got 255, SNR didn't) → peer rate-crashes to anchor / livelocks. Found independently by 5 of 7 reviewers; executed proof. The v0.01 "hardcoded 10.0" class, reintroduced worse | CONFIRMED, reproduced by execution |
| T5 | `arq/turn.py:294`, `station_v0_03.py:462` | **rechunk starvation**: call order (`on_burst` refills `_sent` before `rechunk`) means a one-way sender can never re-cut to rung 0's k=1458 → rung 0 flies 111 B chunks 64.5% filled = 3702 effective bps < rung 1's 4344 — selecting the flagship rung is a ~11% net loss and 5554 is structurally unreachable live. Plus: a re-cut that lands, followed by a downshift, crashes the station | CONFIRMED, reproduced (rechunk returned False every turn of a clean 2 KB transfer) |
| T6 | `arq/rate_control.py:267,454-459` | **FER-surface clamp below +4 dB**: curve-priced QPSK rows read FER 0.0 at the grid bottom and `_eligible` bypasses the floor test for curve-priced rungs → with `--doppler` declared (the campaign's own groundwave recipe), `select_stateless` returns lean QPSK priced error-free at −5 and −10 dB; BPSK anchor is never argmax once a channel is known. No drop-to-safety exists below the swept range | CONFIRMED, reproduced numerically at −6…+4 dB |

## Tier 1 — strategic gaps vs the incumbents (decide before NVIS)

- **The mid-SNR envelope hole is the competitive verdict.** Deepest live operating point ≈
  −5 dB@4k single-look (−6 with Chase ×2); PACTOR-4 establishes and runs to ~−17.5/−20,
  VARA's slow gears similar. Between −5 and −20 dB@4k Fractor has **no keyable rung**
  (floor rungs excluded by `MAX_FRAME_AIRTIME_S=15` at 162–5184 s/frame) — and on fading
  the live floor is nearer 0 dB (rung 8's error-free floor on `moderate`). A marginal
  night NVIS path dips through exactly this band; P4 downshifts and holds, Fractor tears
  down and cannot re-CONNECT. The "one protocol spans −26 dB to 5554 bps" claim is a PHY
  claim the deployable currently inverts; `comparison.md:80-85` states it without the
  deployable caveat `RESULTS.md` carries (docs disagree).
- **Control robustness is inverted vs every incumbent.** Everyone else's control is *more*
  robust than data (VARA FSK ACKs, PACTOR CS, Mercury "signalling survives when payload
  cannot"); Fractor's CONNECT/ACK floor equals its data floor, and the built compact
  control frame (needs ~+10 dB) stays correctly unwired. Establishment is therefore the
  weakest link on any marginal path — and it was the measured collision edge in the field.
- **Chase's honest domain is narrower than documented and its plumbing is compromised**:
  (rung, slot) combiner keys assume a cumulative-restart invariant the SACK protocol does
  not provide — under partial loss, retries renumber slots and different codewords sum
  into one accumulator (`arq/link.py:95`); the feed threshold hardcodes
  `ACQ_GATE_K_RECOMMENDED` instead of `self.acq_gate_k` (`link.py:313`) and is invalid
  in-session. Do not expect on-air combining gains until both are fixed.
- **Delay spread: the deployable covers ~2.1 ms, not 8.8.** All coherent rungs pin
  `n_taps=6` causal (2.083 ms at 2400 Bd); frame geometry caps LS estimation at L≤6 (lean)
  / L≤10 ≈ 4.2 ms (dense). 8.8 ms = 21 taps needs 41-symbol pilot runs — a frame redesign.
  `RESULTS.md:187`'s deployable column ("matched — same equalizer") overstates;
  `STATUS.md:105` ("~1–3 symbols") understates. Fine for one-hop 400 m; multi-hop NVIS at
  3–5 ms will raise coherent floors while P4 holds.
- **The fast-fading hole starts at ~1 Hz, not 10.** Coherent interleavers span one frame
  (0.26–1.21 s) < 4·Tc at 1 Hz (`rate_control.py:219`); safe rungs carry no
  `max_doppler_hz` so no measured Doppler can exclude them, and `fast_fading` is hardwired
  False (`link.py:149`).
- **The acquisition gate does not survive its own fresh artifact.** Shipped k=25's comment
  cites the superseded noise max (19.7; fresh 4 s leg: **27.73**); the artifact's
  k=38.3 is derived at −6 dB and would gate 1%+ of genuine −8 dB bursts (signal min
  33.06). The k-window for a −8 dB floor is [27.7, 33.1] — thin, window-length-dependent.
  Worse: impulsive noise saturates the CFAR at ~1e10–2e11 because the energy guard zeroes
  most of the trace and the median goes to exactly 0 (`acquisition.py:126-136`) — the gate
  *and* the Chase feed pass every static crash, on the QRN-heavy bands NVIS lives on. Fix
  direction: median over surviving cells only (OS-CFAR discipline), then re-derive k at
  the −8 dB design point per window length.
- **Cadence/ACK cost remains the structural gap** (100%-of-a-data-frame ACK vs incumbents'
  1–16%; measured 8.4 s field cycle vs VARA 6.2 s carrying 5.2 s of payload) — root cause
  known-open (cheap-ACK unwired, acquisition-plateau problem). The Pi-4 target compounds
  it: gated in-session window ~0.16 s on an M4 Max scales to ~0.8–1.6 s on a Pi against a
  0.5 s slot that "never widens" — "runs on a Pi + $3 card" is a bill-of-materials claim,
  not a demonstrated real-time one.

## Tier 2 — operational/regulatory shell (before unattended `--serve` outings)

- **No callsign anywhere** (frame, CONNECT payload, default `--message`) — unattended
  `--serve` transmits unidentified: JA compliance gap; every incumbent carries callsigns.
- **No busy-channel detection on any TX decision** — a serve responder will key
  CONNECT_ACK over a third-party QSO, repeatedly, unattended.
- **The 2-bit wire version field is saturated at 3** (`frame.py:58`; 4 aliases to 0,
  parser silently drops) — the next wire break is the last cheap one. Bundle it:
  **frame v4 = version+capabilities + callsign + SNR-unknown sentinel + burst-length
  announcement** — one gated wire change closing four confirmed needs (T1c, T4, ops 1, 3).
- Unattended survivability holes that *look healthy in the log*: `CatRig._run` ignores
  rigctl's exit status → silent no-op PTT on serial loss (`station_v0_03.py:272`;
  `radio/hardware.py`'s RigctlRig raises — inconsistent); `SystemExit` from `pick_audio`
  escapes serve's `except Exception`; `--log` is opt-in and timestamps are relative
  (cross-station alignment impossible); exit code 0 + success-shaped JSONL on
  retry-exhaustion DONE (`more_fragments` is never read by any receiver path) — a
  truncated transfer can count toward the alpha's "3 clean outings".
- Session hygiene on a shared frequency: IDLE bypasses the session-id filter for all frame
  types (`turn.py:533`) and CONNECT doesn't clear `_rx_buf`/`_rx_ooo` (`turn.py:662`) —
  pre-session contamination survives into delivery; both stations default `--session-id 42`.
- Operator traps with no runtime guidance: CFO wraps mod 150 Hz (a 100 Hz dial error reads
  as a plausible −50 Hz and nothing decodes, `acquisition.py:130`); `--doppler` operand
  asymmetry (one end forgetting the flag → persistent rung mismatch at healthy SNR);
  T/2 path (`receive_burst_fs`) silently lacks `_slot_extent_skip` — the duplicated gate
  block already drifted (`otalink.py:786`).

## What held up

Frame v3's session_id + ARDOP teardown rule (verbatim, correct); M7 anchor routing and
`rate_idx` stamping; compression pinned by regression; the stateless symmetric selector
demonstrated live (with the boundary-quantization caveat, `link.py:328`); SCO measured
this review as a **non-problem** to ≤50 ppm/pair at the airtime cap (the known-open
"untracked" flag is stale — per-frame re-anchoring absorbs it; cliff at ~100 ppm pair);
single-carrier ALC survivability bench-proven; telemetry JSONL richer than any incumbent
TNC; openness/cost unmatched. The test discipline is real — and still missed a whole
layer, which is the lesson: **the sim gate needs a wall-clock-faithful leg** (simulated
audio timeline consuming `action.listen_s`, PTT delays, decode latency) as a merge gate.

## Recommended sequence

- **Batch A — defect fixes, ungated** (restore existing intent): T2 serve/atexit; T3 keep
  SACKed data until cumulatively acked (TCP-SACK renege rule); T4 receiver-side guard
  (never overwrite `_last_snr` from an empty window) pending the wire sentinel; T5 rechunk
  call-order; T6 floor-test curve-priced rungs below the grid; CFAR median-over-survivors;
  chase-feed uses `self.acq_gate_k`; fs/extent-skip parity; CatRig returncode; SystemExit;
  doppler NaN guards (`doppler.py:117`, `turbo_qam.py:201`); OLLA double-offset
  (`rate_control.py:525`); `--log` default-on + absolute timestamps; exit-code honesty.
- **Batch B — gated design**: the turn-timing redesign (streaming/early-exit receive,
  window pricing at the actual rung, reply-when-burst-ends) — copy ARDOP's IRS behavior
  properly this time; plus the wall-clock sim leg that would have caught it.
- **Batch C — gated wire change (frame v4)**: version/capabilities + callsign + snr_q
  sentinel + burst-length. One break, four needs, last cheap version number.
- **Then** re-run the 400 m series. NVIS decisions (envelope hole, n_taps geometry,
  interleaver/fast-fading) are design questions for after the alpha gate — but schedule
  them; they are the make-or-break items.

Full agent transcripts: session workflow `wf_5143d981-2c5`.
