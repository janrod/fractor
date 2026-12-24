"""The ladder scorecard: every rung, theory vs sim vs on air, regenerated from the repo.

Run after every flight/decode: `python scripts/ladder_scorecard.py > docs/reference/ladder_scorecard.md`.
Sources, never literals: rates/floors/blocks from `arq.rate_control.DEFAULT_LADDER`, occupied
bandwidth from `run_ladder_profile.rung_bandwidth_hz`, payload fraction from `arq.frame`, and the
on-air columns from every `results/active_sounding/*/decodes.json` (per-frame scorer) with
receiver positions from each manifest. Shannon minimum = the SNR@4k at which the rung's info rate
equals capacity in its own bandwidth.
"""
import os, sys, json, glob, math, collections
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
sys.path.insert(0,"scripts"); sys.path.insert(0,".")
from arq.rate_control import DEFAULT_LADDER
from run_ladder_profile import rung_bandwidth_hz
from arq.frame import Frame, max_data_payload_bytes
from arq.phy import RungLink, selectable_rungs
from run_sounding_campaign import canonical_label  # one physical receiver, one label

#: RF-bench evidence per rung (RRL 5): a documented bench result, cited. Extend as benches land.
RF_BENCH = {
    0: "decoded bit-exact through IC-7300/FTX-1F on dummy loads, both directions; 2026-11-21 delivered in default two-way ARQ sessions on 6 m both ways, 124/124 frames at +20 dB (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md; coherent_rungs_bench_2026-09-28.md); A1 emission 5-100 W",
    3: "A1 emission through the PA, 5-100 W; 2026-11-21 DATA in default two-way ARQ sessions, both directions (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md; a1_emission_through_pa_2026-09-27.md)",
    4: "A1 emission through the PA, 10-35 W (a1_emission_through_pa_2026-09-27.md)",
    8: "A1 emission through the PA, 10-35 W; 2026-11-21 DATA at -2...-4 dB in default two-way ARQ sessions (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md; a1_emission_through_pa_2026-09-27.md)",
    1: "decoded bit-exact through IC-7300/FTX-1F on dummy loads (coherent_rungs_bench_2026-09-28.md)",
    2: "decoded bit-exact through IC-7300/FTX-1F on dummy loads; 2026-11-21 in a default two-way ARQ session (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md; coherent_rungs_bench_2026-09-28.md)",
    10: "decoded bit-exact through the IC-7300 at 5 W, received on the bench AirSpy; 2026-11-21 DATA in default two-way ARQ sessions (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md; sky_tests_2026-10-09.md)",
    6: "decoded through IC-7300/FTX-1F on dummy loads, 9/12 frames at -21.8 dB@4k as the p9-L384 arm it was re-pointed at (preamble_ab_bench_2026-10-01.md)",
    15: "decoded bit-exact IC-7300 to FTX-1F on dummy loads at the SP-4 linear drive, 24 frames at +24.8...+25.1 dB, 20 kB delivered (bench_2026-10-20_sp4_addressing.md, as v4 rung 27)",
    5: "2026-11-21 CONNECT decoded in default two-way ARQ sessions on dummy loads (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md)",
    7: "2026-11-21 control frames decoded in default two-way ARQ sessions on dummy loads, both directions (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md)",
    9: "2026-11-21 DATA at -2...-4 dB in default two-way ARQ sessions on dummy loads (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md)",
    11: "2026-11-21 DATA in default two-way ARQ sessions on dummy loads, both directions (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md)",
    12: "2026-11-21 DATA in default two-way ARQ sessions on dummy loads at +6...+22 dB, both directions (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md)",
    13: "2026-11-21 DATA in default two-way ARQ sessions on dummy loads, both directions (b1c_bench_2026-11-21.md, bench_power_sweep_6m_2026-11-21.md)",
}
RRL_TABLE = [
    (1, "designed", "a ladder entry"),
    (2, "waveform decodes in simulation", "`sim`, AWGN"),
    (3, "declared floor on fading", "`sim` fading surface"),
    (4, "FER <= 0.10 through the station chain (own acquisition)", "`passband-sim` chain / crawl surface"),
    (5, "keyed through real hardware and measured", "`RF-bench`, cited"),
    (6, "decoded over a real ionospheric path", "`real-HF`, >= 1 frame"),
    (7, "repeatable on real HF", ">= 10 frames, >= 2 receivers, >= 3 sessions"),
    (8, "carries a two-way ARQ session over real HF", "none yet (A3)"),
    (9, "routine operational use", "-"),
]


def rrl(i, p, chain_ok, legacy_ok, x):
    """Readiness level and the evidence it rests on. Each level requires the ones below it,
    EXCEPT that on-air levels are reported even where a bench level is missing, with the gap named.

    `chain_ok` is the SHIPPED receiver's chain column (`FER_SURFACE_CHAIN`: the fallback
    channel-estimate alignment since the 2026-09-27 owner gate, on the peak-relative
    acquisition energy gate since 2026-09-28); `legacy_ok` is the pre-gate receiver's
    (`FER_SURFACE_CHAIN_LEGACY`), reported so a rung that only clears the bar with the new
    receiver says so."""
    basis = []
    lvl = 3
    if chain_ok or getattr(p, "fer_key", None) and p.mode == "robust":
        lvl = 4
        if not chain_ok:
            basis.append("crawl surface (own acquisition)")
        elif legacy_ok:
            basis.append("chain FER<=0.10")
        elif legacy_ok is None:
            basis.append("chain FER<=0.10 (shipped receiver; added after the pre-gate column, so none)")
        else:
            basis.append("chain FER<=0.10 with the 2026-09-28 receiver (fallback alignment + peak energy gate + opt3 front end); never with the pre-gate one")
    else:
        basis.append("never reaches FER<=0.10 through the chain")
    if i in RF_BENCH:
        basis.append("bench: " + RF_BENCH[i].split(" (")[0])
    frames = x["frok"] if x else 0
    if frames >= 1:
        lvl = 6; basis.append(f"{frames} frames on air")
        if frames >= 10 and len(x.get("rx_ok", ())) >= 2 and len(x.get("sess_ok", ())) >= 3:
            lvl = 7; basis[-1] += f", {len(x['rx_ok'])} receivers, {len(x['sess_ok'])} sessions"
    elif i in RF_BENCH:
        lvl = max(lvl, 5)
    return lvl, "; ".join(basis)
import arq.fer_surface_chain as _chain
#: The pre-2026-09-27 receiver's chain column, kept in the chain module beside the shipped one.
_LEGACY = getattr(_chain, "FER_SURFACE_CHAIN_LEGACY", {})


def _first_ok(table, name, grid, fer_max=0.10, channel="moderate"):
    """The chain floor under G1's one criterion (`run_g1_scoring.crossing_db`): the lowest SNR
    from which FER stays <= fer_max at every higher grid point, log-interpolated -- not the
    first grid point under it, which one lucky cell could set (2026-10-09, PRD L0)."""
    row = (table.get(name) or {}).get(channel)
    if row is None:
        return None
    from run_g1_scoring import crossing_db
    snr, censor = crossing_db(grid, row, fer_max)
    if snr is None:
        return "never"
    return ("<=" if censor == "<=" else "") + f"{snr:+.1f}"
HOME=(35.69,139.62)
def km(lat,lon):
    p1,l1,p2,l2=map(math.radians,(HOME[0],HOME[1],lat,lon))
    return 6371*2*math.asin(math.sqrt(math.sin((p2-p1)/2)**2+math.cos(p1)*math.cos(p2)*math.sin((l2-l1)/2)**2))
from active_sounding_plan import credited_key as norm  # one crediting rule, shared with decode_map.py
A=collections.defaultdict(lambda: dict(sess=set(),blk=0,blkok=0,fr=0,frok=0,snr=[],km=0.0,kmrx=""))

def _load_manifest(path):
    """The manifest with its rungs in v5 numbering (`active_sounding_plan.load_manifest`)."""
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parent))
    from active_sounding_plan import load_manifest
    return load_manifest(path)


for f in sorted(glob.glob("results/active_sounding/*/decodes.json")):
    d=json.load(open(f)); sd=os.path.dirname(f)
    if d.get("index_version") != 5:      # a decode recorded before the v5 renumbering numbers rungs the v4 way
        from active_sounding_plan import v4_spec_to_v5
        for _r in d.get("receivers", []):
            for _b in _r.get("blocks", []):
                if "rung" in _b: _b["rung"] = v4_spec_to_v5(_b["rung"])
    try: man=_load_manifest(os.path.join(sd,"manifest.json"))
    except Exception: man={}
    pos={r.get("label"):(r.get("lat"),r.get("lon")) for r in (man.get("receivers") or []) if isinstance(r,dict)}
    for r in d.get("receivers",[]):
        if not r.get("capture"): continue
        # A LOCAL receiver (the bench AirSpy, `airspy12k`/`airspyhf`) hears the transmitter by leakage:
        # its decodes are RF-bench evidence (RRL 5), never a frame over an ionospheric path (RRL 6+).
        if str(r.get("receiver","")).startswith("airspy"): continue
        for b in r.get("blocks",[]):
            if b.get("status") not in ("decoded","no_decode"): continue
            k=norm(b["rung"], b); x=A[k]
            ft=b.get("frames_total") or b.get("repeats") or 1
            fd=len(b.get("frames_decoded") or ([] if not b.get("bit_exact") else [0]))
            x["blk"]+=1; x["blkok"]+=bool(fd); x["fr"]+=ft; x["frok"]+=fd; x["sess"].add(sd)
            if fd:
                x.setdefault("rx_ok", set()).add(canonical_label(r["receiver"])); x.setdefault("sess_ok", set()).add(sd)
                s=b.get("snr4k_inburst_db")
                if s is not None and math.isfinite(s):
                    x["snr"].append(s)
                    if b.get("snr_method") == "gap": x["gap"]=True
                la,lo=pos.get(r["receiver"],(None,None))
                if la is not None:
                    dk=km(la,lo)
                    if dk>x["km"]: x["km"],x["kmrx"]=dk,r["receiver"]
print("# Ladder scorecard — theory vs sim vs on air (generated)\n")
print("Regenerate: `python scripts/ladder_scorecard.py > docs/reference/ladder_scorecard.md`. "
      "Evidence: rate/floor/bandwidth from the ladder (each floor the measured FER <= 0.10 crossing on the rung's own regime since 2026-10-11, `arq.rate_control.measured_floor`); "
      "Shannon minimum computed; the FLOOR column is one criterion for every rung since 2026-10-09 "
      "(G1's: FER <= 0.10 sustained above, log-interpolated, `ccir_moderate`, own acquisition): "
      "coherent rows from the chain sim `passband-sim` `arq/fer_surface_chain.py`, robust rows from "
      "the crawl surface `arq/fer_surface_crawl.py`; chain sim "
      "(`ccir_moderate`, own acquisition, 8 Hz dial, 256 blocks/cell): the shipped receiver since the "
      "2026-09-27/28 owner gates (fallback channel-estimate alignment, peak-relative acquisition energy gate, "
      "since gate 11 the `opt3` front end: known-symbol frame timing + list-decoding fallback, "
      "and since 2026-10-08 known-symbol CFO-wrap ranking; rows for rungs 3 and 10 measured on it, "
      "the other coherent rows carried from before it, which W1 showed bit-identical or within 3 "
      "blocks in 256 at every knee) "
      "and, after the slash, the pre-gate receiver; on-air columns `real-HF`, every KiwiSDR capture in "
      "`results/active_sounding/`, scored per frame by ONE receiver since the 2026-10-10 owner gate: the "
      "whole corpus was re-decoded with the receiver of that date (neighbour blanking + per-frame union; "
      "+27 / -3 frames against the receivers that first wrote it, `sounding_decoder_neighbours_2026-10-09.md`). "
      "Deepest = lowest in-burst SNR of a decoded "
      "frame (the coherent family reports none). Distances from JA1CALL (PM95tq).\n")
print("## Readiness levels (RRL, after TRL)\n")
print("| RRL | meaning | evidence |"); print("|---|---|---|")
for l, m, e in RRL_TABLE:
    print(f"| {l} | {m} | {e} |")
print(f"\n## The shipped ladder (the {len(selectable_rungs())} rungs `selectable_rungs()` admits)\n")
cols=["RRL","idx","class","rung","family","info bps","payload bps","−26 dB bw Hz","floor dB@4k: FER≤0.10, own regime (= `snr_floor_db`)",
      "Shannon min dB@4k","gap to Shannon dB","same criterion on ccir_moderate for every rung (shipped rx / pre-2026-09-27 rx)","on air: blocks ok/att","on air: frames ok/att",
      "deepest decode dB@4k","furthest decode km (receiver)","readiness basis"]
print("Rows are grouped by channel class, then sorted by info rate, fastest first: **calm** = the "
      "lean-pilot coherent rungs, scored on `ccir_good` (their own regime) and Doppler-gated only "
      "where no measured curve prices them (unknown Doppler or faster than 0.5 Hz); **moderate** = the "
      "dense-pilot coherent rungs, selectable on any slow-fading path; **robust** = the split-baud "
      "FSK rungs. `idx` is the rung number that travels on the wire as `rate_idx`: it records the "
      "order rungs were ADDED, not their speed, and renumbering is a wire change.\n")
print("| "+" | ".join(cols)+" |"); print("|"+"---|"*len(cols))
SHIP = set(selectable_rungs())
def _klass(p):
    if p.mode == "robust":
        return "robust"
    return "calm" if getattr(p, "max_doppler_hz", None) is not None else "moderate"
_ORDER = {"calm": 0, "moderate": 1, "robust": 2}
#: A row's note beside its name: what the columns' evidence was measured on where the rung has moved since (a literal,
#: like the preamble table's status column; it records a fact the ladder does not carry).
RUNG_NOTES = {4: "v8: the 448-bit DATA block; the on-air columns are the 96-bit frame's"}
from run_g1_scoring import score as _g1_score
_G1_FLOOR = {r["idx"]: (r["floor"], r.get("censor")) for r in _g1_score("moderate")
             if r.get("floor") is not None}
for i,p in sorted(enumerate(DEFAULT_LADDER), key=lambda t: (_ORDER.get(_klass(t[1]), 3), -float(t[1].info_bps))):
    if i not in SHIP:
        continue
    try: bw=rung_bandwidth_hz(i)
    except Exception: bw=float("nan")
    R=float(p.info_bps)
    bb=getattr(p,"block_bits",None) or RungLink(i).k
    # The payload a DATA frame carries, by the frame code's own rule (`arq.frame.max_data_payload_bytes`): a robust
    # rung's 96-bit block flies the compact deep DATA frame, 5 bytes (W-v5 item 3); every other block the full header and
    # its CRC-16. 2r (2026-11-28): this read 0.0 for rungs 5 and 6, and the hand pins at the v8 flip left the CRC out.
    pay=R*(8*max_data_payload_bytes(bb, compact=(p.mode == "robust"))/bb) if bb else float("nan")
    shan=10*math.log10((2**(R/bw)-1)*bw/4000) if bw==bw and bw>0 else float("nan")
    x=A.get(str(i))
    air_b=f"{x['blkok']}/{x['blk']}" if x else "—"; air_f=f"{x['frok']}/{x['fr']}" if x else "—"
    deep=(f"{min(x['snr']):+.1f}" + (" (gap est.)" if x.get("gap") else "")) if x and x["snr"] else "—"
    far=f"{x['km']:.0f} ({x['kmrx']})" if x and x["km"] else "—"
    c1=_first_ok(_chain.FER_SURFACE_CHAIN, p.name, _chain.SNR_GRID_DB)
    c2=_first_ok(_LEGACY, p.name, _chain.SNR_GRID_DB)
    shown = c1
    if c1 is None and p.mode == "robust":
        # The robust rungs are not on the coherent chain surface; their floor under the same
        # one criterion comes from the crawl surface (own acquisition), as G1 scores them.
        # DISPLAY only: the readiness basis below still reads the chain column (`c1`).
        rf = _G1_FLOOR.get(i)
        shown = (None if rf is None else ("<=" if rf[1] == "<=" else "") + f"{rf[0]:+.1f} (crawl)")
    chain=f"{shown} / {c2 or '—'}" if shown or c2 else "—"
    lvl, basis = rrl(i, p, c1 not in (None, "never"), None if c2 is None else c2 != "never", x)
    name = p.name + (f" ({RUNG_NOTES[i]})" if i in RUNG_NOTES else "")
    print(f"| **{lvl}** | {i} | {_klass(p)} | {name} | {p.mode} | {R:.1f} | {pay:.1f} | {bw:.0f} | {p.snr_floor_db:+.1f} | {shan:+.1f} | {p.snr_floor_db-shan:.1f} | {chain} | {air_b} | {air_f} | {deep} | {far} | {basis} |")
print("\n**Deleted at v5** (the W-v5 renumbering, owner 2026-10-21): the retired coherent rungs (v4 indices 1, 2, 4, "
      "5, 7, retired from selection 2026-10-09..12, each replaced by its 4x twin or rung 0) and the reserved floor-family "
      "indices (v4 9-15). Records dated before 2026-10-21 number rungs the v4 way; the map is "
      "`docs/reference/v5_rung_map.md`, and the corpus tools translate on load.")
print("\n**Flown variants (not ladder rungs):**\n")
print("| key | what | on air: blocks | on air: frames | deepest dB@4k | furthest km |"); print("|---|---|---|---|---|---|")
what={"4-L48":"rung 4 with an L48 preamble (P11's A/B arm; rung 4's shipped preamble since gate 9, 2026-09-28 -- the rung-4 row above is the L192 corpus)",
      "7-L48-k96":"A7 (a) short control frame (4.16 s)",
      "18-m2":"rung 6 BEFORE its 2026-10-02 P9 re-point (binary 25-baud R3 payload): every rung-18 frame flown up to then",
      "17-b50":"rung 5 BEFORE its 2026-10-11 re-point onto the comb (binary 50-baud R3 payload): every rung-17 frame flown up to then"}
for k in sorted(k for k in A if not k.isdigit()):
    x=A[k]; deep=f"{min(x['snr']):+.1f}" if x["snr"] else "—"
    print(f"| {k} | {what.get(k,'bench arm')} | {x['blkok']}/{x['blk']} | {x['frok']}/{x['fr']} | {deep} | {x['km']:.0f} ({x['kmrx']}) |")


# --------------------------------------------------------------------------------------------- #
# Declared preamble + evidence, per robust rung (owner gate 9, 2026-09-28: "every rung declares
# its preamble with evidence"). The declared value is read from `ROBUST_CRAWL_RUNGS`; the rule's
# pick and the numbers under it are read from `results/per_rung_preamble/*.json`
# (`scripts/run_per_rung_preamble.py`, pooled over the sweep and its confirm legs). Only the
# STATUS column is a literal: it records a decision, and a decision is not measurable.
# --------------------------------------------------------------------------------------------- #
from modem.split_baud import ROBUST_CRAWL_RUNGS
import run_per_rung_preamble as _pre

PREAMBLE_STATUS = {
    4: "SHIPPED L48 (gate 9); `16-L192` flies as the control arm. On air 2026-09-27: L48 6/16 frames vs L192 4/16 (tie)",
    5: "L192, the rule's pick",
    6: "SHIPPED L384 (owner gate 2026-09-28: its own L192 fails the rule at its floor). Cells are the PRE-re-point geometry at its -20.0 floor; at the re-pointed -22.5 floor L384 is an OPEN HOLD (0.977 at -22.0, unmeasured at -22.5; `run_per_rung_preamble.SWEPT_FLOOR_DB`)",
    7: "STAGED: fly `19-L96` (and `19-L48`) vs L192. L48 passes the rule on the threshold only, and costs payload FER at the floor",
    8: "STAGED: fly `20-L48` vs L192 (payload FER not significantly worse at the floor, 33:20 p = 0.10)",
    9: "STAGED: fly `21-L48` vs L192 (52:42 p = 0.35 at the floor; both arms sit on the FER 0.10 line)",
}
try:
    _merged = _pre.load_merged()
    _dec = _pre.decide(_merged)
except FileNotFoundError:                            # no results yet: say so, do not invent
    _merged, _dec = {"arms": {}}, {}
print("\n## Declared preamble + evidence (robust rungs)\n")
print("Rule (owner gate 9, 2026-09-28): the shortest preamble with P(acquire) ≥ 0.98 at the rung's own "
      "declared floor, T7's acquire-vs-decode split on the shipped receiver (`passband-sim`, "
      "`ccir_moderate` + 8 Hz dial, own acquisition, per-arm noise-calibrated threshold at 5% false "
      "acquire). Cells are P(acquire) by threshold / by timing truth, then FER, at the floor, with n "
      "(pooled over independent seed sets). `docs/bench_results/per_rung_preamble_2026-09-28.md`; "
      "regenerate with `scripts/run_per_rung_preamble.py`.\n")
_cols = ["rung", "floor dB@4k", "declared", "key-down s", "rule pick (threshold / timing)"] + \
    [f"L{L}: P(acq) / FER (n)" for L in _pre.PREAMBLES] + ["status"]
print("| " + " | ".join(_cols) + " |"); print("|" + "---|" * len(_cols))
for _r in sorted(ROBUST_CRAWL_RUNGS):
    _d = _dec.get(_r, {})
    _key0 = f"{_pre.swept_floor_db(_r):g}"
    _cells = []
    for _L in _pre.PREAMBLES:
        _row = _merged["arms"].get(_pre.spec(_r, _L), {}).get("rows", {}).get(_key0)
        _cells.append(f"{_row['p_acq']:.3f}/{_row['p_acq_timing']:.3f} / {_row['fer']:.3f} ({_row['n']})"
                      if _row else "—")
    print(f"| {_r} | {_pre.floor_db(_r):+.1f} | L{ROBUST_CRAWL_RUNGS[_r]['preamble_len']} | "
          f"{RungLink(_r).frame_airtime_s:.2f} | L{_d.get('rule_pick')} / L{_d.get('rule_pick_timing')} | "
          + " | ".join(_cells) + f" | {PREAMBLE_STATUS.get(_r, '')} |")
print("| p9-L384 (arm) | −22.5 (P9) | L384 | 45.76 | by construction (P9, gate 7) | — | — | — | "
      "0.98 / 0.062 at −22.5 (128, P9's harness) | flyable arm for the A/B against rung 6; not a rung |")
