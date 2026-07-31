"""Recording and playback.

Capture goes through ffmpeg, which honours -t exactly, counting from the first
captured sample. parecord is unusable here: it flushes in 64 KiB blocks and
loses whatever is still buffered when it's signalled, so a timed 4s run comes
back with 2s of audio.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path

from .config import LAUNCH_SETTLE, QUIET_SECONDS, RATE, TAIL_SECONDS
from .devices import Mic, source_exists


def read_wav(path: Path) -> list[float]:
    with wave.open(str(path), "rb") as fh:
        if fh.getsampwidth() != 2:
            raise RuntimeError(f"expected 16-bit audio, got {fh.getsampwidth() * 8}-bit")
        channels = fh.getnchannels()
        frames = fh.readframes(fh.getnframes())
    pcm = array("h")
    pcm.frombytes(frames[:len(frames) - len(frames) % 2])
    if sys.byteorder == "big":
        pcm.byteswap()
    samples = [v / 32768.0 for v in pcm]
    if channels > 1:  # shouldn't happen (we ask for mono), but don't produce garbage
        samples = [sum(samples[i:i + channels]) / channels
                   for i in range(0, len(samples) - channels + 1, channels)]
    return samples


def write_wav(path: Path, samples: list[float]) -> None:
    pcm = array("h", bytes(2 * len(samples)))
    for i, value in enumerate(samples):
        if value > 1.0:
            value = 1.0
        elif value < -1.0:
            value = -1.0
        pcm[i] = int(value * 32767)
    if sys.byteorder == "big":
        pcm.byteswap()
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(RATE)
        fh.writeframes(pcm.tobytes())


def play(path: Path, device: str | None = None) -> None:
    cmd = ["paplay"]
    if device:
        cmd += ["--device", device]
    cmd.append(str(path))
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait()
        raise


def _ffmpeg_cmd(mic: Mic, seconds: float, path: Path) -> list[str]:
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-f", "pulse", "-i", mic.name,
        "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le",
        "-t", f"{seconds:.3f}", "-y", str(path),
    ]


def _check_available(mic: Mic) -> None:
    # Pulse silently falls back to the default source for an unknown name, which
    # would put the same physical mic into the shootout twice. Check up front.
    if not source_exists(mic.name):
        raise RuntimeError("device is no longer available (unplugged?)")


def _collect(proc: subprocess.Popen, path: Path, seconds: float,
             stopped_early: bool = False) -> list[float]:
    """Wait for one capture to finish and return its samples.

    When we signalled ffmpeg ourselves it exits 255 having finalised the file
    properly, so that's a success; `seconds` then means the minimum we expect
    rather than the amount requested.
    """
    ok = (0, 255) if stopped_early else (0,)
    try:
        _, stderr = proc.communicate(timeout=seconds * 2 + 20)
    except subprocess.TimeoutExpired:
        proc.kill()
        _, stderr = proc.communicate()
        path.unlink(missing_ok=True)
        raise RuntimeError("capture timed out — device may be busy") from None

    if proc.returncode not in ok or not path.exists():
        lines = (stderr or b"").decode(errors="replace").strip().splitlines()
        path.unlink(missing_ok=True)
        raise RuntimeError(lines[-1] if lines else f"ffmpeg exited {proc.returncode}")

    try:
        samples = read_wav(path)
    finally:
        path.unlink(missing_ok=True)

    if len(samples) < seconds * RATE * 0.5:  # badly short: something went wrong
        raise RuntimeError(f"only captured {len(samples) / RATE:.2f}s "
                           f"of the expected {seconds:.2f}s")
    return samples


def _capture(mic: Mic, seconds: float, path: Path) -> list[float]:
    """Blocking single-device capture. Used for warm-up."""
    _check_available(mic)
    path.unlink(missing_ok=True)
    proc = subprocess.Popen(_ffmpeg_cmd(mic, seconds, path),
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return _collect(proc, path, seconds)


def warm_up(mic: Mic) -> None:
    """Briefly open the device so the real take isn't truncated by ALSA wake-up.

    A suspended source takes over a second to start streaming; once it's running,
    start-up drops to ~0.2s. Doubles as an early check that the device works.
    """
    tmp = Path(tempfile.gettempdir()) / f"mic-test-warmup-{os.getpid()}.wav"
    _capture(mic, 0.4, tmp)


def take_length(speak_seconds: float) -> float:
    return LAUNCH_SETTLE + QUIET_SECONDS + speak_seconds + TAIL_SECONDS


@dataclass
class TakeResult:
    audio: dict[str, list[float]]  # device name -> samples, launch settle trimmed
    errors: dict[str, str]  # device name -> why it produced nothing
    origin: float  # monotonic time that sample 0 corresponds to
    spans: list[tuple[float, float]]  # monotonic (start, end) per script line


def record_all(mics: list[Mic], speak_seconds: float, cue) -> TakeResult:
    """Capture every microphone at once, so all of them hear the same take.

    Streams start within a few hundred milliseconds of each other (they have all
    been warmed up by now), and LAUNCH_SETTLE seconds are trimmed off the front
    of each, which absorbs that spread — every clip is aligned to well inside the
    silent window.

    `cue(phase, seconds)` drives the on-screen prompts and paces the take, so it
    must block for roughly `seconds`. For the "speak" phase it may return spans
    marking when each script line was performed; a self-paced take finishes as
    soon as that returns, rather than running out the clock.
    """
    total = take_length(speak_seconds)
    tmp = Path(tempfile.gettempdir())
    procs: dict[str, tuple[subprocess.Popen, Path]] = {}
    errors: dict[str, str] = {}

    for i, mic in enumerate(mics):
        path = tmp / f"mic-test-{os.getpid()}-{i}.wav"
        try:
            _check_available(mic)
            path.unlink(missing_ok=True)
            procs[mic.name] = (
                subprocess.Popen(_ffmpeg_cmd(mic, total, path),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE),
                path,
            )
        except (RuntimeError, OSError) as exc:
            errors[mic.name] = str(exc)

    launched = time.monotonic()
    cue("settle", LAUNCH_SETTLE)
    cue("quiet", QUIET_SECONDS)
    spans = cue("speak", speak_seconds) or []
    cue("wrap", TAIL_SECONDS)

    # Self-paced takes end when the reader is done, not when -t runs out. ffmpeg
    # finalises the file on a signal, so stopping here loses nothing.
    elapsed = time.monotonic() - launched
    stopped_early = elapsed < total - 0.5
    if stopped_early:
        for proc, _ in procs.values():
            if proc.poll() is None:
                proc.terminate()

    expected = min(elapsed, total)
    takes: dict[str, list[float]] = {}
    drop = int(LAUNCH_SETTLE * RATE)
    for mic in mics:
        if mic.name not in procs:
            continue
        proc, path = procs[mic.name]
        try:
            takes[mic.name] = _collect(proc, path, expected, stopped_early)[drop:]
        except RuntimeError as exc:
            errors[mic.name] = str(exc)
    return TakeResult(audio=takes, errors=errors, origin=launched + LAUNCH_SETTLE,
                      spans=spans)
