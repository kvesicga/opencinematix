import importlib
import logging
import os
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


def test_targets_declared(app_module):
    assert app_module.TARGETS == {
        "menu.rotate": ("RelativeDelta", True),
        "menu.press": ("DiscreteTrigger", True),
        "menu.display": ("TextSurface", True),
        "recording.trigger": ("TwoState", False),
    }


def test_old_menu_loader_is_gone(app_module):
    assert not hasattr(app_module, "SECTIONS")


def test_real_controls_file_loads(app_module):
    from core.hal.bindings import load_controls

    controls = load_controls(CONFIG, app_module.TARGETS)

    assert controls.devices == {
        "menu_encoder": {
            "driver": "rotary_encoder",
            "config": {"pin_a": 17, "pin_b": 27, "rest": (0, 1)},
        },
        "menu_button": {
            "driver": "push_button",
            "config": {"pin": 22, "debounce_ms": 50},
        },
        "rec_button": {
            "driver": "push_button",
            "config": {"pin": 5, "debounce_ms": 50},
        },
        "oled": {
            "driver": "oled_display",
            "config": {"port": 1, "address": 0x3c, "rotate": 1},
        },
    }
    assert controls.bindings == {
        "menu.rotate": {"device": "menu_encoder", "options": {}},
        "menu.press": {"device": "menu_button", "options": {}},
        "menu.display": {"device": "oled", "options": {}},
        "recording.trigger": {"device": "rec_button", "options": {"hold_ms": 1500}},
    }


def test_real_controls_record_hold_is_1500_ms(app_module):
    from core.hal.bindings import load_controls

    controls = load_controls(CONFIG, app_module.TARGETS)

    assert controls.bindings["recording.trigger"]["options"]["hold_ms"] == 1500


def test_real_controls_values_have_expected_types(app_module):
    from core.hal.bindings import load_controls

    controls = load_controls(CONFIG, app_module.TARGETS)

    assert isinstance(controls.devices["menu_encoder"]["config"]["rest"], tuple)
    assert isinstance(controls.devices["oled"]["config"]["address"], int)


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


class FakeRecorder:
    def __init__(self, state = "idle", elapsed = 0):
        self.state = state
        self.seconds = elapsed
        self.listeners = []

    def add_listener(self, callback):
        self.listeners.append(callback)

    def elapsed(self):
        return self.seconds


def make_app(app_module, controller, display, state = "idle", elapsed = 0):
    recorder = FakeRecorder(state, elapsed)
    return app_module.MenuApp(controller, display, recorder), recorder


def test_app_registers_refresh_as_listener(app_module, controller, display):
    app, recorder = make_app(app_module, controller, display)

    assert recorder.listeners == [app.refresh]


def test_app_without_recorder_still_works(app_module, controller, display):
    app = app_module.MenuApp(controller, display, None)
    app.start()

    assert controller.calls == [("view", 5)]
    assert display.selections == [1]


def test_idle_recorder_renders_plain_menu(app_module, controller, display):
    app, _ = make_app(app_module, controller, display)
    app.start()

    assert controller.calls == [("view", 5)]
    assert display.shown == [["a", "b"]]
    assert display.selections == [1]


def test_video_renders_status_row_above_menu(app_module, controller, display):
    app, _ = make_app(app_module, controller, display, "video", 75.9)
    app.start()

    assert controller.calls == [("view", 4)]
    assert display.shown == [["REC 01:15", "a", "b"]]
    assert display.selections == [(0, 2)]


@pytest.mark.parametrize("name, text", [("VIDEO", "REC 01:15"), ("PHOTO", "PHOTO")])
def test_recorder_constants_drive_status_row(app_module, controller, display, name, text):
    from control import recorder as recorder_module

    app, _ = make_app(app_module, controller, display, getattr(recorder_module, name), 75)
    app.start()

    assert display.shown[0][0] == text


def test_photo_renders_photo_status(app_module, controller, display):
    app, _ = make_app(app_module, controller, display, "photo")
    app.start()

    assert controller.calls == [("view", 4)]
    assert display.shown == [["PHOTO", "a", "b"]]
    assert display.selections == [(0, 2)]


@pytest.mark.parametrize("state", ["video", "photo"])
def test_status_row_without_selection(app_module, display, state):
    controller = FakeController(selected = None)
    app, _ = make_app(app_module, controller, display, state)
    app.render()

    assert display.selections == [(0,)]


def test_status_row_with_selection_zero(app_module, display):
    controller = FakeController(selected = 0)
    app, _ = make_app(app_module, controller, display, "video")
    app.render()

    assert display.selections == [(0, 1)]


def test_status_row_uses_display_capacity_minus_one(app_module, controller):
    display = FakeDisplay()
    display.capacity = 3
    app, _ = make_app(app_module, controller, display, "video")
    app.render()

    assert controller.calls == [("view", 2)]


@pytest.mark.parametrize(
    "seconds, text",
    [
        (0, "REC 00:00"),
        (0.9, "REC 00:00"),
        (5, "REC 00:05"),
        (59.9, "REC 00:59"),
        (60, "REC 01:00"),
        (75.9, "REC 01:15"),
        (3599, "REC 59:59"),
        (6000, "REC 100:00"),
    ],
)
def test_video_status_text(app_module, controller, display, seconds, text):
    app, _ = make_app(app_module, controller, display, "video", seconds)
    app.render()

    assert display.shown[0][0] == text


def test_status_follows_recorder_state(app_module, controller, display):
    app, recorder = make_app(app_module, controller, display, "video", 1)
    app.render()
    recorder.state = "idle"
    app.render()

    assert display.shown == [["REC 00:01", "a", "b"], ["a", "b"]]
    assert display.selections == [(0, 2), 1]


def test_rotate_while_recording_uses_reduced_capacity(app_module, controller, display):
    app, _ = make_app(app_module, controller, display, "video", 0)
    app.rotate(1)

    assert controller.calls == [("rotate", 1), ("view", 4)]
    assert display.shown == [["REC 00:00", "a", "b"]]


def test_refresh_renders_when_idle(app_module, controller, display):
    app, _ = make_app(app_module, controller, display)
    app.refresh()

    assert controller.calls == [("view", 5)]
    assert display.shown == [["a", "b"]]


def test_refresh_renders_status_when_recording(app_module, controller, display):
    app, _ = make_app(app_module, controller, display, "photo")
    app.refresh()

    assert display.shown == [["PHOTO", "a", "b"]]


def test_refresh_does_nothing_after_close(app_module, controller, display):
    app, _ = make_app(app_module, controller, display, "video")
    app.close()
    app.refresh()

    assert controller.calls == []
    assert display.shown == []


def test_refresh_error_is_logged_not_raised(app_module, controller, caplog):
    error = OSError("i2c")
    app, _ = make_app(app_module, controller, FlakyDisplay(error))

    with caplog.at_level(logging.ERROR, logger = "ui.app"):
        app.refresh()

    records = error_records(caplog)
    assert records
    assert records[0].exc_info[1] is error


def test_refresh_error_does_not_block_lock(app_module, controller):
    app, _ = make_app(app_module, controller, FlakyDisplay(OSError("i2c")))
    app.refresh()

    assert app.lock.acquire(timeout = 1)
    app.lock.release()


def test_refresh_waits_for_lock(app_module, controller, display):
    app, _ = make_app(app_module, controller, display, "video")
    app.lock.acquire()
    thread = threading.Thread(target = app.refresh)
    thread.start()
    thread.join(timeout = 0.3)
    try:
        assert thread.is_alive()
        assert display.shown == []
    finally:
        app.lock.release()
    thread.join(timeout = 5)

    assert not thread.is_alive()
    assert len(display.shown) == 1


def test_recorder_listener_redraws(app_module, controller, display):
    app, recorder = make_app(app_module, controller, display)
    recorder.state = "video"
    recorder.listeners[0]()

    assert display.shown == [["REC 00:00", "a", "b"]]


@pytest.mark.parametrize("state", ["video", "photo"])
def test_tick_renders_while_recording(app_module, controller, display, state):
    app, _ = make_app(app_module, controller, display, state)
    app.tick()
    app.tick()

    assert controller.calls == [("view", 4), ("view", 4)]
    assert len(display.shown) == 2


def test_tick_follows_elapsed_time(app_module, controller, display):
    app, recorder = make_app(app_module, controller, display, "video", 1)
    app.tick()
    recorder.seconds = 2
    app.tick()

    assert [lines[0] for lines in display.shown] == ["REC 00:01", "REC 00:02"]


def test_tick_does_nothing_when_idle(app_module, controller, display):
    app, _ = make_app(app_module, controller, display)
    app.tick()

    assert controller.calls == []
    assert display.shown == []


def test_tick_does_nothing_without_recorder(app, controller, display):
    app.tick()

    assert controller.calls == []
    assert display.shown == []


def test_tick_does_nothing_after_close(app_module, controller, display):
    app, _ = make_app(app_module, controller, display, "video")
    app.close()
    app.tick()

    assert controller.calls == []
    assert display.shown == []


def test_tick_error_is_logged_not_raised(app_module, controller, caplog):
    error = OSError("i2c")
    app, _ = make_app(app_module, controller, FlakyDisplay(error), "video")

    with caplog.at_level(logging.ERROR, logger = "ui.app"):
        app.tick()

    records = error_records(caplog)
    assert records
    assert records[0].exc_info[1] is error


class FakeQueue:
    def __init__(self, pending = 0):
        self.count = pending
        self.listeners = []

    def add_listener(self, callback):
        self.listeners.append(callback)

    def pending(self):
        return self.count


def make_queue_app(app_module, controller, display, pending = 0, state = "idle", recorder = True):
    queue = FakeQueue(pending)
    rec = FakeRecorder(state) if recorder else None
    return app_module.MenuApp(controller, display, rec, queue), rec, queue


def test_app_registers_refresh_as_queue_listener(app_module, controller, display):
    app, _, queue = make_queue_app(app_module, controller, display)

    assert queue.listeners == [app.refresh]


def test_app_without_queue_registers_nothing_extra(app_module, controller, display):
    app, recorder = make_app(app_module, controller, display)

    assert recorder.listeners == [app.refresh]


def test_queue_is_optional_fourth_argument(app_module, controller, display):
    app = app_module.MenuApp(controller, display, None, None)
    app.start()

    assert display.shown == [["a", "b"]]


def test_idle_with_pending_renders_dev_status_row(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 3)
    app.start()

    assert controller.calls == [("view", 4)]
    assert display.shown == [["DEV 3", "a", "b"]]
    assert display.selections == [(0, 2)]


def test_dev_status_without_selection(app_module, display):
    controller = FakeController(selected = None)
    app, _, _ = make_queue_app(app_module, controller, display, pending = 1)
    app.start()

    assert display.shown == [["DEV 1", "a", "b"]]
    assert display.selections == [(0,)]


def test_dev_status_with_selection_zero(app_module, display):
    controller = FakeController(selected = 0)
    app, _, _ = make_queue_app(app_module, controller, display, pending = 1)
    app.start()

    assert display.selections == [(0, 1)]


def test_dev_status_shows_large_count(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 12)
    app.start()

    assert display.shown[0][0] == "DEV 12"


def test_idle_without_pending_renders_plain_menu(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 0)
    app.start()

    assert controller.calls == [("view", 5)]
    assert display.shown == [["a", "b"]]
    assert display.selections == [1]


def test_dev_status_without_recorder(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 2, recorder = False)
    app.start()

    assert controller.calls == [("view", 4)]
    assert display.shown == [["DEV 2", "a", "b"]]
    assert display.selections == [(0, 2)]


def test_no_dev_status_without_recorder_or_pending(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 0, recorder = False)
    app.start()

    assert display.shown == [["a", "b"]]


def test_video_takes_precedence_over_dev(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 4, state = "video")
    app.start()

    assert controller.calls == [("view", 4)]
    assert display.shown == [["REC 00:00", "a", "b"]]
    assert display.selections == [(0, 2)]


def test_photo_takes_precedence_over_dev(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 4, state = "photo")
    app.start()

    assert controller.calls == [("view", 4)]
    assert display.shown == [["PHOTO", "a", "b"]]


def test_queue_listener_redraws_with_new_count(app_module, controller, display):
    app, _, queue = make_queue_app(app_module, controller, display)
    queue.count = 2
    queue.listeners[0]()
    queue.count = 1
    queue.listeners[0]()

    assert [lines[0] for lines in display.shown] == ["DEV 2", "DEV 1"]


def test_queue_listener_returns_to_plain_menu(app_module, controller, display):
    app, _, queue = make_queue_app(app_module, controller, display, pending = 1)
    queue.count = 0
    queue.listeners[0]()

    assert display.shown == [["a", "b"]]
    assert display.selections == [1]


def test_queue_listener_does_nothing_after_close(app_module, controller, display):
    app, _, queue = make_queue_app(app_module, controller, display)
    app.close()
    queue.count = 2
    queue.listeners[0]()

    assert display.shown == []


def test_dev_status_is_lost_when_video_starts_and_back_after(app_module, controller, display):
    app, recorder, _ = make_queue_app(app_module, controller, display, pending = 2)
    app.start()
    recorder.state = "video"
    app.refresh()
    recorder.state = "idle"
    app.refresh()

    assert [lines[0] for lines in display.shown] == ["DEV 2", "REC 00:00", "DEV 2"]


def test_rotate_with_pending_uses_reduced_capacity(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 1)
    app.rotate(1)

    assert controller.calls == [("rotate", 1), ("view", 4)]
    assert display.shown == [["DEV 1", "a", "b"]]


def test_tick_renders_when_idle_with_pending(app_module, controller, display):
    app, _, queue = make_queue_app(app_module, controller, display, pending = 2)
    app.tick()
    app.tick()

    assert controller.calls == [("view", 4), ("view", 4)]
    assert len(display.shown) == 2


def test_tick_renders_with_pending_without_recorder(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 2, recorder = False)
    app.tick()

    assert display.shown == [["DEV 2", "a", "b"]]


def test_tick_does_nothing_when_idle_and_nothing_pending(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 0)
    app.tick()

    assert controller.calls == []
    assert display.shown == []


def test_tick_does_nothing_with_pending_after_close(app_module, controller, display):
    app, _, _ = make_queue_app(app_module, controller, display, pending = 2)
    app.close()
    app.tick()

    assert display.shown == []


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
        self.close_probe = None
        self.views = []
        self.rec_state = "idle"
        self.rec_elapsed = 0
        self.recorder = None
        self.restorer = None
        self.restorer_args = None
        self.client = None
        self.trigger = None
        self.device_kwargs = {}
        self.post_log = []
        self.mounted = True
        self.pending = 0
        self.settings = None
        self.settings_path = None
        self.developer = None
        self.finder = None
        self.queue = None
        self.coordinator = None
        self.close_snapshot = None


@pytest.fixture
def hw(monkeypatch):
    hw = Hardware()
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(os.path, "ismount", lambda path: hw.mounted)

    def device_hooks(name):
        def new():
            hw.log.append(f"{name}.new")
            error = hw.fail.get(f"{name}.new")
            if error:
                raise error

        def close():
            hw.log.append(f"{name}.close")
            if hw.close_probe:
                hw.close_probe()
            error = hw.fail.get(f"{name}.close")
            if error:
                raise error

        return new, close

    class Registry:
        def __init__(self, *args, **kwargs):
            hw.log.append("registry")

    class Client:
        def __init__(self, *args, **kwargs):
            hw.log.append("client")
            hw.client = self
            self.on_stats = None

        def close(self):
            hw.log.append("client.close")
            error = hw.fail.get("client.close")
            if error:
                raise error

    class Camera:
        def __init__(self, *args, **kwargs):
            hw.log.append("camera")

    class Recorder:
        def __init__(self, camera, *args, **kwargs):
            hw.log.append("recorder")
            hw.recorder = self
            self.camera = camera
            self.listeners = []

        @property
        def state(self):
            return hw.rec_state

        def elapsed(self):
            return hw.rec_elapsed

        def add_listener(self, callback):
            self.listeners.append(callback)

        def handle_stats(self, data):
            hw.log.append("recorder.stats")
            error = hw.fail.get("recorder.stats")
            if error:
                raise error

    class Restorer:
        def __init__(self, camera, parameters, *args, **kwargs):
            hw.log.append("restorer")
            hw.restorer = self
            hw.restorer_args = (camera, parameters)

        def handle_stats(self, data):
            hw.log.append("restorer.stats")
            error = hw.fail.get("restorer.stats")
            if error:
                raise error

    class RecordTrigger:
        def __init__(self, recorder, hold_ms = 500, **kwargs):
            hw.log.append("trigger.new")
            hw.trigger = self
            self.recorder = recorder
            self.hold_ms = hold_ms

        def on_state(self, pressed):
            hw.log.append(f"trigger.on_state.{pressed}")

        def close(self):
            hw.log.append("trigger.close")
            error = hw.fail.get("trigger.close")
            if error:
                raise error

    class Controller:
        capacity = 5

        def __init__(self, *args, **kwargs):
            hw.log.append("controller")

        def view(self, capacity):
            hw.views.append(capacity)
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
            hw.device_kwargs["encoder"] = kwargs
            self._new, self._close = device_hooks("encoder")
            self._new()

        def on_delta(self, callback):
            hw.callbacks["delta"] = callback

        def close(self):
            self._close()

    class Button:
        def __init__(self, *args, **kwargs):
            self.pin = kwargs["pin"]
            name = f"button{self.pin}"
            hw.device_kwargs[name] = kwargs
            self._new, self._close = device_hooks(name)
            self._new()

        def on_trigger(self, callback):
            hw.callbacks[f"trigger{self.pin}"] = callback
            hw.callbacks["trigger"] = callback

        def on_state(self, callback):
            hw.callbacks[f"state{self.pin}"] = callback
            hw.callbacks["state"] = callback

        def close(self):
            self._close()

    def load_settings(path):
        hw.post_log.append("settings.load")
        hw.settings_path = path
        hw.settings = types.SimpleNamespace(
            media = Path("/media/RAW"), workers = 3, dng_timeout_s = 12.5
        )
        return hw.settings

    class Developer:
        def __init__(self, settings, *args, **kwargs):
            hw.post_log.append("developer.new")
            hw.developer = self
            self.settings = settings

        def clear_partial(self):
            hw.post_log.append("developer.clear_partial")

    class ClipFinder:
        def __init__(self, media, *args, **kwargs):
            hw.post_log.append("finder.new")
            hw.finder = self
            self.media = media
            self.kwargs = kwargs

    class DevelopQueue:
        def __init__(self, finder, developer, *args, **kwargs):
            hw.post_log.append("queue.new")
            hw.queue = self
            self.finder = finder
            self.developer = developer
            self.kwargs = kwargs
            self.listeners = []

        def add_listener(self, callback):
            self.listeners.append(callback)

        def pending(self):
            return hw.pending

        def start(self):
            hw.post_log.append("queue.start")

        def close(self):
            hw.post_log.append("queue.close")
            hw.close_snapshot = list(hw.log)
            error = hw.fail.get("queue.close")
            if error:
                raise error

    class Coordinator:
        def __init__(self, recorder, queue, camera, registry, *args, **kwargs):
            hw.post_log.append("coordinator.new")
            hw.coordinator = self
            self.args = (recorder, queue, camera, registry)

    post_modules = {
        "post.settings": {"load_settings": load_settings},
        "post.developer": {"Developer": Developer},
        "post.clips": {"ClipFinder": ClipFinder},
        "post.queue": {"DevelopQueue": DevelopQueue},
        "post.coordinator": {"Coordinator": Coordinator},
    }
    for name, attrs in post_modules.items():
        module = types.ModuleType(name)
        for attr, value in attrs.items():
            setattr(module, attr, value)
        monkeypatch.setitem(sys.modules, name, module)

    modules = {
        "control.camera_state": ("CameraState", Camera),
        "control.recorder": ("Recorder", Recorder),
        "control.redis_client": ("RedisClient", Client),
        "control.restorer": ("Restorer", Restorer),
        "core.hal.drivers.oled_display": ("OledDisplay", Display),
        "core.hal.drivers.push_button": ("PushButton", Button),
        "core.hal.drivers.rotary_encoder": ("RotaryEncoder", Encoder),
        "core.parameters": ("ParameterRegistry", Registry),
        "ui.menu_controller": ("MenuController", Controller),
        "ui.record_trigger": ("RecordTrigger", RecordTrigger),
    }
    for name, (attr, cls) in modules.items():
        module = types.ModuleType(name)
        setattr(module, attr, cls)
        monkeypatch.setitem(sys.modules, name, module)
    return hw


MENU_BUTTON = "button22"
REC_BUTTON = "button5"
INPUT_CLOSES = ["encoder.close", f"{MENU_BUTTON}.close", f"{REC_BUTTON}.close"]


def controls_data(rec = True, hold = 500, shared = False, spare = False, rotate = True):
    oled = {"port": 1, "address": 0x3c}
    if rotate:
        oled["rotate"] = 1
    devices = [
        {"id": "enc", "driver": "rotary_encoder",
         "config": {"pin_a": 17, "pin_b": 27, "rest": [0, 1]}},
        {"id": "menu_button", "driver": "push_button", "config": {"pin": 22}},
        {"id": "oled", "driver": "oled_display", "config": oled},
    ]
    bindings = [
        {"from": "enc", "to": "menu.rotate"},
        {"from": "menu_button", "to": "menu.press"},
        {"from": "oled", "to": "menu.display"},
    ]
    if rec:
        binding = {"to": "recording.trigger"}
        if hold is not None:
            binding["hold_ms"] = hold
        if shared:
            binding["from"] = "menu_button"
        else:
            devices.append(
                {"id": "rec_button", "driver": "push_button", "config": {"pin": 5}}
            )
            binding["from"] = "rec_button"
        bindings.append(binding)
    if spare:
        devices.append({"id": "spare", "driver": "push_button", "config": {"pin": 6}})
    return {"devices": devices, "bindings": bindings}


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


class CountingStop:
    def __init__(self, waits):
        self.remaining = waits
        self.timeouts = []

    def wait(self, timeout = None):
        self.timeouts.append(timeout)
        if self.remaining > 0:
            self.remaining -= 1
            return False
        return True


def leaked_threads(before):
    return [t for t in threading.enumerate() if t not in before and t.is_alive()]


def assert_built_devices_closed(hw, failed = None):
    built = [e[:-4] for e in hw.log if e.endswith(".new") and e != failed]
    assert built
    for name in built:
        assert f"{name}.close" in hw.log
    if failed:
        assert f"{failed[:-4]}.close" not in hw.log


def test_main_renders_once_at_startup(app_module, hw):
    app_module.main(stop_on_show(hw))

    assert hw.log.count("display.show") == 1
    assert hw.drawn == [["x0"]]
    assert hw.selected == [0]
    shown = hw.log.index("display.show")
    for name in ("encoder.new", f"{MENU_BUTTON}.new", f"{REC_BUTTON}.new", "trigger.new"):
        assert shown > hw.log.index(name)


def test_main_wires_callbacks(app_module, hw):
    app_module.main(stopped())

    assert callable(hw.callbacks["delta"])
    assert callable(hw.callbacks[f"trigger{22}"])
    assert callable(hw.callbacks[f"state{5}"])


def test_main_menu_button_drives_press_not_trigger(app_module, hw):
    app_module.main(stopped())

    assert "state22" not in hw.callbacks
    assert "trigger5" not in hw.callbacks


def test_main_press_callback_presses_menu(app_module, hw):
    stop = threading.Event()

    def hook():
        if not hw.callbacks.get("fired"):
            hw.callbacks["fired"] = True
            threading.Thread(target = hw.callbacks["trigger22"], daemon = True).start()
        if "controller.press" in hw.log:
            stop.set()

    hw.show_hook = hook
    app_module.main(stop)

    assert "controller.press" in hw.log


def test_main_passes_device_config_to_drivers(app_module, hw):
    app_module.main(stopped())

    assert hw.device_kwargs["encoder"] == {"pin_a": 17, "pin_b": 27, "rest": (0, 1)}
    assert hw.device_kwargs[MENU_BUTTON] == {"pin": 22, "debounce_ms": 50}
    assert hw.device_kwargs[REC_BUTTON] == {"pin": 5, "debounce_ms": 50}


def test_main_passes_display_config(app_module, hw):
    app_module.main(stopped())

    assert hw.display_kwargs == {"port": 1, "address": 0x3c, "rotate": 1}


def test_main_display_config_without_rotate(app_module, hw, tmp_path):
    path = write_yaml(tmp_path, controls_data(rotate = False))
    app_module.main(stopped(), path = path)

    assert hw.display_kwargs == {"port": 1, "address": 0x3c}


def test_main_reads_controls_from_path(app_module, hw, tmp_path):
    data = controls_data()
    data["devices"][0]["config"]["pin_a"] = 99
    app_module.main(stopped(), path = write_yaml(tmp_path, data))

    assert hw.device_kwargs["encoder"]["pin_a"] == 99


def test_main_rejects_invalid_controls_before_building(app_module, hw, tmp_path):
    data = controls_data()
    data["bindings"] = [b for b in data["bindings"] if b["to"] != "menu.press"]

    with pytest.raises(ValueError, match = "menu.press"):
        app_module.main(stopped(), path = write_yaml(tmp_path, data))

    assert "display.new" not in hw.log
    assert "encoder.new" not in hw.log


def test_main_builds_recorder_and_hooks_stats(app_module, hw):
    app_module.main(stopped())

    assert hw.log.index("client") < hw.log.index("camera") < hw.log.index("recorder")
    assert hw.recorder.camera is not None
    assert callable(hw.client.on_stats)


def test_main_builds_restorer_with_camera_and_parameters(app_module, hw):
    app_module.main(stopped())

    assert hw.restorer is not None
    camera, parameters = hw.restorer_args
    assert camera is hw.recorder.camera
    assert parameters is not None
    assert hw.log.index("recorder") < hw.log.index("restorer")


def test_main_stats_go_to_recorder_then_restorer(app_module, hw):
    app_module.main(stopped())

    hw.client.on_stats({"frameCount": 1})

    assert hw.log[-2:] == ["recorder.stats", "restorer.stats"]


def test_main_stats_reach_restorer_when_recorder_raises(app_module, hw, caplog):
    app_module.main(stopped())
    hw.fail["recorder.stats"] = RuntimeError("recorder broke")

    with caplog.at_level(logging.ERROR):
        hw.client.on_stats({"frameCount": 1})

    assert hw.log[-2:] == ["recorder.stats", "restorer.stats"]
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_main_stats_reach_recorder_when_restorer_raises(app_module, hw, caplog):
    app_module.main(stopped())
    hw.fail["restorer.stats"] = RuntimeError("restorer broke")

    with caplog.at_level(logging.ERROR):
        hw.client.on_stats({"frameCount": 1})

    assert hw.log[-2:] == ["recorder.stats", "restorer.stats"]
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_main_closes_client_last(app_module, hw):
    app_module.main(stopped())

    assert hw.log.count("client.close") == 1
    assert hw.log[-1] == "client.close"
    assert hw.log.index("display.close") < hw.log.index("client.close")


def test_main_registers_app_with_recorder(app_module, hw):
    app_module.main(stopped())

    assert len(hw.recorder.listeners) == 1
    assert callable(hw.recorder.listeners[0])


def test_main_recorder_change_redraws(app_module, hw):
    stop = threading.Event()
    seen = []

    def hook():
        seen.append(1)
        if len(seen) == 1:
            hw.rec_state = "video"
            hw.rec_elapsed = 3
            threading.Thread(target = hw.recorder.listeners[0], daemon = True).start()
        if hw.drawn[-1][0] == "REC 00:03":
            stop.set()

    hw.show_hook = hook
    app_module.main(stop)

    assert hw.drawn[-1] == ["REC 00:03", "x0"]
    assert hw.selected[-1] == (0, 1)


def test_main_status_row_when_already_recording(app_module, hw):
    hw.rec_state = "video"
    hw.rec_elapsed = 75.9
    app_module.main(stop_on_show(hw))

    assert hw.drawn == [["REC 01:15", "x0"]]
    assert hw.selected == [(0, 1)]
    assert hw.views == [4]


def test_main_creates_trigger_with_recorder_and_hold(app_module, hw):
    app_module.main(stopped())

    assert hw.trigger.recorder is hw.recorder
    assert hw.trigger.hold_ms == 1500


def test_main_hold_ms_from_binding(app_module, hw, tmp_path):
    app_module.main(stopped(), path = write_yaml(tmp_path, controls_data(hold = 250)))

    assert hw.trigger.hold_ms == 250


def test_main_hold_ms_defaults_to_1500(app_module, hw, tmp_path):
    app_module.main(stopped(), path = write_yaml(tmp_path, controls_data(hold = None)))

    assert hw.trigger.hold_ms == 1500


def test_main_state_callback_reaches_trigger(app_module, hw):
    app_module.main(stopped())

    hw.callbacks["state5"](True)

    assert "trigger.on_state.True" in hw.log


def test_main_without_trigger_binding(app_module, hw, tmp_path):
    app_module.main(stop_on_show(hw), path = write_yaml(tmp_path, controls_data(rec = False)))

    assert "trigger.new" not in hw.log
    assert "trigger.close" not in hw.log
    assert f"{REC_BUTTON}.new" not in hw.log
    assert "state" not in hw.callbacks
    assert hw.log.count("display.show") == 1
    assert hw.log[-3:] == ["display.clear", "display.close", "client.close"]


def test_main_without_trigger_still_has_recorder_status(app_module, hw, tmp_path):
    hw.rec_state = "photo"
    path = write_yaml(tmp_path, controls_data(rec = False))
    app_module.main(stop_on_show(hw), path = path)

    assert hw.drawn == [["PHOTO", "x0"]]


def test_main_does_not_build_unbound_devices(app_module, hw, tmp_path):
    app_module.main(stopped(), path = write_yaml(tmp_path, controls_data(spare = True)))

    assert "button6.new" not in hw.log


def test_main_builds_shared_device_once(app_module, hw, tmp_path):
    path = write_yaml(tmp_path, controls_data(shared = True))
    app_module.main(stopped(), path = path)

    assert hw.log.count(f"{MENU_BUTTON}.new") == 1
    assert hw.log.count(f"{MENU_BUTTON}.close") == 1
    assert callable(hw.callbacks["trigger22"])
    assert callable(hw.callbacks["state22"])


def test_main_wraps_display_in_async_display(app_module, hw, monkeypatch):
    from ui.async_display import AsyncDisplay

    captured = []
    real = app_module.MenuApp

    def spy(controller, display, recorder = None, queue = None):
        captured.append((display, recorder))
        return real(controller, display, recorder, queue)

    monkeypatch.setattr(app_module, "MenuApp", spy)
    app_module.main(stopped())

    assert len(captured) == 1
    display, recorder = captured[0]
    assert isinstance(display, AsyncDisplay)
    assert display.capacity == 5
    assert recorder is hw.recorder


def test_main_ticks_every_quarter_second(app_module, hw, monkeypatch):
    ticks = []
    real = app_module.MenuApp

    class SpyApp(real):
        def tick(self):
            ticks.append(1)
            super().tick()

    monkeypatch.setattr(app_module, "MenuApp", SpyApp)
    stop = CountingStop(3)
    app_module.main(stop)

    assert len(ticks) == 3
    assert stop.timeouts == [0.25] * 4


def test_main_ticks_redraw_while_recording(app_module, hw):
    hw.rec_state = "video"
    app_module.main(CountingStop(3))

    assert hw.views == [4, 4, 4, 4]


def test_main_ticks_do_not_render_while_idle(app_module, hw):
    app_module.main(CountingStop(3))

    assert hw.views == [5]


def test_main_cleanup_order(app_module, hw, monkeypatch):
    real = app_module.MenuApp

    class LoggedApp(real):
        def close(self):
            hw.log.append("app.close")
            super().close()

    monkeypatch.setattr(app_module, "MenuApp", LoggedApp)
    app_module.main(stop_on_show(hw))

    start = hw.log.index("display.show")
    tail = hw.log[start + 1:]
    assert tail[:2] == ["app.close", "trigger.close"]
    assert sorted(tail[2:5]) == sorted(INPUT_CLOSES)
    assert tail[5:] == ["display.clear", "display.close", "client.close"]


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
    assert hw.log[-3:] == ["display.clear", "display.close", "client.close"]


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
    assert hw.log[-3:] == ["display.clear", "display.close", "client.close"]


def test_main_leaves_no_worker_thread(app_module, hw):
    before = set(threading.enumerate())

    app_module.main(stop_on_show(hw))

    assert leaked_threads(before) == []


def test_main_closes_app_before_devices(app_module, hw):
    def probe():
        hw.callbacks["delta"](1)
        hw.callbacks["trigger22"]()

    hw.close_probe = probe
    app_module.main(stop_on_show(hw))

    assert hw.log.count("display.show") == 1
    assert "controller.rotate" not in hw.log
    assert "controller.press" not in hw.log


def test_main_closes_trigger_before_buttons(app_module, hw):
    app_module.main(stop_on_show(hw))

    trigger = hw.log.index("trigger.close")
    for name in INPUT_CLOSES:
        assert trigger < hw.log.index(name)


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
    "failing",
    [
        "encoder.close",
        "button22.close",
        "button5.close",
        "trigger.close",
        "display.clear",
        "display.close",
        "client.close",
    ],
)
def test_main_cleanup_continues_after_close_error(app_module, hw, failing, caplog):
    hw.fail[failing] = RuntimeError("close failed")

    with caplog.at_level(logging.ERROR):
        app_module.main(stopped())

    for name in INPUT_CLOSES + ["trigger.close", "display.clear", "display.close", "client.close"]:
        assert name in hw.log
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


@pytest.mark.parametrize(
    "failing", ["encoder.new", "button22.new", "button5.new", "display.new"]
)
def test_main_construction_failure_closes_opened_devices(app_module, hw, failing):
    hw.fail[failing] = RuntimeError("busy")

    with pytest.raises(RuntimeError, match = "busy"):
        app_module.main(stopped())

    assert_built_devices_closed(hw, failed = failing)
    assert "display.show" not in hw.log


@pytest.mark.parametrize("failing", ["encoder.new", "button22.new", "button5.new"])
def test_main_construction_failure_leaves_no_worker_thread(app_module, hw, failing):
    hw.fail[failing] = RuntimeError("busy")
    before = set(threading.enumerate())

    with pytest.raises(RuntimeError, match = "busy"):
        app_module.main(stopped())

    assert leaked_threads(before) == []


def test_main_display_failure_propagates(app_module, hw):
    hw.fail["display.new"] = OSError("no i2c")

    with pytest.raises(OSError, match = "no i2c"):
        app_module.main(stopped())

    assert "display.show" not in hw.log


def test_main_cleanup_error_does_not_mask_construction_error(app_module, hw):
    hw.fail["button5.new"] = RuntimeError("busy")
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
    assert hw.log[-1] == "client.close"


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
    hw.fail["button5.new"] = RuntimeError("busy")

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
    for name in ("display.new", "encoder.new", f"{MENU_BUTTON}.new", f"{REC_BUTTON}.new"):
        assert first > hw.log.index(name)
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


@pytest.fixture
def post_file(tmp_path):
    path = tmp_path / "post.yaml"
    path.write_text("media: /media/RAW\n")
    return str(path)


def test_main_builds_and_starts_queue_when_post_file_exists(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    assert hw.settings_path == post_file
    assert hw.post_log[:5] == [
        "settings.load",
        "developer.new",
        "developer.clear_partial",
        "finder.new",
        "queue.new",
    ]
    assert "queue.start" in hw.post_log
    assert hw.post_log.index("queue.start") > hw.post_log.index("queue.new")
    assert "coordinator.new" in hw.post_log


def test_main_default_post_path_is_the_real_config(app_module, hw):
    app_module.main(stopped())

    assert hw.settings_path == "config/post.yaml"
    assert hw.queue is not None


def test_main_builds_developer_from_settings(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    assert hw.developer.settings is hw.settings


def test_main_builds_finder_with_media_and_timeout(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    assert hw.finder.media == hw.settings.media
    assert hw.finder.kwargs == {"timeout": 12.5}


def test_main_builds_queue_with_finder_developer_and_workers(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    assert hw.queue.finder is hw.finder
    assert hw.queue.developer is hw.developer
    assert hw.queue.kwargs == {"workers": 3}


def test_main_builds_coordinator_with_recorder_queue_camera_registry(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    recorder, queue, camera, registry = hw.coordinator.args
    assert recorder is hw.recorder
    assert queue is hw.queue
    assert camera is hw.restorer_args[0]
    assert registry is hw.restorer_args[1]


def test_main_starts_queue_before_coordinator(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    assert hw.post_log.index("queue.start") < hw.post_log.index("coordinator.new")


def test_main_does_not_build_post_when_file_is_missing(app_module, hw, tmp_path):
    app_module.main(stopped(), post_path = str(tmp_path / "missing.yaml"))

    assert hw.post_log == []
    assert hw.queue is None
    assert hw.coordinator is None


def test_main_without_post_file_menu_has_no_queue(app_module, hw, tmp_path):
    hw.pending = 5
    app_module.main(stop_on_show(hw), post_path = str(tmp_path / "missing.yaml"))

    assert hw.drawn == [["x0"]]
    assert hw.views == [5]


def test_main_without_post_file_still_closes_cleanly(app_module, hw, tmp_path):
    app_module.main(stopped(), post_path = str(tmp_path / "missing.yaml"))

    assert hw.log[-1] == "client.close"
    assert "queue.close" not in hw.post_log


def test_main_clears_partial_when_media_is_mounted(app_module, hw, post_file):
    hw.mounted = True
    app_module.main(stopped(), post_path = post_file)

    assert hw.post_log.count("developer.clear_partial") == 1


def test_main_checks_the_media_path_for_mount(app_module, hw, post_file, monkeypatch):
    seen = []

    def ismount(path):
        seen.append(Path(path))
        return True

    monkeypatch.setattr(os.path, "ismount", ismount)
    app_module.main(stopped(), post_path = post_file)

    assert seen == [Path("/media/RAW")]


def test_main_skips_clear_partial_when_media_is_not_mounted(app_module, hw, post_file):
    hw.mounted = False
    app_module.main(stopped(), post_path = post_file)

    assert "developer.clear_partial" not in hw.post_log


def test_main_warns_when_media_is_not_mounted(app_module, hw, post_file, caplog):
    hw.mounted = False

    with caplog.at_level(logging.WARNING):
        app_module.main(stopped(), post_path = post_file)

    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_main_still_builds_queue_when_media_is_not_mounted(app_module, hw, post_file):
    hw.mounted = False
    app_module.main(stopped(), post_path = post_file)

    assert "queue.start" in hw.post_log
    assert "coordinator.new" in hw.post_log


def test_main_passes_queue_to_menu_app(app_module, hw, post_file, monkeypatch):
    real = app_module.MenuApp
    created = []

    class SpyApp(real):
        def __init__(self, *args, **kwargs):
            created.append((args, kwargs))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(app_module, "MenuApp", SpyApp)
    app_module.main(stopped(), post_path = post_file)

    args, kwargs = created[0]
    assert hw.queue in args or kwargs.get("queue") is hw.queue


def test_main_registers_app_with_queue(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    assert len(hw.queue.listeners) == 1
    assert callable(hw.queue.listeners[0])


def test_main_shows_dev_status_when_jobs_pending(app_module, hw, post_file):
    hw.pending = 2
    app_module.main(stop_on_show(hw), post_path = post_file)

    assert hw.drawn == [["DEV 2", "x0"]]
    assert hw.selected == [(0, 1)]
    assert hw.views == [4]


def test_main_queue_change_redraws(app_module, hw, post_file):
    stop = threading.Event()
    seen = []

    def hook():
        seen.append(1)
        if len(seen) == 1:
            hw.pending = 3
            threading.Thread(target = hw.queue.listeners[0], daemon = True).start()
        if hw.drawn[-1][0] == "DEV 3":
            stop.set()

    hw.show_hook = hook
    app_module.main(stop, post_path = post_file)

    assert hw.drawn[-1] == ["DEV 3", "x0"]


def test_main_ticks_redraw_while_jobs_pending(app_module, hw, post_file):
    hw.pending = 1
    app_module.main(CountingStop(3), post_path = post_file)

    assert hw.views == [4, 4, 4, 4]


def test_main_closes_queue_once(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    assert hw.post_log.count("queue.close") == 1


def test_main_closes_queue_after_app_and_trigger_before_inputs(
    app_module, hw, post_file, monkeypatch
):
    real = app_module.MenuApp

    class LoggedApp(real):
        def close(self):
            hw.log.append("app.close")
            super().close()

    monkeypatch.setattr(app_module, "MenuApp", LoggedApp)
    app_module.main(stopped(), post_path = post_file)

    snapshot = hw.close_snapshot
    assert "app.close" in snapshot
    assert "trigger.close" in snapshot
    for name in INPUT_CLOSES + ["display.clear", "display.close", "client.close"]:
        assert name not in snapshot


def test_main_closes_queue_before_inputs_display_and_client(app_module, hw, post_file):
    app_module.main(stopped(), post_path = post_file)

    assert hw.close_snapshot is not None
    assert hw.close_snapshot[-1] != "client.close"
    for name in INPUT_CLOSES + ["display.clear", "display.close", "client.close"]:
        assert name in hw.log
        assert name not in hw.close_snapshot


def test_main_cleanup_continues_after_queue_close_error(app_module, hw, post_file, caplog):
    hw.fail["queue.close"] = RuntimeError("close failed")

    with caplog.at_level(logging.ERROR):
        app_module.main(stopped(), post_path = post_file)

    for name in INPUT_CLOSES + ["trigger.close", "display.clear", "display.close", "client.close"]:
        assert name in hw.log
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_main_closes_started_queue_when_display_fails(app_module, hw, post_file):
    hw.fail["display.new"] = RuntimeError("no display")

    with pytest.raises(RuntimeError):
        app_module.main(stopped(), post_path = post_file)

    assert hw.post_log.count("queue.close") == 1
