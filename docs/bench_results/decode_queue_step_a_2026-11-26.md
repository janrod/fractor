# The decode queue, step (a): a refactor that changes no decision (2026-11-26, `stack-sim`)

Dated record; not edited after the fact. BACKLOG 4c, `prd_realtime_budget_2026-11-25.md` §8 (design and falsifier
written 05:37, before the code); owner GO on the seam 2026-11-26 (DECISIONS).

**What was built** (`build/4c-decode-queue`, 42b4361): `arq/decode_queue.py` and the frame-driven poll's three span
decodes through it, inline. A decode is a transaction on the link: snapshot, decode under the final-decode budget when
asked, restore by a rule fixed at submission (nothing heard; a burst that stopped growing; a probe that heard a coherent
frame without the handoff and does not resolve, the three restores the loop made after the decode). The loop reads the
decode's start and timing from the result. Found while designing it: `AdaptiveLink.receive` writes about twenty link
fields, feeds the Doppler tracker and keeps the chase combiners across decodes, so step (b)'s worker must own the link
and run decodes one at a time, in order.

**Falsifier** (as registered): `scripts/stacksim/lockstep_diff.py`, main (c3fc7c0) against 42b4361, the eleven phase C
cells, seeds 1-3, 3000 B, both sides on the bench-b: **33 of 33 identical** in delivery, every key-down and every
rate decision. The receiver tests pass unchanged (`test_frame_driven_rx.py`, `test_streaming_rx.py`,
`test_crawl_burst_detector_rx.py`, `test_streaming_rx_dispatch_order.py`: 135 passed), and the queue's own six tests.
The falsifier holds.
