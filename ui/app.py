import logging
import signal
import threading

from control.recorder import IDLE, VIDEO

logger = logging.getLogger(__name__)

TARGETS = {
    "menu.rotate": ("RelativeDelta", True),
    "menu.press": ("DiscreteTrigger", True),
    "menu.display": ("TextSurface", True),
    "recording.trigger": ("TwoState", False),
}

DEFAULT_HOLD_MS = 1500
TICK_SECONDS = 0.25


class MenuApp:
    def __init__(self, controller, display, recorder = None):
        self.controller = controller
        self.display = display
        self.recorder = recorder
        self.lock = threading.Lock()
        self.closed = False
        if recorder is not None:
            recorder.add_listener(self.refresh)

    def start(self):
        with self.lock:
            self.render()

    def render(self):
        state = IDLE if self.recorder is None else self.recorder.state
        if state == IDLE:
            lines, selected = self.controller.view(self.display.capacity)
            self.display.show(lines, selected)
            return

        if state == VIDEO:
            seconds = int(self.recorder.elapsed() or 0)
            status = f"REC {seconds // 60:02d}:{seconds % 60:02d}"
        else:
            status = "PHOTO"
        lines, selected = self.controller.view(self.display.capacity - 1)
        marked = (0,) if selected is None else (0, selected + 1)
        self.display.show([status, *lines], marked)

    def rotate(self, steps):
        self._apply(self.controller.rotate, steps)

    def press(self):
        self._apply(self.controller.press)

    def refresh(self):
        with self.lock:
            if self.closed:
                return
            self._render_logged()

    def tick(self):
        if self.recorder is None or self.recorder.state == IDLE:
            return
        self.refresh()

    def close(self):
        with self.lock:
            self.closed = True

    def _apply(self, action, *args):
        with self.lock:
            if self.closed:
                return
            try:
                action(*args)
            except Exception:
                logger.exception("menu action failed")
            self._render_logged()

    def _render_logged(self):
        try:
            self.render()
        except Exception:
            logger.exception("menu render failed")


def guarded(step, name):
    try:
        step()
    except Exception:
        logger.exception("cleanup failed: %s", name)


def fan_out(*handlers):
    def call(stats):
        for handler in handlers:
            try:
                handler(stats)
            except Exception:
                logger.exception("stats handler failed")
    return call


def main(stop = None, path = "config/controls.yaml"):
    from control.camera_state import CameraState
    from control.recorder import Recorder
    from control.redis_client import RedisClient
    from control.restorer import Restorer
    from core.hal import registry as drivers
    from core.hal.bindings import load_controls
    from core.parameters import ParameterRegistry
    from ui.async_display import AsyncDisplay
    from ui.menu_controller import MenuController
    from ui.record_trigger import RecordTrigger

    logging.basicConfig(level = logging.INFO)

    install_handlers = stop is None
    if install_handlers:
        stop = threading.Event()

    controls = load_controls(path, TARGETS)
    bindings = controls.bindings
    parameters = ParameterRegistry("config/parameters.yaml")
    client = RedisClient()
    camera = CameraState(parameters, client)
    controller = MenuController(parameters, camera)
    recorder = Recorder(camera)
    restorer = Restorer(camera, parameters)
    client.on_stats = fan_out(recorder.handle_stats, restorer.handle_stats)

    stages = {
        "app": [],
        "trigger": [],
        "inputs": [],
        "display": [],
        "client": [("client.close", client.close)],
    }
    built = {}

    def device(target):
        name = bindings[target]["device"]
        if name not in built:
            built[name] = drivers.build(controls.devices[name])
            if target != "menu.display":
                stages["inputs"].append((f"{name}.close", built[name].close))
        return built[name]

    try:
        trigger = None
        if "recording.trigger" in bindings:
            options = bindings["recording.trigger"]["options"]
            trigger = RecordTrigger(
                recorder, hold_ms = options.get("hold_ms", DEFAULT_HOLD_MS)
            )
            stages["trigger"].append(("trigger.close", trigger.close))

        oled = device("menu.display")
        stages["display"].append(("display.close", oled.close))
        display = AsyncDisplay(oled)
        stages["display"].insert(0, ("display.clear", display.clear))
        stages["display"].insert(0, ("async_display.close", display.close))

        encoder = device("menu.rotate")
        button = device("menu.press")
        rec_button = device("recording.trigger") if trigger is not None else None

        app = MenuApp(controller, display, recorder)
        stages["app"].append(("app.close", app.close))

        encoder.on_delta(app.rotate)
        button.on_trigger(app.press)
        if trigger is not None:
            rec_button.on_state(trigger.on_state)
        app.start()

        previous = {}
        try:
            if install_handlers:
                for number in (signal.SIGINT, signal.SIGTERM):
                    previous[number] = signal.getsignal(number)
                    signal.signal(number, lambda signum, frame: stop.set())
            while not stop.wait(TICK_SECONDS):
                app.tick()
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)
    finally:
        for stage in ("app", "trigger", "inputs", "display", "client"):
            for name, close in stages[stage]:
                guarded(close, name)


if __name__ == "__main__":
    main()
