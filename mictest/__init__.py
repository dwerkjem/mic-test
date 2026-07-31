"""Blind A/B microphone shootout.

  config    tunable constants and the read-aloud script
  ui        colour, prompts, and the live cues during a take
  dsp       levels, SNR, spectrum, hum — pure Python, no numpy
  devices   enumerating capture devices through pactl
  capture   recording (ffmpeg) and playback (paplay)
  advice    measurements turned into settings you can change
  session   the phases of a run
  cli       argument parsing and the top-level run
"""

__version__ = "1.0.0"
