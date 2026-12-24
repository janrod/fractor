# PRD — H-file: file send and a durable inbox on the station's command line

**Status:** Landed 2026-11-07 (owner: merge), unflown (`sim`). Research, Solution and Review are done here, and the
falsifier holds. Built on branch `ws-h/file-send` 2026-11-06; before the merge the inbox write gained a fallback for
file systems without hard links (FAT and exFAT failed every delivery, measured on a FAT image). The owner chose the direction on
2026-10-24 ([DECISIONS](../DECISIONS.md): build file send on the station's command line, Research → Solution →
Review before code). BACKLOG row 23 and spine row 6.

## 1. The gap

The station's only payload is `--message TEXT`. The responder prints `received: b'…'` to stdout when the session
ends, and nothing outlives the process. The alpha spec promises "text/file transfer"
([`alpha_v0.1_spec.md`](alpha_v0.1_spec.md)). Through the host interface (`fractor_tnc.py`, Pat), bytes are already
bytes, so this concerns only an operator who drives the station directly.

## 2. Research: what the incumbents and this repo already do

| system | file transfer | file name | integrity | size |
|---|---|---|---|---|
| VARA, ARDOP | none in the modem; the host application (Winlink, Pat, VarAC) carries files | the host's | the host's (B2F) | the host's |
| Winlink B2F (Pat, Winlink Express) | attachments inside a message | inside the message, chosen by the sender | a per-message checksum above the modem; on a mismatch, abort and resend, deliver nothing ([`prior_art_arq.md`](prior_art_arq.md) "End-to-end integrity") | 120 kB per message by default (cited from memory) |
| Mercury broadcast file | a one-way RaptorQ carousel | carried in a header in the payload and **parsed as hostile** ([`prior_art_arq.md`](prior_art_arq.md) "The one-way plane") | RaptorQ plus a file check | any |
| SCS PTC (PACTOR) | binary transfers through host-mode programs | the host program's | the host program's | the host program's |
| Fractor today | `--message TEXT` only | — | the stream CRC-32 (owner gate 2026-09-28): delivered whole or not at all, `received_data()` is `b""` otherwise | proven to 200 kB two-way on the bench (`RF-bench`) |

What this repository already has, with no change needed:

- **The bytes path is binary-clean.** `TurnSession(data=bytes)` compresses only when that makes the payload smaller,
  seals it with the end-to-end CRC-32 and reassembles it; nothing in the session assumes text.
- **Integrity is already "whole or nothing"** (`TurnSession.received_data`), the B2F shape.
- **The owner's draft operator-UI PRD** (kept out of the repository) names the shape: S5 `--inbox DIR`, written as
  `DIR/<UTC>_<peercall>_<sid>.bin` with a `.json` sidecar; S6 `--message-file PATH`, with no file name on the wire.

## 3. Solution

**The baseline it copies.** Two of them:

- **VARA and ARDOP:** the modem moves bytes and the receiving application names what it stores, so the wire stays
  unchanged.
- **B2F:** deliver nothing unverified.

**The improvement it names.** The inbox records the integrity verdict next to each delivery, and a failed session
leaves a sidecar with nothing delivered. B2F's abort leaves the user nothing to inspect; here the UI's ✓/✗ rows come
from the sidecars.

| | behaviour |
|---|---|
| `--message-file PATH` | the initiator sends the file's bytes. It is mutually exclusive with `--message`. It is refused before any radio opens if the file is empty, unreadable or over `MESSAGE_FILE_MAX_BYTES = 200_000` (the largest size proven on the bench, two-way to 200 kB). It is an error on a responder, whose session sends nothing |
| `--inbox DIR` (`FRACTOR_INBOX`) | the responder writes each delivered payload as `DIR/<UTC>_<PEER>_<sid>.bin`, then a `.json` sidecar (verdict, size, SHA-256, peer callsign, session id, log path). Both are written to a temporary name and renamed into place, and never overwrite an existing file (the name gains `-1`, `-2`). On an initiator it is unused, with a note (`$FRACTOR_INBOX` is shared by both roles in one `.env`); the dry run, which plays both ends, writes it. With `--serve`, every session writes its own pair |
| a session that heard a peer but did not deliver | a sidecar only, `"delivered": false` with the reason (`integrity_failed`, or `incomplete`); no `.bin` |
| a session that heard no peer | nothing written |
| the peer's callsign in the name | it comes off the wire, so it is hostile: reduced to `[A-Z0-9-]` (a `/` becomes `-`), at most 12 characters, `UNKNOWN` when nothing is left. No other wire content reaches the file system |
| stdout | unchanged: `received: b'…'` stays, so nothing that parses it breaks |

**Cost.** There is no wire change and nothing new on the air. Two station options are added, taking the station from
64 options to 66. New failure modes are a full disk or an unwritable inbox. The inbox is created at start-up and
checked for write access before any radio opens, so a fault there refuses the start instead of losing a delivery
later.

**What it forecloses.** Sending the file name to the receiver needs a payload header later (Mercury's form, parsed as
hostile). It can be added without a wire change, as bytes inside the payload, if the owner wants it.

## 4. Review: the falsifier, written before the code

The build fails if any of these does not hold:

- **F1, bit-exact delivery.** Through the station's own dry run (`--dry-run`, the mock loopback), a random binary file
  of 1, 1000 and 20 000 bytes arrives in the inbox with an identical SHA-256, and the sidecar reads `"delivered":
  true` with the same size and hash. A text file sent with `--message-file` and the same text sent with `--message`
  give identical bytes in the inbox.
- **F2, nothing unverified.** A session whose stream check fails, or which ends before the stream is complete, writes
  no `.bin`, and its sidecar says `"delivered": false` with the reason.
- **F3, unchanged by default.** Without the two options, the dry run's output and every existing station test are
  unchanged, and `--message` text is sent exactly as before.
- **F4, hostile input.** A peer callsign of `../../etc`, `A/B`, an empty string or 40 characters never produces a
  path outside `DIR`. Two deliveries in the same second never overwrite each other.
- **F5, refusals before the radio.** An empty, missing or oversized file, `--message` together with `--message-file`,
  `--message-file` on a responder and an unwritable inbox each exit with a message before
  any rig or audio device opens.

## 5. Not in scope

- File names on the wire.
- A sender's outbox or sent folder (the UI's job).
- Files larger than 200 kB.
- The TNC (`fractor_tnc.py`), whose host already handles files.
