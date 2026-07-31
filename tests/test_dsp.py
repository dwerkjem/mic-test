"""Signal analysis checked against signals whose properties we know exactly."""

from __future__ import annotations

import cmath
import math
import random

import pytest

from mictest import config, dsp

RATE = config.RATE


def sine(freq, seconds, amp=0.3, noise=0.0, seed=0):
    rng = random.Random(seed)
    return [amp * math.sin(2 * math.pi * freq * t / RATE) + (rng.gauss(0, noise) if noise else 0.0)
            for t in range(int(seconds * RATE))]


def test_fft_matches_naive_dft():
    n = 64
    rng = random.Random(7)
    signal = [rng.uniform(-1, 1) for _ in range(n)]
    re, im = signal[:], [0.0] * n
    dsp._fft_in_place(re, im)
    for k in range(n):
        want = sum(signal[t] * cmath.exp(-2j * math.pi * k * t / n) for t in range(n))
        assert abs(complex(re[k], im[k]) - want) < 1e-9


@pytest.mark.parametrize(("values", "pct", "want"), [
    ([1, 2, 3, 4, 5], 50, 3),
    ([0, 10], 25, 2.5),
    ([], 50, 0.0),
    ([5], 99, 5),
])
def test_percentile(values, pct, want):
    assert dsp.percentile(values, pct) == pytest.approx(want)


def test_frame_rms_of_known_sine():
    level = dsp.percentile(dsp.frame_rms(sine(440, 1.0, amp=0.5)), 50)
    assert dsp.dbfs(level) == pytest.approx(dsp.dbfs(0.5 / math.sqrt(2)), abs=0.1)


def test_dbfs_floor_is_finite():
    assert dsp.dbfs(0.0) < -150  # silence must not produce -inf or a domain error


class TestAnalyse:
    """A quiet lead-in followed by a loud tone has a known SNR and peak."""

    @pytest.fixture
    def take(self):
        rng = random.Random(1)
        quiet_len = int(config.QUIET_SECONDS * RATE)
        quiet = [rng.gauss(0, 0.001) for _ in range(quiet_len)]
        return quiet + sine(300, 3.0, amp=0.3, noise=0.001, seed=2), quiet_len

    def test_snr(self, take):
        raw, quiet_len = take
        want = dsp.dbfs(0.3 / math.sqrt(2)) - dsp.dbfs(0.001)
        assert dsp.analyse(raw, quiet_len)["snr_db"] == pytest.approx(want, abs=1.5)

    def test_noise_floor(self, take):
        raw, quiet_len = take
        assert dsp.analyse(raw, quiet_len)["noise_dbfs"] == pytest.approx(
            dsp.dbfs(0.001), abs=1.5)

    def test_peak(self, take):
        raw, quiet_len = take
        assert dsp.analyse(raw, quiet_len)["peak_dbfs"] == pytest.approx(
            dsp.dbfs(0.3), abs=0.5)

    def test_no_false_clipping(self, take):
        raw, quiet_len = take
        assert dsp.analyse(raw, quiet_len)["clipped_pct"] == 0.0

    def test_clipping_detected(self):
        square = [1.0 if t % 2 else -1.0 for t in range(RATE)]
        assert dsp.analyse(square, RATE // 2)["clipped_pct"] > 90

    def test_empty_input_does_not_crash(self):
        assert dsp.analyse([], 0)["snr_db"] == 0.0


def test_centroid_tracks_pitch():
    dull = dsp.spectral_centroid(sine(200, 2.0))
    bright = dsp.spectral_centroid(sine(6000, 2.0))
    assert dull < 400 < 5000 < bright


def test_centroid_of_short_input_is_zero():
    assert dsp.spectral_centroid([0.1] * 100) == 0.0


def test_hum_detection():
    rng = random.Random(3)
    clean = [rng.gauss(0, 0.01) for _ in range(RATE * 2)]
    buzzy = [v + 0.02 * math.sin(2 * math.pi * 50 * t / RATE)
             for t, v in enumerate(clean)]
    assert dsp.hum_db(clean) < config.HUM_WARN_DB
    assert dsp.hum_db(buzzy) > 20


@pytest.mark.parametrize("amp", [0.02, 0.3, 0.9])
def test_normalise_hits_target_without_clipping(amp):
    out = dsp.normalise(sine(300, 2.0, amp=amp))
    assert dsp.dbfs(dsp.voiced_level(out)) == pytest.approx(config.TARGET_RMS_DBFS, abs=0.5)
    assert max(abs(v) for v in out) <= config.PEAK_CEILING + 1e-9


def test_normalise_respects_peak_ceiling():
    """A square wave can't reach the RMS target without clipping; the ceiling wins."""
    loud = [0.99 if t % 2 else -0.99 for t in range(RATE)]
    assert max(abs(v) for v in dsp.normalise(loud)) <= config.PEAK_CEILING + 1e-9


def test_normalise_leaves_silence_alone():
    assert dsp.normalise([0.0] * 1000) == [0.0] * 1000


def test_normalise_disabled_is_identity():
    src = sine(300, 0.5, amp=0.1)
    assert dsp.normalise(src, enabled=False) is src
