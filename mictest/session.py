"""The phases of a run: pick mics, record one shared take, compare blind, report."""

from __future__ import annotations

import itertools
import json
import random
import subprocess
import time
from pathlib import Path

from .advice import device_hint, level_warnings, recommend
from .capture import play, record_all, warm_up, write_wav
from .config import CLIP_LEAD_IN, QUIET_SECONDS, RATE
from .devices import Mic, set_default_source
from .dsp import analyse, normalise
from .ui import (
    BOLD,
    CYAN,
    DIM,
    GREEN,
    RED,
    YELLOW,
    _read,
    ask,
    color,
    countdown,
    hold,
    hr,
    teleprompter,
)


def choose_mics(mics: list[Mic]) -> list[Mic]:
    print(color("\nDetected microphones:", BOLD))
    for i, mic in enumerate(mics, 1):
        print(f"  {color(str(i), CYAN)}. {mic.short}")
        print(f"     {color(mic.spec, DIM)}")
    print(color("\nWhich do you want to test? (Enter = all, or e.g. '1 3 4')", DIM))

    raw = _read("> ").strip()
    if not raw:
        return mics

    picked: list[Mic] = []
    for token in raw.replace(",", " ").split():
        if token.isdigit() and 1 <= int(token) <= len(mics):
            mic = mics[int(token) - 1]
            if mic not in picked:
                picked.append(mic)
        else:
            print(color(f"  ignoring '{token}'", YELLOW))
    return picked


def make_cue(paced: bool):
    """Build the callback that drives the on-screen prompts during a take.

    Self-paced returns the spans where each line was actually performed; the
    fixed-pace variant returns nothing, so the whole take is kept as recorded.
    """
    def cue(phase: str, seconds: float):
        if phase == "settle":
            hold("opening all inputs, hold still", seconds, CYAN)
        elif phase == "quiet":
            hold("SILENCE — measuring the noise floor", seconds, YELLOW)
            go = "▶ GO" if paced else "▶ SPEAK NOW"
            print(f"  {color(go, GREEN + BOLD)} — perform the highlighted line"
                  f"{', then press Enter' if paced else ''}:")
        elif phase == "speak":
            return teleprompter_paced() if paced else teleprompter(seconds)
        else:
            hold("finishing up", seconds, DIM)
        return None

    return cue


def show_levels(mics: list[Mic]) -> None:
    """Numbered level readout — the numbers are what `drop_mics` selects on."""
    print(color("\n  Take captured. Levels:", BOLD))
    for i, mic in enumerate(mics, 1):
        m = mic.metrics
        name = mic.short if len(mic.short) <= 30 else mic.short[:27] + "..."
        levels = f"peak {m['peak_dbfs']:6.1f} dBFS   SNR {m['snr_db']:5.1f} dB"
        print(f"    {color(str(i), CYAN)}. {name:<32}{color(levels, DIM)}")
        for level, note in level_warnings(m):
            print(f"       {color('⚠', level)} {note}")


def drop_mics(mics: list[Mic]) -> list[Mic]:
    """Drop duds before they reach the blind test — a silent or unplugged mic
    only costs you comparisons. Refuses to leave fewer than two."""
    print(color("  Which to drop? (number, or '1 3' for several; Enter to cancel)", DIM))
    raw = _read("  > ").strip()
    if not raw:
        return mics

    doomed: set[int] = set()
    for token in raw.replace(",", " ").split():
        if token.isdigit() and 1 <= int(token) <= len(mics):
            doomed.add(int(token) - 1)
        else:
            print(color(f"  ignoring '{token}'", YELLOW))
    if not doomed:
        return mics

    kept = [m for i, m in enumerate(mics) if i not in doomed]
    if len(kept) < 2:
        print(color("  That would leave fewer than two mics — keeping them all.", YELLOW))
        return mics
    for i in sorted(doomed):
        print(f"  {color('−', YELLOW)} dropped {mics[i].short}")
    return kept


def record_phase(mics: list[Mic], speak_seconds: float, out_dir: Path,
                 normalise_on: bool) -> list[Mic]:
    """Record every mic at once and keep one loudness-matched clip per device."""
    quiet_len = int(QUIET_SECONDS * RATE)

    print(color("\nRecording phase", BOLD))
    print(color(f"  All {len(mics)} mics record the same take at once, so every one of\n"
                "  them hears an identical performance. Put each mic where you'd\n"
                "  normally use it.", DIM))
    print(color("\n  The take runs in two parts:", DIM))
    print(f"    {color('1.', CYAN)} {color(f'{QUIET_SECONDS:.0f}s of silence', YELLOW)}"
          f" {color('— do not speak; this measures the noise floor', DIM)}")
    print(f"    {color('2.', CYAN)} {color(f'{speak_seconds:.0f}s of reading', GREEN)}"
          f" {color('— a script scrolls on screen, one line at a time', DIM)}")
    print(color("\n  You get an on-screen cue the moment the silent part ends. There's\n"
                "  no beep on purpose — the mics would record it.", DIM))

    while True:
        hr()
        print(color("Ready? Press Enter to start the take.", BOLD))
        _read("> ")

        print(color("  waking devices...", DIM), end="", flush=True)
        for mic in mics:
            try:
                warm_up(mic)
            except RuntimeError:
                pass  # record_all reports per-device failures properly
        print("\r\033[K", end="", flush=True)
        countdown()

        result = record_all(mics, speak_seconds, make_cue(paced=False))
        takes, errors = result.audio, result.errors

        for mic in mics:
            if mic.name in errors:
                print(f"  {color('✗', RED)} {mic.short}: {errors[mic.name]}")

        good = [m for m in mics if m.name in takes]
        if not good:
            print(color("\n  Every capture failed.", RED))
            if ask("  [r] try again   [q] quit > ", {"r", "q"}) == "q":
                return []
            continue

        for mic in good:
            mic.metrics = analyse(takes[mic.name], quiet_len)

        redo = False
        while True:
            show_levels(good)
            # No playback here on purpose: hearing a clip next to its device name
            # before the blind test is exactly the bias the test exists to remove.
            print(color("\n  Levels off? Adjust and redo — it's one take for all of them.",
                        DIM))
            choice = ask("  [Enter] continue to the blind test   [d] drop a mic   "
                         "[r] redo the take > ", {"", "d", "r"}, default="")
            if choice == "r":
                redo = True
                break
            if choice == "d":
                good = drop_mics(good)
                continue
            break
        if redo:
            continue

        keep_from = max(quiet_len - int(CLIP_LEAD_IN * RATE), 0)
        for i, mic in enumerate(good, 1):
            mic.clip_path = out_dir / f"take-{i:02d}.wav"
            write_wav(mic.clip_path, normalise(takes[mic.name][keep_from:], normalise_on))
        return good


# --------------------------------------------------------------------------- #
# Blind comparison
# --------------------------------------------------------------------------- #


def run_pair(left: Mic, right: Mic, label: str, output_device: str | None) -> Mic | None:
    """Play two clips as A/B in random order. Returns the winner, or None for a tie."""
    a, b = (left, right) if random.random() < 0.5 else (right, left)
    clips = {"a": a, "b": b}

    hr()
    print(color(label, BOLD))
    replay_both = True
    while True:
        if replay_both:
            for tag in ("a", "b"):
                print(f"  {color('▶', CYAN)} playing {color(tag.upper(), BOLD)}...")
                play(clips[tag].clip_path, output_device)
                time.sleep(0.25)
            replay_both = False

        choice = ask(
            f"  {color('[a]', GREEN)} A is better   {color('[b]', GREEN)} B is better   "
            f"[1] replay A   [2] replay B   [3] both   [t] too close > ",
            {"a", "b", "1", "2", "3", "t"},
        )
        if choice == "1":
            print(f"  {color('▶', CYAN)} A...")
            play(clips["a"].clip_path, output_device)
        elif choice == "2":
            print(f"  {color('▶', CYAN)} B...")
            play(clips["b"].clip_path, output_device)
        elif choice == "3":
            replay_both = True
        elif choice == "t":
            return None
        else:
            return clips[choice]


def blind_round_robin(mics: list[Mic], output_device: str | None) -> list[dict]:
    pairs = list(itertools.combinations(mics, 2))
    random.shuffle(pairs)
    log = []
    for i, (x, y) in enumerate(pairs, 1):
        winner = run_pair(x, y, f"Comparison {i} of {len(pairs)}", output_device)
        if winner is None:
            x.score += 0.5
            y.score += 0.5
        else:
            winner.score += 1.0
        log.append({"pair": [x.short, y.short],
                    "winner": winner.short if winner else "tie"})
    return log


def blind_knockout(mics: list[Mic], output_device: str | None) -> list[dict]:
    contenders = mics[:]
    random.shuffle(contenders)
    log: list[dict] = []
    rnd = 1
    while len(contenders) > 1:
        advancing: list[Mic] = []
        matches = len(contenders) // 2
        for m in range(matches):
            x, y = contenders[2 * m], contenders[2 * m + 1]
            winner = run_pair(x, y, f"Round {rnd}, match {m + 1} of {matches}",
                              output_device)
            if winner is None:  # a bracket has to resolve; coin-flip and say so
                winner = random.choice([x, y])
                print(color("  tie — advancing one at random", DIM))
            winner.score += 1.0
            advancing.append(winner)
            log.append({"round": rnd, "pair": [x.short, y.short], "winner": winner.short})
        if len(contenders) % 2:  # odd one out gets a bye
            advancing.append(contenders[-1])
        contenders = advancing
        rnd += 1
    return log


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #


def show_results(mics: list[Mic], log: list[dict], out_dir: Path,
                 normalise_on: bool) -> None:
    ranked = sorted(mics, key=lambda m: (-m.score, -m.metrics.get("snr_db", 0.0)))

    print()
    hr("━")
    print(color("  RESULTS", BOLD))
    hr("━")
    for pos, mic in enumerate(ranked, 1):
        marker = color("★", YELLOW) if pos == 1 else " "
        label = color(mic.short, BOLD) if pos == 1 else mic.short
        print(f" {marker} {pos}. {label}  {color(f'({mic.score:g} pts)', DIM)}")

    print(color("\n  Measurements — informational; your ears already decided", DIM))
    header = f"  {'mic':<32}{'SNR':>9}{'noise':>10}{'peak':>9}{'clip':>8}{'tone':>10}"
    print(color(header, DIM))
    for mic in ranked:
        m = mic.metrics
        name = mic.short if len(mic.short) <= 31 else mic.short[:28] + "..."
        print(f"  {name:<32}{m.get('snr_db', 0):>7.1f}dB{m.get('noise_dbfs', 0):>9.1f}dB"
              f"{m.get('peak_dbfs', 0):>8.1f}dB{m.get('clipped_pct', 0):>7.2f}%"
              f"{m.get('centroid_hz', 0):>9.0f}Hz")

    print()
    hr("━")
    print(color("  RECOMMENDED SETTINGS", BOLD))
    hr("━")
    for pos, mic in enumerate(ranked, 1):
        label, _ = device_hint(mic)
        marker = color("★", YELLOW) if pos == 1 else " "
        suffix = color(f"  ({label})", DIM) if label else ""
        print(f"\n {marker} {color(mic.short, BOLD)}{suffix}")
        for tip in recommend(mic):
            if tip.startswith("  pactl"):  # a command to paste, not prose
                print(f"       {color(tip.strip(), CYAN)}")
            else:
                print(f"   • {tip}")
    print(color("\n  Full positioning and level guide:  ./mic_test.py --guide", DIM))

    winner = ranked[0]
    (out_dir / "results.json").write_text(json.dumps({
        "winner": {"name": winner.name, "description": winner.description},
        "ranking": [
            {"name": m.name, "description": m.short, "score": m.score,
             "recommendations": recommend(m), **m.metrics}
            for m in ranked
        ],
        "comparisons": log,
        "loudness_matched": normalise_on,
    }, indent=2))
    print(color(f"\n  Clips and results.json saved in {out_dir}", DIM))

    print(f"\n  Winner: {color(winner.short, GREEN + BOLD)}")
    if ask("  Make it the system default input? [y/N] > ",
           {"y", "n", ""}, default="n") == "y":
        try:
            set_default_source(winner.name)
            print(color("  ✓ default input updated", GREEN))
        except (subprocess.SubprocessError, OSError) as exc:
            print(color(f"  could not set default: {exc}", RED))


def save_takes(mics: list[Mic], out_dir: Path) -> None:
    (out_dir / "takes.json").write_text(json.dumps([
        {
            "name": m.name,
            "description": m.description,
            "spec": m.spec,
            "volume_percent": m.volume_percent,
            "clip": m.clip_path.name,
            "metrics": m.metrics,
        }
        for m in mics
    ], indent=2))


def load_previous(out_dir: Path) -> list[Mic]:
    meta_path = out_dir / "takes.json"
    if not meta_path.exists():
        raise RuntimeError(f"no previous run in {out_dir} (no takes.json)")
    mics = []
    for entry in json.loads(meta_path.read_text()):
        clip = out_dir / entry["clip"]
        if not clip.exists():
            print(color(f"  missing {clip.name}, skipping", YELLOW))
            continue
        mic = Mic(name=entry["name"], description=entry["description"],
                  spec=entry.get("spec", ""),
                  volume_percent=entry.get("volume_percent"))
        mic.clip_path = clip
        mic.metrics = entry.get("metrics", {})
        mics.append(mic)
    if len(mics) < 2:
        raise RuntimeError("need at least two saved takes to run a blind test")
    return mics
