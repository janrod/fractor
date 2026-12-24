# PRD — the closing ID listens before it keys (found by 4b's falsifier 4)

**Status: Approved 2026-11-29 (owner: GO, folded into 4b; the bound: defer while busy at most 60 s, `DECISIONS.md`).**
Falsifiers registered in §5 before the build.

## 1. The failure

Connection setup's falsifier 4 (`docs/bench_results/connect_4b_2026-11-28.md`, `stack-sim`, the serve scenario dialled
at the previous initiator's exit): on 9 of 9 later sessions the caller listened 1.1 s, read the channel clear, and keyed
its CONNECT; ~1.9 s later the `--serve` responder, closing the previous session after its linger, keyed its closing CW
ID (~6 s) over it. The responder was deaf for the overlap, the caller's call was lost, and sessions took 2.16× the clean
scenario's. The closing ID keys without listening: A8's scope is the opening CONNECT and its retries
(`station_v0_03.run_session`, "Not LBT-gated").

## 2. Research

- **ARDOP** sends a 4FSK ID frame at a session's end and every ~9 minutes (`prior_art_station_ops_2026-11-25.md`, row
  "station ID"); whether it checks busy first was not read.
- **Mercury** keys no ID; identification is the operator's or the host's.
- **The station** (`radio/station_id.py`): a closing ID at a session's end and a periodic one on a 600 s timer
  (ARDOP's interval, "not a legal figure"); whether a schedule satisfies a jurisdiction is the licensee's determination.

## 3. Solution

**The baseline copied:** the station's own listen-before-talk on the call (A8, 4f), the incumbents' busy check before a
key-down. **The improvement:** none claimed; the ID gets the check every other key-down already has.

1. Before the closing ID, the station's busy detector (the one 4f holds on the station) hears the capture's last
   ~1.5 s, as the call's listen does. Clear: key the ID as today.
2. Busy: defer it, re-listening each poll for at most `CLOSING_ID_DEFER_MAX_S` = 60 s (the owner's bound), then key it.
3. A `--serve` responder that decodes a CONNECT for it while it defers answers it first. The owed ID stays due: it goes
   out at that session's end (its own closing ID) or on the station's 600 s ID timer, whichever comes first, so the
   periodic rule still bounds the time unidentified.

## 4. Cost and open questions (the owner's)

- Whether a closing ID may follow its session by seconds to minutes in each jurisdiction the band plan admits (the
  US rule names "the end of each communication and at least every ten minutes"; JA's is not read here).
- At weak SNR an energy detector does not hear a robust CONNECT (A8's measured reach, about −1 dB@4k on a wideband
  signal), so the collision remains there; that is the incumbents' limit too.
- Prepending the deferred ID to a CONNECT_ACK lengthens the answer by ~6 s, past a caller's priced window.

## 5. Falsifiers (registered 2026-11-29 06:15, before the build)

| id | measurement (evidence class) | fires if |
|---|---|---|
| I1 | the serve scenario dialled at the previous initiator's exit, as 4b's falsifier 4 (`stack-sim`, 9 sessions) | any first CONNECT overlapped by a responder key-down, or the median session > 1.2× the clean serve scenario's |
| I2 | the clean serve scenario and phase C (lockstep `stack-sim`) | any decision differs from the tree without the change where nothing was heard during an ID |
| I3 | every `station_id` record of I1 and I2 | an ID keyed more than 600 s after the station's previous one, or a session ending with its ID still owed and never keyed |
