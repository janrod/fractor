# Fuzzing the untrusted parsers (WS-T T9)

**Evidence class:** `sim`. These are property-based tests (`hypothesis`) of pure parsing code. No
waveform, channel or radio is involved.

## Why

Anything decoded off the air is hostile input. It can come from another station, from a noise
block that passes a 16-bit CRC (1 in 65 536), or from a frame shaped on purpose. Mercury ships
five libFuzzer targets for this surface. Before this note Fractor had none.

## Targets

| parser | source of input | documented rejection |
|---|---|---|
| `arq.frame.Frame.from_bits` (frame v4, incl. the v3/foreign-version path) | PHY information bits | returns `None` or `VersionMismatch` |
| `arq.control_frame.ControlFrame.from_bits` (parked) | PHY bits | returns `None` |
| `arq.compression.decompress` | reassembled DATA payloads | `DecompressionError` (new, a `ValueError`) |
| `arq.turn.TurnSession.on_burst` / `ingest` / `_consume_connect` / `received_data` | every CRC-valid header field; CONNECT payload (capabilities, doppler operand, callsign); `seq` as a SACK bitmap; off-ladder `rate_idx` | must not raise |
| `net.tunnel.PacketCodec.decode` (parked) | PHY bits | returns `None` |
| `radio.sdr_rx.read_iq_wav`, `gps_timestamps`, `contiguous_runs`, `capture_continuity` | files `kiwirecorder` writes from a remote, third-party KiwiSDR | `ValueError` |

Not fuzzed: the legacy stop-and-wait `arq.session.ArqSession`. It shares `Frame` and
`decompress`, so both fixes reach it. `radio/tun.py`'s `struct.unpack` reads a kernel ioctl
reply, not peer input. `radio/wav.py` reads the station's own sound-card captures through the
stdlib `wave` module.

## Properties

1. Arbitrary input produces a valid object or the documented rejection. Nothing else may
   escape, and the decompressed output is bounded (`len(out) <= max_output`).
2. Round trip: `from_bits(to_bits(x)) == x` for every frame the emitter can produce. That
   covers all 8 types, every 5-bit field from 0 to 31, and payloads up to the k=972 MTU. The
   same holds for control frames, `compress`, and tunnel packets.
3. Mutation. With the length field untouched, 1–3 bit flips anywhere in a v4 frame are always
   rejected, and so are 1–3 flips anywhere in a control frame (CRC-16/CCITT has Hamming
   distance 4 at these lengths). Truncation is always rejected. Appended bits are ignored.
4. An accepted frame re-serialises to exactly the received prefix, so no field is silently
   masked or defaulted. For `decompress`, a differential property compares the result with
   the stdlib one-shot decoders on valid, bit-flipped, truncated and extended streams. It
   must return the same bytes, or reject wherever the stdlib raised.

Profiles: the committed profile is `derandomize=True` with 150 examples per property, and all
four files run in about 20 s. `FRACTOR_FUZZ=deep` selects a randomized profile, and
`FRACTOR_FUZZ_EXAMPLES` sets its example count (default 20 000).

## Deep run (2026-09-23, single process, BLAS pinned)

- `arq`: 3 000 examples per property, 16 properties, 7.3 min.
- `radio` + `net`: 10 000 examples per property, 5 properties, 2.0 min.
- After the test-domain fix below, the two changed `arq` properties were re-run at 3 000
  examples each. Everything is green.

## Findings

**D1: decompression bomb (defect, fixed).** `decompress` handed attacker bytes straight to
the stdlib one-shot decoders with no output bound. Measured: 50 MiB of zeros compresses to
**81 B** under BZ2, and `bz2.decompress` decodes concatenated streams. A single 110-byte v4
payload could therefore expand to about 60 MiB, and a 1 kB message to gigabytes, before
`received_data`'s `except Exception` saw anything. The peer only has to set the
`compressed` flag. **Fix:** streaming decoders with `max_length`, and a hard
`MAX_DECOMPRESSED_BYTES = 16 MiB` (about 8 h of rung 0). Regression test: 32 concatenated
1 MiB streams (1.3 kB on the wire) are refused. Peak traced allocation stays near the bound.

**D2: undocumented exceptions from `decompress` (defect, fixed).** Four minimal inputs,
shrunk by the generator on the pre-fix code, each escaped as a different exception type:

| input | exception |
|---|---|
| `b"\x01"` | `zlib.error` |
| `b"\x02\x00"` | `OSError` (bz2) |
| `b"\x03"` | `lzma.LZMAError`: stream ended before the end-of-stream marker |
| `b"\x03\x02"` | `lzma.LZMAError`: corrupt input data |

Both session call sites catch `Exception`, so none of these crashed a live session. The
contract was still unstated. All four now raise `DecompressionError`, and all are pinned as
`@example`s. Below the bound, the differential property confirms that the accepted set is
unchanged.

**D3: `read_iq_wav` / `gps_timestamps` raise `struct.error` on truncated chunks (defect,
fixed).** The generator shrank this to `b"RIFF\x0c\x00\x00\x00WAVEfmt \x00\x00\x00\x00"`, an
empty `fmt ` chunk. A second case is a file truncated inside its final `kiwi` chunk, where
the declared `size >= 10` was trusted. These are exactly the files a hung KiwiSDR leaves
(A2b). **Fix:** a short `fmt ` chunk now raises the documented `ValueError`. A stamp the
file does not actually hold is skipped. Well-formed captures parse the same as before.

**R1: truncated `DEFLATE_DICT` streams decode to a silent prefix (reported, not fixed).**
`decompressobj(...).decompress(b) + flush()` does not require end-of-stream. A stalled
transfer whose smallest codec was `DEFLATE_DICT` (the usual pick for short messages)
therefore makes `received_data()` return a truncated message rather than the `b""` its
docstring promises. The other three codecs reject truncation. Changing this changes what
`received_data` returns mid-transfer, which is session behaviour, and the ACK/turn protocol
is being reworked in another session. The practical exposure is bounded, because
`delivery_complete` (`stream_complete`, frame v4 F1) already reports the truncation. The
bounded decoder preserves the current behaviour exactly.

**R2: `quantize_snr` overflows on a finite `|snr| > ~4.5e307` (reported, out of scope).**
`int(round(x * 2))` meets `inf` before the clip. The deep run found it through
`on_burst`'s `measured_snr_db` argument. That argument is the station's own local
measurement, not air input: NaN and ±inf are already filtered, and no estimator produces
1e307. It would be a one-line clip-before-round, but `frame.py` is wire code and the value
is local, so it is flagged here and not fixed. The fuzz domain for that argument is
±1e6 plus NaN and ±inf.

**Clean:** `Frame.from_bits` (including the v3 and reserved-nibble branches),
`ControlFrame.from_bits`, `PacketCodec.decode`, and the turn protocol's handling of every
CRC-valid header. Off-ladder `rate_idx`, `burst_len` from 0 to 31, arbitrary CONNECT
payloads and SACK bitmaps raised nothing, and every reply still serialised. The earlier R17
and nit-1/nit-2 hardening in `arq/turn.py` holds. One residual is the ordinary one: a flip
in the 10-bit length field moves the CRC window, so rejection there is probabilistic
(about 2⁻¹⁶), as in any length-prefixed CRC framing. It is asserted as crash-free only.

## Reproduce

```
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest arq/tests/test_parser_fuzz.py radio/tests/test_capture_parser_fuzz.py net/tests/test_tunnel_fuzz.py
FRACTOR_FUZZ=deep FRACTOR_FUZZ_EXAMPLES=3000 OMP_NUM_THREADS=1 python -m pytest arq/tests/test_parser_fuzz.py
```
