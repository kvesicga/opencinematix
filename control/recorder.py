import logging
import threading
import time

logger = logging.getLogger(__name__)

IDLE = "idle"
PHOTO = "photo"
VIDEO = "video"


class Recorder:
    def __init__(self, camera, clock = time.monotonic, timer = threading.Timer, photo_timeout = 2.0):
        self.camera = camera
        self.clock = clock
        self.timer_factory = timer
        self.photo_timeout = photo_timeout

        self._lock = threading.Lock()
        self._listeners = []
        self._state = IDLE
        self._started_at = None
        self._last_frame = None
        self._baseline = None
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

            self._baseline = self._last_frame

            if not self._set(True):
                return

            self._state = PHOTO
            self._photo_id += 1
            photo_id = self._photo_id
            self._timer = self.timer_factory(self.photo_timeout, lambda: self._photo_timeout(photo_id))
            self._timer.daemon = True
            self._timer.start()

        self._notify()

    def handle_stats(self, data):
        frame = data.get("frameCount")

        if isinstance(frame, bool) or not isinstance(frame, int):
            return

        with self._lock:
            self._last_frame = frame

            if self._state != PHOTO:
                return

            if frame < 1 or frame == self._baseline:
                return

            if not self._set(False):
                return

            self._end_photo()

        self._notify()

    def _photo_timeout(self, photo_id):
        with self._lock:
            if self._state != PHOTO or photo_id != self._photo_id:
                return

            logger.warning("no new frame within %s s, ending photo", self.photo_timeout)
            if self._set(False):
                self._end_photo()
            else:
                self._cancel_timer()
                self._state = VIDEO
                self._started_at = self.clock()

        self._notify()

    def _cancel_timer(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _end_photo(self):
        self._cancel_timer()
        self._state = IDLE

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
