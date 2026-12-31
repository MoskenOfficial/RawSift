"""Group folder images into burst stacks by capture time."""

from __future__ import annotations

from pathlib import Path
import re

BURST_WINDOW_SECONDS = 0.5


def _natural_key(text: str):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", text)]


def group_bursts(entries: list[tuple[Path, float]]) -> list[list[Path]]:
    """Cluster images whose capture times chain within 0.5 s.

    Entries are ordered by capture time (natural filename as tie-break).
    Each consecutive gap of at most 0.5 s joins the same stack, so a rapid
    burst of several shots becomes one stack even if its total span exceeds
    half a second.
    """
    ordered = sorted(
        entries,
        key=lambda item: (item[1], _natural_key(item[0].name.casefold())),
    )
    stacks: list[list[Path]] = []
    previous_time: float | None = None
    for path, capture in ordered:
        if (
            stacks
            and previous_time is not None
            and abs(capture - previous_time) <= BURST_WINDOW_SECONDS + 1e-6
        ):
            stacks[-1].append(path)
        else:
            stacks.append([path])
        previous_time = capture
    return stacks
