#!/usr/bin/env python3
"""Where does the station-chain receive spend its CPU? (record `docs/bench_results/rx_cpu_profile_2026-10-12.md`) cProfile over 24 receptions per rung, one process,
threads pinned, the G1 harness's chain cell (own acquisition, T/2, 8 Hz dial) at a mid-curve SNR."""
import os
for v in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"): os.environ[v]="1"
import sys, cProfile, pstats, io
sys.path[:0]=['.','scripts']
os.environ["BLOCKS"]="24"
import run_g1_chain_diversity as G
for arm, ch, snr in (("r8_ship","moderate",1.0), ("r4_q7776","good",5.0), ("r5_q7776","moderate",10.0)):
    G.cell((arm, ch, snr))            # warm-up: code construction and caches out of the profile
    pr = cProfile.Profile(); pr.enable(); res = G.cell((arm, ch, snr)); pr.disable()
    s = io.StringIO(); st = pstats.Stats(pr, stream=s).sort_stats("tottime"); st.print_stats(14)
    tot = sum(v[2] for v in st.stats.values())
    print(f"==== {arm} {ch} {snr:+.0f} dB: {res['ok']}/{res['n']} ok, profiled tottime {tot:.1f} s")
    lines = [l for l in s.getvalue().splitlines() if l.strip() and (l.strip()[0].isdigit())]
    for l in lines[:14]: print("  ", l[:150])
