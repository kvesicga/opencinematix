import logging
import math
import re
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

FOLDER_PATTERN = re.compile(r"CINEPI_(\d\d-\d\d-\d\d_\d{6})_F(\d+)_C(\d+)_(\w+)")
STAMP_FORMAT = "%y-%m-%d_%H%M%S"


def parse_folder(name):
    match = FOLDER_PATTERN.fullmatch(name)
    if match is None:
        return None
    try:
        seconds = time.mktime(time.strptime(match.group(1), STAMP_FORMAT))
    except (ValueError, OverflowError):
        return None
    return seconds, int(match.group(3))


class ClipFinder:
    def __init__(self, media, timeout = 30.0, poll = 0.2, clock = time.monotonic, sleep = time.sleep):
        self.media = Path(media)
        self.timeout = timeout
        self.poll = poll
        self.clock = clock
        self.sleep = sleep
        self._lock = threading.Lock()
        self._claimed = set()

    def find(self, start, end):
        deadline = self.clock() + self.timeout
        low = math.floor(start) - 1
        high = math.ceil(end) + 1
        folder = None
        previous = None
        while True:
            if folder is None:
                folder = self._claim(low, high)
            if folder is not None:
                size = self._dng_size(folder)
                if size is not None:
                    dng, current = size
                    if current > 0 and current == previous:
                        return dng
                    previous = current
                else:
                    previous = None
            if self.clock() >= deadline:
                break
            self.sleep(self.poll)
        logger.warning("No ready DNG found between %s and %s", start, end)
        return None

    def _claim(self, low, high):
        with self._lock:
            self._claimed = {
                entry for entry in self._claimed
                if entry.exists() and not self._stale(entry, low)
            }
            best = None
            try:
                entries = list(self.media.iterdir())
            except OSError:
                return None
            for entry in entries:
                if entry in self._claimed or not entry.is_dir():
                    continue
                parsed = parse_folder(entry.name)
                if parsed is None or not low <= parsed[0] <= high:
                    continue
                if best is None or parsed < best[0]:
                    best = (parsed, entry)
            if best is None:
                return None
            self._claimed.add(best[1])
            return best[1]

    @staticmethod
    def _stale(entry, low):
        parsed = parse_folder(entry.name)
        return parsed is not None and parsed[0] < low - 3600

    def _dng_size(self, folder):
        try:
            dngs = sorted(folder.glob("*.dng"))
            if not dngs:
                return None
            return dngs[0], dngs[0].stat().st_size
        except OSError:
            return None
