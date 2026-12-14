import importlib
import logging
import signal
import sys
import threading
import time
import types
from pathlib import Path

import pytest
import yaml

CONFIG = "config/controls.yaml"


class FakeController:
    def __init__(self, lines = None, error = None, selected = 1):
        self.calls = []
        self.output = lines or ["a", "b"]
        self.selected = selected
        self.error = error

    def view(self, capacity):
        self.calls.append(("view", capacity))
        return self.output, self.selected

    def rotate(self, steps):
        self.calls.append(("rotate", steps))
        if self.error:
            raise self.error

    def press(self):
        self.calls.append(("press",))
        if self.error:
            raise self.error


class FakeDisplay:
    capacity = 5

    def __init__(self):
        self.shown = []
        self.selections = []

    def show(self, lines, selected = None):
        self.shown.append(lines)
        self.selections.append(selected)


@pytest.fixture
def app_module():
    return importlib.import_module("ui.app")


@pytest.fixture
def controller():
    return FakeController()


@pytest.fixture
def display():
    return FakeDisplay()


@pytest.fixture
def app(app_module, controller, display):
    return app_module.MenuApp(controller, display)


def write_yaml(tmp_path, data):
    path = tmp_path / "controls.yaml"
    path.write_text(yaml.safe_dump(data))
    return str(path)


VALID = {
    "menu": {
        "encoder": {"pin_a": 17, "pin_b": 27, "rest": [0, 1]},
        "press": {"pin": 5},
        "display": {"port": 1, "address": 0x3c},
    }
}


def test_load_controls_real_file(app_module):
    controls = app_module.load_controls(CONFIG)

    assert controls["encoder"]["pin_a"] == 17
    assert controls["encoder"]["pin_b"] == 27
    assert controls["press"]["pin"] == 22
    assert controls["display"]["port"] == 1
    assert controls["display"]["rotate"] == 1


def test_load_controls_default_path(app_module):
    assert app_module.load_controls() == app_module.load_controls(CONFIG)


def test_load_controls_rest_is_tuple(app_module):
    rest = app_module.load_controls(CONFIG)["encoder"]["rest"]

    assert rest == (0, 1)
    assert isinstance(rest, tuple)


def test_load_controls_address_is_int(app_module):
    address = app_module.load_controls(CONFIG)["display"]["address"]

    assert address == 0x3c
    assert isinstance(address, int)


def test_load_controls_tmp_file(app_module, tmp_path):
    controls = app_module.load_controls(write_yaml(tmp_path, VALID))

    assert controls["encoder"]["rest"] == (0, 1)
    assert controls["press"] == {"pin": 5}
    assert controls["display"]["port"] == 1


def test_load_controls_display_without_rotate(app_module, tmp_path):
    controls = app_module.load_controls(write_yaml(tmp_path, VALID))

    assert "rotate" not in controls["display"]
    assert controls["display"]["port"] == 1


def test_load_controls_display_rotate_passthrough(app_module, tmp_path):
    data = {"menu": {**VALID["menu"], "display": {"port": 1, "address": 0x3c, "rotate": 3}}}

    controls = app_module.load_controls(write_yaml(tmp_path, data))

    assert controls["display"]["rotate"] == 3


def test_load_controls_missing_menu(app_module, tmp_path):
    path = write_yaml(tmp_path, {"other": {}})

    with pytest.raises(ValueError, match = "menu"):
        app_module.load_controls(path)


def test_load_controls_empty_file(app_module, tmp_path):
    path = tmp_path / "controls.yaml"
    path.write_text("")

    with pytest.raises(ValueError, match = "menu"):
        app_module.load_controls(str(path))


@pytest.mark.parametrize("section", ["encoder", "press", "display"])
def test_load_controls_missing_section(app_module, tmp_path, section):
    data = {"menu": {k: v for k, v in VALID["menu"].items() if k != section}}
    path = write_yaml(tmp_path, data)

    with pytest.raises(ValueError, match = section):
        app_module.load_controls(path)


def test_start_renders_once(app, controller, display):
    app.start()

    assert controller.calls == [("view", 5)]
    assert display.shown == [["a", "b"]]


def test_render_passes_selected_to_display(app, display):
    app.start()

    assert display.selections == [1]


def test_render_passes_none_selected(app_module, display):
    controller = FakeController(selected = None)
    app_module.MenuApp(controller, display).render()

    assert display.shown == [["a", "b"]]
    assert display.selections == [None]


def test_render_passes_selected_zero(app_module, display):
    controller = FakeController(selected = 0)
    app_module.MenuApp(controller, display).render()

    assert display.selections == [0]


def test_render_follows_controller_view(app_module, display):
    controller = FakeController(lines = ["x", "y", "z"], selected = 2)
    app_module.MenuApp(controller, display).render()

    assert display.shown == [["x", "y", "z"]]
    assert display.selections == [2]


def test_render_uses_display_capacity(app_module, controller):
    display = FakeDisplay()
    display.capacity = 3
    app_module.MenuApp(controller, display).render()

    assert controller.calls == [("view", 3)]
    assert display.shown == [["a", "b"]]


def test_rotate_applies_then_renders(app, controller, display):
    app.rotate(2)

    assert controller.calls == [("rotate", 2), ("view", 5)]
    assert display.shown == [["a", "b"]]


def test_rotate_negative_steps(app, controller):
    app.rotate(-1)

    assert controller.calls[0] == ("rotate", -1)


def test_press_applies_then_renders(app, controller, display):
    app.press()

    assert controller.calls == [("press",), ("view", 5)]
    assert display.shown == [["a", "b"]]


@pytest.mark.parametrize("error", [ValueError("bad"), RuntimeError("camera")])
@pytest.mark.parametrize("action", ["rotate", "press"])
def test_controller_error_is_logged_not_raised(
    app_module, display, caplog, error, action
):
    controller = FakeController(error = error)
    app = app_module.MenuApp(controller, display)

    with caplog.at_level(logging.ERROR, logger = "ui.app"):
        if action == "rotate":
            app.rotate(1)
        else:
            app.press()

    records = [r for r in caplog.records if r.name == "ui.app"]
    assert records
    assert records[0].levelno >= logging.ERROR
    assert records[0].exc_info[1] is error


def test_display_redrawn_after_error(app_module, display):
    controller = FakeController(error = RuntimeError("camera"))
    app = app_module.MenuApp(controller, display)

    app.rotate(1)
    app.press()

    assert display.shown == [["a", "b"], ["a", "b"]]


def test_app_keeps_working_after_error(app_module, display):
    controller = FakeController(error = RuntimeError("camera"))
    app = app_module.MenuApp(controller, display)

    app.rotate(1)
    controller.error = None
    app.rotate(1)

    assert controller.calls.count(("rotate", 1)) == 2


def test_press_waits_for_rotate(app_module, display):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    class BlockingController(FakeController):
        def rotate(self, steps):
            calls.append("rotate start")
            entered.set()
            release.wait(timeout = 5)
            calls.append("rotate end")

        def press(self):
            calls.append("press")

    app = app_module.MenuApp(BlockingController(), display)
    rotator = threading.Thread(target = app.rotate, args = (1,))
    presser = threading.Thread(target = app.press)

    rotator.start()
    assert entered.wait(timeout = 5)
    presser.start()
    presser.join(timeout = 0.3)
    assert presser.is_alive()
    assert calls == ["rotate start"]

    release.set()
    rotator.join(timeout = 5)
    presser.join(timeout = 5)

    assert not rotator.is_alive()
    assert not presser.is_alive()
    assert calls == ["rotate start", "rotate end", "press"]


def test_rotate_waits_for_press(app_module, display):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    class BlockingController(FakeController):
        def press(self):
            calls.append("press start")
            entered.set()
            release.wait(timeout = 5)
            calls.append("press end")

        def rotate(self, steps):
            calls.append("rotate")

    app = app_module.MenuApp(BlockingController(), display)
    presser = threading.Thread(target = app.press)
    rotator = threading.Thread(target = app.rotate, args = (1,))

    presser.start()
    assert entered.wait(timeout = 5)
    rotator.start()
    rotator.join(timeout = 0.3)
    assert rotator.is_alive()

    release.set()
    presser.join(timeout = 5)
    rotator.join(timeout = 5)

    assert calls == ["press start", "press end", "rotate"]


def test_import_has_no_hardware_side_effects(monkeypatch):
    for name in ("lgpio", "luma.oled.device"):
        monkeypatch.delitem(sys.modules, name, raising = False)

    module = importlib.import_module("ui.app")
    importlib.reload(module)

    assert "lgpio" not in sys.modules
    assert "luma.oled.device" not in sys.modules


class FlakyDisplay(FakeDisplay):
    def __init__(self, error, failures = 1):
        super().__init__()
        self.error = error
        self.failures = failures
        self.attempts = 0

    def show(self, lines, selected = None):
        self.attempts += 1
        if self.failures > 0:
            self.failures -= 1
            raise self.error
        super().show(lines, selected)


def error_records(caplog):
    return [
        r for r in caplog.records
        if r.name == "ui.app" and r.levelno >= logging.ERROR
    ]


@pytest.mark.parametrize("action", ["rotate", "press"])
def test_render_error_is_logged_not_raised(app_module, controller, caplog, action):
    error = OSError("i2c")
    app = app_module.MenuApp(controller, FlakyDisplay(error))

    with caplog.at_level(logging.ERROR, logger = "ui.app"):
        if action == "rotate":
            app.rotate(1)
        else:
            app.press()

    records = error_records(caplog)
    assert records
    assert records[0].exc_info[1] is error


@pytest.mark.parametrize("action", ["rotate", "press"])
def test_app_recovers_after_render_error(app_module, controller, action):
    display = FlakyDisplay(OSError("i2c"))
    app = app_module.MenuApp(controller, display)

    getattr(app, action)(*([1] if action == "rotate" else []))
    getattr(app, action)(*([1] if action == "rotate" else []))

    assert len(controller.calls) == 4
    assert display.attempts == 2
    assert display.shown == [["a", "b"]]


def test_render_error_does_not_block_lock(app_module, controller):
    app = app_module.MenuApp(controller, FlakyDisplay(OSError("i2c")))

    app.rotate(1)

    assert app.lock.acquire(timeout = 1)
    app.lock.release()


def test_controller_and_render_errors_both_logged(app_module, caplog):
    controller_error = RuntimeError("camera")
    render_error = OSError("i2c")
    controller = FakeController(error = controller_error)
    app = app_module.MenuApp(controller, FlakyDisplay(render_error))

    with caplog.at_level(logging.ERROR, logger = "ui.app"):
        app.rotate(1)

    errors = [r.exc_info[1] for r in error_records(caplog)]
    assert controller_error in errors
    assert render_error in errors


def test_start_propagates_render_error(app_module, controller):
    app = app_module.MenuApp(controller, FlakyDisplay(OSError("i2c")))

    with pytest.raises(OSError, match = "i2c"):
        app.start()


def test_close_stops_rotate_and_press(app, controller, display):
    app.close()

    app.rotate(1)
    app.press()

    assert controller.calls == []
    assert display.shown == []


def test_close_is_idempotent(app):
    app.close()
    app.close()


def test_close_after_activity_stops_further_rendering(app, controller, display):
    app.rotate(1)
    app.close()
    app.rotate(1)

    assert controller.calls == [("rotate", 1), ("view", 5)]
    assert len(display.shown) == 1


def test_close_waits_for_callback_in_flight(app_module, display):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    class BlockingController(FakeController):
        def rotate(self, steps):
            calls.append("rotate start")
            entered.set()
            release.wait(timeout = 5)
            calls.append("rotate end")

    app = app_module.MenuApp(BlockingController(), display)
    rotator = threading.Thread(target = app.rotate, args = (1,))
    closer = threading.Thread(
        target = lambda: (app.close(), calls.append("closed"))
    )

    rotator.start()
    assert entered.wait(timeout = 5)
    closer.start()
    closer.join(timeout = 0.3)
    assert closer.is_alive()
    assert "closed" not in calls

    release.set()
    rotator.join(timeout = 5)
    closer.join(timeout = 5)

    assert not rotator.is_alive()
    assert not closer.is_alive()
    assert calls == ["rotate start", "rotate end", "closed"]
    assert display.shown == [["a", "b"]]


ROOT = Path(__file__).resolve().parent.parent


class Hardware:
    def __init__(self):
        self.log = []
        self.fail = {}
        self.callbacks = {}
        self.show_hook = None
        self.drawn = []
        self.selected = []
        self.drawing = False
        self.clear_while_drawing = False
        self.display_kwargs = None
        self.rotations = 0


def make_device(hw, name, methods):
    def record(method):
        def run(self, *args, **kwargs):
            hw.log.append(f"{name}.{method}")
            error = hw.fail.get(f"{name}.{method}")
            if error:
                raise error
        return run

    attrs = {m: record(m) for m in methods}
    return type(name, (), attrs)


@pytest.fixture
def hw(monkeypatch):
    hw = Hardware()
    monkeypatch.chdir(ROOT)

    class Registry:
        def __init__(self, *args, **kwargs):
            hw.log.append("registry")

    class Client:
        def __init__(self, *args, **kwargs):
            hw.log.append("client")

    class Camera:
        def __init__(self, *args, **kwargs):
            hw.log.append("camera")

    class Controller:
        capacity = 5

        def __init__(self, *args, **kwargs):
            hw.log.append("controller")

        def view(self, capacity):
            return [f"x{hw.rotations}"], 0

        def rotate(self, steps):
            hw.log.append("controller.rotate")
            hw.rotations += 1

        def press(self):
            hw.log.append("controller.press")

    class Display:
        capacity = 5

        def __init__(self, *args, **kwargs):
            hw.log.append("display.new")
            hw.display_kwargs = kwargs
            error = hw.fail.get("display.new")
            if error:
                raise error

        def show(self, lines, selected = None):
            hw.log.append("display.show")
            hw.drawn.append(lines)
            hw.selected.append(selected)
            hw.drawing = True
            try:
                if hw.show_hook:
                    hw.show_hook()
            finally:
                hw.drawing = False

        def clear(self):
            hw.log.append("display.clear")
            if hw.drawing:
                hw.clear_while_drawing = True
            error = hw.fail.get("display.clear")
            if error:
                raise error

        def close(self):
            hw.log.append("display.close")
            error = hw.fail.get("display.close")
            if error:
                raise error

    class Encoder:
        def __init__(self, *args, **kwargs):
            hw.log.append("encoder.new")
            error = hw.fail.get("encoder.new")
            if error:
                raise error

        def on_delta(self, callback):
            hw.callbacks["delta"] = callback

        def close(self):
            hw.log.append("encoder.close")
            if hw.close_probe:
                hw.close_probe()
            error = hw.fail.get("encoder.close")
            if error:
                raise error

    class Button:
        def __init__(self, *args, **kwargs):
            hw.log.append("button.new")
            error = hw.fail.get("button.new")
            if error:
                raise error

        def on_trigger(self, callback):
            hw.callbacks["trigger"] = callback

        def close(self):
            hw.log.append("button.close")
            error = hw.fail.get("button.close")
            if error:
                raise error

    hw.close_probe = None
    modules = {
        "control.camera_state": ("CameraState", Camera),
        "control.redis_client": ("RedisClient", Client),
        "core.hal.drivers.oled_display": ("OledDisplay", Display),
        "core.hal.drivers.push_button": ("PushButton", Button),
        "core.hal.drivers.rotary_encoder": ("RotaryEncoder", Encoder),
        "core.parameters": ("ParameterRegistry", Registry),
        "ui.menu_controller": ("MenuController", Controller),
    }
    for name, (attr, cls) in modules.items():
        module = types.ModuleType(name)
        setattr(module, attr, cls)
        monkeypatch.setitem(sys.modules, name, module)
    return hw


def stopped():
    event = threading.Event()
    event.set()
    return event


def stop_on_show(hw, count = 1):
    stop = threading.Event()

    def hook():
        if len(hw.drawn) >= count:
            stop.set()

    hw.show_hook = hook
    return stop


def leaked_threads(before):
    return [t for t in threading.enumerate() if t not in before and t.is_alive()]


def test_main_renders_once_at_startup(app_module, hw):
    app_module.main(stop_on_show(hw))

    assert hw.log.count("display.show") == 1
    assert hw.drawn == [["x0"]]
    assert hw.selected == [0]
    assert hw.log.index("display.show") > hw.log.index("button.new")


def test_main_wires_callbacks(app_module, hw):
    app_module.main(stopped())

    assert callable(hw.callbacks["delta"])
    assert callable(hw.callbacks["trigger"])


def test_main_passes_rotate_from_config(app_module, hw):
    app_module.main(stopped())

    assert hw.display_kwargs["rotate"] == 1
    assert hw.display_kwargs["port"] == 1
    assert hw.display_kwargs["address"] == 0x3c


def test_main_rotate_defaults_to_zero(app_module, hw, monkeypatch):
    real = app_module.load_controls

    def without_rotate(*args, **kwargs):
        controls = real(*args, **kwargs)
        controls["display"] = {
            k: v for k, v in controls["display"].items() if k != "rotate"
        }
        return controls

    monkeypatch.setattr(app_module, "load_controls", without_rotate)
    app_module.main(stopped())

    assert hw.display_kwargs["rotate"] == 0


def test_main_wraps_display_in_async_display(app_module, hw, monkeypatch):
    from ui.async_display import AsyncDisplay

    captured = []
    real = app_module.MenuApp

    def spy(controller, display):
        captured.append(display)
        return real(controller, display)

    monkeypatch.setattr(app_module, "MenuApp", spy)
    app_module.main(stopped())

    assert len(captured) == 1
    assert isinstance(captured[0], AsyncDisplay)
    assert captured[0].capacity == 5


def test_main_cleanup_order(app_module, hw, monkeypatch):
    real = app_module.MenuApp

    class LoggedApp(real):
        def close(self):
            hw.log.append("app.close")
            super().close()

    monkeypatch.setattr(app_module, "MenuApp", LoggedApp)
    app_module.main(stop_on_show(hw))

    start = hw.log.index("display.show")
    assert hw.log[start + 1:] == [
        "app.close",
        "encoder.close",
        "button.close",
        "display.clear",
        "display.close",
    ]


def test_main_clears_through_async_display(app_module, hw, monkeypatch):
    from ui.async_display import AsyncDisplay

    calls = []
    real = AsyncDisplay.clear

    def spy(self):
        calls.append(self)
        real(self)

    monkeypatch.setattr(AsyncDisplay, "clear", spy)
    app_module.main(stop_on_show(hw))

    assert len(calls) == 1
    assert hw.log[-2:] == ["display.clear", "display.close"]


def test_main_no_show_after_clear(app_module, hw):
    app_module.main(stop_on_show(hw))

    clear = hw.log.index("display.clear")
    assert "display.show" not in hw.log[clear:]


def test_main_waits_for_drawing_before_clear(app_module, hw):
    stop = threading.Event()

    def slow():
        stop.set()
        time.sleep(0.3)

    hw.show_hook = slow
    app_module.main(stop)

    assert hw.clear_while_drawing is False
    assert hw.log.count("display.show") == 1
    assert hw.log[-2:] == ["display.clear", "display.close"]


def test_main_leaves_no_worker_thread(app_module, hw):
    before = set(threading.enumerate())

    app_module.main(stop_on_show(hw))

    assert leaked_threads(before) == []


def test_main_closes_app_before_devices(app_module, hw):
    def probe():
        hw.callbacks["delta"](1)
        hw.callbacks["trigger"]()

    hw.close_probe = probe
    app_module.main(stop_on_show(hw))

    assert hw.log.count("display.show") == 1
    assert "controller.rotate" not in hw.log
    assert "controller.press" not in hw.log


def test_main_callbacks_work_before_close(app_module, hw):
    fired = threading.Event()
    stop = threading.Event()

    def notify_thread():
        hw.callbacks["delta"](1)

    def after_show():
        if not fired.is_set():
            fired.set()
            threading.Thread(target = notify_thread, daemon = True).start()
        if hw.drawn[-1] == ["x1"]:
            stop.set()

    hw.show_hook = after_show
    app_module.main(stop)

    assert "controller.rotate" in hw.log
    assert hw.drawn[-1] == ["x1"]


@pytest.mark.parametrize(
    "failing", ["encoder.close", "button.close", "display.clear", "display.close"]
)
def test_main_cleanup_continues_after_close_error(app_module, hw, failing, caplog):
    hw.fail[failing] = RuntimeError("close failed")

    with caplog.at_level(logging.ERROR):
        app_module.main(stopped())

    for name in ("encoder.close", "button.close", "display.clear", "display.close"):
        assert name in hw.log
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_main_construction_failure_closes_opened_devices(app_module, hw):
    hw.fail["button.new"] = RuntimeError("busy")

    with pytest.raises(RuntimeError, match = "busy"):
        app_module.main(stopped())

    assert "encoder.close" in hw.log
    assert "display.close" in hw.log
    assert hw.log.index("encoder.close") < hw.log.index("display.close")
    assert "button.close" not in hw.log
    assert "display.show" not in hw.log


def test_main_construction_failure_leaves_no_worker_thread(app_module, hw):
    hw.fail["button.new"] = RuntimeError("busy")
    before = set(threading.enumerate())

    with pytest.raises(RuntimeError, match = "busy"):
        app_module.main(stopped())

    assert leaked_threads(before) == []


def test_main_encoder_failure_closes_display_only(app_module, hw):
    hw.fail["encoder.new"] = RuntimeError("busy")

    with pytest.raises(RuntimeError, match = "busy"):
        app_module.main(stopped())

    assert "display.close" in hw.log
    assert "encoder.close" not in hw.log
    assert "button.close" not in hw.log


def test_main_display_failure_propagates(app_module, hw):
    hw.fail["display.new"] = OSError("no i2c")

    with pytest.raises(OSError, match = "no i2c"):
        app_module.main(stopped())

    assert "encoder.new" not in hw.log


def test_main_cleanup_error_does_not_mask_construction_error(app_module, hw):
    hw.fail["button.new"] = RuntimeError("busy")
    hw.fail["encoder.close"] = OSError("close failed")

    with pytest.raises(RuntimeError, match = "busy"):
        app_module.main(stopped())

    assert "display.close" in hw.log


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_main_default_stop_is_set_by_signal(app_module, hw, monkeypatch, signum):
    handlers = {}
    installed = threading.Event()
    started = threading.Event()

    def fake_signal(number, handler):
        handlers[number] = handler
        if signal.SIGINT in handlers and signal.SIGTERM in handlers:
            installed.set()

    monkeypatch.setattr(signal, "signal", fake_signal)
    hw.show_hook = started.set
    errors = []

    def run():
        try:
            app_module.main()
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target = run, daemon = True)
    thread.start()
    assert started.wait(timeout = 5)
    assert installed.wait(timeout = 5)
    assert thread.is_alive()

    handlers[signum](signum, None)
    thread.join(timeout = 5)

    assert not thread.is_alive()
    assert errors == []
    assert hw.log[-1] == "display.close"


class FakeSignals:
    def __init__(self, hw, monkeypatch):
        self.hw = hw
        self.calls = []
        self.current = {
            signal.SIGINT: "original-int",
            signal.SIGTERM: "original-term",
        }
        monkeypatch.setattr(signal, "signal", self.signal)
        monkeypatch.setattr(signal, "getsignal", lambda number: self.current[number])

    def signal(self, number, handler):
        self.hw.log.append("signal")
        self.calls.append((number, handler))
        previous = self.current[number]
        self.current[number] = handler
        return previous


def run_main_until_signalled(app_module, signals):
    errors = []

    def run():
        try:
            app_module.main()
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target = run, daemon = True)
    thread.start()
    deadline = time.time() + 5
    while time.time() < deadline and not (
        callable(signals.current[signal.SIGINT]) and thread.is_alive()
    ):
        time.sleep(0.01)
    assert callable(signals.current[signal.SIGINT])
    signals.current[signal.SIGINT](signal.SIGINT, None)
    thread.join(timeout = 5)
    assert not thread.is_alive()
    assert errors == []


def test_main_installs_no_handlers_when_construction_fails(app_module, hw, monkeypatch):
    signals = FakeSignals(hw, monkeypatch)
    hw.fail["button.new"] = RuntimeError("busy")

    with pytest.raises(RuntimeError, match = "busy"):
        app_module.main()

    assert signals.calls == []


def test_main_installs_no_handlers_when_display_fails(app_module, hw, monkeypatch):
    signals = FakeSignals(hw, monkeypatch)
    hw.fail["display.new"] = OSError("no i2c")

    with pytest.raises(OSError, match = "no i2c"):
        app_module.main()

    assert signals.calls == []


def test_main_installs_handlers_after_devices_are_built(app_module, hw, monkeypatch):
    signals = FakeSignals(hw, monkeypatch)
    run_main_until_signalled(app_module, signals)

    first = hw.log.index("signal")
    assert first > hw.log.index("display.new")
    assert first > hw.log.index("encoder.new")
    assert first > hw.log.index("button.new")
    installed = {number for number, handler in signals.calls if callable(handler)}
    assert installed == {signal.SIGINT, signal.SIGTERM}


def test_main_restores_previous_handlers(app_module, hw, monkeypatch):
    signals = FakeSignals(hw, monkeypatch)
    run_main_until_signalled(app_module, signals)

    assert signals.current == {
        signal.SIGINT: "original-int",
        signal.SIGTERM: "original-term",
    }


def test_main_with_explicit_stop_leaves_handlers_alone(app_module, hw, monkeypatch):
    signals = FakeSignals(hw, monkeypatch)
    app_module.main(stopped())

    assert signals.calls == []
