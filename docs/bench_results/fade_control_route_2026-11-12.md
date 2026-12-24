# A responder that measures a robust path answers on the coherent anchor (2026-11-12)

Dated record; not edited after the fact. Owner 2026-11-12: "keep going", after
[`fade_rung_lock_2026-11-12.md`](fade_rung_lock_2026-11-12.md) left C2 (a decode ends the silence term) failing one
clause: the 1200 s blackout went from 3/16 delivered to 0/16. Protosim, `sim`.

## Why C2 loses the blackout's survivors, traced

`fade+6-to--18@10s-for1200s`, seed 12, the responder's inputs at each control key-down:

- **Shipped:** the silence term holds the responder's report 5–8 dB low, so the initiator's rung-6 data is not the
  rung the report commanded. The 2026-11-11 mirror rule (`hold_mirror_offarms_2026-11-11.md`) counts it as mirror
  evidence, the fallback stays armed, and lean control rides the short frame. At 826 s one such reply, on rung 5,
  lands. Five bytes of progress re-arm the 900 s hold, and the session outlives the blackout. On seeds 3 and the
  other twelve no reply lands and the hold expires at about 1010 s.
- **C2:** at 527 s the responder decodes the initiator's rung-6 data, measures −19 dB, and the term clears. Its
  report now commands rung 6, so the initiator's next rung-6 frame is obeyed. That is not mirror evidence, the silence
  run is zero, and `fade_fallback_rung` is `None`. `_control_rung` falls to its last case, the anchor: every
  KEEPALIVE from 527 s on keys rung 3, coherent and dead at −18 dB, while the responder's own measurement reads −16.4
  to −20.0 dB. No reply can land, and every seed's hold expires at 989–991 s.

C2 did not cause the defect; it exposed it. Control routing asks only whether a fallback is armed, never what this
end measured. The incumbents answer control in their most robust mode whatever the data rate (PACTOR's control
signals, ARDOP's 4FSK ACK/NAK, VARA's ACK frames; [prior art](../reference/prior_art_arq.md)).

## The change, C3

Lean control rides the short frame (A7 (a), owner gate 2026-09-26) also when this end's own in-session measurement
of the peer's last frame selects a robust rung (`not _rx_says_coherent()`), with no fallback armed. The baseline
copied: control in a mode the measured path carries. The cost: a responder whose measurement is near the
coherent/robust boundary keys the 4.16 s short frame instead of rung 3's, and the peer must be listening for it. It
is, while its own silence has armed the robust listen set (`_short_control_rx`), and the short-control last pass
covers the rest. Transmit side only; no wire change.

## Falsifier, written before the arms run

Arms: shipped (`c838c02`), C2 + C3 (what-if patches, the tree unchanged). Protosim, `--ack-model detected`,
16 seeds (seed0 1), the same 15 cells as `fade_rung_lock_2026-11-12`. The arm fails if:

- any cell delivers on fewer seeds than shipped, or violates an invariant;
- any cell's median delivery time exceeds 1.03× shipped;
- the existing −13 dB guard fails: on seeds 0–7 any seed moves under 100 B between 30 s and 610 s;
- the blast radius fails once it is built.

A pass goes to the owner as one proposal (C2 + C3); nothing merges before the gate.

## Result: the falsifier fires; C3 changes nothing measurable

`c2c3`, what-if patches on `df999b3`, `results/fade_rung_lock_2026-11-12/c2c3/`:

- **The guard fails.** On seeds 0–7 the bytes moved were 5, 216, 0, 108, 5, 545, 432, 648, which is C2's row; seed 2 moved 0 B.
- **The 1200 s blackout stays at 0/16.** C3 does act: from 527 s on seed 12 the responder's KEEPALIVEs key the short
  rung-7 frame instead of rung 3. But rung 7 loses 0.93 of its frames at −14 dB and all of them at −16 dB and
  below, so no reply lands, as on the anchor.
- **Everything else matches C2 within 1%:** fades to −18 0.763×, to −18 for 300 s 0.862×, to −6 0.897×, to −13
  0.956×, and the other nine cells identical, static −2 dB robust among them (16/16, 122.2 s).

At −18 dB no rung that lean control may key is heard. Gate 13 caps it at rung 7, because an uncapped k = 96
control rung stopped the link recovering (`c1_s2_control_is_pinned_to_the_anchor_2026-09-26.md`). On shipped, the
blackout's three survivors came from one reply on rung 5 that the responder's silence walk reached. C2 ends that walk
at the first decode. The cell measures luck inside the walk, not a designed path.

## The next variant is a dead end already

The remaining part of the original idea is that the mirror ignore the peer's capped control frames. That was tried on
2026-09-29 as "mirror DATA only", and it "broke S2 outright (in a fade the sender's traffic is control)"
(`rx_mirror_rung_2026-09-29.md`). That record also called the coupling "a pre-existing S2 property that needs a
gated design of its own, not a patch here". Since then six patches have reached the mirror and its releases
(`mirror_lock`, `mirror_release_refined`, `s2r8_strand`, R-deep, 2d, and these arms). Patching further against this
fixed matrix is fitting the simulator.

Not built: the deep-fade control path (the S2 mirror, gate 13's cap, the silence term) as one design, research first
against the incumbents. Their control is always in the most robust mode (PACTOR, ARDOP), the receiver commands the
rate from an honest report (VARA, Mercury), and none of them has a mirror.
