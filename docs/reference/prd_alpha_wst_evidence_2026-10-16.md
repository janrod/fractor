# Product PRD — WS-T, test and evidence: every public claim reproduces

**Status: proposal 2026-10-16 — strategic product PRD for the public alpha; owner gate open; nothing
built by it.** One of seven, one per workstream; siblings are linked from
[`../BACKLOG.md`](../BACKLOG.md).

## 1. The product, in one paragraph

For a public alpha, trust is part of the product. A stranger who reads Fractor's README must be able
to do four things:
* tell a simulated number from an on-air one;
* rerun the acceptance check on their own machine;
* find the record behind any headline;
* report a failure with enough attached to act on.

WS-T ships that trust: a release qualification run, a claims audit, golden test vectors, a soak, and
a bug report a user can send. The suite already guards the code (4670 passed on main, 2026-10-15). This
workstream extends that guard to what the project says in public.

## 2. Who it serves, and the promise

| promise | how it is measured | today |
|---|---|---|
| no claim is stronger than its evidence | every README and RESULTS headline names its evidence class, and no `sim` result reads as an on-air one | the rule exists (`CLAUDE.md`); the README is stale in places (14 selectable rungs, "coherent only by default", file transfer) |
| a user can check their install | one command proves the install with no radio | `station_v0_03.py --dry-run` exists, but is not presented that way; `scripts/check_fresh_install.py` (2026-10-17) installs `HEAD` fresh on the laptop |
| a release is qualified the same way every time | a written checklist: suite, acceptance, bench defaults, register | not written; `scripts/run_acceptance.py` exists |
| it runs for a day | a 24 h soak without a leak, hang or stuck PTT | never run (T3) |
| another implementation can check itself | golden vectors per rung | none |
| a failure can be reported | a bug-report bundle: version, settings, the session log | none |

## 3. Baseline copied, and the improvement

* **Baseline:**
  * Mercury validates its own bench against upstream before trusting a new row
    ([`prior_art_phy.md`](prior_art_phy.md) §1.3);
  * codec2 and FT8 publish test vectors;
  * open-source TNCs ship a release with a changelog and an issue tracker.
* **Improvement, built and measured:**
  * a reachability register that fails the suite when the deployable cannot reach a capability it
    claims (73 rows);
  * protosim, a seeded virtual-clock simulator running the real session code;
  * a doc-structure test that keeps the living documents linked and in budget.

  No incumbent publishes either of the first two.

## 4. Alpha scope

**In:**
* a release qualification checklist and one recorded run of it;
* the claims audit of README, RESULTS headlines and the alpha spec;
* a fresh-clone install check on macOS and Linux, run locally (no hosted CI, owner 2026-10-17);
* the 24 h soak;
* golden vectors (shared with WS-P);
* the bug-report bundle;
* the stale-document fixes (D-shape, D-mer, D-arch).

**Out of the alpha:** a third-party conformance suite and the specification's governance (roadmap
Phase 2, [`roadmap_worldwide_standard.md`](roadmap_worldwide_standard.md)).

## 5. Exit criteria for the public alpha

1. The release checklist is written, and one run of it is recorded on the release commit. The run
   covers the full suite, the acceptance run, the reachability register and the B1 bench session.
2. The claims audit finds no README or RESULTS headline stronger than its evidence class.
3. A fresh clone installs and passes the dry-run on macOS and on one Linux (`scripts/check_fresh_install.py`).
4. The 24 h soak completes with no leak, hang or unreleased PTT (`sound-card` or `RF-bench`).
5. Golden vectors for every rung of the frozen ladder are in the repo and asserted.

## 6. Outstanding work (IDs in [`../BACKLOG.md`](../BACKLOG.md))

T-rq · T-claims · T-ci · T3 · P-vec · O-bug · D-shape · D-mer · D-arch · T-conf (after the alpha).

The checklist T-rq runs is written: [`release_checklist.md`](release_checklist.md) (2026-10-16).

## 7. Owner decisions this PRD needs

* Where public bug reports go (GitHub issues once the repository is public, or a private address).

## 8. Risks

* **The suite is slow and laptop-bound.** It takes about 15 minutes on 8 workers, and runtime
  swings with load. It runs on the laptop only (owner 2026-10-17); a hosted runner took 37–90 min a
  job and exhausted the account's Actions allowance.
* **A claims audit can be skipped under release pressure.** That is why it is a checklist line,
  not a habit.
