# SP-1: a station's first data burst no longer decodes from a cold lead (2026-10-19)

Dated record; not edited after the fact. Evidence: `RF-bench` captures (the slow-decode dumps of sessions 160–163 and
170) replayed through the station's own `AdaptiveLink.receive` (`sim` driver, real audio), CPU by
`time.process_time` on one thread, M2 Max. Follows [`lead_memory_2026-10-19.md`](lead_memory_2026-10-19.md), whose
memory applied only to the full lead list.

**Why the first burst stayed slow.** The station sets `lead_policy = "proven"`: on a rung not yet proven in a burst
each slot tries only the shipped lead and defers the rest to a second sweep. On this rig path the shipped lead fails,
so a burst's first look could fail entirely and be re-decoded in the sweep, and the memory, built for the full list,
never helped there. Each rung also kept its own memory, so a session's first burst on a new rung started cold.

**Fix.** The deferred `first` list tries the remembered lead ahead of the shipped one (the shipped lead still runs
after it, because the sweep covers only leads 1–4), in `modem/turbo_qam_fs.py` and `modem/turbo_qam.py`. And
`AdaptiveLink` shares one lead across its coherent rungs (`_share_lead_memory`): one rig path, one symbol rate, one tap
shift.

| check | result |
|---|---|
| session 170's first data burst, cold link vs a link that has decoded another burst of the session | **5.91 s → 0.95 s** (6.2×), the same 9 frames |
| all 15 captured windows, memory on vs off, cold link each | identical decodes 15 / 15 |

Pinned by `modem/tests/test_lead_memory.py` (the order rules and the sharing).
