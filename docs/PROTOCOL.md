# Fractor protocol specification

## Status of this section

This section specifies the Fractor link as implemented today: frame v9, version nibble 10
([PRD](reference/prd_wire_v9_2026-11-26.md) §6), on the turn layer ([PRD](reference/prd_turn_layer_2026-11-09.md),
[flip](reference/prd_v8_flip_2026-11-11.md)) with data named by byte position ([PRD §6](reference/prd_data_unit_2026-10-11.md)). It is written so that a second implementation could be built from it, but it is a description of a
reference implementation, not an independent standard. Where this text and the code disagree, the code is normative
and this text has a defect: [`arq/frame.py`](../arq/frame.py) (the wire), [`arq/turn.py`](../arq/turn.py) (the
session), [`arq/link.py`](../arq/link.py) (rate agreement), [`arq/rate_control.py`](../arq/rate_control.py) (the
ladder) and [`arq/phy.py`](../arq/phy.py) (rung → waveform). The PHY is specified here by its parameters; its
bit-exact definition (constellation mapping, pilot sequences, interleaving) is the code under [`modem/`](../modem).

The key words MUST, MUST NOT, SHOULD and MAY are to be interpreted as described in BCP 14 ([RFC
2119](https://www.rfc-editor.org/rfc/rfc2119), [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174)) when, and only
when, they appear in all capitals. Fourteen of the sixteen rungs have decoded on real HF; the session layer is proven
on the bench ([`ARCHITECTURE.md`](ARCHITECTURE.md)).

## 1. Overview

Fractor is a point-to-point, half-duplex ARQ link between two stations sharing one SSB channel. It has four layers:

```
+--------------------------------------------------------------------+
| Session  turn protocol: CONNECT, bursts, acknowledgement, teardown  |  arq/turn.py
| Link     frames, rate agreement, retransmission, Chase combining    |  arq/link.py, arq/frame.py
| PHY      a "rung": modulation + FEC code + framing, one per index   |  arq/phy.py, modem/, fec/
| Audio    48 kHz sound card into an SSB transceiver, PTT via CAT     |  radio/
+--------------------------------------------------------------------+
```

Three ideas carry the design:

1. **One ladder.** Every waveform Fractor can transmit is a rung in a single ordered table. A frame names its rung in
   a 4-bit field, so rate changes need no negotiation exchange.
2. **Bursts, not frames.** A station keys its transmitter once per turn and sends several frames behind one
   acquisition preamble. The last frame hands the turn over.
3. **The receiver commands the rate.** Every frame reports the SNR its sender measured on the reverse path. The peer
   maps that report to a rung with a rule both ends share.

## 2. Terminology

| Term | Meaning |
|---|---|
| Station | One end of the link. The *initiator* sends CONNECT; the *responder* answers it. |
| Rung | An entry in the rate ladder (§4), addressed by `rate_idx`. |
| Anchor | The most robust rung a session opens on: rung 3. Control frames fly here. |
| Block, `k` | The information bits in one PHY codeword. Every frame fills exactly one block. |
| Burst | The frames sent in one key-down. |
| Turn | One burst plus the listen that follows it. |
| SNR@4k | Signal-to-noise ratio with noise measured in a 4 kHz bandwidth, in dB. |
| Report | The `snr_q` field of a frame header: the sender's measured SNR of the reverse path. Information, not a command. |
| Command | The `cmd_rung` / `cmd_count` / `cmd_tier` triple: the rung, frame count and control tier the sender, as the reverse direction's receiver, tells its peer to key. |
| Turnaround, T | The fixed slot between the end of a received burst and the next key-up. |

## 3. Physical layer

### 3.1 Coherent single-carrier family (rungs 0–3 and 10)

| Parameter | Value |
|---|---|
| Symbol rate | 2000 Bd |
| Carrier | 1500 Hz audio, upper sideband |
| Pulse shape | root-raised-cosine, roll-off 0.35 |
| Audio sample rate | 48 kHz (24 samples per symbol) |
| Acquisition preamble | Schmidl–Cox, 256 symbols (0.1280 s), sent once per burst |
| Frames per burst | at most 64 behind one preamble |
| Keying silence | 0.3 s before and 0.1 s after every burst |
| FEC | 802.11n LDPC, n = 1944: rate 1/2 (k = 972), punctured to 3/5; a purpose-built QC-LDPC at rate 3/4 (k = 1458); 5G NR LDPC base graph 2 (TS 38.212 §5.3.2: Z = 104, set 6) shortened to k = 972 and rate-matched to 3888 bits, rate 1/4 (rung 10: the first 2Z systematic columns and the tail of the circular buffer are not sent) |
| Frame geometry | *dense*: 120-symbol frame preamble, 20 pilot symbols per 48 data symbols. *lean*: 60-symbol preamble, 12 pilots per 96 data symbols |

The keying silence is part of the waveform. It covers PTT settling, and the receiver measures its noise floor there to
compute the SNR it reports.

Receiver design is not constrained by this specification. The reference receiver uses iterative turbo equalization
(MMSE soft interference cancellation ↔ LDPC belief propagation). Its options — fractionally-spaced T/2 sampling,
equalizer span, Chase combining, QRM prewhitening — change only what a receiver decodes, never what is transmitted. Either
end MAY set them alone.

### 3.2 Robust crawl family (rungs 4–6)

A split-baud 2-FSK waveform at a 4 kHz sample rate. Tones sit at 300 Hz and 420 Hz. The acquisition preamble is 192
symbols at about 24 Bd. The payload is a K=9 rate-1/3 convolutional code at 50, 50 or 25 Bd, with each symbol repeated
1, 3 or 3 times. Each key-down carries exactly one frame of k = 96 bits. Definition:
[`modem/split_baud.py`](../modem/split_baud.py).

### 3.3 Robust mid family (rungs 7–9)

The same split-baud structure and the same 192-symbol 2-FSK acquisition preamble at 24 Bd, but the **payload is M-ary
FSK** on its own tone comb rather than binary, and the block is k = 972 rather than 96. The payload comb is orthogonal
— tone spacing equals the payload baud — and the K=9 rate-1/3 convolutional code is unchanged:

| rung | payload order | payload baud | comb | −26 dB width |
|---|---|---|---|---|
| 7 | 32-FSK | 34.188 Bd | 32 tones from 307.7 Hz, 34.188 Hz apart | 1219 Hz |
| 8 | 8-FSK | 200 Bd | 8 tones from 400 Hz, 200 Hz apart | 1634 Hz |
| 9 | 8-FSK | 100 Bd | 8 tones from 300 Hz, 100 Hz apart | 880 Hz |

Acquisition is sized for the depth and the payload for the rate; the order is measured per rate
([record](bench_results/deep_mary_rungs_2026-09-22.md)). Definition: [`modem/split_baud.py`](../modem/split_baud.py).

## 4. The rate ladder

### 4.1 Rungs

`rate_idx` indexes this table. The order is part of the protocol.

| `rate_idx` | Waveform | Info rate (bps) | k (bits) | Max DATA payload (octets; compact on 96) | Frame airtime | Rate | Doppler gate | Slot | Blocks a turn (message / host) |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 16-QAM, QC-LDPC r3/4, lean; flown only by a sender whose CONNECT set bit 3 (§7, calibrated: limp mode clears it) | 4628.6 | 1458 | 169 | 0.443 s | 48 kHz | ≤ 0.15 Hz | 15 s | 31 / 31 |
| 1 | reserved: 8-PSK r1/2 lean, deleted 2026-12-10 ([PRD](reference/prd_retire_rung1_2026-12-10.md)); never sent, a command naming it is ignored | — | — | — | — | — | — | — | — |
| 2 | 8-PSK, LDPC r1/2, dense | 1820.2 | 972 | 108 | 0.662 s | 48 kHz | — | 15 s | 27 / 27 |
| 3 | BPSK, LDPC r1/2, dense (anchor) | 669.4 | 972 | 108 | 1.580 s | 48 kHz | — | 15 s | 9 / 9 |
| 4 | 2-FSK crawl, 50 Bd, ×1, L48 preamble | 15.38 | 448 (v8; 96 for control) | 43 | 29.676 s | 4 kHz | — | 30 s | 1 / 1 |
| 5 | 16-FSK crawl, 8.33 Bd (1/T tones), ×1 (re-pointed 2026-10-11 from 2-FSK 50 Bd ×3, which decodes as `17-b50`) | 10.26 | 96 | 5 | 17.724 s | 4 kHz | — | 30 s | 1 / 1 |
| 6 | 8-FSK crawl, 7.09 Bd (1/T tones), ×2, L384 preamble | 3.27 | 96 | 5 | 45.756 s | 4 kHz | — | 60 s | 1 / — |
| 7 | 32-FSK mid, 34.188 Bd | 56.51 | 972 | 108 | 25.560 s | 4 kHz | — | 60 s | 3 / 1 |
| 8 | 8-FSK mid, 200 Bd | 198.37 | 972 | 108 | 13.264 s | 4 kHz | — | 60 s | 10 / 4 |
| 9 | 8-FSK mid, 100 Bd | 99.18 | 972 | 108 | 18.164 s | 4 kHz | — | 30 s | 1 / 1 |
| 10 | BPSK, 5G NR BG2 LDPC r1/4, dense (rung 3's waveform) | 344.19 | 972 | 108 | 2.952 s | 48 kHz | — | 15 s | 5 / 5 |
| 11 | QPSK, QC-LDPC r1/2 n = 7776, lean (the deleted v4 rung 4's waveform) | 1746.6 | 3888 | 473 | 2.354 s | 48 kHz | ≤ 0.15 Hz | 15 s | 6 / 6 |
| 12 | 16-QAM, QC-LDPC r1/2 n = 7776, dense (the deleted v4 rung 5's waveform) | 2677.7 | 3888 | 473 | 1.580 s | 48 kHz | — | 15 s | 9 / 9 |
| 13 | QPSK, QC-LDPC r1/2 n = 7776, dense (the deleted v4 rung 7's waveform) | 1376.8 | 3888 | 473 | 2.952 s | 48 kHz | — | 15 s | 5 / 5 |
| 14 | 32-FSK deep data, 17.094 Bd (rung 7 at half baud) | 28.26 | 972 | 108 | 42.762 s | 4 kHz | — | 60 s | 1 / — |
| 15 | 64-QAM, QC-LDPC r2/3 n = 7776, lean (rung 0's frame); flown only by a sender whose CONNECT set bits 3 and 6 (§7; a calibrated station sets bit 6 by default where rung 15's own drive costs at most 1 dB of power, since 2026-12-11), and both ends map that direction's reports with them | 6750.0 | 5184 | 635 | 0.896 s | 48 kHz | ≤ 0.15 Hz | 15 s | 18 / 18 |

Since v5 the order is v4's with the deleted rungs removed ([map](reference/v5_rung_map.md)), so rungs 4–15 sit out of
rate order; the anchor is rung 3; index 1 is reserved (deleted before the alpha: wire revision 0). The order is the wire contract; selection reads each rung's floor and FER row.

*Info rate* is information bits per second of frame, framing counted: a property of the waveform, not delivered
goodput ([`RESULTS.md`](RESULTS.md)).

*Frame airtime* is one frame alone in a key-down (`arq.phy.RungLink.frame_airtime_s`). On the coherent rungs it
includes the preamble but **not** the keying silence (a radio keys 0.410 s longer); on the robust rungs it is the whole
emitted waveform, silence included. A comparison across the families must say which it used.

*Max payload* is ⌊(k − 104) / 8⌋: the DATA header takes 88 bits and the CRC 16.

*Slot* and *Blocks a turn* are the turn layer's table (`arq/turn_layer.py`): one preamble and at most that many blocks,
never padded; under a host a turn fits 45 s, so rungs 6 and 14 leave the ladder (—). Burst Len (§5.1) announces 1–63.

### 4.2 Rules

- The ladder is append-only. A new rung MUST take the next unused index. Reordering or redefining an index is a wire
  break and requires a new frame version (§5.5).
- A live session selects only among rungs whose frame airtime fits a cap: 15 s for coherent rungs, 64 s for the robust
  crawl and mid rungs. Rungs retired from selection (`arq.phy.RETIRED_FROM_SELECTION`, none since v5) are never
  selected.
- A session opens on the anchor, rung 3.
- Both stations MUST run the same ladder and the same FER surfaces ([`arq/fer_surface.py`](../arq/fer_surface.py) for
  the coherent rungs, [`arq/fer_surface_crawl.py`](../arq/fer_surface_crawl.py) for the robust rungs 4–9), because
  the receiver evaluates the selection rule on its own report and commands the result (§8.5).
- A rung with a Doppler gate is eligible only when the Doppler operand is known and at or below the gate. An unknown
  operand keeps the rung locked.
- Station v0.03 flies only rungs that share the anchor's sample rate (0–3) unless `--allow-cross-fs` is given.

## 5. Frame format

### 5.1 Header

Every frame is a header, a payload of 0–1023 octets and a 16-bit CRC. Bit 0 is the most significant bit of the
first octet; multi-bit fields are big-endian. Every type shares the first 56 bits. DATA then carries a 16-bit
Offset, every other type an 8-bit SACK, and every type ends with a 16-bit Ack: 88 bits on DATA, 80 on the others.

```
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|  Ver  | Type|RateIdx|      SNR      |CmdRung| Cnt |F| Session |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
| ID  |  Flags  |  BurstLen |       Length      |    Offset     |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|    Offset     |              Ack              |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

(The rows are DATA's: Offset is 16 bits from bit 56. On other types SACK is bits 56–63 and Ack starts at bit 64.)

| Field | Bits | Width | Meaning |
|---|---|---|---|
| Version | 0–3 | 4 | Frame format version: 10 (frame v9). |
| Type | 4–6 | 3 | Frame type (§6). |
| Rate Idx | 7–10 | 4 | The rung this frame was transmitted on (§4). |
| SNR | 11–17 | 7 | The sender's report of the reverse-path SNR@4k (§5.3). Information only. |
| Cmd Rung | 18–21 | 4 | The rung the sender commands its peer to key (§8.5). |
| Cmd Count | 22–24 | 3 | The frames it commands, a code (§5.3). |
| Cmd Tier | 25–26 | 2 | The control tier it commands (§8.5): 0 the coherent anchor, 1 the short frame, 2 rung 5, 3 rung 6. |
| Session ID | 27–34 | 8 | Connection identity (§8.1). 0 means unassigned. |
| Flags | 35–39 | 5 | See §5.2. |
| Burst Len | 40–45 | 6 | Frames in this burst, 1–63. 0 means not announced. |
| Length | 46–55 | 10 | Payload length in octets, 0–1023. |
| Offset | 56–71 | 16 | DATA only: the stream position of the first payload octet, mod 2¹⁶ (§8.3). |
| SACK | 56–63 | 8 | Other types: the selective-acknowledgement bitmap (§8.4); on the integrity DISCONNECT, its reason (§8.9). |
| Ack | 72–87 / 64–79 | 16 | The sender's byte frontier as a receiver: the next stream octet it expects from the peer, mod 2¹⁶. Present on every frame. |

A 96-bit block holds a control frame with no payload (80 + 16 bits).

### 5.2 Flags

| Bit | Flag | Set when |
|---|---|---|
| 39 | more-fragments | DATA: the message continues after this frame. |
| 38 | compressed | DATA: the reassembled message stream is compressed (§8.3). |
| 37 | end-of-turn | This is the last frame of the burst; the turn passes to the peer. |
| 36 | more-queued | The sender still has data to send after this turn. |
| 35 | stream-complete | DATA: this frame's last octet is the last octet of the message. |

### 5.3 Encodings

- **SNR** is a signed 7-bit value in half-dB steps, covering −31.5 to +31.5 dB; a measurement outside is sent at the
  nearer end. The value 0x40 means *no measurement*. A sender MUST send 0x40 until it has measured the reverse path. A
  receiver MUST treat 0x40 as unknown, never as −32 dB. No station decides on a received report.
- **Cmd Count** codes 0–7 command 1, 2, 3, 4, 6, 8, 16 and 31 frames, a cap: the sender keys at most that many and
  never more than its turn on the rung holds (§4.1), so a full turn is commanded as the smallest code at or above it.
- No Doppler since version 10: the receiver applies its own Doppler gate in the command (§8.5). The CONNECT's declared
  Doppler octet (§7) stays: 0.05 Hz steps, 255 *unknown*.

### 5.4 CRC and padding

The CRC is CRC-16/CCITT-FALSE (polynomial 0x1021, initial value 0xFFFF, no reflection, no final XOR). It covers the
header and payload and is sent big-endian. The frame is then zero-padded to exactly k bits for the rung it flies on. A
receiver MUST discard a frame whose CRC fails; recovery is the ARQ layer's job.

### 5.5 Version handling

A receiver reads the 4-bit version before trusting any other field.

- **Version 10** is parsed as specified here, **value 11** (its compact frame, §5.7) when a session seeds its CRC.
  **Versions 8** (nibbles 8 and 9), **7**, **5** and **4** are earlier layouts: a frame passing its CRC is reported,
  never parsed; a v8 compact frame with no session to seed its CRC is a corrupted frame.
- **Values 12–15** are where a version-3 frame lands, because version 3 had a 2-bit version field. A receiver MAY
  check the version-3 CRC and report a version-3 peer. These values MUST NOT be assigned to any future version.
- **Value 6** (version 5's compact frame) can be reported, but the CRC is not checked, so one such frame is not
  evidence of a foreign peer.
- **Values 0–3** carry no meaning and are treated as a corrupted frame.

### 5.6 Test vector

A DATA frame with Offset 5, Ack 3, Rate Idx 3, SNR +12.5 dB, Cmd Rung 3, Cmd Count code 3 (4 frames), Cmd Tier 0,
Session ID 0x2A, end-of-turn set, Burst Len 4 and the payload `CQ` encodes as these 15 octets, before padding to 972
bits:

```
a4 66 4d 85 44 10 02 00 05 00 03   43 51   b2 8b
|--------- header (88 b) --------| |"CQ"|  |CRC|
```

An ACK with SACK 0b101 and otherwise the same fields (Burst Len 1, no payload) is `a6 66 4d 85 44 04 00 05 00 03
a1 dc`, which fits a 96-bit block.

### 5.7 Compact deep DATA frame (version nibble 11)

DATA on a 96-bit block (the robust crawl rungs, §3.2) MUST use this layout; §5.1's would leave one payload octet.

| Field | Bits | Width | Meaning |
|---|---|---|---|
| Version | 0–3 | 4 | 11. |
| Type | 4–6 | 3 | 2 (DATA); any other value is a corrupted frame. |
| Offset | 7–22 | 16 | As §5.1. |
| Flags | 23–26 | 4 | more-fragments, compressed, end-of-turn, stream-complete (§5.2), in that order. |
| Length | 27–29 | 3 | Payload octets, 0–5; 6 and 7 are a corrupted frame. |
| Cmd Rung | 30–33 | 4 | As §5.1. |
| Cmd Tier | 34–35 | 2 | As §5.1. |
| Cmd Count | 36–37 | 2 | Codes 0–3 command 1, 2, 4 and 31 frames, a cap as §5.3; a command is sent as the smallest code at or above it. |
| Payload | 38 … | 8 × Length | |

The CRC-16 of §5.4 follows the payload. It covers bits 0 to the payload's end, packed MSB-first into octets with
zero fill, from the initial value 0xFFFF XOR (Session ID × 0x0101); the bits after it MUST be zero. Ack, Rate Idx,
Session ID, Burst Len, more-queued and the SNR report are not carried: acknowledgements ride the peer's control
frames, the receiver knows the rung it decoded on, a robust burst is one frame, and the report is information. The
command is carried whole, so a station hearing only compact frames keys its KEEPALIVEs on Cmd Rung and its control on
Cmd Tier (§8.5). A sender with no measurement repeats the last command it sent (before any, the anchor at tier 0). A station without a session
cannot check the CRC and MUST treat the frame as corrupted. A receiver MUST also treat it as corrupted, before acting
on any field, unless its Offset is within 1024 octets either side of the receiver's frontier (mod 2¹⁶); a sender MUST
NOT send one whose payload ends more than 1024 octets past its oldest unacknowledged octet. A station with DATA to
send that owes the peer an acknowledgement (its frontier or held ranges moved since its last frame carrying Ack, or the
peer resent octets it holds) MUST send a KEEPALIVE before its own DATA on this block. Offset 5, end-of-turn, Cmd Rung
13, Cmd Tier 3, Cmd Count code 3 (31 frames), Session ID 0x2A and the payload `CQ` give
`b4 00 0a 4b 7d 0d 44 fa 98 00 00 00`.

## 6. Frame types

| Value | Type | Sent by | Purpose |
|---|---|---|---|
| 0 | CONNECT | initiator | Opens a session. Payload per §7. |
| 1 | CONNECT_ACK | responder | Accepts a session. Payload per §7. |
| 2 | DATA | either | One chunk of the message stream. |
| 3 | ACK | either | Acknowledges a DISCONNECT. |
| 4 | NAK | — | Defined; not sent. Selective repeat uses the bitmap instead. |
| 5 | DISCONNECT | initiator | Ends the session. |
| 6 | KEEPALIVE | either | "Nothing to send this turn." Carries the acknowledgement and report, and ends the turn. |
| 7 | BREAK | — | Reserved; not sent. A receiver that sees one yields the turn. |

CONNECT, CONNECT_ACK, ACK and DISCONNECT are *control frames*, each sent alone in its burst on the anchor or the
tier the peer commands (§8.5); a burst MUST NOT mix them with DATA. A KEEPALIVE rides the data rung, or the anchor
after a timeout. Two cheaper forms are on by default: the detected ACK (a chip sequence, 0.54 s at rung 3) and the short
control frame (96 bits on rung 7's geometry, 48-symbol preamble, §8.2), which also carries §7's short form.

## 7. CONNECT and CONNECT_ACK payload

| Octet | Content |
|---|---|
| 0 | Wire revision, 0 for frame v9 as released. Later wire changes negotiate on it; the version nibble does not move. |
| 1 | Capability bits: bit 0 announced burst count, bit 1 Doppler operand, bit 2 stream-complete, bit 3 calibrated family (rung 0; cleared in limp mode, since 2026-12-11), bit 4 stream CRC-32, bit 5 detected ACK, bit 6 calibrated drive (§4.1, rung 15), bit 7 stream session. |
| 2 | The sender's declared Doppler operand, 0.05 Hz steps (§5.3). 255 means "measure it". |
| 3–4 | Target address, big-endian: the CRC-16 of §5.4 over the called station's callsign in upper case (a CONNECT; 0 = anyone), or over the caller it heard (a CONNECT_ACK). A callsign whose CRC is 0 is sent as 1. |
| 5–12 | The sender's callsign, at most 12 characters, as a base-38 number, big-endian: `A`–`Z` are 1–26, `0`–`9` 27–36, `/` 37, the first character least significant, a 0 digit ending it. |
| 13–15 | CONNECT_ACK only, reserved: the turnaround the callee measured, the in-call probe's coherent SNR, its delay spread. Sent as 255 (unmeasured); a receiver MUST ignore them. |

A responder MUST answer only a CONNECT whose target is 0 or its own address, and a caller MUST accept only a
CONNECT_ACK naming it. A payload too short to hold the target names anyone; missing fields are absent. A station MUST
NOT set capability bits for features it does not implement. A responder that receives bit 7 runs the session as a
stream, which ends when the caller closes. N0CALL calling N1CALL, capabilities 0x1F and no Doppler operand, sends
`00 1f ff 5c 28 00 00 00 00 3a 2b 1c 94`.

**The short form** (rung 7's 96-bit block; nibble 11, Type 0 or 1; 80 bits and a CRC-16): a CONNECT is Version, Type,
Session ID, octet 1, octet 0 (4 bits) and octets 5–12 as a 53-bit number, CRC seeded 0xFFFF XOR octets 3–4; a
CONNECT_ACK is Version, Type, Session ID, octet 1, octet 0, SNR Report, Cmd Rung, Cmd Count, Cmd Tier (§5.1) and 37 zero
bits, seeded 0xFFFF XOR the caller's address XOR the callee's, its octets swapped. A station MUST send it in place of rung
7's 232-bit block exactly when it is lossless: no measurement on a CONNECT, octet 0 ≤ 15, octet 2 = 255, a 3–10
character callsign; on an ACK a nonzero target and octets 13–15 = 255. A receiver tries its own address and 0 (a
CONNECT) or itself and the station it called (an ACK), and rebuilds the payload (octet 2 = 255, the target the seed that
passed, an ACK's callsign the one called). The CONNECT above as session 0x42, caps 0x9F: `b0 85 3e 00 00 00 72 1c 7e da 96 fc`.

## 8. Session procedures

### 8.1 Session identity

The initiator chooses a session ID from 1–255; station v0.03 picks one at random. The responder adopts it from the
CONNECT. After that, both stations MUST ignore frames carrying any other session ID. The one exception: a station with
no session accepts a CONNECT carrying any ID.

### 8.2 Establishment

```
   Initiator                                          Responder
       |  CONNECT   rung 7 (robust), EOT, payload §7      |
       |------------------------------------------------->|
       |                                                  |  adopt session ID, clear all receive state
       |  CONNECT_ACK  rung 3, or the call's geometry, §7 |
       |<-------------------------------------------------|
       |  DATA ×n   the rung the ACK commands, EOT        |
       |------------------------------------------------->|
```

A station that negotiates robust control calls on the robust waveform: rung 7's geometry with a 48-symbol preamble
(§7's short form where it fits, else a 232-bit block), then rung 5's and rung 6's 232-bit blocks, rung 6 repeated,
skipping any not on the ladder, each waiting for a reply sized to rung 7's 232-bit block or its own; it abandons the
call after 300 s. A calibrated callee (bit 3) that measured the call at or above +6 dB@4k answers on rung 3, otherwise, and
in limp mode, on the rung it heard (rung 7's short form where it fits; a limp station also never calls coherent first); a station without robust control uses rung 3 for both. No turnaround is exchanged: a station allows its peer a cold turnaround (2.55 s at station v0.03) until it has
decoded two of the peer's replies, then their measured starts' 90th percentile plus 0.1 s. Control is robust from the
call until the peer's first command, then whenever the peer commands tier 1 or deeper (§8.5): lean control on the
short frame at tier 0 or 1, rung 5's 96-bit block at 2, rung 6's at 3. The Doppler operand is the smaller of the two
declared values, compared after encoding, if both set capability bit 1. A CONNECT received during a session with the
same ID restarts the transfer: the responder discards everything it has received.

### 8.3 The message stream

The sender compresses the whole message before chunking. It uses whichever codec wins (DEFLATE, BZ2, LZMA or a
dictionary codec) and only if the result is smaller; the choice is recorded in the stream itself
([`arq/compression.py`](../arq/compression.py)). The stream is then cut into chunks of the maximum payload for the
current k. A DATA frame's Offset is the stream position of its first payload octet, mod 2¹⁶; the receiver places each
frame by it. In flight (from the oldest unacknowledged octet to one past the newest sent) MUST stay below 2¹⁵ octets,
so a receiver unwraps an Offset or Ack to the absolute position nearest its own frontier.

Within a burst:

- the last frame MUST set end-of-turn;
- every DATA frame sets compressed if the stream is compressed;
- Burst Len announces the burst's frame count, or 0 if the burst holds more than 63 frames;
- stream-complete MUST be set only on the frame whose last octet ends the stream, and only when that frame also ends
  the turn.

The receiver treats a message as complete only when its frontier reaches the end a stream-complete frame names. A
session that ends any other way has delivered a prefix.

### 8.4 Acknowledgement and retransmission

Every frame acknowledges cumulatively: Ack is the next stream octet its sender expects. Non-DATA frames also carry a
selective bitmap in SACK, in strides of S octets, S being the payload of one DATA frame on the rung of the last DATA
frame the station decoded. Bit *j* set means every octet of [Ack + (*j*+1)·S, Ack + (*j*+2)·S) is held; a bit MUST NOT
be set for a range not wholly held. With one frame lost at the frontier these are the frames past the gap. The sender
reads the bitmap with the stride of its last DATA burst; when the two strides differ (the receiver missed that whole
burst) a range can be misread for one turn, which costs a resend, never data.

- The sender retires a chunk only when the cumulative acknowledgement passes all of it. An Ack inside a chunk re-cuts
  the queue from that octet.
- A chunk wholly inside held ranges is not resent while they stay named. It stays queued, because a receiver may drop
  what it holds.
- A receiver holds what arrives past a gap, whatever rung it came on, and delivers the overlap of a frame that reaches
  its frontier from a wider earlier cut.
- A retransmitted DATA frame SHOULD be bit-identical to its first, so the receiver can combine the copies; except the
  last frame of a multi-frame burst and every frame on a robust rung, rebuilt so the report is current (the split-baud
  waveform yields no channel LLR to combine).
- A sender whose burst goes unacknowledged resends the unacknowledged chunks on its next turn. New data flies only
  inside the span the bitmap can name ((SACK width + 1) strides past Ack).

### 8.5 Rate agreement

The receiver chooses the rate and commands it; the sender applies it.

1. **Report.** A station puts in every frame the SNR@4k it measured on the last window that decoded frames from this
   session, plus its own correction offset. The offset is moved by an outer loop: frames it decoded against the
   announced Burst Len, and a 0.5 dB step down for each silent window inside an established session.
2. **Command.** Every frame carries the station's command for its peer: the rung of highest expected goodput on the
   FER surface at its report, among its ladder's rungs whose Doppler gate its own measurement satisfies (the anchor at
   an unknown SNR), that rung's full turn (§5.3), and the control tier of its report: 0 at or above −5 dB@4k, 1 from
   −11 to −5, 2 from −17 to −11, 3 below −17. The sender keys the newest command's rung, at most its count, and its
   control on the commanded tier (§8.2); a full frame reporting no measurement commands nothing. A detected ACK holds
   the last full frame's command; a stepped report that would change it goes as a full frame.
3. **Expectation.** The commanding station knows the rung it commanded. It first tries to decode at the rung its
   newest command names. If nothing decodes, it tries the rung its previous distinct command named, which covers the
   burst in which a change crosses. If neither of those rungs is the anchor and neither decodes, it tries the anchor
   last, so a control frame the station could not anticipate (a DISCONNECT) is still heard. When it expects control
   frames, it tries the anchor first.

There is no rate-change message and no acknowledgement of a rate change. The Rate Idx field on every frame says what
was actually used.

### 8.6 Block-size changes

Rung 0 carries k = 1458, the crawl rungs 4–6 carry k = 96 and every other rung — the robust mid rungs 7–9 included —
carries k = 972. When the selected rung changes k, the sender re-cuts the unacknowledged stream at the new size from
its oldest unacknowledged octet, at once, with data in flight or not. A frame of the old cut that still arrives is
placed by its Offset. A burst built for one rung and keyed on another is cut again for the rung that keys it.

### 8.7 Turn-taking and timing

One station owns the turn at a time and keeps it until it sends end-of-turn. A station with nothing to send ends its
turn with a KEEPALIVE. That hands the channel over but does not compel the peer to transmit; the peer takes the turn
by sending data.

A station sizes its bursts, then derives how long to listen:

- **Turnaround** T is 0.5 s unless configured otherwise, is negotiated at CONNECT (§8.2), is at most 2.55 s, and MUST
  NOT change during a session. An implementation too slow for T should send smaller bursts; it must not stretch the
  window.
- **Burst size** is the rung's blocks a turn (§4.1), cut shorter by the queue and never padded. A robust train
  rung entered in silence keys one block until a turn on it is answered (slow start). A chunk beyond the SACK
  bitmap's reach (§8.4) waits for the cumulative acknowledgement.
- **Listen ceiling** for a peer burst of n frames is n × a + T + G. Here a is the frame airtime at the rung the peer
  last used (never less than the anchor's), and G is a 1.0 s guard; a window that may hear a robust train covers that
  rung's full turn, and one whose peer has said its queue is empty covers only its longest control reply.
- **Reply probes.** A window decodes, one slot per rung, at the end of each reply shape the peer may key from the
  expected reply time, and at a burst's first frame; a decoded frame's Burst Len gives the burst's end.
- **Carrier sense.** Before keying after a silent ceiling, a station looks one preamble past its decode over both
  detectors (robust and coherent) and, hearing a key-down, decodes it instead of keying.
- **Recovery ceiling** after a station's own burst is the listen ceiling for the peer's last announced burst length,
  multiplied by 1.0 at the initiator and 1.75 at the responder. The asymmetry keeps the two stations from seizing the
  channel at the same moment.

The ceiling is a timeout, not a schedule. A station SHOULD reply as soon as it decodes the peer's end-of-turn frame,
and wait out the ceiling only when that frame is lost.

### 8.8 Timeouts and recovery

When a ceiling expires with nothing decoded:

- A responder with no session MUST NOT transmit. It keeps listening.
- An initiator still waiting for CONNECT_ACK resends CONNECT, bit-identical.
- A station with an unacknowledged burst resends it and keeps the turn.
- A station with queued data takes the turn by sending.
- A station with nothing queued sends a KEEPALIVE on the anchor.
- If the peer is heard mid-burst but its end-of-turn frame is lost, the station stays silent on a fresh recovery
  ceiling. The sender's own timeout re-drives the exchange.

A station flies its fade fallback after 3 silent windows in a row, or after 5 DATA bursts in a row the peer answered
with nothing (silence included): the shallowest robust rung below the one the report commands, one deeper per 3 more.

A session that passes 6 consecutive turns without progress ends as a failure.

### 8.9 Teardown

When the initiator's queue is empty and the peer's last turn carried no DATA, the initiator sends DISCONNECT. The
responder answers with ACK. It then lingers for 4 further receptions, answering any duplicate DISCONNECT with ACK, so
a lost ACK costs silence rather than a retransmission storm. The initiator stops on the ACK or after 3 unanswered
DISCONNECTs. Either way the session is over; whether the message arrived is §8.3's test, not the teardown's.

A receiver whose end-to-end check fails repeatedly gives the message up with a DISCONNECT whose SACK field carries the
reason 1 (integrity); every other DISCONNECT carries 0. The sender then reports the message as not delivered, whatever
its acknowledgements said.

### 8.10 Stream sessions

With a host behind the TNC (`fractor_tnc.py`, VARA's ports) a session carries the host's bytes both ways, open until
either host disconnects (the role-neutral DISCONNECT/ACK of §8.9) or no DATA has flowed for its idle limit. Each host
write is one or more records of at most 128 bytes: 0xA5, a 2-byte length, the bytes, their CRC-32; zero bytes between
records are padding, a record failing its CRC gives the stream up, and no stream-complete marker is sent.

## 9. Operational considerations

- **Identification.** The caller's callsign travels in the CONNECT, the callee's in a 232-bit CONNECT_ACK (a short one
  names it by address), never in data frames. Station v0.03 keys a CW ID after each session, listening first (up to
  60 s while busy, a call heard meanwhile answered first), and every 600 s; it warns on the default `N0CALL`.
- **No confidentiality or authentication.** No encryption, as amateur regulations require; the session ID prevents
  accidental cross-talk between two pairs on one frequency and, like the CRC, is not a security mechanism.

## 10. Known limits

Their home is [`ARCHITECTURE.md`](ARCHITECTURE.md) and its gaps; version 4's list and CONNECT payload are in the [archive](archive/protocol_v4_2026-10-22.md).
