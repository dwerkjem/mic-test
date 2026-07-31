"""Enumerating capture devices through pactl."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Mic:
    name: str
    description: str
    spec: str
    volume_percent: float | None = None
    clip_path: Path | None = None
    metrics: dict = field(default_factory=dict)
    score: float = 0.0

    @property
    def short(self) -> str:
        return self.description or self.name


def _is_monitor(src: dict) -> bool:
    """Monitors are loopbacks of an output, not real microphones."""
    if src.get("monitor_of_sink") not in (None, "", "n/a"):
        return True
    if src.get("properties", {}).get("device.class") == "monitor":
        return True
    return src.get("name", "").endswith(".monitor")


def _volume_percent(src: dict) -> float | None:
    for channel in (src.get("volume") or {}).values():
        try:
            return float(str(channel.get("value_percent", "")).rstrip("%"))
        except (ValueError, AttributeError):
            return None
    return None


def discover_mics() -> list[Mic]:
    """List real capture devices, skipping sink monitors (output loopbacks)."""
    try:
        out = subprocess.run(
            ["pactl", "-f", "json", "list", "sources"],
            capture_output=True, text=True, check=True, timeout=15,
        ).stdout
        sources = json.loads(out)
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"could not query audio sources via pactl: {exc}") from exc

    return [
        Mic(
            name=src["name"],
            description=src.get("description") or src["name"],
            spec=src.get("sample_specification", ""),
            volume_percent=_volume_percent(src),
        )
        for src in sources
        if not _is_monitor(src)
    ]


def source_exists(name: str) -> bool:
    try:
        out = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True,
                             text=True, check=True, timeout=10).stdout
    except (subprocess.SubprocessError, OSError):
        return True  # can't tell — let the capture attempt speak for itself
    return any(line.split("\t")[1:2] == [name] for line in out.splitlines())


def set_default_source(name: str) -> None:
    subprocess.run(["pactl", "set-default-source", name],
                   check=True, capture_output=True, timeout=10)
