# W-slot A against B: B wins; six receiver defects found on the way (stack-sim + protosim, 2026-11-09)

Dated record; not edited after the fact. Evidence classes `stack-sim` (three machines, AWGN, the two arms run side by
side on the same medium seed) and `sim` (protosim). The PRD's Step 1 ([PRD](../reference/prd_turn_slots_2026-11-08.md)
§3, "Step 1 as built", falsifiers written before the runs).

**The arms.** B (`FRACTOR_REPLY_PROBES=1`): shipped frame lengths, and a receiver that probes each reply window at
start + the known length of every reply shape the peer may key (`AdaptiveLink.reply_shapes_s`), replacing the first
build's 4.5 s constant and back-off. A (`FRACTOR_TURN_SLOTS=1` on top): robust DATA fills its slot (rungs 4/8/9 15 s,
5/7 30 s, 6/14 60 s; L96 on 7/8/9) and lean control keys its rung's slot (rung 5 30 s, rung 6 60 s); the short
control frame, CONNECT tiers and detected ACK as shipped.

## Result

protosim, 16 seeds, the station's ACK model (A over B):

| cell | B bps | A bps | A/B | A won/lost |
|---|---|---|---|---|
| fade to −18 dB (300 s, 600 s, 10 s) | 147–207 | 195–310 | 1.33–1.50 | 16/0 |
| fade to −13 | 173 | 190 | 1.10 | 14/2 |
| fade to 0 | 226 | 256 | 1.13 | 9/4 |
| fade to −6 | 226 | 219 | **0.97** | 6/10 |
| static −15 (robust) | 3.08 | 1.85 | **0.60** | 0/16 |
| coherent cells (+12, +4, loss, drift, h6) | | | 1.00 | |

A fires its Step 1 falsifier: below 1.10× on a robust cell (static −15) and below 0.98× on another (fade −6). The −15
loss is a selector interaction, not the slot itself: A's rung 5 carries 0.6 B/s instead of 0.06, so the 14→5
crossover moves up a dB, and the noisy report lands on rung 5 where B flies rung 14 below its floor and wins
(the known WS-C weakness: the price under-values a rung near its floor).

stack-sim, A and B side by side (receiver as of each row's commit; within a pair both arms run one commit):

| scenario | B | A | A/B |
|---|---|---|---|
| static +12, 30 kB | 2130, 2084 bps | 2038, 2122 bps | ≈1.0 (coherent: no slots) |
| static −2, 10 kB | 531, 636 s | 1247, 1173 s | **0.43, 0.54** |
| static −6, 3 kB | 951, 1049 s | not delivered in 30 min, twice | **A fails** |
| ramp +12 → −6 → +12, 30 kB, before the mirror fix | 782 s (a 12.3 s collision) | 417 s | 1.9 |
| ramp, with the mirror fix (`f5beeb5`) | 335, 558 s, no collision over 0.5 s | 797, 750 s | **0.42, 0.74** |

A loses wherever a session runs robust. Its slot-filled frames carry larger k at about 1 dB above the floor (rung 8
at k 2116, rung 9 at k 1058), so more are lost, each loss costs a whole slot, and its lean control keys 15–30 s
slots where B keys a 2.5 s detected ACK or a 4.2 s short frame. Its one ramp win came from a B defect both arms
carried (below), fixed the same day. A's rung-5 block (k 232) is also rung 5's CONNECT tier: a responder decoded that
CONNECT and did not answer, so A's −6 dB sessions fell to the 84 s rung-6 tier (~200 s to establish). That is a
defect of this build, not of slots; it inflates A's −6 dB numbers and does not touch −2 dB.

**Verdict: B.** The PRD's argument for A was determinism. Every Fractor reply shape already has a constant length both
ends compute, so B gets the same determinism without padding. The data-slot idea (rungs 4/5/6 carrying 1 B a frame)
won the deep fades in protosim (1.33–1.50×) and is worth keeping as a ladder question, not a turn-geometry one.

## Receiver defects found and fixed on the way (each a commit with a test)

| commit | defect | how it showed |
|---|---|---|
| `fca9407` | reply probes used a guessed 4.5 s span and back-off; ~10% cost at +12 dB | B replaces it with exact shape ends |
| `61b95e6` | a latched carrier that never dropped waited for the plan's longest key-down (rung 6's 45.8 s) | −2 dB rung-10 windows ran to 45.8 s |
| `37a2fcd` | coherent bursts whose carrier dropped mid-burst were not ended by their announced length | windows holding 5/5 frames ran to 39–56 s |
| `c69acee` | the noise gap reached into a receiver's own half-duplex mute (digital zeros) | a −2 dB rung-10 burst reported +16.8 dB; peer commanded to rung 12; link silent for minutes |
| `300087d` | a scheduled robust-burst decode suppressed the detected-ACK probe | a 2.5 s ACK held a window to 35.5 s; the peer's recovery keyed into the next frame |
| `f5beeb5` | the in-session listen floor ignored the mirror rung | an 18.2 s mirror KEEPALIVE outlasted a 5.1 s window; 12.3 s collision; ramp 782 → 335 s |

B against the first build (the hotfix, last night, one run each): +12 dB at or above it (2084–2130 against 1802 bps);
−2 dB level (531, 636 s against 500 s); −6 dB slower (951, 1049 s against 746 s), with 4.5 s collisions where a
detected ACK began 0.1 s after the sender's key-up, inside its receiver's mute; ramp faster (335, 558 s against
469 s).

## Open, for the owner

1. **Delete A's slot code** (the loser, per the 2026-11-08 gate); keep the data-slot question for rungs 4/5/6 as a
   ladder item.
2. **B default-on**: on these runs it beats the shipped receiver everywhere measured; −6 dB still has the ACK-in-mute
   collision (next item).
3. **Reply inside the sender's mute**: a detected ACK keyed 0.1 s after the sender's audio ended (stack-sim's
   output latency; on air the IC-7300 releases in 0.30 s, the FTX-1F 0.53 s). Either the replier waits the peer's
   declared turnaround or the ACK search reaches back past the window start.
4. **Rate slew**: one report 19 dB high commanded rung 10 → 12 in one step; the incumbents step up one level a turn.
5. **Recovery ceilings** sized for rung 6's 84 s frame after two silent windows (86–102 s windows at −2 / −6 dB).
6. **Teardown at depth**: DISCONNECT on the anchor (floor +1 dB) at −6 dB took several ceilings.

**Correction, same day.** A was a bundle: slot-filled DATA, P11's L96 preamble on rungs 7/8/9, lean control padded to
slots, and the rung-5 CONNECT collision. Its −2 dB frame losses (B decoded 45 of 71 of A's DATA frames, against 62 of
73 of B's) are as consistent with half the preamble at ~1 dB above the floor as with the larger k. The verdict is
"this bundle loses", not "slots lose"; the derived geometry is measured unbundled (PRD Step 1b).
