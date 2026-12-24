# An idle window times a coherent CONNECT the energy tracker cannot see (2026-11-11)

Dated record; not edited after the fact. Owner 2026-11-11, delegated: "the engineering excellence way" (DECISIONS).
Found in stack-sim campaign 15 (`anchor_control_probe_2026-11-11.md`): at −2 dB@4k B's idle window missed three
rung-3 CONNECTs the medium carries and heard only the rung-7 one, 22.7 s later.

## Why

An idle window times a burst with the energy tracker, which is blind below about −1 dB@4k, and with the robust
detector, which watches only the split-baud preambles. Reply probes run only in session. The coherent preamble
detector (Schmidl-Cox CFAR, the per-poll detect the window already runs) does fire on a rung-3 burst near 0 dB, but
in an idle window nothing schedules a decode from it.

## The change (under `FRACTOR_REPLY_PROBES=1`)

Copied from the incumbents' rule that a reception ends at its start plus its known length (`prior_art_arq.md`), as
the reply probes already do: in an idle window, each rising CFAR crossing with no carrier latched schedules one decode
at the crossing + the anchor's one-frame key-down (the coherent CONNECT) + the tail guard. Only one is pending at a
time. The probe decodes only the audio from one detect sub-window and a second before the crossing, not the idle
buffer (up to 150 s, seconds of CPU). A scheduled robust detection still decides, as for every shape probe.

## Falsifier, written before the build

- **Reach:** an idle window holding a rung-3 CONNECT at −2 dB@4k with the tracker blind, 16 seeds: with the probe the
  CONNECT resolves within 1.0 s of its end on at least 12; without it, on none before the ceiling.
- **Cost:** 30 minutes of idle noise through the receiver: more than 6 probes, or probe CPU above 1% of the idle
  window's duration, fails.
- **No regression:** the blast radius green.

## Result: the reach clause fails as written; the probe is not kept

The reach arm through `station.build()` (layer and reply probes on, rung-3 CONNECT at −2 dB@4k 30 s into an idle
window, 16 seeds, `sim`): with the probe 16 of 16 resolve 0.11 s after the CONNECT's end, and **without it the same 16
of 16, 0.11 s**. The clause required none without it. The arm ran the real tracker, not a blinded one as the clause was written; blinding it would make the no-probe arm fail by construction, which is not what stack-sim's unpatched receiver showed. The synthetic idle window already times the burst, so it does
not reproduce what stack-sim showed. The probe also fired 1–5 times in each 30 s noise-dominated window (CFAR
crossings on noise), which alone would fail the cost clause at about 100 or more an hour. Reverted unbuilt.

What stays is an instrument: the window a CONNECT decoded in is dumped, once a session, when it ran at least 15 s
(`CONNECT_WINDOW_DUMP_S`, `connect_window_dump`). The late-resolve dump could not catch this case, since the CONNECT
it decoded, the fourth, was on time. The next campaign's establishment window can then be replayed as it was.
Test: `test_a_long_window_that_decoded_a_connect_is_dumped_once`.
