import logging
import threading
import time

from control.recorder import IDLE, PHOTO, VIDEO
from post.queue import Job

logger = logging.getLogger(__name__)

OFF = "off"


class Coordinator:
    def __init__(self, recorder, queue, camera, registry, clock = time.time):
        self.recorder = recorder
        self.queue = queue
        self.camera = camera
        self.registry = registry
        self.clock = clock
        self._state = recorder.state
        self._start = None
        self._look = None
        self._lock = threading.Lock()
        if self._state == VIDEO:
            queue.pause()
        recorder.add_listener(self._changed)

    def _changed(self):
        with self._lock:
            self._handle()

    def _handle(self):
        state = self.recorder.state
        previous = self._state
        if state == previous:
            return
        self._state = state
        if state == PHOTO:
            if previous == IDLE:
                self._start = self.clock()
                self._look = self._read_look()
        elif state == VIDEO:
            self._start = None
            self._look = None
            self.queue.pause()
        elif previous == PHOTO:
            self._submit()
        elif previous == VIDEO:
            self.queue.resume()

    def _read_look(self):
        try:
            return self.camera.get("look")
        except Exception:
            logger.warning("could not read look, photo not developed", exc_info = True)
            return None

    def _submit(self):
        start, self._start = self._start, None
        look, self._look = self._look, None
        if start is None or not self.recorder.photo_recorded:
            return
        if look is None or look == OFF or look not in self.registry.looks:
            return
        self.queue.submit(Job(start, self.clock(), self.registry.looks[look]["style"]))
