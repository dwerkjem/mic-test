"""Terminal output: colour, prompts, and the live cues during a take."""

from __future__ import annotations

import os
import shutil
import sys
import time

from .config import READ_SCRIPT

BOLD, DIM, RESET = "\033[1m", "\033[2m", "\033[0m"
CYAN, GREEN, YELLOW, RED = "\033[36m", "\033[32m", "\033[33m", "\033[31m"


def color(text: str, code: str) -> str:
    return text if os.environ.get("NO_COLOR") else f"{code}{text}{RESET}"


def hr(char: str = "─") -> None:
    print(color(char * min(shutil.get_terminal_size((80, 24)).columns, 72), DIM))


def _read(prompt: str) -> str:
    try:
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        print()
        sys.exit(color("Aborted.", YELLOW))


def ask(prompt: str, valid: set[str], default: str | None = None) -> str:
    while True:
        answer = _read(prompt).strip().lower()
        if not answer and default is not None:
            return default
        if answer in valid:
            return answer
        print(color(f"  Please enter one of: {', '.join(sorted(valid - {''}))}", YELLOW))


def countdown(seconds: int = 3) -> None:
    for i in range(seconds, 0, -1):
        print(f"\r  starting in {i}...", end="", flush=True)
        time.sleep(1)
    print("\r\033[K", end="", flush=True)


def hold(label: str, seconds: float, code: str, bar_width: int = 24) -> None:
    """One-line countdown that stays put, for the silent window and the tail."""
    end = time.monotonic() + seconds
    while True:
        left = end - time.monotonic()
        if left <= 0:
            break
        done = int(bar_width * (1 - left / seconds))
        bar = "█" * done + "░" * (bar_width - done)
        print(f"\r  {color(label, code)}  {color(bar, DIM)} {left:4.1f}s ",
              end="", flush=True)
        time.sleep(0.08)
    print("\r\033[K", end="", flush=True)


def _script_row(index: int, current: int) -> str:
    """One teleprompter line, styled by whether it's done, live, or still ahead."""
    section, text, probes = READ_SCRIPT[index]
    new_section = index == 0 or READ_SCRIPT[index - 1][0] != section
    head = f"  {color(section.upper(), BOLD)}\n" if new_section else ""
    if index < current:
        return f"{head}    {color('✓', GREEN)} {color(text, DIM)}"
    if index == current:
        return f"{head}    {color('▸', GREEN)} {color(text, BOLD)}  {color(probes, DIM)}"
    return f"{head}      {color(text, DIM)}"


def _script_height() -> int:
    sections = {s for s, _, _ in READ_SCRIPT}
    return len(READ_SCRIPT) + len(sections)


def teleprompter(seconds: float) -> None:
    """Fixed-pace variant (--timed): each line gets an equal share of the clock."""
    per = seconds / len(READ_SCRIPT)
    start = time.monotonic()
    drawn = False
    while True:
        elapsed = time.monotonic() - start
        if elapsed >= seconds:
            break
        current = min(int(elapsed / per), len(READ_SCRIPT) - 1)
        if drawn:  # rewind over the block we drew last tick and redraw in place
            print(f"\033[{_script_height() + 1}A", end="")
        for i in range(len(READ_SCRIPT)):
            print(f"{_script_row(i, current)}\033[K")
        print(f"  {color(f'{seconds - elapsed:4.1f}s left', DIM)}\033[K", flush=True)
        drawn = True
        time.sleep(0.1)
    if drawn:  # replace the timer line with a done marker
        print("\033[1A", end="")
        print(f"  {color('✓ take finished', GREEN)}\033[K")


def teleprompter_paced() -> list[tuple[float, float]]:
    """Self-paced: Enter advances to the next line.

    Returns one (start, end) monotonic pair per line — the spans where you were
    actually performing. Everything between them is dead air and gets spliced out,
    so you can take as long as you like between lines.
    """
    spans: list[tuple[float, float]] = []
    for i in range(len(READ_SCRIPT)):
        if i:  # rewind over the block and the prompt line the last Enter consumed
            print(f"\033[{_script_height() + 1}A", end="")
        for j in range(len(READ_SCRIPT)):
            print(f"{_script_row(j, i)}\033[K")
        start = time.monotonic()
        _read(f"  {color('Enter', BOLD)} when done "
              f"{color(f'({i + 1}/{len(READ_SCRIPT)})', DIM)} \033[K")
        spans.append((start, time.monotonic()))
    print(f"  {color('✓ take finished', GREEN)}\033[K")
    return spans
