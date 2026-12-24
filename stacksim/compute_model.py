"""What a station's computation costs in lockstep stack-sim (`docs/reference/prd_harnesses_2026-11-25.md` §9).

Lockstep holds the medium while a station computes, so on its own a decode costs no medium time, and a reply keys as
soon as the decision is made. A real station spends that time: the bench's reply latency splits into resolve, decode,
window close and PTT on (`c_turn_bench_2026-10-17.md`). The model gives a station's main thread two waits on the medium:

* after each span decode (the decode queue's seam, `arq/decode_queue.py`), the decode's cost on a named machine: per
  pass, its slots times the rung's per-frame cost from that machine's table (`scripts/rung_cost_table.py`'s JSON), the
  known-good cost for the pass that heard its frames and the worst case for a pass that did not. A pass with no rung in
  the table (the short-control and robust-control stages name none) is charged nothing; the summary says so;
* before each key-down, a constant: the rest of the bench's reply latency (window close and PTT on).

Both are functions of what was decoded and keyed, so lockstep stays deterministic.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

#: The bench's window close plus PTT on, the IC-7300 on the M2 Max (`c_turn_bench_2026-10-17.md`: 0.081 + 0.003 s).
KEYDOWN_S = 0.084


@dataclass
class ComputeModel:
    """``costs``: rung -> (known-good CPU s a frame, worst-case CPU s a frame) on ``machine``."""

    costs: dict[int, tuple[float, float]]
    machine: str
    keydown_s: float = KEYDOWN_S
    charged_s: float = 0.0
    uncharged_passes: int = 0
    decodes: int = 0
    keydowns: int = 0
    by_rung: dict = field(default_factory=dict)

    @classmethod
    def from_table(cls, path: str | Path, keydown_s: float = KEYDOWN_S) -> "ComputeModel":
        d = json.loads(Path(path).read_text())
        costs = {int(r["rung"]): (float(r["good_cpu_s"]), float(r["worst_cpu_s"]))
                 for r in d["rows"] if r.get("status") == "ok" and r.get("known_good")}
        return cls(costs=costs, machine=str(d.get("machine", Path(path).name)), keydown_s=float(keydown_s))

    def decode_s(self, passes: list[dict], heard: bool) -> float:
        """The modelled cost of one span decode from its passes (`AdaptiveLink.last_pass_costs`, in order)."""
        total = 0.0
        for i, p in enumerate(passes):
            rung = p.get("rung")
            if rung is None or int(rung) not in self.costs:
                self.uncharged_passes += 1
                continue
            good, worst = self.costs[int(rung)]
            per = good if (heard and i == len(passes) - 1) else worst
            s = per * max(1, int(p.get("slots") or 1))
            total += s
            self.by_rung[int(rung)] = round(self.by_rung.get(int(rung), 0.0) + s, 4)
        self.decodes += 1
        self.charged_s += total
        return total

    def keydown(self) -> float:
        self.keydowns += 1
        self.charged_s += self.keydown_s
        return self.keydown_s

    def summary(self) -> dict:
        return {"machine": self.machine, "keydown_s": self.keydown_s, "decodes": self.decodes,
                "keydowns": self.keydowns, "charged_s": round(self.charged_s, 3),
                "uncharged_passes": self.uncharged_passes, "by_rung_s": self.by_rung}
