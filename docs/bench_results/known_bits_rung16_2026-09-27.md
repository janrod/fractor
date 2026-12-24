# Known-bit decoding on rung 16: the certain tier is worth 0.47 dB at the floor, and it costs 21 bits of the noise filter

**Evidence class:** `passband-sim` for the gain and the window-level false-accept legs (the
station chain: `RungLink` → 4k→48k → `ccir_moderate` + 8 Hz → random offset in a 3× window,
noise referenced to frame power → 48k→4k → own acquisition); `sim` for the code-level
false-accept leg.
**Harness:** `scripts/run_known_bits_rung16.py` (`gain` / `risk` / `risk_deep`), 3 workers,
BLAS pinned · raw: `results/known_bits_rung16_2026-09-27.json` (gitignored; every count is in the tables below and the harness regenerates it).
**Mechanism:** `fec/known_bits.py`, `fec/convolutional.py` (`decode_soft(known=)`, hard prune or
soft a-priori branch metric), `modem/conv_floor_link.py` / `modem/split_baud.py`
(demodulate once, decode many), `arq/phy.py` (`receive_burst(known=)`), `arq/known_frame.py`
(the claims), `arq/link.py` (`AdaptiveLink(known_bits=)`, **default `"off"`**, station flag
`--known-bits {structural,session}`). Wire untouched; the transmitted burst is bit-identical
either way. Register row `known_bit_apriori_decode`, `opt_in`.

## What the tracker said, and what this measures

`known_bits_2026-09-23.md` put a-priori decoding at **0.83 dB on rung 16** with the whole
72-bit header known, and never measured the false-decode risk. That 0.83 was a genie: before
it decodes, the receiver does not know `seq`, `ack_seq`, `type`, the flags or the peer's
SNR/Doppler report. What it *can* claim, and the justification for each bit
(`arq/known_frame.py`):

| tier | bits | what makes it true |
|---|---|---|
| `structural` | 22 | `version` (4): a build constant. Top 9 bits of `length`: `Frame.to_bits(96)` refuses any frame with `length > 1`, so they are zero for every frame that fits. Top 4 bits of `burst_len`: a robust rung carries one frame per key-down (`max_burst_frames == 1`), so the announced count is 0 or 1 — the one claim resting on a sender rule, hence `≤ 1` not `== 1`. **`rate_idx` (5)**: `AdaptiveLink.transmit` replaces the session's stamp on a copy of every frame it keys with the rung actually keyed — the ladder path and the robust-control path alike (`arq/link.py`, M7 review F) — and a frame decodes only on the link whose waveform keyed it, so on the decoding link the field is that link's rung. Pinned against the emitter on both paths in `arq/tests/test_known_bits_link.py`. |
| `session` | 30 | `structural` + `session_id` (8) once a session exists — the session drops any other id downstream anyway, so nothing it would have accepted is lost. `None` in IDLE. |
| `session_norung` | 25 | the placement control: `session` without `rate_idx`. This was the first draft of the certain set, written on the session's stamp before the transmitter's restamp was checked — kept because the difference is the most instructive number here. |
| `genie_header` | 72 | the upper bound, reproducing the 2026-09-23 arm. |

Not claimed, and why: `type`/`seq`/`ack_seq`/flags are predictable in some states and wrong in
others (a repeat, a lost ack); `snr_q`/`doppler_q` are the peer's measurement of a path that
moves 5–7 dB an hour — "never moved once" was between a frame and its retransmission in `sim`.

Every arm is decoded from the **same** LLR vector (`SplitBaudLink.receive_soft` once,
`decode_soft` per claim), so the arms are exactly paired: same frame, fade, acquisition and
demod, only the trellis constraint differs. The frames are real v4 `Frame`s with random
unknown fields and a full payload, our session id, `burst_len = 1`, the keyed rung stamped.

## Falsifiers, written before the sweep

| | falsifier | result |
|---|---|---|
| F0 | rung 16 with the claim OFF reproduces the published `moderate` row (0.0225 / 0.1425 / 0.51 at −11 / −13 / −15, 400 frames) at Fisher p ≥ 0.01, else abort | **holds**: 9/256, 39/256, 115/256 failed, p = 0.338 / 0.735 / 0.149 |
| F1 | the `session` tier is worth ≥ 0.5 dB at rung 16's FER-0.10 crossing, or it is not worth a switch | **at the bar, not over it**: +0.47 dB on rung 16 (+0.53 on 17, +0.31 on 18); the first draft without `rate_idx` was +0.24 and fired it outright |
| F2 | claim ON, CRC-valid rate on noise windows not significantly above the analytic 2 × 2⁻¹⁶ per decode; claim OFF consistent with 2⁻²⁹ | **holds**: 0 of 10 000 windows under every tier (expected 0.3 on, 0.000 off; 99.9 % bound 3) — and at the code level 7 / 5 / 0 CRC-valid per 400 000 decodes (structural / session / off) against 12.2 / 12.2 / 0.0015 expected |
| F3 | claim ON, foreign-session decoys give session hits at no more than the noise rate; claim OFF gives zero | **holds**: 0 session hits of 1000 foreign frames under every tier; off decodes all 1000 and the session drops them, `session` decodes none |
| F4 | rung 19 (k = 972, 24 bits, 2.5 %) moves < 0.2 dB | **holds**: +0.01 dB |

## Gain — paired, 256 trials per cell, `ccir_moderate`

Cells are frames decoded bit-exact out of 256; `(b:c)` is the discordant count against the
claim-off arm (b = off decoded and the arm did not, c = the reverse). `b` is **0 in every cell
of every rung and every arm** — a consistent claim never turned a decode wrong, the
monotonicity `fec/tests/test_known_bits.py` asserts, now seen through the whole chain at
6144 trials.

**Rung 16** (k = 96, 14.6 s, the workhorse — 58 real-HF decodes):

| SNR@4k | off | structural (22) | session_norung (25) | **session (30)** | genie header (72) |
|---|---|---|---|---|---|
| −9 | 256 | 256 | 256 | 256 | 256 |
| −10 | 255 | 255 | 255 | 255 | 256 (0:1) |
| −11 | 247 | 249 (0:2) | 250 (0:3) | 251 (0:4) | 252 (0:5) |
| −12 | 244 | 248 (0:4) | 248 (0:4) | 250 (0:6) | 254 (0:10) |
| −13 | 217 | 231 (0:14) | 226 (0:9) | 232 (0:15) | 247 (0:30) |
| −14 | 189 | 208 (0:19) | 206 (0:17) | 213 (0:24) | 229 (0:40) |
| −15 | 141 | 156 (0:15) | 156 (0:15) | 165 (0:24) | 201 (0:60) |
| FER 0.10 at | −12.64 | −13.04 | −12.88 | −13.11 | −13.95 |
| **gain** | — | **+0.39** | +0.24 | **+0.47** | +1.31 |
| pooled | — | 0:54, p = 1e-16 | 0:48, p = 7e-15 | 0:73, p = 2e-22 | 0:146, p = 2e-44 |

**Rung 17** (k = 96, R3, 27.1 s):

| SNR@4k | off | structural (22) | session_norung (25) | **session (30)** | genie header (72) |
|---|---|---|---|---|---|
| −17 | 241 | 249 (0:8) | 246 (0:5) | 250 (0:9) | 253 (0:12) |
| −18 | 197 | 221 (0:24) | 216 (0:19) | 227 (0:30) | 246 (0:49) |
| −19 | 125 | 156 (0:31) | 153 (0:28) | 170 (0:45) | 209 (0:84) |
| −20 | 52 | 82 (0:30) | 80 (0:28) | 99 (0:47) | 152 (0:100) |
| FER 0.10 at | −17.39 | −17.81 | −17.68 | −17.92 | −18.61 |
| **gain** | — | **+0.42** | +0.29 | **+0.53** | +1.22 |
| pooled | — | 0:94, p = 1e-28 | 0:81, p = 8e-25 | 0:132, p = 4e-40 | 0:246, p = 2e-74 |

**Rung 18** (k = 96, b25 R3, 45.8 s):

| SNR@4k | off | structural (22) | session_norung (25) | **session (30)** | genie header (72) |
|---|---|---|---|---|---|
| −20 | 241 | 246 (0:5) | 247 (0:6) | 248 (0:7) | 249 (0:8) |
| −21 | 215 | 222 (0:7) | 220 (0:5) | 224 (0:9) | 232 (0:17) |
| −22 | 116 | 146 (0:30) | 143 (0:27) | 154 (0:38) | 171 (0:55) |
| −23 | 46 | 73 (0:27) | 70 (0:24) | 86 (0:40) | 122 (0:76) |
| FER 0.10 at | −20.53 | −20.77 | −20.75 | −20.84 | −21.05 |
| **gain** | — | **+0.24** | +0.22 | **+0.31** | +0.52 |
| pooled | — | 0:69, p = 3e-21 | 0:62, p = 4e-19 | 0:94, p = 1e-28 | 0:156, p = 2e-47 |

**Rung 19, the control** (k = 972, 25.6 s): −11.37 dB crossing in every arm, gain +0.01 at
most, pooled 0:3 (p = 0.25). The placement finding reproduces — 24 bits of a 972-bit block buy
nothing, exactly as 72 of 972 bought 0.02 dB on 2026-09-23.

## What the gain table says

1. **The certain tier is real: 0.47 / 0.53 / 0.31 dB at the floor on rungs 16 / 17 / 18,
   and `structural` alone carries 0.39 / 0.42 / 0.24 of it.** Never the wrong way in 6144
   paired trials, p ≤ 1e-28 pooled on each rung, and worth little above the floor (rung 16 at
   −11: 4 of 256 frames). It is not the 0.83 dB the tracker carried, because that number
   assumed 72 known bits and the receiver has 30. The session id's 8 bits add 0.07–0.11 dB on
   top of `structural` — the bits that cost the session-id filter buy the least.
2. **Placement decided the number, and it decided it inside this measurement.** The five
   `rate_idx` bits are worth as much as the other 25 together (+0.23 of the +0.47 dB on
   rung 16) because they sit at block bits 23–27, in the 40-bit gap (4–43) the other
   certain fields leave; a Viterbi gain comes from pruning where the code has *not* already
   resolved the path. The first draft of the certain set excluded `rate_idx` on the session's
   stamp and measured 0.24 dB — the transmitter's restamp (`arq/link.py:1319`, `:1342`)
   was what admitted it, and it is now pinned by a test on both transmit paths.
3. **The gain grows below the floor.** At rung 17's −20 dB the session tier delivers 99
   frames against 52 (+90 %); at rung 16's −15 dB, 165 against 141. At the FER-0.10
   crossing the ladder selects on, it is half a dB. This is the shape the short-payload frame
   showed (`prd_short_payload_frame.md`): fewer unknown bits at the same Eb/N0 pays most
   where the decode is already failing.
4. **The genie is larger than 2026-09-23's 0.83 dB** (1.31 here). Different harness — this
   one runs the full chain at 256 seeds, that one the bare link at 128 — and the same order;
   not a discrepancy worth chasing, since the genie is not claimable.

## Analytic CRC margin — what forcing CRC-covered bits does

A noise-derived decode reaching session state is rejected by, in order: the version nibble
(4 bits), the `length` field fitting the block (2 of 1024 values on a 96-bit block: 9 bits),
CRC-16 (16 bits), and the session-id filter in `TurnSession.on_burst` (8 bits). Every one of
the 8 `FrameType` codepoints is valid, so `type` rejects nothing; `burst_len` and `rate_idx`
are checked by neither layer. A claim pre-satisfies exactly the filters its forced bits feed
(`arq.known_frame.crc_margin_bits`):

| arm | claimed bits | parser rejection | session filter | total | P(session hit) per decode |
|---|---|---|---|---|---|
| off | 0 | 4 + 9 + 16 = 29 bits | 8 | **37 bits** | 2⁻³⁷ ≈ 7e-12 |
| structural | 22 | 16 (CRC only) | 8 | **24 bits** | 2⁻²⁴ ≈ 6e-8 |
| session | 30 | 16 (CRC only) | 0 | **16 bits** | 2⁻¹⁶ ≈ 1.5e-5 |

(Two CRC positions on a 96-bit block — `length` 0 or 1 — so the per-window rate is twice
the per-decode figure.) The `session` tier removes **21 bits** of the 37-bit rejection; the
five `rate_idx` bits that doubled the gain cost none of it.

What that means operationally: a rung-16 station listening with `--known-bits session` sees
a **CRC-valid frame carrying its own session id from pure noise about once per 33 000
robust windows** (≈ 130 hours of continuous 14.6 s windows), with a random `type` — one in
eight a DISCONNECT that tears the session down, one in eight a DATA frame whose random
`seq` matches the expected one 1/256 of the time. Today that event is 2¹¹ times rarer. The
`structural` tier keeps the session-id filter (2⁻²⁴, once per ~8.4 M windows) and pays 13 bits
for 0.39 of the 0.47 dB on rung 16 (0.42 of 0.53 on 17, 0.24 of 0.31 on 18).

## False accepts — measured

**Window level** (`passband-sim`): the rung-16 receiver — own acquisition, then one
`receive_soft` decoded under all three tiers — on 10 000 pure-noise windows (frame + 2 s at
4 kHz) and 1000 windows each of four decoy classes at −14 / −11 / −8 / −4 / 0 / +10 dB@4k
(AWGN, cycled). `crc` = CRC-valid frames returned, `hit` = of those, carrying our session id.

| class | windows | off crc / hit | structural crc / hit | session crc / hit |
|---|---|---|---|---|
| rung-16 frames, OUR id, +10 dB (positive control) | 100 | 100 / 100 | 100 / 100 | 100 / 100 |
| pure noise | 10 000 | 0 / 0 | 0 / 0 | 0 / 0 |
| rung-16 frames, FOREIGN id | 1000 | 1000 / 0 | 1000 / 0 | 0 / 0 |
| rung-17 DATA frames | 1000 | 0 / 0 | 0 / 0 | 0 / 0 |
| rung-18 DATA frames | 1000 | 0 / 0 | 0 / 0 | 0 / 0 |
| rung-19 DATA frames | 1000 | 0 / 0 | 0 / 0 | 0 / 0 |

Three things it says. The harness decodes a known-good input (the control). A frame from
another rung's waveform never decodes on this link, claim or no claim, so cross-rung
confusion is not the risk. And the foreign-session row shows the `session` tier's one
behavioural change on real signals: a frame the receiver would have decoded and *dropped* at
the session filter is instead not decoded at all — the true path is pruned and the
best-wrong path fails CRC, every one of 1000 times. Same outcome for the session, reached
one layer earlier. On noise, 10 000 windows cannot resolve a 2⁻¹⁶ event (expected 0.3):
this leg bounds the claim-on rate at about 3e-4 per window and says nothing about 2⁻¹⁶ against
2⁻²⁹; the code-level leg below is what resolves that.

**Code level** (`sim`): 400 000 Gaussian-LLR decodes of the 96-bit `k9_r13` block per
tier — the order of trials a 2⁻¹⁶ event needs — each output through `Frame.from_bits`.

| tier | CRC-valid | expected (2 × 2⁻ᵖᵃʳˢᵉʳ) | 99.9 % bound | session hits | expected |
|---|---|---|---|---|---|
| off | **0** | 0.0015 | 1 | 0 | 6e-6 |
| structural | **7** | 12.2 | 24 | **0** | 0.048 |
| session | **5** | 12.2 | 24 | **5** | 12.2 |

The arithmetic is realised at the decoder: with the claim off, 400 000 noise decodes produced
no valid frame; with it on, seven and five did — and under `session` every one of those
carried our id, so five of them would have reached `TurnSession.on_burst` as frames of this
connection. Both claim-on counts sit *below* the 12.2 expected (Poisson P(≤ 5) ≈ 0.02,
P(≤ 7) ≈ 0.09), so the 2⁻¹⁶-per-decode figure is an upper bound on what the Viterbi output
does on noise rather than an exact rate; F2 asks only that nothing exceeds it, and nothing
does. The `structural` tier's session-hit rate could not be resolved here (0 of 7 valid
frames carried our id, 1/256 expected) and stands on the arithmetic.

## Gate recommendation

**Keep the switch, default off; if anything flies, it is `--known-bits structural`, and it
needs an on-air A/B before any default moves.**

* The certain tier is worth **0.47 dB at rung 16's floor** (0.53 / 0.31 on 17 / 18) — at the
  0.5 dB bar, not over it — and `structural` alone carries **0.39 / 0.42 / 0.24** of it while
  keeping the session-id filter. The session id's last 8 bits buy 0.07–0.11 dB and cost
  2⁸ in noise frames reaching session state; that is the wrong trade at this size.
* `structural` costs 13 bits of the parser's noise rejection (2⁻²⁹ → 2⁻¹⁶ per decode on
  CRC-valid frames) and none of the session filter, so a noise frame reaches session state at
  2⁻²⁴ per decode — once per ~8 M robust windows — against 2⁻³⁷ today. Not resolved by
  measurement at 10 000 windows (0 events under every tier); it stands on the arithmetic in
  §Analytic CRC margin and the code-level leg.
* Half a dB at the floor is under the 0.5–0.7 dB of in-burst estimator error the ladder
  already tolerates in the crawl band, so the controller could not select on it. What it
  changes is frames delivered *below* the floor (+58 % at rung 17's −20 dB), which is a
  session question protosim cannot ask — `StatRung` refuses a claim rather than modelling one.
* Nothing here is real-path evidence: `passband-sim` on `ccir_moderate` only. Every rung-16
  decode in the 63-session corpus was made with the claim off; an on-air A/B (decode the same
  captures with `--known-bits structural` — receiver-only, so the existing recordings serve)
  is the cheapest next step and needs no radio.

Open, and design-gated rather than switchable: the placement finding says the next 0.5 dB is
in *where* the known bits sit, not how many — a permutation before the encoder is a wire
change (`known_bits_2026-09-23.md` §3), still not taken.

## What this does NOT establish

* `ccir_moderate` only, one code (`k9_r13`), the shipped block sizes.
* No real-path evidence: the switch has never seen a KiwiSDR capture; the gain here is
  `passband-sim` and the false-accept rate is a decoder property measured on Gaussian noise
  and AWGN decoys, not on band noise with carriers in it.
* The soft (finite-confidence) prior is built and tested but not measured against the hard
  one — every arm here is a hard claim, which is correct for bits known with certainty.
* Whether half a dB at the floor moves a *session* (delivery, key-downs, the fade rescue) is
  a protosim question this PHY-level measurement does not answer.
