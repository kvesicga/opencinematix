import logging
import threading

from control.recorder import IDLE, VIDEO

logger = logging.getLogger(__name__)


class RecordTrigger:
    def __init__(self, recorder, hold_ms = 500, timer = threading.Timer):
        self._recorder = recorder
        if isinstance(hold_ms, bool) or not isinstance(hold_ms, int) or hold_ms <= 0:
            raise ValueError(f"hold_ms must be a positive int: {hold_ms!r}")
        self._hold_s = hold_ms / 1000
        self._timer_factory = timer
        self._lock = threading.Lock()
        self._closed = False
        self._pressed = False
        self._token = 0
        self._timer = None
        self._pending = False

    @property
    def held(self):
        with self._lock:
            return self._pressed

    def on_state(self, pressed):
        action = None
        with self._lock:
            if self._closed:
                return
            if pressed:
                if self._timer is not None:
                    self._timer.cancel()
                    self._timer = None
                self._pending = False
                self._pressed = True
                self._token += 1
                state = self._recorder.state
                if state == IDLE:
                    token = self._token
                    timer = self._timer_factory(
                        self._hold_s, lambda: self._on_timeout(token)
                    )
                    self._timer = timer
                    self._pending = True
                    timer.start()
                elif state == VIDEO:
                    action = self._recorder.stop_video
            else:
                if not self._pressed:
                    return
                self._pressed = False
                if self._pending:
                    self._pending = False
                    self._timer.cancel()
                    self._timer = None
                    action = self._recorder.take_photo
        self._run(action)

    def close(self):
        with self._lock:
            self._closed = True
            self._pressed = False
            self._pending = False
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def _on_timeout(self, token):
        with self._lock:
            if (
                self._closed
                or not self._pending
                or not self._pressed
                or token != self._token
            ):
                return
            self._pending = False
            self._timer = None
        self._run(self._recorder.start_video)

    @staticmethod
    def _run(action):
        if action is None:
            return
        try:
            action()
        except Exception:
            logger.exception("record trigger action failed")
