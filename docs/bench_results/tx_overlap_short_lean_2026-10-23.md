# Both rigs transmitting at once: the in-session detector did not arm the short lean frame (2026-10-23)

Dated record; not edited after the fact. Evidence classes `RF-bench` (the event) and `sim` (the trace and the fix).

## The event

The owner saw both bench rigs transmitting at the same time, twice. The run was the deep re-fly of a Pat stream
session: the FTX-1F (JA1CALL) calling, the IC-7300 (N1CALL) listening, at RFPOWER 0.05 and 0 (IC-7300 preamp off),
with `fractor_tnc.py --radio` at both ends on `9cade2e`. Both stations were stopped at once and both PTTs read back 0.
Logs: `~/fractor-bench-data/2026-10-23_bench/txconflict/`.

## The timeline

Aligned on the CONNECT_ACK; seconds are on the IC-7300's clock.

| time | event |
|---|---|
| 226.8–231.4 | the FTX-1F keys a KEEPALIVE on the short lean frame (rung 7's 96-bit geometry, 4.2 s); under H-ctl the peer keys lean control there once our report is at or above −11 dB |
| 231.4–252.9 | the IC-7300's window has not resolved; the FTX-1F's ≈ 15 s window runs out in silence |
| 252.9 | the FTX-1F keys a recovery KEEPALIVE |
| 253.0 | the IC-7300 resolves, about 22 s late, and keys a 13.3 s rung-8 DATA frame. Both rigs are transmitting. The pattern then repeats every turn |

## The mechanism, traced

`sim`: an in-session receiver commanded to rung 8, at −3 dB@4k, hearing that short KEEPALIVE.

- **The window resolved 8.2–8.4 s after the frame ended**, on all 3 seeds, the same with H-ceil (the expected-end
  decode) on or off.
- **The first hypothesis is falsified.** That hypothesis was H-ceil's narrowing.
- **The actual cause.** The in-session crawl detector armed only the 192-symbol preamble (rungs 8, 5 and 9), never
  the short frame's 48-symbol one. The short frame was caught by the 192-symbol correlator and decoded at a rung-8
  frame's end (13.06 s). `receive` found the frame then, through its `short_control_last` rescue pass.
- **Why the gap existed.** The short frame was once only a recovery form, which the detector did not watch for.
  Since H-ctl it is the ordinary lean control.

## The fix

`AdaptiveLink._peer_keys_short_lean`: the detector also arms the short frame's preamble whenever this end's own last
report is at or above −11 dB, the condition under which the peer keys it. This changes detector arming only;
`receive` and its scan gate are unchanged.

| frame the peer keyed (−3 dB@4k, 3 seeds) | resolved, before the fix | after |
|---|---|---|
| short KEEPALIVE (rung 7, 4.2 s) | +8.2 to +8.4 s past its end | +0.34 s |
| DATA on the commanded rung 8 | +0.34 s | +0.34 s |

The test `test_an_in_session_window_resolves_at_the_end_of_the_frame_the_peer_keyed` covers both kinds; on the unfixed
code its short case fails, at 8.44 s. Gate: 2592 passed.

## Not done

- The re-fly on the radios.
- The deeper question: a peer's recovery timeout re-keys into a reply that arrives late, so any late resolution
  becomes an overlap. Listen-before-talk is not applied in session (its scope is the CONNECT and the hold).
