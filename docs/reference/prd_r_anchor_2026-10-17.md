# PRD — R-anchor: decode the anchor after its preamble, as the incumbents do

**Status: research and Step 0 done 2026-10-17 — the gate form failed both legs; the slot cap
(second form) is the proposal; owner gate open.**
Owner 2026-10-17: "look at incumbents, mainly Mercury, come back with either confirmed approach or
updated one". BACKLOG R-anchor. The measurement that opened it is
[`r_anchor_step0_2026-10-16.md`](../bench_results/r_anchor_step0_2026-10-16.md).

## 1. The problem, measured

In a deep robust session the rung-8 anchor pass is 87% of window-decode CPU (80 of 92 s at −15 dB@4k,
`passband-sim`, M2 Max). Each pass decodes every rung-8 slot that fits the window: 27 over a 40 s
window, about 0.14 s each. At −15 dB rung 8 (floor +1.0 dB) can decode none of them. 62% of the
anchor's CPU is establishment. Capping the pass at 2 slots in control and idle windows cut window CPU
45–60% (median 52%, 16 sessions) with every outcome unchanged, short of its own ≥ 50%-in-every-session
bar.

## 2. Research — the incumbents

[`prior_art_arq.md`](prior_art_arq.md) "Receive planes" (Mercury `e31b520`, source read):
* Mercury runs an always-on control decoder (DATAC16) beside the payload decoder on every audio
  chunk, idle or in session, and never caps it. When its idle search proved to be ~90% of receive CPU,
  they put each plane on its own thread.
* Its decoders demodulate only after sync. A window with no preamble costs the correlator. ARDOP's
  leader detection is the same shape.

So the always-on anchor is confirmed. The slot cap is not what the incumbents do; they gate the decode
on sync.

## 3. Solution — the updated approach

* **Keep the anchor pass in every receive plan** (owner gate 2026-09-14), as Mercury keeps its control
  plane.
* **Gate its decode on acquisition in control and idle windows.** Decode only when the shared coherent
  preamble is detected. This uses the existing CFAR gate (`OTALink.would_gate`, k = 30,
  `ACQ_GATE_K_RECOMMENDED`; [`prd_acquisition_gate.md`](prd_acquisition_gate.md)) on the anchor pass
  alone. A window with no coherent preamble pays the correlator; one with a preamble decodes as today,
  and the burst-length stop ends a single control frame after its first slot.
* **Copied:** Mercury and FreeDV's sync-gated decode, and ARDOP's leader detection. No improvement over
  them is claimed: this removes a cost they never had.

**Against the slot cap:** the cap still decodes 2 slots of silence a window and has no incumbent
behind it. The gate decodes none. But a fade can pull a real frame's CFAR ratio below k, which is why
the gate shipped idle-only: a real rung-0 frame at +14 dB on `moderate` once read 4.5 against 30. That
miss is what the falsifier measures.

**Cost:** receiver-only, no wire change, either end alone. A frame the gate misses is a lost DISCONNECT
or control frame, recovered by a retry or by the session's give-up.

## 4. Step 0 and its falsifier, written 2026-10-17 before the run

`scripts/run_r_anchor_step0.py`, `CAP_MODE=gate`, k = 30, arms `shipped` and `capped` (the gate),
paired on the same day:
1. **e2e** (`passband-sim`, the station's `StreamingReceiver`): robust sessions at −15 / −13 dB@4k and
   coherent sessions at +10 / +20 dB, seeds 1–2. Window-decode CPU falls ≥ 50% in every robust
   session, and every outcome (bit-exact, both done, key-downs) is unchanged.
2. **detect** (`passband-sim`, rung 8, the station's T/2 receiver, `good` and `moderate`, −2…+12 dB@4k
   in 2 dB steps, 256 blocks a cell on fresh seeds). Of the frames the ungated receiver decodes, the
   gate loses at most 1% in every cell at or above rung 8's floor (+1.0 dB) and at most 2% overall.

Protosim is not a leg: it does not model acquisition, so it cannot see a gate miss. If both hold, the
gate replaces the slot cap as the R-anchor proposal. If (2) fails, the record says by how much and on
which channel, and the slot cap stays the proposal, since it lost nothing measured.

## 5. Evidence log

* 2026-10-17, Step 0 run ([record](../bench_results/r_anchor_gate_2026-10-17.md), `passband-sim`). Both legs
  fail. (1) Deep-session window CPU rose 70–117%: the CFAR gate with its tone-subtraction escalation
  costs about as much as the decode on a 40 s window (11.3 / 10.1 s against 12.6 / 7.4 s, one window).
  (2) It loses up to 2.9% of real rung-8 frames above the floor on `moderate` (+2 dB), against a 1% bar.
  **The always-on anchor is confirmed; the gate is ruled out with this detector. The slot cap (second
  form, 45–60% less, outcomes unchanged) is the proposal to the owner.**
