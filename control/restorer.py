import logging
import time

logger = logging.getLogger(__name__)


class Restorer:
    def __init__(self, camera, registry, clock = time.monotonic, gap = 2.0):
        self.camera = camera
        self.registry = registry
        self.clock = clock
        self.gap = gap

        self._last_message = None

    def handle_stats(self, stats):
        now = self.clock()
        previous = self._last_message
        self._last_message = now

        if previous is None or now - previous > self.gap:
            self._restore()

    def _restore(self):
        names = [
            name for name, definition in self.registry.parameters.items()
            if definition.get("menu", True) and definition["type"] != "mode"
        ]
        parameters = self.registry.parameters
        names.sort(key = lambda name: parameters[name]["live"])

        restored = 0
        for name in names:
            try:
                value = self.camera.get(name)
            except Exception as error:
                logger.warning("cannot read %s: %s", name, error)
                continue

            if value is None:
                continue

            try:
                self.camera.set(name, value)
            except Exception as error:
                logger.warning("cannot restore %s: %s", name, error)
                continue

            restored += 1

        logger.info("restored %d parameters", restored)
