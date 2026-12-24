# Product PRD — WS-H, the link: a TNC a host can drive

**Status: proposal 2026-10-16 — strategic product PRD for the public alpha; owner gate open; nothing
built by it.** One of seven, one per workstream; siblings are linked from
[`../BACKLOG.md`](../BACKLOG.md).

## 1. The product, in one paragraph

Fractor's link is a **TNC**: a process on the operator's computer that a host program drives. It
does five things:
* calls a named station;
* moves the host's bytes to it bit-exact under an end-to-end CRC;
* reports progress as it goes;
* closes cleanly;
* gives up cleanly when the path is gone.

The owner set this shape on 2026-10-06 ("Fractor is meant to plug into a host") and 2026-10-13 (copy
ARDOP and VARA's two TCP ports). The alpha's first host is Pat, through its VARA driver. The station
command line stays as the second surface, for a terminal user. The product is the session contract:
what goes in the data port comes out at the partner's, or the host is told it did not.

## 2. Who it serves, and the promise

| promise | how it is measured | today |
|---|---|---|
| a host can drive it | Pat's VARA driver completes an exchange through `fractor_tnc.py` | Step 1 passes in `sim` (300 B bit-exact; [PRD](prd_host_interface_2026-10-13.md) §5); Step 2 (bench) not run |
| it calls the station you name | CONNECT carries a destination; only that station answers | not met: any responder with the session id answers (W-v5 item 4) |
| delivered means delivered | `BUFFER` reaches 0 only after the peer's verified delivery; CRC-32 end to end | met in `sim` and on the bench (to 200 kB both ways, `RF-bench`) |
| it is the same protocol for a year | the v5 wire, versioned, with a logged version mismatch | v4 on the wire; W-v5 open; `version_mismatch_log` is `known_dead` |
| it behaves like the incumbents | A1–A5 of the divergence audit closed or measured | A1–A4 fixed; A5 built behind a flag ([audit](link_layer_divergence_audit_2026-10-06.md)) |
| its events can be read by software | a versioned JSONL telemetry schema | not met: no schema or version field (O6) |

## 3. Baseline copied, and the improvement

* **Baseline:**
  * ARDOP and VARA's command port and data port, with VARA's verb subset
    ([`prior_art_host_interface.md`](prior_art_host_interface.md));
  * selective repeat with SACK and bounded teardown ([`prior_art_arq.md`](prior_art_arq.md));
  * ARDOP's measured turnaround declared in CONNECT (A5);
  * the give-up budgets of Mercury and ARDOP.
* **Improvement, built and measured:**
  * every keying request from a host passes the station's own interlocks; a host `PTT` is refused
    ([PRD](prd_host_interface_2026-10-13.md) §5);
  * a burst-mode turn protocol that keeps a multi-frame burst behind one preamble, proven on air
    one-way (8/8, 12/16 frames, `real-HF`).

## 4. Alpha scope

**In:**
* the v5 wire bundle and one version bump:
  * item 3, the compact deep-data header;
  * item 1, the frame-type header;
  * item 4, destination addressing ([PRD](prd_wire_v5_2026-10-13.md));
* the host interface's Step 2 (bench) and Step 3 (on air, with A3);
* a versioned telemetry schema;
* the `known_dead` rows resolved or documented (T2);
* the declared turnaround's bench answer (A5-l).

**Out of the alpha:**
* a mailbox or Winlink gateway;
* chat and beacons;
* the IP tunnel (`net/tunnel.py`, parked);
* unattended operation;
* Chase delivering bytes (A6 stopped);
* IR-HARQ (falsified).

**Owner question:** whether the station command line gains file payloads and an inbox (S5/S6 in the
owner's draft UI PRD). Through the host interface, bytes are already bytes.

## 5. Exit criteria for the public alpha

1. Pat completes a message exchange between the two bench stations through the host interface, on the
   v5 wire (`RF-bench`).
2. ~~One Pat-driven exchange completes on air, with A3~~: not an alpha gate since A3 is not
   (owner 2026-10-17); it flies with A3 when a second station is on air.
3. A CONNECT to callsign X is answered only by X (a test, then the bench).
4. The telemetry schema is documented and asserted, and every event carries the version.
5. The reachability register has no unexplained `known_dead` row (`scripts/tests/test_reachability.py`).

## 6. Outstanding work (IDs in [`../BACKLOG.md`](../BACKLOG.md))

W-v5 · O5 (Steps 2, 3) · O6 · T2 · A5-l · H-file (owner) · T-rw · H2, T-rd (after the alpha).

## 7. Owner decisions this PRD needs

* File payloads and an inbox on the station command line for the alpha (H-file), or host-only.
* A5-l's default after the bench answers F1–F3.

## 8. Risks

* **A long-running process owns the rig.** A crash must leave PTT released. O1's kill-9 test is
  the precondition for Step 2 ([PRD](prd_host_interface_2026-10-13.md) §4).
* **Pat may refuse a non-VARA identity string.** The fix is the alias table, not a fake version.
* **Hosts queue more than a deep session moves.** A Winlink message at 28 bps takes minutes.
  `BUFFER` makes that visible, and the documentation must say what a deep path can carry.
