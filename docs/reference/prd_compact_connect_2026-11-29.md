# PRD — the short robust CONNECT on rung 7's 96-bit block (BACKLOG 4b, the opening's cost)

**Status: Approved 2026-11-29 (owner: "short robust is great"; the short CONNECT_ACK, idle listening for both rung-7
sizes and the strong opening's residual cost taken the same morning, `DECISIONS.md`).** Falsifiers registered below
before the build; the build on `build/4b-connect`.

## 1. The problem

4b's robust call (`docs/bench_results/connect_4b_2026-11-28.md`) fixes the weak opening (first call 10 of 10, first data
15.9 s against 21.0, `stack-sim`) and costs every fresh coherent-SNR opening the robust CONNECT's 6.5 s against the
coherent one's 2.0 s. At 3000 B that fails connection setup's falsifier 2 (phase C 0.741) and 2j's J1 (0.885 against
0.912). The incumbents call on their robust mode too, but their call frame is ~2 s (ARDOP's ConReq 1.76 s); ours is long
because the 232-bit block on rung 7 carries a 16-byte payload to −11.4 dB.

## 2. Research

- **Mercury's CALL** carries the called station's CRC16 and the caller's callsign compressed, no more
  (`prior_art_connection_setup_2026-11-25.md`, B.2). Mercury seeds its frame CRC with the session
  (`arq_modem_crc_seed`), which our compact DATA frame copies (`arq/frame.py`, `session_crc_init`).
- **ARDOP's ConReq** carries both callsigns (compressed to 6 bytes, 8 characters) and the bandwidth.
- **Fractor's short frame**: rung 7's 96-bit geometry, 4.16 s with the L48 preamble, lean control's frame to about
  −11 dB (`arq.link._SHORT_CONTROL_RUNG`, `_SHORT_LEAN_ABOVE_DB`), the 232-bit CONNECT's reach (−11.4 dB) within 0.4 dB.
- **What the v9 CONNECT carries** (`arq/turn.py`, `_addressed_payload`, 13 bytes; the CONNECT_ACK 16): the wire
  revision, the capability byte, the declared Doppler operand, the target's CRC16, the own callsign (base 38, 8 bytes),
  and on the ACK three measured bytes, all reserved 0xFF today. The callee uses the caller's full callsign at once: the
  host's CONNECTED event, the inbox, the closing ID's text and the peer memory (`station_v0_03.py`).
- **The receiver**: a 96-bit decode that misses removes only its own candidate since B5 (`arq/streaming_rx.py`, the
  crawl schedule), so a detection's 232-bit end stays scheduled. H-idle's narrowing of idle windows to the 232-bit
  geometry (2026-10-24) predates B5.

## 3. Solution

**The baseline copied:** Mercury's call (the target as a CRC-16 address, the caller compressed) and its CRC seed.
**The improvement:** the target rides in the CRC seed instead of a field, which leaves room for the caller's full
callsign (Mercury carries it compressed in a longer frame), so the short form is a lossless re-encoding of the v9
payload and nothing above the link changes.

### 3.1 The frame (version nibble 11, type CONNECT or CONNECT_ACK, 96-bit block)

| field | bits | from the v9 payload |
|---|---|---|
| version | 4 | 11, the compact nibble (`COMPACT_VERSION`), dispatched on type: DATA keeps its layout |
| type | 3 | CONNECT (0) or CONNECT_ACK (1) |
| session_id | 8 | the header's |
| capabilities | 8 | byte 1 |
| wire revision | 4 | byte 0, 0..15 |
| callsign | 53 | bytes 5..12 as their base-38 value, < 38^10 (10 characters) |
| CRC-16 | 16 | CCITT-FALSE over the 80 bits, initial value 0xFFFF XOR the target's CRC16 (bytes 3..4; 0 = anyone) |

80 + 16 = 96 bits, no padding. The parser tries the seeds this station answers to: its own callsign's CRC16 and 0.
It rejects a callsign value that is not canonical (packing its unpacked text must give the same value), and returns the
v9 payload with byte 2 = 0xFF (no declared Doppler) and, on a CONNECT_ACK, bytes 13..15 = 0xFF.

### 3.2 When the short form is used

A CONNECT or CONNECT_ACK rides the short form exactly when its v9 payload encodes losslessly: revision ≤ 15, declared
Doppler unknown (0xFF), callsign ≤ 10 characters, an ACK's measured bytes 0xFF. Otherwise it rides the 232-bit block on
the same rung, as today. The CONNECT tiers become: rung 7 short form (or rung 7's 232-bit block when it does not fit),
then rung 5's and rung 6's 232-bit blocks, unchanged. The callee answers on the geometry it heard (the coherent answer
above +6 dB unchanged), so a short call gets a short answer when the answer fits.

### 3.3 The receiver

- **The class rule** (`_robust_ctl_class_matches`): a CONNECT or CONNECT_ACK in a 96-bit block is a reception only in
  the short form; in the lean layout it stays a CRC collision.
- **Idle windows** schedule rung 7's 96-bit geometry beside the three 232-bit tiers (the owner's call). In session the
  candidate list already holds (7, 96) first.
- **The caller's reply window** after a short call is priced for the longest answer it can get (rung 7's 232-bit ACK).

### 3.4 Costs

- A new frame form, its parser, golden vectors, PROTOCOL.md §5.7 and §7.
- False accepts: the short form's checks are weaker than the 232-bit block's. On a uniform block: version 2^-4, type
  2^-3 (two types: 2^-2), a canonical callsign ~0.53, the CRC 2 × 2^-16: about 2^-21 a decode, against the 232-bit
  CONNECT's tail zeros and length field (≪ 2^-40). Measured below.
- One more decode per rung-7 detection on an idle window (the CPU falsifier below).
- A callsign over 10 characters, a declared `--doppler` or a revision past 15 keeps today's 6.5 s first call.

## 4. Predictions (arithmetic, hypotheses)

- A strong fresh opening: 4.16 s + turnaround + the coherent answer's 2.0 s ≈ 7.2 s (`main` 4.8 s, the 232-bit candidate
  9.5 s); first data on `wgn20` ≈ 8 s; phase C ≈ 0.84 of `main`.
- A weak opening (robust call and robust answer): 2 × 2.34 s shorter, first data on `wgnm9` ≈ 11 s (candidate 15.9 s).
- J1 re-timed: the fade begins 5 s after first data on every tree, so J1 measures fade control in session again.

## 5. Falsifiers (registered 2026-11-29 06:15, before the build; each fires by its letter)

| id | measurement (evidence class) | fires if |
|---|---|---|
| S1 | connection setup's F1 cells (`wgn20`, `wgnm9`, 5 seeds each, lockstep `stack-sim`) | any first call unanswered, or any run not bit-exact |
| S2 | phase C, 33 pairs against `main` (lockstep `stack-sim`) | geomean < 0.80, any run not bit-exact, or an overlap > 1 s |
| S3 | dial to first data, median of 5 (`stack-sim`) | `wgn20` > 9.0 s or `wgnm9` > 14.0 s |
| S4 | the fading campaign, 8 cells × 2 seeds against `main` (`stack-sim`) | geomean < 0.93 or any run not bit-exact |
| S5 | J1 re-timed: `fade+6-to--13@10s` with the fade 5 s after the initiator's first DATA key-down, in-fade bytes counted on the window shifted with it, against `main`'s {3, 14} ladder on the same cell (`sim`, 16 seeds) | < 0.9×, or more than 2 seeds below half |
| S6 | K1 and the protosim non-regression set (24 cells × 16 seeds), the two cells whose fade begins at 10 s re-timed as S5 (`sim`) | K1 < 0.9× on any depth; NR1: fewer sessions delivered than `main` on any cell |
| S7 | the short form's false accepts: its structural pass rate on 10^6 uniform 96-bit blocks (both seeds), times the CRC's 2^-15 (`sim`) | > 2^-20 a decode |
| S8 | idle CPU: the callee's idle windows on stack-sim's idle-noise scenario, `time.process_time` per window, against `main` (same machine, back to back) | > 1.10× |
| S9 | the bench: weak first call, strong first call, a repeat contact, Pat, a serve session with a second caller (`RF-bench`) | any session not bit-exact, or an overlap > 1 s |

S2 and S4 test the prediction, not parity: the owner accepted the fresh strong opening's residual cost (2026-11-29).
