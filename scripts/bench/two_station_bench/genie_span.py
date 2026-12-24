"""Structural or adaptive? A GENIE equalizer on the FTX twin, swept against span. (offline)

The question left open on 2026-09-12. Through the FTX-1F's receiver, 16QAM rung 0 decodes 4/4 with
the shipped T/2 equalizer at 6 taps and 0/4 symbol-spaced at 6 OR 12 taps -- an error floor no SNR
clears -- yet the channel fits SHORT and the aliased-null model was ground-truthed and died
(fold_validate.py). Crucially, eq_clean_twin showed a purely LINEAR FIR twin of that channel
reproduces the failure, so the cause should be visible in the linear response alone.

Two explanations remain, and they make opposite predictions about span:

  STRUCTURAL  the symbol-rate-sampled channel cannot be inverted by a linear equalizer of ANY
              length, so a genie symbol-spaced equalizer stays far below T/2 even at 32 symbols
              of span. Then T/2 is genuinely required and `--t2` is the right fix.
  ADAPTIVE    a genie symbol-spaced equalizer catches up given enough span, so the information is
              there and the shipped receiver's failure is estimation/adaptation inside the turbo
              equalizer -- and the real puzzle becomes why n12 bought nothing on the radio.

This measures the linear limit directly and leaves the turbo loop out of it: random 16QAM symbols,
RRC at 4 samples/symbol, through the twin, plus noise; then a least-squares equalizer fitted against
the KNOWN symbols (genie, hence an upper bound on any adaptive version). Symbol-spaced gets S taps
and T/2 gets 2S taps, so both span the same S symbols -- span is the axis, tap count follows. Both
sampling phases and a range of decision delays are searched, and the best is reported, so neither
side loses on a timing choice.

Reported as output SINR in dB (symbol variance over residual MSE). The comparison of interest is the
gap at large span, and specifically its EXCESS over the flat-channel control.

That control is not decoration. On a flat channel this harness still hands T/2 about 2.4 dB, purely
from the noise model: white noise spans the full 9600 Hz baseband, so symbol-rate sampling folds it
x4 while T/2 folds it x2. Nothing about a radio is in that number, so it is measured on the flat
channel and subtracted. Only EXCESS over the floor is evidence about the FTX-1F.

RESULT (2026-09-12 night): INCONCLUSIVE -- no verdict was reached, and none should be quoted from
the earlier runs. The flat-channel control passes (SS saturates 26.67 dB against a nominal 26) and
the harness floor is +2.46 dB. Both twins were then REJECTED by the plausibility control: best T/2
genie SINR 7.9 dB (peak-0.11 twin) and 6.9 dB (staged peak-0.16 twin) from a 26 dB input, on a
channel through which the real receiver decodes 16QAM r3/4 bit-exact. Fitting unbanded lifted that
from 4.7 to 7.9 dB, so qam_structure.prep's band-limiting was part of the contamination but not all
of it. Still to chase: to_baseband's 1750 Hz LPF shaping the +-1620 Hz edges, and the radio's own
band-edge roll-off producing a near-null that an LS fit converts into noise enhancement. AND the
gate may be too strict -- it sets a LINEAR genie bound against a TURBO receiver whose FEC-aided
decision feedback can exceed that bound by several dB, so part of "implausible" may be "not
comparable". Three prior runs of this script are void: the m_max/delay-bound bug, the
negative-delay indexing bug, and the band-limited twin.

Env: SNR_DB (default 26, high enough that noise is not the limit), NSYM (default 20000),
SPANS (default 2,3,4,6,8,12,16,24,32), SOURCE=old|tonight (which clean capture the twin is fitted
from; default runs both, because a twin fitted from one burst is a single sample). Touches no hardware.
"""
import os, sys, glob
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
from pathlib import Path  # noqa: E402
sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())))
sys.path.insert(0, HERE)
import sinr_tools as T
import qam_structure as Q
from arq.phy import RungLink

SPS = 4                                   # 9600 Hz baseband / 2400 Bd
BETA = 0.35
NT, HF = 161, 80                          # same fit geometry as eq_clean_twin
SNR_DB = float(os.environ.get("SNR_DB", "26"))
NSYM = int(os.environ.get("NSYM", "20000"))
SPANS = [int(s) for s in os.environ.get("SPANS", "2,3,4,6,8,12,16,24,32").split(",")]
SP = "/private/tmp/claude-501/-Users-user-Dev-fractor/cd5d8ac0-fa14-4989-9ed4-f0bb8c8fef61/scratchpad"


def rrc(beta=BETA, sps=SPS, span=10):
    n = np.arange(-span * sps, span * sps + 1, dtype=float) / sps
    out = np.empty_like(n)
    for i, t in enumerate(n):
        if abs(t) < 1e-12:
            out[i] = 1 - beta + 4 * beta / np.pi
        elif beta > 0 and abs(abs(t) - 1 / (4 * beta)) < 1e-9:
            out[i] = (beta / np.sqrt(2)) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * beta))
                                            + (1 - 2 / np.pi) * np.cos(np.pi / (4 * beta)))
        else:
            out[i] = ((np.sin(np.pi * t * (1 - beta)) + 4 * beta * t * np.cos(np.pi * t * (1 + beta)))
                      / (np.pi * t * (1 - (4 * beta * t) ** 2)))
    return out / np.sqrt(np.sum(out ** 2))


def twin_from(rx_path, bits_path, rung, peak):
    """161-tap LS fit of the radio channel, reversed to a causal response, unit energy.

    Fitted WITHOUT sinr_tools' 150-3050 Hz scoring window, i.e. through fold_null.fit_h rather than
    qam_structure.prep. `prep` applies T._band, which cuts to baseband -1350..+1550 Hz while the
    2400 Bd RRC signal occupies +-1620, so a twin built through it carries a brick-wall notch across
    the signal's own excess bandwidth -- a property of the FITTING PIPELINE, not of the radio.

    Measured cost of that contamination, which is how it was caught: a genie equaliser managed only
    2.4-4.7 dB output SINR from a 26 dB input, on a channel through which the real receiver decodes
    16QAM r3/4 bit-exact. Both cannot be true.

    NOTE for eq_clean_twin.py: it builds its twin through `prep` and so inherits this notch. Its
    table (rung 0 symbol-spaced 0/12 against T/2 12/12) may be partly an artifact -- and its
    agreement with the live result is NOT proof of faithfulness, because an artifact that happens to
    break symbol-spaced while sparing T/2 reproduces exactly that agreement. Re-derive before citing.
    """
    from fold_null import fit_h
    bits = np.load(bits_path).astype(int)
    rx = np.load(rx_path).astype(float)
    tx = np.asarray(RungLink(rung).transmit_burst([bits.tolist()]), float)
    tx = tx / np.abs(tx).max() * peak
    g = fit_h(rx, tx, ntaps=NT)[::-1]
    return g / np.sqrt(np.sum(np.abs(g) ** 2))


def genie_sinr(rx, sym, span_sym, frac, dly, window=8):
    """Best-over-(phase, delay) output SINR of an LS equalizer spanning span_sym symbols, or None.

    Three bugs the flat-channel control caught, each of which printed a plausible table instead of
    raising -- which is the whole reason the control exists:
      - the row count must be capped by the KNOWN-SYMBOL record as well as the sample record (20020
        sample rows against 20000 symbols left every delay short, emptying every cell);
      - the delay search must cover the chain's group delay, RRC (~10 symbols) plus a 161-tap twin
        centred at HF (~20), about 30 symbols and independent of span;
      - and that delay is NEGATIVE in this indexing. Row m spans sample times m..m+span, which
        carries symbol m - dly, so the target is sym[m + d] with d ~= -dly. Searching d >= 0 only,
        every span below ~30 found nothing and reported 0.00 dB while span 32 was the first whose
        valid range reached d = 0 and jumped to 25 dB -- pure indexing, not physics.
    """
    step = 2 if frac else SPS                      # T/2 keeps 2 samples/symbol, T-spaced keeps 1
    r = SPS // step                                # samples per symbol after decimation
    ntaps = span_sym * r
    best = None
    for ph in range(step):
        x = rx[ph::step]
        m_max = (x.size - ntaps) // r
        if m_max < 4 * ntaps + 50:
            continue
        idx = np.arange(m_max)[:, None] * r + np.arange(ntaps)[None, :]
        A = x[idx]
        for d in range(-dly - span_sym - window, -dly + window + 1):
            m0, m1 = max(0, -d), min(m_max, sym.size - d)
            if m1 - m0 < 4 * ntaps + 50:
                continue
            Ad, tgt = A[m0:m1], sym[m0 + d: m1 + d]
            w, *_ = np.linalg.lstsq(Ad, tgt, rcond=None)
            e = tgt - Ad @ w
            s = float(10 * np.log10(np.var(tgt) / max(np.mean(np.abs(e) ** 2), 1e-15)))
            best = s if best is None else max(best, s)
    return best


def run(g, label, rng):
    p = rrc()
    sym = ((rng.choice([-3, -1, 1, 3], NSYM) + 1j * rng.choice([-3, -1, 1, 3], NSYM))
           / np.sqrt(10)).astype(complex)
    up = np.zeros(NSYM * SPS, complex)
    up[::SPS] = sym
    tx = np.convolve(up, p)
    rx = np.convolve(tx, g)[: tx.size]
    # Group delay of the whole chain (RRC then twin), in symbols. Row m of the regressor below
    # carries symbol m - dly, so the equaliser's target offset is about -dly; the search is centred
    # here rather than started at zero.
    dly = int(round(np.argmax(np.abs(np.convolve(p, g))) / SPS))
    pw = np.mean(np.abs(rx) ** 2)
    n0 = pw / 10 ** (SNR_DB / 10)
    rx = rx + np.sqrt(n0 / 2) * (rng.standard_normal(rx.size) + 1j * rng.standard_normal(rx.size))
    print(f"\n{label}: twin {g.size} taps, {NSYM} symbols at {SNR_DB:.0f} dB")
    print(f"  {'span(sym)':>9} {'SS taps':>8} {'SS SINR':>8} {'T/2 taps':>9} {'T/2 SINR':>9} {'gap':>7}")
    out = []
    def fmt(v, w):
        return f"{v:>{w}.2f}" if v is not None else f"{'--':>{w}}"
    for s in SPANS:
        a = genie_sinr(rx, sym, s, False, dly)
        b = genie_sinr(rx, sym, s, True, dly)
        out.append((s, a, b))
        gap = (b - a) if (a is not None and b is not None) else None
        print(f"  {s:>9} {s:>8} {fmt(a, 8)} {2*s:>9} {fmt(b, 9)} {fmt(gap, 7)}", flush=True)
    return out


if __name__ == "__main__":
    rng = np.random.default_rng(11)
    twins = []
    src = os.environ.get("SOURCE", "both")
    if src in ("old", "both"):
        d = "/tmp/qam_eq_tx500_to_ftx1f"
        if os.path.exists(f"{d}/r2_t0_rx.npy"):
            twins.append(("old peak-0.11 capture (the eq_clean_twin source)",
                          twin_from(f"{d}/r2_t0_rx.npy", f"{d}/r2_t0_bits.npy", 2, 0.11)))
    if src in ("tonight", "both"):
        d = f"{SP}/sweep/tx500_to_ftx1f"
        if os.path.exists(f"{d}/conf_r2_t0_rx.npy"):
            twins.append(("tonight's staged peak-0.16 capture",
                          twin_from(f"{d}/conf_r2_t0_rx.npy", f"{d}/conf_r2_t0_bits.npy", 2, 0.16)))
    if not twins:
        sys.exit("no clean capture found to fit a twin from")

    # Control: a flat channel must show ~0 gap at every span. If it does not, the harness is wrong
    # and nothing below means anything -- the same self-test discipline that killed fold_null.
    flat = np.zeros(NT, complex); flat[HF] = 1.0
    ctrl = run(flat, f"CONTROL flat channel (SS must saturate near {SNR_DB:.0f} dB; its residual gap "
                     f"is the harness FLOOR, measured here and subtracted below)", rng)
    miss = [s for s, a, b in ctrl if a is None or b is None]
    cw = [(a, b) for s, a, b in ctrl if s >= 16 and a is not None and b is not None]
    sat = max((a for a, _ in cw), default=-99.0)
    ok = (not miss) and bool(cw) and sat >= SNR_DB - 1.5
    floor = float(np.mean([b - a for a, b in cw])) if cw else float("nan")
    print(f"\n  control: empty cells {miss or 'none'}; SS saturates at {sat:.2f} dB "
          f"against a nominal {SNR_DB:.0f} dB")
    print(f"  harness floor (flat-channel T/2 minus SS, span >= 16): {floor:+.2f} dB. This is the NOISE")
    print("  MODEL, not a channel effect -- white noise spans 9600 Hz, so symbol-rate sampling folds it")
    print("  x4 against T/2's x2. Only EXCESS over this floor is evidence about a radio.")
    msg = ("OK -- twin rows below are readable as EXCESS over the floor" if ok else
           "FAILED -- the harness cannot equalise a flat channel; twin rows NOT readable")
    print(f"  control {msg}")
    if not ok:
        # Fail closed. A control that has just declared its own output unreadable must not then
        # print twin numbers and leave it to the reader to remember to ignore them.
        sys.exit(1)

    for label, g in twins:
        res = run(g, label, rng)
        wide = [(a, b) for s, a, b in res if s >= 16 and a is not None and b is not None]
        if not wide:
            print("  no readable cell at span >= 16 -- nothing to conclude")
            continue
        # Second control: the twin must be able to CARRY the waveform the radio carries. The real
        # receiver decodes 16QAM r3/4 through this channel, which needs roughly 15-18 dB, so a twin
        # on which even a genie equaliser cannot get near the input SNR is contaminated rather than
        # informative. Fail closed instead of printing a verdict from it.
        best_t2 = max(b for _, b in wide)
        if best_t2 < SNR_DB - 8:
            print(f"  TWIN IMPLAUSIBLE: best T/2 genie SINR {best_t2:.2f} dB from a {SNR_DB:.0f} dB "
                  f"input, yet the real receiver decodes 16QAM r3/4 through this same channel.\n"
                  f"  The twin is contaminated, not the radio -- no verdict from this row.")
            continue
        gap = float(np.mean([b - a for a, b in wide]))
        excess = gap - floor
        print(f"  gap at span >= 16: {gap:+.2f} dB, harness floor {floor:+.2f} dB "
              f"-> EXCESS {excess:+.2f} dB")
        print("  -> " + ("STRUCTURAL: symbol-spaced cannot reach T/2 at any span, beyond what the "
                         "noise model alone explains, so T/2 is genuinely required on this channel"
                         if excess > 3 else
                         "ADAPTIVE: symbol-spaced catches up given span once the harness floor is "
                         "removed, so the linear information IS there and the shipped receiver's 0/4 "
                         "is an estimation limit inside the turbo equaliser, not a structural one"))
