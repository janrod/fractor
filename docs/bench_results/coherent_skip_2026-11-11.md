# The decode at a detected robust burst's end tries only robust candidates (2026-11-11)

Dated record; not edited after the fact. Owner decision 2026-11-11 (DECISIONS): "when the detector already holds a
robust burst, there's no way that we are getting a coherent rung".

## Why

Per-window decode cost on the station is 4–8 s (`sim`, a replay of stack-sim's `m2_s3_r5/B_slow_1.npy`, a 74 s
window, laptop, one thread: 4.16 s of CPU). Of that, 2.7 s is full coherent demodulation of rungs 10 and 3 and
1.05 s coherent acquisition, both on audio holding a robust burst. In session, R5 never gates a decode pass, so every
pass of the plan runs on every window. That decode time sits between the burst's end and the reply, against a
0.5–2.5 s turnaround, and it is the root of the late-reply class (`turn_layer_4b_2026-11-10.md`).

## The change

`AdaptiveLink.receive(..., robust_only=True)` runs only the plan's robust rungs; the robust control scans, the
detected-ACK check and the later fallbacks are unchanged. The streaming receiver passes it on exactly two decodes:
the one scheduled at a robust detection's computed end, and a held train's re-decode at its announced end. Every
other decode, the window's ceiling decode included, keeps the full plan, so a coherent frame in a window with a false
robust detection is decoded at that ceiling: delayed, never lost.

Replayed on the same window: 3.98 s of CPU with the full plan, 0.54 s robust-only (7.4×).

## Falsifier, written before the flight

On stack-sim, `FRACTOR_TURN_LAYER=1`, the −6 dB 3 kB seeds 1–3 and the −2 dB 10 kB seeds 1–3 against campaign 11/12's
numbers on the same seeds. It fails if:
- any cell is undelivered;
- any both-keyed interval exceeds 0.5 s after CONNECT_ACK;
- the median span of the −6 dB cells exceeds 1.05× campaign 12's (702 s);
- the median decode latency after a burst's end, on decoded robust windows, does not fall.

## Result (stack-sim, campaign 13, `42c865e`, 05:49–06:54)

| cell | span | overlap > 0.5 s | earlier, same seed |
|---|---|---|---|
| −6 dB 3 kB, seeds 2 / 1 / 3 | 699 / 703 / 677 s | none | campaign 12: 702 / 700 / 705 s |
| −2 dB 10 kB, seed 1 | 574 s | none | campaign 10 L: 523 s |
| seed 2 | 758 s | 0.88 s at 84 s | campaign 10 L: 320 s |
| seed 3 | 311 s | none | campaign 10 L: 1183 s |

Decode latency after a burst's end on decoded robust windows (`window_close_mono − burst_end_mono`):

| | n | median | p90 |
|---|---|---|---|
| −6 dB, campaign 12 → 13 | 84 → 84 | 0.53 → 0.54 s | 0.60 → 0.68 s |
| −2 dB, campaign 10 → 13 | 21 → 18 | 0.72 → 0.69 s | 2.86 → 1.11 s |

**The falsifier fires as written, on two clauses.** Delivery and the −6 dB median (699 against 702 s) hold.
- **Latency does not fall at −6 dB.** There the typical robust window already decoded in ~0.5 s, so the skip has
  little to remove. The 4–8 s windows that motivated it are the tail, which falls at −2 dB (p90 2.86 → 1.11 s).
- **One 0.88 s overlap at −2 dB, seed 2.** A had mirrored onto rung 8 (BACKLOG 2d) and keyed a 33.3 s train while
  B, commanding rung 10, had no rung 8 in its plan. B's 29 s window ended at its ceiling with nothing, rule 5 had no
  detector to look with, and B's recovery KEEPALIVE overlapped the train's last 0.88 s. The same mirror pattern
  explains the seed's 758 s, where campaign 10 ran on rung 10 throughout (A's counters: 3 robust-only decodes in
  the session). Seed 3, which escaped it this time, ran 311 s against campaign 10's 1183 s.

Neither firing comes from the skip's own logic, but as written the falsifier fired: the owner's call.

## Slow coherent windows (owner "Go ahead with all")

The 8.7 s decode that stalled campaign 13's −2 dB seed-2 close was B's coherent DISCONNECT in a 190 s window. B's
ceiling was sized for A's possible 57 s rung-8 trains. Replayed (laptop, one thread, no profiler, the plan rungs 10
and 3): 5.1–5.5 s of CPU. Both passes fail, then gate 11's lead-list sweep re-decodes both rungs with alternate
equaliser leads. Only the turbo demodulator reads those leads, yet the sweep re-ran the whole acquisition front end
(detect, gate, acquire, fine CFO, SNR: ~1 s per call on 190 s of audio) on identical inputs.

`OTALink._gate_and_acquire` now remembers its last call (the buffer's identity, size and a strided content sum, plus
every argument; a hit returns copies). Decision-identical, since nothing it computes depends on the lead list: the
same window takes 4.0 s (1.3×), two repeats served from the memo. Test
`test_a_repeated_burst_receive_reuses_the_acquisition_and_decides_the_same`.

What remains is the window's length: acquisition is linear in the buffer, and a 166 s ceiling exists to cover a
57 s train hypothesis. Bounding the search to the expected reply instead of the whole buffer is a design question,
not built.
