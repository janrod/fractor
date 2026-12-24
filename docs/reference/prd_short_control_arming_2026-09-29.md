# PRD — the short-control arming mismatch (2026-09-29, `sim`)

**Status: measured; owner gate open (ship = flip two defaults).** Branch `ws-h/short-ctl-stack`,
on `main` after the mirror fix (`cfea40e`).

## Problem

A7 (a) sends lean control as a short rung-19-geometry frame as soon as the SENDER's S2 fallback
arms, but a listener tries that frame only once ITS OWN silence run arms
(`AdaptiveLink._short_control_rx`). The two ends' silence counters diverge by design (the end that
still hears never goes silent), so a listener can be deaf to its peer's control for N windows or
for ever. It was seen on the 0 dB robust-rung bench (2026-09-29).

**A correction to the reproduction first used.** The night plan cited `s0-ba3` (static 0 dB,
B→A −3 dB) — 8 short frames sent, 0 received, 0/4 complete — as this defect. It is not: that
scenario runs with `robust_control=False`, so the CONNECT_ACK leg sits under rung 8's 0 dB floor,
the initiator exhausts its CONNECT retries and gives up at 31.6 s, and the short frames go into a
void. The valid reproduction is the same path **with robust control on** (`s0-ba3r`), where the
session connects and then stalls: 0/8 complete, 32 short frames sent, 0 heard.

## Prior art (`inferred` — incumbent designs as understood, not re-read this session)

- **ARDOP:** every frame starts with the same robust frame-type header, so the receiver
  classifies a control frame in any state; nothing about its own history decides what it can hear.
- **VARA:** the ACK is a distinct FSK waveform, detected wherever the receiver listens.

Neither gates the control format it listens for on local state. **Baseline copied:** listen for
the control format always. **Improvement:** try it LAST, only when every coded pass failed, so a
window that decoded pays nothing — the ordering the earlier "arm early, try first" attempt lacked
(branch `ws-h/rx-short-ctl`, rejected: fade→0 −20%).

## Solution (two switches on `AdaptiveLink`, both default False)

1. `short_control_last` — in `receive`, after every coded pass failed and before detected-ACK
   detection, an unarmed listener tries `_receive_short_control`.
2. `short_control_last_no_mirror` — a frame so rescued does not update `_peer_tx_rung`. Its
   `rate_idx` is the short geometry's rung 19, not the peer's fallback rung; without this the
   mirror ratchets both ends onto rung 19 (the S2 rung-18 ratchet's mechanism, one level up).
   The listen-window pricing still sees it through the session's `_peer_rate_idx`.

No wire change. The armed path (A7 (a), gated) is untouched.

## Falsifiers (written before the A/B) and results — protosim, `sim`

Kill: any matrix arm < 0.95× or any invariant violation; the reproduction not moving.

| arm | base | (1) only | (1)+(2) |
|---|---|---|---|
| `s0-ba3r` complete (16 seeds) | 1/16 | 16/16 at 3.15× | 16/16 at 4.01× |
| `fade+6-to-0` (16 seeds) | 193 bps | **0.74× (4W/11L)** | **1.20× (14W/0L)**, 162 → 126 s |
| `s+1-ba4r` / `s0-ba2r` (8) | 0/8, 3/8 | 8/8, 8/8 | 8/8, 8/8 |
| default matrix + deep fades (8) | — | — | 1.00× everywhere except fade→0 (1.24×) |

0 integrity / liveness / exception violations in every arm; 103/103 completed sessions
bit-exact. Candidate (1) alone is **killed** by fade→0; (1)+(2) passes every falsifier.

**Candidates not built.** (ii) "arm after one silent window" keeps try-first ordering and is the
rejected `ws-h/rx-short-ctl` shape with a different trigger. (iii) "the sender waits for the peer
to arm" needs a handshake the peer cannot answer during the fade. Both are dominated by (1)+(2).

## Cost and open items

- One extra CRC-16 trial on windows where nothing decoded. Below the floor the robust receiver
  returns wrong bits, so every CRC trial is a false-accept chance — unmeasured, the same open item
  A7 step 1 flagged for all robust rungs. Lean frames only, so a false decode cannot fire the
  CONNECT latch.
- Receive CPU: one more robust decode per empty window. On a slow machine that is the late-reply
  problem's currency (`prd_reply_window_2026-09-29.md`); not measured here.
- `sim` only. The bench case is the 0 dB robust-rung re-fly, now with this and the mirror fix.

## Found on the way: the S2 mutual-mirror lock (`mirror_release_on_rx_snr`)

The (1)-alone ratchet is one instance of a wider one. Each end mirrors the other's robust rung and
the mirror's only exit is the peer leaving the robust family, which the peer's own mirror prevents:
after the −13/−18 dB fades lift to +6 dB at 612 s, both ends stayed on rungs 18/19 for 400–650 s
(the C1 row's "every −18 delivery lands after the lift, 862–1167 s" is this lock, not recovery
physics). Release: drop the mirror when OUR measurement of the peer's last decoded frame selects a
coherent rung. It uses the mirror's own premise, reciprocity, and our fresh measurement rather than
the peer's report of us, which is stale by construction during a fade (that staleness is why the
mirror exists).

Falsifier: any arm < 0.95×, or a fade session that no longer completes. It did not fire (8 seeds
vs the mirror fix): −18 1.27× (958 → 713 s median), −18 + robust control 1.31×, −13 + robust
control 1.46× (1133 → 769 s), −13 1.11× (7/8 → 8/8); 27 wins, 0 losses on the deep arms; every
other arm identical; 0 violations, all bit-exact.

## All three together (8 seeds, vs the mirror fix alone)

64 wins, 1 loss (h6-static0 1W/1L, 1.00×); 0 violations, 0 non-bit-exact. Asymmetric 0 dB arms
3/24 → 24/24 complete; fade→0 1.17× (162 → 118 s); deep fades 1.11–1.46×; the default matrix
otherwise identical. Open: the rescued asymmetric sessions deliver 600 B in ~407 s (~12 bps),
where the weak −3 dB direction should carry rung 20/21 (198/99 bps). They are slow, but they
complete.

## Why the rescued asymmetric sessions are slow — a fourth defect, measured, not recommended yet

Traced (`s0-ba3r` seed 1): data is 3 frames; the ~350 s is CONNECT. The responder accepts the
first coherent CONNECT, so it is IN SESSION when its CONNECT_ACK dies on the −3 dB leg; the
initiator falls back to a robust re-CONNECT on rung 18 (~111 s per key-down), and the responder
never decodes it — an in-session receiver runs neither the idle scan nor the control scan, so the
robust-establishment latch the re-CONNECT exists to fire cannot. It hears the peer only after its
own S2 fallback, ~330 s later. `robust_connect_while_unconfirmed` (off) adds a tail pass for a
responder that has heard only CONNECTs since answering one (`TurnSession.connect_unconfirmed`).

Falsifier (same kill): alone vs off, asymmetric arms **4/40 → 24/40 complete**, 1 loss, 0
violations. On top of the three switches it is **mixed and the kill fires**: `s+2-ba6r` 2.14×,
`s+1-ba4r` 1.43× (6W/2L), `s0-ba3r` 1.07× (5W/3L), but `s0-ba2r` **0.92× (1W/5L)**. Not
recommended as is. The deeper lever it exposes is that a robust re-CONNECT is rung 18 (232 bits,
~111 s) whatever the path; a 0/−3 dB asymmetric path needs nothing like rung 18, and even the
fixed sessions take 237–420 s for 600 B. That is the next design question (owner), not a
switch. `s-4-ba4r` (−4/−8 dB) completes 1/8 in every configuration.

**Station caveat, all tail passes.** On the real station the streaming receiver cuts a window at
the coherent onset unless `robust_rx_scan` admits a robust candidate. Both tail passes are
therefore folded into `robust_rx_scan`, the pinned "`receive`'s own gate" contract. When they are
enabled, affected windows are decoded from the whole buffer. Protosim models none of this, so the
bench re-fly is the test.

## Gate

Recommend **GO for all three switches, default on, after the mirror fix merges**, with the bench
re-fly (0 dB robust-rung set) as the confirmation. Never (1) without (2). The release is
independent of (1)/(2) and could be gated alone.

## Enabled by default (owner gate 2026-09-30) — and what it costs

The three switches (`short_control_last`, `short_control_last_no_mirror`,
`mirror_release_on_rx_snr`) now default ON; the robust-CONNECT scan stays off.

- **Bench evidence** (`weak_path_controlled_2026-09-30.md`): robust set, 2/2 directions with the
  switches against 1/2 without (one run each; more runs in flight).
- **Side effect, as predicted above:** on a ladder that carries rung 19, every window is a robust
  scan, so the streaming receiver decodes the whole buffer. The deployed coherent-only ladder has no
  rung 19 and is unaffected.
- **Receive CPU** (`AdaptiveLink.receive` only, full default ladder, process time, threads pinned,
  median of 5, this Mac): noise-only 6 s window 0.054 → 0.083 s (1.54×); decodable 8-frame burst
  0.170 → 0.174 s (1.03×); undecodable burst 0.221 → 0.279 s (1.26×). That is +0.03–0.06 s per empty
  or failed window, ~1% of the window. The streaming whole-buffer span is not in this figure; the
  `burst_len` stop and the acquisition energy gate bound most of it. A Pi figure is R1's.
- **Revised before merge: the last-resort pass is NOT a robust-scan term.** Folding it into
  `robust_rx_scan` made every window on a rung-19 ladder whole-buffer and onset-blind, and moved 18
  measured idle-window and timing guards (full suite, 2026-09-30). The pass now runs on whatever span
  the receiver hands over, which is the whole buffer anyway when nothing coherent decoded (a
  split-baud frame raises no confident coherent onset). The bench robust runs flew the earlier
  variant (`--s2-night` on `148ada5`); the simulator results are unaffected (no streaming receiver).
