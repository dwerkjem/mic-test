"""WAV round trips and the guards around ffmpeg capture."""

from __future__ import annotations

import math
import subprocess
import wave
from array import array

import pytest
from conftest import make_mic

from mictest import capture, config

RATE = config.RATE


def test_wav_round_trip(tmp_path):
    src = [0.4 * math.sin(2 * math.pi * 1000 * t / RATE) for t in range(RATE)]
    path = tmp_path / "rt.wav"
    capture.write_wav(path, src)

    with wave.open(str(path), "rb") as fh:
        assert (fh.getnchannels(), fh.getsampwidth(), fh.getframerate()) == (1, 2, RATE)
        assert fh.getnframes() == RATE

    back = capture.read_wav(path)
    assert max(abs(a - b) for a, b in zip(src, back)) < 1e-4


def test_write_wav_clamps_instead_of_wrapping(tmp_path):
    """Out-of-range samples must saturate; wrapping would flip them to the
    opposite polarity and sound like violent distortion."""
    path = tmp_path / "clamped.wav"
    capture.write_wav(path, [2.0, -2.0, 0.0])
    with wave.open(str(path), "rb") as fh:
        assert list(array("h", fh.readframes(3))) == [32767, -32767, 0]


def test_read_wav_downmixes_stereo(tmp_path):
    path = tmp_path / "stereo.wav"
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(2)
        fh.setsampwidth(2)
        fh.setframerate(RATE)
        fh.writeframes(array("h", [1000, 3000, -1000, -3000]).tobytes())
    assert capture.read_wav(path) == pytest.approx([2000 / 32768, -2000 / 32768])


def test_read_wav_rejects_non_16_bit(tmp_path):
    path = tmp_path / "8bit.wav"
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(1)
        fh.setframerate(RATE)
        fh.writeframes(b"\x00\x40\x80")
    with pytest.raises(RuntimeError, match="16-bit"):
        capture.read_wav(path)


def test_ffmpeg_command_requests_exact_duration_and_mono():
    cmd = capture._ffmpeg_cmd(make_mic(name="alsa_input.x"), 5.5, "/tmp/out.wav")
    assert cmd[cmd.index("-t") + 1] == "5.500"
    assert cmd[cmd.index("-i") + 1] == "alsa_input.x"
    assert cmd[cmd.index("-ac") + 1] == "1"
    assert cmd[cmd.index("-ar") + 1] == str(RATE)
    assert "-nostdin" in cmd  # or ffmpeg eats the keystrokes meant for our prompts


def test_capture_refuses_a_vanished_device(monkeypatch, tmp_path):
    """Pulse silently falls back to the default source for an unknown name, which
    would let the same physical mic enter the shootout twice."""
    monkeypatch.setattr(capture, "source_exists", lambda name: False)
    with pytest.raises(RuntimeError, match="no longer available"):
        capture._capture(make_mic(name="gone"), 1.0, tmp_path / "x.wav")


def test_take_length_covers_every_phase():
    assert capture.take_length(15.0) == (config.LAUNCH_SETTLE + config.QUIET_SECONDS
                                         + 15.0 + config.TAIL_SECONDS)


class _FakeProc:
    def __init__(self, returncode=0, stderr=b""):
        self.returncode = returncode
        self._stderr = stderr

    def communicate(self, timeout=None):
        return b"", self._stderr

    def kill(self):
        self.returncode = -9


def test_collect_reports_ffmpeg_error(tmp_path):
    proc = _FakeProc(returncode=1, stderr=b"Device or resource busy\n")
    with pytest.raises(RuntimeError, match="busy"):
        capture._collect(proc, tmp_path / "missing.wav", 1.0)


def test_collect_rejects_a_truncated_take(tmp_path):
    path = tmp_path / "short.wav"
    capture.write_wav(path, [0.0] * (RATE // 10))  # 0.1s when 3s was asked for
    with pytest.raises(RuntimeError, match="only captured"):
        capture._collect(_FakeProc(), path, 3.0)


def test_collect_removes_the_temp_file(tmp_path):
    path = tmp_path / "take.wav"
    capture.write_wav(path, [0.0] * RATE)
    capture._collect(_FakeProc(), path, 1.0)
    assert not path.exists()


def test_collect_times_out_cleanly(tmp_path, monkeypatch):
    class Hanging(_FakeProc):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def communicate(self, timeout=None):
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired("ffmpeg", timeout)
            return b"", b""

    with pytest.raises(RuntimeError, match="timed out"):
        capture._collect(Hanging(), tmp_path / "x.wav", 1.0)
