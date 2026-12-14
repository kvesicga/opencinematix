import importlib
import logging
import sys
import threading

import pytest
import yaml

CONFIG = "config/controls.yaml"


class FakeController:
    def __init__(self, lines = None, error = None):
        self.calls = []
        self.output = lines or ["a", "b"]
        self.error = error

    def lines(self, capacity):
        self.calls.append(("lines", capacity))
        return self.output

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

    def show(self, lines):
        self.shown.append(lines)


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

    assert controller.calls == [("lines", 5)]
    assert display.shown == [["a", "b"]]


def test_render_uses_display_capacity(app_module, controller):
    display = FakeDisplay()
    display.capacity = 3
    app_module.MenuApp(controller, display).render()

    assert controller.calls == [("lines", 3)]
    assert display.shown == [["a", "b"]]


def test_rotate_applies_then_renders(app, controller, display):
    app.rotate(2)

    assert controller.calls == [("rotate", 2), ("lines", 5)]
    assert display.shown == [["a", "b"]]


def test_rotate_negative_steps(app, controller):
    app.rotate(-1)

    assert controller.calls[0] == ("rotate", -1)


def test_press_applies_then_renders(app, controller, display):
    app.press()

    assert controller.calls == [("press",), ("lines", 5)]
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
    assert str(error) in caplog.text or records[0].exc_info is not None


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
