# The daily focus review — run at the end of every workday

**What it is.** A fixed prompt that re-aligns the work with the alpha at the end of each day. The owner asked for it in
the engineering review of 2026-10-21. That review found the spine had not moved in three days while the deep-regime
work did, and nothing had said so. Run it as `/focus` (a local skill pointing here), or paste the prompt below. The
review reports in the reply, as text and tables. It edits only the docs its checks find stale, and it records one
devlog line.

## The prompt

> Run the Fractor daily focus review (`docs/reference/focus_review.md`). Investigate before asking; report in text.
>
> 1. **What happened today.** `git log --since=<last focus review, else 24 h> --oneline`, the uncommitted tree
>    (`git status --short`), unpushed commits, background jobs and orphaned pools, and the bench (rigs unkeyed,
>    PTT read back 0, no stray `rigctld`). Classify each of today's commits as **spine**, **safety/defect** or
>    **off-spine**, and count them.
> 2. **The spine.** For each step of BACKLOG "The alpha spine": did it move today, with which evidence? If no step
>    moved, say so plainly and name what took the day. If off-spine work outweighed spine work, say whether it was
>    an owner instruction, a defect, or drift.
> 3. **Doc freshness.** For each change today, is the owning document updated (DECISIONS for a gate, RESULTS for a
>    number, ARCHITECTURE for a capability or gap, BACKLOG for an item, LESSONS for a dead end)? Are the date stamps
>    in the CLAUDE.md workstream table, the ARCHITECTURE release table and the BACKLOG header within a week? Fix
>    what is stale, line-neutral where a document is at its budget.
> 4. **Hygiene numbers**, each against yesterday's:
>    * the station's option count (`python scripts/count_station_flags.py`; the flag audit's target is 64, reached at W-v5 B4: the PRD's 63 predates B2's `--top-rung`);
>    * the reachability register by status;
>    * the age of the last full-suite run;
>    * the age of the last pushed commit.
>
>    A rising flag count with no deletion is drift.
> 5. **Evidence.** Any claim written today without an evidence class, any ratio without its operating point, any
>    hypothesis merged as a result? Any falsifier run without its rule written first?
> 6. **Owner calls pending.** Every open decision, with its options and a recommendation, newest first. Mark those
>    that block the spine.
> 7. **Tomorrow.** The next spine step and its first concrete action (a command, a file, a bench session), and what
>    it needs (laptop, bench, owner).
> 8. **Close** with the seven-row workstream summary (CLAUDE.md): state, what moved, what is next. Append one line
>    to today's devlog entry: `Focus review: spine moved <steps> / did not move; <n> spine, <n> defect, <n>
>    off-spine commits; options <n>; next <step>`.

## Why each check exists

| check | the failure it catches | when it was seen |
|---|---|---|
| 2, the spine | a real measurement absorbs the day and the release path stalls unreported | 2026-10-19 → 21 |
| 3, freshness | living docs drift days behind the code: banners without edits, stale reasons that outlive a fixed blocker | doc audit 2026-09-26; the review of 2026-10-21 |
| 4, flags | opt-in flags accumulate faster than they are decided; the default set never flies as one | 79 options at the 2026-10-21 audit |
| 5, evidence | a sim number read as an on-air one; a falsifier written after its sweep | CLAUDE.md "Measurement discipline" |
| 6, owner calls | decisions waiting silently behind work that assumed them | the ten calls of 2026-10-21 |
