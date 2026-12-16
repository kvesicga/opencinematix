import logging
import threading
import time

logger = logging.getLogger(__name__)

IDLE = "idle"
PHOTO = "photo"
VIDEO = "video"

PHOTO_START_PERIODS = 0.5
PHOTO_STOP_PERIODS = 1.5

WAITING_STATS = "waiting_stats"
WAITING_START = "waiting_start"
RECORDING = "recording"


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
        self._phase = None
        self._t0 = None
        self._period = None
        self._timer = None
        self._photo_id = 0
        self._photo_recorded = False

        try:
            if camera.get("is_recording"):
                self._state = VIDEO
                self._started_at = clock()
        except Exception:
            logger.exception("could not read is_recording")

    @property
    def state(self):
        return self._state

    @property
    def photo_recorded(self):
        return self._photo_recorded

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
            self._photo_recorded = False
            self._photo_id += 1
            self._phase = WAITING_STATS
            photo_id = self._photo_id
            self._arm(self.stats_timeout, lambda: self._no_stats(photo_id))

        self._notify()

    def handle_stats(self, data):
        framerate = data.get("framerate")

        if isinstance(framerate, bool) or not isinstance(framerate, (int, float)) or not framerate > 0:
            return

        with self._lock:
            if self._state != PHOTO or self._phase != WAITING_STATS:
                return

            self._cancel_timer()
            self._t0 = self.clock()
            self._period = 1 / framerate
            self._phase = WAITING_START
            photo_id = self._photo_id
            self._arm(PHOTO_START_PERIODS * self._period, lambda: self._start_photo(photo_id))

    def _no_stats(self, photo_id):
        with self._lock:
            if not self._is_current(photo_id, WAITING_STATS):
                return

            logger.warning("no stats within %s s, ending photo", self.stats_timeout)
            self._timer = None
            self._phase = None
            self._state = IDLE

        self._notify()

    def _start_photo(self, photo_id):
        with self._lock:
            if not self._is_current(photo_id, WAITING_START):
                return

            self._timer = None
            if not self._set(True):
                self._phase = None
                self._state = IDLE
            else:
                self._photo_recorded = True
                self._phase = RECORDING
                delay = max(0, self._t0 + PHOTO_STOP_PERIODS * self._period - self.clock())
                self._arm(delay, lambda: self._stop_photo(photo_id))
                return

        self._notify()

    def _stop_photo(self, photo_id):
        with self._lock:
            if not self._is_current(photo_id, RECORDING):
                return

            self._timer = None
            self._phase = None
            if self._set(False):
                self._state = IDLE
            else:
                self._state = VIDEO
                self._started_at = self.clock()

        self._notify()

    def _is_current(self, photo_id, phase):
        return self._state == PHOTO and photo_id == self._photo_id and self._phase == phase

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
