import bisect
import logging
import threading
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

CLOSE_TIMEOUT = 2
NO_PHOTOS_TEXT = "NO PHOTOS"
NO_PHOTOS_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


class PhotoLibrary:
    def __init__(self, folder):
        self.folder = Path(folder)

    def photos(self):
        try:
            return sorted(p for p in self.folder.iterdir() if p.suffix == ".jpg" and p.is_file())
        except OSError:
            return []


def load_image(path, size):
    with Image.open(path) as image:
        image.draft("RGB", size)
        return image.convert("RGB")


def no_photos_font(draw, size):
    font_size = max(8, size[1] // 10)
    while True:
        try:
            font = ImageFont.truetype(NO_PHOTOS_FONT, font_size)
        except OSError:
            return ImageFont.load_default()
        left, _, right, _ = draw.textbbox((0, 0), NO_PHOTOS_TEXT, font = font)
        if right - left <= size[0] * 0.9 or font_size <= 6:
            return font
        font_size -= 1


def no_photos_image(size):
    image = Image.new("RGB", size, (0, 0, 0))
    draw = ImageDraw.Draw(image)
    font = no_photos_font(draw, size)
    left, top, right, bottom = draw.textbbox((0, 0), NO_PHOTOS_TEXT, font = font)
    x = (size[0] - (right - left)) // 2 - left
    y = (size[1] - (bottom - top)) // 2 - top
    draw.text((x, y), NO_PHOTOS_TEXT, fill = (255, 255, 255), font = font)
    return image


class Viewer:
    def __init__(self, library, surface, preview, load = None):
        self.library = PhotoLibrary(library) if isinstance(library, (str, Path)) else library
        self.surface = surface
        self._preview = preview
        self._load = load or load_image
        self._cond = threading.Condition()
        self._draw_lock = threading.Lock()
        self._pending = None
        self._pending_entry = False
        self._after = None
        self._busy = False
        self._generation = 0
        self._active = False
        self._closed = False
        self._current = None
        self._hidden = False
        self._worker = threading.Thread(target = self._run, daemon = True)
        self._worker.start()

    @property
    def active(self):
        with self._cond:
            return self._active

    @property
    def current(self):
        with self._cond:
            return self._current

    def toggle(self):
        if self.active:
            self.leave()
        else:
            self.enter()

    def enter(self):
        with self._cond:
            if self._closed or self._active:
                return
            photos = self.library.photos()
            self._active = True
            self._generation += 1
            self._current = photos[-1] if photos else None
            self._request(entry = True)

    def leave(self):
        with self._cond:
            if not self._active:
                return
            self._deactivate()
        self._restore()

    def rotate(self, steps):
        with self._cond:
            if self._closed or not self._active or steps == 0:
                return
            photos = self.library.photos()
            if not photos:
                if self._current is not None:
                    self._current = None
                    self._request()
                return
            if self._current:
                index = bisect.bisect_left(photos, self._current)
                target = photos[max(0, min(len(photos) - 1, index + steps))]
            else:
                target = photos[-1] if steps > 0 else photos[0]
            if target != self._current:
                self._current = target
                self._request()

    def wait_idle(self, timeout):
        with self._cond:
            return self._cond.wait_for(lambda: self._pending is None and not self._busy, timeout)

    def close(self):
        with self._cond:
            was_active = self._active
            if was_active:
                self._deactivate()
            already_closed = self._closed
            self._closed = True
            self._cond.notify_all()
        if was_active:
            self._restore()
        if not already_closed and self._worker is not threading.current_thread():
            self._worker.join(CLOSE_TIMEOUT)

    def _request(self, entry = False):
        request = (self._generation, self._current)
        if self._pending is not None and self._pending_entry:
            self._after = request
        else:
            self._pending = request
            self._pending_entry = entry
        self._cond.notify_all()

    def _deactivate(self):
        self._active = False
        self._current = None
        self._pending = None
        self._pending_entry = False
        self._after = None
        self._generation += 1

    def _restore(self):
        with self._draw_lock:
            self._hidden = False
            try:
                self._preview(True)
            except Exception:
                logger.exception("showing preview failed")
            try:
                self.surface.clear()
            except Exception:
                logger.exception("clearing surface failed")

    def _render(self, path):
        size = self.surface.size
        if path is None:
            return no_photos_image(size)
        try:
            return self._load(path, size)
        except Exception:
            logger.exception("loading %s failed", path)
            return Image.new("RGB", size, (0, 0, 0))

    def _run(self):
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._pending is not None or self._closed)
                if self._closed:
                    return
                generation, path = self._pending
                self._pending, self._after = self._after, None
                self._pending_entry = False
                self._busy = True
            try:
                image = self._render(path)
                self._draw(generation, image)
            finally:
                with self._cond:
                    self._busy = False
                    self._cond.notify_all()

    def _draw(self, generation, image):
        with self._draw_lock:
            with self._cond:
                if generation != self._generation:
                    return
            try:
                self.surface.show(image)
                if not self._hidden:
                    self._preview(False)
                    self._hidden = True
            except Exception:
                logger.exception("viewer update failed")
