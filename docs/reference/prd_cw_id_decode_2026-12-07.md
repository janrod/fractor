# PRD — decoding the station IDs heard on the dial

**Status:** proposal (2026-12-07), for the owner's gate. Owner 2026-12-07: "CW decoding of the other station's ID … in
the UI … maybe optional … what are the incumbents doing". BACKLOG 6a lists it, research first.

## 1. Research — what the incumbents do

| system | sends | decodes the other station's identity from |
|---|---|---|
| VARA HF | a CW ID, forced for US calls ([quick guide](https://www.scribd.com/document/670719680/VARA-4-7-quick-guide)) | the connect (callsigns in the protocol); no CW decoding |
| ARDOP | a digital ID frame (callsign, grid) and an optional CW ID ([BPQ notes](https://www.cantab.net/users/john.wiseman/Documents/ARDOP.html)) | the ID frame, shown to the operator; no CW decoding |
| PACTOR (SCS) | CW ID through `CWIDMODE` ([KE4MOB](https://www.qsl.net/ke4mob/pactorid.html)) | the connect packet's callsign ([ARRL](https://www.arrl.org/pactor)); no CW decoding |
| WSJT-X | "CW ID after 73" and a periodic CW ID | the callsigns in its messages; no CW decoding |
| fldigi, CW Skimmer | general-purpose CW decoders (any speed, any pitch, any text) | — |

No incumbent decodes a peer's CW ID: each carries the callsign digitally, as Fractor does (the CONNECT carries the
caller's, the CONNECT_ACK the callee's, `PROTOCOL.md` §5). What a decoder adds is the stations **not** connected to
us: the ones that identify on the dial while we listen, which today the operator cannot name.

## 2. Solution

- **Baseline copied:** fldigi's CW decoder shape: a narrowband detector, an envelope with a threshold that tracks the
  noise, mark/space timing quantised to the dot, a Morse table.
- **Improvement:** every Fractor station keys the same ID format (`radio/station_id.py`: `DE <CALL>`, 20 wpm, 1500 Hz,
  5 ms rise). So the decoder is matched rather than general: one pitch (±75 Hz for rig offsets), one speed (a 60 ms
  dot), one grammar. It reports only a complete `DE <callsign>` whose callsign passes the ITU format check
  (`radio.callsign_prefix`). A general decoder must find the pitch and speed first and prints whatever it hears.
  This one has neither job, so it should hold deeper and print nothing that isn't an ID (§3 measures both).
- **Where it runs:** in the operator UI, on the `audio` events the station's API already sends for the band display
  (`station_api.py`, 5 a second). No station change and no wire change; the core stays frozen.
- **What the operator sees:** a "Heard DE JA1XYZ 07:02" line on the Band card and an entry in the activity list,
  with the called station's band-plan note where its administration is known.
- **Optional:** a switch in Options. The recommendation is on by default: it is display-only and costs a fraction
  of the band display's own work (F3).
- **Cost side:** a wrong call on screen could mislead an operator. The grammar and format checks guard it, and F2
  measures it. It forecloses nothing.

## 3. Review — what would prove it wrong (written before any sweep)

| id | falsifier | fires if |
|---|---|---|
| F1 | depth | on synthetic IDs in AWGN and on `moderate` fading, 200 IDs a point, the exact-callsign rate falls below 95 % at an SNR more than 3 dB above where the station's own known-text matcher (`radio.station_id.find_id`) finds 95 % |
| F2 | false calls | more than one callsign reported in 24 h of replayed audio with no ID in it (bench captures of data and control, and band noise) |
| F3 | cost | the UI's CPU rises by more than 2 % of one core on the mini with the decoder on (`time.process_time`, 10 min of the band, against off) |
| F4 | display only | the decoder's module imports anything that can key (the `fly_session` import guard's shape) |
| F5 | on air | on the bench, fewer than 9 of 10 IDs from the other station are shown with the right callsign |

## 4. Gate

The owner's: build it as above (default on or off), or not. Then code; then F1-F5; then the bench.
