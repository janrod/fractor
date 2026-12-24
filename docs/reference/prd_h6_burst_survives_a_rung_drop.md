# H6 — solution on paper: a burst built before a rung drop

**Status: Built** — fixed 2026-09-25 (`7aeb7ba`) as a re-cut; see `CLAUDE.md` H6 in `archive/CLAUDE_md_2026-10-06.md`.

**Gate taken 2026-09-25** (owner) as C1's prerequisite. **SHIPPED 2026-09-25 (`7aeb7ba`).**
The text below is the *Solution* step as written before the code; it is kept for the reasoning,
and one thing in it changed on contact.

**What shipped differs from what this page proposed.** The row and this page both said *trim*
the burst. The implementation **re-cuts** it, because shortening a burst moves the flags on
every kept frame and not just `burst_len`: `end_of_turn` is the turn handoff,
`more_fragments` / `more_queued` derive from `remaining_after`, and `stream_complete` rides only
the frame carrying the final chunk — which a trim can discard while leaving the marker behind.
`refit_for_rung` runs at all three key sites and re-enters `_build_burst` with an explicit cap,
rolling back the abandoned build's `_sent` and `_max_sent_abs` (a high-water `max()`, so
`_build_burst` records its pre-commit value; an inflated mark widens the window in which the
stale-ack guard credits a chunk that never flew). Both `xfail(strict=True)` repros went XPASS
and are now positive regression tests in
`arq/tests/test_burst_refit_on_a_late_rung_drop.py`; protosim `h6-static0` is 16/16 complete
with 0 invariant violations, against 15 of 16 seeds raising before.

## The hole, restated from the code

`TurnSession` builds an action on one turn and `AdaptiveLink.transmit` keys it on the next.
`turn_once` (`arq/link.py:1570-1580`) runs `on_peer_report` at the top of the *next* turn, so
`tx_rung` can move between build and key. If it moves to a rung with a smaller
`max_burst_frames`, `transmit` refuses (`arq/link.py:955`) and the exception escapes into the
session loop. Three call sites key an action this way: `arq/wallclock_sim.py:1109`,
`scripts/stations/station_v0_03.py:662` and `:1498`.

Refusing is right. The question is only what should have happened instead.

## Why "truncate the burst in `transmit`" is wrong — three things, each checked

1. **The session has already committed the bookkeeping.** `_sent` and `_max_sent_abs` are set
   at BUILD time (`arq/turn.py:1355`, `:1361`), so keying fewer frames than were built leaves
   the session believing the whole burst flew. That is the failure the row's own docstring
   names, and it is not hypothetical: `_max_sent_abs` is the stale-ack guard's
   `in_flight_bound` (`:1877`), so an inflated value makes the guard accept an ack for a chunk
   that never went out.
2. **`burst_len` is a wire field stamped at build.** `announced = n if n <= 0x1F else 0`
   (`arq/turn.py:1291`) goes into every frame of the burst. Key 1 of 3 and the receiver is told
   3, which is what it sizes its slot count and listen ceiling from. A truncation that does not
   restamp is a lie on the wire; one that does restamp is re-serialising the burst, i.e. a
   rebuild in all but name.
3. **`_max_sent_abs` is a high-water mark, not a counter.** It is written through `max()`, so it
   cannot simply be lowered when frames are pulled back — only the frames above the kept set and
   never sent in an earlier turn may be discounted, and that needs the pre-build value, which is
   not retained.

`transmit` stamping COPIES (`arq/link.py:966`, `replace(f, rate_idx=rung)`) means the transmitter
already cannot write back into the session's record — deliberately, an aliasing fix. So the
truncation cannot be made to "just work" from inside `transmit` either.

## Two designs

**A — re-cut at the key boundary (recommended).** Before keying, compare
`len(action.frames)` against `link.tx_max_burst_frames`. If the cap shrank, discard the built
action and re-enter the build path rather than trimming it. `rechunk` already carries the
machinery: it records the desired `k`/cap and re-applies "the moment `_sent` next clears … and
again just before it builds a burst" (`arq/turn.py:660`), and `_max_frames` (`:1185`) already
bounds the burst by the rung's own capacity for exactly this reason. So the rebuild produces a
correctly-sized, correctly-announced burst with one set of bookkeeping, and the three wrinkles
above never arise.

What it still owes: the abandoned build must be rolled back — `_sent` cleared, `_max_sent_abs`
restored to its pre-build value (so it needs saving), and `_data_cache` entries for chunks that
never flew left reusable. That is the whole of the work and it is confined to `TurnSession`.

**B — key the head, re-queue the tail.** Closer to the row's wording, but it needs a restamped
`burst_len`, a partial `_sent`, and a `_max_sent_abs` lowered by exactly the tail — i.e. all
three wrinkles solved individually, at the transmitter, across an aliasing boundary the code
deliberately closed. More moving parts for the same outcome.

**Recommendation: A.** B's advantage — the one frame still flies this turn instead of next — is
worth one key-down, against a materially larger surface for the kind of bookkeeping bug that
takes a campaign to find.

## Falsifier, written before the code

* The two `xfail(strict=True)` in `arq/tests/test_burst_survives_a_late_rung_drop.py` must flip
  to passing, and the file is deleted rather than edited (its docstring says so).
* **The no-mid-rungs control must stay green**: the identical 0 dB session with rung 19 filtered
  out of `session_rungs()` completes today, and must still complete.
* Delivered bytes on the protosim default matrix must not fall. A re-cut costs a turn; if it
  costs goodput at the 15/16 seeds that currently raise H6, the trade is not obviously right and
  the design goes back.
* **A stale-ack regression test**: after a rebuild, an ack for a chunk that was built-then-
  abandoned must be rejected. That is wrinkle 3 made executable, and it is the one nothing
  currently covers.

## Not proposed

Retargeting upward to a rung that can carry the burst — it keys at a rate the path has just been
measured not to support. Silent truncation — wrinkles 1 and 2. Both are in the row's docstring
already and neither is revisited here.
