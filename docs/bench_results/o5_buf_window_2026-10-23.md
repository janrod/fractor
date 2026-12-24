# O5-buf: what holds Pat to about 180 bps over Fractor (2026-10-23)

Dated record; not edited after the fact. Research for an owner call, from VARA's specification, Pat's source and the
`RF-bench` log of the 20 kB transfer in [`o52_pat_bench_more_2026-10-23.md`](o52_pat_bench_more_2026-10-23.md). Nothing
is built.

## The question

That record measured Pat at about 180 bps over a link carrying rung 11 (1747 bps). It named the mechanism as Pat's
throttle on `BUFFER`, and offered a hypothesis: VARA's `BUFFER` may count only bytes not yet transmitted, so reporting
it that way would copy VARA and free Pat.

## What VARA's BUFFER counts — the hypothesis is false

VARA's own interface document (EA5HVK, "VARA Protocol Native TNC Commands", 2021-11-01), verbatim:

> **BUFFER** Bytes — Reports number of bytes in transmit buffer queue. Sent when VARA adds data to queue or VARA
> removes acked bytes from queue.

> **DISCONNECT** — Disconnect the link, once the TX buffer is empty.

VARA counts a byte until the peer acknowledges it, as Fractor's TNC does. Reporting only untransmitted bytes would be
a deviation from VARA, not a copy of it.

## What Pat does with it (Pat-Vara v1.2.0, wl2k-go v1.0.1)

- `conn.Write` blocks while `BUFFER ≥ 7 × len(write)` ("Yes, a magic number… seem to work well enough for both VARA FM
  and VARA HF"), with a 60 s timeout per wait.
- B2F sends a message as blocks of at most 125 bytes (`fbb.MaxMsgLength`, chosen for AX.25 paclen 128), each written
  as STX, length, data: 127 bytes per write.
- So Pat keeps at most **7 × 127 = 889 bytes** unacknowledged. The 20 kB run's log confirms it: 82 of its waits read
  `write: buffer full (889 >= 889)`.

## The mechanism, restated

Each acknowledgement round trip can carry at most about 889 new bytes. The 20 kB attachment (20307 bytes of B2F)
therefore needs at least 23 round trips; the run flew 28 DATA bursts in 14.5 min, about 31 s per round trip, of
which 889 bytes at rung 11's 1747 bps is about 4 s. VARA is
held by the same 889-byte window; what differs is how long its round trip takes (not measured here).

## What may fill the round trip — a hypothesis, not measured

The sender's Pat log shows the cadence exactly: `BUFFER` falls from 889 to 0 once every 27.1–27.5 s (19 of the 25
cycles), each fall one whole window acknowledged at once. The part-2 record counts 116 key-downs for 28 DATA bursts,
about four per window. A candidate mechanism: the sender's next turn starts the moment the acknowledgement decodes,
while Pat's next writes arrive only after it reads `BUFFER 0`, a few milliseconds later, so that turn carries no
DATA and the window waits for further exchanges. **The check:** the two stations' JSONL from that run (on the bench
machines) give each key-down's frame types; the hypothesis predicts DATA on about one sender key-down in four, each
directly after one that carried none. If it holds, a short grace for host writes before an empty turn keys is an
option under A that needs no change to `BUFFER`.

## Options for the owner

| | option | baseline | cost |
|---|---|---|---|
| A | keep VARA's meaning; shorten the round trip. 889 bytes is about 4 s of rung-11 airtime against a 31 s round trip, so most of it is not data; what fills it is not traced yet | VARA's specification | throughput bounded by 889 B per round trip on any Pat link |
| B | report `BUFFER` as bytes not yet transmitted | none: a deviation from VARA's spec, needing evidence | `BUFFER 0` no longer means delivered; Pat's `Flush` returns early (B2F's own replies still confirm delivery; `DISCONNECT` already waits for acknowledgement) |
| C | nothing; record the bound in the README | — | about 180 bps with Pat at rung 11 on the bench |

**Falsifier for B, written before any build:** in `sim` (`fractor_tnc.py --sim-pair`, Pat both ends), 20 kB at rung 11
delivers bit-exact with Pat exiting 0, in at most half of A's (today's) session time, on 4 seeds.
