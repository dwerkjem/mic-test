"""Shared fixtures: synthetic microphones and a scripted-session harness."""

from __future__ import annotations

import io
import json
import math
import random
import re
import sys
from pathlib import Path

import pytest

from mictest import capture, cli, config, devices, session

RATE = config.RATE

# Noise floors chosen so the synthetic mics rank good > ok > bad by SNR.
FAKE_NOISE = {"fake.good": 0.0005, "fake.ok": 0.004, "fake.bad": 0.02}
ANSI = re.compile(r"\033\[[0-9;]*[A-Za-z]")


def make_mic(description="Test Mic", name="fake.mic", spec="s16le 1ch 48000Hz",
             volume=None, **metrics) -> devices.Mic:
    """A Mic with plausible, healthy metrics unless overridden."""
    mic = devices.Mic(name=name, description=description, spec=spec,
                      volume_percent=volume)
    mic.metrics = {"peak_dbfs": -9.0, "snr_db": 45.0, "clipped_pct": 0.0,
                   "hum_db": 0.0, "dc_offset": 0.0, "centroid_hz": 2500.0,
                   "noise_dbfs": -54.0, "signal_dbfs": -9.0, **metrics}
    return mic


def synth_take(name: str, speak_seconds: float) -> list[float]:
    """Silence for the quiet window then a tone, as record_all would return it
    (the launch settle period is already trimmed off)."""
    rng = random.Random(hash(name) & 0xFFFF)
    quiet_n = int(config.QUIET_SECONDS * RATE)
    total = int((config.QUIET_SECONDS + speak_seconds + config.TAIL_SECONDS) * RATE)
    noise = FAKE_NOISE.get(name, 0.002)
    return [
        rng.gauss(0, noise)
        + (0.25 * math.sin(2 * math.pi * 220 * t / RATE) if t >= quiet_n else 0.0)
        for t in range(total)
    ]


class Harness:
    """Runs cli.main() with faked audio I/O and scripted keystrokes."""

    def __init__(self, monkeypatch, tmp_path: Path):
        self.monkeypatch = monkeypatch
        self.real_stdout = sys.stdout
        self.dir = tmp_path / "recordings"
        self.plays: list[str] = []
        self.cues: list[str] = []
        self.takes: list[list[str]] = []
        self.mics = [
            devices.Mic(name="fake.good", description="Good Condenser",
                        spec="s16le 1ch 48000Hz"),
            devices.Mic(name="fake.ok", description="Middling USB Mic",
                        spec="s16le 1ch 48000Hz"),
            devices.Mic(name="fake.bad", description="Awful Webcam Mic",
                        spec="s16le 1ch 16000Hz"),
        ]
        self.broken: set[str] = set()
        self.output = ""

        monkeypatch.setattr(session, "record_all", self._record_all)
        monkeypatch.setattr(session, "warm_up", lambda mic: None)
        monkeypatch.setattr(session, "countdown", lambda seconds=3: None)
        monkeypatch.setattr(session, "play",
                            lambda path, device=None: self.plays.append(Path(path).name))
        monkeypatch.setattr(cli, "discover_mics", lambda: list(self.mics))
        # Keep the suite hermetic: it must not depend on ffmpeg being installed.
        monkeypatch.setattr("shutil.which", lambda tool: f"/usr/bin/{tool}")

    def add_mic(self, description: str, name: str | None = None) -> None:
        name = name or f"fake.{description.lower().replace(' ', '')}"
        self.mics.append(devices.Mic(name=name, description=description,
                                     spec="s16le 1ch 48000Hz"))

    def add_broken_mic(self, description="Broken Mic") -> None:
        self.add_mic(description, name="fake.broken")
        self.broken.add("fake.broken")

    def _record_all(self, mics, speak_seconds, cue):
        self.takes.append([m.name for m in mics])
        for phase in ("settle", "quiet", "speak", "wrap"):
            self.cues.append(phase)
            cue(phase, 0.01)  # exercise the real cue rendering, just briefly
        takes, errors = {}, {}
        for mic in mics:
            if mic.name in self.broken:
                errors[mic.name] = "simulated device failure"
            else:
                takes[mic.name] = synth_take(mic.name, speak_seconds)
        # The real return type, so the suite notices when the caller and it disagree.
        return capture.TakeResult(audio=takes, errors=errors, origin=0.0, spans=[])

    def run(self, keys: list[str], argv: list[str] | None = None) -> int:
        # Short takes: pure-Python analysis is the bulk of the suite's runtime, and
        # 1s of speech is still far more than any measurement window needs.
        argv = ["--dir", str(self.dir), "--seconds", "1", "--seed", "42", *(argv or [])]
        self.monkeypatch.setattr("sys.stdin", io.StringIO("\n".join(keys) + "\n"))
        buf = io.StringIO()
        self.monkeypatch.setattr("sys.stdout", buf)
        try:
            code = cli.main(argv)
        finally:
            # Restore only stdout — undo() would also drop the audio fakes, and a
            # second run() in the same test would then reach the real paplay.
            self.monkeypatch.setattr("sys.stdout", self.real_stdout)
        self.output = ANSI.sub("", buf.getvalue())
        return code

    # -- helpers over the artefacts a run leaves behind ----------------------

    @property
    def results(self) -> dict:
        return json.loads((self.dir / "results.json").read_text())

    @property
    def scores(self) -> dict[str, float]:
        return {r["description"]: r["score"] for r in self.results["ranking"]}

    @property
    def clips(self) -> list[str]:
        return sorted(p.name for p in self.dir.glob("take-*.wav"))

    def section(self, start: str, end: str) -> str:
        return self.output[self.output.index(start):self.output.index(end)]


@pytest.fixture
def harness(monkeypatch, tmp_path):
    return Harness(monkeypatch, tmp_path)


# A full run with no drops, no redo: 3 pairs, then decline the default-source change.
CLEAN_RUN = ["", "", "", "a", "t", "b", "n"]
