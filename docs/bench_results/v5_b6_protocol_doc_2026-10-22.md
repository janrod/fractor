# W-v5 B6: PROTOCOL.md specifies version 5 (2026-10-22)

Dated record; not edited after the fact. Documentation, with three byte vectors pinned by tests (`sim`). Step B6 of
the v5 bump ([PRD §4](../reference/prd_wire_v5_2026-10-13.md)). Done when the doc test passes and every field in
`arq/frame.py` has a PROTOCOL line.

- **§5.5** names version 4 as a reported, unparsed peer (B3) and value 6 as §5.7.
- **§5.7 is new**: the compact deep DATA frame's bit layout, its seeded CRC and a test vector,
  `64 0a 48 65 0d 44 27 3c 00 00 00 00`.
- **§6** carries the two cheaper control forms that §10 used to describe.
- **§7 is the addressed payload**: 15 octets with the target CRC-16 and the base-38 callsign, plus a test vector,
  `32 32 32 17 ff 7e fb 00 00 00 00 72 1c 7e da`.
- **§8.2** adds tiered robust establishment and lean control by depth; §9's deep establishment points at it.
- **§10** is a pointer to ARCHITECTURE's gaps. Version 4's §7 and §10 are kept verbatim in
  [`archive/protocol_v4_2026-10-22.md`](../archive/protocol_v4_2026-10-22.md).
- **§11 is folded in.**

Tests pin all three vectors: §5.6 (B3), §5.7 (`test_protocol_compact_frame_vector`) and §7
(`test_protocol_connect_payload_vector`). Every wire field of `Frame` has a line: the §5.1 header fields and the
§5.2 flags. `compact` is a parse marker, not a wire field, and §5.7 says what it marks.

`scripts/tests/test_doc_structure.py` and `radio/tests/test_station_v0_03_doc.py` pass. PROTOCOL.md is at 496
lines, inside its 500-line budget.
