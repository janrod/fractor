"""Live RMS/peak on one sound-card input — catches a dead cable, a macOS microphone-permission
denial (it records exact zeros), a codec muted after a reconnect, or the wrong device, before
a session ever keys the radio. Opened only when the operator presses the button, and always
released before a station starts (the station must own the capture device)."""
from __future__ import annotations

import math


class Meter:
    def __init__(self):
        self.stream = None
        self.rms = 0.0
        self.peak = 0.0
        self.zeros = True            # every sample so far exactly 0.0 (the TCC-denial signature)

    def start(self, device: int | None) -> None:
        import numpy as np  # noqa: PLC0415
        import sounddevice as sd  # noqa: PLC0415

        self.zeros = True

        def cb(indata, _frames, _time, _status):
            x = indata[:, 0]
            self.rms = float(np.sqrt(np.mean(x ** 2)))
            self.peak = max(self.peak * 0.9, float(np.max(np.abs(x))))
            if self.zeros and np.any(x != 0.0):
                self.zeros = False

        self.stream = sd.InputStream(device=device, channels=1, samplerate=48000, callback=cb)
        self.stream.start()

    def stop(self) -> None:
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            finally:
                self.stream = None
        self.rms = self.peak = 0.0

    @property
    def dbfs(self) -> float:
        return 20 * math.log10(self.rms + 1e-9)
