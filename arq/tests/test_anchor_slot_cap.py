"""R-anchor's slot cap (`AdaptiveLink.anchor_slot_cap`, owner GO 2026-10-21): control and idle windows decode the
anchor pass over at most N slots; data windows and every other rung keep their full count."""
from __future__ import annotations

import numpy as np

from arq.link import AdaptiveLink


def _counts(cap, idle=False, expect_control=False):
    link = AdaptiveLink()
    link.anchor_slot_cap = cap
    seen = {}
    orig = link._decode_at

    def spy(rung, audio, n_frames, *a, **k):
        seen[rung] = n_frames
        return orig(rung, audio, n_frames, *a, **k)
    link._decode_at = spy
    link.receive(np.zeros(48000), 1, idle=idle, expect_control=expect_control, fs=48000.0,
                 slots_at=lambda rung: 9)
    return seen, link.anchor


def test_default_is_one_control_burst_and_none_decodes_every_slot():
    assert AdaptiveLink.anchor_slot_cap == 2          # default-on since 2026-10-21 (owner C1)
    seen, anchor = _counts(None, expect_control=True)
    assert seen.get(anchor) == 9


def test_control_and_idle_windows_cap_the_anchor_only():
    for kw in ({"expect_control": True}, {"idle": True}):
        seen, anchor = _counts(2, **kw)
        assert seen.get(anchor) == 2
        assert all(n == 9 for r, n in seen.items() if r != anchor)


def test_data_windows_are_untouched():
    seen, anchor = _counts(2)
    assert seen.get(anchor) == 9
