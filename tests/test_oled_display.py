import importlib
import sys
import types
from contextlib import contextmanager

import pytest
from PIL import Image

NATIVE_WIDTH = 128
NATIVE_HEIGHT = 64


class FakeSh1106:
    def __init__(self, serial, **kwargs):
        self.serial = serial
        self.kwargs = kwargs
        self.width = NATIVE_WIDTH
        self.height = NATIVE_HEIGHT
        self.mode = "1"
        self.size = (NATIVE_WIDTH, NATIVE_HEIGHT)
        self.displayed = []
        self.clears = 0
        self.cleanups = 0

    def display(self, image):
        self.displayed.append(image)

    def clear(self):
        self.clears += 1

    def cleanup(self):
        self.cleanups += 1


@pytest.fixture
def driver(monkeypatch):
    i2c_calls = []

    def i2c(**kwargs):
        i2c_calls.append(kwargs)
        return ("serial", kwargs)

    @contextmanager
    def canvas(device):
        raise AssertionError("canvas must not be used")
        yield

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
    module.i2c_calls = i2c_calls
    yield module
    sys.modules.pop(name, None)


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_device_is_created_without_rotation(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    assert display.device.kwargs.get("rotate", 0) == 0


def test_default_rotate_creates_native_device(driver):
    display = driver.OledDisplay()
    assert display.device.kwargs.get("rotate", 0) == 0


def test_address_and_port_reach_bus(driver):
    driver.OledDisplay(address = 0x3d, port = 3)
    assert driver.i2c_calls == [{"port": 3, "address": 0x3d}]


@pytest.mark.parametrize("rotate, capacity", [(0, 5), (1, 10), (2, 5), (3, 10)])
def test_capacity_follows_rotated_height(driver, rotate, capacity):
    display = driver.OledDisplay(line_height = 12, rotate = rotate)
    assert display.capacity == capacity


def portrait(image, rotate):
    return image.rotate(90 * rotate, expand = True)


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_show_displays_one_native_image(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    display.show(["#####"])
    assert len(display.device.displayed) == 1
    image = display.device.displayed[0]
    assert image.size == (NATIVE_WIDTH, NATIVE_HEIGHT)
    assert image.mode == "1"


def test_each_show_displays_once(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["a"])
    display.show(["b"])
    assert len(display.device.displayed) == 2


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_first_line_is_lit_in_top_rows_of_rotated_frame(driver, rotate):
    display = driver.OledDisplay(line_height = 12, rotate = rotate)
    display.show(["#####"])
    frame = portrait(display.device.displayed[0], rotate)
    expected = (64, 128) if rotate in (1, 3) else (128, 64)
    assert frame.size == expected
    assert frame.getbbox() is not None
    width, height = frame.size
    assert frame.getbbox()[3] <= 12
    assert frame.crop((0, height // 2, width, height)).getbbox() is None


def test_rotate_one_native_image_is_not_top_aligned(driver):
    display = driver.OledDisplay(line_height = 12, rotate = 1)
    display.show(["#####"])
    native = display.device.displayed[0]
    assert native.getbbox() is not None
    assert native.getbbox()[2] >= NATIVE_WIDTH - 12


def test_second_line_is_below_first(driver):
    display = driver.OledDisplay(line_height = 12, rotate = 1)
    display.show(["", "#####"])
    frame = portrait(display.device.displayed[0], 1)
    box = frame.getbbox()
    assert box is not None
    assert box[1] >= 12
    assert box[3] <= 24


def test_empty_lines_draw_blank_image(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show([])
    assert len(display.device.displayed) == 1
    assert display.device.displayed[0].getbbox() is None


def test_previous_frame_does_not_leak_into_next(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["#####", "#####"])
    display.show([])
    assert display.device.displayed[1].getbbox() is None


@pytest.mark.parametrize("rotate, limit", [(0, 60), (1, 120), (2, 60), (3, 120)])
def test_lines_beyond_capacity_are_not_drawn(driver, rotate, limit):
    display = driver.OledDisplay(line_height = 12, rotate = rotate)
    display.show(["#####"] * 20)
    frame = portrait(display.device.displayed[0], rotate)
    assert frame.getbbox()[3] <= limit


def test_show_honours_custom_line_height(driver):
    display = driver.OledDisplay(line_height = 16, rotate = 1)
    display.show(["", "#####"])
    frame = portrait(display.device.displayed[0], 1)
    assert frame.getbbox()[1] >= 16


def test_clear_passes_through(driver):
    display = driver.OledDisplay()
    display.clear()
    assert display.device.clears == 1


def test_close_passes_through(driver):
    display = driver.OledDisplay()
    display.close()
    assert display.device.cleanups == 1
