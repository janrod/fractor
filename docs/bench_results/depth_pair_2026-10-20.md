# Depth pair on the radios: shipped vs H-ceil + H-dack20 near −15 dB@4k (2026-10-20)

Dated record; not edited after the fact. Evidence class `RF-bench`. Owner GO 2026-10-20 ("Go to −15 dB, 1 pair"):
the fading and two-way legs the H-ceil / H-dack20 gate asks for before default-on, here the two-way leg on real
radios at depth (dummy loads do not fade). Topology: IC-7300 on the Mac Mini (initiator), FTX-1F and the AirSpy on
the bench-b (responder), the laptop orchestrating; both stations in their own machine's tmux. 28.580 MHz PKTUSB,
both `--doppler 0.05`, natural drive, the first 1500 bytes of the bench message, one-way as in the sim legs
([`h_ceil_flag_2026-10-19.md`](h_ceil_flag_2026-10-19.md), [`h_dack20_reply_sized_2026-10-19.md`](h_dack20_reply_sized_2026-10-19.md)).

## Reading rule, written before either session ran

One pair, so one paired observation, not a statistic:
* **No harm:** the flags session (`--expected-end-decode --reply-sized-search` on both ends) delivers bit-exact, and
  takes at most 1.10× the shipped session's time (the 10% allows for one extra lost turn either way).
* **Reported alongside, not judged:** key-downs, retransmits, detected ACKs keyed and heard, how many of the
  responder's in-session DATA windows stopped before their ceiling, and the in-session SNR both ways.
* The sim predicts 1.00–1.01× at −11 / −15 dB; a large gain here would be as surprising as a loss.

**Amendment, written when the shipped session hit its 45-minute cap and before the flags session had produced any
result:** the shipped arm is censored, so the time ratio cannot be read. No harm is read instead on the bytes
delivered, bit-exact, by the same 45-minute cap: the flags arm passes if it delivers at least 90% of the shipped
arm's bytes, or completes.

## The operating point (calibration sessions 176 and 177)

IC-7300 at its minimum power (RFPOWER 0), preamp on, AGC FAST; FTX-1F at 0.5 W, preamp off (IPO). Forward
(IC-7300 → FTX-1F): −10.5 … −12.0 dB@4k on robust frames, about −15 dB coherent with the gap measured below. Reverse:
the IC-7300's readings scatter (+1.2, −16.8, −1.2 dB on three robust frames from the same 0.5 W transmitter), so it
is not placed; every reply in 177 decoded. 177 delivered (the initiator saw its data acknowledged); the responder was
stopped before printing its message, so its bytes are not shown.

## The pair

| | 178, shipped | 179, `--expected-end-decode --reply-sized-search` |
|---|---|---|
| ended | at the 45-minute cap (censored) | **station crash at 25.4 min** (below) |
| establishment | 3 coherent + 2 robust CONNECTs, 11 min | 3 coherent + 1 robust CONNECT |
| DATA frames the FTX-1F decoded | 16: rung 19 ×1, rung 26 ×13 (110 B each), rung 17 ×2 (1 B each) | 9, all rung 26 |
| detected ACKs keyed / heard by the IC-7300 | 10 / **3** | 6 / **6** |

Bytes delivered cannot be counted from the logs: neither responder ended its session, and the logs carry frame types,
not sequence numbers, so retransmissions are not separated (16 and 9 frames are upper bounds).

**By the rule (as amended before 179 ran): the flags arm fails the no-harm leg.** It crashed. In the window after
its 15th key-down (a 42.8 s rung-26 DATA burst) the IC-7300's `StreamingReceiver._poll_for_burst_end` raised
`RuntimeError: streaming capture span exceeded max_span_s = 95.6s ... with a carrier held up`. The window was not
captured, so whether `--expected-end-decode` caused it or reached a latent carrier-hold path is not shown. A station
must not crash on a window it cannot resolve either way; this is a defect (BACKLOG).

**One signal for H-dack20 on real radios:** with the reply-sized search the IC-7300 heard every detected ACK it was
sent (6/6), shipped heard 3 of 10, at the same operating point. One pair; the shipped losses could also be the
reverse path's scatter.

## Also found

* **The FTX-1F's receive DSP had been narrowed** (manual notch and contour at 1450 Hz, APF, NAR, width index 7)
  between the morning sessions and this run. CAT's mode read still said PKTUSB 4000 Hz. Its capture passed only
  1100–1900 Hz, and session 174 (stopped) decoded nothing. Set back by CAT (`BP00000;`, `CO000000;`, `NA00;`, `M
  PKTUSB 4000`): the floor read flat −85 dB from 300 to 3100 Hz again. The AirSpy decoded the same IC-7300 key-down
  bit-exact at +18 / +22.6 dB, which is what pointed at the receiver.
* **The report after a robust CONNECT is optimistic for a coherent pick.** In 176 the FTX-1F read −0.7 dB on the
  robust CONNECT and −4.9 dB on the next coherent burst (rung 22), 4.2 dB apart at natural drive (the sim labels
  assume 6.6). The initiator flew rung 22 (floor −3.0) on that path and lost one of its two bursts.
* The IC-7300's SNR scatter is not post-key-down AGC recovery: its noise floor is flat from the first 0.25 s of every
  dumped window with AGC FAST. A lead-in gap that sometimes holds the FTX-1F's late-keyed transmitter noise is the
  next hypothesis, untested (it needs the IC-7300's audio of a decoded window).
