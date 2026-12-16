import logging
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
        if self._state == VIDEO:
            queue.pause()
        recorder.add_listener(self._changed)

    def _changed(self):
        state = self.recorder.state
        previous = self._state
        if state == previous:
            return
        self._state = state
        if state == PHOTO:
            if previous == IDLE:
                self._start = self.clock()
        elif state == VIDEO:
            self._start = None
            self.queue.pause()
        elif previous == PHOTO:
            self._submit()
        elif previous == VIDEO:
            self.queue.resume()

    def _submit(self):
        start, self._start = self._start, None
        if start is None:
            return
        end = self.clock()
        try:
            look = self.camera.get("look")
        except Exception:
            logger.warning("could not read look, photo not developed", exc_info = True)
            return
        if look is None or look == OFF or look not in self.registry.looks:
            return
        self.queue.submit(Job(start, end, self.registry.looks[look]["style"]))
