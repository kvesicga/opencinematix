import importlib
import sys
import types
from contextlib import contextmanager

import pytest

NATIVE_WIDTH = 128
NATIVE_HEIGHT = 64


class FakeDraw:
    def __init__(self):
        self.texts = []

    def text(self, position, text, **kwargs):
        self.texts.append((position, text, kwargs))


class FakeSh1106:
    def __init__(self, serial, rotate = 0):
        self.serial = serial
        self.rotate = rotate
        swapped = rotate in (1, 3)
        self.width = NATIVE_HEIGHT if swapped else NATIVE_WIDTH
        self.height = NATIVE_WIDTH if swapped else NATIVE_HEIGHT
        self.clears = 0
        self.cleanups = 0

    def clear(self):
        self.clears += 1

    def cleanup(self):
        self.cleanups += 1


@pytest.fixture
def driver(monkeypatch):
    draws = []
    i2c_calls = []

    def i2c(**kwargs):
        i2c_calls.append(kwargs)
        return ("serial", kwargs)

    @contextmanager
    def canvas(device):
        draw = FakeDraw()
        draws.append(draw)
        yield draw

    modules = {
        "luma": types.ModuleType("luma"),
        "luma.core": types.ModuleType("luma.core"),
        "luma.core.interface": types.ModuleType("luma.core.interface"),
        "luma.core.interface.serial": types.ModuleType("luma.core.interface.serial"),
        "luma.core.render": types.ModuleType("luma.core.render"),
        "luma.oled": types.ModuleType("luma.oled"),
        "luma.oled.device": types.ModuleType("luma.oled.device"),
    }
    modules["luma.core.interface.serial"].i2c = i2c
    modules["luma.core.render"].canvas = canvas
    modules["luma.oled.device"].sh1106 = FakeSh1106
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)

    name = "core.hal.drivers.oled_display"
    sys.modules.pop(name, None)
    module = importlib.import_module(name)
    module.draws = draws
    module.i2c_calls = i2c_calls
    yield module
    sys.modules.pop(name, None)


def test_rotate_is_passed_to_device(driver):
    display = driver.OledDisplay(address = 0x3c, port = 1, line_height = 12, rotate = 1)
    assert display.device.rotate == 1


def test_default_rotate_is_zero(driver):
    display = driver.OledDisplay()
    assert display.device.rotate == 0


def test_address_and_port_reach_bus(driver):
    driver.OledDisplay(address = 0x3d, port = 3)
    assert driver.i2c_calls == [{"port": 3, "address": 0x3d}]


def test_capacity_unrotated(driver):
    display = driver.OledDisplay(line_height = 12, rotate = 0)
    assert display.capacity == 5


def test_capacity_rotated(driver):
    display = driver.OledDisplay(line_height = 12, rotate = 1)
    assert display.capacity == 10


def test_capacity_rotated_three_quarters(driver):
    display = driver.OledDisplay(line_height = 12, rotate = 3)
    assert display.capacity == 10


def test_show_draws_lines_at_line_height_steps(driver):
    display = driver.OledDisplay(line_height = 12)
    display.show(["a", "b", "c"])
    texts = driver.draws[0].texts
    assert [(p, t) for p, t, _ in texts] == [((0, 0), "a"), ((0, 12), "b"), ((0, 24), "c")]


def test_show_draws_at_most_capacity_lines(driver):
    display = driver.OledDisplay(line_height = 12, rotate = 0)
    display.show([str(i) for i in range(20)])
    texts = driver.draws[0].texts
    assert len(texts) == 5
    assert texts[-1][0] == (0, 48)


def test_show_uses_rotated_capacity(driver):
    display = driver.OledDisplay(line_height = 12, rotate = 1)
    display.show([str(i) for i in range(20)])
    texts = driver.draws[0].texts
    assert len(texts) == 10
    assert texts[-1][0] == (0, 108)


def test_show_honours_custom_line_height(driver):
    display = driver.OledDisplay(line_height = 16)
    display.show(["a", "b"])
    assert [p for p, _, _ in driver.draws[0].texts] == [(0, 0), (0, 16)]


def test_clear_passes_through(driver):
    display = driver.OledDisplay()
    display.clear()
    assert display.device.clears == 1


def test_close_passes_through(driver):
    display = driver.OledDisplay()
    display.close()
    assert display.device.cleanups == 1
