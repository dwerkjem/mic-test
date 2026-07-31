#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Blind A/B microphone shootout for PulseAudio / PipeWire systems.

Records one take through every microphone at once — so they all hear an
identical performance — then loudness-matches the clips and plays them back in
randomised pairs labelled only "A" and "B". You pick the better one. Identities
are revealed only after the last comparison, along with per-mic setup advice.

    ./mic_test.py                 # full run: record, then blind test
    ./mic_test.py --guide         # how to position a mic and set its levels
    ./mic_test.py --replay        # blind-test the clips from a previous run
    ./mic_test.py --list          # just show the detected microphones

No Python dependencies on purpose — no wheels to install, nothing to break.
Needs ffmpeg (capture) and pulseaudio-utils (device listing, playback).
The implementation lives in the mictest package next to this file.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mictest.cli import run

if __name__ == "__main__":
    run()
