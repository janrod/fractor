"""Symbol-spaced vs fractionally-spaced (T/2) receiver over two cross-wired USB sound cards.

The whole modem runs on the controlling host; the bench Pi (``bench2``) is just two
independently-clocked USB sound cards cross-wired by an audio cable — playing card A while
recording card B gives a real DAC->cable->ADC path with a genuine two-clock sample-rate offset,
the setting where a T/2 receiver's timing-phase insensitivity is supposed to pay off (see
modem.turbo_eq_fs, docs/reference/comparison.md). ALSA ``arecord``/``aplay`` drive the cards (robust for
concurrent USB where PortAudio glitches); a tiny ``duplex_alsa.sh`` on the Pi plays+records.

Two workflows, per the bench methodology:
  record  <cst> <rate> <N>   -- record N real frames (fresh clock phase each), save a corpus
  inject  <cst> <rate>       -- OFFLINE: add synthetic noise / a fractional-delay multipath echo
                                to the saved corpus and A/B symbol-spaced vs T/2 delivery
  live    <cst> <rate> <N>   -- record + decode N frames live (no injection)

Recording the real path once and injecting impairments offline is far cheaper than
re-recording per condition and isolates the real hardware component. Measured 2026-08-27
(docs/bench_results/soundcard_frac_spaced.md): at a strong half-symbol echo, 16-QAM r7/8
delivers 0/24 symbol-spaced but 22/24 with T/2.

Host/levels are bench-specific (edit HOST, CARDS, gains). Not a unit test; needs the hardware.
"""
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modem.otalink import OTALink, OTALinkConfig                     # noqa: E402
from modem.passband import PassbandModem                            # noqa: E402
from modem.turbo_qam import QAMTurboConfig, build_qam_link          # noqa: E402

HOST = "bench@192.0.2.157"
PLAY_CARD, REC_CARD = 3, 4          # ALSA card numbers of the two USB cards
FS = 48000
SPS = PassbandModem().sps           # samples/symbol: 20 at 2400 Bd, 24 at the shipped 2000
DRIVE = 0.15                        # TX digital drive (line-out -> mic-in, kept off clipping)
CORP = Path(__file__).resolve().parent.parent / "results"


def _link(cst, rate):
    qam = build_qam_link(QAMTurboConfig(constellation=cst, code_rate=rate))
    return qam, OTALink(qam, PassbandModem(), OTALinkConfig(ls=16, m=16))


def play_record(tx_audio, tail=1.5):
    x = np.asarray(tx_audio, float)
    x = x / (np.max(np.abs(x)) + 1e-9) * DRIVE
    pcm = np.clip(np.round(x * 32767), -32768, 32767).astype("<i2")
    with wave.open("/tmp/sc_tx.wav", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(FS); w.writeframes(pcm.tobytes())
    dur = int(np.ceil(len(x) / FS + tail))
    subprocess.run(["scp", "-q", "/tmp/sc_tx.wav", f"{HOST}:~/tx.wav"], check=True)
    subprocess.run(["ssh", "-o", "BatchMode=yes", HOST,
                    f"arecord -D plughw:{REC_CARD},0 -f S16_LE -r {FS} -c1 -d {dur} ~/rx.wav "
                    f"2>/dev/null & sleep 0.4; aplay -D plughw:{PLAY_CARD},0 ~/tx.wav 2>/dev/null; "
                    f"wait"], check=True)
    subprocess.run(["scp", "-q", f"{HOST}:~/rx.wav", "/tmp/sc_rx.wav"], check=True)
    with wave.open("/tmp/sc_rx.wav", "rb") as w:
        rx = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32767.0
    return rx - np.mean(rx)


def _decode(ota, rx, meta, msg):
    out = []
    for fn in (ota.receive, ota.receive_fs):
        try:
            out.append(np.array_equal(fn(rx, meta)[0].message_bits, msg))
        except Exception:
            out.append(False)
    return out          # [symbol_spaced_ok, t2_ok]


def _corpus_path(cst, rate):
    return CORP / f"corpus_sc_{cst}_{rate.replace('/', '')}.npz"


def record(cst, rate, n):
    qam, ota = _link(cst, rate)
    recs, msgs = [], []
    for i in range(n):
        msg = np.random.default_rng(1000 + i).integers(0, 2, qam.code.k)
        audio, _ = ota.transmit(msg)
        recs.append(play_record(audio).astype(np.float32)); msgs.append(msg.astype(np.uint8))
        print(f"  recorded {i + 1}/{n}", flush=True)
    m = max(len(r) for r in recs)
    arr = np.zeros((n, m), np.float32)
    for i, r in enumerate(recs):
        arr[i, :len(r)] = r
    CORP.mkdir(exist_ok=True)
    np.savez(_corpus_path(cst, rate), rx=arr, msg=np.array(msgs))
    print(f"saved {_corpus_path(cst, rate)} ({n} recordings)")


def _fshift(x, samples):
    idx = np.arange(x.size)
    return np.interp(idx - samples, idx, x).astype(np.float32)


def inject(cst, rate):
    d = np.load(_corpus_path(cst, rate), allow_pickle=True)
    rx_all, msgs = d["rx"], d["msg"]
    qam, ota = _link(cst, rate)
    n = len(rx_all)
    metas = [ota.transmit(msgs[i].astype(int))[1] for i in range(n)]
    print(f"{cst} r{rate}, {n} real recordings. Delivery (bit-exact) /{n}:\n")
    print(f"  {'impairment':>22} {'SS':>5} {'T/2':>5}")
    trials = ([("clean", lambda r, i: r)]
              + [(f"AWGN std={s}", (lambda s: lambda r, i: r + s * np.random.default_rng(7 + i)
                                    .standard_normal(r.size).astype(np.float32))(s))
                 for s in (0.06, 0.10)]
              + [(f"echo a={a} @1.5sym", (lambda a: lambda r, i: r + a * _fshift(r, 1.5 * SPS))(a))
                 for a in (0.5, 0.65, 0.7)])
    for label, imp in trials:
        ss = fs = 0
        for i in range(n):
            ok = _decode(ota, imp(rx_all[i], i), metas[i], msgs[i].astype(int))
            ss += ok[0]; fs += ok[1]
        print(f"  {label:>22} {ss:5d} {fs:5d}", flush=True)


def live(cst, rate, n):
    qam, ota = _link(cst, rate)
    ss = fs = 0
    for i in range(n):
        msg = np.random.default_rng(500 + i).integers(0, 2, qam.code.k)
        audio, meta = ota.transmit(msg)
        ok = _decode(ota, play_record(audio), meta, msg)
        ss += ok[0]; fs += ok[1]
        print(f"  trial {i + 1}/{n}: SS {'OK' if ok[0] else 'X'} T/2 {'OK' if ok[1] else 'X'}",
              flush=True)
    print(f"\n{cst} r{rate}, {n} live recordings: symbol-spaced {ss}/{n}, T/2 {fs}/{n}")


if __name__ == "__main__":
    mode, cst, rate = sys.argv[1], sys.argv[2], sys.argv[3]
    if mode == "record":
        record(cst, rate, int(sys.argv[4]))
    elif mode == "inject":
        inject(cst, rate)
    elif mode == "live":
        live(cst, rate, int(sys.argv[4]))
