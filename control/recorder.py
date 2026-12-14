import logging
import threading
import time

logger = logging.getLogger(__name__)

IDLE = "idle"
PHOTO = "photo"
VIDEO = "video"

FRAMES_PER_PHOTO = 1.5


class Recorder:
    def __init__(self, camera, clock = time.monotonic, timer = threading.Timer, stats_timeout = 1.0):
        self.camera = camera
        self.clock = clock
        self.timer_factory = timer
        self.stats_timeout = stats_timeout

        self._lock = threading.Lock()
        self._listeners = []
        self._state = IDLE
        self._started_at = None
        self._waiting = False
        self._timer = None
        self._photo_id = 0

        try:
            if camera.get("is_recording"):
                self._state = VIDEO
                self._started_at = clock()
        except Exception:
            logger.exception("could not read is_recording")

    @property
    def state(self):
        return self._state

    def add_listener(self, callback):
        self._listeners.append(callback)

    def elapsed(self):
        with self._lock:
            if self._state != VIDEO:
                return None
            return self.clock() - self._started_at

    def start_video(self):
        with self._lock:
            if self._state != IDLE or not self._set(True):
                return
            self._state = VIDEO
            self._started_at = self.clock()

        self._notify()

    def stop_video(self):
        with self._lock:
            if self._state != VIDEO or not self._set(False):
                return
            self._state = IDLE
            self._started_at = None

        self._notify()

    def take_photo(self):
        with self._lock:
            if self._state != IDLE:
                return

            self._state = PHOTO
            self._photo_id += 1
            self._waiting = True
            photo_id = self._photo_id
            self._arm(self.stats_timeout, lambda: self._no_stats(photo_id))

        self._notify()

    def handle_stats(self, data):
        framerate = data.get("framerate")

        if isinstance(framerate, bool) or not isinstance(framerate, (int, float)) or not framerate > 0:
            return

        with self._lock:
            if self._state != PHOTO or not self._waiting:
                return

            self._waiting = False
            self._cancel_timer()

            if not self._set(True):
                self._state = IDLE
            else:
                photo_id = self._photo_id
                self._arm(FRAMES_PER_PHOTO / framerate, lambda: self._stop_photo(photo_id))
                return

        self._notify()

    def _no_stats(self, photo_id):
        with self._lock:
            if self._state != PHOTO or photo_id != self._photo_id or not self._waiting:
                return

            logger.warning("no stats within %s s, ending photo", self.stats_timeout)
            self._waiting = False
            self._timer = None
            self._state = IDLE

        self._notify()

    def _stop_photo(self, photo_id):
        with self._lock:
            if self._state != PHOTO or photo_id != self._photo_id or self._waiting:
                return

            self._timer = None
            if self._set(False):
                self._state = IDLE
            else:
                self._state = VIDEO
                self._started_at = self.clock()

        self._notify()

    def _arm(self, delay, callback):
        self._timer = self.timer_factory(delay, callback)
        self._timer.daemon = True
        self._timer.start()

    def _cancel_timer(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _set(self, value):
        try:
            self.camera.set("is_recording", value)
        except Exception:
            logger.exception("could not set is_recording to %s", value)
            return False
        return True

    def _notify(self):
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                logger.exception("recorder listener failed")
