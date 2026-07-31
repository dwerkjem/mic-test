"""Signal analysis, in pure Python.

No numpy on purpose: uv's interpreter here resolves through a loader that can't
see the system libstdc++, so numpy's wheel fails to import. Everything below is
cheap enough at these sizes — a full take analyses in well under a second.
"""

from __future__ import annotations

import math

from .config import (
    FFT_SIZE,
    HUM_DECIMATION,
    HUM_TARGETS,
    PEAK_CEILING,
    RATE,
    SPLICE_FADE_MS,
    SPLICE_GUARD,
    SPLICE_MIN_SEGMENT,
    TARGET_RMS_DBFS,
)


def dbfs(value: float) -> float:
    return 20.0 * math.log10(max(value, 1e-9))


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100.0
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return ordered[int(k)]
    return ordered[lo] * (hi - k) + ordered[hi] * (k - lo)


def frame_rms(samples: list[float], frame_ms: int = 20) -> list[float]:
    n = max(int(RATE * frame_ms / 1000), 1)
    out = []
    for start in range(0, len(samples) - n + 1, n):
        total = 0.0
        for value in samples[start:start + n]:
            total += value * value
        out.append(math.sqrt(total / n))
    return out or [0.0]


def voiced_level(samples: list[float]) -> float:
    """Median level of the loudest fifth of the frames — i.e. actual speech."""
    frames = frame_rms(samples)
    threshold = percentile(frames, 80)
    loud = [f for f in frames if f >= threshold]
    return percentile(loud or frames, 50)


def _fft_in_place(re: list[float], im: list[float]) -> None:
    """Iterative radix-2 Cooley-Tukey. len(re) must be a power of two."""
    n = len(re)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            re[i], re[j] = re[j], re[i]
            im[i], im[j] = im[j], im[i]

    length = 2
    while length <= n:
        angle = -2.0 * math.pi / length
        wr, wi = math.cos(angle), math.sin(angle)
        half = length // 2
        for base in range(0, n, length):
            cr, ci = 1.0, 0.0
            for k in range(base, base + half):
                p = k + half
                tr = re[p] * cr - im[p] * ci
                ti = re[p] * ci + im[p] * cr
                re[p] = re[k] - tr
                im[p] = im[k] - ti
                re[k] += tr
                im[k] += ti
                cr, ci = cr * wr - ci * wi, cr * wi + ci * wr
        length <<= 1


_HANN: dict[int, list[float]] = {}


def _hann(n: int) -> list[float]:
    if n not in _HANN:
        _HANN[n] = [0.5 - 0.5 * math.cos(2.0 * math.pi * i / (n - 1)) for i in range(n)]
    return _HANN[n]


def avg_magnitude(samples: list[float], n: int = FFT_SIZE,
                  max_windows: int = 6) -> list[float]:
    """Magnitude spectrum averaged over several windows spread across the audio."""
    if len(samples) < n:
        return []
    window = _hann(n)
    span = len(samples) - n
    count = min(max_windows, max(span // n, 0) + 1)
    starts = [round(span * i / (count - 1)) if count > 1 else 0 for i in range(count)]

    acc = [0.0] * (n // 2 + 1)
    for start in starts:
        segment = samples[start:start + n]
        mean = sum(segment) / n
        re = [(segment[i] - mean) * window[i] for i in range(n)]
        im = [0.0] * n
        _fft_in_place(re, im)
        for k in range(len(acc)):
            acc[k] += math.hypot(re[k], im[k])
    return [v / len(starts) for v in acc]


def decimate(samples: list[float], factor: int) -> list[float]:
    """Box-average downsample. Crude, but fine for the sub-500 Hz band."""
    return [sum(samples[i:i + factor]) / factor
            for i in range(0, len(samples) - factor + 1, factor)]


def spectral_centroid(samples: list[float]) -> float:
    """Rough brightness cue: a dull webcam mic sits far below a bright condenser."""
    spec = avg_magnitude(samples)
    if not spec:
        return 0.0
    total = sum(spec)
    if total <= 0:
        return 0.0
    step = RATE / FFT_SIZE
    return sum(mag * k * step for k, mag in enumerate(spec)) / total


def hum_db(samples: list[float]) -> float:
    """Energy at 50/60 Hz and their second harmonics, over the 20-500 Hz median."""
    low = decimate(samples, HUM_DECIMATION)
    spec = avg_magnitude(low, max_windows=3)
    if not spec:
        return 0.0
    step = (RATE / HUM_DECIMATION) / FFT_SIZE

    peak, baseline = 0.0, []
    for k, mag in enumerate(spec):
        freq = k * step
        if not 20.0 <= freq <= 500.0:
            continue
        if any(abs(freq - t) <= 3.0 for t in HUM_TARGETS):
            peak = max(peak, mag)
        else:
            baseline.append(mag)
    floor = percentile(baseline, 50)
    if peak <= 0 or floor <= 0:
        return 0.0
    return dbfs(peak / floor)


def _fade_edges(segment: list[float]) -> list[float]:
    """Ramp both ends so spliced segments don't butt together with a click."""
    n = min(int(SPLICE_FADE_MS * RATE / 1000), len(segment) // 2)
    if n < 1:
        return segment
    out = segment[:]
    for i in range(n):
        gain = i / n
        out[i] *= gain
        out[-1 - i] *= gain
    return out


def splice(samples: list[float], spans: list[tuple[float, float]], origin: float,
           quiet_len: int) -> list[float]:
    """Keep the silent lead-in, then only the spans where a line was performed.

    `spans` are monotonic (start, end) pairs and `origin` is the monotonic time
    that sample 0 corresponds to, so the same spans cut every microphone at the
    same points — which is what keeps the comparison fair.
    """
    if not spans:
        return samples

    out = samples[:quiet_len]
    guard = int(SPLICE_GUARD * RATE)
    floor = int(SPLICE_MIN_SEGMENT * RATE)
    for start, end in spans:
        a = int((start - origin) * RATE)
        b = int((end - origin) * RATE)
        if b - a > 2 * guard + floor:
            # Trim the ends: the Enter keystroke that closed this line lands at
            # `b`, and the one that opened it at `a`.
            a, b = a + guard, b - guard
        a, b = max(a, quiet_len), min(b, len(samples))
        if b - a > 0:
            out.extend(_fade_edges(samples[a:b]))
    return out


def analyse(raw: list[float], quiet_len: int) -> dict:
    """Measure one take. `quiet_len` samples of silent lead-in set the noise floor."""
    quiet = raw[:quiet_len]
    speech = raw[quiet_len:]
    if len(speech) < RATE // 2:
        speech = raw

    noise = percentile(frame_rms(quiet), 50) if quiet else 0.0
    signal = voiced_level(speech)
    peak = max((abs(v) for v in raw), default=0.0)
    clipped = 100.0 * sum(1 for v in raw if abs(v) > 0.995) / len(raw) if raw else 0.0

    return {
        "noise_dbfs": dbfs(noise),
        "signal_dbfs": dbfs(signal),
        "snr_db": dbfs(signal) - dbfs(noise),
        "peak_dbfs": dbfs(peak),
        "clipped_pct": clipped,
        "dc_offset": sum(raw) / len(raw) if raw else 0.0,
        "centroid_hz": spectral_centroid(speech),
        "hum_db": hum_db(quiet if len(quiet) > RATE // 2 else raw),
    }


def normalise(samples: list[float], enabled: bool = True) -> list[float]:
    """Match perceived loudness so the blind test judges quality, not gain."""
    if not enabled:
        return samples
    rms = voiced_level(samples)
    if rms <= 1e-6:
        return samples
    gain = (10.0 ** (TARGET_RMS_DBFS / 20.0)) / rms
    peak = max((abs(v) for v in samples), default=0.0)
    if peak > 0:
        gain = min(gain, PEAK_CEILING / peak)
    return [v * gain for v in samples]
