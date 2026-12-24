# Where Fractor's link layer differs from the incumbents (audit, 2026-10-06)

**Why this exists.** Owner direction, 2026-10-06: where Fractor's behaviour is an outlier against
the incumbents (PACTOR, VARA, ARDOP, STANAG 5066, Mercury), copy the incumbents unless we hold
built-and-measured evidence that our way is better. This is the list, checked against the code on
`main` at `288d990`, not against `prior_art_arq.md` or `protocol_comparison.md`, several of whose
Fractor cells predate shipped changes (session id, short control frame, listen-before-talk, CW ID).

Scope: link layer only (turn-taking, acknowledgement, give-up, timing, rate adaptation, recovery).
The waveform is deliberately clean-sheet (`design.md` §4) and is out of scope.

## A. We differ, and have no evidence our way is better — align

Ranked by what they cost today.

| # | behaviour | Fractor today | the incumbents | cost seen | where |
|---|---|---|---|---|---|
| A1 | reply after a burst whose last frame was lost | silent until the sender times out and resends the whole burst | reply at start + known length (ARDOP, VARA, PACTOR, Mercury); STANAG 5066 carries time-to-end in every D_PDU | 9/17, 17/35, 8/31 data windows on `RF-bench` 2026-10-05/06 | `arq/turn.py` `ingest`, `if not peer_done:` — **owner gate taken 2026-10-06** (`prd_late_reply_2026-10-02.md`) |
| A2 | when a connected session gives up | after 7 silent **windows** (`TurnConfig.max_burst_retries = 6`), unless a fade-hold is armed | **seconds without forward progress**: ARDOP 120 s, Mercury 180 s (its retry count drives rate and does not disconnect), PACTOR a count of fixed 1.25 s cycles (≈88 s); STANAG per-unit TimeToLive | A1b and A3 quit after 26 and 13 key-downs while DATA was still being decoded; a window lasts 2–46 s by rung, so the budget is 15 s to 5 min | `arq/turn.py` `_on_timeout`; the time-denominated `fade_hold_s` (900 s) applies only while a fallback is armed |
| A3 | how a receive window decides the burst is over | energy tracker + a decoded `end_of_turn`; start + announced length only with `--announced-end` / `--scheduled-end` (both opt-in) | start + known length, in every system above | the co-channel-carrier give-ups of 2026-10-02; R1 (CPU +6.5%) and bench R3 (carrier 3/3) passed for v5 | `arq/streaming_rx.py`; station flags default off |
| A4 | upshift after clean delivery | OLLA rests on a flat FER curve, so a link recovering from a fade can sit on a slow rung; `--ceiling-upshift` (U1c) is opt-in | VARA `ACK2` ("received, go faster"), PACTOR CS4/CS5 — delivery alone moves the rate up | 1.8–2.1× longer delivery recovering from −13 dB to +8…+10 dB (`sim`, `c3_session_cost_2026-10-04.md`) | `arq/rate_control.py` `ceiling_upshift_db`, default 0 |
| A5 | turnaround timing | a declared slot (`turnaround_s = 0.5`) exchanged in CONNECT; measured reply-time tracking (`--adaptive-reply`, RFC 6298) is opt-in | ARDOP measures the leader the receiver needed and reports it; VARA times automatically; PACTOR fixes the cycle; Mercury publishes measured constants | slot exceeded on 9–20 of 15–39 turns in today's bench runs | `arq/turn.py` `adaptive_reply = False` |
| | **A5 re-scoped 2026-10-06, before any code.** `--adaptive-reply` widens the *listen window* at run time (RFC 6298). The incumbents do not do that: ARDOP measures the leader once at connection and reports it, then both ends hold the cycle fixed, and this repo built and **reverted** a runtime-adaptive turnaround for exactly that reason (`CLAUDE.md` "Design discipline"; pinned by `test_the_slot_is_a_session_constant`). The faithful copy is to **declare the measured reply latency in CONNECT** instead of the constant 0.5 s; the pair already adopts the slower declared value. Flipping `--adaptive-reply` would make Fractor the outlier, so it stays opt-in. | | | |
| A6 | acknowledgement state in the data codeword | every DATA frame carries live `snr_q`/`doppler_q`/`ack_seq`/SACK, so a retransmission is a different codeword | Mercury keeps ack state on the control frame and replays data byte-identical; PACTOR's Memory-ARQ needs identical repeats | Chase combining delivers 0 bytes in a live session; 26–90% of identical repeats discarded | frame v4 layout — a **wire change**, so the largest item here |
| | **A6 stopped 2026-10-06 at Step 0**: in live sessions Chase improved progress on 2 of 48 paired seeds (AWGN and `moderate`); the knee stalls at the control level, which data-frame identity cannot reach. Mercury's split pays for Mercury because its sessions fail on data; ours, measured, do not. No frame v5. [`chase_live_ab_2026-10-06.md`](../bench_results/chase_live_ab_2026-10-06.md) | | | | |

## B. We differ, and have evidence for our way — keep, with the evidence named

| # | behaviour | incumbents | our evidence | class |
|---|---|---|---|---|
| B1 | receiver commands the rate (one map, one wire number) | STANAG Ed4 sender-selects; VARA receiver advises; PACTOR negotiates | both ends selecting on their own OLLA disagreed on 24 of 26 bursts; a clean 3-frame burst was discarded | `RF-bench` |
| B2 | multi-frame bursts with SACK selective repeat (window 8) | amateur family window 1; **STANAG 5066 does this** (window 128) | 8/8 frames from one acquisition to 2068 km; 12/16 to 2900 km with individual losses | `real-HF` — copies STANAG, not an outlier |
| B3 | fade-hold value 900 s | structure copied from Mercury (seconds of no progress); their value is 120–180 s | 602 s protosim fade; every incumbent default would give up inside it | `sim` only — keep, but flag |
| B4 | control rides the fallback rung, capped at rung 19 | Mercury: control always on its most robust mode | block-family boundary: k=96 caps 0/8, k=972 caps 6–8/8 at −18 dB | `sim` only — keep, but flag |
| B5 | Doppler-gated rate selection | none does it | pilot-density regime of rungs 0–4 vs 5–8 | `sim` — Fractor-only |
| B6 | never sends BREAK | ARDOP, VARA and PACTOR all have a break-in | the live-lock in `prd_turn_protocol.md` §5a | check the evidence class before relying on it |

## C. Already aligned — no action

Session id in every frame (VARA/ARDOP/Mercury) · ARDOP's teardown linger, re-answering duplicate
DISCONNECTs (`TurnState.LINGER`, `linger_turns = 4`) · listen-before-talk on CALL, retries and
the hold, never in-session data (ARDOP) · periodic station ID every 600 s (ARDOP's interval; a CW
ID rather than ARDOP's FEC ID frame) · end-to-end CRC-32 over the message, deliver nothing on
mismatch (B2F, STANAG) · a short control frame and a detected ACK (PACTOR/VARA/Mercury's cheap
acknowledgement) · closing the rate loop on delivery (Mercury OLLA) · IDLE/KEEPALIVE exchange
when neither side has data (ARDOP) · built-in compression (PACTOR, VARA).

## Not outliers — one incumbent only

STANAG 5066 Ed4's two rate criteria (bulk vs latency) and its D_PDU size that tracks the error
rate are single-system choices, not a consensus. They stay open questions in `prior_art_arq.md`.

## Order — owner go 2026-10-06

**Owner, 2026-10-06: go for A1 → A5 in this order.** A6 changes the frame format on the wire, so its
design comes back to the owner before code. The scope is the link layer only: the waveform stays
Fractor's own, list B keeps its named evidence, and anything there resting on `sim` alone moves to
list A if a real-path measurement goes against it.

### Proposed order (as written before the go)

A1 is gated and next. Then **A2** (it ended two of this morning's bench runs while data was still
flowing), **A3**, **A4**, **A5**, and **A6** last because it changes the wire format. Each still
goes Research → Solution → Review → Gate → Code; under the owner's principle the gate question is
"copy the incumbents?", and the checks test our implementation of the copy, not whether the copy
beats our old rule.
