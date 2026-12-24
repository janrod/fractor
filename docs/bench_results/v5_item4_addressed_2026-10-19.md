# W-v5 item 4 built behind a flag: destination addressing in CONNECT passes its falsifier (2026-10-19)

Dated record; not edited after the fact. Owner GO 2026-10-17 to build item 4 into v5 (W-v5 item 4 Step 0 and its
falsifier in [`prd_wire_v5_2026-10-13.md`](../reference/prd_wire_v5_2026-10-13.md)). Evidence class `sim`: lossless
protocol exchanges (`arq/tests/test_addressed_connect.py`) and protosim (`scripts/run_v5_item4_addressed.py`, 16 paired
seeds), rows `results/v5_item4/addressed_2026-10-19.json`.

**Built** behind `TurnConfig.addressed_connect` (the station's `--addressed-connect`, and `--target CALL` for an
initiator), default off until the v5 bump. The baseline copied is Mercury's CALL / ACCEPT: the called station rides as
the CRC16-CCITT of its upper-cased callsign, and the reply names the caller. The CONNECT / CONNECT_ACK payload is
timing (3 B) · capabilities · Doppler operand · target CRC16 (2 B) · own callsign packed base 38 (8 B), 15 B against
v4's 6–18. One change from the Step 0 paper: capability bits 5 and 6 are now taken (detected ACK, calibrated drive),
so "no target" is CRC 0 rather than a capability bit, and a callsign whose CRC is 0 rides as 1.
A responder answers only a CONNECT naming it or no one; a caller accepts only a CONNECT_ACK naming it.

**The falsifier, by the rule written on 2026-10-17:**
* Packing: 5 008 callsigns of 3–12 characters (the owner's set, edge cases, random) round-trip; the payload is 15 B,
  never above 18. Holds.
* Protocol: a CONNECT naming the responder establishes and delivers; one naming no one establishes as today; one
  naming JA1ZZZ draws no CONNECT_ACK; a CONNECT_ACK naming another caller is not accepted. Holds.
* Protosim, the standing matrix, the deep fades and 600 B at −15 / −20 dB: every cell 1.000× with the same completions;
  zero invariant or integrity failures. Holds. (The −20 dB cell completes in neither arm; v4's 1-byte frames.)
* The `wrong` arm (JA1ZZZ called, on the standing matrix): 128 sessions, zero delivered, zero CONNECT_ACKs built. Holds.

The payload change is invisible to the session in protosim because both layouts fit the CONNECT block. Not shown:
a responder that hears two callers at once, and the host-interface command that would set `--target` per call
([`prd_host_interface_2026-10-13.md`](../reference/prd_host_interface_2026-10-13.md)).
