import logging
import threading

logger = logging.getLogger(__name__)

CLOSE_TIMEOUT = 2


class AsyncDisplay:
    def __init__(self, surface):
        self.surface = surface
        self._cond = threading.Condition()
        self._draw_lock = threading.Lock()
        self._pending = None
        self._shown = None
        self._generation = 0
        self._closed = False
        self._worker = threading.Thread(target = self._run, daemon = True)
        self._worker.start()

    @property
    def capacity(self):
        return self.surface.capacity

    def show(self, lines, selected = None):
        with self._cond:
            if self._closed:
                return
            self._pending = (list(lines), selected)
            self._cond.notify()

    def clear(self):
        with self._cond:
            self._pending = None
            self._generation += 1
        with self._draw_lock:
            self.surface.clear()
            with self._cond:
                self._shown = None

    def close(self):
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        if self._worker is not threading.current_thread():
            self._worker.join(CLOSE_TIMEOUT)

    def _run(self):
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._pending is not None or self._closed)
                if self._closed:
                    return
                frame = self._pending
                generation = self._generation
                self._pending = None
            with self._draw_lock:
                with self._cond:
                    if generation != self._generation or frame == self._shown:
                        continue
                try:
                    self.surface.show(*frame)
                except Exception:
                    logger.exception("display update failed")
                    with self._cond:
                        self._shown = None
                    continue
                with self._cond:
                    self._shown = frame
