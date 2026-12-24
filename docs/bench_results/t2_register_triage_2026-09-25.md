# T2 triage: 20 rows, not 15 — and three of them are wrong in the dangerous direction

**2026-09-25** · analysis of `scripts/tests/reachability.py`, no code changed · T2

T2 reads "4 `known_dead` + 11 `parked` reachability rows — decide each". The count is stale and
the work is smaller than it looks, but one part of it is not a decision at all.

## The count

**16 parked + 4 known_dead = 20**, against the 11 + 4 recorded. Parked has grown by five.

## Four are not decisions

`carrier_channel_sounding`, `pedestal_audit`, `protocol_simulator` and `wideband_channel_sounding`
are **instruments**, and each says so in its own `why`. CLAUDE.md's design discipline already
exempts instruments from gating; an instrument the deployable never calls is the correct and
permanent state, not a pending decision. They are only in the queue because `parked` is the
nearest available status. Giving them a distinct one — or saying "permanently parked: instrument"
in the rationale — removes four rows from T2 for free and stops them being re-litigated.

## Three are stale in the direction that matters

`split_baud_mary_payload`, `split_baud_payload_comb` and `split_baud_payload_f0` are all marked
`parked`, whose contract is *"must be dead AND carry a banner, so it cannot quietly come back
without a decision"*. They are not dead. Measured against `SplitBaudConfig`'s defaults on the
**shipped** ladder:

| rung | `payload_m` | `payload_f0` | `payload_tone_spacing` |
|---|---|---|---|
| default | None | None | None |
| 16/17/18 | None | None | None |
| **19** | **32** | **307.69** | **34.188** |
| **20** | **8** | **400.0** | **200.0** |
| **21** | **8** | **300.0** | **100.0** |

Rungs 19/20/21 have shipped on those values since 2026-09-23 (P6/P6b). Three capabilities the
register says the deployable cannot reach are in the default ladder.

## Why the guard did not catch it, which is the part worth keeping

Not negligence — a blind spot with a precise shape. `_probe_enabled` matches `leaf=<truthy>` as a
keyword, an annotated assignment, or an assignment to a name or attribute. The per-rung values are
none of those: they live in **string-keyed spec dicts** (`modem/split_baud.py:561, 580, 584`,
`"payload_m": 32`), selected by name from outside and applied at `:618` by
`payload_m=spec.get("payload_m", cfg.payload_m)`. A dict entry is not a keyword binding, and the
one place that *does* bind it as a keyword is `modem/split_baud.py` itself — the rows' own
`defined_in`, which the closure excludes by design, correctly, since defining a capability is not
reaching it.

So the register is internally consistent and externally wrong: **a capability configured by a
string-keyed table inside its own module, and selected by name from outside, is invisible to the
`enabled` probe.** That is the same failure this repo has recorded three times in another form —
a guard is only as good as what it is pointed at, and this one is pointed at a binding pattern the
code does not use.

It matters more than a stale row. A `parked` row is a claim that a capability is *unreachable*,
and an unreachable capability is exempt from the evidence a shipped one needs. Three rungs with
real-path decodes have been riding capabilities the register says are parked.

## Recommendation

1. **Re-point the three rows** at something the deployable actually does — the simplest honest
   probe is `constructed` against the spec names the ladder selects, or a `call` on the
   `SplitBaudLink` path the rungs take. Then set the status the evidence supports, which is
   `required` (`DEFAULT_LADDER` is not optional).
2. **Teach `_probe_enabled` to see dict-literal string keys.** One clause, and it closes the class
   rather than the instance. Without it the next config-table capability parks itself the same way.
3. **Give the four instruments a status of their own**, so T2 stops carrying them.

That leaves **13 genuine decisions**, which is a different-sized job from 20 and a much smaller
one than the row implies. None of the three above is among them: they are defect fixes restoring
existing intent, not gates.

Not applied here — a full-suite run was in flight against the committed tree and editing the
register mid-run would have invalidated it.

---

## Follow-up 2026-09-26 — recommendation 2 taken; 1 and 3 still stand

**Recommendation 2 is done and it did NOT fix the three rows.** `_probe_enabled` now counts a
dict-literal string key as a binding, which closes the class the blind spot belongs to: a
capability configured by a config table in a module *other* than its own can no longer park
itself by accident. Swept across the whole closure, exactly one non-defining case exists today —
`idle_edge_span` at `scripts/stations/station_v0_03.py:1318` — and it was already green by
another probe, so the clause changes no status. It is insurance against the next instance, not a
repair of this one.

**Why it could not repair this one, confirmed by the same sweep.** The three
`split_baud_*payload*` leaves appear as dict keys in `modem/split_baud.py` and **nowhere else**
in the closure (`:561/562`, `:580/581`, `:584/585`). That module is their own `defined_in`, and
the exclusion is correct — defining a capability is not reaching it. So no clause added to
`_probe_enabled` can ever see them; the leaf itself is what is wrong.

**Recommendation 1 is left to the owner, as this doc already said, and here is the choice
sharpened.** The shipped ladder resolves these values into `DEFAULT_LADDER[19/20/21]
.robust_config` at import, so the fact is not in doubt — the question is only what a *static*
register may assert about it. Three options, none free:

1. **Re-point all three at `modem.split_baud.rung_config` as a `call`**, used in
   `arq/rate_control.py`. True, static, and it collapses three distinct capabilities into one
   claim about the function that resolves them — the fields stop being separately tracked.
2. **A new `configured` probe that reads `DEFAULT_LADDER` at runtime.** Exact and per-field, and
   it gives up the register's static-AST property: today the register needs no imports and
   cannot be fooled by runtime state, which is a large part of why it is trustworthy.
3. **Leave them `parked` with the contradiction recorded**, which is the status quo, and is the
   only option where a row that says "unreachable" continues to be false.

The row's own standing note — *a WRONG green here is worse than a known-wrong row* — argues
against 2 being done casually and against 3 being left indefinitely. Option 1 is the smallest
true statement available.
