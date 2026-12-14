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

    def start(self):
        with self.lock:
            self.render()

    def render(self):
        self.display.show(self.controller.lines(self.display.capacity))

    def rotate(self, steps):
        self._apply(self.controller.rotate, steps)

    def press(self):
        self._apply(self.controller.press)

    def _apply(self, action, *args):
        with self.lock:
            try:
                action(*args)
            except Exception:
                logger.exception("menu action failed")
            self.render()


def main():
    from control.camera_state import CameraState
    from control.redis_client import RedisClient
    from core.hal.drivers.oled_display import OledDisplay
    from core.hal.drivers.push_button import PushButton
    from core.hal.drivers.rotary_encoder import RotaryEncoder
    from core.parameters import ParameterRegistry
    from ui.menu_controller import MenuController

    logging.basicConfig(level = logging.INFO)

    controls = load_controls()
    registry = ParameterRegistry("config/parameters.yaml")
    client = RedisClient()
    camera = CameraState(registry, client)
    controller = MenuController(registry, camera)

    display = OledDisplay(
        address = controls["display"]["address"],
        port = controls["display"]["port"],
    )
    app = MenuApp(controller, display)

    encoder = RotaryEncoder(
        controls["encoder"]["pin_a"],
        controls["encoder"]["pin_b"],
        rest = controls["encoder"]["rest"],
    )
    button = PushButton(controls["press"]["pin"])

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)

    try:
        encoder.on_delta(app.rotate)
        button.on_trigger(app.press)
        app.start()
        signal.pause()
    except KeyboardInterrupt:
        pass
    finally:
        encoder.close()
        button.close()
        display.clear()
        display.close()


if __name__ == "__main__":
    main()
