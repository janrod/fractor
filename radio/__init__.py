"""radio/ — the software-to-hardware bridge (Phase 3-style I/O).

This package is the *pedestal*: it turns the sim-validated modem into something a
real transceiver can run. It is deliberately separated from the offline numerical
packages (``channel_sim/``, ``modem/``, ``fec/``) so that nothing here is imported
by the DSP code, and so the hardware dependencies (a sound card, a CAT/PTT serial
link) stay optional.

Layers, cleanest-first:

- :mod:`radio.wav` — real audio ↔ 16-bit PCM WAV, the interchange format a sound
  card plays and records. Pure stdlib, always available, fully tested.
- :mod:`radio.tnc` — a :class:`~radio.tnc.Tnc` that wraps the radio-ready
  :class:`~modem.otalink.OTALink` (coding + framing + passband + acquisition) with
  WAV convenience and an **in-memory loopback** for automated end-to-end testing.
- :mod:`radio.hardware` — the real-hardware layer: a live sound card
  (``sounddevice``) and rig control (``hamlib``/``rigctl``) for PTT and CAT, behind
  import guards with mock stand-ins. This is the only code that touches a serial
  port or an audio device; it runs on the operator's machine, not in the sim.
"""

from __future__ import annotations

from .wav import read_wav, write_wav

__all__ = ["read_wav", "write_wav"]
