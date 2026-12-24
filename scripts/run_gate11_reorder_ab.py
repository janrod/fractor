"""Gate 11 reorder A/B (arms M = main receiver, F = gate 11 full list, R2/R4/R8 = the reorder probing 2/4/8 slots) through the station's own multi-rung receiver (`passband-sim`).

Arm F ("full"): every failed slot runs gate 11's whole lead list (gate 11 as approved).
Arm R ("proven", the reorder): alternates only on a rung a decoded slot proved, else in
`AdaptiveLink.receive`'s detection-gated second sweep (slot 0 first).
Same audio per block: real CRC-framed DATA bursts (1 and 4 frames) through the station chain
(`run_surface_through_chain`'s structure: RungLink.transmit_burst -> Watterson on the analytic
passband -> +8 Hz -> random offset in a 3x window -> AWGN), decoded by `AdaptiveLink.receive` with
the expected rung commanded.
Falsifier (written first): R decodes fewer frames than F with paired McNemar p < 0.05 in any
(rung, channel), or pooled -- the reorder threw away gate 11's wins.
usage: python scripts/run_gate11_reorder_ab.py OUT.jsonl [BLOCKS=32] [JOBS=8]"""
import os
for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[v] = "1"
import sys, json
from functools import partial
from multiprocessing import Pool
import numpy as np
_R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _R); sys.path.insert(0, os.path.join(_R, "scripts"))


def audio_for(link, frames_bits, channel, snr, seed):
    import run_surface_through_chain as rs
    from channel_sim.profiles import compose, dial_offset_hz, make_profile
    from channel_sim.awgn import add_snr4k_noise  # noqa
    fs = float(link.fs)
    rng = np.random.default_rng(seed)
    tx = link.transmit_burst(frames_bits)
    p_tx = rs.tx_power(tx)
    prof = rs.CHANNEL_PROFILE[channel]
    if prof is None:
        fading = partial(dial_offset_hz, fs=fs, offset_hz=rs.CFO_HZ)(lambda x: x)
    else:
        fading = compose(make_profile(prof, fs, snr4k_db=None, seed=seed, single_shot=True),
                         partial(dial_offset_hz, fs=fs, offset_hz=rs.CFO_HZ))
    faded = fading(tx)
    win_n = int(round(rs.WINDOW_X * tx.size)); lo = int(rs.GUARD_S * fs)
    off = int(rng.integers(lo, max(lo + 1, win_n - faded.size - lo)))
    window = np.zeros(win_n); window[off:off + faded.size] = faded
    noisy, _ = rs.add_snr4k_noise(window, p_tx, float(snr), fs, rng=rng)
    return noisy.astype(np.float32)


def task(t):
    import modem.turbo_qam as tq
    from arq.frame import Frame, FrameType
    from arq.link import AdaptiveLink
    passes = {"n": 0}
    orig = tq.QAMTurboLink._demodulate_at
    def counted(self, *a, **k):
        passes["n"] += 1
        return orig(self, *a, **k)
    tq.QAMTurboLink._demodulate_at = counted
    from arq.phy import RungLink
    import modem.otalink as ol
    ARMS = ("M", "F", "R2", "R4", "R8")
    out = {a: [] for a in ARMS}
    out.update({a + "_passes": 0 for a in ARMS})
    links = {}
    for arm in ARMS:
        L = AdaptiveLink(); L._report_rungs = [t["rung"]]
        if arm == "M":   # today's main receiver: no opt3 (the pre-gate-11 arm `Q` of the chain harness)
            L._links[t["rung"]] = RungLink(t["rung"], tap_lead_fallback_all=False,
                                           fine_timing_ref="preamble")
        links[arm] = L
    for b in range(t["blocks"]):
        seed = 1_000_003 * t["rung"] + 7919 * int(10 * t["snr"]) + 31 * t["nf"] + b
        rl = links["F"].link(t["rung"])
        frs = [Frame(type=FrameType.DATA, session_id=42, seq=i, payload=bytes([(b + i) % 251]) * 40,
                     burst_len=t["nf"], end_of_turn=(i == t["nf"] - 1)) for i in range(t["nf"])]
        bits = [f.to_bits(rl.k) for f in frs]
        audio = audio_for(rl, bits, t["channel"], t["snr"], seed)
        for arm, L in links.items():
            r = L.link(t["rung"])
            for o in (r.ota, getattr(r, "_white_ota", None)):
                if o is not None:
                    o.lead_policy = "full" if arm in ("F", "M") else "proven"
            ol._LeadProof.SWEEP_PROBE_SLOTS = int(arm[1:]) if arm.startswith("R") else 2
            passes["n"] = 0
            heard, _snr, _used = L.receive(audio, t["nf"])
            ok = [h is not None and getattr(h, "seq", -1) == i for i, h in enumerate(heard[:t["nf"]])]
            out[arm].append(ok)
            out[arm + "_passes"] += passes["n"]
    tq.QAMTurboLink._demodulate_at = orig
    return {**t, **out}


if __name__ == "__main__":
    out = sys.argv[1]; blocks = int(sys.argv[2]) if len(sys.argv) > 2 else 32
    jobs = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    grid = {8: (0.0, 2.0, 4.0, 8.0), 4: (4.0, 6.0, 8.0, 12.0), 0: (12.0, 14.0, 18.0, 22.0)}
    T = [dict(rung=r, channel=ch, snr=s, nf=nf, blocks=blocks) for r, ss in grid.items()
         for ch in ("flutter", "moderate", "good") for s in ss for nf in (1, 4)]
    with Pool(jobs, maxtasksperchild=1) as p, open(out, "a") as fh:
        for r in p.imap_unordered(task, T):
            fh.write(json.dumps(r) + "\n"); fh.flush()
