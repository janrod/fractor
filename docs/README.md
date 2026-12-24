# Fractor docs — the map

**Free Rate-Adaptive Coded Teleprinting Over Radio**: an open HF data protocol on a
single-carrier, turbo-equalized, rate-adaptive PHY. Not OFDM; the architecture family of
PACTOR-4, STANAG 4539 and MIL-STD-188-110C.

Every document has one job, and every fact one home. The entry point for working on the code is
[`../CLAUDE.md`](../CLAUDE.md); for using or evaluating Fractor, the root [`README`](../README.md).

## The spine — living documents, edited in place

| document | its one job |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | **start here** — where the project stands, the system as built, gaps per layer, release readiness |
| [`BACKLOG.md`](BACKLOG.md) | what is next — the one groomed list |
| [`DECISIONS.md`](DECISIONS.md) | every owner gate, one line each |
| [`RESULTS.md`](RESULTS.md) | every headline number, with its evidence class and how to reproduce it |
| [`LESSONS.md`](LESSONS.md) | gotchas, dead ends (check before re-attempting), settled questions |
| [`PROTOCOL.md`](PROTOCOL.md) | the wire format and session procedures |
| [`design.md`](design.md) | the pre-build rationale: the physics, the anti-OFDM bet |
| [`why.md`](why.md) | why the project exists, in the author's words |

## Records — dated, not rewritten

| | |
|---|---|
| [`devlog.md`](devlog.md) | the chronology, append-only |
| [`bench_results/`](bench_results/) | one note per measurement; each is linked from RESULTS, a PRD, or BACKLOG |
| [`archive/`](archive/) | superseded documents (the old STATUS.md, review todo lists, the 2026-10-06 CLAUDE.md). **If the archive and the spine disagree, the spine is right.** |

## Depth — `reference/`, flat, grouped by prefix

- **`prd_*.md`** — design proposals, each with a `Status:` line near the top (Draft → Gated → Built → Closed).
- **Prior art**: [`prior_art_arq.md`](reference/prior_art_arq.md) (link layer), [`prior_art_phy.md`](reference/prior_art_phy.md) (waveform), [`protocol_comparison.md`](reference/protocol_comparison.md) (PACTOR · VARA · Mercury · Fractor), [`comparison.md`](reference/comparison.md), [`link_layer_divergence_audit_2026-10-06.md`](reference/link_layer_divergence_audit_2026-10-06.md).
- **The station and its operation**: the README's Quickstart (the app, a clone, the command line), [`station_v0_03.md`](reference/station_v0_03.md) (paired with the code by a test), [`station_versions.md`](reference/station_versions.md), [`bench_inventory.md`](reference/bench_inventory.md), the operator console's PRDs ([UI and installer](reference/prd_alpha_operator_ui_and_installer.md), [design system](reference/prd_ui_design_system_2026-12-06.md)), the packaging records ([macOS](bench_results/packaging_spike_2026-12-07.md), [Linux](bench_results/packaging_linux_2026-12-07.md)). Superseded as operating guides, kept as records: [`live_operation.md`](reference/live_operation.md), the August runbooks (`field_*`), `runbook_*`, flight plans (`flight_plan_*`).
- **Scorecards and audits**: [`ladder_scorecard.md`](reference/ladder_scorecard.md) (generated), [`phy_audit.md`](reference/phy_audit.md), [`par_scorecard.md`](reference/par_scorecard.md) (superseded 2026-11-14 by RESULTS "vs PACTOR-4"), [`why_we_sit_at_25_percent_of_shannon.md`](reference/why_we_sit_at_25_percent_of_shannon.md).
- **Scope, release and roadmap**: [`alpha_v0.1_spec.md`](reference/alpha_v0.1_spec.md), [`release_checklist.md`](reference/release_checklist.md), [`roadmap_worldwide_standard.md`](reference/roadmap_worldwide_standard.md).

## The rules that keep this from sprawling again

- **One number, one home** (`RESULTS.md`); other documents link, never restate.
- **Every claim carries an evidence class**: `sim` / `passband-sim` / `stack-sim` / `sound-card` / `RF-bench` / `real-HF`.
- **Update the owning document in the same commit as the change** — a gate goes to DECISIONS, a number to RESULTS, a shipped capability to ARCHITECTURE, an item to BACKLOG, a measured loss to LESSONS.
- **Newest fact wins** — edit in place or stamp a one-line "Superseded"; never append a contradicting section.
- **Enforced** by `scripts/tests/test_doc_structure.py`: links resolve, spine documents are reachable from `CLAUDE.md` and within their line budgets, no evidence note or PRD is an orphan, every PRD has a status line.
