# Station identification — the sounding harness has never identified, and that is an owner call

**Status: OWNER GATE TAKEN 2026-09-24 — option A for the sounding harness, option C for the
deployable; the deployable's form settled 2026-09-27 as C-cw (a CW ID, no wire change).**
**Both halves implemented**: the harness 2026-09-26, the deployable 2026-09-27. See
"Implementation status" at the end.

The reason option B was refused is the one that matters for anyone revisiting this: the
sounding payload is `rng.integers(0, 2, k)` seeded on `(PAYLOAD_SEED, rung, index)` and the
receiver scores a decode by matching those exact bits, so putting a callsign inside it would
invalidate every comparison against the existing 63-session corpus. The data waveform stays
untouched.

Raised 2026-09-23.

## The finding

`scripts/run_active_sounding.py` — the harness that has keyed every channel-sounding
flight in this campaign — **puts no callsign in the emission at all.**

* Its payload is `frame_bits()`: `np.random.default_rng((PAYLOAD_SEED, rung, index))`,
  pseudorandom bits chosen so two rungs never transmit the same pattern. Reproducibility
  is the whole point of that construction, and it leaves no room for identification.
* It imports `radio.station_env` only for rig configuration — port, device, model. The
  callsign is available there and is never read.
* There is no periodic identification timer anywhere in the repo.

That covers **63 keyed sessions** in `results/active_sounding/`, including sessions of
4–11 minutes wall with 3–5 minutes keyed.

The deployable station is in a better but still incomplete position. `station_v0_03.py`
threads the callsign onto the wire in frame v4's CONNECT/CONNECT_ACK payload (WS6.7), so a
*session* identifies at connect, and the **default** message is
`CQ CQ DE {callsign} FRACTOR V0.03`. But that default applies only when `--message` is
absent, so any run that passes a message transmits with the callsign in the CONNECT
handshake alone, and nothing re-identifies during a long exchange.

## Why this is the owner's call and not mine

**Stating the mechanism is not a ruling on the law.** This repo has the scar: the −26 dB
width was measured twice and dismissed twice because a Japan-only answer was written with
no jurisdiction attached (`compliance-claims-need-a-jurisdiction`). The same discipline
applies here in reverse — I can establish what the code does and does not transmit; I
cannot establish what JA rules require of a data emission, whether the CONNECT-payload
callsign satisfies it, or whether a sounding flight is "communication" for the purpose of
the identification rule. The station's own `--help` text already asserts *"JA rules
require identification"*, so the project believes the requirement exists; what it has
never done is check the harness against it.

**The owner holds the licence.** This is JA1CALL's callsign and JA1CALL's exposure.

## Prior art (the Research step)

`prior_art_arq.md` and A8 already carry the relevant answer: **ARDOP sends a
FEC-protected ID frame every 600 s.** That is the incumbent baseline — a separate,
periodic, robustly-coded identification transmission, not a field inside the data frame.
PACTOR identifies in its connect handshake. Neither relies on the data payload.

## Options, with their costs

| option | touches the waveform? | cost | notes |
|---|---|---|---|
| **A. CW identifier keyed before/after each session** | No — separate emission | low | Standard practice for digital stations; needs a CW keyer path and adds a few seconds per session. Does not disturb `frame_bits`' reproducibility contract, which is what makes the decode comparison valid. |
| **B. Callsign in the sounding payload** | Yes | medium | Breaks reproducibility: `frame_bits` is compared bit-for-bit at the receiver to score a decode, so changing it invalidates comparison with the existing 63-session corpus. |
| **C. Periodic ID frame, ARDOP-style** | New emission | medium | The closest copy of the proven baseline, and the right answer for the *deployable*. Overkill for a 4-minute sounding flight. |
| **D. Leave as-is** | — | zero | Only defensible if the owner establishes that the rules do not bite here. |

**Recommendation: A for the sounding harness, C for the deployable station**, and either
way `--message` should stop being able to remove the callsign from the station's default
identification. A is the one that costs nothing architecturally: the sounding payload
must stay bit-reproducible for the decode comparison to mean anything, and a separate CW
ID sidesteps that entirely.

## Falsifier

If the owner establishes that the CONNECT-payload callsign (station) satisfies the
requirement and that sounding flights do not trigger it, this row closes with no work.
That is a legal determination, not a measurement, which is exactly why it is gated.

## The other half of A8

Listen-before-talk remains absent: no busy detector gates any transmit path, while the
campaign keys 25–170 s bursts on shared HF. Mercury has the sensor and no gate and names
its own position — *"the sensor but not the reflex"*. ARDOP's design transfers directly:
gate the CALL/retry/CQ only, never in-session data, and pass a `channel_busy` callback so
the FSM stays modem-agnostic. Distinct from `whiten_qrm`, which protects us from a
neighbour rather than the neighbour from us. Tonight's flights were preceded by the
operator listening on the frequency by ear, which is a human gate, not a system one.

## Implementation status (2026-09-26)

### Option A — the sounding harness: built

`scripts/run_active_sounding.py` now keys a CW identifier, `DE <CALL>`, built by
`radio/station_id.py`. Every requirement the gate implied, and where it is held:

* **Same keying path and interlock as the data.** `key_station_id` reads the dial back from
  the rig at the moment of keying, runs `radio.band_plan.check_transmit` on that value with
  the ID's own width, and keys through `_key_and_play` — the helper every data block uses, so
  PTT, the watchdog and the never-raising `_unkey` are shared. The ID is also checked against
  the requested dial before any radio is opened, like the data.
* **Refuses without a callsign.** `--callsign`, else `$FRACTOR_CALLSIGN`, else `.env` (the
  `radio/station_env.py` precedence). No callsign, or the `N0CALL` placeholder, is exit 9
  before a radio is opened — on the session path and on `--preflight-only` and
  `--antenna-check`, which also key. `--no-tx` keys nothing and only warns.
* **The data is untouched.** The ID decision reads only a block's length; scaling and keying
  are as before, the manifest's `blocks` list is unchanged, and the IDs are recorded in a new
  `station_id` section. Tested: a whole session under a virtual clock keys data audio
  sample-identical to the pre-ID computation and identical across two callsigns, and a pinned
  SHA-256 over `frame_bits` holds the payload to the corpus bits.

Choices this PRD left open, each taken conservatively:

| choice | taken | why |
|---|---|---|
| position | before the first block (after the receiver lead-in, so the fan-out records it) and after the last | the PRD's "before/after each session" |
| interval | **also** before any block that would otherwise end more than 600 s after the last ID started | ARDOP's figure, named here for the deployable; costs ~5.6 s per 10 min and keeps a 30-min session from running 25 min unidentified. A block longer than 600 s is refused |
| block length used by the look-ahead | the rendered audio plus 1 s slack, not the plan's `keyed_s` | the plan prices rung 0 at 0.44 s against 0.85 s rendered (the keying bracket) — the "`frame_airtime_s` is a PRICE" trap |
| on abort | no closing ID | Ctrl-C means stop transmitting |
| text / speed | `DE <CALL>`, 20 WPM, 5 ms raised-cosine edges | 99% OBW ~100 Hz measured (hard keying ~175 Hz) |
| tone / level | the modem's 1500 Hz carrier, at `--tx-peak` | inside the passband the data already occupies, so its band-plan check is no looser than the data's |

Not established by any of this, and still the licensee's: whether a tone keyed through an SSB
transmitter in PKTUSB is an emission this station's licence covers, and whether this text and
schedule satisfy a given jurisdiction's identification rule.

### Option C — the deployable: built 2026-09-27 as C-cw

*Superseded 2026-09-27: this section held the frame-vs-CW question (all eight `FrameType`
codepoints are in use, so an ID frame is a wire change). The owner took **C-cw** —
`docs/devlog.md` "Owner gates taken 2026-09-27" item 4: a CW ID in the station, no wire change,
~5.6 s per 600 s, keyed only while the station holds the turn; the station refuses to key as
`N0CALL`, and `--message` can no longer drop the callsign.*

`scripts/stations/station_v0_03.py` (`StationId`), on `radio/station_id.py`'s renderer and
`IdTimer`. Every requirement, and where it is held (`scripts/tests/test_station_cw_id.py`):

| requirement | how |
|---|---|
| cadence | the first key-down **anchors** the 600 s interval (`IdTimer.anchor`) — it is a CONNECT or CONNECT_ACK whose frame-v4 payload carries the callsign, and the most fragile receive in the protocol. A later key-down that would end past the interval carries the ID. A session that keyed ends with a **closing ID**. This is the US 97.119(a) shape ("at the end of each communication, and at least every 10 minutes during it") and ARDOP's 600 s — named as the pattern copied, not as a ruling |
| only while holding the turn | the ID rides **in front of the burst, in the same PTT key-down** (`[ID][0.25 s][burst]`), so it keys only where that burst was already allowed to: the FSM's LBT gate and the preflight band-plan interlock on the read-back dial approved the key-down it rides with. Never after a burst: a peer that decodes `end_of_turn` keys its reply over the rest of the ID. The closing ID keys after the loop, when no reply is owed, on a dial **read back at that moment** where the rig can report one; a forbidden or unreadable dial keys nothing. It is not LBT-gated: A8's scope is the opening CONNECT and its retries, never the session's own traffic |
| refuse without a callsign | `main()` returns exit 2 before anything is opened when the callsign is empty, a placeholder (`N0CALL`) or unsendable; `live()` refuses again before building a link (for callers that reach it directly). `--dry-run` only notes it |
| no flag drops it | no option names it and the interval is a module constant, not a flag (an interval flag set to a day would be a disable switch). `--message` still defaults to text carrying the callsign, but identification no longer depends on it |
| level and emission | the ID is rendered at the burst's own peak (the closing ID at the last key-down's keyed peak), so its PEP is the data's; 1500 Hz, the coherent carrier, inside the passband the data already occupies; checked with its own 99% width at preflight |
| watchdog | the PTT bound counts one ID + gap inside the 1.5×: 36.3 s on the default ladder for `JA1CALL`, from 27.5 |

**The peer's receiver had to change, and that was not anticipated.** The falsifier written before
the sweep fired on the first trial: a full-level CW tone anywhere in a decode span — before a
burst or after it — made rung 8 decode 0 times, because a keyed tone is a perfect Schmidl-Cox
plateau. The receiver now excises the tone and trims a window that opens on an ID
(`excise_cw_tone`, `AdaptiveLink.pre_receive`), and its streaming ceiling waits one peer ID
longer only when the window opened on one (`StreamingReceiver.ceiling_extension`). Both find
the ID by the keying pattern of `DE <peer call>`, not by its tone: tone-only detection zeroed
an unscrambled padded frame's 1500 Hz carrier and broke the dry run (corrected 2026-09-28,
`docs/bench_results/station_id_tolerance_2026-09-27.md`). Result, 24
paired seeds, `passband-sim`: rung 8 decodes **21/24 behind the ID against 20/24 without it at
+3 dB@4k and 21 against 22 at +10** (one discordant pair each way); rung 16 is significantly
better behind the ID; the excision changes no decode on a window without an ID; a reply after an
ID window resolves 0.1–0.6 s later. Full table, costs and limits:
`docs/bench_results/station_id_tolerance_2026-09-27.md`.

**Costs, stated.** ~5.84 s of airtime per 600 s of session for `JA1CALL` (~1%); ~5.6 s more at
the end of every session that keyed; the peer spends more receive CPU on an ID window (several
speculative decodes on Morse gaps); `--legacy-rx` widens every in-session window by one peer
ID. **Not established**: any rung other than 8 and 16 through the chain, a real receiver, and
whether this text and schedule satisfy a given jurisdiction's rule, which stays the licensee's.
