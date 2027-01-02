"""Settings fixed before round 1. Nothing here changes between rounds."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA, CACHE, RUNS = ROOT / "data", ROOT / "cache", ROOT / "runs"

SIZE, WORDS = 9, 8
TARGET = (5, 6)
TOPICS = ("sports", "entertainment", "current_affairs")
# persona -> (topic read in full, consecutive misses before giving up)
PERSONAS = {
    "sports_fan": ("sports", 3),
    "entertainment_fan": ("entertainment", 4),
    "current_affairs_fan": ("current_affairs", 6),
}

CREATOR_MODEL = "claude-sonnet-5-6"
PLAYER_MODEL = "claude-haiku-5-5"

LEARN_DATES = ["2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29", "2026-12-30"]
FINAL_DATES = ["2026-12-31", "2027-01-01", "2026-12-25"]  # submitted on 2 January; none used for learning


def env(name):
    if os.environ.get(name):
        return os.environ[name]
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name:
                return value.strip().strip("\"'")
    return ""
