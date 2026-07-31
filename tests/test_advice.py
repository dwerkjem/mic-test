"""Recommendations must follow the measurements, not the device name alone."""

from __future__ import annotations

import pytest
from conftest import make_mic

from mictest import advice


def advise(**kwargs) -> str:
    passthrough = {k: kwargs.pop(k) for k in ("description", "name", "spec", "volume")
                   if k in kwargs}
    mic = make_mic(**passthrough, **kwargs)
    return " | ".join(advice.recommend(mic))


class TestGain:
    def test_quiet_mic_told_to_raise(self):
        text = advise(peak_dbfs=-30.0)
        assert "raise the input by ~21 dB" in text
        assert "+21dB" in text  # a pactl command you can paste

    def test_hot_mic_told_to_lower(self):
        assert "lower the input by ~9 dB" in advise(peak_dbfs=0.0)

    def test_correct_level_left_alone(self):
        text = advise(peak_dbfs=-9.0)
        assert "leave it" in text
        assert "pactl" not in text  # no command when nothing needs changing

    def test_clipping_takes_priority_over_the_target(self):
        assert "unrecoverable" in advise(peak_dbfs=-1.0, clipped_pct=2.0)

    def test_software_boost_flagged(self):
        assert "Above 100%" in advise(volume=150.0)

    def test_normal_volume_not_flagged(self):
        assert "Above 100%" not in advise(volume=100.0)


class TestNoise:
    def test_poor_snr_suggests_distance_before_gain(self):
        assert "Halve your distance" in advise(snr_db=12.0)

    def test_middling_snr_is_qualified(self):
        assert "workable but not clean" in advise(snr_db=28.0)

    def test_good_snr_declines_noise_suppression(self):
        assert "No noise suppression needed" in advise(snr_db=50.0)

    def test_hum_gets_ground_loop_advice(self):
        assert "ground-loop" in advise(hum_db=25.0)

    def test_dc_offset_gets_high_pass(self):
        assert "high-pass" in advise(dc_offset=0.01)


class TestTone:
    def test_dull_suggests_checking_axis(self):
        assert "on-axis" in advise(centroid_hz=800.0)

    def test_bright_suggests_moving_closer(self):
        assert "proximity effect" in advise(centroid_hz=6000.0)

    def test_normal_tone_gets_no_comment(self):
        text = advise(centroid_hz=2500.0)
        assert "on-axis" not in text and "proximity effect" not in text

    def test_narrowband_device_ceiling_flagged(self):
        assert "cannot reproduce" in advise(spec="s16le 1ch 16000Hz")

    def test_full_band_device_not_flagged(self):
        assert "cannot reproduce" not in advise(spec="s16le 1ch 48000Hz")


@pytest.mark.parametrize(("description", "label", "phrase"), [
    ("Scarlett Solo (3rd Gen.)", "audio interface", "phantom"),
    ("Blue Microphones Analog Stereo", "USB mic", "side-address"),
    ("j5 WebCame JVCU90 Mono", "webcam mic", "fine for calls"),
    ("Built-in Audio Analog Stereo", "onboard jack", "motherboard"),
])
def test_device_specific_tips(description, label, phrase):
    assert advice.device_hint(make_mic(description=description))[0] == label
    assert phrase in advise(description=description)


def test_unknown_device_gets_no_label_but_still_gets_advice():
    mic = make_mic(description="Mystery Box", name="weird.thing")
    assert advice.device_hint(mic)[0] == ""
    assert advice.recommend(mic)  # measurement-driven tips still apply


class TestLevelWarnings:
    def test_silent_take(self):
        assert "silent" in advice.level_warnings({"peak_dbfs": -60})[0][1]

    def test_clipping(self):
        assert "clipping" in advice.level_warnings(
            {"peak_dbfs": -1, "clipped_pct": 1.0})[0][1]

    def test_hum(self):
        notes = advice.level_warnings({"peak_dbfs": -9, "hum_db": 30})
        assert any("hum" in note for _, note in notes)

    def test_healthy_take_is_quiet(self):
        assert advice.level_warnings(
            {"peak_dbfs": -9.0, "snr_db": 40.0, "clipped_pct": 0.0, "hum_db": 0.0}) == []


def test_guide_covers_the_essentials():
    text = advice.guide().lower()
    for topic in ("distance", "angle", "the room", "levels", "gain staging",
                  "monitoring", "dbfs", "side-address", "pop filter"):
        assert topic in text
