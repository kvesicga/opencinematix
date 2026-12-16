import logging
import threading
import time

from control.recorder import IDLE, PHOTO, VIDEO
from post.queue import Job

logger = logging.getLogger(__name__)

FAILED = object()


class Coordinator:
    def __init__(self, recorder, queue, camera, registry, clock = time.time):
        self.recorder = recorder
        self.queue = queue
        self.camera = camera
        self.registry = registry
        self.clock = clock
        self._state = recorder.state
        self._start = None
        self._preset = FAILED
        self._noise = "off"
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
                self._preset = self._read_preset()
                self._noise = self._read_noise()
        elif state == VIDEO:
            self._start = None
            self._preset = FAILED
            self._noise = "off"
            self.queue.pause()
        elif previous == PHOTO:
            self._submit()
        elif previous == VIDEO:
            self.queue.resume()

    def _read_preset(self):
        try:
            return self.camera.get("preset")
        except Exception:
            logger.warning("could not read preset, photo not developed", exc_info = True)
            return FAILED

    def _read_noise(self):
        try:
            noise = self.camera.get("noise")
        except Exception:
            logger.warning("could not read noise, using off", exc_info = True)
            return "off"
        if isinstance(noise, str) and noise in self.registry.parameters["noise"]["values"]:
            return noise
        return "off"

    def _submit(self):
        start, self._start = self._start, None
        preset, self._preset = self._preset, FAILED
        noise, self._noise = self._noise, "off"
        if start is None or not self.recorder.photo_recorded or preset is FAILED:
            return
        if preset not in self.registry.presets:
            preset = self.registry.parameters["preset"]["default"]
        self.queue.submit(Job(start, self.clock(), self.registry.presets[preset]["style"], noise))
