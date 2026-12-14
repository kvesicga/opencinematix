import contextlib
import logging
import signal
import threading

import yaml

logger = logging.getLogger(__name__)

SECTIONS = ("encoder", "press", "display")


def load_controls(path = "config/controls.yaml"):
    with open(path) as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict) or not isinstance(data.get("menu"), dict):
        raise ValueError(f"{path}: missing 'menu' section")

    menu = data["menu"]
    for section in SECTIONS:
        if section not in menu:
            raise ValueError(f"{path}: menu is missing '{section}'")

    controls = dict(menu)
    controls["encoder"] = dict(menu["encoder"])
    controls["encoder"]["rest"] = tuple(controls["encoder"]["rest"])
    return controls


class MenuApp:
    def __init__(self, controller, display):
        self.controller = controller
        self.display = display
        self.lock = threading.Lock()
        self.closed = False

    def start(self):
        with self.lock:
            self.render()

    def render(self):
        lines, selected = self.controller.view(self.display.capacity)
        self.display.show(lines, selected)

    def rotate(self, steps):
        self._apply(self.controller.rotate, steps)

    def press(self):
        self._apply(self.controller.press)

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
            try:
                self.render()
            except Exception:
                logger.exception("menu render failed")


def guarded(step, name):
    try:
        step()
    except Exception:
        logger.exception("cleanup failed: %s", name)


def main(stop = None):
    from control.camera_state import CameraState
    from control.redis_client import RedisClient
    from core.hal.drivers.oled_display import OledDisplay
    from core.hal.drivers.push_button import PushButton
    from core.hal.drivers.rotary_encoder import RotaryEncoder
    from core.parameters import ParameterRegistry
    from ui.async_display import AsyncDisplay
    from ui.menu_controller import MenuController

    logging.basicConfig(level = logging.INFO)

    install_handlers = stop is None
    if install_handlers:
        stop = threading.Event()

    controls = load_controls()
    registry = ParameterRegistry("config/parameters.yaml")
    client = RedisClient()
    camera = CameraState(registry, client)
    controller = MenuController(registry, camera)

    inputs = []

    def close_inputs():
        for name, close in inputs:
            guarded(close, name)

    with contextlib.ExitStack() as stack:
        oled = OledDisplay(
            address = controls["display"]["address"],
            port = controls["display"]["port"],
            rotate = controls["display"].get("rotate", 0),
        )
        stack.callback(guarded, oled.close, "display.close")

        display = AsyncDisplay(oled)
        stack.callback(guarded, display.clear, "display.clear")
        stack.callback(guarded, display.close, "async_display.close")
        stack.callback(close_inputs)

        app = MenuApp(controller, display)
        inputs.append(("app.close", app.close))

        encoder = RotaryEncoder(
            controls["encoder"]["pin_a"],
            controls["encoder"]["pin_b"],
            rest = controls["encoder"]["rest"],
        )
        inputs.append(("encoder.close", encoder.close))

        button = PushButton(controls["press"]["pin"])
        inputs.append(("button.close", button.close))

        encoder.on_delta(app.rotate)
        button.on_trigger(app.press)
        app.start()

        previous = {}
        try:
            if install_handlers:
                for number in (signal.SIGINT, signal.SIGTERM):
                    previous[number] = signal.getsignal(number)
                    signal.signal(number, lambda signum, frame: stop.set())
            stop.wait()
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)


if __name__ == "__main__":
    main()
