# SSH / IP over the Fractor radio link — stretch-goal design

A "wild stretch goal": run a **real interactive session (ssh/mosh) over the HF radio link.** It's
the classic *IP-over-ham-radio* problem and it's proven — Winlink runs over PACTOR/VARA, and there's
a **PACTOR-IP-Bridge** for TCP/IP over HF. This would be an open version on the Fractor PHY. Design
for later (after the field tests prove the basic link); not a near-term task.

## Layer stack

```
mosh  (interactive) / ssh · scp (bulk)      ← the app
  │  TCP · UDP · IP
TUN interface  (fractor0, e.g. 10.73.0.1 ↔ .2)   ← IP packets in/out
  │  IP packets framed into ARQ payloads (fragment/reassemble)
Reliable BIDIRECTIONAL ARQ stream            ← the real new work
  │  sliding window · piggybacked ACKs · half-duplex media access
Fractor PHY  (turbo ↔ floor, adaptive rate)  ← DONE
  │
Half-duplex SSB radio
```

Tunnel IP packets over a **TUN device**; the ARQ layer delivers them reliably and in order; TCP/SSH
rides on top. No need to reinvent TCP — TUN + reliable delivery is enough.

## Three build pieces (monkey-first order)

1. **Datagram TUN tunnel** *(easy — the "hello world")* — **STARTED.** `net/tunnel.py`
   (`PacketCodec`: IP packet ↔ a Fractor modem frame via `arq.frame.Frame`, so the CRC drops
   corrupt packets instead of injecting garbage; MTU = frame payload = 112 B), `radio/tun.py`
   (`MockTun` + a macOS `utun` wrapper), and `scripts/bench/run_fractor_tunnel.py --loopback`
   — which sends a **real ICMP ping across the PHY + AWGN in-process, bit-exact** (411 tests pass).
   **Remaining:** bridge the real macOS `utun` (needs sudo) to the radio transport + the half-duplex
   pump — i.e. `ping` across the *actual* air (this needs piece #2's turn protocol for two-way).
2. **Reliable *bidirectional stream* ARQ** *(the meat)* — **scoped out into its own PRD:
   [`docs/reference/prd_turn_protocol.md`](../reference/prd_turn_protocol.md).** Today's `ArqSession` is stop-and-wait "deliver
   one message"; a tunnel needs a persistent, both-ways, in-order, windowed connection with
   piggybacked ACKs and a half-duplex turn protocol. That work is **no longer gated on this stretch
   goal**: the 6 m field test failed to close a session for exactly these reasons, so it is a
   present-tense link-layer fix with its own justification. The dependency runs one way — the tunnel
   needs the turn protocol, the turn protocol needs nothing here.
3. **Glue + the right app:** route via `fractor0`, then `mosh`/`ssh` to the far IP.

## The crucial reframe — use mosh, not raw interactive SSH

Half-duplex HF is **not low-latency** — every turnaround is seconds (PTT + TX/RX switch + frame
time). Raw char-at-a-time SSH echo would be multi-second-per-keystroke. **mosh** (State
Synchronization Protocol over UDP) does **predictive local echo + screen-state sync**, tolerant of
huge latency and loss — it *feels* responsive over exactly this kind of link. So: **mosh for
interactive**, raw SSH/`scp` for non-interactive bulk (accepting slowness). "Real-time" here means a
*persistent interactive session*, not a low-latency pipe.

## Honest throughput regimes

- **Good coherent rungs** (350 m LOS, good HF): ~800–5600 bps → a usable slow terminal, like a
  1200–2400-baud modem shell; mosh makes it pleasant.
- **Deep floor** (few bps): telemetry / tiny messages only — no interactive shell.

Realistic on a decent path, degrading to email/telemetry at the deep floor — PACTOR/VARA's envelope.

## What exists vs. the gap

- **Have:** reliable ARQ frame delivery + retransmit (`arq/`), adaptive rate control, the whole PHY
  (turbo + floor, validated over real RF on the HackRF bench).
- **Gap:** the **persistent bidirectional windowed stream** (piece #2, now owned by
  [`docs/reference/prd_turn_protocol.md`](../reference/prd_turn_protocol.md) and proceeding independently) + the **TUN glue**
  (pieces #1 and #3). Once the turn protocol lands, what is left here is glue and app choice.

## Notes / gotchas for later

- If using raw TCP (not mosh), tune it for high RTT (large windows, long timeouts) so TCP's retransmit
  doesn't fight the ARQ's — or let ARQ own reliability and keep TCP conservative.
- Compression at the stream layer (we already have `arq/compression.py`) is a big win on text/shell.
- Regulatory: content/encryption rules vary by band/region — SSH is encrypted; check the rules for
  the band before an on-air trial (a good reason the first `ping`/`mosh` trials may be conducted /
  attenuated rather than radiated).
