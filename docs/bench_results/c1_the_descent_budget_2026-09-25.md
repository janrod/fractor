# C1: the in-session descent into the robust family does not exist — measured, and not only under a fade

**2026-09-25** · `sim` (`arq/protosim.py` at `d709756` plus the uncommitted S0 instrument,
`protosim_rung_dependent_loss_2026-09-25.md`) · C1 PRD falsifiers **F2/F5**,
`docs/reference/prd_c1_fade_cliff_trigger.md`. No production code touched.

## The claim, and why this version of it is trustworthy

An earlier note this week claimed "the selector never reaches for a robust rung" and was
**retracted**, correctly: every hardware session had run with a ladder the station itself had
filtered down to `[8…0]`, so there was no robust rung to reach for and the observation was
empty (`c1_fade_cliff_measured_2026-09-25.md`, corrected in `d709756`).

This re-establishes it with the objection removed. The ladder here holds all fifteen rungs,
**`p_loss = 0`** — no modelled loss of any kind, `loss_model.active = False`,
`frames_isi_erased = 0` in every run — and the FER surface prices rungs **16/17/18 at FER
0.000 at −6 dB** while the whole coherent family is below its floor there. A rung that
delivers is present, priced, and in the ladder.

## What happens

Four arms, 8 seeds each, `p_loss = 0` throughout, one variable at a time. `robust_control` is
the robust-**establishment** capability (`--robust-establish`), included because the first
control I ran confounded it with the channel and with payload size and could attribute nothing.

| arm | complete | gave up | rungs ever used | robust rung reached | key-downs |
|---|---|---|---|---|---|
| `fade+6→−6@10s`, robust_control **off** (shipped) | 0/8 | 8/8 | 7, 8 | **0/8** | 16 |
| `fade+6→−6@10s`, robust_control **on** | 0/8 | 8/8 | 7, 8 | **0/8** | 16 |
| `static−15`, robust_control **on** | 8/8 | 0/8 | 8, 16, 17, 18 | 8/8 | 110 |
| `static−15`, robust_control **off** | 0/8 | 8/8 | **8 only** | **0/8** | 7 |

**The in-session rate controller reaches a robust rung in none of the four arms.** The single
arm that gets there does so through `engage_robust_establishment()`, which the station gates on
`sess.state is TurnState.CONNECTING` (`station_v0_03.py:502`) — it is a CONNECT-time fallback
and by construction cannot fire once a session is up. Protosim carries **the same gate at
`arq/protosim.py:733`**, so the sim is faithful on exactly the mechanism under test rather than
modelling its own version of it — which is the property that makes this a result about the
deployable and not about the simulator. That is why turning it on does nothing
for the fade: by the time the fade arrives the session is established and the gate is shut.

The fourth arm is the one that settles it. The channel is **−15 dB from t = 0 and stays there**,
where the surface prices **rung 17 and rung 18 at FER 0.000** (rung 16 is 0.525 there, 4 dB under
its own floor, and is not the refuge — the `robust_control` arm merely passes through it on the
way down). The session still gives up after 7 key-downs having used **rung 8 and nothing else**.
No fade, no dynamics, no loss model — and no descent, with two error-free rungs sitting in its
own ladder.

## Why: the budget, not the clamp — confirming the PRD's own arithmetic

**This half is the PRD's prediction, not a new discovery.** §0.5 derived it analytically from a
code trace before any of these runs: *"7 × 0.5 = 3.5 dB of descent against the ≥ 11 dB the
handoff needs from +12 … roughly 3× too slow for its own give-up budget."* The runs above
reproduce that consequence end-to-end across four arms, which is what **F0** asked for. What is
new here is the *scope*: the shortfall is not a property of fades. It holds with no fade at all.

The only in-session mechanism that can move the ladder down when nothing decodes is
`AdaptiveLink.observe_silence` (`arq/link.py:772`) — Mercury's element 1, and it **does exist**
(the retracted note claimed it did not). A fade's signature is silence, so it steps the
reported SNR down bang-bang, one step per silent window:

* `olla_step_db = 0.5` — one step per silent window (`rate_control.py:674`)
* bound `2.0 × olla_max_offset_db` = **20 dB** (`link.py:785`)
* `max_burst_retries = 6`, give up at `retries > 6` → **7 windows** (`turn.py:286`, `turn.py:1533`)

    7 windows × 0.5 dB = **3.5 dB of downward authority before the session dies**

Against a 20 dB bound it never approaches, and an **11.0 dB** gap from rung 8's floor (0.0) to
rung 16/19 (−11.0). The nearest robust rung, 20, is 2.0 dB down and is the only one 3.5 dB can
even in principle reach — and only from a report already sitting at rung 8's floor, which the
fade arm is not (it starts at +6). **The authority is there; the session does not live long
enough to spend it.** That is the whole of C1's in-session half, and it is arithmetic rather
than a hypothesis.

Two things follow that the PRD should absorb. The step size and the give-up budget are a
**single coupled parameter** — raising N (S1) without also widening the budget, or vice versa,
moves nothing. And Agent-measured: `sess.retries` is not reset when CONNECT_ACK opens the
session, so CONNECT retries eat the same budget and the real figure is often **fewer than 7
windows** (`protosim_rung_dependent_loss_2026-09-25.md` §5(a)).

## Against the falsifiers as written

* **F0** — "reproduce §0.5's 3.5 dB of descent before give-up." **Reproduced**, and the analysis
  stands; the code is what the PRD says it is.
* **F2** — "the benefit exists only if the loss is rung-dependent." Held: the rung-dependent arm
  is 0/8 against the rung-independent arm's 2/8, Fisher p ≈ 0.47 — no difference, because
  nothing selects the spared rung either way.
* **F5** — "does the ladder descend when robust rungs are available?" **No**, 0/8 in three arms.
  F5 was specified as a *hardware* test; the hardware attempt did not answer it
  (`f5_crossfs_on_radios_2026-09-25.md`) and this is the `sim` answer, which is stronger on this
  particular question because it can hold the channel fixed.
* **The falsifier that did not fire, and mattered most:** if `static−15` with `robust_control`
  off had reached rung 16, the diagnosis would have been dynamics-only — a fade-detection
  problem — and the budget arithmetic would be beside the point. It did not. A channel that is
  deep from t = 0 and never moves also fails to descend, so this is not about detecting *change*.

## What is new here, beyond the PRD

1. The shortfall is **not fade-specific**. `static−15`, no dynamics at all, still never descends.
2. `robust_control` is **not** the missing piece: on the fade it is 0/8 with it on and 0/8 with
   it off. Its gate is `TurnState.CONNECTING`, so it is structurally unable to help in session.
3. Therefore the single arm in which a robust rung is ever used reaches it at **CONNECT time**,
   not by descending — which means the project currently has *no* in-session path into the
   robust half of its own ladder, under any condition tested.

## What this does NOT establish

`sim` only. It says nothing about whether 3.5 dB is the binding constraint **on a real path** —
the hardware attempt at the same question is in `f5_crossfs_on_radios_2026-09-25.md`, and it
failed to answer it for an unrelated reason (the bench moved 3.7 dB between the reference
sessions and the re-run). It does not price a fix: N, the budget and the step are three coupled
numbers and choosing them is the S1 design gate, not this measurement.
