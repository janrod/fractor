# False accepts — how often a wrong Fractor frame is taken as right

> **Updated 2026-09-28.** The owner gate of that day (item 3) took three of the design options
> below: an end-to-end message CRC-32, the coherent `converged` gate, and no `known_bits` claim
> while IDLE. The per-day table carries a new right-hand column with the post-gate expectation,
> and "Design options" marks what was taken. Measurements: `integrity_2026-09-28.md`.

**Evidence class:** `sim` (noise leg, AWGN, session leg) and `passband-sim` (`ccir_moderate` + 8 Hz
CFO through the 48 kHz card rate). No real-path evidence. The falsifiers below were committed
(`5f51c5b`) before the sweep ran; results follow them.

**Answer.** A default station listening idle accepts a wrong frame about **once per 400 days**,
and answers one with a spurious CONNECT_ACK about **once per 9 years** (`sim`, rung 8). Two
opt-in paths are much worse. With `--robust-establish --known-bits structural`, a false CONNECT
arrived about **once per 12 days**, and each one keyed a ~95 s rung-18 CONNECT_ACK. A defect
fix in this change cuts that to about **once per 54 days**. In session the risk that matters is
different: a below-floor decode whose header survived and whose payload did not passes CRC-16 at
the plain 2⁻¹⁶. It is delivered to the user as corrupt bytes, because nothing above the frame
checks the message.

## Falsifiers (written first)

Analytic model, per decode attempt that returns bits: a uniformly random `k`-bit block passes
`Frame.from_bits` with probability `P_parse = (1/16) · (n_L/1024) · 2⁻¹⁶`, where `1/16` is the
version nibble, `n_L = k//8 − 10` is the number of `length` values that fit the block (2 on a
96-bit block, 19 on 232, 111 on 972), and every one of the 8 `type` codepoints is valid.

- **F1 (structure is not biased).** On noise-only windows, the rate at which decoder outputs
  pass the version + length gates is within 3× of `(1/16)·(n_L/1024)` with the claim off. If it
  exceeds 3×, the decoder's null output is biased toward our header and the parser's 13–15 bits
  of rejection are not real.
- **F2 (the CRC residual is uniform).** Over every noise output, the CRC-16 syndrome
  (`crc16(body) XOR crc_rx`, body = the 9-byte header) has its top byte zero at a rate within 3×
  of 1/256, and no single syndrome value recurs beyond its Poisson 99.9 % bound. If either fails,
  the decoder output is not uniform over wrong codewords and 2⁻¹⁶ does not apply.
- **F3 (wrong payloads are caught).** At and below each rung's floor, on `ccir_moderate` and
  AWGN, zero outputs are CRC-valid and wrong; and the syndrome of wrong outputs meets F2's
  uniformity test. If a CRC-valid wrong frame appears at the measured trial count, CRC-16 is not
  the 2⁻¹⁶ guard it is assumed to be.
- **F4 (the known-bit claim moves exactly the bits it claims).** With `known_bits` on, the
  version/length gate pass rate goes to ~1 on noise and the syndrome stays uniform (F2). If the
  syndrome is non-uniform under the claim, the prior is steering the decoder toward CRC-valid
  output, which is worse than the 13-bit loss already on record.
- **F5 (the session layer filters what the frame layer lets through).** A CRC-valid frame drawn
  uniformly over headers is dropped by `TurnSession.ingest` in-session with probability 255/256
  (session id), and in IDLE is admitted iff it is a CONNECT (1/8). A different ratio means the
  session filter is not what `arq/turn.py` documents.

## What the deployable checks before bytes go up

Traced in the code, in order:

1. **PHY.** The robust split-baud receiver returns `k` bits on every window and checks nothing
   itself. The coherent receiver computes the LDPC syndrome, and `RungLink._receive_coherent`
   copies it into `RungRx.converged`. Nothing reads that field. So the LDPC syndrome guards
   nothing, and non-converged hard decisions reach the parser.
2. **`Frame.from_bits`.** The version nibble must be 4; a foreign nibble gives `None` or a
   `VersionMismatch`, and `_to_frame` drops both. The buffer must be long enough, and `length`
   must fit the block. CRC-16/CCITT-FALSE covers header and payload. All 8 `type` codepoints are
   valid, so `type` rejects nothing. Nothing checks `rate_idx`, `burst_len` or the flags.
3. **Link.** `_receive_short_control` rejects CONNECT/CONNECT_ACK. As of this change,
   `_receive_control_robust` also rejects a frame whose class does not match its candidate's
   block (defect 1).
4. **Session (`TurnSession.ingest`).** The session id must equal ours; in IDLE, any CONNECT is
   admitted whatever its id. A DATA frame enters the stream only when `seq == expected`, and is
   otherwise held out of order or dropped. Nothing checks the reassembled message end to end.

## Noise leg — the idle null (3000 windows per geometry, AWGN, `sim`)

Robust geometries were decoded under all three `known_bits` tiers from one demodulation; the
table shows the tier that is off. Rung 8 ran on the station's exact idle window: 5.25 s
responder ceiling, 3 slots, T/2 — 9000 slots, 3914 outputs. `struct` means version 4 and a
length that fits. Expected values assume uniform output bits.

| geometry | k | outputs | ver4 (exp) | fits (exp) | struct (exp) | syndrome top byte 0 (exp) | max recurrence of one syndrome (99.9 % bound) | CRC-valid |
|---|---|---|---|---|---|---|---|---|
| rung 8, idle window | 972 | 3914 | 274 (245) | 404 (424) | 29 (26.5) | 11 (15.3) | 3 (4) | 0 |
| rung 16 | 96 | 3000 | 181 (188) | **114 (5.9)** | 2 (0.37) | 14 (11.7) | 6 (4) | 0 |
| rung 17 | 96 | 3000 | 189 (188) | 50 (5.9) | 1 (0.37) | 13 (11.7) | 3 (4) | 0 |
| rung 18 | 96 | 3000 | 153 (188) | 80 (5.9) | 5 (0.37) | 11 (11.7) | 3 (4) | 0 |
| short control (19, 96, L48) | 96 | 3000 | 187 (188) | 110 (5.9) | 6 (0.37) | 10 (11.7) | 3 (4) | 0 |
| CONNECT candidate (18, 232) | 232 | 3000 | 167 (188) | 111 (55.7) | 4 (3.5) | 11 (11.7) | 5 (4) | 0 |
| rung 19 | 972 | 3000 | 168 (188) | 415 (325) | 16 (20.3) | 13 (11.7) | 9 (4) | 0 |
| rung 20 | 972 | 3000 | 158 (188) | 449 (325) | 22 (20.3) | 14 (11.7) | 6 (4) | 0 |
| rung 21 | 972 | 3000 | 169 (188) | 424 (325) | 24 (20.3) | 9 (11.7) | 11 (4) | 0 |

With a `known_bits` claim on, `struct` is 3000/3000 on every 96-bit geometry and about 88 % on
the 972- and 232-bit blocks. The difference is that forcing the top bits of `length` to zero
guarantees a fit only on the 96-bit block. The syndrome top-byte rate stays at 6–17 against
11.7, and no tier produced a CRC-valid output. None of rung 8's 3914 noise outputs had a
converged LDPC syndrome.

**F1 fires on the 96-bit blocks.** Pooled over rungs 16/17/18 and short control:

- `length` fits 354/12 000 times, 15× the 23 expected.
- The structure gate passes 14/12 000 times (1.2e-3; 95 % upper bound 2.0e-3). The analytic
  value is 1.2e-4, so that is 9.6× too often.

The robust decoder's null output is sparse, not uniform. On rung 21 the most frequent 11-byte
prefix was all zeros, and `length` = 0 was the commonest value on both rungs inspected. So the
parser rejects about 9.7 bits of the crawl-block null, not the 13 on record
(`known_bits_rung16_2026-09-27.md`, §Analytic CRC margin). The coherent block, the 232-bit
block and the 972-bit mid rungs are within 1.3× of uniform, so F1 holds on them.

**F2: the CRC half holds; the recurrence half fires.** The syndrome top-byte rate is uniform on
every geometry. Single syndrome values do recur past the Poisson bound on the robust rungs — up
to 11 against 4 on rung 21. These repeats are the same sparse point masses, not a drift toward
valid frames. The commonest of those point masses is not CRC-valid, checked exhaustively: the
forced header with every other field zero, at `length` 0 or 1, fails the CRC for all 6 rungs ×
256 session ids. So using 2⁻¹⁶ for outputs that pass the structure gate is supported. It is a
check on the likeliest outputs, not a proof for all of them.

## Signal leg — wrong payloads at and below the floor (`sim` / `passband-sim`)

The transmitted frames were real v4 frames: DATA with a full payload on the data rungs, ACK on
short control, CONNECT on the 232-bit candidate. Each geometry ran 75 frames per point, at its
floor and 6 dB below, on both AWGN and `ccir_moderate`. The positive control — 24 frames at
+10 dB AWGN — decoded 24/24 on every geometry.

| tier | wrong outputs (pooled) | CRC-valid and wrong | syndrome top byte 0 among wrong (exp) |
|---|---|---|---|
| off | 1337 | **0** | 0 (1.1) |
| structural | 1145 | **0** | 2 (4.1) |
| session | 1138 | **0** | 7 (4.1) |

**F3 holds at the trial count affordable.** None of 3620 wrong outputs passed CRC. The 95 %
upper bound per wrong output is 1.0e-3, which cannot resolve 2⁻¹⁶. The syndromes of the wrong
outputs are consistent with uniform.

- **The header usually survives at the floor and usually does not below it.** On rung 19,
  `ccir_moderate`, the structure gate passed 74/75 at −11 dB and 6/75 at −17 dB.
- **Wrong outputs are heavy.** The median error weight runs 5–480 bits across points, and
  weight ≤ 3 is rare (0–7 per point); CRC-16/CCITT catches every such pattern anyway.
- **On rung 8, convergence separates right from wrong.** All 157 correct decodes were
  LDPC-converged, and none of the 161 wrong ones was.

**F4 holds.** The claim moves exactly the bits it claims: the structure gate goes to 1 and the
syndrome stays uniform. The claim also cuts the wrong-output count (rung 16, −17 dB AWGN: 56 →
38–42), because it decodes more frames.

## Session leg — what a CRC-valid false frame does (`sim`, real `TurnSession`, 20 000 per cell)

The k = 972 and k = 96 runs agree; the figures below are k = 972.

| false frame | IDLE responder | responder mid-transfer | initiator awaiting ACK |
|---|---|---|---|
| noise, claim off | 12.97 % admitted; **2535 CONNECT → a keyed CONNECT_ACK**; 59 non-CONNECT with a matching id | 0.43 % (1/256); 11 DISCONNECT teardowns; 8 CONNECT receive-state resets | 0.39 %; 10 teardowns; 3 retire unsent chunks |
| `structural` claim | 13.3 %, same shape | 0.38 % | 0.37 % |
| `session` claim | 12.3 % (CONNECT only; the forced id never matches the IDLE placeholder) | **100 %**: 1/8 teardown, 1/8 **receive-buffer reset** (same-id reconnect), 56 % key a reply | **100 %**: 1/8 teardown; **2.6 % retire chunks the peer never received** |
| wrong payload, true header | — | **100 % corrupt bytes accepted into the stream** | — |

**F5 holds.** In session the id filter admits 1/256; measured 0.38–0.43 %. In IDLE it admits the
1/8 that are CONNECTs; measured 12.7 %. It also admits a residue the code says it should not —
see defect 2.

## Expected false accepts per day

Station cadence: the idle responder's ceiling is `TurnSession.start().listen_s` = **5.25 s**,
so 16 457 windows a day. Rung 8 yields **1.30 outputs per window** (3914/3000 measured). The
per-output rate is the measured structure rate × 2⁻¹⁶.

| configuration | CRC-valid per window | per day | admitted in IDLE per day | what it does | after the 2026-09-28 gate |
|---|---|---|---|---|---|
| default: coherent idle, robust off, known-bits off | 1.30 × 7.4e-3 × 2⁻¹⁶ = 1.5e-7 | 2.4e-3 (1 per ~410 d) | 3.1e-4 (1 per ~9 yr) | keys a CONNECT_ACK at rung 8 | × P(converged \| wrong) ≤ 7.7e-4 (0 of 3914 noise outputs, 95 % bound): ≤ 1.8e-6 per day, ≤ 2.4e-7 admitted |
| + `--robust-establish` (3 robust candidates) | + 3.3e-3 × 2⁻¹⁶ = 5.1e-8 | + 8.4e-4 | + 1.1e-4 | before the fix, a ~95 s rung-18 CONNECT_ACK | unchanged: the robust rungs have no syndrome. The configuration now totals ≈ 8.4e-4 per day and 1.1e-4 admitted (1 per ~25 yr) |
| + `--robust-establish --known-bits structural`, before the fix | 2.59 × 2⁻¹⁶ = 4.0e-5 | **0.65** | **0.081 (1 per ~12 d)** | ~95 s rung-18 CONNECT_ACK; robust mode latched | no claim in IDLE: the row above, **1.1e-4 admitted (1 per ~25 yr)** |
| same, after the fix | same | 0.65 | **0.019 (1 per ~54 d)** | CONNECT possible only from the 232-bit candidate | as the row above |
| in session, `--known-bits session`, silent windows at rung 16 (14.6 s) | 2⁻¹⁶ = 1.5e-5 | 0.09 | all reach the session | 1/8 teardown, 1/8 transfer reset | unchanged (in session; no syndrome on rung 16). A false DATA frame among them can no longer deliver bytes: the message CRC-32 refuses it |
| in session, below-floor traffic, any tier (FER 0.5 on rung 19) | ≈ 2⁻¹⁶ per wrong frame with an intact header | ≈ 0.026 (1 per ~39 d) | all | **silently corrupt user bytes** | corrupt delivery ≈ 0.026 × 2⁻³² ≈ 6e-12 per day. Instead ≈ 0.026 per day **refused messages**: nothing delivered, the sender told and resending in a new session. On a coherent rung the frame is also × ≤ 6e-4 for the `converged` gate |

The analytic 2⁻¹⁶ per attempt applies only where the parser's gates are already satisfied: under
a `known_bits` claim, or on a real frame whose header survived. Everywhere else the version and
length gates add a measured 5–9.7 bits on top. On the crawl block that is less than the
analytic 13–15.

## Defects

1. **Fixed** in `arq/link.py`; test `arq/tests/test_robust_control_block_class.py`.
   `_receive_control_robust` accepted a CONNECT decoded on a 96-bit lean candidate, and a lean
   frame decoded on the 232-bit CONNECT candidate. No conforming sender produces either
   pairing: `_robust_control_target` is unconditional. The candidate docstring already claims a
   wrong-block decode is "simply a miss", and `_receive_short_control` already applies the rule.
   A mismatched frame is now a miss, and the remaining candidates are still tried. The mismatch
   tests fail without the fix. The touched tests and `scripts/tests/test_reachability.py` pass.
2. **Found, not fixed** — `arq/turn.py` belongs to another session. `TurnSession.ingest`'s
   comment says a foreign DATA/DISCONNECT/KEEPALIVE in IDLE "must NOT be absorbed or answered".
   But the filter `f.session_id == self.session_id or (IDLE and CONNECT)` still admits any frame
   whose id equals the IDLE responder's own placeholder, which the station draws at random.
   That is 7/8 × 1/256 of false frames (measured 59/20 000). A DISCONNECT then puts an IDLE
   station in LINGER and makes it key an ACK. The one-line fix — admit only CONNECT while
   `state is IDLE` — needs the owner of `turn.py`.

## Design options (not code — each is an owner gate)

*2026-09-28: the first, second and fourth options below were taken by the owner and are built
(`integrity_2026-09-28.md`). Per-frame CRC-32 and the CONNECT-routing restriction were not.*

- **Gate coherent frames on the LDPC syndrome** (`RungRx.converged`).
  - Measured cost here: none. All 157 correct rung-8 decodes converged; none of 161 wrong
    outputs or 3914 noise outputs did.
  - Gain: puts the LDPC parity checks in front of CRC-16, with no wire change.
  - Cost: it changes coherent receive behaviour, and Chase's combined output would need the
    same rule.
- **An end-to-end message check**, such as CRC-32 over the reassembled stream (~4 B per
  message). This is the only option that closes the silent-corruption row above. It is a wire
  change inside the payload stream.
- **CRC-32 per frame.** It does not fit the 96-bit crawl block (72 + 32 = 104). So it forces a
  block-size change on rungs 16/17/18 and short control — dear exactly where the risk is
  highest.
- **Keep `known_bits` off in IDLE**, or claim only `rate_idx` there. This restores the version
  and length gates on the idle null, where the claim buys nothing because no session exists
  yet. Receiver-only.
- **Admit an IDLE CONNECT only on a routing a CONNECT actually uses**: the 232-bit robust block
  or the coherent anchor. Receiver-only; defect 1 already does part of it.

## What this does not establish

- **No real path.** The null is Gaussian noise. Carriers and impulsive noise may bias decoder
  output differently; the robust decoder's sparse bias shows that such bias exists.
- **Rates are inferred, not counted.** Every false-accept rate is measured factors × 2⁻¹⁶. With
  3000–3914 outputs per geometry, none was observed, and none could be expected.
- **The session leg draws headers uniformly**, while the PHY null is sparse. That shifts which
  frame types appear. It does not change the CONNECT-in-IDLE exposure much, because `type`
  shares its byte with the version nibble, and that nibble measures uniform.
- **Cadence assumes one role.** The per-day figures assume a responder cycling 5.25 s idle
  windows continuously. They scale linearly with any other window length.

Harnesses: `scripts/run_false_accept.py` (PHY legs; `results/false_accept_2026-09-27.json`) and
`scripts/run_false_accept_session.py` (session leg).
