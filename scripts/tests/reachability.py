"""The reachability register — does the deployable actually reach what we built?

Why this exists. Six times now a capability has shipped built, tested and documented, and
been reached by nothing on the deployed path: the OLLA outer loop, QRM excision, the
streaming receiver, the announced-count stop, frame v4's negotiation fields, `--no-chase`.
The engineering review of 2026-09-05 (R8) counted thirteen at once. Every one of them
passed its own unit tests; what nobody tested was whether `scripts/stations/station_v0_03.py`
— the thing that actually keys a radio — can get to it.

The name for it, borrowed 2026-09-23 from Mercury's own evaluation of ARDOP
(`docs/reference/prior_art_arq.md`, "Channel courtesy"): they found their channel-busy
detector built, tuned and reported to the host with *zero consumers* in the ARQ layer, and
wrote **"Mercury has ARDOP's sensor but not its reflex."** That is this register's whole
subject in five words, and it is sharper than "orphan" because it names what is missing —
not the capability, the caller.

This module is that test's machinery. It walks the intra-repo import closure of the station
with `ast`, and asks per registered capability whether some non-test module in that closure
exercises it. `test_reachability.py` holds the assertions; this file holds the walk and the
`REGISTRY`, so a harness (`scripts/run_acceptance.py`) can print the register later without
importing a test module.

**A green `required` row means "called", never "works.**" Reachability is necessary and not
sufficient, and the standing counterexample lives in this repo: `chase_combining` is
`required` and green — `arq/link.py:179,880` construct and feed the combiner on the deployed
waveform — while `results/chase_transfer.json` records Chase delivering **0 of 30 at
SNR@4k −5 dB** (and 0/30 at −6 dB). The register would become the third instance of the
pattern it exists to stop if anyone read a green row as evidence a feature earns its airtime.
That is what measurements are for (`docs/RESULTS.md`), and what the P3 dynamic pass below is
for.

Baseline copied, and the improvement (CLAUDE.md's stance). The nearest prior art is the
**capability bit**: `docs/reference/prior_art_arq.md:79-83` has ARDOP negotiating leader
length in the connect ACK, `:144-152` has PACTOR-II spending three of six control signals on
speed and packet geometry. The incumbents only put a bit on the wire for something the
receiver acts on, because a control signal that changes nothing costs cycle time every frame.
Fractor advertises `CAP_V4` on every CONNECT (7 until 2026-09-28, 0x17 since `stream_crc32`
joined) and acts on two of its four bits. The
in-repo baseline for the *mechanism* is the fuzz register (`arq/tests/test_turn_fuzz.py:117-121`):
a strict-xfail per open finding that flips to a plain regression guard as each is fixed. The
improvement is that the check runs at build time over the whole capability set rather than at
handshake time over the wire subset.

What the walk is and is not. It is **static**. Static catches *never referenced* and never
produces a false DEAD — a name absent from the closure's source cannot be reached from it. It
does **not** catch *referenced but on a dead branch*, which is R8 row 6's exact shape
(`_route_control_robust()` was called and both its conditions were unsatisfiable for a cold
responder). A static pass reports that LIVE and always will; see
`test_reachability.py::test_a_static_walk_cannot_falsify_a_dead_branch`, which pins the
limitation rather than leaving it as a hope. The dynamic pass — instrument each registered
symbol, run `station_v0_03.py --dry-run` per scenario, assert each `required` capability was
invoked — is P3, because a single dry run exercises one path, so every failure-path capability
(Chase after a bad burst, robust establishment after N retries, BREAK, the recovery ceiling)
would report a false DEAD and the register would fill with suppressions, which is how a
register rots.

One honest correction to the review that asked for this (`todo_from_review_2026-09-05.md:230-232`):
it would have caught **five** of the six named, not six. It would not have caught `--no-chase`,
whose call site existed (`station_v0_02_initiator.py:151` built a `ChaseRx` and called it) and
which was inert because `TurboLinkResult.channel_llr` was `None` — a *value* fact no static
pass sees.

Three specification lessons, learned from the prototype and mandatory in any new row:

1. **Register class-level symbols, not bare method names, wherever the leaf is short.**
   `ChaseCombiner.add` matched `fec/bp_decoder.py:92` and `modem/turbo_link.py:428` — a false
   LIVE from a leaf collision. Hence :func:`_reached_in`: a hit only counts in a module that
   also names the owning class.
2. **`defined_in` cannot be the whole defining module when the intended caller is the
   deployable itself.** `AdaptiveLink._receive_control_robust` is called from inside
   `arq/link.py`, so excluding `link.py` made the row read DEAD. Hence `must_be_used_in`,
   which overrides `defined_in` and whitelists the station.
3. **"Assigned" is not "decided on".** The first `branched` probe climbed the parent chain and
   accepted `self.state = TurnState.LISTENING` inside an `if` *body*. Hence
   :func:`_probe_branched`, which collects the `test` sub-trees first and tests membership.
   The same class of error made a module-level `frozenset({FrameType.NAK, ...})` look like a
   construction, so :func:`_probe_constructed` excludes module-level constant tables.
4. **A wrong symbol reads DEAD forever, and DEAD is what most rows expect.** Added
   2026-09-06, measured twice while building this. The prototype registered
   `modem.fsk_floor.FSKFloorConfig.n_hops`; there is no such class (it is `NoncoherentFSK`,
   and the ladder-facing one is `FloorLinkConfig`), so the owner rule could never be
   satisfied and the row would have stayed green-by-vacuum through any future wiring. The
   same rule makes `must_be_used_in=(<the defining module>,)` unusable for a `Class.member`
   symbol: a class is not *named* inside its own module, so `_names_in` never sees it. Hence
   `test_every_registered_symbol_exists`, and hence `must_be_used_in` pointing at the station.

See `docs/reference/engineering_review_2026-09-05.md` §R8 for the thirteen rows, and CLAUDE.md
"Design discipline" for the policy this register enforces.
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The deployable. The walk's root, and the only thing whose reach counts.
STATION = "scripts/stations/station_v0_03.py"

#: Top-level packages that are "intra-repo" for import resolution.
PKGS = frozenset({"arq", "modem", "fec", "channel_sim", "radio", "net", "scripts"})

#: The station's intra-repo import closure, pinned exactly rather than loosely.
#: A walker that silently stops resolving imports turns every row green — the register's one
#: catastrophic failure mode — and a floor of ">= 40" would not catch a drop from 43 to 41.
#: **Update this deliberately**, in the same commit as the import that moved it, and say in the
#: commit message which module joined or left.
#:
#: 43 -> 44 (P2 A4, 2026-09-07): **`modem/fsk_passband.py` joined.** P2 Lane D's D5c (the
#: SNR estimator's `noise_band_hz`) gave it two module-level importers already in the closure —
#: `modem/floor_otalink.py:40` and `modem/split_baud.py:89` (`from .fsk_passband import
#: FSKPassband`, for `occupied_bw_hz()`); it was reachable only through function-scope imports
#: before. **A D5 veto returns the closure to 43 and must re-pin this constant** (it is part of
#: C8's revert recipe, not only D5c's).
#: **Measured, not bumped**: with only those two edges dropped the closure is exactly 43 and the
#: delta is exactly that one module. Two other new intra-repo edges were checked and are NOT the
#: cause, because both endpoints were already inside the 43 the A0 gate passed on:
#: `radio/tnc.py:38`'s P1 `from channel_sim.awgn import ...` (`radio/tnc.py` last written
#: 20:32, three hours before that gate ran at 23:35) and `--excise`, whose `modem/excision.py`
#: arrives via `modem/turbo_qam.py:43` regardless of the flag. No module left.
#:
#: 44 -> 46 (WS2 step 3, 2026-09-13): **`arq/streaming_rx.py` and `radio/streaming.py` joined**
#: — the station imports `StreamingReceiver` at module level, and `radio/hardware.py`'s
#: `SoundDeviceAudio.streaming_capture` imports `SoundCardStreamingCapture` at function scope.
#: Measured, not bumped: exactly those two modules, none left. `--legacy-rx` does not remove
#: them (it is a runtime switch), so a revert of the wiring is what returns this to 44.
#: 2026-09-18: 46 -> 47, `arq/fer_surface_crawl.py` — the measured crawl-rung FER surface the
#: rate controller reads (owner gate 2026-09-17 option (b)). Measured, not bumped: exactly that one.
#: 46 -> 48 (measured-channel bench, 2026-09-19): **`channel_sim/measured.py` and
#: `channel_sim/watterson.py` joined** — `radio/tnc.py`'s new `make_measured_hf_channel`
#: imports `channel_sim.measured` at function scope, which pulls `channel_sim.watterson`
#: behind it. The walker counts function-scope imports on purpose ("every module the
#: deployable CAN import"), so a lazy import does not hide this and should not.
#:
#: Why this is accepted rather than refactored away: `radio/tnc.py` is the sim/hardware
#: bridge and already imported `channel_sim.awgn` at module level (see the 43 -> 44 note),
#: so `channel_sim` was in the closure before this. What joined is a test-bench *fixture*,
#: not a station capability, and nothing on the station's own path calls it — the station
#: sim gate does (`scripts/run_station_sim.py --measured`). Measured, not bumped: exactly
#: those two modules, none left.
#: 48 -> 49 (station `.env`, 2026-09-19): **`radio/station_env.py` joined** — the station
#: loads a git-ignored `.env` for operator- and machine-specific settings (callsign, rig
#: port, audio device) at the top of `main()`, and its flag defaults read through
#: `station_default`. Measured, not bumped: exactly that one module, none left.
#: 49 -> 50 (rescued crawl work merged, 2026-09-20): **`arq/fer_surface_crawl.py`
#: joined** — the crawl-rung FER surface the rate controller reads. The two notes
#: above were written on separate lines of work (the 2026-09-18 crawl gate, and the
#: measured-channel/.env work); this line records where they meet.
#: 50 -> 51 (band-plan interlock wired to the deployable, 2026-09-21):
#: **`radio/band_plan.py` joined** — the keying interlock. It existed from
#: 2026-09-21 morning but was imported by `scripts/run_active_sounding.py` ONLY,
#: so the program an operator actually runs had no band check at all. The station's
#: preflight now refuses a dial the plan forbids, on the frequency the rig **reads
#: back**, and `--allow-voice-mode` does not excuse it (`--no-preflight` deleted 2026-11-25).
#: 51 -> 52 (A8's listen-before-talk detector bound, 2026-09-26):
#: **`modem/channel_busy.py` joined** — the channel-occupancy sensor. The FSM gate
#: (`TurnConfig.channel_busy`) had shipped without one, so `--listen-before-talk`
#: printed INERT and the station transmitted exactly as before. It is now a real
#: detector with a measured reach (50% at ~-1 dB@4k on rung 3) and a stated limit
#: (a weak-signal occupant is below it, and no setting changes that).
#: **`arq/known_frame.py` and `fec/known_bits.py` joined** (2026-09-27) — P7's a-priori
#: known-bit decoding, un-parked from `ws-p/p7-known-bits` behind `--known-bits` (default
#: off then; "crawl" since owner gate 15 of 2026-09-28). `arq/link.py` imports the claim builder and `fec/convolutional.py` the value type,
#: so both are in the deployable's closure whether or not the switch is thrown.
#: **`arq/fer_surface_chain.py` joined** (2026-09-28) — `arq/rate_control.py` imports the
#: station-chain FER rows for `RateController.selector_surface`, the WS-C repricing
#: instrument (default `"shipped"`, which never reads them;
#: `docs/bench_results/repricing_package_2026-09-28.md`). A generated data module, no code.
#: **`radio/antenna.py` joined** (2026-09-28) — the antenna-band interlock (owner gate): the
#: station refuses to key unless FRACTOR_ANTENNA_BAND declares the connected antenna.
#: 56 -> 58 (A8 station ID in the deployable, owner gate 2026-09-27 item 4):
#: **`radio/station_id.py` and `modem/spectrum.py` joined** — the station now keys the CW
#: identifier (`StationId`, built on `radio.station_id`'s renderer, timer and the peer-side
#: `excise_cw_tone`), and `StationId.emission_problems` measures the ID's 99% width with the
#: same `modem.spectrum.occupied_bandwidth` the sounding harness uses (a function-scope import,
#: which the walker counts on purpose). Measured, not bumped: exactly those two, none left.
#: 58 -> 59 (detected ACK, PRD ack/IR 2026-09-29, owner gate "build and prove"):
#: **`modem/detected_ack.py` joined** through `arq/link.py`'s `DackPhy`, behind the
#: `--detected-ack` station flag (negotiated as CAP_DETECTED_ACK). Measured, not bumped.
#: 59 -> 60 (O2, owner gate 12 of 2026-09-28, landed 2026-10-05): **`modem/crawl_burst_detector.py`
#: joined** through `arq/streaming_rx.py`'s `_build_crawl_detector`, default on via the station's
#: `--crawl-detector`. Measured, not bumped.
#: 60 -> 61 (BACKLOG P-mid, owner mandate 2026-10-08): **`fec/nr_ldpc.py` joined** through
#: `modem/turbo_qam.py`'s `get_code`, the 5G NR BG2 code rung 10 flies. Measured, not bumped.
#: 61 -> 59 (ladder consistency programme, owner gate 2026-10-11): **`modem/floor_link.py` and
#: `modem/floor_otalink.py` left**, deleted with the floor family (rungs v4-9-v4-15, now reserved
#: indices); `arq/phy.py`'s `_build_floor` was their only route in. Measured, not bumped.
#: 59 -> 60 (A5, owner gate 2026-10-13: build behind a flag): **`radio/turnaround_memory.py` joined**
#: through the station's `_turnaround_memory` (a function-scope import, which the walker counts on
#: purpose), the reply-latency history `--declare-turnaround` declares from. Measured, not bumped.
#: 60 -> 61 (O-jur option C, owner GO 2026-10-17): **`radio/jurisdictions.py` joined** through
#: `radio.band_plan._check_elsewhere` (a function-scope import), the tables `--jurisdiction` reads.
#: Measured, not bumped.
#: 62 -> 63 (W-v5 step B1, owner GO 2026-10-21): **`fec/wire_rng.py` joined** through the six wire-constant
#: sites (interleaver, QC-LDPC, both preambles, pilot PN, detected-ACK codes), the frozen tables. Measured, not bumped.
#: 64 -> 66 (the turn layer, owner GO 2026-11-09, step 4a): **`arq/turn_layer.py` joined** through `arq.rate_control`,
#: `arq.phy`, `arq.link` and `arq.turn` (the geometry table and its switch), and **`arq/fer_surface_turn_layer.py`** through
#: `arq.rate_control`'s switch block (rung 4's 448-bit rows; imported only under the switch, which the walker counts). Measured,
#: not bumped.
#: 66 -> 67 (B4, owner GO 2026-11-24): **`modem/decode_budget.py` joined** through the turbo loops' per-iteration charge
#: (`modem.turbo_link`, `modem.turbo_qam`, `modem.turbo_qam_fs`, `modem.otalink`) and `arq.streaming_rx`. Measured, not bumped.
#: 67 -> 68 (the one wiring, owner GO 2026-11-25, `prd_harnesses_2026-11-25.md` §6): **`arq/stack.py` joined** through
#: `scripts/stations/station_v0_03.build` (the station builds its stack through `arq.stack.build_stack`). Measured, not bumped.
#: 68 -> 69 (the station's config file, owner 2026-11-25, `prd_station_ops_2026-11-25.md` §6): **`radio/station_config.py`
#: joined** through `scripts/stations/station_v0_03.main`, which loads the operator's file. Measured, not bumped.
#: 69 -> 70 (the real-time budget's decode queue, owner GO 2026-11-26, `prd_realtime_budget_2026-11-25.md` §8):
#: **`arq/decode_queue.py` joined** through `arq.streaming_rx`, whose span decodes run through it. Measured, not bumped.
#: 70 -> 69 (frame v9's measured turnaround, owner 2026-11-28, BACKLOG 4b): **`radio/turnaround_memory.py` left**, deleted
#: with A5's declaration; the receiver measures the peer's turnaround (`arq.streaming_rx`). Measured, not bumped.
#: 70 -> 69 (T2, owner 2026-12-06: delete every known_dead row): **`modem/excision.py` left**, deleted with the
#: `excise` switch the turbo links imported it for. Measured, not bumped.
#: 69 -> 70 (A6 on linux-box, 2026-12-16, a defect fix): **`radio/ptt_guard.py` joined** through `radio.hardware`, which
#: imports its ready line to confirm the guard it spawns is running. Measured, not bumped.
CLOSURE_SIZE = 70

#: The literal a parked capability's defining module must carry, so a park is a decision
#: written where the code is, not only in a registry row.
PARK_BANNER = "PARKED:"

Status = Literal["required", "opt_in", "parked", "known_dead"]
Kind = Literal["call", "enabled", "constructed", "branched"]


@dataclass(frozen=True)
class Capability:
    """One thing the system can do, and the claim the register makes about it.

    name:
        Stable id. Used in the xfail reason and in any harness that prints the register, so
        renaming one is a visible diff.
    symbol:
        Dotted path. The last segment is what the probe looks for; a `Class.member` symbol
        additionally constrains the hit to modules that name the class (lesson 1 above).
    kind:
        Which probe. ``call`` — the leaf is loaded (a method, a class, a function).
        ``enabled`` — the leaf is bound to a truthy value as a keyword or an assignment; the
        probe for a config flag whose *default* is the dead state. ``constructed`` — the leaf
        appears in a construction position; the probe for a wire enum member that is read but
        never emitted. ``branched`` — the leaf appears inside a decision expression; the probe
        for a state that is set and never consulted.
    defined_in:
        Repo-relative paths that do NOT count as a use site (a module using its own symbol is
        not the deployable reaching it). For a ``parked`` row these are also where the
        :data:`PARK_BANNER` must appear.
    must_be_used_in:
        If set, ONLY these count — it overrides ``defined_in`` (lesson 2). Use it for a
        capability whose use site is the station by definition.
    status:
        ``required`` — must be reached. ``opt_in`` — must be reached AND the station must
        expose a documented flag for it; asserts nothing about the default. ``parked`` — must
        be dead AND carry a banner, so it cannot quietly come back without a decision.
        ``known_dead`` — asserted dead under ``xfail(strict=True)``, which flips the suite red
        the moment someone wires it without updating this row.
    why:
        One line: the review row, or the park rationale. For an ``opt_in`` row it must name
        the station flag literally (``--t2``), which is what the test greps.
    """

    name: str
    symbol: str
    kind: Kind
    defined_in: tuple[str, ...] = ()
    must_be_used_in: tuple[str, ...] = ()
    status: Status = "required"
    why: str = ""

    @property
    def leaf(self) -> str:
        return self.symbol.rsplit(".", 1)[-1]

    @property
    def owner(self) -> str | None:
        """The owning class, when the symbol names one — else ``None`` (lesson 1)."""
        parts = self.symbol.split(".")
        if len(parts) >= 3 and parts[-2][:1].isupper():
            return parts[-2]
        return None


# --------------------------------------------------------------------------- #
# The walk
# --------------------------------------------------------------------------- #
def _module_to_path(mod: str) -> str | None:
    p = REPO_ROOT / (mod.replace(".", os.sep) + ".py")
    if p.exists():
        return str(p.relative_to(REPO_ROOT))
    p = REPO_ROOT / mod.replace(".", os.sep) / "__init__.py"
    if p.exists():
        return str(p.relative_to(REPO_ROOT))
    return None


def _path_to_module(rel: str) -> str:
    m = rel[:-3].replace(os.sep, ".")
    return m[:-9] if m.endswith(".__init__") else m


def is_test_module(rel: str) -> bool:
    """Test modules are not the deployable and must never satisfy a row."""
    return "/tests/" in rel or os.path.basename(rel).startswith("test_")


def _imports_of(rel: str, tree: ast.AST) -> set[str]:
    """Intra-repo modules this file imports — absolute and relative, at any scope.

    Function-scope imports count: the station imports several backends lazily, and a
    capability reached only from inside a function is still reached.
    """
    pkg = _path_to_module(rel).rsplit(".", 1)[0]
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] in PKGS:
                    out.add(a.name)
        elif isinstance(n, ast.ImportFrom):
            if n.level:
                base = pkg
                for _ in range(n.level - 1):
                    base = base.rsplit(".", 1)[0]
                mod = f"{base}.{n.module}" if n.module else base
            else:
                mod = n.module or ""
            if not mod or mod.split(".")[0] not in PKGS:
                continue
            out.add(mod)
            for a in n.names:            # `from arq import link` names a module, not a symbol
                out.add(f"{mod}.{a.name}")
    return out


_TREE_CACHE: dict[str, dict[str, ast.Module]] = {}


def closure_trees(root: str = STATION) -> dict[str, ast.Module]:
    """Parse the intra-repo import closure of ``root``: repo-relative path -> parsed module."""
    cached = _TREE_CACHE.get(root)
    if cached is not None:
        return cached
    seen: dict[str, ast.Module] = {}
    todo = [root]
    while todo:
        rel = todo.pop()
        if rel in seen:
            continue
        path = REPO_ROOT / rel
        if not path.exists():
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except SyntaxError:              # pragma: no cover — a broken file is a louder failure
            continue
        seen[rel] = tree
        for mod in _imports_of(rel, tree):
            p = _module_to_path(mod)
            if p is not None and not is_test_module(p):
                todo.append(p)
    _TREE_CACHE[root] = seen
    return seen


def closure(root: str = STATION) -> set[str]:
    """The repo-relative paths of every production module the deployable can import."""
    return set(closure_trees(root))


# --------------------------------------------------------------------------- #
# Probes
# --------------------------------------------------------------------------- #
def _annotate_parents(tree: ast.AST) -> None:
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            c._parent = n            # type: ignore[attr-defined]


def _names_in(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
    return out


def _probe_call(tree: ast.AST, leaf: str) -> list[int]:
    """The leaf is loaded — `x.leaf`, `leaf(...)`, `leaf` passed along."""
    hits = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == leaf:
            hits.append(n.lineno)
        elif isinstance(n, ast.Name) and n.id == leaf and isinstance(n.ctx, ast.Load):
            hits.append(n.lineno)
    return sorted(set(hits))


def _probe_enabled(tree: ast.AST, leaf: str) -> list[int]:
    """The leaf is bound to a truthy value — `leaf=True`, `leaf=args.flag`, `self.leaf = 8`.

    A non-literal value counts as enabling: `frac_spaced=args.t2` is the station *offering*
    the capability, which is the question this probe asks. Whether the operator throws the
    switch is a runtime fact, and deliberately outside a static register's reach.

    **A dict entry counts too, and it did not until 2026-09-26** (T2 triage). The three
    `split_baud_*_payload*` rows sat `parked` -- a claim that the deployable *cannot reach*
    them, and so an exemption from the evidence a shipped capability needs -- while rungs
    19/20/21 had been flying them since 2026-09-23, with real-path decodes. The reason was
    precise rather than careless: those values live in string-keyed spec dicts
    (`modem/split_baud.py`, `"payload_m": 32`) selected by name from outside, and a dict entry
    is not a keyword binding, an annotated assignment, or an assignment to a name. The one
    place that *did* bind them as keywords was the rows' own `defined_in`, which the closure
    excludes by design. So the probe was internally consistent and externally wrong, aimed at a
    binding pattern the code does not use -- the same failure this repo has recorded three
    times in other forms. The clause below closes the class, not the instance: the next
    capability configured by a config table cannot park itself the same way.
    """
    def truthy(v: ast.AST) -> bool:
        return bool(v.value) if isinstance(v, ast.Constant) else True

    hits = []
    for n in ast.walk(tree):
        if isinstance(n, ast.keyword) and n.arg == leaf and truthy(n.value):
            hits.append(n.value.lineno)
        elif isinstance(n, ast.Dict):
            for key, val in zip(n.keys, n.values):
                if (isinstance(key, ast.Constant) and key.value == leaf
                        and val is not None and truthy(val)):
                    hits.append(key.lineno)
        elif (isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)
              and n.target.id == leaf and n.value is not None and truthy(n.value)):
            hits.append(n.lineno)
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                nm = t.id if isinstance(t, ast.Name) else (
                    t.attr if isinstance(t, ast.Attribute) else None)
                if nm == leaf and truthy(n.value):
                    hits.append(n.lineno)
    return sorted(set(hits))


def _probe_constructed(tree: ast.AST, leaf: str) -> list[int]:
    """`X.leaf` in a construction position — a call argument, a keyword, an assigned value,
    a collection element — but NOT a comparison operand and NOT a module-level constant table.

    This is the probe for a wire enum member. `FrameType.BREAK` is *read* in
    `arq/turn.py:1443` (a receive branch that is deliberately kept) and listed in
    `arq/link.py`'s module-level `_ANCHOR_TYPES`; neither is emitting one, and a membership
    table is a reader, not a maker (lesson 3).
    """
    _annotate_parents(tree)
    module_level = {id(n) for n in getattr(tree, "body", [])}
    hits = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Attribute) and n.attr == leaf):
            continue
        chain, p = [], n
        while True:
            p = getattr(p, "_parent", None)
            if p is None:
                break
            chain.append(p)
        if any(id(c) in module_level for c in chain if isinstance(c, ast.Assign)):
            continue
        if any(isinstance(c, ast.Compare) for c in chain[:3]):
            continue
        p0 = chain[0] if chain else None
        if isinstance(p0, ast.Call) and p0.func is n:
            continue                       # `X.leaf(...)` is a call, not a construction
        if isinstance(p0, (ast.Call, ast.keyword)):
            hits.append(n.lineno)
        elif isinstance(p0, ast.Assign) and p0.value is n:
            hits.append(n.lineno)
        elif isinstance(p0, (ast.List, ast.Tuple, ast.Set)):
            hits.append(n.lineno)
    return sorted(set(hits))


def _probe_branched(tree: ast.AST, leaf: str) -> list[int]:
    """`X.leaf` inside a decision expression — an if/while/ifexp test, a comparison, a bool
    op, a comprehension guard, an assert. Something *decides* on it (lesson 3).

    Built by collecting the test sub-trees first and testing membership, so an assignment in
    an `if` BODY does not count — which is the whole point for `TurnState.LISTENING`, set in
    two places and consulted in none.
    """
    decision_nodes: set[int] = set()
    for n in ast.walk(tree):
        tests: list[ast.AST] = []
        if isinstance(n, (ast.If, ast.While, ast.IfExp)):
            tests.append(n.test)
        elif isinstance(n, (ast.Compare, ast.BoolOp, ast.UnaryOp)):
            tests.append(n)
        elif isinstance(n, ast.comprehension):
            tests.extend(n.ifs)
        elif isinstance(n, ast.Assert):
            tests.append(n.test)
        for t in tests:
            for sub in ast.walk(t):
                decision_nodes.add(id(sub))
    return sorted({n.lineno for n in ast.walk(tree)
                   if isinstance(n, ast.Attribute) and n.attr == leaf
                   and id(n) in decision_nodes})


_PROBES = {
    "call": _probe_call,
    "enabled": _probe_enabled,
    "constructed": _probe_constructed,
    "branched": _probe_branched,
}


def reached_in(cap: Capability, trees: dict[str, ast.Module] | None = None
               ) -> dict[str, list[int]]:
    """Every non-test closure module that exercises ``cap``, with the line numbers.

    Empty means the deployable cannot reach it. ``must_be_used_in`` overrides ``defined_in``
    (lesson 2); a hit on a short method leaf counts only where the owning class is also named
    (lesson 1).
    """
    trees = closure_trees() if trees is None else trees
    probe = _PROBES[cap.kind]
    found: dict[str, list[int]] = {}
    for rel, tree in trees.items():
        if cap.must_be_used_in:
            if rel not in cap.must_be_used_in:
                continue
        elif rel in cap.defined_in:
            continue
        if is_test_module(rel):
            continue
        hits = probe(tree, cap.leaf)
        if not hits:
            continue
        if cap.owner and cap.owner not in _names_in(tree):
            continue
        found[rel] = hits
    return found


def is_reached(cap: Capability, trees: dict[str, ast.Module] | None = None) -> bool:
    return bool(reached_in(cap, trees))


def banner_missing_in(cap: Capability) -> tuple[str, ...]:
    """``()`` if a parked capability is bannered, else the modules that could have carried it.

    ``defined_in[0]`` is the canonical banner home and the rest are the same debt at another
    layer (`streaming_receive` is one capability across the receiver and its capture backend),
    so **one** banner satisfies the row: a park is one decision, not one per file. The banner
    may sit in any docstring or comment — a module docstring for a parked module, or the class
    docstring beside a parked field, since `OperatingPoint.hardware_class` is one inert field
    of a live dataclass and a module-level banner there would be a lie about `rate_control`.
    """
    for rel in cap.defined_in:
        path = REPO_ROOT / rel
        if path.exists() and PARK_BANNER in path.read_text(encoding="utf-8"):
            return ()
    return tuple(cap.defined_in)


def symbol_home(cap: Capability) -> str | None:
    """The repo-relative module the symbol is defined in, derived from the dotted path.

    Guards lesson 4 below: a symbol naming a class that does not exist reads DEAD forever and
    nobody notices, because DEAD is what the register expects of most rows.
    """
    parts = cap.symbol.split(".")
    # `Class.member` drops two segments; a bare class or function drops one. Try the likely
    # shape first, since a package `__init__.py` would otherwise absorb the wrong guess.
    for drop in ((2, 1) if cap.owner else (1, 2)):
        if len(parts) > drop:
            home = _module_to_path(".".join(parts[:-drop]))
            if home is not None:
                return home
    return None


_FLAG_RE = re.compile(r"--[a-z0-9][a-z0-9-]*")


def station_flags() -> set[str]:
    """Every long option `scripts/stations/station_v0_03.py` defines in its argparse."""
    tree = closure_trees()[STATION]
    flags: set[str] = set()
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "add_argument"):
            for a in n.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) \
                        and a.value.startswith("--"):
                    flags.add(a.value)
    return flags


def flags_named_in(cap: Capability) -> tuple[str, ...]:
    """The station flags an ``opt_in`` row claims, read out of its ``why`` line."""
    return tuple(sorted(set(_FLAG_RE.findall(cap.why))))


# --------------------------------------------------------------------------- #
# The register
# --------------------------------------------------------------------------- #
# Seeded 2026-09-06 at the status every row actually holds TODAY, before any of P2's wiring,
# so that each capability the batch wires shows up as a one-line diff on this file. Sources:
# `docs/reference/engineering_review_2026-09-05.md` §R8 (rows 1-13), §R9 and
# `docs/archive/todo_from_review_2026-09-05.md` 2.1-2.2 for the extras.
REGISTRY: tuple[Capability, ...] = (
    Capability(
        "band_plan_interlock", "radio.band_plan.check_transmit", "call",
        defined_in=("radio/band_plan.py",), status="required",
        why="The keying interlock. Written 2026-09-21 after an ad-hoc diagnostic keyed "
            "14.050 (CW-exclusive), 14.300 (Maritime Mobile Service Net) and 7.100 (IARU "
            "R3 emergency centre-of-activity) and then stuck keyed on the second — but it "
            "was imported by `scripts/run_active_sounding.py` ONLY, so the deployable, the "
            "program an operator actually runs, had no band check at all. Wired into "
            "`station_v0_03._preflight_block` the same day. It is checked against the dial "
            "the rig **READS BACK**, not one the caller intended: the other half of the same "
            "lesson, where a band-plan check cleared 14.118 while the transmitter sat on "
            "14.074. `--allow-voice-mode` does not excuse it (`--no-preflight` deleted 2026-11-25) — the only "
            "way past is to tune somewhere legal. Green means CALLED; that it REFUSES is "
            "proven in `radio/tests/test_preflight_gate.py::"
            "test_the_band_plan_is_not_excusable_by_any_override`."),
    Capability(
        "channel_busy_detector", "modem.channel_busy.ChannelBusyDetector", "call",
        defined_in=("modem/channel_busy.py",), status="required",
        why="A8's listen-before-talk sensor. `required` since the owner gate of 2026-10-13 made "
            "`--lbt` default ON for CONNECT and its retries (ARDOP's shape; `--no-lbt` disables). "
            "Yielding is a courtesy, and a station that yields when it should "
            "not is a worse failure than one that occasionally doubles — which is also why "
            "`TurnSession._channel_is_busy` fails OPEN on anything but a clean True. Bound at "
            "`station_v0_03._build` (the callback) and fed at `RxTurn.after_decode` (the audio), "
            "the one site both receive paths share; the feed is scoped to the pre-session phase "
            "because that is the only phase the gate reads it in. Green means CALLED. That it "
            "SEPARATES a neighbour from an empty band is proven against a control in "
            "`modem/tests/test_channel_busy.py`, which pins both the reach (32/32 at +1 dB@4k) "
            "and the limit (0/32 at -3 dB, and the deep crawl rungs invisible) — an "
            "over-claimed detector is the same failure as a blind one."),
    Capability(
        "periodic_station_id", "radio.station_id.IdTimer", "call",
        defined_in=("radio/station_id.py",), status="required",
        why="A8's ID half, deployable (owner gate 2026-09-27 item 4, option C-cw of "
            "`prd_station_identification.md`): `station_v0_03.StationId` keys a CW "
            "identifier, no wire change. The first key-down anchors this timer (its "
            "CONNECT/CONNECT_ACK carries the callsign on the wire); a key-down that would end "
            "past 600 s carries the ID in FRONT of its burst, same key-down, so it inherits "
            "that key-down's LBT gate and band-plan interlock; a session that keyed ends "
            "with a closing ID on a read-back dial. The station refuses to start without a "
            "real callsign, and no flag disables the ID "
            "(`scripts/tests/test_station_cw_id.py`). Was `known_dead` while the deployable "
            "half waited on the frame-vs-CW question."),
    Capability(
        "cw_id_rx_excision", "radio.station_id.excise_cw_tone", "call",
        defined_in=("radio/station_id.py",), status="required",
        why="The receive half of the deployable CW ID (A8, 2026-09-27): a keyed tone in a "
            "decode span is a Schmidl-Cox plateau and the coherent acquisition locks onto "
            "it, so a burst behind the peer's ID decoded 0 times without this "
            "(`scripts/tests/test_station_cw_id.py`, paired sweep "
            "`scripts/run_station_id_tolerance.py`). `station_v0_03.build` installs it as "
            "`AdaptiveLink.pre_receive`; the identity on a window with no ID in it. Finds "
            "the ID by the keying pattern of `DE <peer call>` (2026-09-28): tone-only "
            "detection zeroed an unscrambled padded frame's carrier and broke the dry run."),
    Capability(
        "reply_at_announced_end", "arq.link.absorb_window.burst_over", "enabled",
        defined_in=("arq/turn.py", "arq/link.py", "arq/streaming_rx.py"), status="required",
        why="Reply at a lost-handoff burst's announced end, owner gate 2026-10-06 "
            "(`prd_late_reply_2026-10-02.md`, \"Part (a), its missing half\"; copies the "
            "incumbents' start + known length). The station passes the window's verdict "
            "(`burst_end_reason == \"announced_end\"`) into `absorb_window(burst_over=)` -> "
            "`TurnSession.ingest(burst_over=)`, and `TurnConfig.reply_at_announced_end` (default "
            "True) answers with the normal ack instead of staying silent. `required`: on by "
            "default -- but it only acts when the receive side resolves a window at the announced "
            "end, which today needs --announced-end / --scheduled-end (audit item A3). Green means "
            "CALLED, not measured on air."),
    Capability(
        "no_progress_give_up", "arq.turn.TurnConfig.no_progress_s", "enabled",
        defined_in=("arq/turn.py",), status="required",
        why="Audit A2, owner gate 2026-10-06: an established session gives up only after "
            "`no_progress_s` (default 180) SECONDS without forward progress AND its silent-window "
            "budget -- Mercury's 180 s / ARDOP's 120 s unit, with the window count kept as a floor "
            "for the long robust windows. The station binds it from --no-progress-s "
            "(`station_v0_03.py` -> `TurnConfig(no_progress_s=)`); the clock is wired at `_build`. "
            "Green means CALLED, not measured on air."),
    Capability(
        "fade_hold", "arq.turn.TurnConfig.fade_hold_s", "enabled",
        defined_in=("arq/turn.py",), status="required",
        why="The time-bounded hold, SHIPPED at T = 900 s (owner gate 2026-09-27, `docs/devlog.md` "
            "\"Owner gates taken 2026-09-27\" item 3; `docs/reference/prd_time_bounded_hold.md`): "
            "while C1 S2 has armed a fade fallback, the session "
            "gives up after `fade_hold_s` SECONDS without forward progress instead of after "
            "`max_burst_retries` silent WINDOWS -- Mercury's two-level budget, the unit that "
            "does not depend on what was keyed. `required`: on by default (TurnConfig's "
            "DEFAULT_FADE_HOLD_S), and the station binds it from --fade-hold-s "
            "(`station_v0_03.py`, `fade_hold_s=float(args.fade_hold_s)` -> `TurnConfig`; 0 turns "
            "it off), with "
            "the clock wired at `_build` (`sess.clock = time.monotonic`); `wallclock_sim` and "
            "`par_bench` reach it through `build_stations(fade_hold_s=)`. Green means BOUND. "
            "That it ENDS at the bound, and that its key-downs defer to A8's busy gate, is "
            "`arq/tests/test_time_bounded_hold.py`; what T is worth is the PRD's swept curve."),
    # ---- R8's thirteen ---------------------------------------------------- #
    Capability(
        "olla_outer_loop", "arq.rate_control.RateController.observe_window", "call",
        defined_in=("arq/rate_control.py",), status="required",
        why="R8 r1, CLOSED 2026-09-07; moved to the RECEIVE side by WS2.y (2026-09-13): "
            "`AdaptiveLink.observe_delivery` calls `observe_window` (one `observe` per frame, "
            "the window bounded to one step off the waterfall since 2026-12-10, the OLLA pin) from `absorb_window`'s "
            "`feed_outer_loop` with each received burst's decoded frames vs its announced "
            "`burst_len` (plus `observe_silence` on in-session silence), and the offset rides "
            "the reported SNR — receiver-commanded rate, PACTOR CS4/CS5 / VARA ACK2/ACK3. "
            "The explicit-context `observe(point=,snr=,doppler=)` corrects the decoded rung. "
            "Green means CALLED; convergence-to-delivery is proven in "
            "`test_rate_control.py::test_outer_loop_backs_off_a_rung_the_surface_over_prices`."),
    Capability(
        "known_bit_apriori_decode", "arq.link.AdaptiveLink.known_bits", "enabled",
        defined_in=("arq/link.py", "arq/phy.py", "arq/known_frame.py", "fec/known_bits.py",
                    "fec/convolutional.py", "modem/conv_floor_link.py", "modem/split_baud.py"),
        status="required",
        why="P7's a-priori (known-bit) decoding on the robust rungs. REQUIRED since owner gate 15 "
            "of 2026-09-28: the deployable's default is --known-bits crawl, the `structural` "
            "claim on rungs 4/5/6's 96-bit blocks (`station_v0_03.py`, "
            "`known_bits=args.known_bits` -> `AdaptiveLink.known_bits` -> `known_for` -> "
            "`RungLink.receive_burst(known=)` -> the split-baud payload's Viterbi). Receiver-only: "
            "the transmitted burst is bit-identical either way; --known-bits off disables it. "
            "Evidence: real-HF rung 4 won 9 frames / lost 0, 0 false accepts "
            "(`docs/bench_results/known_bits_real_captures_2026-09-28.md`); passband-sim 0 lost on "
            "16/17/18. 'session' stays opt-in: it spends the session-id filter (~2^-16 per robust "
            "window, `known_bits_rung16_2026-09-27.md`). Green means CALLED; that a consistent "
            "claim never turns a decode wrong, and that a claim on noise creates no CRC-valid frame "
            "beyond the analytic rate, are proven in `fec/tests/test_known_bits.py`. The claim is "
            "never made on an IDLE window (`AdaptiveLink.known_for`; row "
            "`known_bits_off_while_idle`)."),
    Capability(
        "known_bits_off_while_idle", "arq.link.AdaptiveLink.known_bits_idle_skips", "call",
        must_be_used_in=(STATION,), status="required",
        why="Owner gate 2026-09-28, item 3(c): `known_for` returns no claim while "
            "`receive(idle=True)`, restoring the parser's version/length gates on the idle null "
            "(`docs/bench_results/integrity_2026-09-28.md`). The restriction itself is "
            "unconditional; this row registers the counter the station's `session` record "
            "reads, so an outing with --known-bits shows the restriction firing. Green means "
            "READ; that no claim is made on an idle window is `arq/tests/test_integrity_receive.py`."),
    Capability(
        "stream_crc32_seal", "arq.compression.seal_stream", "call",
        defined_in=("arq/compression.py",), status="required",
        why="Owner gate 2026-09-28, item 3(a): the end-to-end message CRC-32. `TurnSession` "
            "seals every outgoing stream with it unless the peer's CONNECT/CONNECT_ACK lacks "
            "`CAP_STREAM_CRC32` (`arq/turn.py`). Green means CALLED by the deployable's session "
            "layer; that a corrupt payload behind a valid header is never delivered is "
            "`arq/tests/test_stream_integrity.py` and `scripts/run_integrity_session.py`."),
    Capability(
        "stream_crc32_verify", "arq.compression.open_stream", "call",
        defined_in=("arq/compression.py",), status="required",
        why="The receive half of `stream_crc32_seal`: `TurnSession` commits the completion "
            "marker only for a message whose CRC-32 verifies, and `received_data` hands up only "
            "a verified message. Green means CALLED."),
    Capability(
        "stream_integrity_verdict", "arq.turn.TurnSession.integrity_failed", "call",
        must_be_used_in=(STATION,), status="required",
        why="The receiver's give-up on a message that failed its end-to-end check twice: nothing "
            "delivered, the session torn down with DISCONNECT reason 0x01, and the sender "
            "reports `peer_integrity_abort` + `gave_up`. The station's `session` record reads "
            "both, and its exit verdicts (`delivery_complete` / `gave_up`) already make either "
            "end exit nonzero. Green means READ."),
    Capability(
        "coherent_converged_gate", "arq.phy.decoder_converged", "call",
        defined_in=("arq/phy.py",), status="required",
        why="Owner gate 2026-09-28, item 3(b): `AdaptiveLink._to_frame` -- the one site every "
            "receive path shares -- hands a coherent frame to the parser only if its LDPC "
            "decoder converged, and a Chase-combined look only if the combined decode did. "
            "Before the gate `RungRx.converged` was computed and read by nothing "
            "(`false_accept_2026-09-27.md`). The paired PHY measurement (no correct decode "
            "lost, rungs 0-3, awgn/good/moderate) is `scripts/run_converged_gate.py`. Green "
            "means CALLED."),
    Capability(
        "late_reply_deferral", "arq.turn.TurnSession.late_reply_rule", "call",
        defined_in=("arq/turn.py",), status="required",
        why="H-overlap rule R, default-on 2026-10-25 (owner): the station passes every built reply "
            "through `late_reply_rule` after `refit_for_rung`; a reply ready after the peer's "
            "listen ceiling is withdrawn (27 -> 8 both-keyed intervals, `sim`, "
            "`stream_followups_defaults_2026-10-25.md`). Rule Y stays off. Green means CALLED."),
    Capability(
        "shape_own_decode", "arq.link.AdaptiveLink.reply_shape_entries", "call",
        defined_in=("arq/link.py",), status="required",
        why="B3, owner GO 2026-11-24 (`prd_speculative_decode_bound_2026-11-23.md`); the owner's choice the same day "
            "(`shape_decode_grid_2026-11-24.md`): 'dack' (option A, speculative decodes only for detected-ACK shapes) "
            "is the receiver's only mode since the merge (the A/B arms deleted, owner). The "
            "frame-driven receiver plans its reply-shape decodes in `StreamingReceiver._reply_shape_plan`. Green "
            "means CALLED, not measured."),
    Capability(
        "final_decode_budget", "arq.streaming_rx.StreamingReceiver.final_decode_budget", "enabled",
        defined_in=("arq/streaming_rx.py", "modem/decode_budget.py"), status="opt_in",
        why="B4, owner GO 2026-11-24 (`prd_final_decode_budget_2026-11-24.md`; SP-3's per-window turbo budget ported "
            "from `sp3/turbo-budget`): behind --final-decode-budget (off; FRACTOR_FINAL_DECODE_BUDGET=1 when unset), a "
            "decode that resolves the window spends at most 0.8 of the reply slot at the station's start-up t_symiter, "
            "at least one full frame. Green means the station OFFERS it, not that it is on or measured."),
    Capability(
        "qrm_whiten", "arq.link.AdaptiveLink.whiten", "enabled",
        defined_in=("arq/link.py", "arq/phy.py", "modem/otalink.py"),
        status="opt_in",
        why="Reachable from the deployable behind a documented default-off switch, --whiten "
            "(`station_v0_03.py`, `whiten=args.whiten` -> `AdaptiveLink.whiten` -> `RungLink` "
            "-> `OTALinkConfig(whiten_qrm=True)`). Prewhitening front end for co-channel-carrier "
            "robustness: acquisition, not the equalizer, is the carrier bottleneck (a steady "
            "carrier raises a Schmidl-Cox plateau the timing detector locks onto); whitening "
            "flattens the interferer's spectral spike before acquisition + decode, and unlike "
            "excision's bin-nulling it handles a real spectrally-spread drifting carrier "
            "(real-carrier cliff −3 dB -> <=-15 dB SIR, docs/bench_results/qrm_bench_ftx1f.md). "
            "Default off because flipping it commits both ends and also flattens channel "
            "selectivity the equalizer estimates, untested on a fading HF path — measured on "
            "the flat bench + sim only. FIRST REAL-CARRIER STIMULUS 2026-09-25 and the row "
            "stays: --whiten delivered 0 B at every interferer level from the HackRF's lowest "
            "usable setting to its cap, against 3072 B on clean sessions either side. The sim "
            "cliff above (-3 -> <=-15 dB SIR) is NOT reproduced: a real carrier at ~+0.3 dB of "
            "noise rise deletes the link outright, so the bench never reached a partial regime "
            "where a front end could show. One post-hoc signal, recorded as a hypothesis and "
            "NOT a result -- at the padded receiver with key-downs matched, whiten decoded "
            "18/21 receive windows against the control's 12/22 (Fisher p = 0.045), but the "
            "Wilson intervals overlap, n is 43, the effect is absent at the unpadded receiver, "
            "and the metric was chosen after the pre-registered one (delivered bytes) came "
            "back 0 everywhere (`qrm_carrier_on_radios_2026-09-25.md`). "
            "Registered on `AdaptiveLink.whiten` (the switch), not "
            "`OTALinkConfig.whiten_qrm`: the closure module `arq/phy.py` sets the config field "
            "via `OTALinkConfig(...)` but never re-NAMES it downstream, the same owner-rule "
            "filtering as `qrm_excision`."),
    Capability(
        "ceiling_upshift", "arq.link.AdaptiveLink.ceiling_upshift_db", "enabled",
        defined_in=("arq/rate_control.py", "arq/link.py"),
        status="required",
        why="C3 remedy U1c, owner gate 2026-10-04 (opt-in at D = 5), DEFAULT 5 since 2026-10-06 "
            "(audit A4; `c3_session_cost_2026-10-04.md`). Bound from --ceiling-upshift "
            "(`station_v0_03.py` -> `AdaptiveLink(ceiling_upshift_db=)` -> "
            "`RateController.ceiling_upshift_db`). A clean decode on a robust rung whose reported "
            "SNR is within D dB of that rung's measured estimator ceiling (`ESTIMATOR_CEILING_DB`) "
            "steps the OLLA offset up; 0 disables it. Green means OFFERED, not measured on air."),
    Capability(
        "whiten_fallback", "arq.link.AdaptiveLink.whiten_fallback", "enabled",
        defined_in=("arq/link.py", "arq/phy.py", "arq/streaming_rx.py"),
        status="opt_in",
        why="Conditional whitening v2, owner gate 2026-10-04: GO, opt-in "
            "(`prd_conditional_whitening_2026-10-03.md`). Reachable behind the default-off "
            "--whiten-fallback (`station_v0_03.py` -> `AdaptiveLink(whiten_fallback=)` -> "
            "`RungLink.whiten_fallback`), armed per window by the streaming receiver's reply-gap "
            "line verdict (`StreamingReceiver.capture_burst`). A failed coherent decode is "
            "re-run through the whitening front end and the attempt with more CRC-valid frames "
            "is kept, so it cannot cost a decode (`passband-sim` V1: X = C ∪ W in 72/72 cells; "
            "V2: 0/720 own-audio arms). Default off until bench V3 and the owner's default "
            "decision."),
    Capability(
        "streaming_receive", "arq.streaming_rx.StreamingReceiver.capture_burst", "call",
        defined_in=("arq/streaming_rx.py", "radio/streaming.py"), status="required",
        why="R8 r3, closed by WS2 step 3 (2026-09-13): `RxTurn.receive_streaming` in the "
            "station calls `capture_burst` every turn over the sound-card ring "
            "(`SoundDeviceAudio.streaming_capture` -> `SoundCardStreamingCapture`), so replies "
            "key at the peer's burst end. `--legacy-rx` restores the blocking record for A/B. "
            "Green means CALLED; the on-air timing win is the field campaign's to measure."),
    Capability(
        "scheduled_burst_end", "arq.streaming_rx.StreamingReceiver.scheduled_end", "enabled",
        defined_in=("arq/streaming_rx.py",), must_be_used_in=(STATION,), status="required",
        why="Late-reply fix part c2, owner gate 2026-10-02 (`prd_late_reply_2026-10-02.md`): a "
            "coherent burst's first decoded frame fixes its announced end and the window ends "
            "there, with no reliance on the energy tracker a co-channel carrier blinds. DEFAULT "
            "ON since 2026-10-06 (audit A3, the incumbents' start + known length; v5 R1 +6.5% "
            "suite, bench R3 passed); --no-scheduled-end turns it off. "
            "`--scheduled-end` -> `RxTurn(scheduled_end=...)` -> `StreamingReceiver(scheduled_end=...)`. Green "
            "means OFFERED; `burst_end_reason: announced_end` in the rx record shows it fired."),
    Capability(
        "crawl_burst_detector", "modem.crawl_burst_detector.CrawlBurstDetector", "call",
        defined_in=("modem/crawl_burst_detector.py",), status="required",
        why="O2, owner gate 12 (2026-09-28; landed opt-in 2026-10-05 at +18% receive CPU, "
            "`gate12_session_2026-10-05.md`). DEFAULT ON since 2026-10-06, scoped to IDLE windows "
            "(continuous receive, `continuous_receive_2026-10-06.md`: every straddling 84 s CONNECT "
            "decodes 0.28 s after it ends; -15 dB@4k sessions 8/8 at +0.6% CPU). "
            "`StreamingReceiver._build_crawl_detector` constructs one per window that may decode a "
            "crawl burst (`AdaptiveLink.robust_rx_candidate_links`) and `_frame_driven_poll` feeds "
            "it every poll; the station's `--crawl-detector` / `--crawl-detector-scope` reach it via "
            "`crawl_detector_setting` -> `RxTurn(crawl_detector=...)` -> "
            "`StreamingReceiver(crawl_detector=...)`. Green means CONSTRUCTED on the receive path; "
            "whether it fires on a real band is `crawl_burst_detector_2026-09-28.md`."),
    Capability(
        "continuous_rx_lookback", "arq.streaming_rx.gapless_lookback_s", "call",
        defined_in=("arq/streaming_rx.py", "radio/streaming.py"), must_be_used_in=(STATION,),
        status="required",
        why="Gapless receive (prd_frame_driven_receiver_2026-11-22.md §3.2, owner GO 2026-11-22; it replaced "
            "continuous receive's idle-only lookback of 2026-10-06): a window that follows no key-down of ours opens "
            "where the previous window's search stopped, never before our own last key-up, from the capture's "
            "history ring (`SoundCardStreamingCapture.start(lookback_s=...)`), so no audio between our key-downs "
            "goes unsearched (ARDOP demodulates continuously except while it keys). Default on, `--no-continuous-rx` "
            "turns it off; `RxTurn.receive_streaming` calls it. Green means CALLED; the rx record's `lookback_s` "
            "shows it applied."),
    Capability(
        "v4_peer_callsign", "arq.turn.TurnSession.peer_callsign", "call",
        defined_in=("arq/turn.py",), status="required",
        why="R8 r5a, closed by A4: the `peer` JSONL record at the CONNECT/CONNECT_ACK "
            "transition (`_log_peer_once`) reads it, so a field log can finally say who "
            "answered. Green means READ, not that the callsign is correct on the wire."),
    Capability(
        "v4_peer_capabilities", "arq.turn.TurnSession.peer_capabilities", "call",
        defined_in=("arq/turn.py",), status="required",
        why="R8 r5b, closed by A4: `CAP_V4` goes out on every CONNECT and the peer's byte "
            "is now read into the `peer` log record (`_log_peer_once`). The prior art's rule "
            "(this module's docstring) is that a bit on the wire must be acted on; two of the "
            "four are acted on (`doppler_operand`, and since 2026-09-28 `stream_crc32`, which "
            "decides whether the stream is sealed and verified), and the record makes the "
            "other two at least visible after an outing."),
    Capability(
        "v4_declared_doppler", "arq.turn.TurnSession.declared_doppler", "enabled",
        defined_in=("arq/turn.py",), status="required",
        why="R8 r5's missing *writer*, which the review did not have, closed by A4: the "
            "station built its session without `declared_doppler`, so CONNECT byte 4 always "
            "carried `quantize_doppler(None)` = 255 and negotiation could not happen at "
            "EITHER end. `build()` now passes `declared_doppler=args.doppler` — one keyword "
            "between an existing CLI flag and an existing constructor parameter."),
    Capability(
        "v4_negotiated_doppler", "arq.turn.TurnSession.negotiated_doppler_hz", "call",
        defined_in=("arq/turn.py",), status="required",
        why="R8 r5c, closed by A4: `live()` and the `dry_run()` mirror now use it as the "
            "DECLARED fallback for the effective Doppler (the measured value still wins), and "
            "the `peer` record logs the agreed operand. It returns our own declaration when "
            "the peer never advertised the capability, so a legacy peer is unchanged."),
    Capability(
        "robust_establishment", "arq.link.AdaptiveLink.robust_control_available", "call",
        defined_in=("arq/link.py",), must_be_used_in=(STATION,), status="required",
        why="R8 r6, closed by todo 0.7 (`arq/link.py:723-727` — an IDLE responder now scans "
            "robustly on availability, not on the engaged latch). The station reads it at "
            ":232,254,1026. The register's first green row."),
    Capability(
        "chase_combining", "fec.harq.ChaseCombiner", "call",
        defined_in=("fec/harq.py",), status="required",
        why="R8 r7: constructed and fed on the deployed path (`arq/link.py:179,880`). GREEN "
            "MEANS CALLED, NOT EFFECTIVE — `results/chase_transfer.json` records 0/30 "
            "delivered at SNR@4k −5 dB. Effectiveness is Lane B's M4 work, not this row's."),
    Capability(
        "robust_timing_retry", "modem.split_baud.SplitBaudLink.retime_soft", "call",
        defined_in=("modem/split_baud.py",), status="required",
        why="The robust rungs' CRC-gated payload re-timing (2026-10-01, a defect fix): real SSB "
            "radios deliver the split-baud payload 1.5-3.5 ms early relative to its 300/420 Hz "
            "preamble, and rung 8 decoded 0/4 real frames through IC-7300 -> FTX-1F until "
            "`arq.phy.RungLink.robust_timing_retry` re-timed them (4/4). Cannot lose a frame "
            "the preamble's timing decodes (`robust_payload_timing_2026-10-01.md`)."),
    Capability(
        "robust_dd_retry", "modem.split_baud.SplitBaudLink.dd_candidates", "call",
        defined_in=("modem/split_baud.py",), status="required",
        why="The robust rungs' CRC-gated decision-directed coherent retry (owner gate 2026-10-12, "
            "`prd_fst4_robust_rung_2026-10-12.md` §5a): `arq.phy.RungLink.robust_dd_retry`, the "
            "station's `--robust-dd-retry`, default on since the owner gate of 2026-10-13. Measured "
            "+0.8-2.7 dB on rungs 4/7/8/9 (`sim`) and +17% frames on the real-HF corpus as "
            "this fallback (`dd_robust_corpus_2026-10-12.md`); cannot lose a frame."),
    Capability(
        "jurisdiction_band_plans", "radio.band_plan._check_elsewhere", "call",
        defined_in=(), status="opt_in",
        why="O-jur option C (owner GO 2026-10-17; `jurisdiction_survey_2026-10-17.md`): the station's "
            "`--jurisdiction` (and `--licence-class`) checks every key-down against the US, Canadian, "
            "Australian or German data segments in `radio/jurisdictions.py`; JA, the default, is "
            "`JA_SEGMENTS` unchanged. An unknown jurisdiction or class refuses."),
    Capability(
        "file_send", "radio.inbox.read_message_file", "call",
        defined_in=("radio/inbox.py",), status="opt_in",
        why="H-file (owner 2026-10-24; `prd_file_send_2026-11-06.md`): `--message-file PATH` sends a file's "
            "bytes in place of `--message`, read and bounded (200 kB) in `main` before any radio opens. "
            "No file name on the wire."),
    Capability(
        "inbox", "radio.inbox.write_delivery", "call",
        defined_in=("radio/inbox.py",), status="opt_in",
        why="H-file: `--inbox DIR` (`$FRACTOR_INBOX`) makes the responder write each verified delivery "
            "(`TurnSession.received_data`, the stream CRC-32) and a sidecar; an undelivered session leaves "
            "the sidecar only. Default unset: stdout's `received:` line is the only record."),
    Capability(
        "tiered_control", "arq.link.AdaptiveLink._connect_tier", "call",
        defined_in=(), status="required",
        why="H-ctl (owner GO 2026-10-17; `prd_hctl_tiered_control_2026-10-17.md`): the robust CONNECT is a "
            "ladder of attempts (rung 7's short geometry, rung 5, rung 6) and lean control is sized by the "
            "peer's report. The v5 protocol since W-v5 B4 (2026-10-22): unconditional, the switch deleted after B7."),
    Capability(
        "compact_deep_data", "arq.frame.Frame.to_compact_bits", "call",
        defined_in=("arq/frame.py",), status="required",
        why="W-v5 item 3 (owner GO 2026-10-17; `prd_wire_v5_2026-10-13.md`): DATA on the crawl rungs' 96-bit "
            "block is the compact deep DATA frame, 5 payload bytes against v4's 1. The v5 protocol since "
            "W-v5 B4 (2026-10-22): unconditional, the switch deleted after B7."),
    Capability(
        "measured_turnaround", "arq.link.AdaptiveLink.measured_turnaround_s", "call",
        defined_in=("arq/link.py",), status="required",
        why="Frame v9 (owner 2026-11-28, BACKLOG 4b, \"measure, don't declare\"): the receiver keeps the starts of the "
            "replies it decodes and publishes their 90th percentile plus the guard as the peer's turnaround, which the "
            "session adopts after two (`arq.link.absorb_window`); A5's declared CONNECT byte is deleted. PACTOR's master "
            "measures the slave's response time; VARA's timing is automatic."),
    Capability(
        "own_doppler_operand", "arq.link.AdaptiveLink.own_doppler_close_window", "call",
        defined_in=(), status="required",
        why="G1 D2 (owner 2026-12-08, `prd_g1_receiver_doppler_2026-12-08.md`): where the peer's report carries no "
            "Doppler, the command's operand is this end's own reading once two consecutive multi-frame receive windows "
            "agree within 0.05 Hz (PACTOR's step-up count on the gate's input); `absorb_window` closes each window."),
    Capability(
        "robust_call", "arq.link.AdaptiveLink.call_coherent_first", "enabled",
        defined_in=("arq/link.py",), status="required",
        why="4b (`prd_connection_setup_2026-11-25.md` §2 item 1): every CONNECT flies the robust family where robust "
            "control is negotiated (`AdaptiveLink._robust_call`, called inside the link), one H-ctl tier deeper per "
            "unanswered call, capped at 300 s of calling (`TurnConfig.call_cap_s`); coherent-first establishment and its "
            "retry trigger are deleted. The leaf is the call's one override the station sets, the peer memory's coherent "
            "first call (owner 2026-11-28), since the probe cannot see a call inside its defining module."),
    Capability(
        "dead_rungs", "arq.dead_rungs.DeadRungs", "call",
        defined_in=("arq/dead_rungs.py",), status="required",
        why="Rate control revision 3 step 2, the narrower form (owner 2026-11-27; ported 2026-11-29 for BACKLOG 2s): Mercury's "
            "dead-rung ledger at each direction's receiver replaces the silence term; `absorb_window` feeds it every window "
            "and `command_for` commands the best live rung (`_commanded_for`). The leaf is the ledger the link constructs (the probe cannot see `_feed_ledger`'s call inside its own module). The module `arq/dead_rungs.py` is new in the "
            "deployable's closure (69 to 70)."),
    Capability(
        "short_connect", "arq.link.AdaptiveLink.connect_address_fn", "enabled",
        defined_in=("arq/link.py", "arq/frame.py"), status="required",
        why="4b's short robust CONNECT and CONNECT_ACK (owner 2026-11-29, `prd_compact_connect_2026-11-29.md`): rung 7's "
            "96-bit block carries the call (4.16 s, not 6.5 s) wherever the v9 payload re-encodes losslessly "
            "(`Frame.short_connect_fits`, chosen inside the link by `_short_form_geom`), the target in the CRC seed. The "
            "leaf is the address the parser needs, which `arq.stack.build_stack` wires for the station and every harness."),
    Capability(
        "coherent_answer", "arq.link.ANSWER_COHERENT_ABOVE_DB", "call",
        defined_in=("arq/link.py",), status="required",
        why="4b's strong-path improvement (owner 2026-11-28): a callee that measured the robust call at or above "
            "`ANSWER_COHERENT_ABOVE_DB` answers on the coherent anchor (2.0 s, not rung 7's 6.5 s; `_answer_coherent`, "
            "inside the link). The leaf is the line itself, which the station's peer memory also reads."),
    Capability(
        "drive_calibration", "radio.drive_calibration.calibrate", "call",
        defined_in=("radio/drive_calibration.py",), status="required",
        why="P-drive (owner gate 2026-10-18, `prd_drive_calibration_2026-10-18.md`): the station's "
            "`--calibrate-drive` keys an ALC ramp at bring-up and keys the coherent rungs at the last drive "
            "with the ALC at rest (rule R3 since the owner's B2, 2026-10-21). Default on since 2026-10-22 (A1), after "
            "every P-drive leg flew (`ftx1f_10w_ramp_2026-10-22.md`); `--no-calibrate-drive` turns it off."),
    Capability(
        "ramp_listen_before_talk", "modem.channel_busy.busy_in_window", "call",
        defined_in=("modem/channel_busy.py",), status="required",
        why="P-drive's open step, built 2026-10-21 after bench session 184 lost a CONNECT to the peer's ramp: with "
            "`--calibrate-drive` the station listens one window before the ramp and waits while another station is "
            "keying (`_ramp_listen_before_talk`, fail open at 180 s). Default on with the calibration since 2026-10-22."),
    Capability(
        "expected_end_decode", "arq.streaming_rx.StreamingReceiver.expected_end_decode", "enabled",
        defined_in=("arq/streaming_rx.py",), status="required",
        why="H-ceil (owner GO 2026-10-19: behind a flag; `crawl_expected_end_2026-10-18.md`): the station's "
            "`--expected-end-decode` schedules a DATA window's crawl decode at the commanded rung's frame end "
            "only; -20 dB coded sessions 0.35x (`h_ceil_flag_2026-10-19.md`, `passband-sim`). Default on since the owner's GO of 2026-10-21."),
    Capability(
        "anchor_slot_cap", "arq.link.AdaptiveLink.anchor_slot_cap", "enabled",
        defined_in=("arq/link.py",), status="required",
        why="R-anchor (`r_anchor_rerun_2026-10-21.md`): the anchor pass capped at 2 slots in control and idle "
            "windows; 41-53% less deep-session receive CPU, outcomes unchanged. Default-on since its protosim leg held "
            "(owner C1, 2026-10-21, `r_anchor_c1_default_2026-10-21.md`); `--anchor-slot-cap 0` turns it off."),
    Capability(
        "stream_session", "arq.turn.TurnSession.append", "call",
        defined_in=(), status="required",
        why="O5-2 (owner 2026-10-23, ARDOP/VARA ARQ's model): with a host behind `fractor_tnc.py` the "
            "station's session is a stream session, the host's bytes both ways as CRC-32 records, open "
            "until a host closes or it idles out (`station_v0_03.stream_exchange`)."),
    Capability(
        "addressed_connect", "arq.turn.callsign_crc16", "call",
        defined_in=(), status="required",
        why="W-v5 item 4 (owner GO 2026-10-17, `prd_wire_v5_2026-10-13.md`): CONNECT carries a target CRC16 "
            "and a packed callsign (Mercury's CALL); a responder answers only a CONNECT naming it or no one. "
            "The v5 protocol since W-v5 B4 (2026-10-22), unconditional since B7; the station's `--target` "
            "names the called station."),
    Capability(
        "reply_sized_search", "arq.link.AdaptiveLink.reply_sized_search", "enabled",
        defined_in=("arq/link.py",), status="required",
        why="H-dack20 (owner GO 2026-10-19: behind a flag; `dack_trace_2026-10-18.md`): the station's "
            "`--reply-sized-search` sizes the detected-ACK search from the measured reply time (RFC 6298 SRTT + "
            "4 RTTVAR with a doubling backoff, 3-12 s) instead of the fixed 3 s. Default off until its fading "
            "and two-way legs run."),
    Capability(
        "drive_rule_r3", "radio.drive_calibration.pick_r3", "call",
        defined_in=("radio/drive_calibration.py",), status="required",
        why="P-drive option 2 (owner 2026-10-18, `prd_drive_calibration_2026-10-18.md` section 6): the one drive "
            "rule since the owner's B2 (2026-10-21; the rule option deleted): it caps only an ALC that jumps "
            "abruptly (the FTX-1F) and keys a gradual-ALC rig (the IC-7300) at the natural drive. Called "
            "whenever the station calibrates."),
    Capability(
        "top_rung_calibrated_drive", "arq.link.AdaptiveLink.drive_calibrated", "enabled",
        defined_in=("arq/link.py", "arq/rate_control.py", "arq/protosim.py", "arq/wallclock_sim.py"),
        status="required",
        why="T-qam (owner gates 2026-10-18, 'land, calibrated only' then 'make the newest rung "
            "selectable'): rung 15 flies only in the direction whose transmitter keys at a calibrated "
            "drive. On by default since A13 (owner 2026-12-11, `prd_calibrated_default_2026-12-11.md`; "
            "`--no-top-rung` the opt-out): the station sets it where rung 15's own drive costs at most 1 dB "
            "of radiated power (the ramp's measured d) or `--tx-peak` is set, and advertises "
            "CAP_CALIBRATED_DRIVE (CONNECT bit 6) so the peer maps that direction the same way "
            "(`AdaptiveLink._rung_for(keyer=)`)."),
    Capability(
        "limp_mode_calibrated_family", "arq.turn.TurnSession.advertise_calibrated_family", "call",
        defined_in=("arq/link.py", "arq/rate_control.py", "arq/turn.py"), status="required",
        why="A13 Step 2 (owner 2026-12-11): limp mode, a band with no calibration (no stored drive, no ramp, no "
            "`--tx-peak`), withholds rungs 0 and 15. The station clears it and CAP_CALIBRATED_FAMILY (CONNECT bit "
            "3) in limp mode, and the peer maps that direction without them (`AdaptiveLink._rung_for(keyer=)`)."),
    Capability(
        "ptt_guard", "radio.hardware.HamlibRig.ptt_guard", "enabled",
        defined_in=("radio/hardware.py", "radio/ptt_guard.py"), status="required",
        why="O1 fix (owner gate 2026-10-18, `prd_ptt_guard_2026-10-18.md`): a `kill -9` latched CAT PTT on "
            "two Icoms (`o1_kill9_ptt_latch_2026-10-17.md`); the station builds its `HamlibRig` with "
            "`ptt_guard=True`, so `start` spawns `radio.ptt_guard` to send `T 0` and stop rigctld when the "
            "station dies."),
    Capability(
        "detected_ack", "modem.detected_ack.DetectedAck", "call",
        defined_in=("modem/detected_ack.py",), status="required",
        why="The known-sequence ACK (`prd_ack_ir_2026-09-29.md`; SHIPPED default-on by owner "
            "gate 2026-09-30 on `sim` 44/0 and RF-bench 6 of 8 pairings). Built by "
            "`arq.link.DackPhy`, keyed and detected by `AdaptiveLink` when the session marks an "
            "all-received KEEPALIVE; the station's `--detected-ack` defaults on and it is "
            "negotiated as CAP_DETECTED_ACK. Untested on real-HF noise and fading: kill rule "
            "in the PRD."),
    Capability(
        "carrier_channel_sounding", "modem.carrier_channel.measure_carrier_channel", "call",
        defined_in=("modem/carrier_channel.py",), status="parked",
        why="An instrument, not a station capability: it measures a standard time station's "
            "CARRIER, which the station never transmits or receives "
            "(`docs/reference/prd_channel_sounding.md` §5.1). It lives in `modem/` to share "
            "`modem.doppler`'s estimators and conventions rather than fork them, which is "
            "exactly the shape that has been mistaken for an oversight before."),
    Capability(
        "wideband_channel_sounding", "modem.wideband_channel.measure_wideband_channel",
        "call", defined_in=("modem/wideband_channel.py",), status="parked",
        why="The active leg's extraction (`docs/reference/prd_channel_sounding.md` §7.3): "
            "known-payload least squares over our OWN transmitted frames, giving h(tau, t), "
            "delay spread against a measured pulse-shaping floor, PER-TAP Doppler and the "
            "scattering function. An instrument, not a station capability — the station "
            "decodes frames, it does not sound channels, and nothing on its import closure "
            "calls this. It lives in `modem/` to share `modem.doppler`'s estimators and "
            "`modem.channel_est`'s least squares rather than fork them. Driven by "
            "`scripts/extract_sounding_channel.py`."),
    Capability(
        "differential_modulation", "modem.differential_link.DifferentialLink", "call",
        defined_in=("modem/differential_link.py",), status="parked",
        why="WS-P/P1's Research step (CLAUDE.md): the non-coherent DBPSK/DQPSK + DS-spread "
            "family the incumbents use below their coherent levels, built so the mid-ladder "
            "hole could be measured rather than argued about. Parked, not wired: adding a "
            "rung is design-gated and the owner has not gated it, and the measurement "
            "(`docs/bench_results/differential_midladder_2026-09-22.md`) says it FAILS its "
            "own kill gate. Driven by `scripts/run_differential_rungs.py`."),
    Capability(
        "splitbaud_fine_cfo", "modem.fsk_acquisition.FSKAcquirer.fine_cfo_baseline_s",
        "enabled", defined_in=("modem/fsk_acquisition.py",), status="required",
        why="Defect fix 2026-09-22: the FSK acquirer's coarse CFO grid (2.5 Hz) was an order "
            "of magnitude finer than its per-symbol resolution (~24 Hz at pre-baud 23.81), so "
            "the estimate carried a standing error a dial offset could not move. Armed by "
            "`SplitBaudLink.__init__` from `SplitBaudConfig.fine_cfo_baseline_s`, whose "
            "default is on, so rungs 4/5/6 reach it through `RungLink` on every receive; "
            "`None` there restores the pre-fix receiver, and the floor rungs v4-9-v4-15 "
            "(`FloorOTALink`) never arm it, which keeps their published depths intact. Receiver-only — the emitted burst "
            "is byte-for-byte unchanged, guarded by "
            "`test_split_baud.py::test_fine_cfo_leaves_the_transmitted_burst_bit_identical`. "
            "Measured in `docs/bench_results/splitbaud_fine_cfo_2026-09-22.md`; driven by "
            "`scripts/run_splitbaud_fine_cfo.py`."),
    Capability(
        "split_baud_mary_payload", "modem.split_baud.SplitBaudConfig.payload_m", "enabled",
        defined_in=("modem/split_baud.py",), status="parked",
        why="" "MEASURED CONTRADICTION 2026-09-25, recorded rather than silently carried: the SHIPPED "
            "ladder sets this to a non-default value on rungs 7/8/9 (payload_m 32/8/8, "
            "payload_f0 307.7/400/300, payload_tone_spacing 34.2/200/100), so the capability is "
            "NOT dead and `parked` -- whose contract is 'must be dead' -- overstates it. The "
            "probe cannot see it and is not at fault: the values live in string-keyed spec dicts "
            "(`modem/split_baud.py:561,580,584`) selected by rung index from outside, and a dict "
            "entry is not a keyword binding; the one site that DOES bind it as a keyword is this "
            "row's own `defined_in`, which the closure correctly excludes. Re-pointing needs a "
            "probe that can express 'the shipped ladder selects this spec by index', which the "
            "call/enabled/constructed set cannot say cleanly -- an owner call, since a WRONG "
            "green here is worse than a known-wrong row. `t2_register_triage_2026-09-25.md`. "
            "WS-P's mid-ladder measurement (prd_midladder_split_acq_2026-09-22.md): an "
            "M-ary payload behind the SAME binary L192 preamble the ionosphere validated, "
            "so the −10…0 dB hole could be measured rather than argued about. Parked, not "
            "wired: every shipped crawl rung leaves it `None` (== the preamble's m=2, "
            "bit-identical), and appending rung 7 is a separate owner gate. Measured "
            "56.7 bps at a −10.0 dB@4k floor, FER 0.070 over 128 seeds on ccir_moderate "
            "(`docs/bench_results/midladder_split_acq_2026-09-22.md`); driven by "
            "`scripts/run_midladder_split_acq.py`."),
    Capability(
        "split_baud_payload_comb", "modem.split_baud.SplitBaudConfig.payload_tone_spacing",
        "enabled", defined_in=("modem/split_baud.py",), status="parked",
        why="" "MEASURED CONTRADICTION 2026-09-25, recorded rather than silently carried: the SHIPPED "
            "ladder sets this to a non-default value on rungs 7/8/9 (payload_m 32/8/8, "
            "payload_f0 307.7/400/300, payload_tone_spacing 34.2/200/100), so the capability is "
            "NOT dead and `parked` -- whose contract is 'must be dead' -- overstates it. The "
            "probe cannot see it and is not at fault: the values live in string-keyed spec dicts "
            "(`modem/split_baud.py:561,580,584`) selected by rung index from outside, and a dict "
            "entry is not a keyword binding; the one site that DOES bind it as a keyword is this "
            "row's own `defined_in`, which the closure correctly excludes. Re-pointing needs a "
            "probe that can express 'the shipped ladder selects this spec by index', which the "
            "call/enabled/constructed set cannot say cleanly -- an owner call, since a WRONG "
            "green here is worse than a known-wrong row. `t2_register_triage_2026-09-25.md`. "
            "The other half of `split_baud_mary_payload`, and the wall that capped it at "
            "m=8: `m` tones from f0=300 at the shipped 120 Hz comb reach 2100 Hz for m=16, "
            "past Nyquist at the deployed robust fs=4000. Narrowing the PAYLOAD's comb to "
            "the orthogonal minimum 1/T (the preamble keeps its own 120 Hz) carries 16 and "
            "32 tones at fs=4000 and 64 at fs=8000. Parked with its sibling: every shipped "
            "crawl rung leaves it `None` (== the preamble's 120 Hz, bit-identical), and the "
            "rung append is an owner gate. Measured "
            "(`docs/bench_results/mary_order_sweep_2026-09-22.md`); driven by "
            "`scripts/run_mary_order_sweep.py`."),
    Capability(
        "split_baud_payload_f0", "modem.split_baud.SplitBaudConfig.payload_f0",
        "enabled", defined_in=("modem/split_baud.py",), status="parked",
        why="" "MEASURED CONTRADICTION 2026-09-25, recorded rather than silently carried: the SHIPPED "
            "ladder sets this to a non-default value on rungs 7/8/9 (payload_m 32/8/8, "
            "payload_f0 307.7/400/300, payload_tone_spacing 34.2/200/100), so the capability is "
            "NOT dead and `parked` -- whose contract is 'must be dead' -- overstates it. The "
            "probe cannot see it and is not at fault: the values live in string-keyed spec dicts "
            "(`modem/split_baud.py:561,580,584`) selected by rung index from outside, and a dict "
            "entry is not a keyword binding; the one site that DOES bind it as a keyword is this "
            "row's own `defined_in`, which the closure correctly excludes. Re-pointing needs a "
            "probe that can express 'the shipped ladder selects this spec by index', which the "
            "call/enabled/constructed set cannot say cleanly -- an owner call, since a WRONG "
            "green here is worse than a known-wrong row. `t2_register_triage_2026-09-25.md`. "
            "The payload's lowest tone, and the other half of `split_baud_payload_comb`. "
            "`NoncoherentFSK` restarts each symbol's phase, so unless every tone completes "
            "whole cycles in one symbol the boundary step repeats at the baud rate and "
            "radiates a ladder of splatter lines far outside the comb -- which is what "
            "actually sets this family's -26 dB width. Snapping f0 onto the 1/T grid takes "
            "the m=8 payload from 1601.6 to 586.9 Hz and the m=64 comb from 3972.7 (illegal "
            "under 47 CFR 97.307) to 2150.4, for no measurable FER "
            "(`docs/bench_results/mary_order_sweep_2026-09-22.md`). Parked with its two "
            "siblings: every shipped crawl rung leaves it `None`, and the shipped 120 Hz comb "
            "cannot use it anyway (120*T = 2.1). Driven by `scripts/run_mary_order_sweep.py`."),
    Capability(
        "doppler_shift_estimator", "modem.doppler.estimate_doppler_shift_hz", "call",
        defined_in=("modem/doppler.py",), status="parked",
        why="The companion to the live spread estimator, recovering the bulk shift that `|R|` "
            "discards. Parked because the station has no use for it — acquisition already "
            "removes a bulk carrier offset. It answers whether a real path's shift differs "
            "from the zero every `channel_sim` profile assumes (PRD §5.1); on 2026-09-18 four "
            "of five paths did, at 3.9-14.8 sigma."),
    Capability(
        "ir_harq", "fec.harq.IRReceiver", "call",
        defined_in=("fec/harq.py",), status="parked",
        why="R8 r9: incremental redundancy is built and tested; the turn protocol retransmits "
            "whole frames. The ladder transmits whole codes (rungs 1-3 the full rate-1/2 "
            "802.11n code), so there is no withheld parity for IRScheme to reveal; the "
            "extension design that would supply it was falsified at the station chain "
            "2026-09-30 (`prd_ir_harq_extension_2026-09-30.md`)."),
    Capability(
        "ir_extension", "fec.ir_extension.IRExtension", "call",
        defined_in=("fec/ir_extension.py",), status="parked",
        why="IR by code extension (2026-09-30). Measured before wiring and falsified: one exact "
            "432-bit increment rescues 0-13% of the station chain's lost frames against a 45% "
            "kill line -- losses are outages, not near misses. Kept for its reproducer "
            "`scripts/run_ir_rescue_chain.py` (`prd_ir_harq_extension_2026-09-30.md`)."),
    Capability(
        "hardware_class_gate", "arq.rate_control.OperatingPoint.hardware_class", "enabled",
        defined_in=("arq/rate_control.py",), status="parked",
        why="R8 r10: every rung on `DEFAULT_LADDER` is `'any'`, so the gate is inert. Parked "
            "rather than deleted — removing it changes `OperatingPoint`'s shape and "
            "`RateController.__init__`'s signature for a one-dict-lookup guard."),
    Capability(
        "break_frame", "arq.frame.FrameType.BREAK", "constructed",
        defined_in=("arq/frame.py",), status="parked",
        why="R8 r11: the codepoint and the receive branch stay (leniency toward a future "
            "peer); emitting BREAK is what caused the live-lock `prd_turn_protocol.md` §M2 "
            "records closing. Banner home `arq/frame.py` is Lane B's under P2's D-3 ownership "
            "collapse — see `test_parked_capabilities_carry_a_banner`."),
    Capability(
        "freq_hopping", "modem.fsk_floor.NoncoherentFSK.n_hops", "enabled",
        defined_in=("modem/fsk_floor.py",), status="parked",
        why="R8 r12: `n_hops` defaults 1 and nothing raises it (its one driver, "
            "`scripts/run_freq_hop_diversity.py`, went with the floor family, deleted 2026-10-11). "
            "Parked — hopping needs a band plan and a channel-agility story the project "
            "has not written."),
    Capability(
        "inburst_n0_snr", "modem.snr.fsk_inburst_snr4k", "call",
        defined_in=("modem/snr.py",), status="required",
        why="Owner gate 2026-09-15: the floor and crawl rungs measure SNR inside the burst, from "
            "the tone dimensions a symbol does not occupy, so an undetectable prior tail cannot "
            "bias the deep-SNR report. Called by "
            "`modem/split_baud.py` on every decode; `arq.link.AdaptiveLink._window_snr` reports "
            "it for a CRC-valid frame (`docs/bench_results/ws2_on_air_2026-09-14.md`)."),
    Capability(
        "crawl_fer_surface", "arq.fer_surface_crawl.FER_SURFACE", "call",
        defined_in=("arq/fer_surface_crawl.py", "scripts/run_crawl_fer_surface.py"),
        status="required",
        why="Owner gate 2026-09-17 option (b): the crawl rungs 4-6 are priced on their measured "
            "FER curves below +4 dB@4k, the rule the coherent rungs use, instead of being admitted "
            "at a fixed floor + margin. Read by `arq.rate_control.expected_fer` on every crawl "
            "selection (`docs/bench_results/ws2_on_air_2026-09-14.md`)."),
    Capability(
        "crawl_keydown_pricing", "arq.airtime.CostModel.keydown_goodput_bps", "call",
        defined_in=("arq/airtime.py",), status="required",
        why="Owner gate 2026-09-18: a lost crawl key-down costs 48.0 s (se 2.6) of session time "
            "against the 30.2 s one turn charges, so `CostModel.keydown_goodput_bps` prices it at "
            "1.59 turns. Reached through every crawl goodput ranking; coherent pricing untouched."),
    Capability(
        "peer_control_rung_pass", "arq.link.AdaptiveLink.control_rung_rescues", "call",
        defined_in=("arq/link.py",), status="required",
        why="Owner gate 2026-09-18: robust lean control flies a rung the rate command does not "
            "track (62 unheard out-of-plan control bursts in 10 of 64 head sessions), so "
            "`rx_pass_plan` carries it. Called by `AdaptiveLink.rx_pass_plan` on every receive."),
    Capability(
        "short_control_frame", "arq.link.AdaptiveLink.short_control_rxs", "call",
        defined_in=("arq/link.py",), status="required",
        why="A7 (a), owner gate 2026-09-26: while C1 S2 has armed a fade fallback, lean control "
            "rides rung 7's geometry at the 96-bit lean block and an L48 preamble (4.16 s), and "
            "an armed receiver tries that candidate first on every window. Both halves live in "
            "`AdaptiveLink.transmit`/`receive`, which every station key-down and window goes "
            "through; the station's telemetry reads the counters. Green means CALLED. That it "
            "WORKS is `arq/tests/test_short_control_frame.py` (round trip, routing, precedence, "
            "false accepts) and `docs/reference/prd_short_payload_frame.md` step 3 (a)."),
    Capability(
        "conv_floor_link", "modem.conv_floor_link.ConvFloorLink", "call",
        defined_in=("modem/conv_floor_link.py",), status="required",
        why="R8 r13 corrected, and then corrected again: the CLASS is on the ladder "
            "(`modem/split_baud.py:224` builds it for rungs 4/5/6), so this row is green. "
            "What is NOT on the ladder is the K=15 `k15_r12` −30 dB recipe — split-baud pins "
            "`k9_r13`, which `test_split_baud.py::test_the_robust_rungs_pin_k9_r13` guards."),
    # ---- the extras the review's R9 and todo 2.1 name ---------------------- #
    Capability(
        "turn_state_listening", "arq.turn.TurnSession.is_listening", "branched",
        defined_in=("arq/turn.py",), must_be_used_in=(STATION,), status="required",
        why="R9: `TurnState.LISTENING` was assigned (`arq/turn.py:1521,1532`) and consulted "
            "nowhere. Lane B's `TurnSession.is_listening` gives the enum its first reader "
            "inside `arq/turn.py`; the row asks the harder question — does the DEPLOYABLE "
            "decide on it? A4 answered it: `station_v0_03._state_label` branches on "
            "`sess.is_listening` for the log's state field, which a line that merely printed "
            "the value would not have done."),
    Capability(
        "version_mismatch_log", "arq.link.AdaptiveLink.peer_version_mismatch", "branched",
        defined_in=("arq/link.py",), must_be_used_in=(STATION,), status="required",
        why="W-v5 B3 (2026-10-22): a CRC-valid frame from a peer on another frame version is "
            "recorded by the link (`peer_version_mismatch`) and the station logs it once and "
            "says both ends must run the same version. Was `known_dead` since review 2.9."),
    Capability(
        "turbo_robust_acq", "modem.turbo_robust_acq.RobustAcqOTALink", "call",
        defined_in=("modem/turbo_robust_acq.py",), status="parked",
        why="A 14th orphan of exactly R8's shape that the review missed: deep-SNR tone-preamble "
            "acquisition for the coherent turbo mode, reached only by "
            "`scripts/run_turbo_robust_acq_validation.py`. Superseded in practice by "
            "split-baud's own preamble, so parked rather than wired."),

    # ---- the 2026-09-21 audit's additions ---------------------------------- #
    Capability(
        "pedestal_audit", "arq.pedestal_audit.audit_session", "call",
        defined_in=("arq/pedestal_audit.py",), status="parked",
        why="An instrument, not a station capability — the same shape as "
            "`modem.carrier_channel` and `modem.wideband_channel`, and the row its own module "
            "docstring asks for. The station transmits and decodes; it does not audit its own "
            "airtime, and nothing on the deployable's import closure calls anything here. It "
            "lives in `arq/` to consume `arq.turn.TurnSession` and `arq.phy.RungLink` directly "
            "rather than fork their arithmetic, which is the property that makes the audit "
            "worth trusting — and the property that would make a `modem/`-style relocation "
            "worse, not better. Run it with `python -m arq.pedestal_audit`; findings and the "
            "four gated proposals are in `docs/reference/prd_pedestal_2026-09-21.md`. Parked "
            "on arrival rather than after the fact, which is the first time that has happened "
            "in this register."),
    Capability(
        "protocol_simulator", "arq.protosim.run_one", "call",
        defined_in=("arq/protosim.py",), status="parked",
        why="T6 (2026-09-23): the seeded, virtual-clock protocol simulator — the real "
            "`TurnSession`/`AdaptiveLink` on `WallClockSim`'s clock with the PHY replaced by a "
            "replay of the measured FER surfaces. An instrument, not a station capability, the "
            "same shape as `pedestal_audit`: the station keys a radio and never simulates its "
            "peer. Run it with `python -m arq.protosim` or `scripts/run_protosim.py`; the "
            "validation (it reproduces H6) is "
            "`docs/bench_results/protosim_t6_2026-09-23.md`."),
    Capability(
        "ip_tunnel", "net.tunnel.PacketCodec", "call",
        defined_in=("net/tunnel.py", "radio/tun.py"), status="parked",
        why="An entire top-level package outside every register row until 2026-09-21: `net/` is "
            "piece #1 of the SSH/IP-over-radio stretch goal (`docs/archive/ssh_over_radio.md`). "
            "`PacketCodec`/`pump_tx`/`pump_rx` and the TUN device `radio/tun.py` are reached by "
            "`net/tests/test_tunnel.py` and the archived one-off "
            "`scripts/bench/run_fractor_tunnel.py` — by no script and by nothing on the "
            "station's closure. Parked, not deleted: the codec is pure `arq.frame` logic that "
            "still round-trips, and its own docstring records the blocker — two-way operation "
            "waits on the turn protocol, which now exists, so this is a resumable stretch goal "
            "rather than a dead end. Nothing claims it works over the air."),
    Capability(
        "eq_span_override", "arq.link.AdaptiveLink.n_taps", "enabled",
        defined_in=("arq/link.py", "arq/phy.py", "modem/turbo_qam.py", "modem/turbo_qam_fs.py"),
        status="opt_in",
        why="Reachable from the deployable behind a documented default-unset switch, --taps "
            "(`station_v0_03.py`, `n_taps=getattr(args, 'taps', None)` -> `AdaptiveLink.n_taps` "
            "-> `RungLink` -> `replace(cfg, n_taps=...)`), following the `qrm_excision` shape "
            "exactly and registered on `AdaptiveLink.n_taps` for the same lesson-1 reason: "
            "`arq/phy.py` never NAMES `QAMTurboConfig`, so a row on the config field would read "
            "DEAD however well it was wired. Unset by default, meaning each rung's shipped "
            "`turbo_config.n_taps` of 6 — this row asserts the flag is REACHED, not that any "
            "default moved. (The station defaulted it to 12 from the 2026-09-13 gate until the "
            "2026-09-27 gate reversed that: 12 taps lost 12/0 frames to 6 on the real coherent "
            "captures and was the worst arm on every sky flight that day; `--taps 12` stays the "
            "opt-in for the FTX-1F receive case.) It exists because the measured winning config "
            "could not be flown at all: on "
            "the IC-7300 -> FTX-1F path the shipped 6 taps score 0/3 on rungs v4-2 and v4-1 where 12 "
            "score 3/3 (two stacked impairments — that transmitter needs T/2 SPACING, which 6 "
            "taps already give, and that receiver additionally needs SPAN). Wider is NOT "
            "monotonically better, which is why this is an override and not a new default: 2560 "
            "paired trials (McNemar, 2026-09-13) put T/2 6 -> 12 free (p=0.136, +11 ccir_good "
            "p=0.001, +18 QPSK rung v4-4 p=0.0001) and 12 -> 20 at -50 (p=1.65e-13). Moving the "
            "ladder's own default is an owner gate and has NOT been taken."),
    Capability(
        "tap_lead_adaptive", "modem.turbo_qam.QAMTurboConfig.tap_lead_max", "enabled",
        defined_in=("modem/turbo_qam.py", "modem/turbo_qam_fs.py"),
        status="required",
        why="DEFAULT ON in the deployable since 2026-09-27 (owner gate, `docs/devlog.md` "
            "'Owner gates taken 2026-09-27' item 1): every coherent rung's `turbo_config` in "
            "`arq/rate_control.py` ships `tap_lead_max=4, tap_lead_fallback=True`, so the bare "
            "`RungLink(rung)` the station builds carries it and `--tap-lead-max` (`station_v0_03.py`, "
            "`tap_lead_max=getattr(args, 'tap_lead_max', None)` -> `AdaptiveLink.tap_lead_max` -> "
            "`RungLink` -> `replace(cfg, tap_lead_max=...)`) was the OVERRIDE until the flag audit deleted it (2026-10-21): `--tap-lead-max 0` "
            "rebuilds the pre-gate causal receiver. Promoted from opt_in on three lines of "
            "evidence: bench 1742 won / 3 lost over the ladder and 0 lost in 34 560 paired chain "
            "blocks (`adaptive_alignment_2026-09-27.md`, `chain_surface_aligned_2026-09-27.md`), "
            "the real-HF corpus 8/0 (p = 0.0078), and rung 3 at Taiwan the same day 8/64 -> 19/64 "
            "frames, 11 won / 0 lost. It is the per-frame form of `tap_lead`: "
            "`QAMTurboLink.select_tap_lead` fits a wider window to the frame's own training "
            "symbols and picks the lead whose n_taps-wide sub-window captures the most energy "
            "(MIL-STD-188-110 / STANAG 4285 reference-tap placement off a probe-trained estimate); "
            "a FIXED lead was refused because it is channel-dependent (2 rescues ccir_moderate and "
            "loses on ccir_poor, `tap_lead_column_2026-09-23.md`). `QAMTurboConfig()`'s own "
            "default stays 0 so every config built outside the ladder is byte-identical to before."),

    Capability(
        "tap_lead_fallback_all", "modem.turbo_qam.QAMTurboConfig.tap_lead_fallback_all", "enabled",
        defined_in=("modem/turbo_qam.py", "modem/turbo_qam_fs.py"),
        status="required",
        why="DEFAULT ON in the deployable since owner gate 11, 2026-09-28 (`docs/devlog.md` "
            "'Owner gates taken 2026-09-28' item 11): every coherent rung's `turbo_config` in "
            "`arq/rate_control.py` ships `tap_lead_fallback_all=TAP_LEAD_FALLBACK_ALL_DEFAULT` "
            "(True), so the bare `RungLink(rung)` the station builds list-decodes every lead "
            "1..4 on a failed P=0 pass instead of only the lead the selector named; "
            "`RungLink(rung, tap_lead_fallback_all=False)` (`arq.phy.RX_BEFORE_OPT3`) rebuilds "
            "the 2026-09-27 fallback. It is the `fbAll` half of `opt3`: the selector's 60 ms LS "
            "fit reads no pre-cursor on 4-9 frames per 256 on 10 Hz flutter and the fallback then "
            "never runs (rung 3 flutter 0.064 -> 0.042, 28/0; 90/0 at the fading knees of rungs "
            "0-8; 0/0 on AWGN; 1.00x median receive CPU, "
            "`docs/bench_results/rung8_flutter_floor_2026-09-28.md`). `QAMTurboConfig()`'s own "
            "default stays False so every config built outside the ladder is byte-identical."),
    Capability(
        "dd_long_delay", "modem.turbo_qam.QAMTurboConfig.dd_pre_taps", "enabled",
        defined_in=("modem/turbo_qam.py",),
        status="required",
        why="DEFAULT ON for rungs 1-3, 11, 12, 13 (rung 10 off since 2026-10-17, R-eq-22; rungs v4-5/12 and v4-2 with their own tweaks since 2026-10-11) since "
            "owner gate 2026-10-10 (top goal 3, "
            "BACKLOG R-eq): their `turbo_config` in `arq/rate_control.py` ships "
            "`DD_LONG_DELAY` (DD span 12 + 10 precursor lags, taps below 0.3 zeroed), so the bare "
            "`RungLink(rung)` the station builds equalizes a second path up to ~12 symbols either "
            "side of the timing anchor. Two equal paths 4.2 ms apart, +30 dB@4k: rung v4-4 FER 0.17 -> "
            "0.00, rung 3 0.11 -> 0.00; `ccir_moderate` crossings within 0.26 dB "
            "(`docs/bench_results/req_long_delay_2026-10-10.md`). Not on rung 0 (structural). "
            "`QAMTurboConfig()`'s own default stays off, so configs built outside the ladder are "
            "byte-identical."),
    Capability(
        "nr_bg2_low_rate_code", "fec.nr_ldpc.make_nr_code", "call",
        defined_in=("fec/nr_ldpc.py",),
        status="required",
        why="BACKLOG P-mid, landed 2026-10-08 (owner mandate): rung 10 `turbo-bpsk-nr14-344bps` "
            "flies rung 3's waveform with 5G NR LDPC base graph 2 shortened to k=972 and "
            "rate-matched to rate 1/4; `modem.turbo_qam.get_code` builds it for any `nr-` code "
            "rate. On BPSK/AWGN it sits ~1.4 dB from the finite-length bound where the QC-LDPC "
            "`make_qc_ldpc` r1/4 sat 4.6 dB away (`p_mid_step0_2026-10-08.md`, PRD s8). Since "
            "2026-10-11 `get_code` reaches it through `make_nr_code` (TS 38.212's graph rule, "
            "base graph 2 for rung 10, bit-identical)."),
    Capability(
        "coherent_known_symbol_cfo_wrap", "modem.otalink.OTALinkConfig.cfo_wrap_ref", "enabled",
        defined_in=("modem/otalink.py",),
        status="required",
        why="DEFAULT ON since 2026-10-08 (owner overnight mandate, defect fix): the CFO-wrap scan "
            "ranks its aliases on every known symbol of the frame instead of the PN preamble "
            "alone -- the frequency half of gate 11. A fade over the preamble picked a wrong "
            "+-125 Hz alias on 5-12% of `moderate` frames, none of which decoded; 97 knee cells "
            "13/0, +-150 Hz 216/216, 0.96-1.19x CPU (`p_mid_cfo_wrap_2026-10-08.md`). Registered "
            "on the config field; `RungLink`'s override dict-literal key is the binding, as for "
            "`fine_timing_ref`."),
    Capability(
        "coherent_known_symbol_timing", "modem.otalink.OTALinkConfig.fine_timing_ref", "enabled",
        defined_in=("modem/otalink.py",),
        status="required",
        why="DEFAULT ON since owner gate 11, 2026-09-28: `OTALinkConfig.fine_timing_ref` defaults "
            "to 'known' and `RungLink` (`arq/phy.py`) binds it only to pass an operator's "
            "override through, so the bare rung fixes the frame start from EVERY known symbol -- "
            "preamble plus the 47 pilot runs, `_timing_score`'s per-run non-coherent statistic "
            "over a window `fine_timing_extra_symbols` wider -- instead of the 120-symbol PN "
            "preamble alone, the front-loaded sync `prior_art_phy.md` s11 names as the thing "
            "every deep-fading waveform avoids. The `pilotT` half of `opt3`: gross mis-timings "
            "10-12 -> 0-1 per 256 on rung 3 flutter, 52/3, never a knee cell lost, 1.02x CPU "
            "(`rung8_flutter_floor_2026-09-28.md`); `fine_timing_ref='preamble'` "
            "(`arq.phy.RX_BEFORE_OPT3`) rebuilds the PN rule to the sample. Registered on the "
            "config field because the bare default is the deployable's path and the probe "
            "counts the override's dict-literal key in `arq/phy.py` as the binding."),

    # ---- promoted from `opt_in` to the default, 2026-09-13 (owner gate) ----- #
    # `qrm_excision` below is now the in-repo precedent for the `opt_in` shape this row used
    # to carry; it still cites this row as the pattern it follows, which is the pattern's
    # history rather than its current status.
    Capability(
        "frac_spaced_rx", "arq.link.AdaptiveLink.frac_spaced", "enabled",
        defined_in=("arq/link.py", "arq/phy.py"), status="required",
        why="DEFAULT ON in the deployable since 2026-09-13 (owner gate): `--t2` is "
            "`argparse.BooleanOptionalAction, default=True`, passed as `frac_spaced=args.t2`; "
            "`--no-t2` disables it. Promoted from opt_in on real-radio evidence — two of three "
            "bench radios REQUIRE T/2 somewhere and a station cannot choose what the far end "
            "transmits. The FTX-1F's receiver has an error floor no SNR clears (0/4 at 23.2 dB "
            "where another pair took 15.6 dB), and the IC-7300's TRANSMISSION needs it: "
            "re-decoding a fixed-gain SDR capture of its own bursts four ways gives every rung "
            "3/3 on T/2 against 0/3 on symbol-spaced at 4344 and 5554 bps, which isolates the "
            "transmit chain from any receiver. Across ~70 earlier real captures plus the "
            "2026-09-13 full-ladder sweeps there is no real capture where symbol-spaced decoded "
            "and T/2 did not. The known cost stays on record: the sim gate measured -26 paired "
            "(p<0.0001) on ccir_moderate fading, which is why `--no-t2` exists and why this is "
            "worth revisiting against the first real ionospheric path. AdaptiveLink's own "
            "constructor default stays False so sims, tests and the published results corpus "
            "are unchanged. Tap count is NOT part of this default "
            "(`docs/bench_results/frac_spaced_station.md`, README section 6)."),
)

#: R8's thirteen rows -> the registry entries that cover them. The register may split a row
#: (v4 negotiation is four capabilities, one of them a *writer* R8 did not have) but it may
#: not drop one.
R8_ROWS: dict[str, tuple[str, ...]] = {
    "r1 OLLA outer loop": ("olla_outer_loop",),
    "r2 QRM excision": (),                            # retired: see R8_RETIRED
    "r3 streaming receive": ("streaming_receive",),
    "r4 announced-count stop": (),                    # retired: see R8_RETIRED
    "r5 v4 negotiation": ("v4_peer_callsign", "v4_peer_capabilities",
                          "v4_declared_doppler", "v4_negotiated_doppler"),
    "r6 robust establishment": ("robust_establishment",),
    "r7 Chase combining": ("chase_combining",),
    "r8 cheap-ACK control frame": (),                 # retired: see R8_RETIRED
    "r9 IR-HARQ": ("ir_harq",),
    "r10 hardware_class gate": ("hardware_class_gate",),
    "r11 BREAK frame": ("break_frame",),
    "r12 frequency hopping": ("freq_hopping",),
    "r13 ConvFloorLink": ("conv_floor_link",),
}

#: Review rows whose capability was RETIRED BY DELETION rather than wired or parked -- a row may
#: leave the register only through here, with its reason, never by quietly dropping out.
R8_RETIRED: dict[str, str] = {
    "r8 cheap-ACK control frame": (
        "2026-09-30 (owner): `arq/control_frame.py` + `modem/control_link.py` deleted. The coherent "
        "compact frame needed ~10 dB more SNR than a data block and had diverged from frame v4; its "
        "job is done by the shipped detected ACK and short control frame. docs/LESSONS.md dead ends."),
    "r2 QRM excision": (
        "2026-12-07 (owner 2026-12-06, T2: delete every known_dead row): `modem/excision.py` and the "
        "`excise` switch deleted; nothing reached it since the station's `--excise` flag went in the "
        "2026-10-21 flag audit. QRM is the prewhitening front end's (`--whiten`)."),
    "r4 announced-count stop": (
        "2026-12-07 (owner 2026-12-06, T2): `StreamingReceiver(expected_burst_frames=)` deleted; the station "
        "never passed it (the frames announce their own burst end, `announced_end`), so every branch "
        "already ran its None behaviour."),
}


def by_status(status: Status) -> tuple[Capability, ...]:
    return tuple(c for c in REGISTRY if c.status == status)


def render() -> str:
    """The register as a table, for a harness to print (`scripts/run_acceptance.py`)."""
    trees = closure_trees()
    rows = [f"{'capability':<24} {'kind':<12} {'status':<11} reached"]
    for cap in REGISTRY:
        where = reached_in(cap, trees)
        mark = "LIVE " + ",".join(sorted(where)) if where else "DEAD"
        rows.append(f"{cap.name:<24} {cap.kind:<12} {cap.status:<11} {mark}")
    return "\n".join(rows)
