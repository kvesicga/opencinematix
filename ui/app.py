import logging
import os
import signal
import threading
from pathlib import Path

from control.recorder import IDLE, VIDEO

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MEDIA = Path("/media/RAW")

TARGETS = {
    "menu.rotate": ("RelativeDelta", True),
    "menu.press": ("DiscreteTrigger", True),
    "menu.display": ("TextSurface", True),
    "recording.trigger": ("TwoState", False),
    "viewer.toggle": ("DiscreteTrigger", False),
    "viewer.display": ("ImageSurface", False),
}

DEFAULT_HOLD_MS = 1500
TICK_SECONDS = 0.25


class MenuApp:
    def __init__(self, controller, display, recorder = None, queue = None, viewer = None, trigger = None,
        media_ok = None,
    ):
        self.controller = controller
        self.display = display
        self.recorder = recorder
        self.queue = queue
        self.viewer = viewer
        self.trigger = trigger
        self.media_ok = media_ok
        self.media_shown = None
        self.lock = threading.Lock()
        self.closed = False
        if recorder is not None:
            recorder.add_listener(self.refresh)
        if queue is not None:
            queue.add_listener(self.refresh)

    def start(self):
        with self.lock:
            self.render()

    def render(self):
        if self.viewer is not None and self.viewer.active:
            self.display.show([], None)
            return

        state = IDLE if self.recorder is None else self.recorder.state
        pending = self._pending()
        media = self._media()
        self.media_shown = media
        if state == IDLE and pending == 0 and media:
            lines, selected = self.controller.view(self.display.capacity)
            self.display.show(lines, selected)
            return

        if state == VIDEO:
            seconds = int(self.recorder.elapsed() or 0)
            status = f"REC {seconds // 60:02d}:{seconds % 60:02d}"
        elif state == IDLE and not media:
            status = "NO MEDIA"
        elif state == IDLE:
            status = f"DEV {pending}"
        else:
            status = "PHOTO"
        lines, selected = self.controller.view(self.display.capacity - 1)
        marked = (0,) if selected is None else (0, selected + 1)
        self.display.show([status, *lines], marked)

    def rotate(self, steps):
        if self.viewer is not None and self.viewer.active:
            self._apply(self.viewer.rotate, steps)
        else:
            self._apply(self.controller.rotate, steps)

    def press(self):
        if self.viewer is not None and self.viewer.active:
            self._apply(lambda: None)
        else:
            self._apply(self.controller.press)

    def toggle_viewer(self):
        if self.viewer is None:
            return
        self._apply(self._toggle_viewer)

    def record_state(self, pressed):
        if self.trigger is None:
            return
        with self.lock:
            if self.closed:
                return
            if pressed and self.viewer is not None and self.viewer.active:
                return
            if pressed and not self._media() and self._state() == IDLE:
                return
        self.trigger.on_state(pressed)

    def refresh(self):
        with self.lock:
            if self.closed:
                return
            self._render_logged()

    def tick(self):
        if self.media_ok is not None and self._media() != self.media_shown:
            self.refresh()
            return
        if (self.recorder is None or self.recorder.state == IDLE) and self._pending() == 0:
            return
        self.refresh()

    def close(self):
        with self.lock:
            self.closed = True

    def _toggle_viewer(self):
        if not self.viewer.active:
            state = IDLE if self.recorder is None else self.recorder.state
            if state != IDLE or (self.trigger is not None and self.trigger.held):
                return
        self.viewer.toggle()

    def _state(self):
        return IDLE if self.recorder is None else self.recorder.state

    def _media(self):
        if self.media_ok is None:
            return True
        try:
            return bool(self.media_ok())
        except Exception:
            logger.exception("media check failed")
            return True

    def _pending(self):
        return 0 if self.queue is None else self.queue.pending()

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
        logger.exception("%s failed", name)


def fan_out(*handlers):
    def call(stats):
        for handler in handlers:
            try:
                handler(stats)
            except Exception:
                logger.exception("stats handler failed")
    return call


def main(stop = None, path = None, post_path = None):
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

    if path is None:
        path = ROOT / "config" / "controls.yaml"
    if post_path is None:
        post_path = ROOT / "config" / "post.yaml"

    install_handlers = stop is None
    if install_handlers:
        stop = threading.Event()

    controls = load_controls(path, TARGETS)
    bindings = controls.bindings
    parameters = ParameterRegistry(ROOT / "config" / "parameters.yaml")
    client = RedisClient()
    camera = CameraState(parameters, client)
    controller = MenuController(parameters, camera)
    recorder = Recorder(camera)
    restorer = Restorer(camera, parameters)
    client.on_stats = fan_out(recorder.handle_stats, restorer.handle_stats)

    stages = {
        "app": [],
        "trigger": [],
        "queue": [],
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
        queue = None
        jpeg_folder = None
        media_folder = DEFAULT_MEDIA
        if os.path.exists(post_path):
            from post.clips import ClipFinder
            from post.coordinator import Coordinator
            from post.developer import Developer
            from post.queue import DevelopQueue
            from post.settings import load_settings

            settings = load_settings(post_path)
            media_folder = settings.media
            developer = Developer(settings)
            if os.path.ismount(settings.media):
                developer.clear_partial()
            else:
                logger.warning("%s is not mounted, partial files not cleared", settings.media)
            finder = ClipFinder(settings.media, timeout = settings.dng_timeout_s)
            queue = DevelopQueue(finder, developer, workers = settings.workers)
            stages["queue"].append(("queue.close", queue.close))
            queue.start()
            jpeg_folder = settings.media / settings.output
            Coordinator(recorder, queue, camera, parameters)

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

        viewer = None
        if (
            jpeg_folder is not None
            and "viewer.toggle" in bindings
            and "viewer.display" in bindings
        ):
            from ui.viewer import Viewer

            surface = device("viewer.display")
            view_button = device("viewer.toggle")
            guarded(lambda: camera.show_preview(True), "startup.preview")
            guarded(surface.clear, "startup.clear")
            viewer = Viewer(jpeg_folder, surface, camera.show_preview)

        app = MenuApp(
            controller, display, recorder, queue, viewer = viewer, trigger = trigger,
            media_ok = lambda: os.path.ismount(media_folder),
        )
        if viewer is not None:
            stages["trigger"].append(("viewer.close", viewer.close))
        stages["app"].append(("app.close", app.close))

        encoder.on_delta(app.rotate)
        button.on_trigger(app.press)
        if trigger is not None:
            rec_button.on_state(app.record_state)
        if viewer is not None:
            view_button.on_trigger(app.toggle_viewer)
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
        for stage in ("app", "trigger", "queue", "inputs", "display", "client"):
            for name, close in stages[stage]:
                guarded(close, name)


if __name__ == "__main__":
    main()
