"""Tests that need real microphones.

Skipped unless MIC_TEST_HARDWARE=1, because they open every capture device on
the machine and record a few seconds of room audio.

    MIC_TEST_HARDWARE=1 uv run pytest -m hardware
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from mictest import capture, config, devices

pytestmark = [
    pytest.mark.hardware,
    pytest.mark.skipif(os.environ.get("MIC_TEST_HARDWARE") != "1",
                       reason="needs real microphones; set MIC_TEST_HARDWARE=1"),
    pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg"),
]


@pytest.fixture(scope="module")
def mics():
    found = devices.discover_mics()
    if len(found) < 2:
        pytest.skip("needs at least two capture devices")
    for mic in found:
        try:
            capture.warm_up(mic)
        except RuntimeError:
            pass
    return found


def test_ffmpeg_honours_the_requested_duration(mics):
    """The reason capture doesn't use parecord: parecord flushes in 64 KiB blocks
    and loses the buffered tail, returning ~2s for a 4s request."""
    samples = capture._capture(mics[0], 3.0,
                               Path(tempfile.gettempdir()) / "mictest-duration.wav")
    assert len(samples) / config.RATE == pytest.approx(3.0, abs=0.15)


def test_all_devices_capture_simultaneously(mics):
    speak = 2.0
    expected = config.QUIET_SECONDS + speak + config.TAIL_SECONDS
    phases = []

    def cue(phase, seconds):
        phases.append(phase)
        time.sleep(seconds)

    takes, errors = capture.record_all(mics, speak, cue)

    assert phases == ["settle", "quiet", "speak", "wrap"]
    assert not errors, errors
    assert set(takes) == {m.name for m in mics}
    for name, samples in takes.items():
        assert len(samples) / config.RATE == pytest.approx(expected, abs=0.15), name


def test_stream_starts_are_aligned_within_the_settle_window(mics):
    """Every ffmpeg exits `total` seconds after its own stream start, so the
    spread in exit times is the spread in start times — which LAUNCH_SETTLE gets
    trimmed to absorb. Measured at 0.07s across four devices."""
    total, tmp, procs = 2.0, Path(tempfile.gettempdir()), []
    start = time.monotonic()
    for i, mic in enumerate(mics):
        path = tmp / f"mictest-align-{i}.wav"
        procs.append((subprocess.Popen(capture._ffmpeg_cmd(mic, total, path),
                                       stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL), path))
    exits = []
    for proc, path in procs:
        proc.wait()
        exits.append(time.monotonic() - start)
        path.unlink(missing_ok=True)

    assert max(exits) - min(exits) < config.LAUNCH_SETTLE


def test_capture_leaves_no_temp_files(mics):
    capture.record_all(mics[:2], 1.0, lambda phase, seconds: time.sleep(seconds))
    assert not list(Path(tempfile.gettempdir()).glob(f"mic-test-{os.getpid()}-*"))
