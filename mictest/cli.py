"""Argument parsing and the top-level run."""

from __future__ import annotations

import argparse
import random
import shutil
import sys
from pathlib import Path

from .advice import guide
from .config import DEFAULT_SPEAK_SECONDS
from .devices import discover_mics
from .session import (
    blind_knockout,
    blind_round_robin,
    choose_mics,
    load_previous,
    record_phase,
    save_takes,
    show_results,
)
from .ui import BOLD, DIM, RED, YELLOW, ask, color

REQUIRED_TOOLS = {"pactl": "pulseaudio-utils", "paplay": "pulseaudio-utils",
                  "ffmpeg": "ffmpeg"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mic_test.py",
        description="Blind A/B microphone shootout: record every mic at once, "
                    "compare them unlabelled, get setup advice for each.",
    )
    parser.add_argument("--seconds", type=float, default=DEFAULT_SPEAK_SECONDS,
                        help=f"reading time, after the silent lead-in "
                             f"(default: {DEFAULT_SPEAK_SECONDS:.0f})")
    parser.add_argument("--dir", type=Path,
                        default=Path(__file__).resolve().parent.parent / "recordings",
                        help="where clips and results are stored")
    parser.add_argument("--mode", choices=["round-robin", "knockout"],
                        default="round-robin",
                        help="round-robin ranks every mic; knockout is quicker for many")
    parser.add_argument("--no-normalize", action="store_true",
                        help="skip loudness matching (louder mics will tend to 'win')")
    parser.add_argument("--output-device", help="playback sink for the blind test")
    parser.add_argument("--replay", action="store_true",
                        help="re-run the blind test on the previous run's clips")
    parser.add_argument("--list", action="store_true", help="list microphones and exit")
    parser.add_argument("--guide", action="store_true",
                        help="how to position a mic and set its levels, then exit")
    parser.add_argument("--seed", type=int, help="fix the shuffle order (for debugging)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.guide:
        print(guide())
        return 0

    if args.seed is not None:
        random.seed(args.seed)

    missing = {pkg for tool, pkg in REQUIRED_TOOLS.items() if not shutil.which(tool)}
    if missing:
        print(color(f"Missing required tools — install: {', '.join(sorted(missing))}", RED))
        return 1

    try:
        if args.list:
            for mic in discover_mics():
                print(f"{mic.short}\n  {color(mic.name, DIM)}\n  {color(mic.spec, DIM)}")
            return 0

        args.dir.mkdir(parents=True, exist_ok=True)
        normalise_on = not args.no_normalize

        print(color("\n  BLIND MICROPHONE TEST", BOLD))
        print(color("  Wear headphones — speaker playback muddies the comparison.", YELLOW))
        print(color("  New to mic setup? Run with --guide first.", DIM))

        if args.replay:
            mics = load_previous(args.dir)
            print(color(f"\n  Replaying {len(mics)} saved takes.", DIM))
        else:
            available = discover_mics()
            if len(available) < 2:
                print(color("\nNeed at least two microphones to compare.", RED))
                return 1
            selected = choose_mics(available)
            if len(selected) < 2:
                print(color("\nNeed at least two microphones to compare.", RED))
                return 1
            mics = record_phase(selected, args.seconds, args.dir, normalise_on)
            if len(mics) < 2:
                print(color("\nFewer than two takes captured — nothing to compare.", RED))
                return 1
            save_takes(mics, args.dir)
    except RuntimeError as exc:
        print(color(f"\n{exc}", RED))
        return 1

    mode = args.mode
    n_pairs = len(mics) * (len(mics) - 1) // 2
    if mode == "round-robin" and n_pairs > 10:
        print(color(f"\n  Round-robin means {n_pairs} comparisons.", YELLOW))
        if ask("  Use a quicker knockout bracket instead? [Y/n] > ",
               {"y", "n", ""}, default="y") == "y":
            mode = "knockout"

    print(color("\nBlind phase", BOLD))
    print(color("  Labels are re-randomised every comparison — A and B do not mean the\n"
                "  same mic twice. Identities are revealed at the end.", DIM))
    if normalise_on:
        print(color("  Clips are loudness-matched, so judge tone and noise, not volume.",
                    DIM))

    try:
        runner = blind_knockout if mode == "knockout" else blind_round_robin
        log = runner(mics, args.output_device)
    except KeyboardInterrupt:
        print(color("\n\nAborted — takes are saved; re-run with --replay.", YELLOW))
        return 130

    show_results(mics, log, args.dir, normalise_on)
    return 0


def run() -> None:
    sys.exit(main())
