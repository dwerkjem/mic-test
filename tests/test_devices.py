"""Device discovery: monitors must never be offered as microphones."""

from __future__ import annotations

import json
import subprocess

import pytest

from mictest import devices


@pytest.mark.parametrize("src", [
    {"monitor_of_sink": "some.sink", "name": "x"},
    {"name": "x", "properties": {"device.class": "monitor"}},
    {"name": "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor"},
])
def test_monitors_are_rejected(src):
    assert devices._is_monitor(src)


def test_real_input_is_kept():
    assert not devices._is_monitor({
        "name": "alsa_input.usb-Blue", "monitor_of_sink": "",
        "properties": {"device.class": "sound"},
    })


@pytest.mark.parametrize(("src", "want"), [
    ({"volume": {"mono": {"value_percent": "132%"}}}, 132.0),
    ({"volume": {"front-left": {"value_percent": "100%"}}}, 100.0),
    ({}, None),
    ({"volume": {"mono": {"value_percent": "bogus"}}}, None),
])
def test_volume_parsing(src, want):
    assert devices._volume_percent(src) == want


def _fake_pactl(monkeypatch, payload):
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")
    monkeypatch.setattr(subprocess, "run", run)


def test_discover_filters_monitors_and_reads_volume(monkeypatch):
    _fake_pactl(monkeypatch, [
        {"name": "alsa_input.usb-Blue", "description": "Blue Microphones",
         "sample_specification": "s16le 2ch 48000Hz",
         "volume": {"mono": {"value_percent": "80%"}}},
        {"name": "alsa_output.x.monitor", "description": "Monitor of x",
         "monitor_of_sink": "x"},
    ])
    mics = devices.discover_mics()
    assert [m.description for m in mics] == ["Blue Microphones"]
    assert mics[0].volume_percent == 80.0


def test_discover_falls_back_to_name_when_description_missing(monkeypatch):
    _fake_pactl(monkeypatch, [{"name": "alsa_input.nameless"}])
    assert devices.discover_mics()[0].short == "alsa_input.nameless"


def test_discover_raises_on_pactl_failure(monkeypatch):
    def boom(cmd, **kwargs):
        raise FileNotFoundError("pactl")
    monkeypatch.setattr(subprocess, "run", boom)
    with pytest.raises(RuntimeError, match="pactl"):
        devices.discover_mics()


def test_source_exists_matches_exact_name(monkeypatch):
    listing = "62\talsa_input.usb-Blue\tPipeWire\ts16le 2ch 48000Hz\tSUSPENDED\n"

    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout=listing, stderr="")
    monkeypatch.setattr(subprocess, "run", run)

    assert devices.source_exists("alsa_input.usb-Blue")
    assert not devices.source_exists("alsa_input.usb-Bl")  # no prefix matching
    assert not devices.source_exists("PipeWire")  # must match the name column only


def test_source_exists_assumes_present_when_pactl_is_unavailable(monkeypatch):
    def boom(cmd, **kwargs):
        raise OSError("no pactl")
    monkeypatch.setattr(subprocess, "run", boom)
    assert devices.source_exists("anything")
